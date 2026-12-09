#!/usr/bin/env python3
"""Sakinah seed runner — fills an empty database with the demo community.

Runs once at server start (and is safe to re-run): if any users exist, the
seed is skipped. Deterministic ids keep cross-table references stable.
"""

import sys

import bots
import db
from auth import hash_password
from seed_accounts import ensure_communities, insert_accounts
from seed_extra import insert_events, insert_messages
from seed_moderation import insert_moderation
from seed_posts import insert_posts


def seed_all():
    db.init()
    con = db.connect()
    try:
        inserted = []
        if insert_accounts(con, hash_password):
            inserted.append("accounts")
        if insert_posts(con):
            inserted.append("posts")
        if insert_moderation(con):
            inserted.append("moderation")
        if insert_events(con):
            inserted.append("events")
        if insert_messages(con):
            inserted.append("messages")
        # Backfills run on every start; they only add missing seed rows.
        if ensure_communities(con):
            inserted.append("communities")
        if bots.ensure_bots(con):
            inserted.append("bots")
        if bots.seed_launch_posts(con):
            inserted.append("bot posts")
        return inserted
    finally:
        con.close()


if __name__ == "__main__":
    made = seed_all()
    print("seeded: " + (", ".join(made) if made else "nothing (database already has data)"))
    sys.exit(0)
