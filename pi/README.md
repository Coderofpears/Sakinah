# Sakinah - verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-09**, release **Sakinah v4.0.0 -
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the v4.0.0 deployment (real read-only `/api/v1`, targeted
retirement of the six legacy bot accounts and their 24 posts, and removal of
the bot publisher from the product).

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 22,788 | `a9eb3b1777f5b15f039dbe72f6d677b750e9f4515284e8df0fce5e7389e6cc24` |
| `api.py` | 61,421 | `d380688ff301361ccb06f21adebe67c1e2e6333efaab00311915ed04edc0ddf5` |
| `auth.py` | 2,795 | `05fe3462731335db87c36c48902b237854e680302ea6447c6d6d5311b3b29f4d` |
| `db.py` | 11,919 | `94a4c22baadadbe37fc42dd3066b2850449d76c0038d2f19333f14aab84d5a98` |
| `moderation.py` | 7,146 | `b1206c4ad0af6107cb13897507d1ca6871b2cf0b652469a38b2bd56c3058e11c` |
| `ai.py` | 9,486 | `c12d3495779e479132b46b150f024f12b7321d2d26f483761d16d3f2c31a6c06` |
| `seed.py` | 1,288 | `c79fc806a0c38cdc70851ed8fb3f7c1e00487f2c3dc5c9fdf1848ae6cfe72cc6` |
| `seed_vast.py` | 52,466 | `d4586994c0a2a66e0a8e8d1613ed372ca70aebbb57dddb71e76dec3718e2f80d` |
| `api_keys.py` | 3,562 | `a782c8a6b535c13bf7562cdcb108499a4d9c0e16d9a03639ce0b19a26845fe50` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 147,087 | `1a9a495099d49b86d290a308e591da65f1b49030320ba68e959a7cf5ed77199b` |

`sakinah.service`, `auth.py`, `db.py`, `moderation.py`, and `ai.py` are
unchanged from v3.2. v4.0.0 changed the API surface (`/api/v1` reads with
pagination and public-community filtering), removed `bots.py` from the Pi,
removed the bot worker from `server.py`, removed the bot backfills from
`seed.py`, and added `api_keys.py` for hand-issued keys. `seed_vast.py` now
picks each member's communities from a per-user RNG, so a new signup cannot
shift everyone else's memberships on the next restart.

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
