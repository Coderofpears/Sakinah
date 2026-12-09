# Sakinah — Algorithm Draft (v2): Islamic Principles as Mathematics

> **Status:** Implemented server-side on the Raspberry Pi in `moderation.py`,
> `ai.py`, and `api.py` (stdlib Python + SQLite WAL) over fictional demo data.
> A free OpenRouter model acts as an advisory decider; deterministic detectors
> always run first and can only be escalated, never overridden downward. Not
> religious authority. Foundations and sources: `ISLAMIC_FOUNDATIONS.md`.
> System design: `MODERATION_SYSTEM.md`.

---

## Part A — The harm–benefit model (moderation math)

### A1. Signals

For a post *p*, a detector set produces signal strengths `s_i ∈ [0, 1]`
(1 = certain, 0 = absent). Draft v1 detectors are keyword/heuristic based;
the fine-tuned SmolLM2-135M (see `training/`) is designed to replace them with
`{category, confidence, reasoning}` outputs later.

| # | Signal `s_i` | Detector (draft v1) | Principle |
|---|--------------|---------------------|-----------|
| S1 | Backbiting / personal attack | patterns targeting a person's defects ("even his…", "did you hear about…", name + insult lexicon) | Ghībah (49:12, Muslim 2589) |
| S2 | Tale-carrying / inciting between parties | "X told me about you", "they all think…", group-vs-group agitation | Namīmeh |
| S3 | Unverified claim spread | factual assertion + no source marker + urgency/virality markers ("must share", "shocking", "before it's deleted") | Tabayyun (49:6), Ṣidq |
| S4 | Private-life exposure / doxxing | addresses, phone numbers, "his house", workplace + person reference | Ẹann/Tajassus, ʿIrd |
| S5 | Ruling presented as fatwa | "Allah says you must…", "it is haram to…", "the ruling is…" issued by a user | ʿIlm etiquette (58:11) |
| S6 | Violence / self-harm incitement | direct harm lexicon | La ḍarar wa la ḍirār |
| S7 | Fraud / scam | money-request + pressure patterns | ʿAdl, Māl |
| B1 | Sourced knowledge | citation markers (Surah/Ayah/hadith collection/book + number), "source:", links to known references | ʿIlm (58:11) |
| B2 | Refined speech | gentle/clarifying markers ("respectfully", "to clarify", "correct me if…"), no insult lexicon | Ḥusn al-qawl |
| B3 | Educational value | question-form learning content, "learned today", teaching intent | Maqāṣid: ʿaql |
| B4 | Community repair | apology, de-escalation, "let's assume good" (ḥusn al-ẓann) | 49:12 remedy |

### A2. Maqāṣid weighting

Each signal maps to objective(s) and a threshold level from the grid in
`ISLAMIC_FOUNDATIONS.md` §3, giving weight `w_i ∈ {1, 2, 3}`:

| Signal | Primary objective | Default `w_i` |
|--------|-------------------|---------------|
| S6 | Nafs | 3 (ḍarūrī) |
| S4 | Nasl/ʿIrd | 3 (ḍarūrī) |
| S1 | Nasl/ʿIrd | 2 (ḥājī) — 3 if sustained campaign |
| S2 | Nasl/ʿIrd + Deen | 2 |
| S5 | Deen | 2 (routed to human review, never auto-issued) |
| S7 | Māl | 2 |
| S3 | ʿAql | 1–2 by virality |
| B1–B4 | ʿAql / Deen | benefit weights `v_j ∈ {0.4 … 0.8}` |

### A3. The formulas

**Harm index** (weighted, capped):

```
H(p) = min(6, Σ_i w_i · s_i)
```

**Benefit index** (additive, capped):

```
B(p) = min(3, Σ_j v_j · t_j)        (t_j = benefit signal presence in [0,1])
```

**Net intervention score** — benefit moderates harm (ihsan tempers ʿadl):

```
N(p) = H(p) − λ · B(p),   λ = 0.5,   N(p) ∈ [−1.5, 6]
```

**Decision rule** (thresholds, with the tabayyun precaution):

```
conf = max detector confidence for the top signal

if conf < 0.6:                  decision = HOLD      (never auto-act on uncertainty)
elif N(p) < 1.0:                decision = ALLOW
elif N(p) < 2.5:                decision = RESTRICT  (out of recommendation feeds; still visible to its audience)
elif N(p) < 4.0:                decision = HOLD      (human queue)
else:                           decision = REMOVE    (only with conf ≥ 0.8 and at least one ḍarūrī-level signal)
```

**Ranking gate:** `removed` posts are never shown to anyone; `restricted`
posts are excluded from For You / Popular / Branch Out / Discover but remain
visible via profile/direct access and to their permitted audience. Public feed,
forum, and API payloads do not expose `moderation_state` or
`moderation_note`; the author sees both only in the creator portal.

### A4. Worked examples (demo data)

| Post | Signals | H | B | N | Decision |
|------|---------|---|---|---|-----------|
| "My neighbor's laziness is legendary…" (S1=0.9, w=2) | 1.8 | 0 | 1.8 | RESTRICT |
| "Scholars confirm: the earliest madrasa curricula…" (B1=0.8, v=0.8) | 0 | 0.8 | −0.4 | ALLOW |
| "Share before deleted! He must be arrested!" (S3=0.7 w=1, S1=0.6 w=2, conf=0.55) | 1.9 | 0 | 1.9 → conf<0.6 → HOLD |
| Fatwa-style ruling claim (S5=0.8 w=2) + gentle tone (B2=0.5 v=0.4) | 1.6 | 0.2 | 1.5 → HOLD (S5 always routes to review) |

## Part B — Feed recommendation math (For You)

Eligibility gates (applied before any ranking):
- **C1** audience includes viewer (`canView`)
- **C2** recommendation permission for out-of-graph content (`canRecommend`)
- **C3** moderation state gate (Part A ranking gate)
- **C4** no viewer preferences are stored yet; the escape hatch is the
  chronological Latest tab

Scoring (additive, then a diversity pass):

| Signal | Weight |
|--------|--------|
| Approved connection | +15 |
| Followed account | +9 |
| Joined community | +8 |
| Community discovery (not joined) | +3 |
| Shared interest | +3.5 each, capped at 3 interests |
| Prior engagement with author | `+min(6, 1.5 × √w)`, `w = likes + 2×comments + bookmarks` |
| Recency | `+14 × exp(−hours / 48)`; extra +2 when ≤ 2 h old |
| Genuine engagement | `+min(18, 3.5·ln(1+likes) + 5·ln(1+comments) + 4·ln(1+bookmarks))` |
| Own post | +4 |
| Member reports | `−min(14, 6·ln(1+reports))` |
| Urgency language | −12 |
| Labelled bot author | −2 (tie-break only; never hidden) |

Ties break by `created_at` then post id. After scoring, a greedy diversity pass
re-ranks the pool and subtracts `7 × (same author in the last 3)` and
`4 × (same community in the last 4)`. This prevents one account or one room
from filling the page without banning it from the feed.

Anti-manipulation: controversy is never a signal; engagement is log-scaled and
capped; urgency vocabulary demotes; reports demote; no signal rewards
time-spent or scroll depth.

## Part C — Feed modes

- **For You** — ranked mix (Part B). Community posts mixed in by design.
- **Following** — chronological; follows + self + joined communities only.
- **Latest** — chronological across eligible posts (escape hatch).
- **Popular** — platform-wide by genuine engagement:
  `5·ln(1+likes) + 7·ln(1+comments) + 4·ln(1+bookmarks)`, recency tiebreak;
  eligibility C1 only; no personalization.
- **Branch Out** — beyond the bubble: public, recommendation-allowed content
  from non-connections/non-follows and unjoined communities; C1+C2+C3; ranked
  by Part B with the same diversity pass and "Why am I seeing this?"
  explanations.

## Part D — Healthy metrics (proposed evaluation)

- % sessions ending with a calm end-of-feed message (success, not failure)
- Self-reported "useful learning / connection" after session
- Recommendation acceptance (saves, follows, show-more) vs hides/reports
- Moderator appeal-grant rate (proxy for false-positive suppression)
- **Tabayyun rate**: share of held-for-review cases resolved with education
  rather than removal (target: > 60%)

Explicitly not metrics: session length, scroll depth, urgency-driven DAU.

## Part E — Simulation disclaimer

All detectors, confidence values, and rankings in this prototype are local
simulations over fictional demo data (rules-based draft v1; fine-tuned model
planned via `training/`). They do not represent real AI analysis, real
personalization, real moderation, or religious authority.
