import React, { useState } from 'react';
import { activateDevPro } from '../services/api';
import { useApp } from '../context/AppContext';
import { OrbitLogo, BallSpinner } from '../components/Brand';

export default function ProUpgradeScreen() {
  const {
    user,
    devProEnabled,
    pendingMatch,
    setPendingMatch,
    gateReason,
    setGateReason,
    setActiveMatch,
    setCurrentScreen,
    setPendingScreen,
    syncQuotaFromServer
  } = useApp();

  const [upgrading, setUpgrading] = useState(false);
  const [notice, setNotice] = useState('');

  const handleUpgradeClick = async () => {
    setNotice('');

    if (!user.isAuthenticated) {
      setPendingScreen('pro');
      setGateReason('auth_required');
      setCurrentScreen('signin');
      return;
    }

    if (user.isPro) {
      setCurrentScreen('matches');
      return;
    }

    setUpgrading(true);
    try {
      const res = await activateDevPro('pro');
      if (!res.ok) {
        setNotice(res.message || 'Online Pro ($7/month) checkout is coming soon.');
        return;
      }

      syncQuotaFromServer(res.quota, res.user);
      setGateReason(null);

      if (pendingMatch) {
        const target = pendingMatch;
        setActiveMatch(target);
        setPendingMatch(null);
        setCurrentScreen('match');
      } else {
        setCurrentScreen('matches');
      }
    } finally {
      setUpgrading(false);
    }
  };

  const tiers = [
    {
      name: 'Scout Free',
      price: '$0',
      period: 'forever with a free account',
      highlight: false,
      badge: user.isPro ? 'Included' : 'Current plan',
      features: [
        'Browse all upcoming fixtures freely',
        '3 AI match analyses every day after sign-in',
        'Full 5-Agent quantitative & tactical dossier',
        'Ask Counsel & Match Chat access'
      ],
      ctaText: user.isAuthenticated ? 'Back to matches' : 'Create free account',
      ctaIcon: user.isAuthenticated ? 'arrow_back' : 'person_add',
      onClick: () => setCurrentScreen(user.isAuthenticated ? 'matches' : 'signin')
    },
    {
      name: 'Pro Tactician',
      price: '$7',
      period: 'per month · cancel anytime',
      highlight: true,
      badge: user.isPro ? 'Active plan' : 'Monthly Pro',
      features: [
        'Unlimited AI match analyses every day',
        'Unlimited 5-Agent dossiers & scoreline matrices',
        'Unlimited Match Chat & Ask Counsel follow-ups',
        'Interactive tactical comparison charts',
        'Full multi-league historical telemetry'
      ],
      ctaText: user.isPro
        ? 'Pro Active — Browse matches'
        : pendingMatch
          ? `Upgrade ($7/mo) & unlock ${pendingMatch.home_team} vs ${pendingMatch.away_team}`
          : devProEnabled
            ? 'Activate Pro — $7/month (Dev)'
            : 'Upgrade to Pro — $7/month',
      ctaIcon: user.isPro ? 'check_circle' : 'bolt',
      onClick: handleUpgradeClick
    }
  ];

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-[820px] mx-auto px-4 sm:px-6 pt-8 pb-16 flex flex-col items-center gap-7">

        {/* Shown when a 4th distinct match of the day was clicked */}
        {gateReason === 'quota_exceeded' && (
          <div className="fc-rise w-full rounded-[16px] bg-pro-soft border border-line p-5 flex items-center gap-4 flex-wrap">
            <span className="material-symbols-outlined text-pro" aria-hidden="true">workspace_premium</span>
            <div className="flex-[1_1_280px] min-w-0">
              <div className="text-[15px] font-semibold">You've used today's 3 free AI match analyses</div>
              <p className="m-0 text-[14px] leading-relaxed text-muted">
                Upgrade to Pro Tactician ($7/month) to unlock{' '}
                <strong className="text-ink">
                  {pendingMatch ? `${pendingMatch.home_team} vs ${pendingMatch.away_team}` : 'unlimited matches'}
                </strong>{' '}
                and every fixture this month.
              </p>
            </div>
            <button
              type="button"
              disabled={upgrading}
              onClick={handleUpgradeClick}
              className="fc-btn fc-btn-pro-solid"
            >
              {upgrading ? 'Upgrading...' : 'Unlock — $7/mo'}
            </button>
          </div>
        )}

        {/* Heading */}
        <div className="fc-rise flex flex-col items-center gap-3.5 text-center">
          <OrbitLogo size={84} />
          <span className="fc-chip fc-chip-pro" style={{ height: 28, padding: '0 12px', letterSpacing: '0.04em' }}>
            <span className="material-symbols-outlined" aria-hidden="true">workspace_premium</span>
            PRO TACTICIAN · $7/MONTH
          </span>
          <h1 className="fc-display m-0 text-[30px] sm:text-[40px] font-bold leading-[1.1]">Simple monthly pricing</h1>
          <p className="m-0 text-[16px] leading-relaxed text-muted max-w-[520px]">
            No yearly lock-in. Just $7/month for unlimited 5-Agent match analyses and AI chat.
          </p>
        </div>

        {notice && (
          <div
            role="status"
            className="w-full rounded-[12px] bg-info-soft border border-line px-4 py-3 text-[14px] text-ink flex items-center gap-2.5"
          >
            <span className="material-symbols-outlined text-info shrink-0" aria-hidden="true" style={{ fontSize: 18 }}>info</span>
            <span>{notice}</span>
          </div>
        )}

        {/* 2-Card Plan Grid: Free vs $7/month Monthly Pro */}
        <div className="w-full grid gap-5 grid-cols-1 md:grid-cols-2 items-stretch">
          {tiers.map((tier, idx) => (
            <section
              key={tier.name}
              className="fc-surface fc-rise rounded-[20px] p-6 flex flex-col gap-5"
              style={{
                animationDelay: `${0.08 + idx * 0.06}s`,
                ...(tier.highlight ? { borderColor: 'var(--accent)', boxShadow: 'var(--shadow)' } : {})
              }}
            >
              <div className="flex flex-col gap-3">
                <span className={`fc-chip self-start ${tier.highlight ? 'fc-chip-ok' : 'fc-chip-plain'}`}>{tier.badge}</span>
                <h2 className="fc-display m-0 text-[22px] font-semibold">{tier.name}</h2>
                <div>
                  <span className="fc-display fc-num inline-block text-[44px] font-bold leading-none">{tier.price}</span>
                  <div className="text-[13px] text-muted mt-1.5">{tier.period}</div>
                </div>
              </div>

              <ul className="m-0 p-0 list-none flex flex-col gap-3 flex-1">
                {tier.features.map((f) => (
                  <li key={f} className="flex items-start gap-2.5 text-[15px] leading-snug">
                    <span className={`material-symbols-outlined mt-px ${tier.highlight ? 'text-accent' : 'text-muted'}`} aria-hidden="true">check_circle</span>
                    <span>{f}</span>
                  </li>
                ))}
              </ul>

              <button
                type="button"
                disabled={tier.highlight && upgrading}
                onClick={tier.onClick}
                className={`fc-btn w-full ${tier.highlight ? 'fc-btn-primary' : 'fc-btn-ghost'}`}
                style={{ paddingTop: 10, paddingBottom: 10 }}
              >
                {tier.highlight && upgrading ? (
                  <BallSpinner size={18} />
                ) : (
                  <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>{tier.ctaIcon}</span>
                )}
                <span>{tier.ctaText}</span>
              </button>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}
