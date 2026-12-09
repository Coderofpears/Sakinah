#!/usr/bin/env python3
"""Sakinah seed — community events + demo direct messages.

Ported from supabase/seed/04_events_messages.sql. Deterministic ids; event
times are in the future relative to "now" so the event banner always shows
upcoming sessions.
"""

from db import ago, ahead

# (id, community, title, description, location, days, hours, created_by)
EVENTS = [
    ("f1111111-1111-1111-1111-111111111111", "c4444444-4444-4444-4444-444444444444",
     "Seerah Study Circle — Weekly Gathering",
     "Context-first seerah study: one episode, one lesson, sources on the "
     "table. No fatwas — scholars for rulings.",
     "Online — link posted in the community", 2, 3,
     "44444444-4444-4444-4444-444444444444"),
    ("f2222222-2222-2222-2222-222222222222", "c5555555-5555-5555-5555-555555555555",
     "Reading Circle: What We Learned This Month",
     "Bring one book, one lesson, one question. Gentle disagreement welcome "
     "— adab first.",
     "Online — books & reading community", 5, 6,
     "55555555-5555-5555-5555-555555555555"),
    ("f3333333-3333-3333-3333-333333333333", "c3333333-3333-3333-3333-333333333333",
     "Tabayyun Workshop: Verify Before You Share",
     "Practical session on checking claims before spreading them — sources, "
     "chains, and when to hold.",
     "Online — science & learning community", 9, 4,
     "33333333-3333-3333-3333-333333333333"),
]

CONVERSATIONS = [
    ("a9111111-1111-1111-1111-111111111111",
     "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"),
    ("a9222222-2222-2222-2222-222222222222",
     "11111111-1111-1111-1111-111111111111", "33333333-3333-3333-3333-333333333333"),
]

# (id, conversation, sender, text, hours_ago)
MESSAGES = [
    ("b9111111-1111-1111-1111-111111111111", "a9111111-1111-1111-1111-111111111111",
     "22222222-2222-2222-2222-222222222222",
     "Assalamu alaikum Amina — the field notes community post is up. Consent "
     "was confirmed with everyone pictured. Jazakallahu khayran for the "
     "review.", 26),
    ("b9222222-2222-2222-2222-222222222222", "a9111111-1111-1111-1111-111111111111",
     "11111111-1111-1111-1111-111111111111",
     "Wa alaikumsalam Hassan — thank you for asking first. That is exactly "
     "the adab this platform is built on. The notes read beautifully.", 24),
    ("b9333333-3333-3333-3333-333333333333", "a9111111-1111-1111-1111-111111111111",
     "22222222-2222-2222-2222-222222222222",
     "The seerah circle this week would benefit from your citation etiquette "
     "post. Would you share it there?", 20),
    ("b9444444-4444-4444-4444-444444444444", "a9222222-2222-2222-2222-222222222222",
     "33333333-3333-3333-3333-333333333333",
     "Salaam! The bench test on the new printer filament is done — results "
     "in the makers community. Source photos included.", 8),
    ("b9555555-5555-5555-5555-555555555555", "a9222222-2222-2222-2222-222222222222",
     "11111111-1111-1111-1111-111111111111",
     "Wa alaikumsalam Zainab — beautiful work. Tabayyun well done: photos, "
     "numbers, and method all documented.", 7),
]


def insert_events(con):
    """Insert demo events. Idempotent."""
    have = con.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"]
    if have:
        return False
    for eid, community, title, desc, location, days, hours, creator in EVENTS:
        con.execute(
            "INSERT INTO events (id, community_id, title, description, location, "
            "starts_at, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (eid, community, title, desc, location, ahead(days=days, hours=hours),
             creator, ago(hours=30)),
        )
    con.commit()
    return True


def insert_messages(con):
    """Insert demo DM conversations + messages. Idempotent."""
    have = con.execute("SELECT COUNT(*) AS n FROM conversations").fetchone()["n"]
    if have:
        return False
    for cid, a, b in CONVERSATIONS:
        con.execute("INSERT INTO conversations (id, a, b, created_at) VALUES (?,?,?,?)",
                    (cid, a, b, ago(hours=27)))
    for mid, conv, sender, text, hours in MESSAGES:
        con.execute(
            "INSERT INTO messages (id, conversation_id, sender_id, text, created_at, "
            "read_at) VALUES (?,?,?,?,?,?)",
            (mid, conv, sender, text, ago(hours=hours), None),
        )
    con.commit()
    return True
