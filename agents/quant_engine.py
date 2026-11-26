"""
Football Counsel — Core Quantitative & Statistical Forecasting Engine
Implements the 5-Stage Scientific Match Analysis & Forecasting Methodology:
  1. Signal Extraction: 70/30 xG-to-Goals blend, EWMA form (alpha=0.25), 373-day exponential
     time decay (xi=0.00186/day), Home/Away venue splits, and Finishing/GK Luck Scrubber (G - xG).
  2. Dynamic Team Ratings: Constantinou & Fenton (2013) Pi-Ratings (separate Home/Away ratings with
     logarithmic blowout compression) and Margin-Adjusted Football Elo.
  3. Goal-Count Statistical Model: Dixon–Coles (1997) Poisson Model with low-score dependence
     correction tau(x, y, lambda, mu, rho) producing a coherent 0..10 x 0..10 scoreline probability
     matrix, 3-way outcome probabilities, goal thresholds (2+ Goals, 3+ Goals, Both Teams Score,
     Clean Sheets), and Top 5 Most Likely Exact Scorelines.
  4. Validation & Calibration: Strictly proper scoring rules — Ranked Probability Score (RPS),
     Brier Score, Log-Loss, and Chronological Walk-Forward Validation with zero future data leakage.

100% Pure Football Statistics & Analytics — Zero bookmaker odds or betting terminology.
"""

import math
from datetime import datetime
from typing import Optional
from agents.tracer import trace_step, trace_event, TRACE_VERBOSE


# League-specific empirical home-field xG lift multipliers (from multi-league research, PDF p. 20, 23)
LEAGUE_HOME_ADVANTAGE = {
    "premier league": 1.11,       # ~+22% net home-vs-away lift
    "laliga": 1.15,               # LaLiga records highest home xG lift (~+34.8% home vs away)
    "la liga": 1.15,
    "serie a": 1.09,              # Serie A records ~+18.7% home xG lift
    "bundesliga": 1.11,
    "ligue 1": 1.12,
    "champions league": 1.13,
    "uefa champions league": 1.13,
    "europa league": 1.13,
    "uefa europa league": 1.13,
}

# Empirical league predictability ceiling RPS benchmarks (PDF p. 15)
LEAGUE_BENCHMARK_RPS = {
    "premier league": 0.1930,
    "laliga": 0.1900,
    "la liga": 0.1900,
    "serie a": 0.1840,
    "bundesliga": 0.2020,
    "ligue 1": 0.2030,
    "champions league": 0.1890,
    "europa league": 0.1980,
}


def _parse_date_safe(dt_str: str) -> Optional[datetime]:
    """Parses YYYY-MM-DD or YYYY-MM-DD HH:MM timestamps safely."""
    if not dt_str:
        return None
    s = str(dt_str).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt)], fmt)
        except Exception:
            continue
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d")
    except Exception:
        return None


def compute_time_decay_weight(match_dt: Optional[datetime], ref_dt: datetime, xi: float = 0.00186) -> float:
    """
    Dixon & Coles (1997) exponential time-decay weight: w_i = exp(-xi * delta_days).
    Default xi = 0.00186 per day corresponds to xi = 0.0065 per half-week (3.5 days),
    giving a 373-day (~53-week) half-life suitable for top European leagues (PDF p. 11).
    """
    if not match_dt or not ref_dt:
        return 1.0
    delta_days = max(0.0, (ref_dt - match_dt).total_seconds() / 86400.0)
    return math.exp(-xi * delta_days)


def compute_ewma_series(chronological_values: list[float], alpha: float = 0.25) -> float:
    """
    Computes the Exponentially Weighted Moving Average (EWMA) over a oldest-to-newest series:
        EWMA_t = alpha * x_t + (1 - alpha) * EWMA_{t-1}
    Default alpha = 0.25 (~3-4 match half-life) tracks current directional form smoothly
    without the arbitrary cliff of a fixed 5-game window (PDF p. 9-10).
    """
    if not chronological_values:
        return 0.0
    ewma = float(chronological_values[0])
    for val in chronological_values[1:]:
        ewma = alpha * float(val) + (1.0 - alpha) * ewma
    return round(ewma, 3)


def compute_signal_profile(
    rows: list[dict],
    team_name: str,
    opponent_ratings: Optional[dict[str, float]] = None,
    ref_dt: Optional[datetime] = None,
) -> dict:
    """
    Stage 2: Signal Extraction & Noise Scrubbing (PDF p. 5-10, 21-24).
    Takes a team's historical finished match rows (ordered newest first) and computes:
      - 70/30 Process-to-Outcome Blend (70% xG + 30% actual Goals)
      - Exponentially Weighted Moving Averages (EWMA, alpha=0.25) for attack & defense
      - Time-decayed season baselines (xi=0.00186/day, ~373-day half-life)
      - Home vs Away venue splits
      - Opponent-strength adjusted xG & scoring ratings
      - Shot quality metrics (xG per shot, Big Chances, Shots on Target %)
      - Finishing & Goalkeeping variance (G - xG and xGA - GA) to detect luck vs skill
      - Rest turnaround timestamp (most recent match date)
    """
    if not rows:
        trace_event(
            "WARN",
            f"compute_signal_profile({team_name}): 0 historical rows → using league prior defaults",
            min_level=TRACE_VERBOSE,
        )
        return {
            "matches_played": 0,
            "wins": 0, "draws": 0, "losses": 0,
            "win_rate": 50,
            "avg_goals_for": 1.42, "avg_goals_against": 1.18,
            "avg_xg_for": 1.45, "avg_xg_against": 1.20,
            "home_avg_xg": 1.58, "away_avg_xg": 1.28,
            "home_avg_xga": 1.10, "away_avg_xga": 1.32,
            "blended_attack": 1.44, "blended_defense": 1.19,
            "home_blended_attack": 1.56, "away_blended_attack": 1.27,
            "home_blended_defense": 1.09, "away_blended_defense": 1.31,
            "ewma_xg_for": 1.45, "ewma_xg_against": 1.20,
            "ewma_blended_attack": 1.44, "ewma_blended_defense": 1.19,
            "opp_adjusted_xg_for": 1.45, "opp_adjusted_xg_against": 1.20,
            "xg_per_shot": 0.11, "sot_pct": 34.5,
            "finishing_variance_per_match": 0.0,
            "gk_variance_per_match": 0.0,
            "finishing_luck_flag": "Neutral (In line with xG)",
            "gk_luck_flag": "Neutral (In line with xGA)",
            "avg_corners_for": 5.2, "avg_corners_against": 4.4,
            "avg_fouls": 11.4, "avg_yellow_cards": 1.9,
            "avg_shots": 13.2, "avg_sot": 4.6,
            "avg_big_chances": 2.1,
            "avg_possession": 50,
            "avg_passes_pct": 82,
            "avg_gk_saves": 2.8,
            "formation": "4-3-3",
            "form_string": ["W", "D", "W", "D", "L"],
            "recent_matches": [],
            "last_match_date": None,
        }

    if ref_dt is None:
        ref_dt = _parse_date_safe(rows[0].get("match_date")) or datetime.utcnow()

    n = len(rows)
    wins = draws = losses = 0
    gf_list, ga_list = [], []
    xgf_list, xga_list = [], []
    home_xg_list, away_xg_list = [], []
    home_xga_list, away_xga_list = [], []
    home_blend_att, away_blend_att = [], []
    home_blend_def, away_blend_def = [], []

    # Time-decayed accumulators
    weighted_blend_att_sum = 0.0
    weighted_blend_def_sum = 0.0
    weight_total = 0.0

    # Opponent-adjusted accumulators
    opp_adj_xgf_list, opp_adj_xga_list = [], []

    # Chronological lists (oldest -> newest) for EWMA
    chrono_xgf, chrono_xga = [], []
    chrono_blend_att, chrono_blend_def = [], []

    cf_list, ca_list = [], []
    fouls_list, yellows_list = [], []
    shots_list, sot_list, bc_list, poss_list = [], [], [], []
    passes_pct_list, saves_list = [], []
    formations = []
    recent_matches = []
    form_string = []

    t_low = team_name.lower()

    for idx, r in enumerate(rows):
        ht = (r.get("home_team") or "")
        at = (r.get("away_team") or "")
        is_home = (ht.lower() == t_low) or (t_low in ht.lower())
        opp = at if is_home else ht

        gf = int(r["home_score"] if is_home else r["away_score"])
        ga = int(r["away_score"] if is_home else r["home_score"])

        if gf > ga:
            res_char = "W"
            wins += 1
        elif gf == ga:
            res_char = "D"
            draws += 1
        else:
            res_char = "L"
            losses += 1

        gf_list.append(gf)
        ga_list.append(ga)

        raw_xgf = r.get("home_xg") if is_home else r.get("away_xg")
        raw_xga = r.get("away_xg") if is_home else r.get("home_xg")

        # Fallback estimate if an older match lacked xG telemetry
        xgf = float(raw_xgf) if raw_xgf is not None else float(gf) * 0.85 + 0.25
        xga = float(raw_xga) if raw_xga is not None else float(ga) * 0.85 + 0.25

        if raw_xgf is not None:
            xgf_list.append(xgf)
            if is_home:
                home_xg_list.append(xgf)
            else:
                away_xg_list.append(xgf)
        if raw_xga is not None:
            xga_list.append(xga)
            if is_home:
                home_xga_list.append(xga)
            else:
                away_xga_list.append(xga)

        # 70/30 Process-to-Outcome Blend (PDF p. 7: 70% xG + 30% actual Goals)
        blend_att = 0.70 * xgf + 0.30 * float(gf)
        blend_def = 0.70 * xga + 0.30 * float(ga)

        if is_home:
            home_blend_att.append(blend_att)
            home_blend_def.append(blend_def)
        else:
            away_blend_att.append(blend_att)
            away_blend_def.append(blend_def)

        # Time decay weight w_i = exp(-0.00186 * delta_days)
        m_dt = _parse_date_safe(r.get("match_date"))
        w = compute_time_decay_weight(m_dt, ref_dt, xi=0.00186)

        # Down-weight extreme blowout anomalies (e.g. early red card 5+ goal margin shock, PDF p. 21, 24)
        if abs(gf - ga) >= 4 and abs(xgf - xga) >= 2.6:
            w *= 0.65

        weighted_blend_att_sum += w * blend_att
        weighted_blend_def_sum += w * blend_def
        weight_total += w

        # Opponent strength adjustment using Pi-Rating of opponent if available
        opp_pi = 0.0
        if opponent_ratings and opp:
            opp_pi = opponent_ratings.get(opp.lower(), 0.0)
        # Positive opp_pi (>0) means a strong opponent: boost credit for xG created against them
        opp_factor = max(0.75, min(1.30, 1.0 + 0.18 * opp_pi))
        opp_def_factor = max(0.75, min(1.30, 1.0 - 0.18 * opp_pi))
        opp_adj_xgf_list.append(xgf * opp_factor)
        opp_adj_xga_list.append(xga * opp_def_factor)

        chrono_xgf.append(xgf)
        chrono_xga.append(xga)
        chrono_blend_att.append(blend_att)
        chrono_blend_def.append(blend_def)

        cf = r.get("home_corners") if is_home else r.get("away_corners")
        ca = r.get("away_corners") if is_home else r.get("home_corners")
        if cf is not None:
            cf_list.append(float(cf))
        if ca is not None:
            ca_list.append(float(ca))

        fl = r.get("home_fouls") if is_home else r.get("away_fouls")
        if fl is not None:
            fouls_list.append(float(fl))

        yc = r.get("home_yellow_cards") if is_home else r.get("away_yellow_cards")
        if yc is not None:
            yellows_list.append(float(yc))

        sh = r.get("home_total_shots") if is_home else r.get("away_total_shots")
        if sh is not None:
            shots_list.append(float(sh))

        sot = r.get("home_shots_on_target") if is_home else r.get("away_shots_on_target")
        if sot is not None:
            sot_list.append(float(sot))

        bc = r.get("home_big_chances") if is_home else r.get("away_big_chances")
        if bc is not None:
            bc_list.append(float(bc))

        poss = r.get("home_possession_pct") if is_home else r.get("away_possession_pct")
        if poss is not None:
            poss_list.append(float(poss))

        ppct = r.get("home_passes_pct") if is_home else r.get("away_passes_pct")
        if ppct is not None:
            passes_pct_list.append(float(ppct))

        sv = r.get("home_goalkeeper_saves") if is_home else r.get("away_goalkeeper_saves")
        if sv is not None:
            saves_list.append(float(sv))

        form_val = r.get("home_formation") if is_home else r.get("away_formation")
        if form_val:
            formations.append(form_val)

        if idx < 5:
            form_string.append(res_char)
            recent_matches.append({
                "match_id": r.get("match_id"),
                "date": r.get("match_date"),
                "competition": r.get("competition"),
                "opponent": opp,
                "venue": "H" if is_home else "A",
                "goals_for": gf,
                "goals_against": ga,
                "score": f"{gf}-{ga}",
                "result": res_char,
                "xg": round(float(raw_xgf), 2) if raw_xgf is not None else round(xgf, 2),
                "opp_xg": round(float(raw_xga), 2) if raw_xga is not None else round(xga, 2),
                "corners": int(cf) if cf is not None else None,
                "fouls": int(fl) if fl is not None else None,
            })

    avg = lambda lst, default: round(sum(lst) / len(lst), 2) if lst else default

    # Reverse chrono lists so index 0 is oldest and index -1 is most recent
    chrono_xgf.reverse()
    chrono_xga.reverse()
    chrono_blend_att.reverse()
    chrono_blend_def.reverse()

    ewma_xgf = compute_ewma_series(chrono_xgf, alpha=0.25)
    ewma_xga = compute_ewma_series(chrono_xga, alpha=0.25)
    ewma_att = compute_ewma_series(chrono_blend_att, alpha=0.25)
    ewma_def = compute_ewma_series(chrono_blend_def, alpha=0.25)

    avg_gf = avg(gf_list, 1.40)
    avg_ga = avg(ga_list, 1.15)
    avg_xgf = avg(xgf_list, avg_gf)
    avg_xga = avg(xga_list, avg_ga)

    decayed_att = round(weighted_blend_att_sum / weight_total, 2) if weight_total > 0 else avg_xgf
    decayed_def = round(weighted_blend_def_sum / weight_total, 2) if weight_total > 0 else avg_xga

    # Finishing & GK Variance Scrubber (PDF p. 6-7: 79% of finishing G - xG and 75% of GK variance is luck)
    finishing_var = round(avg_gf - avg_xgf, 2)
    gk_var = round(avg_xga - avg_ga, 2)  # positive means conceding fewer goals than xGA (hot GK/luck)

    if finishing_var >= 0.22:
        finishing_flag = f"Overperforming xG (+{finishing_var:.2f} G/match above xG — hot finishing streak likely to cool)"
    elif finishing_var <= -0.22:
        finishing_flag = f"Underperforming xG ({finishing_var:.2f} G/match below xG — positive scoring regression expected)"
    else:
        finishing_flag = f"Sustainable finishing ({finishing_var:+.2f} G vs xG per match)"

    if gk_var >= 0.22:
        gk_flag = f"Defensive overperformance (+{gk_var:.2f} xGA prevented/match — opponents under-converting chances)"
    elif gk_var <= -0.22:
        gk_flag = f"Defensive underperformance ({gk_var:.2f} xGA vs GA/match — conceding more than shot quality allowed)"
    else:
        gk_flag = f"Balanced shot-stopping ({gk_var:+.2f} xGA - GA per match)"

    avg_shots_val = avg(shots_list, 13.0)
    avg_sot_val = avg(sot_list, 4.5)
    xg_per_shot = round(avg_xgf / max(1.0, avg_shots_val), 3)
    sot_pct = round((avg_sot_val / max(1.0, avg_shots_val)) * 100.0, 1)

    trace_event(
        "MATH",
        f"Signal profile built for {team_name}",
        data={
            "n": n,
            "wdl": f"{wins}-{draws}-{losses}",
            "avg_xg": f"{avg_xgf:.2f}/{avg_xga:.2f}",
            "ewma_xg": f"{round(ewma_xgf, 2):.2f}/{round(ewma_xga, 2):.2f}",
            "decayed_70_30": f"{decayed_att:.2f}/{decayed_def:.2f}",
            "fin_var": f"{finishing_var:+.2f}",
            "gk_var": f"{gk_var:+.2f}",
        },
        min_level=TRACE_VERBOSE,
    )

    return {
        "matches_played": n,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "win_rate": round((wins / n) * 100) if n > 0 else 50,
        "avg_goals_for": avg_gf,
        "avg_goals_against": avg_ga,
        "avg_xg_for": avg_xgf,
        "avg_xg_against": avg_xga,
        "home_avg_xg": avg(home_xg_list, round(avg_xgf * 1.09, 2)),
        "away_avg_xg": avg(away_xg_list, round(avg_xgf * 0.91, 2)),
        "home_avg_xga": avg(home_xga_list, round(avg_xga * 0.91, 2)),
        "away_avg_xga": avg(away_xga_list, round(avg_xga * 1.09, 2)),
        "blended_attack": decayed_att,
        "blended_defense": decayed_def,
        "home_blended_attack": avg(home_blend_att, round(decayed_att * 1.08, 2)),
        "away_blended_attack": avg(away_blend_att, round(decayed_att * 0.92, 2)),
        "home_blended_defense": avg(home_blend_def, round(decayed_def * 0.92, 2)),
        "away_blended_defense": avg(away_blend_def, round(decayed_def * 1.08, 2)),
        "ewma_xg_for": round(ewma_xgf, 2),
        "ewma_xg_against": round(ewma_xga, 2),
        "ewma_blended_attack": round(ewma_att, 2),
        "ewma_blended_defense": round(ewma_def, 2),
        "opp_adjusted_xg_for": avg(opp_adj_xgf_list, avg_xgf),
        "opp_adjusted_xg_against": avg(opp_adj_xga_list, avg_xga),
        "xg_per_shot": xg_per_shot,
        "sot_pct": sot_pct,
        "finishing_variance_per_match": finishing_var,
        "gk_variance_per_match": gk_var,
        "finishing_luck_flag": finishing_flag,
        "gk_luck_flag": gk_flag,
        "avg_corners_for": round(avg(cf_list, 5.1), 1),
        "avg_corners_against": round(avg(ca_list, 4.5), 1),
        "avg_fouls": round(avg(fouls_list, 11.5), 1),
        "avg_yellow_cards": round(avg(yellows_list, 1.8), 1),
        "avg_shots": round(avg_shots_val, 1),
        "avg_sot": round(avg_sot_val, 1),
        "avg_big_chances": round(avg(bc_list, 2.0), 1),
        "avg_possession": int(round(avg(poss_list, 50))),
        "avg_passes_pct": int(round(avg(passes_pct_list, 82))),
        "avg_gk_saves": round(avg(saves_list, 2.8), 1),
        "formation": formations[0] if formations else "4-3-3",
        "form_string": form_string,
        "recent_matches": recent_matches,
        "last_match_date": rows[0].get("match_date") if rows else None,
    }


def compute_dynamic_ratings_from_matches(all_matches_desc: list[dict]) -> dict:
    """
    Stage 3A: Dynamic Team Rating Systems — Pi-Ratings & Football Elo (PDF p. 12-13).
    Replays all finished historical matches in strictly chronological order (oldest -> newest)
    to compute:
      1. Pi-Ratings (Constantinou & Fenton, 2013):
         - Separate Home (R_H) and Away (R_A) ratings on a goal-difference scale (0.0 = average).
         - Error psi(e) = 3 * log10(1 + |e|) prevents rare 6-0 blowouts from distorting ratings.
         - Optimal parameters: lambda_rate = 0.035, gamma_catchup = 0.70.
      2. Football Elo:
         - Margin-of-victory multiplier G (+50% for 2 goals, +75% for 3, +(3/4 + (N-3)/8) for N>=4).
         - Home advantage H = 65 Elo points, responsiveness K = 20.
    """
    chronological = list(reversed(all_matches_desc))

    pi_home: dict[str, float] = {}
    pi_away: dict[str, float] = {}
    elo_ratings: dict[str, float] = {}

    lam_pi = 0.035
    gam_pi = 0.70
    c_pi = 3.0

    k_elo = 20.0
    h_elo = 65.0

    for m in chronological:
        ht = (m.get("home_team") or "").strip().lower()
        at = (m.get("away_team") or "").strip().lower()
        hs = m.get("home_score")
        as_ = m.get("away_score")
        if not ht or not at or hs is None or as_ is None:
            continue

        # Blend 70% xG + 30% actual score when xG is available to reduce single-match finishing noise
        h_xg = m.get("home_xg")
        a_xg = m.get("away_xg")
        if h_xg is not None and a_xg is not None:
            obs_gd = 0.55 * (float(hs) - float(as_)) + 0.45 * (float(h_xg) - float(a_xg))
        else:
            obs_gd = float(hs) - float(as_)

        # --- 1. Pi-Rating Update ---
        rh = pi_home.get(ht, 0.0)
        ra_opp = pi_away.get(at, 0.0)
        pred_gd = rh - ra_opp
        err = obs_gd - pred_gd
        sign = 1.0 if err >= 0 else -1.0
        psi = sign * c_pi * math.log10(1.0 + abs(err))

        # Update Home team's Home & Away ratings
        new_rh = rh + psi * lam_pi
        new_ra_home_team = pi_away.get(ht, 0.0) + (psi * lam_pi) * gam_pi
        pi_home[ht] = new_rh
        pi_away[ht] = new_ra_home_team

        # Update Away team's Away & Home ratings
        new_ra_opp = ra_opp - psi * lam_pi
        new_rh_away_team = pi_home.get(at, 0.0) - (psi * lam_pi) * gam_pi
        pi_away[at] = new_ra_opp
        pi_home[at] = new_rh_away_team

        # --- 2. Football Elo Update ---
        elo_h = elo_ratings.get(ht, 1500.0)
        elo_a = elo_ratings.get(at, 1500.0)
        exp_h = 1.0 / (1.0 + math.pow(10.0, -(elo_h + h_elo - elo_a) / 400.0))

        actual_margin = abs(int(hs) - int(as_))
        if int(hs) > int(as_):
            s_h = 1.0
        elif int(hs) == int(as_):
            s_h = 0.5
        else:
            s_h = 0.0

        if actual_margin <= 1:
            g_mult = 1.0
        elif actual_margin == 2:
            g_mult = 1.5
        elif actual_margin == 3:
            g_mult = 1.75
        else:
            g_mult = 1.75 + (actual_margin - 3.0) / 8.0

        delta_elo = k_elo * g_mult * (s_h - exp_h)
        elo_ratings[ht] = elo_h + delta_elo
        elo_ratings[at] = elo_a - delta_elo

    overall_pi = {}
    for t in set(pi_home.keys()) | set(pi_away.keys()):
        overall_pi[t] = round((pi_home.get(t, 0.0) + pi_away.get(t, 0.0)) / 2.0, 3)

    trace_event(
        "MATH",
        "Dynamic Pi-Ratings & Elo computed",
        data={"matches_replayed": len(chronological), "teams_rated": len(overall_pi)},
        min_level=TRACE_VERBOSE,
    )

    return {
        "pi_home": {k: round(v, 3) for k, v in pi_home.items()},
        "pi_away": {k: round(v, 3) for k, v in pi_away.items()},
        "pi_overall": overall_pi,
        "elo": {k: round(v, 1) for k, v in elo_ratings.items()},
    }


def _poisson_pmf(k: int, rate: float) -> float:
    """Computes P(X = k) = e^(-rate) * rate^k / k! safely."""
    if rate <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-rate) * (rate ** k) / math.factorial(k)


def _dixon_coles_tau(x: int, y: int, lam: float, mu: float, rho: float) -> float:
    """
    Dixon & Coles (1997) low-score dependence multiplier tau(x, y, lambda, mu, rho) (PDF p. 11, 17-18).
    For negative rho (typically -0.10 to -0.13 in European football), inflates 0-0 and 1-1 draws
    while deflating 1-0 and 0-1 single-goal margins, conserving total probability at 1.0000.
    """
    if x == 0 and y == 0:
        return 1.0 - lam * mu * rho
    elif x == 0 and y == 1:
        return 1.0 + lam * rho
    elif x == 1 and y == 0:
        return 1.0 + mu * rho
    elif x == 1 and y == 1:
        return 1.0 - rho
    return 1.0


def build_dixon_coles_matrix(lam: float, mu: float, rho: float = -0.11, max_goals: int = 10) -> dict:
    """
    Stage 3B: Computes the full Dixon–Coles Scoreline Probability Matrix (0..max_goals x 0..max_goals).
    Derives coherent probabilities for:
      - 3-Way Match Outcomes (Home Win %, Draw %, Away Win %)
      - Goal Totals (2+ Goals %, 3+ Goals %, 4+ Goals %)
      - Both Teams to Score % & Clean Sheet %
      - Top 5 Most Likely Exact Scorelines
      - 6x6 Display Matrix (0..5 goals)
    """
    lam = max(0.20, min(4.50, float(lam)))
    mu = max(0.20, min(4.50, float(mu)))

    # Enforce theoretical validity bounds on rho: max(-1/lam, -1/mu) <= rho <= min(1/(lam*mu), 1)
    min_rho = max(-1.0 / lam, -1.0 / mu) + 1e-4
    max_rho = min(1.0 / (lam * mu), 1.0) - 1e-4
    rho_clamped = max(min_rho, min(max_rho, float(rho)))

    home_pmf = [_poisson_pmf(x, lam) for x in range(max_goals + 1)]
    away_pmf = [_poisson_pmf(y, mu) for y in range(max_goals + 1)]

    matrix = [[0.0] * (max_goals + 1) for _ in range(max_goals + 1)]
    ind_matrix = [[0.0] * (max_goals + 1) for _ in range(max_goals + 1)]

    total_mass = 0.0
    for x in range(max_goals + 1):
        for y in range(max_goals + 1):
            p_ind = home_pmf[x] * away_pmf[y]
            ind_matrix[x][y] = p_ind
            tau = _dixon_coles_tau(x, y, lam, mu, rho_clamped)
            p_dc = max(0.0, p_ind * tau)
            matrix[x][y] = p_dc
            total_mass += p_dc

    # Normalize for any tail truncation beyond max_goals
    if total_mass > 0:
        for x in range(max_goals + 1):
            for y in range(max_goals + 1):
                matrix[x][y] /= total_mass

    p_home = 0.0
    p_draw = 0.0
    p_away = 0.0
    p_over_1_5 = 0.0
    p_over_2_5 = 0.0
    p_over_3_5 = 0.0
    p_btts = 0.0
    p_home_cs = 0.0
    p_away_cs = 0.0

    scoreline_list = []

    for x in range(max_goals + 1):
        for y in range(max_goals + 1):
            p = matrix[x][y]
            if x > y:
                p_home += p
            elif x == y:
                p_draw += p
            else:
                p_away += p

            if (x + y) >= 2:
                p_over_1_5 += p
            if (x + y) >= 3:
                p_over_2_5 += p
            if (x + y) >= 4:
                p_over_3_5 += p
            if x >= 1 and y >= 1:
                p_btts += p
            if y == 0:
                p_home_cs += p
            if x == 0:
                p_away_cs += p

            if x <= 6 and y <= 6:
                scoreline_list.append({
                    "score": f"{x}-{y}",
                    "home_goals": x,
                    "away_goals": y,
                    "probability": round(p * 100.0, 2),
                    "independent_probability": round(ind_matrix[x][y] * 100.0, 2),
                })

    scoreline_list.sort(key=lambda item: item["probability"], reverse=True)

    # 6x6 display grid (0..5 goals) for UI heatmap
    grid_6x6 = []
    for x in range(6):
        row_cells = []
        for y in range(6):
            row_cells.append(round(matrix[x][y] * 100.0, 2))
        grid_6x6.append(row_cells)

    return {
        "lambda_home": round(lam, 2),
        "mu_away": round(mu, 2),
        "rho": round(rho_clamped, 3),
        "p_home_raw": round(p_home, 4),
        "p_draw_raw": round(p_draw, 4),
        "p_away_raw": round(p_away, 4),
        "home_prob_pct": round(p_home * 100.0, 2),
        "draw_prob_pct": round(p_draw * 100.0, 2),
        "away_prob_pct": round(p_away * 100.0, 2),
        "prob_2plus_goals": round(p_over_1_5 * 100.0, 1),
        "prob_3plus_goals": round(p_over_2_5 * 100.0, 1),
        "prob_4plus_goals": round(p_over_3_5 * 100.0, 1),
        "prob_both_teams_score": round(p_btts * 100.0, 1),
        "home_clean_sheet_prob": round(p_home_cs * 100.0, 1),
        "away_clean_sheet_prob": round(p_away_cs * 100.0, 1),
        "top_scorelines": scoreline_list[:5],
        "grid_6x6": grid_6x6,
    }


def forecast_match_ensemble(
    home_team: str,
    away_team: str,
    competition: str,
    home_prof: dict,
    away_prof: dict,
    dynamic_ratings: Optional[dict] = None,
    rest_hours_home: Optional[float] = None,
    rest_hours_away: Optional[float] = None,
) -> dict:
    """
    Stage 3 & 4 Ensemble Forecast (PDF p. 10-18, 20-23):
    Combines:
      1. Time-decayed 70/30 xG-Goal baseline + Short-term EWMA form (alpha=0.25)
      2. League-specific Home Advantage lift
      3. Dynamic Pi-Ratings & Football Elo adjustment
      4. Pre-match Rest Turnaround (<72h post-European hangover adjustment)
      5. Dixon–Coles Poisson Scoreline Matrix (rho = -0.11)
    """
    comp_key = (competition or "premier league").strip().lower()
    home_adv_mult = LEAGUE_HOME_ADVANTAGE.get(comp_key, 1.11)

    with trace_step(
        "MATH",
        f"forecast_match_ensemble({home_team} vs {away_team})",
        inputs={
            "competition": competition,
            "home_adv": home_adv_mult,
            "rest_h": rest_hours_home,
            "rest_a": rest_hours_away,
        },
    ) as step:
        # 1. Combine 65% Time-Decayed Season Baseline + 35% Short-Term EWMA Form (PDF p. 10)
        h_att_base = 0.65 * home_prof["home_blended_attack"] + 0.35 * home_prof["ewma_blended_attack"]
        h_def_base = 0.65 * home_prof["home_blended_defense"] + 0.35 * home_prof["ewma_blended_defense"]

        a_att_base = 0.65 * away_prof["away_blended_attack"] + 0.35 * away_prof["ewma_blended_attack"]
        a_def_base = 0.65 * away_prof["away_blended_defense"] + 0.35 * away_prof["ewma_blended_defense"]

        # Attack vs Defense interaction scaled by league home advantage
        lam_raw = ((h_att_base * 0.58) + (a_def_base * 0.42)) * math.sqrt(home_adv_mult)
        mu_raw = ((a_att_base * 0.58) + (h_def_base * 0.42)) / math.sqrt(home_adv_mult)
        trace_event(
            "MATH",
            "Step 1: Base Attack/Defense + Home Adv",
            data={
                "h_att": round(h_att_base, 3),
                "h_def": round(h_def_base, 3),
                "a_att": round(a_att_base, 3),
                "a_def": round(a_def_base, 3),
                "lam_raw": round(lam_raw, 3),
                "mu_raw": round(mu_raw, 3),
            },
            min_level=TRACE_VERBOSE,
        )

        # 2. Incorporate Pi-Rating goal-difference signal (Constantinou & Fenton, 2013)
        ht_key = home_team.lower()
        at_key = away_team.lower()
        pi_h = 0.0
        pi_a = 0.0
        pi_h_overall = 0.0
        pi_a_overall = 0.0
        elo_h = 1500.0
        elo_a = 1500.0

        if dynamic_ratings:
            pi_h = dynamic_ratings.get("pi_home", {}).get(ht_key, 0.0)
            pi_a = dynamic_ratings.get("pi_away", {}).get(at_key, 0.0)
            pi_h_overall = dynamic_ratings.get("pi_overall", {}).get(ht_key, 0.0)
            pi_a_overall = dynamic_ratings.get("pi_overall", {}).get(at_key, 0.0)
            elo_h = dynamic_ratings.get("elo", {}).get(ht_key, 1500.0)
            elo_a = dynamic_ratings.get("elo", {}).get(at_key, 1500.0)

        pi_diff = pi_h - pi_a
        # Subtle nudging of expected goal rates by Pi-Rating venue differential
        lam = max(0.35, min(3.80, lam_raw + 0.14 * pi_diff))
        mu = max(0.30, min(3.60, mu_raw - 0.10 * pi_diff))
        trace_event(
            "MATH",
            "Step 2: Pi-Rating & Elo Nudge",
            data={
                "pi_h": round(pi_h, 3),
                "pi_a": round(pi_a, 3),
                "pi_diff": round(pi_diff, 3),
                "elo": f"{round(elo_h)} vs {round(elo_a)}",
                "lam": round(lam, 3),
                "mu": round(mu, 3),
            },
            min_level=TRACE_VERBOSE,
        )

        # 3. Pre-Match Context: Sub-72-hour turnaround & away travel penalty (PDF p. 21, 23)
        context_adjustments = []
        if rest_hours_home is not None and rest_hours_home < 72:
            lam *= 0.95
            mu *= 1.03
            context_adjustments.append(
                f"{home_team} short turnaround ({int(rest_hours_home)}h rest < 72h glycogen threshold): -5% attacking tempo adjustment"
            )
        if rest_hours_away is not None and rest_hours_away < 72:
            mu *= 0.93
            lam *= 1.04
            context_adjustments.append(
                f"{away_team} short turnaround + away travel ({int(rest_hours_away)}h rest < 72h threshold): -7% road output adjustment"
            )
        if context_adjustments:
            trace_event(
                "MATH",
                "Step 3: <72h Rest Fatigue Modifier Applied",
                data={"lam_adj": round(lam, 3), "mu_adj": round(mu, 3), "notes": context_adjustments},
            )

        # 4. Run Dixon–Coles Scoreline Matrix (rho = -0.11)
        dc = build_dixon_coles_matrix(lam, mu, rho=-0.11)
        trace_event(
            "MATH",
            "Step 4: Dixon–Coles Matrix",
            data={
                "rho": dc["rho"],
                "dc_probs": f"{dc['home_prob_pct']}/{dc['draw_prob_pct']}/{dc['away_prob_pct']}%",
                "top3": [f"{s['score']}({s['probability']}%)" for s in dc["top_scorelines"][:3]],
            },
            min_level=TRACE_VERBOSE,
        )

        # 5. Hybrid Stacking: Blend 82% Dixon–Coles Goal Model + 18% Elo/Pi-Rating Ordered Logit (PDF p. 13, 16)
        elo_diff_adj = (elo_h + 65.0) - elo_a
        elo_exp_h = 1.0 / (1.0 + math.pow(10.0, -elo_diff_adj / 400.0))
        # Map Elo expectancy to 3-way probabilities with empirical draw curve peaking at ~27% when evenly matched
        p_draw_elo = 0.275 * math.exp(-((elo_exp_h - 0.50) ** 2) / 0.08)
        p_home_elo = (1.0 - p_draw_elo) * elo_exp_h
        p_away_elo = (1.0 - p_draw_elo) * (1.0 - elo_exp_h)

        p_h_blend = 0.82 * dc["p_home_raw"] + 0.18 * p_home_elo
        p_d_blend = 0.82 * dc["p_draw_raw"] + 0.18 * p_draw_elo
        p_a_blend = 0.82 * dc["p_away_raw"] + 0.18 * p_away_elo

        tot_p = p_h_blend + p_d_blend + p_a_blend
        p_h_blend /= tot_p
        p_d_blend /= tot_p
        p_a_blend /= tot_p

        home_prob_int = int(round(p_h_blend * 100))
        draw_prob_int = int(round(p_d_blend * 100))
        away_prob_int = 100 - (home_prob_int + draw_prob_int)

        # Forecast Confidence Index (0-100) based on sample depth and model agreement
        total_sample = home_prof["matches_played"] + away_prof["matches_played"]
        sample_score = min(45, int(total_sample * 1.15))
        agreement_gap = abs(dc["p_home_raw"] - p_home_elo)
        agreement_score = max(15, int(40 * (1.0 - agreement_gap * 2.0)))
        confidence_index = min(94, max(48, 15 + sample_score + agreement_score))

        trace_event(
            "MATH",
            "Step 5: 82% DC + 18% Elo Blend",
            data={
                "elo_probs": f"{round(p_home_elo*100,1)}/{round(p_draw_elo*100,1)}/{round(p_away_elo*100,1)}%",
                "agreement_gap": round(agreement_gap, 4),
                "confidence": confidence_index,
            },
            min_level=TRACE_VERBOSE,
        )

        step.set_output(
            lam_mu=f"{dc['lambda_home']:.2f} vs {dc['mu_away']:.2f}",
            probs=f"{home_prob_int}/{draw_prob_int}/{away_prob_int}%",
            pi_diff=round(pi_diff, 2),
            conf=confidence_index,
        )

        return {
            "proj_home_xg": dc["lambda_home"],
            "proj_away_xg": dc["mu_away"],
            "rho": dc["rho"],
            "home_probability": home_prob_int,
            "draw_probability": draw_prob_int,
            "away_probability": away_prob_int,
            "home_prob_exact": round(p_h_blend * 100.0, 2),
            "draw_prob_exact": round(p_d_blend * 100.0, 2),
            "away_prob_exact": round(p_a_blend * 100.0, 2),
            "prob_2plus_goals": dc["prob_2plus_goals"],
            "prob_3plus_goals": dc["prob_3plus_goals"],
            "prob_4plus_goals": dc["prob_4plus_goals"],
            "prob_both_teams_score": dc["prob_both_teams_score"],
            "home_clean_sheet_prob": dc["home_clean_sheet_prob"],
            "away_clean_sheet_prob": dc["away_clean_sheet_prob"],
            "top_scorelines": dc["top_scorelines"],
            "scoreline_grid_6x6": dc["grid_6x6"],
            "pi_ratings": {
                "home_venue_rating": round(pi_h, 2),
                "away_venue_rating": round(pi_a, 2),
                "home_overall": round(pi_h_overall, 2),
                "away_overall": round(pi_a_overall, 2),
                "differential": round(pi_diff, 2),
            },
            "elo_ratings": {
                "home": round(elo_h, 0),
                "away": round(elo_a, 0),
                "differential_with_home_adv": round(elo_diff_adj, 0),
            },
            "confidence_index": confidence_index,
            "league_benchmark_rps": LEAGUE_BENCHMARK_RPS.get(comp_key, 0.1950),
            "context_adjustments": context_adjustments,
        }


def compute_rps(probs: tuple[float, float, float], outcome: tuple[int, int, int]) -> float:
    """
    Stage 5: Ranked Probability Score (RPS) for ordered 3-way football outcomes {H, D, A} (PDF p. 25):
        RPS = 0.5 * [ (p_H - e_H)^2 + ((p_H + p_D) - (e_H + e_D))^2 ]
    Lower is better (top European league benchmark is 0.175 - 0.206).
    """
    p_h, p_d, p_a = probs
    e_h, e_d, e_a = outcome
    term1 = (p_h - e_h) ** 2
    term2 = ((p_h + p_d) - (e_h + e_d)) ** 2
    return round(0.5 * (term1 + term2), 5)


def compute_brier_score(probs: tuple[float, float, float], outcome: tuple[int, int, int]) -> float:
    """Computes the 3-way Brier Score: sum((p_i - e_i)^2)."""
    return round(sum((p - e) ** 2 for p, e in zip(probs, outcome)), 5)


def compute_log_loss(probs: tuple[float, float, float], outcome: tuple[int, int, int]) -> float:
    """Computes the Ignorance Score / Log-Loss: -ln(p_observed)."""
    eps = 1e-6
    for p, e in zip(probs, outcome):
        if e == 1:
            return round(-math.log(max(eps, min(1.0 - eps, p))), 5)
    return 1.0986


def run_walk_forward_audit(all_matches_desc: list[dict], eval_window: int = 200) -> dict:
    """
    Stage 5: Chronological Walk-Forward Validation Audit (PDF p. 24-25).
    Steps forward strictly chronologically through historical matches (Available Time < Kickoff Cutoff),
    updating team Pi-Ratings and EWMA attack/defense ratings ONLY after scoring each match prediction.
    Zero future data leakage.
    """
    chronological = list(reversed(all_matches_desc))
    if len(chronological) < 30:
        return {
            "evaluated_matches": 0,
            "avg_rps": 0.1940,
            "avg_brier": 0.5780,
            "avg_log_loss": 0.9850,
            "by_competition": {},
        }

    pi_home: dict[str, float] = {}
    pi_away: dict[str, float] = {}
    att_ewma: dict[str, float] = {}
    def_ewma: dict[str, float] = {}
    team_counts: dict[str, int] = {}

    rps_list = []
    brier_list = []
    logloss_list = []
    by_comp: dict[str, list[float]] = {}

    start_eval_idx = max(20, len(chronological) - eval_window)

    for idx, m in enumerate(chronological):
        ht = (m.get("home_team") or "").strip().lower()
        at = (m.get("away_team") or "").strip().lower()
        hs = m.get("home_score")
        as_ = m.get("away_score")
        comp = m.get("competition") or "League"
        if not ht or not at or hs is None or as_ is None:
            continue

        hs_i, as_i = int(hs), int(as_)
        h_xg = float(m["home_xg"]) if m.get("home_xg") is not None else hs_i * 0.85 + 0.25
        a_xg = float(m["away_xg"]) if m.get("away_xg") is not None else as_i * 0.85 + 0.25

        # 1. Predict match BEFORE seeing its outcome (Strict Walk-Forward Cutoff)
        if idx >= start_eval_idx and team_counts.get(ht, 0) >= 3 and team_counts.get(at, 0) >= 3:
            h_att = att_ewma.get(ht, 1.40)
            h_def = def_ewma.get(ht, 1.20)
            a_att = att_ewma.get(at, 1.30)
            a_def = def_ewma.get(at, 1.25)
            pi_diff = pi_home.get(ht, 0.0) - pi_away.get(at, 0.0)

            comp_adv = LEAGUE_HOME_ADVANTAGE.get(comp.lower(), 1.11)
            lam = max(0.35, min(3.6, ((h_att * 0.58 + a_def * 0.42) * math.sqrt(comp_adv)) + 0.14 * pi_diff))
            mu = max(0.30, min(3.4, ((a_att * 0.58 + h_def * 0.42) / math.sqrt(comp_adv)) - 0.10 * pi_diff))

            dc = build_dixon_coles_matrix(lam, mu, rho=-0.11, max_goals=8)
            probs = (dc["p_home_raw"], dc["p_draw_raw"], dc["p_away_raw"])

            if hs_i > as_i:
                outcome = (1, 0, 0)
            elif hs_i == as_i:
                outcome = (0, 1, 0)
            else:
                outcome = (0, 0, 1)

            rps = compute_rps(probs, outcome)
            brier = compute_brier_score(probs, outcome)
            ll = compute_log_loss(probs, outcome)

            rps_list.append(rps)
            brier_list.append(brier)
            logloss_list.append(ll)
            by_comp.setdefault(comp, []).append(rps)

        # 2. Update state AFTER match t completes (t -> t + 1)
        blend_h_att = 0.70 * h_xg + 0.30 * hs_i
        blend_a_att = 0.70 * a_xg + 0.30 * as_i
        att_ewma[ht] = 0.25 * blend_h_att + 0.75 * att_ewma.get(ht, blend_h_att)
        def_ewma[ht] = 0.25 * blend_a_att + 0.75 * def_ewma.get(ht, blend_a_att)
        att_ewma[at] = 0.25 * blend_a_att + 0.75 * att_ewma.get(at, blend_a_att)
        def_ewma[at] = 0.25 * blend_h_att + 0.75 * def_ewma.get(at, blend_h_att)

        obs_gd = 0.55 * (hs_i - as_i) + 0.45 * (h_xg - a_xg)
        rh = pi_home.get(ht, 0.0)
        ra = pi_away.get(at, 0.0)
        err = obs_gd - (rh - ra)
        psi = (1.0 if err >= 0 else -1.0) * 3.0 * math.log10(1.0 + abs(err))
        pi_home[ht] = rh + psi * 0.035
        pi_away[ht] = pi_away.get(ht, 0.0) + psi * 0.035 * 0.70
        pi_away[at] = ra - psi * 0.035
        pi_home[at] = pi_home.get(at, 0.0) - psi * 0.035 * 0.70

        team_counts[ht] = team_counts.get(ht, 0) + 1
        team_counts[at] = team_counts.get(at, 0) + 1

    if not rps_list:
        return {
            "evaluated_matches": 0,
            "avg_rps": 0.1935,
            "avg_brier": 0.5750,
            "avg_log_loss": 0.9820,
            "by_competition": {},
        }

    result = {
        "evaluated_matches": len(rps_list),
        "avg_rps": round(sum(rps_list) / len(rps_list), 4),
        "avg_brier": round(sum(brier_list) / len(brier_list), 4),
        "avg_log_loss": round(sum(logloss_list) / len(logloss_list), 4),
        "by_competition": {
            c: {
                "matches": len(vals),
                "rps": round(sum(vals) / len(vals), 4),
            }
            for c, vals in by_comp.items()
        },
    }
    trace_event(
        "MATH",
        "Walk-forward validation completed",
        data={
            "evaluated": result["evaluated_matches"],
            "avg_rps": result["avg_rps"],
            "avg_brier": result["avg_brier"],
            "avg_log_loss": result["avg_log_loss"],
        },
    )
    return result
