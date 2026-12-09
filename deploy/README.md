# Sakinah — Deployment Runbook (Pi-native)

## Live deployment

- **Public URL: https://sakinah.clankerresearch.org** (HTTPS, Cloudflare
  Universal SSL, HTTP/2).
- **Current release: Sakinah v3.1.0 · Pi-native** — one self-contained
  frontend, stdlib Python backend, local SQLite, forum, labelled bots, and a
  paid-API placeholder.
- **App server: Raspberry Pi `PiAgent` (10.0.0.227), port 8080** — Python
  3.13.5, systemd unit `sakinah.service` (**enabled**, **active**, boot-tested).
- **Tunnel: Cloudflare Tunnel `sakinah`**, ID
  `57d12064-a1f6-477b-b717-70a452120332`, `cloudflared` running as systemd
  service `cloudflared` (enabled, active). Config:
  `/etc/cloudflared/config.yml` — ingress `sakinah.clankerresearch.org` →
  `http://localhost:8080`, catch-all 404. Credentials:
  `/etc/cloudflared/57d12064-a1f6-477b-b717-70a452120332.json` (root, 600).
- **DNS zone**: `clankerresearch.org` on Cloudflare. CNAME `sakinah` →
  `57d12064-a1f6-477b-b717-70a452120332.cfargotunnel.com` (proxied).
- **Database**: `/home/user/sakinah/data/sakinah.db` — SQLite, WAL mode,
  created and seeded automatically on first start. No Supabase.
- **AI**: OpenRouter `nvidia/nemotron-3.5-lightning:free` (decider), with
  `google/gemma-4-31b-it:free` and
  `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` as fallbacks. Key lives
  only on the Pi at `/home/user/sakinah/secrets/openrouter_key.txt` (chmod 600).

## Architecture

```
Browser
  │  HTTPS, same origin only
  ▼
Cloudflare edge ──► cloudflared (Pi, systemd)
                       │  http://localhost:8080
                       ▼
                  server.py (Python 3.13 stdlib, ThreadingHTTPServer)
                    ├── GET /            www/index.html + static assets
                    ├── POST /api/*      auth + 26 member actions
                    ├── GET  /api/v1/*   paid API placeholder (hashed keys)
                    ├── POST /api/mod/*  5 moderator/admin actions
                    ├── POST /ai/decide  draft moderation (session required)
                    ├── GET  /ai/status  public health, never the key
                    └── bot worker       slow curated publisher (daemon thread)
                       │
                       ├── data/sakinah.db   SQLite WAL
                       └── secrets/openrouter_key.txt
```

### Why not a database server (Supabase included)

A self-hosted Supabase stack was evaluated for this deployment and rejected on
the hardware, not on preference. Measured on `PiAgent` at deploy time:

| Requirement | Supabase self-hosted | PiAgent |
|---|---|---|
| Disk for images + volumes | ~5–6 GB | **490 MB free** on `/` (93 % used) |
| RAM while running | ~4 GB | **990 MB total**, ~654 MB available |
| Container runtime | Docker + Compose | **not installed** |
| Architecture | amd64-first images | `aarch64` |

The stack is roughly fifteen containers (Postgres, Kong, GoTrue, PostgREST,
Realtime, Storage, Studio, ClickHouse analytics, imgproxy). Starting it here
would not fit, and even if it did it would trade the stdlib-only,
single-process, boot-enabled service for a much larger attack and maintenance
surface on the same box. SQLite in WAL mode already gives the ACID guarantees
the app needs at this scale, with zero extra services to monitor.

If the platform outgrows the Pi, the migration path is a *managed* database off
the Pi with the same `db.py` access layer rewritten behind it — not a
self-hosted stack competing with the app for the last 490 MB of the SD card.

## Runtime layout on the Pi (`/home/user/sakinah/`)

```
server.py                   HTTP server, routing, headers, rate limits
api.py                      app + moderator actions and authorization
auth.py                     PBKDF2 password hashing, hashed session tokens
db.py                       schema, connections, helpers
moderation.py               deterministic detectors, cases, audit
ai.py                       OpenRouter chain, deadlines, fail-safe
bots.py                     labelled bot personas, curated posts, publisher
seed.py                     seed runner (empty-DB seed + idempotent backfills)
seed_accounts.py            users, profiles, connections, communities
seed_posts.py               posts, comments, likes, bookmarks
seed_moderation.py          cases, appeals, audit
seed_extra.py               events, conversations, messages
sakinah.service             systemd unit
www/index.html              the entire frontend
secrets/openrouter_key.txt  chmod 600, never in git
data/sakinah.db             SQLite (runtime, never in git)
```

`www/` is read-only to the service (`ReadOnlyPaths`). `data/` is writable by
`user`. The unit sets `UMask=0077`, so the database and any WAL files are
created owner-only.

## First-time install / restore

Prerequisite: Python 3.13 with stdlib only — no pip packages.

```bash
# on the Pi, as the app user
mkdir -p /home/user/sakinah/{www,secrets,data}

# upload deploy/*.py, deploy/sakinah.service, deploy/www/index.html
# into /home/user/sakinah/ (www/index.html into www/)

# write the OpenRouter key (owner-only)
printf '%s' 'sk-or-v1-...' > /home/user/sakinah/secrets/openrouter_key.txt
chmod 600 /home/user/sakinah/secrets/openrouter_key.txt

# install the boot-enabled service
sudo cp /home/user/sakinah/sakinah.service /etc/systemd/system/sakinah.service
sudo systemctl daemon-reload
sudo systemctl enable --now sakinah.service
```

Then point the Cloudflare Tunnel ingress at `http://localhost:8080` and verify:

```bash
systemctl is-enabled sakinah cloudflared
systemctl is-active sakinah cloudflared
curl -s http://127.0.0.1:8080/ai/status
curl -sI http://127.0.0.1:8080/ | head
```

The first request creates `data/sakinah.db` and seeds the demo community. If
`secrets/openrouter_key.txt` is absent, the app still runs: deterministic
moderation decides, knowledge uses keyword matching, and the UI shows the AI as
not configured.

## Updating an existing install

1. Upload changed files to `/home/user/sakinah/` (flat, next to `server.py`).
   From Windows, `Set-SCPItem` in Posh-SSH works; **Posh-SSH 4.0.0's
   `Set-SFTPItem` is broken** (`Object reference not set…`) — use SCP or the
   native `scp.exe` instead.
2. `sudo systemctl restart sakinah.service`. Startup applies forward-only
   schema migrations (`is_bot`, new indexes, API/bot tables) and idempotent
   backfills: nine additional communities, 30 memberships, six bot accounts,
   and the 16-post launch batch. Existing users/posts are not modified.
3. Verify: `systemctl is-active sakinah`, `curl -s localhost:8080/ai/status`,
   check `journalctl` for `seeded: communities, bots, bot posts`, and compare
   `sha256sum` on the Pi with the hashes below.
4. Refresh `pi/` from the deployed files and update `pi/README.md`, so the
   repository snapshot stays byte-exact.

No `daemon-reload` is needed for code-only updates. It is needed only after
changing `sakinah.service`.

## Operations

```bash
# status
systemctl status sakinah.service cloudflared
curl -s http://localhost:8080/ai/status

# logs
sudo journalctl -u sakinah -n 100 --no-pager
sudo journalctl -u cloudflared -n 50 --no-pager

# restart
sudo systemctl restart sakinah.service

# consistent SQLite backup (sqlite3 CLI is not installed on this Pi)
python3 -c "import sqlite3; s=sqlite3.connect('/home/user/sakinah/data/sakinah.db'); d=sqlite3.connect('/home/user/sakinah-backup.db'); s.backup(d); d.close(); s.close()"

# tunnel info
cloudflared tunnel info sakinah
```

HTML is served `no-cache, no-transform`; other static assets `max-age=300`.
`no-transform` is deliberate: it stops Cloudflare Web Analytics from injecting
its beacon into the page and breaking the strict CSP.

### Reset the demo database

```bash
sudo systemctl stop sakinah.service
cd /home/user/sakinah/data
mv sakinah.db sakinah.db.bak-$(date +%Y%m%d-%H%M%S)
rm -f sakinah.db-wal sakinah.db-shm
sudo systemctl start sakinah.service   # creates + seeds a fresh DB
```

Deleting the database is the only supported full reset. The seed still skips
duplicate accounts/posts whenever data already exists, but community, bot, and
launch-post backfills are idempotent and run on every start, so an existing v3.0
database upgrades in place. Small forward-only column/index migrations are in
`db.migrate()` / `db.init()`.

## Bots and the launch feed

- Six accounts (`sakinah_library`, `_makers`, `_science`, `_garden`,
  `_service`, `_arts`) have `profiles.is_bot = 1` and no usable password.
- On first v3.1 start, 16 curated items are published with staggered
  timestamps; a further 8 are published one every 45 minutes
  (`SAKINAH_BOT_INTERVAL` seconds, minimum 300).
- Bot posts pass the deterministic moderation scan before insertion. Bots never
  like, comment, follow, or message, and are labelled `bot` in the UI.
- `SAKINAH_BOTS=0` disables the background publisher. Launch seeding still
  applies.

## Paid API placeholder

- `GET /api/v1/health` is public.
- `GET /api/v1/feed?limit=20` and `GET /api/v1/forum?limit=30` require
  `Authorization: Bearer <key>` or `X-API-Key`. `limit` is capped at 50.
- Keys exist only as SHA-256 hashes in `api_keys`; there is no self-serve
  issuance or billing. The Developer API page collects waitlist requests into
  `api_requests`.
- To issue a key manually:
  `python3 -c "import hashlib,sys;print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" '<key>'`
  then insert the hash into `api_keys` with a plan and `active = 1`.
- The v1 endpoints return active public posts/threads only. Private, held,
  restricted, and removed content is never included.

## AI behaviour and limits

- Decider chain: nemotron-3.5-lightning:free → gemma-4-31b-it:free →
  nemotron-3-nano-omni-30b-a3b-reasoning:free.
- Overall deadline `AI_TIMEOUT=95 s`, review `REVIEW_TIMEOUT=90 s`, new-post
  review `POST_REVIEW_TIMEOUT=20 s`, per-attempt `MAX_ATTEMPT_SECONDS=45 s` —
  all under Cloudflare's 100 s edge timeout, so a slow provider returns
  graceful degraded JSON instead of a bare 524.
- Failure mode is fail-safe: `hold`. An AI-only `remove` is downgraded to
  `hold`; a deterministic `remove` always wins.
- `/ai/decide` requires a valid session. `/ai/status` is public and exposes
  only `key_configured`, the model list, and `decider_model` — never any part
  of the key. `/ai/knowledge` remains as a dormant backend endpoint; the
  current UI uses the forum instead.
- The key is read at process start; rotation requires a service restart.

## Security model

- **Passwords**: PBKDF2-HMAC-SHA256, 240,000 iterations, 16-byte per-user salt.
- **Sessions**: 43-character opaque tokens (256 bits), 30-day expiry; the DB
  stores only SHA-256(token). Logout revokes the row. No refresh tokens.
- **Authorization**: identity comes from `Authorization: Bearer`, never from
  the body. Moderator actions require `role in (moderator, admin)`.
- **Post visibility**: comments/comments-like/bookmark/report first resolve
  the post through `visible_post()` — active state plus audience consent.
  Hidden, held, removed, or audience-restricted posts answer a uniform 404.
- **Input caps**: post 4,000 chars, comment 1,000, bio 280, display name 60,
  report reason 160, appeal 1,000, body 64 KB. `avatar_color` must match
  `^#[0-9a-fA-F]{6}$`.
- **Rate limits per client IP**: API 120/min, AI 40/min, login 20/min, signup
  10/min, API waitlist 6/min, `/api/v1` 60/min. Bucket memory is bounded.
- **Proxy trust**: `CF-Connecting-IP` / `X-Forwarded-For` are honoured only
  when the TCP peer is loopback (the local cloudflared process), so LAN clients
  cannot spoof their bucket.
- **Headers**: CSP `default-src 'self'`, `script-src 'self' 'unsafe-inline'`,
  `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'self'`;
  `X-Content-Type-Options: nosniff`.
- **Static surface**: only `www/` is served. `../`, encoded traversal,
  `/secrets/*`, `/data/*`, and `*.bak` are not reachable.
- **CORS**: same-origin only. Cross-origin preflights get no
  `Access-Control-Allow-Origin`.
- **API keys**: `/api/v1` keys are random opaque strings; SQLite stores only
  their SHA-256 hashes. Revocation is `active = 0`. Responses are `no-store`
  and limited to active public content.
- **Errors**: clients get generic `server error` on 500; details go to the
  systemd journal only.

## Verification record — 2026-12-08 (EST) / 2026-12-09 (UTC), v3.0.0

- [x] Live HTML is byte-identical to `deploy/www/index.html`
      (128,529 bytes, SHA-256 `0f25b7c6…`); Cloudflare injects no beacon.
- [x] Boot persistence: rebooted the Pi; new boot id, site returned in 32 s,
      `sakinah` and `cloudflared` both `active` and `enabled`, AI key loaded,
      database intact.
- [x] 60+ live probes through Cloudflare: auth gates (401), forged token
      (401), role gates (403), held/removed posts untouchable (404), onlyme
      comment/like/bookmark/report IDOR closed (404), conversation
      read/mark/send IDOR closed (403), traversal and secret probes blocked,
      cross-origin ACAO absent, SQL injection login denied, malformed JSON 400,
      oversized body 400, post cap enforced, unknown community 404, duplicate
      report collapsed, login limiter returns 429.
- [x] Stored XSS probes (display name and post text) render as literal text:
      no injected elements, no script execution, 0 console errors for a clean
      guest boot.
- [x] Member flow: amina login, greeting, 5 tabs, event banner, messages,
      creator portal, settings, hidden ops panel, mobile 390/320 px.
- [x] Database restored after tests: users 6, profiles 6, posts 17
      (10 active, 3 held, 3 restricted, 1 removed; 14 public, 2 connections,
      1 onlyme), likes 6, comments 4, bookmarks 2, community memberships 13,
      cases 6, appeals 1, audit 8, events 3, conversations 2, messages 5,
      knowledge 10, communities 6.

## Verification record — 2026-12-08 (EST) / 2026-12-09 (UTC), v3.1.0

Deployment was in-place: no DB reset, no new service unit, no new dependency.
A pre-upgrade snapshot of the database was taken first
(`data/sakinah.db.pre-v31-20261208-221508`, 212,992 bytes) so the old state is
recoverable.

- [x] Seven files uploaded (`api.py`, `db.py`, `seed.py`, `seed_accounts.py`,
      `server.py`, `bots.py`, `www/index.html`); `sha256sum` on the Pi matched
      all seven local hashes before the restart.
- [x] Restart clean: `sakinah.service` `active`, journal shows
      `seeded: communities, bots, bot posts` then
      `Sakinah server listening on 0.0.0.0:8080 … key=configured`.
- [x] Live HTML byte-identical to `deploy/www/index.html`
      (137,682 bytes, SHA-256 `26525362…`); Cloudflare injects no beacon.
- [x] Removed copy verified absent from the served page: the AI-decider/model
      block, "How Sakinah works", the footer tagline, and the public
      recommendation-removal note. The strings that remain (`tabayyun`,
      `appealable`, "Attention guard") are functional copy — the meta
      description, the author-facing publish toast, feed pacing, and the
      moderation page subtitle — not the deleted marketing blocks.
- [x] Feed payloads leak no moderation fields: `foryou`, `latest`, `popular`,
      `branchout`, `forum`, and `thread` all return zero keys containing
      `moderation`. Notes and states reach the author only through `myposts`
      (verified live as `omar@sakinah.demo`: 5 own posts, all 5 carrying their
      note) and the staff queue.
- [x] Moderation semantics preserved: `latest` still shows the one restricted
      post (visible to its audience); `foryou`/`popular`/`branchout` exclude
      every held, restricted, and removed post.
- [x] Forum live: 23 threads across 15 communities, 16 bot-authored threads
      labelled `bot`; guest replies gated, member replies accepted.
- [x] Paid API placeholder live: `/api/v1/health` 200 without a key,
      `/api/v1/feed` 401 with `request_access` and the plan list, invalid keys
      rejected 401 on both `Authorization: Bearer` and `X-API-Key`, waitlist
      rejects malformed email, and a valid key sees public posts but not
      `onlyme` posts.
- [x] AI status healthy: `key_configured: true`, free-tier models only.
- [x] Stored XSS probe (`<img src=x onerror=alert(1)>` as post text) renders as
      literal text in both the forum list and the thread view; 0 console errors.
- [x] Database after upgrade: users 12, profiles 12 (6 `is_bot`), posts 33
      (26 active, 3 held, 3 restricted, 1 removed; 16 bot-authored), communities
      15, community memberships 58, likes 6, comments 4, bookmarks 2,
      `bot_log` 16, `api_keys` 0, `api_requests` 0, 21 `ix_*` indexes,
      `PRAGMA integrity_check` = ok.
- [x] `pi/` refreshed from the live files; all 13 code files plus
      `www/index.html` are byte-identical to `deploy/` (see `pi/README.md`).

Remaining background work: the bot publisher releases its 8 queued posts over
roughly six hours at 45-minute intervals. `SAKINAH_BOTS=0` disables it.

## App actions (frontend contract)

`POST /api/<action>` where action is one of:
`appeal-file, apirequest, bookmark, comment, comments, communities, community,
conversations, events, feed, follow, forum, join, knowledge, like, me, messages,
mycases, myposts, post, profile-update, read-messages, report, send-message,
start-conversation, thread`.

`POST /api/mod/<action>`: `appeals, queue, decide, appeal-decide, audit`
(the last two are admin-only).

Feed contract: page size 6, request `pass` + `seen` keys
`pass + ":" + id`; response carries `total`, `offset`, `next_offset`,
`has_more`. Held and removed posts are excluded; restricted posts are excluded
from recommendation surfaces. Public payloads never include
`moderation_state` or `moderation_note`; the author's own `/api/myposts`
response does. Endless feed re-passes after the last page. For You and Branch
Out carry `score` and `why`; a greedy diversity pass limits same-author and
same-community streaks.

`GET /api/v1/feed?limit=N` and `GET /api/v1/forum?limit=N` require an API key;
`GET /api/v1/health` is public. The Developer API page posts to
`/api/apirequest`.

## Demo accounts (owner demos only)

`amina|zainab|aisha|fatima|omar|hassan@sakinah.demo` — password
`sakinah-demo`; `hassan` is the moderator. These are seeded fictional accounts
and are deliberately **not advertised in the public UI**.

## Troubleshooting

- **502/1033 from Cloudflare** — `systemctl is-active cloudflared`; check
  `/etc/cloudflared/config.yml` ingress and the tunnel credentials file.
- **Site loads but API 500** — `journalctl -u sakinah -n 100`; the browser
  intentionally receives only `server error`.
- **AI always degraded** — check `secrets/openrouter_key.txt` (600, no
  trailing newline is fine), restart the service, then `curl /ai/status` for
  `key_configured`.
- **Disk full** — `df -h /home`; the Pi has ~446 MB free. The DB is ~200 KB
  plus WAL; rotate/remove old backups if needed.
- **Seeded posts missing** — the original 17 demo posts seed only on an empty
  DB. Forum communities, bots, and launch posts backfill automatically on
  restart; use the reset procedure only if you also want the original demo
  posts recreated.
