#!/usr/bin/env python3
"""Sakinah auth — password hashing + session tokens (stdlib only).

Passwords are hashed with PBKDF2-HMAC-SHA256 (240k iterations, per-user
salt). Sessions are opaque random tokens; only their SHA-256 hash is stored,
so a database leak does not hand out live sessions. Tokens expire after 30
days and can be revoked on logout.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from db import ago, iso, new_id

ITERATIONS = 240_000
SESSION_DAYS = 30


def hash_password(password):
    """pbkdf2_sha256$iterations$salt_hex$hash_hex"""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             bytes.fromhex(salt), ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" % (ITERATIONS, salt, dk.hex())


def verify_password(password, stored):
    """Constant-time check of a password against a stored hash."""
    try:
        algo, iterations, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def token_hash(token):
    """SHA-256 of a session token — the stored form, safe to compare against."""
    return hashlib.sha256((token or "").encode()).hexdigest()


def new_token(con, user_id):
    """Create a session; returns the plaintext token to hand to the client."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_DAYS)
    con.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) "
        "VALUES (?,?,?,?)",
        (hashlib.sha256(token.encode()).hexdigest(), user_id, iso(now), iso(expires)),
    )
    return token


def user_for_token(con, token):
    """Resolve a bearer token to (user_id, role) or None when invalid/expired."""
    if not token:
        return None
    row = con.execute(
        "SELECT s.user_id, s.expires_at, p.role FROM sessions s "
        "JOIN profiles p ON p.id = s.user_id WHERE s.token_hash = ?",
        (hashlib.sha256(token.encode()).hexdigest(),),
    ).fetchone()
    if not row:
        return None
    try:
        expires = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        return None
    if expires < datetime.now(timezone.utc):
        return None
    return row["user_id"], row["role"]


def revoke(con, token):
    if not token:
        return
    con.execute("DELETE FROM sessions WHERE token_hash = ?",
                (hashlib.sha256(token.encode()).hexdigest(),))
    con.commit()


def cleanup_expired(con):
    con.execute("DELETE FROM sessions WHERE expires_at < ?",
                (iso(datetime.now(timezone.utc)),))
    con.commit()
