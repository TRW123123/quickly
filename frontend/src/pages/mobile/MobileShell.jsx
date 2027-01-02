import { Suspense, createContext, useCallback, useContext, useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { api } from '../../api';
import { useCockpitView } from './cockpitView';
import {
  MOBILE_CACHE_KEYS,
  fetchCached,
  getCached,
  isFresh,
  subscribeCache,
} from './mobileCache';

export const MobileHubContext = createContext({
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
    <svg
      viewBox="0 0 24 24"
      className="h-[21px] w-[21px]"
      fill="none"
      stroke="currentColor"
      strokeWidth={active ? 2.1 : 1.65}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.75" fill={active ? 'currentColor' : 'none'} fillOpacity={active ? 0.14 : 0} />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.75" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.75" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.75" fill={active ? 'currentColor' : 'none'} fillOpacity={active ? 0.14 : 0} />
    </svg>
  );
}

function IconAntworten({ active }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-[21px] w-[21px]"
      fill="none"
      stroke="currentColor"
      strokeWidth={active ? 2.1 : 1.65}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path
        d="M4 6h16a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z"
        fill={active ? 'currentColor' : 'none'}
        fillOpacity={active ? 0.12 : 0}
      />
      <path d="m22 8-10 6L2 8" />
    </svg>
  );
}

function IconCrm({ active }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-[21px] w-[21px]"
      fill="none"
      stroke="currentColor"
      strokeWidth={active ? 2.1 : 1.65}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path
        d="M20.5 12v6.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2H15"
        fill={active ? 'currentColor' : 'none'}
        fillOpacity={active ? 0.1 : 0}
      />
      <path d="m9 11.5 3 3L21 5.5" />
    </svg>
  );
}

function IconZahlen({ active }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-[21px] w-[21px]"
      fill="none"
      stroke="currentColor"
      strokeWidth={active ? 2.1 : 1.65}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M3.5 3.5v17h17" />
      <path d="M8.5 17v-4.5" />
      <path d="M13.5 17V9.5" />
      <path d="M18.5 17V6" />
    </svg>
  );
}

function IconGehirn({ active }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-[21px] w-[21px]"
      fill="none"
      stroke="currentColor"
      strokeWidth={active ? 2.1 : 1.65}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="5.5" r="2.25" fill={active ? 'currentColor' : 'none'} fillOpacity={active ? 0.16 : 0} />
      <circle cx="5.5" cy="17.5" r="2.25" fill={active ? 'currentColor' : 'none'} fillOpacity={active ? 0.16 : 0} />
      <circle cx="18.5" cy="17.5" r="2.25" fill={active ? 'currentColor' : 'none'} fillOpacity={active ? 0.16 : 0} />
      <circle cx="12" cy="12.5" r="2.25" fill={active ? 'currentColor' : 'none'} fillOpacity={active ? 0.16 : 0} />
      <path d="M12 7.75v2.5" />
      <path d="M10.2 13.8 7.3 16.2" />
      <path d="M13.8 13.8 16.7 16.2" />
    </svg>
  );
}

export function IconSettings() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-[20px] w-[20px]"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
    </svg>
  );
}

export function IconRefresh({ spinning }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={`h-[19px] w-[19px] ${spinning ? 'animate-spin' : ''}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M21 12a9 9 0 1 1-2.64-6.36" />
      <path d="M21 3v6h-6" />
    </svg>
  );
}

/** Shared sticky top header for mobile tabs with frosted glass, hairline border, refresh and settings. */
export function MobileHeader({ title, subtitle, onRefresh, refreshing = false, wide = false, children }) {
  const { desktop } = useCockpitView();
  const widthCls = desktop ? 'max-w-[1600px]' : wide ? 'max-w-6xl' : 'max-w-xl';
  return (
    <header
      className="mobile-glass-header sticky top-0 z-20"
      style={desktop ? undefined : { paddingTop: 'max(0.5rem, env(safe-area-inset-top))' }}
    >
      <div className={`mx-auto flex ${widthCls} items-center justify-between gap-2 px-4 ${desktop ? 'lg:px-8' : ''} py-2.5`}>
        <div className="min-w-0">
          <h1 className="truncate text-[21px] font-semibold leading-tight tracking-[-0.02em] text-slate-950">
            {title}
          </h1>
          {subtitle && (
            <p className="mt-0.5 truncate text-[12.5px] font-normal text-slate-500">{subtitle}</p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-0.5">
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              disabled={refreshing}
              aria-label="Aktualisieren"
              className="flex h-11 w-11 items-center justify-center rounded-full text-slate-600 transition-colors hover:bg-slate-900/[0.05] active:bg-slate-900/[0.06] disabled:opacity-45"
            >
              <IconRefresh spinning={refreshing} />
            </button>
          )}
          {!desktop && (
            <Link
              to="/m/settings"
              aria-label="Einstellungen"
              className="flex h-11 w-11 items-center justify-center rounded-full text-slate-600 transition-colors active:bg-slate-900/[0.06]"
            >
              <IconSettings />
            </Link>
          )}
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
      className={`absolute -right-2 -top-1 flex h-[17px] min-w-[17px] items-center justify-center rounded-full px-1 text-[10px] font-semibold leading-none ring-2 ring-white tabular-nums ${bg}`}
    >
      {label}
    </span>
  );
}

function NavTabItem({ active, icon, label, badgeCount = 0, badgeTone = 'indigo' }) {
  return (
    <>
      <span
        className={`relative flex h-7 w-12 items-center justify-center rounded-full transition-colors ${
          active ? 'bg-indigo-600/[0.11] text-indigo-600' : 'text-slate-500'
        }`}
      >
        {icon}
        <TabBadge count={badgeCount} tone={badgeTone} />
      </span>
      <span
        className={`text-[10.5px] leading-none tracking-[-0.01em] transition-colors ${
          active ? 'font-semibold text-indigo-600' : 'font-medium text-slate-500'
        }`}
      >
        {label}
      </span>
    </>
  );
}

/** Shared overview state (cache + 60s polling) for the phone shell and the desktop cockpit shell. */
export function useHubOverviewState() {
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
  return { overview, loading, error, refreshOverview };
}

/** 4-Tab Mobile Command Center Shell with Frosted-Glass Safe-Area Bottom Navigation. */
export default function MobileShell() {
  const location = useLocation();
  const { overview, loading, error, refreshOverview } = useHubOverviewState();

  const unansweredCount = overview?.quickly?.unanswered_count || 0;
  const overdueCount = overview?.crm?.available ? (overview?.crm?.overdue_count || 0) : 0;

  const isRepliesActive = location.pathname.startsWith('/m/replies');

  const navClass = () =>
    'flex min-h-[58px] flex-1 flex-col items-center justify-center gap-1 px-1 pt-1.5 pb-1 transition-opacity active:opacity-75';

  return (
    <MobileHubContext.Provider value={{ overview, loading, error, refreshOverview }}>
      <div className="mobile-hub flex h-[100dvh] w-full flex-col bg-[#F4F5F7] text-slate-950 antialiased">
        <main className="min-h-0 flex-1 overflow-y-auto overscroll-y-contain">
          <Suspense
            fallback={
              <div className="mx-auto max-w-xl px-4 py-12 text-center text-sm text-slate-400">
                Lade …
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </main>

        <nav
          aria-label="Hauptnavigation"
          className="mobile-glass-nav shrink-0"
          style={{ paddingBottom: 'max(0.25rem, env(safe-area-inset-bottom))' }}
        >
          <div className="mx-auto flex max-w-xl items-stretch">
            <NavLink to="/m/heute" className={navClass}>
              {({ isActive }) => (
                <NavTabItem
                  active={isActive}
                  icon={<IconHeute active={isActive} />}
                  label="Heute"
                />
              )}
            </NavLink>

            <NavLink to="/m/replies" className={navClass}>
              <NavTabItem
                active={isRepliesActive}
                icon={<IconAntworten active={isRepliesActive} />}
                label="Antworten"
                badgeCount={unansweredCount}
                badgeTone="indigo"
              />
            </NavLink>

            <NavLink to="/m/crm" className={navClass}>
              {({ isActive }) => (
                <NavTabItem
                  active={isActive}
                  icon={<IconCrm active={isActive} />}
                  label="CRM"
                  badgeCount={overdueCount}
                  badgeTone="rose"
                />
              )}
            </NavLink>

            <NavLink to="/m/zahlen" className={navClass}>
              {({ isActive }) => (
                <NavTabItem
                  active={isActive}
                  icon={<IconZahlen active={isActive} />}
                  label="Zahlen"
                />
              )}
            </NavLink>

            <NavLink to="/m/gehirn" className={navClass}>
              {({ isActive }) => (
                <NavTabItem
                  active={isActive}
                  icon={<IconGehirn active={isActive} />}
                  label="Gehirn"
                />
              )}
            </NavLink>
          </div>
        </nav>
      </div>
    </MobileHubContext.Provider>
  );
}
