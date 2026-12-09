#!/usr/bin/env python3
"""Sakinah AI layer — OpenRouter free models, server-side only (on the Pi).

All AI calls happen here, on the Raspberry Pi. The browser never sees the
key. Free models are tried in order; the first one that answers wins, so a
single model outage degrades instead of taking moderation down.

Three jobs:
  review_post(text)     -> verdict for a new post (allow/restrict/hold/remove)
  match_knowledge(q, e) -> best verified knowledge entry for a question
  decide(text)          -> live draft check (the /ai/decide endpoint)
"""

import json
import os
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(HERE, "secrets", "openrouter_key.txt")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Free models, tried in order. The decider (nemotron lightning) is first;
# gemma and the nano reasoning model are fallbacks.
MODELS = [
    "nvidia/nemotron-3.5-lightning:free",
    "google/gemma-4-31b-it:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
]

# Timeouts stay under Cloudflare's 100 s edge limit (524 otherwise).
AI_TIMEOUT = int(os.environ.get("SAKINAH_AI_TIMEOUT", "95"))
REVIEW_TIMEOUT = int(os.environ.get("SAKINAH_REVIEW_TIMEOUT", "90"))
# Posting must stay snappy: the deterministic scan already ran, so the AI
# reviewer only gets a short window before we fall back to the scan verdict.
POST_REVIEW_TIMEOUT = int(os.environ.get("SAKINAH_POST_REVIEW_TIMEOUT", "20"))
MAX_BODY_TOKENS = 3500
MAX_ATTEMPT_SECONDS = 45


def load_key():
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    try:
        with open(KEY_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


OR_KEY = load_key()


def extract_json(text):
    """Pull the first balanced {...} JSON object out of model output."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _chat_once(model, messages, max_tokens, timeout, reasoning=True):
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    if reasoning:
        # keep chain-of-thought short; reasoning models need token headroom
        body["reasoning"] = {"effort": "low"}
    req = urllib.request.Request(
        OPENROUTER_URL, data=json.dumps(body).encode("utf-8"), method="POST")
    req.add_header("Authorization", "Bearer " + OR_KEY)
    req.add_header("Content-Type", "application/json")
    req.add_header("HTTP-Referer", "https://sakinah.clankerresearch.org")
    req.add_header("X-Title", "Sakinah")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    text = msg.get("content") or ""
    if not text.strip():
        text = msg.get("reasoning") or ""
    return text


def chat(messages, max_tokens=MAX_BODY_TOKENS, timeout=AI_TIMEOUT):
    """Try the free models in order. Returns (text, model) or raises.

    `timeout` is an overall deadline, not a per-attempt one, so a slow or
    hanging provider can never push the request past Cloudflare's edge limit.
    """
    deadline = time.time() + timeout
    last_error = None
    for model in MODELS:
        for reasoning in (True, False):
            remaining = deadline - time.time()
            if remaining <= 1:
                break
            try:
                text = _chat_once(model, messages, max_tokens,
                                  min(remaining, MAX_ATTEMPT_SECONDS), reasoning)
                if text.strip():
                    return text, model
            except urllib.error.HTTPError as e:
                last_error = e
                # a rejected "reasoning" param is fine — retry without it;
                # anything else on this model means move to the next one
                if e.code == 400 and reasoning:
                    continue
                break
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_error = e
                break
    raise last_error or RuntimeError("no AI models available")


# ---------------- prompts (docs/ALGORITHM.md, Part A) ----------------
REVIEW_SYSTEM = (
    "You are the moderation reviewer for Sakinah, a personal-first social "
    "platform guided by Islamic ethical principles (maqasid al-shari'ah: "
    "preservation of deen/faith, nafs/life, aql/intellect, ird/private life, "
    "mal/property). Prevention over punishment; tazkirah (gentle reminder) "
    "over shaming; every action must be appealable.\n"
    "Harm detectors: S1 backbiting/ghibah, S2 tale-carrying/namimah, S3 "
    "unverified claim spread, S4 private-life exposure, S5 presenting rulings "
    "as fatwa, S6 incitement to harm, S7 fraud/scam patterns.\n"
    "Benefit detectors: B1 sourced knowledge, B2 refined speech, B3 "
    "educational value, B4 repair/de-escalation.\n"
    "Scoring: harm H = sum of detector weights x confidence (cap 6). Benefit "
    "B = sum of benefit values (cap 3). Net N = H - 0.5*B.\n"
    "Decision ladder: N<1.0 allow; 1.0<=N<2.5 restrict (hidden from "
    "recommendation feeds, appealable); 2.5<=N<4.0 hold for human review "
    "(tabayyun); N>=4.0 with a daruri-level harm (S6 or S4) and "
    "confidence>=0.8 remove; otherwise hold.\n"
    "Tabayyun rule: if confidence is below 0.6, choose hold — never auto-act "
    "on uncertainty. Fatwa-style content (S5) always routes to humans (hold).\n"
    'Reply with STRICT JSON only, no prose: {"decision":"allow|restrict|hold'
    '|remove","harm":number,"benefit":number,"net":number,"confidence":number,'
    '"signals":["S1" or other detector ids],"rationale":"one calm sentence"}'
)

KNOWLEDGE_SYSTEM = (
    "You are Sakinah's knowledge matcher. Given a member's question and a "
    "list of verified knowledge entries (id, question, answer), choose the "
    "ONE entry that best and most honestly answers the question. Prefer "
    "entries whose question and answer genuinely address the topic; do not "
    "force a match.\n"
    'Reply with STRICT JSON only: {"match_id":"<entry id or null>",'
    '"score":number 0..1,"rationale":"one sentence"}'
)


def _verdict_from(parsed):
    decision = parsed.get("decision")
    if decision not in ("allow", "restrict", "hold", "remove"):
        return None
    signals = parsed.get("signals") or []
    signals = [s for s in signals if isinstance(s, str) and s.upper().startswith(("S", "B"))]
    return {
        "decision": decision,
        "harm": parsed.get("harm"),
        "benefit": parsed.get("benefit"),
        "net": parsed.get("net"),
        "confidence": parsed.get("confidence"),
        "signals": signals,
        "rationale": str(parsed.get("rationale", ""))[:400],
    }


def review_post(text, timeout=REVIEW_TIMEOUT):
    """AI review of a new post. Returns a verdict dict or a degraded result
    (decision None) when the AI is unavailable — the caller then falls back
    to the deterministic scan."""
    if not OR_KEY:
        return {"decision": None, "signals": [], "rationale": "", "degraded": True,
                "models": []}
    try:
        out, model = chat([
            {"role": "system", "content": REVIEW_SYSTEM},
            {"role": "user", "content": "Review this post:\n\n" + text[:4000]},
        ], timeout=timeout)
    except Exception:
        return {"decision": None, "signals": [], "rationale": "", "degraded": True,
                "models": []}
    parsed = extract_json(out)
    verdict = _verdict_from(parsed) if parsed else None
    if not verdict:
        return {"decision": None, "signals": [],
                "rationale": "AI reviewer unclear — deterministic scan applied.",
                "degraded": True, "models": [model]}
    verdict["degraded"] = False
    verdict["models"] = [model]
    return verdict


def match_knowledge(query, entries, timeout=AI_TIMEOUT):
    """Semantic match of a question against knowledge entries."""
    if not OR_KEY or not query or not entries:
        return {"match_id": None, "rationale": "", "degraded": True}
    listing = "\n".join(
        "- id=%s | Q: %s | A: %s" % (
            str(e.get("id", "?"))[:40],
            str(e.get("question", ""))[:200],
            str(e.get("answer", ""))[:300],
        ) for e in entries[:12]
    )
    try:
        out, model = chat([
            {"role": "system", "content": KNOWLEDGE_SYSTEM},
            {"role": "user", "content": "Question: " + query + "\n\nEntries:\n" + listing},
        ], max_tokens=2500, timeout=timeout)
    except Exception:
        return {"match_id": None, "rationale": "", "degraded": True}
    parsed = extract_json(out)
    if not parsed:
        return {"match_id": None, "rationale": "", "degraded": True}
    valid_ids = {str(e.get("id")) for e in entries}
    mid = parsed.get("match_id")
    if mid not in valid_ids:
        mid = None
    return {
        "match_id": mid,
        "score": parsed.get("score"),
        "rationale": str(parsed.get("rationale", ""))[:300],
        "degraded": False,
    }
