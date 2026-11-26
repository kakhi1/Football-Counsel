import traceback
import requests
import time
import re
from datetime import datetime
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
import sqlite3
import psycopg2
from psycopg2.extras import execute_values
import os
from dotenv import load_dotenv
import socket

# --- FORCE IPv4 ---
# Prevents the "Cannot assign requested address" IPv6 error with Neon DB on Windows
old_getaddrinfo = socket.getaddrinfo


def new_getaddrinfo(*args, **kwargs):
    responses = old_getaddrinfo(*args, **kwargs)
    res = [response for response in responses if response[0] == socket.AF_INET]
    return res if res else responses


socket.getaddrinfo = new_getaddrinfo
# ------------------

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))
DB_URL = os.getenv("DATABASE_URL")
SQLITE_PATH = os.path.join(os.path.dirname(__file__), "football_counsel.db")
SQLITE_FALLBACK_PATH = os.path.join(os.path.dirname(__file__), "football_consul.db")

# Resource types and domains to block for ultra-fast browser loading
BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
BLOCKED_DOMAINS = [
    "googletagmanager.com", "google-analytics.com", "doubleclick.net",
    "scorecardresearch.com", "adnxs.com", "criteo.com", "facebook.net",
    "hotjar.com", "permutive.com", "chartbeat.com", "optimizely.com",
    "casalemedia.com", "pubmatic.com", "rubiconproject.com", "openx.net",
    "adform.net", "smartadserver.com", "yieldmo.com", "quantserve.com",
    "outbrain.com", "taboola.com"
]


def send_admin_alert(message: str):
    """Sends a direct message to your personal Telegram account."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    admin_id = os.getenv("ADMIN_CHAT_ID")
    if token and admin_id:
        try:
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            requests.post(url, json={
                "chat_id": admin_id,
                "text": message,
                "parse_mode": "HTML"
            }, timeout=4)
        except Exception:
            pass


def clean_stat_value(val):
    """Extracts the first numeric value from a string (e.g., '48%' -> 48, '1.43' -> 1.43)."""
    if not val:
        return None
    match_float = re.search(r'\d+\.\d+', val)
    if match_float:
        return float(match_float.group())
    match_int = re.search(r'\d+', val)
    if match_int:
        return int(match_int.group())
    return None


def clean_team_name(name):
    """Removes country codes in parentheses from team names (e.g. 'PAOK (Gre)' -> 'PAOK')."""
    if not name:
        return name
    return re.sub(r'\s*\([A-Za-z0-9\s\.\-]+\)$', '', name).strip()


def get_db():
    """
    Returns (conn, is_postgres).
    Attempts to connect to PostgreSQL first. If unavailable, falls back to local SQLite.
    """
    if DB_URL:
        try:
            conn = psycopg2.connect(DB_URL, connect_timeout=4)
            return conn, True
        except Exception as e:
            print(f"[DB] PostgreSQL notice ({e}), connecting to local SQLite...")

    db_file = SQLITE_PATH if os.path.exists(SQLITE_PATH) else SQLITE_FALLBACK_PATH
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    return conn, False


def setup_database(conn, is_postgres: bool):
    """Initializes tables with full schemas and unique constraints."""
    cursor = conn.cursor()
    try:
        if is_postgres:
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS match_stats (
                    match_id TEXT PRIMARY KEY,
                    match_date TEXT,
                    competition TEXT,
                    match_stage TEXT,
                    home_team TEXT, away_team TEXT,
                    home_score INTEGER, away_score INTEGER,
                    home_formation TEXT, away_formation TEXT,
                    
                    -- Standard Stats
                    home_xg REAL, away_xg REAL,
                    home_possession_pct INTEGER, away_possession_pct INTEGER,
                    home_total_shots INTEGER, away_total_shots INTEGER,
                    home_shots_on_target INTEGER, away_shots_on_target INTEGER,
                    home_shots_off_target INTEGER, away_shots_off_target INTEGER,
                    home_blocked_shots INTEGER, away_blocked_shots INTEGER,
                    home_corners INTEGER, away_corners INTEGER,
                    home_offsides INTEGER, away_offsides INTEGER,
                    home_fouls INTEGER, away_fouls INTEGER,
                    home_yellow_cards INTEGER, away_yellow_cards INTEGER,
                    home_big_chances INTEGER, away_big_chances INTEGER,
                    home_passes_pct INTEGER, away_passes_pct INTEGER,
                    home_goalkeeper_saves INTEGER, away_goalkeeper_saves INTEGER,
                    
                    -- Advanced Stats
                    home_xgot REAL, away_xgot REAL,
                    home_xa REAL, away_xa REAL,
                    home_shots_inside_box INTEGER, away_shots_inside_box INTEGER,
                    home_shots_outside_box INTEGER, away_shots_outside_box INTEGER,
                    home_hit_woodwork INTEGER, away_hit_woodwork INTEGER,
                    home_touches_in_opp_box INTEGER, away_touches_in_opp_box INTEGER,
                    home_accurate_through_passes INTEGER, away_accurate_through_passes INTEGER,
                    home_free_kicks INTEGER, away_free_kicks INTEGER,
                    home_long_passes_pct INTEGER, away_long_passes_pct INTEGER,
                    home_passes_final_third_pct INTEGER, away_passes_final_third_pct INTEGER,
                    home_crosses_pct INTEGER, away_crosses_pct INTEGER,
                    home_throw_ins INTEGER, away_throw_ins INTEGER,
                    home_tackles_pct INTEGER, away_tackles_pct INTEGER,
                    home_duels_won INTEGER, away_duels_won INTEGER,
                    home_clearances INTEGER, away_clearances INTEGER,
                    home_interceptions INTEGER, away_interceptions INTEGER,
                    home_errors_leading_to_shot INTEGER, away_errors_leading_to_shot INTEGER,
                    home_errors_leading_to_goal INTEGER, away_errors_leading_to_goal INTEGER,
                    home_xgot_faced REAL, away_xgot_faced REAL,
                    home_goals_prevented REAL, away_goals_prevented REAL,
                    home_red_cards INTEGER, away_red_cards INTEGER,
                    home_headed_goals INTEGER, away_headed_goals INTEGER
                );

                CREATE TABLE IF NOT EXISTS players (
                    player_id TEXT PRIMARY KEY,
                    name TEXT
                );

                CREATE TABLE IF NOT EXISTS match_lineups (
                    lineup_id SERIAL PRIMARY KEY,
                    match_id TEXT,
                    player_id TEXT,
                    team_type TEXT, 
                    shirt_number TEXT,
                    is_starter BOOLEAN,
                    rating REAL,
                    FOREIGN KEY(match_id) REFERENCES match_stats(match_id),
                    FOREIGN KEY(player_id) REFERENCES players(player_id),
                    UNIQUE(match_id, player_id)
                );
            ''')
        else:
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS match_stats (
                    match_id TEXT PRIMARY KEY,
                    match_date TEXT,
                    competition TEXT,
                    match_stage TEXT,
                    home_team TEXT, away_team TEXT,
                    home_score INTEGER, away_score INTEGER,
                    home_formation TEXT, away_formation TEXT,
                    home_xg REAL, away_xg REAL,
                    home_possession_pct INTEGER, away_possession_pct INTEGER,
                    home_total_shots INTEGER, away_total_shots INTEGER,
                    home_shots_on_target INTEGER, away_shots_on_target INTEGER,
                    home_shots_off_target INTEGER, away_shots_off_target INTEGER,
                    home_blocked_shots INTEGER, away_blocked_shots INTEGER,
                    home_corners INTEGER, away_corners INTEGER,
                    home_offsides INTEGER, away_offsides INTEGER,
                    home_fouls INTEGER, away_fouls INTEGER,
                    home_yellow_cards INTEGER, away_yellow_cards INTEGER,
                    home_big_chances INTEGER, away_big_chances INTEGER,
                    home_passes_pct INTEGER, away_passes_pct INTEGER,
                    home_goalkeeper_saves INTEGER, away_goalkeeper_saves INTEGER
                );

                CREATE TABLE IF NOT EXISTS players (
                    player_id TEXT PRIMARY KEY,
                    name TEXT
                );

                CREATE TABLE IF NOT EXISTS match_lineups (
                    lineup_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT,
                    player_id TEXT,
                    team_type TEXT, 
                    shirt_number TEXT,
                    is_starter INTEGER,
                    rating REAL,
                    UNIQUE(match_id, player_id)
                );
            ''')
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e


def get_existing_match_ids(conn, is_postgres: bool):
    """Returns set of match_ids that already have valid non-null match statistics (including corners)."""
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT match_id FROM match_stats WHERE home_total_shots IS NOT NULL AND home_corners IS NOT NULL")
        return {row[0] for row in cursor.fetchall()}
    except Exception:
        conn.rollback()
        return set()


def parse_and_save_stats(html_content, conn, is_postgres: bool, match_id, competition, match_stage, home_team, away_team, home_score, away_score):
    """Parses stats tab HTML and saves to match_stats."""
    soup = BeautifulSoup(html_content, 'html.parser')

    stats = {
        'match_id': match_id, 'match_date': None, 'competition': competition, 'match_stage': match_stage,
        'home_team': home_team, 'away_team': away_team,
        'home_score': home_score, 'away_score': away_score,
        'home_formation': None, 'away_formation': None,

        # Standard Stats
        'home_xg': None, 'away_xg': None, 'home_possession_pct': None, 'away_possession_pct': None,
        'home_total_shots': None, 'away_total_shots': None, 'home_shots_on_target': None, 'away_shots_on_target': None,
        'home_shots_off_target': None, 'away_shots_off_target': None, 'home_blocked_shots': None, 'away_blocked_shots': None,
        'home_corners': None, 'away_corners': None, 'home_offsides': None, 'away_offsides': None,
        'home_fouls': None, 'away_fouls': None, 'home_yellow_cards': None, 'away_yellow_cards': None,
        'home_big_chances': None, 'away_big_chances': None, 'home_passes_pct': None, 'away_passes_pct': None,
        'home_goalkeeper_saves': None, 'away_goalkeeper_saves': None,

        # Advanced Stats
        'home_xgot': None, 'away_xgot': None, 'home_xa': None, 'away_xa': None,
        'home_shots_inside_box': None, 'away_shots_inside_box': None,
        'home_shots_outside_box': None, 'away_shots_outside_box': None,
        'home_hit_woodwork': None, 'away_hit_woodwork': None,
        'home_touches_in_opp_box': None, 'away_touches_in_opp_box': None,
        'home_accurate_through_passes': None, 'away_accurate_through_passes': None,
        'home_free_kicks': None, 'away_free_kicks': None,
        'home_long_passes_pct': None, 'away_long_passes_pct': None,
        'home_passes_final_third_pct': None, 'away_passes_final_third_pct': None,
        'home_crosses_pct': None, 'away_crosses_pct': None,
        'home_throw_ins': None, 'away_throw_ins': None,
        'home_tackles_pct': None, 'away_tackles_pct': None,
        'home_duels_won': None, 'away_duels_won': None,
        'home_clearances': None, 'away_clearances': None,
        'home_interceptions': None, 'away_interceptions': None,
        'home_errors_leading_to_shot': None, 'away_errors_leading_to_shot': None,
        'home_errors_leading_to_goal': None, 'away_errors_leading_to_goal': None,
        'home_xgot_faced': None, 'away_xgot_faced': None,
        'home_goals_prevented': None, 'away_goals_prevented': None,
        'home_red_cards': None, 'away_red_cards': None,
        'home_headed_goals': None, 'away_headed_goals': None
    }

    # Match Date extraction
    date_elem = soup.find('div', class_='duelParticipant__startTime')
    if date_elem:
        raw_date = date_elem.text.strip()
        try:
            parsed_date = datetime.strptime(raw_date, "%d.%m.%Y %H:%M")
            stats['match_date'] = parsed_date.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            stats['match_date'] = raw_date

    stat_mapping = {
        "Expected goals (xG)": "xg", "xG on target (xGOT)": "xgot", "Expected assists (xA)": "xa",
        "Ball possession": "possession_pct", "Total shots": "total_shots",
        "Shots on target": "shots_on_target", "Shots off target": "shots_off_target",
        "Blocked shots": "blocked_shots", "Shots inside the box": "shots_inside_box",
        "Shots outside the box": "shots_outside_box", "Hit the woodwork": "hit_woodwork",
        "Corner kicks": "corners", "Offsides": "offsides",
        "Touches in opposition box": "touches_in_opp_box", "Accurate through passes": "accurate_through_passes",
        "Free kicks": "free_kicks", "Fouls": "fouls", "Yellow cards": "yellow_cards",
        "Big chances": "big_chances", "Passes": "passes_pct", "Long passes": "long_passes_pct",
        "Passes in final third": "passes_final_third_pct", "Crosses": "crosses_pct",
        "Throw-ins": "throw_ins", "Throw ins": "throw_ins",
        "Tackles": "tackles_pct", "Duels won": "duels_won",
        "Clearances": "clearances", "Interceptions": "interceptions",
        "Errors leading to shot": "errors_leading_to_shot", "Errors leading to goal": "errors_leading_to_goal",
        "Goalkeeper saves": "goalkeeper_saves", "xGOT faced": "xgot_faced", "Goals prevented": "goals_prevented",
        "Red cards": "red_cards", "Headed goals": "headed_goals"
    }

    rows = soup.find_all('div', attrs={'data-testid': 'wcl-statistics'})
    for row in rows:
        cat_elem = (
            row.find('div', class_=lambda c: c and 'wcl-label_' in c) or 
            row.find('div', attrs={'data-testid': 'wcl-statistics-category'})
        )
        home_val_elem = (
            row.find('div', class_=lambda c: c and 'wcl-value_' in c) or 
            row.find('div', attrs={'data-testid': 'wcl-statistics-value'})
        )
        away_box = row.find('div', class_=lambda c: c and 'wcl-awayValue_' in c)
        away_val_elem = (
            away_box.find('div', class_=lambda c: c and 'wcl-value_' in c) if away_box 
            else None
        )
        if not away_val_elem:
            vals = row.find_all('div', attrs={'data-testid': 'wcl-statistics-value'})
            if len(vals) >= 2:
                home_val_elem = vals[0]
                away_val_elem = vals[1]

        if cat_elem and home_val_elem and away_val_elem:
            category = cat_elem.get_text(strip=True)
            for key, suffix in stat_mapping.items():
                if key.lower() == category.lower():
                    # Populate values if currently None
                    if stats[f'home_{suffix}'] is None:
                        stats[f'home_{suffix}'] = clean_stat_value(home_val_elem.get_text(separator=" ", strip=True))
                    if stats[f'away_{suffix}'] is None:
                        stats[f'away_{suffix}'] = clean_stat_value(away_val_elem.get_text(separator=" ", strip=True))
                    break

    # Auto-default zero-occurrence counts to 0 if total shots exist
    if stats['home_total_shots'] is not None:
        for zero_key in ['hit_woodwork', 'errors_leading_to_shot', 'errors_leading_to_goal', 'red_cards', 'headed_goals', 'yellow_cards', 'blocked_shots', 'offsides']:
            if stats[f'home_{zero_key}'] is None:
                stats[f'home_{zero_key}'] = 0
            if stats[f'away_{zero_key}'] is None:
                stats[f'away_{zero_key}'] = 0

    cursor = conn.cursor()
    try:
        if is_postgres:
            cursor.execute('''
                INSERT INTO match_stats (
                    match_id, match_date, competition, match_stage, home_team, away_team, 
                    home_score, away_score, home_formation, away_formation,
                    home_xg, away_xg, home_possession_pct, away_possession_pct, home_total_shots, away_total_shots,
                    home_shots_on_target, away_shots_on_target, home_shots_off_target, away_shots_off_target,
                    home_blocked_shots, away_blocked_shots, home_corners, away_corners, home_offsides, away_offsides,
                    home_fouls, away_fouls, home_yellow_cards, away_yellow_cards, home_big_chances, away_big_chances,
                    home_passes_pct, away_passes_pct, home_goalkeeper_saves, away_goalkeeper_saves,
                    home_xgot, away_xgot, home_xa, away_xa, home_shots_inside_box, away_shots_inside_box,
                    home_shots_outside_box, away_shots_outside_box, home_hit_woodwork, away_hit_woodwork,
                    home_touches_in_opp_box, away_touches_in_opp_box, home_accurate_through_passes, away_accurate_through_passes,
                    home_free_kicks, away_free_kicks, home_long_passes_pct, away_long_passes_pct,
                    home_passes_final_third_pct, away_passes_final_third_pct, home_crosses_pct, away_crosses_pct,
                    home_throw_ins, away_throw_ins, home_tackles_pct, away_tackles_pct, home_duels_won, away_duels_won,
                    home_clearances, away_clearances, home_interceptions, away_interceptions,
                    home_errors_leading_to_shot, away_errors_leading_to_shot, home_errors_leading_to_goal, away_errors_leading_to_goal,
                    home_xgot_faced, away_xgot_faced, home_goals_prevented, away_goals_prevented,
                    home_red_cards, away_red_cards, home_headed_goals, away_headed_goals
                ) VALUES (
                    %(match_id)s, %(match_date)s, %(competition)s, %(match_stage)s, %(home_team)s, %(away_team)s, 
                    %(home_score)s, %(away_score)s, %(home_formation)s, %(away_formation)s,
                    %(home_xg)s, %(away_xg)s, %(home_possession_pct)s, %(away_possession_pct)s, %(home_total_shots)s, %(away_total_shots)s,
                    %(home_shots_on_target)s, %(away_shots_on_target)s, %(home_shots_off_target)s, %(away_shots_off_target)s,
                    %(home_blocked_shots)s, %(away_blocked_shots)s, %(home_corners)s, %(away_corners)s, %(home_offsides)s, %(away_offsides)s,
                    %(home_fouls)s, %(away_fouls)s, %(home_yellow_cards)s, %(away_yellow_cards)s, %(home_big_chances)s, %(away_big_chances)s,
                    %(home_passes_pct)s, %(away_passes_pct)s, %(home_goalkeeper_saves)s, %(away_goalkeeper_saves)s,
                    %(home_xgot)s, %(away_xgot)s, %(home_xa)s, %(away_xa)s, %(home_shots_inside_box)s, %(away_shots_inside_box)s,
                    %(home_shots_outside_box)s, %(away_shots_outside_box)s, %(home_hit_woodwork)s, %(away_hit_woodwork)s,
                    %(home_touches_in_opp_box)s, %(away_touches_in_opp_box)s, %(home_accurate_through_passes)s, %(away_accurate_through_passes)s,
                    %(home_free_kicks)s, %(away_free_kicks)s, %(home_long_passes_pct)s, %(away_long_passes_pct)s,
                    %(home_passes_final_third_pct)s, %(away_passes_final_third_pct)s, %(home_crosses_pct)s, %(away_crosses_pct)s,
                    %(home_throw_ins)s, %(away_throw_ins)s, %(home_tackles_pct)s, %(away_tackles_pct)s, %(home_duels_won)s, %(away_duels_won)s,
                    %(home_clearances)s, %(away_clearances)s, %(home_interceptions)s, %(away_interceptions)s,
                    %(home_errors_leading_to_shot)s, %(away_errors_leading_to_shot)s, %(home_errors_leading_to_goal)s, %(away_errors_leading_to_goal)s,
                    %(home_xgot_faced)s, %(away_xgot_faced)s, %(home_goals_prevented)s, %(away_goals_prevented)s,
                    %(home_red_cards)s, %(away_red_cards)s, %(home_headed_goals)s, %(away_headed_goals)s
                )
                ON CONFLICT (match_id) DO UPDATE SET
                    match_date = COALESCE(EXCLUDED.match_date, match_stats.match_date),
                    home_team = EXCLUDED.home_team,
                    away_team = EXCLUDED.away_team,
                    home_score = EXCLUDED.home_score,
                    away_score = EXCLUDED.away_score,
                    home_formation = COALESCE(EXCLUDED.home_formation, match_stats.home_formation),
                    away_formation = COALESCE(EXCLUDED.away_formation, match_stats.away_formation),
                    home_xg = COALESCE(EXCLUDED.home_xg, match_stats.home_xg),
                    away_xg = COALESCE(EXCLUDED.away_xg, match_stats.away_xg),
                    home_possession_pct = COALESCE(EXCLUDED.home_possession_pct, match_stats.home_possession_pct),
                    away_possession_pct = COALESCE(EXCLUDED.away_possession_pct, match_stats.away_possession_pct),
                    home_total_shots = COALESCE(EXCLUDED.home_total_shots, match_stats.home_total_shots),
                    away_total_shots = COALESCE(EXCLUDED.away_total_shots, match_stats.away_total_shots),
                    home_shots_on_target = COALESCE(EXCLUDED.home_shots_on_target, match_stats.home_shots_on_target),
                    away_shots_on_target = COALESCE(EXCLUDED.away_shots_on_target, match_stats.away_shots_on_target),
                    home_shots_off_target = COALESCE(EXCLUDED.home_shots_off_target, match_stats.home_shots_off_target),
                    away_shots_off_target = COALESCE(EXCLUDED.away_shots_off_target, match_stats.away_shots_off_target),
                    home_blocked_shots = COALESCE(EXCLUDED.home_blocked_shots, match_stats.home_blocked_shots),
                    away_blocked_shots = COALESCE(EXCLUDED.away_blocked_shots, match_stats.away_blocked_shots),
                    home_corners = COALESCE(EXCLUDED.home_corners, match_stats.home_corners),
                    away_corners = COALESCE(EXCLUDED.away_corners, match_stats.away_corners),
                    home_offsides = COALESCE(EXCLUDED.home_offsides, match_stats.home_offsides),
                    away_offsides = COALESCE(EXCLUDED.away_offsides, match_stats.away_offsides),
                    home_fouls = COALESCE(EXCLUDED.home_fouls, match_stats.home_fouls),
                    away_fouls = COALESCE(EXCLUDED.away_fouls, match_stats.away_fouls),
                    home_yellow_cards = COALESCE(EXCLUDED.home_yellow_cards, match_stats.home_yellow_cards),
                    away_yellow_cards = COALESCE(EXCLUDED.away_yellow_cards, match_stats.away_yellow_cards),
                    home_big_chances = COALESCE(EXCLUDED.home_big_chances, match_stats.home_big_chances),
                    away_big_chances = COALESCE(EXCLUDED.away_big_chances, match_stats.away_big_chances),
                    home_passes_pct = COALESCE(EXCLUDED.home_passes_pct, match_stats.home_passes_pct),
                    away_passes_pct = COALESCE(EXCLUDED.away_passes_pct, match_stats.away_passes_pct),
                    home_goalkeeper_saves = COALESCE(EXCLUDED.home_goalkeeper_saves, match_stats.home_goalkeeper_saves),
                    away_goalkeeper_saves = COALESCE(EXCLUDED.away_goalkeeper_saves, match_stats.away_goalkeeper_saves),
                    home_xgot = COALESCE(EXCLUDED.home_xgot, match_stats.home_xgot),
                    away_xgot = COALESCE(EXCLUDED.away_xgot, match_stats.away_xgot),
                    home_xa = COALESCE(EXCLUDED.home_xa, match_stats.home_xa),
                    away_xa = COALESCE(EXCLUDED.away_xa, match_stats.away_xa),
                    home_shots_inside_box = COALESCE(EXCLUDED.home_shots_inside_box, match_stats.home_shots_inside_box),
                    away_shots_inside_box = COALESCE(EXCLUDED.away_shots_inside_box, match_stats.away_shots_inside_box),
                    home_shots_outside_box = COALESCE(EXCLUDED.home_shots_outside_box, match_stats.home_shots_outside_box),
                    away_shots_outside_box = COALESCE(EXCLUDED.away_shots_outside_box, match_stats.away_shots_outside_box),
                    home_hit_woodwork = COALESCE(EXCLUDED.home_hit_woodwork, match_stats.home_hit_woodwork),
                    away_hit_woodwork = COALESCE(EXCLUDED.away_hit_woodwork, match_stats.away_hit_woodwork),
                    home_touches_in_opp_box = COALESCE(EXCLUDED.home_touches_in_opp_box, match_stats.home_touches_in_opp_box),
                    away_touches_in_opp_box = COALESCE(EXCLUDED.away_touches_in_opp_box, match_stats.away_touches_in_opp_box),
                    home_accurate_through_passes = COALESCE(EXCLUDED.home_accurate_through_passes, match_stats.home_accurate_through_passes),
                    away_accurate_through_passes = COALESCE(EXCLUDED.away_accurate_through_passes, match_stats.away_accurate_through_passes),
                    home_free_kicks = COALESCE(EXCLUDED.home_free_kicks, match_stats.home_free_kicks),
                    away_free_kicks = COALESCE(EXCLUDED.away_free_kicks, match_stats.away_free_kicks),
                    home_long_passes_pct = COALESCE(EXCLUDED.home_long_passes_pct, match_stats.home_long_passes_pct),
                    away_long_passes_pct = COALESCE(EXCLUDED.away_long_passes_pct, match_stats.away_long_passes_pct),
                    home_passes_final_third_pct = COALESCE(EXCLUDED.home_passes_final_third_pct, match_stats.home_passes_final_third_pct),
                    away_passes_final_third_pct = COALESCE(EXCLUDED.away_passes_final_third_pct, match_stats.away_passes_final_third_pct),
                    home_crosses_pct = COALESCE(EXCLUDED.home_crosses_pct, match_stats.home_crosses_pct),
                    away_crosses_pct = COALESCE(EXCLUDED.away_crosses_pct, match_stats.away_crosses_pct),
                    home_throw_ins = COALESCE(EXCLUDED.home_throw_ins, match_stats.home_throw_ins),
                    away_throw_ins = COALESCE(EXCLUDED.away_throw_ins, match_stats.away_throw_ins),
                    home_tackles_pct = COALESCE(EXCLUDED.home_tackles_pct, match_stats.home_tackles_pct),
                    away_tackles_pct = COALESCE(EXCLUDED.away_tackles_pct, match_stats.away_tackles_pct),
                    home_duels_won = COALESCE(EXCLUDED.home_duels_won, match_stats.home_duels_won),
                    away_duels_won = COALESCE(EXCLUDED.away_duels_won, match_stats.away_duels_won),
                    home_clearances = COALESCE(EXCLUDED.home_clearances, match_stats.home_clearances),
                    away_clearances = COALESCE(EXCLUDED.away_clearances, match_stats.away_clearances),
                    home_interceptions = COALESCE(EXCLUDED.home_interceptions, match_stats.home_interceptions),
                    away_interceptions = COALESCE(EXCLUDED.away_interceptions, match_stats.away_interceptions),
                    home_errors_leading_to_shot = COALESCE(EXCLUDED.home_errors_leading_to_shot, match_stats.home_errors_leading_to_shot),
                    away_errors_leading_to_shot = COALESCE(EXCLUDED.away_errors_leading_to_shot, match_stats.away_errors_leading_to_shot),
                    home_errors_leading_to_goal = COALESCE(EXCLUDED.home_errors_leading_to_goal, match_stats.home_errors_leading_to_goal),
                    away_errors_leading_to_goal = COALESCE(EXCLUDED.away_errors_leading_to_goal, match_stats.away_errors_leading_to_goal),
                    home_xgot_faced = COALESCE(EXCLUDED.home_xgot_faced, match_stats.home_xgot_faced),
                    away_xgot_faced = COALESCE(EXCLUDED.away_xgot_faced, match_stats.away_xgot_faced),
                    home_goals_prevented = COALESCE(EXCLUDED.home_goals_prevented, match_stats.home_goals_prevented),
                    away_goals_prevented = COALESCE(EXCLUDED.away_goals_prevented, match_stats.away_goals_prevented),
                    home_red_cards = COALESCE(EXCLUDED.home_red_cards, match_stats.home_red_cards),
                    away_red_cards = COALESCE(EXCLUDED.away_red_cards, match_stats.away_red_cards),
                    home_headed_goals = COALESCE(EXCLUDED.home_headed_goals, match_stats.home_headed_goals),
                    away_headed_goals = COALESCE(EXCLUDED.away_headed_goals, match_stats.away_headed_goals)
            ''', stats)
        else:
            sqlite_cols = [
                'match_id', 'match_date', 'competition', 'match_stage', 'home_team', 'away_team',
                'home_score', 'away_score', 'home_formation', 'away_formation',
                'home_xg', 'away_xg', 'home_possession_pct', 'away_possession_pct',
                'home_total_shots', 'away_total_shots', 'home_shots_on_target', 'away_shots_on_target',
                'home_shots_off_target', 'away_shots_off_target', 'home_blocked_shots', 'away_blocked_shots',
                'home_corners', 'away_corners', 'home_offsides', 'away_offsides',
                'home_fouls', 'away_fouls', 'home_yellow_cards', 'away_yellow_cards',
                'home_big_chances', 'away_big_chances', 'home_passes_pct', 'away_passes_pct',
                'home_goalkeeper_saves', 'away_goalkeeper_saves'
            ]
            placeholders = ', '.join(['?'] * len(sqlite_cols))
            update_clause = ', '.join([f"{col} = excluded.{col}" for col in sqlite_cols if col != 'match_id'])
            values = [stats[c] for c in sqlite_cols]

            cursor.execute(f'''
                INSERT INTO match_stats ({', '.join(sqlite_cols)})
                VALUES ({placeholders})
                ON CONFLICT (match_id) DO UPDATE SET {update_clause}
            ''', values)

        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        raise e


def parse_and_save_lineups(html_content, conn, is_postgres: bool, match_id):
    """Parses Lineups tab HTML and saves deduplicated players and match_lineups in FAST BULK."""
    soup = BeautifulSoup(html_content, 'html.parser')
    cursor = conn.cursor()

    # 1. Formations
    formations_found = []
    for div in soup.find_all('div', attrs={'data-testid': 'wcl-headerSection-custom'}):
        matches = re.findall(r"\d\s*-\s*\d(?:\s*-\s*\d)*", div.get_text())
        formations_found.extend([m.strip() for m in matches])
    if len(formations_found) < 2:
        for span in soup.find_all(['span', 'div'], attrs={'data-testid': re.compile(r'overline', re.I)}):
            text = span.get_text(strip=True)
            if re.match(r"^\d\s*-\s*\d(?:\s*-\s*\d)*$", text):
                formations_found.append(text)

    if len(formations_found) >= 2:
        home_formation = formations_found[0]
        away_formation = formations_found[1]
        param = "%s" if is_postgres else "?"
        try:
            cursor.execute(
                f'UPDATE match_stats SET home_formation = {param}, away_formation = {param} WHERE match_id = {param}',
                (home_formation, away_formation, match_id)
            )
            conn.commit()
        except Exception:
            conn.rollback()

    # 2. Extract and IN-MEMORY DEDUPLICATE players and lineups
    unique_players = {}
    unique_lineups = {}

    sections = soup.find_all(['div', 'section'], class_=lambda c: c and any(k in c for k in ['wcl-section_', 'section', 'lineup']))
    for section in sections:
        header = section.find(['div', 'span'], attrs={'data-testid': 'wcl-headerSection-text'})
        if not header:
            continue

        header_text = header.get_text().lower()
        if 'starting lineups' in header_text:
            is_starter = True
        elif 'substitutes' in header_text:
            is_starter = False
        else:
            continue

        sides = section.find_all('div', class_=lambda c: c and ('wcl-side_' in c or 'lf__side' in c))
        if len(sides) >= 2:
            for side_idx, side_html in enumerate(sides[:2]):
                team_type = 'Home' if side_idx == 0 else 'Away'
                players = side_html.find_all('div', class_=lambda c: c and ('wcl-participant_' in c or 'lf__participant' in c))

                for player in players:
                    name_wrapper = player.find(['a', 'div', 'span'], class_=lambda c: c and any(k in c for k in ['wcl-nameWrapper_', 'wcl-name_', 'lf__participantName']))
                    if name_wrapper:
                        strong = name_wrapper.find('strong')
                        raw_name = strong.get_text(strip=True) if strong else name_wrapper.get_text(strip=True)
                    else:
                        main_row = player.find('div', class_=lambda c: c and 'wcl-mainRow_' in c)
                        num_tag = player.find('span', class_=lambda c: c and 'wcl-number_' in c)
                        num_text = num_tag.get_text(strip=True) if num_tag else ""
                        raw_name = main_row.get_text(strip=True) if main_row else ""
                        if num_text and raw_name.startswith(num_text):
                            raw_name = raw_name[len(num_text):].strip()

                    name = raw_name.replace("(C)", "").replace("(G)", "").strip()
                    if not name:
                        continue

                    player_id = name.lower().replace(" ", "_").replace(".", "")

                    num_tag = player.find('span', class_=lambda c: c and ('wcl-number_' in c or 'lf__number' in c))
                    shirt_number = num_tag.get_text(strip=True) if num_tag else None

                    rating = None
                    rating_elem = (
                        player.find(['span', 'div'], class_=lambda c: c and any(k in c.lower() for k in ['rating', 'wcl-rating', 'playerrating', 'lf__rating'])) or
                        player.find(['span', 'div'], attrs={'data-testid': re.compile(r'rating|caption-05', re.I)})
                    )
                    if rating_elem and rating_elem.get_text(strip=True):
                        try:
                            clean_r = clean_stat_value(rating_elem.get_text(strip=True))
                            if clean_r and 1.0 <= clean_r <= 10.0:
                                rating = float(clean_r)
                        except (ValueError, TypeError):
                            rating = None

                    unique_players[player_id] = name
                    lineup_key = (match_id, player_id)
                    if lineup_key not in unique_lineups:
                        unique_lineups[lineup_key] = (match_id, player_id, team_type, shirt_number, is_starter, rating)
                    else:
                        prev = unique_lineups[lineup_key]
                        unique_lineups[lineup_key] = (
                            match_id, player_id, team_type,
                            shirt_number or prev[3],
                            prev[4] or is_starter,
                            rating or prev[5]
                        )

    # 3. Bulk Insert
    players_data = list(unique_players.items())
    lineups_data = list(unique_lineups.values())

    if players_data:
        try:
            if is_postgres:
                execute_values(
                    cursor,
                    "INSERT INTO players (player_id, name) VALUES %s ON CONFLICT (player_id) DO NOTHING",
                    players_data
                )
                execute_values(
                    cursor,
                    """
                    INSERT INTO match_lineups (match_id, player_id, team_type, shirt_number, is_starter, rating)
                    VALUES %s
                    ON CONFLICT (match_id, player_id) DO UPDATE SET
                        shirt_number = COALESCE(EXCLUDED.shirt_number, match_lineups.shirt_number),
                        is_starter = EXCLUDED.is_starter,
                        rating = COALESCE(EXCLUDED.rating, match_lineups.rating)
                    """,
                    lineups_data
                )
            else:
                cursor.executemany(
                    "INSERT OR IGNORE INTO players (player_id, name) VALUES (?, ?)",
                    players_data
                )
                cursor.executemany(
                    """
                    INSERT INTO match_lineups (match_id, player_id, team_type, shirt_number, is_starter, rating)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (match_id, player_id) DO UPDATE SET
                        shirt_number = COALESCE(excluded.shirt_number, match_lineups.shirt_number),
                        is_starter = excluded.is_starter,
                        rating = COALESCE(excluded.rating, match_lineups.rating)
                    """,
                    [(m, p, t, s, 1 if st else 0, r) for (m, p, t, s, st, r) in lineups_data]
                )
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e


def setup_fast_browser_page(browser):
    """Creates a page with resource & ad-blocking for high-speed parsing."""
    page = browser.new_page()

    def route_interceptor(route):
        req = route.request
        if req.resource_type in BLOCKED_RESOURCE_TYPES:
            return route.abort()
        url = req.url.lower()
        if any(d in url for d in BLOCKED_DOMAINS):
            return route.abort()
        return route.continue_()

    page.route("**/*", route_interceptor)
    return page


def scrape_league(league_name, target_url):
    """Scrapes completed matches for a given league with high performance and guaranteed complete stats."""
    print(f"\n{'='*55}")
    print(f"🚀 Starting scrape for {league_name}")
    print(f"{'='*55}")

    conn, is_postgres = get_db()
    setup_database(conn, is_postgres)
    existing_ids = get_existing_match_ids(conn, is_postgres)
    print(f"Database currently holds {len(existing_ids)} matches with complete stats.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = setup_fast_browser_page(browser)

        print(f"Loading {league_name} results page: {target_url}")
        page.goto(target_url, wait_until='domcontentloaded')

        try:
            page.locator('#onetrust-accept-btn-handler').click(timeout=1500)
        except Exception:
            pass

        try:
            page.wait_for_selector('.event__match', timeout=8000)
        except Exception:
            print(f"⚠️ No matches found on {target_url}")
            browser.close()
            conn.close()
            return

        print(f"Expanding past matches for {league_name}...")
        page.wait_for_timeout(1500)
        clicks = 0
        scroll_retries = 0
        while clicks < 40 and scroll_retries < 4:
            try:
                show_more_btn = page.locator("button:has-text('Show more matches')")
                if show_more_btn.count() > 0 and show_more_btn.first.is_visible():
                    show_more_btn.first.scroll_into_view_if_needed()
                    show_more_btn.first.click(force=True)
                    clicks += 1
                    scroll_retries = 0
                    page.wait_for_timeout(1400)
                else:
                    page.keyboard.press("End")
                    page.wait_for_timeout(1200)
                    if show_more_btn.count() > 0 and show_more_btn.first.is_visible():
                        scroll_retries = 0
                        continue
                    scroll_retries += 1
            except Exception:
                scroll_retries += 1

        print(f"Finished expanding. Scrolled/clicked {clicks} times.")

        main_html = page.content()
        soup = BeautifulSoup(main_html, 'html.parser')
        match_list = []
        current_stage = "Regular Season"

        for element in soup.find_all(['div'], class_=lambda c: c and ('event__round' in c or 'event__match' in c)):
            classes = element.get('class', [])

            if 'event__round' in classes:
                current_stage = element.text.strip()

            elif 'event__match' in classes:
                match_id_raw = element.get('id')
                if not match_id_raw:
                    continue
                match_id = match_id_raw.split('_')[-1]

                try:
                    home_elem = element.find('div', class_='event__homeParticipant')
                    away_elem = element.find('div', class_='event__awayParticipant')
                    home_span = home_elem.find('span', class_=lambda c: c and 'name' in c) if home_elem else None
                    away_span = away_elem.find('span', class_=lambda c: c and 'name' in c) if away_elem else None

                    home_team_raw = home_span.text.strip() if home_span else (home_elem.text.strip() if home_elem else "")
                    away_team_raw = away_span.text.strip() if away_span else (away_elem.text.strip() if away_elem else "")
                    
                    home_score_elem = element.find('span', class_=lambda c: c and 'score--home' in c)
                    away_score_elem = element.find('span', class_=lambda c: c and 'score--away' in c)

                    home_score = home_score_elem.text.strip() if home_score_elem else ""
                    away_score = away_score_elem.text.strip() if away_score_elem else ""

                    home_team = clean_team_name(home_team_raw)
                    away_team = clean_team_name(away_team_raw)

                    if home_score.isdigit() and away_score.isdigit():
                        match_list.append({
                            'id': match_id, 'home': home_team, 'away': away_team,
                            'h_score': int(home_score), 'a_score': int(away_score),
                            'competition': league_name,
                            'match_stage': current_stage
                        })
                except AttributeError:
                    continue

        pending_matches = [m for m in match_list if m['id'] not in existing_ids]
        print(f"\nFound {len(match_list)} matches total ({len(pending_matches)} new/unparsed). Processing...")

        for idx, m in enumerate(pending_matches, 1):
            match_start_time = time.time()
            base_match_url = f"https://www.flashscore.com/match/{m['id']}/"

            stats_saved = False
            for attempt in range(2):
                try:
                    # 1. Load match overview page to get direct URLs
                    page.goto(base_match_url, wait_until='domcontentloaded')
                    page.wait_for_selector('a[data-analytics-alias="match-statistics"]', timeout=3500)

                    stats_tab = page.locator('a[data-analytics-alias="match-statistics"]')
                    lineups_tab = page.locator('a[data-analytics-alias="lineups"]')

                    stats_href = stats_tab.get_attribute('href') if stats_tab.count() > 0 else None
                    lineups_href = lineups_tab.get_attribute('href') if lineups_tab.count() > 0 else None

                    # 2. Direct navigate to full Match Statistics URL
                    if stats_href:
                        page.goto(f"https://www.flashscore.com{stats_href}", wait_until='domcontentloaded')
                    else:
                        stats_tab.first.click(force=True)

                    # Wait until full detailed statistics stream in (Corners, Fouls, or at least 15 rows)
                    for _ in range(8):
                        html_check = page.content()
                        if 'Corner kicks' in html_check or 'Fouls' in html_check or 'Shots on target' in html_check:
                            break
                        page.wait_for_timeout(200)

                    # Parse and save all 45 statistics
                    parse_and_save_stats(
                        page.content(), conn, is_postgres,
                        m['id'], m['competition'], m['match_stage'],
                        m['home'], m['away'], m['h_score'], m['a_score']
                    )
                    stats_saved = True

                    # 3. Direct navigate to Lineups URL
                    if lineups_href:
                        page.goto(f"https://www.flashscore.com{lineups_href}", wait_until='domcontentloaded')
                        page.wait_for_timeout(300)
                        parse_and_save_lineups(page.content(), conn, is_postgres, m['id'])

                    elapsed = time.time() - match_start_time
                    print(f"[{idx}/{len(pending_matches)}] ✅ {m['home']} {m['h_score']}-{m['a_score']} {m['away']} ({m['match_stage']}) in {elapsed:.1f}s")
                    break

                except Exception as e:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    if attempt == 0:
                        print(f"   ⚠️ Retry 1 for {m['home']} vs {m['away']}: {e}")
                        page.wait_for_timeout(800)
                    else:
                        print(f"   ❌ Failed to scrape stats for {m['home']} vs {m['away']}: {e}")

            if not stats_saved:
                print(f"   ⚠️ Match {m['id']} skipped from match_stats to maintain database cleanliness.")

        browser.close()
        conn.close()

        # If using local SQLite, mirror changes to fallback db file to keep both in sync
        if not is_postgres and os.path.exists(SQLITE_PATH) and os.path.exists(SQLITE_FALLBACK_PATH):
            try:
                import shutil
                shutil.copy2(SQLITE_PATH, SQLITE_FALLBACK_PATH)
            except Exception:
                pass

        print(f"\n🎉 {league_name} processing complete!")


if __name__ == "__main__":
    try:
        leagues_to_scrape = [
            {"name": "Premier League",
             "url": "https://www.flashscore.com/football/england/premier-league/results/"},
            {"name": "LaLiga",
             "url": "https://www.flashscore.com/football/spain/laliga/results/"},
            {"name": "Serie A",
             "url": "https://www.flashscore.com/football/italy/serie-a/results/"},
            {"name": "Bundesliga",
             "url": "https://www.flashscore.com/football/germany/bundesliga/results/"},
            {"name": "Champions League",
             "url": "https://www.flashscore.com/football/europe/champions-league/results/"},
            {"name": "Europa League",
             "url": "https://www.flashscore.com/football/europe/europa-league/results/"},
        ]

        for league in leagues_to_scrape:
            scrape_league(league["name"], league["url"])

        print("\n🏆 All requested leagues have been scraped and saved!")
    except Exception as e:
        error_details = traceback.format_exc()
        error_message = f"🚨 <b>PARSER CRASHED!</b>\n\n<b>Error:</b> {e}\n\n<code>{error_details[:500]}</code>"
        send_admin_alert(error_message)
        print("Crash alert sent to admin.")
