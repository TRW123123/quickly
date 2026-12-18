import { Link } from 'react-router-dom';
import { MobileHeader, useMobileHub } from './MobileShell';
import { formatEur, formatInt, formatShortDate, formatTodayLabel } from './mobileFormat';

function ChevronRight() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4 shrink-0 text-slate-400" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}

export default function MobileHeute() {
  const { overview, loading, error, refreshOverview } = useMobileHub();

  const quickly = overview?.quickly || { unanswered_count: 0, positive_count: 0, sent_today: 0, active_campaigns: 0 };
  const crm = overview?.crm || { available: false, overdue_count: 0, today_count: 0, open_tasks_count: 0, open_deals_count: 0, open_deals_value: 0, open_offers_count: 0 };
  const revenue = overview?.revenue || { available: false, total_eur: 0, paying_customers: 0, avg_eur: 0, orders_30d: 0, eur_30d: 0 };
  const clicks7d = Array.isArray(overview?.clicks_7d) ? overview.clicks_7d : [];
  const kikarte = overview?.kikarte || { available: false, comments_14d: 0, pdfs_14d: 0, warm_leads: 0 };
  const warnings = Array.isArray(overview?.warnings) ? overview.warnings.filter(Boolean) : [];

  const maxClickTotal = Math.max(1, ...clicks7d.map((r) => Number(r.total) || 0));
  const openDealsAndOffers = (Number(crm.open_deals_count) || 0) + (Number(crm.open_offers_count) || 0);

  return (
    <div className="pb-6">
      <MobileHeader
        title="Heute"
        subtitle={formatTodayLabel()}
        onRefresh={refreshOverview}
        refreshing={loading}
      />

      <div className="mx-auto max-w-xl space-y-5 px-4 pt-4">
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        {warnings.length > 0 && (
          <div className="rounded-xl border border-amber-200/90 bg-amber-50/90 px-3.5 py-2.5 text-xs leading-relaxed text-amber-900">
            <span className="font-semibold">Hinweis:</span> {warnings.join(' · ')}
          </div>
        )}

        {/* 1. Handlungsbedarf — 3 direkt antippbare Kacheln */}
        <section aria-label="Handlungsbedarf">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Handlungsbedarf</h2>
            {overview && (
              <span className="text-xs text-slate-500 tabular-nums">
                {formatInt(quickly.sent_today)} gesendet · {formatInt(quickly.active_campaigns)} Kamp.
              </span>
            )}
          </div>

          <div className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <Link
              to="/m/replies"
              className="flex min-h-[64px] items-center justify-between gap-3 px-4 py-3 transition-colors active:bg-slate-50"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-[15px] font-semibold text-slate-900">Unbeantwortete Antworten</span>
                  {quickly.positive_count > 0 && (
                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 tabular-nums">
                      {formatInt(quickly.positive_count)} positiv
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-xs text-slate-500">Offene E-Mail-Threads in Quickly</p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span
                  className={`text-2xl font-bold tracking-tight tabular-nums ${
                    quickly.unanswered_count > 0 ? 'text-indigo-600' : 'text-slate-400'
                  }`}
                >
                  {overview ? formatInt(quickly.unanswered_count) : '—'}
                </span>
                <ChevronRight />
              </div>
            </Link>

            <Link
              to="/m/crm?tab=overdue"
              className="flex min-h-[64px] items-center justify-between gap-3 px-4 py-3 transition-colors active:bg-slate-50"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-[15px] font-semibold text-slate-900">Überfällig im CRM</span>
                  {crm.available && crm.today_count > 0 && (
                    <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700 tabular-nums">
                      +{formatInt(crm.today_count)} heute
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-xs text-slate-500">
                  {crm.available
                    ? `${formatInt(crm.open_tasks_count)} offene Aufgaben`
                    : 'CRM aktuell nicht erreichbar'}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span
                  className={`text-2xl font-bold tracking-tight tabular-nums ${
                    !crm.available
                      ? 'text-slate-300'
                      : crm.overdue_count > 0
                        ? 'text-rose-600'
                        : 'text-emerald-600'
                  }`}
                >
                  {overview && crm.available ? formatInt(crm.overdue_count) : '—'}
                </span>
                <ChevronRight />
              </div>
            </Link>

            <Link
              to="/m/crm?tab=deals"
              className="flex min-h-[64px] items-center justify-between gap-3 px-4 py-3 transition-colors active:bg-slate-50"
            >
              <div className="min-w-0">
                <span className="block text-[15px] font-semibold text-slate-900">Offene Deals &amp; Angebote</span>
                <p className="mt-0.5 text-xs text-slate-500 tabular-nums">
                  {crm.available
                    ? `${formatInt(crm.open_deals_count)} Deals (${formatEur(crm.open_deals_value)}) · ${formatInt(crm.open_offers_count)} Angebote`
                    : 'CRM aktuell nicht erreichbar'}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span className="text-2xl font-bold tracking-tight text-slate-900 tabular-nums">
                  {overview && crm.available ? formatInt(openDealsAndOffers) : '—'}
                </span>
                <ChevronRight />
              </div>
            </Link>
          </div>
        </section>

        {/* 2. Profilfoto-KI Umsatz */}
        <section aria-label="Profilfoto-KI Umsatz" className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex items-baseline justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Profilfoto-KI Umsatz</h2>
            <Link to="/m/zahlen" className="flex min-h-[32px] items-center text-xs font-medium text-indigo-600">
              Funnel ›
            </Link>
          </div>

          {!overview && loading ? (
            <p className="mt-3 text-sm text-slate-400">Lade Umsatz …</p>
          ) : !revenue.available ? (
            <p className="mt-2 text-sm text-slate-500">Umsatzdaten aktuell nicht erreichbar.</p>
          ) : (
            <>
              <div className="mt-2 flex items-baseline gap-3">
                <span className="text-3xl font-bold tracking-tight text-slate-900 tabular-nums">
                  {formatEur(revenue.total_eur)}
                </span>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 tabular-nums">
                  30T: {formatEur(revenue.eur_30d)}
                </span>
              </div>
              <div className="mt-3 grid grid-cols-3 gap-2 border-t border-slate-100 pt-3 text-xs">
                <div>
                  <div className="text-slate-500">Kunden</div>
                  <div className="mt-0.5 text-sm font-semibold text-slate-900 tabular-nums">
                    {formatInt(revenue.paying_customers)}
                  </div>
                </div>
                <div>
                  <div className="text-slate-500">30T Käufe</div>
                  <div className="mt-0.5 text-sm font-semibold text-slate-900 tabular-nums">
                    {formatInt(revenue.orders_30d)}
                  </div>
                </div>
                <div>
                  <div className="text-slate-500">Ø Wert</div>
                  <div className="mt-0.5 text-sm font-semibold text-slate-900 tabular-nums">
                    {formatEur(revenue.avg_eur)}
                  </div>
                </div>
              </div>
            </>
          )}
        </section>

        {/* 3. Kompakte 7-Tage-UTM-Klick-Tabelle */}
        <section aria-label="UTM-Klicks 7 Tage" className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">UTM-Klicks · 7 Tage</h2>
            <Link to="/m/zahlen" className="flex min-h-[32px] items-center text-xs font-medium text-indigo-600">
              14 Tage ›
            </Link>
          </div>

          {clicks7d.length === 0 ? (
            <p className="text-sm text-slate-500">Keine Klickdaten für die letzten 7 Tage.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead>
                  <tr className="border-b border-slate-100 text-[11px] font-medium text-slate-400">
                    <th className="pb-2 pr-2 text-left font-medium">Datum</th>
                    <th className="pb-2 px-1.5 text-right font-medium">KI-Auto</th>
                    <th className="pb-2 px-1.5 text-right font-medium">Profilf.</th>
                    <th className="pb-2 px-1.5 text-right font-medium">Autoh.</th>
                    <th className="pb-2 pl-2 text-right font-medium">Σ</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100/80">
                  {clicks7d.map((row) => {
                    const total = Number(row.total) || 0;
                    const barPct = total > 0 ? Math.max(6, Math.round((total / maxClickTotal) * 100)) : 0;
                    return (
                      <tr key={row.date}>
                        <td className="py-2 pr-2 font-medium text-slate-700">{formatShortDate(row.date)}</td>
                        <td className="py-2 px-1.5 text-right text-slate-600">
                          {row.ki_automatisieren ? formatInt(row.ki_automatisieren) : '·'}
                        </td>
                        <td className="py-2 px-1.5 text-right text-slate-600">
                          {row.profilfoto ? formatInt(row.profilfoto) : '·'}
                        </td>
                        <td className="py-2 px-1.5 text-right text-slate-600">
                          {row.autohaus ? formatInt(row.autohaus) : '·'}
                        </td>
                        <td className="py-2 pl-2">
                          <div className="flex items-center justify-end gap-2">
                            <div className="h-1.5 w-12 overflow-hidden rounded-full bg-slate-100">
                              {barPct > 0 && (
                                <div
                                  className="h-full rounded-full bg-indigo-500"
                                  style={{ width: `${barPct}%` }}
                                />
                              )}
                            </div>
                            <span className={`w-6 text-right font-semibold ${total > 0 ? 'text-slate-900' : 'text-slate-300'}`}>
                              {formatInt(total)}
                            </span>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* 4. KI-Karte Puls */}
        <section aria-label="KI-Karte Puls" className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex items-baseline justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">KI-Karte Puls · 14 Tage</h2>
            <Link to="/m/zahlen" className="flex min-h-[32px] items-center text-xs font-medium text-indigo-600">
              Trichter ›
            </Link>
          </div>

          {!kikarte.available ? (
            <p className="text-sm text-slate-500">KI-Karte Daten aktuell nicht erreichbar.</p>
          ) : (
            <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-1 text-center">
              <div className="py-1">
                <div className="text-xl font-bold text-slate-900 tabular-nums">{formatInt(kikarte.comments_14d)}</div>
                <div className="mt-0.5 text-[11px] text-slate-500">Kommentare</div>
              </div>
              <span className="text-sm text-slate-300" aria-hidden="true">→</span>
              <div className="py-1">
                <div className="text-xl font-bold text-indigo-600 tabular-nums">{formatInt(kikarte.pdfs_14d)}</div>
                <div className="mt-0.5 text-[11px] text-slate-500">PDF</div>
              </div>
              <span className="text-sm text-slate-300" aria-hidden="true">→</span>
              <div className="py-1">
                <div className="text-xl font-bold text-emerald-600 tabular-nums">{formatInt(kikarte.warm_leads)}</div>
                <div className="mt-0.5 text-[11px] text-slate-500">Warm</div>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
