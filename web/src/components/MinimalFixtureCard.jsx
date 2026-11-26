import React from 'react';
import { TeamCrest, BallIcon, formatKickoff } from './Brand';

/** Compact fixture card: league, kickoff, both clubs with crests, win chances and access state. */
export default function MinimalFixtureCard({ match, accessMeta, onSelectMatch, delay = 0 }) {
  if (!match) return null;

  const homeProb = match.home_probability ?? 40;
  const drawProb = match.draw_probability ?? 30;
  const awayProb = match.away_probability ?? 30;

  const teamRow = (name, logo, standings, prob, tone) => (
    <div className="flex items-center gap-3">
      <TeamCrest name={name} logo={logo} size={40} />
      <div className="min-w-0 flex-1">
        <div className="text-[16px] font-semibold truncate">{name}</div>
        {standings && (
          <div className="text-[12px] text-muted fc-num">#{standings.position} · {standings.points} pts</div>
        )}
      </div>
      <span className={`fc-num text-[14px] font-semibold ${tone}`}>{prob}%</span>
    </div>
  );

  return (
    <article
      onClick={() => onSelectMatch?.(match)}
      className="fc-surface fc-lift fc-rise rounded-[16px] p-[18px] flex flex-col gap-4"
      style={{ animationDelay: `${delay}s` }}
    >
      <div className="flex justify-between items-center gap-3 text-[12px] font-medium text-muted">
        <span className="truncate">{match.competition}</span>
        <span className="fc-num shrink-0">{formatKickoff(match.match_time)}</span>
      </div>

      <div className="flex flex-col gap-2.5">
        {teamRow(match.home_team, match.home_logo, match.home_standings, homeProb, 'text-accent')}
        {teamRow(match.away_team, match.away_logo, match.away_standings, awayProb, 'text-info')}
      </div>

      <div className="fc-track" style={{ height: 6 }} role="img" aria-label={`Win chances: ${match.home_team} ${homeProb}%, draw ${drawProb}%, ${match.away_team} ${awayProb}%`}>
        <div className="rounded-full bg-accent" style={{ width: `${homeProb}%` }} />
        <div className="rounded-full bg-muted opacity-50" style={{ width: `${drawProb}%` }} />
        <div className="rounded-full bg-info" style={{ width: `${awayProb}%` }} />
      </div>

      <div className="flex justify-between items-center gap-3 pt-3.5 border-t border-line">
        {accessMeta ? (
          <span className={`fc-chip ${accessMeta.chip}`}>
            {accessMeta.icon === 'ball' ? (
              <BallIcon size={15} />
            ) : (
              <span className="material-symbols-outlined" aria-hidden="true">{accessMeta.icon}</span>
            )}
            {accessMeta.label}
          </span>
        ) : (
          <span />
        )}
        <span className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-muted">
          <span className="hidden sm:inline">{accessMeta?.cta || 'Open'}</span>
          <span className="material-symbols-outlined fc-go" aria-hidden="true">arrow_forward</span>
        </span>
      </div>
    </article>
  );
}
