# Sakinah — verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-08**, release **Sakinah v3.2.0 ·
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the v3.2 deployment (vast neutral re-seed, de-branded UI /
seed / moderation / AI copy, full-screen user-posted shorts viewer, and the
one-off content wipe that rebuilt the platform).

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 21,323 | `1b45bd7b2926a8fbf305605e0007f1b11091752e2577cf438449116618080dac` |
| `api.py` | 55,141 | `e37a70fa1f24ecbc4834e9e70a0eaf248e3a8fa291af5c6aa0e07ab5d2c577f6` |
| `auth.py` | 2,795 | `05fe3462731335db87c36c48902b237854e680302ea6447c6d6d5311b3b29f4d` |
| `db.py` | 11,919 | `94a4c22baadadbe37fc42dd3066b2850449d76c0038d2f19333f14aab84d5a98` |
| `moderation.py` | 7,146 | `b1206c4ad0af6107cb13897507d1ca6871b2cf0b652469a38b2bd56c3058e11c` |
| `ai.py` | 9,486 | `c12d3495779e479132b46b150f024f12b7321d2d26f483761d16d3f2c31a6c06` |
| `bots.py` | 6,776 | `c7526b08e53191b2c262e181db0a3fc44d3bf791bab766dc8051cb875bb377b5` |
| `seed.py` | 1,523 | `94d172c6783297d6c21aab9270d6370bd5dfaf27b6d1c12bad1df959d70a734a` |
| `seed_vast.py` | 51,993 | `4fb5207baa72eb32cc7d48b871e94c4c9b165278fe54c41d06c5fd11dd6f73a5` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 146,205 | `087e54f0a0da283f50cadb739a5d865a78e1d4626019bda203e986400af34841` |

`sakinah.service` and `auth.py` are unchanged from v3.1 — the bot publisher,
the `/api/v1` router, and the shorts actions all run inside the same
single-process service, so no new unit file, timer, or dependency was
introduced. The v3.1 seed modules (`seed_accounts.py`, `seed_posts.py`,
`seed_moderation.py`, `seed_extra.py`) were removed from the Pi and replaced
by `seed_vast.py`, which `seed.py` now calls.

The live site (`https://sakinah.clankerresearch.org/`) serves the exact
`www/index.html` bytes above (Cloudflare `no-transform` prevents injection).

Not included:

- `secrets/openrouter_key.txt` — OpenRouter key, `chmod 600`, owner-only.
- `data/sakinah.db` (+ WAL/SHM and the `*.pre-wipe-*` / `*.pre-v31-*`
  backups) — local SQLite database, owner-only.
- `/etc/cloudflared/` — tunnel credentials, root-only.
- `__pycache__/` — generated at runtime.
- `_wipe_content.py` — the one-off operational wipe helper (gitignored); it
  is not part of the running code, so it is not mirrored here.

## Restoring this snapshot to the Pi

```bash
# upload every file in this folder to /home/user/sakinah/
# (www/index.html into /home/user/sakinah/www/), preserve sakinah.service,
# then:
sudo cp /home/user/sakinah/sakinah.service /etc/systemd/system/sakinah.service
sudo systemctl daemon-reload
sudo systemctl enable --now sakinah.service

systemctl is-active sakinah
curl -s http://127.0.0.1:8080/ai/status
```

Recreate `secrets/openrouter_key.txt` (600) before starting if AI is wanted;
without it the app still runs with deterministic moderation and keyword
knowledge search.

`deploy/` remains the source of truth for development. Do not edit this
snapshot; refresh it from the Pi after any deployment and update the table.