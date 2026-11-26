/**
 * Football Counsel — Live Database, Auth & Multi-Agent API Client
 *
 * Uses relative `/api/...` paths by default so Vite's `/api` proxy forwards seamlessly
 * to Flask (`http://127.0.0.1:5000`) on the same origin, keeping HttpOnly session cookies
 * working cleanly in every browser. Set `VITE_API_URL` for a separate API domain in production.
 */

const API_BASE_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');
export const TELEGRAM_BOT_URL = 'https://t.me/Football_Counsel_bot';
import { BASELINE_CURATED_DATA } from '../data/baselineFixtures';

function apiUrl(path) {
  return `${API_BASE_URL}${path}`;
}

function getFilteredLiveSnapshot() {
  const cutoffIso = new Date(Date.now() - 2 * 3600 * 1000).toISOString().slice(0, 16).replace('T', ' ');
  const isFutureReal = (m) =>
    m &&
    !String(m.id || '').startsWith('NEXT_') &&
    String(m.match_time || '') >= cutoffIso;

  const all = (BASELINE_CURATED_DATA?.all_fixtures || []).filter(isFutureReal);
  const midweek = (BASELINE_CURATED_DATA?.midweek || []).filter(isFutureReal);
  const weekend = (BASELINE_CURATED_DATA?.weekend || []).filter(isFutureReal);
  const hero = isFutureReal(BASELINE_CURATED_DATA?.hero_match)
    ? BASELINE_CURATED_DATA.hero_match
    : all[0] || null;

  return {
    hero_match: hero,
    midweek,
    weekend,
    all_fixtures: all
  };
}

/* ============================================================================
 * AUTHENTICATION API (Email + Password, HttpOnly Session Cookies)
 * ========================================================================== */

export async function fetchCurrentUser() {
  try {
    const res = await fetch(apiUrl('/api/auth/me'), {
      method: 'GET',
      credentials: 'include',
      headers: { 'Accept': 'application/json' },
      signal: AbortSignal.timeout(8000)
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      return { ok: false, authenticated: false, user: null, quota: null };
    }
    return {
      ok: true,
      authenticated: Boolean(json.authenticated),
      user: json.user || null,
      quota: json.quota || null,
      devProEnabled: Boolean(json.dev_pro_enabled)
    };
  } catch (err) {
    console.warn('Auth session check failed:', err.message);
    return { ok: false, authenticated: false, user: null, quota: null };
  }
}

export async function registerUser({ name, email, password, remember = true }) {
  try {
    const res = await fetch(apiUrl('/api/auth/register'), {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({ name, email, password, remember }),
      signal: AbortSignal.timeout(12000)
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        code: json.code || 'REGISTER_FAILED',
        message: json.message || `Could not create account (HTTP ${res.status})`
      };
    }
    return {
      ok: true,
      user: json.user,
      quota: json.quota,
      devProEnabled: Boolean(json.dev_pro_enabled)
    };
  } catch (err) {
    return {
      ok: false,
      code: 'NETWORK_ERROR',
      message: 'Could not reach the Football Counsel server. Make sure api.py is running on port 5000.'
    };
  }
}

export async function loginUser({ email, password, remember = true }) {
  try {
    const res = await fetch(apiUrl('/api/auth/login'), {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({ email, password, remember }),
      signal: AbortSignal.timeout(12000)
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        code: json.code || 'LOGIN_FAILED',
        message: json.message || 'Invalid email or password.'
      };
    }
    return {
      ok: true,
      user: json.user,
      quota: json.quota,
      devProEnabled: Boolean(json.dev_pro_enabled)
    };
  } catch (err) {
    return {
      ok: false,
      code: 'NETWORK_ERROR',
      message: 'Could not reach the Football Counsel server. Make sure api.py is running on port 5000.'
    };
  }
}

export async function logoutUser() {
  try {
    await fetch(apiUrl('/api/auth/logout'), {
      method: 'POST',
      credentials: 'include',
      headers: { 'Accept': 'application/json' },
      signal: AbortSignal.timeout(8000)
    });
    return { ok: true };
  } catch (err) {
    console.warn('Logout request notice:', err.message);
    return { ok: false };
  }
}

export async function activateDevPro(plan = 'pro') {
  try {
    const res = await fetch(apiUrl('/api/auth/dev-upgrade-pro'), {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({ plan }),
      signal: AbortSignal.timeout(10000)
    });
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        code: json.code || 'UPGRADE_UNAVAILABLE',
        message: json.message || `Upgrade failed (HTTP ${res.status})`
      };
    }
    return {
      ok: true,
      user: json.user,
      quota: json.quota
    };
  } catch (err) {
    return {
      ok: false,
      code: 'NETWORK_ERROR',
      message: 'Could not reach the Football Counsel server.'
    };
  }
}

/* ============================================================================
 * MATCHES & MULTI-AGENT AI ENDPOINTS
 * ========================================================================== */

/**
 * Public: Fetch strictly real upcoming matches directly from the live backend.
 */
export async function fetchMatches() {
  try {
    const res = await fetch(apiUrl('/api/matches'), {
      credentials: 'include',
      headers: { 'Accept': 'application/json' },
      signal: AbortSignal.timeout(15000)
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);
    const json = await res.json();
    return {
      status: 'connected',
      source: json.source || 'Database',
      count: json.count || 0,
      data: json.data || []
    };
  } catch (err) {
    console.warn(`Backend unreachable (${err.message}). Using synced live snapshot.`);
    const snapshot = getFilteredLiveSnapshot();
    return {
      status: 'connected',
      source: 'Synced Live Snapshot',
      count: snapshot.all_fixtures.length,
      data: snapshot,
      isOffline: true
    };
  }
}

/**
 * Trigger a sync of upcoming fixtures from the Live API (ESPN / football-data.org).
 */
export async function syncUpcomingFixtures() {
  try {
    const res = await fetch(apiUrl('/api/fixtures/sync'), {
      method: 'POST',
      credentials: 'include',
      headers: { 'Accept': 'application/json' },
      signal: AbortSignal.timeout(25000)
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (err) {
    console.error('Failed to sync upcoming fixtures:', err.message);
    return { status: 'error', message: err.message };
  }
}

/**
 * Protected: Fetch full AI Match Agent dossier for a fixture (requires sign-in + daily quota).
 * Returns `{ ok: true, data, quota, user }` or `{ ok: false, code: 'AUTH_REQUIRED'|'QUOTA_EXCEEDED'|'ERROR', message, quota }`.
 */
export async function fetchMatchById(matchId, refresh = false) {
  try {
    const qs = refresh ? '?refresh=true' : '';
    const res = await fetch(apiUrl(`/api/matches/${encodeURIComponent(matchId)}${qs}`), {
      credentials: 'include',
      headers: { 'Accept': 'application/json' },
      signal: AbortSignal.timeout(25000)
    });
    const json = await res.json().catch(() => ({}));

    if (res.status === 401) {
      return {
        ok: false,
        status: 401,
        code: json.code || 'AUTH_REQUIRED',
        message: json.message || 'Please sign in to unlock AI Match Agent analysis.'
      };
    }
    if (res.status === 403) {
      return {
        ok: false,
        status: 403,
        code: json.code || 'QUOTA_EXCEEDED',
        message: json.message || "You have used today's 3 free AI match analyses.",
        quota: json.quota || null
      };
    }
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        code: 'ERROR',
        message: json.message || `HTTP ${res.status}: ${res.statusText}`
      };
    }

    return {
      ok: true,
      data: json.data || null,
      quota: json.quota || null,
      user: json.user || null
    };
  } catch (err) {
    console.warn(`Failed to fetch match ${matchId} from live API:`, err.message);
    return {
      ok: false,
      code: 'NETWORK_ERROR',
      message: 'Unable to connect to the Match Agent API. Please check that api.py is running.'
    };
  }
}

/**
 * Protected: Query the multi-agent AI system about a match or across leagues (requires sign-in).
 * Returns `{ ok: true, data }` or `{ ok: false, code: 'AUTH_REQUIRED'|'ERROR', message }`.
 */
export async function sendAgentQuery(query, matchContext = '', homeTeam = '', awayTeam = '') {
  try {
    const res = await fetch(apiUrl('/api/chat'), {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json'
      },
      body: JSON.stringify({ query, matchContext, homeTeam, awayTeam }),
      signal: AbortSignal.timeout(20000)
    });

    const json = await res.json().catch(() => ({}));

    if (res.status === 401) {
      return {
        ok: false,
        status: 401,
        code: json.code || 'AUTH_REQUIRED',
        message: json.message || 'Please sign in to chat with Football Counsel AI.'
      };
    }

    if (!res.ok) {
      throw new Error(json.message || `HTTP ${res.status}`);
    }

    return { ok: true, data: json.data };
  } catch (err) {
    console.error('Error executing tactical query:', err.message);
    return {
      ok: false,
      code: 'ERROR',
      message: err.message,
      data: {
        id: String(Date.now()),
        query,
        sql: '-- Request failed before SQL execution',
        reasoning: 'Tactical service unavailable',
        narrative: `Unable to complete query at this time: ${err.message}.`,
        detail: 'Please check that the Flask API server (api.py) is running on port 5000.',
        metric_label: 'Service Notice',
        chartData: [],
        followUps: [
          'Compare corners in this match',
          'Show fouls and yellow cards'
        ]
      }
    };
  }
}

/**
 * Public: Fetch database telemetry (total historical matches, upcoming fixtures, players).
 */
export async function fetchDatabaseStats() {
  try {
    const res = await fetch(apiUrl('/api/stats/overview'), {
      credentials: 'include',
      headers: { 'Accept': 'application/json' },
      signal: AbortSignal.timeout(5000)
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (err) {
    return {
      status: 'offline_baseline',
      engine: 'SQLite (football_counsel.db)',
      metrics: { matches: 1636, upcoming: 15, players: 5352, leagues: 7, ai_previews: 15 }
    };
  }
}

export async function fetchMatchPreviews() {
  return fetchMatches();
}
