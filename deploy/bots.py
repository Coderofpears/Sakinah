#!/usr/bin/env python3
"""Sakinah bots — transparent automated community accounts.

The bots exist to keep the feed from feeling empty at launch. They are
ordinary profiles with ``is_bot = 1`` (shown as a "bot" chip in the UI), they
have no usable password, and their posts come from a fixed, curated library.
Nothing here invents human engagement: bots do not like, comment, message, or
follow anyone, and they never author shorts.

Their content is drawn from the same neutral topic banks the member seed uses,
so the library carries no religious branding and stays in step with the
communities. At seed time the first ``launch`` items are published with
staggered timestamps; a small daemon then publishes the remaining queued items
slowly (one every 45 minutes by default) and stops when the library is
exhausted. Set ``SAKINAH_BOTS=0`` to disable the worker.
"""

import os
import threading
import time

import db
import moderation as mod
import seed_vast
from db import ago, jdump, new_id, now_iso
from seed_vast import _community_id

# key, topic, and the communities each bot belongs to
_BOT_SPECS = [
    ("library", "books", "Reading notes and slow-reading habits.",
     ["books", "study"], "#1d4ed8"),
    ("makers", "makers", "Bench notes, small engineering habits.",
     ["makers", "crafts"], "#0f766e"),
    ("science", "science", "Method first, claims second.",
     ["science", "study"], "#7c3aed"),
    ("garden", "gardening", "Seasonal planting and soil notes.",
     ["gardening", "food"], "#15803d"),
    ("service", "career", "Work habits and practical checklists.",
     ["career", "finance"], "#b45309"),
    ("arts", "art", "Studio practice and sketchbook discipline.",
     ["art", "photography"], "#c2410c"),
]


def _community_ids(topic, limit=3):
    """Community ids belonging to a topic, in seed order."""
    return [_community_id(i) for i, c in enumerate(seed_vast.COMMUNITIES)
            if c[3] == topic][:limit]


BOTS = []
for _i, (_key, _topic, _bio, _interests, _color) in enumerate(_BOT_SPECS):
    BOTS.append({
        "key": _key,
        "id": "b0700000-0000-4000-8000-00000000000%d" % (_i + 1),
        "email": "%s-bot@sakinah.demo" % _key,
        "username": "sakinah_%s" % _key,
        "display_name": "Sakinah %s" % _key.capitalize(),
        "bio": "Automated community account. " + _bio,
        "interests": _interests,
        "color": _color,
        "topic": _topic,
        "communities": _community_ids(_topic),
    })

BOT_BY_KEY = {b["key"]: b for b in BOTS}

# Four curated items per bot, taken from that topic's observation bank.
BOT_POSTS = []
for _b in BOTS:
    for _k, _text in enumerate(seed_vast.TOPICS[_b["topic"]][:4]):
        _n = len(BOT_POSTS)
        BOT_POSTS.append({
            "slug": "%s-vast-%02d" % (_b["key"], _k),
            "bot": _b["key"],
            "community": _community_ids(_b["topic"])[_k % 3],
            "text": _text,
            "launch": _n < 16,
            "age": 30 + _n * 47,
        })

_BOT_INTERVAL = max(300, int(os.environ.get("SAKINAH_BOT_INTERVAL", "2700")))


def ensure_bots(con):
    """Create the labelled bot accounts and their community memberships."""
    changed = False
    for b in BOTS:
        if not con.execute("SELECT 1 FROM users WHERE id = ?", (b["id"],)).fetchone():
            con.execute(
                "INSERT INTO users (id, email, password_hash, created_at) "
                "VALUES (?,?,?,?)",
                (b["id"], b["email"], "!bot-no-login!", ago(days=30)),
            )
            changed = True
        cur = con.execute(
            "INSERT OR IGNORE INTO profiles (id, username, display_name, bio, "
            "interests, avatar_color, role, is_bot, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (b["id"], b["username"], b["display_name"], b["bio"],
             jdump(b["interests"]), b["color"], "member", 1, ago(days=30)),
        )
        changed = changed or cur.rowcount > 0
        for cid in b["communities"]:
            cur = con.execute(
                "INSERT OR IGNORE INTO community_members (community_id, user_id, "
                "created_at) VALUES (?,?,?)", (cid, b["id"], ago(days=20)),
            )
            changed = changed or cur.rowcount > 0
    if changed:
        con.commit()
    return changed


def _insert_post(con, item, created_at):
    """Validate a curated item and insert it. Returns the post id or None."""
    text = item["text"].strip()
    scan = mod.scan_post(text)
    if scan["decision"] != "allow":
        return None
    post_id = new_id()
    con.execute(
        "INSERT INTO posts (id, author_id, type, text, audience, custom_to, "
        "recommend, community_id, moderation_state, moderation_note, ai_review, "
        "ai_models, ai_rationale, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (post_id, BOT_BY_KEY[item["bot"]]["id"], "post", text, "public", "[]",
         1, item["community"], "active", "", "", "", "", created_at),
    )
    con.execute("INSERT OR REPLACE INTO bot_log (slug, post_id, posted_at) "
                "VALUES (?,?,?)", (item["slug"], post_id, now_iso()))
    return post_id


def seed_launch_posts(con):
    """Publish the launch batch once, with natural staggered timestamps."""
    made = 0
    for item in BOT_POSTS:
        if not item["launch"]:
            continue
        if con.execute("SELECT 1 FROM bot_log WHERE slug = ?",
                       (item["slug"],)).fetchone():
            continue
        if _insert_post(con, item, ago(minutes=item["age"])):
            made += 1
    con.commit()
    return made > 0


def publish_next(con):
    """Publish one queued item. Returns the post id, or None when exhausted."""
    logged = {r["slug"] for r in con.execute("SELECT slug FROM bot_log").fetchall()}
    for item in BOT_POSTS:
        if item["launch"] or item["slug"] in logged:
            continue
        post_id = _insert_post(con, item, now_iso())
        con.commit()
        return post_id
    return None


def start_worker():
    """Start the slow bot publisher. Disabled with SAKINAH_BOTS=0."""
    if os.environ.get("SAKINAH_BOTS", "1") == "0":
        return None

    def loop():
        while True:
            time.sleep(_BOT_INTERVAL)
            try:
                con = db.connect()
                try:
                    post_id = publish_next(con)
                finally:
                    con.close()
                if post_id:
                    print("bot published: %s" % post_id, flush=True)
            except Exception as e:  # a bot failure must never take the server down
                print("bot worker failed: %s" % e, flush=True)

    t = threading.Thread(target=loop, name="sakinah-bots", daemon=True)
    t.start()
    return t