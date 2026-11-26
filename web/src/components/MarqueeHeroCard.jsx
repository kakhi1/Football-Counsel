import React from 'react';
import { TeamCrest, ProbabilityBar, formatKickoff } from './Brand';

/** Featured "match of the week" card on the Matches screen. */
export default function MarqueeHeroCard({ match, onSelectMatch }) {
  if (!match) return null;

  const homeTeam = match.home_team || 'Home';
  const awayTeam = match.away_team || 'Away';
  const homeProb = match.home_probability ?? 40;
  const drawProb = match.draw_probability ?? 30;
  const awayProb = match.away_probability ?? 30;
  const projXgHome = match.proj_xg?.home || match.stats?.[0]?.home || '–';
  const projXgAway = match.proj_xg?.away || match.stats?.[0]?.away || '–';

  const standing = (s) => (s ? `#${s.position} · ${s.points} pts` : null);

  const team = (name, logo, standings, formation) => (
    <div className="flex items-center gap-3 min-w-0">
      <TeamCrest name={name} logo={logo} size={56} />
      <div className="min-w-0">
        <div className="fc-display text-[24px] sm:text-[28px] font-bold leading-tight truncate">{name}</div>
        <div className="text-[13px] text-muted fc-num truncate">
          {[standing(standings), formation].filter(Boolean).join(' · ')}
        </div>
      </div>
    </div>
  );

  return (
    <article
      onClick={() => onSelectMatch?.(match)}
      className="fc-surface fc-lift fc-rise rounded-[20px] p-5 sm:p-7 grid gap-7 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]"
    >
      <div className="flex flex-col gap-5 min-w-0">
        <div className="flex items-center gap-2.5 flex-wrap">
          <span className="fc-chip fc-chip-ok">
            <span className="material-symbols-outlined" aria-hidden="true">stars</span>
            Match of the week
          </span>
          <span className="text-[13px] font-medium text-muted">{match.competition}</span>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-5">
          {team(homeTeam, match.home_logo, match.home_standings, match.home_formation)}
          <span className="text-[14px] font-semibold text-muted shrink-0">vs</span>
          {team(awayTeam, match.away_logo, match.away_standings, match.away_formation)}
        </div>

        <div className="flex gap-x-5 gap-y-2 flex-wrap text-[14px] text-muted">
          <span className="inline-flex items-center gap-1.5 fc-num">
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>schedule</span>
            {formatKickoff(match.match_time)}
          </span>
          {match.venue && (
            <span className="inline-flex items-center gap-1.5">
              <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>stadium</span>
              {match.venue}
            </span>
          )}
        </div>

        <ProbabilityBar home={homeProb} draw={drawProb} away={awayProb} homeLabel={homeTeam} awayLabel={awayTeam} />
      </div>

      <div className="rounded-[14px] bg-raised p-5 flex flex-col gap-4 justify-between">
        <div className="fc-label">Projected goals (xG)</div>
        <div className="flex items-baseline justify-between gap-3">
          <span className="fc-display fc-num text-[34px] font-bold text-accent">{projXgHome}</span>
          <span className="text-[13px] text-muted">vs</span>
          <span className="fc-display fc-num text-[34px] font-bold text-info">{projXgAway}</span>
        </div>
        <p className="m-0 text-[14px] leading-relaxed text-muted">
          {match.teaser_pill || match.narrativeP1 || 'Full statistical preview and tactical read ready.'}
        </p>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onSelectMatch?.(match);
          }}
          className="fc-btn fc-btn-primary self-start"
        >
          Analyze match
          <span className="material-symbols-outlined fc-go" aria-hidden="true" style={{ fontSize: 18 }}>arrow_forward</span>
        </button>
      </div>
    </article>
  );
}
