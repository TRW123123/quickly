import { Suspense, createContext, useCallback, useContext, useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { api } from '../../api';
import {
  MOBILE_CACHE_KEYS,
  fetchCached,
  getCached,
  isFresh,
  subscribeCache,
} from './mobileCache';

const MobileHubContext = createContext({
  overview: null,
  loading: false,
  error: '',
  refreshOverview: async () => {},
});

export function useMobileHub() {
  return useContext(MobileHubContext);
}

function IconHeute({ active }) {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={active ? 2.1 : 1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="3" width="7" height="7" rx="1.5" />
      <rect x="14" y="3" width="7" height="7" rx="1.5" />
      <rect x="3" y="14" width="7" height="7" rx="1.5" />
      <rect x="14" y="14" width="7" height="7" rx="1.5" />
    </svg>
  );
}

function IconAntworten({ active }) {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={active ? 2.1 : 1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 6h16a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z" />
      <path d="m22 8-10 6L2 8" />
    </svg>
  );
}

function IconCrm({ active }) {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={active ? 2.1 : 1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 11l3 3L22 4" />
      <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
    </svg>
  );
}

function IconZahlen({ active }) {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={active ? 2.1 : 1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 3v18h18" />
      <path d="M8 17v-5" />
      <path d="M13 17V9" />
      <path d="M18 17V6" />
    </svg>
  );
}

export function IconSettings() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
    </svg>
  );
}

export function IconRefresh({ spinning }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={`h-5 w-5 ${spinning ? 'animate-spin' : ''}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M21 12a9 9 0 1 1-2.64-6.36" />
      <path d="M21 3v6h-6" />
    </svg>
  );
}

/** Shared sticky top header for mobile tabs with optional refresh and settings gear. */
export function MobileHeader({ title, subtitle, onRefresh, refreshing = false, children }) {
  return (
    <header
      className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/95 backdrop-blur-sm"
      style={{ paddingTop: 'max(0.5rem, env(safe-area-inset-top))' }}
    >
      <div className="flex items-center justify-between gap-2 px-4 py-2">
        <div className="min-w-0">
          <h1 className="truncate text-[19px] font-semibold tracking-tight text-slate-900">{title}</h1>
          {subtitle && <p className="truncate text-xs text-slate-500">{subtitle}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              disabled={refreshing}
              aria-label="Aktualisieren"
              className="flex h-11 w-11 items-center justify-center rounded-xl text-slate-500 transition-colors active:bg-slate-100 disabled:opacity-50"
            >
              <IconRefresh spinning={refreshing} />
            </button>
          )}
          <Link
            to="/m/settings"
            aria-label="Einstellungen"
            className="flex h-11 w-11 items-center justify-center rounded-xl text-slate-500 transition-colors active:bg-slate-100"
          >
            <IconSettings />
          </Link>
        </div>
      </div>
      {children}
    </header>
  );
}

function TabBadge({ count, tone = 'indigo' }) {
  if (!count || count <= 0) return null;
  const label = count > 99 ? '99+' : String(count);
  const bg = tone === 'rose' ? 'bg-rose-600 text-white' : 'bg-indigo-600 text-white';
  return (
    <span
      className={`absolute -right-2.5 -top-1.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 text-[10px] font-semibold leading-none tabular-nums ${bg}`}
    >
      {label}
    </span>
  );
}

/** 4-Tab Mobile Command Center Shell with Safe-Area Bottom Navigation. */
export default function MobileShell() {
  const location = useLocation();
  const [overview, setOverview] = useState(() => getCached(MOBILE_CACHE_KEYS.overview) ?? null);
  const [loading, setLoading] = useState(() => getCached(MOBILE_CACHE_KEYS.overview) === undefined);
  const [error, setError] = useState('');

  const refreshOverview = useCallback(async (opts) => {
    const force = Boolean(
      opts && typeof opts === 'object' && ('force' in opts ? opts.force : 'preventDefault' in opts)
    );
    if (!force && isFresh(MOBILE_CACHE_KEYS.overview)) {
      const cached = getCached(MOBILE_CACHE_KEYS.overview);
      if (cached !== undefined) setOverview(cached);
      setLoading(false);
      return cached;
    }
    setLoading(true);
    setError('');
    try {
      const data = await fetchCached(
        MOBILE_CACHE_KEYS.overview,
        () => api.get(MOBILE_CACHE_KEYS.overview),
        { force }
      );
      setOverview(data);
      return data;
    } catch (e) {
      setError(e.message || 'Übersicht konnte nicht geladen werden');
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const unsub = subscribeCache(MOBILE_CACHE_KEYS.overview, (next) => {
      setOverview(next);
    });
    refreshOverview({ force: false });
    const timer = setInterval(() => refreshOverview({ force: false }), 60000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') refreshOverview({ force: false });
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      unsub();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [refreshOverview]);

  const unansweredCount = overview?.quickly?.unanswered_count || 0;
  const overdueCount = overview?.crm?.available ? (overview?.crm?.overdue_count || 0) : 0;

  const isRepliesActive = location.pathname.startsWith('/m/replies');

  const navClass = (active) =>
    `flex min-h-[56px] flex-1 flex-col items-center justify-center gap-1 px-1 pt-1.5 pb-1 text-[11px] font-medium transition-colors ${
      active ? 'text-indigo-600' : 'text-slate-500 active:text-slate-900'
    }`;

  return (
    <MobileHubContext.Provider value={{ overview, loading, error, refreshOverview }}>
      <div className="mobile-hub flex h-[100dvh] w-full flex-col bg-[#F7F8FA] text-slate-900 antialiased">
        <main className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain">
          <Suspense fallback={<div className="p-6 text-center text-sm text-slate-400">Lade …</div>}>
            <Outlet />
          </Suspense>
        </main>

        <nav
          aria-label="Hauptnavigation"
          className="shrink-0 border-t border-slate-200/90 bg-white/95 backdrop-blur-sm pb-[env(safe-area-inset-bottom)]"
        >
          <div className="mx-auto flex max-w-xl items-stretch">
            <NavLink to="/m/heute" className={({ isActive }) => navClass(isActive)}>
              {({ isActive }) => (
                <>
                  <span className="relative flex items-center justify-center">
                    <IconHeute active={isActive} />
                  </span>
                  <span>Heute</span>
                </>
              )}
            </NavLink>

            <NavLink to="/m/replies" className={() => navClass(isRepliesActive)}>
              <span className="relative flex items-center justify-center">
                <IconAntworten active={isRepliesActive} />
                <TabBadge count={unansweredCount} tone="indigo" />
              </span>
              <span>Antworten</span>
            </NavLink>

            <NavLink to="/m/crm" className={({ isActive }) => navClass(isActive)}>
              {({ isActive }) => (
                <>
                  <span className="relative flex items-center justify-center">
                    <IconCrm active={isActive} />
                    <TabBadge count={overdueCount} tone="rose" />
                  </span>
                  <span>CRM</span>
                </>
              )}
            </NavLink>

            <NavLink to="/m/zahlen" className={({ isActive }) => navClass(isActive)}>
              {({ isActive }) => (
                <>
                  <span className="relative flex items-center justify-center">
                    <IconZahlen active={isActive} />
                  </span>
                  <span>Zahlen</span>
                </>
              )}
            </NavLink>
          </div>
        </nav>
      </div>
    </MobileHubContext.Provider>
  );
}
