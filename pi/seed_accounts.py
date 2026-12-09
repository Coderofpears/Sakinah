#!/usr/bin/env python3
"""Sakinah seed — accounts, profiles, social graph, communities.

Ported from supabase/seed/01_accounts.sql + 02_content.sql (graph part).
Deterministic ids; timestamps are relative to "now".
"""

from db import ago, jdump, now_iso

# Demo password for ALL accounts (same as the old Supabase demo).
DEMO_PASSWORD = "sakinah-demo"

ACCOUNTS = [
    # (user_id, email, username, display_name, bio, interests, color, role)
    ("11111111-1111-1111-1111-111111111111", "amina@sakinah.demo", "amina",
     "Amina Yusuf", "Learning in public. Knowledge with sources, gentle speech.",
     ["knowledge", "engineering", "books"], "#14532d", "member"),
    ("22222222-2222-2222-2222-222222222222", "hassan@sakinah.demo", "hassan",
     "Hassan Rahman", "Bridge engineer. Field notes with consent. Moderator of Sakinah demo.",
     ["engineering", "infrastructure"], "#166534", "moderator"),
    ("33333333-3333-3333-3333-333333333333", "zainab@sakinah.demo", "zainab",
     "Zainab Ali", "Maker. 3D printing, books, and bench tests.",
     ["3dp", "books", "science"], "#0f766e", "member"),
    ("44444444-4444-4444-4444-444444444444", "aisha@sakinah.demo", "aisha",
     "Aisha Noor", "Seerah study circle organizer. Context, not trivia.",
     ["knowledge", "history"], "#15803d", "member"),
    ("55555555-5555-5555-5555-555555555555", "fatima@sakinah.demo", "fatima",
     "Fatima Zahra", "Charity drive volunteer. Books and community.",
     ["books", "knowledge"], "#115e59", "member"),
    ("66666666-6666-6666-6666-666666666666", "omar@sakinah.demo", "omar",
     "Omar Faruk", "Science enthusiast. Learning tabayyun the hard way.",
     ["science", "programming"], "#1e6b52", "member"),
]

CONNECTIONS = [
    ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"),
    ("11111111-1111-1111-1111-111111111111", "33333333-3333-3333-3333-333333333333"),
    ("11111111-1111-1111-1111-111111111111", "44444444-4444-4444-4444-444444444444"),
    ("22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"),
]

FOLLOWS = [
    ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"),
    ("11111111-1111-1111-1111-111111111111", "33333333-3333-3333-3333-333333333333"),
    ("55555555-5555-5555-5555-555555555555", "11111111-1111-1111-1111-111111111111"),
    ("66666666-6666-6666-6666-666666666666", "22222222-2222-2222-2222-222222222222"),
]

COMMUNITIES = [
    ("c1111111-1111-1111-1111-111111111111", "Engineering & Infrastructure", "🏗️",
     "Bridges, sites, and consent-respecting field notes.", "public",
     "22222222-2222-2222-2222-222222222222"),
    ("c2222222-2222-2222-2222-222222222222", "Programming & Code", "💻",
     "Code, tutorials, and citation etiquette.", "public",
     "11111111-1111-1111-1111-111111111111"),
    ("c3333333-3333-3333-3333-333333333333", "Science & Learning", "🔬",
     "Questions, experiments, and verified findings.", "public",
     "33333333-3333-3333-3333-333333333333"),
    ("c4444444-4444-4444-4444-444444444444", "Islamic Knowledge", "📖",
     "Seerah, fiqh basics, and sourced discussion. No fatwas — scholars for rulings.", "public",
     "44444444-4444-4444-4444-444444444444"),
    ("c5555555-5555-5555-5555-555555555555", "Books & Reading", "📚",
     "What we read, what we learned, with sources.", "public",
     "55555555-5555-5555-5555-555555555555"),
    ("c6666666-6666-6666-6666-666666666666", "3D Printing & Makers", "🖨️",
     "Bench tests, printers, and makerspace projects.", "public",
     "33333333-3333-3333-3333-333333333333"),
]

COMMUNITY_MEMBERS = [
    ("c1111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"),
    ("c2222222-2222-2222-2222-222222222222", "11111111-1111-1111-1111-111111111111"),
    ("c2222222-2222-2222-2222-222222222222", "66666666-6666-6666-6666-666666666666"),
    ("c3333333-3333-3333-3333-333333333333", "22222222-2222-2222-2222-222222222222"),
    ("c3333333-3333-3333-3333-333333333333", "66666666-6666-6666-6666-666666666666"),
    ("c4444444-4444-4444-4444-444444444444", "11111111-1111-1111-1111-111111111111"),
    ("c4444444-4444-4444-4444-444444444444", "44444444-4444-4444-4444-444444444444"),
    ("c4444444-4444-4444-4444-444444444444", "55555555-5555-5555-5555-555555555555"),
    ("c5555555-5555-5555-5555-555555555555", "11111111-1111-1111-1111-111111111111"),
    ("c5555555-5555-5555-5555-555555555555", "33333333-3333-3333-3333-333333333333"),
    ("c5555555-5555-5555-5555-555555555555", "55555555-5555-5555-5555-555555555555"),
    ("c6666666-6666-6666-6666-666666666666", "11111111-1111-1111-1111-111111111111"),
    ("c6666666-6666-6666-6666-666666666666", "33333333-3333-3333-3333-333333333333"),
]


def insert_accounts(con, hash_password):
    """Insert demo users + profiles + graph + communities. Idempotent."""
    have = con.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if have:
        return False

    for uid, email, username, name, bio, interests, color, role in ACCOUNTS:
        con.execute(
            "INSERT INTO users (id, email, password_hash, created_at) VALUES (?,?,?,?)",
            (uid, email, hash_password(DEMO_PASSWORD), ago(hours=720)),
        )
        con.execute(
            "INSERT INTO profiles (id, username, display_name, bio, interests, "
            "avatar_color, role, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (uid, username, name, bio, jdump(interests), color, role, ago(hours=720)),
        )

    for a, b in CONNECTIONS:
        con.execute("INSERT INTO connections (a, b, created_at) VALUES (?,?,?)",
                    (a, b, ago(hours=700)))
        con.execute("INSERT INTO connections (a, b, created_at) VALUES (?,?,?)",
                    (b, a, ago(hours=700)))

    for follower, followee in FOLLOWS:
        con.execute("INSERT INTO follows (follower_id, followee_id, created_at) VALUES (?,?,?)",
                    (follower, followee, ago(hours=690)))

    for cid, name, icon, desc, visibility, owner in COMMUNITIES:
        con.execute(
            "INSERT INTO communities (id, name, icon, description, visibility, owner_id, "
            "created_at) VALUES (?,?,?,?,?,?,?)",
            (cid, name, icon, desc, visibility, owner, ago(hours=680)),
        )

    for cid, uid in COMMUNITY_MEMBERS:
        con.execute("INSERT INTO community_members (community_id, user_id, created_at) "
                    "VALUES (?,?,?)", (cid, uid, ago(hours=670)))

    con.commit()
    return True
