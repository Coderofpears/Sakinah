#!/usr/bin/env python3
"""Sakinah API key tool — issue, list, and revoke /api/v1 keys.

The API surface is real but still early access: keys are issued by hand, there
is no checkout or metering, and the plaintext key is shown exactly once.

Usage (on the Pi, from /home/user/sakinah):

  python3 api_keys.py issue --name "alice" --plan starter
  python3 api_keys.py list
  python3 api_keys.py revoke --id <key-id>
  python3 api_keys.py revoke --key <plaintext-key>

Keys are stored only as SHA-256 hashes, so a lost key cannot be recovered;
issue a new one and revoke the old one.
"""

import argparse
import hashlib
import secrets
import sys

import db
from db import new_id, now_iso

PLANS = ("starter", "studio", "scale")


def _hash(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def issue(con, name, plan):
    plan = plan if plan in PLANS else "starter"
    key = "sk-sakinah-" + secrets.token_urlsafe(32)
    kid = new_id()
    con.execute(
        "INSERT INTO api_keys (id, name, key_hash, plan, active, created_at) "
        "VALUES (?,?,?,?,1,?)",
        (kid, name[:80], _hash(key), plan, now_iso()),
    )
    con.commit()
    return kid, key


def revoke(con, key_id=None, key=None):
    if key_id:
        cur = con.execute("UPDATE api_keys SET active = 0 WHERE id = ?", (key_id,))
    elif key:
        cur = con.execute("UPDATE api_keys SET active = 0 WHERE key_hash = ?",
                          (_hash(key),))
    else:
        return 0
    con.commit()
    return cur.rowcount


def listing(con):
    rows = con.execute(
        "SELECT id, name, plan, active, created_at, last_used_at "
        "FROM api_keys ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def main():
    ap = argparse.ArgumentParser(description="Sakinah /api/v1 key tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_issue = sub.add_parser("issue", help="create a key (shown once)")
    p_issue.add_argument("--name", default="", help="label for the key")
    p_issue.add_argument("--plan", default="starter", choices=PLANS)

    p_revoke = sub.add_parser("revoke", help="deactivate a key")
    p_revoke.add_argument("--id", dest="key_id", default="")
    p_revoke.add_argument("--key", default="")

    sub.add_parser("list", help="list keys (never the plaintext)")

    args = ap.parse_args()
    db.init()
    con = db.connect()
    try:
        if args.cmd == "issue":
            kid, key = issue(con, args.name, args.plan)
            print("key id :", kid)
            print("name   :", args.name or "(unnamed)")
            print("plan   :", args.plan)
            print("key    :", key)
            print()
            print("Store this key now. Only its SHA-256 hash is saved; it "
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
                print("%s  %-8s  %-16s  active=%d  created=%s  last_used=%s" % (
                    r["id"], r["plan"], (r["name"] or "(unnamed)")[:16],
                    r["active"], r["created_at"], r["last_used_at"] or "-"))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
