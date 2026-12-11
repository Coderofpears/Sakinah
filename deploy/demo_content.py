#!/usr/bin/env python3
"""Hackathon judge demo accounts + real demo content, via the normal API.

Ensures the four demo members (**Demo Human 1**..**4**) exist with the judge
logins shown on the sign-in dialog, then gives each a couple of posts and a
short — created through ``api.handle`` so deterministic moderation and the AI
reviewer see them exactly like member content. Everything here is idempotent:
accounts are found/updated by username, and a post/short/comment is skipped
when the same author already has identical text. Safe to re-run.

Run from the app directory (uses ``SAKINAH_DB`` or ``data/sakinah.db``):

    python3 demo_content.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import api
import auth
import db

ACCOUNTS = [
    dict(username="amina", display_name="Demo Human 1",
         email="amina@sakinah.demo", password="sakinah-judge-1",
         color="#14532d",
         bio="Demo member for hackathon judges. Posts are real and moderated like everything else.",
         interests=["knowledge", "books", "repair"]),
    dict(username="zainab", display_name="Demo Human 2",
         email="zainab@sakinah.demo", password="sakinah-judge-2",
         color="#0f766e",
         bio="Demo member for hackathon judges. Posts are real and moderated like everything else.",
         interests=["walking", "gardens", "translation"]),
    dict(username="aisha", display_name="Demo Human 3",
         email="aisha@sakinah.demo", password="sakinah-judge-3",
         color="#9a6a1f",
         bio="Demo member for hackathon judges. Posts are real and moderated like everything else.",
         interests=["making", "3d printing", "reading"]),
    dict(username="fatima", display_name="Demo Human 4",
         email="fatima@sakinah.demo", password="sakinah-judge-4",
         color="#5b4a8a",
         bio="Demo member for hackathon judges. Posts are real and moderated like everything else.",
         interests=["gardening", "book clubs", "community"]),
]

# (username, community name or None, text)
POSTS = [
    ("amina", "Repair Cafe",
     "Brought a dead table lamp to the repair café today and left with it "
     "working — plus a short lesson in rewiring a plug. Small thing, but it "
     "beats throwing it away."),
    ("amina", "Allotments",
     "First courgettes are in. Trading seedlings at the gate on Saturday if "
     "anyone is overrun — bring a spare pot and take something home."),
    ("zainab", None,
     "Trying the twenty-minute walk after lunch instead of scrolling. The "
     "bench by the pond is doing most of the work, honestly."),
    ("zainab", "Translation Notes",
     "Working through a page of Arabic-English notes this week. The hard part "
     "is not the words; it is finding the right register for each sentence."),
    ("aisha", "3D Printers",
     "Printed a cable tidy that finally fits the desk corner. Happy to share "
     "the file if anyone else has the same tangle."),
    ("aisha", None,
     "Slow morning, strong tea, one chapter finished. Some days the to-do "
     "list can wait for the second cup."),
    ("fatima", "Allotments",
     "Herb swap at the community garden: mint for thyme, and a cutting of "
     "rosemary that survived the bus ride home against the odds."),
    ("fatima", None,
     "Book club pick this month is short essays. Easy to finish, easier to "
     "talk about — bring one passage you keep rereading."),
]

# (username, palette, text)
SHORTS = [
    ("amina", 3, "Fixed the lamp, kept the shade. Some things are worth repairing slowly."),
    ("zainab", 11, "Twenty minutes of walking beats twenty minutes of scrolling. Every single time."),
    ("aisha", 17, "A cable tidy, a finished print, and a desk that finally makes sense."),
    ("fatima", 23, "Mint for thyme. Rosemary survived the bus. Small trades, good day."),
]

# (commenter username, short author username, text)
COMMENTS = [
    ("zainab", "amina", "The lamp lives. Respect for rewiring it yourself."),
    ("aisha", "fatima", "Rosemary on the bus is commitment. Well done."),
]


def ensure_account(con, spec):
    """Create the member if missing; otherwise refresh login + profile."""
    row = con.execute("SELECT id FROM profiles WHERE username = ?",
                      (spec["username"],)).fetchone()
    pw = auth.hash_password(spec["password"])
    interests = json.dumps(spec["interests"], ensure_ascii=False)
    if row:
        uid = row["id"]
        con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (pw, uid))
        con.execute(
            "UPDATE profiles SET display_name = ?, bio = ?, interests = ?, "
            "avatar_color = ? WHERE id = ?",
            (spec["display_name"], spec["bio"], interests, spec["color"], uid))
        con.commit()
        return uid
    uid = db.new_id()
    con.execute(
        "INSERT INTO users (id, email, password_hash, created_at) "
        "VALUES (?,?,?,?)",
        (uid, spec["email"], pw, db.now_iso()))
    con.execute(
        "INSERT INTO profiles (id, username, display_name, bio, interests, "
        "avatar_color, default_audience, role, is_bot, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,0,?)",
        (uid, spec["username"], spec["display_name"], spec["bio"], interests,
         spec["color"], "public", "member", db.now_iso()))
    con.commit()
    return uid


def community_id(con, name):
    if not name:
        return None
    row = con.execute("SELECT id FROM communities WHERE name = ?",
                      (name,)).fetchone()
    return row["id"] if row else None


def join_if_absent(con, uid, cid):
    if not cid:
        return
    if con.execute("SELECT 1 FROM community_members WHERE community_id = ? "
                   "AND user_id = ?", (cid, uid)).fetchone():
        return
    code, _ = api.handle("join", {"community_id": cid}, uid, con)
    print("  join %-10s -> %d" % (cid, code))


def ensure_post(con, uid, text, cid):
    if con.execute("SELECT 1 FROM posts WHERE author_id = ? AND text = ?",
                   (uid, text)).fetchone():
        print("  post exists, skip")
        return
    code, payload = api.handle(
        "post", {"text": text, "audience": "public", "community_id": cid},
        uid, con)
    print("  post -> %d %s" % (code, payload.get("decision", payload.get("error", ""))))


def ensure_short(con, uid, text, palette):
    row = con.execute("SELECT id FROM shorts WHERE author_id = ? AND text = ?",
                      (uid, text)).fetchone()
    if row:
        print("  short exists, skip")
        return row["id"]
    code, payload = api.handle(
        "short-post", {"text": text, "palette": palette, "audience": "public"},
        uid, con)
    print("  short -> %d" % code)
    short = payload.get("short") or {}
    return short.get("id")


def ensure_comment(con, uid, short_id, text):
    if not short_id:
        return
    if con.execute("SELECT 1 FROM short_comments WHERE author_id = ? "
                   "AND short_id = ? AND text = ?",
                   (uid, short_id, text)).fetchone():
        print("  comment exists, skip")
        return
    code, payload = api.handle(
        "short-comment", {"short_id": short_id, "text": text}, uid, con)
    print("  comment -> %d %s" % (code, payload.get("decision", "")))


def main():
    db.init()
    con = db.connect()
    try:
        ids = {}
        for spec in ACCOUNTS:
            ids[spec["username"]] = ensure_account(con, spec)
            print("%s @%s ready (%s)" % (spec["display_name"], spec["username"],
                                         spec["email"]))

        for username, comm_name, text in POSTS:
            print("%s post (%s):" % (username, comm_name or "no community"))
            cid = community_id(con, comm_name)
            join_if_absent(con, ids[username], cid)
            ensure_post(con, ids[username], text, cid)

        short_ids = {}
        palettes = {u: p for u, p, _t in SHORTS}
        for username, palette, text in SHORTS:
            print("%s short:" % username)
            short_ids[username] = ensure_short(con, ids[username], text, palette)

        for commenter, author, text in COMMENTS:
            print("%s comments on %s's short:" % (commenter, author))
            ensure_comment(con, ids[commenter], short_ids.get(author), text)

        print("demo content ensured for:", ", ".join(sorted(ids)))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
