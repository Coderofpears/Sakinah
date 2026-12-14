// Sakinah API on Supabase Edge Functions.
//
// Routes (same paths the Pi used):
//   GET  /ai/status          POST /ai/decide       POST /ai/knowledge
//   POST /api/login          POST /api/signup      POST /api/logout
//   POST /api/ingest/items   GET  /api/ingest/health
//   POST /api/mod/<action>
//   POST /api/<action>
//
// The function reaches Postgres through the project pooler; the service
// credential and the OpenRouter key never leave the server environment.
import {
  apiKey,
  bearer,
  clientIp,
  EMAIL_RE,
  hashPassword,
  json,
  newId,
  newToken,
  nowIso,
  q,
  rateOk,
  readJson,
  revokeToken,
  sha256Hex,
  sql,
  userForToken,
  verifyPassword,
  dummyHash,
} from "./util.ts";
import {
  handle,
  handleMod,
  INGEST_MAX_ITEMS,
  ingestItems,
  MOD_ROLES,
  PUBLIC_ACTIONS,
  touchIngestKey,
  validateIngestKey,
} from "./actions.ts";
import {
  keyConfigured,
  matchKnowledge,
  MODELS,
  reviewPost,
} from "./ai.ts";
import type { Pair } from "./util.ts";

const ALLOWED_ORIGINS = new Set([
  "https://sakinah.clankerresearch.org",
  "https://guileless-sunflower-493305.netlify.app",
  "https://pisakinah.clankerresearch.org",
]);

function cors(req: Request): Record<string, string> {
  const origin = (req.headers.get("origin") ?? "").trim();
  if (!origin) return {};
  const localhost = /^http:\/\/localhost(:\d+)?$/.test(origin);
  if (!ALLOWED_ORIGINS.has(origin) && !localhost) return {};
  return {
    "access-control-allow-origin": origin,
    "vary": "origin",
    "access-control-allow-headers": "authorization, content-type, x-api-key",
    "access-control-allow-methods": "GET, POST, OPTIONS",
  };
}

async function login(req: Request): Promise<Pair> {
  const ip = clientIp(req);
  if (!rateOk("login", ip, 20)) {
    return [429, { error: "too many attempts — please wait" }];
  }
  const body = await readJson(req);
  if (body === null) return [400, { error: "bad request body" }];
  const email = String(body.email ?? "").trim().toLowerCase();
  const password = String(body.password ?? "");
  if (!email || !password) {
    return [400, { error: "email and password required" }];
  }
  const rows = await q(sql, "SELECT * FROM users WHERE email = $1", [email]);
  if (!rows.length) {
    await verifyPassword(password, await dummyHash());
    return [401, { error: "invalid email or password" }];
  }
  if (!(await verifyPassword(password, rows[0].password_hash))) {
    return [401, { error: "invalid email or password" }];
  }
  const token = await newToken(sql, rows[0].id);
  return [200, {
    token,
    user: { id: rows[0].id, email: rows[0].email },
  }];
}

async function signup(req: Request): Promise<Pair> {
  const ip = clientIp(req);
  if (!rateOk("signup", ip, 10)) {
    return [429, { error: "too many signups — please wait" }];
  }
  const body = await readJson(req);
  if (body === null) return [400, { error: "bad request body" }];
  const email = String(body.email ?? "").trim().toLowerCase();
  const password = String(body.password ?? "");
  if (!EMAIL_RE.test(email)) {
    return [400, { error: "enter a valid email address" }];
  }
  if (password.length < 8) {
    return [400, { error: "password must be at least 8 characters" }];
  }
  let username = String(body.username ?? "").trim();
  if (!username) username = email.split("@")[0];
  username = username.replace(/[^a-zA-Z0-9_]/g, "").slice(0, 24) || "member";
  const displayName = String(body.display_name ?? "").trim().slice(0, 60) ||
    username;
  let avatar = String(body.avatar_color ?? "");
  if (!/^#[0-9a-fA-F]{6}$/.test(avatar)) avatar = "#14532d";
  let interests: string[] = Array.isArray(body.interests)
    ? body.interests.map((x: unknown) => String(x).trim().slice(0, 30))
      .filter(Boolean).slice(0, 12)
    : [];

  const emailTaken = await q(sql, "SELECT 1 FROM users WHERE email = $1", [
    email,
  ]);
  if (emailTaken.length) {
    return [409, { error: "that email already has an account" }];
  }
  let usernameTaken = await q(
    sql,
    "SELECT 1 FROM profiles WHERE username = $1",
    [username],
  );
  if (usernameTaken.length) {
    const base = username;
    let n = 1;
    while (usernameTaken.length) {
      username = (base.slice(0, 20) + String(n)).slice(0, 24);
      n += 1;
      usernameTaken = await q(
        sql,
        "SELECT 1 FROM profiles WHERE username = $1",
        [username],
      );
    }
  }

  const uid = newId();
  const passwordHash = await hashPassword(password);
  let token = "";
  try {
    await sql.begin(async (tx: any) => {
      await q(
        tx,
        "INSERT INTO users (id, email, password_hash, created_at) " +
          "VALUES ($1,$2,$3,$4)",
        [uid, email, passwordHash, nowIso()],
      );
      await q(
        tx,
        "INSERT INTO profiles (id, username, display_name, bio, " +
          "interests, avatar_color, role, created_at) " +
          "VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
        [
          uid,
          username,
          displayName,
          String(body.bio ?? "").slice(0, 280),
          JSON.stringify(interests),
          avatar,
          "member",
          nowIso(),
        ],
      );
      token = await newToken(tx, uid);
    });
  } catch (e) {
    console.error("signup failed:", e);
    return [400, {
      error: "could not create the account — try a different email or username",
    }];
  }
  return [200, { token, user: { id: uid, email } }];
}

Deno.serve(async (req: Request) => {
  const url = new URL(req.url);
  let path = url.pathname;
  for (const prefix of ["/functions/v1/sakinah-api", "/sakinah-api"]) {
    if (path === prefix) {
      path = "/";
      break;
    }
    if (path.startsWith(prefix + "/")) {
      path = path.slice(prefix.length);
      break;
    }
  }

  const reply = (pair: Pair) => json(pair[0], pair[1], cors(req));

  try {
    if (req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors(req) });
    }

    if (req.method === "GET" || req.method === "HEAD") {
      if (path === "/ai/status") {
        return reply([200, {
          ok: true,
          service: "sakinah-ai",
          key_configured: keyConfigured(),
          models: MODELS,
          decider_model: MODELS[0],
          provider: "openrouter",
        }]);
      }
      if (path.startsWith("/ai/")) return reply([404, { error: "not found" }]);
      if (path === "/api/ingest/health") {
        return reply([200, {
          ok: true,
          service: "sakinah-ingest",
          endpoint: "POST /api/ingest/items",
          auth: "Authorization: Bearer <ingest-key> or X-API-Key",
          max_items_per_request: INGEST_MAX_ITEMS,
        }]);
      }
      if (path === "/api/v1" || path.startsWith("/api/v1/")) {
        return reply([404, { error: "not found" }]);
      }
      if (path.startsWith("/api/")) return reply([405, { error: "use POST" }]);
      if (path === "/" || path === "") {
        return reply([200, {
          ok: true,
          service: "sakinah-api",
          runtime: "supabase",
          version: "v1",
        }]);
      }
      return reply([404, { error: "not found" }]);
    }

    if (req.method !== "POST") {
      return reply([405, { error: "method not allowed" }]);
    }

    // ---- AI endpoints ----
    if (path === "/ai/decide" || path === "/ai/knowledge") {
      const token = bearer(req);
      const session = token ? await userForToken(sql, token) : null;
      if (!session) return reply([401, { error: "valid session required" }]);
      if (!rateOk("ai", clientIp(req), 40)) {
        return reply([429, {
          error: "rate limit exceeded — please slow down",
        }]);
      }
      const body = await readJson(req);
      if (body === null) return reply([400, { error: "bad request body" }]);

      if (path === "/ai/decide") {
        const text = String(body.text ?? "").slice(0, 4000).trim();
        if (!text) return reply([400, { error: "text required" }]);
        if (!keyConfigured()) {
          return reply([503, {
            error: "AI service not configured (missing OpenRouter key)",
          }]);
        }
        const review = await reviewPost(text, 90_000);
        if (review.decision) {
          return reply([200, {
            decision: review.decision,
            harm: review.harm ?? null,
            benefit: review.benefit ?? null,
            net: review.net ?? null,
            confidence: review.confidence ?? null,
            signals: review.signals ?? [],
            rationale: review.rationale ?? "",
            degraded: false,
          }]);
        }
        return reply([200, {
          decision: "hold",
          harm: null,
          benefit: null,
          net: null,
          confidence: null,
          signals: [],
          rationale:
            "AI reviewer unavailable or unclear — content held for human review.",
          degraded: true,
        }]);
      }

      const query = String(body.query ?? "").slice(0, 500).trim();
      const entries = body.entries;
      if (!query || !Array.isArray(entries) || !entries.length) {
        return reply([400, { error: "query and entries required" }]);
      }
      if (!keyConfigured()) {
        return reply([503, {
          error: "AI service not configured (missing OpenRouter key)",
        }]);
      }
      return reply([200, await matchKnowledge(query, entries)]);
    }

    // ---- auth ----
    if (path === "/api/login") return reply(await login(req));
    if (path === "/api/signup") return reply(await signup(req));
    if (path === "/api/logout") {
      const token = bearer(req);
      if (token) await revokeToken(sql, token);
      return reply([200, { ok: true }]);
    }

    // ---- ingest ----
    if (path === "/api/ingest/items") {
      if (!rateOk("ingest", clientIp(req), 60)) {
        return reply([429, {
          error: "rate limit exceeded — please slow down",
        }]);
      }
      const body = await readJson(req);
      if (body === null) return reply([400, { error: "invalid JSON" }]);
      const key = await validateIngestKey(sql, apiKey(req));
      if (!key) {
        return reply([401, { error: "invalid or inactive ingest key" }]);
      }
      const result = await ingestItems(sql, body, key);
      await touchIngestKey(sql, key.id);
      return reply(result);
    }

    // ---- moderator actions ----
    if (path.startsWith("/api/mod/")) {
      const action = path.slice("/api/mod/".length);
      if (!action || !rateOk("api", clientIp(req), 120)) {
        return reply([429, {
          error: "rate limit exceeded — please slow down",
        }]);
      }
      const token = bearer(req);
      const session = token ? await userForToken(sql, token) : null;
      if (!session) return reply([401, { error: "auth required" }]);
      if (!MOD_ROLES.includes(session.role)) {
        return reply([403, { error: "moderator role required" }]);
      }
      const body = await readJson(req);
      if (body === null) return reply([400, { error: "invalid JSON" }]);
      const display = await q(
        sql,
        "SELECT display_name FROM profiles WHERE id = $1",
        [session.userId],
      );
      return reply(await handleMod(
        action,
        body,
        session.userId,
        session.role,
        display.length ? display[0].display_name : "mod",
        sql,
      ));
    }

    // ---- app actions ----
    if (path.startsWith("/api/")) {
      const action = path.slice("/api/".length);
      if (!action || !rateOk("api", clientIp(req), 120)) {
        return reply([429, {
          error: "rate limit exceeded — please slow down",
        }]);
      }
      if (action === "apirequest" && !rateOk("apirequest", clientIp(req), 6)) {
        return reply([429, { error: "too many requests — please wait" }]);
      }
      const body = await readJson(req);
      if (body === null) return reply([400, { error: "invalid JSON" }]);
      const token = bearer(req);
      const tokenHash = token ? await sha256Hex(token) : null;
      const session = token ? await userForToken(sql, token) : null;
      if (!session && !PUBLIC_ACTIONS.has(action)) {
        return reply([401, { error: "auth required" }]);
      }
      return reply(await handle(
        action,
        body,
        session ? session.userId : null,
        sql,
        { tokenHash },
      ));
    }

    return reply([404, { error: "not found" }]);
  } catch (e) {
    console.error("request failed:", e);
    return json(500, { error: "server error" }, cors(req));
  }
});
