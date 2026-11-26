import React, { useState } from 'react';
import { useApp } from '../context/AppContext';
import { fetchMatches, syncUpcomingFixtures } from '../services/api';
import MarqueeHeroCard from '../components/MarqueeHeroCard';
import MinimalFixtureCard from '../components/MinimalFixtureCard';
import { BallSpinner } from '../components/Brand';

const LEAGUES = [
  'All',
  'Premier League',
  'LaLiga',
  'Serie A',
  'Bundesliga',
  'Ligue 1',
  'Champions League',
  'Europa League'
];

const sameLeague = (a = '', b = '') =>
  a.toLowerCase().replace(/\s+/g, '') === b.toLowerCase().replace(/\s+/g, '');

const isMidweek = (m) => {
  try {
    const clean = (m.match_time || '').split('T')[0].split(' ')[0];
    const day = new Date(clean).getUTCDay();
    return day === 2 || day === 3 || day === 4;
  } catch {
    return false;
  }
};

export default function UpcomingMatchesScreen() {
  const {
    matches,
    setMatches,
    curatedData,
    setCuratedData,
    loadingMatches,
    dbStats,
    user,
    unlockedMatchIds,
    selectMatchForAnalysis,
    setCurrentScreen
  } = useApp();

  const [feedMode, setFeedMode] = useState('curated'); // 'curated' | 'all'
  const [selectedLeague, setSelectedLeague] = useState('All');
  const [curatedTab, setCuratedTab] = useState('All'); // 'All' | 'Midweek' | 'Weekend'
  const [refreshing, setRefreshing] = useState(false);

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await syncUpcomingFixtures();
      const res = await fetchMatches();
      if (res && res.data) {
        const raw = res.data;
        const allList = Array.isArray(raw) ? raw : (raw.all_fixtures || []);
        const curated = Array.isArray(raw)
          ? { hero_match: raw[0] || null, midweek: [], weekend: [], all_fixtures: raw }
          : raw;
        setMatches(allList);
        setCuratedData(curated);
      }
    } catch (err) {
      console.error('Refresh error:', err);
    } finally {
      setRefreshing(false);
    }
  };

  const filterByLeague = (list = []) =>
    selectedLeague === 'All' ? list : list.filter((m) => sameLeague(m.competition, selectedLeague));

  // What the chip and call-to-action on each card say, based on the visitor's access (Strict Sign-In Gate).
  const getMatchAccessMeta = (match) => {
    const matchId = String(match.id);
    if (!user.isAuthenticated) {
      return { chip: 'fc-chip-plain', icon: 'lock', label: 'Sign in to analyze', cta: 'Sign in (free)' };
    }
    if (unlockedMatchIds.includes(matchId)) {
      return { chip: 'fc-chip-ok', icon: 'lock_open', label: 'Unlocked today', cta: 'Open analysis' };
    }
    if (user.isPro) {
      return { chip: 'fc-chip-pro', icon: 'workspace_premium', label: 'Pro', cta: 'Run AI Agents' };
    }
    const total = 3;
    if (unlockedMatchIds.length < total) {
      const remaining = total - unlockedMatchIds.length;
      return { chip: 'fc-chip-info', icon: 'ball', label: `${remaining} of ${total} left today`, cta: 'Run AI Agents' };
    }
    return { chip: 'fc-chip-pro', icon: 'workspace_premium', label: 'Daily limit reached', cta: 'Pro · $7/mo' };
  };

  // Featured match
  const rawHero = curatedData?.hero_match || (matches.length > 0 ? matches[0] : null);
  const heroMatch =
    rawHero && (selectedLeague === 'All' || sameLeague(rawHero.competition, selectedLeague)) ? rawHero : null;

  // Midweek (Tue–Thu) and weekend groups, without the featured match
  const rawMidweek = curatedData?.midweek || matches.filter(isMidweek);
  const rawWeekend = curatedData?.weekend || matches.filter((m) => !isMidweek(m));
  const midweekFixtures = filterByLeague(rawMidweek).filter((m) => m.id !== heroMatch?.id);
  const weekendFixtures = filterByLeague(rawWeekend).filter((m) => m.id !== heroMatch?.id);
  const allFilteredFixtures = filterByLeague(matches);

  const showMidweek = curatedTab === 'All' || curatedTab === 'Midweek';
  const showWeekend = curatedTab === 'All' || curatedTab === 'Weekend';

  // Free-analysis allowance
  const freeTotal = 3;
  const freeUsed = user.isAuthenticated ? Math.min(unlockedMatchIds.length, freeTotal) : 0;
  const historyCount = dbStats.metrics?.matches;

  const grid = (list) => (
    <div className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(min(100%,300px),1fr))]">
      {list.map((match, i) => (
        <MinimalFixtureCard
          key={match.id}
          match={match}
          accessMeta={getMatchAccessMeta(match)}
          onSelectMatch={selectMatchForAnalysis}
          delay={Math.min(i, 8) * 0.05}
        />
      ))}
    </div>
  );

  const sectionTitle = (title, sub) => (
    <div className="flex items-baseline gap-3">
      <h2 className="fc-display m-0 text-[22px] font-semibold">{title}</h2>
      <span className="fc-num text-[14px] text-muted">{sub}</span>
    </div>
  );

  const emptyNote = (text) => (
    <div className="fc-surface rounded-[16px] p-7 text-center text-[14px] text-muted">{text}</div>
  );

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 pt-8 sm:pt-10 pb-16 flex flex-col gap-7">

        {/* Page heading */}
        <section className="fc-rise flex items-end justify-between gap-6 flex-wrap">
          <div className="flex flex-col gap-2.5">
            <div className="flex items-center gap-2 text-[13px] font-medium text-muted">
              <span className="fc-live" />
              {historyCount
                ? `Built on ${Number(historyCount).toLocaleString()} historical matches`
                : 'Live upcoming fixtures'}
            </div>
            <h1 className="fc-display m-0 text-[32px] sm:text-[44px] leading-[1.05] font-bold">This week's fixtures</h1>
            <p className="m-0 text-[16px] leading-relaxed text-muted max-w-[560px]">
              Pick a match to get an AI tactical read built on historical data. Three free analyses every day once you sign in.
            </p>
          </div>
          <button type="button" className="fc-btn fc-btn-ghost" onClick={handleRefresh} aria-busy={refreshing}>
            {refreshing ? (
              <BallSpinner size={20} />
            ) : (
              <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>sync</span>
            )}
            {refreshing ? 'Syncing…' : 'Refresh'}
          </button>
        </section>

        {/* View switches and league filter */}
        <section className="fc-rise flex flex-col gap-3" style={{ animationDelay: '0.06s' }}>
          <div className="flex items-center justify-between gap-3 flex-wrap">
            <div className="fc-seg-wrap" role="group" aria-label="Fixture list">
              <button type="button" className={`fc-seg ${feedMode === 'curated' ? 'on' : ''}`} aria-pressed={feedMode === 'curated'} onClick={() => setFeedMode('curated')}>
                <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>stars</span>
                Top picks
              </button>
              <button type="button" className={`fc-seg ${feedMode === 'all' ? 'on' : ''}`} aria-pressed={feedMode === 'all'} onClick={() => setFeedMode('all')}>
                <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>view_agenda</span>
                All fixtures <span className="fc-num text-muted">{matches.length}</span>
              </button>
            </div>

            {feedMode === 'curated' && (
              <div className="fc-seg-wrap" role="group" aria-label="Part of the week">
                {['All', 'Midweek', 'Weekend'].map((tab) => (
                  <button key={tab} type="button" className={`fc-seg ${curatedTab === tab ? 'on' : ''}`} aria-pressed={curatedTab === tab} onClick={() => setCuratedTab(tab)}>
                    {tab}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div role="group" aria-label="Filter by league" className="flex gap-2 overflow-x-auto custom-scroll -mx-4 px-4 sm:mx-0 sm:px-0 sm:flex-wrap">
            {LEAGUES.map((league) => (
              <button
                key={league}
                type="button"
                className={`fc-pill ${selectedLeague === league ? 'on' : ''}`}
                aria-pressed={selectedLeague === league}
                onClick={() => setSelectedLeague(league)}
              >
                {league}
              </button>
            ))}
          </div>
        </section>

        {/* Loading */}
        {loadingMatches && matches.length === 0 && (
          <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading fixtures">
            <div className="fc-skeleton h-[240px] rounded-[20px]" />
            <div className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(min(100%,300px),1fr))]">
              {[1, 2, 3].map((n) => <div key={n} className="fc-skeleton h-[200px]" />)}
            </div>
          </div>
        )}

        {/* Nothing loaded at all */}
        {!loadingMatches && matches.length === 0 && (
          <div className="fc-surface rounded-[20px] p-10 flex flex-col items-center text-center gap-4">
            <span className="material-symbols-outlined text-muted" aria-hidden="true" style={{ fontSize: 44 }}>sports_soccer</span>
            <h2 className="fc-display m-0 text-[20px] font-semibold">No fixtures yet</h2>
            <p className="m-0 text-[14px] leading-relaxed text-muted max-w-[420px]">
              We couldn't load upcoming games. Check that the backend server is running, then sync again.
            </p>
            <button type="button" className="fc-btn fc-btn-primary" onClick={handleRefresh}>
              {refreshing && <BallSpinner size={20} />}
              Sync fixtures
            </button>
          </div>
        )}

        {/* Top picks */}
        {feedMode === 'curated' && !loadingMatches && matches.length > 0 && (
          <>
            {heroMatch && <MarqueeHeroCard match={heroMatch} onSelectMatch={selectMatchForAnalysis} />}

            {/* Free-analysis allowance */}
            <section className="fc-surface fc-rise rounded-[16px] px-5 py-[18px] flex items-center gap-4 flex-wrap" style={{ animationDelay: '0.12s' }}>
              <span className={`w-10 h-10 rounded-[12px] inline-flex items-center justify-center ${user.isPro ? 'bg-pro-soft text-pro' : 'bg-info-soft text-info'}`}>
                <span className="material-symbols-outlined" aria-hidden="true">{user.isPro ? 'workspace_premium' : user.isAuthenticated ? 'bolt' : 'lock_open'}</span>
              </span>
              <div className="flex-[1_1_260px] flex flex-col gap-2 min-w-0">
                <div className="flex justify-between gap-3 text-[14px]">
                  <span className="font-semibold">
                    {user.isPro
                      ? 'Pro Tactician ($7/month)'
                      : user.isAuthenticated
                        ? 'Daily free AI match analyses'
                        : 'Sign in to unlock AI Match Agents'}
                  </span>
                  <span className="fc-num text-muted">
                    {user.isPro
                      ? 'Unlimited analyses'
                      : user.isAuthenticated
                        ? `${freeUsed} of ${freeTotal} used today`
                        : '3 free matches/day'}
                  </span>
                </div>
                {!user.isPro && user.isAuthenticated && (
                  <div className="h-1.5 rounded-full bg-raised overflow-hidden">
                    <div className="fc-grow h-full rounded-full bg-info" style={{ width: `${(freeUsed / freeTotal) * 100}%` }} />
                  </div>
                )}
              </div>
              {!user.isPro && (
                user.isAuthenticated ? (
                  <button type="button" className="fc-btn fc-btn-ghost" onClick={() => setCurrentScreen('pro')}>Unlimited · $7/mo</button>
                ) : (
                  <button type="button" className="fc-btn fc-btn-primary" onClick={() => setCurrentScreen('signin')}>Sign in / Create account</button>
                )
              )}
            </section>

            {showMidweek && midweekFixtures.length > 0 && (
              <section className="flex flex-col gap-4">
                {sectionTitle('Midweek', `Tue – Thu · ${midweekFixtures.length} ${midweekFixtures.length === 1 ? 'match' : 'matches'}`)}
                {grid(midweekFixtures)}
              </section>
            )}

            {showWeekend && weekendFixtures.length > 0 && (
              <section className="flex flex-col gap-4">
                {sectionTitle('Weekend', `Fri – Mon · ${weekendFixtures.length} ${weekendFixtures.length === 1 ? 'match' : 'matches'}`)}
                {grid(weekendFixtures)}
              </section>
            )}

            {!heroMatch && midweekFixtures.length === 0 && weekendFixtures.length === 0 &&
              emptyNote(`No top picks for ${selectedLeague}. Try another league or switch to All fixtures.`)}
          </>
        )}

        {/* All fixtures */}
        {feedMode === 'all' && !loadingMatches && matches.length > 0 && (
          <section className="flex flex-col gap-4">
            {sectionTitle('All fixtures', `${allFilteredFixtures.length} upcoming`)}
            {allFilteredFixtures.length > 0
              ? grid(allFilteredFixtures)
              : emptyNote(`No upcoming fixtures for ${selectedLeague}.`)}
          </section>
        )}
      </div>
    </div>
  );
}
