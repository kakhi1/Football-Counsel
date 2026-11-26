import React, { useState } from 'react';
import { useTheme } from '../context/ThemeContext';
import { TEAM_LOGOS } from '../data/teamLogos';

/**
 * Orbit logo: a football that turns slowly while a data dot circles it.
 * Colours come from CSS variables, so it follows the light/dark theme.
 */
export function OrbitLogo({ size = 40, title }) {
  return (
    <svg
      className="fc-logo"
      viewBox="0 0 100 100"
      width={size}
      height={size}
      role={title ? 'img' : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
    >
      <circle cx="50" cy="50" r="46" fill="none" stroke="var(--seam)" strokeWidth="1.5" strokeDasharray="3 5" />
      <g className="fc-slow">
        <circle cx="50" cy="50" r="34" fill="var(--ball)" stroke="var(--seam)" strokeWidth="3" />
        <polygon points="50,38 61.4,46.3 57.1,59.7 42.9,59.7 38.6,46.3" fill="var(--c1)" stroke="var(--seam)" strokeWidth="2.5" strokeLinejoin="round" />
        <g stroke="var(--seam)" strokeWidth="2.5" strokeLinecap="round">
          <line x1="50" y1="38" x2="50" y2="16" />
          <line x1="61.4" y1="46.3" x2="82.3" y2="39.5" />
          <line x1="57.1" y1="59.7" x2="70" y2="77.5" />
          <line x1="42.9" y1="59.7" x2="30" y2="77.5" />
          <line x1="38.6" y1="46.3" x2="17.7" y2="39.5" />
        </g>
      </g>
      <g className="fc-orbit">
        <circle cx="50" cy="4" r="5" fill="var(--c2)" />
      </g>
    </svg>
  );
}

/** One-colour loader version of the logo: the dot circles fast. Inherits text colour. */
export function BallSpinner({ size = 20 }) {
  return (
    <svg viewBox="0 0 100 100" width={size} height={size} aria-hidden="true" style={{ flexShrink: 0 }}>
      <circle cx="50" cy="50" r="30" fill="none" stroke="currentColor" strokeWidth="8" />
      <polygon points="50,40 59.5,46.9 55.9,58.1 44.1,58.1 40.5,46.9" fill="currentColor" />
      <g className="fc-orbit-fast">
        <circle cx="50" cy="7" r="7" fill="currentColor" />
      </g>
    </svg>
  );
}

/** Classic football drawn in the given colours. Used by the theme button and small chips. */
export function BallIcon({ size = 16, body = 'none', ink = 'currentColor', className = '' }) {
  return (
    <svg className={className} viewBox="0 0 24 24" width={size} height={size} aria-hidden="true" style={{ flexShrink: 0 }}>
      <circle cx="12" cy="12" r="10" fill={body} />
      <g fill={ink}>
        <polygon points="12,8.4 15.42,10.89 14.12,14.91 9.88,14.91 8.58,10.89" />
        <path d="M12,5.4 L15.42,2.6 A10 10 0 0 0 8.58,2.6 Z" />
        <path d="M18.28,9.96 L21.99,12.35 A10 10 0 0 0 19.88,5.84 Z" />
        <path d="M15.88,17.34 L14.76,21.61 A10 10 0 0 0 20.29,17.59 Z" />
        <path d="M8.12,17.34 L3.71,17.59 A10 10 0 0 0 9.24,21.61 Z" />
        <path d="M5.72,9.96 L4.12,5.84 A10 10 0 0 0 2.01,12.35 Z" />
      </g>
      <g stroke={ink} strokeWidth="1.3" strokeLinecap="round">
        <line x1="12" y1="8.4" x2="12" y2="5.4" />
        <line x1="15.42" y1="10.89" x2="18.28" y2="9.96" />
        <line x1="14.12" y1="14.91" x2="15.88" y2="17.34" />
        <line x1="9.88" y1="14.91" x2="8.12" y2="17.34" />
        <line x1="8.58" y1="10.89" x2="5.72" y2="9.96" />
      </g>
      <circle cx="12" cy="12" r="10" fill="none" stroke={ink} strokeWidth="1.5" />
    </svg>
  );
}

/** Theme button: a dark ball with mint panels in dark mode, a white ball with black panels in light mode. */
export function ThemeToggle() {
  const { isDark, toggleTheme } = useTheme();
  return (
    <button
      type="button"
      className="fc-iconbtn"
      onClick={toggleTheme}
      aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
      title={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
    >
      {/* The key makes React mount a fresh ball on each switch, which replays the roll-in. */}
      <BallIcon
        key={isDark ? 'dark' : 'light'}
        className="fc-roll"
        size={26}
        body={isDark ? '#0C1210' : '#FFFFFF'}
        ink={isDark ? '#3DDC97' : '#0F1714'}
      />
    </button>
  );
}

/** Talking football robot: the counsel's avatar. */
export function CounselBot({ size = 24 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true" style={{ flexShrink: 0, color: 'var(--accent)' }}>
      <line x1="12" y1="4.5" x2="12" y2="2.8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      <circle className="fc-blink" cx="12" cy="1.9" r="1.3" fill="currentColor" />
      <polygon points="6.3,18.1 3.2,22 9.4,20" fill="currentColor" />
      <circle cx="12" cy="12.5" r="8" fill="var(--surface)" stroke="currentColor" strokeWidth="1.8" />
      <circle cx="9" cy="10.8" r="1.4" fill="currentColor" />
      <circle cx="15" cy="10.8" r="1.4" fill="currentColor" />
      <polygon points="12,13.3 13.9,14.68 13.18,16.92 10.82,16.92 10.1,14.68" fill="currentColor" />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Club crests
// ---------------------------------------------------------------------------

// Short names used by the match data that differ from ESPN's names.
const LOGO_ALIASES = {
  'inter': 'internazionale',
  'manchester utd': 'manchester united',
  'nottingham': 'nottingham forest',
  'tottenham': 'tottenham hotspur',
  'atl madrid': 'atletico madrid',
  'ath bilbao': 'athletic',
  'b monchengladbach': 'borussia monchengladbach',
  'din zagreb': 'dinamo zagreb',
  'plzen': 'viktoria plzen',
  'olympiacos piraeus': 'olympiacos',
  'brugge kv': 'brugge',
};

function simplifyName(name = '') {
  return name
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9 ]/g, ' ')
    .replace(/\b(fc|cf|afc|sc|ac|as|ssc|cd|ud|rcd|rc|sv|vfb|vfl|tsg|bsc|fk|sk|calcio|club|de|1)\b/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function findLogo(name) {
  const key = simplifyName(name);
  return TEAM_LOGOS[key] || TEAM_LOGOS[LOGO_ALIASES[key]] || null;
}

export function teamMonogram(name = '') {
  const words = name.replace(/[^\p{L}\p{N} ]/gu, ' ').split(/\s+/).filter(Boolean);
  if (words.length >= 2) return words.slice(0, 3).map((w) => w[0]).join('').toUpperCase();
  return name.slice(0, 3).toUpperCase();
}

/**
 * Club crest. Shows the logo image when one is known (from the fixture itself,
 * else from the bundled ESPN list) and falls back to a three-letter circle.
 */
export function TeamCrest({ name = '', logo, size = 40 }) {
  const [failed, setFailed] = useState(false);
  const src = !failed ? logo || findLogo(name) : null;
  return (
    <span
      className={`fc-crest ${src ? 'has-logo' : ''}`}
      style={{ width: size, height: size, fontSize: Math.max(10, Math.round(size * 0.28)) }}
      aria-hidden="true"
    >
      {src ? (
        <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} />
      ) : (
        teamMonogram(name)
      )}
    </span>
  );
}

/** Three-way win probability bar. */
export function ProbabilityBar({ home, draw, away, homeLabel, awayLabel }) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex justify-between gap-3 text-[13px] fc-num">
        <span className="font-semibold text-accent truncate">{homeLabel} {home}%</span>
        <span className="text-muted shrink-0">Draw {draw}%</span>
        <span className="font-semibold text-info truncate text-right">{awayLabel} {away}%</span>
      </div>
      <div className="fc-track" role="img" aria-label={`${homeLabel} ${home}%, draw ${draw}%, ${awayLabel} ${away}%`}>
        <div className="fc-grow rounded-full bg-accent" style={{ width: `${home}%` }} />
        <div className="fc-grow rounded-full bg-muted opacity-50" style={{ width: `${draw}%` }} />
        <div className="fc-grow rounded-full bg-info" style={{ width: `${away}%` }} />
      </div>
    </div>
  );
}

export function formatKickoff(dateStr) {
  if (!dateStr) return 'Upcoming';
  try {
    const dt = new Date(String(dateStr).replace(' ', 'T'));
    if (isNaN(dt.getTime())) return dateStr;
    return dt.toLocaleDateString(undefined, {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return dateStr;
  }
}
