# Sakinah — Deployment Runbook (Supabase API + Pi-first pages)

## Live deployment

- **Public URL: https://sakinah.clankerresearch.org** — Cloudflare Worker
  `sakinah-router` (route `sakinah.clankerresearch.org/*`). API and AI traffic
  goes directly to the Supabase Edge Function `sakinah-api`, so it does not
  depend on the Pi. Page and media requests try the Pi origin first (2.5 s for
  pages, 30 s for media) and pass healthy responses through; when the Pi is
  down they are served from the Netlify static SPA
  (`guileless-sunflower-493305.netlify.app`) at the same URL. The DNS record
  stays a proxied CNAME to Netlify, so even a Worker failure falls back to the
  static site (route failure mode: fail open), and Netlify's `_redirects` send
  `/api/*` and `/ai/*` to the same Edge Function. Worker source lives at
  `deploy/cloudflare-worker.js`; API responses carry
  `x-sakinah-node: supabase`, Pi responses `x-sakinah-node: primary`, and
  Netlify responses `x-sakinah-node: fallback`.
- **Pi origin: https://pisakinah.clankerresearch.org** — the Raspberry Pi app
  through Cloudflare Tunnel, now used for pages and `/media/*` only. The
  Edge Function and the Pi share one Supabase database.
- **API: https://tsftbkwvgqswvzbbummx.supabase.co/functions/v1/sakinah-api** —
  Deno Edge Function with the Python action set ported 1:1, custom
  PBKDF2/session auth, ingest, moderation, Salah, AI, and CORS. Sources live in
  `supabase/functions/sakinah-api/` (`index.ts`, `actions.ts`, `feed.ts`,
  `moderation.ts`, `salah.ts`, `ai.ts`, `util.ts`).
- **Current release: Sakinah v4.5.2** - one self-contained frontend, Python
  backend, forum, user-posted shorts with moderated comments, salah reminders
  published by the **Salah Reminders** account (`@salah`) instead of a pinned
  card, public search across posts, people, and communities, a Privacy Policy
  beside the Terms of Service, hackathon demo accounts (**Demo Human 1**–**4**)
  with real posts and shorts, expanded Settings (profile and default audience,
  password change, session management, JSON data export, password-confirmed
  delete account), a completely free, waitlisted read-only API (`/api/v1`),
  and a write-only ingest API (`POST /api/ingest/items`) that lands curated
  scrapes as moderated Curated Feed posts, video embeds, and shorts,
  a prayer-aware feed slowdown, shorts interleaved into the main feed, and
  the **Quran Daily** account (verses + Ramadan/Eid countdowns). The public
  developer API was retired in v4.5.0 (routes 404, page removed). The
  platform is seeded vast and neutral: 108 communities, 1,434 posts, 122
  profiles, and 86 shorts. The product ships **without bots**; separate demo
  services (their own repository) drive gentle engagement and an occasional
  LaunchGood fundraising spotlight through the public API.
- **App server: Raspberry Pi `PiAgent` (10.0.0.227), port 8080** — Python
  3.13.5 in `/home/user/sakinah/.venv`, systemd unit `sakinah.service`
  (**enabled**, **active**, boot-tested).
- **Tunnel: Cloudflare Tunnel `sakinah`**, ID
  `57d12064-a1f6-477b-b717-70a452120332`, `cloudflared` running as systemd
  service `cloudflared` (enabled, active). Config:
  `/etc/cloudflared/config.yml` — ingress
  `pisakinah.clankerresearch.org` → `http://127.0.0.1:8080`,
  `sakinah.clankerresearch.org` → `http://127.0.0.1:8080` (fallback while
  DNS moves), `internal.clankerresearch.org` → `http://127.0.0.1:8090`,
  catch-all 404. Credentials:
  `/etc/cloudflared/57d12064-a1f6-477b-b717-70a452120332.json` (root, 600).
- **DNS zone**: `clankerresearch.org` on Cloudflare. `sakinah` is a proxied
  CNAME to `guileless-sunflower-493305.netlify.app`; `pisakinah` is a proxied
  tunnel CNAME. The old `pi.sakinah` record was removed: it is a second-level
  name that Cloudflare's free certificate does not cover, so `pisakinah` is the
  only Pi hostname.
- **Database: Supabase Postgres `Sakinah`** (`tsftbkwvgqswvzbbummx`,
  us-west-2) through the IPv4 session pooler. 26 public tables; 5,823 rows
  imported from the final Pi snapshot on 2026-12-13. `SAKINAH_PG_DSN` lives in
  `/etc/sakinah.env` (root, 600) and is also embedded as a root-only
  `Environment=` line in `/etc/systemd/system/sakinah.service.d/pg.conf`
  (600). The drop-in copy keeps the service on Postgres even if the env file is
  damaged by a power loss; the backup service has the same DSN in its own
  drop-in. SQLite at
  `/home/user/sakinah/data/sakinah.db` remains the automatic fallback when the
  DSN is unset, but it is no longer the live store.
- **Backups**: `sakinah-backup.timer` runs `pg_backup.py` daily at 03:30
  (±10 min) and keeps 7 SQLite snapshots in `/home/user/sakinah/backups/`.
- **AI**: OpenRouter `nvidia/nemotron-3.5-lightning:free` (decider), with
  `google/gemma-4-31b-it:free` and
  `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` as fallbacks. The live
  key is the Supabase Edge Function secret `OPENROUTER_API_KEY` (Dashboard →
  Edge Functions → Secrets); the Pi keeps a copy at
  `/home/user/sakinah/secrets/openrouter_key.txt` (chmod 600) for its local
  fallback server. `/ai/status` reports `key_configured: true` on both public
  hosts.

## Architecture

```
Browser
  │  HTTPS
  ▼
Cloudflare edge
  ├── sakinah.clankerresearch.org ──► Worker sakinah-router
  │                                     ├── /api/*, /ai/* ──► Edge Function sakinah-api
  │                                     │                      └── Supabase Postgres
  │                                     ├── Pi healthy ──┐
  │                                     └── Pi down ──► Netlify static SPA
  │                                                     (_redirects: API → Edge Function)
  └── pisakinah.clankerresearch.org ──► cloudflared (Pi, systemd) ◄──┘
                                          │  http://127.0.0.1:8080
                                          ▼
                                     server.py (ThreadingHTTPServer)
                                       ├── GET /            www/index.html
                                       ├── GET /media/*     uploaded media
                                       ├── POST /api/*      legacy local fallback API
                                       ├── POST /ai/decide  draft moderation
                                       └── GET  /ai/status  public health
                                          │
                                          ├── Supabase Postgres (primary)
                                          ├── data/sakinah.db (fallback)
                                          └── secrets/openrouter_key.txt
```

### Why the database is managed, not self-hosted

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

That path was taken on 2026-12-13: `db.py` grew a thin Postgres adapter and the
live store moved to managed Supabase, while SQLite stays as the automatic
fallback. Self-hosting the stack on the Pi is still the wrong call — it would
compete with the app for RAM and the last few hundred MB of the SD card.

## Runtime layout on the Pi (`/home/user/sakinah/`)

```
server.py                   HTTP server, routing, headers, rate limits
api.py                      app + moderator actions and authorization
auth.py                     PBKDF2 password hashing, hashed session tokens
db.py                       schema, connections, SQLite/Postgres adapter
pg_backup.py                nightly Postgres -> SQLite snapshot (timer)
moderation.py               deterministic detectors, cases, audit
ai.py                       OpenRouter chain, deadlines, fail-safe
api_keys.py                 issue / list / revoke /api/v1 keys (CLI)
ingest_keys.py              issue / list / revoke ingest keys (CLI)
seed.py                     seed runner (vast seed, idempotent)
seed_vast.py                vast neutral seed: members, communities, posts,
                            shorts, engagement (deterministic ids), no bots
sakinah.service             systemd unit
www/index.html              the entire frontend
.venv/                      Python venv with psycopg (Postgres mode)
secrets/openrouter_key.txt  chmod 600, never in git
data/sakinah.db             SQLite (fallback, never in git)
backups/                    nightly Postgres snapshots (never in git)
```

Runtime configuration outside the app directory:

- `/etc/sakinah.env` (root, 600) — `SAKINAH_PG_DSN` for Supabase.
- `/etc/systemd/system/sakinah.service.d/pg.conf` — loads the env file and
  runs `/home/user/sakinah/.venv/bin/python server.py`.
- `/etc/systemd/system/sakinah-backup.{service,timer}` — nightly backup.

`www/` is read-only to the service (`ReadOnlyPaths`). `data/` is writable by
`user`. The unit sets `UMask=0077`, so the database and any WAL files are
created owner-only.

## First-time install / restore

Prerequisite: Python 3.13. SQLite fallback mode uses only the standard
library; Postgres mode needs a venv with `psycopg`.

```bash
# on the Pi, as the app user
mkdir -p /home/user/sakinah/{www,secrets,data,backups}

# upload deploy/*.py, deploy/sakinah.service, deploy/www/index.html
# into /home/user/sakinah/ (www/index.html into www/)

# Postgres driver (skip for SQLite-only installs)
python3 -m venv /home/user/sakinah/.venv
/home/user/sakinah/.venv/bin/pip install "psycopg[binary]"

# write the OpenRouter key (owner-only)
printf '%s' 'sk-or-v1-...' > /home/user/sakinah/secrets/openrouter_key.txt
chmod 600 /home/user/sakinah/secrets/openrouter_key.txt

# install the boot-enabled service
sudo cp /home/user/sakinah/sakinah.service /etc/systemd/system/sakinah.service
sudo systemctl daemon-reload
sudo systemctl enable --now sakinah.service
```

To use Supabase, add the DSN and the drop-in shown in the migration section
below. Without them the service runs on SQLite exactly as before.

Then point the Cloudflare Tunnel ingress at `http://localhost:8080` and verify:

```bash
systemctl is-enabled sakinah cloudflared
systemctl is-active sakinah cloudflared
curl -s http://127.0.0.1:8080/ai/status
curl -sI http://127.0.0.1:8080/ | head
```

The first start creates `data/sakinah.db` and seeds the vast platform (108
communities, 1,150 posts, 26 shorts, 53 members; no bots). If
`secrets/openrouter_key.txt` is absent, the app still runs: deterministic
moderation decides, knowledge uses keyword matching, and the UI shows the AI as
not configured.

## Updating an existing install

1. Upload changed files to `/home/user/sakinah/` (flat, next to `server.py`).
   From Windows, `Set-SCPItem` in Posh-SSH works (the parameter is `-Path`, not
   `-LocalPath`); **Posh-SSH 4.0.0's `Set-SFTPItem` is broken** (`Object
   reference not set…`) — use SCP or the native `scp.exe` instead. Verify each
   upload with `sha256sum` against the local hash before restarting.
2. `sudo systemctl restart sakinah.service`. Startup applies forward-only
   schema migrations and idempotent seed backfills. Existing users, sessions,
   and API keys are never modified by a plain restart. v4.0.0 removed the bot
   publisher and the seed's bot backfills; the schema retains the legacy
   `is_bot` column and `bot_log` table for compatibility.
3. **Retiring legacy bots (v4.0.0 upgrade path):** on an install seeded before
   v4.0.0, six `is_bot = 1` profiles and their posts still exist. After the
   restart, run `python3 _retire_bots.py --retire` on the Pi (from
   `/home/user/sakinah`). It takes a consistent backup first, then deletes only
   bot-authored rows and the bot profiles — human accounts, sessions, and API
   keys are untouched.
4. For a **full content reset**: stop the service, run
   `python3 _wipe_content.py --wipe` — it takes a consistent SQLite backup
   first, then empties every content table and removes bot profiles while
   preserving human accounts, sessions, and API keys — then start the service,
   which re-seeds the vast platform from `seed_vast.py`. The wipe is idempotent
   and safe to re-run.
5. Verify: `systemctl is-active sakinah`, `curl -s localhost:8080/ai/status`,
   check `journalctl` for `seeded: …`, and compare `sha256sum` on the Pi with
   the hashes in `pi/README.md`.
6. Refresh `pi/` from the deployed files and update `pi/README.md`, so the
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

### Reset or re-seed the database

Two supported paths:

- **In-place content reset (preferred, keeps accounts):** stop the service, run
  `python3 _wipe_content.py --wipe` — it takes a consistent backup first,
  empties every content table, removes bot profiles, and preserves human
  accounts, sessions, and API keys — then start the service, which re-seeds the
  vast platform from `seed_vast.py`.
- **Full reset to a blank file:** stop the service, move `sakinah.db` aside,
  remove the WAL/SHM files, and start the service — it creates and seeds a
  fresh vast DB.

```bash
sudo systemctl stop sakinah.service
cd /home/user/sakinah/data
mv sakinah.db sakinah.db.bak-$(date +%Y%m%d-%H%M%S)
rm -f sakinah.db-wal sakinah.db-shm
sudo systemctl start sakinah.service   # creates + seeds a fresh vast DB
```

The seed is idempotent: it skips duplicate accounts, communities, and posts
whenever data already exists. Forward-only schema migrations (including the
v3.2 `shorts` / `short_likes` tables and their indexes) are in `db.migrate()` /
`db.init()`. v4.0.0 adds no schema change; it removes the bot publisher from
`server.py` and the bot backfills from `seed.py`.

## Demo bot service (separate repository)

- **The product ships with no bots.** `server.py` starts no bot worker,
  `seed.py` seeds no bot accounts or posts, and `bots.py` no longer exists.
  The `profiles.is_bot` column and `bot_log` table remain only for schema
  compatibility with older databases.
- Demo engagement is provided by `Sakinah-Bots`, a separate stdlib-only HTTP
  client in its own repository. It creates **ordinary accounts** through
  `/api/signup` (no `is_bot` flag) and then uses `/api/feed`, `/api/follow`,
  `/api/join`, `/api/like`, `/api/comment`, `/api/bookmark`, and `/api/post`
  exactly like a browser.
- It never touches SQLite, never authors shorts, and never sends private
  messages. `data/state.json` records what each account already did, so a
  restart does not repeat likes, follows, comments, or posts. Account passwords
  are derived from a local `data/bot_secret.txt` (600) with HMAC-SHA256; no
  plaintext passwords are stored.
- On the Pi it runs as `sakinah-bots.service` from
  `/home/user/sakinah-bots/`, with `SAKINAH_BASE_URL=http://127.0.0.1:8080`
  and a default 45-second jittered interval. Stopping the service leaves the
  platform unchanged.

## Retiring legacy bots

`_retire_bots.py` (operational helper, gitignored) removes the six legacy
`is_bot = 1` profiles, their posts, and their bot rows from an older database
without a full content wipe:

```bash
python3 _retire_bots.py            # dry run: report what would go
python3 _retire_bots.py --retire   # backup, then delete only bot rows
```

Human accounts, sessions, API keys, and all member content are preserved.

## Shorts

- User-posted only. `short-post` still refuses legacy `is_bot` accounts with
  403. The viewer is a full-screen vertical swipe surface (wheel, touch, and
  keyboard paging) with a like button and a view counter.
- `POST /api/shorts` pages 20 at a time (`SHORTS_PAGE`); after the last page it
  returns `has_more: false` and `end_message: "No more shorts"`. The seeded set
  is 26 shorts, so page 2 is the end.
- A short is `text` (max `SHORTS_MAX_CHARS` = 300) plus one of 26 gradients
  (`SHORTS_PALETTES`); the palette is chosen client-side and stored. Text is
  stored raw and rendered through the frontend `esc()` helper, so stored XSS is
  inert.
- `short-post`, `short-like`, and `short-view` are **not** in `PUBLIC_ACTIONS`,
  so the server gate 401s guests; only `shorts` (read) is public. Public short
  payloads carry `id, text, palette, views, created_at, author, likes,
  liked_by_me` and never any `moderation_*` key.
- Shorts live in dedicated `shorts` + `short_likes` tables so feed queries never
  filter a second content type.

## API v1 (retired in v4.5.0)

The public developer API was **removed**: every `/api/v1/*` route now
returns 404 and the Developer API page/nav entries are gone. The sections
below are retained only as history. The write-only ingest API (next
section) is unaffected and remains the only programmatic surface.

- `GET /api/v1/health` is public: service name, version, `status:
  free-waitlist`, `pricing: free`, `access: waitlisted — keys are issued by
  hand`, and the endpoint list.
- Keyed endpoints: `/feed`, `/forum`, `/thread?id=`, `/communities`,
  `/community?id=`, `/profile?username=` (or `?id=`), and `/shorts`.
- Auth: `Authorization: Bearer <key>` or `X-API-Key: <key>`. Missing or
  revoked keys return 401; unknown ids/profiles return 404.
- Send a descriptive `User-Agent`. Cloudflare blocks some default library
  agents (for example `Python-urllib/3.13`) at the edge with error 1010, before
  the request reaches the app. `curl`, browsers, and named clients work.
- Pagination: `limit` (default 20, max 50) and `offset` (default 0). Responses
  carry `meta: {count, limit, offset, next_offset, has_more, plan}`.
- Issue, list, and revoke keys with the CLI:

  ```bash
  python3 api_keys.py issue --name "partner" --plan free
  python3 api_keys.py list
  python3 api_keys.py revoke --id <key-id>
  python3 api_keys.py revoke --key <plaintext-key>
  ```

  The plaintext key is printed **once**; SQLite stores only its SHA-256 hash.
  There is a single free tier; the `plan` column records only `free`.
- The v1 surface returns active public content only. Private, connections-only,
  only-me, held, restricted, and removed content is never included, and no
  `moderation_*` field ever appears.
- The Developer API page still collects waitlist requests into `api_requests`.

## Ingest API (write-only)

Curated scrapes land in the product through `POST /api/ingest/items`,
authenticated by a dedicated ingest key (separate from read-only `/api/v1`
keys). `GET /api/ingest/health` is public.

- Auth: `Authorization: Bearer <key>` or `X-API-Key: <key>`. Keys are random
  `sk-ingest-...` strings; SQLite stores only SHA-256 hashes. Issue, list,
  and revoke with `python3 ingest_keys.py ...`. Missing or revoked keys
  return 401.
- Body: `{"items": [...]}` (max 50 per request; 64 KB body cap). Each item:
  `id` (external, for dedupe), `origin_platform`, `kind`
  (`post` | `video` | `short`), `title`, `body`, `media_url` (videos),
  `author_name`, optional `community` (name). The response carries
  `accepted` / `held` / `duplicates` / `errors` counts.
- Items are authored by the locked **Curated Feed** service account
  (`@curated`, created at first use) with a `Source: <platform> · <author>`
  footer. The deterministic moderation scan runs first; held/restricted
  rows are stored but never distributed. Re-uploading an external id is a
  counted duplicate, never a second row (`ingest_items` table).
- `video` posts carry `media_url`; the frontend embeds YouTube-nocookie
  iframes (CSP `frame-src` scoped to that host). `short` items become text
  shorts (≤300 chars, palette derived from the external id).
- Rate limit: 60/min per client IP. The reference client is
  `sakinah_colab_curator.ipynb` (repo root), which grades scrapes with the
  Barakah Score before uploading.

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

## Supabase + Netlify migration — 2026-12-13

The public site and the shared data layer moved off the SD card without a
database reset. The Pi stays online as a full second instance.

- **Supabase project**: `Sakinah` (`tsftbkwvgqswvzbbummx`, us-west-2). The
  supplied UUID/array schema was replaced with the TEXT-based 26-table schema
  in `supabase-schema.sql`; `scripts/pg_apply_schema.py` is the idempotent
  applier. The DSN uses the **session pooler** because the direct host is
  IPv6-only:
  `postgresql://postgres.tsftbkwvgqswvzbbummx:...@aws-1-us-west-2.pooler.supabase.com:5432/postgres`.
- **Adapter**: `db.py` keeps the original SQL and translates `?` placeholders,
  `INSERT OR IGNORE`, and `LIKE` for Postgres. `SAKINAH_PG_DSN` selects
  Postgres; unset means the original SQLite file, so a broken DSN cannot take
  the app down permanently.
- **Pi runtime**: `/etc/sakinah.env` (root, 600) holds the DSN; the drop-in
  `/etc/systemd/system/sakinah.service.d/pg.conf` loads it and runs
  `/home/user/sakinah/.venv/bin/python server.py`. The venv contains
  `psycopg` 3.3.10 (29 MB). `sakinah` and `cloudflared` are enabled and active.
- **Data import**: the final consistent snapshot
  (`deploy/data/sakinah-live-final.db`, 1,434 posts / 122 users at 16:59 EST)
  was imported with `scripts/pg_import.py`: **5,823 rows**, and every table
  count matches the snapshot (users 122, posts 1,434, likes 2,218, comments
  392, shorts 86, short_comments 5, bookmarks 383, follows 271,
  community_members 654, moderation_cases 4, appeals 1, ingest_keys 1).
- **Netlify**: project `guileless-sunflower-493305`, live at
  `https://guileless-sunflower-493305.netlify.app` and
  `https://sakinah.clankerresearch.org` (Cloudflare proxy in front).
  `netlify-dist/_redirects` sends `/api/*` and `/ai/*` to
  `https://tsftbkwvgqswvzbbummx.supabase.co/functions/v1/sakinah-api`;
  everything else is the SPA, and `/media/*` is served from the deployed
  `netlify-dist/media` copy (32 clips, 5.9 MB mirrored from
  `/mnt/sdcard/media`) instead of proxying the Pi. Refresh that copy when new
  clips are added. Rebuild the upload with
  `Compress-Archive -Path netlify-dist\* -DestinationPath sakinah-netlify.zip -Force`.
- **Pi origin**: `https://pisakinah.clankerresearch.org` is a proxied CNAME to
  the `sakinah` tunnel (`57d12064-a1f6-477b-b717-70a452120332.cfargotunnel.com`),
  added to the tunnel ingress. Cloudflare's free certificate covers
  first-level subdomains, so use `pisakinah`, not `pi.sakinah`.
- **Failover**: Cloudflare Worker `sakinah-router` (free plan) on route
  `sakinah.clankerresearch.org/*`. API and AI requests go straight to the
  Supabase Edge Function with a 90 s ceiling (covers slow AI review and pooled
  writes); a failure returns a clean JSON 503 tagged
  `x-sakinah-node: supabase` instead of silently hitting the Pi. Pages use a
  2.5 s cutoff and media 30 s against the Pi; if the Pi is down the Worker
  serves the Netlify SPA, and redirects to netlify.app only if Netlify itself
  fails. Worker failures are set to **fail open**, so requests proceed to the
  Netlify origin underneath the route, where `_redirects` still point the API
  at Supabase. The `sakinah` CNAME stays pointed at Netlify. Source:
  `deploy/cloudflare-worker.js`. Verified on 2026-12-13: the main domain and
  the direct netlify.app host both return feed/communities/AI data from
  Supabase while pages stay `x-sakinah-node: primary` from the Pi.
- **Pi resilience**: Wi-Fi powersave is off and NetworkManager retries the
  connection forever; `sakinah` and `cloudflared` are enabled at boot with
  `Restart=always`. cloudflared exposes `http://127.0.0.1:20241/ready`
  (`metrics:` in `/etc/cloudflared/config.yml`), and
  `sakinah-tunnel-watchdog.timer` checks it every minute. Two consecutive
  non-ready checks restart `cloudflared`, which clears the stale-QUIC state
  left by a Wi-Fi drop. The unit and `/usr/local/bin/sakinah-tunnel-watchdog`
  are enabled on the Pi. Tested on 2026-12-13 by stopping the tunnel: the
  main page served Netlify, and the watchdog restored the tunnel and
  `x-sakinah-node: primary` without intervention.
- **Backups**: `pg_backup.py` + `sakinah-backup.timer` run daily at 03:30 and
  keep 7 SQLite snapshots in `/home/user/sakinah/backups/`. A manual run on
  the Pi produced 5,825 rows / 796 KB in about 4 s.
- **Verification**: read-only parity against the Pi is exact (parsed JSON) for
  feed, forum, thread, comments, communities, community, knowledge, events,
  shorts, search, person, and the Salah payload. Write tests with throwaway
  accounts passed signup through delete-account, plus moderator inbox, reply,
  and audit denial; all test rows were removed afterwards. The main domain and
  direct netlify.app host return feed, communities, and AI status from the Edge
  Function (`x-sakinah-node: supabase`) while pages stay Pi-first
  (`x-sakinah-node: primary`). The SQLite regression suites (`_test_seed.py`,
  `_test_api.py`, `_test_http.py`) still pass.
- **Caveats**: Supabase's dashboard still reports the project as "Unhealthy"
  even though SQL and the pooler work; monitor it. Netlify shows
  "Waiting on DNS propagation" for its Let's Encrypt certificate while the
  CNAME is proxied by Cloudflare — visitors use Cloudflare's certificate and
  the site is up, but switching the record to DNS-only later would let
  Netlify issue its own cert. The Pi root card is 90 % used (679 MB free);
  keep media off it.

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

## Verification record — 2026-12-08 (EST) / 2026-12-09 (UTC), v3.2.0

Deployment was in-place with a one-off content wipe and vast re-seed: no DB
reset to a blank file, no new service unit, no new dependency. A consistent
pre-wipe backup was taken first (`data/sakinah.db.pre-wipe-20261208-234816`) so
the old v3.1 state is recoverable.

- [x] Ten files uploaded (`api.py`, `ai.py`, `bots.py`, `db.py`,
      `moderation.py`, `seed.py`, `seed_vast.py`, `server.py`,
      `www/index.html`, `_wipe_content.py`); `sha256sum` on the Pi matched all
      ten local hashes before the restart. The four v3.1 seed modules
      (`seed_accounts.py`, `seed_posts.py`, `seed_moderation.py`,
      `seed_extra.py`) were removed from the Pi.
- [x] Wipe verified on a seeded-DB copy first, then applied to production: all
      18 content tables emptied, 6 bot profiles + user/session rows removed,
      6 human demo accounts and their sessions preserved, backup written before
      any destructive change.
- [x] Restart clean: `sakinah.service` `active`, journal shows
      `seeded: members, communities, memberships, posts, shorts, engagement,
      bots, bot posts` then `Sakinah server listening on 0.0.0.0:8080 …
      key=configured`.
- [x] Live HTML byte-identical to `deploy/www/index.html`
      (146,205 bytes, SHA-256 `087e54f0…`); Cloudflare injects no beacon.
- [x] De-branding verified absent from the served page: `tabayyun`, "How
      Sakinah works", "public edition", the `49:6` footer tagline, and
      "Jazakallahu" are all gone. The AI-decider/model block and the public
      recommendation-removal note were removed in v3.1 and stay removed.
- [x] Shorts live: a guest reads `shorts` (page 1 = 20, `has_more: true`), page
      2 returns 6 shorts with `has_more: false` and `end_message: "No more
      shorts"`; the guest feed works. Guests are 401'd (`{"error":"auth
      required"}`) on `short-post`, `short-like`, and `short-view`; a member
      (`amina@sakinah.demo`) can post, like, and view; a bot gets 403 on
      `short-post`. No `moderation_*` key appears in any shorts or feed payload.
- [x] Owner demo account intact after the wipe: `amina@sakinah.demo` login
      returns 200 + token; `/api/me` returns `amina` / "Amina Yusuf",
      `is_bot: false`, `postCount: 6`.
- [x] Database after upgrade: users 65, profiles 65 (6 `is_bot`; 59 human incl.
      the 6 owner demo accounts), posts 1,166 (16 bot-authored), communities
      108, community memberships 195, likes 890, comments 320, bookmarks 160,
      follows 225, shorts 26, `short_likes` 0, `bot_log` 16, `api_keys` 0,
      `api_requests` 0, sessions 6, 23 tables, `PRAGMA integrity_check` = ok.
- [x] `pi/` refreshed from the live files; all 11 code files plus
      `www/index.html` are byte-identical to `deploy/` (see `pi/README.md`).

## Verification record — 2026-12-09 (EST) / 2026-12-10 (UTC), v4.0.0

Deployment was in-place: no DB reset, no schema change, and no new product
dependency. The legacy-bot retirement took a consistent backup first
(`data/sakinah.db.pre-bot-retire-20261209-221202`).

- [x] Six files uploaded (`api.py`, `server.py`, `seed.py`, `api_keys.py`,
      `_retire_bots.py`, `www/index.html`); `sha256sum` on the Pi matched all
      six local hashes before the restart. `api.py` and `seed_vast.py` were
      re-uploaded later with the private-community guard and the membership
      fix; both hashes matched before the final restart.
- [x] Legacy bots retired with `_retire_bots.py --retire`: 6 bot profiles,
      24 bot-authored posts, and 18 bot memberships removed; 0 bot profiles
      remain. Human accounts, sessions, and API keys were preserved;
      `PRAGMA integrity_check` = ok. `bots.py` was deleted from the Pi.
- [x] Restart clean: `sakinah.service` `active`, no seed line (data already
      present), no bot worker, and `Sakinah server listening on 0.0.0.0:8080 …
      key=configured`.
- [x] Live HTML byte-identical to `deploy/www/index.html`
      (147,087 bytes, SHA-256 `1a9a4950…`); Cloudflare injects no beacon.
- [x] `/api/v1` live with a temporary hand-issued key: `/health` 200 without a
      key; `/feed` 401 without one; `/feed` (pagination advances), `/forum`,
      `/thread`, `/communities`, `/community`, `/profile`, and `/shorts` all
      200 with `meta.limit/offset/next_offset/has_more/plan`; unknown profile
      404; revoked key 401. Responses contained only active public content and
      no `moderation_*` fields. All smoke keys were revoked and their rows
      removed; `api_keys` is empty.
- [x] Edge note: Cloudflare rejects the default `Python-urllib/3.13` agent with
      error 1010; a descriptive `User-Agent` works. This is documented on the
      Developer API page and in this runbook.
- [x] Separate demo service deployed at `/home/user/sakinah-bots/`, systemd
      unit `sakinah-bots` **enabled** and **active**. It created six ordinary
      accounts through `/api/signup` (`is_bot = 0`), then warm-up followed 12
      members and joined communities; paced engagement followed (5 likes,
      3 comments, and 1 post captured). It authored 0 shorts;
      `bot_secret.txt` and `state.json` are `600`.
- [x] A restart after the demo signups exposed a seed quirk: membership picks
      depended on the full member list, so six new accounts shifted the RNG and
      added three more communities to each existing member. Fixed in
      `seed_vast.ensure_memberships` with a per-user RNG that skips members who
      already have at least three communities. A further restart inserted
      nothing and left per-user counts unchanged.
- [x] Database at verification: profiles 65 (59 product + 6 demo-service
      accounts; 0 `is_bot`), posts 1,151, shorts 26, likes 895, comments 323,
      bookmarks 160, follows 237, memberships 381, `bot_log` 0, `api_keys` 0,
      `PRAGMA integrity_check` = ok.
- [x] `pi/` refreshed from the live files; all 9 Python files, the service
      unit, and `www/index.html` are byte-identical to `deploy/` (see
      `pi/README.md`), and `bots.py` is gone from the snapshot.

## Verification record - 2026-12-10, v4.1.0

Deployment was in-place: no DB reset, no new product dependency, and a
consistent backup at `data/sakinah.db.pre-v41-20261209-232623` before the
schema change.

- [x] Three files uploaded (`api.py`, `db.py`, `www/index.html`); `sha256sum`
      on the Pi matched the local hashes:
      `api.py d7ddc68f...f14a` (67,080 bytes),
      `db.py ebccb6b1...f2f4` (12,706 bytes),
      `www/index.html 8cfec62e...00e0` (162,340 bytes). `py_compile` passed on
      the Pi before the restart.
- [x] `sakinah.service` restarted cleanly on 2026-12-10; the journal shows
      `Sakinah server listening on 0.0.0.0:8080`. The new
      `short_comments` table and both indexes exist; `PRAGMA integrity_check`
      returned `ok`.
- [x] Live HTML is byte-identical to `deploy/www/index.html` (SHA-256
      `8cfec62e...00e0`, 162,340 bytes). The served page contains
      **Salah reminders** and **Terms of Service**; the strings ` Pi`,
      `Pi `, "Raspberry", and "Pi-native" are absent from the production
      frontend. (The deployment runbook necessarily still names the hardware.)
- [x] Feed contract: `POST /api/feed` returns 5 `salah.prayers` and the
      timezone-honest note; `/api/v1/feed` carries the same object.
- [x] Shorts comments: `POST /api/short-comments` is public for reads;
      `POST /api/short-comment` is 401 for guests and member-only for writes;
      benign text is `allow` and appears immediately, harmful text is held and
      never appears in the public list. Counts are exposed as
      `short.comments`, and no `moderation_*` key leaks into a public payload.
      A live browser pass as **Demo Human 1** posted one benign comment, saw
      the panel count change to 1, and the comment rendered with the demo
      label; it is the one `short_comments` row in the count below.
- [x] Terms of Service is reachable from the auth dialog, the desktop rail,
      and Settings; the document names `legal@clankerresearch.org`, content
      ownership, consent-based audiences, moderation/appeals, the early-access
      API, and the LaunchGood fundraising disclosure.
- [x] Local suites pass: `_test_seed.py`, `_test_api.py` (including the new
      comment and salah probes), and `_test_http.py` (guest gates, Public
      `short-comments`, and the Terms/salah/Pi-free page checks).
- [x] Owner demo labels: `amina`, `zainab`, `aisha`, and `fatima` now display
      as exactly **Demo Human 1**, **Demo Human 2**, **Demo Human 3**, and
      **Demo Human 4**. `/api/me` for `amina` returns that display name, role
      `member`, and `is_bot: false`. The seeded moderator (`hassan`) and owner
      (`omar`) accounts were left named; the separate demo-service accounts are
      untouched.
- [x] Separate LaunchGood spotlight service deployed at
      `/home/user/sakinah-bots/`, unit `sakinah-launchgood` **enabled** and
      **active**, credentials and account secret `600`. It created the
      clearly-labelled **LaunchGood Spotlight** account, published one
      `type: "fundraiser"` post with a live campaign link, and the feed
      payload shows the type and the account name. The post text says Sakinah
      does not process donations. It is not part of the product repo. A live
      browser pass confirmed the gold **Fundraising spotlight** chip, the
      linkified campaign URL, and the disclosure line in the rendered post.
- [x] Database at verification: users/profiles 66 (53 seed members + 6 owner
      demo humans + 6 demo-service humans + the LaunchGood spotlight; 0
      `is_bot`), posts 1,192 (1 fundraiser), shorts 26, `short_comments` 1,
      likes 1,128, comments 383, bookmarks 325, follows 250, memberships 477,
      `api_keys` 0, `bot_log` 0, `PRAGMA integrity_check` = ok. Engagement
      counts move while the demo service runs; the structural counts are the
      meaningful ones.
- [x] `pi/` refreshed from the live files; `api.py`, `db.py`, and
      `www/index.html` are byte-identical to `deploy/` (see `pi/README.md`).

## Verification record - 2026-12-10, v4.2.0

Deployment was in-place: no DB reset, no schema change, and no new product
dependency. Four product files were uploaded/added (`api.py`, `server.py`,
`salah.py`, `www/index.html`); `sha256sum` on the Pi matched the local hashes.

- [x] Pi hashes after the follow-up fixes: `api.py 3f36264a...c1ef2a`
      (72,829 bytes), `server.py e2bcfaf4...c6cdeb` (22,892),
      `salah.py 6130a73c...7d5842` (4,694),
      `www/index.html a5edeb53...c7be71` (176,490). `py_compile` passed
      before each restart; `sakinah.service` is **active** and `/ai/status`
      reports the key configured.
- [x] The **Salah Reminders** account exists as `@salah` (display name exact,
      role `member`, `is_bot` 0, locked password hash, no login). It published
      five deterministic posts for the local day (Fajr through Isha); repeat
      feed/search requests create no duplicates. Each post uses
      `type: "salah"`, carries the timezone-honest note, and exposes no
      `moderation_*` field in a public payload.
- [x] The pinned feed card is gone: the SPA contains no `salah-card` or
      `salah-slot`, and reminders render as ordinary posts from the account
      with a **Salah reminder** chip. The legacy five-prayer object remains in
      `/api/feed` and `/api/v1/feed` for early API clients.
- [x] Search is public: `POST /api/search` finds posts, people, and
      communities; `%` and `_` are treated literally; held posts and
      private-community content are excluded; queries shorter than two
      characters return an empty 200. `POST /api/person` returns a public
      profile plus its active public posts, and 404s an unknown username. The
      topbar search form, rail Search link, results page, and clickable author
      names are live.
- [x] Privacy Policy is reachable from the auth dialog, the rail, the Terms
      view, and the API page. It covers account/content/interaction/moderation
      data, local storage, AI review through OpenRouter, Cloudflare and
      LaunchGood processors, retention, rights, children, and
      `legal@clankerresearch.org`. The Terms now link the policy and the SPA
      reports **Sakinah v4.2.0**.
- [x] Local suites pass: `_test_seed.py`, `_test_api.py` (salah account,
      search escaping/visibility, person profile, community feed scoping, plus
      the existing probes), `_test_http.py` (guest feed/search/person,
      privacy/search/salah-free page checks), and the JS syntax check.
- [x] Live browser pass at `https://sakinah.clankerresearch.org/` as
      **Demo Human 1**: header search for `Fajr` returned the reminder post;
      the author button opened `@salah` with five public posts; the Privacy
      Policy rendered with the OpenRouter disclosure; no console errors. The
      live HTML is byte-identical to `deploy/www/index.html`
      (`a5edeb53...c7be71`, 176,490 bytes).
- [x] Demo-capture regression pass: community pages could show zero posts
      because `act_community` filtered the global latest 60 and `load_posts`
      capped the pool globally at 300. `load_posts(..., community_id=)` now
      scopes in SQL before the limit, so the live **Translation Notes**
      community (`vast-c-033`) returns all 34 of its posts, and `_test_api.py`
      asserts a community detail returns `min(count, 60)` of its own posts.
      The short-comment timestamp now renders as `· 1 hour ago`, so it no
      longer collides with the display name. Both files were re-uploaded,
      `py_compile` passed, and `sakinah.service` restarted cleanly.
- [x] Database at verification: users/profiles 67 (the 66 above plus the Salah
      Reminders account), posts 1,197 (1 fundraiser + 5 salah), shorts 26,
      `short_comments` 1, likes 1,131, comments 383, bookmarks 329, follows
      250, memberships 480, `api_keys` 0, `bot_log` 0,
      `PRAGMA integrity_check` = ok. Engagement counts move while the demo
      service runs; the structural counts are the meaningful ones.
- [x] `pi/` refreshed from the live files; all ten Python files, the service
      unit, and `www/index.html` are byte-identical to `deploy/` (see
      `pi/README.md`).

## Verification record - 2026-12-11, v4.3.0

Deployment was in-place: no DB reset, no new product dependency, and a
consistent backup at `data/sakinah.db.pre-v43-20261211` before the restart.
The only schema change is the `profiles.default_audience` column (forward-only
`ensure_column` migration in `db.init()` / `db.migrate()`).

- [x] Six files uploaded (`api.py`, `server.py`, `db.py`, `auth.py`,
      `api_keys.py`, `www/index.html`) plus the one-off `demo_content.py`;
      `sha256sum` on the Pi matched all seven local hashes before the restart:
      `api.py 5b1853e6...771c26` (81,662 bytes),
      `server.py fc0c745c...a3103c` (23,143), `db.py 8118e423...9dd8`
      (12,995), `auth.py 78510878...57d` (2,965),
      `api_keys.py a14a0aa1...29` (3,552),
      `www/index.html d2d6bb2f...ca22` (186,146). `py_compile` passed on the
      Pi; `sakinah.service` restarted cleanly and is **active**;
      `/ai/status` reports the key configured.
- [x] Judge demo accounts: `demo_content.py` ran on the Pi (idempotent —
      finds/updates the existing `amina`/`zainab`/`aisha`/`fatima` profiles)
      and set the judge logins shown on the sign-in dialog
      (`sakinah-judge-1`..`4`), refreshed bios/interests, joined each member
      to their post communities, and created through the normal API path
      **8 posts** (2 per member, all `allow`), **4 shorts** (1 per member),
      and **2 short comments**. A live HTTPS pass confirmed all four logins:
      `/api/me` returns exactly **Demo Human 1**–**4** with post counts
      8/15/4/10.
- [x] Settings expanded: profile editing (display name, bio, interests) and a
      default-audience select (`profile-update` accepts `default_audience`;
      the composer applies it and `post` falls back to it server-side);
      `change-password` verifies the current password and revokes other
      sessions (current session kept via the threaded token hash);
      `sessions` lists live sessions with the current one flagged;
      `revoke-session` removes one by id or all others;
      `export-data` returns a JSON copy of profile, posts, comments, shorts,
      and counts. `_test_api.py` probes all of it, including the
      session-revocation and password-change behavior.
- [x] Delete account: `delete-account` requires the account password, refuses
      the `@salah` service account and admin accounts, and cascades in FK-safe
      order (children first, then profile and user) with detached
      (NULL-owner) communities/events/API requests. The probe verifies wrong
      password → 401 and a full cascade on a throwaway member.
- [x] API is free and waitlisted: `/api/v1/health` reports
      `status: free-waitlist`, `pricing: free`; the 401 payload carries the
      same fields instead of plan tiers; `apirequest` always stores
      `plan: free`; `api_keys.py` issues a single free tier. The Developer API
      page no longer shows paid tiers ($29/$199 removed); one Free card plus
      the waitlist form remain.
- [x] Local suites pass: `_test_seed.py`, `_test_api.py` (including the new
      account-settings, delete-account, and free-plan probes),
      `_test_http.py` (guest 401s for the five new actions; judge-card,
      delete-account, free-API, and v4.3.0 page checks), `py_compile`, and
      the JS syntax check. A browser pass as **Demo Human 1** confirmed the
      judge card one-click login, the new Settings sections, the sessions
      list with "this device", and the delete-account confirm; the API page
      renders the Free card with no paid tiers.
- [x] Live HTML is byte-identical to `deploy/www/index.html`
      (`d2d6bb2f...ca22`, 186,146 bytes); the SPA reports **Sakinah v4.3.0**
      and still makes no Pi mention.
- [x] Database at verification: profiles 67, posts 1,216, shorts 30,
      `short_comments` 3, `PRAGMA integrity_check` = ok. Engagement counts
      move while the demo services run; the structural counts are the
      meaningful ones.
- [x] `pi/` refreshed from the live files; all ten Python files, the service
      unit, and `www/index.html` are byte-identical to `deploy/` (see
      `pi/README.md`). `demo_content.py` stays a deploy-side helper, not part
      of the running service.

## Verification record - 2026-12-11, v4.4.0

Deployment was in-place: no DB reset, no new product dependency, and a
consistent backup at `data/sakinah.db.pre-v44-20261211` before the restart.
Schema additions are forward-only: `ingest_keys` + `ingest_items` tables and
`posts.media_url` (`ensure_column` in `db.init()` / `db.migrate()`). The
`@curated` ingest account is created lazily at first ingest (like `@salah`).

- [x] Five files uploaded (`api.py`, `server.py`, `db.py`, `ingest_keys.py`,
      `www/index.html`); `sha256sum` on the Pi matched all five local hashes
      before the restart: `api.py 577f986c...737d36f` (88,269 bytes),
      `server.py 06fa5f50...95467e` (24,690), `db.py 20c3dbb7...226cbd`
      (13,937), `ingest_keys.py 668c6147...5fe0d90` (3,459),
      `www/index.html ff421545...89872` (186,660). `py_compile` passed on the
      Pi; `sakinah.service` restarted cleanly and is **active**.
- [x] Ingest verified locally: `_test_api.py` probes the batch path (benign
      post/video/short accepted, doxxing held, empty item errored,
      duplicate external id deduped, video `media_url` stored);
      `_test_http.py` proves the wire contract (no key → 401, key → accepted,
      repeat → `duplicates: 1`, public health endpoint).
- [x] Ingest verified live over HTTPS: `GET /api/ingest/health` returns
      `sakinah-ingest`; unauthenticated ingest returns 401; one benign probe
      item with the `colab-curator` key returned `accepted: 1` under the
      Curated Feed account, and an immediate repeat returned
      `duplicates: 1`. One ingest key was issued on the Pi
      (`ingest_keys.py issue --name colab-curator`); only its hash is stored.
- [x] Video embeds: `video` posts render a lazy YouTube-nocookie iframe
      (allowlist regex in `postHtml`); the CSP gains a scoped
      `frame-src https://www.youtube-nocookie.com`. Text shorts stay text.
- [x] Local suites pass: `_test_seed.py`, `_test_api.py` (including the new
      ingest probes), `_test_http.py` (including ingest auth/dedupe/health
      and the v4.4.0 page check), `py_compile`, and the JS syntax check.
      Live HTML is byte-identical to `deploy/www/index.html`
      (`ff421545...89872`, 186,660 bytes); the SPA reports **Sakinah v4.4.0**.
- [x] `sakinah_colab_curator.ipynb` (repo root) is the reference client: it
      streams Reddit posts/comments, YouTube-Commons videos, Bluesky, and X
      datasets, Barakah-grades them on Colab CPU, pushes the curated dataset
      public to HF, and uploads survivors to `/api/ingest/items`.
- [x] `pi/` refreshed from the live files, including the new
      `ingest_keys.py` row; see `pi/README.md`.

## Verification record - 2026-12-11, v4.5.0 and v4.5.1

v4.5.0 retired the public API and regenerated all feed content; v4.5.1 hid
the judge login card (credentials are issued to judges privately now),
added the prayer-window slowdown, and interleaved shorts into the feed.
Deployment was in-place with a consistent backup at
`data/sakinah.db.pre-wipe-v45-20261211` before the content wipe. No schema
change in v4.5.x beyond v4.4.0.

- [x] Public API retired: `server.py` `_v1()` answers 404 for every
      `/api/v1/*` route; the Developer API page, nav links, and router case
      are removed from `www/index.html`; Terms §9 retitled to
      "Third-party access" (retired). `_test_http.py` proves health/feed
      404 and the absence of the page. Internal v1 library functions remain
      dormant (unreachable over HTTP).
- [x] Content regeneration: all posts/shorts/comments/likes/bookmarks/cases
      and the ingest log were wiped (backup above; users, profiles,
      communities, memberships, events, and messages kept). Ten parallel
      content agents (5 accounts each) produced 50 new locked member
      accounts with 300 posts and 150 comments; `gen_insert.py` landed them
      through the deterministic moderation scan (258 posts + 3 moderator
      posts, 60 shorts, 20 comments, 513 likes at insert time). The four
      judge accounts received fresh mixed posts (general + gentle Islamic),
      **Moderator Khan** (`@moderator_khan`, role `moderator`, loginable)
      was added with 3 posts and verified over HTTPS, and **Quran Daily**
      (`@qurandaily`) posts verses via the AlQuran Cloud API (Uthmani text +
      Muhammad Asad translation, simple explanations) plus countdowns to
      Ramadan/Eid al-Fitr/Eid al-Adha (approximate dates, moon-sighting
      caveat in-post).
- [x] Feed: attention lag now ramps with time in feed (power curve, capped
      15 s) and adds a ≥4 s floor inside approximate prayer windows
      (Fajr/Dhuhr/Asr/Maghrib-iftar/Isha, browser-local); the loader reads
      "Loading… maybe get off and <amal>. A lazy attempt to prevent
      doomscrolling." Shorts are interleaved into `act_feed` pages
      (rotation by pass, excluded from pagination counts); forum threads
      were already community posts in the feed. Verified live: guest feed
      page 1 contains 2 `type:"short"` cards and the prayer copy is served.
- [x] AI clips: 20 clips were rendered on Colab (ffmpeg Ken Burns stills +
      edge-tts narration of live feed posts), uploaded to
      `coderofpears/sakinah-ai-clips` on HF, pulled straight to the Pi's SD
      card (`/mnt/sdcard/media`, the plugged-in `/dev/sda2` ext4 mounted via
      fstab `nofail`), and attached to their source posts (`media_url`,
      type `video`). `GET /media/<clip>.mp4` serves `video/mp4` from the SD
      dir (fallback `www/media`). Motif-Video-2B generation was attempted
      locally and on Colab T4 but abandoned (offload too slow / direct CUDA
      OOM at useful sizes); `lightning_gen.py` keeps the GPU pipeline for
      Lightning T4 runs.
- [x] Pi resilience: `sakinah` and `cloudflared` carry
      `/etc/systemd/system/<unit>.service.d/recovery.conf` drop-ins
      (`Restart=always`, `RestartSec=5`, `StartLimitIntervalSec=0`) on top
      of their existing boot-enabled units; both survived a reboot during
      the v4.5.0 work.
- [x] Judge card hidden (v4.5.1): the sign-in dialog no longer shows demo
      credentials; all five judge logins (Demo Human 1–4 + Moderator Khan)
      still work and are issued privately. Local suites pass
      (`_test_seed.py`, `_test_api.py`, `_test_http.py`, JS check); the SPA
      reports **Sakinah v4.5.1**. Live hashes: `api.py c79c2c31...3e4f`
      (90,504 bytes), `server.py 0af4a096...a343` (26,259),
      `www/index.html 86b3b5c2...e49` (185,360). `pi/` refreshed (see
      `pi/README.md`).
- [x] Moderator inbox: moderators (Moderator Khan and the private
      **Moderator Main**, `@moderator_main`) can list API waitlist requests
      (`apirequests`), reply by email from the Moderation view, and mark
      them replied (`apirequest-reply`, audited); queue/appeal payloads
      carry author emails. Judge passwords (Demo Human 1–4 + Moderator
      Khan) were rotated after deploy — values in older commits and in
      `demo_content.py` are dead. Live hashes after this round:
      `api.py bbcd749f...64f7` (91,800 bytes),
      `www/index.html 02903640...29d` (187,001 bytes; since superseded by
      v4.5.2 `69f2561f...4973`, 185,889 bytes).
- [x] Quran Daily follow-up: verse posts link to
      `https://quran.com/<surah>/<ayah>`; the initial six posts were
      replaced with three linked verse posts, and countdowns post only
      when ≤30 days out (none qualified on 2026-12-12).
- [x] AI clips batch 2: 12 more ffmpeg/TTS clips rendered on Colab (Piper
      offline TTS after edge-tts began refusing calls), uploaded to
      `coderofpears/sakinah-ai-clips`, pulled to `/mnt/sdcard/media`, and
      attached (6 landed on posts that already had batch-1 clips after
      feed drift). Live totals: 32 clip files, 26 video posts.
      Motif-Video-2B remains impractical on Colab T4 (offload too slow,
      direct CUDA OOM at useful sizes); `lightning_gen.py` keeps that path
      for Lightning runs.
- [x] Feed slowdown v4.5.2: after 15 minutes of continuous feed scrolling
      each new page is delayed by a flat +5 s; the counter resets at the
      top of every hour. Nothing shows in the feed (plain "Loading more…",
      no attention card) — the explanation lives only in Settings.

## App actions (frontend contract)

`POST /api/<action>` where action is one of:
`appeal-file, apirequest, bookmark, change-password, comment, comments,
communities, community, conversations, delete-account, events, export-data,
feed, follow, forum, join, knowledge, like, me, messages, mycases, myposts,
person, post, profile-update, read-messages, report, revoke-session, search,
send-message, sessions, short-comment, short-comments, short-like, short-post,
short-view, shorts, start-conversation, thread`.

Account actions (member-only): `change-password` (current password required;
other sessions revoked), `sessions` (live sessions, current flagged),
`revoke-session` (by id, or `all_others: true`), `export-data` (JSON copy of
profile, posts, comments, shorts, counts), and `delete-account`
(password-confirmed cascade; refuses the `@salah` service account and admins).
`profile-update` also accepts `default_audience` (`public`, `connections`, or
`onlyme`); `post` falls back to it when no audience is sent.

`POST /api/mod/<action>`: `appeals, queue, decide, appeal-decide, audit`
(the last two are admin-only).

Public (no session) actions are `feed, forum, thread, communities, community,
knowledge, events, comments, apirequest, shorts, short-comments, search,
person`. Every other action - including `short-post`, `short-like`,
`short-view`, and `short-comment` - is gated and returns 401 for a guest.

Feed contract: page size 8, request `pass` + `seen` keys
`pass + ":" + id`; response carries `total`, `offset`, `next_offset`,
`has_more`. Held and removed posts are excluded; restricted posts are excluded
from recommendation surfaces. Public payloads never include
`moderation_state` or `moderation_note`; the author's own `/api/myposts`
response does. Endless feed re-passes after the last page. For You and Branch
Out carry `score` and `why`; a greedy diversity pass limits same-author and
same-community streaks.

Search contract: `POST /api/search` takes `q` (2-80 characters, optional
leading `@`), and returns `people`, `communities`, and active public `posts`
from public communities; SQL LIKE wildcards are escaped. `POST /api/person`
takes `username` and returns the public profile, `following`, and its active
public posts.

`GET /api/v1/<endpoint>` was retired in v4.5.0: every `/api/v1/*` route
now returns 404 and there is no public Developer API page. The write-only
`POST /api/ingest/items` endpoint (see Ingest API above) is unaffected.

## Demo data

The vast seed creates 53 display-only members whose password hashes are locked
(no seed account can log in), 108 communities, 1,150 posts, 26 shorts, and
neutral engagement. Create a real account through Sign up. Demo engagement for
a test deployment can be produced by the separate `Sakinah-Bots` service, which
signs up ordinary accounts through the public API - see its README.

The six owner demo accounts are:
`amina`, `zainab`, `aisha`, and `fatima` display as **Demo Human 1** through
**Demo Human 4**; `hassan` is the seeded moderator and `omar` is the owner
account, so both keep their names. The six `@bots.sakinah.invalid` accounts
belong to the separate demo service, not to these owner demos. The LaunchGood
spotlight is a separate, clearly-labelled service account
(`launchgood_spotlight`), not a product account. The product's own **Salah
Reminders** service account (`salah`) is created at startup, cannot log in,
and is not part of the seeded demo humans.

## Troubleshooting

- **502/1033 from Cloudflare** — `systemctl is-active cloudflared`; `curl -i
  http://127.0.0.1:20241/ready` should be 200. If it is down, check
  `systemctl list-timers sakinah-tunnel-watchdog.timer` and
  `journalctl -u cloudflared -n 100`; a manual `systemctl restart cloudflared`
  is the fallback. Check `/etc/cloudflared/config.yml` ingress and the tunnel
  credentials file if it keeps failing.
- **Site loads but API 500** — `journalctl -u sakinah -n 100`; the browser
  intentionally receives only `server error`.
- **AI always degraded** — the live function reads the Supabase secret
  `OPENROUTER_API_KEY`; re-save it in Dashboard → Edge Functions → Secrets,
  then recheck `curl /ai/status` for `key_configured` on both hosts. The Pi
  fallback server still reads `secrets/openrouter_key.txt` (600, no trailing
  newline is fine) and needs a restart after a key change.
- **Disk full** — `df -h /`; the Pi has ~490 MB free. The DB is ~1 MB plus WAL
  and the `*.pre-wipe-*` / `*.pre-v31-*` backups; rotate/remove old backups if
  needed.
- **Seeded content missing** — the vast seed (communities, members, posts,
  shorts, engagement) is idempotent and backfills on restart. Use the
  wipe/reset procedure only if you want to rebuild the content from scratch.

## Onboarding and free-mixing defaults (2026-12-13)

New and existing members are asked for **age** and **sex** once, before the app
opens. Age is required and must be 18+; sex is one of `male` or `female`. Both
fields live in `profiles` (`sex`, `age`, `mixed_ok`) and are returned only to
the signed-in owner through `/api/me` and `/api/profile-update`; they are not
part of the public author payload.

The onboarding is intentionally small:

- New posts default to **connections** rather than public.
- New direct messages between a brother and sister are **off** unless both
  people set `mixed_ok: true` in Settings.
- Existing conversations continue to work; the check applies when a new
  conversation is created.
- The four judge/demo accounts (`Demo Human 1` through `Demo Human 4`) have no
  sex or age seeded, so they see onboarding before entering the demo.

These are defaults, not enforcement of intention. The API returns a 403 with a
plain explanation when a mixed-gender DM is attempted without both opt-ins.

### Demo conversation corpus

`demo-threads.jsonl` holds 26 locally generated discussion threads from
Ollama `qwen2.5:0.5b` (120 attempts; 26 parsed into clean alternating replies).
`scripts/seed_demo.py` turns each thread into one public post plus its replies
and seeds six same-sex demo-account conversations. It is idempotent by
deterministic ID. Regenerate with:

```powershell
ollama pull qwen2.5:0.5b
python scripts/gen_demo_threads.py 120
$env:PGDSN = "<session-pooler-dsn>"
python scripts/seed_demo.py
```

The feed renders a small safe subset of Markdown in posts, comments, and
messages: headings (`##`), bold, italics, inline code, blockquotes, bullet
lists, and links. HTML is escaped before formatting.
