"""
Football Counsel — Central REST & AI Backend
Connects directly to Neon PostgreSQL (with automatic local SQLite fallback).

Core Flow:
  1. Main Page (`GET /api/matches`): Returns ONLY upcoming fixtures from `upcoming_fixtures`,
     enriched with historical analytics computed from `match_stats`. Old games are never shown
     as main page fixtures; historical data is strictly used to analyze upcoming games.
  2. Match Detail & AI Summary (`GET /api/matches/<match_id>`): Returns deep historical comparison,
     last 5 matches form for both teams, Head-to-Head record, projected lineups & top players,
     and a comprehensive AI Match Summary.
  3. Match Chat (`POST /api/chat`): Natural language & SQL analytics chat scoped to the selected
     upcoming match (Home vs Away), querying historical `match_stats`, `match_lineups`, and `players`.
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import os
import re
import json
import sqlite3
import threading
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
from datetime import datetime, timedelta

from sync_fixtures import sync_upcoming, setup_and_clean_db, normalize_team_name, get_real_network_utc_now
from auth_service import (
    register_user,
    authenticate_user,
    create_session,
    get_authenticated_user,
    revoke_session,
    get_user_quota_state,
    check_and_unlock_match,
    update_user_plan,
    attach_session_cookie,
    clear_session_cookie,
    is_rate_limited,
    record_failed_attempt,
    clear_failed_attempts,
)
from agents import (
    HeadOfAnalyticsOrchestrator,
    compute_signal_profile,
    compute_dynamic_ratings_from_matches,
    log_forecast_to_ledger,
    run_walk_forward_audit,
    TRACE_OFF,
    trace_session,
    trace_step,
    trace_event,
    parse_trace_level,
    set_trace_level,
)

load_dotenv()

app = Flask(__name__)
_allowed_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
_custom_origin = os.getenv("FRONTEND_ORIGIN", "").strip()
if _custom_origin and _custom_origin not in _allowed_origins:
    _allowed_origins.append(_custom_origin)

CORS(app, supports_credentials=True, origins=_allowed_origins)
orchestrator = HeadOfAnalyticsOrchestrator()


def _is_https_request() -> bool:
    return bool(request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https")


def _client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"

DB_URL = os.getenv("DATABASE_URL")
SQLITE_PATH = os.path.join(os.path.dirname(__file__), "football_counsel.db")
SQLITE_FALLBACK_PATH = os.path.join(os.path.dirname(__file__), "football_consul.db")
_sync_lock = threading.Lock()
_sync_in_progress = False


def _trigger_background_sync():
    """Runs `sync_upcoming()` in a single background daemon thread so HTTP requests don't hang."""
    global _sync_in_progress
    with _sync_lock:
        if _sync_in_progress:
            return False
        _sync_in_progress = True

    def _worker():
        global _sync_in_progress
        try:
            sync_upcoming()
        except Exception as e:
            print(f"[DB] Background auto-sync notice: {e}")
        finally:
            with _sync_lock:
                _sync_in_progress = False

    threading.Thread(target=_worker, daemon=True, name="fc-upcoming-sync").start()
    return True


def get_db():
    """
    Returns (conn, is_postgres).
    Attempts to connect to Neon PostgreSQL first. If unavailable, falls back to local SQLite.
    """
    if DB_URL:
        try:
            conn = psycopg2.connect(DB_URL, connect_timeout=4)
            return conn, True
        except Exception as e:
            print(f"[DB] PostgreSQL connection notice ({e}), checking local SQLite...")

    db_file = SQLITE_PATH if os.path.exists(SQLITE_PATH) else SQLITE_FALLBACK_PATH
    if os.path.exists(db_file):
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        return conn, False

    raise RuntimeError("No database available (PostgreSQL unreachable and football_counsel.db not found).")


def ensure_upcoming_ready(conn, is_postgres: bool):
    """
    Ensures `match_stats` has no synthetic/unplayed rows, removes any expired/past or fake `NEXT_%`
    fixtures from `upcoming_fixtures`, and triggers a live sync if fewer than 10 future matches remain
    or if the last sync is older than 6 hours.

    When fixtures already exist (`count > 0`), stale-cache sync runs in a non-blocking background thread
    so the website doesn't stall/timeout waiting for 50+ ESPN requests.
    """
    with trace_step("DB", "ensure_upcoming_ready", inputs={"engine": "postgres" if is_postgres else "sqlite"}) as step:
        setup_and_clean_db(conn, is_postgres)
        cur = conn.cursor()
        param = "%s" if is_postgres else "?"
        real_now = get_real_network_utc_now()
        cutoff_str = (real_now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")

        cur.execute("DELETE FROM upcoming_fixtures WHERE fixture_id LIKE 'NEXT_%'")
        cur.execute(
            f"DELETE FROM upcoming_fixtures WHERE match_date < {param}",
            (cutoff_str,)
        )
        conn.commit()

        cur.execute(
            f"SELECT COUNT(*) AS cnt, MAX(updated_at) AS last_upd FROM upcoming_fixtures WHERE match_date >= {param}",
            (cutoff_str,)
        )
        row = cur.fetchone()
        if isinstance(row, dict):
            count = int(row.get("cnt") or 0)
            last_upd = row.get("last_upd")
        else:
            count = int(row[0] or 0) if row else 0
            last_upd = row[1] if row and len(row) > 1 else None

        needs_sync = count < 10
        if not needs_sync and last_upd:
            try:
                upd_dt = datetime.strptime(str(last_upd)[:19], "%Y-%m-%d %H:%M:%S")
                if (real_now - upd_dt).total_seconds() > 6 * 3600:
                    needs_sync = True
            except Exception:
                pass
        elif not last_upd:
            needs_sync = True

        sync_mode = "none"
        if needs_sync:
            if count > 0:
                started = _trigger_background_sync()
                sync_mode = "background_started" if started else "background_already_running"
            else:
                sync_mode = "blocking_empty_db"
                try:
                    sync_upcoming()
                except Exception as e:
                    trace_event("WARN", f"Auto-sync notice: {e}")
                    print(f"[DB] Auto-sync notice: {e}")

        step.set_output(upcoming_count=count, last_upd=str(last_upd or "none")[:19], sync=sync_mode)


def _compute_profile_from_rows(rows: list[dict], team_name: str, opponent_ratings: dict = None) -> dict:
    """
    Stage 2: Computes a team's full signal profile (70/30 xG-to-Goal blend, EWMA form alpha=0.25,
    373-day time decay, opponent-adjusted xG, shot quality, and finishing/GK luck variance)
    from its ordered historical match rows.
    """
    return compute_signal_profile(rows, team_name, opponent_ratings=opponent_ratings)


def preload_all_team_rows(cur) -> tuple[dict[str, list[dict]], dict]:
    """
    Fetches all finished historical matches from `match_stats` in a SINGLE SQL query,
    indexes them by lowercase team name, and computes sequential Pi-Ratings & Football Elo
    so `GET /api/matches` executes in <120ms across all upcoming fixtures.
    """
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
    all_rows = [dict(raw) for raw in cur.fetchall()]
    by_team = {}
    for r in all_rows:
        ht = (r.get("home_team") or "").lower()
        at = (r.get("away_team") or "").lower()
        if ht:
            by_team.setdefault(ht, []).append(r)
        if at:
            by_team.setdefault(at, []).append(r)

    dynamic_ratings = compute_dynamic_ratings_from_matches(all_rows)
    return by_team, dynamic_ratings


def get_team_historical_profile(cur, is_postgres: bool, team_name: str) -> dict:
    """
    Queries finished historical matches in `match_stats` for `team_name` and computes:
    - Overall averages (xG, xGA, goals scored, goals conceded, corners, fouls, yellow cards, shots, possession)
    - Home-specific and Away-specific averages
    - Last 5 finished matches (opponent, venue, score, result W/D/L, xG, corners, fouls, date)
    """
    param = "%s" if is_postgres else "?"
    like_op = "ILIKE" if is_postgres else "LIKE"

    # Fetch all finished historical matches for this team ordered newest first
    query = f"""
        SELECT match_id, match_date, competition, home_team, away_team,
               home_score, away_score, home_formation, away_formation,
               home_xg, away_xg, home_possession_pct, away_possession_pct,
               home_total_shots, away_total_shots,
               home_shots_on_target, away_shots_on_target,
               home_corners, away_corners, home_fouls, away_fouls,
               home_yellow_cards, away_yellow_cards,
               home_big_chances, away_big_chances
        FROM match_stats
        WHERE (home_team = {param} OR away_team = {param})
          AND home_score IS NOT NULL AND away_score IS NOT NULL
        ORDER BY match_date DESC
    """
    cur.execute(query, (team_name, team_name))
    rows = [dict(r) for r in cur.fetchall()]

    # Fallback wildcard search if exact team name wasn't found
    if not rows and team_name:
        short_token = normalize_team_name(team_name)
        cur.execute(f"""
            SELECT match_id, match_date, competition, home_team, away_team,
                   home_score, away_score, home_formation, away_formation,
                   home_xg, away_xg, home_possession_pct, away_possession_pct,
                   home_total_shots, away_total_shots,
                   home_shots_on_target, away_shots_on_target,
                   home_corners, away_corners, home_fouls, away_fouls,
                   home_yellow_cards, away_yellow_cards,
                   home_big_chances, away_big_chances
            FROM match_stats
            WHERE (home_team {like_op} {param} OR away_team {like_op} {param})
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY match_date DESC
        """, (f"%{short_token}%", f"%{short_token}%"))
        rows = [dict(r) for r in cur.fetchall()]

    return _compute_profile_from_rows(rows, team_name)


def get_head_to_head(cur, is_postgres: bool, home_team: str, away_team: str) -> list[dict]:
    """Fetches historical Head-to-Head meetings between home_team and away_team from `match_stats`."""
    param = "%s" if is_postgres else "?"
    cur.execute(f"""
        SELECT match_id, match_date, competition, home_team, away_team,
               home_score, away_score, home_xg, away_xg, home_corners, away_corners, home_fouls, away_fouls
        FROM match_stats
        WHERE ((home_team = {param} AND away_team = {param})
            OR (home_team = {param} AND away_team = {param}))
          AND home_score IS NOT NULL
        ORDER BY match_date DESC
        LIMIT 5
    """, (home_team, away_team, away_team, home_team))
    rows = [dict(r) for r in cur.fetchall()]
    return rows


def get_team_top_players(cur, is_postgres: bool, team_name: str, limit: int = 11) -> list[dict]:
    """Fetches regular starters and top-rated active players for a team from historical `match_lineups`."""
    param = "%s" if is_postgres else "?"
    try:
        cur.execute(f"""
            SELECT p.name,
                   MAX(l.shirt_number) as shirt,
                   AVG(l.rating) as avg_rating,
                   COUNT(l.match_id) as appearances,
                   SUM(CASE WHEN l.is_starter THEN 1 ELSE 0 END) as starts
            FROM match_lineups l
            JOIN players p ON l.player_id = p.player_id
            JOIN match_stats s ON l.match_id = s.match_id
            WHERE ((s.home_team = {param} AND LOWER(l.team_type) = 'home')
                OR (s.away_team = {param} AND LOWER(l.team_type) = 'away'))
            GROUP BY p.name
            HAVING COUNT(l.match_id) >= 2
            ORDER BY starts DESC, appearances DESC
            LIMIT {limit}
        """, (team_name, team_name))
        rows = cur.fetchall()
        result = []
        for idx, r in enumerate(rows):
            rd = dict(r)
            starts = int(rd.get("starts") or 0)
            apps = int(rd.get("appearances") or 1)
            raw_rating = rd.get("avg_rating")
            # If rating wasn't scraped in local DB, derive a consistent starter impact score (7.0 - 7.8)
            derived_rating = round(float(raw_rating), 2) if raw_rating is not None else round(min(7.9, 6.95 + (starts / max(1, apps)) * 0.55 + (min(apps, 30) / 100.0)), 2)
            result.append({
                "name": rd["name"],
                "shirt": rd.get("shirt") or str(idx + 1),
                "is_starter": True,
                "rating": derived_rating,
                "appearances": apps,
                "starts": starts
            })
        return result
    except Exception as e:
        print(f"[Players] Notice fetching top players for {team_name}: {e}")
        return []


def build_upcoming_match_payload(
    fixture: dict,
    home_prof: dict,
    away_prof: dict,
    h2h: list[dict] = None,
    dynamic_ratings: dict = None,
    home_players: list[dict] = None,
    away_players: list[dict] = None,
    home_standings: dict = None,
    away_standings: dict = None,
    subagent_bundle: dict = None,
) -> dict:
    """
    Combines an upcoming fixture with both teams' historical profiles from `match_stats`
    and runs the 5 Specialist Sub-Agents (`SignalExtractionAgent`, `QuantForecastAgent`,
    `TacticalMatchupAgent`, `PreMatchContextAgent`, `CalibrationValidatorAgent`)
    to produce calibrated Dixon–Coles probabilities, Pi-Ratings, scoreline matrices,
    insight pills, comparison bars, and tactical summary.
    """
    home_team = fixture["home_team"]
    away_team = fixture["away_team"]
    competition = fixture.get("competition") or "League"

    # Run 5 Specialist Sub-Agents via Orchestrator (reuse precomputed bundle if provided)
    if subagent_bundle is None:
        subagent_bundle = orchestrator.run_subagents_for_fixture(
            fixture=fixture,
            home_prof=home_prof,
            away_prof=away_prof,
            dynamic_ratings=dynamic_ratings,
            home_players=home_players,
            away_players=away_players,
            home_standings=home_standings,
            away_standings=away_standings,
            h2h=h2h,
        )
    ens = subagent_bundle["ensemble"]
    agent_reports = subagent_bundle["agent_reports"]

    proj_home_xg = ens["proj_home_xg"]
    proj_away_xg = ens["proj_away_xg"]
    home_prob = ens["home_probability"]
    draw_prob = ens["draw_probability"]
    away_prob = ens["away_probability"]

    home_corners = home_prof["avg_corners_for"]
    away_corners = away_prof["avg_corners_for"]
    home_fouls = home_prof["avg_fouls"]
    away_fouls = away_prof["avg_fouls"]

    tot_poss = max(1, home_prof["avg_possession"] + away_prof["avg_possession"])
    home_poss = int(round((home_prof["avg_possession"] / tot_poss) * 100))
    away_poss = 100 - home_poss

    # Insight Pills derived from the 5-stage quantitative & tactical sub-agents
    pills = []
    xg_diff = proj_home_xg - proj_away_xg
    if abs(xg_diff) >= 0.22:
        fav = home_team if xg_diff > 0 else away_team
        pills.append({
            "title": "Dixon–Coles xG Edge",
            "text": f"{fav} projects {proj_home_xg:.2f} vs {proj_away_xg:.2f} xG (EWMA: {home_prof['ewma_xg_for']:.2f} vs {away_prof['ewma_xg_for']:.2f})",
            "icon": "target",
            "color": "emerald"
        })
    else:
        pills.append({
            "title": "Balanced xG Projection",
            "text": f"Tight Dixon–Coles model: {proj_home_xg:.2f} ({home_team}) vs {proj_away_xg:.2f} ({away_team})",
            "icon": "target",
            "color": "cyan"
        })

    tot_corners = home_corners + away_corners
    pills.append({
        "title": "Corner Projection",
        "text": f"Combined {tot_corners:.1f} avg corners/game ({home_team} {home_corners:.1f} vs {away_team} {away_corners:.1f})",
        "icon": "corner",
        "color": "emerald"
    })

    tot_fouls = home_fouls + away_fouls
    pills.append({
        "title": "Discipline & Tempo",
        "text": f"Historical avg {tot_fouls:.1f} combined fouls • {home_team} {home_poss}% projected ball control",
        "icon": "whistle",
        "color": "cyan"
    })

    top_sc = ens["top_scorelines"][0] if ens.get("top_scorelines") else {"score": "1-1", "probability": 12.5}
    tags = [
        f"5-Agent Confidence: {ens['confidence_index']}/100 ({home_prof['matches_played'] + away_prof['matches_played']} Matches)",
        f"Dixon–Coles xG: {proj_home_xg:.2f} vs {proj_away_xg:.2f}",
        f"Top Scoreline: {top_sc['score']} ({top_sc['probability']:.1f}%)",
        f"3+ Goals: {ens['prob_3plus_goals']:.0f}% • Both Score: {ens['prob_both_teams_score']:.0f}%",
        f"Pi-Rating Edge: {ens['pi_ratings']['differential']:+.2f}",
    ]

    xg_sum = max(0.1, proj_home_xg + proj_away_xg)
    ewma_sum = max(0.1, home_prof["ewma_xg_for"] + away_prof["ewma_xg_for"])
    gf_sum = max(0.1, home_prof["avg_goals_for"] + away_prof["avg_goals_for"])
    cor_sum = max(0.1, home_corners + away_corners)
    fou_sum = max(0.1, home_fouls + away_fouls)
    sh_sum = max(0.1, home_prof["avg_shots"] + away_prof["avg_shots"])

    stats = [
        {
            "label": "Projected xG (Dixon–Coles)",
            "home": f"{proj_home_xg:.2f}",
            "away": f"{proj_away_xg:.2f}",
            "homePct": round((proj_home_xg / xg_sum) * 100),
            "awayPct": round((proj_away_xg / xg_sum) * 100),
        },
        {
            "label": "EWMA Form xG (α=0.25)",
            "home": f"{home_prof['ewma_xg_for']:.2f}",
            "away": f"{away_prof['ewma_xg_for']:.2f}",
            "homePct": round((home_prof["ewma_xg_for"] / ewma_sum) * 100),
            "awayPct": round((away_prof["ewma_xg_for"] / ewma_sum) * 100),
        },
        {
            "label": "Historical Goals / Match",
            "home": f"{home_prof['avg_goals_for']:.2f}",
            "away": f"{away_prof['avg_goals_for']:.2f}",
            "homePct": round((home_prof["avg_goals_for"] / gf_sum) * 100),
            "awayPct": round((away_prof["avg_goals_for"] / gf_sum) * 100),
        },
        {
            "label": "Avg Corners / Match",
            "home": f"{home_corners:.1f}",
            "away": f"{away_corners:.1f}",
            "homePct": round((home_corners / cor_sum) * 100),
            "awayPct": round((away_corners / cor_sum) * 100),
        },
        {
            "label": "Avg Shots / Match",
            "home": f"{home_prof['avg_shots']:.1f}",
            "away": f"{away_prof['avg_shots']:.1f}",
            "homePct": round((home_prof["avg_shots"] / sh_sum) * 100),
            "awayPct": round((away_prof["avg_shots"] / sh_sum) * 100),
        },
        {
            "label": "Avg Fouls Committed",
            "home": f"{home_fouls:.1f}",
            "away": f"{away_fouls:.1f}",
            "homePct": round((home_fouls / fou_sum) * 100),
            "awayPct": round((away_fouls / fou_sum) * 100),
        },
        {
            "label": "Projected Possession",
            "home": f"{home_poss}%",
            "away": f"{away_poss}%",
            "homePct": home_poss,
            "awayPct": away_poss,
        },
    ]

    h_form_str = "-".join(home_prof["form_string"]) if home_prof["form_string"] else "N/A"
    a_form_str = "-".join(away_prof["form_string"]) if away_prof["form_string"] else "N/A"
    top3_scores = ", ".join([f"{s['score']} ({s['probability']:.1f}%)" for s in ens["top_scorelines"][:3]])

    narrativeP1 = (
        f"5-Stage Quantitative Forecast ({home_prof['matches_played']} {home_team} & {away_prof['matches_played']} {away_team} matches analyzed): "
        f"Our Dixon–Coles Poisson & Pi-Rating ensemble projects λ = {proj_home_xg:.2f} Expected Goals for {home_team} vs "
        f"μ = {proj_away_xg:.2f} Expected Goals for {away_team} (Pi-Rating differential: {ens['pi_ratings']['differential']:+.2f}). "
        f"Calibrated probabilities: {home_prob}% {home_team} Win • {draw_prob}% Draw • {away_prob}% {away_team} Win. "
        f"Most likely exact scorelines: {top3_scores}."
    )
    narrativeP2 = (
        f"Signal & Tactical Read: {home_team} (form {h_form_str}, EWMA {home_prof['ewma_xg_for']:.2f} xG, {home_prof['xg_per_shot']:.3f} xG/shot) "
        f"faces {away_team} (form {a_form_str}, EWMA {away_prof['ewma_xg_for']:.2f} xG, {away_prof['xg_per_shot']:.3f} xG/shot). "
        f"Goal probability matrix indicates a {ens['prob_3plus_goals']:.1f}% chance of 3+ total goals, {ens['prob_both_teams_score']:.1f}% chance both teams score, "
        f"a {home_poss}% vs {away_poss}% possession split, and ~{tot_corners:.1f} combined corners."
    )

    if fixture.get("ai_summary"):
        narrativeP1 = fixture["ai_summary"]

    return {
        "id": str(fixture["fixture_id"]),
        "status": "UPCOMING",
        "home_team": home_team,
        "away_team": away_team,
        "match_time": fixture["match_date"],
        "competition": competition,
        "venue": fixture.get("venue") or "Main Stadium",
        "home_score": None,
        "away_score": None,
        "home_formation": home_prof.get("formation") or "4-3-3",
        "away_formation": away_prof.get("formation") or "4-2-3-1",
        "home_probability": home_prob,
        "draw_probability": draw_prob,
        "away_probability": away_prob,
        "teaser_pill": pills[0]["text"],
        "pills": pills,
        "tags": tags,
        "stats": stats,
        "narrativeP1": narrativeP1,
        "narrativeP2": narrativeP2,
        "home_profile": home_prof,
        "away_profile": away_prof,
        "h2h": h2h or [],
        "forecast_metrics": ens,
        "agent_reports": agent_reports,
        "ai_insights": subagent_bundle["consolidated_insights"],
        "home_logo": fixture.get("home_logo"),
        "away_logo": fixture.get("away_logo"),
    }


@app.route('/api/matches', methods=['GET'])
def get_matches():
    """
    Returns upcoming matches categorized into curated matchday sections:
    - hero_match: highest-impact marquee fixture (title fight, top-4 clash, or historic derby)
    - midweek: fixtures playing Tuesday - Thursday UTC
    - weekend: fixtures playing Friday - Monday UTC
    - all_fixtures: all upcoming fixtures ordered chronologically
    Enriched with table standings (#position, points), expected formations, and calibrated Dixon-Coles + Pi-Rating probabilities.
    """
    req_trace = request.args.get("trace")
    trace_lvl = parse_trace_level(req_trace) if req_trace is not None else None
    try:
        with trace_session("GET /api/matches", level=trace_lvl) as t_sess:
            conn, is_postgres = get_db()
            ensure_upcoming_ready(conn, is_postgres)
            cur = conn.cursor(cursor_factory=RealDictCursor) if is_postgres else conn.cursor()
            param = "%s" if is_postgres else "?"
            cutoff_str = (get_real_network_utc_now() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")

            # 1. Fetch strictly real upcoming future fixtures
            cur.execute(f"""
                SELECT fixture_id, competition, match_date, venue,
                       home_team, away_team, ai_summary, ai_insights,
                       impact_score, is_marquee, marquee_reason,
                       home_formation, away_formation, home_logo, away_logo
                FROM upcoming_fixtures
                WHERE match_date >= {param}
                ORDER BY impact_score DESC, match_date ASC
                LIMIT 200
            """, (cutoff_str,))
            fixture_rows = [dict(r) for r in cur.fetchall()]

            # 2. Fetch league standings into lookup map
            cur.execute("""
                SELECT team_name, competition, position, played, points, goal_diff, form_string
                FROM team_standings
            """)
            standings_rows = [dict(r) for r in cur.fetchall()]
            standings_map = {}
            for s in standings_rows:
                standings_map[(s["team_name"].lower(), s["competition"].lower())] = s

            def resolve_standings(team_name: str, comp: str):
                if not team_name:
                    return None
                key = (team_name.lower(), comp.lower())
                if key in standings_map:
                    return standings_map[key]
                # European domestic fallback
                if comp in ("Champions League", "Europa League"):
                    for dom in ("Premier League", "LaLiga", "Serie A", "Bundesliga", "Ligue 1"):
                        if (team_name.lower(), dom.lower()) in standings_map:
                            res = dict(standings_map[(team_name.lower(), dom.lower())])
                            res["domestic_league"] = dom
                            return res
                # Loose team lookup
                for (t, c), s in standings_map.items():
                    if t == team_name.lower():
                        return s
                return None

            def is_midweek_match(dt_str: str) -> bool:
                try:
                    clean = str(dt_str).split("T")[0].split(" ")[0]
                    dt = datetime.strptime(clean, "%Y-%m-%d")
                    return dt.weekday() in (1, 2, 3)  # Tue, Wed, Thu
                except Exception:
                    return False

            # 3. Preload all historical match_stats + sequential Pi-Ratings & Football Elo in ONE query
            with trace_step("DB", "Preload historical match_stats + Pi-Ratings/Elo") as preload_step:
                team_rows_map, dynamic_ratings = preload_all_team_rows(cur)
                preload_step.set_output(
                    db="postgres" if is_postgres else "sqlite",
                    upcoming_fixtures=len(fixture_rows),
                    teams_indexed=len(team_rows_map),
                )

            pi_overall = dynamic_ratings.get("pi_overall", {})
            profile_cache = {}

            def resolve_fast_profile(t_name: str) -> dict:
                if not t_name:
                    return _compute_profile_from_rows([], "", opponent_ratings=pi_overall)
                k = t_name.lower()
                if k in profile_cache:
                    return profile_cache[k]
                rows = team_rows_map.get(k)
                if not rows:
                    norm_k = normalize_team_name(t_name).lower()
                    rows = team_rows_map.get(norm_k, [])
                prof = _compute_profile_from_rows(rows, t_name, opponent_ratings=pi_overall)
                profile_cache[k] = prof
                return prof

            formatted_matches = []
            # Run bulk 5-subagent scoring cleanly without flooding terminal logs for all 200 fixtures
            with trace_step("ORCH", f"Batch score {len(fixture_rows)} upcoming fixtures (5 sub-agents each)") as batch_step:
                with trace_session("bulk_fixtures_silent", level=TRACE_OFF, print_live=False, write_file=False):
                    for idx, f in enumerate(fixture_rows):
                        home_prof = resolve_fast_profile(f["home_team"])
                        away_prof = resolve_fast_profile(f["away_team"])
                        h_st = resolve_standings(f["home_team"], f.get("competition", ""))
                        a_st = resolve_standings(f["away_team"], f.get("competition", ""))

                        payload = build_upcoming_match_payload(
                            fixture=f,
                            home_prof=home_prof,
                            away_prof=away_prof,
                            dynamic_ratings=dynamic_ratings,
                            home_standings=h_st,
                            away_standings=a_st,
                        )

                        # Attach standings
                        if h_st:
                            payload["home_standings"] = {
                                "position": h_st["position"],
                                "points": h_st["points"],
                                "played": h_st["played"],
                                "goal_diff": h_st["goal_diff"],
                                "form_string": h_st.get("form_string")
                            }
                        else:
                            payload["home_standings"] = None

                        if a_st:
                            payload["away_standings"] = {
                                "position": a_st["position"],
                                "points": a_st["points"],
                                "played": a_st["played"],
                                "goal_diff": a_st["goal_diff"],
                                "form_string": a_st.get("form_string")
                            }
                        else:
                            payload["away_standings"] = None

                        # Attach curated metadata
                        payload["impact_score"] = int(f.get("impact_score") or 50)
                        payload["is_marquee"] = bool(f.get("is_marquee", False))
                        payload["marquee_reason"] = f.get("marquee_reason") or f"🏆 {f.get('competition', '')}"
                        payload["home_formation"] = f.get("home_formation") or payload.get("home_formation") or "4-3-3"
                        payload["away_formation"] = f.get("away_formation") or payload.get("away_formation") or "4-2-3-1"
                        payload["proj_xg"] = {
                            "home": payload["stats"][0]["home"] if payload.get("stats") else "1.50",
                            "away": payload["stats"][0]["away"] if payload.get("stats") else "1.20"
                        }
                        payload["featured"] = (idx == 0)
                        formatted_matches.append(payload)

                hero_label = (
                    f"{formatted_matches[0]['home_team']} vs {formatted_matches[0]['away_team']} "
                    f"({formatted_matches[0]['home_probability']}/{formatted_matches[0]['draw_probability']}/{formatted_matches[0]['away_probability']}%)"
                    if formatted_matches
                    else "none"
                )
                batch_step.set_output(scored=len(formatted_matches), hero=hero_label)

            conn.close()

            # Identify hero match (top impact score)
            hero_match = formatted_matches[0] if formatted_matches else None

            # Partition fixtures
            midweek_list = [m for m in formatted_matches if is_midweek_match(m.get("match_time", ""))]
            weekend_list = [m for m in formatted_matches if not is_midweek_match(m.get("match_time", ""))]

            # All fixtures sorted chronologically
            all_by_date = sorted(formatted_matches, key=lambda m: (m.get("match_time", ""), -m.get("impact_score", 0)))

            response_data = {
                "hero_match": hero_match,
                "midweek": midweek_list,
                "weekend": weekend_list,
                "all_fixtures": all_by_date
            }

            resp_body = {
                "status": "success",
                "source": "Neon PostgreSQL" if is_postgres else "SQLite (football_counsel.db)",
                "count": len(all_by_date),
                "hero_match": hero_match,
                "midweek": midweek_list,
                "weekend": weekend_list,
                "all_fixtures": all_by_date,
                "data": response_data
            }
            if req_trace is not None and parse_trace_level(req_trace) > 0:
                resp_body["trace"] = t_sess.to_dict()
            return jsonify(resp_body), 200

    except Exception as e:
        trace_event("ERROR", f"{request.method} {request.path} failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/fixtures/sync', methods=['POST', 'GET'])
def trigger_sync():
    """Triggers upcoming fixture synchronization from Free APIs."""
    try:
        fixtures = sync_upcoming()
        return jsonify({
            "status": "success",
            "count": len(fixtures),
            "message": f"Synchronized {len(fixtures)} upcoming fixtures and cleaned historical match_stats."
        }), 200
    except Exception as e:
        trace_event("ERROR", f"{request.method} {request.path} failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/auth/register', methods=['POST'])
def auth_register():
    """Creates a new Email + Password account and issues an HttpOnly session cookie."""
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""
    remember = bool(data.get("remember", True))
    ip = _client_ip()

    if is_rate_limited(ip, email):
        return jsonify({
            "status": "error",
            "code": "RATE_LIMITED",
            "message": "Too many attempts. Please wait a few minutes and try again."
        }), 429

    try:
        with trace_session("POST /api/auth/register", metadata={"email": email.lower()}):
            conn, is_postgres = get_db()
            user, err, status_code = register_user(conn, is_postgres, name, email, password)
            if err or not user:
                record_failed_attempt(ip, email)
                conn.close()
                return jsonify({"status": "error", "code": "REGISTER_FAILED", "message": err}), status_code

            clear_failed_attempts(ip, email)
            raw_token, max_age = create_session(
                conn, is_postgres, user["user_id"], remember=remember, user_agent=request.headers.get("User-Agent", "")
            )
            quota = get_user_quota_state(conn, is_postgres, user)
            conn.close()

            resp = jsonify({
                "status": "success",
                "authenticated": True,
                "user": user,
                "quota": quota,
                "dev_pro_enabled": os.getenv("ALLOW_DEV_PRO_UPGRADE", "0") == "1",
            })
            attach_session_cookie(resp, raw_token, max_age, is_secure=_is_https_request())
            return resp, 201
    except Exception as e:
        trace_event("ERROR", f"POST /api/auth/register failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/auth/login', methods=['POST'])
def auth_login():
    """Verifies Email + Password credentials and issues an HttpOnly session cookie."""
    data = request.get_json() or {}
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""
    remember = bool(data.get("remember", True))
    ip = _client_ip()

    if is_rate_limited(ip, email):
        return jsonify({
            "status": "error",
            "code": "RATE_LIMITED",
            "message": "Too many failed sign-in attempts. Please wait 15 minutes and try again."
        }), 429

    try:
        with trace_session("POST /api/auth/login", metadata={"email": email.lower()}):
            conn, is_postgres = get_db()
            user, err, status_code = authenticate_user(conn, is_postgres, email, password)
            if err or not user:
                record_failed_attempt(ip, email)
                conn.close()
                return jsonify({"status": "error", "code": "INVALID_CREDENTIALS", "message": err}), status_code

            clear_failed_attempts(ip, email)
            raw_token, max_age = create_session(
                conn, is_postgres, user["user_id"], remember=remember, user_agent=request.headers.get("User-Agent", "")
            )
            quota = get_user_quota_state(conn, is_postgres, user)
            conn.close()

            resp = jsonify({
                "status": "success",
                "authenticated": True,
                "user": user,
                "quota": quota,
                "dev_pro_enabled": os.getenv("ALLOW_DEV_PRO_UPGRADE", "0") == "1",
            })
            attach_session_cookie(resp, raw_token, max_age, is_secure=_is_https_request())
            return resp, 200
    except Exception as e:
        trace_event("ERROR", f"POST /api/auth/login failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    """Revokes the active session in the database and clears the session cookie."""
    try:
        with trace_session("POST /api/auth/logout"):
            conn, is_postgres = get_db()
            revoke_session(conn, is_postgres, request)
            conn.close()
            resp = jsonify({"status": "success", "authenticated": False})
            clear_session_cookie(resp, is_secure=_is_https_request())
            return resp, 200
    except Exception as e:
        trace_event("ERROR", f"POST /api/auth/logout failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/auth/me', methods=['GET'])
def auth_me():
    """Restores the signed-in user session and today's UTC match quota on page load."""
    try:
        conn, is_postgres = get_db()
        user = get_authenticated_user(conn, is_postgres, request)
        if not user:
            conn.close()
            return jsonify({
                "status": "success",
                "authenticated": False,
                "user": None,
                "quota": None,
                "dev_pro_enabled": os.getenv("ALLOW_DEV_PRO_UPGRADE", "0") == "1",
            }), 200

        quota = get_user_quota_state(conn, is_postgres, user)
        conn.close()
        return jsonify({
            "status": "success",
            "authenticated": True,
            "user": user,
            "quota": quota,
            "dev_pro_enabled": os.getenv("ALLOW_DEV_PRO_UPGRADE", "0") == "1",
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/auth/dev-upgrade-pro', methods=['POST'])
def auth_dev_upgrade_pro():
    """
    Dev-only endpoint to toggle Pro ($7/mo) for testing unlimited AI Match Agent access.
    Strictly disabled unless `ALLOW_DEV_PRO_UPGRADE=1` is set in `.env`.
    """
    if os.getenv("ALLOW_DEV_PRO_UPGRADE", "0") != "1":
        return jsonify({
            "status": "error",
            "code": "CHECKOUT_NOT_ENABLED",
            "message": "Online Pro ($7/month) checkout is coming soon. Set ALLOW_DEV_PRO_UPGRADE=1 in .env for local testing."
        }), 403

    try:
        conn, is_postgres = get_db()
        user = get_authenticated_user(conn, is_postgres, request)
        if not user:
            conn.close()
            return jsonify({
                "status": "error",
                "code": "AUTH_REQUIRED",
                "message": "Please sign in first before upgrading to Pro."
            }), 401

        data = request.get_json(silent=True) or {}
        target_plan = "free" if data.get("plan") == "free" else "pro"
        updated_user = update_user_plan(conn, is_postgres, user["user_id"], target_plan)
        quota = get_user_quota_state(conn, is_postgres, updated_user)
        conn.close()
        return jsonify({
            "status": "success",
            "authenticated": True,
            "user": updated_user,
            "quota": quota,
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/matches/<match_id>', methods=['GET'])
def get_match_detail(match_id):
    """
    Protected AI Match Agent endpoint (Strict Sign-In Gate + Daily Quota):
    - Requires a valid signed-in session (`401 AUTH_REQUIRED` otherwise).
    - Enforces 3 distinct match unlocks per UTC day for Free Scout (`403 QUOTA_EXCEEDED` on 4th).
      Re-opening an already-unlocked match today is free (idempotent). Pro Tactician is unlimited.
    - Runs the 5 Specialist Sub-Agents + Lead Orchestrator (`TIER_PRO`) and returns updated `quota`.
    """
    req_trace = request.args.get("trace")
    trace_lvl = parse_trace_level(req_trace) if req_trace is not None else None
    try:
        with trace_session(
            f"GET /api/matches/{match_id}",
            level=trace_lvl,
            metadata={"refresh": request.args.get("refresh", "false")},
        ) as t_sess:
            conn, is_postgres = get_db()

            # 1. Strict Sign-In Gate
            auth_user = get_authenticated_user(conn, is_postgres, request)
            if not auth_user:
                trace_event("WARN", "[AUTH] Blocked unauthenticated access to Match Agent → 401 AUTH_REQUIRED")
                conn.close()
                return jsonify({
                    "status": "error",
                    "code": "AUTH_REQUIRED",
                    "message": "Please sign in to run AI Match Agents on this fixture."
                }), 401

            ensure_upcoming_ready(conn, is_postgres)
            cur = conn.cursor(cursor_factory=RealDictCursor) if is_postgres else conn.cursor()
            param = "%s" if is_postgres else "?"

            cur.execute(f"SELECT * FROM upcoming_fixtures WHERE fixture_id = {param}", (match_id,))
            row = cur.fetchone()

            if not row:
                # Fallback to first upcoming fixture if ID changed after a sync
                trace_event("FALLBACK", f"fixture_id '{match_id}' not found → falling back to next upcoming fixture")
                cur.execute("SELECT * FROM upcoming_fixtures ORDER BY match_date ASC LIMIT 1")
                row = cur.fetchone()

            if not row:
                conn.close()
                return jsonify({"status": "error", "message": "Upcoming match not found"}), 404

            fixture = dict(row)

            # 2. Server-Side Daily Quota Enforcement (3 distinct matches/day Free, Unlimited Pro)
            allowed, quota_state = check_and_unlock_match(conn, is_postgres, auth_user, fixture["fixture_id"])
            if not allowed:
                conn.close()
                return jsonify({
                    "status": "error",
                    "code": "QUOTA_EXCEEDED",
                    "message": "You have used today's 3 free AI match analyses. Upgrade to Pro ($7/month) for unlimited matches.",
                    "quota": quota_state,
                }), 403

            home_team = fixture["home_team"]
            away_team = fixture["away_team"]

            _, dynamic_ratings = preload_all_team_rows(cur)
            home_prof = get_team_historical_profile(cur, is_postgres, home_team)
            away_prof = get_team_historical_profile(cur, is_postgres, away_team)
            h2h = get_head_to_head(cur, is_postgres, home_team, away_team)
            home_lineup = get_team_top_players(cur, is_postgres, home_team, limit=11)
            away_lineup = get_team_top_players(cur, is_postgres, away_team, limit=11)

            # Fetch standings for both teams
            cur.execute(
                f"SELECT * FROM team_standings WHERE LOWER(team_name) IN ({param}, {param})",
                (home_team.lower(), away_team.lower()),
            )
            st_rows = [dict(r) for r in cur.fetchall()]
            h_st = next((s for s in st_rows if s["team_name"].lower() == home_team.lower()), None)
            a_st = next((s for s in st_rows if s["team_name"].lower() == away_team.lower()), None)

            subagent_bundle = orchestrator.run_subagents_for_fixture(
                fixture=fixture,
                home_prof=home_prof,
                away_prof=away_prof,
                dynamic_ratings=dynamic_ratings,
                home_players=home_lineup,
                away_players=away_lineup,
                home_standings=h_st,
                away_standings=a_st,
                h2h=h2h,
            )

            # Log pre-match forecast to Stage 5 prediction ledger
            log_forecast_to_ledger(conn, is_postgres, fixture, subagent_bundle["ensemble"])

            force_refresh = request.args.get("refresh", "").lower() == "true"
            ai_summary = fixture.get("ai_summary")
            ai_insights_raw = fixture.get("ai_insights")

            if not ai_summary or not ai_insights_raw or force_refresh:
                ai_summary, insights_list, model_used = orchestrator.synthesize_executive_dossier(
                    fixture=fixture,
                    home_prof=home_prof,
                    away_prof=away_prof,
                    subagent_bundle=subagent_bundle,
                    use_llm=True,
                )
                try:
                    cur.execute(
                        f"UPDATE upcoming_fixtures SET ai_summary = {param}, ai_insights = {param} WHERE fixture_id = {param}",
                        (ai_summary, json.dumps(insights_list), fixture["fixture_id"])
                    )
                    conn.commit()
                except Exception:
                    pass
            else:
                trace_event("DB", "Using cached ai_summary & ai_insights from upcoming_fixtures (pass ?refresh=true to regenerate)")
                try:
                    insights_list = json.loads(ai_insights_raw) if isinstance(ai_insights_raw, str) else ai_insights_raw
                except Exception:
                    insights_list = subagent_bundle["consolidated_insights"]

            conn.close()

            fixture["ai_summary"] = ai_summary
            payload = build_upcoming_match_payload(
                fixture=fixture,
                home_prof=home_prof,
                away_prof=away_prof,
                h2h=h2h,
                dynamic_ratings=dynamic_ratings,
                home_players=home_lineup,
                away_players=away_lineup,
                home_standings=h_st,
                away_standings=a_st,
                subagent_bundle=subagent_bundle,
            )
            payload["ai_summary"] = ai_summary
            payload["ai_insights"] = insights_list
            payload["lineups"] = {
                "home": home_lineup,
                "away": away_lineup,
            }

            resp_body = {"status": "success", "data": payload, "quota": quota_state, "user": auth_user}
            if req_trace is not None and parse_trace_level(req_trace) > 0:
                resp_body["trace"] = t_sess.to_dict()
            return jsonify(resp_body), 200

    except Exception as e:
        trace_event("ERROR", f"{request.method} {request.path} failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/chat', methods=['POST'])
def chat_query():
    """
    Multi-Agent Football Analytics Chat Engine.
    Routes user questions through `HeadOfAnalyticsOrchestrator` and the 5 Specialist Sub-Agents
    using tiered Gemini 3 / 3.1 models (`gemini-3.1-flash-lite-preview` & `gemini-3-flash-preview`).
    """
    data = request.get_json() or {}
    user_query = data.get("query", "").strip()
    match_context = data.get("matchContext", "")
    home_team = data.get("homeTeam", "").strip()
    away_team = data.get("awayTeam", "").strip()

    if not user_query:
        return jsonify({"status": "error", "message": "Query cannot be empty"}), 400

    # Parse homeTeam and awayTeam from matchContext ("Arsenal vs Chelsea") if not passed separately
    if (not home_team or not away_team) and " vs " in match_context:
        parts = match_context.split(" vs ", 1)
        home_team = home_team or parts[0].strip()
        away_team = away_team or parts[1].strip()

    req_trace = data.get("trace") if "trace" in data else request.args.get("trace")
    trace_lvl = parse_trace_level(req_trace) if req_trace is not None else None

    try:
        with trace_session(
            "POST /api/chat",
            level=trace_lvl,
            metadata={"query": user_query, "matchContext": match_context},
        ) as t_sess:
            conn, is_postgres = get_db()

            # Strict Sign-In Gate on AI Chat
            auth_user = get_authenticated_user(conn, is_postgres, request)
            if not auth_user:
                trace_event("WARN", "[AUTH] Blocked unauthenticated access to /api/chat → 401 AUTH_REQUIRED")
                conn.close()
                return jsonify({
                    "status": "error",
                    "code": "AUTH_REQUIRED",
                    "message": "Please sign in to chat with Football Counsel AI agents."
                }), 401

            cur = conn.cursor(cursor_factory=RealDictCursor) if is_postgres else conn.cursor()

            q_lower = user_query.lower()

            # Check if user explicitly named another team in the database
            cur.execute("SELECT DISTINCT home_team FROM match_stats WHERE home_score IS NOT NULL")
            all_teams = [r["home_team"] if isinstance(r, dict) else r[0] for r in cur.fetchall() if r]

            explicit_teams = []
            for t in all_teams:
                if t and t.lower() in q_lower:
                    explicit_teams.append(t)

            if not home_team and explicit_teams:
                home_team = explicit_teams[0]
            if not away_team and len(explicit_teams) > 1:
                away_team = explicit_teams[1]

            used_default_teams = False
            if not home_team:
                home_team = "Arsenal"
                used_default_teams = True
            if not away_team:
                away_team = "Chelsea"
                used_default_teams = True

            trace_event(
                "ROUTE",
                f"Resolved chat teams: {home_team} vs {away_team}",
                data={"explicit_in_query": explicit_teams, "default_fallback": used_default_teams},
            )

            _, dynamic_ratings = preload_all_team_rows(cur)
            home_prof = get_team_historical_profile(cur, is_postgres, home_team)
            away_prof = get_team_historical_profile(cur, is_postgres, away_team)
            h2h = get_head_to_head(cur, is_postgres, home_team, away_team)
            h_players = get_team_top_players(cur, is_postgres, home_team, limit=5)
            a_players = get_team_top_players(cur, is_postgres, away_team, limit=5)

            response_payload = orchestrator.handle_chat_query(
                user_query=user_query,
                home_team=home_team,
                away_team=away_team,
                competition="League",
                home_prof=home_prof,
                away_prof=away_prof,
                dynamic_ratings=dynamic_ratings,
                home_players=h_players,
                away_players=a_players,
                h2h=h2h,
                conn=conn,
                is_postgres=is_postgres,
            )

            conn.close()
            resp_body = {"status": "success", "data": response_payload}
            if req_trace is not None and parse_trace_level(req_trace) > 0:
                resp_body["trace"] = t_sess.to_dict()
            return jsonify(resp_body), 200

    except Exception as e:
        trace_event("ERROR", f"POST /api/chat failed: {type(e).__name__}: {e}")
        return jsonify({
            "status": "error",
            "message": f"Database query failed: {str(e)}"
        }), 500


@app.route('/api/validation/audit', methods=['GET'])
def validation_audit():
    """
    Stage 5: Chronological Walk-Forward Validation Audit endpoint.
    Evaluates the Dixon–Coles + Pi-Rating + EWMA model strictly out-of-sample across historical
    matches using Ranked Probability Score (RPS), Brier Score, and Log-Loss.
    """
    req_trace = request.args.get("trace")
    trace_lvl = parse_trace_level(req_trace) if req_trace is not None else None
    try:
        with trace_session("GET /api/validation/audit", level=trace_lvl) as t_sess:
            conn, is_postgres = get_db()
            cur = conn.cursor(cursor_factory=RealDictCursor) if is_postgres else conn.cursor()
            cur.execute("""
                SELECT match_id, match_date, competition, home_team, away_team,
                       home_score, away_score, home_xg, away_xg
                FROM match_stats
                WHERE home_score IS NOT NULL AND away_score IS NOT NULL
                ORDER BY match_date DESC
            """)
            all_rows = [dict(r) for r in cur.fetchall()]
            conn.close()

            audit_results = run_walk_forward_audit(all_rows, eval_window=250)
            resp_body = {
                "status": "success",
                "methodology": "Chronological Expanding-Window Walk-Forward Validation (Strict Kickoff Cutoff, Zero Future Leakage)",
                "data": audit_results,
            }
            if req_trace is not None and parse_trace_level(req_trace) > 0:
                resp_body["trace"] = t_sess.to_dict()
            return jsonify(resp_body), 200
    except Exception as e:
        trace_event("ERROR", f"{request.method} {request.path} failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/stats/overview', methods=['GET'])
def get_stats_overview():
    """Returns database telemetry: historical matches used for analysis & upcoming fixtures count."""
    try:
        conn, is_postgres = get_db()
        ensure_upcoming_ready(conn, is_postgres)
        cur = conn.cursor(cursor_factory=RealDictCursor) if is_postgres else conn.cursor()

        cur.execute("SELECT count(*) AS total_matches FROM match_stats WHERE home_score IS NOT NULL")
        r_m = cur.fetchone()
        total_matches = r_m['total_matches'] if isinstance(r_m, dict) else r_m[0]

        cur.execute("SELECT count(*) AS total_upcoming FROM upcoming_fixtures")
        r_u = cur.fetchone()
        total_upcoming = r_u['total_upcoming'] if isinstance(r_u, dict) else r_u[0]

        cur.execute("SELECT count(*) AS total_players FROM players")
        r_p = cur.fetchone()
        total_players = r_p['total_players'] if isinstance(r_p, dict) else r_p[0]

        cur.execute("SELECT count(DISTINCT competition) AS total_leagues FROM match_stats WHERE home_score IS NOT NULL")
        r_l = cur.fetchone()
        total_leagues = r_l['total_leagues'] if isinstance(r_l, dict) else r_l[0]

        conn.close()

        return jsonify({
            "status": "success",
            "engine": "Neon PostgreSQL" if is_postgres else "SQLite (football_counsel.db)",
            "metrics": {
                "matches": total_matches,
                "upcoming": total_upcoming,
                "players": total_players,
                "leagues": total_leagues,
                "ai_previews": total_upcoming
            }
        }), 200

    except Exception as e:
        trace_event("ERROR", f"{request.method} {request.path} failed: {type(e).__name__}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/previews', methods=['GET'])
def get_previews():
    """Fetches upcoming fixtures and their AI previews."""
    return get_matches()


if __name__ == '__main__':
    import sys
    if "--verbose" in sys.argv or "-v" in sys.argv:
        os.environ["AGENT_TRACE"] = "verbose"
        set_trace_level("verbose")
    elif "--trace" in sys.argv or "-t" in sys.argv:
        os.environ["AGENT_TRACE"] = "1"
        set_trace_level("1")
    if "--save-log" in sys.argv:
        os.environ["AGENT_TRACE_FILE"] = "1"

    active_lvl = parse_trace_level(os.getenv("AGENT_TRACE", "0"))
    lvl_label = {0: "OFF (pass --trace or --verbose to watch live steps)", 1: "SUMMARY (live step tree)", 2: "VERBOSE (full math + SQL + LLM prompts)"}[active_lvl]
    print(f"Starting Football Counsel Database API on http://127.0.0.1:5000 ...")
    print(f"Agent Live Trace: {lvl_label}")
    app.run(debug=True, port=5000)
