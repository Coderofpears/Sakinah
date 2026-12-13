#!/usr/bin/env python3
"""Copy the live SQLite snapshot into Supabase Postgres."""
import os
import sqlite3
import sys

import psycopg

SQLITE = sys.argv[1] if len(sys.argv) > 1 else "deploy/data/sakinah-live.db"
DSN = os.environ["SAKINAH_PG_DSN"]

ORDER = [
    "users", "profiles", "sessions", "connections", "follows", "communities",
    "community_members", "posts", "likes", "comments", "bookmarks",
    "moderation_cases", "appeals", "moderation_audit", "events",
    "knowledge_entries", "conversations", "messages", "api_keys",
    "api_requests", "ingest_keys", "ingest_items", "bot_log", "shorts",
    "short_likes", "short_comments",
]

scon = sqlite3.connect(SQLITE)
scon.row_factory = sqlite3.Row
existing = {r["name"] for r in scon.execute(
    "select name from sqlite_master where type='table'")}

with psycopg.connect(DSN, connect_timeout=20) as con:
    tables = [r[0] for r in con.execute(
        "select tablename from pg_tables where schemaname='public'").fetchall()]
    if tables:
        con.execute("TRUNCATE " + ", ".join('"' + t + '"' for t in tables) + " CASCADE")

    total = 0
    for table in ORDER:
        if table not in existing:
            print(f"skip {table}: not in snapshot")
            continue
        rows = scon.execute(f'SELECT * FROM "{table}"').fetchall()
        if not rows:
            print(f"{table}: 0")
            continue
        cols = rows[0].keys()
        col_sql = ", ".join('"' + c + '"' for c in cols)
        placeholders = ", ".join(["%s"] * len(cols))
        sql = (f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders}) '
               f"ON CONFLICT DO NOTHING")
        with con.cursor() as cur:
            cur.executemany(sql, [tuple(r) for r in rows])
        total += len(rows)
        print(f"{table}: {len(rows)}")
    con.commit()

    print("--- verification ---")
    for table in ORDER:
        if table not in existing:
            continue
        n = con.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
        s = scon.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
        flag = "ok" if n == s else f"MISMATCH sqlite={s}"
        print(f"{table:20s} pg={n:<6d} {flag}")
    print(f"inserted rows: {total}")
scon.close()
