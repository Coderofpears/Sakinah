// The Salah Reminders account: a normal-looking account that publishes one
// reminder near each prayer window of the local day. Ported from the Pi's
// salah.py. Exact prayer times are never stated.
import { iso, nowIso, q, type DB } from "./util.ts";

export const ACCOUNT_ID = "zz-salah-reminders";
export const USERNAME = "salah";
const EMAIL = "salah@sakinah.invalid";
const PASSWORD_HASH = "!service-account-no-login!";
const DISPLAY_NAME = "Salah Reminders";
const AVATAR_COLOR = "#0f766e";
const BIO =
  "Automated reminders for the five daily prayers. Times vary by " +
  "location; your local mosque or prayer app has the exact times.";

const NOTE =
  "Times vary by location. Your local mosque or prayer app has the " +
  "exact times for today.";

/** The Pi runs in US Eastern time; keep the same reminder rhythm. */
const TZ = (Deno.env.get("SAKINAH_TZ") ?? "America/New_York").trim();

type Reminder = {
  key: string;
  name: string;
  window: string;
  hour: number;
  note: string;
};

const REMINDERS: Reminder[] = [
  {
    key: "fajr",
    name: "Fajr",
    window: "Dawn",
    hour: 5,
    note: "Begin the day with intention before the feed begins.",
  },
  {
    key: "dhuhr",
    name: "Dhuhr",
    window: "Midday",
    hour: 12,
    note: "Step away at the middle of the day. The scroll will wait.",
  },
  {
    key: "asr",
    name: "Asr",
    window: "Afternoon",
    hour: 15,
    note: "A pause in the afternoon resets more than it interrupts.",
  },
  {
    key: "maghrib",
    name: "Maghrib",
    window: "Sunset",
    hour: 18,
    note: "Put the phone down for a few minutes when the day closes.",
  },
  {
    key: "isha",
    name: "Isha",
    window: "Night",
    hour: 20,
    note: "End the day gently. Leave the feed unfinished if you need to.",
  },
];

/** The legacy times-free reminder object kept in API payloads. */
export function feedPayload() {
  return {
    title: "Salah reminders",
    note: NOTE,
    prayers: REMINDERS.map((p) => ({
      key: p.key,
      name: p.name,
      window: p.window,
      note: p.note,
    })),
  };
}

const pad = (n: number) => String(n).padStart(2, "0");

type Zoned = { y: number; m: number; d: number; h: number; mi: number; s: number };

function partsInTz(date: Date, tz: string): Zoned {
  const fmt = new Intl.DateTimeFormat("en-CA", {
    timeZone: tz,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
  const parts: Record<string, string> = {};
  for (const p of fmt.formatToParts(date)) {
    if (p.type !== "literal") parts[p.type] = p.value;
  }
  let hour = Number.parseInt(parts.hour, 10);
  if (hour === 24) hour = 0;
  return {
    y: Number.parseInt(parts.year, 10),
    m: Number.parseInt(parts.month, 10),
    d: Number.parseInt(parts.day, 10),
    h: hour,
    mi: Number.parseInt(parts.minute, 10),
    s: Number.parseInt(parts.second, 10),
  };
}

function tzOffsetMs(date: Date, tz: string): number {
  const p = partsInTz(date, tz);
  const asUtc = Date.UTC(p.y, p.m - 1, p.d, p.h, p.mi, p.s);
  return asUtc - Math.floor(date.getTime() / 1000) * 1000;
}

/** The UTC instant at which the wall clock in `tz` reads y-m-d h:00. */
function zonedToUtc(
  y: number,
  m: number,
  d: number,
  h: number,
  tz: string,
): Date {
  const guess = Date.UTC(y, m - 1, d, h, 0, 0);
  const first = tzOffsetMs(new Date(guess), tz);
  let ts = guess - first;
  const second = tzOffsetMs(new Date(ts), tz);
  if (second !== first) ts = guess - second;
  return new Date(ts);
}

async function ensureAccount(db: DB): Promise<void> {
  const exists = await q(db, "SELECT 1 FROM profiles WHERE id = $1", [
    ACCOUNT_ID,
  ]);
  if (exists.length) return;
  const created = nowIso();
  await q(
    db,
    "INSERT INTO users (id, email, password_hash, created_at) " +
      "VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
    [ACCOUNT_ID, EMAIL, PASSWORD_HASH, created],
  );
  await q(
    db,
    "INSERT INTO profiles (id, username, display_name, bio, interests, " +
      "avatar_color, role, is_bot, created_at) " +
      "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT DO NOTHING",
    [
      ACCOUNT_ID,
      USERNAME,
      DISPLAY_NAME,
      BIO,
      '["knowledge", "health"]',
      AVATAR_COLOR,
      "member",
      0,
      created,
    ],
  );
}

/**
 * Publish any reminder due today that is not in the table yet.
 * Deterministic ids (`salah-YYYYMMDD-key`) keep this idempotent.
 */
export async function ensureSalah(db: DB, now = new Date()): Promise<void> {
  await ensureAccount(db);
  const local = partsInTz(now, TZ);
  const day = `${local.y}${pad(local.m)}${pad(local.d)}`;
  const existingRows = await q(
    db,
    "SELECT id FROM posts WHERE id LIKE $1",
    [`salah-${day}-%`],
  );
  const existing = new Set(existingRows.map((r: any) => r.id));
  for (const p of REMINDERS) {
    if (local.h < p.hour) continue;
    const pid = `salah-${day}-${p.key}`;
    if (existing.has(pid)) continue;
    const due = zonedToUtc(local.y, local.m, local.d, p.hour, TZ);
    const text = `${p.name} (${p.window}) reminder: ${p.note}\n\n${NOTE}`;
    await q(
      db,
      "INSERT INTO posts (id, author_id, type, text, audience, custom_to, " +
        "recommend, community_id, moderation_state, moderation_note, " +
        "ai_review, ai_models, ai_rationale, created_at) " +
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14) " +
        "ON CONFLICT DO NOTHING",
      [
        pid,
        ACCOUNT_ID,
        "salah",
        text,
        "public",
        "[]",
        1,
        null,
        "active",
        "",
        "",
        "",
        "",
        iso(due),
      ],
    );
  }
}
