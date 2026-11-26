import React from 'react';
import { useApp } from '../context/AppContext';
import { OrbitLogo, ThemeToggle } from './Brand';

export const NAV_ITEMS = [
  { id: 'matches', label: 'Matches', short: 'Matches', icon: 'calendar_month' },
  { id: 'match', label: 'Match Agent', short: 'Agent', icon: 'analytics' },
  { id: 'ask', label: 'Ask Counsel', short: 'Ask', icon: 'forum' },
];

/** Top bar: brand, main navigation (desktop), quota indicator, theme button, Pro and account. */
export default function AppHeader() {
  const { currentScreen, setCurrentScreen, navigateToScreen, user, quota } = useApp();

  return (
    <header className="shrink-0 border-b border-line bg-canvas transition-colors duration-300 z-40">
      <div className="max-w-[1200px] mx-auto px-4 sm:px-6 py-3 flex items-center gap-3 md:gap-6">
        <button
          type="button"
          onClick={() => setCurrentScreen('matches')}
          className="fc-brand flex items-center gap-2.5 text-ink bg-transparent border-0 cursor-pointer min-w-0"
          aria-label="Football Counsel home"
        >
          <OrbitLogo size={38} />
          <span className="fc-display font-bold text-[18px] whitespace-nowrap">Football Counsel</span>
        </button>

        <nav aria-label="Main" className="hidden md:flex gap-1">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => navigateToScreen(item.id)}
              className={`fc-navlink ${currentScreen === item.id ? 'on' : ''}`}
              aria-current={currentScreen === item.id ? 'page' : undefined}
            >
              <span className="material-symbols-outlined" aria-hidden="true">{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>

        <div className="ml-auto flex items-center gap-2">
          {user.isAuthenticated && !user.isPro && (
            <button
              type="button"
              onClick={() => setCurrentScreen('signin')}
              className="hidden lg:inline-flex fc-chip fc-chip-plain cursor-pointer"
              title="Daily free AI match analyses remaining"
            >
              <span className="fc-num">{quota.remaining}/{quota.total ?? 3} free left</span>
            </button>
          )}
          <ThemeToggle />
          <button
            type="button"
            onClick={() => setCurrentScreen('pro')}
            className="fc-btn fc-btn-pro hidden sm:inline-flex"
          >
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>workspace_premium</span>
            {user.isPro ? 'Pro active' : 'Pro · $7/mo'}
          </button>
          <button
            type="button"
            onClick={() => setCurrentScreen('signin')}
            className={user.isAuthenticated ? `fc-iconbtn ${currentScreen === 'signin' ? 'on' : ''}` : `fc-btn fc-btn-ghost ${currentScreen === 'signin' ? 'on' : ''}`}
            aria-label={user.isAuthenticated ? `Account: ${user.name}` : 'Sign in'}
            title={user.isAuthenticated ? `${user.name} (${user.email})` : 'Sign in'}
          >
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 19 }}>
              {user.isAuthenticated ? 'verified_user' : 'person'}
            </span>
            {!user.isAuthenticated && <span className="text-[13px] font-semibold">Sign in</span>}
          </button>
        </div>
      </div>
    </header>
  );
}
