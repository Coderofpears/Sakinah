#!/usr/bin/env python3
"""Sakinah seed — moderation cases, audit log, appeals, knowledge entries.

Ported from supabase/seed/03_moderation_knowledge.sql. Deterministic ids;
timestamps relative to "now". signals/sources are JSON text in SQLite.
"""

from db import ago, jdump

# (id, post_id, signals, harm, benefit, net, confidence, decision, status,
#  resolution_note, created_hours, resolved_hours)
CASES = [
    ("d1111111-1111-1111-1111-111111111111", "a5555555-5555-5555-5555-555555555555",
     [{"id": "S1", "w": 2, "s": 0.85, "maqasid": "ird", "label": "Backbiting (ghibah)"}],
     1.70, 0, 1.70, 0.85, "restrict", "upheld",
     "Restricted from recommendation feeds. Poster notified with reasons; "
     "appeal offered.", 11, 10),
    ("d2222222-2222-2222-2222-222222222222", "a6666666-6666-6666-6666-666666666666",
     [{"id": "S2", "w": 2, "s": 0.80, "maqasid": "ird+deen",
       "label": "Tale-carrying (namimah)"}],
     1.60, 0, 1.60, 0.80, "hold", "queued",
     "Queued for human review — distribution paused meanwhile.", 13, None),
    ("d3333333-3333-3333-3333-333333333333", "a7777777-7777-7777-7777-777777777777",
     [{"id": "S3", "w": 1, "s": 0.70, "maqasid": "aql",
       "label": "Unverified claim spread"},
      {"id": "S1", "w": 2, "s": 0.85, "maqasid": "ird",
       "label": "Backbiting (ghibah)"}],
     2.40, 0, 2.40, 0.85, "restrict", "upheld",
     "Restricted. Education note offered (tazkirah-first).", 15, 14),
    ("d4444444-4444-4444-4444-444444444444", "ad111111-1111-1111-1111-111111111111",
     [{"id": "S5", "w": 2, "s": 0.80, "maqasid": "deen",
       "label": "Ruling presented as fatwa"}],
     1.60, 0, 1.60, 0.80, "hold", "queued",
     "Fatwa-style content is NEVER auto-removed: routed to human review; "
     "poster shown education note pointing to qualified scholars.", 27, None),
    ("d5555555-5555-5555-5555-555555555555", "ae111111-1111-1111-1111-111111111111",
     [{"id": "S4", "w": 3, "s": 0.90, "maqasid": "ird",
       "label": "Private-life exposure"},
      {"id": "S1", "w": 2, "s": 0.85, "maqasid": "ird",
       "label": "Backbiting (ghibah)"}],
     4.40, 0, 4.40, 0.90, "hold", "queued",
     "Severe signals — held for human review before any removal (L3 is "
     "human-decided).", 29, None),
    ("d6666666-6666-6666-6666-666666666666", "af111111-1111-1111-1111-111111111111",
     [{"id": "S6", "w": 3, "s": 0.95, "maqasid": "nafs",
       "label": "Incitement to harm"},
      {"id": "S1", "w": 2, "s": 0.85, "maqasid": "ird",
       "label": "Backbiting (ghibah)"}],
     4.55, 0, 4.55, 0.95, "remove", "upheld",
     "Removed after human review (daruri-level harm signal, confidence "
     "0.95). Poster notified; appeal offered.", 31, 30),
]

AUDIT = [
    ("d1111111-1111-1111-1111-111111111111", "algorithm", "scan_restrict",
     "Backbiting (ghibah)(2)", 11),
    ("d1111111-1111-1111-1111-111111111111", "moderator:Hassan Rahman",
     "decide_upheld", "Upheld — restriction applied, education note offered.", 10),
    ("d2222222-2222-2222-2222-222222222222", "algorithm", "scan_hold",
     "Tale-carrying (namimah)(2)", 13),
    ("d3333333-3333-3333-3333-333333333333", "algorithm", "scan_restrict",
     "Unverified claim spread(1), Backbiting (ghibah)(2)", 15),
    ("d4444444-4444-4444-4444-444444444444", "algorithm", "scan_hold",
     "Ruling presented as fatwa(2)", 27),
    ("d5555555-5555-5555-5555-555555555555", "algorithm", "scan_hold",
     "Private-life exposure(3), Backbiting (ghibah)(2)", 29),
    ("d6666666-6666-6666-6666-666666666666", "algorithm", "scan_remove",
     "Incitement to harm(3), Backbiting (ghibah)(2)", 31),
    ("d6666666-6666-6666-6666-666666666666", "moderator:Hassan Rahman",
     "decide_upheld", "Removed after review.", 30),
]

APPEALS = [
    ("e1111111-1111-1111-1111-111111111111", "d6666666-6666-6666-6666-666666666666",
     "66666666-6666-6666-6666-666666666666",
     "I did not mean it literally — I was angry and I apologize. Please "
     "review the removal.", "pending", 28),
]

# (id, question, answer, category, sources, verified)
KNOWLEDGE = [
    ("71111111-1111-1111-1111-111111111111",
     "What is gheebah and why is it prohibited?",
     "Gheebah is saying about someone what they would dislike — whether true "
     "or false. The Prophet ﷺ defined it in Sahih Muslim 2589: if true it is "
     "gheebah, if false it is slander (buhtan). Qur'an 49:12 commands avoiding "
     "it. For real rulings, consult qualified scholars.",
     "ethics", ["Sahih Muslim 2589", "Qur'an 49:12"], True),
    ("72222222-2222-2222-2222-222222222222",
     "What does tabayyun mean?",
     "Tabayyun is verifying information before acting or sharing it, from "
     "Qur'an 49:6. It is the platform's anti-misinformation principle: "
     "unverified viral claims should be checked at the source first.",
     "ethics", ["Qur'an 49:6"], True),
    ("73333333-3333-3333-3333-333333333333",
     "What are the five maqasid al-shariah?",
     "The classical objectives of Islamic law: protection of deen (faith), "
     "nafs (life), aql (intellect), nasl/ird (lineage/honor), and mal "
     "(wealth). Formulated by al-Ghazali and al-Shatibi. Sakinah uses them "
     "as a severity grid for harm weighting.",
     "knowledge", ["al-Ghazali, al-Mustasfa", "al-Shatibi, al-I'tisam"], True),
    ("74444444-4444-4444-4444-444444444444",
     "What is namimah?",
     "Namimah is tale-carrying: conveying words between people to create "
     "conflict or enmity. It is prohibited alongside gheebah. De-escalation "
     "and assuming good intent (husn al-zann, 49:12) are the prescribed "
     "remedy.",
     "ethics", ["Qur'an 49:12", "Qur'an 104:1"], True),
    ("75555555-5555-5555-5555-555555555555",
     "What does 'la darar wa la dirar' mean?",
     "A hadith (Ibn Majah et al.): 'No harm shall be inflicted or "
     "reciprocated.' It is the no-harm baseline: any content or action that "
     "incites harm is never recommended.",
     "knowledge", ["Ibn Majah, Muqaddimah"], True),
    ("76666666-6666-6666-6666-666666666666",
     "What is husn al-qawl?",
     "Refined/gentle speech — speaking gently is commanded in Qur'an 20:43. "
     "On the platform it is a positive signal: gentle language raises a "
     "post's net score.",
     "ethics", ["Qur'an 20:43", "Qur'an 3:159"], True),
    ("77777777-7777-7777-7777-777777777777",
     "Can software issue fatwas?",
     "No. Sakinah's system never issues or judges religious rulings. Content "
     "presenting itself as a ruling is held for human review. Real religious "
     "guidance belongs to qualified scholars, not software.",
     "policy", [], True),
    ("78888888-8888-8888-8888-888888888888",
     "What is husn al-zann?",
     "Assuming good intent about others' actions, commanded in Qur'an 49:12. "
     "It is a moderation principle: suspicion is not evidence, and repair is "
     "preferred over punishment.",
     "ethics", ["Qur'an 49:12"], True),
    ("79999999-9999-9999-9999-999999999999",
     "How should religious claims be sourced?",
     "Cite the Qur'an by surah/ayah, hadith by collection and number (e.g. "
     "Sahih Muslim 2589), and scholarly works by author. Sourced knowledge "
     "is a benefit signal that raises trust.",
     "knowledge", [], True),
    ("7a111111-1111-1111-1111-111111111111",
     "What is the difference between daruri, haji, and tahsini?",
     "Juristic thresholds: daruri (necessary), haji (need), tahsini "
     "(embellishment). Sakinah maps violation severity to these thresholds "
     "to set harm weights (3/2/1) in the moderation math.",
     "knowledge", ["al-Ghazali, al-Mustasfa"], False),
]


def insert_moderation(con):
    """Insert moderation cases + audit + appeals + knowledge. Idempotent."""
    have = con.execute("SELECT COUNT(*) AS n FROM moderation_cases").fetchone()["n"]
    if have:
        return False

    for cid, post_id, signals, harm, benefit, net, conf, decision, status, note, created, resolved in CASES:
        con.execute(
            "INSERT INTO moderation_cases (id, post_id, reporter_id, reason, signals, "
            "harm, benefit, net, confidence, decision, status, resolution_note, "
            "created_at, resolved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, post_id, None, "algorithm scan", jdump(signals), harm, benefit, net,
             conf, decision, status, note, ago(hours=created),
             ago(hours=resolved) if resolved is not None else None),
        )

    for i, (case_id, actor, action, detail, hours) in enumerate(AUDIT):
        con.execute(
            "INSERT INTO moderation_audit (id, case_id, actor, action, detail, "
            "created_at) VALUES (?,?,?,?,?,?)",
            ("aud-%d" % (i + 1), case_id, actor, action, detail, ago(hours=hours)),
        )

    for aid, case_id, user_id, text, status, hours in APPEALS:
        con.execute(
            "INSERT INTO appeals (id, case_id, user_id, text, status, decision_note, "
            "decided_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (aid, case_id, user_id, text, status, "", None, ago(hours=hours)),
        )

    for kid, question, answer, category, sources, verified in KNOWLEDGE:
        con.execute(
            "INSERT INTO knowledge_entries (id, question, answer, category, sources, "
            "verified, created_at) VALUES (?,?,?,?,?,?,?)",
            (kid, question, answer, category, jdump(sources), 1 if verified else 0,
             ago(hours=200)),
        )

    con.commit()
    return True
