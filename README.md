# Sakinah — An Islamic Alternative To Social Media
## What Inspired Us
Seeing haram and predatory concepts in popular social media platforms, and with the BuildGood Hackathon coming up(https://build.launchgood.com/), we decided to make Sakinah. In typical open-source fashion, a full drop of the source code(excluding model API keys and closed source systems that have been replaced with open source equivalents).  

**Live: https://sakinah.clankerresearch.org**

Sakinah is a working social platform shaped by Islamic ethics: consent-based
audiences, tabayyun before amplification, appealable moderation, verified
knowledge, and a feed that deliberately slows itself after 60 minutes. Opening
the site drops you straight into the feed as a guest — there is no marketing
landing page. Reading needs no account; posting, replying, saving, messaging,
and moderation do.

## What is here
- **Straight-in app** — `/` boots the full product shell. Guests read public
  posts, communities, knowledge, events, and comments anonymously; any write
  opens the auth modal.
- **Member app** — greeting and composer, 5 feed tabs (For You, Following,
  Latest, Popular, Branch Out), event banner, unread-message badge, creator
  portal via the avatar, and settings.
- **Consent-based audiences** — Public, Connections, and Only me, enforced on
  every read and write. Audiences are stored per post; a known post id is not
  enough to comment, like, save, or report a post you cannot see.
- **Moderation** — deterministic harm–benefit scan first, free OpenRouter model
  second, human queue last. Decisions: allow, restrict (out of recommendation
  feeds), hold, remove. Every restriction is visible and appealable; moderator
  actions are audit-logged.
- **Knowledge** — curated entries with sources, keyword matching, and optional
  AI semantic reranking. The AI is advisory; real rulings belong to scholars.
- **Creator portal** — profile, avatar colour, my posts, my moderation cases,
  and appeals.
- **Attention guard** — after 60 minutes in the feed, new posts arrive one at a
  time with a visible explanation. The feed never dead-ends, but it stops being
  frictionless.
- **Hidden ops panel** — 5 taps on the version line in Settings exposes AI
  status and attention-guard simulate/reset controls.

## Architecture

```
Browser (one self-contained HTML file)
   │  HTTPS (same origin only)
   ▼
Cloudflare  ──►  cloudflared tunnel
                    │
                    ▼
             Raspberry Pi · Python 3.13 stdlib · :8080
                    ├── www/index.html      static app
                    ├── /api/*              auth, feed, posts, messages, moderation
                    ├── SQLite (WAL)        ./data/sakinah.db
                    └── /ai/*               free OpenRouter decider (key server-side)
```

- **Public URL**: `https://sakinah.clankerresearch.org` (Running on our servers via Cloudflare Tunnel +
  Universal SSL).
- **App server**: Raspberry Pi `PiAgent` (10.0.0.227), port 8080, systemd
  services `sakinah` and `cloudflared`, both **enabled at boot**.
- **Database**: local SQLite in WAL mode. No Supabase, no external database.
- **Auth**: PBKDF2-HMAC-SHA256 password hashes (240k iterations, per-user
  salt); opaque 30-day session tokens stored only as SHA-256 hashes.
- **AI**: In The actual product, we use our in-house classifiers and systems. We have placed similar systems into the open source release.

## Repository map

```
deploy/                     the runnable app (source of truth for deployment)
  server.py                 HTTP server: static www/, /api/*, /ai/*
  api.py                    all app + moderator actions
  auth.py                   password hashing and session tokens
  db.py                     schema and SQLite helpers
  moderation.py             deterministic detectors, case/audit helpers
  ai.py                     OpenRouter decider, fallbacks, deadlines
  seed*.py                  deterministic demo data, runs only on an empty DB
  sakinah.service           systemd unit (enabled at boot)
  www/index.html            the entire frontend (inline CSS/JS/SVG)
  README.md                 deployment runbook and verification record
pi/                         byte-for-byte snapshot of what runs on the Pi
docs/
  ALGORITHM.md              harm–benefit math and feed ranking
  MODERATION_SYSTEM.md      action ladder, cases, appeals
  ISLAMIC_FOUNDATIONS.md    sources and principles -> operational signals
```

## Run it locally

```bash
cd deploy
SAKINAH_DATA_DIR=./data PORT=8080 python3 server.py
```

Open `http://127.0.0.1:8080/`. An empty database is seeded automatically. No
API key is required: without one, the deterministic scanner decides, knowledge
falls back to keyword matching, and the UI labels AI as unavailable. To enable
the AI decider, write your OpenRouter key to `secrets/openrouter_key.txt` and
restart. On Windows PowerShell, set `$env:SAKINAH_DATA_DIR` and `$env:PORT` the
same way.

## Demo accounts

The seeded community is fictional and exists to demonstrate the mechanics.
Owner demo accounts (`amina`, `zainab`, `aisha`, `fatima`, `omar`, `hassan` at
`sakinah.demo`, password `sakinah-demo`; `hassan` is the moderator) are **not
advertised in the public UI**.

## Security model

- The browser only talks to the same origin; there is no wildcard CORS and no
  cloud database credential in the frontend.
- Session identity always comes from the `Authorization: Bearer` token, never
  from a request body. Forged or revoked tokens get 401.
- Every post interaction (comments, comment, like, bookmark, report) checks
  visibility and moderation state first; hidden or restricted posts answer a
  uniform 404.
- Rate limits per client IP: API 120/min, AI 40/min, login 20/min, signup
  10/min. Request bodies are capped at 64 KB.
- `CF-Connecting-IP` is trusted only when the request arrives from loopback,
  i.e. through the local cloudflared tunnel.
- CSP denies framing and restricts scripts/styles/connections to the origin;
  HTML is served with `no-transform` so Cloudflare does not inject scripts.
- Path traversal, `/secrets/*`, `/data/*`, and backup files are not served.
- AI failures, timeouts, or unparseable output fail safe to `hold`; an AI-only
  `remove` is downgraded to `hold`. A deterministic `remove` always wins.

## The math (summary — full spec in `docs/ALGORITHM.md`)

- **Harm index** `H(p) = min(6, Σ wᵢ·sᵢ)`; weights `w ∈ {1,2,3}` follow the
  maqāṣid severity grid (ḍarūrī/ḥājī/taḥsīnī thresholds).
- **Benefit index** `B(p) = min(3, Σ vⱼ·tⱼ)` for sourced knowledge, refined
  speech, education, and repair.
- **Net score** `N(p) = H − 0.5·B`; ladder:
  `N<1.0 allow · N<2.5 restrict · N<4.0 hold · ≥4.0 remove`
  (remove requires confidence ≥0.8 and a ḍarūrī signal).
- **Tabayyun rule**: detector confidence <0.6 never auto-acts; it goes to a
  human queue. **Fatwa rule**: ruling-style content is never auto-removed.
- Feed ranking combines connections, follows, joined communities, recency, and
  explicit feedback. Urgency language is demoted; controversy is never a
  ranking signal.

## Honest limits

- Seed accounts and posts are fictional; this is a production-quality
  implementation, not a claim of religious authority.
- The composer exposes Public, Connections, and Only me. The data model
  supports custom lists, but custom-list targeting is not shown in the UI.
- A free OpenRouter model can be slow or return unparseable output; the server
  then fails safe to `hold`. Typical AI latency is 10–30 s.
- No embedding model is available on the selected free tier; knowledge search
  uses keyword matching plus LLM semantic reranking.
- "Endless feed" is intentional. The attention guard slows it after 60 minutes
  rather than blocking it, by design.
