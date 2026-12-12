#!/usr/bin/env python3
"""Insert a generated-content bundle into the Sakinah database.

Run on the server from the app directory:

    python3 gen_insert.py gen-bundle.json

Creates any missing locked (unloginable) member accounts, then inserts
posts/shorts/comments with the deterministic moderation scan applied.
Deterministic ids make re-runs safe: existing rows are skipped.
Timestamps are staggered over the last few days so the feed reads naturally.
"""
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone

import auth
import db
import moderation as mod

LOCKED = "!service-account-no-login!"
STEP_MIN = 23


def _hid(prefix, key):
    return prefix + hashlib.sha1(key.encode()).hexdigest()[:12]


def ensure_account(con, spec):
    row = con.execute("SELECT id FROM profiles WHERE username = ?",
                      (spec["username"],)).fetchone()
    if row:
        return row["id"]
    uid = _hid("gen-", spec["username"])
    created = db.now_iso()
    pw = auth.hash_password(spec["password"]) if spec.get("password") else LOCKED
    email = spec.get("email") or (spec["username"] + "@sakinah.invalid")
    role = spec.get("role") or "member"
    con.execute(
        "INSERT OR IGNORE INTO users (id, email, password_hash, created_at) "
        "VALUES (?,?,?,?)",
        (uid, email, pw, created))
    con.execute(
        "INSERT OR IGNORE INTO profiles (id, username, display_name, bio, "
        "interests, avatar_color, default_audience, role, is_bot, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,0,?)",
        (uid, spec["username"], spec["display_name"], spec["bio"][:280],
         json.dumps(spec.get("interests") or [], ensure_ascii=False),
         spec.get("avatar_color") or "#14532d", "public", role, created))
    con.commit()
    return uid


def main():
    if len(sys.argv) < 2:
        print("usage: python3 gen_insert.py <bundle.json>", file=sys.stderr)
        return 2
    bundle = json.loads(open(sys.argv[1], encoding="utf-8").read())
    db.init()
    con = db.connect()
    try:
        uids = {}
        for spec in bundle.get("accounts", []):
            uids[spec["username"]] = ensure_account(con, spec)
        # Judge/curated/salah already exist by username; resolve any author.
        def uid_of(username):
            if username in uids:
                return uids[username]
            row = con.execute("SELECT id FROM profiles WHERE username = ?",
                              (username,)).fetchone()
            if not row:
                raise KeyError("unknown author %r" % username)
            uids[username] = row["id"]
            return row["id"]

        comms = {r["name"]: r["id"] for r in con.execute(
            "SELECT id, name FROM communities").fetchall()}
        posts = bundle.get("posts", [])
        now = datetime.now(timezone.utc)
        key_to_id, key_to_time, key_to_kind = {}, {}, {}
        n_posts = n_shorts = n_held = 0
        for i, p in enumerate(posts):
            key = p["key"]
            kind = p.get("kind") or "post"
            created = (now - timedelta(minutes=(len(posts) - i) * STEP_MIN)
                       ).isoformat(timespec="seconds")
            key_to_time[key] = created
            key_to_kind[key] = kind
            scan = mod.scan_post(p["text"])
            state, note = mod.state_and_note(scan["decision"])
            try:
                author_id = uid_of(p["username"])
            except KeyError:
                print("skip %s: unknown author %r" % (key, p["username"]))
                continue
            if kind == "short":
                sid = _hid("gens-", key)
                key_to_id[key] = sid
                if con.execute("SELECT 1 FROM shorts WHERE id = ?", (sid,)).fetchone():
                    continue
                palette = int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % 26
                con.execute(
                    "INSERT INTO shorts (id, author_id, text, palette, audience, "
                    "moderation_state, moderation_note, views, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (sid, author_id, p["text"][:300], palette, "public",
                     state, note, 0, created))
                n_shorts += 1
            else:
                pid = _hid("genp-", key)
                key_to_id[key] = pid
                if con.execute("SELECT 1 FROM posts WHERE id = ?", (pid,)).fetchone():
                    continue
                cname = p.get("community")
                con.execute(
                    "INSERT INTO posts (id, author_id, type, text, audience, "
                    "custom_to, recommend, media_url, community_id, "
                    "moderation_state, moderation_note, ai_review, ai_models, "
                    "ai_rationale, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, author_id,
                     "video" if p.get("media_url") else "post",
                     p["text"], "public", "[]", 1, p.get("media_url") or "",
                     comms.get(cname) if cname else None,
                     state, note, "", "", "", created))
                n_posts += 1
            if state != "active":
                n_held += 1
        con.commit()

        # A few deterministic likes so counts don't sit at zero everywhere.
        likers = list(uids.values())
        n_likes = 0
        for key, pid in key_to_id.items():
            if key_to_kind.get(key) == "short":
                continue
            h = int(hashlib.sha1(("likes" + key).encode()).hexdigest()[:4], 16)
            for j in range(h % 5):
                liker = likers[(h + j * 7) % len(likers)]
                cur = con.execute(
                    "INSERT OR IGNORE INTO likes (post_id, user_id, created_at) "
                    "VALUES (?,?,?)", (pid, liker, key_to_time[key]))
                n_likes += cur.rowcount
        con.commit()

        n_comments = 0
        for c in bundle.get("comments", []):
            target = c.get("target")
            if target not in key_to_id:
                continue
            scan = mod.scan_post(c["text"])
            if scan["decision"] != "allow":
                continue
            cid = _hid("genc-", c["key"])
            off = int(hashlib.sha1(c["key"].encode()).hexdigest()[:4], 16) % 180 + 5
            base = datetime.fromisoformat(key_to_time[target])
            when = (base + timedelta(minutes=off)).isoformat(timespec="seconds")
            if key_to_kind.get(target) == "short":
                if con.execute("SELECT 1 FROM short_comments WHERE id = ?",
                               (cid,)).fetchone():
                    continue
                con.execute(
                    "INSERT INTO short_comments (id, short_id, author_id, text, "
                    "moderation_state, moderation_note, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (cid, key_to_id[target], uid_of(c["username"]),
                     c["text"][:500], "active", "", when))
            else:
                if con.execute("SELECT 1 FROM comments WHERE id = ?",
                               (cid,)).fetchone():
                    continue
                con.execute(
                    "INSERT INTO comments (id, post_id, author_id, text, "
                    "parent_id, created_at) VALUES (?,?,?,?,?,?)",
                    (cid, key_to_id[target], uid_of(c["username"]),
                     c["text"][:1000], None, when))
            n_comments += 1
        con.commit()
        print("inserted: posts=%d shorts=%d comments=%d likes=%d held=%d"
              % (n_posts, n_shorts, n_comments, n_likes, n_held))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
