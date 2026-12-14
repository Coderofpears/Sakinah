"""Generate Sakinah demo threads with free OpenRouter member-agents.

Each assignment is one original post plus six replies. Every agent gets the
same minimal guide and one assignment; no agent writes more than one thread.

Usage:
    python scripts/or_generate.py --start 0 --count 5 --workers 5
    python scripts/or_generate.py --start 0 --count 5 --insert
    python scripts/or_generate.py --insert-all
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "or-threads.jsonl"
KEY_FILE = Path(os.environ.get("OPENROUTER_KEY_FILE", r"C:\Users\User\AppData\Local\Temp\opencode\openrouter_key.txt"))
DSN = os.environ.get("PGDSN", "")

MODELS = [
    ("meta/muse-ember-1.1:free", {"reasoning": {"effort": "low"}}),
    ("nvidia/nemotron-3-ultra-550b-a55b:free", {"reasoning": {"effort": "low"}}),
]

SYSTEM = """You are one independent member-agent on Sakinah, a Muslim community forum. You control exactly ONE original post and its reply chain. Write like a real person, not an assistant. Never mention AI, prompts, or being a model. No pieties, no lectures, no generic advice. Be specific, warm, and honest. Output JSON only."""

FORMAT = """Return exactly this JSON shape:
{"title":"specific human title, max 12 words, no name","body":"150-220 words, first person, Markdown, one short scene, the tension, a 3-item bullet list of what you tried, and your question","comments":[
{"reply_to":null,"text":"45-75 words, top-level, shared experience, one concrete detail"},
{"reply_to":null,"text":"45-75 words, top-level, practical, two named steps"},
{"reply_to":null,"text":"45-75 words, top-level, gentle disagreement, challenge one assumption"},
{"reply_to":1,"text":"30-60 words, OP replies to comment 1, names what they will try"},
{"reply_to":2,"text":"30-60 words, another member replies to comment 2, adds a caveat"},
{"reply_to":3,"text":"30-60 words, OP replies to comment 3, concedes part and clarifies"}
]}
No author names in the JSON. No text outside the JSON."""

BAD = re.compile(r"\b(as an ai|language model|i cannot|i'm sorry, but|i am sorry, but)\b", re.I)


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


def normalize(obj):
    title = str(obj.get("title", "")).strip().strip("*").strip()
    body = str(obj.get("body", "")).strip()
    comments = obj.get("comments") or []
    if not isinstance(comments, list) or len(comments) < 6:
        raise ValueError("need six comments")
    out = {"title": title, "body": body, "comments": []}
    for i, c in enumerate(comments[:6]):
        text = str(c.get("text", "")).strip()
        text = re.sub(r"^(c\d+|comment\s*\d+)\s*[:\-]\s*", "", text, flags=re.I)
        parent = c.get("reply_to")
        if i < 3:
            parent = None
        else:
            parent = i - 2
        out["comments"].append({"reply_to": parent, "text": text})
    words = len(body.split())
    if not (8 <= len(title) <= 95):
        raise ValueError(f"title length {len(title)}")
    if not (60 <= words <= 420):
        raise ValueError(f"body words {words}")
    for c in out["comments"]:
        w = len(c["text"].split())
        if not (8 <= w <= 150):
            raise ValueError(f"comment words {w}")
        if BAD.search(c["text"]):
            raise ValueError("meta text in comment")
    if BAD.search(body):
        raise ValueError("meta text in body")
    return out


def request_thread(assignment, key, attempt=0):
    model, opts = MODELS[(assignment["index"] + attempt) % len(MODELS)]
    user = f"ASSIGNMENT\n{assignment['guide']}\n\n{FORMAT}"
    max_tokens = 4200 + (attempt * 1500)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.82,
    }
    payload.update(opts)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=data,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "HTTP-Referer": "https://sakinah.clankerresearch.org",
            "X-Title": "Sakinah demo",
        },
    )
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=360) as resp:
            d = json.load(resp)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {body}") from e
    message = (d.get("choices") or [{}])[0].get("message") or {}
    content = message.get("content") or ""
    if not content.strip():
        raise RuntimeError("empty content (reasoning used the budget)")
    result = normalize(clean_json(content))
    usage = d.get("usage") or {}
    return {
        "index": assignment["index"],
        "slug": assignment["slug"],
        "assignment": assignment,
        "model": d.get("model") or model,
        "usage": usage,
        "seconds": round(time.time() - started, 1),
        "result": result,
    }


def get_profiles():
    if not DSN:
        raise RuntimeError("set PGDSN")
    with psycopg.connect(DSN) as con:
        rows = con.execute(
            """
            select p.id, p.display_name
            from profiles p join users u on u.id = p.id
            where p.role = 'member'
              and u.email not in ('salah@sakinah.invalid',
                                  'launchgood_spotlight@bots.sakinah.invalid',
                                  'taslima_sp@yahoo.com')
            order by p.created_at
            """
        ).fetchall()
    return rows


def load_existing():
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


def load_extra():
    path = ROOT / "or-threads-deep.jsonl"
    extra = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                extra[row["index"]] = row["extra"]
            except Exception:
                pass
    return extra


def append(row):
    with OUT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run_batch(start, count, workers):
    key = load_key()
    profiles = get_profiles()
    sys.path.insert(0, str(ROOT / "scripts"))
    from or_assignments import build_assignments, guide_for

    assignments = build_assignments(profiles)
    for a in assignments:
        a["guide"] = guide_for(a)
    done = load_existing()
    todo = [a for a in assignments[start:start + count] if a["index"] not in done]
    print(f"profiles={len(profiles)} assignments={len(assignments)} batch={len(todo)} already={len(done)}", flush=True)

    ok = failed = 0
    lock = __import__("threading").Lock()

    def work(a):
        nonlocal ok, failed
        last = ""
        for attempt in range(4):
            try:
                row = request_thread(a, key, attempt)
                with lock:
                    append(row)
                    ok += 1
                print(f"  [{a['index']}] ok {row['model']} {row['seconds']}s {len(row['result']['body'].split())}w", flush=True)
                return True
            except Exception as e:
                last = str(e)[:180]
                if "429" in last:
                    time.sleep(15 + attempt * 15)
                else:
                    time.sleep(2 + attempt * 3)
        with lock:
            failed += 1
        print(f"  [{a['index']}] FAIL {last}", flush=True)
        return False

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(work, todo))
    print(f"batch done: ok={ok} failed={failed} total_saved={len(load_existing())}", flush=True)


def insert_rows():
    if not DSN:
        raise RuntimeError("set PGDSN")
    rows = list(load_existing().values())
    extras = load_extra()
    profiles = get_profiles()
    ids = [p[0] for p in profiles]
    now = datetime.now(timezone.utc)
    posts = comments = 0
    with psycopg.connect(DSN) as con:
        for row in sorted(rows, key=lambda r: r["index"]):
            a = row["assignment"]
            r = row["result"]
            idx = row["index"]
            post_id = hashlib.md5(f"or-post-{idx}".encode()).hexdigest()
            post_time = now - timedelta(days=(idx * 3) % 21, hours=(idx * 7) % 24, minutes=(idx * 13) % 60)
            text = f"**{r['title']}**\n\n{r['body']}"
            con.execute(
                """insert into posts (id,author_id,type,text,audience,custom_to,recommend,media_url,community_id,moderation_state,moderation_note,ai_review,ai_models,ai_rationale,created_at)
                   values (%s,%s,'post',%s,'public','[]',1,'',null,'active','','','','',%s)
                   on conflict (id) do nothing""",
                (post_id, a["profile_id"], text, post_time.isoformat()),
            )
            posts += 1
            others = [p for p in ids if p != a["profile_id"]]
            picks = []
            for k in range(5):
                candidate = others[(idx * 7 + k * 11) % len(others)]
                if candidate not in picks:
                    picks.append(candidate)
            while len(picks) < 5:
                candidate = others[(idx * 7 + len(picks) * 17 + 3) % len(others)]
                if candidate not in picks:
                    picks.append(candidate)
            authors = [picks[0], picks[1], picks[2], a["profile_id"], picks[3], a["profile_id"]]
            parent_ids = {}
            base_offsets = [35, 75, 140, 190, 250, 320]
            for i, c in enumerate(r["comments"]):
                cid = hashlib.md5(f"or-comment-{idx}-{i}".encode()).hexdigest()
                parent = None
                if c["reply_to"]:
                    parent = parent_ids.get(c["reply_to"])
                at = post_time + timedelta(minutes=base_offsets[i] + (idx * (i + 3)) % 40)
                con.execute(
                    """insert into comments (id,post_id,author_id,text,parent_id,created_at)
                       values (%s,%s,%s,%s,%s,%s) on conflict (id) do nothing""",
                    (cid, post_id, authors[i], c["text"], parent, at.isoformat()),
                )
                parent_ids[i + 1] = cid
                comments += 1
            extra = extras.get(idx) or []
            extra_authors = [picks[4], a["profile_id"], picks[1], picks[2]]
            extra_offsets = [380, 440, 500, 560]
            for j, c in enumerate(extra):
                i = 6 + j
                cid = hashlib.md5(f"or-comment-{idx}-{i}".encode()).hexdigest()
                parent = parent_ids.get(c["reply_to"])
                at = post_time + timedelta(minutes=extra_offsets[j] + (idx * (i + 3)) % 40)
                con.execute(
                    """insert into comments (id,post_id,author_id,text,parent_id,created_at)
                       values (%s,%s,%s,%s,%s,%s) on conflict (id) do nothing""",
                    (cid, post_id, extra_authors[j], c["text"], parent, at.isoformat()),
                )
                parent_ids[i + 1] = cid
                comments += 1
        con.commit()
    print(f"inserted posts={posts} comments={comments} total_posts_file={len(rows)} extra_threads={len(extras)}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--insert", action="store_true")
    ap.add_argument("--insert-all", action="store_true")
    args = ap.parse_args()
    if args.insert_all:
        insert_rows()
        return
    if args.count:
        run_batch(args.start, args.count, args.workers)
    if args.insert:
        insert_rows()


if __name__ == "__main__":
    main()
