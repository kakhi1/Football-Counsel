import React from 'react';
import { useApp } from '../context/AppContext';
import { NAV_ITEMS } from './AppHeader';

/** Phone navigation, docked at the bottom (hidden from tablet width up). */
export default function BottomNavBar() {
  const { currentScreen, navigateToScreen } = useApp();
  const items = [...NAV_ITEMS, { id: 'pro', short: 'Pro', icon: 'workspace_premium' }];

  return (
    <nav
      aria-label="Main"
      className="md:hidden shrink-0 flex border-t border-line bg-surface px-2 pt-1 pb-3 transition-colors duration-300 z-40"
    >
      {items.map((item) => {
        const active = currentScreen === item.id;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => navigateToScreen(item.id)}
            className={`fc-tab ${active ? 'on' : ''}`}
            aria-current={active ? 'page' : undefined}
          >
            <span className="material-symbols-outlined" aria-hidden="true">{item.icon}</span>
            {item.short}
          </button>
        );
      })}
    </nav>
  );
}
