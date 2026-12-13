#!/usr/bin/env python3
"""Nightly snapshot of the Supabase Postgres database into a local SQLite file.

The Pi no longer writes SQLite as its primary store, so the old
``pi_backup.py`` snapshot would be frozen. This script reads every public
table from Postgres and writes a consistent SQLite copy on the Pi's SD card,
keeping the most recent ``SAKINAH_BACKUP_KEEP`` files (default 7).

Run from the app directory with ``SAKINAH_PG_DSN`` set (the systemd unit
supplies it through ``/etc/sakinah.env``):

    .venv/bin/python pg_backup.py
"""

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone

import psycopg

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.environ.get("SAKINAH_BACKUP_DIR", os.path.join(HERE, "backups"))
KEEP = int(os.environ.get("SAKINAH_BACKUP_KEEP", "7"))
DSN = (os.environ.get("SAKINAH_PG_DSN") or "").strip()


def _cell(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    return str(value)


def main():
    if not DSN:
        print("SAKINAH_PG_DSN is not set", file=sys.stderr)
        return 2

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = os.path.join(OUT_DIR, "sakinah-pg-%s.db" % stamp)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)

    started = time.time()
    src = psycopg.connect(DSN, connect_timeout=20)
    dst = sqlite3.connect(tmp)
    total = 0
    try:
        dst.execute("PRAGMA journal_mode=OFF")
        dst.execute("PRAGMA synchronous=OFF")
        cur = src.cursor()
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
            "ORDER BY table_name")
        tables = [r[0] for r in cur.fetchall()]
        for table in tables:
            cur.execute('SELECT * FROM "%s"' % table)
            cols = [d.name for d in cur.description]
            dst.execute('CREATE TABLE "%s" (%s)' % (
                table, ",".join('"%s" TEXT' % c for c in cols)))
            rows = cur.fetchall()
            if rows:
                dst.executemany(
                    'INSERT INTO "%s" VALUES (%s)' % (
                        table, ",".join("?" * len(cols))),
                    [[_cell(v) for v in row] for row in rows])
            total += len(rows)
        dst.commit()
        cur.execute("SELECT 1")
        cur.close()
        src.close()
        check = dst.execute("PRAGMA integrity_check").fetchone()[0]
        dst.close()
        if check != "ok":
            raise RuntimeError("sqlite integrity check: %s" % check)
        os.replace(tmp, path)
    except Exception:
        dst.close()
        src.close()
        if os.path.exists(tmp):
            os.remove(tmp)
        raise

    # Prune old snapshots, newest first.
    snapshots = sorted(
        (os.path.join(OUT_DIR, name) for name in os.listdir(OUT_DIR)
         if name.startswith("sakinah-pg-") and name.endswith(".db")),
        reverse=True)
    for old in snapshots[KEEP:]:
        try:
            os.remove(old)
        except OSError:
            pass

    size = os.path.getsize(path)
    print("backup ok: %s (%d rows, %.1f KB, %.1fs)" % (
        os.path.basename(path), total, size / 1024.0, time.time() - started))
    return 0


if __name__ == "__main__":
    sys.exit(main())
