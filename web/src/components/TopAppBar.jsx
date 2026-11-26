import React from 'react';
import { useApp } from '../context/AppContext';
import ThemeSelector from './ThemeSelector';
import StatBallLogo from './StatBallLogo';

export default function TopAppBar() {
  const { quota, currentScreen, setCurrentScreen, viewMode, setViewMode, user } = useApp();

  return (
    <header className="sticky top-0 left-0 w-full z-50 h-14 flex justify-between items-center px-4 bg-white/95 dark:bg-[#111827]/95 backdrop-blur-md border-b border-slate-200 dark:border-slate-800 transition-colors duration-200 font-sans">
      {/* Brand Title with Sphere Logo & Live Pulse */}
      <div 
        className="flex items-center gap-2.5 cursor-pointer select-none group"
        onClick={() => setCurrentScreen('matches')}
      >
        <StatBallLogo size={24} />
        <div className="flex items-center gap-2">
          <span className="text-base font-display font-bold tracking-tight text-slate-900 dark:text-slate-50 group-hover:text-emerald-600 dark:group-hover:text-emerald-400 transition-colors">
            Football Counsel
          </span>
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse"></span>
        </div>
      </div>

      {/* Action Controls */}
      <div className="flex items-center gap-2">
        {/* Free Quota Indicator */}
        <button
          onClick={() => setCurrentScreen('pro')}
          title="Upgrade to Pro for Unlimited Analyses"
          className="px-2.5 py-1 rounded-lg text-xs font-mono font-semibold tabular-nums bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 hover:border-emerald-500/40 transition-all active:scale-95"
        >
          {quota.used}/{quota.total} Free
        </button>

        {/* Custom Theme Selector with spinning ball */}
        <ThemeSelector compact={true} />

        {/* View Frame Mode Toggle */}
        <button
          onClick={() => setViewMode(v => v === 'mobile' ? 'desktop' : 'mobile')}
          title={viewMode === 'mobile' ? 'Switch to Full Desktop View' : 'Switch to Mobile App Preview Shell'}
          className="w-8 h-8 hidden sm:flex items-center justify-center rounded-xl bg-white dark:bg-[#111827] text-slate-600 dark:text-slate-400 hover:text-emerald-600 dark:hover:text-emerald-400 transition-colors border border-slate-200 dark:border-slate-800 active:scale-95 shadow-2xs"
          type="button"
        >
          <span className="material-symbols-outlined text-[16px]">
            {viewMode === 'mobile' ? 'fullscreen' : 'smartphone'}
          </span>
        </button>

        {/* User Sign In / Profile Avatar */}
        <button
          onClick={() => setCurrentScreen('signin')}
          title={user.isAuthenticated ? user.name : 'Sign In'}
          className={`w-8 h-8 flex items-center justify-center rounded-xl text-xs font-bold border transition-all active:scale-95 shadow-2xs ${
            currentScreen === 'signin'
              ? 'bg-emerald-600 dark:bg-emerald-500 text-white dark:text-slate-950 border-emerald-600 dark:border-emerald-500'
              : 'bg-white dark:bg-[#111827] text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-800 hover:text-emerald-600 dark:hover:text-emerald-400'
          }`}
        >
          {user.isAuthenticated ? (
            <span className="material-symbols-outlined text-[16px]">person</span>
          ) : (
            <span className="material-symbols-outlined text-[16px]">login</span>
          )}
        </button>
      </div>
    </header>
  );
}
