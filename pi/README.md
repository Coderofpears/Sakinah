# Sakinah - verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-10**, release **Sakinah v4.2.0 -
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the v4.2.0 deployment (salah reminders moved from a pinned
card into the **Salah Reminders** account `@salah`, public search across posts,
people, and communities, a Privacy Policy beside the Terms of Service,
moderated short comments, removal of production-frontend Pi references, and
the LaunchGood spotlight relay staying outside the product repo).

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 22,892 | `e2bcfaf44cc7cabcb9de359d9365aad6870d27238b8691d23e0356a22dc6cdeb` |
| `api.py` | 72,829 | `3f36264a4ca2330117df26a7d56addb7b281c35c7f9dc384ac4fea3427c1ef2a` |
| `salah.py` | 4,694 | `6130a73c1aee38ccd5cde3f9c4ae759c86e286413b4696b14ad6dc0cfb7d5842` |
| `auth.py` | 2,795 | `05fe3462731335db87c36c48902b237854e680302ea6447c6d6d5311b3b29f4d` |
| `db.py` | 12,706 | `ebccb6b137dafe8a4e3500800b4a50b6134a2de58fdc4accf48a17598ab6f2f4` |
| `moderation.py` | 7,146 | `b1206c4ad0af6107cb13897507d1ca6871b2cf0b652469a38b2bd56c3058e11c` |
| `ai.py` | 9,486 | `c12d3495779e479132b46b150f024f12b7321d2d26f483761d16d3f2c31a6c06` |
| `seed.py` | 1,288 | `c79fc806a0c38cdc70851ed8fb3f7c1e00487f2c3dc5c9fdf1848ae6cfe72cc6` |
| `seed_vast.py` | 52,466 | `d4586994c0a2a66e0a8e8d1613ed372ca70aebbb57dddb71e76dec3718e2f80d` |
| `api_keys.py` | 3,562 | `a782c8a6b535c13bf7562cdcb108499a4d9c0e16d9a03639ce0b19a26845fe50` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 176,490 | `a5edeb53a47c1761c83da621da49debe221e5a8ec1a922a0be5a3f0b46c7be71` |

`sakinah.service`, `auth.py`, `moderation.py`, `ai.py`, `seed.py`,
`seed_vast.py`, and `api_keys.py` are unchanged from v4.0.0. `db.py` is
unchanged from v4.1.0, which added the `short_comments` table and its indexes.
v4.2.0 adds `salah.py` (locked service account, deterministic daily posts,
legacy feed payload); the `search` and `person` actions plus startup reminder
generation to `api.py` and `server.py`; and the search bar/results, public
profile view, Privacy Policy, and removal of the pinned salah card to
`www/index.html`. A post-deployment fix scoped community feeds in SQL so a
community page returns its own posts past the global recency cap, and the
short-comment timestamp now reads `· 1 hour ago` instead of running into the
display name. The product still ships without bots: the LaunchGood spotlight is
a separate API client in `D:\Sakinah-Bots`, not a product feature.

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
