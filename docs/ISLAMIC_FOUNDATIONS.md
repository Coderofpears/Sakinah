# Sakinah — Islamic Foundations for the Algorithm & Moderation System (Research Draft)

> **Status:** Research summary (v1) grounding the mathematical algorithm
> (`ALGORITHM.md`) and the moderation system (`MODERATION_SYSTEM.md`).
> This is a **simulated demo framework** for a prototype. It is not fatwas,
> not religious authority, and not a replacement for qualified scholars.
> Rulings on real-world religious matters belong to qualified people, not software.

---

## 1. Primary sources consulted

| Source | Reference | Relevance |
|--------|-----------|-----------|
| Qur'an 49:12 (Al-Hujurat) | "O you who believed, avoid much [negative] assumption… do not backbite each other…" | Prohibition of **ghībah** (backbiting), **namīmeh** (tale-carrying), **ẓann** (suspicion), **tajassus** (spying) |
| Qur'an 49:6 (Al-Hujurat) | "O you who believed, if there comes to you a disobedient one with information, verify it (tabayyan)…" | **Tabayyun** — verification before sharing; the anti-misinformation verse |
| Sahih Muslim 2589 | "Gheebah is saying about your brother what he would dislike… If it is true, you have committed gheebah; if not, you have made slander (buhtan)." | Gheebah is defined by the *act*, not by the truthfulness of the claim — both true and false backbiting are prohibited |
| Hadith, Ibn Majah et al. | "La ḍarar wa la ḍirār" — "No harm shall be inflicted or reciprocated." | The **no-harm** baseline: a maximal constraint on any content or system action |
| Qur'an 58:11 | "Allah will raise those who have believed among you and those who were given knowledge, by degrees." | Knowledge (**ʿilm**) is to be raised and shared responsibly, with sources |
| Qur'an 16:90 | "Indeed Allah commands justice (ʿadl), excellence (iḥsān)…" | Fairness + excellence as the standard for moderation decisions |
| Qur'an 20:43 / 3:159 | "Speak to me gently" / "…by grace from Allah you were gentle to them" | **Ḥusn al-qawl** (refined/gentle speech) as a positive content signal |
| Maqāṣid al-Sharīʿah (al-Ghazālī, al-Shatibi) | Five objectives: deen (faith), nafs (life), ʿaql (intellect), nasl/ʿird (lineage/honor), māl (wealth) | The **severity grid** used to weight harms |
| Juristic thresholds | ḍarūrī (necessary) > ḥājī (need) > taḥsīnī (embellishment) | Maps violation severity to moderation weight |
| Academic: "Tabayyun in the Digital Age" (JCC), "Preventing AI Deepfake Abuse: An Islamic Ethics Framework" (arXiv 2512.17218), "Algorithmic Accountability through Maqāṣid al-Sharīʿah" | Contemporary applications of tabayyun/maqāṣid to platforms and AI | Confirms the framing: prevention over punishment, dignity protection, verification duty |

## 2. Operational principles (how each maps to code)

| Principle | Arabic | Operational signal in Sakinah |
|-----------|--------|-------------------------------|
| Truthfulness | Ṣidq | Unverified-claim detector; fake-news patterns reduce trust score |
| Verification | Tabayyun (49:6) | Content asserting facts without sources → "verify" flag; viral/urgent forwarding without checking is penalized |
| No backbiting | Gheebah (49:12, Muslim 2589) | Personal-attack patterns targeting identifiable persons → high harm signal (true or false alike) |
| No tale-carrying | Namīmeh | "X said about you…", inciting-between-persons/groups patterns → harm signal |
| No suspicion/spying | Ẹann / Tajassus | Doxxing, surveillance, private-life exposure → severe harm (ʿird objective) |
| No harm | La ḍarar wa la ḍirār | Baseline constraint: any content that incites harm is never recommended; removal is a last resort |
| Refined speech | Ḥusn al-qawl | Gentle, respectful language → benefit signal (raises net score, never alone justifies action) |
| Knowledge with sources | ʿIlm (58:11) | Religious/historical claims with citations → benefit; claims presented as *rulings* (fatwas) → routed to human review, never auto-issued by the system |
| Justice & excellence | ʿAdl / Iḥsān (16:90) | Every restrictive action is transparent, appealable, and proportionate |
| Moderate stance | Wasaṭiyyah | The system defaults to *allow*; intervention requires evidence, not suspicion |

## 3. Maqāṣid severity grid (used by the algorithm)

Each detected violation is mapped to the objective(s) it threatens and to a
threshold level, which sets its weight `w`:

| Objective | Ḍarūrī (w=3) | Ḥājī (w=2) | Taḥsīnī (w=1) |
|-----------|--------------|------------|---------------|
| Deen (faith) | Mockery/derision of faith; inciting apostasy | Misleading religious claims presented as ruling | Unsourced religious trivia |
| Nafs (life) | Incitement to violence/self-harm | Dangerous misinformation (health/safety) | Alarmist framing |
| ʿAql (intellect) | Deceptive manipulation, deepfake-style fabrication | Unverified viral claims spread without tabayyun | Clickbait/urgency language |
| Nasl/ʿIrd (lineage/honor) | Doxxing, sustained gheebah campaign, namīmeh to escalate conflict | One-off personal attack / backbiting | Rash criticism, harsh tone |
| Māl (wealth) | Fraud/scam content | Financial misinformation | Commercial spam |

## 4. Hard limits (non-negotiables baked into the system)

1. **The system never issues religious rulings.** Fatwa-like content is routed to human review and labeled as such.
2. **No auto-removal on low confidence.** Tabayyun applied to the algorithm itself: if detector confidence < 0.6, the content goes to a human queue, never straight to removal.
3. **Prevention over punishment.** First interventions are *tazkirah*-style (gentle reminder, recommendation restriction, education), not bans.
4. **Every action appealable.** Restriction/removal always produces a case, a notification, and an appeal path (ʿadl).
5. **No sensitive-attribute inference.** The algorithm never uses religion-practice estimation, ethnicity, gender, or location from behavior.
6. **Audience consent outranks everything.** Moderation and recommendation logic never override a post's audience setting.

## 5. Disclaimer (shown in-product)

All "Islamic moderation" and "Islamic knowledge" outputs in this prototype are
**simulated** by a rules-based draft algorithm and (later) a small fine-tuned
model (SmolLM2-135M) over fictional demo data. They are educational demos,
not religious authority. Users are always directed to qualified scholars for
real religious guidance.
