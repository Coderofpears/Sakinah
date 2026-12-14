"""Deepen the 250 generated threads with four extra replies each.

The base corpus has three top-level comments and one reply under each. This pass
adds a fourth level to the first branch and extra back-and-forth under the other
two, so every thread has ten comments and genuinely nested chains.

Usage:
    python scripts/or_deepen.py --start 0 --count 3 --workers 3
    python scripts/or_deepen.py --start 0 --count 250 --workers 10
"""

import argparse
import concurrent.futures
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "or-threads.jsonl"
OUT = ROOT / "or-threads-deep.jsonl"
KEY_FILE = Path(os.environ.get(
    "OPENROUTER_KEY_FILE",
    r"C:\Users\User\AppData\Local\Temp\opencode\openrouter_key.txt",
))

MODELS = [
    ("meta/muse-ember-1.1:free", {"reasoning": {"effort": "low"}}),
    ("nvidia/nemotron-3-ultra-550b-a55b:free", {"reasoning": {"effort": "low"}}),
]

SYSTEM = (
    "You are extending one existing thread on Sakinah, a Muslim community forum. "
    "Write like the specific member described. Never mention AI, prompts, or being "
    "a model. No pieties, no lectures, no generic advice. Preserve every fact in "
    "the thread. Output JSON only."
)

FORMAT = """Return exactly this JSON:
{"comments":[
{"reply_to":4,"text":"35-65 words. A new member replies to comment 4 (the OP's reply). React to the OP's plan with one concrete caution or a different angle. Do not repeat comment 5."},
{"reply_to":7,"text":"25-55 words. The OP replies to the new comment 7 above. Acknowledge the specific point, concede or clarify, and say what they will do differently."},
{"reply_to":5,"text":"30-60 words. The author of comment 2 replies to comment 5. Add one practical detail or gently correct the caveat."},
{"reply_to":6,"text":"30-60 words. The author of comment 3 replies to comment 6. Acknowledge the OP's constraint and sharpen the original point without repeating it."}
]}
No text outside the JSON. Do not use the OP's name unless the thread already does."""


def load_key():
    if os.environ.get("OPENROUTER_API_KEY"):
        return os.environ["OPENROUTER_API_KEY"].strip()
    return KEY_FILE.read_text(encoding="utf-8").strip()


def clean_json(raw):
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    s = re.sub(r",\s*([}\]])", r"\1", s)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object")
    return json.loads(s[start:end + 1])


def format_thread(row):
    r = row["result"]
    lines = [f"TITLE: {r['title']}", "", r["body"], "", "EXISTING COMMENTS:"]
    for i, c in enumerate(r["comments"], 1):
        parent = c["reply_to"] if c["reply_to"] else "top level"
        lines.append(f"[{i}] (reply_to={parent}) {c['text']}")
    return "\n".join(lines)


def normalize(obj):
    comments = obj.get("comments")
    if not isinstance(comments, list) or len(comments) != 4:
        raise ValueError("need exactly four comments")
    out = []
    for i, c in enumerate(comments):
        text = str(c.get("text", "")).strip()
        text = re.sub(r"^(c\d+|comment\s*\d+|d\d+)\s*[:\-]\s*", "", text, flags=re.I)
        words = len(text.split())
        if not (12 <= words <= 110):
            raise ValueError(f"comment {i} words {words}")
        if re.search(r"\b(as an ai|language model|i cannot|i'm sorry, but|i am sorry, but)\b", text, re.I):
            raise ValueError("meta text")
        out.append({"reply_to": [4, 7, 5, 6][i], "text": text})
    return out


def request_extra(row, key, attempt=0):
    model, opts = MODELS[(row["index"] + attempt) % len(MODELS)]
    user = (
        "THREAD TO EXTEND\n"
        + format_thread(row)
        + "\n\nComment roles: 1, 2 and 3 are different top-level commenters. "
        "4 and 6 are the OP. 5 is another member. Keep the same voices.\n\n"
        + FORMAT
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
        ],
        "max_tokens": 2200,
        "temperature": 0.8,
    }
    payload.update(opts)
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "HTTP-Referer": "https://sakinah.clankerresearch.org",
            "X-Title": "Sakinah demo deep replies",
        },
    )
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            d = json.load(resp)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:250]}") from e
    message = (d.get("choices") or [{}])[0].get("message") or {}
    content = message.get("content") or ""
    if not content.strip():
        raise RuntimeError("empty content")
    extra = normalize(clean_json(content))
    return {
        "index": row["index"],
        "model": d.get("model") or model,
        "seconds": round(time.time() - started, 1),
        "extra": extra,
    }


def load_done():
    done = {}
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                done[row["index"]] = row
            except Exception:
                pass
    return done


def append(row):
    with OUT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=3)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    rows = [json.loads(l) for l in SRC.read_text(encoding="utf-8").splitlines() if l.strip()]
    done = load_done()
    todo = [r for r in rows[args.start:args.start + args.count] if r["index"] not in done]
    key = load_key()
    print(f"rows={len(rows)} batch={len(todo)} already={len(done)}", flush=True)

    ok = failed = 0
    lock = threading.Lock()

    def work(row):
        nonlocal ok, failed
        last = ""
        for attempt in range(4):
            try:
                out = request_extra(row, key, attempt)
                with lock:
                    append(out)
                    ok += 1
                print(f"  [{row['index']}] ok {out['model']} {out['seconds']}s", flush=True)
                return
            except Exception as e:
                last = str(e)[:200]
                if "429" in last:
                    time.sleep(15 + attempt * 20)
                else:
                    time.sleep(3 + attempt * 4)
        with lock:
            failed += 1
        print(f"  [{row['index']}] FAIL {last}", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(work, todo))
    print(f"batch done: ok={ok} failed={failed} total={len(load_done())}", flush=True)


if __name__ == "__main__":
    main()
