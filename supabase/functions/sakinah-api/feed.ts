// Feed construction and visibility rules, ported 1:1 from the Pi's api.py.
// The database is the only source of truth; scores are computed per request.
import { jlist, q, type DB } from "./util.ts";

export type Post = any;
export type Profile = any;
export type Graph = {
  conn: Set<string>;
  fol: Set<string>;
  mem: Set<string>;
  vi: Set<string>;
  aff: Map<string, number>;
};

const URGENT = /\b(must share|shocking|before.*deleted|urgent)\b/i;

export function miniProfile(r: any) {
  if (!r) return null;
  return {
    id: r.id,
    username: r.username,
    display_name: r.display_name,
    avatar_color: r.avatar_color,
    is_bot: Boolean(r.is_bot),
  };
}

export function fullProfile(r: any) {
  return {
    id: r.id,
    username: r.username,
    display_name: r.display_name,
    bio: r.bio,
    interests: jlist(r.interests),
    avatar_color: r.avatar_color,
    default_audience: r.default_audience || "public",
    role: r.role,
    is_bot: Boolean(r.is_bot),
    sex: r.sex || "",
    age: r.age ?? null,
    mixed_ok: Boolean(r.mixed_ok),
    created_at: r.created_at,
  };
}

export function pubPost(
  post: Post,
  profiles: Map<string, Profile>,
  communities: Map<string, any>,
  viewerId: string | null,
  viewerLikes: Set<string>,
  viewerBookmarks: Set<string>,
) {
  const author = profiles.get(post.author_id);
  const community = post.community_id
    ? communities.get(post.community_id)
    : null;
  return {
    id: post.id,
    type: post.type,
    text: post.text,
    media_url: post.media_url || "",
    audience: post.audience,
    recommend: Boolean(post.recommend),
    created_at: post.created_at,
    author: miniProfile(author),
    community: community
      ? { id: community.id, name: community.name, icon: community.icon }
      : null,
    likes: post.like_count,
    comments: post.comment_count,
    bookmarks: post.bookmark_count,
    liked_by_me: viewerLikes.has(post.id),
    bookmarked_by_me: viewerBookmarks.has(post.id),
  };
}

export async function loadPosts(
  db: DB,
  limit = 300,
  communityId: string | null = null,
): Promise<{
  posts: Post[];
  profiles: Map<string, Profile>;
  communities: Map<string, any>;
}> {
  let text =
    "SELECT p.*, " +
    "  COALESCE(l.n, 0)::int AS like_count, " +
    "  COALESCE(c.n, 0)::int AS comment_count, " +
    "  COALESCE(c.last_at, '') AS last_comment_at, " +
    "  COALESCE(b.n, 0)::int AS bookmark_count, " +
    "  COALESCE(r.n, 0)::int AS report_count " +
    "FROM posts p " +
    "LEFT JOIN (SELECT post_id, COUNT(*)::int AS n FROM likes GROUP BY post_id) l " +
    "  ON l.post_id = p.id " +
    "LEFT JOIN (SELECT post_id, COUNT(*)::int AS n, MAX(created_at) AS last_at " +
    "           FROM comments GROUP BY post_id) c ON c.post_id = p.id " +
    "LEFT JOIN (SELECT post_id, COUNT(*)::int AS n FROM bookmarks GROUP BY post_id) b " +
    "  ON b.post_id = p.id " +
    "LEFT JOIN (SELECT post_id, COUNT(*)::int AS n FROM moderation_cases " +
    "           WHERE reporter_id IS NOT NULL GROUP BY post_id) r " +
    "  ON r.post_id = p.id ";
  let params: unknown[];
  if (communityId) {
    text += "WHERE p.community_id = $1 ORDER BY p.created_at DESC LIMIT $2";
    params = [communityId, limit];
  } else {
    text += "ORDER BY p.created_at DESC LIMIT $1";
    params = [limit];
  }
  const posts = await q(db, text, params);

  const profiles = new Map<string, Profile>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  const communities = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM communities")) {
    communities.set(r.id, r);
  }
  return { posts, profiles, communities };
}

export async function graphOf(db: DB, viewerId: string | null): Promise<Graph> {
  const empty: Graph = {
    conn: new Set(),
    fol: new Set(),
    mem: new Set(),
    vi: new Set(),
    aff: new Map(),
  };
  if (!viewerId) return empty;

  const conn = new Set<string>();
  for (const r of await q(
    db,
    "SELECT a, b FROM connections WHERE a = $1 OR b = $1",
    [viewerId],
  )) {
    conn.add(r.a === viewerId ? r.b : r.a);
  }
  const fol = new Set<string>(
    (await q(
      db,
      "SELECT followee_id FROM follows WHERE follower_id = $1",
      [viewerId],
    )).map((r: any) => r.followee_id),
  );
  const mem = new Set<string>(
    (await q(
      db,
      "SELECT community_id FROM community_members WHERE user_id = $1",
      [viewerId],
    )).map((r: any) => r.community_id),
  );
  const profile = await q(db, "SELECT interests FROM profiles WHERE id = $1", [
    viewerId,
  ]);
  const vi = new Set<string>(profile.length ? jlist(profile[0].interests) : []);

  const aff = new Map<string, number>();
  const rows = await q(
    db,
    "SELECT author_id, SUM(w)::int AS n FROM (" +
      "  SELECT p.author_id AS author_id, 1 AS w FROM likes l " +
      "    JOIN posts p ON p.id = l.post_id WHERE l.user_id = $1 " +
      "  UNION ALL " +
      "  SELECT p.author_id AS author_id, 2 AS w FROM comments c " +
      "    JOIN posts p ON p.id = c.post_id WHERE c.author_id = $1 " +
      "  UNION ALL " +
      "  SELECT p.author_id AS author_id, 1 AS w FROM bookmarks b " +
      "    JOIN posts p ON p.id = b.post_id WHERE b.user_id = $1 " +
      ") x WHERE author_id != $1 GROUP BY author_id",
    [viewerId],
  );
  for (const r of rows) aff.set(r.author_id, r.n);

  return { conn, fol, mem, vi, aff };
}

export function canView(
  post: Post,
  viewerId: string | null,
  g: Graph,
): boolean {
  if (post.moderation_state === "removed") return false;
  if (post.audience === "public") return true;
  if (!viewerId) return false;
  if (post.audience === "connections") {
    return post.author_id === viewerId || g.conn.has(post.author_id);
  }
  if (post.audience === "custom") {
    return (
      post.author_id === viewerId ||
      jlist(post.custom_to).includes(viewerId)
    );
  }
  return post.author_id === viewerId;
}

export async function visiblePost(
  db: DB,
  postId: unknown,
  viewerId: string | null,
): Promise<Post | null> {
  if (!postId) return null;
  const rows = await q(db, "SELECT * FROM posts WHERE id = $1", [postId]);
  if (!rows.length) return null;
  const post = rows[0] as Post;
  if (post.moderation_state === "held" || post.moderation_state === "removed") {
    return null;
  }
  if (!canView(post, viewerId, await graphOf(db, viewerId))) return null;
  return post;
}

const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;

export function scorePost(
  post: Post,
  viewerId: string | null,
  g: Graph,
  interestsByAuthor: Map<string, Profile>,
): [number, string[]] {
  let score = 0;
  const why: string[] = [];
  const authorProfile = interestsByAuthor.get(post.author_id);
  const isBot = Boolean(authorProfile?.is_bot);

  if (post.author_id === viewerId) {
    score += 4;
    why.push("Your own post");
  }
  if (g.conn.has(post.author_id)) {
    score += 15;
    why.push("Approved connection");
  }
  if (g.fol.has(post.author_id)) {
    score += 9;
    why.push("Account you follow");
  }
  if (post.community_id && g.mem.has(post.community_id)) {
    score += 8;
    why.push("Community you joined");
  } else if (post.community_id) {
    score += 3;
    why.push("Community discovery");
  }

  const overlap = jlist(authorProfile?.interests ?? "[]").filter((i: string) =>
    g.vi.has(i)
  );
  if (overlap.length) {
    score += 3.5 * Math.min(overlap.length, 3);
    why.push(`Shared interests (${overlap.length})`);
  }

  const affinity = g.aff.get(post.author_id) ?? 0;
  if (affinity) {
    score += Math.min(6, 1.5 * Math.sqrt(affinity));
    why.push("You engage with this author");
  }

  let hours = 0;
  const created = Date.parse(post.created_at);
  if (Number.isFinite(created)) {
    hours = Math.max(0, (Date.now() - created) / 3_600_000);
  }
  score += 14 * Math.exp(-hours / 48);
  if (hours <= 2) {
    score += 2;
    why.push("Fresh");
  }

  const engagement = 3.5 * Math.log1p(post.like_count) +
    5.0 * Math.log1p(post.comment_count) +
    4.0 * Math.log1p(post.bookmark_count);
  if (engagement) {
    score += Math.min(18, engagement);
    why.push(
      post.comment_count
        ? "Positive feedback and discussion"
        : "Positive feedback",
    );
  }
  if (post.report_count) {
    score -= Math.min(14, 6.0 * Math.log1p(post.report_count));
    why.push("Demoted: member reports");
  }
  if (URGENT.test(String(post.text).toLowerCase())) {
    score -= 12;
    why.push("Demoted: urgency language");
  }
  if (isBot) score -= 2;

  return [round2(score), why];
}

function popularity(post: Post): number {
  return 5.0 * Math.log1p(post.like_count) +
    7.0 * Math.log1p(post.comment_count) +
    4.0 * Math.log1p(post.bookmark_count);
}

type Scored = [Post, [number, string[]]];

function tupleGreater(
  a: [number, string, string],
  b: [number, string, string],
): boolean {
  if (a[0] !== b[0]) return a[0] > b[0];
  if (a[1] !== b[1]) return a[1] > b[1];
  return a[2] > b[2];
}

/** Greedy re-rank: avoid three posts by one author in a row. */
export function diversify(scored: Scored[], limit = 60): Scored[] {
  const pool = [...scored];
  const out: Scored[] = [];
  const authors: string[] = [];
  const comms: (string | null)[] = [];
  while (pool.length && out.length < limit) {
    let bestIndex = 0;
    let bestKey: [number, string, string] | null = null;
    for (let i = 0; i < pool.length; i++) {
      const [post, verdict] = pool[i];
      let adj = verdict[0];
      adj -= 7 * authors.slice(-3).filter((a) => a === post.author_id).length;
      adj -= 4 *
        comms.slice(-4).filter((c) =>
          c && c === post.community_id
        ).length;
      const key: [number, string, string] = [
        adj,
        post.created_at,
        post.id,
      ];
      if (bestKey === null || tupleGreater(key, bestKey)) {
        bestIndex = i;
        bestKey = key;
      }
    }
    const [post, verdict] = pool.splice(bestIndex, 1)[0];
    out.push([post, verdict]);
    authors.push(post.author_id);
    comms.push(post.community_id ?? null);
  }
  return out;
}

export async function feedFor(
  db: DB,
  mode: string,
  viewerId: string | null,
  communityId: string | null = null,
): Promise<any[]> {
  const { posts, profiles, communities } = await loadPosts(
    db,
    300,
    communityId,
  );
  const g = await graphOf(db, viewerId);

  let viewerLikes = new Set<string>();
  let viewerBookmarks = new Set<string>();
  if (viewerId) {
    viewerLikes = new Set<string>(
      (await q(db, "SELECT post_id FROM likes WHERE user_id = $1", [viewerId]))
        .map((r: any) => r.post_id),
    );
    viewerBookmarks = new Set<string>(
      (await q(
        db,
        "SELECT post_id FROM bookmarks WHERE user_id = $1",
        [viewerId],
      )).map((r: any) => r.post_id),
    );
  }

  const pub = (post: Post, scored?: [number, string[]]) => {
    const base = pubPost(
      post,
      profiles,
      communities,
      viewerId,
      viewerLikes,
      viewerBookmarks,
    ) as any;
    base.score = scored ? scored[0] : 0;
    base.why = scored ? scored[1] : [];
    return base;
  };

  const eligible = posts.filter((p) =>
    canView(p, viewerId, g) && p.moderation_state !== "held"
  );
  const recommendable = (p: Post) =>
    p.audience !== "public" || Boolean(p.recommend);

  let out: any[] = [];
  if (mode === "latest") {
    out = eligible
      .filter((p) => p.moderation_state !== "removed")
      .map((p) => pub(p));
  } else if (mode === "following") {
    out = eligible
      .filter((p) =>
        p.author_id === viewerId ||
        g.fol.has(p.author_id) ||
        (p.community_id && g.mem.has(p.community_id))
      )
      .map((p) => pub(p));
  } else if (mode === "popular") {
    const pool = eligible.filter((p) =>
      p.moderation_state === "active" && recommendable(p)
    );
    pool.sort((a, b) => {
      const pa = popularity(a);
      const pb = popularity(b);
      if (pa !== pb) return pb - pa;
      if (a.created_at !== b.created_at) {
        return a.created_at < b.created_at ? 1 : -1;
      }
      return a.id < b.id ? 1 : -1;
    });
    out = pool.map((p) => pub(p));
  } else if (mode === "branchout") {
    const pool = eligible.filter((p) =>
      p.moderation_state === "active" &&
      Boolean(p.recommend) &&
      p.audience === "public" &&
      p.author_id !== viewerId &&
      !g.conn.has(p.author_id) &&
      !g.fol.has(p.author_id) &&
      !(p.community_id && g.mem.has(p.community_id))
    );
    const scored: Scored[] = pool.map((p) => [
      p,
      scorePost(p, viewerId, g, profiles),
    ]);
    scored.sort((a, b) => {
      if (a[1][0] !== b[1][0]) return b[1][0] - a[1][0];
      if (a[0].created_at !== b[0].created_at) {
        return a[0].created_at < b[0].created_at ? 1 : -1;
      }
      return a[0].id < b[0].id ? 1 : -1;
    });
    out = diversify(scored).map(([p, s]) => pub(p, s));
  } else {
    const pool = eligible.filter((p) =>
      p.moderation_state === "active" && recommendable(p)
    );
    const scored: Scored[] = pool.map((p) => [
      p,
      scorePost(p, viewerId, g, profiles),
    ]);
    scored.sort((a, b) => {
      if (a[1][0] !== b[1][0]) return b[1][0] - a[1][0];
      if (a[0].created_at !== b[0].created_at) {
        return a[0].created_at < b[0].created_at ? 1 : -1;
      }
      return a[0].id < b[0].id ? 1 : -1;
    });
    out = diversify(scored).map(([p, s]) => pub(p, s));
  }
  return out.slice(0, 60);
}

export function threadSummary(text: unknown): [string, string] {
  const clean = String(text ?? "").split(/\s+/).filter(Boolean).join(" ");
  const title = clean.slice(0, 88) + (clean.length > 88 ? "…" : "");
  let excerpt = clean.slice(88, 300).trim();
  if (excerpt) excerpt += clean.length > 300 ? "…" : "";
  return [title, excerpt];
}

export async function commentsPayload(db: DB, postId: string) {
  const comments = await q(
    db,
    "SELECT * FROM comments WHERE post_id = $1 ORDER BY created_at ASC LIMIT 100",
    [postId],
  );
  const profiles = new Map<string, Profile>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  return comments.map((c: any) => ({
    id: c.id,
    text: c.text,
    created_at: c.created_at,
    parent_id: c.parent_id,
    author: miniProfile(profiles.get(c.author_id)),
  }));
}

export function likePattern(query: string): string {
  const escaped = query
    .replaceAll("\\", "\\\\")
    .replaceAll("%", "\\%")
    .replaceAll("_", "\\_");
  return `%${escaped}%`;
}

const POST_WITH_COUNTS =
  "SELECT p.*, " +
  "  (SELECT COUNT(*)::int FROM likes l WHERE l.post_id = p.id) AS like_count, " +
  "  (SELECT COUNT(*)::int FROM comments cm WHERE cm.post_id = p.id) " +
  "    AS comment_count, " +
  "  (SELECT COUNT(*)::int FROM bookmarks b WHERE b.post_id = p.id) " +
  "    AS bookmark_count " +
  "FROM posts p LEFT JOIN communities c ON c.id = p.community_id ";

export async function searchPosts(
  db: DB,
  query: string,
  viewerId: string | null,
  limit = 12,
): Promise<any[]> {
  const like = likePattern(query);
  const rows = await q(
    db,
    POST_WITH_COUNTS +
      "WHERE p.audience = 'public' AND p.moderation_state = 'active' " +
      "  AND (p.community_id IS NULL OR c.visibility = 'public') " +
      "  AND p.text LIKE $1 ESCAPE '\\' " +
      "ORDER BY p.created_at DESC LIMIT $2",
    [like, limit],
  );
  const profiles = new Map<string, Profile>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  const communities = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM communities")) {
    communities.set(r.id, r);
  }
  const viewerLikes = new Set<string>();
  const viewerBookmarks = new Set<string>();
  if (viewerId) {
    for (
      const r of await q(db, "SELECT post_id FROM likes WHERE user_id = $1", [
        viewerId,
      ])
    ) viewerLikes.add(r.post_id);
    for (
      const r of await q(
        db,
        "SELECT post_id FROM bookmarks WHERE user_id = $1",
        [viewerId],
      )
    ) viewerBookmarks.add(r.post_id);
  }
  return rows.map((p: any) =>
    pubPost(p, profiles, communities, viewerId, viewerLikes, viewerBookmarks)
  );
}

export async function publicPostsByAuthor(
  db: DB,
  authorId: string,
  viewerId: string | null,
  limit = 30,
): Promise<any[]> {
  const rows = await q(
    db,
    POST_WITH_COUNTS +
      "WHERE p.author_id = $1 AND p.audience = 'public' " +
      "  AND p.moderation_state = 'active' " +
      "  AND (p.community_id IS NULL OR c.visibility = 'public') " +
      "ORDER BY p.created_at DESC LIMIT $2",
    [authorId, limit],
  );
  const profiles = new Map<string, Profile>();
  for (const r of await q(db, "SELECT * FROM profiles")) {
    profiles.set(r.id, r);
  }
  const communities = new Map<string, any>();
  for (const r of await q(db, "SELECT * FROM communities")) {
    communities.set(r.id, r);
  }
  const viewerLikes = new Set<string>();
  const viewerBookmarks = new Set<string>();
  if (viewerId) {
    for (
      const r of await q(db, "SELECT post_id FROM likes WHERE user_id = $1", [
        viewerId,
      ])
    ) viewerLikes.add(r.post_id);
    for (
      const r of await q(
        db,
        "SELECT post_id FROM bookmarks WHERE user_id = $1",
        [viewerId],
      )
    ) viewerBookmarks.add(r.post_id);
  }
  return rows.map((p: any) =>
    pubPost(p, profiles, communities, viewerId, viewerLikes, viewerBookmarks)
  );
}

// ---------------- shorts helpers shared by feed and actions ----------------
export function shortPub(
  s: any,
  profiles: Map<string, Profile>,
  viewerLikes: Set<string>,
) {
  return {
    id: s.id,
    text: s.text,
    palette: s.palette,
    views: s.views,
    created_at: s.created_at,
    author: miniProfile(profiles.get(s.author_id)),
    likes: s.like_count ?? 0,
    comments: s.comment_count ?? 0,
    liked_by_me: viewerLikes.has(s.id),
  };
}

export function canViewShort(s: any, viewerId: string | null): boolean {
  if (s.moderation_state === "removed") return false;
  if (s.moderation_state === "held" && s.author_id !== viewerId) return false;
  if (s.audience === "public") return true;
  if (!viewerId) return false;
  return s.author_id === viewerId;
}
