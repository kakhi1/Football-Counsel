import React from 'react';
import { useApp } from '../context/AppContext';
import { useTheme } from '../context/ThemeContext';
import ThemeSelector from './ThemeSelector';
import StatBallLogo from './StatBallLogo';

export default function Sidebar() {
  const {
    currentScreen,
    setCurrentScreen,
    matches,
    quota,
    user,
    unlockedMatchIds,
    selectMatchForAnalysis
  } = useApp();
  const { isDark, toggleTheme } = useTheme();

  const quotaPct = user.isPro
    ? 100
    : Math.min(100, Math.round((quota.used / Math.max(1, quota.total)) * 100));

  return (
    <aside className="hidden md:flex flex-col shrink-0 h-screen bg-[#F1F5F9] dark:bg-[#0E1420] border-r border-[#E2E8F0] dark:border-[#1E293B] w-[72px] lg:w-64 transition-all duration-200 z-30 justify-between select-none sticky top-0 font-sans">
      {/* Top Group */}
      <div className="flex flex-col p-3 lg:p-4 gap-5">
        {/* Brand Wordmark / Stat-Ball */}
        <div 
          onClick={() => setCurrentScreen('matches')}
          className="flex items-center gap-3 px-1 py-1 cursor-pointer group"
          title="Football Counsel"
        >
          <StatBallLogo size={24} />
          <span className="hidden lg:inline-block text-base font-bold font-display text-slate-900 dark:text-slate-50 tracking-tight whitespace-nowrap group-hover:text-emerald-600 dark:group-hover:text-emerald-400 transition-colors">
            Football Counsel
          </span>
        </div>

        {/* Navigation Section */}
        <nav className="flex flex-col gap-1.5">
          <div className="hidden lg:flex items-center justify-between px-2 mb-1">
            <span className="text-[10px] uppercase font-mono tracking-wider font-semibold text-slate-500 dark:text-slate-400">
              Match Flow
            </span>
            <span className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 tabular-nums">
              LIVE
            </span>
          </div>

          {/* 1. Next Games Hub */}
          <button
            onClick={() => setCurrentScreen('matches')}
            title="1. Matchday Home"
            className={`w-full flex items-center justify-between py-2 text-sm transition-all duration-150 ${
              currentScreen === 'matches'
                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold border-l-4 border-l-emerald-600 dark:border-l-emerald-400 pl-2 pr-3 rounded-r-lg shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-50 hover:bg-slate-200/50 dark:hover:bg-slate-800/50 font-medium px-3 rounded-lg'
            }`}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span className={`material-symbols-outlined text-[19px] shrink-0 ${
                currentScreen === 'matches' ? 'text-emerald-600 dark:text-emerald-400' : ''
              }`}>
                sports_soccer
              </span>
              <span className="hidden lg:inline truncate">1. Matchday Home</span>
            </div>
            <span className="hidden lg:inline-block text-[11px] font-mono tabular-nums px-2 py-0.5 rounded bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300 shrink-0">
              {matches.length}
            </span>
          </button>

          {/* 2. AI Summary & Match Chat */}
          <button
            onClick={() => setCurrentScreen('match')}
            title="2. AI Summary & Chat"
            className={`w-full flex items-center justify-between py-2 text-sm transition-all duration-150 ${
              currentScreen === 'match'
                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold border-l-4 border-l-emerald-600 dark:border-l-emerald-400 pl-2 pr-3 rounded-r-lg shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-50 hover:bg-slate-200/50 dark:hover:bg-slate-800/50 font-medium px-3 rounded-lg'
            }`}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span className={`material-symbols-outlined text-[19px] shrink-0 ${
                currentScreen === 'match' ? 'text-emerald-600 dark:text-emerald-400' : ''
              }`}>
                auto_awesome
              </span>
              <span className="hidden lg:inline truncate">2. AI Summary & Chat</span>
            </div>
            {currentScreen === 'match' && (
              <span className="hidden lg:inline-block w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)] shrink-0"></span>
            )}
          </button>

          {/* 3. Ask Counsel AI */}
          <button
            onClick={() => setCurrentScreen('ask')}
            title="3. Ask Counsel AI"
            className={`w-full flex items-center justify-between py-2 text-sm transition-all duration-150 ${
              currentScreen === 'ask'
                ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold border-l-4 border-l-emerald-600 dark:border-l-emerald-400 pl-2 pr-3 rounded-r-lg shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-50 hover:bg-slate-200/50 dark:hover:bg-slate-800/50 font-medium px-3 rounded-lg'
            }`}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <span className={`material-symbols-outlined text-[19px] shrink-0 ${
                currentScreen === 'ask' ? 'text-emerald-600 dark:text-emerald-400' : ''
              }`}>
                smart_toy
              </span>
              <span className="hidden lg:inline truncate">3. Ask Counsel AI</span>
            </div>
            {currentScreen === 'ask' && (
              <span className="hidden lg:inline-block w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.7)] shrink-0"></span>
            )}
          </button>
        </nav>

        {/* Active Session Memory Card (Desktop Only) */}
        <div className="hidden lg:flex flex-col bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-[#1E293B] rounded-xl p-3 gap-2 shadow-xs transition-colors">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-900 dark:text-slate-50">
            <span className="w-2 h-2 rounded-full bg-[#0284C7] dark:bg-[#38BDF8] shadow-[0_0_6px_#38BDF8]"></span>
            <span>Active Memory</span>
          </div>
          <div className="flex flex-col gap-1 text-[11px] font-mono tabular-nums text-slate-500 dark:text-slate-400">
            <div className="truncate">• Tactical Intelligence Active</div>
            <div className="truncate">• 1,636 Matches Indexed</div>
          </div>
        </div>

        {/* Quick Upcoming Fixtures List (Desktop Only) */}
        <div className="hidden lg:flex flex-col gap-2 pt-1">
          <span className="text-[10px] font-mono uppercase tracking-wider font-semibold text-slate-500 dark:text-slate-400 px-1">
            Featured Fixtures
          </span>
          <div className="flex flex-col gap-1">
            {matches.slice(0, 3).map((m) => {
              const isUnlocked = unlockedMatchIds.includes(m.id) || user.isPro;
              return (
                <button
                  key={m.id}
                  onClick={() => selectMatchForAnalysis(m)}
                  className="px-2.5 py-1.5 text-xs text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-50 hover:bg-white dark:hover:bg-[#111827] rounded-lg truncate transition-colors flex items-center justify-between gap-2 text-left font-sans"
                >
                  <span className="truncate">{m.home_team} vs {m.away_team}</span>
                  <span className="material-symbols-outlined text-[14px] shrink-0 text-emerald-600 dark:text-emerald-400">
                    {isUnlocked ? 'check_circle' : !user.isAuthenticated && unlockedMatchIds.length >= 1 ? 'lock' : 'bolt'}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Sidebar Footer */}
      <div className="p-3 lg:p-4 border-t border-[#E2E8F0] dark:border-[#1E293B] flex flex-col gap-3 transition-colors justify-between">
        {/* Quota Progress Indicator */}
        <div className="hidden lg:flex flex-col gap-1.5">
          <div className="flex justify-between items-center text-[11px] font-mono tabular-nums">
            <span className="text-slate-600 dark:text-slate-400">
              {user.isPro
                ? 'Pro Unlimited Runs'
                : !user.isAuthenticated
                ? `${quota.used} / 1 Free Guest Match`
                : `${quota.used} / ${quota.total} Free Daily Runs`}
            </span>
            <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
              {user.isPro ? '∞' : `${quotaPct}%`}
            </span>
          </div>
          <div className="w-full bg-[#E2E8F0] dark:bg-[#0B111E] h-1.5 rounded-full overflow-hidden border border-[#CBD5E1] dark:border-[#1E293B]/70">
            <div
              className="bg-emerald-600 dark:bg-emerald-500 h-full rounded-full transition-all duration-300"
              style={{ width: `${quotaPct}%` }}
            />
          </div>
        </div>

        {/* Sign In / Account Button */}
        <button
          onClick={() => setCurrentScreen('signin')}
          className="hidden lg:flex items-center justify-center gap-2 w-full bg-white dark:bg-[#111827] hover:bg-slate-50 dark:hover:bg-[#151F32] text-slate-900 dark:text-slate-100 border border-[#E2E8F0] dark:border-[#1E293B] text-xs font-semibold py-2 rounded-xl transition-colors active:scale-95 shadow-xs"
        >
          <span className="material-symbols-outlined text-[16px] text-[#0284C7] dark:text-[#38BDF8]">
            {user.isAuthenticated ? 'verified_user' : 'login'}
          </span>
          <span className="truncate">
            {user.isAuthenticated ? user.name : 'Sign In (Unlock 3/Day)'}
          </span>
        </button>

        {/* Upgrade to Pro Button (10% High-Impact Amber Accent) */}
        <button 
          onClick={() => setCurrentScreen('pro')}
          className="hidden lg:flex items-center justify-center gap-2 w-full bg-amber-500/10 hover:bg-amber-500/20 text-amber-600 dark:text-amber-400 border border-amber-500/20 text-xs font-semibold py-2 rounded-xl transition-colors active:scale-95 shadow-xs"
        >
          <span className="material-symbols-outlined text-[16px] text-amber-500 dark:text-amber-400">workspace_premium</span>
          <span>{user.isPro ? 'Pro Active' : 'Upgrade to Pro'}</span>
        </button>

        {/* Theme Selector (Centered & Compact) */}
        <div className="flex items-center justify-center w-full py-0.5">
          <div className="hidden lg:flex items-center justify-center">
            <ThemeSelector />
          </div>
          {/* Tablet icon toggle (when sidebar is 72px) */}
          <button
            onClick={toggleTheme}
            title={`Switch to ${isDark ? 'Light' : 'Dark'} Mode`}
            className="lg:hidden w-8 h-8 rounded-full flex items-center justify-center bg-white dark:bg-[#111827] border border-[#E2E8F0] dark:border-[#1E293B] text-slate-900 dark:text-slate-100 active:scale-90 transition-transform"
          >
            <StatBallLogo size={16} />
          </button>
        </div>
      </div>
    </aside>
  );
}
