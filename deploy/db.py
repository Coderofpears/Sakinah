#!/usr/bin/env python3
"""Sakinah database layer — SQLite on the Pi (stdlib sqlite3 only).

The whole product runs on the Raspberry Pi: this module owns the schema,
the connection handling, and the small query helpers the API layer uses.
No Supabase, no external database.

Conventions:
  * ids are text (uuid4 hex for new rows, deterministic ids for the seed)
  * timestamps are ISO-8601 UTC strings with a +00:00 offset, so the browser
    can parse them with `new Date(...)`
  * list-ish columns (interests, sources, signals, custom_to) are JSON text
"""

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("SAKINAH_DATA_DIR", os.path.join(HERE, "data"))
DB_PATH = os.environ.get("SAKINAH_DB", os.path.join(DATA_DIR, "sakinah.db"))

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id            TEXT PRIMARY KEY,
  email         TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS profiles (
  id           TEXT PRIMARY KEY REFERENCES users(id),
  username     TEXT UNIQUE NOT NULL,
  display_name TEXT NOT NULL,
  bio          TEXT NOT NULL DEFAULT '',
  interests    TEXT NOT NULL DEFAULT '[]',
  avatar_color TEXT NOT NULL DEFAULT '#14532d',
  default_audience TEXT NOT NULL DEFAULT 'public',
  role         TEXT NOT NULL DEFAULT 'member',
  is_bot       INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS connections (
  a TEXT NOT NULL,
  b TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (a, b)
);
CREATE TABLE IF NOT EXISTS follows (
  follower_id TEXT NOT NULL,
  followee_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (follower_id, followee_id)
);
CREATE TABLE IF NOT EXISTS communities (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  icon        TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  visibility  TEXT NOT NULL DEFAULT 'public',
  owner_id    TEXT,
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS community_members (
  community_id TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  PRIMARY KEY (community_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_community_members_user ON community_members(user_id);
CREATE TABLE IF NOT EXISTS posts (
  id               TEXT PRIMARY KEY,
  author_id        TEXT NOT NULL REFERENCES profiles(id),
  type             TEXT NOT NULL DEFAULT 'post',
  text             TEXT NOT NULL,
  audience         TEXT NOT NULL DEFAULT 'public',
  custom_to        TEXT NOT NULL DEFAULT '[]',
  recommend        INTEGER NOT NULL DEFAULT 1,
  media_url        TEXT NOT NULL DEFAULT '',
  community_id     TEXT,
  moderation_state TEXT NOT NULL DEFAULT 'active',
  moderation_note  TEXT NOT NULL DEFAULT '',
  ai_review        TEXT NOT NULL DEFAULT '',
  ai_models        TEXT NOT NULL DEFAULT '',
  ai_rationale     TEXT NOT NULL DEFAULT '',
  created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_posts_author ON posts(author_id);
CREATE INDEX IF NOT EXISTS ix_posts_community ON posts(community_id);
CREATE INDEX IF NOT EXISTS ix_posts_created ON posts(created_at);
CREATE INDEX IF NOT EXISTS ix_posts_state_created ON posts(moderation_state, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_posts_audience_state ON posts(audience, moderation_state);
CREATE TABLE IF NOT EXISTS likes (
  post_id    TEXT NOT NULL,
  user_id    TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (post_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_likes_user ON likes(user_id);
CREATE TABLE IF NOT EXISTS comments (
  id         TEXT PRIMARY KEY,
  post_id    TEXT NOT NULL,
  author_id  TEXT NOT NULL,
  text       TEXT NOT NULL,
  parent_id  TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_comments_post ON comments(post_id);
CREATE INDEX IF NOT EXISTS ix_comments_author ON comments(author_id);
CREATE TABLE IF NOT EXISTS bookmarks (
  post_id    TEXT NOT NULL,
  user_id    TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (post_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_bookmarks_user ON bookmarks(user_id);
CREATE TABLE IF NOT EXISTS moderation_cases (
  id              TEXT PRIMARY KEY,
  post_id         TEXT NOT NULL,
  reporter_id     TEXT,
  reason          TEXT NOT NULL DEFAULT '',
  signals         TEXT NOT NULL DEFAULT '[]',
  harm            REAL,
  benefit         REAL,
  net             REAL,
  confidence      REAL,
  decision        TEXT NOT NULL DEFAULT 'hold',
  status          TEXT NOT NULL DEFAULT 'queued',
  resolution_note TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL,
  resolved_at     TEXT
);
CREATE INDEX IF NOT EXISTS ix_cases_post ON moderation_cases(post_id);
CREATE INDEX IF NOT EXISTS ix_cases_status ON moderation_cases(status);
CREATE TABLE IF NOT EXISTS appeals (
  id            TEXT PRIMARY KEY,
  case_id       TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  text          TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'pending',
  decision_note TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  decided_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_appeals_user ON appeals(user_id);
CREATE INDEX IF NOT EXISTS ix_appeals_status ON appeals(status);
CREATE TABLE IF NOT EXISTS moderation_audit (
  id         TEXT PRIMARY KEY,
  case_id    TEXT,
  actor      TEXT NOT NULL,
  action     TEXT NOT NULL,
  detail     TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id           TEXT PRIMARY KEY,
  community_id TEXT,
  title        TEXT NOT NULL,
  description  TEXT NOT NULL DEFAULT '',
  location     TEXT NOT NULL DEFAULT '',
  starts_at    TEXT NOT NULL,
  created_by   TEXT,
  created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_starts ON events(starts_at);
CREATE TABLE IF NOT EXISTS knowledge_entries (
  id         TEXT PRIMARY KEY,
  question   TEXT NOT NULL,
  answer     TEXT NOT NULL,
  category   TEXT NOT NULL DEFAULT 'knowledge',
  sources    TEXT NOT NULL DEFAULT '[]',
  verified   INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
  id         TEXT PRIMARY KEY,
  a          TEXT NOT NULL,
  b          TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conversations_a ON conversations(a);
CREATE INDEX IF NOT EXISTS ix_conversations_b ON conversations(b);
CREATE TABLE IF NOT EXISTS messages (
  id              TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL,
  sender_id       TEXT NOT NULL,
  text            TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  read_at         TEXT
);
CREATE INDEX IF NOT EXISTS ix_messages_conv ON messages(conversation_id);
CREATE INDEX IF NOT EXISTS ix_messages_conv_created ON messages(conversation_id, created_at);

/* Paid API placeholder: keys are stored only as SHA-256 hashes. */
CREATE TABLE IF NOT EXISTS api_keys (
  id           TEXT PRIMARY KEY,
  name         TEXT NOT NULL DEFAULT '',
  key_hash     TEXT UNIQUE NOT NULL,
  plan         TEXT NOT NULL DEFAULT 'starter',
  active       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL,
  last_used_at TEXT
);
CREATE TABLE IF NOT EXISTS api_requests (
  id         TEXT PRIMARY KEY,
  email      TEXT NOT NULL,
  use_case   TEXT NOT NULL DEFAULT '',
  plan       TEXT NOT NULL DEFAULT 'starter',
  user_id    TEXT,
  status     TEXT NOT NULL DEFAULT 'new',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_api_requests_email ON api_requests(email, created_at DESC);

/* Ingest: write-only keys for the curated-content pipeline (hashed), and an
   idempotency log so re-uploading the same scrape never duplicates rows. */
CREATE TABLE IF NOT EXISTS ingest_keys (
  id           TEXT PRIMARY KEY,
  name         TEXT NOT NULL DEFAULT '',
  key_hash     TEXT UNIQUE NOT NULL,
  active       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL,
  last_used_at TEXT
);
CREATE TABLE IF NOT EXISTS ingest_items (
  external_id     TEXT PRIMARY KEY,
  origin_platform TEXT NOT NULL DEFAULT '',
  kind            TEXT NOT NULL DEFAULT 'post',
  ref_id          TEXT NOT NULL,
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ingest_items_ref ON ingest_items(ref_id);

/* Bot bookkeeping: one row per curated bot item that has been published. */
CREATE TABLE IF NOT EXISTS bot_log (
  slug      TEXT PRIMARY KEY,
  post_id   TEXT NOT NULL,
  posted_at TEXT NOT NULL
);

/* Shorts: short-form vertical content, kept in its own table so the feed
   queries never have to filter a second content type out. Members author
   these; the viewer pages them two dozen at a time and then stops. */
CREATE TABLE IF NOT EXISTS shorts (
  id               TEXT PRIMARY KEY,
  author_id        TEXT NOT NULL REFERENCES profiles(id),
  text             TEXT NOT NULL,
  palette          INTEGER NOT NULL DEFAULT 0,
  audience         TEXT NOT NULL DEFAULT 'public',
  moderation_state TEXT NOT NULL DEFAULT 'active',
  moderation_note  TEXT NOT NULL DEFAULT '',
  views            INTEGER NOT NULL DEFAULT 0,
  created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_shorts_created ON shorts(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_shorts_state_created ON shorts(moderation_state, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_shorts_author ON shorts(author_id);
CREATE TABLE IF NOT EXISTS short_likes (
  short_id   TEXT NOT NULL,
  user_id    TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (short_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_short_likes_user ON short_likes(user_id);
CREATE INDEX IF NOT EXISTS ix_short_likes_short ON short_likes(short_id);

/* Moderated replies on a short. The deterministic scanner runs before the
   row is stored: active comments are visible, held/restricted/removed ones
   are not. Keeping this separate from post comments means a short can never
   leak a reply into the forum or the feed. */
CREATE TABLE IF NOT EXISTS short_comments (
  id               TEXT PRIMARY KEY,
  short_id         TEXT NOT NULL,
  author_id        TEXT NOT NULL,
  text             TEXT NOT NULL,
  moderation_state TEXT NOT NULL DEFAULT 'active',
  moderation_note  TEXT NOT NULL DEFAULT '',
  created_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_short_comments_short
  ON short_comments(short_id, moderation_state, created_at);
CREATE INDEX IF NOT EXISTS ix_short_comments_author
  ON short_comments(author_id);
"""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def ago(hours=0, days=0, minutes=0):
    """ISO timestamp in the past — used by the seed data."""
    return iso(datetime.now(timezone.utc) - timedelta(hours=hours, days=days, minutes=minutes))


def ahead(hours=0, days=0, minutes=0):
    """ISO timestamp in the future — used by event seeding."""
    return iso(datetime.now(timezone.utc) + timedelta(hours=hours, days=days, minutes=minutes))


def new_id():
    return uuid.uuid4().hex


def connect():
    """One connection per call; SQLite handles concurrency with WAL."""
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=8000")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-8000")  # about 8 MB, suitable for the Pi
    return con


def _columns(con, table):
    return {r["name"] for r in con.execute("PRAGMA table_info(%s)" % table).fetchall()}


def ensure_column(con, table, column, decl):
    """Add a column to an existing database without dropping any data."""
    if column not in _columns(con, table):
        con.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, decl))
        return True
    return False


def migrate():
    """Small, forward-only migrations for databases created before v3.1."""
    con = connect()
    try:
        ensure_column(con, "profiles", "is_bot", "INTEGER NOT NULL DEFAULT 0")
        ensure_column(con, "profiles", "default_audience",
                      "TEXT NOT NULL DEFAULT 'public'")
        ensure_column(con, "posts", "media_url", "TEXT NOT NULL DEFAULT ''")
        con.commit()
    finally:
        con.close()


def init():
    """Create the schema, apply migrations, and make sure data/ exists."""
    os.makedirs(DATA_DIR, exist_ok=True)
    with _lock:
        con = connect()
        try:
            con.executescript(SCHEMA)
            ensure_column(con, "profiles", "is_bot",
                          "INTEGER NOT NULL DEFAULT 0")
            ensure_column(con, "profiles", "default_audience",
                          "TEXT NOT NULL DEFAULT 'public'")
            ensure_column(con, "posts", "media_url",
                          "TEXT NOT NULL DEFAULT ''")
            con.commit()
        finally:
            con.close()


def jlist(value):
    """Read a JSON-text column into a Python list."""
    try:
        out = json.loads(value or "[]")
        return out if isinstance(out, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def jdump(value):
    return json.dumps(value, ensure_ascii=False)


def rows(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def one(con, sql, params=()):
    r = con.execute(sql, params).fetchone()
    return dict(r) if r else None
