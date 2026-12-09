# Sakinah — Deployment Runbook (Pi-native)

## Live deployment

- **Public URL: https://sakinah.clankerresearch.org** (HTTPS, Cloudflare
  Universal SSL, HTTP/2).
- **Current release: Sakinah v3.0.0 · Pi-native** — one self-contained
  frontend, stdlib Python backend, local SQLite.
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
                    ├── POST /api/*      auth + 23 member actions
                    ├── POST /api/mod/*  5 moderator/admin actions
                    ├── POST /ai/decide  draft moderation (session required)
                    ├── POST /ai/knowledge  semantic knowledge (session required)
                    └── GET  /ai/status  public health, never the key
                       │
                       ├── data/sakinah.db   SQLite WAL
                       └── secrets/openrouter_key.txt
```

## Runtime layout on the Pi (`/home/user/sakinah/`)

```
server.py                   HTTP server, routing, headers, rate limits
api.py                      app + moderator actions and authorization
auth.py                     PBKDF2 password hashing, hashed session tokens
db.py                       schema, connections, helpers
moderation.py               deterministic detectors, cases, audit
ai.py                       OpenRouter chain, deadlines, fail-safe
seed.py                     seed runner (skips if users already exist)
seed_accounts.py            users, profiles, connections, communities
seed_posts.py               posts, comments, likes, bookmarks
seed_moderation.py          cases, appeals, audit
seed_extra.py               events, conversations, messages
sakinah.service             systemd unit
www/index.html              the entire frontend (~128 KB)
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
2. `sudo systemctl restart sakinah.service`.
3. Verify: `systemctl is-active sakinah`, `curl -s localhost:8080/ai/status`,
   and compare `sha256sum` on the Pi with the hashes below.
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

Deleting the database is the only supported reset; there is no migration
framework. The seed skips itself whenever any user already exists.

## AI behaviour and limits

- Decider chain: nemotron-3.5-lightning:free → gemma-4-31b-it:free →
  nemotron-3-nano-omni-30b-a3b-reasoning:free.
- Overall deadline `AI_TIMEOUT=95 s`, review `REVIEW_TIMEOUT=90 s`, new-post
  review `POST_REVIEW_TIMEOUT=20 s`, per-attempt `MAX_ATTEMPT_SECONDS=45 s` —
  all under Cloudflare's 100 s edge timeout, so a slow provider returns
  graceful degraded JSON instead of a bare 524.
- Failure mode is fail-safe: `hold`. An AI-only `remove` is downgraded to
  `hold`; a deterministic `remove` always wins.
- `/ai/decide` and `/ai/knowledge` require a valid session. `/ai/status` is
  public and exposes only `key_configured`, the model list, and
  `decider_model` — never any part of the key.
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
  10/min. Bucket memory is bounded.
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

## App actions (frontend contract)

`POST /api/<action>` where action is one of:
`appeal-file, bookmark, comment, comments, communities, community,
conversations, events, feed, join, knowledge, like, me, messages, mycases,
myposts, post, profile-update, read-messages, report, send-message,
start-conversation`.

`POST /api/mod/<action>`: `appeals, queue, decide, appeal-decide, audit`
(the last two are admin-only).

Feed contract: page size 6, request `pass` + `seen` keys
`pass + ":" + id`; response carries `total`, `offset`, `next_offset`,
`has_more`. Held and removed posts are excluded; restricted posts are excluded
from recommendation surfaces. Endless feed re-passes after the last page.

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
- **Seeded posts missing** — the DB was probably kept from an older build.
  Use the reset procedure above.
