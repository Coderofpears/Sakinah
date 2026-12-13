#!/usr/bin/env python3
"""Sakinah Pi server — the whole product, on one Raspberry Pi.

Stdlib only (Python 3.13, no pip packages — the Pi has tight disk/RAM).
No Supabase: the database is local SQLite, auth is local sessions, and the
AI moderation runs here against OpenRouter free models.

Routes:
  GET  /                 -> www/index.html (+ other static assets from www/)
  GET  /ai/status        -> AI service health (never exposes the key)
  POST /ai/decide        -> live draft moderation check (fail-safe: hold)
  POST /ai/knowledge     -> semantic knowledge matching
  POST /api/login        -> {token, user}
  POST /api/signup       -> creates account, auto-logs in
  POST /api/logout       -> revokes the session
  POST /api/<action>     -> every app action (feed, post, communities, ...)
  POST /api/mod/<action> -> moderator/admin actions

The OpenRouter API key is read from secrets/openrouter_key.txt (chmod 600)
or the OPENROUTER_API_KEY environment variable. It is NEVER sent to browsers.
"""

import json
import os
import re
import threading
import time
import urllib.error
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import ai
import api
import auth
import db
import salah
import seed

HERE = os.path.dirname(os.path.abspath(__file__))
WWW = os.path.join(HERE, "www")
PORT = int(os.environ.get("PORT", "8080"))

RATE_LIMIT = int(os.environ.get("SAKINAH_RATE_LIMIT", "120"))  # per window
RATE_WINDOW = 60.0
AI_RATE_LIMIT = int(os.environ.get("SAKINAH_AI_RATE_LIMIT", "40"))
MAX_BODY = 64 * 1024
EMAIL_RE = re.compile(r"^\S+@\S+\.\S+$")
# Constant-time login for unknown emails (prevents timing-based enumeration).
DUMMY_HASH = auth.hash_password("sakinah-timing-equalizer")
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; font-src 'self'; base-uri 'none'; "
       "frame-src 'self' https://www.youtube-nocookie.com; "
       "form-action 'self'; frame-ancestors 'none'")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

_mime = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}

_lock = threading.Lock()
_hits = {}  # (bucket, ip) -> deque of timestamps


def rate_ok(bucket, ip, limit):
    now = time.time()
    key = (bucket, ip)
    with _lock:
        q = _hits.setdefault(key, deque())
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        # bound memory if a scan rotates through many source addresses
        if len(_hits) > 20000:
            for k in [k for k, dq in _hits.items()
                      if not dq or now - dq[-1] > RATE_WINDOW]:
                _hits.pop(k, None)
        return True


class Handler(BaseHTTPRequestHandler):
    server_version = "Sakinah/3.1"

    # ---- helpers ----
    def _send(self, code, body=b"", ctype="application/json", extra=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": ctype, "Content-Length": str(len(body))}
        headers.update(SECURITY_HEADERS)
        headers.update(extra or {})
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _cors(self):
        """Same-origin only: the app is served from this server.

        (No wildcard CORS: the browser never needs cross-origin access, and a
        wildcard would let other sites probe the API or burn AI quota.)
        """
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if origin and host and urlparse(origin).netloc == host:
            return {
                "Access-Control-Allow-Origin": origin,
                "Vary": "Origin",
                "Access-Control-Allow-Headers": "authorization, content-type",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            }
        return {}

    def _bearer(self):
        h = self.headers.get("Authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else ""

    def _api_key(self):
        return (self.headers.get("X-API-Key", "").strip()
                or self._bearer())

    def _client_ip(self):
        peer = self.client_address[0]
        # Proxy headers are trusted only when the request really came through
        # the local cloudflared tunnel (loopback). Spoofing CF-Connecting-IP
        # over the LAN cannot poison rate-limit buckets.
        if peer in ("127.0.0.1", "::1"):
            return (self.headers.get("CF-Connecting-IP")
                    or self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                    or peer)
        return peer

    def _json_body(self):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except (TypeError, ValueError):
            return None
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            return body if isinstance(body, dict) else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    def _session(self):
        """Resolve the bearer token to (user_id, role) or None."""
        token = self._bearer()
        if not token:
            return None
        con = db.connect()
        try:
            return auth.user_for_token(con, token)
        finally:
            con.close()

    def log_message(self, fmt, *args):  # quiet: systemd journal captures access lines
        pass

    # ---- GET ----
    def do_GET(self):
        try:
            self._get()
        except Exception as e:
            print("request failed: %s" % e, flush=True)
            try:
                self._send(500, {"error": "server error"})
            except Exception:
                pass

    def _get(self):
        path = urlparse(self.path).path
        if path == "/ai/status":
            return self._send(200, {
                "ok": True,
                "service": "sakinah-ai",
                "key_configured": bool(ai.OR_KEY),
                "models": ai.MODELS,
                "decider_model": ai.MODELS[0],
                "provider": "openrouter",
                "on_pi": True,
            }, extra=self._cors())
        if path.startswith("/ai/"):
            return self._send(404, {"error": "not found"}, extra=self._cors())
        if path == "/api/ingest/health":
            return self._send(200, {
                "ok": True, "service": "sakinah-ingest",
                "endpoint": "POST /api/ingest/items",
                "auth": "Authorization: Bearer <ingest-key> or X-API-Key",
                "max_items_per_request": api.INGEST_MAX_ITEMS,
            }, extra={"Cache-Control": "no-store"})
        if path == "/api/v1" or path.startswith("/api/v1/"):
            return self._v1(path)
        if path.startswith("/api/"):
            return self._send(405, {"error": "use POST"}, extra=self._cors())
        if path.startswith("/media/"):
            return self._media(path[len("/media/"):])
        return self._static(path)

    def do_OPTIONS(self):
        self._send(204, b"", extra=self._cors())

    def do_HEAD(self):
        # Same semantics as GET, headers only (the body is suppressed in _send).
        self.do_GET()

    def _media(self, name):
        """Serve generated clips from the SD-card media dir (fallback www/media)."""
        import posixpath
        safe = posixpath.basename(name)
        if not safe or safe != name:
            return self._send(404, {"error": "not found"}, ctype="text/plain")
        ext = os.path.splitext(safe)[1].lower()
        if ext not in (".mp4", ".webm"):
            return self._send(404, {"error": "not found"}, ctype="text/plain")
        for base in (os.environ.get("SAKINAH_MEDIA_DIR", "/mnt/sdcard/media"),
                     os.path.join(WWW, "media")):
            full = os.path.join(base, safe)
            if os.path.isfile(full):
                try:
                    with open(full, "rb") as f:
                        data = f.read()
                except OSError:
                    return self._send(500, {"error": "read failed"})
                return self._send(200, data,
                                  ctype=_mime.get(ext, "video/mp4"),
                                  extra={"Cache-Control": "public, max-age=86400"})
        return self._send(404, {"error": "not found"}, ctype="text/plain")

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        full = os.path.realpath(os.path.join(WWW, path.lstrip("/")))
        root = os.path.realpath(WWW)
        if not full.startswith(root + os.sep) and full != root:
            return self._send(403, {"error": "forbidden"})
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        if not os.path.isfile(full):
            return self._send(404, {"error": "not found"}, ctype="text/plain")
        ext = os.path.splitext(full)[1].lower()
        ctype = _mime.get(ext, "application/octet-stream")
        try:
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            return self._send(500, {"error": "read failed"})
        cache = ("no-cache, no-transform" if ext in (".html",)
                 else "public, max-age=300")
        extra = {"Cache-Control": cache}
        if ext == ".html":
            extra["Content-Security-Policy"] = CSP
        self._send(200, data, ctype=ctype, extra=extra)

    # ---- POST ----
    def do_POST(self):
        try:
            self._post()
        except Exception as e:  # last-resort guard: never drop a request silently
            print("request failed: %s" % e, flush=True)
            try:
                self._send(500, {"error": "server error"})
            except Exception:
                pass

    def _post(self):
        path = urlparse(self.path).path
        ip = self._client_ip()

        if path == "/ai/decide":
            return self._ai_decide(ip)
        if path == "/ai/knowledge":
            return self._ai_knowledge(ip)

        if path == "/api/login":
            return self._login(ip)
        if path == "/api/signup":
            return self._signup(ip)
        if path == "/api/logout":
            return self._logout(ip)

        if path == "/api/ingest/items":
            return self._ingest_items(ip)
        if path.startswith("/api/mod/"):
            return self._mod_action(path[len("/api/mod/"):], ip)
        if path.startswith("/api/v1"):
            return self._send(405, {"error": "use GET"})
        if path.startswith("/api/"):
            return self._api_action(path[len("/api/"):], ip)
        return self._send(404, {"error": "not found"})

    # ---- auth endpoints ----
    def _login(self, ip):
        if not rate_ok("login", ip, 20):
            return self._send(429, {"error": "too many attempts — please wait"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "bad request body"})
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        if not email or not password:
            return self._send(400, {"error": "email and password required"})
        con = db.connect()
        try:
            row = con.execute("SELECT * FROM users WHERE email = ?",
                              (email,)).fetchone()
            if not row:
                auth.verify_password(password, DUMMY_HASH)  # equalize timing
                return self._send(401, {"error": "invalid email or password"})
            if not auth.verify_password(password, row["password_hash"]):
                return self._send(401, {"error": "invalid email or password"})
            token = auth.new_token(con, row["id"])
            con.commit()
            return self._send(200, {"token": token,
                                    "user": {"id": row["id"], "email": row["email"]}})
        finally:
            con.close()

    def _signup(self, ip):
        if not rate_ok("signup", ip, 10):
            return self._send(429, {"error": "too many signups — please wait"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "bad request body"})
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        if not EMAIL_RE.match(email):
            return self._send(400, {"error": "enter a valid email address"})
        if len(password) < 8:
            return self._send(400, {"error": "password must be at least 8 characters"})
        username = str(body.get("username") or "").strip()
        if not username:
            username = email.split("@")[0]
        username = re.sub(r"[^a-zA-Z0-9_]", "", username)[:24] or "member"
        display_name = (str(body.get("display_name") or "").strip()[:60]
                        or username)
        avatar_color = str(body.get("avatar_color") or "")
        if not re.match(r"^#[0-9a-fA-F]{6}$", avatar_color):
            avatar_color = "#14532d"
        interests = body.get("interests")
        if not isinstance(interests, list):
            interests = []
        interests = [str(x).strip()[:30] for x in interests if str(x).strip()][:12]
        con = db.connect()
        try:
            if con.execute("SELECT 1 FROM users WHERE email = ?",
                           (email,)).fetchone():
                return self._send(409, {"error": "that email already has an account"})
            if con.execute("SELECT 1 FROM profiles WHERE username = ?",
                           (username,)).fetchone():
                base = username
                n = 1
                while con.execute("SELECT 1 FROM profiles WHERE username = ?",
                                  (username,)).fetchone():
                    username = (base[:20] + str(n))[:24]
                    n += 1
            uid = db.new_id()
            con.execute("INSERT INTO users (id, email, password_hash, created_at) "
                        "VALUES (?,?,?,?)",
                        (uid, email, auth.hash_password(password), db.now_iso()))
            con.execute("INSERT INTO profiles (id, username, display_name, bio, "
                        "interests, avatar_color, role, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (uid, username, display_name,
                         str(body.get("bio") or "")[:280], db.jdump(interests),
                         avatar_color, "member", db.now_iso()))
            token = auth.new_token(con, uid)
            con.commit()
            return self._send(200, {"token": token,
                                    "user": {"id": uid, "email": email}})
        except Exception as e:
            print("signup failed:", e, flush=True)
            return self._send(400, {"error": "could not create the account — "
                                             "try a different email or username"})
        finally:
            con.close()

    def _logout(self, ip):
        token = self._bearer()
        if token:
            con = db.connect()
            try:
                auth.revoke(con, token)
            finally:
                con.close()
        return self._send(200, {"ok": True})

    # ---- app API ----
    def _api_action(self, action, ip):
        if not action or not rate_ok("api", ip, RATE_LIMIT):
            return self._send(429, {"error": "rate limit exceeded — please slow down"})
        if action == "apirequest" and not rate_ok("apirequest", ip, 6):
            return self._send(429, {"error": "too many requests — please wait"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "invalid JSON"})
        sess = self._session()
        user_id = sess[0] if sess else None
        if not user_id and action not in api.PUBLIC_ACTIONS:
            return self._send(401, {"error": "auth required"})
        token = self._bearer()
        th = auth.token_hash(token) if token else None
        con = db.connect()
        try:
            code, payload = api.handle(action, body, user_id, con, token_hash=th)
            return self._send(code, payload)
        finally:
            con.close()

    def _mod_action(self, action, ip):
        if not action or not rate_ok("api", ip, RATE_LIMIT):
            return self._send(429, {"error": "rate limit exceeded — please slow down"})
        sess = self._session()
        if not sess:
            return self._send(401, {"error": "auth required"})
        user_id, role = sess
        if role not in api.MOD_ROLES:
            return self._send(403, {"error": "moderator role required"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "invalid JSON"})
        con = db.connect()
        try:
            display_name = con.execute(
                "SELECT display_name FROM profiles WHERE id = ?",
                (user_id,)).fetchone()
            code, payload = api.handle_mod(
                action, body, user_id, role,
                display_name["display_name"] if display_name else "mod", con)
            return self._send(code, payload)
        finally:
            con.close()

    # ---- ingest (write-only, dedicated ingest keys) ----
    def _ingest_items(self, ip):
        if not rate_ok("ingest", ip, 60):
            return self._send(429, {"error": "rate limit exceeded — please slow down"},
                              extra={"Cache-Control": "no-store"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "invalid JSON"},
                              extra={"Cache-Control": "no-store"})
        con = db.connect()
        try:
            key = api.validate_ingest_key(con, self._api_key())
            if not key:
                return self._send(401, {"error": "invalid or inactive ingest key"},
                                  extra={"Cache-Control": "no-store"})
            code, payload = api.ingest_items(con, body, key)
            api.touch_ingest_key(con, key["id"])
            return self._send(code, payload,
                              extra={"Cache-Control": "no-store"})
        finally:
            con.close()

    # ---- public API v1 (early access, read-only) ----
    def _v1(self, path):
        # The public developer API was retired in v4.5.0: every /api/v1/*
        # route now answers 404. (The write-only ingest API is unaffected.)
        return self._send(404, {"error": "not found"},
                          extra={"Cache-Control": "no-store"})
        ip = self._client_ip()
        if not rate_ok("v1", ip, 60):
            return self._send(429, {"error": "rate limit exceeded — please slow down"},
                              extra={"Cache-Control": "no-store"})
        path = path.rstrip("/") or "/api/v1"
        if path == "/api/v1/health":
            return self._send(200, {
                "ok": True, "service": "sakinah-api", "version": "v1",
                "status": "free-waitlist",
                "pricing": "free",
                "access": "waitlisted — keys are issued by hand",
                "endpoints": ["feed", "forum", "thread", "communities",
                              "community", "profile", "shorts"],
            }, extra={"Cache-Control": "no-store"})
        token = self._api_key()
        if not token:
            return self._send(401, {
                "error": "API key required",
                "request_access": "/#api",
                "pricing": "free",
                "access": "waitlisted — keys are issued by hand",
            }, extra={"Cache-Control": "no-store"})
        con = db.connect()
        try:
            key = api.validate_key(con, token)
            if not key:
                return self._send(401, {"error": "invalid or inactive API key"},
                                  extra={"Cache-Control": "no-store"})
            qs = parse_qs(urlparse(self.path).query)
            try:
                limit = int((qs.get("limit") or ["20"])[0])
            except (TypeError, ValueError):
                limit = 20
            limit = min(50, max(1, limit))
            try:
                offset = int((qs.get("offset") or ["0"])[0])
            except (TypeError, ValueError):
                offset = 0
            offset = max(0, offset)
            qid = (qs.get("id") or [""])[0]
            qusername = (qs.get("username") or [""])[0]
            if path == "/api/v1/feed":
                payload = api.v1_feed(con, limit, offset)
            elif path == "/api/v1/forum":
                payload = api.v1_forum(con, limit, offset)
            elif path == "/api/v1/thread":
                payload = api.v1_thread(con, qid)
                if payload is None:
                    return self._send(404, {"error": "thread not found"},
                                      extra={"Cache-Control": "no-store"})
            elif path == "/api/v1/communities":
                payload = api.v1_communities(con, limit, offset)
            elif path == "/api/v1/community":
                payload = api.v1_community(con, qid)
                if payload is None:
                    return self._send(404, {"error": "community not found"},
                                      extra={"Cache-Control": "no-store"})
            elif path == "/api/v1/profile":
                payload = api.v1_profile(con, qid or None, qusername or None)
                if payload is None:
                    return self._send(404, {"error": "profile not found"},
                                      extra={"Cache-Control": "no-store"})
            elif path == "/api/v1/shorts":
                payload = api.v1_shorts(con, limit, offset)
            else:
                return self._send(404, {"error": "not found"},
                                  extra={"Cache-Control": "no-store"})
            api.touch_key(con, key["id"])
            payload.setdefault("meta", {})["plan"] = key["plan"]
            return self._send(200, payload, extra={"Cache-Control": "no-store"})
        finally:
            con.close()

    # ---- AI endpoints (run entirely on the Pi) ----
    def _ai_decide(self, ip):
        if not self._session():
            return self._send(401, {"error": "valid session required"})
        if not rate_ok("ai", ip, AI_RATE_LIMIT):
            return self._send(429, {"error": "rate limit exceeded — please slow down"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "bad request body"})
        text = str(body.get("text", ""))[:4000].strip()
        if not text:
            return self._send(400, {"error": "text required"})
        if not ai.OR_KEY:
            return self._send(503, {"error": "AI service not configured (missing OpenRouter key)"})
        review = ai.review_post(text)
        if review.get("decision"):
            return self._send(200, {
                "decision": review["decision"],
                "harm": review.get("harm"), "benefit": review.get("benefit"),
                "net": review.get("net"), "confidence": review.get("confidence"),
                "signals": review.get("signals") or [],
                "rationale": review.get("rationale") or "",
                "degraded": False,
            })
        # provider hiccup: fail safe to hold, never fail open
        return self._send(200, {
            "decision": "hold", "harm": None, "benefit": None, "net": None,
            "confidence": None, "signals": [],
            "rationale": "AI reviewer unavailable or unclear — content held "
                         "for human review.",
            "degraded": True,
        })

    def _ai_knowledge(self, ip):
        if not self._session():
            return self._send(401, {"error": "valid session required"})
        if not rate_ok("ai", ip, AI_RATE_LIMIT):
            return self._send(429, {"error": "rate limit exceeded — please slow down"})
        body = self._json_body()
        if body is None:
            return self._send(400, {"error": "bad request body"})
        query = str(body.get("query", ""))[:500].strip()
        entries = body.get("entries") or []
        if not query or not isinstance(entries, list) or not entries:
            return self._send(400, {"error": "query and entries required"})
        if not ai.OR_KEY:
            return self._send(503, {"error": "AI service not configured (missing OpenRouter key)"})
        return self._send(200, ai.match_knowledge(query, entries))


def main():
    db.init()
    con = db.connect()
    try:
        auth.cleanup_expired(con)
    finally:
        con.close()
    # The SQLite Pi database seeds itself on first boot. A managed Postgres
    # database is imported once (and may already hold live content), so never
    # run the SQLite seed scripts against it.
    if not db.IS_PG:
        made = seed.seed_all()
        if made:
            print("seeded: " + ", ".join(made), flush=True)
    con = db.connect()
    try:
        salah.ensure(con)
    finally:
        con.close()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("Sakinah server listening on 0.0.0.0:%d (www=%s, key=%s, db=%s)" % (
        PORT, WWW, "configured" if ai.OR_KEY else "MISSING", db.DB_PATH), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
