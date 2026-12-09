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
    ("c7777777-7777-7777-7777-777777777777", "Health & Wellbeing", "🌿",
     "Sleep, movement, and sustainable habits. Not medical advice.", "public",
     "55555555-5555-5555-5555-555555555555"),
    ("c8888888-8888-8888-8888-888888888888", "Food & Garden", "🥬",
     "Seasonal cooking, growing, and sharing what works.", "public",
     "33333333-3333-3333-3333-333333333333"),
    ("c9999999-9999-9999-9999-999999999999", "Parenting & Family", "🏡",
     "Gentle routines, patience, and practical support.", "public",
     "55555555-5555-5555-5555-555555555555"),
    ("caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "Volunteering & Service", "🤝",
     "Local service, charity drives, and mutual aid.", "public",
     "55555555-5555-5555-5555-555555555555"),
    ("cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "Environment & Stewardship", "🌍",
     "Repair, less waste, and better everyday habits.", "public",
     "33333333-3333-3333-3333-333333333333"),
    ("cccccccc-cccc-cccc-cccc-cccccccccccc", "Arts & Calligraphy", "🖋️",
     "Craft, calligraphy, and visual arts with respect.", "public",
     "44444444-4444-4444-4444-444444444444"),
    ("cddddddd-dddd-dddd-dddd-dddddddddddd", "Work & Craft", "🛠️",
     "Careers, trades, and doing work well.", "public",
     "22222222-2222-2222-2222-222222222222"),
    ("ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", "Travel & Places", "🧭",
     "Respectful travel notes and local knowledge.", "public",
     "66666666-6666-6666-6666-666666666666"),
    ("cfffffff-ffff-ffff-ffff-ffffffffffff", "History & Heritage", "🏛️",
     "Local history, archives, and memory with context.", "public",
     "44444444-4444-4444-4444-444444444444"),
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
    ("c7777777-7777-7777-7777-777777777777", "11111111-1111-1111-1111-111111111111"),
    ("c7777777-7777-7777-7777-777777777777", "55555555-5555-5555-5555-555555555555"),
    ("c7777777-7777-7777-7777-777777777777", "66666666-6666-6666-6666-666666666666"),
    ("c8888888-8888-8888-8888-888888888888", "33333333-3333-3333-3333-333333333333"),
    ("c8888888-8888-8888-8888-888888888888", "55555555-5555-5555-5555-555555555555"),
    ("c8888888-8888-8888-8888-888888888888", "11111111-1111-1111-1111-111111111111"),
    ("c9999999-9999-9999-9999-999999999999", "55555555-5555-5555-5555-555555555555"),
    ("c9999999-9999-9999-9999-999999999999", "11111111-1111-1111-1111-111111111111"),
    ("c9999999-9999-9999-9999-999999999999", "44444444-4444-4444-4444-444444444444"),
    ("caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "55555555-5555-5555-5555-555555555555"),
    ("caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "11111111-1111-1111-1111-111111111111"),
    ("caaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "22222222-2222-2222-2222-222222222222"),
    ("cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "33333333-3333-3333-3333-333333333333"),
    ("cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "66666666-6666-6666-6666-666666666666"),
    ("cbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "11111111-1111-1111-1111-111111111111"),
    ("cccccccc-cccc-cccc-cccc-cccccccccccc", "44444444-4444-4444-4444-444444444444"),
    ("cccccccc-cccc-cccc-cccc-cccccccccccc", "33333333-3333-3333-3333-333333333333"),
    ("cccccccc-cccc-cccc-cccc-cccccccccccc", "55555555-5555-5555-5555-555555555555"),
    ("cddddddd-dddd-dddd-dddd-dddddddddddd", "22222222-2222-2222-2222-222222222222"),
    ("cddddddd-dddd-dddd-dddd-dddddddddddd", "66666666-6666-6666-6666-666666666666"),
    ("cddddddd-dddd-dddd-dddd-dddddddddddd", "11111111-1111-1111-1111-111111111111"),
    ("ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", "66666666-6666-6666-6666-666666666666"),
    ("ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", "44444444-4444-4444-4444-444444444444"),
    ("ceeeeeee-eeee-eeee-eeee-eeeeeeeeeeee", "22222222-2222-2222-2222-222222222222"),
    ("cfffffff-ffff-ffff-ffff-ffffffffffff", "44444444-4444-4444-4444-444444444444"),
    ("cfffffff-ffff-ffff-ffff-ffffffffffff", "33333333-3333-3333-3333-333333333333"),
    ("cfffffff-ffff-ffff-ffff-ffffffffffff", "22222222-2222-2222-2222-222222222222"),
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


def ensure_communities(con):
    """Backfill new communities and memberships on an existing database.

    Safe to run on every start: INSERT OR IGNORE keeps counts stable and never
    touches user-created communities or memberships.
    """
    changed = False
    for cid, name, icon, desc, visibility, owner in COMMUNITIES:
        cur = con.execute(
            "INSERT OR IGNORE INTO communities (id, name, icon, description, "
            "visibility, owner_id, created_at) VALUES (?,?,?,?,?,?,?)",
            (cid, name, icon, desc, visibility, owner, ago(hours=680)),
        )
        changed = changed or cur.rowcount > 0
    for cid, uid in COMMUNITY_MEMBERS:
        cur = con.execute(
            "INSERT OR IGNORE INTO community_members (community_id, user_id, "
            "created_at) VALUES (?,?,?)", (cid, uid, ago(hours=670)),
        )
        changed = changed or cur.rowcount > 0
    if changed:
        con.commit()
    return changed
