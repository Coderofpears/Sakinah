// OpenRouter reviewer — server-side only. The browser never sees the key.
// When no key is configured (or every model fails), reviewPost returns a
// degraded verdict and the deterministic scan decides.
const KEY = (Deno.env.get("OPENROUTER_API_KEY") ?? "").trim();
const OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions";

export const MODELS = [
  "nvidia/nemotron-3.5-lightning:free",
  "google/gemma-4-31b-it:free",
  "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
];

const AI_TIMEOUT = 95_000;
export const REVIEW_TIMEOUT = 90_000;
export const POST_REVIEW_TIMEOUT = 20_000;
const MAX_BODY_TOKENS = 3500;
const MAX_ATTEMPT_SECONDS = 45;

export const keyConfigured = () => KEY.length > 0;

type Message = { role: string; content: string };

async function chatOnce(
  model: string,
  messages: Message[],
  maxTokens: number,
  timeoutMs: number,
  reasoning: boolean,
): Promise<string> {
  const body: Record<string, unknown> = {
    model,
    messages,
    max_tokens: maxTokens,
    temperature: 0.2,
  };
  if (reasoning) body.reasoning = { effort: "low" };

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), Math.max(1, timeoutMs));
  try {
    const res = await fetch(OPENROUTER_URL, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${KEY}`,
        "Content-Type": "application/json",
        "HTTP-Referer": "https://sakinah.clankerresearch.org",
        "X-Title": "Sakinah",
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!res.ok) {
      const err: any = new Error(`openrouter ${res.status}`);
      err.status = res.status;
      throw err;
    }
    const data = await res.json();
    const choice = (data.choices ?? [{}])[0];
    const msg = choice.message ?? {};
    let text = msg.content ?? "";
    if (!String(text).trim()) text = msg.reasoning ?? "";
    return String(text);
  } finally {
    clearTimeout(timer);
  }
}

async function chat(
  messages: Message[],
  maxTokens = MAX_BODY_TOKENS,
  timeoutMs = AI_TIMEOUT,
): Promise<{ text: string; model: string }> {
  const deadline = Date.now() + timeoutMs;
  let lastError: unknown = null;
  for (const model of MODELS) {
    for (const reasoning of [true, false]) {
      const remaining = deadline - Date.now();
      if (remaining <= 1000) break;
      try {
        const text = await chatOnce(
          model,
          messages,
          maxTokens,
          Math.min(remaining, MAX_ATTEMPT_SECONDS * 1000),
          reasoning,
        );
        if (text.trim()) return { text, model };
      } catch (err: any) {
        lastError = err;
        if (err?.status === 400 && reasoning) continue;
        break;
      }
    }
  }
  throw lastError ?? new Error("no AI models available");
}

function extractJson(text: string): any | null {
  const start = text.indexOf("{");
  if (start < 0) return null;
  let depth = 0;
  for (let i = start; i < text.length; i++) {
    if (text[i] === "{") depth++;
    else if (text[i] === "}") {
      depth--;
      if (depth === 0) {
        try {
          return JSON.parse(text.slice(start, i + 1));
        } catch {
          return null;
        }
      }
    }
  }
  return null;
}

const REVIEW_SYSTEM =
  "You are the moderation reviewer for Sakinah, a personal-first social " +
  "platform. Its operating principles are calm by design: protect safety, " +
  "privacy, and property; prevent harm over punishing it; gentle correction " +
  "over shaming; every action must be appealable.\n" +
  "Harm detectors: S1 personal attacks, S2 tale-bearing, S3 unverified " +
  "claim spread, S4 private-life exposure, S5 unverifiable authority " +
  "claims, S6 incitement to harm, S7 fraud/scam patterns.\n" +
  "Benefit detectors: B1 sourced knowledge, B2 refined speech, B3 " +
  "educational value, B4 repair/de-escalation.\n" +
  "Scoring: harm H = sum of detector weights x confidence (cap 6). Benefit " +
  "B = sum of benefit values (cap 3). Net N = H - 0.5*B.\n" +
  "Decision ladder: N<1.0 allow; 1.0<=N<2.5 restrict (hidden from " +
  "recommendation feeds, appealable); 2.5<=N<4.0 hold for human review; " +
  "N>=4.0 with a severe harm (S6 or S4) and confidence>=0.8 remove; " +
  "otherwise hold.\n" +
  "Verify-before-acting rule: if confidence is below 0.6, choose hold — " +
  "never auto-act on uncertainty. Authority-claim content (S5) always " +
  "routes to humans (hold).\n" +
  'Reply with STRICT JSON only, no prose: {"decision":"allow|restrict|hold' +
  '|remove","harm":number,"benefit":number,"net":number,"confidence":number,' +
  '"signals":["S1" or other detector ids],"rationale":"one calm sentence"}';

const KNOWLEDGE_SYSTEM =
  "You are Sakinah's knowledge matcher. Given a member's question and a " +
  "list of verified knowledge entries (id, question, answer), choose the " +
  "ONE entry that best and most honestly answers the question. Prefer " +
  "entries whose question and answer genuinely address the topic; do not " +
  "force a match.\n" +
  'Reply with STRICT JSON only: {"match_id":"<entry id or null>",' +
  '"score":number 0..1,"rationale":"one sentence"}';

function verdictFrom(parsed: any) {
  const decision = parsed?.decision;
  if (!["allow", "restrict", "hold", "remove"].includes(decision)) return null;
  let signals = parsed?.signals ?? [];
  if (!Array.isArray(signals)) signals = [];
  signals = signals.filter((s: unknown) =>
    typeof s === "string" && /^[SB]/i.test(s)
  );
  return {
    decision,
    harm: parsed?.harm ?? null,
    benefit: parsed?.benefit ?? null,
    net: parsed?.net ?? null,
    confidence: parsed?.confidence ?? null,
    signals,
    rationale: String(parsed?.rationale ?? "").slice(0, 400),
  };
}

export type Review = {
  decision: string | null;
  harm?: unknown;
  benefit?: unknown;
  net?: unknown;
  confidence?: unknown;
  signals: unknown[];
  rationale: string;
  degraded: boolean;
  models: string[];
};

export async function reviewPost(
  text: string,
  timeoutMs = REVIEW_TIMEOUT,
): Promise<Review> {
  const degraded: Review = {
    decision: null,
    harm: null,
    benefit: null,
    net: null,
    confidence: null,
    signals: [],
    rationale: "",
    degraded: true,
    models: [],
  };
  if (!KEY) return degraded;
  let output: { text: string; model: string };
  try {
    output = await chat([
      { role: "system", content: REVIEW_SYSTEM },
      { role: "user", content: "Review this post:\n\n" + text.slice(0, 4000) },
    ], MAX_BODY_TOKENS, timeoutMs);
  } catch {
    return degraded;
  }
  const parsed = extractJson(output.text);
  const verdict = parsed ? verdictFrom(parsed) : null;
  if (!verdict) {
    return {
      ...degraded,
      rationale: "AI reviewer unclear — deterministic scan applied.",
      models: [output.model],
    };
  }
  return { ...verdict, degraded: false, models: [output.model] };
}

export async function matchKnowledge(
  query: string,
  entries: any[],
  timeoutMs = AI_TIMEOUT,
) {
  if (!KEY || !query || !entries.length) {
    return { match_id: null, rationale: "", degraded: true };
  }
  const listing = entries.slice(0, 12).map((e) =>
    `- id=${String(e?.id ?? "?").slice(0, 40)} | Q: ${
      String(e?.question ?? "").slice(0, 200)
    } | A: ${String(e?.answer ?? "").slice(0, 300)}`
  ).join("\n");
  let output: { text: string; model: string };
  try {
    output = await chat([
      { role: "system", content: KNOWLEDGE_SYSTEM },
      {
        role: "user",
        content: "Question: " + query + "\n\nEntries:\n" + listing,
      },
    ], 2500, timeoutMs);
  } catch {
    return { match_id: null, rationale: "", degraded: true };
  }
  const parsed = extractJson(output.text);
  if (!parsed) return { match_id: null, rationale: "", degraded: true };
  const validIds = new Set(entries.map((e) => String(e?.id)));
  let mid = parsed.match_id;
  if (mid !== null && mid !== undefined) mid = String(mid);
  if (!validIds.has(mid)) mid = null;
  return {
    match_id: mid,
    score: parsed.score ?? null,
    rationale: String(parsed.rationale ?? "").slice(0, 300),
    degraded: false,
  };
}
