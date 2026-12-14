// Shared runtime helpers for the Sakinah API edge function.
//
// The function talks to the project Postgres directly (service credentials
// live only in the function environment). The browser never sees a database
// URL, a service key, or an AI key.
import postgres from "npm:postgres@3.4.5";

export type DB = any;
export type Ctx = { tokenHash: string | null };
export type Pair = [number, Record<string, unknown>];

const DB_URL = (Deno.env.get("SUPABASE_DB_URL") ?? "").trim();
if (!DB_URL) throw new Error("SUPABASE_DB_URL is not configured");

export const sql = postgres(DB_URL, {
  prepare: false,
  max: 4,
  idle_timeout: 20,
  connect_timeout: 15,
});

/** Run one parameterised statement against the pool or a transaction. */
export const q = (db: DB, text: string, params: unknown[] = []) =>
  db.unsafe(text, params);

// ---------------- time and ids ----------------
const pad = (n: number) => String(n).padStart(2, "0");

/** Same wire format as the Pi: 2026-12-13T23:00:00+00:00 */
export function iso(d: Date): string {
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}` +
    `T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}+00:00`;
}

export const nowIso = () => iso(new Date());

export function newId(): string {
  return crypto.randomUUID().replaceAll("-", "");
}

// ---------------- JSON-text columns ----------------
export function jlist(value: unknown): any[] {
  try {
    const out = JSON.parse(String(value ?? "[]"));
    return Array.isArray(out) ? out : [];
  } catch {
    return [];
  }
}

export function jdump(value: unknown): string {
  return JSON.stringify(value);
}

export function safeInt(value: unknown, fallback = 0): number {
  if (value === null || value === undefined || value === "") return fallback;
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

/** Python's positive modulo (JS % keeps the sign of the dividend). */
export function mod(n: number, m: number): number {
  return ((n % m) + m) % m;
}

// ---------------- crypto ----------------
const enc = new TextEncoder();

export function bytesToHex(bytes: Uint8Array): string {
  let out = "";
  for (const b of bytes) out += b.toString(16).padStart(2, "0");
  return out;
}

export function hexToBytes(hex: string): Uint8Array {
  if (hex.length % 2 !== 0) throw new Error("odd hex length");
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) {
    const byte = Number.parseInt(hex.slice(i * 2, i * 2 + 2), 16);
    if (!Number.isFinite(byte)) throw new Error("bad hex");
    out[i] = byte;
  }
  return out;
}

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", enc.encode(text));
  return bytesToHex(new Uint8Array(digest));
}

const ITERATIONS = 240_000;
const SESSION_DAYS = 30;

async function derive(
  password: string,
  salt: Uint8Array,
  iterations: number,
): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(password) as any,
    "PBKDF2",
    false,
    ["deriveBits"],
  );
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt: salt as any, iterations },
    key,
    256,
  );
  return new Uint8Array(bits);
}

export async function hashPassword(password: string): Promise<string> {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const dk = await derive(password, salt, ITERATIONS);
  return `pbkdf2_sha256$${ITERATIONS}$${bytesToHex(salt)}$${bytesToHex(dk)}`;
}

function timingSafeEqualHex(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

/** Constant-time check of a password against a stored pbkdf2_sha256 hash. */
export async function verifyPassword(
  password: string,
  stored: unknown,
): Promise<boolean> {
  try {
    const parts = String(stored ?? "").split("$");
    if (parts.length !== 4 || parts[0] !== "pbkdf2_sha256") return false;
    const iterations = Number(parts[1]);
    if (!Number.isFinite(iterations) || iterations < 1) return false;
    const salt = hexToBytes(parts[2]);
    const expected = parts[3].toLowerCase();
    const actual = bytesToHex(await derive(password, salt, iterations));
    return timingSafeEqualHex(actual, expected);
  } catch {
    return false;
  }
}

let dummyHashPromise: Promise<string> | null = null;

/** A real password hash used to equalise login timing for unknown emails. */
export function dummyHash(): Promise<string> {
  return (dummyHashPromise ??= hashPassword("sakinah-timing-equalizer"));
}

export function b64url(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

/** Create a session and return the plaintext token (only the hash is stored). */
export async function newToken(db: DB, userId: string): Promise<string> {
  const token = b64url(crypto.getRandomValues(new Uint8Array(32)));
  const now = new Date();
  const expires = new Date(now.getTime() + SESSION_DAYS * 86_400_000);
  await q(
    db,
    "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) " +
      "VALUES ($1,$2,$3,$4)",
    [await sha256Hex(token), userId, iso(now), iso(expires)],
  );
  return token;
}

export async function userForToken(
  db: DB,
  token: string,
): Promise<{ userId: string; role: string } | null> {
  if (!token) return null;
  const rows = await q(
    db,
    "SELECT s.user_id, s.expires_at, p.role FROM sessions s " +
      "JOIN profiles p ON p.id = s.user_id WHERE s.token_hash = $1",
    [await sha256Hex(token)],
  );
  if (!rows.length) return null;
  const expires = Date.parse(rows[0].expires_at);
  if (!Number.isFinite(expires) || expires < Date.now()) return null;
  return { userId: rows[0].user_id, role: rows[0].role };
}

export async function revokeToken(db: DB, token: string): Promise<void> {
  if (!token) return;
  await q(db, "DELETE FROM sessions WHERE token_hash = $1", [
    await sha256Hex(token),
  ]);
}

// ---------------- rate limits (best effort, per warm instance) ----------------
type Window = { start: number; count: number };
const hits = new Map<string, Window>();

export function rateOk(bucket: string, ip: string, limit: number): boolean {
  const now = Date.now();
  const key = `${bucket}|${ip}`;
  const cur = hits.get(key);
  if (!cur || now - cur.start > 60_000) {
    hits.set(key, { start: now, count: 1 });
    if (hits.size > 20_000) {
      for (const [k, v] of hits) {
        if (now - v.start > 60_000) hits.delete(k);
      }
    }
    return true;
  }
  if (cur.count >= limit) return false;
  cur.count += 1;
  return true;
}

// ---------------- HTTP helpers ----------------
export function json(
  status: number,
  body: unknown,
  extra: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json",
      "cache-control": "no-store",
      ...extra,
    },
  });
}

/** Parse a JSON object body; null means "bad request body". */
export async function readJson(
  req: Request,
): Promise<Record<string, unknown> | null> {
  try {
    const declared = Number(req.headers.get("content-length") ?? "0");
    if (declared > 65_536) return null;
    const text = await req.text();
    if (!text.trim() || text.length > 65_536) return null;
    const parsed = JSON.parse(text);
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {};
    }
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

export function bearer(req: Request): string {
  const header = req.headers.get("authorization") ?? "";
  return header.toLowerCase().startsWith("bearer ")
    ? header.slice(7).trim()
    : "";
}

export function apiKey(req: Request): string {
  return (
    (req.headers.get("x-api-key") ?? "").trim() ||
    bearer(req)
  );
}

export function clientIp(req: Request): string {
  const direct = (req.headers.get("cf-connecting-ip") ?? "").trim();
  if (direct) return direct;
  const nf = (req.headers.get("x-nf-client-connection-ip") ?? "").trim();
  if (nf) return nf;
  const forwarded = (req.headers.get("x-forwarded-for") ?? "")
    .split(",")[0]
    .trim();
  return forwarded || "unknown";
}

export const EMAIL_RE = /^\S+@\S+\.\S+$/;
