import React from 'react';
import { useApp } from '../context/AppContext';
import ThemeSelector from './ThemeSelector';
import StatBallLogo from './StatBallLogo';

export default function MobileHeader() {
  const { currentScreen, setCurrentScreen, quota, user } = useApp();

  return (
    <>
      {/* Mobile Top Header (Under md:hidden) */}
      <header className="md:hidden sticky top-0 z-40 h-14 w-full bg-white/95 dark:bg-[#111827]/95 border-b border-slate-200 dark:border-slate-800 backdrop-blur-md px-4 flex items-center justify-between transition-colors duration-200 font-sans">
        {/* Brand */}
        <div 
          onClick={() => setCurrentScreen('matches')}
          className="flex items-center gap-2.5 cursor-pointer select-none"
        >
          <StatBallLogo size={24} />
          <span className="text-base font-display font-bold text-slate-900 dark:text-slate-50 whitespace-nowrap tracking-tight">
            Football Counsel
          </span>
        </div>

        {/* Trailing Controls */}
        <div className="flex items-center gap-2">
          {/* Custom Theme Selector with spinning ball icon */}
          <ThemeSelector compact={true} />

          {/* Free Pill Badge */}
          <button 
            onClick={() => setCurrentScreen(!user.isAuthenticated ? 'signin' : 'pro')}
            className="bg-emerald-500/10 border border-emerald-500/20 text-emerald-600 dark:text-emerald-400 font-mono tabular-nums text-xs px-2.5 py-1 rounded-full font-semibold active:scale-95 transition-colors"
          >
            {user.isPro ? 'Pro ∞' : `${quota.used}/${quota.total} Free`}
          </button>
        </div>
      </header>

      {/* Mobile Sub-Navigation Bar */}
      <div className="md:hidden sticky top-14 left-0 w-full z-30 bg-slate-50/95 dark:bg-[#0B111E]/95 border-b border-slate-200 dark:border-slate-800 px-4 py-2 flex items-center justify-between transition-colors duration-200 font-sans">
        <div className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.5)]" />
          <span className="text-xs font-semibold text-emerald-600 dark:text-emerald-400 tracking-tight">
            {currentScreen === 'matches'
              ? 'Matchday Home'
              : currentScreen === 'ask'
              ? 'Ask Counsel AI'
              : currentScreen === 'match'
              ? 'AI Summary & Match Chat'
              : currentScreen === 'pro'
              ? 'Counsel AI Pro'
              : 'Scout Portal'}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setCurrentScreen(currentScreen === 'matches' ? 'ask' : 'matches')}
            className="text-xs font-sans font-medium px-2.5 py-1 rounded-lg bg-white dark:bg-[#111827] text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-800 hover:text-slate-900 dark:hover:text-slate-50 transition-colors shadow-2xs"
          >
            {currentScreen === 'matches' ? 'Ask Counsel AI' : 'Matchday Home'}
          </button>
        </div>
      </div>
    </>
  );
}
