# Sakinah - verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-10**, release **Sakinah v4.1.0 -
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the v4.1.0 deployment (moderated short comments, salah
reminders in the feed and `/api/v1`, a Terms of Service view, removal of the
remaining production-frontend Pi references, and the LaunchGood spotlight
relay staying outside the product repo).

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 22,788 | `a9eb3b1777f5b15f039dbe72f6d677b750e9f4515284e8df0fce5e7389e6cc24` |
| `api.py` | 67,080 | `d7ddc68f6a991ab4714c35b913579ab0f8f3cd62b0d6beb92b985e2eee00f14a` |
| `auth.py` | 2,795 | `05fe3462731335db87c36c48902b237854e680302ea6447c6d6d5311b3b29f4d` |
| `db.py` | 12,706 | `ebccb6b137dafe8a4e3500800b4a50b6134a2de58fdc4accf48a17598ab6f2f4` |
| `moderation.py` | 7,146 | `b1206c4ad0af6107cb13897507d1ca6871b2cf0b652469a38b2bd56c3058e11c` |
| `ai.py` | 9,486 | `c12d3495779e479132b46b150f024f12b7321d2d26f483761d16d3f2c31a6c06` |
| `seed.py` | 1,288 | `c79fc806a0c38cdc70851ed8fb3f7c1e00487f2c3dc5c9fdf1848ae6cfe72cc6` |
| `seed_vast.py` | 52,466 | `d4586994c0a2a66e0a8e8d1613ed372ca70aebbb57dddb71e76dec3718e2f80d` |
| `api_keys.py` | 3,562 | `a782c8a6b535c13bf7562cdcb108499a4d9c0e16d9a03639ce0b19a26845fe50` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 162,340 | `8cfec62eebb7ee2fa2bc3628d74fbe485b1b7660916d4f42211d392e127500e0` |

`sakinah.service`, `auth.py`, `moderation.py`, `ai.py`, `seed.py`,
`seed_vast.py`, and `api_keys.py` are unchanged from v4.0.0. v4.1.0 adds the
`short_comments` table and its indexes to `db.py`; the `short-comments`
(public read) and `short-comment` (session, scanned before storage) actions to
`api.py`; the `salah` reminder object to feed and `/api/v1/feed`; and the
Terms view, salah card, short-comment panel, fundraiser chip, and all
production-frontend Pi-text removal to `www/index.html`. The product still
ships without bots: the LaunchGood spotlight is a separate API client in
`D:\Sakinah-Bots`, not a product feature.

The live site (`https://sakinah.clankerresearch.org/`) serves the exact
`www/index.html` bytes above (Cloudflare `no-transform` prevents injection).

Not included:

- `secrets/openrouter_key.txt` - OpenRouter key, `chmod 600`, owner-only.
- `data/sakinah.db` (+ WAL/SHM and the `*.pre-wipe-*` / `*.pre-v31-*` /
  `*.pre-bot-retire-*` backups) - local SQLite database, owner-only.
- `_retire_bots.py`, `_wipe_content.py` - one-off operational helpers,
  gitignored and not part of the served product.
- `__pycache__/` - generated at runtime.
- `/home/user/sakinah-bots/` - the separate demo bot service (its own
  repository, systemd unit `sakinah-bots`, not part of the product).
- `/etc/cloudflared/` - tunnel credentials, root-only.
