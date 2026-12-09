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

import json
import re
from datetime import datetime, timezone

import ai
import moderation as mod
from db import jlist, new_id, now_iso

PUBLIC_ACTIONS = {"feed", "communities", "community", "knowledge", "events", "comments"}
MOD_ROLES = ("moderator", "admin")

_URGENT = re.compile(r"must share|shocking|before.*deleted|urgent", re.I)


def _err(message, code=400):
    return code, {"error": message}


def _ok(**extra):
    return 200, dict({"ok": True}, **extra)


# ---------------- row helpers ----------------
def _mini_profile(r):
    if not r:
        return None
    return {"id": r["id"], "username": r["username"], "display_name": r["display_name"],
            "avatar_color": r["avatar_color"]}


def _pub(post, profiles, communities, viewer_id, viewer_likes, viewer_bookmarks):
    author = profiles.get(post["author_id"])
    community = communities.get(post["community_id"]) if post["community_id"] else None
    return {
        "id": post["id"], "type": post["type"], "text": post["text"],
        "audience": post["audience"], "recommend": bool(post["recommend"]),
        "moderation_state": post["moderation_state"],
        "moderation_note": post["moderation_note"], "created_at": post["created_at"],
        "author": _mini_profile(author),
        "community": ({"id": community["id"], "name": community["name"],
                       "icon": community["icon"]} if community else None),
        "likes": post["like_count"], "comments": post["comment_count"],
        "bookmarks": post["bookmark_count"],
        "liked_by_me": post["id"] in viewer_likes,
        "bookmarked_by_me": post["id"] in viewer_bookmarks,
    }


# ---------------- feed math (docs/ALGORITHM.md Part B/C) ----------------
def load_posts(con):
    """Latest 200 posts with counts, author, and community attached."""
    posts = [dict(r) for r in con.execute(
        "SELECT * FROM posts ORDER BY created_at DESC LIMIT 200").fetchall()]
    profiles = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM profiles").fetchall()}
    communities = {r["id"]: dict(r) for r in con.execute(
        "SELECT * FROM communities").fetchall()}
    for p in posts:
        p["like_count"] = con.execute(
            "SELECT COUNT(*) AS n FROM likes WHERE post_id = ?", (p["id"],)).fetchone()["n"]
        p["comment_count"] = con.execute(
            "SELECT COUNT(*) AS n FROM comments WHERE post_id = ?", (p["id"],)).fetchone()["n"]
        p["bookmark_count"] = con.execute(
            "SELECT COUNT(*) AS n FROM bookmarks WHERE post_id = ?", (p["id"],)).fetchone()["n"]
    return posts, profiles, communities


def graph_of(con, viewer_id):
    """Viewer's connections, follows, community memberships, and interests."""
    if not viewer_id:
        return {"conn": set(), "fol": set(), "mem": set(), "vi": []}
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
    return {"conn": conn, "fol": fol, "mem": mem, "vi": vi}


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
    score = 0.0
    why = []
    if p["author_id"] == viewer_id:
        score += 6
        why.append("Your own post")
    overlap = [i for i in jlist(interests_by_author.get(p["author_id"], "[]"))
               if i in g["vi"]]
    if overlap:
        score += 6 * min(len(overlap), 3)
        why.append("Shared interests (%d)" % len(overlap))
    if p["author_id"] in g["conn"]:
        score += 14
        why.append("Approved connection")
    if p["author_id"] in g["fol"]:
        score += 9
        why.append("Account you follow")
    if p["community_id"] and p["community_id"] in g["mem"]:
        score += 8
        why.append("Community you joined")
    if p["community_id"] and p["community_id"] not in g["mem"]:
        score += 5
        why.append("Community content — mixed in by design")
    try:
        created = datetime.fromisoformat(p["created_at"])
        hours = (datetime.now(timezone.utc) - created).total_seconds() / 3600.0
    except ValueError:
        hours = 0
    score += max(0.0, 10 - hours * 0.4)
    if p["like_count"] > 0:
        score += min(5, p["like_count"])
        why.append("Positive feedback from others")
    if p["comment_count"] > 0:
        score += 3
        why.append("Active discussion")
    if _URGENT.search(p["text"].lower()):
        score -= 12
        why.append("Demoted: urgency language")
    return round(score, 2), why


def feed_for(con, mode, viewer_id):
    posts, profiles, communities = load_posts(con)
    interests = {pid: profiles[pid]["interests"] for pid in profiles}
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
        pool.sort(key=lambda p: p["like_count"] + p["comment_count"] * 2, reverse=True)
        out = [pub(p) for p in pool]
    elif mode == "branchout":
        pool = [p for p in eligible if p["moderation_state"] == "active"
                and bool(p["recommend"]) and p["audience"] == "public"
                and p["author_id"] != viewer_id and p["author_id"] not in g["conn"]
                and p["author_id"] not in g["fol"]
                and not (p["community_id"] and p["community_id"] in g["mem"])]
        scored = [(p, score_post(p, viewer_id, g, interests)) for p in pool]
        scored.sort(key=lambda ps: ps[1][0], reverse=True)
        out = [pub(p, s) for p, s in scored]
    else:  # foryou
        pool = [p for p in eligible if p["moderation_state"] == "active"
                and recommendable(p)]
        scored = [(p, score_post(p, viewer_id, g, interests)) for p in pool]
        scored.sort(key=lambda ps: ps[1][0], reverse=True)
        out = [pub(p, s) for p, s in scored]
    return out[:60]


# ---------------- actions ----------------
def handle(action, body, user_id, con):
    """Dispatch one API action. Returns (status, json)."""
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
        "avatar_color": r["avatar_color"], "role": r["role"],
        "created_at": r["created_at"],
    }


def act_feed(con, body, user_id):
    mode = str(body.get("mode") or "foryou")
    all_posts = feed_for(con, mode, user_id)
    offset = max(0, safe_int(body.get("offset") or 0))
    limit = min(30, max(1, safe_int(body.get("limit") or 8, 8)))
    page = all_posts[offset:offset + limit]
    return 200, {
        "posts": page, "total": len(all_posts), "offset": offset,
        "next_offset": offset + len(page),
        "has_more": offset + len(page) < len(all_posts),
    }


def act_post(con, body, user_id):
    text = str(body.get("text") or "").strip()
    if not text:
        return _err("empty post")
    if len(text) > 4000:
        return _err("post too long (max 4000 characters)")
    audience = body.get("audience") or "public"
    if audience not in ("public", "connections", "custom", "onlyme"):
        audience = "public"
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
    posts = [p for p in feed_for(con, "latest", user_id)
             if p.get("community") and p["community"]["id"] == cid]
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


def act_comments(con, body, user_id):
    post_id = body.get("post_id")
    p = visible_post(con, post_id, user_id)
    if not p:
        # one uniform answer: never reveal whether a hidden post exists
        return _err("post not found", 404)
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
    return 200, {"comments": out}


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
    if not fields:
        return _err("nothing to update")
    sets = ", ".join(k + " = ?" for k in fields)
    con.execute("UPDATE profiles SET %s WHERE id = ?" % sets,
                tuple(fields.values()) + (user_id,))
    con.commit()
    row = con.execute("SELECT * FROM profiles WHERE id = ?", (user_id,)).fetchone()
    return _ok(profile=_full_profile(dict(row)))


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
            author = con.execute("SELECT display_name, username FROM profiles "
                                 "WHERE id = ?", (post["author_id"],)).fetchone()
            c["posts"] = {
                "id": post["id"], "text": post["text"],
                "author_id": post["author_id"],
                "moderation_state": post["moderation_state"],
                "created_at": post["created_at"],
                "profiles": {"display_name": author["display_name"],
                             "username": author["username"]} if author else None,
            }
        else:
            c["posts"] = None
        out.append(c)
    return 200, {"cases": out}


def act_decide(con, body, user_id, role, display_name):
    # outcomes: uphold | educate | dismiss (tazkirah-first: educate is the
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
        "Education note sent (tazkirah). Content kept." if outcome == "educate"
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
                prow = con.execute("SELECT p.display_name FROM profiles p "
                                   "JOIN posts po ON po.author_id = p.id "
                                   "WHERE po.id = ?", (case["post_id"],)).fetchone()
                author = {"display_name": prow["display_name"]} if prow else None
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
                        ("Appeal upheld — action reversed. Jazakallahu khayran "
                         "for the appeal.", case["post_id"]))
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


ACTIONS = {
    "me": act_me, "feed": act_feed, "post": act_post, "like": act_like,
    "comment": act_comment, "bookmark": act_bookmark, "follow": act_follow,
    "communities": act_communities, "join": act_join, "community": act_community,
    "knowledge": act_knowledge, "comments": act_comments, "report": act_report,
    "profile-update": act_profile_update, "myposts": act_myposts,
    "mycases": act_mycases, "appeal-file": act_appeal_file,
    "conversations": act_conversations, "messages": act_messages,
    "start-conversation": act_start_conversation,
    "send-message": act_send_message, "read-messages": act_read_messages,
    "events": act_events,
}

MOD_ACTIONS = {
    "queue": act_queue, "decide": act_decide, "appeals": act_appeals,
    "appeal-decide": act_appeal_decide, "audit": act_audit,
}
