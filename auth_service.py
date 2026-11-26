"""
Football Counsel — Real Email + Password Authentication & Daily AI Quota Service

Works seamlessly with both Neon PostgreSQL and local SQLite without touching the
Telegram bot's `users` table (`chat_id`). Uses dedicated web tables:
  - `web_users`          : registered web accounts (scrypt/pbkdf2 password hashes)
  - `web_sessions`       : SHA-256 hashed opaque session tokens with expiry
  - `user_match_unlocks` : per-user daily UTC match analysis unlocks (3/day free, unlimited Pro)

Zero external dependencies beyond Flask's bundled `werkzeug.security`.
"""

import hashlib
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from werkzeug.security import generate_password_hash, check_password_hash

from agents.tracer import trace_event, TRACE_VERBOSE

SESSION_COOKIE_NAME = "fc_session"
FREE_DAILY_MATCH_LIMIT = 3
REMEMBER_SESSION_DAYS = 30
SHORT_SESSION_HOURS = 24

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")

# Simple sliding-window in-memory rate limiter for auth endpoints
_RATE_LOCK = threading.Lock()
_FAILED_ATTEMPTS: dict[str, list[float]] = {}
_RATE_WINDOW_SECONDS = 15 * 60
_RATE_MAX_ATTEMPTS = 12


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_today_str() -> str:
    return _utc_now().strftime("%Y-%m-%d")


def _next_utc_midnight_iso() -> str:
    now = _utc_now()
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return tomorrow.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _row_to_dict(row, cur) -> Optional[dict]:
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    try:
        return dict(row)
    except Exception:
        cols = [c[0] for c in cur.description]
        return dict(zip(cols, row))


def ensure_auth_tables(conn, is_postgres: bool):
    """Creates web auth & quota tables if they do not already exist."""
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS web_users (
            user_id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            plan TEXT NOT NULL DEFAULT 'free',
            created_at TEXT NOT NULL,
            last_login_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS web_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            user_agent TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_match_unlocks (
            user_id TEXT NOT NULL,
            fixture_id TEXT NOT NULL,
            unlock_date TEXT NOT NULL,
            unlocked_at TEXT NOT NULL,
            PRIMARY KEY (user_id, fixture_id, unlock_date)
        )
    """)
    conn.commit()


def is_rate_limited(client_ip: str, email: str) -> bool:
    key = f"{client_ip or 'unknown'}:{(email or '').strip().lower()}"
    now = time.time()
    with _RATE_LOCK:
        stamps = [t for t in _FAILED_ATTEMPTS.get(key, []) if now - t < _RATE_WINDOW_SECONDS]
        _FAILED_ATTEMPTS[key] = stamps
        return len(stamps) >= _RATE_MAX_ATTEMPTS


def record_failed_attempt(client_ip: str, email: str):
    key = f"{client_ip or 'unknown'}:{(email or '').strip().lower()}"
    now = time.time()
    with _RATE_LOCK:
        stamps = [t for t in _FAILED_ATTEMPTS.get(key, []) if now - t < _RATE_WINDOW_SECONDS]
        stamps.append(now)
        _FAILED_ATTEMPTS[key] = stamps


def clear_failed_attempts(client_ip: str, email: str):
    key = f"{client_ip or 'unknown'}:{(email or '').strip().lower()}"
    with _RATE_LOCK:
        _FAILED_ATTEMPTS.pop(key, None)


def format_public_user(user_row: dict) -> dict:
    plan = (user_row.get("plan") or "free").lower()
    is_pro = plan == "pro"
    return {
        "user_id": user_row["user_id"],
        "email": user_row["email"],
        "name": user_row["name"],
        "plan": plan,
        "isAuthenticated": True,
        "isPro": is_pro,
        "tier": "Pro Tactician ($7/mo)" if is_pro else f"Free Scout ({FREE_DAILY_MATCH_LIMIT}/Day)",
        "created_at": user_row.get("created_at"),
    }


def validate_registration_input(name: str, email: str, password: str) -> tuple[Optional[str], str, str]:
    clean_email = (email or "").strip().lower()
    clean_name = (name or "").strip()
    if not clean_email or not _EMAIL_RE.match(clean_email):
        return "Please enter a valid email address.", clean_name, clean_email
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long.", clean_name, clean_email
    if len(password) > 128:
        return "Password is too long (maximum 128 characters).", clean_name, clean_email
    if not clean_name:
        clean_name = clean_email.split("@")[0][:40] or "Tactical Scout"
    if len(clean_name) > 60:
        clean_name = clean_name[:60]
    return None, clean_name, clean_email


def register_user(conn, is_postgres: bool, name: str, email: str, password: str) -> tuple[Optional[dict], Optional[str], int]:
    """
    Registers a new user in `web_users`.
    Returns `(user_dict, error_message, http_status)`.
    """
    ensure_auth_tables(conn, is_postgres)
    err, clean_name, clean_email = validate_registration_input(name, email, password)
    if err:
        return None, err, 400

    cur = conn.cursor()
    param = "%s" if is_postgres else "?"

    cur.execute(f"SELECT user_id FROM web_users WHERE email = {param}", (clean_email,))
    if cur.fetchone():
        return None, "An account with this email already exists. Please sign in instead.", 409

    user_id = f"usr_{uuid.uuid4().hex[:16]}"
    now_iso = _utc_iso()
    pw_hash = generate_password_hash(password)

    cur.execute(
        f"""
        INSERT INTO web_users (user_id, email, name, password_hash, plan, created_at, last_login_at)
        VALUES ({param}, {param}, {param}, {param}, {param}, {param}, {param})
        """,
        (user_id, clean_email, clean_name, pw_hash, "free", now_iso, now_iso),
    )
    conn.commit()

    user_row = {
        "user_id": user_id,
        "email": clean_email,
        "name": clean_name,
        "plan": "free",
        "created_at": now_iso,
        "last_login_at": now_iso,
    }
    trace_event("INFO", f"[AUTH] Registered new user {clean_email}", data={"user_id": user_id})
    return format_public_user(user_row), None, 201


def authenticate_user(conn, is_postgres: bool, email: str, password: str) -> tuple[Optional[dict], Optional[str], int]:
    """
    Verifies email + password against `web_users`.
    Returns `(user_dict, error_message, http_status)`.
    """
    ensure_auth_tables(conn, is_postgres)
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        return None, "Email and password are required.", 400

    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    cur.execute(
        f"SELECT user_id, email, name, password_hash, plan, created_at, last_login_at FROM web_users WHERE email = {param}",
        (clean_email,),
    )
    row = _row_to_dict(cur.fetchone(), cur)
    if not row or not check_password_hash(row["password_hash"], password):
        return None, "Invalid email or password.", 401

    now_iso = _utc_iso()
    cur.execute(
        f"UPDATE web_users SET last_login_at = {param} WHERE user_id = {param}",
        (now_iso, row["user_id"]),
    )
    conn.commit()

    trace_event("INFO", f"[AUTH] Signed in user {clean_email}", data={"user_id": row["user_id"], "plan": row["plan"]})
    return format_public_user(row), None, 200


def create_session(conn, is_postgres: bool, user_id: str, remember: bool = True, user_agent: str = "") -> tuple[str, int]:
    """
    Creates a persisted session in `web_sessions` storing only the SHA-256 hash of the token.
    Returns `(raw_token, max_age_seconds)`.
    """
    ensure_auth_tables(conn, is_postgres)
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now = _utc_now()
    delta = timedelta(days=REMEMBER_SESSION_DAYS) if remember else timedelta(hours=SHORT_SESSION_HOURS)
    expires_at = _utc_iso(now + delta)
    max_age = int(delta.total_seconds())

    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    cur.execute(
        f"""
        INSERT INTO web_sessions (token_hash, user_id, created_at, expires_at, user_agent)
        VALUES ({param}, {param}, {param}, {param}, {param})
        """,
        (token_hash, user_id, _utc_iso(now), expires_at, (user_agent or "")[:200]),
    )
    conn.commit()
    return raw_token, max_age


def extract_session_token(flask_request) -> Optional[str]:
    """Extracts raw session token from `fc_session` HttpOnly cookie or `Authorization: Bearer` header."""
    tok = flask_request.cookies.get(SESSION_COOKIE_NAME)
    if tok:
        return tok.strip()
    auth_hdr = flask_request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return None


def get_authenticated_user(conn, is_postgres: bool, flask_request) -> Optional[dict]:
    """Validates the incoming request's session cookie/bearer token and returns the formatted user dict or None."""
    raw_token = extract_session_token(flask_request)
    if not raw_token:
        return None

    ensure_auth_tables(conn, is_postgres)
    token_hash = _hash_token(raw_token)
    now_iso = _utc_iso()

    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    cur.execute(
        f"""
        SELECT u.user_id, u.email, u.name, u.plan, u.created_at, s.expires_at
        FROM web_sessions s
        JOIN web_users u ON s.user_id = u.user_id
        WHERE s.token_hash = {param}
        """,
        (token_hash,),
    )
    row = _row_to_dict(cur.fetchone(), cur)
    if not row:
        return None

    if str(row.get("expires_at") or "") <= now_iso:
        # Expired session — clean up
        cur.execute(f"DELETE FROM web_sessions WHERE token_hash = {param}", (token_hash,))
        conn.commit()
        return None

    user = format_public_user(row)
    trace_event(
        "INFO",
        f"[AUTH] Session verified: {user['email']} ({user['plan']})",
        data={"user_id": user["user_id"]},
        min_level=TRACE_VERBOSE,
    )
    return user


def revoke_session(conn, is_postgres: bool, flask_request):
    """Deletes the active session from `web_sessions`."""
    raw_token = extract_session_token(flask_request)
    if not raw_token:
        return
    ensure_auth_tables(conn, is_postgres)
    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    cur.execute(f"DELETE FROM web_sessions WHERE token_hash = {param}", (_hash_token(raw_token),))
    conn.commit()


def get_user_quota_state(conn, is_postgres: bool, user: dict) -> dict:
    """Returns today's UTC unlock list and quota counters for `user`."""
    ensure_auth_tables(conn, is_postgres)
    today = _utc_today_str()
    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    cur.execute(
        f"""
        SELECT fixture_id
        FROM user_match_unlocks
        WHERE user_id = {param} AND unlock_date = {param}
        ORDER BY unlocked_at ASC
        """,
        (user["user_id"], today),
    )
    rows = cur.fetchall()
    unlocked_ids = []
    for r in rows:
        fid = r["fixture_id"] if isinstance(r, dict) else r[0]
        if fid:
            unlocked_ids.append(str(fid))

    is_pro = bool(user.get("isPro"))
    used = len(unlocked_ids)
    return {
        "used": used,
        "total": None if is_pro else FREE_DAILY_MATCH_LIMIT,
        "remaining": None if is_pro else max(0, FREE_DAILY_MATCH_LIMIT - used),
        "is_unlimited": is_pro,
        "unlocked_match_ids": unlocked_ids,
        "unlock_date_utc": today,
        "resets_at_utc": _next_utc_midnight_iso(),
    }


def check_and_unlock_match(conn, is_postgres: bool, user: dict, fixture_id: str) -> tuple[bool, dict]:
    """
    Enforces daily match analysis quota server-side:
      - Pro users: always allowed (recorded for history, never blocked).
      - Free users: up to `FREE_DAILY_MATCH_LIMIT` (3) distinct matches per UTC day.
        Re-opening an already unlocked match on the same UTC day is idempotent (0 extra cost).
    Returns `(allowed, quota_state)`.
    """
    fid = str(fixture_id)
    quota = get_user_quota_state(conn, is_postgres, user)
    is_pro = bool(user.get("isPro"))

    already_unlocked = fid in quota["unlocked_match_ids"]
    if already_unlocked:
        trace_event("INFO", f"[AUTH] Match {fid} already unlocked today for {user['email']} (0 quota used)")
        return True, quota

    if not is_pro and quota["used"] >= FREE_DAILY_MATCH_LIMIT:
        trace_event(
            "WARN",
            f"[AUTH] Daily quota exceeded for {user['email']} ({quota['used']}/{FREE_DAILY_MATCH_LIMIT})",
            data={"fixture_id": fid},
        )
        return False, quota

    today = _utc_today_str()
    now_iso = _utc_iso()
    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    if is_postgres:
        cur.execute(
            f"""
            INSERT INTO user_match_unlocks (user_id, fixture_id, unlock_date, unlocked_at)
            VALUES ({param}, {param}, {param}, {param})
            ON CONFLICT (user_id, fixture_id, unlock_date) DO NOTHING
            """,
            (user["user_id"], fid, today, now_iso),
        )
    else:
        cur.execute(
            f"""
            INSERT OR IGNORE INTO user_match_unlocks (user_id, fixture_id, unlock_date, unlocked_at)
            VALUES ({param}, {param}, {param}, {param})
            """,
            (user["user_id"], fid, today, now_iso),
        )
    conn.commit()

    updated_quota = get_user_quota_state(conn, is_postgres, user)
    trace_event(
        "INFO",
        f"[AUTH] Unlocked match {fid} for {user['email']}",
        data={
            "plan": user["plan"],
            "used_today": f"{updated_quota['used']}/{'∞' if is_pro else FREE_DAILY_MATCH_LIMIT}",
        },
    )
    return True, updated_quota


def update_user_plan(conn, is_postgres: bool, user_id: str, plan: str) -> Optional[dict]:
    """Updates a user's plan ('free' or 'pro') in `web_users` and returns the refreshed user dict."""
    ensure_auth_tables(conn, is_postgres)
    clean_plan = "pro" if str(plan).lower() == "pro" else "free"
    cur = conn.cursor()
    param = "%s" if is_postgres else "?"
    cur.execute(
        f"UPDATE web_users SET plan = {param} WHERE user_id = {param}",
        (clean_plan, user_id),
    )
    conn.commit()
    cur.execute(
        f"SELECT user_id, email, name, plan, created_at, last_login_at FROM web_users WHERE user_id = {param}",
        (user_id,),
    )
    row = _row_to_dict(cur.fetchone(), cur)
    return format_public_user(row) if row else None


def attach_session_cookie(response, raw_token: str, max_age_seconds: int, is_secure: bool = False):
    """Attaches the HttpOnly `fc_session` cookie to a Flask response."""
    response.set_cookie(
        SESSION_COOKIE_NAME,
        raw_token,
        max_age=max_age_seconds,
        httponly=True,
        samesite="None" if is_secure else "Lax",
        secure=is_secure,
        path="/",
    )
    return response


def clear_session_cookie(response, is_secure: bool = False):
    """Clears the `fc_session` cookie on logout."""
    response.set_cookie(
        SESSION_COOKIE_NAME,
        "",
        max_age=0,
        expires=0,
        httponly=True,
        samesite="None" if is_secure else "Lax",
        secure=is_secure,
        path="/",
    )
    return response
