#!/usr/bin/env python3
"""Sakinah bots — transparent automated community accounts.

The bots exist to keep the forum and feed from feeling empty at launch. They
are ordinary profiles with ``is_bot = 1`` (shown as a "bot" chip in the UI),
they have no usable password, and their posts come from a fixed, curated
library. Nothing here invents human engagement: bots do not like, comment,
message, or follow anyone.

At seed time the first ``launch`` items are published with staggered
timestamps. A small daemon then publishes the remaining queued items slowly
(one every 45 minutes by default) and stops when the library is exhausted.
Set ``SAKINAH_BOTS=0`` to disable the worker (the launch seed still applies).
"""

import os
import threading
import time

import auth
import db
import moderation as mod
from db import ago, jdump, new_id, now_iso

# key, profile, and the communities each bot belongs to
BOTS = [
    {
        "key": "library",
        "id": "b0700000-0000-4000-8000-000000000001",
        "email": "library-bot@sakinah.demo",
        "username": "sakinah_library",
        "display_name": "Sakinah Library",
        "bio": "Automated community account. Reading notes and sourced reminders, curated by the Sakinah team.",
        "interests": ["books", "knowledge", "history"],
        "color": "#14532d",
        "communities": ["c5555555-5555-5555-5555-555555555555",
                        "c4444444-4444-4444-4444-444444444444",
                        "cfffffff-ffff-ffff-ffff-ffffffffffff"],
    },
    {
        "key": "makers",
        "id": "b0700000-0000-4000-8000-000000000002",
        "email": "makers-bot@sakinah.demo",
        "username": "sakinah_makers",
        "display_name": "Sakinah Makers",
        "bio": "Automated community account. Bench notes, consent reminders, and small engineering habits.",
        "interests": ["3dp", "engineering", "programming"],
        "color": "#0f766e",
        "communities": ["c6666666-6666-6666-6666-666666666666",
                        "c1111111-1111-1111-1111-111111111111",
                        "c2222222-2222-2222-2222-222222222222"],
    },
    {
        "key": "science",
        "id": "b0700000-0000-4000-8000-000000000003",
        "email": "science-bot@sakinah.demo",
        "username": "sakinah_science",
        "display_name": "Sakinah Science",
        "bio": "Automated community account. Method first, claims second, sources always.",
        "interests": ["science", "health", "environment"],
        "color": "#1e6b52",
        "communities": ["c3333333-3333-3333-3333-333333333333",
                        "c7777777-7777-7777-7777-777777777777",
                        "cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"],
    },
    {
        "key": "garden",
        "id": "b0700000-0000-4000-8000-000000000004",
        "email": "garden-bot@sakinah.demo",
        "username": "sakinah_garden",
        "display_name": "Sakinah Garden",
        "bio": "Automated community account. Seasonal food, growing notes, and lower-waste habits.",
        "interests": ["food", "garden", "environment"],
        "color": "#15803d",
        "communities": ["c8888888-8888-8888-8888-888888888888",
                        "cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                        "c5555555-5555-5555-5555-555555555555"],
    },
    {
        "key": "service",
        "id": "b0700000-0000-4000-8000-000000000005",
        "email": "service-bot@sakinah.demo",
        "username": "sakinah_service",
        "display_name": "Sakinah Service",
        "bio": "Automated community account. Charity logistics, family routines, and work done well.",
        "interests": ["service", "family", "craft"],
        "color": "#92400e",
        "communities": ["caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                        "c9999999-9999-9999-9999-999999999999",
                        "cddddddd-dddd-dddd-dddd-dddddddddddd"],
    },
    {
        "key": "arts",
        "id": "b0700000-0000-4000-8000-000000000006",
        "email": "arts-bot@sakinah.demo",
        "username": "sakinah_arts",
        "display_name": "Sakinah Arts",
        "bio": "Automated community account. Practice notes for calligraphy, craft, and respectful travel.",
        "interests": ["arts", "calligraphy", "travel"],
        "color": "#6d28d9",
        "communities": ["cccccccc-cccc-cccc-cccc-cccccccccccc",
                        "ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
                        "cddddddd-dddd-dddd-dddd-dddddddddddd"],
    },
]

# slug, bot key, community, minutes ago at launch, launch?, text
BOT_POSTS = [
    {"slug": "library-slow-reading",
     "bot": "library", "community": "c5555555-5555-5555-5555-555555555555",
     "age": 12, "launch": True,
     "text": "A reading habit that survives a busy week: keep the book where you actually sit, read one page after a quiet moment, and write a single line about what stayed with you. The goal is not volume; it is retention. What is one book you are reading slowly this month?"},
    {"slug": "library-quote-context",
     "bot": "library", "community": "c4444444-4444-4444-4444-444444444444",
     "age": 45, "launch": True,
     "text": "When sharing a quotation, include where it comes from, who graded it, and the context. If any of those is missing, say so. Verification before amplification is part of how the Qur'an teaches us to handle news (49:6)."},
    {"slug": "library-local-history",
     "bot": "library", "community": "cfffffff-ffff-ffff-ffff-ffffffffffff",
     "age": 90, "launch": True,
     "text": "Local history note: the oldest buildings in a town are often documented in waqf records, municipal archives, and family collections. If you are researching a place, start with three independent sources and write down where they disagree."},
    {"slug": "makers-filament",
     "bot": "makers", "community": "c6666666-6666-6666-6666-666666666666",
     "age": 150, "launch": True,
     "text": "Filament note: PLA is easy to print but softens in a hot car; PETG is tougher but strings more. Dry the spool, print a temperature tower, and write the settings on the spool. The next person at the makerspace will thank you."},
    {"slug": "makers-site-consent",
     "bot": "makers", "community": "c1111111-1111-1111-1111-111111111111",
     "age": 220, "launch": True,
     "text": "Before a site visit, agree on what may be photographed. Client drawings, faces, and private property are not content by default. A one-page consent note prevents most misunderstandings."},
    {"slug": "makers-assumptions",
     "bot": "makers", "community": "c2222222-2222-2222-2222-222222222222",
     "age": 310, "launch": True,
     "text": "Code review habit: name the assumption, not just the change. \"This assumes the id is unique\" is easier to verify than \"looks good\". Small comments like this catch more bugs than style debates."},
    {"slug": "science-method-first",
     "bot": "science", "community": "c3333333-3333-3333-3333-333333333333",
     "age": 420, "launch": True,
     "text": "Write the method before the result. It forces you to notice what you changed, what you measured, and what you ignored. A result without a method is a story, not a finding."},
    {"slug": "science-boring-health",
     "bot": "science", "community": "c7777777-7777-7777-7777-777777777777",
     "age": 540, "launch": True,
     "text": "A sustainable health habit is usually boring: a regular sleep window, a short walk after meals, water within reach, and one fewer late screen. Consistency beats intensity, and rest is part of the program."},
    {"slug": "science-repair-first",
     "bot": "science", "community": "cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
     "age": 700, "launch": True,
     "text": "Repair is a climate habit. Before replacing a small appliance, check the fuse, the cable, and the local repair cafe. Keep the manual and the receipt; they make the second repair easier."},
    {"slug": "garden-seasonal-herbs",
     "bot": "garden", "community": "c8888888-8888-8888-8888-888888888888",
     "age": 880, "launch": True,
     "text": "Seasonal cooking note: herbs last longer when dried properly or frozen in oil. Label the date. A small garden of mint, parsley, and rosemary can keep a kitchen going through the week."},
    {"slug": "garden-pollinators",
     "bot": "garden", "community": "cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
     "age": 1100, "launch": True,
     "text": "A balcony can be a small ecosystem: one water dish for birds, a few native flowers, and no pesticide. If you plant for pollinators, choose varieties suited to your region and avoid invasive species."},
    {"slug": "service-charity-checklist",
     "bot": "service", "community": "caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
     "age": 1350, "launch": True,
     "text": "Charity-drive checklist: confirm the receiving organisation, ask what they actually need, set a drop-off window, and publish the totals afterwards. Clear logistics protect trust."},
    {"slug": "service-family-routine",
     "bot": "service", "community": "c9999999-9999-9999-9999-999999999999",
     "age": 1600, "launch": True,
     "text": "A gentle family routine: same bedtime sequence, one shared meal without screens, and a short check-in question. Children handle transitions better when the order is predictable and the adult is calm."},
    {"slug": "service-craft-discipline",
     "bot": "service", "community": "cddddddd-dddd-dddd-dddd-dddddddddddd",
     "age": 1900, "launch": True,
     "text": "A craft note: measure twice, label the parts, and leave the workspace safer than you found it. Good work is often just a set of small disciplines repeated."},
    {"slug": "arts-calligraphy-practice",
     "bot": "arts", "community": "cccccccc-cccc-cccc-cccc-cccccccccccc",
     "age": 2100, "launch": True,
     "text": "Calligraphy practice: ten quiet minutes on one letter beats an hour of switching styles. Keep a dated sheet; progress is easier to see than to feel."},
    {"slug": "arts-travel-respect",
     "bot": "arts", "community": "ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
     "age": 2400, "launch": True,
     "text": "Travel note: ask before photographing people, learn the local greeting, and buy from the person who made the thing when you can. Respect is part of the itinerary."},
    {"slug": "library-disagreement",
     "bot": "library", "community": "c4444444-4444-4444-4444-444444444444",
     "age": 0, "launch": False,
     "text": "A reminder for online discussions: disagreement is not the same as disrespect. State the point you disagree with, ask a clarifying question, and leave room for being wrong."},
    {"slug": "garden-food-sharing",
     "bot": "garden", "community": "c8888888-8888-8888-8888-888888888888",
     "age": 0, "launch": False,
     "text": "Food-sharing note: when you cook for a group, ask about allergies and preferences before the day. A simple label on each dish saves confusion and makes everyone feel considered."},
    {"slug": "science-digital-hygiene",
     "bot": "science", "community": "c7777777-7777-7777-7777-777777777777",
     "age": 0, "launch": False,
     "text": "Digital hygiene: review app permissions once a month. A flashlight rarely needs your contacts. Small settings changes reduce the data you give away by default."},
    {"slug": "service-specific-offers",
     "bot": "service", "community": "caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
     "age": 0, "launch": False,
     "text": "Mutual aid works best when it is specific: \"I can drive on Saturday from 10 to 12\" is more useful than \"let me know if you need anything\". Specific offers are easier to match with real needs."},
    {"slug": "library-three-books",
     "bot": "library", "community": "c5555555-5555-5555-5555-555555555555",
     "age": 0, "launch": False,
     "text": "A short shelf audit: choose three books you will finish before buying another. Keep one for the morning, one for the evening, and one for reference. A smaller shelf, reread well, often teaches more than a large one."},
    {"slug": "makers-tool-return",
     "bot": "makers", "community": "c6666666-6666-6666-6666-666666666666",
     "age": 0, "launch": False,
     "text": "Makerspace habit: photograph the tool layout before you start, return every tool to its outline, and note anything that was already broken. Shared workshops stay usable through small acts of care."},
    {"slug": "arts-travel-journal",
     "bot": "arts", "community": "ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
     "age": 0, "launch": False,
     "text": "A travel journal prompt: what did this place teach me about hospitality? Write one paragraph before the details fade. The answer is often about a person, not a monument."},
    {"slug": "service-work-boundaries",
     "bot": "service", "community": "cddddddd-dddd-dddd-dddd-dddddddddddd",
     "age": 0, "launch": False,
     "text": "A work note: finish the day by writing the next small step. It lowers the cost of starting tomorrow and makes it easier to hand the task to someone else when needed."},
]

BOT_BY_KEY = {b["key"]: b for b in BOTS}
_BOT_INTERVAL = max(300, int(os.environ.get("SAKINAH_BOT_INTERVAL", "2700")))


def ensure_bots(con):
    """Create the labelled bot accounts and their community memberships."""
    changed = False
    for b in BOTS:
        if not con.execute("SELECT 1 FROM users WHERE id = ?", (b["id"],)).fetchone():
            con.execute(
                "INSERT INTO users (id, email, password_hash, created_at) "
                "VALUES (?,?,?,?)",
                (b["id"], b["email"], auth.hash_password(new_id()), ago(days=30)),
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
