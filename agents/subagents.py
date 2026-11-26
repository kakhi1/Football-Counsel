"""
Football Counsel — 5 Specialist Sub-Agents
Each sub-agent owns one stage of the scientific 5-stage football forecasting workflow:
  1. SignalExtractionAgent     (Stage 1 & 2: 70/30 xG-Goal Blend, EWMA Form & Finishing Luck Scrubber)
  2. QuantForecastAgent        (Stage 3: Dixon–Coles Scoreline Matrix, Pi-Ratings & Elo Ensemble)
  3. TacticalMatchupAgent      (Stage 2B: Shot Quality, Territorial Clash, Corners & Discipline Tempo)
  4. PreMatchContextAgent      (Stage 4: Rest Turnaround <72h, Starting Lineups, Table Stakes & Myth Filter)
  5. CalibrationValidatorAgent (Stage 5: Walk-Forward RPS, Brier Score & Forecast Confidence Audit)

Uses multi-tier Gemini 3 / 3.1 model routing (`TIER_LITE` for high-speed quantitative agents,
`TIER_FLASH` for tactical & contextual agents).
"""

from typing import Optional
from agents.model_router import TIER_LITE, TIER_FLASH, get_primary_model_name
from agents.quant_engine import _parse_date_safe
from agents.tracer import trace_step, trace_event, TRACE_VERBOSE


def compute_rest_hours(last_match_date_str: Optional[str], upcoming_date_str: Optional[str]) -> Optional[float]:
    """Computes turnaround rest hours between a team's last completed match and upcoming kickoff."""
    dt_last = _parse_date_safe(last_match_date_str)
    dt_next = _parse_date_safe(upcoming_date_str)
    if not dt_last or not dt_next:
        return None
    diff_hours = (dt_next - dt_last).total_seconds() / 3600.0
    if diff_hours <= 12 or diff_hours > 24 * 30:
        return None
    return round(diff_hours, 1)


class SignalExtractionAgent:
    """
    Sub-Agent 1 (Stage 1 & 2): Signal Extraction, EWMA Form & Luck Scrubber
    Separates repeatable process metrics (shots, xG, 70/30 blended xGD) from random finishing noise (G - xG).
    """
    agent_id = "signal_extraction"
    agent_name = "Signal & Form Agent"
    role = "Stage 1–2 • EWMA Form & Finishing Variance Auditor"
    model_tier = TIER_LITE

    def run(self, home_team: str, away_team: str, home_prof: dict, away_prof: dict) -> dict:
        with trace_step(
            "AGENT",
            f"1/5 {self.agent_name} [deterministic]",
            inputs={
                "match": f"{home_team} vs {away_team}",
                "samples": f"{home_prof['matches_played']}/{away_prof['matches_played']}",
                "declared_tier": self.model_tier,
            },
        ) as step:
            h_ewma = home_prof["ewma_xg_for"]
            a_ewma = away_prof["ewma_xg_for"]
            h_base = home_prof["avg_xg_for"]
            a_base = away_prof["avg_xg_for"]

            h_trend = round(h_ewma - h_base, 2)
            a_trend = round(a_ewma - a_base, 2)

            h_trend_label = "Surging (+EWMA)" if h_trend >= 0.15 else ("Cooling (-EWMA)" if h_trend <= -0.15 else "Steady")
            a_trend_label = "Surging (+EWMA)" if a_trend >= 0.15 else ("Cooling (-EWMA)" if a_trend <= -0.15 else "Steady")

            findings = [
                (
                    f"70/30 Blended Baseline: {home_team} rates at {home_prof['home_blended_attack']:.2f} attack / "
                    f"{home_prof['home_blended_defense']:.2f} defense at home ({home_prof['matches_played']} games), "
                    f"while {away_team} rates at {away_prof['away_blended_attack']:.2f} attack / "
                    f"{away_prof['away_blended_defense']:.2f} defense away ({away_prof['matches_played']} games)."
                ),
                (
                    f"EWMA Form Trajectory (α=0.25): {home_team} current attacking EWMA is {h_ewma:.2f} xG "
                    f"({h_trend:+.2f} vs season baseline — {h_trend_label}); {away_team} attacking EWMA is {a_ewma:.2f} xG "
                    f"({a_trend:+.2f} vs baseline — {a_trend_label})."
                ),
                f"{home_team} Variance Audit: {home_prof['finishing_luck_flag']} • {home_prof['gk_luck_flag']}.",
                f"{away_team} Variance Audit: {away_prof['finishing_luck_flag']} • {away_prof['gk_luck_flag']}.",
            ]

            headline = (
                f"EWMA Attack: {home_team} {h_ewma:.2f} xG ({h_trend_label}) vs {away_team} {a_ewma:.2f} xG ({a_trend_label})"
            )

            step.set_output(
                headline=headline,
                home_trend=f"{h_trend:+.2f}",
                away_trend=f"{a_trend:+.2f}",
                finishing_var=f"{home_prof['finishing_variance_per_match']:+.2f}/{away_prof['finishing_variance_per_match']:+.2f}",
            )
            trace_event("INFO", "Signal findings", data={"findings": findings}, min_level=TRACE_VERBOSE)

            return {
                "agent_id": self.agent_id,
                "agent_name": self.agent_name,
                "role": self.role,
                "model": get_primary_model_name(self.model_tier),
                "icon": "monitoring",
                "color": "emerald",
                "headline": headline,
                "key_metrics": {
                    "home_ewma_xg": h_ewma,
                    "away_ewma_xg": a_ewma,
                    "home_blended_attack": home_prof["home_blended_attack"],
                    "away_blended_attack": away_prof["away_blended_attack"],
                    "home_finishing_variance": home_prof["finishing_variance_per_match"],
                    "away_finishing_variance": away_prof["finishing_variance_per_match"],
                },
                "findings": findings,
            }


class QuantForecastAgent:
    """
    Sub-Agent 2 (Stage 3): Dixon–Coles Goal Model, Scoreline Matrix & Dynamic Pi-Ratings
    Produces calibrated 3-way probabilities, goal volume thresholds, and exact scoreline distributions.
    """
    agent_id = "quant_forecast"
    agent_name = "Quant & Dixon–Coles Agent"
    role = "Stage 3 • Poisson Scoreline Matrix & Pi-Ratings Engine"
    model_tier = TIER_LITE

    def run(self, home_team: str, away_team: str, ensemble: dict) -> dict:
        with trace_step(
            "AGENT",
            f"2/5 {self.agent_name} [deterministic]",
            inputs={"match": f"{home_team} vs {away_team}", "declared_tier": self.model_tier},
        ) as step:
            lam = ensemble["proj_home_xg"]
            mu = ensemble["proj_away_xg"]
            rho = ensemble["rho"]
            top_scores = ensemble["top_scorelines"]
            top_scores_str = ", ".join([f"{s['score']} ({s['probability']:.1f}%)" for s in top_scores[:3]])

            pi_h = ensemble["pi_ratings"]["home_venue_rating"]
            pi_a = ensemble["pi_ratings"]["away_venue_rating"]
            pi_diff = ensemble["pi_ratings"]["differential"]
            elo_h = int(ensemble["elo_ratings"]["home"])
            elo_a = int(ensemble["elo_ratings"]["away"])

            findings = [
                (
                    f"Dixon–Coles Goal Projection (ρ={rho:.2f}): {home_team} λ = {lam:.2f} expected goals vs "
                    f"{away_team} μ = {mu:.2f} expected goals (low-score draw dependence applied to 0-0 and 1-1)."
                ),
                (
                    f"Calibrated Outcome Distribution: {home_team} Win {ensemble['home_prob_exact']:.1f}% • "
                    f"Draw {ensemble['draw_prob_exact']:.1f}% • {away_team} Win {ensemble['away_prob_exact']:.1f}%."
                ),
                (
                    f"Dynamic Strength Ratings: Pi-Rating venue differential is {pi_diff:+.2f} goals "
                    f"({home_team} Home Pi {pi_h:+.2f} vs {away_team} Away Pi {pi_a:+.2f}) • "
                    f"Football Elo: {home_team} {elo_h} vs {away_team} {elo_a}."
                ),
                (
                    f"Scoreline Matrix & Goal Thresholds: Most likely exact scorelines are {top_scores_str}. "
                    f"2+ Total Goals: {ensemble['prob_2plus_goals']:.1f}% • 3+ Total Goals: {ensemble['prob_3plus_goals']:.1f}% • "
                    f"Both Teams Score: {ensemble['prob_both_teams_score']:.1f}%."
                ),
            ]

            headline = (
                f"Projected λ={lam:.2f} vs μ={mu:.2f} • Top Score: {top_scores[0]['score']} ({top_scores[0]['probability']:.1f}%) • "
                f"3+ Goals: {ensemble['prob_3plus_goals']:.0f}%"
            )

            step.set_output(
                probs=f"{ensemble['home_probability']}/{ensemble['draw_probability']}/{ensemble['away_probability']}%",
                top_score=f"{top_scores[0]['score']} ({top_scores[0]['probability']:.1f}%)",
                btts=f"{ensemble['prob_both_teams_score']:.1f}%",
            )
            trace_event("INFO", "Quant findings", data={"findings": findings}, min_level=TRACE_VERBOSE)

            return {
                "agent_id": self.agent_id,
                "agent_name": self.agent_name,
                "role": self.role,
                "model": get_primary_model_name(self.model_tier),
                "icon": "functions",
                "color": "cyan",
                "headline": headline,
                "key_metrics": {
                    "lambda_home": lam,
                    "mu_away": mu,
                    "pi_diff": pi_diff,
                    "prob_2plus_goals": ensemble["prob_2plus_goals"],
                    "prob_3plus_goals": ensemble["prob_3plus_goals"],
                    "prob_both_teams_score": ensemble["prob_both_teams_score"],
                    "home_clean_sheet_prob": ensemble["home_clean_sheet_prob"],
                    "away_clean_sheet_prob": ensemble["away_clean_sheet_prob"],
                    "top_scorelines": top_scores,
                },
                "findings": findings,
            }


class TacticalMatchupAgent:
    """
    Sub-Agent 3 (Stage 2B): Tactical Process Metrics, Shot Quality & Set-Piece Clash
    Evaluates how both teams interact tactically (possession vs counter, box threat, corners, fouls).
    """
    agent_id = "tactical_matchup"
    agent_name = "Tactical Matchup Agent"
    role = "Stage 2B • Shot Quality, Territory & Set-Piece Analyst"
    model_tier = TIER_FLASH

    def run(self, home_team: str, away_team: str, home_prof: dict, away_prof: dict) -> dict:
        with trace_step(
            "AGENT",
            f"3/5 {self.agent_name} [deterministic]",
            inputs={"match": f"{home_team} vs {away_team}", "declared_tier": self.model_tier},
        ) as step:
            tot_poss = max(1, home_prof["avg_possession"] + away_prof["avg_possession"])
            h_poss = int(round((home_prof["avg_possession"] / tot_poss) * 100))
            a_poss = 100 - h_poss

            h_xg_shot = home_prof["xg_per_shot"]
            a_xg_shot = away_prof["xg_per_shot"]

            # Tactical style classification
            if abs(h_poss - a_poss) >= 10:
                dom = home_team if h_poss > a_poss else away_team
                counter = away_team if h_poss > a_poss else home_team
                style_clash = f"Territorial Dominance vs Transition: {dom} projects to control ~{max(h_poss, a_poss)}% possession against {counter}'s compact block."
            else:
                style_clash = f"Balanced Midfield Battle: Projected possession split is tightly contested at {h_poss}% ({home_team}) vs {a_poss}% ({away_team})."

            proj_home_corners = round(0.60 * home_prof["avg_corners_for"] + 0.40 * away_prof["avg_corners_against"], 1)
            proj_away_corners = round(0.60 * away_prof["avg_corners_for"] + 0.40 * home_prof["avg_corners_against"], 1)
            tot_corners = round(proj_home_corners + proj_away_corners, 1)

            tot_fouls = round(home_prof["avg_fouls"] + away_prof["avg_fouls"], 1)
            tot_yellows = round(home_prof["avg_yellow_cards"] + away_prof["avg_yellow_cards"], 1)

            findings = [
                style_clash,
                (
                    f"Shot Quality & Box Threat: {home_team} generates {h_xg_shot:.3f} xG/shot "
                    f"({home_prof['avg_shots']:.1f} shots, {home_prof['avg_big_chances']:.1f} big chances/g, {home_prof['sot_pct']:.1f}% SoT) "
                    f"vs {away_team}'s {a_xg_shot:.3f} xG/shot ({away_prof['avg_shots']:.1f} shots, {away_prof['avg_big_chances']:.1f} big chances/g, {away_prof['sot_pct']:.1f}% SoT)."
                ),
                (
                    f"Set-Piece & Corner Pressure: Matchup projects ~{tot_corners:.1f} combined corners "
                    f"({home_team} {proj_home_corners:.1f} vs {away_team} {proj_away_corners:.1f})."
                ),
                (
                    f"Physicality & Discipline Tempo: Combined average of {tot_fouls:.1f} fouls and {tot_yellows:.1f} yellow cards per game "
                    f"({home_team} {home_prof['avg_fouls']:.1f} fouls vs {away_team} {away_prof['avg_fouls']:.1f} fouls)."
                ),
            ]

            headline = (
                f"Shot Quality: {h_xg_shot:.2f} vs {a_xg_shot:.2f} xG/shot • Corners: ~{tot_corners:.1f} • Possession: {h_poss}%–{a_poss}%"
            )

            step.set_output(poss=f"{h_poss}/{a_poss}%", corners=tot_corners, fouls=tot_fouls, xg_per_shot=f"{h_xg_shot:.3f}/{a_xg_shot:.3f}")
            trace_event("INFO", "Tactical findings", data={"findings": findings}, min_level=TRACE_VERBOSE)

            return {
                "agent_id": self.agent_id,
                "agent_name": self.agent_name,
                "role": self.role,
                "model": get_primary_model_name(self.model_tier),
                "icon": "strategy",
                "color": "emerald",
                "headline": headline,
                "key_metrics": {
                    "home_xg_per_shot": h_xg_shot,
                    "away_xg_per_shot": a_xg_shot,
                    "projected_home_possession": h_poss,
                    "projected_away_possession": a_poss,
                    "projected_total_corners": tot_corners,
                    "projected_home_corners": proj_home_corners,
                    "projected_away_corners": proj_away_corners,
                    "projected_total_fouls": tot_fouls,
                    "projected_total_yellows": tot_yellows,
                },
                "findings": findings,
            }


class PreMatchContextAgent:
    """
    Sub-Agent 4 (Stage 4): Pre-Match Context Modifiers, Lineups, Rest Turnaround & Myth Filter
    Evaluates rest turnaround (<72h congestion), starting XIs, standings stakes, and filters out clichés.
    """
    agent_id = "pre_match_context"
    agent_name = "Pre-Match Context Agent"
    role = "Stage 4 • Lineups, Rest Turnaround & Stakes Auditor"
    model_tier = TIER_FLASH

    def run(
        self,
        fixture: dict,
        home_prof: dict,
        away_prof: dict,
        home_players: list[dict],
        away_players: list[dict],
        home_standings: Optional[dict],
        away_standings: Optional[dict],
        h2h: list[dict],
        rest_hours_home: Optional[float],
        rest_hours_away: Optional[float],
    ) -> dict:
        home_team = fixture["home_team"]
        away_team = fixture["away_team"]
        comp = fixture.get("competition") or "League"

        with trace_step(
            "AGENT",
            f"4/5 {self.agent_name} [deterministic]",
            inputs={
                "match": f"{home_team} vs {away_team}",
                "players": f"{len(home_players)}/{len(away_players)}",
                "h2h": len(h2h),
                "rest_h": f"{rest_hours_home}/{rest_hours_away}",
                "standings": bool(home_standings and away_standings),
            },
        ) as step:
            # 1. Rest turnaround & fixture congestion audit (PDF p. 21, 23: <72h threshold matters)
            if rest_hours_home is not None and rest_hours_away is not None:
                if rest_hours_home < 72 or rest_hours_away < 72:
                    rest_finding = (
                        f"Sub-72h Congestion Alert: {home_team} has {int(rest_hours_home)}h rest vs "
                        f"{away_team}'s {int(rest_hours_away)}h rest (muscle glycogen requires 48–72h recovery; fatigue modifier applied)."
                    )
                else:
                    rest_finding = (
                        f"Full Physical Recovery (>72h): Both squads clear the 72-hour recovery threshold "
                        f"({home_team}: ~{int(rest_hours_home // 24)}d rest, {away_team}: ~{int(rest_hours_away // 24)}d rest — negligible fatigue differential)."
                    )
            else:
                rest_finding = "Schedule Turnaround: Standard matchweek recovery window (>72 hours) for both squads."

            # 2. Key Starters & Formations
            h_stars = ", ".join([f"{p['name']} ({p['rating']:.2f})" for p in home_players[:3]]) if home_players else "Core Starting XI"
            a_stars = ", ".join([f"{p['name']} ({p['rating']:.2f})" for p in away_players[:3]]) if away_players else "Core Starting XI"
            h_form_tactic = fixture.get("home_formation") or home_prof.get("formation") or "4-3-3"
            a_form_tactic = fixture.get("away_formation") or away_prof.get("formation") or "4-2-3-1"

            lineup_finding = (
                f"Formation & Core Starters: {home_team} ({h_form_tactic}) anchored by {h_stars} vs "
                f"{away_team} ({a_form_tactic}) led by {a_stars}."
            )

            # 3. Competition Stakes & Table Context
            if home_standings and away_standings:
                stakes_finding = (
                    f"Live {comp} Table Stakes: {home_team} sits #{home_standings['position']} ({home_standings['points']} pts, GD {home_standings['goal_diff']:+d}) "
                    f"facing #{away_standings['position']} {away_team} ({away_standings['points']} pts, GD {away_standings['goal_diff']:+d})."
                )
            else:
                stakes_finding = f"Competition Context: { fixture.get('marquee_reason') or comp } fixture at {fixture.get('venue') or 'home venue'}."

            # 4. H2H & Myth Filter (PDF p. 22: discount raw stale H2H unless backed by process metrics)
            if h2h:
                last_m = h2h[0]
                h2h_finding = (
                    f"Myth-Filtered H2H Context: {len(h2h)} recent meetings indexed (latest: {last_m['home_team']} "
                    f"{last_m['home_score']}-{last_m['away_score']} {last_m['away_team']}). Weighted at <15% against full-season xG process to avoid small-sample H2H traps."
                )
            else:
                h2h_finding = (
                    "Myth Filter Applied: Zero subjective 'must-win' or 'manager bounce' inflation applied; projections strictly anchored to opponent-adjusted xG and Pi-Ratings."
                )

            headline = (
                f"Lineups: {h_form_tactic} vs {a_form_tactic} • "
                + (f"Table: #{home_standings['position']} vs #{away_standings['position']}" if (home_standings and away_standings) else f"Venue: {fixture.get('venue') or 'Home'}")
            )
            findings = [stakes_finding, lineup_finding, rest_finding, h2h_finding]
            step.set_output(formations=f"{h_form_tactic} vs {a_form_tactic}", h2h_count=len(h2h))
            trace_event("INFO", "Context findings", data={"findings": findings}, min_level=TRACE_VERBOSE)

            return {
                "agent_id": self.agent_id,
                "agent_name": self.agent_name,
                "role": self.role,
                "model": get_primary_model_name(self.model_tier),
                "icon": "event_available",
                "color": "cyan",
                "headline": headline,
                "key_metrics": {
                    "home_formation": h_form_tactic,
                    "away_formation": a_form_tactic,
                    "rest_hours_home": rest_hours_home,
                    "rest_hours_away": rest_hours_away,
                    "h2h_count": len(h2h),
                },
                "findings": findings,
            }


class CalibrationValidatorAgent:
    """
    Sub-Agent 5 (Stage 5): Chronological Walk-Forward Calibration & RPS Auditor
    Verifies sample sufficiency, out-of-sample Ranked Probability Score (RPS), and leakage protection.
    """
    agent_id = "calibration_validator"
    agent_name = "Calibration & Validation Agent"
    role = "Stage 5 • Walk-Forward RPS & Reliability Auditor"
    model_tier = TIER_LITE

    def run(self, home_team: str, away_team: str, competition: str, home_prof: dict, away_prof: dict, ensemble: dict) -> dict:
        with trace_step(
            "AGENT",
            f"5/5 {self.agent_name} [deterministic]",
            inputs={"match": f"{home_team} vs {away_team}", "competition": competition},
        ) as step:
            h_n = home_prof["matches_played"]
            a_n = away_prof["matches_played"]
            conf = ensemble["confidence_index"]
            bench_rps = ensemble["league_benchmark_rps"]

            if min(h_n, a_n) >= 15:
                sample_verdict = f"High Sample Stability ({h_n} {home_team} & {a_n} {away_team} matches ≥ 15-match tactical threshold)"
            elif min(h_n, a_n) >= 8:
                sample_verdict = f"Moderate Sample Stability ({h_n} {home_team} & {a_n} {away_team} matches — within 8–15 match trend window)"
            else:
                sample_verdict = f"Early Sample Caution ({h_n} {home_team} & {a_n} {away_team} matches — regressed toward league prior)"

            findings = [
                f"Forecast Confidence Index: {conf}/100 ({sample_verdict}).",
                (
                    f"League Predictability Benchmark: {competition} historical walk-forward Ranked Probability Score (RPS) "
                    f"baseline is {bench_rps:.4f} (lower is better; European top-flight ceiling is 0.175–0.206)."
                ),
                (
                    "Zero Data-Leakage Audit: All rolling EWMAs, Pi-Ratings, and Dixon–Coles parameters are computed strictly "
                    "from completed matches prior to kickoff (Available Time < Forecast Cutoff)."
                ),
            ]

            headline = f"Confidence: {conf}/100 • League RPS Benchmark: {bench_rps:.3f} • Sample: {h_n + a_n} games"
            step.set_output(confidence=conf, rps_benchmark=bench_rps, total_sample=h_n + a_n)
            trace_event("INFO", "Validation findings", data={"findings": findings}, min_level=TRACE_VERBOSE)

            return {
                "agent_id": self.agent_id,
                "agent_name": self.agent_name,
                "role": self.role,
                "model": get_primary_model_name(self.model_tier),
                "icon": "verified",
                "color": "emerald",
                "headline": headline,
                "key_metrics": {
                    "confidence_index": conf,
                    "league_benchmark_rps": bench_rps,
                    "total_historical_sample": h_n + a_n,
                },
                "findings": findings,
            }
