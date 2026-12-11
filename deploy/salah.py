#!/usr/bin/env python3
"""The Salah Reminders account.

The daily prayer rhythm is a normal part of the feed, so it is published by a
normal-looking account (`@salah`) instead of a card pinned above the feed.
The account speaks once near each window of the local day. It never states an
exact prayer time: those vary by place and season, so every post points people
to their local mosque or prayer app for the clock.
"""

from datetime import datetime, timezone

ACCOUNT_ID = "zz-salah-reminders"
USERNAME = "salah"
EMAIL = "salah@sakinah.invalid"
PASSWORD_HASH = "!service-account-no-login!"
DISPLAY_NAME = "Salah Reminders"
AVATAR_COLOR = "#0f766e"
BIO = ("Automated reminders for the five daily prayers. Times vary by "
       "location; your local mosque or prayer app has the exact times.")

NOTE = ("Times vary by location. Your local mosque or prayer app has the "
        "exact times for today.")

REMINDERS = (
    {"key": "fajr", "name": "Fajr", "window": "Dawn", "hour": 5,
     "note": "Begin the day with intention before the feed begins."},
    {"key": "dhuhr", "name": "Dhuhr", "window": "Midday", "hour": 12,
     "note": "Step away at the middle of the day. The scroll will wait."},
    {"key": "asr", "name": "Asr", "window": "Afternoon", "hour": 15,
     "note": "A pause in the afternoon resets more than it interrupts."},
    {"key": "maghrib", "name": "Maghrib", "window": "Sunset", "hour": 18,
     "note": "Put the phone down for a few minutes when the day closes."},
    {"key": "isha", "name": "Isha", "window": "Night", "hour": 20,
     "note": "End the day gently. Leave the feed unfinished if you need to."},
)


def _now_local(now=None):
    return (now or datetime.now(timezone.utc)).astimezone()


def feed_payload():
    """The legacy reminder object the read-only API still exposes.

    Kept for compatibility with early API clients; the visible product now
    uses the account's posts instead of a card at the top of the feed.
    """
    return {
        "title": "Salah reminders",
        "note": NOTE,
        "prayers": [{"key": p["key"], "name": p["name"],
                     "window": p["window"], "note": p["note"]}
                    for p in REMINDERS],
    }


def due_reminders(now=None):
    """Reminders whose window has begun in the server's local day."""
    local = _now_local(now)
    return [p for p in REMINDERS if local.hour >= p["hour"]]


def ensure_account(con):
    """Create the prayer account once. Its password is unloginable."""
    from db import now_iso

    if con.execute("SELECT 1 FROM profiles WHERE id = ?",
                   (ACCOUNT_ID,)).fetchone():
        return
    created = now_iso()
    con.execute(
        "INSERT OR IGNORE INTO users (id, email, password_hash, created_at) "
        "VALUES (?,?,?,?)",
        (ACCOUNT_ID, EMAIL, PASSWORD_HASH, created),
    )
    con.execute(
        "INSERT OR IGNORE INTO profiles (id, username, display_name, bio, "
        "interests, avatar_color, role, is_bot, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (ACCOUNT_ID, USERNAME, DISPLAY_NAME, BIO, '["knowledge", "health"]',
         AVATAR_COLOR, "member", 0, created),
    )
    con.commit()


def _post_id(day, key):
    return "salah-%s-%s" % (day, key)


def ensure(con, now=None):
    """Publish any reminder due today that is not in the table yet.

    Deterministic ids (`salah-YYYYMMDD-key`) make this idempotent across
    restarts. Posts appear through the day instead of landing as a burst.
    """
    ensure_account(con)
    local = _now_local(now)
    day = local.strftime("%Y%m%d")
    existing = {r["id"] for r in con.execute(
        "SELECT id FROM posts WHERE id LIKE ?", ("salah-%s-%%" % day,))}
    added = False
    for p in REMINDERS:
        if local.hour < p["hour"]:
            continue
        pid = _post_id(day, p["key"])
        if pid in existing:
            continue
        due = local.replace(hour=p["hour"], minute=0, second=0,
                            microsecond=0)
        text = "%s (%s) reminder: %s\n\n%s" % (
            p["name"], p["window"], p["note"], NOTE)
        cur = con.execute(
            "INSERT OR IGNORE INTO posts (id, author_id, type, text, audience, "
            "custom_to, recommend, community_id, moderation_state, "
            "moderation_note, ai_review, ai_models, ai_rationale, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, ACCOUNT_ID, "salah", text, "public", "[]", 1, None,
             "active", "", "", "", "",
             due.astimezone(timezone.utc).isoformat(timespec="seconds")),
        )
        if cur.rowcount:
            added = True
    if added:
        con.commit()
