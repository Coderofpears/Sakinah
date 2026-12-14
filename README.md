# Sakinah — An Islamic Alternative To Social Media
## What Inspired Us
Seeing haram and predatory concepts in popular social media platforms, and with the BuildGood Hackathon coming up(https://build.launchgood.com/), we decided to make Sakinah. In typical open-source fashion, a full source-available drop of the source code(excluding model API keys and closed source systems that have been replaced with open source equivalents). The source is published under the Sakinah Non-Competing Source License: free to read, run, study, and modify, but not to use for a competing product.

**Live: https://sakinah.clankerresearch.org**

Sakinah is a working social platform shaped by Islamic ethics: consent-based
audiences, tabayyun before amplification, appealable moderation, community
forums, and a feed that deliberately slows itself after 60 minutes. Opening
the site drops you straight into the feed as a guest — there is no marketing
landing page. Reading needs no account; posting, replying, saving, messaging,
and moderation do.

## What is here
- **Straight-in app** — `/` boots the full product shell. Guests read public
  posts, communities, forum threads, events, and comments anonymously; any write
  opens the auth modal.
- **Member app** — greeting and composer, 5 feed tabs (For You, Following,
  Latest, Popular, Branch Out), event banner, unread-message badge, creator
  portal via the avatar, and settings.
- **Consent-based audiences** — Public, Connections, and Only me, enforced on
  every read and write. Audiences are stored per post; a known post id is not
  enough to comment, like, save, or report a post you cannot see.
- **Moderation** — deterministic harm–benefit scan first, free OpenRouter model
  second, human queue last. Decisions: allow, restrict (out of recommendation
  feeds), hold, remove. Restriction notes are private to the author in the
  creator portal; public payloads never carry moderation state or notes.
  Every restriction is appealable and moderator actions are audit-logged.
- **Forum** — seeded communities with searchable threads, replies, and
  community filters. Guests can read; members can start threads and reply.
- **Developer API (early access)** — a real read-only `/api/v1` surface:
  `/health`, `/feed`, `/forum`, `/thread`, `/communities`, `/community`,
  `/profile`, and `/shorts`, with `limit`/`offset` pagination. Keys are issued
  by hand (`deploy/api_keys.py`), stored only as SHA-256 hashes, and can be
  revoked. No checkout or metering yet; nothing is billed.
- **No bots in the product** — the repository ships without automated accounts.
  Demo engagement is a separate API client in its own repository (see Demo For
  Hackathon).

## Architecture

```
Browser (one self-contained HTML file)
   │  HTTPS (same origin only)
   ▼
Cloudflare edge · sakinah.clankerresearch.org
   │
   ├── Worker `sakinah-router`
   │      ├── /api/*, /ai/* ──► Supabase Edge Function `sakinah-api`
   │      │                      └── Supabase Postgres (session pooler)
   │      └── pages, /media/* ──► Pi first ──► cloudflared ──► Raspberry Pi · :8080
   │                              └── Pi down or slow ──► Netlify static SPA
   │
   └── Pi origin · pisakinah.clankerresearch.org ──► cloudflared ──► :8080

Live data: Supabase Postgres, shared by both public surfaces (SQLite snapshot fallback).
```

- **Public URL**: `https://sakinah.clankerresearch.org` — Cloudflare Worker
  `sakinah-router` sends API and AI traffic straight to the Supabase Edge
  Function, so the API stays up even when the Pi is offline. Pages and media
  try the Raspberry Pi first and fall back to the Netlify build of the same SPA
  if the Pi is unreachable. If the Worker itself fails, the route fails open to
  Netlify, whose `_redirects` send `/api/*` and `/ai/*` to the same Edge
  Function.
- **App server**: Raspberry Pi `PiAgent` (10.0.0.227), port 8080, systemd
  services `sakinah` and `cloudflared`, both **enabled at boot** and
  reboot-tested. A one-minute readiness watchdog restarts the tunnel after a
  stale Wi-Fi connection. It now serves the static app and media only.
- **API**: Supabase Edge Function `sakinah-api` (Deno) speaking to Postgres
  directly through `npm:postgres`; `verify_jwt` is off and the function keeps
  the app's own bearer-token auth.
- **Database**: Supabase Postgres through the IPv4 session pooler. The Edge
  Function and the Pi both read and write the same live database; the Pi falls
  back to a local SQLite snapshot only when the DSN is unset.
- **Auth**: Encrypted Login Systems.
- **AI**: In The actual product, we use our in-house classifiers and systems. We have placed similar systems into the open source release.
## Demo For Hackathon
Bots have been made using our closed-source models (not in this repo) for the purpose of making the Demo for the BuildGood hackathon. The demo service itself is separate (`Sakinah-Bots`) and drives the public app API as ordinary accounts; no bot code ships in this repository. The production product's in-house models and systems remain closed-source.

## Algorithm At A Glance (summary — full spec in `docs/ALGORITHM.md`)
- We use our own in-house algorithm in this platform.
- **Harm index** `H(p) = min(6, Σ wᵢ·sᵢ)`; weights `w ∈ {1,2,3}` follow the
  maqāṣid severity grid (ḍarūrī/ḥājī/taḥsīnī thresholds).
- **Benefit index** `B(p) = min(3, Σ vⱼ·tⱼ)` for sourced knowledge, refined
  speech, education, and repair.
- **Net score** `N(p) = H − 0.5·B`; ladder:
  `N<1.0 allow · N<2.5 restrict · N<4.0 hold · ≥4.0 remove`
  (remove requires confidence ≥0.8 and a ḍarūrī signal).
- **Tabayyun rule**: detector confidence <0.6 never auto-acts; it goes to a
  human queue. We have qualified hired human graders.
- Popular ranks by log-scaled likes, comments, and bookmarks with a recency
  tiebreak. For You and Branch Out also enforce a "why this post" explanation.

## Honest limits

- Seed accounts and posts are fictional.
- The composer exposes Public, Connections, and Only me. The data model
  supports custom lists, but custom-list targeting is not shown in the UI.
- In the Open Source Release, we use closed source systems. Free OpenRouter Models are too slow for an actual repo.
- The API is real but still early access: `/api/v1` reads work with a
  hand-issued key, but there is no checkout, usage metering, or
  self-serve key issuance yet. Nothing is billed.
- The product ships without bots. The separate demo bot service creates
  ordinary accounts and simulates human engagement through the public API; it
  exists to keep a demo deployment alive, not to deceive real users.
- New members (including the four demo judges) complete a short onboarding that
  asks for age and sex, defaults posts to connections, and keeps new
  mixed-gender DMs off unless both people opt in. Age and sex are private.
- "Endless feed" is intentional. The attention guard slows it after 60 minutes
  rather than blocking it, by design.

## License

Sakinah is source-available under the **Sakinah Non-Competing Source License
1.0** (see `LICENSE`). You may read, run, study, modify, and share the code for
personal, internal, academic, or other non-competing use. You may not use it —
or a derivative — to build or host a competing social, community, forum, feed,
messaging, or content-sharing product, including a white-labelled or managed
version offered to third parties. The license also grants no rights to the
Sakinah name or branding. For a competing or commercial use, request a separate
written license from the maintainer.
