"""Insert the four extra nested replies for each generated thread.

The first insertion pass hit a pooler disconnect and rolled back, so this script
works one thread at a time, commits after each, and reconnects on failure.

Usage:
    python scripts/or_insert_extra.py
"""

import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DSN = os.environ["PGDSN"]
BASE = ROOT / "or-threads.jsonl"
EXTRA = ROOT / "or-threads-deep.jsonl"


def md5(s):
    return hashlib.md5(s.encode()).hexdigest()


def load(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        out[row["index"]] = row
    return out


def main():
    base = load(BASE)
    extra = load(EXTRA)
    missing = [i for i in base if i not in extra]
    if missing:
        raise SystemExit(f"missing extras for {len(missing)} threads")

    con = psycopg.connect(DSN)
    inserted = skipped = 0
    for n, idx in enumerate(sorted(base), 1):
        row = base[idx]
        post_id = md5(f"or-post-{idx}")
        base_ids = [md5(f"or-comment-{idx}-{i}") for i in range(6)]
        extra_rows = extra[idx]["extra"]
        for attempt in range(5):
            try:
                found = con.execute(
                    "SELECT id, author_id, created_at FROM comments "
                    "WHERE post_id = %s AND id = ANY(%s)",
                    (post_id, base_ids),
                ).fetchall()
                if len(found) != 6:
                    raise RuntimeError(f"thread {idx}: found {len(found)} base comments")
                by_id = {r[0]: r for r in found}
                op = row["assignment"]["profile_id"]
                c2_author = by_id[base_ids[1]][1]
                c3_author = by_id[base_ids[2]][1]
                post_created = con.execute(
                    "SELECT created_at FROM posts WHERE id = %s", (post_id,)
                ).fetchone()
                if not post_created:
                    raise RuntimeError(f"thread {idx}: post missing")
                start = datetime.fromisoformat(post_created[0].replace("Z", "+00:00"))
                # Pick a fifth member deterministically from profiles.
                others = con.execute(
                    "SELECT id FROM profiles WHERE role = 'member' AND id <> %s "
                    "ORDER BY created_at OFFSET %s LIMIT 1",
                    (op, (idx * 5 + 3) % 100),
                ).fetchone()
                if not others:
                    raise RuntimeError(f"thread {idx}: no extra author")
                authors = [others[0], op, c2_author, c3_author]
                offsets = [380, 440, 500, 560]
                parents = {}
                for i, c in enumerate(extra_rows):
                    ci = 6 + i
                    parent = None
                    if c["reply_to"]:
                        if c["reply_to"] <= 6:
                            parent = base_ids[c["reply_to"] - 1]
                        else:
                            parent = parents[c["reply_to"]]
                    at = start + timedelta(minutes=offsets[i] + (idx * (ci + 3)) % 40)
                    cid = md5(f"or-comment-{idx}-{ci}")
                    cur = con.execute(
                        "INSERT INTO comments (id, post_id, author_id, text, parent_id, created_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                        (cid, post_id, authors[i], c["text"], parent, at.isoformat()),
                    )
                    if cur.rowcount:
                        inserted += 1
                    else:
                        skipped += 1
                    parents[ci + 1] = cid
                con.commit()
                break
            except Exception as e:
                try:
                    con.rollback()
                except Exception:
                    pass
                if attempt == 4:
                    raise
                print(f"  retry thread {idx}: {str(e)[:120]}", flush=True)
                try:
                    con.close()
                except Exception:
                    pass
                time.sleep(2 + attempt * 2)
                con = psycopg.connect(DSN)
        if n % 25 == 0:
            print(f"  {n}/250 threads, inserted={inserted} skipped={skipped}", flush=True)
    con.close()
    print(f"done inserted={inserted} skipped={skipped}", flush=True)


if __name__ == "__main__":
    main()
