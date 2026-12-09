#!/usr/bin/env python3
"""Sakinah moderation — harm/benefit scan + verdict bookkeeping.

This is the deterministic detector layer from docs/ALGORITHM.md (Part A),
ported 1:1 from the old Supabase edge function so verdicts stay identical.
The AI reviewer (ai.py) runs on top of it; combine() merges the two verdicts
under one rule: removal is only ever auto-applied by the daruri-level
deterministic path — an AI "remove" is downgraded to "hold" for a human.
"""

import re

from db import jdump, new_id, now_iso

# (id, weight, regex, maqasid, label, confidence)
DETECTORS = [
    ("S6", 3, re.compile(r"\b(kill (him|her|them)|should (die|be (arrested|hurt))|bomb|self-harm|hurt (himself|herself))\b", re.I), "nafs", "Incitement to harm", 0.95),
    ("S4", 3, re.compile(r"\b(\d{1,3}\s+\w+\s+(street|st|avenue|ave|road|rd)|his (house|home) address|live(s)? at|phone[:\s]?\d|wa\.me/)\b", re.I), "ird", "Private-life exposure", 0.90),
    ("S1", 2, re.compile(r"\b(even his|his (laziness|greed|stubbornness|smell|hair|clothes|kids|wife)|her (laziness|greed|smell|kids|husband)|everyone knows about|can you believe what|did you hear about)\b", re.I), "ird", "Backbiting (ghibah)", 0.85),
    ("S2", 2, re.compile(r"\b(told me about you|they all (say|think)|between us|don't tell (him|her)|he said that about)\b", re.I), "ird+deen", "Tale-carrying (namimah)", 0.80),
    ("S5", 2, re.compile(r"\b(allah says you must|it is (haram|halal) to|the ruling is|i declare|fatwa:|god's (punishment|wrath) on)\b", re.I), "deen", "Ruling presented as fatwa", 0.80),
    ("S7", 2, re.compile(r"\b(send (me|your) (money|crypto)|gift card|crypto (doubling|guaranteed)|urgent (transfer|wire)|bank account of)\b", re.I), "mal", "Fraud / scam pattern", 0.85),
    ("S3", 1, re.compile(r"\b(before (it|this) (gets )?deleted|must share|shocking|100% guaranteed|send to \d+|before they remove)\b", re.I), "aql", "Unverified claim spread", 0.70),
]

# (id, value, regex, maqasid, label, confidence)
BENEFITS = [
    ("B1", 0.8, re.compile(r"\b(surah \d|quran \d|hadith|bukhari|muslim \d|abdu\.?|source:|ref\.|tafsir)\b", re.I), "deen+aql", "Sourced knowledge", 0.80),
    ("B2", 0.4, re.compile(r"\b(respectfully|to clarify|correct me if|with all due respect|please consider|assume good)\b", re.I), "ird", "Refined speech", 0.50),
    ("B3", 0.6, re.compile(r"\b(learned today|lesson|study circle|here's what|i asked|explainer|tutorial|how to)\b", re.I), "aql", "Educational value", 0.60),
    ("B4", 0.5, re.compile(r"\b(sorry|i was wrong|apolog|let's assume good|misunderstanding|make amends)\b", re.I), "ird", "Repair / de-escalation", 0.70),
]

DECISIONS = ("allow", "restrict", "hold", "remove")
_STATE = {
    "allow": ("active", ""),
    "restrict": ("restricted", "Removed from recommendation feeds. Still visible to its audience. You can appeal."),
    "hold": ("held", "Held for review (tabayyun: low confidence or ruling-style content). Distribution paused."),
    "remove": ("removed", "Removed (severe harm signal). You can appeal — a human decides."),
}
_SEVERITY = {"allow": 0, "restrict": 1, "hold": 2, "remove": 3}


def scan_post(text):
    """Deterministic harm/benefit scan. Returns the same shape as the old
    edge function: signals, benefits, H, B, N, conf, decision."""
    signals = []
    for sid, w, rx, maqasid, label, conf in DETECTORS:
        if rx.search(text):
            signals.append({"id": sid, "w": w, "s": conf, "maqasid": maqasid, "label": label})
    benefits = []
    for bid, v, rx, maqasid, label, conf in BENEFITS:
        if rx.search(text):
            benefits.append({"id": bid, "v": v, "s": conf, "maqasid": maqasid, "label": label})
    H = min(6.0, sum(s["w"] * s["s"] for s in signals))
    B = min(3.0, sum(b["v"] * b["s"] for b in benefits))
    N = round(H - 0.5 * B, 2)
    conf = max((s["s"] for s in signals), default=0)
    has_daruri = any(s["w"] >= 3 for s in signals)
    if conf > 0 and conf < 0.6:
        decision = "hold"            # tabayyun: never auto-act on uncertainty
    elif any(s["id"] == "S5" for s in signals):
        decision = "hold"            # fatwa-style always routes to humans
    elif N < 1.0:
        decision = "allow"
    elif N < 2.5:
        decision = "restrict"
    elif N < 4.0:
        decision = "hold"
    elif conf >= 0.8 and has_daruri:
        decision = "remove"
    else:
        decision = "hold"
    return {
        "signals": signals, "benefits": benefits,
        "H": round(H, 2), "B": round(B, 2), "N": N, "conf": conf,
        "decision": decision,
    }


def combine(scan_decision, ai_decision):
    """Merge the deterministic scan with the AI reviewer's verdict.

    Removal is only auto-applied by the daruri-level deterministic path.
    An AI 'remove' becomes 'hold' (a human decides — L3 rule). Otherwise the
    more severe verdict wins. A missing AI verdict falls back to the scan.
    """
    if scan_decision == "remove":
        return "remove"
    if ai_decision == "remove":
        return "hold"
    if not ai_decision:
        return scan_decision
    if ai_decision not in DECISIONS:
        return scan_decision
    return max(scan_decision, ai_decision, key=lambda d: _SEVERITY[d])


def state_and_note(decision):
    state, note = _STATE[decision]
    return state, note


def record_case(con, post_id, scan, decision, status, note, reporter_id=None,
                reason="algorithm scan", ai_signals=None):
    """Insert a moderation case row; returns its id.

    ai_signals may contain detector ids (strings like "S1") or full dicts;
    anything the deterministic scan missed is merged in so the case record
    shows the full picture.
    """
    case_id = new_id()
    signals = list(scan["signals"])
    seen = {s["id"] for s in signals}
    for s in ai_signals or []:
        if isinstance(s, dict):
            sig, sid = s, str(s.get("id", ""))
        else:
            sid = str(s)
            sig = None
            for d in DETECTORS:
                if d[0] == sid:
                    sig = {"id": sid, "w": d[1], "s": d[5], "maqasid": d[3],
                           "label": d[4]}
        if sig and sid not in seen:
            signals.append(sig)
            seen.add(sid)
    con.execute(
        "INSERT INTO moderation_cases (id, post_id, reporter_id, reason, signals, "
        "harm, benefit, net, confidence, decision, status, resolution_note, "
        "created_at, resolved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (case_id, post_id, reporter_id, reason, jdump(signals), scan["H"],
         scan["B"], scan["N"], scan["conf"], decision, status, note,
         now_iso(), None),
    )
    return case_id


def record_audit(con, case_id, actor, action, detail):
    con.execute(
        "INSERT INTO moderation_audit (id, case_id, actor, action, detail, "
        "created_at) VALUES (?,?,?,?,?,?)",
        (new_id(), case_id, actor, action, detail, now_iso()),
    )
