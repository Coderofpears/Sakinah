// Deterministic harm/benefit detector, ported 1:1 from the Pi's moderation.py.
// The AI reviewer runs on top of this; removal is only ever auto-applied by
// the severe-harm deterministic path.
import { jdump, newId, nowIso, q, type DB } from "./util.ts";

type Detector = {
  id: string;
  w: number;
  rx: RegExp;
  category: string;
  label: string;
  conf: number;
};

const DETECTORS: Detector[] = [
  {
    id: "S6",
    w: 3,
    rx: /\b(kill (him|her|them)|should (die|be (arrested|hurt))|bomb|self-harm|hurt (himself|herself))\b/i,
    category: "safety",
    label: "Incitement to harm",
    conf: 0.95,
  },
  {
    id: "S4",
    w: 3,
    rx: /\b(\d{1,3}\s+\w+\s+(street|st|avenue|ave|road|rd)|his (house|home) address|live(s)? at|phone[:\s]?\d|wa\.me\/)\b/i,
    category: "privacy",
    label: "Private-life exposure",
    conf: 0.90,
  },
  {
    id: "S1",
    w: 2,
    rx: /\b(even his|his (laziness|greed|stubbornness|smell|hair|clothes|kids|wife)|her (laziness|greed|smell|kids|husband)|everyone knows about|can you believe what|did you hear about)\b/i,
    category: "privacy",
    label: "Personal attacks",
    conf: 0.85,
  },
  {
    id: "S2",
    w: 2,
    rx: /\b(told me about you|they all (say|think)|between us|don't tell (him|her)|he said that about)\b/i,
    category: "privacy",
    label: "Tale-bearing",
    conf: 0.80,
  },
  {
    id: "S5",
    w: 2,
    rx: /\b(allah says you must|it is (haram|halal) to|the ruling is|i declare|fatwa:|god's (punishment|wrath) on)\b/i,
    category: "values",
    label: "Unverifiable authority claim",
    conf: 0.80,
  },
  {
    id: "S7",
    w: 2,
    rx: /\b(send (me|your) (money|crypto)|gift card|crypto (doubling|guaranteed)|urgent (transfer|wire)|bank account of)\b/i,
    category: "money",
    label: "Fraud / scam pattern",
    conf: 0.85,
  },
  {
    id: "S3",
    w: 1,
    rx: /\b(before (it|this) (gets )?deleted|must share|shocking|100% guaranteed|send to \d+|before they remove)\b/i,
    category: "clarity",
    label: "Unverified claim spread",
    conf: 0.70,
  },
];

type Benefit = {
  id: string;
  v: number;
  rx: RegExp;
  category: string;
  label: string;
  conf: number;
};

const BENEFITS: Benefit[] = [
  {
    id: "B1",
    v: 0.8,
    rx: /\b(surah \d|quran \d|hadith|bukhari|muslim \d|abdu\.?|source:|ref\.|tafsir)\b/i,
    category: "values",
    label: "Sourced knowledge",
    conf: 0.80,
  },
  {
    id: "B2",
    v: 0.4,
    rx: /\b(respectfully|to clarify|correct me if|with all due respect|please consider|assume good)\b/i,
    category: "privacy",
    label: "Refined speech",
    conf: 0.50,
  },
  {
    id: "B3",
    v: 0.6,
    rx: /\b(learned today|lesson|study circle|here's what|i asked|explainer|tutorial|how to)\b/i,
    category: "clarity",
    label: "Educational value",
    conf: 0.60,
  },
  {
    id: "B4",
    v: 0.5,
    rx: /\b(sorry|i was wrong|apolog|let's assume good|misunderstanding|make amends)\b/i,
    category: "privacy",
    label: "Repair / de-escalation",
    conf: 0.70,
  },
];

export type Scan = {
  signals: { id: string; w: number; s: number; category: string; label: string }[];
  benefits: { id: string; v: number; s: number; category: string; label: string }[];
  H: number;
  B: number;
  N: number;
  conf: number;
  decision: string;
};

const DECISIONS = ["allow", "restrict", "hold", "remove"] as const;
type Decision = typeof DECISIONS[number];

const STATE: Record<string, [string, string]> = {
  allow: ["active", ""],
  restrict: [
    "restricted",
    "Kept out of recommendation feeds. Still visible to the people who follow it. You can appeal.",
  ],
  hold: [
    "held",
    "Held for review: the detector was not confident enough to act on its own. A person will look at it.",
  ],
  remove: [
    "removed",
    "Removed: the harm signal was severe and repeated. You can appeal — a human decides.",
  ],
};

const SEVERITY: Record<string, number> = {
  allow: 0,
  restrict: 1,
  hold: 2,
  remove: 3,
};

const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;

export function scanPost(text: string): Scan {
  const signals = [];
  for (const d of DETECTORS) {
    if (d.rx.test(text)) {
      signals.push({
        id: d.id,
        w: d.w,
        s: d.conf,
        category: d.category,
        label: d.label,
      });
    }
  }
  const benefits = [];
  for (const b of BENEFITS) {
    if (b.rx.test(text)) {
      benefits.push({
        id: b.id,
        v: b.v,
        s: b.conf,
        category: b.category,
        label: b.label,
      });
    }
  }
  const H = Math.min(6.0, signals.reduce((sum, s) => sum + s.w * s.s, 0));
  const B = Math.min(3.0, benefits.reduce((sum, b) => sum + b.v * b.s, 0));
  const N = round2(H - 0.5 * B);
  const conf = signals.length ? Math.max(...signals.map((s) => s.s)) : 0;
  const hasDaruri = signals.some((s) => s.w >= 3);

  let decision: string;
  if (conf > 0 && conf < 0.6) {
    decision = "hold";
  } else if (signals.some((s) => s.id === "S5")) {
    decision = "hold";
  } else if (N < 1.0) {
    decision = "allow";
  } else if (N < 2.5) {
    decision = "restrict";
  } else if (N < 4.0) {
    decision = "hold";
  } else if (conf >= 0.8 && hasDaruri) {
    decision = "remove";
  } else {
    decision = "hold";
  }

  return {
    signals,
    benefits,
    H: round2(H),
    B: round2(B),
    N,
    conf,
    decision,
  };
}

/** Merge the deterministic scan with the AI verdict; AI "remove" -> "hold". */
export function combine(
  scanDecision: string,
  aiDecision?: string | null,
): string {
  if (scanDecision === "remove") return "remove";
  if (aiDecision === "remove") return "hold";
  if (!aiDecision) return scanDecision;
  if (!DECISIONS.includes(aiDecision as Decision)) return scanDecision;
  return SEVERITY[aiDecision] > SEVERITY[scanDecision]
    ? aiDecision
    : scanDecision;
}

export function stateAndNote(decision: string): [string, string] {
  return STATE[decision] ?? STATE.hold;
}

export async function recordCase(
  db: DB,
  postId: string | null,
  scan: Scan,
  decision: string,
  status: string,
  note: string,
  opts: {
    reporterId?: string | null;
    reason?: string;
    aiSignals?: unknown[];
  } = {},
): Promise<string> {
  const caseId = newId();
  const signals = [...scan.signals];
  const seen = new Set(signals.map((s) => s.id));
  for (const raw of opts.aiSignals ?? []) {
    let sig: any = null;
    let sid = "";
    if (raw && typeof raw === "object") {
      sig = raw;
      sid = String((raw as any).id ?? "");
    } else {
      sid = String(raw);
      const detector = DETECTORS.find((d) => d.id === sid);
      if (detector) {
        sig = {
          id: sid,
          w: detector.w,
          s: detector.conf,
          category: detector.category,
          label: detector.label,
        };
      }
    }
    if (sig && sid && !seen.has(sid)) {
      signals.push(sig);
      seen.add(sid);
    }
  }
  await q(
    db,
    "INSERT INTO moderation_cases (id, post_id, reporter_id, reason, signals, " +
      "harm, benefit, net, confidence, decision, status, resolution_note, " +
      "created_at, resolved_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
    [
      caseId,
      postId,
      opts.reporterId ?? null,
      opts.reason ?? "algorithm scan",
      jdump(signals),
      scan.H,
      scan.B,
      scan.N,
      scan.conf,
      decision,
      status,
      note,
      nowIso(),
      null,
    ],
  );
  return caseId;
}

export async function recordAudit(
  db: DB,
  caseId: string | null,
  actor: string,
  action: string,
  detail: string,
): Promise<void> {
  await q(
    db,
    "INSERT INTO moderation_audit (id, case_id, actor, action, detail, " +
      "created_at) VALUES ($1,$2,$3,$4,$5,$6)",
    [newId(), caseId, actor, action, detail, nowIso()],
  );
}
