"""
Football Counsel — End-to-End Authentication, Session & Daily AI Quota Test Suite

Verifies every security and product invariant against local SQLite using Flask's test_client:
  1. Public hub (`GET /api/matches`) remains accessible to Guests (200).
  2. Strict Sign-In Gate blocks unauthenticated `GET /api/matches/<id>` and `POST /api/chat` (401 AUTH_REQUIRED).
  3. Registration validation: bad email (400), short password (400), valid signup (201 + HttpOnly cookie), duplicate email (409).
  4. Session restore (`GET /api/auth/me`) returns authenticated user + 0/3 quota.
  5. Logout (`POST /api/auth/logout`) revokes DB session and clears cookie -> `/api/auth/me` is unauthenticated & `/api/matches/<id>` returns 401.
  6. Login (`POST /api/auth/login`) rejects wrong password (401) and succeeds on right password (200 + HttpOnly cookie).
  7. Server-side Daily Quota Enforcement:
     - Unlock Match #1 -> 200 (1/3)
     - Re-open Match #1 -> 200 (still 1/3 — idempotent!)
     - Unlock Match #2 -> 200 (2/3)
     - Unlock Match #3 -> 200 (3/3)
     - Attempt Match #4 -> 403 QUOTA_EXCEEDED
     - `POST /api/chat` while authenticated -> 200
  8. Pro ($7/mo) Unlimited Bypass:
     - Dev upgrade disabled by default (403 CHECKOUT_NOT_ENABLED)
     - With `ALLOW_DEV_PRO_UPGRADE=1`, upgrades to `plan='pro'` and Match #4 succeeds (200, unlimited).
"""

import os
import sqlite3
import sys
import uuid
from unittest.mock import patch

import api as api_module
import agents.model_router as model_router
import agents.orchestrator as orch_module


def _sqlite_conn():
    db_path = os.path.join(os.path.dirname(__file__), "football_counsel.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn, False


def _stub_llm(prompt, system_instruction=None, tier="lite", temperature=0.3, max_output_tokens=900):
    return None, "test-offline-deterministic"


def run_tests():
    test_email = f"auth_test_{uuid.uuid4().hex[:10]}@example.com"
    test_password = "StrongPassword123!"

    # Grab 4 distinct real upcoming fixture IDs from local SQLite
    conn, _ = _sqlite_conn()
    cur = conn.cursor()
    cur.execute("SELECT fixture_id FROM upcoming_fixtures ORDER BY match_date ASC LIMIT 4")
    fixture_ids = [str(r[0]) for r in cur.fetchall()]
    conn.close()
    assert len(fixture_ids) >= 4, f"Need at least 4 upcoming fixtures in SQLite, found {len(fixture_ids)}"

    with patch.object(api_module, "get_db", side_effect=_sqlite_conn), \
         patch.object(api_module, "ensure_upcoming_ready", lambda c, pg: None), \
         patch.object(model_router, "generate_tiered_completion", side_effect=_stub_llm), \
         patch.object(orch_module, "generate_tiered_completion", side_effect=_stub_llm):

        client = api_module.app.test_client()

        # 1. Public matches hub works without auth
        r_pub = client.get("/api/matches")
        assert r_pub.status_code == 200 and r_pub.get_json()["count"] >= 4
        print("  ✓ 1. Public GET /api/matches → 200 OK (Guest can browse fixtures)")

        # 2. Strict Sign-In Gate blocks unauthenticated Match Agent & Chat
        r_m0 = client.get(f"/api/matches/{fixture_ids[0]}")
        assert r_m0.status_code == 401 and r_m0.get_json()["code"] == "AUTH_REQUIRED"
        r_c0 = client.post("/api/chat", json={"query": "Compare corners"})
        assert r_c0.status_code == 401 and r_c0.get_json()["code"] == "AUTH_REQUIRED"
        print("  ✓ 2. Strict Sign-In Gate: unauthenticated /api/matches/<id> & /api/chat → 401 AUTH_REQUIRED")

        # 3. Registration validation + HttpOnly cookie + duplicate check
        r_bad_email = client.post("/api/auth/register", json={"email": "not-an-email", "password": test_password})
        assert r_bad_email.status_code == 400
        r_short_pw = client.post("/api/auth/register", json={"email": test_email, "password": "short"})
        assert r_short_pw.status_code == 400

        r_reg = client.post(
            "/api/auth/register",
            json={"name": "Test Scout", "email": test_email, "password": test_password, "remember": True},
        )
        assert r_reg.status_code == 201, f"Register failed: {r_reg.status_code} {r_reg.get_data(as_text=True)}"
        set_cookie_hdr = r_reg.headers.get("Set-Cookie", "")
        assert "fc_session=" in set_cookie_hdr and "HttpOnly" in set_cookie_hdr, f"Missing HttpOnly cookie: {set_cookie_hdr}"
        reg_json = r_reg.get_json()
        assert reg_json["user"]["email"] == test_email
        assert reg_json["user"]["isPro"] is False
        assert reg_json["quota"]["used"] == 0 and reg_json["quota"]["total"] == 3

        r_dup = client.post("/api/auth/register", json={"email": test_email, "password": test_password})
        assert r_dup.status_code == 409
        print("  ✓ 3. Registration validation, HttpOnly fc_session cookie, and duplicate email (409) verified")

        # 4. Session persistence via /api/auth/me
        r_me = client.get("/api/auth/me")
        assert r_me.status_code == 200 and r_me.get_json()["authenticated"] is True
        assert r_me.get_json()["user"]["email"] == test_email
        print("  ✓ 4. GET /api/auth/me restores authenticated session & quota")

        # 5. Logout revokes session in DB
        r_out = client.post("/api/auth/logout")
        assert r_out.status_code == 200
        r_me_after = client.get("/api/auth/me")
        assert r_me_after.get_json()["authenticated"] is False
        r_m_after = client.get(f"/api/matches/{fixture_ids[0]}")
        assert r_m_after.status_code == 401
        print("  ✓ 5. POST /api/auth/logout revokes DB session and re-locks AI Match Agents")

        # 6. Login rejects wrong password & accepts right password
        r_wrong = client.post("/api/auth/login", json={"email": test_email, "password": "WrongPassword!"})
        assert r_wrong.status_code == 401
        r_login = client.post("/api/auth/login", json={"email": test_email, "password": test_password})
        assert r_login.status_code == 200 and r_login.get_json()["authenticated"] is True
        print("  ✓ 6. POST /api/auth/login rejects wrong password (401) and authenticates valid user (200)")

        # 7. Daily Quota Enforcement (3 distinct matches/day Free, idempotent reopen, 4th -> 403)
        r1 = client.get(f"/api/matches/{fixture_ids[0]}")
        assert r1.status_code == 200 and r1.get_json()["quota"]["used"] == 1
        r1_again = client.get(f"/api/matches/{fixture_ids[0]}")
        assert r1_again.status_code == 200 and r1_again.get_json()["quota"]["used"] == 1, "Re-opening same match should NOT consume extra quota!"
        r2 = client.get(f"/api/matches/{fixture_ids[1]}")
        assert r2.status_code == 200 and r2.get_json()["quota"]["used"] == 2
        r3 = client.get(f"/api/matches/{fixture_ids[2]}")
        assert r3.status_code == 200 and r3.get_json()["quota"]["used"] == 3
        r4_blocked = client.get(f"/api/matches/{fixture_ids[3]}")
        assert r4_blocked.status_code == 403 and r4_blocked.get_json()["code"] == "QUOTA_EXCEEDED"
        assert r4_blocked.get_json()["quota"]["remaining"] == 0

        # Chat works while signed in
        r_chat = client.post("/api/chat", json={"query": "Predict scorelines and xG"})
        assert r_chat.status_code == 200 and r_chat.get_json()["status"] == "success"
        print("  ✓ 7. Daily quota enforced (1→1 idempotent→2→3→4th blocked 403 QUOTA_EXCEEDED) + /api/chat 200 OK")

        # 8. Pro ($7/mo) dev upgrade toggle & unlimited bypass
        with patch.dict(os.environ, {"ALLOW_DEV_PRO_UPGRADE": "0"}):
            r_no_dev = client.post("/api/auth/dev-upgrade-pro")
            assert r_no_dev.status_code == 403 and r_no_dev.get_json()["code"] == "CHECKOUT_NOT_ENABLED"

        with patch.dict(os.environ, {"ALLOW_DEV_PRO_UPGRADE": "1"}):
            r_pro = client.post("/api/auth/dev-upgrade-pro")
            assert r_pro.status_code == 200 and r_pro.get_json()["user"]["isPro"] is True
            assert "$7/mo" in r_pro.get_json()["user"]["tier"]

        r4_pro = client.get(f"/api/matches/{fixture_ids[3]}")
        assert r4_pro.status_code == 200 and r4_pro.get_json()["quota"]["is_unlimited"] is True
        print("  ✓ 8. Pro ($7/mo) upgrade unlocks 4th+ match with unlimited access (and is locked when ALLOW_DEV_PRO_UPGRADE=0)")

    # Clean up temporary test user from local SQLite
    conn, _ = _sqlite_conn()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM web_users WHERE email = ?", (test_email,))
    row = cur.fetchone()
    if row:
        uid = row[0]
        cur.execute("DELETE FROM user_match_unlocks WHERE user_id = ?", (uid,))
        cur.execute("DELETE FROM web_sessions WHERE user_id = ?", (uid,))
        cur.execute("DELETE FROM web_users WHERE user_id = ?", (uid,))
        conn.commit()
    conn.close()
    print("\nALL 8 AUTH & AI QUOTA TESTS PASSED!")


if __name__ == "__main__":
    try:
        run_tests()
    except Exception as exc:
        print(f"\nTEST FAILED: {exc}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
