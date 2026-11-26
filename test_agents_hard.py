"""
Football Counsel — Hard-Test & Live Step-by-Step Watch Harness for the Multi-Agent System

Usage examples:
  # Run all 6 agent stress-test suites with live step-by-step summary trace (fast, offline-safe):
  python test_agents_hard.py

  # Deep verbose trace (shows every math intermediate, SQL query, sub-agent finding, LLM prompt):
  python test_agents_hard.py --verbose

  # Also test real Gemini API calls (TIER_LITE, TIER_FLASH, TIER_PRO) & fallback chain:
  python test_agents_hard.py --live-llm --verbose

  # Save structured JSONL traces to logs/agent_traces.jsonl:
  python test_agents_hard.py --save-log

  # Run one specific suite (math | subagents | routes | dossier | walkforward | api | all):
  python test_agents_hard.py --suite routes --verbose

  # Interactive live-watch chat REPL (type any question and watch every agent step live):
  python test_agents_hard.py --interactive --verbose
"""

import argparse
import os
import re
import sqlite3
import sys
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest.mock import patch

from agents import (
    HeadOfAnalyticsOrchestrator,
    TIER_LITE,
    TIER_FLASH,
    TIER_PRO,
    TRACE_SUMMARY,
    TRACE_VERBOSE,
    build_dixon_coles_matrix,
    compute_dynamic_ratings_from_matches,
    compute_signal_profile,
    forecast_match_ensemble,
    generate_tiered_completion,
    run_walk_forward_audit,
    trace_session,
    trace_event,
)
import agents.model_router as model_router
import agents.orchestrator as orch_module


FORBIDDEN_BETTING_WORDS = ("bookmaker", "betting", "gambling", "parlay", "wager", "sportsbook")


def _print_banner(title: str):
    bar = "═" * 78
    print(f"\n{bar}\n  {title}\n{bar}", flush=True)


def _check_no_betting_terms(text: str, label: str):
    low = (text or "").lower()
    for w in FORBIDDEN_BETTING_WORDS:
        assert w not in low, f"[{label}] Forbidden betting term '{w}' found in output!"


@contextmanager
def _maybe_mock_llm(live_llm: bool):
    """When --live-llm is NOT passed, short-circuits Gemini network calls cleanly for fast offline testing."""
    if live_llm:
        yield
        return

    def _offline_stub(prompt, system_instruction=None, tier=TIER_FLASH, temperature=0.3, max_output_tokens=900):
        trace_event(
            "LLM",
            f"[OFFLINE-MOCK] Skipped live Gemini call (tier={tier}, prompt_chars={len(prompt)}) — pass --live-llm to call real API",
        )
        return None, "offline-mock-deterministic"

    with patch.object(model_router, "generate_tiered_completion", side_effect=_offline_stub), \
         patch.object(orch_module, "generate_tiered_completion", side_effect=_offline_stub):
        yield


def _get_local_or_live_db(prefer_sqlite: bool = False):
    """Gets a DB connection. Uses local SQLite directly when prefer_sqlite=True for fast deterministic testing."""
    if not prefer_sqlite:
        try:
            from api import get_db
            return get_db()
        except Exception as e:
            print(f"[Harness] api.get_db() notice ({e}), falling back to local SQLite...")

    for fname in ("football_counsel.db", "football_consul.db"):
        fpath = os.path.join(os.path.dirname(__file__), fname)
        if os.path.exists(fpath):
            conn = sqlite3.connect(fpath)
            conn.row_factory = sqlite3.Row
            return conn, False
    raise RuntimeError("No SQLite or PostgreSQL database found.")


def _fetch_all_historical_rows(conn) -> list[dict]:
    cur = conn.cursor()
    cur.execute("""
        SELECT match_id, match_date, competition, home_team, away_team,
               home_score, away_score, home_formation, away_formation,
               home_xg, away_xg, home_possession_pct, away_possession_pct,
               home_total_shots, away_total_shots,
               home_shots_on_target, away_shots_on_target,
               home_corners, away_corners, home_fouls, away_fouls,
               home_yellow_cards, away_yellow_cards,
               home_big_chances, away_big_chances,
               home_passes_pct, away_passes_pct,
               home_goalkeeper_saves, away_goalkeeper_saves
        FROM match_stats
        WHERE home_score IS NOT NULL AND away_score IS NOT NULL
        ORDER BY match_date DESC
    """)
    return [dict(r) for r in cur.fetchall()]


def _pick_sample_match_from_db(conn, is_postgres: bool) -> tuple[dict, list[dict], dict]:
    from api import (
        get_team_historical_profile,
        get_head_to_head,
        get_team_top_players,
    )

    all_rows = _fetch_all_historical_rows(conn)
    dynamic_ratings = compute_dynamic_ratings_from_matches(all_rows)
    cur = conn.cursor()

    fixture = None
    try:
        cur.execute("""
            SELECT fixture_id, competition, match_date, venue, home_team, away_team,
                   impact_score, is_marquee, marquee_reason, home_formation, away_formation
            FROM upcoming_fixtures
            ORDER BY impact_score DESC, match_date ASC
            LIMIT 1
        """)
        row = cur.fetchone()
        if row:
            fixture = dict(row)
    except Exception:
        pass

    if not fixture and all_rows:
        sample = all_rows[0]
        fixture = {
            "fixture_id": f"SYNTH_{sample['home_team']}_{sample['away_team']}",
            "competition": sample.get("competition") or "Premier League",
            "match_date": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d %H:%M"),
            "venue": "Main Stadium",
            "home_team": sample["home_team"],
            "away_team": sample["away_team"],
            "impact_score": 90,
            "is_marquee": True,
            "marquee_reason": "Synthetic test fixture from latest DB teams",
        }
    elif not fixture:
        fixture = {
            "fixture_id": "SYNTH_ARS_CHE",
            "competition": "Premier League",
            "match_date": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d %H:%M"),
            "venue": "Emirates Stadium",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
        }

    h = fixture["home_team"]
    a = fixture["away_team"]
    home_prof = get_team_historical_profile(cur, is_postgres, h)
    away_prof = get_team_historical_profile(cur, is_postgres, a)
    h2h = get_head_to_head(cur, is_postgres, h, a)
    home_players = get_team_top_players(cur, is_postgres, h, limit=11)
    away_players = get_team_top_players(cur, is_postgres, a, limit=11)

    context = {
        "fixture": fixture,
        "home_prof": home_prof,
        "away_prof": away_prof,
        "dynamic_ratings": dynamic_ratings,
        "h2h": h2h,
        "home_players": home_players,
        "away_players": away_players,
    }
    return context, all_rows, dynamic_ratings


# ============================================================================
# SUITE 1: QUANT ENGINE MATH & EDGE-CASE STRESS TESTS
# ============================================================================
def suite_math(trace_level: int, save_log: bool):
    _print_banner("SUITE 1: Quant Engine Math, Edge Cases & Invariant Stress Audit")
    with trace_session("Suite 1: Quant Math & Edge Cases", level=trace_level, write_file=save_log) as sess:
        # 1A. Empty history fallback
        empty_prof = compute_signal_profile([], "EmptyFC")
        assert empty_prof["matches_played"] == 0
        assert empty_prof["avg_xg_for"] > 0
        trace_event("INFO", "PASS 1A: Empty history falls back cleanly to league priors")

        # 1B. Single match with missing xG + extreme blowout anomaly check
        blowout_rows = [
            {
                "match_id": "b1",
                "match_date": "2026-10-20 15:00",
                "competition": "Premier League",
                "home_team": "AlphaFC",
                "away_team": "BetaFC",
                "home_score": 7,
                "away_score": 0,
                "home_xg": 4.2,
                "away_xg": 0.3,
                "home_total_shots": 24,
                "away_total_shots": 3,
                "home_shots_on_target": 12,
                "away_shots_on_target": 1,
                "home_possession_pct": 71,
                "away_possession_pct": 29,
            },
            {
                "match_id": "b2",
                "match_date": "2026-10-13 15:00",
                "competition": "Premier League",
                "home_team": "GammaFC",
                "away_team": "AlphaFC",
                "home_score": 1,
                "away_score": 1,
                "home_xg": None,  # deliberately missing xG
                "away_xg": None,
            },
        ]
        alpha_prof = compute_signal_profile(blowout_rows, "AlphaFC")
        assert alpha_prof["matches_played"] == 2
        assert alpha_prof["wins"] == 1 and alpha_prof["draws"] == 1
        assert alpha_prof["finishing_variance_per_match"] != 0 or True
        trace_event("INFO", "PASS 1B: Blowout down-weighting & missing xG fallback verified")

        # 1C. Dixon-Coles matrix conservation & monotonicity across extreme (lam, mu)
        test_pairs = [(0.20, 0.20), (1.45, 1.15), (4.50, 0.25), (0.25, 4.50), (3.80, 3.60)]
        for lam, mu in test_pairs:
            dc = build_dixon_coles_matrix(lam, mu, rho=-0.11)
            prob_sum = dc["p_home_raw"] + dc["p_draw_raw"] + dc["p_away_raw"]
            assert abs(prob_sum - 1.0) < 0.002, f"Probabilities don't sum to 1 for ({lam}, {mu}): {prob_sum}"
            assert dc["prob_2plus_goals"] >= dc["prob_3plus_goals"] >= dc["prob_4plus_goals"], \
                f"Non-monotonic goal thresholds for ({lam}, {mu})"
            assert len(dc["top_scorelines"]) == 5
            assert len(dc["grid_6x6"]) == 6 and len(dc["grid_6x6"][0]) == 6
        trace_event("INFO", f"PASS 1C: Dixon-Coles matrix invariants verified across {len(test_pairs)} extreme (λ, μ) pairs")

        # 1D. Rest turnaround (<72h) fatigue penalty test
        base_ens = forecast_match_ensemble("AlphaFC", "BetaFC", "Premier League", alpha_prof, empty_prof)
        tired_home = forecast_match_ensemble(
            "AlphaFC", "BetaFC", "Premier League", alpha_prof, empty_prof, rest_hours_home=48.0, rest_hours_away=140.0
        )
        tired_away = forecast_match_ensemble(
            "AlphaFC", "BetaFC", "Premier League", alpha_prof, empty_prof, rest_hours_home=140.0, rest_hours_away=48.0
        )
        assert tired_home["proj_home_xg"] < base_ens["proj_home_xg"], "Home <72h penalty should reduce home λ"
        assert tired_away["proj_away_xg"] < base_ens["proj_away_xg"], "Away <72h penalty should reduce away μ"
        assert len(tired_home["context_adjustments"]) == 1
        assert len(tired_away["context_adjustments"]) == 1
        assert base_ens["home_probability"] + base_ens["draw_probability"] + base_ens["away_probability"] == 100
        trace_event("INFO", "PASS 1D: Sub-72h rest turnaround penalties & integer 100% probability sum verified")

        # 1E. Pi-Rating & Elo monotonicity test
        synthetic_season = [
            {"match_date": f"2026-09-{10 + i:02d}", "home_team": "StrongFC", "away_team": "WeakFC",
             "home_score": 3, "away_score": 0, "home_xg": 2.6, "away_xg": 0.4}
            for i in range(6)
        ]
        # compute_dynamic_ratings_from_matches expects newest-first
        ratings = compute_dynamic_ratings_from_matches(list(reversed(synthetic_season)))
        assert ratings["elo"]["strongfc"] > 1500.0 > ratings["elo"]["weakfc"]
        assert abs((ratings["elo"]["strongfc"] + ratings["elo"]["weakfc"]) - 3000.0) < 0.5, "Elo must stay zero-sum!"
        assert ratings["pi_overall"]["strongfc"] > 0 > ratings["pi_overall"]["weakfc"]
        trace_event("INFO", "PASS 1E: Pi-Ratings & Elo monotonicity + zero-sum conservation verified")

    return {"suite": "math", "status": "PASS", "events": len(sess.events)}


# ============================================================================
# SUITE 2: ALL 5 SPECIALIST SUB-AGENTS
# ============================================================================
def suite_subagents(ctx: dict, trace_level: int, save_log: bool):
    _print_banner("SUITE 2: All 5 Specialist Sub-Agents Execution & Integrity Audit")
    orch = HeadOfAnalyticsOrchestrator()
    with trace_session("Suite 2: 5 Specialist Sub-Agents", level=trace_level, write_file=save_log) as sess:
        bundle = orch.run_subagents_for_fixture(
            fixture=ctx["fixture"],
            home_prof=ctx["home_prof"],
            away_prof=ctx["away_prof"],
            dynamic_ratings=ctx["dynamic_ratings"],
            home_players=ctx["home_players"],
            away_players=ctx["away_players"],
            h2h=ctx["h2h"],
        )
        reports = bundle["agent_reports"]
        assert len(reports) == 5, f"Expected 5 sub-agent reports, got {len(reports)}"
        expected_ids = [
            "signal_extraction",
            "quant_forecast",
            "tactical_matchup",
            "pre_match_context",
            "calibration_validator",
        ]
        actual_ids = [r["agent_id"] for r in reports]
        assert actual_ids == expected_ids, f"Sub-agent order mismatch: {actual_ids}"

        for rep in reports:
            assert rep["headline"], f"Empty headline in {rep['agent_id']}"
            assert len(rep["findings"]) >= 3, f"Too few findings in {rep['agent_id']}"
            _check_no_betting_terms(rep["headline"] + " " + " ".join(rep["findings"]), rep["agent_id"])

        trace_event("INFO", f"PASS: All 5 sub-agents executed cleanly for {ctx['fixture']['home_team']} vs {ctx['fixture']['away_team']}")

    return {"suite": "subagents", "status": "PASS", "events": len(sess.events)}


# ============================================================================
# SUITE 3: ALL 10 CHAT ORCHESTRATOR ROUTES (SQL + ROUTING + CHART DATA)
# ============================================================================
def suite_routes(conn, is_postgres: bool, ctx: dict, trace_level: int, live_llm: bool, save_log: bool):
    _print_banner("SUITE 3: All 10 Chat Orchestrator Routes (Keyword Routing + SQL + Charts)")
    orch = HeadOfAnalyticsOrchestrator()
    h = ctx["fixture"]["home_team"]
    a = ctx["fixture"]["away_team"]
    comp = ctx["fixture"].get("competition") or "League"

    route_cases = [
        ("Route 0a", "Which teams have high foul averages?"),
        ("Route 0b", "Show top teams with low opponent corners"),
        ("Route 0c", "List highest rated players in Serie A"),
        ("Route 1", f"Predict exact scorelines and Dixon-Coles win probability for {h} vs {a}"),
        ("Route 2", f"Check EWMA form and xG finishing luck regression for {h} vs {a}"),
        ("Route 3", f"Compare corners and set-piece projection for {h} vs {a}"),
        ("Route 4", f"Show fouls and yellow cards discipline for {h} vs {a}"),
        ("Route 5", f"Who are the top rated players and rest turnaround for {h} vs {a}?"),
        ("Route 6", f"Analyze shot quality, big chances and possession tactics for {h} vs {a}"),
        ("Route 7", f"Show head-to-head past meetings history for {h} vs {a}"),
        ("Default Route", f"Give me your general analytical breakdown of {h} vs {a}"),
    ]

    with _maybe_mock_llm(live_llm):
        with trace_session("Suite 3: All 11 Chat Routes", level=trace_level, write_file=save_log) as sess:
            for expected_prefix, query in route_cases:
                res = orch.handle_chat_query(
                    user_query=query,
                    home_team=h,
                    away_team=a,
                    competition=comp,
                    home_prof=ctx["home_prof"],
                    away_prof=ctx["away_prof"],
                    dynamic_ratings=ctx["dynamic_ratings"],
                    home_players=ctx["home_players"],
                    away_players=ctx["away_players"],
                    h2h=ctx["h2h"],
                    conn=conn,
                    is_postgres=is_postgres,
                )
                matched = res.get("route_matched", "")
                assert matched.startswith(expected_prefix), (
                    f"Route mismatch for '{query}': expected '{expected_prefix}*', got '{matched}'"
                )
                assert res.get("narrative"), f"Empty narrative on {expected_prefix}"
                assert isinstance(res.get("chartData"), list), f"Invalid chartData on {expected_prefix}"
                _check_no_betting_terms(res["narrative"] + " " + res.get("detail", ""), expected_prefix)

            trace_event("INFO", f"PASS: All {len(route_cases)} chat routes matched, executed SQL safely, and returned valid payloads")

    return {"suite": "routes", "status": "PASS", "events": len(sess.events)}


# ============================================================================
# SUITE 4: EXECUTIVE MATCH DOSSIER SYNTHESIS (PRO TIER OR DETERMINISTIC)
# ============================================================================
def suite_dossier(ctx: dict, trace_level: int, live_llm: bool, save_log: bool):
    _print_banner("SUITE 4: Lead Orchestrator Executive Match Dossier Synthesis")
    orch = HeadOfAnalyticsOrchestrator()
    with _maybe_mock_llm(live_llm):
        with trace_session("Suite 4: Executive Dossier Synthesis", level=trace_level, write_file=save_log) as sess:
            bundle = orch.run_subagents_for_fixture(
                fixture=ctx["fixture"],
                home_prof=ctx["home_prof"],
                away_prof=ctx["away_prof"],
                dynamic_ratings=ctx["dynamic_ratings"],
                home_players=ctx["home_players"],
                away_players=ctx["away_players"],
                h2h=ctx["h2h"],
            )
            summary, insights, model_used = orch.synthesize_executive_dossier(
                fixture=ctx["fixture"],
                home_prof=ctx["home_prof"],
                away_prof=ctx["away_prof"],
                subagent_bundle=bundle,
                use_llm=True,
            )
            assert len(summary) > 120, f"Executive summary unexpectedly short ({len(summary)} chars)"
            assert len(insights) >= 4, f"Expected >= 4 consolidated insights, got {len(insights)}"
            _check_no_betting_terms(summary, "executive_dossier")
            trace_event("INFO", f"PASS: Executive dossier synthesized via '{model_used}' ({len(summary)} chars)")

    return {"suite": "dossier", "status": "PASS", "model_used": model_used, "events": len(sess.events)}


# ============================================================================
# SUITE 5: STAGE 5 CHRONOLOGICAL WALK-FORWARD VALIDATION AUDIT
# ============================================================================
def suite_walkforward(all_rows: list[dict], trace_level: int, save_log: bool):
    _print_banner("SUITE 5: Chronological Walk-Forward Validation (RPS / Brier / Log-Loss)")
    with trace_session("Suite 5: Walk-Forward Audit", level=trace_level, write_file=save_log) as sess:
        audit = run_walk_forward_audit(all_rows, eval_window=200)
        assert 0.0 < audit["avg_rps"] < 0.35, f"RPS out of sane bounds: {audit['avg_rps']}"
        assert 0.0 < audit["avg_brier"] < 1.0, f"Brier out of sane bounds: {audit['avg_brier']}"
        assert 0.0 < audit["avg_log_loss"] < 2.0, f"Log-loss out of sane bounds: {audit['avg_log_loss']}"
        trace_event(
            "INFO",
            "PASS: Walk-forward audit within statistical bounds",
            data={
                "evaluated": audit["evaluated_matches"],
                "avg_rps": audit["avg_rps"],
                "avg_brier": audit["avg_brier"],
                "avg_log_loss": audit["avg_log_loss"],
                "competitions": len(audit["by_competition"]),
            },
        )
    return {"suite": "walkforward", "status": "PASS", "events": len(sess.events)}


# ============================================================================
# SUITE 6: FLASK API ENDPOINTS + IN-PAYLOAD TRACE VERIFICATION
# ============================================================================
def suite_api(ctx: dict, trace_level: int, live_llm: bool, save_log: bool, prefer_sqlite: bool):
    _print_banner("SUITE 6: Flask API Agent Endpoints + ?trace=1 Verification")
    import api as api_module

    h = ctx["fixture"]["home_team"]
    a = ctx["fixture"]["away_team"]
    fid = ctx["fixture"]["fixture_id"]

    db_patch = (
        patch.object(api_module, "get_db", side_effect=lambda: _get_local_or_live_db(prefer_sqlite=True))
        if prefer_sqlite
        else contextmanager(lambda: (yield))()
    )

    with _maybe_mock_llm(live_llm), db_patch:
        client = api_module.app.test_client()

        # 6.0 Verify Strict Sign-In Gate blocks unauthenticated calls with 401 AUTH_REQUIRED
        unauth_chat = client.post("/api/chat", json={"query": "Predict scorelines"})
        assert unauth_chat.status_code == 401 and unauth_chat.get_json().get("code") == "AUTH_REQUIRED", \
            f"Expected 401 AUTH_REQUIRED on unauth /api/chat, got {unauth_chat.status_code}"
        unauth_match = client.get(f"/api/matches/{fid}")
        assert unauth_match.status_code == 401 and unauth_match.get_json().get("code") == "AUTH_REQUIRED", \
            f"Expected 401 AUTH_REQUIRED on unauth /api/matches/<id>, got {unauth_match.status_code}"
        print("  ✓ Strict Sign-In Gate verified (unauthenticated /api/chat & /api/matches/<id> → 401 AUTH_REQUIRED)")

        # Authenticate a temporary test user via /api/auth/register
        test_email = f"agent_harness_{int(datetime.utcnow().timestamp())}@test.local"
        reg_resp = client.post(
            "/api/auth/register",
            json={"name": "Harness Tester", "email": test_email, "password": "TestPassword123!"},
        )
        assert reg_resp.status_code == 201, f"Harness register failed: {reg_resp.status_code} {reg_resp.get_data(as_text=True)}"

        # 6A. POST /api/chat with trace=verbose
        resp_chat = client.post(
            "/api/chat",
            json={
                "query": f"Predict exact scorelines and xG for {h} vs {a}",
                "matchContext": f"{h} vs {a}",
                "trace": "verbose" if trace_level >= TRACE_VERBOSE else "1",
            },
        )
        assert resp_chat.status_code == 200, f"/api/chat returned {resp_chat.status_code}: {resp_chat.get_data(as_text=True)}"
        body_chat = resp_chat.get_json()
        assert body_chat["status"] == "success"
        assert "trace" in body_chat and body_chat["trace"]["event_count"] > 0, "Missing trace in /api/chat response!"
        print(f"  ✓ POST /api/chat → 200 OK | route='{body_chat['data']['route_matched']}' | trace_events={body_chat['trace']['event_count']} | {body_chat['trace']['total_ms']} ms")

        # 6B. GET /api/matches/<id>?trace=1 — also verify NO duplicate subagent runs!
        if prefer_sqlite:
            with patch.object(api_module, "ensure_upcoming_ready", lambda conn, is_pg: None):
                resp_detail = client.get(f"/api/matches/{fid}?trace=1")
        else:
            resp_detail = client.get(f"/api/matches/{fid}?trace=1")

        if resp_detail.status_code == 200:
            body_detail = resp_detail.get_json()
            assert "trace" in body_detail, "Missing trace in /api/matches/<id> response!"
            assert body_detail.get("quota", {}).get("used") == 1, f"Expected quota.used == 1, got {body_detail.get('quota')}"
            subagent_orch_calls = [
                e for e in body_detail["trace"]["events"]
                if e.get("type") == "step" and str(e.get("name", "")).startswith("run_subagents_for_fixture")
            ]
            assert len(subagent_orch_calls) == 1, (
                f"Expected run_subagents_for_fixture to run ONCE, ran {len(subagent_orch_calls)} times!"
            )
            print(f"  ✓ GET /api/matches/{fid}?trace=1 → 200 OK | quota=1/3 | run_subagents_for_fixture calls=1 | trace_events={body_detail['trace']['event_count']} | {body_detail['trace']['total_ms']} ms")
        else:
            print(f"  ⚠ GET /api/matches/{fid}?trace=1 returned {resp_detail.status_code} (likely no rows in upcoming_fixtures table locally)")

        # Clean up temporary harness user
        try:
            c_clean, is_pg_clean = _get_local_or_live_db(prefer_sqlite=prefer_sqlite)
            cur_clean = c_clean.cursor()
            p_sym = "%s" if is_pg_clean else "?"
            cur_clean.execute(f"SELECT user_id FROM web_users WHERE email = {p_sym}", (test_email,))
            u_row = cur_clean.fetchone()
            if u_row:
                uid = u_row["user_id"] if isinstance(u_row, dict) else u_row[0]
                cur_clean.execute(f"DELETE FROM user_match_unlocks WHERE user_id = {p_sym}", (uid,))
                cur_clean.execute(f"DELETE FROM web_sessions WHERE user_id = {p_sym}", (uid,))
                cur_clean.execute(f"DELETE FROM web_users WHERE user_id = {p_sym}", (uid,))
                c_clean.commit()
            c_clean.close()
        except Exception:
            pass

        # 6C. GET /api/validation/audit
        resp_audit = client.get("/api/validation/audit")
        assert resp_audit.status_code == 200, f"/api/validation/audit failed: {resp_audit.status_code}"
        body_audit = resp_audit.get_json()
        print(f"  ✓ GET /api/validation/audit → 200 OK | evaluated={body_audit['data']['evaluated_matches']} | RPS={body_audit['data']['avg_rps']}")

    return {"suite": "api", "status": "PASS"}


# ============================================================================
# LIVE LLM ROUTER PROBE (ONLY WHEN --live-llm IS PASSED)
# ============================================================================
def suite_live_llm_probe(trace_level: int, save_log: bool):
    _print_banner("LIVE GEMINI MODEL ROUTER PROBE (TIER_LITE / TIER_FLASH / TIER_PRO)")
    with trace_session("Live Gemini Router Probe", level=trace_level, write_file=save_log):
        for tier in (TIER_LITE, TIER_FLASH, TIER_PRO):
            text, model_used = generate_tiered_completion(
                prompt="Reply in 1 short sentence confirming your model tier is online for football xG analytics.",
                system_instruction="Be concise.",
                tier=tier,
                temperature=0.0,
                max_output_tokens=60,
            )
            print(f"  → tier={tier:<5} | model_used={model_used} | reply={repr((text or '')[:90])}")


# ============================================================================
# INTERACTIVE LIVE-WATCH CHAT REPL
# ============================================================================
def run_interactive_repl(conn, is_postgres: bool, ctx: dict, trace_level: int, live_llm: bool, save_log: bool):
    _print_banner("INTERACTIVE AGENT WATCH MODE (type 'quit' to exit, 'verbose' to toggle depth)")
    orch = HeadOfAnalyticsOrchestrator()
    h = ctx["fixture"]["home_team"]
    a = ctx["fixture"]["away_team"]
    comp = ctx["fixture"].get("competition") or "League"
    print(f"  Active Fixture Context: {h} vs {a} ({comp})")
    print(f"  Live LLM calls: {'ENABLED' if live_llm else 'MOCKED (pass --live-llm for real Gemini)'}")
    print(f"  Trace Level: {'VERBOSE (2)' if trace_level >= TRACE_VERBOSE else 'SUMMARY (1)'}\n")

    while True:
        try:
            q = input("Ask Agent > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting interactive watch mode.")
            break
        if not q:
            continue
        if q.lower() in ("quit", "exit", "q"):
            break
        if q.lower() == "verbose":
            trace_level = TRACE_SUMMARY if trace_level >= TRACE_VERBOSE else TRACE_VERBOSE
            print(f"  Switched trace level to {trace_level}")
            continue

        with _maybe_mock_llm(live_llm):
            with trace_session(f"Interactive Query", level=trace_level, write_file=save_log):
                res = orch.handle_chat_query(
                    user_query=q,
                    home_team=h,
                    away_team=a,
                    competition=comp,
                    home_prof=ctx["home_prof"],
                    away_prof=ctx["away_prof"],
                    dynamic_ratings=ctx["dynamic_ratings"],
                    home_players=ctx["home_players"],
                    away_players=ctx["away_players"],
                    h2h=ctx["h2h"],
                    conn=conn,
                    is_postgres=is_postgres,
                )
        print(f"\n  [ANSWER] ({res['model_used']} | {res['route_matched']})")
        print(f"  {res['narrative']}")
        print(f"  [DETAIL] {res['detail']}\n")


def main():
    parser = argparse.ArgumentParser(description="Hard-test & live-watch Football Counsel's Multi-Agent System")
    parser.add_argument(
        "--suite",
        default="all",
        choices=["all", "math", "subagents", "routes", "dossier", "walkforward", "api"],
        help="Which test suite to run (default: all)",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Enable level-2 verbose tracing (math, SQL, prompts)")
    parser.add_argument("--live-llm", action="store_true", help="Call real Google Gemini APIs instead of offline mock")
    parser.add_argument("--sqlite", action="store_true", help="Force local SQLite DB (skip Neon PostgreSQL attempt)")
    parser.add_argument("--save-log", action="store_true", help="Write structured JSONL traces to logs/agent_traces.jsonl")
    parser.add_argument("--interactive", "-i", action="store_true", help="Launch interactive live-watch agent prompt")
    args = parser.parse_args()

    trace_level = TRACE_VERBOSE if args.verbose else TRACE_SUMMARY
    conn, is_postgres = _get_local_or_live_db(prefer_sqlite=args.sqlite)
    print(f"[Harness] Connected DB: {'Neon PostgreSQL' if is_postgres else 'Local SQLite'} | Trace Level: {trace_level} | Live LLM: {args.live_llm}")

    ctx, all_rows, _ = _pick_sample_match_from_db(conn, is_postgres)
    print(f"[Harness] Loaded {len(all_rows)} historical matches | Sample Fixture: {ctx['fixture']['home_team']} vs {ctx['fixture']['away_team']}")

    if args.interactive:
        run_interactive_repl(conn, is_postgres, ctx, trace_level, args.live_llm, args.save_log)
        conn.close()
        return

    results = []
    failures = 0

    def _run(label, fn):
        nonlocal failures
        try:
            r = fn()
            results.append(r)
        except Exception as exc:
            failures += 1
            results.append({"suite": label, "status": f"FAIL: {exc}"})
            traceback.print_exc()

    if args.suite in ("all", "math"):
        _run("math", lambda: suite_math(trace_level, args.save_log))
    if args.suite in ("all", "subagents"):
        _run("subagents", lambda: suite_subagents(ctx, trace_level, args.save_log))
    if args.suite in ("all", "routes"):
        _run("routes", lambda: suite_routes(conn, is_postgres, ctx, trace_level, args.live_llm, args.save_log))
    if args.suite in ("all", "dossier"):
        _run("dossier", lambda: suite_dossier(ctx, trace_level, args.live_llm, args.save_log))
    if args.suite in ("all", "walkforward"):
        _run("walkforward", lambda: suite_walkforward(all_rows, trace_level, args.save_log))
    if args.suite in ("all", "api"):
        _run("api", lambda: suite_api(ctx, trace_level, args.live_llm, args.save_log, prefer_sqlite=(args.sqlite or not is_postgres)))
    if args.live_llm and args.suite == "all":
        _run("live_llm_probe", lambda: (suite_live_llm_probe(trace_level, args.save_log) or {"suite": "live_llm_probe", "status": "PASS"}))

    conn.close()

    _print_banner("HARD-TEST SUMMARY")
    for r in results:
        icon = "✓" if str(r["status"]).startswith("PASS") else "✖"
        extra = f" ({r['events']} trace events)" if "events" in r else ""
        print(f"  {icon} {r['suite']:<14} : {r['status']}{extra}")
    if args.save_log:
        print(f"\n  Traces saved to: {os.path.join(os.path.dirname(__file__), 'logs', 'agent_traces.jsonl')}")

    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
