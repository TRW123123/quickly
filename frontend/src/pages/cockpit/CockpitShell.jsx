import { Suspense } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { MobileHubContext, useHubOverviewState } from '../mobile/MobileShell';
import { CockpitViewContext } from '../mobile/cockpitView';
import { formatTodayLabel } from '../mobile/mobileFormat';

const DESKTOP_VIEW = { desktop: true };

const TABS = [
  { to: '/cockpit/heute', label: 'Heute' },
  { to: '/cockpit/antworten', label: 'Antworten', badge: 'unanswered', tone: 'indigo' },
  { to: '/cockpit/crm', label: 'CRM', badge: 'overdue', tone: 'rose' },
  { to: '/cockpit/zahlen', label: 'Zahlen' },
  { to: '/cockpit/gehirn', label: 'Gehirn' },
];

function Badge({ count, tone }) {
  if (!count || count <= 0) return null;
  const bg = tone === 'rose' ? 'bg-rose-600' : 'bg-indigo-600';
  return (
    <span className={`ml-2 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 text-[10.5px] font-semibold leading-none text-white tabular-nums ${bg}`}>
      {count > 99 ? '99+' : count}
    </span>
  );
}

/** Desktop command center: same data + actions as /m/*, laid out for wide screens. */
export default function CockpitShell() {
  const location = useLocation();
  const { overview, loading, error, refreshOverview } = useHubOverviewState();

  const counts = {
    unanswered: overview?.quickly?.unanswered_count || 0,
    overdue: overview?.crm?.available ? overview?.crm?.overdue_count || 0 : 0,
  };
  // Split view (list + detail) manages its own scrolling.
  const splitView = location.pathname.startsWith('/cockpit/antworten');

  return (
    <MobileHubContext.Provider value={{ overview, loading, error, refreshOverview }}>
      <CockpitViewContext.Provider value={DESKTOP_VIEW}>
        <div className="mobile-hub cockpit-desktop flex min-h-0 flex-1 flex-col bg-[#F4F5F7] text-slate-950 antialiased">
          <nav
            aria-label="Cockpit-Navigation"
            className="shrink-0 border-b border-slate-900/[0.07] bg-white"
          >
            <div className="mx-auto flex max-w-[1600px] items-center justify-between gap-4 px-4 lg:px-8">
              <div className="flex items-center gap-1 overflow-x-auto no-scrollbar">
                <span className="mr-4 hidden text-[15px] font-semibold tracking-[-0.01em] text-slate-950 sm:inline">
                  Cockpit
                </span>
                {TABS.map((t) => (
                  <NavLink
                    key={t.to}
                    to={t.to}
                    className={({ isActive }) =>
                      `relative inline-flex h-12 shrink-0 items-center px-3.5 text-[13.5px] transition-colors ${
                        isActive
                          ? 'font-semibold text-indigo-600 after:absolute after:inset-x-3 after:bottom-0 after:h-[2px] after:rounded-full after:bg-indigo-600'
                          : 'font-medium text-slate-500 hover:text-slate-900'
                      }`
                    }
                  >
                    {t.label}
                    {t.badge && <Badge count={counts[t.badge]} tone={t.tone} />}
                  </NavLink>
                ))}
              </div>
              <span className="hidden shrink-0 text-[12.5px] text-slate-400 md:inline">
                {formatTodayLabel()}
              </span>
            </div>
          </nav>

          <main
            className={`min-h-0 flex-1 ${
              splitView ? 'flex flex-col overflow-hidden' : 'overflow-y-auto overscroll-y-contain'
            }`}
          >
            <Suspense
              fallback={<div className="px-4 py-12 text-center text-sm text-slate-400">Lade …</div>}
            >
              <Outlet />
            </Suspense>
          </main>
        </div>
      </CockpitViewContext.Provider>
    </MobileHubContext.Provider>
  );
}
