# Sakinah — An Islamic Alternative To Social Media
## What Inspired Us
Seeing haram and predatory concepts in popular social media platforms, and with the BuildGood Hackathon coming up(https://build.launchgood.com/), we decided to make Sakinah. In typical open-source fashion, a full drop of the source code(excluding model API keys and closed source systems that have been replaced with open source equivalents).  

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
- **Forum** — 15 seeded communities with searchable threads, replies, and
  community filters. Guests can read; members can start threads and reply.
- **Developer API (early access)** — read-only `/api/v1/health`, `/feed`, and
  `/forum` endpoints with hashed API keys, plan metadata, and a waitlist form.
  No self-serve billing or key issuance yet; requests are reviewed by hand.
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
                    ├── /api/*              auth, feed, posts, forum, messages, moderation
                    ├── /api/v1/*           paid API placeholder (hashed keys)
                    ├── SQLite (WAL)        ./data/sakinah.db
                    └── /ai/*               free OpenRouter decider (key server-side)
```

- **Public URL**: `https://sakinah.clankerresearch.org` (Running on one Raspbery Pi 5 via Cloudflare Tunnel +
  Universal SSL).
- **App server**: Raspberry Pi `PiAgent` (10.0.0.227), port 8080, systemd
  services `sakinah` and `cloudflared`, both **enabled at boot**.
- **Database**: local SQLite in WAL mode. No Supabase, no external database.
- **Auth**: Encrypted Login Systems.
- **AI**: In The actual product, we use our in-house classifiers and systems. We have placed similar systems into the open source release.
## Demo For Hackathon
Bots have been made using our closed-source models(not in this repo) for the purpose of making the Demo for the BuildGood hackathon.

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
  human queue. We have qualified hired human graders
- Popular ranks by log-scaled likes, comments, and bookmarks with a recency
  tiebreak. For You and Branch Out also enforce a "why this post" explanation.

## Honest limits

- Seed accounts, bot accounts, and posts are fictional
- The composer exposes Public, Connections, and Only me. The data model
  supports custom lists, but custom-list targeting is not shown in the UI.
- In the Open Source Release, we use closed source systems. Free Openrouter Models are way to slow for an actual repo.
- The paid API is an early-access placeholder: ` /api/v1` reads work with a
  manually inserted key, but there is no checkout, usage metering, or
  self-serve key issuance yet.
- Bots are labelled, curated, and deliberately passive. They exist to seed
  useful launch content, not to simulate human engagement.
- "Endless feed" is intentional. The attention guard slows it after 60 minutes
  rather than blocking it, by design.
