import React, { useState, useRef, useEffect } from 'react';
import { useApp } from '../context/AppContext';
import { sendAgentQuery } from '../services/api';
import { CounselBot, BallSpinner, formatKickoff } from '../components/Brand';

const COVERAGE = [
  { team: 'Premier League', value: 380, percent: 90 },
  { team: 'LaLiga', value: 380, percent: 90 },
  { team: 'Serie A', value: 380, percent: 90 },
  { team: 'Bundesliga', value: 306, percent: 75 },
  { team: 'Champions League', value: 125, percent: 35 },
  { team: 'Europa League', value: 125, percent: 35 },
];

const QUICK_PROMPTS = [
  'When Osasuna plays at home, show average corners',
  'Show Real Madrid last 5 matches xG',
  'Which teams have high foul averages?',
  'Show top teams with low opponent corners',
  'Compare Bayern Munich vs FC Cologne historical xG',
  'List highest rated midfielders in Serie A'
];

export default function AskCounselScreen() {
  const { setCurrentScreen, activeMatch, dbStats, user, handleAuthRequired } = useApp();
  const [showSchema, setShowSchema] = useState(false);
  const [inputValue, setInputValue] = useState('');
  const [isQuerying, setIsQuerying] = useState(false);
  const [expandedSqlIds, setExpandedSqlIds] = useState({});
  const messagesEndRef = useRef(null);

  useEffect(() => {
    if (!user.isAuthenticated) {
      handleAuthRequired('ask');
    }
  }, [user.isAuthenticated, handleAuthRequired]);

  const matchCount = dbStats.metrics?.matches || 1636;
  const playerCount = dbStats.metrics?.players || 5352;

  const [chatHistory, setChatHistory] = useState([
    {
      id: 'welcome',
      isWelcome: true,
      narrative: 'Ask me anything about team and player history: expected goals (xG), corners, fouls, cards or player ratings.',
      detail: `I search ${Number(matchCount).toLocaleString()}+ matches and ${Number(playerCount).toLocaleString()}+ player profiles across Europe's top leagues.`,
      followUps: QUICK_PROMPTS.slice(0, 4)
    }
  ]);

  useEffect(() => {
    // Skip the first paint so opening the screen doesn't jump to the bottom
    if (chatHistory.length > 1 || isQuerying) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [chatHistory, isQuerying]);

  const handleSend = async (text) => {
    const q = text || inputValue;
    if (!q.trim() || isQuerying) return;

    const matchName = activeMatch ? `${activeMatch.home_team} vs ${activeMatch.away_team}` : '';
    setInputValue('');
    setIsQuerying(true);

    try {
      const result = await sendAgentQuery(q, matchName);
      if (!result.ok && result.code === 'AUTH_REQUIRED') {
        handleAuthRequired('ask');
        return;
      }
      if (result.data) {
        setChatHistory(prev => [...prev, result.data]);
      }
    } catch (e) {
      console.error('Chat query error:', e);
    } finally {
      setIsQuerying(false);
    }
  };

  const toggleSql = (id) => {
    setExpandedSqlIds(prev => ({ ...prev, [id]: !prev[id] }));
  };

  const promptStyle = { whiteSpace: 'normal', height: 'auto', minHeight: 36, padding: '6px 14px', textAlign: 'left' };

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-7 pb-10 flex flex-wrap gap-6 items-start">

        {/* Conversation column */}
        <div className="flex-[999_1_560px] min-w-0 flex flex-col gap-5">

          {/* Which match the chat is about */}
          <div className="fc-surface fc-rise rounded-[14px] px-4 py-3 flex items-center gap-3 flex-wrap">
            <span className="material-symbols-outlined text-accent" aria-hidden="true" style={{ fontSize: 18 }}>my_location</span>
            {activeMatch ? (
              <>
                <span className="text-[14px] text-muted">Talking about</span>
                <span className="text-[14px] font-semibold">
                  {activeMatch.home_team} vs {activeMatch.away_team}
                  <span className="font-normal text-muted fc-num"> · {formatKickoff(activeMatch.match_time)}</span>
                </span>
              </>
            ) : (
              <span className="text-[14px] text-muted">No match selected: questions cover every league</span>
            )}
            <button
              type="button"
              onClick={() => setCurrentScreen('matches')}
              className="ml-auto bg-transparent border-0 p-0 cursor-pointer text-[14px] font-medium text-accent hover:underline"
            >
              {activeMatch ? 'Change match' : 'Pick a match'}
            </button>
          </div>

          {/* Messages */}
          <div role="log" aria-live="polite" className="flex flex-col gap-5 py-1">
            {chatHistory.map((item, index) => {
              const id = item.id || index;
              return (
                <div key={id} className="fc-msg flex flex-col gap-3">
                  {!item.isWelcome && (
                    <div className="self-end max-w-[85%] px-4 py-3 rounded-[16px_16px_4px_16px] bg-raised text-[16px] leading-relaxed">
                      {item.query}
                    </div>
                  )}

                  <div className="flex gap-3 items-start">
                    <span className="w-8 h-8 rounded-[10px] bg-accent-soft inline-flex items-center justify-center shrink-0">
                      <CounselBot size={24} />
                    </span>
                    <div className="min-w-0 flex-1 flex flex-col gap-3 pt-0.5">
                      <p className="m-0 text-[16px] leading-[1.7]">{item.narrative}</p>
                      {item.detail && <p className="m-0 text-[14px] leading-relaxed text-muted">{item.detail}</p>}

                      {item.chartData && item.chartData.length > 0 && !item.isWelcome && (
                        <div className="fc-surface rounded-[12px] p-4 flex flex-col gap-2.5">
                          <div className="fc-label">{item.metric_label || 'Query results'}</div>
                          {item.chartData.map((row, rIdx) => (
                            <div key={rIdx} className="flex items-center gap-3 text-[13px]">
                              <span className="w-[140px] shrink-0 truncate text-muted" title={row.team}>{row.team}</span>
                              <div className="flex-1 h-2 rounded-full bg-raised overflow-hidden">
                                <div className={`fc-grow h-full rounded-full ${row.color === 'emerald' ? 'bg-accent' : 'bg-info'}`} style={{ width: `${row.percent}%` }} />
                              </div>
                              <span className="fc-num font-bold w-10 text-right shrink-0">
                                {typeof row.value === 'number' ? row.value.toFixed(1) : row.value}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      {item.reasoning && !item.isWelcome && (
                        <div className="flex flex-col gap-2">
                          <button
                            type="button"
                            onClick={() => toggleSql(id)}
                            aria-expanded={!!expandedSqlIds[id]}
                            className="self-start max-w-full inline-flex items-center gap-2 min-h-[36px] px-3 rounded-[10px] border border-line bg-transparent text-muted text-[13px] cursor-pointer hover:bg-raised transition-colors"
                          >
                            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 16 }}>terminal</span>
                            <span className="truncate">{item.reasoning}</span>
                            <span className={`material-symbols-outlined fc-chev ${expandedSqlIds[id] ? 'open' : ''}`} aria-hidden="true" style={{ fontSize: 18 }}>expand_more</span>
                          </button>
                          {expandedSqlIds[id] && item.sql && <pre className="fc-code fc-reveal m-0">{item.sql}</pre>}
                        </div>
                      )}

                      {item.followUps && item.followUps.length > 0 && (
                        <div className="flex flex-wrap gap-2">
                          {item.followUps.map((chip, idx) => (
                            <button key={idx} type="button" disabled={isQuerying} onClick={() => handleSend(chip)} className="fc-pill" style={promptStyle}>
                              {chip}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}

            {isQuerying && (
              <div className="fc-msg flex gap-3 items-center text-accent">
                <BallSpinner size={32} />
                <span aria-label="Counsel is typing" className="flex gap-[5px]">
                  <span className="fc-dot" /><span className="fc-dot" /><span className="fc-dot" />
                </span>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* Suggestions and composer, kept in reach at the bottom */}
          <div className="sticky bottom-0 bg-canvas pt-3 pb-2 flex flex-col gap-3 transition-colors duration-300">
            {!isQuerying && (
              <div className="flex gap-2 overflow-x-auto custom-scroll sm:flex-wrap">
                {QUICK_PROMPTS.map((p, idx) => (
                  <button key={idx} type="button" onClick={() => handleSend(p)} className="fc-pill">
                    {p}
                  </button>
                ))}
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSend();
              }}
              className="fc-compose fc-surface rounded-[16px] pl-[18px] pr-2 py-2 flex items-center gap-2.5"
            >
              <label htmlFor="ask-counsel" className="sr-only">Your question</label>
              <input
                id="ask-counsel"
                type="text"
                value={inputValue}
                disabled={isQuerying}
                onChange={(e) => setInputValue(e.target.value)}
                placeholder="Ask about form, corners, fouls, xG…"
                autoComplete="off"
                className="flex-1 min-w-0 h-11 border-0 outline-none bg-transparent text-ink text-[16px] placeholder:text-muted"
              />
              <button
                type="submit"
                disabled={!inputValue.trim() || isQuerying}
                className="fc-btn fc-btn-primary"
                style={{ width: 44, padding: 0 }}
                aria-label="Send question"
              >
                <span className="material-symbols-outlined" aria-hidden="true">send</span>
              </button>
            </form>
            <p className="m-0 text-center text-[12px] text-muted">
              Answers are built from historical match data and may not reflect late team news.
            </p>
          </div>
        </div>

        {/* Side column: what data is behind the answers */}
        <aside className="flex-[1_1_300px] min-w-0 lg:sticky lg:top-7">
          <section className="fc-surface fc-rise rounded-[20px] p-5 sm:p-6 flex flex-col gap-5" style={{ animationDelay: '0.1s' }}>
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-accent" aria-hidden="true">query_stats</span>
                <h2 className="fc-display m-0 text-[18px] font-semibold">Data coverage</h2>
              </div>
              <span className="fc-chip fc-chip-ok"><span className="fc-live" style={{ width: 6, height: 6 }} />Live</span>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="rounded-[12px] bg-raised p-3.5">
                <div className="fc-display fc-num text-[24px] font-bold">{Number(matchCount).toLocaleString()}</div>
                <div className="text-[13px] text-muted">Matches</div>
              </div>
              <div className="rounded-[12px] bg-raised p-3.5">
                <div className="fc-display fc-num text-[24px] font-bold">{Number(playerCount).toLocaleString()}</div>
                <div className="text-[13px] text-muted">Players</div>
              </div>
            </div>

            <div className="flex flex-col gap-3.5">
              {COVERAGE.map((row) => (
                <div key={row.team} className="flex flex-col gap-1.5">
                  <div className="flex justify-between gap-3 text-[13px]">
                    <span className="font-medium">{row.team}</span>
                    <span className="fc-num text-muted">{row.value} matches</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-raised overflow-hidden">
                    <div className="fc-grow h-full rounded-full bg-accent" style={{ width: `${row.percent}%` }} />
                  </div>
                </div>
              ))}
            </div>

            <div className="flex flex-col gap-2 pt-1 border-t border-line">
              <button
                type="button"
                onClick={() => setShowSchema((prev) => !prev)}
                aria-expanded={showSchema}
                className="w-full min-h-[44px] flex items-center gap-2 bg-transparent border-0 p-0 text-ink text-[14px] font-semibold cursor-pointer text-left"
              >
                <span className="material-symbols-outlined text-muted" aria-hidden="true" style={{ fontSize: 18 }}>terminal</span>
                <span className="flex-1">What the counsel can query</span>
                <span className={`material-symbols-outlined text-muted fc-chev ${showSchema ? 'open' : ''}`} aria-hidden="true">expand_more</span>
              </button>
              {showSchema && (
                <pre className="fc-code fc-reveal m-0">TABLE match_stats (match_id, competition, match_time, home_team, away_team, home_score, away_score, xg_home, xg_away, corners_home, corners_away, fouls_home, fouls_away, possession_home, possession_away, ...);</pre>
              )}
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
