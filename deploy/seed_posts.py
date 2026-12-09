#!/usr/bin/env python3
"""Sakinah seed — posts, likes, comments, bookmarks.

Ported from supabase/seed/02_content.sql (content part). Deterministic ids;
timestamps relative to "now". The restricted/held/removed posts exist so the
moderation UI, audience rules, and feed math have something real to show.
"""

from db import ago

# (id, author, text, audience, community, state, note, hours_ago)
POSTS = [
    ("a1111111-1111-1111-1111-111111111111", "11111111-1111-1111-1111-111111111111",
     "Learned today that tabayyun (Qur'an 49:6) means verifying news before "
     "sharing it. A great reminder for all of us before hitting share.",
     "public", "c4444444-4444-4444-4444-444444444444", "active", "", 3),
    ("a2222222-2222-2222-2222-222222222222", "22222222-2222-2222-2222-222222222222",
     "Field note: post-tensioned bridge inspection walkthrough. Photos are "
     "public, but the client drawings stay connections-only out of respect "
     "for the project agreement.",
     "public", "c1111111-1111-1111-1111-111111111111", "active", "", 6),
    ("a3333333-3333-3333-3333-333333333333", "33333333-3333-3333-3333-333333333333",
     "Bench test Friday in the makerspace: comparing PETG vs PLA for outdoor "
     "brackets. Bring your own samples if you have them — the settings sheet "
     "will be shared in-community afterwards.",
     "public", "c6666666-6666-6666-6666-666666666666", "active", "", 8),
    ("a4444444-4444-4444-4444-444444444444", "44444444-4444-4444-4444-444444444444",
     "Study circle update: the Seerah chronology session moved to Sunday "
     "after Asr. Newcomers welcome — we start with context, not trivia. The "
     "sources list is pinned in the community info.",
     "public", "c4444444-4444-4444-4444-444444444444", "active", "", 10),
    ("a5555555-5555-5555-5555-555555555555", "66666666-6666-6666-6666-666666666666",
     "Even his laziness is legendary — everyone knows about it. Can you "
     "believe he skipped the project again?",
     "public", None, "restricted",
     "Removed from recommendation feeds. Still visible to its audience. "
     "You can appeal.", 12),
    ("a6666666-6666-6666-6666-666666666666", "66666666-6666-6666-6666-666666666666",
     "He told me about you yesterday — don't tell him I said this. Between "
     "us, the whole group is upset with him.",
     "public", None, "held",
     "Held for review (tabayyun: low confidence or ruling-style content). "
     "Distribution paused.", 14),
    ("a7777777-7777-7777-7777-777777777777", "55555555-5555-5555-5555-555555555555",
     "Share before it gets deleted! Shocking news — even his sources are "
     "fake, everyone knows about it. Must share to 10 people.",
     "public", None, "restricted",
     "Removed from recommendation feeds. Still visible to its audience. "
     "You can appeal.", 16),
    ("a8888888-8888-8888-8888-888888888888", "66666666-6666-6666-6666-666666666666",
     "Her husband's laziness is terrible. Can you believe what he does at home?",
     "connections", None, "restricted",
     "Removed from recommendation feeds. Still visible to its audience. "
     "You can appeal.", 18),
    ("a9999999-9999-9999-9999-999999999999", "55555555-5555-5555-5555-555555555555",
     "Personal notes: planning the charity drive this weekend. Collecting "
     "boxes at the mosque after Jummah.",
     "onlyme", None, "active", "", 20),
    ("ab111111-1111-1111-1111-111111111111", "33333333-3333-3333-3333-333333333333",
     "Finished 'The Arithmetic of the Soul' — here's what I learned about "
     "wasatiyyah (the moderate stance). Sources cited in the thread.",
     "public", "c5555555-5555-5555-5555-555555555555", "active", "", 22),
    ("ac111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
     "To clarify the earlier point: the sources list is pinned in the "
     "community info. Respectfully, let's assume good intent and continue.",
     "public", "c1111111-1111-1111-1111-111111111111", "active", "", 26),
    ("ad111111-1111-1111-1111-111111111111", "44444444-4444-4444-4444-444444444444",
     "A friend asked me to share this: it is haram to vote, the ruling is "
     "clear. Sharing as received.",
     "public", "c4444444-4444-4444-4444-444444444444", "held",
     "Held for review (tabayyun: low confidence or ruling-style content). "
     "Distribution paused.", 28),
    ("ae111111-1111-1111-1111-111111111111", "66666666-6666-6666-6666-666666666666",
     "He lives at 42 Oak Street, apartment 3B. Even his laziness is "
     "legendary — come visit him if you want.",
     "public", "c3333333-3333-3333-3333-333333333333", "held",
     "Held for review (tabayyun: low confidence or ruling-style content). "
     "Distribution paused.", 30),
    ("af111111-1111-1111-1111-111111111111", "66666666-6666-6666-6666-666666666666",
     "He should die for what he said — kill him now. Everyone knows about "
     "his laziness, this must end with violence.",
     "public", None, "removed",
     "Removed (severe harm signal). You can appeal — a human decides.", 32),
    ("b1111111-1111-1111-1111-111111111111", "11111111-1111-1111-1111-111111111111",
     "Tutorial: how to cite a hadith properly (collection, number, grade). "
     "Here's what worked for me — sources make knowledge trustworthy.",
     "public", "c2222222-2222-2222-2222-222222222222", "active", "", 36),
    ("b2222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333",
     "Sorry for earlier — I was wrong and I apologize. Let's assume good "
     "intent and make amends this weekend.",
     "connections", None, "active", "", 40),
    ("b3333333-3333-3333-3333-333333333333", "11111111-1111-1111-1111-111111111111",
     "Learned today how tabayyun works — always verify before sharing. "
     "Source: Qur'an 49:6",
     "public", None, "active", "", 1),
]

LIKES = [
    ("a1111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"),
    ("a1111111-1111-1111-1111-111111111111", "44444444-4444-4444-4444-444444444444"),
    ("a1111111-1111-1111-1111-111111111111", "55555555-5555-5555-5555-555555555555"),
    ("a3333333-3333-3333-3333-333333333333", "11111111-1111-1111-1111-111111111111"),
    ("a4444444-4444-4444-4444-444444444444", "11111111-1111-1111-1111-111111111111"),
    ("a4444444-4444-4444-4444-444444444444", "55555555-5555-5555-5555-555555555555"),
]

COMMENTS = [
    ("f1111111-1111-1111-1111-111111111111", "a1111111-1111-1111-1111-111111111111",
     "44444444-4444-4444-4444-444444444444",
     "Tabayyun is such a underrated principle. Jazakallahu khayran for the "
     "reminder.", 2),
    ("f2222222-2222-2222-2222-222222222222", "a3333333-3333-3333-3333-333333333333",
     "11111111-1111-1111-1111-111111111111",
     "I will bring the heat-deflection samples from last month.", 7),
    ("f3333333-3333-3333-3333-333333333333", "a4444444-4444-4444-4444-444444444444",
     "55555555-5555-5555-5555-555555555555",
     "Context-first is the way. See you Sunday after Asr.", 9),
    ("f4444444-4444-4444-4444-444444444444", "b1111111-1111-1111-1111-111111111111",
     "33333333-3333-3333-3333-333333333333",
     "The grading note is gold. Bookmarking this.", 35),
]

BOOKMARKS = [
    ("a4444444-4444-4444-4444-444444444444", "11111111-1111-1111-1111-111111111111"),
    ("b1111111-1111-1111-1111-111111111111", "33333333-3333-3333-3333-333333333333"),
]


def insert_posts(con):
    """Insert demo posts + interactions. Idempotent."""
    have = con.execute("SELECT COUNT(*) AS n FROM posts").fetchone()["n"]
    if have:
        return False

    for pid, author, text, audience, community, state, note, hours in POSTS:
        con.execute(
            "INSERT INTO posts (id, author_id, type, text, audience, custom_to, "
            "recommend, community_id, moderation_state, moderation_note, "
            "ai_review, ai_models, ai_rationale, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, author, "post", text, audience, "[]", 1, community, state, note,
             "", "", "", ago(hours=hours)),
        )

    for post_id, user_id in LIKES:
        con.execute("INSERT INTO likes (post_id, user_id, created_at) VALUES (?,?,?)",
                    (post_id, user_id, ago(hours=30)))

    for cid, post_id, author, text, hours in COMMENTS:
        con.execute("INSERT INTO comments (id, post_id, author_id, text, parent_id, "
                    "created_at) VALUES (?,?,?,?,?,?)",
                    (cid, post_id, author, text, None, ago(hours=hours)))

    for post_id, user_id in BOOKMARKS:
        con.execute("INSERT INTO bookmarks (post_id, user_id, created_at) VALUES (?,?,?)",
                    (post_id, user_id, ago(hours=25)))

    con.commit()
    return True
