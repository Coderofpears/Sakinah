# Sakinah - verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-11**, release **Sakinah v4.5.1 -
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the v4.5.1 deployment. v4.2.0 moved salah reminders from a
pinned card into the **Salah Reminders** account `@salah`, added public search
across posts, people, and communities, a Privacy Policy beside the Terms of
Service, moderated short comments, and removed production-frontend Pi
references (the LaunchGood spotlight relay stays outside the product repo).
v4.3.0 adds one-click hackathon judge demo accounts with real posts and
shorts, expanded Settings (profile and default audience, password change,
session list/revoke, JSON data export, password-confirmed delete account),
and a completely free, waitlisted developer API. v4.4.0 adds the write-only
ingest API (`POST /api/ingest/items`, dedicated hashed keys) that lands
curated scrapes as moderated Curated Feed posts, video embeds, and shorts,
with idempotent dedupe by external id.

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 26,259 | `0af4a0968a274e19c386432fbd33af6456ee1fc866aa3efc4b77f8d28ea4a343` |
| `api.py` | 91,800 | `bbcd749fd14c078c45dc66b94ba9d9f2a4d06ccb3f660e2bb1c68c11115364f7` |
| `salah.py` | 4,694 | `6130a73c1aee38ccd5cde3f9c4ae759c86e286413b4696b14ad6dc0cfb7d5842` |
| `auth.py` | 2,965 | `78510878db7188b94801baa8938cb45f90eea63de297c96fd7aa92878476f57d` |
| `db.py` | 13,937 | `20c3dbb72ef2206b0b0b9b733463d98604b5ec50530674ba40786b0c9d226cbd` |
| `ingest_keys.py` | 3,459 | `668c614703151e038454c699c857f3ed1bca83f860e20e023fb9fa71c5fe0d90` |
| `moderation.py` | 7,146 | `b1206c4ad0af6107cb13897507d1ca6871b2cf0b652469a38b2bd56c3058e11c` |
| `ai.py` | 9,486 | `c12d3495779e479132b46b150f024f12b7321d2d26f483761d16d3f2c31a6c06` |
| `seed.py` | 1,288 | `c79fc806a0c38cdc70851ed8fb3f7c1e00487f2c3dc5c9fdf1848ae6cfe72cc6` |
| `seed_vast.py` | 52,466 | `d4586994c0a2a66e0a8e8d1613ed372ca70aebbb57dddb71e76dec3718e2f80d` |
| `api_keys.py` | 3,552 | `a14a0aa18fc64d517079c89fb3b9fce32b70f92e94cf6f95c723be78980c9c29` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 185,889 | `69f2561f5e8324f6adc1967516cf8a5c10d2e2dd053e5900d57e70f1a09c4973` |

`sakinah.service`, `moderation.py`, `ai.py`, `seed.py`, and `seed_vast.py` are
unchanged from v4.0.0. v4.1.0 added the `short_comments` table and its indexes
to `db.py`. v4.2.0 adds `salah.py` (locked service account, deterministic daily
posts, legacy feed payload); the `search` and `person` actions plus startup
reminder generation to `api.py` and `server.py`; and the search bar/results,
public profile view, Privacy Policy, and removal of the pinned salah card to
`www/index.html`. A post-deployment fix scoped community feeds in SQL so a
community page returns its own posts past the global recency cap, and the
short-comment timestamp now reads `· 1 hour ago` instead of running into the
display name. v4.3.0 adds `profiles.default_audience` to `db.py`,
`auth.token_hash`, the `change-password` / `sessions` / `revoke-session` /
`export-data` / `delete-account` actions to `api.py`, session-hash threading
and free-waitlist health fields to `server.py`, the single free tier to
`api_keys.py`, and the judge card plus expanded Settings to `www/index.html`
(`demo_content.py` in `deploy/` set the judge logins and demo posts at deploy
time). v4.4.0 adds the `ingest_keys` / `ingest_items` tables and
`posts.media_url` to `db.py`, `ensure_ingest_account` / `validate_ingest_key`
/ `ingest_items` to `api.py`, the `/api/ingest/*` routes and YouTube-nocookie
`frame-src` to `server.py`, `ingest_keys.py`, and video-embed rendering to
`www/index.html`. v4.5.0 retired the public developer API (`/api/v1/*` now
404; page removed), v4.5.1 hid the judge login card (credentials issued
privately), added prayer-window feed slowdown, interleaved shorts into the
feed, and serves generated clips from `/mnt/sdcard/media` (the plugged-in
SD card, mounted via fstab). Both units carry `Restart=always` recovery
drop-ins. The product still ships without bots: the LaunchGood spotlight is
a separate API client in `D:\Sakinah-Bots`, not a product feature.

The live site (`https://sakinah.clankerresearch.org/`) serves the exact
`www/index.html` bytes above (Cloudflare `no-transform` prevents injection).

Not included:

- `secrets/openrouter_key.txt` - OpenRouter key, `chmod 600`, owner-only.
- `data/sakinah.db` (+ WAL/SHM and the `*.pre-wipe-*` / `*.pre-v31-*` /
  `*.pre-bot-retire-*` backups) - local SQLite database, owner-only.
- `_retire_bots.py`, `_wipe_content.py` - one-off operational helpers,
  gitignored and not part of the served product.
- `demo_content.py` - one-off v4.3.0 deploy helper (judge accounts and demo
  posts/shorts); kept in `deploy/`, run once, not part of the running service.
- `__pycache__/` - generated at runtime.
- `/home/user/sakinah-bots/` - the separate demo bot service (its own
  repository, systemd unit `sakinah-bots`, not part of the product).
- `/etc/cloudflared/` - tunnel credentials, root-only.
