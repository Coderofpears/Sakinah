#!/usr/bin/env python3
"""Sakinah ingest-key tool — issue, list, and revoke write keys for the
curated-content ingest endpoint (POST /api/ingest/items).

Ingest keys are separate from read-only /api/v1 keys: they can create posts
and shorts (as the Curated Feed account, through moderation) and nothing
else. Keys are stored only as SHA-256 hashes; the plaintext is shown once.

Usage (on the server, from the app directory):

  python3 ingest_keys.py issue --name "colab-curator"
  python3 ingest_keys.py list
  python3 ingest_keys.py revoke --id <key-id>
  python3 ingest_keys.py revoke --key <plaintext-key>
"""

import argparse
import hashlib
import secrets
import sys

import db
from db import new_id, now_iso


def _hash(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def issue(con, name):
    key = "sk-ingest-" + secrets.token_urlsafe(32)
    kid = new_id()
    con.execute(
        "INSERT INTO ingest_keys (id, name, key_hash, active, created_at) "
        "VALUES (?,?,?,1,?)",
        (kid, name[:80], _hash(key), now_iso()),
    )
    con.commit()
    return kid, key


def revoke(con, key_id=None, key=None):
    if key_id:
        cur = con.execute("UPDATE ingest_keys SET active = 0 WHERE id = ?",
                          (key_id,))
    elif key:
        cur = con.execute("UPDATE ingest_keys SET active = 0 WHERE key_hash = ?",
                          (_hash(key),))
    else:
        return 0
    con.commit()
    return cur.rowcount


def listing(con):
    rows = con.execute(
        "SELECT id, name, active, created_at, last_used_at "
        "FROM ingest_keys ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def main():
    ap = argparse.ArgumentParser(description="Sakinah ingest-key tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_issue = sub.add_parser("issue", help="create an ingest key (shown once)")
    p_issue.add_argument("--name", default="", help="label for the key")

    p_revoke = sub.add_parser("revoke", help="deactivate an ingest key")
    p_revoke.add_argument("--id", dest="key_id", default="")
    p_revoke.add_argument("--key", default="")

    sub.add_parser("list", help="list keys (never the plaintext)")

    args = ap.parse_args()
    db.init()
    con = db.connect()
    try:
        if args.cmd == "issue":
            kid, key = issue(con, args.name)
            print("key id :", kid)
            print("name   :", args.name or "(unnamed)")
            print("key    :", key)
            print()
            print("Store this key now (e.g. as the Colab secret "
                  "SAKINAH_INGEST_KEY). Only its SHA-256 hash is saved; it "
                  "cannot be shown again.")
        elif args.cmd == "revoke":
            if not args.key_id and not args.key:
                print("pass --id or --key", file=sys.stderr)
                return 2
            n = revoke(con, args.key_id or None, args.key or None)
            print("revoked:", n, "key(s)")
        elif args.cmd == "list":
            rows = listing(con)
            if not rows:
                print("no keys yet")
            for r in rows:
                print("%s  %-20s  active=%d  created=%s  last_used=%s" % (
                    r["id"], (r["name"] or "(unnamed)")[:20],
                    r["active"], r["created_at"], r["last_used_at"] or "-"))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
