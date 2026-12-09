# Sakinah — verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-08**, release **Sakinah v3.1.0 ·
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the v3.1 deployment (forum, communities, bots, paid-API
placeholder, upgraded ranking, hardened public payloads).

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 21,344 | `80bec56bd2c6d2a73b5a3e95f06f5c9a8b37899afa0b988e877abe85c0b8ac1a` |
| `api.py` | 49,063 | `a479bff41d5b74b1584fe4c2d78b1b2657efb6a3eaaa683089dbd0dfc42157e0` |
| `auth.py` | 2,795 | `05fe3462731335db87c36c48902b237854e680302ea6447c6d6d5311b3b29f4d` |
| `db.py` | 10,713 | `f3245677e9a8410e0858c6d8908a94145ea5d1c03a7c3434ced504c899bb04ee` |
| `moderation.py` | 6,927 | `52236eb3806893508357eea12c1a609f146d3612ccc07643064a1de7e9bcca12` |
| `ai.py` | 9,561 | `664d19b671e246dcf74d498c69f3cebbe1853c99c856a69fa1885479b82dbd0f` |
| `bots.py` | 16,902 | `fc6342e860c3a9885fccd56c43d2bace1cf5bd17a5c37cc83dd78e92dce8e640` |
| `seed.py` | 1,494 | `32e3445f07b9a83cc3de39bed2c61091fcbc6bc7f7ecbd907d74b5b196dc6149` |
| `seed_accounts.py` | 11,522 | `a49ccc91ba2eda4b897ad9adb0f5dc432aad3a328ec1fc8d10cb37cbe3323f5a` |
| `seed_posts.py` | 8,800 | `0815399d4c16cd9296ca227061696069a2d86bcf4c2bc2dc5b11d676b7cc6de9` |
| `seed_moderation.py` | 9,562 | `94dbc34d7807fc96a601b2a0efc1632b72ff4068428a76cd8aead4f2e5bd3607` |
| `seed_extra.py` | 4,426 | `6311887344c6899f1d502dc19643563a50a468a51446c68026b2a2b9d400d56b` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 137,682 | `2652536272cdc4b4e087f0a23474d76505db23ff39ed7c872ed848eb3ef2480f` |

`sakinah.service` is unchanged from v3.0 — the bot publisher and `/api/v1`
router run inside the same single-process service, so no new unit file,
timer, or dependency was introduced.

The live site (`https://sakinah.clankerresearch.org/`) serves the exact
`www/index.html` bytes above (Cloudflare `no-transform` prevents injection).

Not included:

- `secrets/openrouter_key.txt` — OpenRouter key, `chmod 600`, owner-only.
- `data/sakinah.db` (+ WAL/SHM) — local SQLite database, owner-only.
- `/etc/cloudflared/` — tunnel credentials, root-only.
- `__pycache__/` — generated at runtime.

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
