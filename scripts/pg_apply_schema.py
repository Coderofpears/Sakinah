#!/usr/bin/env python3
"""Apply the Sakinah schema to Supabase Postgres (idempotent)."""
import os
import pathlib
import re
import psycopg

dsn = os.environ["SAKINAH_PG_DSN"]
sql = pathlib.Path("supabase-schema.sql").read_text(encoding="utf-8")

# Strip block comments first: some contain semicolons, which would break a
# naive statement split. The schema has no functions/triggers or quoted
# semicolons, so splitting the remainder is safe.
sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
statements = [s.strip() for s in sql.split(";") if s.strip()]
with psycopg.connect(dsn, connect_timeout=20, autocommit=True) as con:
    for i, stmt in enumerate(statements, 1):
        try:
            con.execute(stmt)
        except Exception as exc:
            print(f"FAILED statement {i}: {stmt[:120]!r}\n  {exc}")
            raise
    n = con.execute(
        "select count(*) from information_schema.tables where table_schema='public'"
    ).fetchone()[0]
    print(f"applied {len(statements)} statements; public tables = {n}")
