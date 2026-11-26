import React, { useState, useEffect, useRef } from 'react';
import { TELEGRAM_BOT_URL, fetchMatchById, sendAgentQuery } from '../services/api';
import { useApp } from '../context/AppContext';
import { TeamCrest, CounselBot, BallSpinner, ProbabilityBar, formatKickoff } from '../components/Brand';

export default function MatchAgentScreen() {
  const {
    setCurrentScreen,
    activeMatch,
    matches,
    unlockedMatchIds,
    selectMatchForAnalysis,
    syncQuotaFromServer,
    handleAuthRequired,
    handleQuotaExceeded,
    user
  } = useApp();

  const [detailedMatch, setDetailedMatch] = useState(null);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [regeneratingSummary, setRegeneratingSummary] = useState(false);
  const [showAgentBreakdown, setShowAgentBreakdown] = useState(true);
  const [showHistoricalGames, setShowHistoricalGames] = useState(false);
  const [showLineups, setShowLineups] = useState(false);

  // Embedded match chat
  const [chatMessages, setChatMessages] = useState([]);
  const [chatInput, setChatInput] = useState('');
  const [isQueryingChat, setIsQueryingChat] = useState(false);
  const [expandedSqlIds, setExpandedSqlIds] = useState({});
  const chatEndRef = useRef(null);

  const currentMatchId = activeMatch?.id || (matches.length > 0 ? matches[0].id : null);

  // Fetch full match details (AI summary, insights, historical profiles, lineups) when the match changes
  useEffect(() => {
    if (!currentMatchId) return;
    if (!user.isAuthenticated) {
      handleAuthRequired('match', activeMatch || matches[0] || null);
      return;
    }
    let isCurrent = true;

    async function loadDetails() {
      setLoadingDetails(true);
      const result = await fetchMatchById(currentMatchId, false);
      if (!isCurrent) return;

      if (!result.ok) {
        setLoadingDetails(false);
        if (result.code === 'AUTH_REQUIRED') {
          handleAuthRequired('match', activeMatch);
          return;
        }
        if (result.code === 'QUOTA_EXCEEDED') {
          handleQuotaExceeded(activeMatch, result.quota);
          return;
        }
        return;
      }

      if (result.quota || result.user) {
        syncQuotaFromServer(result.quota, result.user);
      }

      const res = result.data;
      if (res) {
        setDetailedMatch(res);
        // Reset the match-scoped chat with a welcome message for this fixture
        const h = res.home_team || 'Home';
        const a = res.away_team || 'Away';
        const hGames = res.home_profile?.matches_played || 20;
        const aGames = res.away_profile?.matches_played || 16;
        const hCor = res.home_profile?.avg_corners_for || 5.8;
        const aCor = res.away_profile?.avg_corners_for || 4.2;
        const hFouls = res.home_profile?.avg_fouls || 10.5;
        const aFouls = res.away_profile?.avg_fouls || 11.2;
        const hXg = res.home_profile?.avg_xg_for || 2.36;
        const aXg = res.away_profile?.avg_xg_for || 1.24;

        setChatMessages([
          {
            id: `init_${res.id}`,
            isWelcome: true,
            query: `Ask Counsel AI about ${h} vs ${a}`,
            sql: `SELECT * FROM match_stats WHERE (home_team IN ('${h}', '${a}') OR away_team IN ('${h}', '${a}')) AND home_score IS NOT NULL;`,
            reasoning: `Loaded ${hGames} historical ${h} matches & ${aGames} historical ${a} matches for live querying.`,
            narrative: `Have a question about ${h} vs ${a}? Ask below or pick a prompt to query both teams' records: corners, fouls, cards, xG, player ratings or the last 5 games.`,
            detail: `Historical baseline: ${h} averages ${Number(hXg).toFixed(2)} xG, ${Number(hCor).toFixed(1)} corners, ${Number(hFouls).toFixed(1)} fouls/game • ${a} averages ${Number(aXg).toFixed(2)} xG, ${Number(aCor).toFixed(1)} corners, ${Number(aFouls).toFixed(1)} fouls/game.`,
            metric_label: `${h} vs ${a} — historical baseline`,
            chartData: [
              { team: `${h} Avg xG`, value: Number(hXg), percent: Math.min(100, Math.round((hXg / 3.0) * 100)), color: 'emerald' },
              { team: `${a} Avg xG`, value: Number(aXg), percent: Math.min(100, Math.round((aXg / 3.0) * 100)), color: 'cyan' },
              { team: `${h} Corners/G`, value: Number(hCor), percent: Math.min(100, Math.round((hCor / 10.0) * 100)), color: 'emerald' },
              { team: `${a} Corners/G`, value: Number(aCor), percent: Math.min(100, Math.round((aCor / 10.0) * 100)), color: 'cyan' },
            ],
            followUps: [
              `Compare ${h} vs ${a} corners`,
              `Show fouls and yellow cards for ${h} vs ${a}`,
              `Show last 5 matches form for both teams`,
              `Who are the top rated players in ${h} vs ${a}?`
            ]
          }
        ]);
      }
      setLoadingDetails(false);
    }
    loadDetails();

    return () => {
      isCurrent = false;
    };
  }, [currentMatchId, user.isAuthenticated]);

  const match = detailedMatch || activeMatch || (matches.length > 0 ? matches[0] : null);

  const handleRegenerateSummary = async () => {
    if (!match?.id || regeneratingSummary) return;
    setRegeneratingSummary(true);
    const result = await fetchMatchById(match.id, true);
    if (result.ok && result.data) {
      if (result.quota || result.user) {
        syncQuotaFromServer(result.quota, result.user);
      }
      setDetailedMatch(result.data);
    } else if (result.code === 'AUTH_REQUIRED') {
      handleAuthRequired('match', match);
    } else if (result.code === 'QUOTA_EXCEEDED') {
      handleQuotaExceeded(match, result.quota);
    }
    setRegeneratingSummary(false);
  };

  const handleSendChat = async (promptText) => {
    const q = (promptText || chatInput).trim();
    if (!q || isQueryingChat || !match) return;

    const h = match.home_team || 'Home';
    const a = match.away_team || 'Away';
    setChatInput('');
    setIsQueryingChat(true);

    try {
      const result = await sendAgentQuery(q, `${h} vs ${a}`, h, a);
      if (!result.ok && result.code === 'AUTH_REQUIRED') {
        handleAuthRequired('match', match);
        return;
      }
      if (result.data) {
        setChatMessages(prev => [...prev, result.data]);
        setTimeout(() => {
          chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }, 100);
      }
    } catch (err) {
      console.error('Match chat query failed:', err);
    } finally {
      setIsQueryingChat(false);
    }
  };

  const toggleSql = (msgId) => {
    setExpandedSqlIds(prev => ({ ...prev, [msgId]: !prev[msgId] }));
  };

  if (!match) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-8 text-center gap-4">
        <span className="material-symbols-outlined text-muted" aria-hidden="true" style={{ fontSize: 44 }}>analytics</span>
        <h1 className="fc-display m-0 text-[22px] font-semibold">No match selected</h1>
        <p className="m-0 text-[15px] leading-relaxed text-muted max-w-[420px]">
          Pick an upcoming game from Matches to see its AI tactical read and ask questions about it.
        </p>
        <button type="button" onClick={() => setCurrentScreen('matches')} className="fc-btn fc-btn-primary">
          Browse fixtures
        </button>
      </div>
    );
  }

  const homeTeam = match.home_team || 'Home';
  const awayTeam = match.away_team || 'Away';
  const pills = match.pills || [];
  const aiSummary = match.ai_summary || match.narrativeP1 || 'Pre-match tactical model calibrated from previous head-to-head fixtures and seasonal league performance.';
  const narrativeP2 = match.narrativeP2 || '';
  const aiInsights = match.ai_insights || [];
  const tags = match.tags || [];
  const lineups = match.lineups || { home: [], away: [] };
  const homeRecent = match.home_profile?.recent_matches || [];
  const awayRecent = match.away_profile?.recent_matches || [];
  const hasLineups = lineups.home.length > 0 || lineups.away.length > 0;
  const agentReports = match.agent_reports || [];
  const forecastMetrics = match.forecast_metrics || null;

  const homeProb = match.home_probability ?? 40;
  const drawProb = match.draw_probability ?? 30;
  const awayProb = match.away_probability ?? 30;

  const projXgHome = match.proj_xg?.home || match.stats?.[0]?.home || '2.36';
  const projXgAway = match.proj_xg?.away || match.stats?.[0]?.away || '1.24';

  const homeCorners = match.home_profile?.avg_corners_for || 5.8;
  const awayCorners = match.away_profile?.avg_corners_for || 4.2;
  const totalFouls = Math.round((match.home_profile?.avg_fouls || 10.5) + (match.away_profile?.avg_fouls || 11.2));
  const historyGames = (match.home_profile?.matches_played || 20) + (match.away_profile?.matches_played || 16);

  // Head-to-head comparison rows
  const comparisonStats = match.stats && match.stats.length >= 4 ? match.stats : [
    { label: 'Projected xG', home: String(projXgHome), away: String(projXgAway), homePct: 65, awayPct: 35 },
    { label: 'Historical Goals/G', home: (match.home_profile?.avg_goals_for || 2.45).toFixed(2), away: (match.away_profile?.avg_goals_for || 1.15).toFixed(2), homePct: 68, awayPct: 32 },
    { label: 'Avg Corners/G', home: (match.home_profile?.avg_corners_for || 6.2).toFixed(1), away: (match.away_profile?.avg_corners_for || 4.3).toFixed(1), homePct: 59, awayPct: 41 },
    { label: 'Avg Shots/G', home: (match.home_profile?.avg_shots || 17.5).toFixed(1), away: (match.away_profile?.avg_shots || 11.2).toFixed(1), homePct: 61, awayPct: 39 },
    { label: 'Avg Fouls/G', home: (match.home_profile?.avg_fouls || 9.5).toFixed(1), away: (match.away_profile?.avg_fouls || 11.8).toFixed(1), homePct: 45, awayPct: 55 },
    { label: 'Projected Possession', home: `${match.home_profile?.avg_possession || 62}%`, away: `${match.away_profile?.avg_possession || 38}%`, homePct: 62, awayPct: 38 },
  ];

  const quickMatchPrompts = [
    `Predict exact scorelines & goal probabilities for ${homeTeam} vs ${awayTeam}`,
    `Check EWMA form & xG finishing luck for ${homeTeam} vs ${awayTeam}`,
    `Compare ${homeTeam} vs ${awayTeam} corners`,
    `Show fouls & yellow cards for ${homeTeam} vs ${awayTeam}`,
    `Compare shots & big chances for ${homeTeam} vs ${awayTeam}`,
    `Who are the top rated players in ${homeTeam} vs ${awayTeam}?`
  ];

  const pillText = (...words) =>
    pills.find((p) => words.some((w) => p.title?.toLowerCase().includes(w)))?.text;

  const resultTone = (r) =>
    r === 'W' ? 'bg-accent-soft text-accent' : r === 'L' ? 'bg-pro-soft text-pro' : 'bg-raised text-muted';

  const teamBlock = (name, logo, side) => (
    <div className="flex flex-col items-center gap-2.5 text-center min-w-0">
      <TeamCrest name={name} logo={logo} size={72} />
      <span className="fc-display text-[20px] sm:text-[26px] font-bold leading-tight break-words max-w-full">{name}</span>
      <span className="text-[13px] text-muted">{side}</span>
    </div>
  );

  const statCard = (icon, label, value, note, delay) => (
    <div className="fc-surface fc-rise rounded-[16px] p-5 flex flex-col gap-3" style={{ animationDelay: `${delay}s` }}>
      <div className="flex items-center gap-2">
        <span className="material-symbols-outlined text-muted" aria-hidden="true" style={{ fontSize: 18 }}>{icon}</span>
        <span className="fc-label">{label}</span>
      </div>
      <div className="fc-display fc-num text-[28px] font-bold leading-none">{value}</div>
      <p className="m-0 text-[13px] leading-relaxed text-muted">{note}</p>
    </div>
  );

  const recentList = (team, rows) => (
    <div className="rounded-[12px] bg-raised p-4 flex flex-col gap-2 min-w-0">
      <div className="text-[14px] font-semibold pb-1">{team}</div>
      {rows.length === 0 && <div className="text-[13px] text-muted">No recent matches on record.</div>}
      {rows.map((m, i) => (
        <div key={i} className="flex items-center gap-2.5 text-[13px]">
          <span className={`w-6 h-6 rounded-[7px] inline-flex items-center justify-center text-[12px] font-bold shrink-0 ${resultTone(m.result)}`}>
            {m.result}
          </span>
          <span className="fc-num font-semibold shrink-0">{m.score}</span>
          <span className="truncate text-muted">vs {m.opponent} ({m.venue})</span>
          <span className="fc-num text-muted ml-auto shrink-0">xG {m.xg ?? '–'}</span>
        </div>
      ))}
    </div>
  );

  const lineupList = (team, formation, players, tone) => (
    <div className="rounded-[12px] bg-raised p-4 flex flex-col gap-1.5 min-w-0">
      <div className="flex justify-between gap-3 text-[14px] font-semibold pb-1">
        <span className="truncate">{team}</span>
        <span className="fc-num text-muted shrink-0">{formation}</span>
      </div>
      {players.slice(0, 11).map((p, i) => (
        <div key={i} className="flex justify-between gap-3 text-[13px]">
          <span className="truncate"><span className="fc-num text-muted">#{p.shirt || i + 1}</span> {p.name}</span>
          <span className={`fc-num font-semibold shrink-0 ${tone}`}>
            {p.starts ? `${p.starts} starts` : ''} {p.rating ? `(${p.rating.toFixed(1)})` : ''}
          </span>
        </div>
      ))}
    </div>
  );

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-6 pb-16 flex flex-col gap-6">

        {/* Back link and quick match switcher */}
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <button type="button" onClick={() => setCurrentScreen('matches')} className="fc-navlink -ml-2">
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>arrow_back</span>
            All fixtures
          </button>
          <div className="flex gap-2 overflow-x-auto custom-scroll max-w-full">
            {matches.slice(0, 5).map((m) => {
              const isCurrent = m.id === match.id;
              const isUnlocked = unlockedMatchIds.includes(m.id) || user.isPro;
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => selectMatchForAnalysis(m)}
                  className={`fc-pill inline-flex items-center gap-1.5 ${isCurrent ? 'on' : ''}`}
                  aria-current={isCurrent ? 'true' : undefined}
                >
                  {!isUnlocked && !isCurrent && (
                    <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 15 }}>
                      {!user.isAuthenticated && unlockedMatchIds.length >= 1 ? 'lock' : 'bolt'}
                    </span>
                  )}
                  {m.home_team} v {m.away_team}
                </button>
              );
            })}
          </div>
        </div>

        {/* Match header */}
        <section className="fc-surface fc-rise rounded-[20px] p-5 sm:p-7 flex flex-col gap-6">
          <div className="flex justify-between items-center gap-3 flex-wrap">
            <span className="text-[13px] font-medium text-muted">
              {[match.competition, match.venue].filter(Boolean).join(' · ')}
            </span>
            <span className="fc-chip fc-chip-ok">
              <span className="material-symbols-outlined" aria-hidden="true">verified_user</span>
              {loadingDetails ? 'Loading analysis…' : 'Analysis ready'}
            </span>
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-3 sm:gap-5">
            {teamBlock(homeTeam, match.home_logo, 'Home')}
            <div className="flex flex-col items-center gap-1 text-center">
              <span className="fc-label">Kick-off</span>
              <span className="fc-display fc-num text-[15px] sm:text-[18px] font-semibold max-w-[150px]">{formatKickoff(match.match_time)}</span>
            </div>
            {teamBlock(awayTeam, match.away_logo, 'Away')}
          </div>
          <ProbabilityBar home={homeProb} draw={drawProb} away={awayProb} homeLabel={homeTeam} awayLabel={awayTeam} />
        </section>

        <div className="flex flex-wrap gap-6 items-start">
          {/* Main column */}
          <div className="flex-[999_1_560px] min-w-0 flex flex-col gap-6">

            {/* Counsel's read */}
            <section className="fc-surface fc-rise rounded-[20px] p-5 sm:p-6 flex flex-col gap-4" style={{ animationDelay: '0.08s' }}>
              <div className="flex items-center justify-between gap-3 flex-wrap">
                <div className="flex items-center gap-2.5">
                  <CounselBot size={28} />
                  <h1 className="fc-display m-0 text-[20px] font-semibold">Counsel's read</h1>
                </div>
                <button
                  type="button"
                  onClick={handleRegenerateSummary}
                  disabled={regeneratingSummary || loadingDetails}
                  className="fc-btn fc-btn-ghost fc-btn-sm"
                >
                  {regeneratingSummary ? (
                    <BallSpinner size={18} />
                  ) : (
                    <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>refresh</span>
                  )}
                  {regeneratingSummary ? 'Analyzing…' : 'Refresh'}
                </button>
              </div>

              {loadingDetails ? (
                <div className="flex flex-col gap-3 py-2" aria-busy="true">
                  <div className="fc-skeleton h-4 w-full" />
                  <div className="fc-skeleton h-4 w-11/12" />
                  <div className="fc-skeleton h-4 w-4/5" />
                </div>
              ) : (
                <>
                  <p className="m-0 text-[16px] leading-[1.7] whitespace-pre-line max-w-[70ch]">{aiSummary}</p>
                  {narrativeP2 && narrativeP2 !== aiSummary && (
                    <p className="m-0 text-[15px] leading-[1.7] text-muted max-w-[70ch]">{narrativeP2}</p>
                  )}
                </>
              )}

              {aiInsights.length > 0 && (
                <div className="rounded-[12px] bg-raised p-4 flex flex-col gap-2.5">
                  <div className="fc-label">Key findings behind this read</div>
                  <ul className="m-0 p-0 list-none flex flex-col gap-2">
                    {aiInsights.map((insight, idx) => (
                      <li key={idx} className="flex items-start gap-2.5 text-[14px] leading-relaxed">
                        <span className="material-symbols-outlined text-accent mt-0.5" aria-hidden="true" style={{ fontSize: 16 }}>check_circle</span>
                        <span>{insight}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {tags.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {tags.map((tag, idx) => (
                    <span key={idx} className={`fc-chip ${idx === 0 ? 'fc-chip-ok' : 'fc-chip-plain'}`}>{tag}</span>
                  ))}
                </div>
              )}
            </section>

            {/* Key numbers */}
            <section className="grid gap-4 grid-cols-[repeat(auto-fit,minmax(min(100%,220px),1fr))]">
              {statCard(
                'analytics',
                'Historical xG edge',
                <><span className="text-accent">{projXgHome}</span> <span className="text-[16px] font-medium text-muted">vs</span> <span className="text-info">{projXgAway}</span></>,
                pillText('xg') || `${homeTeam} averages ${projXgHome} xG per match against ${awayTeam}'s ${projXgAway}.`,
                0.14
              )}
              {statCard(
                'flag',
                'Corner projection',
                <>~{(homeCorners + awayCorners).toFixed(1)} <span className="text-[14px] font-medium text-muted">total per game</span></>,
                pillText('corner') || `${homeTeam} ${homeCorners.toFixed(1)} vs ${awayTeam} ${awayCorners.toFixed(1)} corners per game.`,
                0.2
              )}
              {statCard(
                'sports',
                'Discipline & tempo',
                <>~{totalFouls} <span className="text-[14px] font-medium text-muted">fouls per game</span></>,
                pillText('foul', 'card') || 'Combined foul rate from both teams\' historical matches.',
                0.26
              )}
            </section>

            {/* 5-Agent Breakdown, Last 5 games, and lineups */}
            <section className="fc-surface fc-rise rounded-[16px] overflow-hidden" style={{ animationDelay: '0.3s' }}>
              {agentReports.length > 0 && (
                <>
                  <button
                    type="button"
                    onClick={() => setShowAgentBreakdown((prev) => !prev)}
                    aria-expanded={showAgentBreakdown}
                    className="w-full min-h-[56px] flex items-center gap-2.5 px-5 bg-transparent border-0 text-ink text-[14px] font-semibold cursor-pointer text-left"
                  >
                    <span className="material-symbols-outlined text-accent" aria-hidden="true" style={{ fontSize: 18 }}>hub</span>
                    <span className="flex-1">5-Agent analytical breakdown</span>
                    <span className="fc-chip fc-chip-plain text-[11px]">5 Sub-Agents</span>
                    <span className={`material-symbols-outlined text-muted fc-chev ${showAgentBreakdown ? 'open' : ''}`} aria-hidden="true">expand_more</span>
                  </button>
                  {showAgentBreakdown && (
                    <div className="fc-reveal px-5 pb-5 flex flex-col gap-3">
                      {agentReports.map((rep) => (
                        <div key={rep.agent_id} className="rounded-[12px] bg-raised p-4 flex flex-col gap-2">
                          <div className="flex items-center justify-between gap-2 flex-wrap">
                            <div className="flex items-center gap-2">
                              <span className={`material-symbols-outlined ${rep.color === 'emerald' ? 'text-accent' : 'text-info'}`} aria-hidden="true" style={{ fontSize: 18 }}>
                                {rep.icon || 'analytics'}
                              </span>
                              <span className="text-[14px] font-semibold">{rep.agent_name}</span>
                              <span className="text-[12px] text-muted hidden sm:inline">· {rep.role}</span>
                            </div>
                            {rep.model && (
                              <span className="fc-num text-[11px] px-2 py-0.5 rounded-full bg-surface text-muted">
                                {rep.model}
                              </span>
                            )}
                          </div>
                          <div className="fc-num text-[13px] font-semibold text-ink">{rep.headline}</div>
                          <ul className="m-0 p-0 list-none flex flex-col gap-1.5 pt-1">
                            {(rep.findings || []).map((f, fIdx) => (
                              <li key={fIdx} className="text-[13px] leading-relaxed text-muted flex items-start gap-2">
                                <span className="text-accent mt-0.5">•</span>
                                <span>{f}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}

              <button
                type="button"
                onClick={() => setShowHistoricalGames((prev) => !prev)}
                aria-expanded={showHistoricalGames}
                className={`w-full min-h-[56px] flex items-center gap-2.5 px-5 bg-transparent border-0 ${agentReports.length > 0 ? 'border-t border-line' : ''} text-ink text-[14px] font-semibold cursor-pointer text-left`}
              >
                <span className="material-symbols-outlined text-muted" aria-hidden="true" style={{ fontSize: 18 }}>history</span>
                <span className="flex-1">Last 5 games</span>
                <span className={`material-symbols-outlined text-muted fc-chev ${showHistoricalGames ? 'open' : ''}`} aria-hidden="true">expand_more</span>
              </button>
              {showHistoricalGames && (
                <div className="fc-reveal px-5 pb-5 grid gap-3 sm:grid-cols-2">
                  {recentList(homeTeam, homeRecent)}
                  {recentList(awayTeam, awayRecent)}
                </div>
              )}

              {hasLineups && (
                <>
                  <button
                    type="button"
                    onClick={() => setShowLineups((prev) => !prev)}
                    aria-expanded={showLineups}
                    className="w-full min-h-[56px] flex items-center gap-2.5 px-5 bg-transparent border-0 border-t border-line text-ink text-[14px] font-semibold cursor-pointer text-left"
                  >
                    <span className="material-symbols-outlined text-muted" aria-hidden="true" style={{ fontSize: 18 }}>groups</span>
                    <span className="flex-1">Projected starting XI</span>
                    <span className={`material-symbols-outlined text-muted fc-chev ${showLineups ? 'open' : ''}`} aria-hidden="true">expand_more</span>
                  </button>
                  {showLineups && (
                    <div className="fc-reveal px-5 pb-5 grid gap-3 sm:grid-cols-2">
                      {lineupList(homeTeam, match.home_formation || '', lineups.home, 'text-accent')}
                      {lineupList(awayTeam, match.away_formation || '', lineups.away, 'text-info')}
                    </div>
                  )}
                </>
              )}
            </section>
          </div>

          {/* Side column: historical comparison & Dixon-Coles Scoreline Matrix */}
          <aside className="flex-[1_1_320px] min-w-0 flex flex-col gap-6">
            <section className="fc-surface fc-rise rounded-[20px] p-5 sm:p-6 flex flex-col gap-5" style={{ animationDelay: '0.12s' }}>
              <div className="flex items-center justify-between gap-3">
                <span className="inline-flex items-center gap-2 text-[14px] font-semibold min-w-0">
                  <TeamCrest name={homeTeam} logo={match.home_logo} size={24} />
                  <span className="truncate">{homeTeam}</span>
                </span>
                <span className="inline-flex items-center gap-2 text-[14px] font-semibold min-w-0">
                  <span className="truncate">{awayTeam}</span>
                  <TeamCrest name={awayTeam} logo={match.away_logo} size={24} />
                </span>
              </div>
              <div className="flex flex-col gap-4">
                {comparisonStats.map((row, idx) => (
                  <div key={idx} className="flex flex-col gap-1.5">
                    <div className="flex justify-between items-baseline gap-2 text-[13px]">
                      <span className="fc-num font-bold text-accent">{row.home}</span>
                      <span className="text-muted text-center">{row.label}</span>
                      <span className="fc-num font-bold text-info">{row.away}</span>
                    </div>
                    <div className="fc-track">
                      <div className="fc-grow rounded-full bg-accent" style={{ width: `${row.homePct}%` }} />
                      <div className="fc-grow rounded-full bg-info" style={{ width: `${row.awayPct}%`, transformOrigin: 'right' }} />
                    </div>
                  </div>
                ))}
              </div>
              <p className="m-0 text-[12px] leading-relaxed text-muted">
                Averages from {historyGames} historical matches of both teams.
              </p>
            </section>

            {forecastMetrics && (
              <section className="fc-surface fc-rise rounded-[20px] p-5 sm:p-6 flex flex-col gap-4" style={{ animationDelay: '0.18s' }}>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="material-symbols-outlined text-accent" aria-hidden="true" style={{ fontSize: 18 }}>functions</span>
                    <span className="text-[15px] font-semibold">Scoreline & goal model</span>
                  </div>
                  <span className="fc-num text-[12px] text-muted">
                    Confidence {forecastMetrics.confidence_index}/100
                  </span>
                </div>

                {forecastMetrics.top_scorelines && forecastMetrics.top_scorelines.length > 0 && (
                  <div className="flex flex-col gap-2">
                    <span className="fc-label">Most likely exact scorelines (Dixon–Coles)</span>
                    <div className="grid grid-cols-5 gap-1.5">
                      {forecastMetrics.top_scorelines.slice(0, 5).map((sc, idx) => (
                        <div key={idx} className="rounded-[10px] bg-raised p-2 flex flex-col items-center gap-0.5 text-center">
                          <span className="fc-num text-[14px] font-bold text-ink">{sc.score}</span>
                          <span className="fc-num text-[11px] text-accent">{sc.probability}%</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2.5">
                  <div className="rounded-[12px] bg-raised p-3 flex flex-col gap-1">
                    <span className="text-[12px] text-muted">2+ Total Goals</span>
                    <span className="fc-num text-[18px] font-bold text-accent">{forecastMetrics.prob_2plus_goals}%</span>
                  </div>
                  <div className="rounded-[12px] bg-raised p-3 flex flex-col gap-1">
                    <span className="text-[12px] text-muted">3+ Total Goals</span>
                    <span className="fc-num text-[18px] font-bold text-ink">{forecastMetrics.prob_3plus_goals}%</span>
                  </div>
                  <div className="rounded-[12px] bg-raised p-3 flex flex-col gap-1">
                    <span className="text-[12px] text-muted">Both Teams Score</span>
                    <span className="fc-num text-[18px] font-bold text-info">{forecastMetrics.prob_both_teams_score}%</span>
                  </div>
                  <div className="rounded-[12px] bg-raised p-3 flex flex-col gap-1">
                    <span className="text-[12px] text-muted">Pi-Rating Edge</span>
                    <span className="fc-num text-[18px] font-bold text-ink">
                      {forecastMetrics.pi_ratings?.differential >= 0 ? `+${forecastMetrics.pi_ratings?.differential}` : forecastMetrics.pi_ratings?.differential}
                    </span>
                  </div>
                </div>

                <div className="flex justify-between items-center text-[12px] text-muted pt-1 border-t border-line">
                  <span>Clean Sheet: {homeTeam} <strong className="fc-num text-ink">{forecastMetrics.home_clean_sheet_prob}%</strong></span>
                  <span>{awayTeam} <strong className="fc-num text-ink">{forecastMetrics.away_clean_sheet_prob}%</strong></span>
                </div>
              </section>
            )}
          </aside>
        </div>

        {/* Ask about this match */}
        <section className="fc-surface fc-rise rounded-[20px] p-5 sm:p-6 flex flex-col gap-5" style={{ animationDelay: '0.2s' }}>
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="flex items-center gap-3 min-w-0">
              <span className="w-10 h-10 rounded-[12px] bg-accent-soft inline-flex items-center justify-center shrink-0">
                <CounselBot size={24} />
              </span>
              <div className="min-w-0">
                <h2 className="fc-display m-0 text-[18px] font-semibold">Ask about this match</h2>
                <p className="m-0 text-[13px] text-muted">Answers come from both teams' historical match data.</p>
              </div>
            </div>
            <a href={TELEGRAM_BOT_URL} target="_blank" rel="noopener noreferrer" className="fc-btn fc-btn-ghost fc-btn-sm">
              <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>send</span>
              Telegram bot
            </a>
          </div>

          {/* Conversation */}
          <div role="log" aria-live="polite" className="flex flex-col gap-5 max-h-[560px] overflow-y-auto custom-scroll">
            {chatMessages.map((item) => (
              <div key={item.id} className="fc-msg flex flex-col gap-3">
                {!item.isWelcome && (
                  <div className="self-end max-w-[85%] px-4 py-3 rounded-[16px_16px_4px_16px] bg-raised text-[15px] leading-relaxed">
                    {item.query}
                  </div>
                )}

                <div className="flex gap-3 items-start">
                  <span className="w-8 h-8 rounded-[10px] bg-accent-soft inline-flex items-center justify-center shrink-0">
                    <CounselBot size={22} />
                  </span>
                  <div className="min-w-0 flex-1 flex flex-col gap-3">
                    <p className="m-0 text-[15px] leading-[1.7]">{item.narrative}</p>
                    {item.detail && <p className="m-0 text-[14px] leading-relaxed text-muted">{item.detail}</p>}

                    {item.chartData && item.chartData.length > 0 && (
                      <div className="rounded-[12px] bg-raised p-4 flex flex-col gap-2.5">
                        <div className="fc-label">{item.metric_label || 'Match data'}</div>
                        {item.chartData.map((row, rIdx) => (
                          <div key={rIdx} className="flex items-center gap-3 text-[13px]">
                            <span className="w-[130px] shrink-0 truncate text-muted" title={row.team}>{row.team}</span>
                            <div className="flex-1 h-2 rounded-full bg-surface overflow-hidden">
                              <div className={`fc-grow h-full rounded-full ${row.color === 'emerald' ? 'bg-accent' : 'bg-info'}`} style={{ width: `${row.percent}%` }} />
                            </div>
                            <span className="fc-num font-bold w-10 text-right shrink-0">
                              {typeof row.value === 'number' ? row.value.toFixed(1) : row.value}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    {item.reasoning && (
                      <div className="flex flex-col gap-2">
                        <button
                          type="button"
                          onClick={() => toggleSql(item.id)}
                          aria-expanded={!!expandedSqlIds[item.id]}
                          className="self-start max-w-full inline-flex items-center gap-2 min-h-[36px] px-3 rounded-[10px] border border-line bg-transparent text-muted text-[13px] cursor-pointer hover:bg-raised transition-colors"
                        >
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 16 }}>terminal</span>
                          <span className="truncate">{item.reasoning}</span>
                          <span className={`material-symbols-outlined fc-chev ${expandedSqlIds[item.id] ? 'open' : ''}`} aria-hidden="true" style={{ fontSize: 18 }}>expand_more</span>
                        </button>
                        {expandedSqlIds[item.id] && item.sql && <pre className="fc-code fc-reveal m-0">{item.sql}</pre>}
                      </div>
                    )}

                    {item.followUps && item.followUps.length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {item.followUps.map((chip, idx) => (
                          <button key={idx} type="button" disabled={isQueryingChat} onClick={() => handleSendChat(chip)} className="fc-pill" style={{ whiteSpace: 'normal', height: 'auto', minHeight: 36, padding: '6px 14px', textAlign: 'left' }}>
                            {chip}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            ))}

            {isQueryingChat && (
              <div className="fc-msg flex gap-3 items-center text-accent">
                <BallSpinner size={32} />
                <span aria-label="Counsel is typing" className="flex gap-[5px]">
                  <span className="fc-dot" /><span className="fc-dot" /><span className="fc-dot" />
                </span>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {/* Suggested questions and input */}
          <div className="flex flex-col gap-3 pt-4 border-t border-line">
            <div className="flex flex-wrap gap-2">
              {quickMatchPrompts.map((p, idx) => (
                <button key={idx} type="button" disabled={isQueryingChat} onClick={() => handleSendChat(p)} className="fc-pill" style={{ whiteSpace: 'normal', height: 'auto', minHeight: 36, padding: '6px 14px', textAlign: 'left' }}>
                  {p}
                </button>
              ))}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSendChat();
              }}
              className="fc-compose fc-surface rounded-[16px] pl-[18px] pr-2 py-2 flex items-center gap-2.5"
            >
              <label htmlFor="match-chat" className="sr-only">Your question about this match</label>
              <input
                id="match-chat"
                type="text"
                value={chatInput}
                disabled={isQueryingChat}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder="Ask about form, corners, fouls, xG…"
                autoComplete="off"
                className="flex-1 min-w-0 h-11 border-0 outline-none bg-transparent text-ink text-[16px] placeholder:text-muted"
              />
              <button
                type="submit"
                disabled={!chatInput.trim() || isQueryingChat}
                className="fc-btn fc-btn-primary"
                style={{ width: 44, padding: 0 }}
                aria-label="Send question"
              >
                <span className="material-symbols-outlined" aria-hidden="true">send</span>
              </button>
            </form>
          </div>
        </section>
      </div>
    </div>
  );
}
