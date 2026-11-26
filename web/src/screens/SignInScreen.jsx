import React, { useState } from 'react';
import { useApp } from '../context/AppContext';
import { loginUser, registerUser } from '../services/api';
import { OrbitLogo, BallSpinner } from '../components/Brand';

export default function SignInScreen() {
  const {
    user,
    quota,
    setCurrentScreen,
    pendingMatch,
    pendingScreen,
    gateReason,
    applyAuthSession,
    signOut
  } = useApp();

  const [mode, setMode] = useState('login'); // 'login' | 'register'
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setErrorMsg('');
  };

  const handleSubmit = async (e) => {
    e?.preventDefault();
    if (submitting) return;
    setErrorMsg('');

    const cleanEmail = email.trim().toLowerCase();
    if (!cleanEmail) {
      setErrorMsg('Please enter your email address.');
      return;
    }

    if (mode === 'register') {
      if (password.length < 8) {
        setErrorMsg('Password must be at least 8 characters long.');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg('Passwords do not match.');
        return;
      }
    } else if (!password) {
      setErrorMsg('Please enter your password.');
      return;
    }

    setSubmitting(true);
    try {
      const res =
        mode === 'register'
          ? await registerUser({ name: name.trim(), email: cleanEmail, password, remember })
          : await loginUser({ email: cleanEmail, password, remember });

      if (!res.ok) {
        setErrorMsg(res.message || 'Authentication failed. Please try again.');
        return;
      }

      setPassword('');
      setConfirmPassword('');
      applyAuthSession(res);
    } finally {
      setSubmitting(false);
    }
  };

  // Signed in: Account card
  if (user.isAuthenticated) {
    const usedText = user.isPro
      ? 'Unlimited'
      : `${quota.used} of ${quota.total ?? 3} used today`;

    const rows = [
      ['Plan', user.tier || (user.isPro ? 'Pro Tactician ($7/mo)' : 'Free Scout (3/Day)')],
      ['AI Match Analyses', usedText],
      ['Account Email', user.email],
    ];

    return (
      <div className="flex-1 overflow-y-auto custom-scroll">
        <div className="max-w-[440px] mx-auto px-4 sm:px-6 pt-10 pb-16">
          <section className="fc-surface fc-rise rounded-[20px] p-6 sm:p-7 flex flex-col gap-6">
            <div className="flex flex-col items-center gap-3 text-center">
              <span className="w-16 h-16 rounded-full bg-accent-soft text-accent inline-flex items-center justify-center">
                <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 30 }}>verified_user</span>
              </span>
              <div>
                <h1 className="fc-display m-0 text-[24px] font-bold">{user.name}</h1>
                <p className="m-0 text-[14px] text-muted break-all">{user.email}</p>
              </div>
              <span className={`fc-chip ${user.isPro ? 'fc-chip-pro' : 'fc-chip-ok'}`}>
                {user.isPro ? 'Pro active ($7/mo)' : 'Signed in'}
              </span>
            </div>

            <dl className="m-0 rounded-[12px] bg-raised px-4 divide-y divide-line">
              {rows.map(([label, value]) => (
                <div key={label} className="flex justify-between gap-4 py-3 text-[14px]">
                  <dt className="text-muted">{label}</dt>
                  <dd className="m-0 font-semibold fc-num text-right break-all">{value}</dd>
                </div>
              ))}
            </dl>

            <div className="flex flex-col gap-2.5">
              <button type="button" onClick={() => setCurrentScreen('matches')} className="fc-btn fc-btn-primary w-full">
                Browse fixtures
              </button>
              {!user.isPro && (
                <button type="button" onClick={() => setCurrentScreen('pro')} className="fc-btn fc-btn-pro w-full">
                  <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>workspace_premium</span>
                  Upgrade to Pro — $7/month
                </button>
              )}
              <button type="button" onClick={signOut} className="fc-btn fc-btn-ghost w-full">
                Sign out
              </button>
            </div>
          </section>
        </div>
      </div>
    );
  }

  // Signed out: Real Email + Password Sign In / Create Account screen
  const ctaLabel = () => {
    if (submitting) return mode === 'register' ? 'Creating account...' : 'Signing in...';
    if (pendingMatch) {
      return mode === 'register'
        ? `Create free account & analyze ${pendingMatch.home_team} vs ${pendingMatch.away_team}`
        : `Sign in & analyze ${pendingMatch.home_team} vs ${pendingMatch.away_team}`;
    }
    if (pendingScreen === 'ask') {
      return mode === 'register' ? 'Create free account & open Ask Counsel' : 'Sign in & open Ask Counsel';
    }
    return mode === 'register' ? 'Create free account' : 'Sign in';
  };

  return (
    <div className="flex-1 overflow-y-auto custom-scroll">
      <div className="max-w-[440px] mx-auto px-4 sm:px-6 pt-8 pb-16 flex flex-col gap-5">

        {/* Contextual banner when redirected from a match card or Ask Counsel */}
        {(gateReason === 'auth_required' || pendingMatch || pendingScreen === 'ask') && (
          <div className="fc-rise rounded-[16px] bg-info-soft border border-line p-4 flex gap-3">
            <span className="material-symbols-outlined text-info shrink-0" aria-hidden="true">lock_open</span>
            <div className="min-w-0">
              <div className="text-[15px] font-semibold">
                {pendingMatch
                  ? 'Sign in to run AI Match Agents'
                  : 'Sign in to use Football Counsel AI'}
              </div>
              <p className="m-0 text-[14px] leading-relaxed text-muted">
                {pendingMatch ? (
                  <>
                    Sign in or create a free account to unlock the 5-agent analysis for{' '}
                    <strong className="text-ink">
                      {pendingMatch.home_team} vs {pendingMatch.away_team}
                    </strong>{' '}
                    (3 free match analyses every day).
                  </>
                ) : (
                  'Sign in or create a free account to query our multi-agent football analytics engine.'
                )}
              </p>
            </div>
          </div>
        )}

        <div className="fc-rise fc-brand flex flex-col items-center gap-4 text-center pt-1">
          <OrbitLogo size={108} title="Football Counsel" />
          <div className="flex flex-col gap-1.5">
            <h1 className="fc-display m-0 text-[28px] font-bold leading-[1.1]">
              {mode === 'register' ? 'Create your free account' : 'Sign in to Football Counsel'}
            </h1>
            <p className="m-0 text-[15px] leading-relaxed text-muted">
              Free accounts get 3 AI match analyses every day. Unlimited Pro is $7/month.
            </p>
          </div>
        </div>

        {/* Mode toggle: Sign In vs Create Account */}
        <div className="fc-seg-wrap fc-rise w-full grid grid-cols-2" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            onClick={() => switchMode('login')}
            className={`fc-seg ${mode === 'login' ? 'on' : ''}`}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'register'}
            onClick={() => switchMode('register')}
            className={`fc-seg ${mode === 'register' ? 'on' : ''}`}
          >
            Create account
          </button>
        </div>

        {errorMsg && (
          <div
            role="alert"
            className="rounded-[12px] border border-red-500/40 bg-red-500/10 px-4 py-3 text-[14px] text-red-500 dark:text-red-300 flex items-start gap-2.5"
          >
            <span className="material-symbols-outlined shrink-0" aria-hidden="true" style={{ fontSize: 18 }}>error</span>
            <span>{errorMsg}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="fc-rise flex flex-col gap-4" style={{ animationDelay: '0.06s' }}>
          {mode === 'register' && (
            <div className="flex flex-col gap-1.5">
              <label htmlFor="signin-name" className="text-[14px] font-medium">Name</label>
              <input
                id="signin-name"
                type="text"
                autoComplete="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Your name or scout handle"
                className="fc-input"
              />
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <label htmlFor="signin-email" className="text-[14px] font-medium">Email</label>
            <input
              id="signin-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="fc-input"
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="signin-password" className="text-[14px] font-medium">Password</label>
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                className="bg-transparent border-0 p-0 text-[12px] font-medium text-muted hover:text-ink cursor-pointer"
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
            <input
              id="signin-password"
              type={showPassword ? 'text' : 'password'}
              required
              minLength={mode === 'register' ? 8 : undefined}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === 'register' ? 'At least 8 characters' : 'Enter your password'}
              className="fc-input"
            />
          </div>

          {mode === 'register' && (
            <div className="flex flex-col gap-1.5">
              <label htmlFor="signin-confirm" className="text-[14px] font-medium">Confirm password</label>
              <input
                id="signin-confirm"
                type={showPassword ? 'text' : 'password'}
                required
                minLength={8}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Repeat password"
                className="fc-input"
              />
            </div>
          )}

          <label className="flex items-center gap-2.5 min-h-[40px] text-[14px] text-muted cursor-pointer self-start">
            <input
              type="checkbox"
              checked={remember}
              onChange={(e) => setRemember(e.target.checked)}
              className="w-5 h-5 m-0 cursor-pointer"
              style={{ accentColor: 'var(--accent)' }}
            />
            Keep me signed in for 30 days
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="fc-btn fc-btn-primary w-full"
            style={{ minHeight: 52, fontSize: 15, paddingTop: 10, paddingBottom: 10 }}
          >
            {submitting && <BallSpinner size={18} />}
            <span>{ctaLabel()}</span>
          </button>
        </form>

        <div className="flex flex-col items-center gap-2 pt-1">
          <button
            type="button"
            onClick={() => switchMode(mode === 'login' ? 'register' : 'login')}
            className="bg-transparent border-0 cursor-pointer min-h-[40px] text-[14px] font-medium text-accent hover:underline"
          >
            {mode === 'login' ? "Don't have an account? Create one free" : 'Already have an account? Sign in'}
          </button>
          <button
            type="button"
            onClick={() => setCurrentScreen('matches')}
            className="bg-transparent border-0 cursor-pointer min-h-[40px] text-[14px] font-medium text-muted hover:text-ink transition-colors"
          >
            Back to upcoming matches
          </button>
        </div>
      </div>
    </div>
  );
}
