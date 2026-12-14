// Every app action, ported 1:1 from the Pi's api.py. Response shapes and
// moderation rules are unchanged; the database is reachable only here.
import { POST_REVIEW_TIMEOUT, reviewPost, type Review } from "./ai.ts";
import {
  canViewShort,
  commentsPayload,
  feedFor,
  fullProfile,
  graphOf,
  likePattern,
  loadPosts,
  miniProfile,
  publicPostsByAuthor,
  pubPost,
  searchPosts,
  shortPub,
  threadSummary,
  visiblePost,
} from "./feed.ts";
import {
  combine,
  recordAudit,
  recordCase,
  scanPost,
  stateAndNote,
} from "./moderation.ts";
import { ensureSalah, feedPayload } from "./salah.ts";
import {
  dummyHash,
  hashPassword,
  jdump,
  jlist,
  mod,
  newId,
  nowIso,
  q,
  safeInt,
  sha256Hex,
  sql,
  verifyPassword,
  type Ctx,
  type DB,
  type Pair,
} from "./util.ts";

export const PUBLIC_ACTIONS = new Set([
  "feed",
  "forum",
  "thread",
  "communities",
  "community",
  "knowledge",
  "events",
  "comments",
  "apirequest",
  "shorts",
  "short-comments",
  "search",
  "person",
]);

export const MOD_ROLES = ["moderator", "admin"];

export const SHORTS_PAGE = 20;
export const SHORTS_MAX_CHARS = 300;
export const SHORTS_MAX_COMMENT = 500;
export const SHORTS_PALETTES = 26;

const ok = (extra: Record<string, unknown> = {}): Pair => [
  200,
  { ok: true, ...extra },
];
const err = (message: string, code = 400): Pair => [code, { error: message }];

const salahReminders = () => feedPayload();

// ---------------- account ----------------
export async function actMe(db: DB, _body: any, userId: string): Promise<Pair> {
  const rows = await q(db, "SELECT * FROM profiles WHERE id = $1", [userId]);
  if (!rows.length) return err("Profile not found", 404);
  const count = await q(
    db,
    "SELECT COUNT(*)::int AS n FROM posts WHERE author_id = $1",
    [userId],
  );
  return [200, { profile: fullProfile(rows[0]), postCount: count[0].n }];
}

async function feedShortItems(
  db: DB,
  userId: string | null,
  passNo: number,
  offset: number,
) {
  let rows: any[];
  try {
    rows = await q(
      db,
      "SELECT s.*, " +
        "  COALESCE(l.n, 0)::int AS like_count, " +
        "  COALESCE(c.n, 0)::int AS comment_count " +
        "FROM shorts s " +
        "LEFT JOIN (SELECT short_id, COUNT(*)::int AS n FROM short_likes " +
        "           GROUP BY short_id) l ON l.short_id = s.id " +
        "LEFT JOIN (SELECT short_id, COUNT(*)::int AS n FROM short_comments " +
        "           WHERE moderation_state = 'active' " +
        "           GROUP BY short_id) c ON c.short_id = s.id " +
        "WHERE s.moderation_state = 'active' AND s.audience = 'public' " +
        "ORDER BY s.created_at DESC, s.id DESC",
    );
  } catch {
    return [];
  }
  if (!rows.length) return [];
  const profiles = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  let viewerLikes = new Set<string>();
  if (userId) {
    viewerLikes = new Set<string>(
      (await q(db, "SELECT short_id FROM short_likes WHERE user_id = $1", [
        userId,
      ])).map((r: any) => r.short_id),
    );
  }
  const start = (passNo * 2 + offset) % rows.length;
  const picked = Array.from(
    { length: Math.min(2, rows.length) },
    (_, i) => rows[(start + i) % rows.length],
  );
  return picked.map((s) => ({
    id: s.id,
    type: "short",
    short: shortPub(s, profiles, viewerLikes),
  }));
}

export async function actFeed(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const mode = String(body.mode ?? "foryou");
  await ensureSalah(db);
  const allPosts = await feedFor(db, mode, userId);
  const offset = Math.max(0, safeInt(body.offset || 0));
  const limit = Math.min(30, Math.max(1, safeInt(body.limit || 8, 8)));
  const page = allPosts.slice(offset, offset + limit);
  const posts: any[] = [...page];
  if (posts.length) {
    const shorts = await feedShortItems(
      db,
      userId,
      Math.max(0, safeInt(body.pass || 0)),
      offset,
    );
    const at = Math.min(2, posts.length);
    shorts.forEach((item, i) => posts.splice(at + i, 0, item));
  }
  return [200, {
    posts,
    total: allPosts.length,
    offset,
    next_offset: offset + page.length,
    has_more: offset + page.length < allPosts.length,
    salah: salahReminders(),
  }];
}

function dumpVerdict(review: Review): string {
  return JSON.stringify({
    decision: review.decision ?? null,
    harm: review.harm ?? null,
    benefit: review.benefit ?? null,
    net: review.net ?? null,
    confidence: review.confidence ?? null,
    signals: review.signals ?? [],
    rationale: review.rationale ?? "",
    degraded: review.degraded ?? false,
    models: review.models ?? [],
  });
}

export async function actPost(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const text = String(body.text ?? "").trim();
  if (!text) return err("empty post");
  if (text.length > 4000) return err("post too long (max 4000 characters)");

  let audience = String(body.audience ?? "");
  if (!["public", "connections", "custom", "onlyme"].includes(audience)) {
    const row = await q(
      db,
      "SELECT default_audience FROM profiles WHERE id = $1",
      [userId],
    );
    audience = "public";
    if (
      row.length &&
      ["public", "connections", "onlyme"].includes(row[0].default_audience)
    ) {
      audience = row[0].default_audience;
    }
  }
  const communityId = body.community_id || null;
  if (communityId) {
    const found = await q(db, "SELECT 1 FROM communities WHERE id = $1", [
      communityId,
    ]);
    if (!found.length) return err("community not found", 404);
  }
  const recommend = body.recommend !== false;

  const scan = scanPost(text);
  const review = await reviewPost(text, POST_REVIEW_TIMEOUT);
  const decision = combine(scan.decision, review.decision);
  const [state, note] = stateAndNote(decision);

  const postId = newId();
  await sql.begin(async (tx: DB) => {
    await q(
      tx,
      "INSERT INTO posts (id, author_id, type, text, audience, custom_to, " +
        "recommend, community_id, moderation_state, moderation_note, ai_review, " +
        "ai_models, ai_rationale, created_at) " +
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
      [
        postId,
        userId,
        body.type || "post",
        text,
        audience,
        "[]",
        recommend ? 1 : 0,
        communityId,
        state,
        note,
        dumpVerdict(review),
        (review.models ?? []).join(","),
        review.rationale ?? "",
        nowIso(),
      ],
    );
    if (decision !== "allow") {
      const caseId = await recordCase(
        tx,
        postId,
        scan,
        decision,
        decision === "hold" ? "queued" : "upheld",
        note,
        { aiSignals: review.signals ?? [] },
      );
      const detail = scan.signals.length
        ? scan.signals.map((s) => `${s.label}(${s.w})`).join(", ")
        : "none";
      await recordAudit(
        tx,
        caseId,
        "algorithm",
        "scan_" + decision,
        review.decision ? `${detail} | ai:${review.decision}` : detail,
      );
    }
  });

  const row = (await q(db, "SELECT * FROM posts WHERE id = $1", [postId]))[0];
  const author = await q(
    db,
    "SELECT username FROM profiles WHERE id = $1",
    [userId],
  );
  return [200, {
    post: { ...row, author: author.length ? author[0].username : null },
    decision,
    signals: scan.signals.map((s) => s.label),
    note,
  }];
}

export async function actLike(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const postId = body.post_id;
  if (!(await visiblePost(db, postId, userId))) {
    return err("post not found", 404);
  }
  const existing = await q(
    db,
    "SELECT 1 FROM likes WHERE post_id = $1 AND user_id = $2",
    [postId, userId],
  );
  let liked: boolean;
  if (existing.length) {
    await q(db, "DELETE FROM likes WHERE post_id = $1 AND user_id = $2", [
      postId,
      userId,
    ]);
    liked = false;
  } else {
    await q(
      db,
      "INSERT INTO likes (post_id, user_id, created_at) VALUES ($1,$2,$3)",
      [postId, userId, nowIso()],
    );
    liked = true;
  }
  return ok({ liked });
}

export async function actComment(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const postId = body.post_id;
  const text = String(body.text ?? "").trim();
  if (!postId || !text) return err("post_id and text required");
  if (text.length > 1000) {
    return err("comment too long (max 1000 characters)");
  }
  if (!(await visiblePost(db, postId, userId))) {
    return err("post not found", 404);
  }
  await q(
    db,
    "INSERT INTO comments (id, post_id, author_id, text, parent_id, " +
      "created_at) VALUES ($1,$2,$3,$4,$5,$6)",
    [newId(), postId, userId, text, null, nowIso()],
  );
  return ok();
}

export async function actBookmark(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const postId = body.post_id;
  if (!(await visiblePost(db, postId, userId))) {
    return err("post not found", 404);
  }
  const existing = await q(
    db,
    "SELECT 1 FROM bookmarks WHERE post_id = $1 AND user_id = $2",
    [postId, userId],
  );
  let bookmarked: boolean;
  if (existing.length) {
    await q(db, "DELETE FROM bookmarks WHERE post_id = $1 AND user_id = $2", [
      postId,
      userId,
    ]);
    bookmarked = false;
  } else {
    await q(
      db,
      "INSERT INTO bookmarks (post_id, user_id, created_at) VALUES ($1,$2,$3)",
      [postId, userId, nowIso()],
    );
    bookmarked = true;
  }
  return ok({ bookmarked });
}

export async function actFollow(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const target = body.target;
  if (!target || target === userId) return err("invalid target");
  const existing = await q(
    db,
    "SELECT 1 FROM follows WHERE follower_id = $1 AND followee_id = $2",
    [userId, target],
  );
  let following: boolean;
  if (existing.length) {
    await q(
      db,
      "DELETE FROM follows WHERE follower_id = $1 AND followee_id = $2",
      [userId, target],
    );
    following = false;
  } else {
    await q(
      db,
      "INSERT INTO follows (follower_id, followee_id, created_at) " +
        "VALUES ($1,$2,$3)",
      [userId, target, nowIso()],
    );
    following = true;
  }
  return ok({ following });
}

export async function actCommunities(
  db: DB,
  _body: any,
  userId: string | null,
): Promise<Pair> {
  const cs = await q(db, "SELECT * FROM communities ORDER BY name");
  const ms = await q(db, "SELECT community_id, user_id FROM community_members");
  const ps = await q(
    db,
    "SELECT community_id FROM posts WHERE community_id IS NOT NULL",
  );
  const out = cs.map((c: any) => {
    const members = ms.filter((m: any) => m.community_id === c.id);
    return {
      id: c.id,
      name: c.name,
      icon: c.icon,
      description: c.description,
      visibility: c.visibility,
      members: members.length,
      posts: ps.filter((p: any) => p.community_id === c.id).length,
      is_member: Boolean(userId) &&
        members.some((m: any) => m.user_id === userId),
    };
  });
  return [200, { communities: out }];
}

export async function actJoin(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const cid = body.community_id;
  if (!cid) return err("community_id required");
  const found = await q(db, "SELECT 1 FROM communities WHERE id = $1", [cid]);
  if (!found.length) return err("community not found", 404);
  const existing = await q(
    db,
    "SELECT 1 FROM community_members WHERE community_id = $1 AND user_id = $2",
    [cid, userId],
  );
  let joined: boolean;
  if (existing.length) {
    await q(
      db,
      "DELETE FROM community_members WHERE community_id = $1 AND user_id = $2",
      [cid, userId],
    );
    joined = false;
  } else {
    await q(
      db,
      "INSERT INTO community_members (community_id, user_id, created_at) " +
        "VALUES ($1,$2,$3)",
      [cid, userId, nowIso()],
    );
    joined = true;
  }
  return ok({ joined });
}

export async function actCommunity(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const cid = body.id;
  const rows = await q(db, "SELECT * FROM communities WHERE id = $1", [cid]);
  if (!rows.length) return err("community not found", 404);
  const posts = await feedFor(db, "latest", userId, cid);
  return [200, { community: rows[0], posts }];
}

export async function actKnowledge(
  db: DB,
  body: any,
  _userId: string | null,
): Promise<Pair> {
  const ks = await q(
    db,
    "SELECT * FROM knowledge_entries ORDER BY verified DESC",
  );
  const entries = ks.map((k: any) => ({
    id: k.id,
    question: k.question,
    answer: k.answer,
    category: k.category,
    sources: jlist(k.sources),
    verified: Boolean(k.verified),
    created_at: k.created_at,
  }));
  const raw = body.q;
  if (raw) {
    const query = String(raw).slice(0, 500).toLowerCase();
    const words = query.split(/\s+/).filter((w: string) => w.length > 3);
    let hit: any = null;
    for (const k of ks) {
      const ql = String(k.question).toLowerCase();
      const al = String(k.answer).toLowerCase();
      if (words.some((w: string) => ql.includes(w) || al.includes(w))) {
        hit = entries.find((e: any) => e.id === k.id);
        break;
      }
    }
    return [200, { entries, match: hit ?? null }];
  }
  return [200, { entries }];
}

async function viewerSets(db: DB, viewerId: string | null) {
  if (!viewerId) return { likes: new Set<string>(), bookmarks: new Set<string>() };
  const likes = new Set<string>(
    (await q(db, "SELECT post_id FROM likes WHERE user_id = $1", [viewerId]))
      .map((r: any) => r.post_id),
  );
  const bookmarks = new Set<string>(
    (await q(db, "SELECT post_id FROM bookmarks WHERE user_id = $1", [
      viewerId,
    ])).map((r: any) => r.post_id),
  );
  return { likes, bookmarks };
}

export async function actForum(
  db: DB,
  _body: any,
  userId: string | null,
): Promise<Pair> {
  const { posts, profiles, communities } = await loadPosts(db);
  const g = await graphOf(db, userId);
  const { likes, bookmarks } = await viewerSets(db, userId);
  const threads: any[] = [];
  for (const p of posts) {
    if (!p.community_id || p.moderation_state !== "active") continue;
    const post = { ...p };
    if (!canViewPost(post, userId, g)) continue;
    const pub = pubPost(post, profiles, communities, userId, likes, bookmarks);
    const [title, excerpt] = threadSummary(p.text);
    (pub as any).title = title;
    (pub as any).excerpt = excerpt;
    (pub as any).replies = p.comment_count;
    (pub as any).last_activity = [p.created_at, p.last_comment_at || ""]
      .sort()[1];
    threads.push(pub);
  }
  threads.sort((a, b) => {
    const keys = ["last_activity", "created_at", "id"] as const;
    for (const key of keys) {
      if (a[key] !== b[key]) return a[key] < b[key] ? 1 : -1;
    }
    return 0;
  });
  const top = threads.slice(0, 80);

  const memberRows = await q(
    db,
    "SELECT community_id, COUNT(*)::int AS n FROM community_members " +
      "GROUP BY community_id",
  );
  const members = new Map<string, number>(
    memberRows.map((r: any) => [r.community_id, r.n]),
  );
  const activeThreads = new Map<string, number>();
  for (const t of top) {
    const cid = t.community.id;
    activeThreads.set(cid, (activeThreads.get(cid) ?? 0) + 1);
  }
  const cats = [...communities.values()]
    .sort((a: any, b: any) => a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1)
    .map((c: any) => ({
      id: c.id,
      name: c.name,
      icon: c.icon,
      description: c.description,
      members: members.get(c.id) ?? 0,
      threads: activeThreads.get(c.id) ?? 0,
    }));
  return [200, {
    threads: top,
    communities: cats,
    stats: {
      threads: top.length,
      replies: top.reduce((sum, t) => sum + (t.replies ?? 0), 0),
      communities: cats.filter((c) => c.threads).length,
    },
  }];
}

// Small local wrapper so the forum filter reads the same as the Pi's canView.
function canViewPost(post: any, viewerId: string | null, g: any): boolean {
  if (post.moderation_state === "removed") return false;
  if (post.audience === "public") return true;
  if (!viewerId) return false;
  if (post.audience === "connections") {
    return post.author_id === viewerId || g.conn.has(post.author_id);
  }
  if (post.audience === "custom") {
    return post.author_id === viewerId ||
      jlist(post.custom_to).includes(viewerId);
  }
  return post.author_id === viewerId;
}

export async function actThread(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const postId = body.id;
  const post = await visiblePost(db, postId, userId);
  if (!post) return err("thread not found", 404);
  const { likes, bookmarks } = await viewerSets(db, userId);
  const author = await q(db, "SELECT * FROM profiles WHERE id = $1", [
    post.author_id,
  ]);
  let community: any = null;
  if (post.community_id) {
    const rows = await q(db, "SELECT * FROM communities WHERE id = $1", [
      post.community_id,
    ]);
    community = rows[0] ?? null;
  }
  const counts = {
    like_count: (await q(
      db,
      "SELECT COUNT(*)::int AS n FROM likes WHERE post_id = $1",
      [postId],
    ))[0].n,
    comment_count: (await q(
      db,
      "SELECT COUNT(*)::int AS n FROM comments WHERE post_id = $1",
      [postId],
    ))[0].n,
    bookmark_count: (await q(
      db,
      "SELECT COUNT(*)::int AS n FROM bookmarks WHERE post_id = $1",
      [postId],
    ))[0].n,
  };
  const p = { ...post, ...counts };
  const profiles = new Map<string, any>();
  if (author.length) profiles.set(author[0].id, author[0]);
  const communities = new Map<string, any>();
  if (community) communities.set(community.id, community);
  const payload = pubPost(p, profiles, communities, userId, likes, bookmarks);
  const [title, excerpt] = threadSummary(p.text);
  (payload as any).title = title;
  (payload as any).excerpt = excerpt;
  return [200, {
    post: payload,
    comments: await commentsPayload(db, postId),
  }];
}

export async function actComments(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const postId = body.post_id;
  if (!(await visiblePost(db, postId, userId))) {
    return err("post not found", 404);
  }
  return [200, { comments: await commentsPayload(db, postId) }];
}

export async function actApiRequest(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const email = String(body.email ?? "").trim().toLowerCase();
  if (email.length > 254 || !/^\S+@\S+\.\S+$/.test(email)) {
    return err("enter a valid email address");
  }
  const useCase = String(body.use_case ?? "").trim().slice(0, 600);
  const existing = await q(
    db,
    "SELECT 1 FROM api_requests WHERE email = $1 AND status = 'new' LIMIT 1",
    [email],
  );
  if (existing.length) return ok({ already: true });
  const rid = newId();
  await q(
    db,
    "INSERT INTO api_requests (id, email, use_case, plan, user_id, status, " +
      "created_at) VALUES ($1,$2,$3,$4,$5,$6,$7)",
    [rid, email, useCase, "free", userId, "new", nowIso()],
  );
  return ok({ request_id: rid });
}

export async function actReport(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const postId = body.post_id;
  if (!(await visiblePost(db, postId, userId))) {
    return err("post not found", 404);
  }
  const existing = await q(
    db,
    "SELECT 1 FROM moderation_cases WHERE post_id = $1 AND reporter_id = $2 " +
      "AND status IN ('queued', 'appealed')",
    [postId, userId],
  );
  if (existing.length) return ok({ already_reported: true });
  const scan = scanPost(String(body.text ?? ""));
  const reason = String(body.reason ?? "").slice(0, 160);
  await sql.begin(async (tx: DB) => {
    const caseId = await recordCase(tx, postId, scan, "hold", "queued", "", {
      reporterId: userId,
      reason,
    });
    const detail = scan.signals.length
      ? scan.signals.map((s) => `${s.label}(${s.w})`).join(", ")
      : "none";
    await recordAudit(tx, caseId, "member", "report_filed", detail);
  });
  return ok();
}

export async function actProfileUpdate(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const fields = new Map<string, unknown>();
  if (
    typeof body.display_name === "string" && body.display_name.trim()
  ) {
    fields.set("display_name", body.display_name.trim().slice(0, 60));
  }
  if (typeof body.bio === "string") {
    fields.set("bio", body.bio.slice(0, 280));
  }
  if (Array.isArray(body.interests)) {
    const interests = body.interests
      .filter((x: unknown) => String(x).trim())
      .map((x: unknown) => String(x).trim().toLowerCase().slice(0, 30))
      .slice(0, 12);
    fields.set("interests", JSON.stringify(interests));
  }
  if (
    typeof body.avatar_color === "string" &&
    /^#[0-9a-fA-F]{6}$/.test(body.avatar_color)
  ) {
    fields.set("avatar_color", body.avatar_color);
  }
  if (["male", "female"].includes(String(body.sex))) {
    fields.set("sex", String(body.sex));
  }
  if (body.age !== undefined && body.age !== null) {
    const age = Number(body.age);
    if (!Number.isFinite(age) || age < 18 || age > 100) {
      return err("age must be between 18 and 100");
    }
    fields.set("age", Math.trunc(age));
  }
  if (typeof body.mixed_ok === "boolean") {
    fields.set("mixed_ok", body.mixed_ok);
  }
  if (
    ["public", "connections", "onlyme"].includes(String(body.default_audience))
  ) {
    fields.set("default_audience", body.default_audience);
  }
  if (!fields.size) return err("nothing to update");

  const names = [...fields.keys()];
  const params: unknown[] = [...fields.values()];
  params.push(userId);
  const sets = names.map((name, i) => `${name} = $${i + 1}`).join(", ");
  await q(
    db,
    `UPDATE profiles SET ${sets} WHERE id = $${params.length}`,
    params,
  );
  const rows = await q(db, "SELECT * FROM profiles WHERE id = $1", [userId]);
  return ok({ profile: fullProfile(rows[0]) });
}

export async function actChangePassword(
  db: DB,
  body: any,
  userId: string,
  ctx: Ctx,
): Promise<Pair> {
  const rows = await q(
    db,
    "SELECT password_hash FROM users WHERE id = $1",
    [userId],
  );
  if (
    !rows.length ||
    !(await verifyPassword(String(body.current_password ?? ""), rows[0].password_hash))
  ) {
    return err("current password is incorrect");
  }
  const next = String(body.new_password ?? "");
  if (next.length < 8) {
    return err("new password must be at least 8 characters");
  }
  await q(db, "UPDATE users SET password_hash = $1 WHERE id = $2", [
    await hashPassword(next),
    userId,
  ]);
  if (ctx.tokenHash) {
    await q(
      db,
      "DELETE FROM sessions WHERE user_id = $1 AND token_hash != $2",
      [userId, ctx.tokenHash],
    );
  } else {
    await q(db, "DELETE FROM sessions WHERE user_id = $1", [userId]);
  }
  return ok();
}

export async function actSessions(
  db: DB,
  _body: any,
  userId: string,
  ctx: Ctx,
): Promise<Pair> {
  const rows = await q(
    db,
    "SELECT token_hash, created_at, expires_at FROM sessions " +
      "WHERE user_id = $1 ORDER BY created_at DESC LIMIT 50",
    [userId],
  );
  return ok({
    sessions: rows.map((r: any) => ({
      id: r.token_hash,
      created_at: r.created_at,
      expires_at: r.expires_at,
      current: r.token_hash === ctx.tokenHash,
    })),
  });
}

export async function actRevokeSession(
  db: DB,
  body: any,
  userId: string,
  ctx: Ctx,
): Promise<Pair> {
  if (body.all_others) {
    if (ctx.tokenHash) {
      await q(
        db,
        "DELETE FROM sessions WHERE user_id = $1 AND token_hash != $2",
        [userId, ctx.tokenHash],
      );
    } else {
      await q(db, "DELETE FROM sessions WHERE user_id = $1", [userId]);
    }
    return ok();
  }
  const sid = String(body.id ?? "");
  await q(db, "DELETE FROM sessions WHERE user_id = $1 AND token_hash = $2", [
    userId,
    sid,
  ]);
  return ok();
}

export async function actExportData(
  db: DB,
  _body: any,
  userId: string,
): Promise<Pair> {
  const prof = await q(db, "SELECT * FROM profiles WHERE id = $1", [userId]);
  if (!prof.length) return err("Profile not found", 404);
  const user = await q(
    db,
    "SELECT email, created_at FROM users WHERE id = $1",
    [userId],
  );
  const posts = await q(
    db,
    "SELECT id, type, text, audience, community_id, moderation_state, " +
      "moderation_note, created_at FROM posts WHERE author_id = $1 " +
      "ORDER BY created_at DESC",
    [userId],
  );
  const comments = await q(
    db,
    "SELECT id, post_id, text, created_at FROM comments " +
      "WHERE author_id = $1 ORDER BY created_at DESC",
    [userId],
  );
  const shorts = await q(
    db,
    "SELECT id, text, palette, audience, moderation_state, views, " +
      "created_at FROM shorts WHERE author_id = $1 ORDER BY created_at DESC",
    [userId],
  );
  const count = async (text: string, params: unknown[]) =>
    (await q(db, text, params))[0].n;
  return ok({
    exported_at: nowIso(),
    email: user.length ? user[0].email : "",
    account_created_at: user.length ? user[0].created_at : "",
    profile: fullProfile(prof[0]),
    posts,
    comments,
    shorts,
    counts: {
      likes_given: await count(
        "SELECT COUNT(*)::int AS n FROM likes WHERE user_id = $1",
        [userId],
      ),
      bookmarks: await count(
        "SELECT COUNT(*)::int AS n FROM bookmarks WHERE user_id = $1",
        [userId],
      ),
      follows: await count(
        "SELECT COUNT(*)::int AS n FROM follows WHERE follower_id = $1",
        [userId],
      ),
      followers: await count(
        "SELECT COUNT(*)::int AS n FROM follows WHERE followee_id = $1",
        [userId],
      ),
      communities: await count(
        "SELECT COUNT(*)::int AS n FROM community_members WHERE user_id = $1",
        [userId],
      ),
    },
  });
}

export async function actDeleteAccount(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const prof = await q(
    db,
    "SELECT username, role FROM profiles WHERE id = $1",
    [userId],
  );
  const user = await q(
    db,
    "SELECT password_hash FROM users WHERE id = $1",
    [userId],
  );
  if (!prof.length || !user.length) return err("Profile not found", 404);
  if (prof[0].username === "salah") {
    return err("service accounts cannot be deleted here", 403);
  }
  if (prof[0].role === "admin") {
    return err(
      "admin accounts: email legal@clankerresearch.org to close this account",
      403,
    );
  }
  if (!(await verifyPassword(String(body.password ?? ""), user[0].password_hash))) {
    return err("password is incorrect", 401);
  }

  await sql.begin(async (tx: DB) => {
    const U = [userId];
    await q(
      tx,
      "DELETE FROM appeals WHERE case_id IN (SELECT id FROM " +
        "moderation_cases WHERE post_id IN (SELECT id FROM posts " +
        "WHERE author_id = $1))",
      U,
    );
    for (
      const stmt of [
        "DELETE FROM likes WHERE post_id IN " +
        "(SELECT id FROM posts WHERE author_id = $1)",
        "DELETE FROM comments WHERE post_id IN " +
        "(SELECT id FROM posts WHERE author_id = $1)",
        "DELETE FROM bookmarks WHERE post_id IN " +
        "(SELECT id FROM posts WHERE author_id = $1)",
        "DELETE FROM moderation_cases WHERE post_id IN " +
        "(SELECT id FROM posts WHERE author_id = $1)",
        "DELETE FROM short_likes WHERE short_id IN " +
        "(SELECT id FROM shorts WHERE author_id = $1)",
        "DELETE FROM short_comments WHERE short_id IN " +
        "(SELECT id FROM shorts WHERE author_id = $1)",
      ]
    ) {
      await q(tx, stmt, U);
    }
    await q(tx, "DELETE FROM shorts WHERE author_id = $1", U);
    await q(tx, "DELETE FROM posts WHERE author_id = $1", U);
    await q(tx, "DELETE FROM comments WHERE author_id = $1", U);
    await q(tx, "DELETE FROM short_comments WHERE author_id = $1", U);
    await q(tx, "DELETE FROM likes WHERE user_id = $1", U);
    await q(tx, "DELETE FROM short_likes WHERE user_id = $1", U);
    await q(tx, "DELETE FROM bookmarks WHERE user_id = $1", U);
    await q(tx, "DELETE FROM moderation_cases WHERE reporter_id = $1", U);
    await q(tx, "DELETE FROM appeals WHERE user_id = $1", U);
    await q(tx, "DELETE FROM messages WHERE sender_id = $1", U);
    await q(
      tx,
      "DELETE FROM conversations WHERE (a = $1 OR b = $2) AND " +
        "NOT EXISTS (SELECT 1 FROM messages WHERE " +
        "conversation_id = conversations.id)",
      [userId, userId],
    );
    await q(
      tx,
      "DELETE FROM follows WHERE follower_id = $1 OR followee_id = $2",
      [userId, userId],
    );
    await q(tx, "DELETE FROM connections WHERE a = $1 OR b = $2", [
      userId,
      userId,
    ]);
    await q(tx, "DELETE FROM community_members WHERE user_id = $1", U);
    await q(tx, "UPDATE communities SET owner_id = NULL WHERE owner_id = $1", U);
    await q(tx, "UPDATE events SET created_by = NULL WHERE created_by = $1", U);
    await q(tx, "UPDATE api_requests SET user_id = NULL WHERE user_id = $1", U);
    await q(tx, "DELETE FROM sessions WHERE user_id = $1", U);
    await q(tx, "DELETE FROM profiles WHERE id = $1", U);
    await q(tx, "DELETE FROM users WHERE id = $1", U);
  });
  return ok({ deleted: true });
}

export async function actMyPosts(
  db: DB,
  _body: any,
  userId: string,
): Promise<Pair> {
  const posts = await q(
    db,
    "SELECT * FROM posts WHERE author_id = $1 ORDER BY created_at DESC LIMIT 100",
    [userId],
  );
  const out = [];
  for (const p of posts) {
    const likes = (await q(
      db,
      "SELECT COUNT(*)::int AS n FROM likes WHERE post_id = $1",
      [p.id],
    ))[0].n;
    const comments = (await q(
      db,
      "SELECT COUNT(*)::int AS n FROM comments WHERE post_id = $1",
      [p.id],
    ))[0].n;
    let community = null;
    if (p.community_id) {
      const rows = await q(db, "SELECT * FROM communities WHERE id = $1", [
        p.community_id,
      ]);
      if (rows.length) {
        community = {
          id: rows[0].id,
          name: rows[0].name,
          icon: rows[0].icon,
        };
      }
    }
    out.push({
      id: p.id,
      text: p.text,
      audience: p.audience,
      moderation_state: p.moderation_state,
      moderation_note: p.moderation_note,
      created_at: p.created_at,
      likes,
      comments,
      community,
    });
  }
  return [200, { posts: out }];
}

export async function actMyCases(
  db: DB,
  _body: any,
  userId: string,
): Promise<Pair> {
  const ids = (await q(db, "SELECT id FROM posts WHERE author_id = $1", [
    userId,
  ])).map((r: any) => r.id);
  const cases: any[] = [];
  if (ids.length) {
    const placeholders = ids.map((_: string, i: number) => `$${i + 1}`).join(",");
    const rows = await q(
      db,
      `SELECT * FROM moderation_cases WHERE post_id IN (${placeholders}) ` +
        "ORDER BY created_at DESC LIMIT 50",
      ids,
    );
    for (const row of rows) {
      const post = await q(db, "SELECT text FROM posts WHERE id = $1", [
        row.post_id,
      ]);
      cases.push({
        ...row,
        posts: { text: post.length ? post[0].text : "" },
        signals: jlist(row.signals),
      });
    }
  }
  const appeals = await q(
    db,
    "SELECT * FROM appeals WHERE user_id = $1 ORDER BY created_at DESC LIMIT 50",
    [userId],
  );
  return [200, { cases, appeals }];
}

export async function actAppealFile(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const caseId = body.case_id;
  const rows = await q(db, "SELECT * FROM moderation_cases WHERE id = $1", [
    caseId,
  ]);
  if (!rows.length) return err("case not found", 404);
  const c = rows[0];
  const post = await q(db, "SELECT author_id FROM posts WHERE id = $1", [
    c.post_id,
  ]);
  if (!post.length || post[0].author_id !== userId) {
    return err("you can only appeal actions on your own posts", 403);
  }
  const text = String(body.text ?? "").slice(0, 1000);
  const pending = await q(
    db,
    "SELECT 1 FROM appeals WHERE case_id = $1 AND status = 'pending'",
    [caseId],
  );
  if (pending.length) {
    return err("an appeal for this case is already waiting for review", 409);
  }
  await sql.begin(async (tx: DB) => {
    await q(
      tx,
      "INSERT INTO appeals (id, case_id, user_id, text, status, " +
        "decision_note, decided_at, created_at) " +
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
      [newId(), caseId, userId, text, "pending", "", null, nowIso()],
    );
    await q(tx, "UPDATE moderation_cases SET status = 'appealed' WHERE id = $1", [
      caseId,
    ]);
    await recordAudit(tx, caseId, "member", "appeal_filed", text.slice(0, 200));
  });
  return ok();
}

export async function actConversations(
  db: DB,
  _body: any,
  userId: string,
): Promise<Pair> {
  const convs = await q(
    db,
    "SELECT * FROM conversations WHERE a = $1 OR b = $1 " +
      "ORDER BY created_at DESC",
    [userId],
  );
  const out = [];
  for (const c of convs) {
    const partnerId = c.a === userId ? c.b : c.a;
    const partner = await q(db, "SELECT * FROM profiles WHERE id = $1", [
      partnerId,
    ]);
    const messages = await q(
      db,
      "SELECT * FROM messages WHERE conversation_id = $1 " +
        "ORDER BY created_at ASC",
      [c.id],
    );
    const last = messages.length ? messages[messages.length - 1] : null;
    const unread = messages.filter((m: any) =>
      m.sender_id !== userId && !m.read_at
    ).length;
    out.push({
      id: c.id,
      created_at: c.created_at,
      partner: partner.length
        ? miniProfile(partner[0])
        : { id: partnerId },
      last_message: last
        ? {
          text: last.text,
          sender_id: last.sender_id,
          created_at: last.created_at,
        }
        : null,
      unread,
    });
  }
  return [200, { conversations: out }];
}

export async function actMessages(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const cid = body.conversation_id;
  const rows = await q(db, "SELECT * FROM conversations WHERE id = $1", [cid]);
  if (!rows.length) return err("conversation not found", 404);
  const c = rows[0];
  if (c.a !== userId && c.b !== userId) return err("not your conversation", 403);
  const messages = await q(
    db,
    "SELECT * FROM messages WHERE conversation_id = $1 " +
      "ORDER BY created_at ASC LIMIT 200",
    [cid],
  );
  const out = [];
  for (const m of messages) {
    const sender = await q(db, "SELECT * FROM profiles WHERE id = $1", [
      m.sender_id,
    ]);
    out.push({
      ...m,
      profiles: sender.length ? miniProfile(sender[0]) : null,
    });
  }
  return [200, {
    conversation: { id: c.id, a: c.a, b: c.b },
    messages: out,
  }];
}

async function findOrCreateConversation(
  db: DB,
  userId: string,
  target: unknown,
): Promise<{ conversation: any | null; error: Pair | null }> {
  if (!target) return { conversation: null, error: err("target required") };
  if (target === userId) {
    return { conversation: null, error: err("cannot message yourself") };
  }
  const person = await q(db, "SELECT 1 FROM profiles WHERE id = $1", [target]);
  if (!person.length) {
    return { conversation: null, error: err("member not found", 404) };
  }
  const existing = await q(
    db,
    "SELECT * FROM conversations WHERE (a = $1 AND b = $2) " +
      "OR (a = $3 AND b = $4)",
    [userId, target, target, userId],
  );
  if (existing.length) {
    return { conversation: existing[0], error: null };
  }
  const people = await q(
    db,
    "SELECT id, sex, mixed_ok FROM profiles WHERE id = ANY($1::text[])",
    [[userId, target]],
  );
  const me = people.find((p: any) => p.id === userId);
  const other = people.find((p: any) => p.id === target);
  if (
    me?.sex && other?.sex && me.sex !== other.sex &&
    (!me.mixed_ok || !other.mixed_ok)
  ) {
    return {
      conversation: null,
      error: err(
        "Direct messages between brothers and sisters are off by default. " +
          "Both members can enable mixed-gender messages in Settings.",
        403,
      ),
    };
  }
  const cid = newId();
  await q(
    db,
    "INSERT INTO conversations (id, a, b, created_at) VALUES ($1,$2,$3,$4)",
    [cid, userId, target, nowIso()],
  );
  return { conversation: { id: cid }, error: null };
}

export async function actStartConversation(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const { conversation, error } = await findOrCreateConversation(
    db,
    userId,
    body.target,
  );
  if (error) return error;
  return ok({ conversation_id: conversation.id });
}

export async function actSendMessage(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const text = String(body.text ?? "").trim();
  if (!text) return err("empty message");
  if (text.length > 2000) {
    return err("message too long (max 2000 characters)");
  }
  const convId = body.conversation_id;
  let conversationId: string;
  if (convId) {
    const rows = await q(db, "SELECT * FROM conversations WHERE id = $1", [
      convId,
    ]);
    if (!rows.length || (rows[0].a !== userId && rows[0].b !== userId)) {
      return err("not your conversation", 403);
    }
    conversationId = convId;
  } else {
    const { conversation, error } = await findOrCreateConversation(
      db,
      userId,
      body.target,
    );
    if (error) return error;
    conversationId = conversation.id;
  }
  await q(
    db,
    "INSERT INTO messages (id, conversation_id, sender_id, text, created_at, " +
      "read_at) VALUES ($1,$2,$3,$4,$5,$6)",
    [newId(), conversationId, userId, text, nowIso(), null],
  );
  return ok({ conversation_id: conversationId });
}

export async function actReadMessages(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const cid = body.conversation_id;
  const rows = await q(db, "SELECT * FROM conversations WHERE id = $1", [cid]);
  if (!rows.length || (rows[0].a !== userId && rows[0].b !== userId)) {
    return err("not your conversation", 403);
  }
  await q(
    db,
    "UPDATE messages SET read_at = $1 WHERE conversation_id = $2 " +
      "AND sender_id != $3 AND read_at IS NULL",
    [nowIso(), cid, userId],
  );
  return ok();
}

export async function actEvents(
  db: DB,
  _body: any,
  _userId: string | null,
): Promise<Pair> {
  const rows = await q(
    db,
    "SELECT * FROM events WHERE starts_at >= $1 ORDER BY starts_at ASC LIMIT 20",
    [nowIso()],
  );
  const out = [];
  for (const e of rows) {
    let community = null;
    if (e.community_id) {
      const c = await q(db, "SELECT * FROM communities WHERE id = $1", [
        e.community_id,
      ]);
      if (c.length) {
        community = { id: c[0].id, name: c[0].name, icon: c[0].icon };
      }
    }
    out.push({
      id: e.id,
      title: e.title,
      description: e.description,
      location: e.location,
      starts_at: e.starts_at,
      community,
    });
  }
  return [200, { events: out }];
}

export async function actSearch(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const raw = String(body.q ?? "").split(/\s+/).filter(Boolean).join(" ")
    .slice(0, 80);
  const query = raw.startsWith("@") ? raw.slice(1) : raw;
  if (query.length < 2) {
    return [200, { query: raw, people: [], communities: [], posts: [] }];
  }
  await ensureSalah(db);
  const like = likePattern(query);

  const people = [];
  const peopleRows = await q(
    db,
    "SELECT p.*, (SELECT COUNT(*)::int FROM posts x " +
      "  LEFT JOIN communities c ON c.id = x.community_id " +
      "  WHERE x.author_id = p.id AND x.moderation_state = 'active' " +
      "  AND x.audience = 'public' " +
      "  AND (x.community_id IS NULL OR c.visibility = 'public')) " +
      "  AS public_posts " +
      "FROM profiles p " +
      "WHERE p.username LIKE $1 ESCAPE '\\' " +
      "   OR p.display_name LIKE $2 ESCAPE '\\' " +
      "   OR p.bio LIKE $3 ESCAPE '\\' " +
      "ORDER BY p.display_name LIMIT 8",
    [like, like, like],
  );
  for (const r of peopleRows) {
    const d = fullProfile(r) as any;
    d.public_posts = r.public_posts;
    people.push(d);
  }

  const communities = [];
  const communityRows = await q(
    db,
    "SELECT c.*, " +
      "  (SELECT COUNT(*)::int FROM community_members m " +
      "    WHERE m.community_id = c.id) AS members, " +
      "  (SELECT COUNT(*)::int FROM posts x WHERE x.community_id = c.id) " +
      "    AS posts " +
      "FROM communities c " +
      "WHERE c.visibility = 'public' " +
      "  AND (c.name LIKE $1 ESCAPE '\\' " +
      "       OR c.description LIKE $2 ESCAPE '\\') " +
      "ORDER BY c.name LIMIT 8",
    [like, like],
  );
  for (const r of communityRows) {
    const isMember = Boolean(userId) && (await q(
      db,
      "SELECT 1 FROM community_members WHERE community_id = $1 AND user_id = $2",
      [r.id, userId],
    )).length > 0;
    communities.push({
      id: r.id,
      name: r.name,
      icon: r.icon,
      description: r.description,
      members: r.members,
      posts: r.posts,
      is_member: isMember,
    });
  }

  const posts = await searchPosts(db, query, userId);
  return [200, { query: raw, people, communities, posts }];
}

export async function actPerson(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const username = String(body.username ?? "").trim().replace(/^@+/, "")
    .slice(0, 40);
  if (!username) return err("username required");
  const rows = await q(
    db,
    "SELECT * FROM profiles WHERE LOWER(username) = LOWER($1)",
    [username],
  );
  if (!rows.length) return err("Profile not found", 404);
  await ensureSalah(db);
  const profile = fullProfile(rows[0]) as any;
  const count = await q(
    db,
    "SELECT COUNT(*)::int AS n FROM posts p " +
      "LEFT JOIN communities c ON c.id = p.community_id " +
      "WHERE p.author_id = $1 AND p.moderation_state = 'active' " +
      "AND p.audience = 'public' " +
      "AND (p.community_id IS NULL OR c.visibility = 'public')",
    [rows[0].id],
  );
  profile.public_posts = count[0].n;
  const following = Boolean(userId) && (await q(
    db,
    "SELECT 1 FROM follows WHERE follower_id = $1 AND followee_id = $2",
    [userId, rows[0].id],
  )).length > 0;
  return [200, {
    profile,
    following,
    posts: await publicPostsByAuthor(db, rows[0].id, userId),
  }];
}

// ---------------- shorts ----------------
export async function actShorts(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const offset = Math.max(0, safeInt(body.offset || 0));
  const limit = Math.min(
    SHORTS_PAGE,
    Math.max(1, safeInt(body.limit || SHORTS_PAGE, SHORTS_PAGE)),
  );
  const rows = await q(
    db,
    "SELECT s.*, COALESCE(l.n, 0)::int AS like_count, " +
      "  COALESCE(c.n, 0)::int AS comment_count " +
      "FROM shorts s " +
      "LEFT JOIN (SELECT short_id, COUNT(*)::int AS n FROM short_likes " +
      "           GROUP BY short_id) l ON l.short_id = s.id " +
      "LEFT JOIN (SELECT short_id, COUNT(*)::int AS n FROM short_comments " +
      "           WHERE moderation_state = 'active' " +
      "           GROUP BY short_id) c ON c.short_id = s.id " +
      "ORDER BY s.created_at DESC",
  );
  const profiles = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  let viewerLikes = new Set<string>();
  if (userId) {
    viewerLikes = new Set<string>(
      (await q(db, "SELECT short_id FROM short_likes WHERE user_id = $1", [
        userId,
      ])).map((r: any) => r.short_id),
    );
  }
  const pool = rows.filter((s: any) => canViewShort(s, userId));
  const page = pool.slice(offset, offset + limit);
  const out = page.map((s: any) => shortPub(s, profiles, viewerLikes));
  const reachedEnd = offset + page.length >= pool.length;
  return [200, {
    shorts: out,
    total: pool.length,
    offset,
    next_offset: offset + page.length,
    has_more: !reachedEnd,
    end_message: reachedEnd ? "No more shorts" : "",
  }];
}

export async function actShortPost(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const text = String(body.text ?? "").trim();
  if (!text) return err("empty short");
  if (text.length > SHORTS_MAX_CHARS) {
    return err(`short too long (max ${SHORTS_MAX_CHARS} characters)`);
  }
  const person = await q(db, "SELECT is_bot FROM profiles WHERE id = $1", [
    userId,
  ]);
  if (!person.length || person[0].is_bot) {
    return err("shorts are for members, not automated accounts", 403);
  }
  const palette = mod(safeInt(body.palette, 0), SHORTS_PALETTES);
  let audience = String(body.audience || "public");
  if (!["public", "connections", "onlyme"].includes(audience)) {
    audience = "public";
  }
  const scan = scanPost(text);
  const decision = scan.decision;
  const [state, note] = stateAndNote(decision);

  const shortId = newId();
  await sql.begin(async (tx: DB) => {
    await q(
      tx,
      "INSERT INTO shorts (id, author_id, text, palette, audience, " +
        "moderation_state, moderation_note, views, created_at) " +
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
      [shortId, userId, text, palette, audience, state, note, 0, nowIso()],
    );
    if (decision !== "allow") {
      const caseId = await recordCase(
        tx,
        shortId,
        scan,
        decision,
        decision === "hold" ? "queued" : "upheld",
        note,
      );
      const detail = scan.signals.length
        ? scan.signals.map((s) => s.label).join(", ")
        : "none";
      await recordAudit(
        tx,
        caseId,
        "algorithm",
        "short_scan_" + decision,
        detail,
      );
    }
  });

  const rows = await q(db, "SELECT * FROM shorts WHERE id = $1", [shortId]);
  const profiles = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  const s = { ...rows[0], like_count: 0 };
  return [200, {
    short: shortPub(s, profiles, new Set()),
    decision,
    note,
    signals: scan.signals.map((sig) => sig.label),
  }];
}

export async function actShortLike(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const shortId = body.short_id;
  if (!shortId) return err("short_id required");
  const found = await q(db, "SELECT 1 FROM shorts WHERE id = $1", [shortId]);
  if (!found.length) return err("short not found", 404);
  const existing = await q(
    db,
    "SELECT 1 FROM short_likes WHERE short_id = $1 AND user_id = $2",
    [shortId, userId],
  );
  let liked: boolean;
  if (existing.length) {
    await q(
      db,
      "DELETE FROM short_likes WHERE short_id = $1 AND user_id = $2",
      [shortId, userId],
    );
    liked = false;
  } else {
    await q(
      db,
      "INSERT INTO short_likes (short_id, user_id, created_at) " +
        "VALUES ($1,$2,$3)",
      [shortId, userId, nowIso()],
    );
    liked = true;
  }
  return ok({ liked });
}

export async function actShortView(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const shortId = body.short_id;
  const rows = await q(db, "SELECT * FROM shorts WHERE id = $1", [
    shortId || "",
  ]);
  if (!rows.length) return err("short not found", 404);
  const s = rows[0];
  if (!canViewShort(s, userId)) return err("short not found", 404);
  await q(db, "UPDATE shorts SET views = views + 1 WHERE id = $1", [shortId]);
  return ok({ views: s.views + 1 });
}

async function shortCommentsPayload(db: DB, shortId: string) {
  const rows = await q(
    db,
    "SELECT * FROM short_comments WHERE short_id = $1 " +
      "AND moderation_state = 'active' ORDER BY created_at ASC LIMIT 100",
    [shortId],
  );
  const profiles = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  return rows.map((c: any) => ({
    id: c.id,
    text: c.text,
    created_at: c.created_at,
    author: miniProfile(profiles.get(c.author_id)),
  }));
}

export async function actShortComments(
  db: DB,
  body: any,
  userId: string | null,
): Promise<Pair> {
  const shortId = String(body.short_id ?? "");
  const rows = await q(db, "SELECT * FROM shorts WHERE id = $1", [shortId]);
  if (!rows.length) return err("short not found", 404);
  if (!canViewShort(rows[0], userId)) return err("short not found", 404);
  const comments = await shortCommentsPayload(db, shortId);
  return [200, { comments, count: comments.length, moderated: true }];
}

export async function actShortComment(
  db: DB,
  body: any,
  userId: string,
): Promise<Pair> {
  const shortId = String(body.short_id ?? "");
  const text = String(body.text ?? "").trim();
  if (!shortId || !text) return err("short_id and text required");
  if (text.length > SHORTS_MAX_COMMENT) {
    return err(`comment too long (max ${SHORTS_MAX_COMMENT} characters)`);
  }
  const rows = await q(db, "SELECT * FROM shorts WHERE id = $1", [shortId]);
  if (!rows.length) return err("short not found", 404);
  if (!canViewShort(rows[0], userId)) return err("short not found", 404);
  const person = await q(db, "SELECT is_bot FROM profiles WHERE id = $1", [
    userId,
  ]);
  if (!person.length || person[0].is_bot) {
    return err("comments are for members, not automated accounts", 403);
  }
  const scan = scanPost(text);
  const decision = scan.decision;
  const [state, note] = stateAndNote(decision);
  const commentId = newId();
  await sql.begin(async (tx: DB) => {
    await q(
      tx,
      "INSERT INTO short_comments (id, short_id, author_id, text, " +
        "moderation_state, moderation_note, created_at) " +
        "VALUES ($1,$2,$3,$4,$5,$6,$7)",
      [commentId, shortId, userId, text, state, note, nowIso()],
    );
    if (decision !== "allow") {
      const detail = scan.signals.length
        ? scan.signals.map((sig) => sig.label).join(", ")
        : "none";
      await recordAudit(
        tx,
        null,
        "algorithm",
        "short_comment_scan_" + decision,
        detail,
      );
    }
  });
  const author = await q(db, "SELECT * FROM profiles WHERE id = $1", [userId]);
  const pub = state === "active"
    ? {
      id: commentId,
      text,
      created_at: nowIso(),
      author: author.length ? miniProfile(author[0]) : null,
    }
    : null;
  return ok({
    comment: pub,
    decision,
    note,
    signals: scan.signals.map((sig) => sig.label),
  });
}

// ---------------- dispatcher ----------------
export const ACTIONS: Record<
  string,
  (db: DB, body: any, userId: any, ctx: Ctx) => Promise<Pair>
> = {
  me: actMe,
  feed: actFeed,
  post: actPost,
  like: actLike,
  comment: actComment,
  bookmark: actBookmark,
  follow: actFollow,
  communities: actCommunities,
  join: actJoin,
  community: actCommunity,
  forum: actForum,
  thread: actThread,
  apirequest: actApiRequest,
  knowledge: actKnowledge,
  comments: actComments,
  report: actReport,
  "profile-update": actProfileUpdate,
  myposts: actMyPosts,
  mycases: actMyCases,
  "appeal-file": actAppealFile,
  conversations: actConversations,
  messages: actMessages,
  "start-conversation": actStartConversation,
  "send-message": actSendMessage,
  "read-messages": actReadMessages,
  events: actEvents,
  search: actSearch,
  person: actPerson,
  shorts: actShorts,
  "short-post": actShortPost,
  "short-like": actShortLike,
  "short-view": actShortView,
  "short-comments": actShortComments,
  "short-comment": actShortComment,
  "change-password": actChangePassword,
  sessions: actSessions,
  "revoke-session": actRevokeSession,
  "export-data": actExportData,
  "delete-account": actDeleteAccount,
};

export async function handle(
  action: string,
  body: any,
  userId: string | null,
  db: DB,
  ctx: Ctx,
): Promise<Pair> {
  const fn = ACTIONS[action];
  if (!fn) return err("unknown action: " + action, 404);
  try {
    return await fn(db, body, userId, ctx);
  } catch (e) {
    console.error(`api action ${action} failed:`, e);
    return err("server error", 500);
  }
}

// ---------------- moderator actions ----------------
async function actQueue(
  db: DB,
  _body: any,
  _userId: string,
  _role: string,
  _displayName: string,
): Promise<Pair> {
  const cases = await q(
    db,
    "SELECT * FROM moderation_cases ORDER BY created_at DESC LIMIT 100",
  );
  const out = [];
  for (const c of cases) {
    const item: any = { ...c, signals: jlist(c.signals) };
    const post = await q(db, "SELECT * FROM posts WHERE id = $1", [c.post_id]);
    if (post.length) {
      const author = await q(
        db,
        "SELECT p.display_name, p.username, u.email FROM profiles p " +
          "JOIN users u ON u.id = p.id WHERE p.id = $1",
        [post[0].author_id],
      );
      item.posts = {
        id: post[0].id,
        text: post[0].text,
        author_id: post[0].author_id,
        moderation_state: post[0].moderation_state,
        created_at: post[0].created_at,
        profiles: author.length
          ? {
            display_name: author[0].display_name,
            username: author[0].username,
            email: author[0].email,
          }
          : null,
      };
    } else {
      item.posts = null;
    }
    out.push(item);
  }
  return [200, { cases: out }];
}

async function actDecide(
  db: DB,
  body: any,
  _userId: string,
  role: string,
  displayName: string,
): Promise<Pair> {
  let outcome = String(body.outcome ?? "");
  if (!["uphold", "educate", "dismiss"].includes(outcome)) {
    outcome = "educate";
  }
  const caseId = body.case_id;
  const rows = await q(db, "SELECT * FROM moderation_cases WHERE id = $1", [
    caseId,
  ]);
  if (!rows.length) return err("case not found", 404);
  const c = rows[0];

  await sql.begin(async (tx: DB) => {
    if (outcome === "uphold") {
      const state = c.decision === "remove"
        ? "removed"
        : c.decision === "restrict"
        ? "restricted"
        : "held";
      const note = c.resolution_note || "Action upheld by moderator.";
      await q(
        tx,
        "UPDATE posts SET moderation_state = $1, moderation_note = $2 " +
          "WHERE id = $3",
        [state, note, c.post_id],
      );
    } else {
      await q(
        tx,
        "UPDATE posts SET moderation_state = 'active', moderation_note = '' " +
          "WHERE id = $1",
        [c.post_id],
      );
    }
    const note = String(body.note ?? "") || (
      outcome === "educate"
        ? "Education note sent. Content kept."
        : outcome === "dismiss"
        ? "False positive — detector feedback recorded."
        : "Action upheld."
    );
    await q(
      tx,
      "UPDATE moderation_cases SET status = $1, resolution_note = $2, " +
        "resolved_at = $3 WHERE id = $4",
      [
        outcome === "uphold" ? "upheld" : outcome,
        note,
        nowIso(),
        caseId,
      ],
    );
    await recordAudit(
      tx,
      caseId,
      role + ":" + (displayName || "mod"),
      "decide_" + outcome,
      String(body.note ?? ""),
    );
  });
  return ok({ outcome });
}

async function actAppeals(
  db: DB,
  _body: any,
  _userId: string,
  _role: string,
  _displayName: string,
): Promise<Pair> {
  const appeals = await q(
    db,
    "SELECT * FROM appeals ORDER BY created_at DESC LIMIT 50",
  );
  const out = [];
  for (const a of appeals) {
    const caseRows = await q(
      db,
      "SELECT * FROM moderation_cases WHERE id = $1",
      [a.case_id],
    );
    let c: any = null;
    if (caseRows.length) {
      c = { ...caseRows[0] };
      const post = await q(db, "SELECT text FROM posts WHERE id = $1", [
        c.post_id,
      ]);
      let author = null;
      if (post.length) {
        const prow = await q(
          db,
          "SELECT p.display_name, u.email FROM profiles p " +
            "JOIN users u ON u.id = p.id " +
            "JOIN posts po ON po.author_id = p.id " +
            "WHERE po.id = $1",
          [c.post_id],
        );
        author = prow.length
          ? { display_name: prow[0].display_name, email: prow[0].email }
          : null;
      }
      c.posts = { text: post.length ? post[0].text : "", profiles: author };
    }
    out.push({ ...a, moderation_cases: c });
  }
  return [200, { appeals: out }];
}

async function actAppealDecide(
  db: DB,
  body: any,
  _userId: string,
  _role: string,
  displayName: string,
): Promise<Pair> {
  const outcome = body.outcome === "upheld" ? "upheld" : "declined";
  const appealId = body.appeal_id;
  const rows = await q(db, "SELECT * FROM appeals WHERE id = $1", [appealId]);
  if (!rows.length) return err("appeal not found", 404);
  const a = rows[0];

  await sql.begin(async (tx: DB) => {
    if (outcome === "upheld") {
      const caseRows = await q(
        tx,
        "SELECT post_id FROM moderation_cases WHERE id = $1",
        [a.case_id],
      );
      if (caseRows.length) {
        await q(
          tx,
          "UPDATE posts SET moderation_state = 'active', " +
            "moderation_note = $1 WHERE id = $2",
          [
            "Appeal upheld — action reversed. Thank you for the appeal.",
            caseRows[0].post_id,
          ],
        );
      }
      await q(
        tx,
        "UPDATE moderation_cases SET status = 'appeal_upheld' WHERE id = $1",
        [a.case_id],
      );
    }
    await q(
      tx,
      "UPDATE appeals SET status = $1, decision_note = $2, decided_at = $3 " +
        "WHERE id = $4",
      [outcome, String(body.note ?? ""), nowIso(), appealId],
    );
    await recordAudit(
      tx,
      a.case_id,
      "admin:" + (displayName || "admin"),
      "appeal_" + outcome,
      String(body.note ?? ""),
    );
  });
  return ok({ outcome });
}

async function actAudit(
  db: DB,
  _body: any,
  _userId: string,
  role: string,
  _displayName: string,
): Promise<Pair> {
  if (role !== "admin") return err("admin only", 403);
  const audit = await q(
    db,
    "SELECT * FROM moderation_audit ORDER BY created_at DESC LIMIT 100",
  );
  return [200, { audit }];
}

async function actModApiRequests(
  db: DB,
  _body: any,
  _userId: string,
  _role: string,
  _displayName: string,
): Promise<Pair> {
  const requests = await q(
    db,
    "SELECT id, email, use_case, plan, status, created_at FROM api_requests " +
      "ORDER BY created_at DESC LIMIT 100",
  );
  return [200, { requests }];
}

async function actModApiRequestReply(
  db: DB,
  body: any,
  _userId: string,
  role: string,
  displayName: string,
): Promise<Pair> {
  const rid = body.id;
  const rows = await q(
    db,
    "SELECT id, email FROM api_requests WHERE id = $1",
    [rid],
  );
  if (!rows.length) return err("request not found", 404);
  await sql.begin(async (tx: DB) => {
    await q(tx, "UPDATE api_requests SET status = 'replied' WHERE id = $1", [
      rid,
    ]);
    await recordAudit(
      tx,
      rid,
      role + ":" + (displayName || "mod"),
      "api_request_replied",
      rows[0].email,
    );
  });
  return ok({ email: rows[0].email });
}

const MOD_ACTIONS: Record<
  string,
  (
    db: DB,
    body: any,
    userId: string,
    role: string,
    displayName: string,
  ) => Promise<Pair>
> = {
  queue: actQueue,
  decide: actDecide,
  appeals: actAppeals,
  "appeal-decide": actAppealDecide,
  audit: actAudit,
  apirequests: actModApiRequests,
  "apirequest-reply": actModApiRequestReply,
};

export async function handleMod(
  action: string,
  body: any,
  userId: string,
  role: string,
  displayName: string,
  db: DB,
): Promise<Pair> {
  const fn = MOD_ACTIONS[action];
  if (!fn) return err("unknown action", 404);
  try {
    return await fn(db, body, userId, role, displayName);
  } catch (e) {
    console.error(`mod action ${action} failed:`, e);
    return err("server error", 500);
  }
}

// ---------------- ingest (write-only curated pipeline) ----------------
export const INGEST_ACCOUNT_ID = "zz-curated-feed";
const INGEST_USERNAME = "curated";
export const INGEST_MAX_ITEMS = 50;

export async function ensureIngestAccount(db: DB): Promise<string> {
  const exists = await q(db, "SELECT 1 FROM profiles WHERE id = $1", [
    INGEST_ACCOUNT_ID,
  ]);
  if (exists.length) return INGEST_ACCOUNT_ID;
  const created = nowIso();
  await q(
    db,
    "INSERT INTO users (id, email, password_hash, created_at) " +
      "VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
    [
      INGEST_ACCOUNT_ID,
      "curated@sakinah.invalid",
      "!service-account-no-login!",
      created,
    ],
  );
  await q(
    db,
    "INSERT INTO profiles (id, username, display_name, bio, " +
      "interests, avatar_color, default_audience, role, is_bot, created_at) " +
      "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) ON CONFLICT DO NOTHING",
    [
      INGEST_ACCOUNT_ID,
      INGEST_USERNAME,
      "Curated Feed",
      "Useful public posts and videos collected from across the web, " +
        "attributed to their original authors and moderated like " +
        "everything else.",
      '["knowledge"]',
      "#5b4a8a",
      "public",
      "member",
      0,
      created,
    ],
  );
  return INGEST_ACCOUNT_ID;
}

export async function validateIngestKey(db: DB, token: string) {
  const value = String(token ?? "").trim();
  if (!value || value.length > 200) return null;
  const rows = await q(
    db,
    "SELECT * FROM ingest_keys WHERE key_hash = $1 AND active = 1",
    [await sha256Hex(value)],
  );
  return rows.length ? rows[0] : null;
}

export async function touchIngestKey(db: DB, keyId: string): Promise<void> {
  await q(db, "UPDATE ingest_keys SET last_used_at = $1 WHERE id = $2", [
    nowIso(),
    keyId,
  ]);
}

async function ingestCommunity(db: DB, raw: any): Promise<string | null> {
  const name = String(raw?.community ?? "").trim().slice(0, 120);
  if (!name) return null;
  const rows = await q(db, "SELECT id FROM communities WHERE name = $1", [
    name,
  ]);
  return rows.length ? rows[0].id : null;
}

export async function ingestItems(
  db: DB,
  body: any,
  _keyRow: any,
): Promise<Pair> {
  const items = body?.items;
  if (!Array.isArray(items) || !items.length) {
    return err("items (non-empty array) required");
  }
  if (items.length > INGEST_MAX_ITEMS) {
    return err(`too many items (max ${INGEST_MAX_ITEMS} per request)`);
  }
  const uid = await ensureIngestAccount(db);
  let accepted = 0;
  let held = 0;
  let duplicates = 0;
  const errors: string[] = [];

  await sql.begin(async (tx: DB) => {
    for (const raw of items) {
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
        errors.push("item is not an object");
        continue;
      }
      const ext = String(raw.id ?? raw.external_id ?? "").trim().slice(0, 160);
      const platform = String(raw.origin_platform ?? "web").trim().slice(0, 24) ||
        "web";
      let kind = String(raw.kind ?? "").toLowerCase();
      if (!["post", "video", "short"].includes(kind)) {
        kind = String(raw.media_type ?? "").toLowerCase() === "video"
          ? "video"
          : "post";
      }
      const title = String(raw.title ?? "").trim().slice(0, 300);
      const textBody = String(raw.body ?? "").trim().slice(0, 4000);
      const mediaUrl = kind === "video"
        ? String(raw.media_url ?? "").trim().slice(0, 500)
        : "";
      const author = String(raw.author_name ?? "").trim().slice(0, 80);
      let text = title ? `${title}\n\n${textBody}`.trim() : textBody;
      if (!text) {
        errors.push("empty item text");
        continue;
      }
      let footer = "";
      if (platform && author) footer = `\n\nSource: ${platform} · ${author}`;
      else if (platform) footer = `\n\nSource: ${platform}`;
      text = kind === "short"
        ? (text + footer).slice(0, SHORTS_MAX_CHARS)
        : text + footer;

      if (ext) {
        const seen = await q(
          tx,
          "SELECT 1 FROM ingest_items WHERE external_id = $1",
          [ext],
        );
        if (seen.length) {
          duplicates += 1;
          continue;
        }
      }
      const scan = scanPost(text);
      const decision = scan.decision;
      const [state, note] = stateAndNote(decision);
      const refId = newId();
      if (kind === "short") {
        const digest = await crypto.subtle.digest(
          "SHA-1",
          new TextEncoder().encode(ext || text),
        );
        const hex = Array.from(new Uint8Array(digest))
          .map((b) => b.toString(16).padStart(2, "0"))
          .join("");
        const palette = Number.parseInt(hex.slice(0, 8), 16) % SHORTS_PALETTES;
        await q(
          tx,
          "INSERT INTO shorts (id, author_id, text, palette, audience, " +
            "moderation_state, moderation_note, views, created_at) " +
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
          [refId, uid, text, palette, "public", state, note, 0, nowIso()],
        );
      } else {
        await q(
          tx,
          "INSERT INTO posts (id, author_id, type, text, audience, " +
            "custom_to, recommend, media_url, community_id, " +
            "moderation_state, moderation_note, ai_review, ai_models, " +
            "ai_rationale, created_at) " +
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)",
          [
            refId,
            uid,
            kind === "video" ? "video" : "post",
            text,
            "public",
            "[]",
            1,
            mediaUrl,
            await ingestCommunity(tx, raw),
            state,
            note,
            "",
            "",
            "",
            nowIso(),
          ],
        );
      }
      if (decision !== "allow") {
        const caseId = await recordCase(
          tx,
          refId,
          scan,
          decision,
          decision === "hold" ? "queued" : "upheld",
          note,
        );
        const detail = scan.signals.length
          ? scan.signals.map((s) => s.label).join(", ")
          : "none";
        await recordAudit(tx, caseId, "ingest", "scan_" + decision, detail);
      }
      if (ext) {
        await q(
          tx,
          "INSERT INTO ingest_items (external_id, origin_platform, kind, " +
            "ref_id, created_at) VALUES ($1,$2,$3,$4,$5) " +
            "ON CONFLICT DO NOTHING",
          [ext, platform, kind, refId, nowIso()],
        );
      }
      if (state === "active") accepted += 1;
      else held += 1;
    }
  });

  return ok({
    accepted,
    held,
    duplicates,
    errors: errors.slice(0, 10),
    received: items.length,
  });
}
