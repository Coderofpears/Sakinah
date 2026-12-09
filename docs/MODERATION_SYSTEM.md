# Sakinah — Moderation System Draft (v1)

> **Status:** Implemented in `moderation.py` and `api.py` on the Raspberry Pi
> over fictional demo data. The AI decider is a free OpenRouter model; every
> verdict is advisory and fails safe to `hold`. Design follows
> `ISLAMIC_FOUNDATIONS.md` and the math in `ALGORITHM.md` Part A.
> Not religious authority; real rulings belong to qualified scholars.

---

## 1. Design philosophy: prevention over punishment

The prophetic framing of moderation in Sakinah is **tazkirah** (reminder),
not **takfir** (excommunication). The system's default posture is *allow*
(wasaṭiyyah — the moderate stance). Intervention happens only on evidence,
is proportionate, transparent, appealable, and aims at repair — including
repair *of the poster*, not just removal of the post.

## 2. Action ladder (proportionate to `N(p)`)

| Level | Name | Trigger (ALGORITHM.md A3) | Effect | Tone |
|-------|------|---------------------------|--------|------|
| L0 | Allow | N < 1.0 | Normal distribution | — |
| L1 | Restrict | 1.0 ≤ N < 2.5 | Out of recommendation feeds (For You/Popular/Branch Out/Discover); still visible to its audience and via profile | Gentle: poster sees a private note explaining why |
| L2 | Hold | 2.5 ≤ N < 4.0, or any detector confidence < 0.6, or any fatwa-style claim (S5) | Queued for human (simulated) moderator review; distribution paused meanwhile | Review, never auto-punish |
| L3 | Remove | N ≥ 4.0 AND confidence ≥ 0.8 AND ≥1 ḍarūrī-level signal | Hidden from everyone except the author (who sees the case + appeal path); author notified | Last resort; always appealable |

**Tabayyun rule:** low-confidence detections never auto-act. Uncertainty is
routed to the human queue — applying Qur'an 49:6 to the algorithm itself.

**Fatwa rule (S5):** content presenting itself as a religious ruling is never
auto-removed for "being wrong" (the system cannot judge rulings); it is held,
labeled, and routed to review, and the poster is shown an education note
pointing to qualified scholars.

### 2.1 Where moderation metadata appears

- **Public surfaces** (feed, forum, thread, community lists, `/api/v1`): no
  `moderation_state` and no `moderation_note` fields at all. A restricted post
  simply does not appear in recommendation surfaces.
- **Creator portal (`/api/myposts`, author only)**: the author sees the state,
  the note, and the appeal action for their own posts.
- **Moderation queue (staff only)**: moderators see the case, signals, and
  notes needed to review or decide an appeal.
- Notes are never rendered in public HTML or sent to other members, including
  through comments, profiles, or API responses.

## 3. Case lifecycle

```
flagged (algorithm) → queued → review (simulated moderator)
   ├─ uphold        → L1/L2/L3 action applied + poster notified + appeal offered
   ├─ educate       → reminder note sent, content kept, case closed (counts toward "tabayyun rate")
   └─ dismiss       → false positive; detector feedback recorded (show-less style signal)
poster appeal → appeal queue → upheld (action reversed, apology note) or declined (reason given)
```

Every transition writes an audit-log row (`moderation_audit`). Every
non-dismiss outcome notifies the poster with the specific signals involved
("Why was this action taken?" — same transparency chip as recommendations).

## 4. Roles & separation of duties (simulated)

- **Member** — posts, reports, appeals.
- **Moderator** — reviews queue, decides, educates. Seeded demo account.
- **Admin (simulated)** — sees audit log, appeal decisions, detector feedback.
- The algorithm never holds final authority over a human: L3 removals and
  appeal outcomes are human-decided (simulated here).

## 5. Appeals & repair

- Any L1–L3 action opens a case with a 1-click appeal.
- Appeal-grant rate is tracked as a **false-positive proxy** metric
  (target trend: falling, never zero — zero appeals granted would imply
  rubber-stamping).
- Restorative options on uphold: education note, private dialog prompt with
  the affected party (only if the affected party consents), content edit
  invitation ("edit and the restriction lifts").

## 6. Guardrails (hard limits)

1. Never issues or judges religious rulings; routes S5 to humans.
2. No shadow-bans: every restriction is visible to the affected poster with
   reasons, privately in the creator portal. The public sees no moderation
   label or note.
3. No sensitive-attribute inference (no profiling of practice, ethnicity, gender).
4. Audience consent (C1) always outranks moderation distribution logic.
5. Report floods are rate-limited (anti-manipulation, mirrored from feed rules).
6. Moderator actions are audit-logged and themselves appealable via admin review.

## 7. Metrics (proposed)

- Education-resolved share of held cases (**tabayyun rate**, target > 60%)
- Appeal-grant rate (false-positive proxy)
- Time-in-queue (L2 latency)
- Repeat-offender rate per poster (trend, not punishment target)
- Explicitly not metrics: removal counts as "wins", urgency-driven takedowns

## 8. AI decider integration (OpenRouter, free tier)

The shipped decider is an advisory LLM call, not a trained model. `ai.py`
sends the post text, deterministic signals, and the harm–benefit rubric to
`nvidia/nemotron-3.5-lightning:free`, with `google/gemma-4-31b-it:free` and
`nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` as fallbacks. It returns
structured JSON:

```json
{ "harm": 0.0, "benefit": 0.0, "confidence": 0.0,
  "signals": ["S1"], "rationale": "…" }
```

`combine()` merges the two verdicts: a deterministic `remove` always wins; an
AI-only `remove` is downgraded to `hold`; otherwise the more severe action
wins. If every model fails, times out, or returns unparseable output, the post
is held (tabayyun) and a human decides. There is no training job and no local
model in the live product. The overall AI deadline stays under Cloudflare's
100 s edge timeout so failures return graceful JSON instead of a 524.
