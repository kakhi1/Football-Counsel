import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { fetchMatches, fetchDatabaseStats, fetchCurrentUser, logoutUser } from '../services/api';

const AppContext = createContext();

const GUEST_USER = {
  isAuthenticated: false,
  isPro: false,
  plan: 'guest',
  name: 'Guest',
  email: '',
  tier: 'Sign in required'
};

export function AppProvider({ children }) {
  // Navigation tabs: 'matches' (Public Hub), 'match' (Protected AI Agents), 'ask' (Protected AI Chat), 'pro' ($7/mo), 'signin' (Auth)
  const [currentScreen, setCurrentScreen] = useState('matches');

  // Live database matches and telemetry
  const [matches, setMatches] = useState([]);
  const [curatedData, setCuratedData] = useState(null);
  const [loadingMatches, setLoadingMatches] = useState(true);
  const [dbStats, setDbStats] = useState({ engine: 'Connecting...', metrics: { matches: 0, players: 0 } });

  // Server-backed Auth & Daily Quota state
  const [user, setUser] = useState(GUEST_USER);
  const [authLoading, setAuthLoading] = useState(true);
  const [devProEnabled, setDevProEnabled] = useState(false);
  const [unlockedMatchIds, setUnlockedMatchIds] = useState([]);
  const [serverQuota, setServerQuota] = useState(null);

  // Target waiting to open immediately after Sign In or Pro Upgrade
  const [pendingMatch, setPendingMatch] = useState(null);
  const [pendingScreen, setPendingScreen] = useState(null); // 'match' | 'ask' | null
  const [gateReason, setGateReason] = useState(null); // 'auth_required' | 'quota_exceeded' | null

  const [viewMode, setViewMode] = useState('desktop');
  const [activeMatch, setActiveMatch] = useState(null);

  // Derived quota summary for UI pills & account screen
  const quota = {
    used: serverQuota?.used ?? unlockedMatchIds.length,
    total: user.isPro ? null : (serverQuota?.total ?? 3),
    remaining: user.isPro ? null : Math.max(0, (serverQuota?.total ?? 3) - (serverQuota?.used ?? unlockedMatchIds.length)),
    isUnlimited: Boolean(user.isPro),
    resetsAtUtc: serverQuota?.resets_at_utc || null
  };

  // Sync quota + unlocked IDs whenever server returns updated state
  const syncQuotaFromServer = useCallback((quotaObj, userObj = null) => {
    if (userObj) {
      setUser(userObj);
    }
    if (quotaObj) {
      setServerQuota(quotaObj);
      if (Array.isArray(quotaObj.unlocked_match_ids)) {
        setUnlockedMatchIds(quotaObj.unlocked_match_ids.map(String));
      }
    }
  }, []);

  // Apply authenticated session after login/register and immediately open pending destination
  const applyAuthSession = useCallback((authRes) => {
    if (!authRes?.user) return;
    setUser(authRes.user);
    if (typeof authRes.devProEnabled === 'boolean') {
      setDevProEnabled(authRes.devProEnabled);
    }
    if (authRes.quota) {
      setServerQuota(authRes.quota);
      setUnlockedMatchIds((authRes.quota.unlocked_match_ids || []).map(String));
    }
    setGateReason(null);

    if (pendingMatch) {
      const target = pendingMatch;
      setActiveMatch(target);
      setPendingMatch(null);
      setPendingScreen(null);
      setCurrentScreen('match');
    } else if (pendingScreen === 'ask' || pendingScreen === 'match') {
      const targetScreen = pendingScreen;
      setPendingScreen(null);
      setCurrentScreen(targetScreen);
    } else {
      setPendingScreen(null);
      setCurrentScreen('matches');
    }
  }, [pendingMatch, pendingScreen]);

  // Clear local auth state & revoke server session
  const signOut = useCallback(async () => {
    await logoutUser();
    setUser(GUEST_USER);
    setServerQuota(null);
    setUnlockedMatchIds([]);
    setPendingMatch(null);
    setPendingScreen(null);
    setGateReason(null);
    setCurrentScreen('matches');
  }, []);

  // Handle 401 session expiry from any protected API call
  const handleAuthRequired = useCallback((targetScreen = 'match', targetMatch = null) => {
    setUser(GUEST_USER);
    setServerQuota(null);
    setUnlockedMatchIds([]);
    if (targetMatch) setPendingMatch(targetMatch);
    setPendingScreen(targetScreen);
    setGateReason('auth_required');
    setCurrentScreen('signin');
  }, []);

  // Handle 403 daily quota reached from GET /api/matches/<id>
  const handleQuotaExceeded = useCallback((targetMatch = null, quotaObj = null) => {
    if (quotaObj) syncQuotaFromServer(quotaObj);
    if (targetMatch) setPendingMatch(targetMatch);
    setGateReason('quota_exceeded');
    setCurrentScreen('pro');
  }, [syncQuotaFromServer]);

  // Load auth session + public fixtures + DB telemetry on mount
  useEffect(() => {
    async function loadInitialData() {
      setLoadingMatches(true);
      setAuthLoading(true);

      const [authRes, matchesRes, statsRes] = await Promise.all([
        fetchCurrentUser(),
        fetchMatches(),
        fetchDatabaseStats()
      ]);

      if (authRes) {
        setDevProEnabled(Boolean(authRes.devProEnabled));
        if (authRes.authenticated && authRes.user) {
          setUser(authRes.user);
          if (authRes.quota) {
            setServerQuota(authRes.quota);
            setUnlockedMatchIds((authRes.quota.unlocked_match_ids || []).map(String));
          }
        }
      }
      setAuthLoading(false);

      if (matchesRes && matchesRes.data) {
        const raw = matchesRes.data;
        const allList = Array.isArray(raw) ? raw : (raw.all_fixtures || []);
        const curated = Array.isArray(raw)
          ? { hero_match: raw[0] || null, midweek: [], weekend: [], all_fixtures: raw }
          : raw;
        setMatches(allList);
        setCuratedData(curated);
        setActiveMatch(prev => prev || curated.hero_match || allList[0] || null);
      }
      if (statsRes && statsRes.metrics) {
        setDbStats(statsRes);
      }
      setLoadingMatches(false);
    }
    loadInitialData();
  }, []);

  // Navigation guard for top/bottom nav clicks (Strict Sign-In Gate on 'match' and 'ask')
  const navigateToScreen = useCallback((screenId) => {
    if ((screenId === 'match' || screenId === 'ask') && !user.isAuthenticated) {
      setPendingScreen(screenId);
      if (screenId === 'match' && activeMatch) {
        setPendingMatch(activeMatch);
      }
      setGateReason('auth_required');
      setCurrentScreen('signin');
      return;
    }
    setGateReason(null);
    setCurrentScreen(screenId);
  }, [user.isAuthenticated, activeMatch]);

  // Strict Sign-In Gate when clicking any fixture card to run AI Match Agents
  const selectMatchForAnalysis = useCallback((match) => {
    if (!match) return;
    const matchId = String(match.id);

    // 1. Strict Sign-In Gate: must be authenticated before running AI Match Agents
    if (!user.isAuthenticated) {
      setPendingMatch(match);
      setPendingScreen('match');
      setGateReason('auth_required');
      setCurrentScreen('signin');
      return;
    }

    // 2. Already unlocked today OR Pro Tactician -> open immediately
    if (user.isPro || unlockedMatchIds.includes(matchId)) {
      setActiveMatch(match);
      setGateReason(null);
      setCurrentScreen('match');
      return;
    }

    // 3. Free Scout daily limit check (server also enforces this strictly!)
    const limit = serverQuota?.total ?? 3;
    if (unlockedMatchIds.length >= limit) {
      setPendingMatch(match);
      setGateReason('quota_exceeded');
      setCurrentScreen('pro');
      return;
    }

    // 4. Open Match Agent screen (backend GET /api/matches/<id> records unlock & returns updated quota)
    setActiveMatch(match);
    setGateReason(null);
    setCurrentScreen('match');
  }, [user.isAuthenticated, user.isPro, unlockedMatchIds, serverQuota]);

  return (
    <AppContext.Provider
      value={{
        currentScreen,
        setCurrentScreen,
        navigateToScreen,
        matches,
        setMatches,
        curatedData,
        setCuratedData,
        loadingMatches,
        authLoading,
        devProEnabled,
        dbStats,
        quota,
        unlockedMatchIds,
        setUnlockedMatchIds,
        pendingMatch,
        setPendingMatch,
        pendingScreen,
        setPendingScreen,
        gateReason,
        setGateReason,
        viewMode,
        setViewMode,
        activeMatch,
        setActiveMatch,
        user,
        setUser,
        applyAuthSession,
        syncQuotaFromServer,
        signOut,
        handleAuthRequired,
        handleQuotaExceeded,
        selectMatchForAnalysis
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp() {
  const context = useContext(AppContext);
  if (!context) throw new Error('useApp must be used within AppProvider');
  return context;
}
