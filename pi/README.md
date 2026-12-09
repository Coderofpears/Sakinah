# Sakinah — verbatim snapshot of the running Raspberry Pi

This folder is a **byte-for-byte copy of the code actually running on
`PiAgent` (10.0.0.227)** as of **2026-12-08**, release **Sakinah v3.0.0 ·
Pi-native**. Hashes below were verified against the live files with
`sha256sum` after the final deployment and a full reboot.

| File | Bytes | SHA-256 |
|---|---|---|
| `server.py` | 18,858 | `ab2a7dc3363b033ca58ecac4792434f0b267a8bf93d77f2800d3e4f5f9b3e7af` |
| `api.py` | 37,591 | `eb7a250eeb659c07948a705f82b7ac16753ae78e8e2f1816dace4b71bd10b055` |
| `auth.py` | 2,795 | `05fe3462731335db87c36c48902b237854e680302ea6447c6d6d5311b3b29f4d` |
| `db.py` | 7,912 | `2c4f00a63f325c020a13284a204d9bd47c054c3c05c48291a7f9583eb10b6e95` |
| `moderation.py` | 6,927 | `52236eb3806893508357eea12c1a609f146d3612ccc07643064a1de7e9bcca12` |
| `ai.py` | 9,561 | `664d19b671e246dcf74d498c69f3cebbe1853c99c856a69fa1885479b82dbd0f` |
| `seed.py` | 1,159 | `63cd95b6a78451d8d444d3606fc8f4c8a755e4d4977320bee6218c04a1dbf0ef` |
| `seed_accounts.py` | 6,540 | `31481780c7db996ab5b62062dd6a48002a6c512a7aa736ae8ea4b9e981d7380d` |
| `seed_posts.py` | 8,800 | `0815399d4c16cd9296ca227061696069a2d86bcf4c2bc2dc5b11d676b7cc6de9` |
| `seed_moderation.py` | 9,562 | `94dbc34d7807fc96a601b2a0efc1632b72ff4068428a76cd8aead4f2e5bd3607` |
| `seed_extra.py` | 4,426 | `6311887344c6899f1d502dc19643563a50a468a51446c68026b2a2b9d400d56b` |
| `sakinah.service` | 622 | `aab924d815b5f94a1b6fe752cbb76cf0838a4b0a99152b612eb7ac49a190b400` |
| `www/index.html` | 128,529 | `0f25b7c646269f3ba815c9449d6233ca90f88681690ec7752e2327e00b8bf4ee` |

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
