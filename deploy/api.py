#!/usr/bin/env python3
"""Sakinah API — every action the frontend can call, served from the Pi.

Ported 1:1 from the old Supabase edge functions (api v6 + moderation v2) so
response shapes stay identical. The database is only reachable through here.

Conventions:
  * handle()       -> public + member actions
  * handle_mod()   -> moderator/admin actions
  * each returns (http_status, json_dict)
  * JSON-text columns (signals, sources, interests, custom_to) are parsed
    back into arrays before they leave the server.
"""

import hashlib
import json
import math
import re
import threading
from datetime import datetime, timezone

import ai
import auth
import moderation as mod
import salah
from db import jlist, new_id, now_iso

# Per-request context (the server is threaded). handle() stashes the caller's
# session-token hash here so account actions can tell the current session from
# the member's other sessions without changing every action signature.
_ctx = threading.local()

PUBLIC_ACTIONS = {"feed", "forum", "thread", "communities", "community",
                  "knowledge", "events", "comments", "apirequest", "shorts",
                  "short-comments", "search", "person"}
MOD_ROLES = ("moderator", "admin")

_URGENT = re.compile(r"must share|shocking|before.*deleted|urgent", re.I)
_EMAIL_RE = re.compile(r"^\S+@\S+\.\S+$")

# Shorts: the viewer pages two dozen at a time; anything past that is the
# "no more shorts" end state. Palettes match the seeded gradient set.
SHORTS_PAGE = 20
SHORTS_MAX_CHARS = 300
SHORTS_MAX_COMMENT = 500
SHORTS_PALETTES = 26

def salah_reminders():
    """The legacy, times-free reminder object kept in API payloads.

    The visible reminder is now a normal feed account (`@salah`); this object
    remains for early API clients that already consume it.
    """
    return salah.feed_payload()


def _err(message, code=400):
    return code, {"error": message}


def _ok(**extra):
    return 200, dict({"ok": True}, **extra)


# ---------------- row helpers ----------------
def _mini_profile(r):
    if not r:
        return None
    return {"id": r["id"], "username": r["username"], "display_name": r["display_name"],
            "avatar_color": r["avatar_color"], "is_bot": bool(r.get("is_bot"))}


def _pub(post, profiles, communities, viewer_id, viewer_likes, viewer_bookmarks):
    author = profiles.get(post["author_id"])
    community = communities.get(post["community_id"]) if post["community_id"] else None
    return {
        "id": post["id"], "type": post["type"], "text": post["text"],
        "media_url": post.get("media_url") or "",
        "audience": post["audience"], "recommend": bool(post["recommend"]),
        "created_at": post["created_at"],
        "author": _mini_profile(author),
        "community": ({"id": community["id"], "name": community["name"],
                       "icon": community["icon"]} if community else None),
        "likes": post["like_count"], "comments": post["comment_count"],
        "bookmarks": post["bookmark_count"],
        "liked_by_me": post["id"] in viewer_likes,
        "bookmarked_by_me": post["id"] in viewer_bookmarks,
    }


# ---------------- feed math (docs/ALGORITHM.md Part B/C) ----------------
def load_posts(con, limit=300, community_id=None):
    """Recent posts with aggregate counts in one query (no N+1 counts).

    The old build ran three COUNT queries per post; this keeps the feed at a
    constant number of indexed scans even as the database grows. A community
    scope is applied in SQL so older community posts are not lost behind the
    global recency cap.
    """
    sql = ("SELECT p.*, "
           "  COALESCE(l.n, 0) AS like_count, "
           "  COALESCE(c.n, 0) AS comment_count, "
           "  COALESCE(c.last_at, '') AS last_comment_at, "
           "  COALESCE(b.n, 0) AS bookmark_count, "
           "  COALESCE(r.n, 0) AS report_count "
           "FROM posts p "
           "LEFT JOIN (SELECT post_id, COUNT(*) AS n FROM likes GROUP BY post_id) l "
           "  ON l.post_id = p.id "
           "LEFT JOIN (SELECT post_id, COUNT(*) AS n, MAX(created_at) AS last_at "
           "           FROM comments GROUP BY post_id) c ON c.post_id = p.id "
           "LEFT JOIN (SELECT post_id, COUNT(*) AS n FROM bookmarks GROUP BY post_id) b "
           "  ON b.post_id = p.id "
           "LEFT JOIN (SELECT post_id, COUNT(*) AS n FROM moderation_cases "
           "           WHERE reporter_id IS NOT NULL GROUP BY post_id) r "
           "  ON r.post_id = p.id ")
    if community_id:
        sql += "WHERE p.community_id = ? "
        sql += "ORDER BY p.created_at DESC LIMIT ?"
        args = (community_id, limit)
    else:
        sql += "ORDER BY p.created_at DESC LIMIT ?"
        args = (limit,)
    posts = [dict(r) for r in con.execute(sql, args).fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    communities = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM communities").fetchall()}
    return posts, profiles, communities


def graph_of(con, viewer_id):
    """Viewer's connections, follows, memberships, interests, and affinity."""
    if not viewer_id:
        return {"conn": set(), "fol": set(), "mem": set(), "vi": [], "aff": {}}
    conn = set()
    for r in con.execute("SELECT a, b FROM connections WHERE a = ? OR b = ?",
                         (viewer_id, viewer_id)).fetchall():
        conn.add(r["b"] if r["a"] == viewer_id else r["a"])
    fol = {r["followee_id"] for r in con.execute(
        "SELECT followee_id FROM follows WHERE follower_id = ?", (viewer_id,)).fetchall()}
    mem = {r["community_id"] for r in con.execute(
        "SELECT community_id FROM community_members WHERE user_id = ?",
        (viewer_id,)).fetchall()}
    row = con.execute("SELECT interests FROM profiles WHERE id = ?",
                      (viewer_id,)).fetchone()
    vi = jlist(row["interests"]) if row else []
    aff = {}
    for r in con.execute(
            "SELECT author_id, SUM(w) AS n FROM ("
            "  SELECT p.author_id AS author_id, 1 AS w FROM likes l "
            "    JOIN posts p ON p.id = l.post_id WHERE l.user_id = ? "
            "  UNION ALL "
            "  SELECT p.author_id AS author_id, 2 AS w FROM comments c "
            "    JOIN posts p ON p.id = c.post_id WHERE c.author_id = ? "
            "  UNION ALL "
            "  SELECT p.author_id AS author_id, 1 AS w FROM bookmarks b "
            "    JOIN posts p ON p.id = b.post_id WHERE b.user_id = ? "
            ") WHERE author_id != ? GROUP BY author_id",
            (viewer_id, viewer_id, viewer_id, viewer_id)).fetchall():
        aff[r["author_id"]] = r["n"]
    return {"conn": conn, "fol": fol, "mem": mem, "vi": vi, "aff": aff}


def can_view(p, viewer_id, g):
    if p["moderation_state"] == "removed":
        return False
    if p["audience"] == "public":
        return True
    if not viewer_id:
        return False  # guests read public posts only
    if p["audience"] == "connections":
        return p["author_id"] == viewer_id or p["author_id"] in g["conn"]
    if p["audience"] == "custom":
        return p["author_id"] == viewer_id or viewer_id in jlist(p["custom_to"])
    return p["author_id"] == viewer_id  # onlyme


def visible_post(con, post_id, viewer_id):
    """The post row if this viewer may interact with it, else None.

    Guards likes/comments/bookmarks/reports against IDOR: knowing a post id
    must never be enough to touch a held, removed, or audience-restricted
    post that the viewer cannot see.
    """
    if not post_id:
        return None
    row = con.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not row:
        return None
    p = dict(row)
    if p["moderation_state"] in ("held", "removed"):
        return None
    if not can_view(p, viewer_id, graph_of(con, viewer_id)):
        return None
    return p


def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def score_post(p, viewer_id, g, interests_by_author):
    """Rank one post for one viewer. Higher is better; ties are broken later.

    Signals, in rough order of trust:
      * explicit relationships (own post, connection, follow, joined community)
      * shared interests and the viewer's own engagement history with the author
      * freshness (exponential decay, not a linear cliff)
      * genuine engagement (comments > bookmarks > likes, log-scaled)
      * penalties for member reports and urgency language
    """
    score = 0.0
    why = []
    is_bot = bool(interests_by_author.get(p["author_id"], {}).get("is_bot"))
    if p["author_id"] == viewer_id:
        score += 4
        why.append("Your own post")
    if p["author_id"] in g["conn"]:
        score += 15
        why.append("Approved connection")
    if p["author_id"] in g["fol"]:
        score += 9
        why.append("Account you follow")
    if p["community_id"] and p["community_id"] in g["mem"]:
        score += 8
        why.append("Community you joined")
    elif p["community_id"]:
        score += 3
        why.append("Community discovery")

    overlap = [i for i in jlist(interests_by_author.get(p["author_id"], {}).get("interests", "[]"))
               if i in g["vi"]]
    if overlap:
        score += 3.5 * min(len(overlap), 3)
        why.append("Shared interests (%d)" % len(overlap))

    affinity = g.get("aff", {}).get(p["author_id"], 0)
    if affinity:
        score += min(6, 1.5 * math.sqrt(affinity))
        why.append("You engage with this author")

    try:
        created = datetime.fromisoformat(p["created_at"])
        hours = max(0.0, (datetime.now(timezone.utc) - created).total_seconds() / 3600.0)
    except (ValueError, TypeError):
        hours = 0.0
    score += 14 * math.exp(-hours / 48.0)
    if hours <= 2:
        score += 2
        why.append("Fresh")

    engagement = (3.5 * math.log1p(p["like_count"])
                  + 5.0 * math.log1p(p["comment_count"])
                  + 4.0 * math.log1p(p["bookmark_count"]))
    if engagement:
        score += min(18.0, engagement)
        why.append("Positive feedback and discussion" if p["comment_count"] else "Positive feedback")
    if p["report_count"]:
        score -= min(14.0, 6.0 * math.log1p(p["report_count"]))
        why.append("Demoted: member reports")
    if _URGENT.search(p["text"].lower()):
        score -= 12
        why.append("Demoted: urgency language")
    if is_bot:
        score -= 2  # human posts win ties; bot posts are still visible
    return round(score, 2), why


def _popularity(p):
    return (5.0 * math.log1p(p["like_count"])
            + 7.0 * math.log1p(p["comment_count"])
            + 4.0 * math.log1p(p["bookmark_count"]))


def _diversify(scored, limit=60):
    """Greedy re-rank that avoids three posts by one author in a row and
    repeated communities blocking the page. Original scores stay attached."""
    pool = list(scored)
    out = []
    authors = []
    comms = []
    while pool and len(out) < limit:
        best_i, best_key = 0, None
        for i, (p, s) in enumerate(pool):
            adj = s[0]
            adj -= 7 * sum(1 for a in authors[-3:] if a == p["author_id"])
            adj -= 4 * sum(1 for c in comms[-4:] if c and c == p["community_id"])
            key = (adj, p["created_at"], p["id"])
            if best_key is None or key > best_key:
                best_i, best_key = i, key
        p, s = pool.pop(best_i)
        out.append((p, s))
        authors.append(p["author_id"])
        comms.append(p["community_id"])
    return out


def feed_for(con, mode, viewer_id, community_id=None):
    # Scope before the global feed cap: a community page must show that
    # community's posts even when they are older than the latest 60.
    posts, profiles, communities = load_posts(con, community_id=community_id)
    interests = {pid: profiles[pid] for pid in profiles}
    g = graph_of(con, viewer_id)
    if viewer_id:
        viewer_likes = {r["post_id"] for r in con.execute(
            "SELECT post_id FROM likes WHERE user_id = ?", (viewer_id,)).fetchall()}
        viewer_bookmarks = {r["post_id"] for r in con.execute(
            "SELECT post_id FROM bookmarks WHERE user_id = ?",
            (viewer_id,)).fetchall()}
    else:
        viewer_likes = set()
        viewer_bookmarks = set()

    def pub(p, scored=None):
        base = _pub(p, profiles, communities, viewer_id,
                    viewer_likes, viewer_bookmarks)
        base["score"] = scored[0] if scored else 0
        base["why"] = scored[1] if scored else []
        return base

    # "held" pauses distribution entirely; "restricted" stays visible to its
    # audience but is kept out of recommendation surfaces.
    eligible = [p for p in posts if can_view(p, viewer_id, g)
                and p["moderation_state"] != "held"]

    def recommendable(p):
        return p["audience"] != "public" or bool(p["recommend"])

    if mode == "latest":
        pool = [p for p in eligible if p["moderation_state"] != "removed"]
        out = [pub(p) for p in pool]
    elif mode == "following":
        pool = [p for p in eligible
                if p["author_id"] == viewer_id or p["author_id"] in g["fol"]
                or (p["community_id"] and p["community_id"] in g["mem"])]
        out = [pub(p) for p in pool]
    elif mode == "popular":
        pool = [p for p in eligible if p["moderation_state"] == "active"
                and recommendable(p)]
        pool.sort(key=lambda p: (_popularity(p), p["created_at"], p["id"]),
                  reverse=True)
        out = [pub(p) for p in pool]
    elif mode == "branchout":
        pool = [p for p in eligible if p["moderation_state"] == "active"
                and bool(p["recommend"]) and p["audience"] == "public"
                and p["author_id"] != viewer_id and p["author_id"] not in g["conn"]
                and p["author_id"] not in g["fol"]
                and not (p["community_id"] and p["community_id"] in g["mem"])]
        scored = [(p, score_post(p, viewer_id, g, interests)) for p in pool]
        scored.sort(key=lambda ps: (ps[1][0], ps[0]["created_at"], ps[0]["id"]),
                    reverse=True)
        out = [pub(p, s) for p, s in _diversify(scored)]
    else:  # foryou
        pool = [p for p in eligible if p["moderation_state"] == "active"
                and recommendable(p)]
        scored = [(p, score_post(p, viewer_id, g, interests)) for p in pool]
        scored.sort(key=lambda ps: (ps[1][0], ps[0]["created_at"], ps[0]["id"]),
                    reverse=True)
        out = [pub(p, s) for p, s in _diversify(scored)]
    return out[:60]


# ---------------- actions ----------------
def handle(action, body, user_id, con, token_hash=None):
    """Dispatch one API action. Returns (status, json)."""
    _ctx.token_hash = token_hash
    fn = ACTIONS.get(action)
    if not fn:
        return _err("unknown action: " + action, 404)
    try:
        return fn(con, body, user_id)
    except Exception as e:  # never leak a stack trace to the browser
        print("api action %r failed: %s" % (action, e), flush=True)
        return _err("server error", 500)


def act_me(con, body, user_id):
    row = con.execute("SELECT * FROM profiles WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return _err("Profile not found", 404)
    n = con.execute("SELECT COUNT(*) AS n FROM posts WHERE author_id = ?",
                    (user_id,)).fetchone()["n"]
    return 200, {"profile": _full_profile(dict(row)), "postCount": n}


def _full_profile(r):
    return {
        "id": r["id"], "username": r["username"], "display_name": r["display_name"],
        "bio": r["bio"], "interests": jlist(r["interests"]),
        "avatar_color": r["avatar_color"],
        "default_audience": r.get("default_audience") or "public",
        "role": r["role"],
        "is_bot": bool(r.get("is_bot")),
        "created_at": r["created_at"],
    }


def _feed_short_items(con, user_id, pass_no, offset):
    """Up to 2 active, public shorts for interleaving into a feed page.

    Newest-first pool with a deterministic rotation keyed by the caller's
    body ``pass`` and page ``offset``: start = (pass * 2 + offset) % pool,
    wrapping around the pool. Never raises for an empty/absent pool — the
    feed simply carries no shorts then.
    """
    try:
        rows = [dict(r) for r in con.execute(
            "SELECT s.*, "
            "  COALESCE(l.n, 0) AS like_count, "
            "  COALESCE(c.n, 0) AS comment_count "
            "FROM shorts s "
            "LEFT JOIN (SELECT short_id, COUNT(*) AS n FROM short_likes "
            "           GROUP BY short_id) l ON l.short_id = s.id "
            "LEFT JOIN (SELECT short_id, COUNT(*) AS n FROM short_comments "
            "           WHERE moderation_state = 'active' "
            "           GROUP BY short_id) c ON c.short_id = s.id "
            "WHERE s.moderation_state = 'active' AND s.audience = 'public' "
            "ORDER BY s.created_at DESC, s.id DESC").fetchall()]
    except Exception:
        return []
    if not rows:
        return []
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    viewer_likes = set()
    if user_id:
        viewer_likes = {r["short_id"] for r in con.execute(
            "SELECT short_id FROM short_likes WHERE user_id = ?",
            (user_id,)).fetchall()}
    start = (pass_no * 2 + offset) % len(rows)
    picked = [rows[(start + i) % len(rows)]
              for i in range(min(2, len(rows)))]
    return [{"id": s["id"], "type": "short",
             "short": _short_pub(s, profiles, user_id, viewer_likes)}
            for s in picked]


def act_feed(con, body, user_id):
    mode = str(body.get("mode") or "foryou")
    salah.ensure(con)
    all_posts = feed_for(con, mode, user_id)
    offset = max(0, safe_int(body.get("offset") or 0))
    limit = min(30, max(1, safe_int(body.get("limit") or 8, 8)))
    page = all_posts[offset:offset + limit]
    # Interleave up to 2 shorts into the sliced post page. They are extra
    # to the page accounting below: total/next_offset/has_more count posts
    # only, so pagination never drifts because of a short.
    posts = list(page)
    if posts:
        shorts = _feed_short_items(
            con, user_id, max(0, safe_int(body.get("pass") or 0)), offset)
        at = min(2, len(posts))
        for i, item in enumerate(shorts):
            posts.insert(at + i, item)
    return 200, {
        "posts": posts, "total": len(all_posts), "offset": offset,
        "next_offset": offset + len(page),
        "has_more": offset + len(page) < len(all_posts),
        "salah": salah_reminders(),
    }


def act_post(con, body, user_id):
    text = str(body.get("text") or "").strip()
    if not text:
        return _err("empty post")
    if len(text) > 4000:
        return _err("post too long (max 4000 characters)")
    audience = body.get("audience")
    if audience not in ("public", "connections", "custom", "onlyme"):
        row = con.execute(
            "SELECT default_audience FROM profiles WHERE id = ?",
            (user_id,)).fetchone()
        audience = "public"
        if row and row["default_audience"] in ("public", "connections", "onlyme"):
            audience = row["default_audience"]
    community_id = body.get("community_id") or None
    if community_id and not con.execute(
            "SELECT 1 FROM communities WHERE id = ?", (community_id,)).fetchone():
        return _err("community not found", 404)
    recommend = body.get("recommend") is not False

    # 1) deterministic scan (docs/ALGORITHM.md Part A)
    scan = mod.scan_post(text)
    # 2) AI reviewer on the Pi (free OpenRouter models); short window so
    #    posting stays fast, then fall back to the deterministic scan
    review = ai.review_post(text, timeout=ai.POST_REVIEW_TIMEOUT)
    decision = mod.combine(scan["decision"], review.get("decision"))
    state, note = mod.state_and_note(decision)

    post_id = new_id()
    con.execute(
        "INSERT INTO posts (id, author_id, type, text, audience, custom_to, recommend, "
        "community_id, moderation_state, moderation_note, ai_review, ai_models, "
        "ai_rationale, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (post_id, user_id, body.get("type") or "post", text, audience, "[]",
         1 if recommend else 0, community_id, state, note,
         _dump_verdict(review), ",".join(review.get("models") or []),
         review.get("rationale") or "", now_iso()),
    )
    if decision != "allow":
        case_id = mod.record_case(
            con, post_id, scan, decision,
            "queued" if decision == "hold" else "upheld", note,
            ai_signals=review.get("signals") or [])
        detail = ", ".join("%s(%d)" % (s["label"], s["w"]) for s in scan["signals"]) or "none"
        if review.get("decision"):
            detail += " | ai:" + review["decision"]
        mod.record_audit(con, case_id, "algorithm", "scan_" + decision, detail)
    con.commit()

    row = con.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    author = con.execute("SELECT username FROM profiles WHERE id = ?",
                         (user_id,)).fetchone()
    full = dict(row)
    full["author"] = author["username"] if author else None
    return 200, {
        "post": full, "decision": decision,
        "signals": [s["label"] for s in scan["signals"]], "note": note,
    }


def _dump_verdict(review):
    keep = {k: review.get(k) for k in
            ("decision", "harm", "benefit", "net", "confidence", "signals",
             "rationale", "degraded", "models")}
    return json.dumps(keep, ensure_ascii=False)


def act_like(con, body, user_id):
    post_id = body.get("post_id")
    if not visible_post(con, post_id, user_id):
        return _err("post not found", 404)
    ex = con.execute("SELECT 1 FROM likes WHERE post_id = ? AND user_id = ?",
                     (post_id, user_id)).fetchone()
    if ex:
        con.execute("DELETE FROM likes WHERE post_id = ? AND user_id = ?",
                    (post_id, user_id))
        liked = False
    else:
        con.execute("INSERT INTO likes (post_id, user_id, created_at) VALUES (?,?,?)",
                    (post_id, user_id, now_iso()))
        liked = True
    con.commit()
    return _ok(liked=liked)


def act_comment(con, body, user_id):
    post_id = body.get("post_id")
    text = str(body.get("text") or "").strip()
    if not post_id or not text:
        return _err("post_id and text required")
    if len(text) > 1000:
        return _err("comment too long (max 1000 characters)")
    if not visible_post(con, post_id, user_id):
        return _err("post not found", 404)
    con.execute("INSERT INTO comments (id, post_id, author_id, text, parent_id, "
                "created_at) VALUES (?,?,?,?,?,?)",
                (new_id(), post_id, user_id, text, None, now_iso()))
    con.commit()
    return _ok()


def act_bookmark(con, body, user_id):
    post_id = body.get("post_id")
    if not visible_post(con, post_id, user_id):
        return _err("post not found", 404)
    ex = con.execute("SELECT 1 FROM bookmarks WHERE post_id = ? AND user_id = ?",
                     (post_id, user_id)).fetchone()
    if ex:
        con.execute("DELETE FROM bookmarks WHERE post_id = ? AND user_id = ?",
                    (post_id, user_id))
        bookmarked = False
    else:
        con.execute("INSERT INTO bookmarks (post_id, user_id, created_at) VALUES (?,?,?)",
                    (post_id, user_id, now_iso()))
        bookmarked = True
    con.commit()
    return _ok(bookmarked=bookmarked)


def act_follow(con, body, user_id):
    target = body.get("target")
    if not target or target == user_id:
        return _err("invalid target")
    ex = con.execute("SELECT 1 FROM follows WHERE follower_id = ? AND followee_id = ?",
                     (user_id, target)).fetchone()
    if ex:
        con.execute("DELETE FROM follows WHERE follower_id = ? AND followee_id = ?",
                    (user_id, target))
        following = False
    else:
        con.execute("INSERT INTO follows (follower_id, followee_id, created_at) "
                    "VALUES (?,?,?)", (user_id, target, now_iso()))
        following = True
    con.commit()
    return _ok(following=following)


def act_communities(con, body, user_id):
    cs = [dict(r) for r in con.execute(
        "SELECT * FROM communities ORDER BY name").fetchall()]
    ms = [dict(r) for r in con.execute(
        "SELECT community_id, user_id FROM community_members").fetchall()]
    ps = [dict(r) for r in con.execute(
        "SELECT community_id FROM posts WHERE community_id IS NOT NULL").fetchall()]
    out = []
    for c in cs:
        members = [m for m in ms if m["community_id"] == c["id"]]
        out.append({
            "id": c["id"], "name": c["name"], "icon": c["icon"],
            "description": c["description"], "visibility": c["visibility"],
            "members": len(members),
            "posts": len([p for p in ps if p["community_id"] == c["id"]]),
            "is_member": bool(user_id) and any(
                m["user_id"] == user_id for m in members),
        })
    return 200, {"communities": out}


def act_join(con, body, user_id):
    cid = body.get("community_id")
    if not cid:
        return _err("community_id required")
    if not con.execute("SELECT 1 FROM communities WHERE id = ?",
                       (cid,)).fetchone():
        return _err("community not found", 404)
    ex = con.execute("SELECT 1 FROM community_members WHERE community_id = ? "
                     "AND user_id = ?", (cid, user_id)).fetchone()
    if ex:
        con.execute("DELETE FROM community_members WHERE community_id = ? "
                    "AND user_id = ?", (cid, user_id))
        joined = False
    else:
        con.execute("INSERT INTO community_members (community_id, user_id, "
                    "created_at) VALUES (?,?,?)", (cid, user_id, now_iso()))
        joined = True
    con.commit()
    return _ok(joined=joined)


def act_community(con, body, user_id):
    cid = body.get("id")
    c = con.execute("SELECT * FROM communities WHERE id = ?", (cid,)).fetchone()
    if not c:
        return _err("community not found", 404)
    # feed_for applies audience + moderation rules; never return raw rows here.
    posts = feed_for(con, "latest", user_id, community_id=cid)
    return 200, {"community": dict(c), "posts": posts}


def act_knowledge(con, body, user_id):
    ks = [dict(r) for r in con.execute(
        "SELECT * FROM knowledge_entries ORDER BY verified DESC").fetchall()]
    entries = [{
        "id": k["id"], "question": k["question"], "answer": k["answer"],
        "category": k["category"], "sources": jlist(k["sources"]),
        "verified": bool(k["verified"]), "created_at": k["created_at"],
    } for k in ks]
    q = body.get("q")
    if q:
        q = str(q)[:500].lower()
        words = [w for w in q.split() if len(w) > 3]
        hit = None
        for k in ks:
            ql = k["question"].lower()
            al = k["answer"].lower()
            if any(w in ql or w in al for w in words):
                hit = next(e for e in entries if e["id"] == k["id"])
                break
        return 200, {"entries": entries, "match": hit}
    return 200, {"entries": entries}


def _viewer_sets(con, viewer_id):
    if not viewer_id:
        return set(), set()
    likes = {r["post_id"] for r in con.execute(
        "SELECT post_id FROM likes WHERE user_id = ?", (viewer_id,)).fetchall()}
    bookmarks = {r["post_id"] for r in con.execute(
        "SELECT post_id FROM bookmarks WHERE user_id = ?", (viewer_id,)).fetchall()}
    return likes, bookmarks


def _comments_payload(con, post_id):
    cs = [dict(r) for r in con.execute(
        "SELECT * FROM comments WHERE post_id = ? ORDER BY created_at ASC "
        "LIMIT 100", (post_id,)).fetchall()]
    out = []
    for c in cs:
        a = con.execute("SELECT * FROM profiles WHERE id = ?",
                        (c["author_id"],)).fetchone()
        out.append({
            "id": c["id"], "text": c["text"], "created_at": c["created_at"],
            "parent_id": c["parent_id"], "author": _mini_profile(dict(a)) if a else None,
        })
    return out


def _thread_summary(text):
    clean = " ".join(str(text or "").split())
    title = clean[:88] + ("…" if len(clean) > 88 else "")
    excerpt = clean[88:300].strip()
    if excerpt:
        excerpt += "…" if len(clean) > 300 else ""
    return title, excerpt


def act_forum(con, body, user_id):
    """Public forum index: active community threads, not the knowledge base."""
    posts, profiles, communities = load_posts(con)
    g = graph_of(con, user_id)
    likes, bookmarks = _viewer_sets(con, user_id)
    threads = []
    for p in posts:
        if not p["community_id"] or p["moderation_state"] != "active":
            continue
        if not can_view(p, user_id, g):
            continue
        pub = _pub(p, profiles, communities, user_id, likes, bookmarks)
        title, excerpt = _thread_summary(p["text"])
        pub["title"] = title
        pub["excerpt"] = excerpt
        pub["replies"] = p["comment_count"]
        pub["last_activity"] = max(p["created_at"], p["last_comment_at"] or "")
        threads.append(pub)
    threads.sort(key=lambda t: (t["last_activity"], t["created_at"], t["id"]),
                 reverse=True)
    threads = threads[:80]

    members = {r["community_id"]: r["n"] for r in con.execute(
        "SELECT community_id, COUNT(*) AS n FROM community_members "
        "GROUP BY community_id").fetchall()}
    active_threads = {}
    for t in threads:
        active_threads[t["community"]["id"]] = active_threads.get(
            t["community"]["id"], 0) + 1
    cats = []
    for c in sorted(communities.values(), key=lambda x: x["name"].lower()):
        cats.append({
            "id": c["id"], "name": c["name"], "icon": c["icon"],
            "description": c["description"], "members": members.get(c["id"], 0),
            "threads": active_threads.get(c["id"], 0),
        })
    return 200, {
        "threads": threads,
        "communities": cats,
        "stats": {
            "threads": len(threads),
            "replies": sum(t["replies"] for t in threads),
            "communities": len([c for c in cats if c["threads"]]),
        },
    }


def act_thread(con, body, user_id):
    """One forum thread with its replies. Held/removed threads stay private."""
    post_id = body.get("id")
    p = visible_post(con, post_id, user_id)
    if not p:
        return _err("thread not found", 404)
    likes, bookmarks = _viewer_sets(con, user_id)
    author = con.execute("SELECT * FROM profiles WHERE id = ?",
                         (p["author_id"],)).fetchone()
    community = None
    if p["community_id"]:
        community = con.execute("SELECT * FROM communities WHERE id = ?",
                                (p["community_id"],)).fetchone()
    counts = {
        "like_count": con.execute("SELECT COUNT(*) AS n FROM likes WHERE post_id = ?",
                                  (post_id,)).fetchone()["n"],
        "comment_count": con.execute("SELECT COUNT(*) AS n FROM comments WHERE post_id = ?",
                                     (post_id,)).fetchone()["n"],
        "bookmark_count": con.execute("SELECT COUNT(*) AS n FROM bookmarks WHERE post_id = ?",
                                      (post_id,)).fetchone()["n"],
    }
    p.update(counts)
    profiles = {author["id"]: dict(author)} if author else {}
    communities = {community["id"]: dict(community)} if community else {}
    payload = _pub(p, profiles, communities, user_id, likes, bookmarks)
    title, excerpt = _thread_summary(p["text"])
    payload["title"] = title
    payload["excerpt"] = excerpt
    return 200, {"post": payload, "comments": _comments_payload(con, post_id)}


def act_comments(con, body, user_id):
    post_id = body.get("post_id")
    p = visible_post(con, post_id, user_id)
    if not p:
        # one uniform answer: never reveal whether a hidden post exists
        return _err("post not found", 404)
    return 200, {"comments": _comments_payload(con, post_id)}


def act_apirequest(con, body, user_id):
    """Waitlist for the free API. No key is issued automatically; access is
    granted by hand from this list."""
    email = str(body.get("email") or "").strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        return _err("enter a valid email address")
    use_case = str(body.get("use_case") or "").strip()[:600]
    plan = "free"  # the API is free; the waitlist is the only gate
    if con.execute("SELECT 1 FROM api_requests WHERE email = ? AND status = 'new' "
                   "LIMIT 1", (email,)).fetchone():
        return _ok(already=True)
    rid = new_id()
    con.execute("INSERT INTO api_requests (id, email, use_case, plan, user_id, "
                "status, created_at) VALUES (?,?,?,?,?,?,?)",
                (rid, email, use_case, plan, user_id, "new", now_iso()))
    con.commit()
    return _ok(request_id=rid)


def act_report(con, body, user_id):
    post_id = body.get("post_id")
    if not visible_post(con, post_id, user_id):
        return _err("post not found", 404)
    # one open report per member per post keeps the human queue readable
    if con.execute("SELECT 1 FROM moderation_cases WHERE post_id = ? AND "
                   "reporter_id = ? AND status IN ('queued', 'appealed')",
                   (post_id, user_id)).fetchone():
        return _ok(already_reported=True)
    scan = mod.scan_post(str(body.get("text") or ""))
    case_id = mod.record_case(
        con, post_id, scan, "hold", "queued", "",
        reporter_id=user_id, reason=str(body.get("reason") or "")[:160])
    detail = ", ".join("%s(%d)" % (s["label"], s["w"]) for s in scan["signals"]) or "none"
    mod.record_audit(con, case_id, "member", "report_filed", detail)
    con.commit()
    return _ok()


def act_profile_update(con, body, user_id):
    fields = {}
    if isinstance(body.get("display_name"), str) and body["display_name"].strip():
        fields["display_name"] = body["display_name"].strip()[:60]
    if isinstance(body.get("bio"), str):
        fields["bio"] = body["bio"][:280]
    if isinstance(body.get("interests"), list):
        fields["interests"] = json.dumps(
            [str(x).strip().lower()[:30] for x in body["interests"] if str(x).strip()][:12],
            ensure_ascii=False)
    if isinstance(body.get("avatar_color"), str) and re.match(
            r"^#[0-9a-fA-F]{6}$", body["avatar_color"]):
        fields["avatar_color"] = body["avatar_color"]
    if body.get("default_audience") in ("public", "connections", "onlyme"):
        fields["default_audience"] = body["default_audience"]
    if not fields:
        return _err("nothing to update")
    sets = ", ".join(k + " = ?" for k in fields)
    con.execute("UPDATE profiles SET %s WHERE id = ?" % sets,
                tuple(fields.values()) + (user_id,))
    con.commit()
    row = con.execute("SELECT * FROM profiles WHERE id = ?", (user_id,)).fetchone()
    return _ok(profile=_full_profile(dict(row)))


def _ctx_token_hash():
    return getattr(_ctx, "token_hash", None)


def act_change_password(con, body, user_id):
    """Change the caller's password. Other sessions are revoked."""
    row = con.execute("SELECT password_hash FROM users WHERE id = ?",
                      (user_id,)).fetchone()
    if not row or not auth.verify_password(
            str(body.get("current_password") or ""), row["password_hash"]):
        return _err("current password is incorrect")
    new_pw = str(body.get("new_password") or "")
    if len(new_pw) < 8:
        return _err("new password must be at least 8 characters")
    con.execute("UPDATE users SET password_hash = ? WHERE id = ?", 
                (auth.hash_password(new_pw), user_id))
    cur = _ctx_token_hash()
    if cur:
        con.execute("DELETE FROM sessions WHERE user_id = ? "
                    "AND token_hash != ?", (user_id, cur))
    else:
        con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    con.commit()
    return _ok()


def act_sessions(con, body, user_id):
    """List the caller's live sessions (hashes only, never usable tokens)."""
    cur = _ctx_token_hash()
    rows = con.execute(
        "SELECT token_hash, created_at, expires_at FROM sessions "
        "WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
        (user_id,)).fetchall()
    return _ok(sessions=[
        {"id": r["token_hash"], "created_at": r["created_at"],
         "expires_at": r["expires_at"], "current": r["token_hash"] == cur}
        for r in rows])


def act_revoke_session(con, body, user_id):
    if body.get("all_others"):
        cur = _ctx_token_hash()
        if cur:
            con.execute("DELETE FROM sessions WHERE user_id = ? "
                        "AND token_hash != ?", (user_id, cur))
        else:
            con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        con.commit()
        return _ok()
    sid = str(body.get("id") or "")
    con.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash = ?",
                (user_id, sid))
    con.commit()
    return _ok()


def act_export_data(con, body, user_id):
    """Everything stored about the caller's own account, as JSON."""
    prof = con.execute("SELECT * FROM profiles WHERE id = ?",
                       (user_id,)).fetchone()
    if not prof:
        return _err("Profile not found", 404)
    urow = con.execute("SELECT email, created_at FROM users WHERE id = ?",
                       (user_id,)).fetchone()
    posts = [dict(r) for r in con.execute(
        "SELECT id, type, text, audience, community_id, moderation_state, "
        "moderation_note, created_at FROM posts WHERE author_id = ? "
        "ORDER BY created_at DESC", (user_id,)).fetchall()]
    comments = [dict(r) for r in con.execute(
        "SELECT id, post_id, text, created_at FROM comments "
        "WHERE author_id = ? ORDER BY created_at DESC",
        (user_id,)).fetchall()]
    shorts = [dict(r) for r in con.execute(
        "SELECT id, text, palette, audience, moderation_state, views, "
        "created_at FROM shorts WHERE author_id = ? ORDER BY created_at DESC",
        (user_id,)).fetchall()]

    def _n(sql, args=(user_id,)):
        return con.execute(sql, args).fetchone()["n"]

    return _ok(
        exported_at=now_iso(),
        email=urow["email"] if urow else "",
        account_created_at=urow["created_at"] if urow else "",
        profile=_full_profile(dict(prof)),
        posts=posts, comments=comments, shorts=shorts,
        counts={
            "likes_given": _n("SELECT COUNT(*) AS n FROM likes WHERE user_id = ?"),
            "bookmarks": _n("SELECT COUNT(*) AS n FROM bookmarks WHERE user_id = ?"),
            "follows": _n("SELECT COUNT(*) AS n FROM follows WHERE follower_id = ?"),
            "followers": _n("SELECT COUNT(*) AS n FROM follows WHERE followee_id = ?"),
            "communities": _n("SELECT COUNT(*) AS n FROM community_members WHERE user_id = ?"),
        })


def act_delete_account(con, body, user_id):
    """Permanently delete the caller's account and everything it authored.

    Requires the account password. Content owned by others that pointed at
    this account (community ownership, event creators, API requests) is
    detached (NULL) rather than deleted; audit rows keep display-name text
    only and are retained as the moderation record.
    """
    prof = con.execute("SELECT username, role FROM profiles WHERE id = ?",
                       (user_id,)).fetchone()
    urow = con.execute("SELECT password_hash FROM users WHERE id = ?",
                       (user_id,)).fetchone()
    if not prof or not urow:
        return _err("Profile not found", 404)
    if prof["username"] == "salah":
        return _err("service accounts cannot be deleted here", 403)
    if prof["role"] == "admin":
        return _err("admin accounts: email legal@clankerresearch.org "
                    "to close this account", 403)
    if not auth.verify_password(str(body.get("password") or ""),
                                 urow["password_hash"]):
        return _err("password is incorrect", 401)
    u = (user_id,)
    try:
        # Children first: the schema has no ON DELETE CASCADE and
        # foreign_keys is ON.
        con.execute(
            "DELETE FROM appeals WHERE case_id IN (SELECT id FROM "
            "moderation_cases WHERE post_id IN (SELECT id FROM posts "
            "WHERE author_id = ?))", u)
        for stmt in (
            "DELETE FROM likes WHERE post_id IN "
            "(SELECT id FROM posts WHERE author_id = ?)",
            "DELETE FROM comments WHERE post_id IN "
            "(SELECT id FROM posts WHERE author_id = ?)",
            "DELETE FROM bookmarks WHERE post_id IN "
            "(SELECT id FROM posts WHERE author_id = ?)",
            "DELETE FROM moderation_cases WHERE post_id IN "
            "(SELECT id FROM posts WHERE author_id = ?)",
            "DELETE FROM short_likes WHERE short_id IN "
            "(SELECT id FROM shorts WHERE author_id = ?)",
            "DELETE FROM short_comments WHERE short_id IN "
            "(SELECT id FROM shorts WHERE author_id = ?)",
        ):
            con.execute(stmt, u)
        con.execute("DELETE FROM shorts WHERE author_id = ?", u)
        con.execute("DELETE FROM posts WHERE author_id = ?", u)
        con.execute("DELETE FROM comments WHERE author_id = ?", u)
        con.execute("DELETE FROM short_comments WHERE author_id = ?", u)
        con.execute("DELETE FROM likes WHERE user_id = ?", u)
        con.execute("DELETE FROM short_likes WHERE user_id = ?", u)
        con.execute("DELETE FROM bookmarks WHERE user_id = ?", u)
        con.execute("DELETE FROM moderation_cases WHERE reporter_id = ?", u)
        con.execute("DELETE FROM appeals WHERE user_id = ?", u)
        con.execute("DELETE FROM messages WHERE sender_id = ?", u)
        con.execute("DELETE FROM conversations WHERE (a = ? OR b = ?) AND "
                    "NOT EXISTS (SELECT 1 FROM messages WHERE "
                    "conversation_id = conversations.id)", u + u)
        con.execute("DELETE FROM follows WHERE follower_id = ? OR followee_id = ?",
                    u + u)
        con.execute("DELETE FROM connections WHERE a = ? OR b = ?", u + u)
        con.execute("DELETE FROM community_members WHERE user_id = ?", u)
        con.execute("UPDATE communities SET owner_id = NULL WHERE owner_id = ?", u)
        con.execute("UPDATE events SET created_by = NULL WHERE created_by = ?", u)
        con.execute("UPDATE api_requests SET user_id = NULL WHERE user_id = ?", u)
        con.execute("DELETE FROM sessions WHERE user_id = ?", u)
        con.execute("DELETE FROM profiles WHERE id = ?", u)
        con.execute("DELETE FROM users WHERE id = ?", u)
        con.commit()
    except Exception:
        con.rollback()
        raise
    return _ok(deleted=True)


def act_myposts(con, body, user_id):
    ps = [dict(r) for r in con.execute(
        "SELECT * FROM posts WHERE author_id = ? ORDER BY created_at DESC "
        "LIMIT 100", (user_id,)).fetchall()]
    out = []
    for p in ps:
        likes = con.execute("SELECT COUNT(*) AS n FROM likes WHERE post_id = ?",
                            (p["id"],)).fetchone()["n"]
        comments = con.execute("SELECT COUNT(*) AS n FROM comments WHERE post_id = ?",
                               (p["id"],)).fetchone()["n"]
        community = None
        if p["community_id"]:
            c = con.execute("SELECT * FROM communities WHERE id = ?",
                            (p["community_id"],)).fetchone()
            if c:
                community = {"id": c["id"], "name": c["name"], "icon": c["icon"]}
        out.append({
            "id": p["id"], "text": p["text"], "audience": p["audience"],
            "moderation_state": p["moderation_state"],
            "moderation_note": p["moderation_note"], "created_at": p["created_at"],
            "likes": likes, "comments": comments, "community": community,
        })
    return 200, {"posts": out}


def act_mycases(con, body, user_id):
    ids = [r["id"] for r in con.execute(
        "SELECT id FROM posts WHERE author_id = ?", (user_id,)).fetchall()]
    cases = []
    if ids:
        q = "SELECT * FROM moderation_cases WHERE post_id IN (%s) " \
            "ORDER BY created_at DESC LIMIT 50" % ",".join("?" * len(ids))
        for r in con.execute(q, tuple(ids)).fetchall():
            c = dict(r)
            post = con.execute("SELECT text FROM posts WHERE id = ?",
                               (c["post_id"],)).fetchone()
            c["posts"] = {"text": post["text"] if post else ""}
            c["signals"] = jlist(c["signals"])
            cases.append(c)
    aps = [dict(r) for r in con.execute(
        "SELECT * FROM appeals WHERE user_id = ? ORDER BY created_at DESC "
        "LIMIT 50", (user_id,)).fetchall()]
    return 200, {"cases": cases, "appeals": aps}


def act_appeal_file(con, body, user_id):
    case_id = body.get("case_id")
    c = con.execute("SELECT * FROM moderation_cases WHERE id = ?",
                    (case_id,)).fetchone()
    if not c:
        return _err("case not found", 404)
    post = con.execute("SELECT author_id FROM posts WHERE id = ?",
                       (c["post_id"],)).fetchone()
    if not post or post["author_id"] != user_id:
        return _err("you can only appeal actions on your own posts", 403)
    text = str(body.get("text") or "")[:1000]
    if con.execute("SELECT 1 FROM appeals WHERE case_id = ? AND status = 'pending'",
                   (case_id,)).fetchone():
        return _err("an appeal for this case is already waiting for review", 409)
    con.execute("INSERT INTO appeals (id, case_id, user_id, text, status, "
                "decision_note, decided_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (new_id(), case_id, user_id, text, "pending", "", None, now_iso()))
    con.execute("UPDATE moderation_cases SET status = 'appealed' WHERE id = ?",
                (case_id,))
    mod.record_audit(con, case_id, "member", "appeal_filed", text[:200])
    con.commit()
    return _ok()


def act_conversations(con, body, user_id):
    cs = [dict(r) for r in con.execute(
        "SELECT * FROM conversations WHERE a = ? OR b = ? "
        "ORDER BY created_at DESC", (user_id, user_id)).fetchall()]
    out = []
    for c in cs:
        partner_id = c["b"] if c["a"] == user_id else c["a"]
        partner = con.execute("SELECT * FROM profiles WHERE id = ?",
                              (partner_id,)).fetchone()
        msgs = [dict(r) for r in con.execute(
            "SELECT * FROM messages WHERE conversation_id = ? "
            "ORDER BY created_at ASC", (c["id"],)).fetchall()]
        last = msgs[-1] if msgs else None
        unread = len([m for m in msgs if m["sender_id"] != user_id and not m["read_at"]])
        out.append({
            "id": c["id"], "created_at": c["created_at"],
            "partner": (_mini_profile(dict(partner)) if partner
                        else {"id": partner_id}),
            "last_message": ({"text": last["text"], "sender_id": last["sender_id"],
                              "created_at": last["created_at"]} if last else None),
            "unread": unread,
        })
    return 200, {"conversations": out}


def act_messages(con, body, user_id):
    cid = body.get("conversation_id")
    c = con.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
    if not c:
        return _err("conversation not found", 404)
    if c["a"] != user_id and c["b"] != user_id:
        return _err("not your conversation", 403)
    ms = [dict(r) for r in con.execute(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC "
        "LIMIT 200", (cid,)).fetchall()]
    out = []
    for m in ms:
        s = con.execute("SELECT * FROM profiles WHERE id = ?",
                        (m["sender_id"],)).fetchone()
        m["profiles"] = _mini_profile(dict(s)) if s else None
        out.append(m)
    return 200, {"conversation": {"id": c["id"], "a": c["a"], "b": c["b"]},
                 "messages": out}


def _find_or_create_conversation(con, user_id, target):
    if not target:
        return None, _err("target required")
    if target == user_id:
        return None, _err("cannot message yourself")
    if not con.execute("SELECT 1 FROM profiles WHERE id = ?",
                       (target,)).fetchone():
        return None, _err("member not found", 404)
    for r in con.execute("SELECT * FROM conversations WHERE (a = ? AND b = ?) "
                         "OR (a = ? AND b = ?)",
                         (user_id, target, target, user_id)).fetchall():
        return dict(r), None
    cid = new_id()
    con.execute("INSERT INTO conversations (id, a, b, created_at) VALUES (?,?,?,?)",
                (cid, user_id, target, now_iso()))
    return {"id": cid}, None


def act_start_conversation(con, body, user_id):
    c, err = _find_or_create_conversation(con, user_id, body.get("target"))
    if err:
        return err
    con.commit()
    return _ok(conversation_id=c["id"])


def act_send_message(con, body, user_id):
    text = str(body.get("text") or "").strip()
    if not text:
        return _err("empty message")
    if len(text) > 2000:
        return _err("message too long (max 2000 characters)")
    conv_id = body.get("conversation_id")
    if conv_id:
        c = con.execute("SELECT * FROM conversations WHERE id = ?",
                        (conv_id,)).fetchone()
        if not c or (c["a"] != user_id and c["b"] != user_id):
            return _err("not your conversation", 403)
    else:
        c, err = _find_or_create_conversation(con, user_id, body.get("target"))
        if err:
            return err
        conv_id = c["id"]
    con.execute("INSERT INTO messages (id, conversation_id, sender_id, text, "
                "created_at, read_at) VALUES (?,?,?,?,?,?)",
                (new_id(), conv_id, user_id, text, now_iso(), None))
    con.commit()
    return _ok(conversation_id=conv_id)


def act_read_messages(con, body, user_id):
    cid = body.get("conversation_id")
    c = con.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
    if not c or (c["a"] != user_id and c["b"] != user_id):
        return _err("not your conversation", 403)
    con.execute("UPDATE messages SET read_at = ? WHERE conversation_id = ? "
                "AND sender_id != ? AND read_at IS NULL",
                (now_iso(), cid, user_id))
    con.commit()
    return _ok()


def act_events(con, body, user_id):
    now = now_iso()
    ev = [dict(r) for r in con.execute(
        "SELECT * FROM events WHERE starts_at >= ? ORDER BY starts_at ASC "
        "LIMIT 20", (now,)).fetchall()]
    out = []
    for e in ev:
        community = None
        if e["community_id"]:
            c = con.execute("SELECT * FROM communities WHERE id = ?",
                            (e["community_id"],)).fetchone()
            if c:
                community = {"id": c["id"], "name": c["name"], "icon": c["icon"]}
        out.append({
            "id": e["id"], "title": e["title"], "description": e["description"],
            "location": e["location"], "starts_at": e["starts_at"],
            "community": community,
        })
    return 200, {"events": out}


# ---------------- search and public profiles ----------------
def _like_pattern(query):
    """A safe substring pattern for SQL LIKE (wildcards are literal)."""
    q = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + q + "%"


def _search_posts(con, query, viewer_id, limit=12):
    like = _like_pattern(query)
    rows = [dict(r) for r in con.execute(
        "SELECT p.*, "
        "  (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count, "
        "  (SELECT COUNT(*) FROM comments cm WHERE cm.post_id = p.id) "
        "    AS comment_count, "
        "  (SELECT COUNT(*) FROM bookmarks b WHERE b.post_id = p.id) "
        "    AS bookmark_count "
        "FROM posts p LEFT JOIN communities c ON c.id = p.community_id "
        "WHERE p.audience = 'public' AND p.moderation_state = 'active' "
        "  AND (p.community_id IS NULL OR c.visibility = 'public') "
        "  AND p.text LIKE ? ESCAPE '\\' "
        "ORDER BY p.created_at DESC LIMIT ?", (like, limit)).fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    communities = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM communities").fetchall()}
    likes, bookmarks = _viewer_sets(con, viewer_id)
    return [_pub(p, profiles, communities, viewer_id, likes, bookmarks)
            for p in rows]


def _public_posts_by_author(con, author_id, viewer_id, limit=30):
    rows = [dict(r) for r in con.execute(
        "SELECT p.*, "
        "  (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count, "
        "  (SELECT COUNT(*) FROM comments cm WHERE cm.post_id = p.id) "
        "    AS comment_count, "
        "  (SELECT COUNT(*) FROM bookmarks b WHERE b.post_id = p.id) "
        "    AS bookmark_count "
        "FROM posts p LEFT JOIN communities c ON c.id = p.community_id "
        "WHERE p.author_id = ? AND p.audience = 'public' "
        "  AND p.moderation_state = 'active' "
        "  AND (p.community_id IS NULL OR c.visibility = 'public') "
        "ORDER BY p.created_at DESC LIMIT ?", (author_id, limit)).fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    communities = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM communities").fetchall()}
    likes, bookmarks = _viewer_sets(con, viewer_id)
    return [_pub(p, profiles, communities, viewer_id, likes, bookmarks)
            for p in rows]


def act_search(con, body, user_id):
    """Public search across posts, members, and communities.

    Only active public posts in public communities are eligible. The query
    length is bounded so a stray giant payload cannot turn into a table scan,
    and LIKE wildcards are escaped so `%` searches for a literal percent.
    """
    raw = " ".join(str(body.get("q") or "").split())[:80]
    query = raw[1:] if raw.startswith("@") else raw
    if len(query) < 2:
        return 200, {"query": raw, "people": [], "communities": [],
                     "posts": []}
    salah.ensure(con)
    like = _like_pattern(query)

    people = []
    for r in con.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM posts x "
            "  LEFT JOIN communities c ON c.id = x.community_id "
            "  WHERE x.author_id = p.id AND x.moderation_state = 'active' "
            "  AND x.audience = 'public' "
            "  AND (x.community_id IS NULL OR c.visibility = 'public')) "
            "  AS public_posts "
            "FROM profiles p "
            "WHERE p.username LIKE ? ESCAPE '\\' "
            "   OR p.display_name LIKE ? ESCAPE '\\' "
            "   OR p.bio LIKE ? ESCAPE '\\' "
            "ORDER BY p.display_name LIMIT 8",
            (like, like, like)).fetchall():
        d = _full_profile(dict(r))
        d["public_posts"] = r["public_posts"]
        people.append(d)

    communities = []
    for r in con.execute(
            "SELECT c.*, "
            "  (SELECT COUNT(*) FROM community_members m "
            "    WHERE m.community_id = c.id) AS members, "
            "  (SELECT COUNT(*) FROM posts x WHERE x.community_id = c.id) "
            "    AS posts "
            "FROM communities c "
            "WHERE c.visibility = 'public' "
            "  AND (c.name LIKE ? ESCAPE '\\' "
            "       OR c.description LIKE ? ESCAPE '\\') "
            "ORDER BY c.name LIMIT 8", (like, like)).fetchall():
        is_member = bool(user_id) and bool(con.execute(
            "SELECT 1 FROM community_members WHERE community_id = ? "
            "AND user_id = ?", (r["id"], user_id)).fetchone())
        communities.append({
            "id": r["id"], "name": r["name"], "icon": r["icon"],
            "description": r["description"], "members": r["members"],
            "posts": r["posts"], "is_member": is_member,
        })

    posts = _search_posts(con, query, user_id)
    return 200, {"query": raw, "people": people,
                 "communities": communities, "posts": posts}


def act_person(con, body, user_id):
    """One public profile plus its active public posts."""
    username = str(body.get("username") or "").strip().lstrip("@")[:40]
    if not username:
        return _err("username required")
    row = con.execute(
        "SELECT * FROM profiles WHERE LOWER(username) = LOWER(?)",
        (username,)).fetchone()
    if not row:
        return _err("Profile not found", 404)
    salah.ensure(con)
    profile = _full_profile(dict(row))
    profile["public_posts"] = con.execute(
        "SELECT COUNT(*) FROM posts p "
        "LEFT JOIN communities c ON c.id = p.community_id "
        "WHERE p.author_id = ? AND p.moderation_state = 'active' "
        "AND p.audience = 'public' "
        "AND (p.community_id IS NULL OR c.visibility = 'public')",
        (row["id"],)).fetchone()[0]
    following = bool(user_id) and bool(con.execute(
        "SELECT 1 FROM follows WHERE follower_id = ? AND followee_id = ?",
        (user_id, row["id"])).fetchone())
    return 200, {"profile": profile, "following": following,
                 "posts": _public_posts_by_author(con, row["id"], user_id)}


# ---------------- moderator actions (moderation v2) ----------------
def handle_mod(action, body, user_id, role, display_name, con):
    fn = MOD_ACTIONS.get(action)
    if not fn:
        return _err("unknown action", 404)
    try:
        return fn(con, body, user_id, role, display_name)
    except Exception as e:
        print("mod action %r failed: %s" % (action, e), flush=True)
        return _err("server error", 500)


def act_queue(con, body, user_id, role, display_name):
    cs = [dict(r) for r in con.execute(
        "SELECT * FROM moderation_cases ORDER BY created_at DESC LIMIT 100").fetchall()]
    out = []
    for c in cs:
        c["signals"] = jlist(c["signals"])
        post = con.execute("SELECT * FROM posts WHERE id = ?",
                           (c["post_id"],)).fetchone()
        if post:
            author = con.execute(
                "SELECT p.display_name, p.username, u.email FROM profiles p "
                "JOIN users u ON u.id = p.id WHERE p.id = ?",
                (post["author_id"],)).fetchone()
            c["posts"] = {
                "id": post["id"], "text": post["text"],
                "author_id": post["author_id"],
                "moderation_state": post["moderation_state"],
                "created_at": post["created_at"],
                "profiles": {"display_name": author["display_name"],
                             "username": author["username"],
                             "email": author["email"]} if author else None,
            }
        else:
            c["posts"] = None
        out.append(c)
    return 200, {"cases": out}


def act_decide(con, body, user_id, role, display_name):
    # outcomes: uphold | educate | dismiss (education-first: educate is the
    # default success path)
    outcome = body.get("outcome")
    if outcome not in ("uphold", "educate", "dismiss"):
        outcome = "educate"
    case_id = body.get("case_id")
    c = con.execute("SELECT * FROM moderation_cases WHERE id = ?",
                    (case_id,)).fetchone()
    if not c:
        return _err("case not found", 404)
    c = dict(c)
    if outcome == "uphold":
        state = ("removed" if c["decision"] == "remove"
                 else "restricted" if c["decision"] == "restrict" else "held")
        note = c["resolution_note"] or "Action upheld by moderator."
        con.execute("UPDATE posts SET moderation_state = ?, moderation_note = ? "
                    "WHERE id = ?", (state, note, c["post_id"]))
    else:
        con.execute("UPDATE posts SET moderation_state = 'active', "
                    "moderation_note = '' WHERE id = ?", (c["post_id"],))
    note = str(body.get("note") or "") or (
        "Education note sent. Content kept." if outcome == "educate"
        else "False positive — detector feedback recorded." if outcome == "dismiss"
        else "Action upheld.")
    con.execute("UPDATE moderation_cases SET status = ?, resolution_note = ?, "
                "resolved_at = ? WHERE id = ?",
                ("upheld" if outcome == "uphold" else outcome, note,
                 now_iso(), case_id))
    mod.record_audit(con, case_id, role + ":" + (display_name or "mod"),
                     "decide_" + outcome, str(body.get("note") or ""))
    con.commit()
    return _ok(outcome=outcome)


def act_appeals(con, body, user_id, role, display_name):
    aps = [dict(r) for r in con.execute(
        "SELECT * FROM appeals ORDER BY created_at DESC LIMIT 50").fetchall()]
    out = []
    for a in aps:
        case = con.execute("SELECT * FROM moderation_cases WHERE id = ?",
                           (a["case_id"],)).fetchone()
        if case:
            post = con.execute("SELECT text FROM posts WHERE id = ?",
                               (case["post_id"],)).fetchone()
            author = None
            if post:
                prow = con.execute(
                    "SELECT p.display_name, u.email FROM profiles p "
                    "JOIN users u ON u.id = p.id "
                    "JOIN posts po ON po.author_id = p.id "
                    "WHERE po.id = ?", (case["post_id"],)).fetchone()
                author = ({"display_name": prow["display_name"],
                           "email": prow["email"]} if prow else None)
            case = dict(case)
            case["posts"] = {"text": post["text"] if post else "",
                             "profiles": author}
        else:
            case = None
        a["moderation_cases"] = case
        out.append(a)
    return 200, {"appeals": out}


def act_appeal_decide(con, body, user_id, role, display_name):
    outcome = "upheld" if body.get("outcome") == "upheld" else "declined"
    appeal_id = body.get("appeal_id")
    a = con.execute("SELECT * FROM appeals WHERE id = ?",
                    (appeal_id,)).fetchone()
    if not a:
        return _err("appeal not found", 404)
    a = dict(a)
    if outcome == "upheld":
        case = con.execute("SELECT post_id FROM moderation_cases WHERE id = ?",
                           (a["case_id"],)).fetchone()
        if case:
            con.execute("UPDATE posts SET moderation_state = 'active', "
                        "moderation_note = ? WHERE id = ?",
                        ("Appeal upheld — action reversed. Thank you for the "
                         "appeal.", case["post_id"]))
        con.execute("UPDATE moderation_cases SET status = 'appeal_upheld' "
                    "WHERE id = ?", (a["case_id"],))
    con.execute("UPDATE appeals SET status = ?, decision_note = ?, decided_at = ? "
                "WHERE id = ?",
                (outcome, str(body.get("note") or ""), now_iso(), appeal_id))
    mod.record_audit(con, a["case_id"], "admin:" + (display_name or "admin"),
                     "appeal_" + outcome, str(body.get("note") or ""))
    con.commit()
    return _ok(outcome=outcome)


def act_audit(con, body, user_id, role, display_name):
    if role != "admin":
        return _err("admin only", 403)
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM moderation_audit ORDER BY created_at DESC LIMIT 100").fetchall()]
    return 200, {"audit": rows}


# ---------------- shorts ----------------
def _short_pub(s, profiles, viewer_id, viewer_likes):
    author = profiles.get(s["author_id"])
    return {
        "id": s["id"], "text": s["text"], "palette": s["palette"],
        "views": s["views"], "created_at": s["created_at"],
        "author": _mini_profile(author),
        "likes": s["like_count"],
        "comments": s.get("comment_count", 0),
        "liked_by_me": s["id"] in viewer_likes,
    }


def visible_short(s, viewer_id):
    """A short row if this viewer may see it, else None."""
    if s["moderation_state"] == "removed":
        return False
    if s["audience"] == "public":
        return True
    if not viewer_id:
        return False
    return s["author_id"] == viewer_id


def can_view_short(s, viewer_id):
    """Visibility for one short, matching the paging pool.

    Held shorts are visible only to their author; removed shorts never.
    """
    if s["moderation_state"] == "removed":
        return False
    if s["moderation_state"] == "held" and s["author_id"] != viewer_id:
        return False
    return visible_short(s, viewer_id)


def act_shorts(con, body, user_id):
    """Page the shorts two dozen at a time, then stop.

    Members author these; the viewer swipes vertically through the pages and
    the last page ends with a clear "no more shorts" state. Held and removed
    shorts stay hidden from everyone but their author.
    """
    offset = max(0, safe_int(body.get("offset") or 0))
    limit = min(SHORTS_PAGE, max(1, safe_int(body.get("limit") or SHORTS_PAGE,
                                 SHORTS_PAGE)))
    rows = [dict(r) for r in con.execute(
        "SELECT s.*, "
        "  COALESCE(l.n, 0) AS like_count, "
        "  COALESCE(c.n, 0) AS comment_count "
        "FROM shorts s "
        "LEFT JOIN (SELECT short_id, COUNT(*) AS n FROM short_likes "
        "           GROUP BY short_id) l ON l.short_id = s.id "
        "LEFT JOIN (SELECT short_id, COUNT(*) AS n FROM short_comments "
        "           WHERE moderation_state = 'active' "
        "           GROUP BY short_id) c ON c.short_id = s.id "
        "ORDER BY s.created_at DESC").fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    viewer_likes = set()
    if user_id:
        viewer_likes = {r["short_id"] for r in con.execute(
            "SELECT short_id FROM short_likes WHERE user_id = ?",
            (user_id,)).fetchall()}

    pool = [s for s in rows if can_view_short(s, user_id)]
    page = pool[offset:offset + limit]
    out = [_short_pub(s, profiles, user_id, viewer_likes) for s in page]
    reached_end = offset + len(page) >= len(pool)
    return 200, {
        "shorts": out, "total": len(pool), "offset": offset,
        "next_offset": offset + len(page), "has_more": not reached_end,
        "end_message": "No more shorts" if reached_end else "",
    }


def act_short_post(con, body, user_id):
    """Author a short. Members only; bots are excluded by the server."""
    text = str(body.get("text") or "").strip()
    if not text:
        return _err("empty short")
    if len(text) > SHORTS_MAX_CHARS:
        return _err("short too long (max %d characters)" % SHORTS_MAX_CHARS)
    row = con.execute("SELECT is_bot FROM profiles WHERE id = ?",
                      (user_id,)).fetchone()
    if not row or row["is_bot"]:
        return _err("shorts are for members, not automated accounts", 403)
    palette = safe_int(body.get("palette"), 0) % SHORTS_PALETTES
    audience = body.get("audience") or "public"
    if audience not in ("public", "connections", "onlyme"):
        audience = "public"

    # Deterministic scan; a flagged short is held, never silently published.
    scan = mod.scan_post(text)
    decision = scan["decision"]
    state, note = mod.state_and_note(decision)

    short_id = new_id()
    con.execute(
        "INSERT INTO shorts (id, author_id, text, palette, audience, "
        "moderation_state, moderation_note, views, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (short_id, user_id, text, palette, audience, state, note, 0, now_iso()),
    )
    if decision != "allow":
        case_id = mod.record_case(
            con, short_id, scan, decision,
            "queued" if decision == "hold" else "upheld", note)
        detail = ", ".join(s["label"] for s in scan["signals"]) or "none"
        mod.record_audit(con, case_id, "algorithm", "short_scan_" + decision,
                         detail)
    con.commit()

    short = con.execute("SELECT * FROM shorts WHERE id = ?",
                        (short_id,)).fetchone()
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    s = dict(short)
    s["like_count"] = 0
    return 200, {
        "short": _short_pub(s, profiles, user_id, set()),
        "decision": decision, "note": note,
        "signals": [s["label"] for s in scan["signals"]],
    }


def act_short_like(con, body, user_id):
    short_id = body.get("short_id")
    if not short_id:
        return _err("short_id required")
    if not con.execute("SELECT 1 FROM shorts WHERE id = ?",
                       (short_id,)).fetchone():
        return _err("short not found", 404)
    ex = con.execute("SELECT 1 FROM short_likes WHERE short_id = ? AND user_id = ?",
                     (short_id, user_id)).fetchone()
    if ex:
        con.execute("DELETE FROM short_likes WHERE short_id = ? AND user_id = ?",
                    (short_id, user_id))
        liked = False
    else:
        con.execute("INSERT INTO short_likes (short_id, user_id, created_at) "
                    "VALUES (?,?,?)", (short_id, user_id, now_iso()))
        liked = True
    con.commit()
    return _ok(liked=liked)


def act_short_view(con, body, user_id):
    """Count a view on a short the viewer is allowed to see."""
    short_id = body.get("short_id")
    row = con.execute("SELECT * FROM shorts WHERE id = ?",
                      (short_id or "",)).fetchone()
    if not row:
        return _err("short not found", 404)
    s = dict(row)
    if not can_view_short(s, user_id):
        return _err("short not found", 404)
    con.execute("UPDATE shorts SET views = views + 1 WHERE id = ?", (short_id,))
    con.commit()
    return _ok(views=s["views"] + 1)


def _short_comments_payload(con, short_id):
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM short_comments WHERE short_id = ? "
        "AND moderation_state = 'active' ORDER BY created_at ASC LIMIT 100",
        (short_id,)).fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    return [{
        "id": c["id"], "text": c["text"], "created_at": c["created_at"],
        "author": _mini_profile(profiles.get(c["author_id"])),
    } for c in rows]


def act_short_comments(con, body, user_id):
    """Read the moderated comments on one visible short."""
    short_id = str(body.get("short_id") or "")
    row = con.execute("SELECT * FROM shorts WHERE id = ?",
                      (short_id,)).fetchone()
    if not row:
        return _err("short not found", 404)
    s = dict(row)
    if not can_view_short(s, user_id):
        return _err("short not found", 404)
    comments = _short_comments_payload(con, short_id)
    return 200, {"comments": comments, "count": len(comments),
                 "moderated": True}


def act_short_comment(con, body, user_id):
    """Add a moderated comment to a short.

    The deterministic scanner runs before storage. Only an "allow" comment is
    visible immediately; held and removed comments stay out of the public
    payload and the author gets the same note a post author would get.
    """
    short_id = str(body.get("short_id") or "")
    text = str(body.get("text") or "").strip()
    if not short_id or not text:
        return _err("short_id and text required")
    if len(text) > SHORTS_MAX_COMMENT:
        return _err("comment too long (max %d characters)"
                    % SHORTS_MAX_COMMENT)
    row = con.execute("SELECT * FROM shorts WHERE id = ?",
                      (short_id,)).fetchone()
    if not row:
        return _err("short not found", 404)
    s = dict(row)
    if not can_view_short(s, user_id):
        return _err("short not found", 404)
    person = con.execute("SELECT is_bot FROM profiles WHERE id = ?",
                         (user_id,)).fetchone()
    if not person or person["is_bot"]:
        return _err("comments are for members, not automated accounts", 403)

    scan = mod.scan_post(text)
    decision = scan["decision"]
    state, note = mod.state_and_note(decision)
    comment_id = new_id()
    con.execute(
        "INSERT INTO short_comments (id, short_id, author_id, text, "
        "moderation_state, moderation_note, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (comment_id, short_id, user_id, text, state, note, now_iso()),
    )
    if decision != "allow":
        detail = ", ".join(sig["label"] for sig in scan["signals"]) or "none"
        mod.record_audit(con, None, "algorithm",
                         "short_comment_scan_" + decision, detail)
    con.commit()

    author = con.execute("SELECT * FROM profiles WHERE id = ?",
                         (user_id,)).fetchone()
    public = None
    if state == "active":
        public = {"id": comment_id, "text": text, "created_at": now_iso(),
                  "author": _mini_profile(dict(author)) if author else None}
    return _ok(comment=public, decision=decision, note=note,
               signals=[sig["label"] for sig in scan["signals"]])


ACTIONS = {
    "me": act_me, "feed": act_feed, "post": act_post, "like": act_like,
    "comment": act_comment, "bookmark": act_bookmark, "follow": act_follow,
    "communities": act_communities, "join": act_join, "community": act_community,
    "forum": act_forum, "thread": act_thread, "apirequest": act_apirequest,
    "knowledge": act_knowledge, "comments": act_comments, "report": act_report,
    "profile-update": act_profile_update, "myposts": act_myposts,
    "mycases": act_mycases, "appeal-file": act_appeal_file,
    "conversations": act_conversations, "messages": act_messages,
    "start-conversation": act_start_conversation,
    "send-message": act_send_message, "read-messages": act_read_messages,
    "events": act_events, "search": act_search, "person": act_person,
    "shorts": act_shorts, "short-post": act_short_post,
    "short-like": act_short_like, "short-view": act_short_view,
    "short-comments": act_short_comments, "short-comment": act_short_comment,
    "change-password": act_change_password, "sessions": act_sessions,
    "revoke-session": act_revoke_session, "export-data": act_export_data,
    "delete-account": act_delete_account,
}

def act_mod_apirequests(con, body, user_id, role, display_name):
    """List waitlist requests for moderators (inbox for API inquiries)."""
    rows = [dict(r) for r in con.execute(
        "SELECT id, email, use_case, plan, status, created_at FROM api_requests "
        "ORDER BY created_at DESC LIMIT 100").fetchall()]
    return 200, {"requests": rows}


def act_mod_apirequest_reply(con, body, user_id, role, display_name):
    """Mark a waitlist request replied (the reply itself goes by email)."""
    rid = body.get("id")
    row = con.execute("SELECT id, email FROM api_requests WHERE id = ?",
                      (rid,)).fetchone()
    if not row:
        return _err("request not found", 404)
    con.execute("UPDATE api_requests SET status = 'replied' WHERE id = ?",
                (rid,))
    mod.record_audit(con, rid, role + ":" + (display_name or "mod"),
                     "api_request_replied", row["email"])
    con.commit()
    return _ok(email=row["email"])


MOD_ACTIONS = {
    "queue": act_queue, "decide": act_decide, "appeals": act_appeals,
    "appeal-decide": act_appeal_decide, "audit": act_audit,
    "apirequests": act_mod_apirequests,
    "apirequest-reply": act_mod_apirequest_reply,
}


# ---------------- public API v1 (free, waitlisted, read-only) ----------------
# Keys are stored only as SHA-256 hashes. This surface returns active, public
# content only: never private, held, restricted, or removed rows. The API is
# completely free; access is waitlisted and keys are issued by hand.

def validate_key(con, token):
    """Resolve an API key without storing the plaintext anywhere."""
    token = str(token or "").strip()
    if not token or len(token) > 200:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = con.execute("SELECT * FROM api_keys WHERE key_hash = ? AND active = 1",
                      (digest,)).fetchone()
    return dict(row) if row else None


def touch_key(con, key_id):
    """Record a successful use without storing anything sensitive."""
    con.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                (now_iso(), key_id))
    con.commit()


# ---------------- ingest (write-only curated-content pipeline) ----------------
INGEST_ACCOUNT_ID = "zz-curated-feed"
INGEST_USERNAME = "curated"
INGEST_MAX_ITEMS = 50


def ensure_ingest_account(con):
    """Create the Curated Feed account once. Its password is unloginable."""
    if con.execute("SELECT 1 FROM profiles WHERE id = ?",
                   (INGEST_ACCOUNT_ID,)).fetchone():
        return INGEST_ACCOUNT_ID
    created = now_iso()
    con.execute(
        "INSERT INTO users (id, email, password_hash, created_at) "
        "VALUES (?,?,?,?) ON CONFLICT DO NOTHING",
        (INGEST_ACCOUNT_ID, "curated@sakinah.invalid",
         "!service-account-no-login!", created))
    con.execute(
        "INSERT INTO profiles (id, username, display_name, bio, "
        "interests, avatar_color, default_audience, role, is_bot, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,0,?) ON CONFLICT DO NOTHING",
        (INGEST_ACCOUNT_ID, INGEST_USERNAME, "Curated Feed",
         "Useful public posts and videos collected from across the web, "
         "attributed to their original authors and moderated like "
         "everything else.",
         '["knowledge"]', "#5b4a8a", "public", "member", created))
    con.commit()
    return INGEST_ACCOUNT_ID


def validate_ingest_key(con, token):
    """Resolve an ingest key without storing the plaintext anywhere."""
    token = str(token or "").strip()
    if not token or len(token) > 200:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    row = con.execute("SELECT * FROM ingest_keys WHERE key_hash = ? AND active = 1",
                      (digest,)).fetchone()
    return dict(row) if row else None


def touch_ingest_key(con, key_id):
    con.execute("UPDATE ingest_keys SET last_used_at = ? WHERE id = ?",
                (now_iso(), key_id))
    con.commit()


def _ingest_community(con, raw):
    name = str(raw.get("community") or "").strip()[:120]
    if not name:
        return None
    row = con.execute("SELECT id FROM communities WHERE name = ?",
                      (name,)).fetchone()
    return row["id"] if row else None


def ingest_items(con, body, key_row=None):
    """Bulk-ingest curated items as Curated Feed posts and shorts.

    Item shape: {id (external, for dedupe), origin_platform,
    kind ('post'|'video'|'short'), title, body, media_url, author_name,
    community (optional community name)}. The deterministic moderation scan
    runs first (severe-harm detectors; tone grading is expected upstream in
    the curator that produced the batch); held/restricted rows are stored
    but never distributed. Returns counts: accepted (active), held
    (stored, not active), duplicates (external id already ingested), and
    per-item errors.
    """
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or not items:
        return _err("items (non-empty array) required")
    if len(items) > INGEST_MAX_ITEMS:
        return _err("too many items (max %d per request)" % INGEST_MAX_ITEMS)
    uid = ensure_ingest_account(con)
    accepted = held = duplicates = 0
    errors = []
    for raw in items:
        if not isinstance(raw, dict):
            errors.append("item is not an object")
            continue
        ext = str(raw.get("id") or raw.get("external_id") or "").strip()[:160]
        platform = str(raw.get("origin_platform") or "web").strip()[:24] or "web"
        kind = str(raw.get("kind") or "").lower()
        if kind not in ("post", "video", "short"):
            kind = "video" if str(raw.get("media_type") or "").lower() == "video" else "post"
        title = str(raw.get("title") or "").strip()[:300]
        text_body = str(raw.get("body") or "").strip()[:4000]
        media_url = (str(raw.get("media_url") or "").strip()[:500]
                     if kind == "video" else "")
        author = str(raw.get("author_name") or "").strip()[:80]
        text = (title + "\n\n" + text_body).strip() if title else text_body
        if not text:
            errors.append("empty item text")
            continue
        if platform and author:
            footer = "\n\nSource: %s · %s" % (platform, author)
        elif platform:
            footer = "\n\nSource: %s" % platform
        else:
            footer = ""
        text = (text + footer)[:SHORTS_MAX_CHARS] if kind == "short" else text + footer
        if ext and con.execute(
                "SELECT 1 FROM ingest_items WHERE external_id = ?",
                (ext,)).fetchone():
            duplicates += 1
            continue
        scan = mod.scan_post(text)
        decision = scan["decision"]
        state, note = mod.state_and_note(decision)
        ref_id = new_id()
        if kind == "short":
            palette = (int(hashlib.sha1((ext or text).encode()).hexdigest()[:8], 16)
                       % SHORTS_PALETTES)
            con.execute(
                "INSERT INTO shorts (id, author_id, text, palette, audience, "
                "moderation_state, moderation_note, views, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (ref_id, uid, text, palette, "public", state, note, 0, now_iso()))
        else:
            con.execute(
                "INSERT INTO posts (id, author_id, type, text, audience, "
                "custom_to, recommend, media_url, community_id, "
                "moderation_state, moderation_note, ai_review, ai_models, "
                "ai_rationale, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ref_id, uid, "video" if kind == "video" else "post", text,
                 "public", "[]", 1, media_url, _ingest_community(con, raw),
                 state, note, "", "", "", now_iso()))
        if decision != "allow":
            case_id = mod.record_case(
                con, ref_id, scan, decision,
                "queued" if decision == "hold" else "upheld", note)
            detail = ", ".join(s["label"] for s in scan["signals"]) or "none"
            mod.record_audit(con, case_id, "ingest", "scan_" + decision, detail)
        if ext:
            con.execute(
                "INSERT INTO ingest_items (external_id, "
                "origin_platform, kind, ref_id, created_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT DO NOTHING",
                (ext, platform, kind, ref_id, now_iso()))
        if state == "active":
            accepted += 1
        else:
            held += 1
    con.commit()
    return _ok(accepted=accepted, held=held, duplicates=duplicates,
               errors=errors[:10], received=len(items))


def _v1_author(profiles, author_id):
    a = profiles.get(author_id)
    if not a:
        return None
    return {"id": a["id"], "username": a["username"],
            "display_name": a["display_name"],
            "avatar_color": a["avatar_color"],
            "is_bot": bool(a.get("is_bot"))}


def _v1_community(communities, community_id):
    c = communities.get(community_id) if community_id else None
    return ({"id": c["id"], "name": c["name"], "icon": c["icon"]} if c else None)


def _v1_meta(items, limit, offset):
    page = items[offset:offset + limit]
    return {"count": len(page), "limit": limit, "offset": offset,
            "next_offset": offset + len(page),
            "has_more": offset + len(page) < len(items)}


def _v1_public_posts(con):
    """All active public posts in public communities, newest first."""
    posts, profiles, communities = load_posts(con, limit=2000)
    visible = []
    for p in posts:
        if p["moderation_state"] != "active" or p["audience"] != "public":
            continue
        if p["community_id"]:
            c = communities.get(p["community_id"]) or {}
            if c.get("visibility") != "public":
                continue
        visible.append(p)
    return visible, profiles, communities


def _v1_post(p, profiles, communities):
    return {
        "id": p["id"], "text": p["text"], "created_at": p["created_at"],
        "author": _v1_author(profiles, p["author_id"]),
        "community": _v1_community(communities, p["community_id"]),
        "stats": {"likes": p["like_count"], "comments": p["comment_count"],
                  "bookmarks": p["bookmark_count"]},
    }


def v1_feed(con, limit=20, offset=0):
    """Active, public, recommendation-enabled posts. No private fields."""
    salah.ensure(con)
    posts, profiles, communities = _v1_public_posts(con)
    feed = [p for p in posts if p["recommend"]]
    data = [_v1_post(p, profiles, communities)
            for p in feed[offset:offset + limit]]
    return {"version": "v1", "data": data,
            "meta": _v1_meta(feed, limit, offset),
            "salah": salah_reminders()}


def v1_forum(con, limit=30, offset=0):
    """Active public community threads, newest activity first."""
    posts, profiles, communities = _v1_public_posts(con)
    threads = []
    for p in posts:
        if not p["community_id"]:
            continue
        title, excerpt = _thread_summary(p["text"])
        threads.append({
            "id": p["id"], "title": title, "excerpt": excerpt,
            "created_at": p["created_at"],
            "last_activity": max(p["created_at"], p["last_comment_at"] or ""),
            "author": _v1_author(profiles, p["author_id"]),
            "community": _v1_community(communities, p["community_id"]),
            "replies": p["comment_count"],
        })
    threads.sort(key=lambda t: (t["last_activity"], t["created_at"], t["id"]),
                 reverse=True)
    return {"version": "v1", "data": threads[offset:offset + limit],
            "meta": _v1_meta(threads, limit, offset)}


def v1_thread(con, post_id):
    """One active public thread with its public replies, or None."""
    row = con.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
    if not row:
        return None
    p = dict(row)
    if p["moderation_state"] != "active" or p["audience"] != "public":
        return None
    p.update({
        "like_count": con.execute(
            "SELECT COUNT(*) AS n FROM likes WHERE post_id = ?",
            (post_id,)).fetchone()["n"],
        "comment_count": con.execute(
            "SELECT COUNT(*) AS n FROM comments WHERE post_id = ?",
            (post_id,)).fetchone()["n"],
        "bookmark_count": con.execute(
            "SELECT COUNT(*) AS n FROM bookmarks WHERE post_id = ?",
            (post_id,)).fetchone()["n"],
    })
    author = con.execute("SELECT * FROM profiles WHERE id = ?",
                         (p["author_id"],)).fetchone()
    community = None
    if p["community_id"]:
        community = con.execute("SELECT * FROM communities WHERE id = ?",
                                (p["community_id"],)).fetchone()
    profiles = {author["id"]: dict(author)} if author else {}
    communities = {community["id"]: dict(community)} if community else {}
    payload = _v1_post(p, profiles, communities)
    title, excerpt = _thread_summary(p["text"])
    payload["title"] = title
    payload["excerpt"] = excerpt
    return {"version": "v1",
            "data": {"post": payload,
                     "comments": _comments_payload(con, post_id)}}


def v1_communities(con, limit=100, offset=0):
    """Public community directory with member counts."""
    members = {r["community_id"]: r["n"] for r in con.execute(
        "SELECT community_id, COUNT(*) AS n FROM community_members "
        "GROUP BY community_id").fetchall()}
    cats = []
    for row in con.execute("SELECT * FROM communities ORDER BY name").fetchall():
        c = dict(row)
        if c["visibility"] != "public":
            continue
        cats.append({
            "id": c["id"], "name": c["name"], "icon": c["icon"],
            "description": c["description"], "visibility": c["visibility"],
            "members": members.get(c["id"], 0),
        })
    return {"version": "v1", "data": cats[offset:offset + limit],
            "meta": _v1_meta(cats, limit, offset)}


def v1_community(con, community_id):
    """One public community with its member count, or None."""
    row = con.execute("SELECT * FROM communities WHERE id = ?",
                      (community_id,)).fetchone()
    if not row:
        return None
    c = dict(row)
    if c["visibility"] != "public":
        return None
    members = con.execute("SELECT COUNT(*) AS n FROM community_members "
                          "WHERE community_id = ?",
                          (community_id,)).fetchone()["n"]
    return {"version": "v1", "data": {
        "id": c["id"], "name": c["name"], "icon": c["icon"],
        "description": c["description"], "visibility": c["visibility"],
        "members": members,
    }}


def v1_profile(con, user_id=None, username=None):
    """One public profile summary, by id or username, or None."""
    if user_id:
        row = con.execute("SELECT * FROM profiles WHERE id = ?",
                          (user_id,)).fetchone()
    elif username:
        row = con.execute("SELECT * FROM profiles WHERE username = ?",
                          (username,)).fetchone()
    else:
        return None
    if not row:
        return None
    r = dict(row)
    post_count = con.execute(
        "SELECT COUNT(*) AS n FROM posts WHERE author_id = ? "
        "AND moderation_state = 'active' AND audience = 'public'",
        (r["id"],)).fetchone()["n"]
    return {"version": "v1", "data": {
        "id": r["id"], "username": r["username"],
        "display_name": r["display_name"], "bio": r["bio"],
        "interests": jlist(r["interests"]),
        "avatar_color": r["avatar_color"], "is_bot": bool(r.get("is_bot")),
        "created_at": r["created_at"], "public_posts": post_count,
    }}


def v1_shorts(con, limit=20, offset=0):
    """Active public shorts, newest first. Read-only."""
    rows = [dict(r) for r in con.execute(
        "SELECT s.*, COALESCE(l.n, 0) AS like_count, "
        "  COALESCE(c.n, 0) AS comment_count FROM shorts s "
        "LEFT JOIN (SELECT short_id, COUNT(*) AS n FROM short_likes "
        "GROUP BY short_id) l ON l.short_id = s.id "
        "LEFT JOIN (SELECT short_id, COUNT(*) AS n FROM short_comments "
        "           WHERE moderation_state = 'active' GROUP BY short_id) c "
        "  ON c.short_id = s.id "
        "WHERE s.moderation_state = 'active' AND s.audience = 'public' "
        "ORDER BY s.created_at DESC").fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    data = [{
        "id": s["id"], "text": s["text"], "palette": s["palette"],
        "views": s["views"], "created_at": s["created_at"],
        "author": _v1_author(profiles, s["author_id"]),
        "likes": s["like_count"], "comments": s["comment_count"],
    } for s in rows[offset:offset + limit]]
    return {"version": "v1", "data": data,
            "meta": _v1_meta(rows, limit, offset)}
