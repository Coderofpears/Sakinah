#!/usr/bin/env python3
"""Sakinah seed runner — fills a database with the launch content.

Runs at server start and is safe to re-run: every backfill is idempotent and
keyed by deterministic ids, so re-running adds only what is missing and never
rewrites existing rows.

The launch content is deliberately neutral. The platform still enforces
consent-based audiences and calm-by-design moderation underneath, but nothing
in the seeded data carries religious branding.
"""

import sys

import bots
import db
import seed_vast


def seed_all():
    db.init()
    con = db.connect()
    try:
        inserted = []
        report = seed_vast.seed_vast(con)
        if report["members"]:
            inserted.append("members")
        if report["communities"]:
            inserted.append("communities")
        if report["memberships"]:
            inserted.append("memberships")
        if report["posts"]:
            inserted.append("posts")
        if report["shorts"]:
            inserted.append("shorts")
        if report["engagement"]:
            inserted.append("engagement")
        # Bot backfills run on every start; they only add missing rows.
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