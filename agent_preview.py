"""
Football Counsel — Standalone 5-Stage LangGraph Multi-Agent Match Intelligence Runner
Executes the 5 Specialist Sub-Agents + Lead Orchestrator over the top upcoming fixture:
  Node 1: fetch_next_fixture         (Queries upcoming_fixtures & historical match_stats)
  Node 2: run_signal_agent           (Stage 1-2: 70/30 xG-Goal blend, EWMA form & luck scrubber)
  Node 3: run_quant_forecast_agent   (Stage 3: Dixon–Coles Poisson matrix, Pi-Ratings & Elo)
  Node 4: run_tactical_context_nodes (Stage 2B & 4: Shot quality, corners, lineups & rest turnaround)
  Node 5: run_calibration_validator  (Stage 5: Walk-forward RPS & confidence audit + ledger save)
  Node 6: synthesize_dossier         (Lead Orchestrator TIER_PRO gemini-3.1-pro-preview synthesis)
"""

from typing import TypedDict, Optional
from langgraph.graph import StateGraph, START, END

from api import (
    get_db,
    ensure_upcoming_ready,
    preload_all_team_rows,
    get_team_historical_profile,
    get_head_to_head,
    get_team_top_players,
)
from agents import (
    HeadOfAnalyticsOrchestrator,
    log_forecast_to_ledger,
    trace_session,
    trace_step,
    trace_event,
)

orchestrator = HeadOfAnalyticsOrchestrator()


class MultiAgentState(TypedDict):
    fixture: Optional[dict]
    home_team: Optional[str]
    away_team: Optional[str]
    competition: Optional[str]
    match_time: Optional[str]
    home_prof: Optional[dict]
    away_prof: Optional[dict]
    dynamic_ratings: Optional[dict]
    home_players: Optional[list]
    away_players: Optional[list]
    h2h: Optional[list]
    subagent_bundle: Optional[dict]
    agent_reports: Optional[list]
    executive_summary: Optional[str]
    consolidated_insights: Optional[list]
    model_used: Optional[str]
    error: Optional[str]


def fetch_next_fixture(state: MultiAgentState) -> dict:
    with trace_step("GRAPH", "Node 1: fetch_next_fixture") as step:
        try:
            conn, is_postgres = get_db()
            ensure_upcoming_ready(conn, is_postgres)
            cur = conn.cursor()

            cur.execute("""
                SELECT fixture_id, competition, match_date, venue, home_team, away_team,
                       impact_score, is_marquee, marquee_reason, home_formation, away_formation
                FROM upcoming_fixtures
                ORDER BY impact_score DESC, match_date ASC
                LIMIT 1
            """)
            row = cur.fetchone()
            if not row:
                conn.close()
                step.set_output(error="No upcoming fixtures found")
                return {"error": "No upcoming fixtures found in database."}

            if isinstance(row, dict):
                fixture = dict(row)
            else:
                cols = [col[0] for col in cur.description]
                fixture = dict(zip(cols, row))

            home_team = fixture["home_team"]
            away_team = fixture["away_team"]

            _, dynamic_ratings = preload_all_team_rows(cur)
            home_prof = get_team_historical_profile(cur, is_postgres, home_team)
            away_prof = get_team_historical_profile(cur, is_postgres, away_team)
            h2h = get_head_to_head(cur, is_postgres, home_team, away_team)
            home_players = get_team_top_players(cur, is_postgres, home_team, limit=11)
            away_players = get_team_top_players(cur, is_postgres, away_team, limit=11)
            conn.close()

            step.set_output(
                db="postgres" if is_postgres else "sqlite",
                match=f"{home_team} vs {away_team}",
                samples=f"{home_prof['matches_played']}/{away_prof['matches_played']}",
                players=f"{len(home_players)}/{len(away_players)}",
                h2h=len(h2h),
            )
            return {
                "fixture": fixture,
                "home_team": home_team,
                "away_team": away_team,
                "competition": fixture.get("competition", "League"),
                "match_time": fixture.get("match_date", ""),
                "home_prof": home_prof,
                "away_prof": away_prof,
                "dynamic_ratings": dynamic_ratings,
                "home_players": home_players,
                "away_players": away_players,
                "h2h": h2h,
            }
        except Exception as e:
            step.set_output(error=str(e))
            return {"error": f"Database error in fetch_next_fixture: {e}"}


def run_specialist_subagents(state: MultiAgentState) -> dict:
    if state.get("error"):
        return state
    with trace_step(
        "GRAPH",
        "Node 2: run_specialist_subagents",
        inputs={"match": f"{state['home_team']} vs {state['away_team']}"},
    ) as step:
        bundle = orchestrator.run_subagents_for_fixture(
            fixture=state["fixture"],
            home_prof=state["home_prof"],
            away_prof=state["away_prof"],
            dynamic_ratings=state["dynamic_ratings"],
            home_players=state["home_players"],
            away_players=state["away_players"],
            h2h=state["h2h"],
        )

        try:
            conn, is_postgres = get_db()
            log_forecast_to_ledger(conn, is_postgres, state["fixture"], bundle["ensemble"])
            conn.close()
        except Exception as e:
            trace_event("WARN", f"Ledger log error: {e}")

        step.set_output(reports=len(bundle["agent_reports"]), confidence=bundle["ensemble"]["confidence_index"])
        return {
            "subagent_bundle": bundle,
            "agent_reports": bundle["agent_reports"],
        }


def synthesize_dossier(state: MultiAgentState) -> dict:
    if state.get("error"):
        return state
    with trace_step("GRAPH", "Node 3: synthesize_dossier") as step:
        summary, insights, model_used = orchestrator.synthesize_executive_dossier(
            fixture=state["fixture"],
            home_prof=state["home_prof"],
            away_prof=state["away_prof"],
            subagent_bundle=state["subagent_bundle"],
            use_llm=True,
        )
        step.set_output(model_used=model_used, summary_chars=len(summary))
        return {
            "executive_summary": summary,
            "consolidated_insights": insights,
            "model_used": model_used,
        }


def route_after_fetch(state: MultiAgentState):
    return END if state.get("error") else "run_specialist_subagents"


workflow = StateGraph(MultiAgentState)
workflow.add_node("fetch_next_fixture", fetch_next_fixture)
workflow.add_node("run_specialist_subagents", run_specialist_subagents)
workflow.add_node("synthesize_dossier", synthesize_dossier)

workflow.add_edge(START, "fetch_next_fixture")
workflow.add_conditional_edges("fetch_next_fixture", route_after_fetch)
workflow.add_edge("run_specialist_subagents", "synthesize_dossier")
workflow.add_edge("synthesize_dossier", END)

app = workflow.compile()

if __name__ == "__main__":
    import os
    trace_lvl = os.getenv("AGENT_TRACE", "1")
    with trace_session("LangGraph: agent_preview", level=trace_lvl):
        result = app.invoke({"error": None})
    if result.get("error"):
        print(f"Workflow terminated with error: {result['error']}")
    else:
        print("\n" + "=" * 72)
        print(f"MATCH: {result['home_team']} vs {result['away_team']} ({result['competition']} • {result['match_time']})")
        print("=" * 72)
        for rep in result["agent_reports"]:
            print(f"\n[{rep['agent_name']}] ({rep['role']} | Model: {rep['model']})")
            print(f"  Headline: {rep['headline']}")
            for f in rep["findings"]:
                print(f"   • {f}")
        print("\n" + "=" * 72)
        print(f"EXECUTIVE ORCHESTRATOR DOSSIER (Model: {result['model_used']})")
        print("=" * 72)
        print(result["executive_summary"])
        print("=" * 72)
