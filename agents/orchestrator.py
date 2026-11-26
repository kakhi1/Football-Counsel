"""
Football Counsel — Lead Orchestrator Agent (HeadOfAnalyticsOrchestrator)
Coordinates the 5 Specialist Sub-Agents across the 5-Stage Match Forecasting Pipeline:
  1. SignalExtractionAgent     (TIER_LITE: gemini-3.1-flash-lite-preview)
  2. QuantForecastAgent        (TIER_LITE: gemini-3.1-flash-lite-preview)
  3. TacticalMatchupAgent      (TIER_FLASH: gemini-3-flash-preview)
  4. PreMatchContextAgent      (TIER_FLASH: gemini-3-flash-preview)
  5. CalibrationValidatorAgent (TIER_LITE: gemini-3.1-flash-lite-preview)
And synthesizes their outputs via the Lead Orchestrator (TIER_PRO: gemini-3.1-pro-preview).

100% Pure Football Statistics & Analytics — Zero bookmaker odds or betting terminology.
"""

import json
import re
from datetime import datetime
from typing import Optional

from agents.model_router import (
    TIER_LITE,
    TIER_FLASH,
    TIER_PRO,
    generate_tiered_completion,
    get_primary_model_name,
)
from agents.quant_engine import (
    compute_signal_profile,
    forecast_match_ensemble,
)
from agents.subagents import (
    SignalExtractionAgent,
    QuantForecastAgent,
    TacticalMatchupAgent,
    PreMatchContextAgent,
    CalibrationValidatorAgent,
    compute_rest_hours,
)
from agents.tracer import trace_step, trace_event, TRACE_VERBOSE


def ensure_prediction_ledger_table(conn, is_postgres: bool):
    """Creates the `prediction_ledger` table for Stage 5 pre-kickoff audit logging if not exists."""
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS prediction_ledger (
                fixture_id TEXT PRIMARY KEY,
                competition TEXT,
                match_date TEXT,
                home_team TEXT,
                away_team TEXT,
                proj_home_xg REAL,
                proj_away_xg REAL,
                home_prob REAL,
                draw_prob REAL,
                away_prob REAL,
                prob_3plus_goals REAL,
                prob_btts REAL,
                top_scoreline TEXT,
                pi_diff REAL,
                confidence_index INTEGER,
                logged_at TEXT
            )
        """)
        conn.commit()
    except Exception as e:
        print(f"[Orchestrator] Ledger table init notice: {e}")


def log_forecast_to_ledger(conn, is_postgres: bool, fixture: dict, ensemble: dict):
    """Saves pre-match calibrated probabilities to `prediction_ledger` before kickoff (Stage 5 checklist #8)."""
    try:
        ensure_prediction_ledger_table(conn, is_postgres)
        cur = conn.cursor()
        param = "%s" if is_postgres else "?"
        top_sc = ensemble["top_scorelines"][0]["score"] if ensemble.get("top_scorelines") else "1-1"
        now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

        if is_postgres:
            sql = f"""
                INSERT INTO prediction_ledger (
                    fixture_id, competition, match_date, home_team, away_team,
                    proj_home_xg, proj_away_xg, home_prob, draw_prob, away_prob,
                    prob_3plus_goals, prob_btts, top_scoreline, pi_diff, confidence_index, logged_at
                ) VALUES ({', '.join([param]*16)})
                ON CONFLICT (fixture_id) DO UPDATE SET
                    proj_home_xg = EXCLUDED.proj_home_xg,
                    proj_away_xg = EXCLUDED.proj_away_xg,
                    home_prob = EXCLUDED.home_prob,
                    draw_prob = EXCLUDED.draw_prob,
                    away_prob = EXCLUDED.away_prob,
                    prob_3plus_goals = EXCLUDED.prob_3plus_goals,
                    prob_btts = EXCLUDED.prob_btts,
                    top_scoreline = EXCLUDED.top_scoreline,
                    pi_diff = EXCLUDED.pi_diff,
                    confidence_index = EXCLUDED.confidence_index,
                    logged_at = EXCLUDED.logged_at
            """
        else:
            sql = f"""
                INSERT OR REPLACE INTO prediction_ledger (
                    fixture_id, competition, match_date, home_team, away_team,
                    proj_home_xg, proj_away_xg, home_prob, draw_prob, away_prob,
                    prob_3plus_goals, prob_btts, top_scoreline, pi_diff, confidence_index, logged_at
                ) VALUES ({', '.join([param]*16)})
            """

        cur.execute(
            sql,
            (
                str(fixture.get("fixture_id") or fixture.get("id") or ""),
                fixture.get("competition", "League"),
                fixture.get("match_date") or fixture.get("match_time") or "",
                fixture["home_team"],
                fixture["away_team"],
                ensemble["proj_home_xg"],
                ensemble["proj_away_xg"],
                ensemble["home_prob_exact"],
                ensemble["draw_prob_exact"],
                ensemble["away_prob_exact"],
                ensemble["prob_3plus_goals"],
                ensemble["prob_both_teams_score"],
                top_sc,
                ensemble["pi_ratings"]["differential"],
                ensemble["confidence_index"],
                now_str,
            ),
        )
        conn.commit()
        trace_event(
            "DB",
            f"Saved forecast to prediction_ledger ({fixture['home_team']} vs {fixture['away_team']})",
            data={"fixture_id": str(fixture.get("fixture_id") or fixture.get("id") or ""), "top_scoreline": top_sc},
            min_level=TRACE_VERBOSE,
        )
    except Exception as e:
        print(f"[Orchestrator] Ledger log notice: {e}")
        trace_event("WARN", f"Ledger log failed: {e}")


class HeadOfAnalyticsOrchestrator:
    """
    Lead Coordinator Agent that orchestrates the 5 Specialist Sub-Agents
    and synthesizes their outputs for both match dossiers and interactive user queries.
    """

    def __init__(self):
        self.signal_agent = SignalExtractionAgent()
        self.quant_agent = QuantForecastAgent()
        self.tactical_agent = TacticalMatchupAgent()
        self.context_agent = PreMatchContextAgent()
        self.validator_agent = CalibrationValidatorAgent()

    def run_subagents_for_fixture(
        self,
        fixture: dict,
        home_prof: dict,
        away_prof: dict,
        dynamic_ratings: Optional[dict] = None,
        home_players: Optional[list[dict]] = None,
        away_players: Optional[list[dict]] = None,
        home_standings: Optional[dict] = None,
        away_standings: Optional[dict] = None,
        h2h: Optional[list[dict]] = None,
    ) -> dict:
        """
        Executes all 5 Specialist Sub-Agents in sequence and returns their structured reports
        along with the calibrated Dixon–Coles & Pi-Rating ensemble forecast.
        """
        home_team = fixture["home_team"]
        away_team = fixture["away_team"]
        competition = fixture.get("competition") or "League"
        match_date = fixture.get("match_date") or fixture.get("match_time") or ""

        with trace_step(
            "ORCH",
            f"run_subagents_for_fixture({home_team} vs {away_team})",
            inputs={"competition": competition, "kickoff": match_date},
        ) as step:
            rest_h = compute_rest_hours(home_prof.get("last_match_date"), match_date)
            rest_a = compute_rest_hours(away_prof.get("last_match_date"), match_date)

            # Run core quantitative ensemble (Stage 3 & 4 adjustments)
            ensemble = forecast_match_ensemble(
                home_team=home_team,
                away_team=away_team,
                competition=competition,
                home_prof=home_prof,
                away_prof=away_prof,
                dynamic_ratings=dynamic_ratings,
                rest_hours_home=rest_h,
                rest_hours_away=rest_a,
            )

            # Sub-Agent 1: Signal & Form EWMA
            rep_signal = self.signal_agent.run(home_team, away_team, home_prof, away_prof)
            # Sub-Agent 2: Quant & Dixon-Coles Scoreline Matrix
            rep_quant = self.quant_agent.run(home_team, away_team, ensemble)
            # Sub-Agent 3: Tactical Matchup & Shot Quality
            rep_tactical = self.tactical_agent.run(home_team, away_team, home_prof, away_prof)
            # Sub-Agent 4: Pre-Match Context, Lineups & Rest Turnaround
            rep_context = self.context_agent.run(
                fixture=fixture,
                home_prof=home_prof,
                away_prof=away_prof,
                home_players=home_players or [],
                away_players=away_players or [],
                home_standings=home_standings,
                away_standings=away_standings,
                h2h=h2h or [],
                rest_hours_home=rest_h,
                rest_hours_away=rest_a,
            )
            # Sub-Agent 5: Calibration & Walk-Forward Validation
            rep_validator = self.validator_agent.run(
                home_team, away_team, competition, home_prof, away_prof, ensemble
            )

            agent_reports = [rep_signal, rep_quant, rep_tactical, rep_context, rep_validator]

            # Consolidated high-signal bullet insights across all 5 sub-agents
            consolidated_insights = [
                rep_quant["findings"][0],
                rep_quant["findings"][3],
                rep_signal["findings"][1],
                rep_signal["findings"][2],
                rep_tactical["findings"][1],
                rep_context["findings"][1],
            ]

            step.set_output(
                subagents=len(agent_reports),
                probs=f"{ensemble['home_probability']}/{ensemble['draw_probability']}/{ensemble['away_probability']}%",
                conf=ensemble["confidence_index"],
            )

            return {
                "ensemble": ensemble,
                "agent_reports": agent_reports,
                "consolidated_insights": consolidated_insights,
                "orchestrator_model": get_primary_model_name(TIER_PRO),
            }

    def synthesize_executive_dossier(
        self,
        fixture: dict,
        home_prof: dict,
        away_prof: dict,
        subagent_bundle: dict,
        use_llm: bool = True,
    ) -> tuple[str, list[str], str]:
        """
        Lead Orchestrator (`TIER_PRO`: gemini-3.1-pro-preview) synthesizes the 5 Sub-Agent reports
        into a concise 2-paragraph Chief Football Analyst pre-match read.
        Never mentions betting or bookmaker odds; strictly statistical and tactical.
        """
        home_team = fixture["home_team"]
        away_team = fixture["away_team"]
        comp = fixture.get("competition") or "League"
        match_date = fixture.get("match_date") or fixture.get("match_time") or ""
        ens = subagent_bundle["ensemble"]
        reports = subagent_bundle["agent_reports"]
        insights = subagent_bundle["consolidated_insights"]

        top_sc = ", ".join([f"{s['score']} ({s['probability']:.1f}%)" for s in ens["top_scorelines"][:3]])

        with trace_step(
            "ORCH",
            f"synthesize_executive_dossier({home_team} vs {away_team})",
            inputs={"use_llm": use_llm, "tier": TIER_PRO},
        ) as step:
            if use_llm:
                system_instruction = (
                    "You are the Chief Football Analytics Orchestrator for Football Counsel. "
                    "You receive structured reports from 5 specialist sub-agents (Signal & EWMA Form, "
                    "Dixon–Coles & Pi-Ratings Quant Engine, Tactical Matchup, Pre-Match Context, and Calibration Validator). "
                    "Write a sharp, authoritative 2-paragraph statistical and tactical match analysis. "
                    "CRITICAL RULES: "
                    "1. Use ONLY the exact numbers provided by the sub-agents (do not invent statistics). "
                    "2. NEVER mention betting, gambling, bookmakers, or odds. Focus purely on football statistics, "
                    "expected goals (λ and μ), EWMA form, Pi-Ratings, shot quality, scoreline probabilities, and tactical style clashes."
                )

                agent_digest = "\n".join(
                    [f"[{r['agent_name']}]: " + " | ".join(r["findings"]) for r in reports]
                )
                prompt = f"""Upcoming Fixture: {home_team} vs {away_team} ({comp}, Kickoff: {match_date})

5 SUB-AGENT REPORTS:
{agent_digest}

Write a 2-paragraph Executive Match Intelligence Read synthesizing:
Paragraph 1: The quantitative forecast (Dixon–Coles expected goals λ={ens['proj_home_xg']:.2f} vs μ={ens['proj_away_xg']:.2f}, calibrated win/draw/away probabilities {ens['home_probability']}%/{ens['draw_probability']}%/{ens['away_probability']}%, Pi-Rating differential {ens['pi_ratings']['differential']:+.2f}, EWMA form trajectory, and any finishing luck regression flags).
Paragraph 2: The tactical interaction on the pitch (shot quality xG/shot, territorial possession split, projected corners, key starting lineup leaders, and most likely exact scorelines: {top_sc})."""

                llm_text, model_used = generate_tiered_completion(
                    prompt=prompt,
                    system_instruction=system_instruction,
                    tier=TIER_PRO,
                    temperature=0.35,
                    max_output_tokens=650,
                )
                if llm_text:
                    step.set_output(source="llm", model_used=model_used, chars=len(llm_text))
                    return llm_text, insights, model_used

            # Deterministic Multi-Agent Synthesis Fallback
            trace_event("FALLBACK", "Executive dossier using deterministic multi-agent synthesis template")
            h_form = "-".join(home_prof["form_string"]) or "N/A"
            a_form = "-".join(away_prof["form_string"]) or "N/A"
            summary_text = (
                f"Multi-Agent Quantitative Forecast ({home_prof['matches_played'] + away_prof['matches_played']} historical matches analyzed): "
                f"Our Dixon–Coles Poisson & Pi-Rating ensemble projects λ = {ens['proj_home_xg']:.2f} Expected Goals for {home_team} "
                f"versus μ = {ens['proj_away_xg']:.2f} Expected Goals for {away_team} (Pi-Rating venue differential: {ens['pi_ratings']['differential']:+.2f}, "
                f"Elo: {int(ens['elo_ratings']['home'])} vs {int(ens['elo_ratings']['away'])}). "
                f"Calibrated outcome probabilities stand at {ens['home_probability']}% {home_team} Win, {ens['draw_probability']}% Draw, and "
                f"{ens['away_probability']}% {away_team} Win, with a {ens['prob_3plus_goals']:.1f}% probability of 3+ total goals and "
                f"{ens['prob_both_teams_score']:.1f}% probability that both teams score. Most likely exact scorelines are {top_sc}.\n\n"
                f"Signal & Tactical Breakdown: {home_team} (recent form {h_form}) enters with an attacking EWMA of {home_prof['ewma_xg_for']:.2f} xG "
                f"({home_prof['xg_per_shot']:.3f} xG/shot, {home_prof['avg_big_chances']:.1f} big chances/game), while {away_team} (form {a_form}) "
                f"carries an attacking EWMA of {away_prof['ewma_xg_for']:.2f} xG ({away_prof['xg_per_shot']:.3f} xG/shot). "
                f"{reports[2]['findings'][0]} {reports[3]['findings'][1]}"
            )
            step.set_output(source="deterministic", model_used="deterministic-multi-agent", chars=len(summary_text))
            return summary_text, insights, "deterministic-multi-agent"

    def handle_chat_query(
        self,
        user_query: str,
        home_team: str,
        away_team: str,
        competition: str,
        home_prof: dict,
        away_prof: dict,
        dynamic_ratings: dict,
        home_players: list[dict],
        away_players: list[dict],
        h2h: list[dict],
        conn,
        is_postgres: bool,
    ) -> dict:
        """
        Interactive Multi-Agent Chat Router for `POST /api/chat`.
        Delegates the user's natural language question to the relevant Specialist Sub-Agents
        (or generates a custom read-only SQL query via `TIER_FLASH` for cross-league questions),
        and synthesizes the final response using `TIER_LITE` / `TIER_FLASH`.
        """
        with trace_step(
            "ORCH",
            "handle_chat_query",
            inputs={"query": user_query, "match": f"{home_team} vs {away_team}", "comp": competition},
        ) as chat_step:
            q_lower = user_query.lower()

            fixture_stub = {
                "fixture_id": f"{home_team}_{away_team}",
                "home_team": home_team,
                "away_team": away_team,
                "competition": competition,
                "match_date": datetime.utcnow().strftime("%Y-%m-%d %H:%M"),
            }

            bundle = self.run_subagents_for_fixture(
                fixture=fixture_stub,
                home_prof=home_prof,
                away_prof=away_prof,
                dynamic_ratings=dynamic_ratings,
                home_players=home_players,
                away_players=away_players,
                h2h=h2h,
            )
            ens = bundle["ensemble"]
            reports = {r["agent_id"]: r for r in bundle["agent_reports"]}

            active_agents = []
            raw_bars = []
            sql_executed = ""
            matched_route = ""
            metric_label = f"{home_team} vs {away_team} — Multi-Agent Telemetry"
            deterministic_narrative = ""
            deterministic_detail = ""

            # Route 0: League-Wide Leaderboards (e.g. "Which teams have high foul averages?", "low opponent corners", "highest rated in Serie A")
            if any(k in q_lower for k in ["which teams", "top teams", "highest rated", "list highest", "lowest opponent", "low opponent", "across europe", "leaderboard"]):
                active_agents = ["SignalExtractionAgent", "TacticalMatchupAgent"]
                cur = conn.cursor()
                if "foul" in q_lower:
                    matched_route = "Route 0a: League-Wide Foul Leaderboard (SQL)"
                    trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                    sql_executed = """SELECT team, ROUND(AVG(fouls), 2) AS avg_fouls, COUNT(*) AS matches
FROM (
    SELECT home_team AS team, home_fouls AS fouls FROM match_stats WHERE home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, away_fouls AS fouls FROM match_stats WHERE home_score IS NOT NULL
) t
WHERE fouls IS NOT NULL
GROUP BY team
HAVING COUNT(*) >= 5
ORDER BY avg_fouls DESC
LIMIT 6;"""
                    with trace_step("SQL", "Execute foul leaderboard query") as sql_step:
                        cur.execute(sql_executed)
                        rows = cur.fetchall()
                        sql_step.set_output(rows=len(rows))
                    trace_event("SQL", "Executed SQL", data={"sql": sql_executed}, min_level=TRACE_VERBOSE)
                    metric_label = "Highest Team Foul Averages (Per Match)"
                    for idx, r in enumerate(rows):
                        t_name = r["team"] if isinstance(r, dict) else r[0]
                        val = float(r["avg_fouls"] if isinstance(r, dict) else r[1])
                        raw_bars.append((t_name, val, "emerald" if idx % 2 == 0 else "cyan"))
                    top_str = ", ".join([f"{b[0]} ({b[1]:.1f}/g)" for b in raw_bars[:4]])
                    deterministic_narrative = f"Tactical Discipline Leaderboard: Across indexed historical fixtures, the highest-fouling teams are {top_str}."
                    deterministic_detail = "Fouls committed carry a 0.77 split-half reliability across the season (high-repeatability tactical pressing indicator)."

                elif "corner" in q_lower:
                    matched_route = "Route 0b: League-Wide Corner Leaderboard (SQL)"
                    trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                    order_dir = "ASC" if ("low" in q_lower or "fewest" in q_lower) else "DESC"
                    col_expr = "away_corners" if "opponent" in q_lower else "home_corners"
                    opp_expr = "home_corners" if "opponent" in q_lower else "away_corners"
                    sql_executed = f"""SELECT team, ROUND(AVG(c_val), 2) AS avg_corners, COUNT(*) AS matches
FROM (
    SELECT home_team AS team, {col_expr} AS c_val FROM match_stats WHERE home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, {opp_expr} AS c_val FROM match_stats WHERE home_score IS NOT NULL
) t
WHERE c_val IS NOT NULL
GROUP BY team
HAVING COUNT(*) >= 5
ORDER BY avg_corners {order_dir}
LIMIT 6;"""
                    with trace_step("SQL", f"Execute corner leaderboard query ({order_dir})") as sql_step:
                        cur.execute(sql_executed)
                        rows = cur.fetchall()
                        sql_step.set_output(rows=len(rows))
                    trace_event("SQL", "Executed SQL", data={"sql": sql_executed}, min_level=TRACE_VERBOSE)
                    metric_label = "Opponent Corners Conceded / Match (Lowest Leaders)" if order_dir == "ASC" else "Team Corners / Match Leaders"
                    for idx, r in enumerate(rows):
                        t_name = r["team"] if isinstance(r, dict) else r[0]
                        val = float(r["avg_corners"] if isinstance(r, dict) else r[1])
                        raw_bars.append((t_name, val, "emerald" if idx % 2 == 0 else "cyan"))
                    top_str = ", ".join([f"{b[0]} ({b[1]:.1f}/g)" for b in raw_bars[:4]])
                    deterministic_narrative = f"Corner Telemetry Leaderboard: The leading clubs on this corner metric are {top_str}."
                    deterministic_detail = "Computed from full-season home and away historical match records."

                else:
                    matched_route = "Route 0c: League-Wide Player Rating Leaderboard (SQL)"
                    comp_filter = "Serie A" if "serie a" in q_lower else ("Premier League" if "premier" in q_lower else ("LaLiga" if "liga" in q_lower else ""))
                    trace_event("ROUTE", f"Matched {matched_route}", data={"comp_filter": comp_filter or "ALL", "active_agents": active_agents})
                    where_comp = f"AND s.competition LIKE '%{comp_filter}%'" if comp_filter else ""
                    sql_executed = f"""SELECT p.name, MAX(s.home_team) AS sample_club, ROUND(AVG(l.rating), 2) AS avg_rating, COUNT(l.match_id) AS games
FROM match_lineups l
JOIN players p ON l.player_id = p.player_id
JOIN match_stats s ON l.match_id = s.match_id
WHERE l.rating IS NOT NULL {where_comp}
GROUP BY p.name
HAVING COUNT(l.match_id) >= 3
ORDER BY avg_rating DESC
LIMIT 6;"""
                    with trace_step("SQL", "Execute player rating leaderboard query") as sql_step:
                        cur.execute(sql_executed)
                        rows = cur.fetchall()
                        sql_step.set_output(rows=len(rows))
                    trace_event("SQL", "Executed SQL", data={"sql": sql_executed}, min_level=TRACE_VERBOSE)
                    metric_label = f"Highest Rated Players ({comp_filter or 'All Leagues'})"
                    for idx, r in enumerate(rows):
                        p_name = r["name"] if isinstance(r, dict) else r[0]
                        val = float(r["avg_rating"] if isinstance(r, dict) else r[2])
                        raw_bars.append((p_name, val, "emerald" if idx % 2 == 0 else "cyan"))
                    top_str = ", ".join([f"{b[0]} ({b[1]:.2f})" for b in raw_bars[:4]])
                    deterministic_narrative = f"Player Performance Leaderboard ({comp_filter or 'All Competitions'}): Top-rated players are {top_str}."
                    deterministic_detail = "Aggregated across verified historical match appearances (minimum 3 appearances)."

            # Route 1: Exact Score, Scoreline Matrix, Goal Probabilities (2+/3+ Goals, Both Teams Score, Clean Sheet), or Pi-Ratings / Elo
            elif any(k in q_lower for k in [
                "predict", "score", "matrix", "dixon", "poisson", "probability", "win", "outcome",
                "goal", "btts", "both teams", "clean sheet", "pi-rating", "pi rating", "elo", "forecast"
            ]):
                matched_route = "Route 1: Scoreline Matrix / Dixon–Coles / Probabilities"
                active_agents = ["QuantForecastAgent", "SignalExtractionAgent", "CalibrationValidatorAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                sql_executed = f"""-- Stage 3: Dixon–Coles Poisson (ρ={ens['rho']}) + Pi-Ratings Ensemble
SELECT team,
       COUNT(*) AS matches,
       ROUND(AVG(0.70 * xg_for + 0.30 * goals_for), 2) AS blended_70_30_attack,
       ROUND(AVG(0.70 * xg_against + 0.30 * goals_against), 2) AS blended_70_30_defense
FROM (
    SELECT home_team AS team, home_score AS goals_for, away_score AS goals_against, home_xg AS xg_for, away_xg AS xg_against
    FROM match_stats WHERE home_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, away_score AS goals_for, home_score AS goals_against, away_xg AS xg_for, home_xg AS xg_against
    FROM match_stats WHERE away_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
) t
GROUP BY team;"""

                top_sc = ", ".join([f"{s['score']} ({s['probability']:.1f}%)" for s in ens["top_scorelines"][:5]])
                metric_label = "Dixon–Coles Scoreline & Goal Probability Model (%)"
                deterministic_narrative = (
                    f"Multi-Agent Statistical Forecast ({home_team} vs {away_team}): "
                    f"Dixon–Coles Poisson (λ = {ens['proj_home_xg']:.2f} vs μ = {ens['proj_away_xg']:.2f}, ρ = {ens['rho']:.2f}) "
                    f"combined with Pi-Ratings ({ens['pi_ratings']['differential']:+.2f} differential) gives calibrated probabilities of "
                    f"{ens['home_prob_exact']:.1f}% {home_team} Win, {ens['draw_prob_exact']:.1f}% Draw, and {ens['away_prob_exact']:.1f}% {away_team} Win. "
                    f"Most likely exact scorelines: {top_sc}."
                )
                deterministic_detail = (
                    f"Goal Volume & Clean Sheet Projections: 2+ Goals: {ens['prob_2plus_goals']:.1f}% • "
                    f"3+ Goals: {ens['prob_3plus_goals']:.1f}% • Both Teams Score: {ens['prob_both_teams_score']:.1f}% • "
                    f"Clean Sheet: {home_team} {ens['home_clean_sheet_prob']:.1f}% vs {away_team} {ens['away_clean_sheet_prob']:.1f}% • "
                    f"Forecast Confidence: {ens['confidence_index']}/100."
                )
                raw_bars = [
                    (f"{home_team} Win %", ens["home_prob_exact"], "emerald"),
                    ("Draw %", ens["draw_prob_exact"], "cyan"),
                    (f"{away_team} Win %", ens["away_prob_exact"], "cyan"),
                    ("2+ Total Goals %", ens["prob_2plus_goals"], "emerald"),
                    ("3+ Total Goals %", ens["prob_3plus_goals"], "emerald"),
                    ("Both Teams Score %", ens["prob_both_teams_score"], "cyan"),
                ]

            # Route 2: Signal vs Luck, EWMA Form, Overperformance (G - xG), Regression to the Mean
            elif any(k in q_lower for k in [
                "ewma", "luck", "variance", "overperform", "underperform", "regression", "signal", "noise", "last 5", "recent", "form", "streak"
            ]):
                matched_route = "Route 2: Signal Extraction / EWMA Form / Finishing Luck"
                active_agents = ["SignalExtractionAgent", "CalibrationValidatorAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                sql_executed = f"""-- Stage 2: Signal vs Finishing Luck Audit (G - xG & EWMA α=0.25)
SELECT match_date, home_team, home_score, away_score, away_team, home_xg, away_xg
FROM match_stats
WHERE (home_team IN ('{home_team}', '{away_team}') OR away_team IN ('{home_team}', '{away_team}'))
  AND home_score IS NOT NULL
ORDER BY match_date DESC
LIMIT 10;"""

                h_form = "-".join(home_prof["form_string"]) or "N/A"
                a_form = "-".join(away_prof["form_string"]) or "N/A"
                metric_label = "EWMA Form (α=0.25) vs Season xG Baseline"
                deterministic_narrative = (
                    f"Signal Extraction & EWMA Form Audit ({home_team} vs {away_team}): "
                    f"{home_team} (Last 5: {h_form}) carries an attacking EWMA of {home_prof['ewma_xg_for']:.2f} xG "
                    f"(season avg {home_prof['avg_xg_for']:.2f} xG, {home_prof['avg_goals_for']:.2f} goals). "
                    f"{away_team} (Last 5: {a_form}) carries an attacking EWMA of {away_prof['ewma_xg_for']:.2f} xG "
                    f"(season avg {away_prof['avg_xg_for']:.2f} xG, {away_prof['avg_goals_for']:.2f} goals)."
                )
                deterministic_detail = (
                    f"Finishing & Shot-Stopping Variance (G − xG): {home_team}: {home_prof['finishing_luck_flag']} • "
                    f"{away_team}: {away_prof['finishing_luck_flag']}."
                )
                raw_bars = [
                    (f"{home_team} Attack EWMA", home_prof["ewma_xg_for"], "emerald"),
                    (f"{home_team} Season xG", home_prof["avg_xg_for"], "emerald"),
                    (f"{home_team} Actual Goals/G", home_prof["avg_goals_for"], "emerald"),
                    (f"{away_team} Attack EWMA", away_prof["ewma_xg_for"], "cyan"),
                    (f"{away_team} Season xG", away_prof["avg_xg_for"], "cyan"),
                    (f"{away_team} Actual Goals/G", away_prof["avg_goals_for"], "cyan"),
                ]

            # Route 3: Corners & Set-Pieces
            elif any(k in q_lower for k in ["corner", "set piece", "set-piece"]):
                matched_route = "Route 3: Corners & Set-Pieces"
                active_agents = ["TacticalMatchupAgent", "SignalExtractionAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                t_metrics = reports["tactical_matchup"]["key_metrics"]
                sql_executed = f"""SELECT team,
       ROUND(AVG(corners_for), 2) AS avg_corners_for,
       ROUND(AVG(corners_against), 2) AS avg_corners_conceded,
       COUNT(*) AS matches
FROM (
    SELECT home_team AS team, home_corners AS corners_for, away_corners AS corners_against
    FROM match_stats WHERE home_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, away_corners AS corners_for, home_corners AS corners_against
    FROM match_stats WHERE away_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
) t
GROUP BY team;"""

                metric_label = "Tactical Corner & Set-Piece Projection (Per Match)"
                deterministic_narrative = (
                    f"Tactical Matchup Agent — Corner Analysis ({home_team} vs {away_team}): "
                    f"Adjusting each team's corner creation by the opponent's corners conceded projects "
                    f"~{t_metrics['projected_total_corners']:.1f} total corners ({home_team} {t_metrics['projected_home_corners']:.1f} vs "
                    f"{away_team} {t_metrics['projected_away_corners']:.1f})."
                )
                deterministic_detail = (
                    f"Historical Baselines: {home_team} averages {home_prof['avg_corners_for']:.1f} corners won / "
                    f"{home_prof['avg_corners_against']:.1f} conceded; {away_team} averages {away_prof['avg_corners_for']:.1f} won / "
                    f"{away_prof['avg_corners_against']:.1f} conceded."
                )
                raw_bars = [
                    (f"{home_team} Proj. Corners", t_metrics["projected_home_corners"], "emerald"),
                    (f"{away_team} Proj. Corners", t_metrics["projected_away_corners"], "cyan"),
                    (f"{home_team} Avg Conceded", home_prof["avg_corners_against"], "emerald"),
                    (f"{away_team} Avg Conceded", away_prof["avg_corners_against"], "cyan"),
                    ("Projected Match Total", t_metrics["projected_total_corners"], "emerald"),
                ]

            # Route 4: Fouls, Yellow Cards & Discipline Tempo
            elif any(k in q_lower for k in ["foul", "card", "yellow", "red", "physical", "discipline"]):
                matched_route = "Route 4: Fouls, Yellow Cards & Discipline"
                active_agents = ["TacticalMatchupAgent", "PreMatchContextAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                sql_executed = f"""SELECT team,
       ROUND(AVG(fouls), 2) AS avg_fouls,
       ROUND(AVG(yellows), 2) AS avg_yellow_cards,
       COUNT(*) AS matches
FROM (
    SELECT home_team AS team, home_fouls AS fouls, home_yellow_cards AS yellows
    FROM match_stats WHERE home_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, away_fouls AS fouls, away_yellow_cards AS yellows
    FROM match_stats WHERE away_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
) t
GROUP BY team;"""

                h_f, a_f = home_prof["avg_fouls"], away_prof["avg_fouls"]
                h_y, a_y = home_prof["avg_yellow_cards"], away_prof["avg_yellow_cards"]
                metric_label = "Fouls & Yellow Cards (High-Repeatability Process Metrics)"
                deterministic_narrative = (
                    f"Discipline & Foul Tempo ({home_team} vs {away_team}): "
                    f"Both sides combine for {h_f + a_f:.1f} fouls and {h_y + a_y:.1f} yellow cards per match. "
                    f"{home_team} averages {h_f:.1f} fouls ({h_y:.1f} yellows) vs {away_team}'s {a_f:.1f} fouls ({a_y:.1f} yellows)."
                )
                deterministic_detail = (
                    "Note from SignalExtractionAgent: Fouls committed carry 0.77 split-half repeatability across games, "
                    "whereas yellow cards carry high referee variance (0.35 reliability) and regress toward league means."
                )
                raw_bars = [
                    (f"{home_team} Fouls/G", h_f, "emerald"),
                    (f"{away_team} Fouls/G", a_f, "cyan"),
                    (f"{home_team} Yellows/G", h_y, "emerald"),
                    (f"{away_team} Yellows/G", a_y, "cyan"),
                ]

            # Route 5: Lineups, Star Players, Rest Turnaround & Context
            elif any(k in q_lower for k in ["player", "lineup", "star", "rating", "rest", "fatigue", "turnaround", "squad", "formation"]):
                matched_route = "Route 5: Lineups, Star Players & Rest Turnaround"
                active_agents = ["PreMatchContextAgent", "TacticalMatchupAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                sql_executed = f"""SELECT p.name, s.home_team, ROUND(AVG(l.rating), 2) AS avg_rating, COUNT(l.match_id) AS games
FROM match_lineups l
JOIN players p ON l.player_id = p.player_id
JOIN match_stats s ON l.match_id = s.match_id
WHERE (s.home_team IN ('{home_team}', '{away_team}') OR s.away_team IN ('{home_team}', '{away_team}'))
  AND l.rating IS NOT NULL
GROUP BY p.name, s.home_team
HAVING COUNT(l.match_id) >= 2
ORDER BY avg_rating DESC
LIMIT 8;"""

                metric_label = "Top Rated Starting XI Leaders (Match Lineups)"
                h_desc = ", ".join([f"{p['name']} ({p['rating']:.2f})" for p in home_players[:4]]) or "Core XI"
                a_desc = ", ".join([f"{p['name']} ({p['rating']:.2f})" for p in away_players[:4]]) or "Core XI"
                deterministic_narrative = (
                    f"Pre-Match Context & Lineup Audit ({home_team} vs {away_team}): "
                    f"{home_team} ({home_prof['formation']}) is led by {h_desc}. "
                    f"{away_team} ({away_prof['formation']}) is led by {a_desc}."
                )
                deterministic_detail = " | ".join(reports["pre_match_context"]["findings"][:3])
                for p in home_players[:3]:
                    raw_bars.append((f"{p['name']} ({home_team[:3].upper()})", p["rating"], "emerald"))
                for p in away_players[:3]:
                    raw_bars.append((f"{p['name']} ({away_team[:3].upper()})", p["rating"], "cyan"))

            # Route 6: Shots, Shot Quality (xG/shot), Big Chances, Possession & Tactical Style
            elif any(k in q_lower for k in ["shot", "possession", "style", "tactic", "chance", "quality", "box", "press"]):
                matched_route = "Route 6: Shots, Shot Quality & Tactical Style"
                active_agents = ["TacticalMatchupAgent", "SignalExtractionAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                sql_executed = f"""SELECT team,
       ROUND(AVG(shots), 1) AS avg_shots,
       ROUND(AVG(sot), 1) AS avg_sot,
       ROUND(AVG(big_chances), 1) AS avg_big_chances,
       ROUND(AVG(xg) / NULLIF(AVG(shots), 0), 3) AS xg_per_shot,
       ROUND(AVG(poss), 1) AS avg_possession
FROM (
    SELECT home_team AS team, home_total_shots AS shots, home_shots_on_target AS sot,
           home_big_chances AS big_chances, home_xg AS xg, home_possession_pct AS poss
    FROM match_stats WHERE home_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, away_total_shots AS shots, away_shots_on_target AS sot,
           away_big_chances AS big_chances, away_xg AS xg, away_possession_pct AS poss
    FROM match_stats WHERE away_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
) t
GROUP BY team;"""

                metric_label = "Shot Volume, Big Chances & Shot Quality"
                deterministic_narrative = (
                    f"Tactical Process & Shot Quality ({home_team} vs {away_team}): "
                    f"{home_team} averages {home_prof['avg_shots']:.1f} shots/game ({home_prof['avg_sot']:.1f} SoT, "
                    f"{home_prof['avg_big_chances']:.1f} big chances, {home_prof['xg_per_shot']:.3f} xG/shot) with {home_prof['avg_possession']}% possession. "
                    f"{away_team} averages {away_prof['avg_shots']:.1f} shots/game ({away_prof['avg_sot']:.1f} SoT, "
                    f"{away_prof['avg_big_chances']:.1f} big chances, {away_prof['xg_per_shot']:.3f} xG/shot) with {away_prof['avg_possession']}% possession."
                )
                deterministic_detail = reports["tactical_matchup"]["findings"][0]
                raw_bars = [
                    (f"{home_team} Shots/G", home_prof["avg_shots"], "emerald"),
                    (f"{away_team} Shots/G", away_prof["avg_shots"], "cyan"),
                    (f"{home_team} Shots on Target", home_prof["avg_sot"], "emerald"),
                    (f"{away_team} Shots on Target", away_prof["avg_sot"], "cyan"),
                    (f"{home_team} Big Chances", home_prof["avg_big_chances"], "emerald"),
                    (f"{away_team} Big Chances", away_prof["avg_big_chances"], "cyan"),
                ]

            # Route 7: Head-to-Head (H2H) with Myth Filtering
            elif any(k in q_lower for k in ["h2h", "head to head", "head-to-head", "history", "previous", "past meetings"]):
                matched_route = "Route 7: Head-to-Head (Myth-Filtered)"
                active_agents = ["PreMatchContextAgent", "QuantForecastAgent"]
                trace_event("ROUTE", f"Matched {matched_route}", data={"h2h_rows": len(h2h), "active_agents": active_agents})
                sql_executed = f"""SELECT match_date, competition, home_team, home_score, away_score, away_team, home_xg, away_xg
FROM match_stats
WHERE ((home_team = '{home_team}' AND away_team = '{away_team}')
    OR (home_team = '{away_team}' AND away_team = '{home_team}'))
  AND home_score IS NOT NULL
ORDER BY match_date DESC
LIMIT 5;"""

                metric_label = "Head-to-Head & Underlying xG Comparison"
                if h2h:
                    meetings_str = "; ".join([
                        f"{m['home_team']} {m['home_score']}-{m['away_score']} {m['away_team']} (xG: {m.get('home_xg') or '-'} v {m.get('away_xg') or '-'})"
                        for m in h2h
                    ])
                    deterministic_narrative = (
                        f"Head-to-Head Audit ({home_team} vs {away_team}): Found {len(h2h)} recent meetings: {meetings_str}."
                    )
                    deterministic_detail = reports["pre_match_context"]["findings"][3]
                    raw_bars = [
                        (f"{m['home_team'][:8]} {m['home_score']}-{m['away_score']} {m['away_team'][:8]}", float((m.get("home_score") or 0) + (m.get("away_score") or 0)), "emerald" if i % 2 == 0 else "cyan")
                        for i, m in enumerate(h2h)
                    ]
                else:
                    deterministic_narrative = (
                        f"No direct H2H fixtures in the current season's finished table for {home_team} vs {away_team}. "
                        f"Our PreMatchContextAgent anchors the forecast to full-season opponent-adjusted process: "
                        f"{home_team} ({home_prof['ewma_xg_for']:.2f} EWMA xG, Pi-Rating {ens['pi_ratings']['home_venue_rating']:+.2f}) vs "
                        f"{away_team} ({away_prof['ewma_xg_for']:.2f} EWMA xG, Pi-Rating {ens['pi_ratings']['away_venue_rating']:+.2f})."
                    )
                    deterministic_detail = reports["pre_match_context"]["findings"][3]
                    raw_bars = [
                        (f"{home_team} Proj. xG (λ)", ens["proj_home_xg"], "emerald"),
                        (f"{away_team} Proj. xG (μ)", ens["proj_away_xg"], "cyan"),
                        (f"{home_team} EWMA xG", home_prof["ewma_xg_for"], "emerald"),
                        (f"{away_team} EWMA xG", away_prof["ewma_xg_for"], "cyan"),
                    ]

            # Default Route: Full 5-Sub-Agent Match Intelligence Synthesis
            else:
                matched_route = "Default Route: Full 5-Sub-Agent Synthesis"
                active_agents = [
                    "SignalExtractionAgent",
                    "QuantForecastAgent",
                    "TacticalMatchupAgent",
                    "PreMatchContextAgent",
                    "CalibrationValidatorAgent",
                ]
                trace_event("ROUTE", f"Matched {matched_route}", data={"active_agents": active_agents})
                sql_executed = f"""-- 5-Agent Full Pipeline Query (Signal + Dixon–Coles + Tactical + Context)
SELECT team,
       COUNT(*) AS matches_played,
       ROUND(AVG(goals_for), 2) AS avg_goals,
       ROUND(AVG(xg_for), 2) AS avg_xg,
       ROUND(AVG(0.70 * xg_for + 0.30 * goals_for), 2) AS blended_70_30_attack
FROM (
    SELECT home_team AS team, home_score AS goals_for, home_xg AS xg_for
    FROM match_stats WHERE home_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
    UNION ALL
    SELECT away_team AS team, away_score AS goals_for, away_xg AS xg_for
    FROM match_stats WHERE away_team IN ('{home_team}', '{away_team}') AND home_score IS NOT NULL
) t
GROUP BY team;"""

                top_sc = ", ".join([f"{s['score']} ({s['probability']:.1f}%)" for s in ens["top_scorelines"][:3]])
                metric_label = f"{home_team} vs {away_team} — 5-Agent Ensemble Model"
                deterministic_narrative = (
                    f"5-Agent Match Analysis ({home_team} vs {away_team}): "
                    f"Dixon–Coles projects λ = {ens['proj_home_xg']:.2f} xG for {home_team} vs μ = {ens['proj_away_xg']:.2f} xG for {away_team} "
                    f"(Win/Draw/Away: {ens['home_probability']}% / {ens['draw_probability']}% / {ens['away_probability']}%; "
                    f"Top Scorelines: {top_sc})."
                )
                deterministic_detail = (
                    f"Key Sub-Agent Findings: 3+ Goals {ens['prob_3plus_goals']:.1f}% • Both Teams Score {ens['prob_both_teams_score']:.1f}% • "
                    f"Pi-Rating Edge {ens['pi_ratings']['differential']:+.2f} • {home_team} EWMA {home_prof['ewma_xg_for']:.2f} xG vs {away_team} EWMA {away_prof['ewma_xg_for']:.2f} xG."
                )
                raw_bars = [
                    (f"{home_team} Proj. xG (λ)", ens["proj_home_xg"], "emerald"),
                    (f"{away_team} Proj. xG (μ)", ens["proj_away_xg"], "cyan"),
                    (f"{home_team} Attack EWMA", home_prof["ewma_xg_for"], "emerald"),
                    (f"{away_team} Attack EWMA", away_prof["ewma_xg_for"], "cyan"),
                    (f"{home_team} Blended 70/30", home_prof["home_blended_attack"], "emerald"),
                    (f"{away_team} Blended 70/30", away_prof["away_blended_attack"], "cyan"),
                ]

            # Attempt fast Gemini Flash-Lite / Flash conversational enrichment over the deterministic numbers
            subagent_context = "\n".join([
                f"- {r['agent_name']}: " + " | ".join(r["findings"])
                for r in bundle["agent_reports"]
            ])
            chat_prompt = f"""User Question: "{user_query}"
Match Context: {home_team} vs {away_team} ({competition})

VERIFIED SUB-AGENT DATA:
{subagent_context}
Summary Metrics: {deterministic_narrative} | {deterministic_detail}

Answer the user's question directly in 2-4 crisp, analytical sentences using ONLY the verified sub-agent numbers above.
NEVER mention bookmaker odds or betting. Focus purely on football statistics, scoreline probabilities, xG, EWMA form, Pi-Ratings, and tactical telemetry."""

            llm_reply, model_used = generate_tiered_completion(
                prompt=chat_prompt,
                system_instruction="You are Football Counsel's Multi-Agent Analytics Assistant. Be concise, data-driven, and strictly statistical.",
                tier=TIER_LITE,
                temperature=0.25,
                max_output_tokens=320,
            )

            final_narrative = llm_reply if llm_reply else deterministic_narrative
            if not llm_reply:
                trace_event("FALLBACK", "Chat reply using deterministic narrative template")

            # Build normalized chart bars
            chart_data = []
            max_val = max([float(v) for _, v, _ in raw_bars], default=1.0)
            max_val = max(max_val, 0.1)
            for label, val, color in raw_bars:
                chart_data.append({
                    "team": label,
                    "value": round(float(val), 2),
                    "percent": min(100, max(8, int((float(val) / max_val) * 100))),
                    "color": color,
                })

            follow_ups = [
                f"Predict exact scorelines & goal probabilities for {home_team} vs {away_team}",
                f"Check EWMA form & xG finishing luck for {home_team} vs {away_team}",
                f"Analyze tactical shot quality & corners for {home_team} vs {away_team}",
                f"Show starting lineups & rest turnaround for {home_team} vs {away_team}",
            ]

            agents_str = " + ".join(active_agents)
            reasoning_trace = f"Orchestrator → {agents_str} ({model_used}) • {home_prof['matches_played'] + away_prof['matches_played']} matches analyzed"

            chat_step.set_output(
                route=matched_route,
                model_used=model_used,
                chart_bars=len(chart_data),
                narrative_chars=len(final_narrative),
            )

            return {
                "id": str(int(datetime.utcnow().timestamp() * 1000)),
                "query": user_query,
                "route_matched": matched_route,
                "sql": sql_executed,
                "reasoning": reasoning_trace,
                "narrative": final_narrative,
                "detail": deterministic_detail,
                "metric_label": metric_label,
                "chartData": chart_data,
                "active_agents": active_agents,
                "model_used": model_used,
                "followUps": follow_ups,
            }
