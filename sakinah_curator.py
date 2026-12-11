#!/usr/bin/env python3
"""sakinah_curator.py — stream, grade, and publish a curated feed dataset.

Built for Google Colab (multi-core CPU, ~2 h budget). The pipeline:

1. STREAM   Candidate posts/videos from public Hugging Face datasets with
            ``streaming=True`` (zero disk bloat):
              * YouTube-Commons (PleIAs) — CC-BY videos + transcript snippets
              * Bluesky  (alpindale/two-million-bluesky-posts)
              * Reddit   (HuggingFaceGECLM/REDDIT_submissions et al.)
              * X        (cardiffnlp/tweet_eval)
            Everything is normalized to one schema:
            id / origin_platform / media_type / title / body / media_url /
            author_name.
2. GRADE    Every item is scored 1–10 on **Beneficial Knowledge**,
            **Tranquility** (non-ragebait), and **Family-Friendliness** —
            the "Barakah Score". Backends (env ``GRADING_BACKEND``):
              * ``heuristic`` (default) — fast lexicon scorer, no downloads.
              * ``model``    — zero-shot NLI cross-encoder on CPU
                               (``cross-encoder/nli-deberta-v3-small``),
                               one model per worker process.
              * ``llm``      — batched OpenAI-compatible chat grading
                               (Groq/OpenAI/Gemini endpoint) with backoff.
            Grading fans out over all CPU cores. Only items with
            mean >= 7 and every axis >= 5 survive. Each survivor gets a
            clean ``topic`` tag and a one-sentence ``reflection_prompt``.
3. CHECKPOINT  Accepted rows are appended to a local ``.jsonl`` checkpoint
            after every batch (and progress flushed every 100 graded items),
            so a Colab disconnect loses nothing. Re-running resumes: accepted
            ids already in the checkpoint are skipped.
4. PUBLISH  Survivors become a typed ``datasets.Dataset`` and are pushed
            PUBLIC to ``HF_REPO_ID`` (split ``curated``) with ``HF_TOKEN``.

Usage (Colab): upload this file, set the env vars / Colab secrets below, run:

    !python sakinah_curator.py

Local smoke test (no network, heuristic backend only):

    python sakinah_curator.py --selftest

Environment variables
---------------------
HF_REPO_ID        e.g. "your-username/sakinah-curated-feed"   (required to push)
HF_TOKEN          write token for the Hub repo                (required to push)
GRADING_BACKEND   heuristic | model | llm                     (default heuristic)
LLM_BASE_URL      OpenAI-compatible base URL                  (default Groq)
LLM_MODEL         chat model name                             (default llama-3.3-70b-versatile)
LLM_API_KEY       key for the LLM endpoint (or GROQ_API_KEY / OPENAI_API_KEY)
ZS_MODEL          zero-shot model id for backend=model
TARGET_ACCEPTED   stop once this many rows are accepted       (default 500)
MAX_SCAN          hard cap on items graded                    (default 30000)
TIME_BUDGET_MIN   soft wall-clock budget in minutes           (default 100)
BATCH_SIZE        items per grading batch                     (default 48)
WORKERS           0 = os.cpu_count()                          (default 0)
CHECKPOINT        checkpoint .jsonl path
PUSH              0 = grade + checkpoint only, skip the push  (default 1)
SEED              shuffle seed for reproducible sampling      (default 13)
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

# --------------------------------------------------------------------------
# Config (env-driven; defaults sized for a 2-hour Colab CPU session)
# --------------------------------------------------------------------------
HF_REPO_ID = os.environ.get("HF_REPO_ID", "your-username/sakinah-curated-feed")
HF_TOKEN = os.environ.get("HF_TOKEN", "")
GRADING_BACKEND = os.environ.get("GRADING_BACKEND", "heuristic").lower()
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "llama-3.3-70b-versatile")
LLM_API_KEY = (os.environ.get("LLM_API_KEY") or os.environ.get("GROQ_API_KEY")
               or os.environ.get("OPENAI_API_KEY") or "")
ZS_MODEL = os.environ.get("ZS_MODEL", "cross-encoder/nli-deberta-v3-small")
TARGET_ACCEPTED = int(os.environ.get("TARGET_ACCEPTED", "500"))
MAX_SCAN = int(os.environ.get("MAX_SCAN", "30000"))
TIME_BUDGET_MIN = float(os.environ.get("TIME_BUDGET_MIN", "100"))
BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "48"))
WORKERS = int(os.environ.get("WORKERS", "0")) or (os.cpu_count() or 4)
CHECKPOINT = os.environ.get("CHECKPOINT", "sakinah_curated_checkpoint.jsonl")
PUSH = os.environ.get("PUSH", "1") != "0"
SEED = int(os.environ.get("SEED", "13"))
PASS_MEAN = 7.0
PASS_MIN = 5.0

TOPICS = ["Tech", "Science", "Culture", "Cooking", "Wellness", "Wisdom"]

random.seed(SEED)
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _first(row, names):
    for n in names:
        v = row.get(n)
        if v is not None and str(v).strip():
            return v
    return None


def _text(v, limit=2000):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = " ".join(str(x) for x in v)
    elif isinstance(v, dict):
        v = str(v.get("text") or v.get("content") or "")
    return re.sub(r"\s+", " ", str(v)).strip()[:limit]


def _author(row):
    a = _first(row, ["author_name", "channel_name", "channel_title", "channel",
                     "uploader", "username", "handle", "author", "user"])
    if isinstance(a, dict):
        for k in ("handle", "name", "username", "display_name", "did"):
            if a.get(k):
                return str(a[k])[:80]
        return "unknown"
    return str(a)[:80] if a else "unknown"


def _uid(platform, key):
    return hashlib.sha1(("%s:%s" % (platform, key)).encode()).hexdigest()[:16]


def _video_id(row):
    vid = _first(row, ["video_id", "youtube_id", "vid"])
    if vid:
        return str(vid)
    url = str(_first(row, ["url", "link", "video_url"]) or "")
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([\w-]{6,20})", url)
    if m:
        return m.group(1)
    rid = row.get("id")
    if rid and re.fullmatch(r"[\w-]{6,20}", str(rid)):
        return str(rid)
    return None


# --------------------------------------------------------------------------
# Per-platform normalizers -> unified dict
# --------------------------------------------------------------------------
def norm_youtube(row):
    lang = str(row.get("original_language") or "").lower()
    if lang and not lang.startswith("en"):
        return None
    vid = _video_id(row)
    if not vid:
        return None
    title = _text(_first(row, ["title", "video_title", "name"]), 300)
    snippet = _text(_first(row, ["transcript", "transcription", "subtitles",
                                 "captions", "text", "description"]), 2000)
    return {
        "id": _uid("youtube", vid),
        "origin_platform": "youtube",
        "media_type": "video",
        "title": title or "Untitled video",
        "body": snippet,
        "media_url": ("https://www.youtube-nocookie.com/embed/%s"
                      "?rel=0&modestbranding=1" % vid),
        "author_name": _author(row),
    }


def norm_bluesky(row):
    body = _text(_first(row, ["text", "post", "content", "body"]), 2000)
    if len(body) < 40:
        return None
    key = _first(row, ["uri", "url", "id", "cid"]) or body[:120]
    return {
        "id": _uid("bluesky", key),
        "origin_platform": "bluesky",
        "media_type": "post",
        "title": "",
        "body": body,
        "media_url": "",
        "author_name": _author(row),
    }


def norm_reddit(row):
    title = _text(_first(row, ["title", "link_title"]), 300)
    body = _text(_first(row, ["selftext", "body", "text", "content"]), 2000)
    if len(body) < 40 and len(title) < 20:
        return None
    key = _first(row, ["id", "name", "url", "permalink"]) or (title + body[:80])
    return {
        "id": _uid("reddit", key),
        "origin_platform": "reddit",
        "media_type": "post",
        "title": title,
        "body": body,
        "media_url": "",
        "author_name": _author(row),
    }


def norm_x(row):
    body = _text(_first(row, ["text", "tweet", "full_text", "content"]), 2000)
    if len(body) < 20:
        return None
    key = _first(row, ["id", "tweet_id", "id_str"]) or body[:120]
    return {
        "id": _uid("x", key),
        "origin_platform": "x",
        "media_type": "post",
        "title": "",
        "body": body,
        "media_url": "",
        "author_name": _author(row),
    }


NORMALIZERS = {
    "youtube": norm_youtube,
    "bluesky": norm_bluesky,
    "reddit": norm_reddit,
    "x": norm_x,
}

# (platform, [(dataset_id, config_or_None), ...candidates in preference order])
SOURCES = [
    ("youtube", [("PleIAs/YouTube-Commons", None)]),
    ("bluesky", [("alpindale/two-million-bluesky-posts", None),
                 ("withalim/bluesky-posts", None),
                 ("Roronotalt/bluesky", None)]),
    ("reddit", [("HuggingFaceGECLM/REDDIT_submissions", None),
                ("fddemarco/pushshift-reddit-comments", None),
                ("tensorshield/reddit_dataset_157", None)]),
    ("x", [("cardiffnlp/tweet_eval", "sentiment"),
           ("cardiffnlp/tweet_eval", "irony")]),
]


def _open_stream(repo, config):
    """Open a streaming dataset, resolving a split defensively."""
    from datasets import load_dataset
    if repo == "PleIAs/YouTube-Commons":
        # The dataset card points at a stale data/train-* path (no supported
        # data files); the parquet shards live at the repo root.
        return load_dataset(
            "parquet",
            data_files="hf://datasets/PleIAs/YouTube-Commons/cctube_*.parquet",
            split="train", streaming=True)
    try:
        return load_dataset(repo, config, split="train", streaming=True)
    except Exception:
        pass
    try:
        from datasets import get_dataset_split_names
        names = get_dataset_split_names(repo, config)
        if names:
            return load_dataset(repo, config, split=names[0], streaming=True)
    except Exception as e:
        raise RuntimeError("cannot open %s (%s): %s" % (repo, config, e))


def iter_source(platform, candidates):
    """Yield normalized items from the first candidate dataset that streams."""
    last_err = None
    for repo, config in candidates:
        try:
            ds = _open_stream(repo, config)
            log("streaming %s from %s (%s)" % (platform, repo, config or "default"))
            fn = NORMALIZERS[platform]
            for row in ds:
                try:
                    item = fn(row)
                except Exception:
                    continue
                if item:
                    yield item
            return
        except Exception as e:  # dataset gone/gated/schema surprise: try next
            last_err = e
            log("source %s/%s unavailable (%s) — trying next candidate"
                % (repo, config, str(e)[:160]))
    log("WARNING: no working %s source (last error: %s)" % (platform, last_err))
    return


# --------------------------------------------------------------------------
# Topic tagging (keyword classifier; LLM backend overrides with its own tag)
# --------------------------------------------------------------------------
TOPIC_KEYWORDS = {
    "Tech": ["software", "code", "programming", "computer", "linux", "python",
             "javascript", " ai ", "machine learning", "robot", "chip",
             "internet", "web", "app ", "phone", "keyboard", "server"],
    "Science": ["research", "study", "experiment", "physics", "chemistry",
                "biology", "space", "nasa", "climate", "evolution", "atom",
                "quantum", "telescope", "fossil", "gene"],
    "Culture": ["history", "museum", "art ", "music", "film", "book ", "poet",
                "novel", "language", "arabic", "translation", "tradition",
                "ancient", "heritage", "story"],
    "Cooking": ["recipe", "cook", "bake", "ingredient", "taste", "kitchen",
                "dinner", "breakfast", "sauce", "flavor", "meal", "dish"],
    "Wellness": ["sleep", "exercise", "health", "doctor", "mindful", "yoga",
                 "walk", "mental health", "stress", "nutrition", "habit"],
    "Wisdom": ["patience", "gratitude", "kindness", "wisdom", "reflect",
               "character", "virtue", "humility", "charity", "forgive",
               "prayer", "soul", "heart"],
}


def classify_topic(item):
    text = (" %s %s " % (item.get("title", ""), item.get("body", ""))).lower()
    best, best_n = "Culture", -1
    for topic, words in TOPIC_KEYWORDS.items():
        n = sum(text.count(w) for w in words)
        if n > best_n:
            best, best_n = topic, n
    return best


REFLECTIONS = {
    "Tech": "What is one small thing you could build or fix with this idea today?",
    "Science": "What surprised you most here, and how would you explain it to a friend?",
    "Culture": "Which detail from this would you like to remember and share?",
    "Cooking": "When could you try a small version of this in your own kitchen?",
    "Wellness": "What is one tiny habit from this you could start tomorrow morning?",
    "Wisdom": "How might this change the way you treat the next person you meet?",
}


def reflection_for(topic):
    return REFLECTIONS.get(topic, REFLECTIONS["Wisdom"])


# --------------------------------------------------------------------------
# Heuristic grader (pure-Python lexicons; runs anywhere, parallel-friendly)
# --------------------------------------------------------------------------
_BENEFIT = [
    "how to", "tutorial", "explain", "guide", "step by step", "steps to",
    "learn", "lesson", "tips", "advice", "recipe", "ingredients", "study",
    "research", "science", "history", "because", "means that", "example",
    "common mistake", "remember to", "try this", "you can", "first,", "then",
    "finally", "chapter", "exercise", "practice", "demonstrat", "overview",
]
_RAGE = [
    "shocking", "outrageous", "destroyed", "humiliated", "exposed", "scam",
    "fraud", "hate", "stupid", "idiot", "moron", "trash", "garbage person",
    "wake up", "sheeple", "criminals", "traitors", "invasion", "doom",
    "they don’t want you", "they don't want you", "banned", "censored",
    "you won’t believe", "you won't believe", "clickbait",
]
_PROFANITY = [
    "fuck", "shit", "bitch", "asshole", "bastard", "damn you", "whore",
    "nigger", "faggot", "retard", "cunt", "motherfucker",
]
_ADULT = [
    "porn", "sex tape", "onlyfans", "escort", "nsfw", "xxxx", "adult video",
    "hookup", "nude", "naked",
]
_VIOLENCE = [
    "kill him", "kill her", "shoot them", "bomb them", "death to", "beat up",
    "bloodbath", "massacre", "execute", "lynch", "murder all",
]
_EDU_HINTS = [
    "university", "professor", "lecture", "course", "textbook", "journal",
    "peer-reviewed", "published", "documentary", "museum", "library",
]


def _clamp10(x):
    return max(1, min(10, int(round(x))))


def heuristic_grade(item):
    title = item.get("title", "")
    body = item.get("body", "")
    text = (title + " " + body)
    low = " " + text.lower() + " "
    words = max(1, len(text.split()))

    # --- Beneficial Knowledge -------------------------------------------
    hits = sum(low.count(w) for w in _BENEFIT)
    edu = sum(low.count(w) for w in _EDU_HINTS)
    benefit = 4.5 + min(3.5, hits * 0.45) + min(1.5, edu * 0.8)
    if words < 12:
        benefit -= 1.6
    elif words > 45:
        benefit += 0.7
    if len(title) >= 25:
        benefit += 0.4
    if re.search(r"\b(i|my|me)\b", low) and hits == 0:
        benefit -= 0.8  # pure personal post with nothing taught

    # --- Tranquility (non-ragebait) --------------------------------------
    caps = sum(1 for c in text if c.isupper())
    alpha = sum(1 for c in text if c.isalpha()) or 1
    caps_ratio = caps / alpha
    rage_hits = sum(low.count(w) for w in _RAGE)
    excl = text.count("!")
    tranquility = 8.6
    tranquility -= min(4.5, rage_hits * 1.5)
    tranquility -= min(2.5, max(0.0, (caps_ratio - 0.18)) * 10)
    tranquility -= min(1.5, max(0, excl - 2) * 0.35)
    if re.search(r"\b(hate|despise|loath(e|ing))\b", low):
        tranquility -= 1.5

    # --- Family-Friendliness ---------------------------------------------
    family = 9.2
    prof = sum(low.count(w) for w in _PROFANITY)
    adult = sum(low.count(w) for w in _ADULT)
    viol = sum(low.count(w) for w in _VIOLENCE)
    family -= min(6.0, prof * 2.2)
    family -= min(7.0, adult * 3.0)
    family -= min(6.0, viol * 2.5)
    if re.search(r"\b(sex|sexual|drugs|alcohol|beer|wine|smoking)\b", low):
        family -= 0.7

    scores = {
        "beneficial": _clamp10(benefit),
        "tranquility": _clamp10(tranquility),
        "family": _clamp10(family),
    }
    return scores


# --------------------------------------------------------------------------
# Model grader (zero-shot NLI cross-encoder, one instance per worker)
# --------------------------------------------------------------------------
_MODEL = None
_DIM_STATEMENTS = [
    ("beneficial",
     "This text teaches something useful or explains a concept clearly.",
     "This text is pure entertainment, gossip, or opinion with little knowledge."),
    ("tranquility",
     "This text is calm, measured, and respectful in tone.",
     "This text is angry, outraged, or designed to provoke strong emotion."),
    ("family",
     "This text is appropriate for all ages, including children.",
     "This text contains profanity, sexual content, or violence."),
]


def _model_init():
    global _MODEL
    from sentence_transformers import CrossEncoder
    _MODEL = CrossEncoder(ZS_MODEL, max_length=512)


def _softmax(xs):
    m = max(xs)
    exps = [2.718281828 ** (x - m) for x in xs]
    s = sum(exps) or 1.0
    return [e / s for e in exps]


def _entail_idx(model):
    labels = {str(v).lower(): k for k, v in model.config.id2label.items()}
    for name, idx in labels.items():
        if "entail" in name:
            return idx
    return 1


def model_grade_batch(items):
    if _MODEL is None:
        _model_init()
    ei = _entail_idx(_MODEL)
    pairs, meta = [], []
    for it in items:
        text = (it.get("title", "") + " " + it.get("body", ""))[:1200]
        for dim, pos, neg in _DIM_STATEMENTS:
            pairs.append((text, pos))
            pairs.append((text, neg))
            meta.append(dim)
    scores = _MODEL.predict(pairs, batch_size=32, show_progress_bar=False)
    out = []
    for i, it in enumerate(items):
        dims = {}
        for d, dim in enumerate(meta[i * 6:(i + 1) * 6:2]):
            p_pos = _softmax(list(scores[(i * 6) + d * 2]))[ei]
            p_neg = _softmax(list(scores[(i * 6) + d * 2 + 1]))[ei]
            dims[dim] = _clamp10(1 + 9 * (p_pos / (p_pos + p_neg + 1e-9)))
        out.append(dims)
    return out


# --------------------------------------------------------------------------
# LLM grader (OpenAI-compatible chat endpoint, batched, stdlib HTTP)
# --------------------------------------------------------------------------
LLM_SYSTEM = (
    "You grade social-media items for a calm, family-friendly reading feed. "
    "For each item return JSON with integer scores 1-10 for: "
    "\"beneficial\" (useful knowledge taught), \"tranquility\" (calm tone, "
    "not ragebait), \"family\" (safe for all ages), plus \"topic\" (one of "
    "Tech, Science, Culture, Cooking, Wellness, Wisdom) and a one-sentence "
    "\"reflection\" prompt inviting the reader to pause and reflect. "
    "Reply with a JSON array only, one object per input item, same order, "
    "each {\"id\": ..., \"beneficial\": int, \"tranquility\": int, "
    "\"family\": int, \"topic\": str, \"reflection\": str}."
)


def _llm_call(payload_items):
    body = {
        "model": LLM_MODEL,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": LLM_SYSTEM},
            {"role": "user", "content": json.dumps(payload_items, ensure_ascii=False)},
        ],
    }
    data = json.dumps(body).encode()
    last_err = None
    for attempt in range(4):
        req = urllib.request.Request(
            LLM_BASE_URL + "/chat/completions", data=data, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + LLM_API_KEY})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                resp = json.loads(r.read().decode())
            content = resp["choices"][0]["message"]["content"]
            content = re.sub(r"^```(?:json)?|```$", "", content.strip(),
                             flags=re.M)
            return json.loads(content)
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep((2 ** attempt) + random.random())
                continue
            raise
        except Exception as e:  # timeouts, malformed JSON, ...
            last_err = e
            if attempt < 3:
                time.sleep((2 ** attempt) + random.random())
                continue
            raise
    raise RuntimeError("LLM grading failed: %s" % last_err)


def llm_grade_batch(items):
    payload = [{"id": it["id"], "title": it.get("title", "")[:200],
                "body": it.get("body", "")[:900]} for it in items]
    graded = _llm_call(payload)
    by_id = {str(g.get("id")): g for g in graded if isinstance(g, dict)}
    out = []
    for it in items:
        g = by_id.get(it["id"]) or {}
        out.append({
            "beneficial": _clamp10(g.get("beneficial", 5)),
            "tranquility": _clamp10(g.get("tranquility", 5)),
            "family": _clamp10(g.get("family", 5)),
            "_topic": g.get("topic") if g.get("topic") in TOPICS else None,
            "_reflection": str(g.get("reflection") or "")[:300] or None,
        })
    return out


# --------------------------------------------------------------------------
# Batch grading dispatch (shared by process/thread workers)
# --------------------------------------------------------------------------
def grade_batch(items):
    """Return list of (scores_dict, topic, reflection) aligned with items."""
    if GRADING_BACKEND == "llm":
        raw = llm_grade_batch(items)
        res = []
        for it, g in zip(items, raw):
            topic = g.pop("_topic") or classify_topic(it)
            refl = g.pop("_reflection") or reflection_for(topic)
            res.append((g, topic, refl))
        return res
    if GRADING_BACKEND == "model":
        raw = model_grade_batch(items)
    else:
        raw = [heuristic_grade(it) for it in items]
    return [(g, classify_topic(it), reflection_for(classify_topic(it)))
            for it, g in zip(items, raw)]


def _barakah(scores):
    vals = [scores["beneficial"], scores["tranquility"], scores["family"]]
    return round(sum(vals) / 3.0, 1), min(vals)


def _passes(scores):
    mean, mn = _barakah(scores)
    return mean >= PASS_MEAN and mn >= PASS_MIN, mean


# --------------------------------------------------------------------------
# Checkpointing (resume-safe append-only .jsonl + progress sidecar)
# --------------------------------------------------------------------------
def load_checkpoint(path):
    done_ids, rows = set(), []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                done_ids.add(row["id"])
                rows.append(row)
    return done_ids, rows


# --------------------------------------------------------------------------
# Publish
# --------------------------------------------------------------------------
def publish(rows):
    from datasets import Dataset, Features, Sequence, Value
    features = Features({
        "id": Value("string"),
        "origin_platform": Value("string"),
        "media_type": Value("string"),
        "topic": Value("string"),
        "title": Value("string"),
        "body": Value("string"),
        "media_url": Value("string"),
        "author_name": Value("string"),
        "barakah_score": Value("float32"),
        "reflection_prompt": Value("string"),
        "curated_at": Value("string"),
    })
    ds = Dataset.from_list(rows, features=features)
    ds.push_to_hub(HF_REPO_ID, split="curated", private=False, token=HF_TOKEN or None)
    log("pushed %d rows -> %s (split=curated, public)" % (len(rows), HF_REPO_ID))
    return ds


def print_summary(scanned, accepted_rows):
    by_topic = collections.Counter(r["topic"] for r in accepted_rows)
    by_platform = collections.Counter(r["origin_platform"] for r in accepted_rows)
    rate = (100.0 * len(accepted_rows) / scanned) if scanned else 0.0
    print("\n================ Sakinah curator summary ================")
    print("items scanned    : %d" % scanned)
    print("items accepted   : %d (%.1f%%)" % (len(accepted_rows), rate))
    print("grading backend  : %s" % GRADING_BACKEND)
    print("\nby topic:")
    for topic in TOPICS:
        if by_topic.get(topic):
            print("  %-10s %d" % (topic, by_topic[topic]))
    print("\nby platform:")
    for plat, n in by_platform.most_common():
        print("  %-10s %d" % (plat, n))
    print("=========================================================")


# --------------------------------------------------------------------------
# Main pipeline
# --------------------------------------------------------------------------
def ensure_datasets():
    try:
        import datasets  # noqa: F401
        return
    except ImportError:
        log("datasets not installed — pip installing (Colab bootstrap)…")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q",
                               "datasets", "huggingface_hub"])


def main():
    t0 = time.time()
    deadline = t0 + TIME_BUDGET_MIN * 60
    ensure_datasets()

    if GRADING_BACKEND == "llm" and not LLM_API_KEY:
        raise SystemExit("GRADING_BACKEND=llm needs LLM_API_KEY (or GROQ_API_KEY/"
                         "OPENAI_API_KEY) in the environment.")

    done_ids, accepted = load_checkpoint(CHECKPOINT)
    if accepted:
        log("resuming: %d accepted rows already in %s" % (len(accepted), CHECKPOINT))

    iterators = []
    for platform, candidates in SOURCES:
        it = iter_source(platform, candidates)
        iterators.append(it)

    scanned = 0
    graded_since_ckpt = 0
    workers = max(1, WORKERS)

    def next_batch():
        batch = []
        for it in iterators:
            try:
                for _ in range(BATCH_SIZE // len(iterators) + 1):
                    batch.append(next(it))
            except StopIteration:
                pass
        return batch

    def handle_results(items, graded):
        nonlocal scanned, graded_since_ckpt
        scanned += len(items)
        graded_since_ckpt += len(items)
        new_rows = []
        for item, (scores, topic, refl) in zip(items, graded):
            ok, mean = _passes(scores)
            if not ok or item["id"] in done_ids:
                continue
            done_ids.add(item["id"])
            new_rows.append({
                "id": item["id"],
                "origin_platform": item["origin_platform"],
                "media_type": item["media_type"],
                "topic": topic,
                "title": item.get("title", ""),
                "body": item.get("body", ""),
                "media_url": item.get("media_url", ""),
                "author_name": item.get("author_name", ""),
                "barakah_score": float(mean),
                "reflection_prompt": refl,
                "curated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
        if new_rows:
            with open(CHECKPOINT, "a", encoding="utf-8") as f:
                for r in new_rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            accepted.extend(new_rows)
        if graded_since_ckpt >= 100:
            with open(CHECKPOINT + ".progress.json", "w", encoding="utf-8") as f:
                json.dump({"scanned": scanned, "accepted": len(accepted),
                           "elapsed_min": round((time.time() - t0) / 60, 1)}, f)
            log("checkpoint: scanned=%d accepted=%d (%.1f%%) elapsed=%.1f min"
                % (scanned, len(accepted),
                   100.0 * len(accepted) / max(1, scanned),
                   (time.time() - t0) / 60))
            graded_since_ckpt = 0
        return len(new_rows)

    log("grading backend=%s workers=%d target=%d max_scan=%d budget=%.0f min"
        % (GRADING_BACKEND, workers, TARGET_ACCEPTED, MAX_SCAN, TIME_BUDGET_MIN))

    pending = []
    if GRADING_BACKEND == "llm":
        # Threads: HTTP-bound; each call grades a batch of up to 8 items.
        with ThreadPoolExecutor(max_workers=min(8, workers)) as ex:
            while len(accepted) < TARGET_ACCEPTED and scanned < MAX_SCAN:
                if time.time() > deadline:
                    log("time budget reached — stopping scan")
                    break
                batch = next_batch()
                if not batch:
                    break
                chunks = [batch[i:i + 8] for i in range(0, len(batch), 8)]
                futs = {ex.submit(grade_batch, c): c for c in chunks}
                for fut in as_completed(futs):
                    try:
                        handle_results(futs[fut], fut.result())
                    except Exception as e:
                        log("batch failed, skipped: %s" % str(e)[:160])
                if scanned % 500 < BATCH_SIZE:
                    log("scanned=%d accepted=%d" % (scanned, len(accepted)))
    else:
        init = _model_init if GRADING_BACKEND == "model" else None
        with ProcessPoolExecutor(max_workers=workers, initializer=init) as ex:
            while len(accepted) < TARGET_ACCEPTED and scanned < MAX_SCAN:
                if time.time() > deadline:
                    log("time budget reached — stopping scan")
                    break
                batch = next_batch()
                if not batch:
                    break
                fut = ex.submit(grade_batch, batch)
                try:
                    handle_results(batch, fut.result())
                except Exception as e:
                    log("batch failed, skipped: %s" % str(e)[:300])
                if scanned % 500 < BATCH_SIZE:
                    log("scanned=%d accepted=%d" % (scanned, len(accepted)))

    with open(CHECKPOINT + ".progress.json", "w", encoding="utf-8") as f:
        json.dump({"scanned": scanned, "accepted": len(accepted),
                   "elapsed_min": round((time.time() - t0) / 60, 1),
                   "finished_at": datetime.now(timezone.utc).isoformat()}, f)

    print_summary(scanned, accepted)

    if PUSH:
        if not accepted:
            log("nothing accepted — nothing to push")
        elif not HF_TOKEN and HF_REPO_ID.startswith("your-username"):
            log("PUSH skipped: set HF_TOKEN and HF_REPO_ID (checkpoint kept at %s)"
                % CHECKPOINT)
        else:
            publish(accepted)
    else:
        log("PUSH=0 — checkpoint only: %s (%d rows)" % (CHECKPOINT, len(accepted)))


# --------------------------------------------------------------------------
# Self-test (no network): heuristic + topic + reflection on fixed samples
# --------------------------------------------------------------------------
def selftest():
    samples = [
        {"id": "t1", "origin_platform": "youtube", "media_type": "video",
         "title": "How to make a simple sourdough starter at home",
         "body": ("Step by step: mix flour and water, cover, and feed daily. "
                  "You can learn the signs of a healthy culture in about a "
                  "week. Common mistake: keeping it too cold. Try this "
                  "simple schedule and your starter will be ready to bake."),
         "media_url": "https://www.youtube-nocookie.com/embed/x?rel=0",
         "author_name": "Home Baking Basics"},
        {"id": "t2", "origin_platform": "x", "media_type": "post", "title": "",
         "body": ("SHOCKING!!! They DESTROYED everything and nobody talks "
                  "about it!! You won't believe what these idiots did next!!! "
                  "WAKE UP sheeple, the scandal is exposed!!!"),
         "media_url": "", "author_name": "rageaccount"},
        {"id": "t3", "origin_platform": "reddit", "media_type": "post",
         "title": "Best way to fix a leaky faucet?",
         "body": ("This fucking shit is driving me crazy, the damn sink is "
                  "pissing everywhere. Any bastard know a fix that isn't "
                  "bullshit?"),
         "media_url": "", "author_name": "frustrated_diy"},
        {"id": "t4", "origin_platform": "bluesky", "media_type": "post",
         "title": "",
         "body": ("Sat with my grandmother today while she folded laundry and "
                  "told stories about the village she grew up in. Patience, "
                  "she said, is the kindest form of strength. Grateful for "
                  "quiet afternoons like this."),
         "media_url": "", "author_name": "quietdays"},
    ]
    for item in samples:
        scores, topic, refl = grade_batch([item])[0]
        ok, mean = _passes(scores)
        print("%s %-9s barakah=%4.1f min=%d pass=%s topic=%s scores=%s"
              % (item["id"], item["origin_platform"], mean,
                 min(scores.values()), ok, topic, scores))
        print("   reflection: %s" % refl)
    print("selftest OK (heuristic backend; set GRADING_BACKEND=model|llm for real runs)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Sakinah curator: stream, grade, publish.")
    ap.add_argument("--selftest", action="store_true",
                    help="grade 4 fixed samples with the heuristic backend and exit")
    args = ap.parse_args()
    if args.selftest:
        selftest()
    else:
        main()
