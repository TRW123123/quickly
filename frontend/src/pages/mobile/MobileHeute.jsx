import { useId } from 'react';
import { Link } from 'react-router-dom';
import { MobileHeader, useMobileHub } from './MobileShell';
import { formatEur, formatInt, formatPct, formatShortDate, formatTodayLabel } from './mobileFormat';

function ChevronRight({ className = 'text-slate-400' }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={`h-4 w-4 shrink-0 ${className}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}

/** Smooth 7-day UTM click sparkline for the dark hero card. */
function UtmSparkline({ rows }) {
  const uid = useId().replace(/:/g, '');
  if (!Array.isArray(rows) || rows.length < 2) return null;

  const values = rows.map((r) => Math.max(0, Number(r.total) || 0));
  const maxVal = Math.max(1, ...values);
  const w = 108;
  const h = 34;
  const padX = 4;
  const padY = 5;
  const innerW = w - padX * 2;
  const innerH = h - padY * 2;

  const pts = values.map((v, idx) => {
    const x = padX + (idx / (values.length - 1)) * innerW;
    const y = padY + (1 - v / maxVal) * innerH;
    return [x, y];
  });

  // Smooth Catmull-Rom-like quadratic/cubic path
  let linePath = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x0, y0] = pts[i];
    const [x1, y1] = pts[i + 1];
    const cx = ((x0 + x1) / 2).toFixed(1);
    linePath += ` C${cx},${y0.toFixed(1)} ${cx},${y1.toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`;
  }

  const areaPath = `${linePath} L${pts[pts.length - 1][0].toFixed(1)},${h} L${pts[0][0].toFixed(1)},${h} Z`;
  const [lastX, lastY] = pts[pts.length - 1];
  const gradId = `spark-${uid}`;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-[34px] w-[108px] overflow-visible" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#34d399" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#34d399" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#${gradId})`} />
      <path
        d={linePath}
        fill="none"
        stroke="#34d399"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx={lastX} cy={lastY} r="3" fill="#34d399" stroke="#0B0F19" strokeWidth="1.75" />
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
  const totalClicks7d = clicks7d.reduce((sum, r) => sum + (Number(r.total) || 0), 0);
  const clicksDateRange =
    clicks7d.length > 0
      ? `${formatShortDate(clicks7d[0].date)} – ${formatShortDate(clicks7d[clicks7d.length - 1].date)}`
      : '';
  const openDealsAndOffers = (Number(crm.open_deals_count) || 0) + (Number(crm.open_offers_count) || 0);

  const kkPdfPct = formatPct(kikarte.pdfs_14d, kikarte.comments_14d);
  const kkWarmPct = formatPct(kikarte.warm_leads, kikarte.pdfs_14d);

  return (
    <div className="pb-8">
      <MobileHeader
        title="Heute"
        subtitle={formatTodayLabel()}
        onRefresh={() => refreshOverview({ force: true })}
        refreshing={loading}
      />

      <div className="mx-auto max-w-xl space-y-5 px-4 pt-4">
        {error && (
          <div className="rounded-2xl border border-rose-200/80 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {warnings.length > 0 && (
          <div className="rounded-2xl border border-amber-200/80 bg-amber-50/90 px-4 py-3 text-xs leading-relaxed text-amber-900">
            <span className="font-semibold">Hinweis:</span> {warnings.join(' · ')}
          </div>
        )}

        {/* 1. Executive Hero: Profilfoto-KI Umsatz + 7T UTM-Sparkline */}
        <section
          aria-label="Profilfoto-KI Umsatz"
          className="relative overflow-hidden rounded-[22px] bg-[#0B0F19] px-5 py-5 text-white ring-1 ring-white/[0.08]"
          style={{ boxShadow: 'var(--m-shadow-hero)' }}
        >
          <div
            className="pointer-events-none absolute -right-14 -top-16 h-44 w-44 rounded-full bg-emerald-400/[0.08] blur-3xl"
            aria-hidden="true"
          />

          <div className="relative flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
              <h2 className="text-[12.5px] font-medium text-slate-400">
                Profilfoto-KI · Umsatz
              </h2>
            </div>
            <Link
              to="/m/zahlen"
              className="-mr-1.5 -my-2 inline-flex min-h-[44px] items-center gap-0.5 px-2 text-[13px] font-medium text-emerald-400 transition-opacity active:opacity-70"
            >
              <span>Zahlen</span>
              <ChevronRight className="text-emerald-400" />
            </Link>
          </div>

          {!overview && loading ? (
            <div className="mt-4 space-y-3">
              <div className="h-9 w-40 animate-pulse rounded-lg bg-white/10" />
              <div className="h-4 w-28 animate-pulse rounded bg-white/[0.06]" />
            </div>
          ) : !revenue.available ? (
            <p className="mt-4 text-sm text-slate-400">Umsatzdaten aktuell nicht erreichbar.</p>
          ) : (
            <>
              <div className="relative mt-2.5 flex items-end justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-[38px] font-semibold leading-none tracking-[-0.03em] text-white tabular-nums">
                    {formatEur(revenue.total_eur)}
                  </div>
                  <div
                    className={`mt-2.5 flex items-center gap-2 text-[13px] font-medium tabular-nums ${
                      Number(revenue.eur_30d) > 0 ? 'text-emerald-400' : 'text-slate-400'
                    }`}
                  >
                    <span>30 Tage: {formatEur(revenue.eur_30d)}</span>
                  </div>
                </div>

                {clicks7d.length >= 2 && (
                  <Link
                    to="/m/zahlen"
                    className="mobile-press flex shrink-0 flex-col items-end gap-1 rounded-2xl bg-white/[0.04] px-3 py-2 ring-1 ring-white/[0.08] active:bg-white/[0.08]"
                  >
                    <UtmSparkline rows={clicks7d} />
                    <span className="text-[10.5px] font-medium text-slate-400 tabular-nums">
                      7T UTM · <span className="font-semibold text-white">{formatInt(totalClicks7d)}</span>
                    </span>
                  </Link>
                )}
              </div>

              <div className="relative mt-5 grid grid-cols-3 gap-3 border-t border-white/[0.08] pt-4">
                <div>
                  <div className="text-[11.5px] text-slate-400">Kunden</div>
                  <div className="mt-1 text-[15px] font-semibold text-white tabular-nums">
                    {formatInt(revenue.paying_customers)}
                  </div>
                </div>
                <div>
                  <div className="text-[11.5px] text-slate-400">30T Käufe</div>
                  <div className="mt-1 text-[15px] font-semibold text-white tabular-nums">
                    {formatInt(revenue.orders_30d)}
                  </div>
                </div>
                <div>
                  <div className="text-[11.5px] text-slate-400">Ø Warenkorb</div>
                  <div className="mt-1 text-[15px] font-semibold text-emerald-300 tabular-nums">
                    {formatEur(revenue.avg_eur)}
                  </div>
                </div>
              </div>
            </>
          )}
        </section>

        {/* 2. Handlungsbedarf — 3 direkt antippbare Tagespuls-Zeilen */}
        <section aria-label="Handlungsbedarf">
          <div className="mb-2 flex items-baseline justify-between px-1">
            <h2 className="text-[13px] font-semibold tracking-[-0.01em] text-slate-500">
              Handlungsbedarf
            </h2>
            {overview && (
              <span className="text-[12px] text-slate-400 tabular-nums">
                {formatInt(quickly.sent_today)} gesendet · {formatInt(quickly.active_campaigns)} Kamp.
              </span>
            )}
          </div>

          <div className="mobile-card divide-y divide-slate-900/[0.05] overflow-hidden rounded-[20px]">
            <Link
              to="/m/replies"
              className="flex min-h-[72px] items-center justify-between gap-3 px-4 py-3.5 transition-colors active:bg-slate-50"
            >
              <div className="flex min-w-0 items-center gap-3.5">
                <span
                  className={`h-2.5 w-2.5 shrink-0 rounded-full ${
                    quickly.unanswered_count > 0
                      ? 'bg-indigo-600 ring-4 ring-indigo-600/15'
                      : 'bg-slate-200'
                  }`}
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <div className="truncate text-[15px] font-semibold tracking-[-0.01em] text-slate-950">
                    Unbeantwortete Antworten
                  </div>
                  <p className="mt-0.5 truncate text-[12.5px] text-slate-500">
                    Offene Threads
                    {quickly.positive_count > 0 && (
                      <span className="font-medium text-emerald-700 tabular-nums">
                        {' '}· {formatInt(quickly.positive_count)} positiv
                      </span>
                    )}
                  </p>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span
                  className={`text-[22px] font-semibold tracking-[-0.02em] tabular-nums ${
                    quickly.unanswered_count > 0 ? 'text-indigo-600' : 'text-slate-300'
                  }`}
                >
                  {overview ? formatInt(quickly.unanswered_count) : '—'}
                </span>
                <ChevronRight className="text-slate-300" />
              </div>
            </Link>

            <Link
              to="/m/crm?tab=overdue"
              className="flex min-h-[72px] items-center justify-between gap-3 px-4 py-3.5 transition-colors active:bg-slate-50"
            >
              <div className="flex min-w-0 items-center gap-3.5">
                <span
                  className={`h-2.5 w-2.5 shrink-0 rounded-full ${
                    !crm.available
                      ? 'bg-slate-200'
                      : crm.overdue_count > 0
                        ? 'bg-rose-600 ring-4 ring-rose-600/15'
                        : 'bg-emerald-500 ring-4 ring-emerald-500/15'
                  }`}
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <div className="truncate text-[15px] font-semibold tracking-[-0.01em] text-slate-950">
                    Überfällig im CRM
                  </div>
                  <p className="mt-0.5 truncate text-[12.5px] text-slate-500 tabular-nums">
                    {crm.available ? (
                      <>
                        {crm.overdue_count > 0
                          ? `${formatInt(crm.overdue_count)} überfällige Follow-ups`
                          : crm.open_tasks_count > 0
                            ? `${formatInt(crm.open_tasks_count)} offene Aufgaben`
                            : 'Alles im Plan'}
                        {crm.overdue_count > 0 && crm.open_tasks_count > 0 && (
                          <span> · {formatInt(crm.open_tasks_count)} Aufgaben</span>
                        )}
                        {crm.today_count > 0 && (
                          <span className="font-medium text-amber-700">
                            {' '}· +{formatInt(crm.today_count)} heute
                          </span>
                        )}
                      </>
                    ) : (
                      'CRM aktuell nicht erreichbar'
                    )}
                  </p>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span
                  className={`text-[22px] font-semibold tracking-[-0.02em] tabular-nums ${
                    !crm.available
                      ? 'text-slate-300'
                      : crm.overdue_count > 0
                        ? 'text-rose-600'
                        : 'text-emerald-600'
                  }`}
                >
                  {overview && crm.available ? formatInt(crm.overdue_count) : '—'}
                </span>
                <ChevronRight className="text-slate-300" />
              </div>
            </Link>

            <Link
              to="/m/crm?tab=deals"
              className="flex min-h-[72px] items-center justify-between gap-3 px-4 py-3.5 transition-colors active:bg-slate-50"
            >
              <div className="flex min-w-0 items-center gap-3.5">
                <span
                  className={`h-2.5 w-2.5 shrink-0 rounded-full ${
                    crm.available && openDealsAndOffers > 0
                      ? 'bg-slate-900 ring-4 ring-slate-900/10'
                      : 'bg-slate-200'
                  }`}
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <div className="truncate text-[15px] font-semibold tracking-[-0.01em] text-slate-950">
                    Offene Deals &amp; Angebote
                  </div>
                  <p className="mt-0.5 truncate text-[12.5px] text-slate-500 tabular-nums">
                    {crm.available
                      ? `${formatInt(crm.open_deals_count)} Deals (${formatEur(crm.open_deals_value)}) · ${formatInt(crm.open_offers_count)} Angebote`
                      : 'CRM aktuell nicht erreichbar'}
                  </p>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span className="text-[22px] font-semibold tracking-[-0.02em] text-slate-950 tabular-nums">
                  {overview && crm.available ? formatInt(openDealsAndOffers) : '—'}
                </span>
                <ChevronRight className="text-slate-300" />
              </div>
            </Link>
          </div>
        </section>

        {/* 3. KI-Karte Mini-Trichter (komplett antippbar -> Zahlen) */}
        <Link
          to="/m/zahlen"
          aria-label="KI-Karte Mini-Trichter öffnen"
          className="mobile-card mobile-press block rounded-[20px] p-4"
        >
          <div className="mb-3.5 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-semibold tracking-[-0.01em] text-slate-950">
                KI-Karte Trichter
              </h2>
              <p className="mt-0.5 text-[12px] text-slate-500">Letzte 14 Tage</p>
            </div>
            <span className="inline-flex items-center gap-0.5 text-[13px] font-medium text-indigo-600">
              <span>Details</span>
              <ChevronRight className="text-indigo-500" />
            </span>
          </div>

          {!kikarte.available ? (
            <p className="text-sm text-slate-500">KI-Karte Daten aktuell nicht erreichbar.</p>
          ) : (
            <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-1.5 text-center">
              <div className="rounded-2xl bg-[#F6F7F9] px-2 py-3 ring-1 ring-inset ring-slate-900/[0.04]">
                <div className="text-[21px] font-semibold tracking-[-0.02em] text-slate-950 tabular-nums">
                  {formatInt(kikarte.comments_14d)}
                </div>
                <div className="mt-0.5 text-[11.5px] font-medium text-slate-500">Kommentare</div>
              </div>

              <div className="flex flex-col items-center px-0.5">
                <span className="text-[11px] text-slate-300" aria-hidden="true">→</span>
                {kkPdfPct && (
                  <span className="mt-0.5 text-[10.5px] font-semibold text-slate-500 tabular-nums">
                    {kkPdfPct}
                  </span>
                )}
              </div>

              <div className="rounded-2xl bg-[#F6F7F9] px-2 py-3 ring-1 ring-inset ring-slate-900/[0.04]">
                <div className="text-[21px] font-semibold tracking-[-0.02em] text-indigo-600 tabular-nums">
                  {formatInt(kikarte.pdfs_14d)}
                </div>
                <div className="mt-0.5 text-[11.5px] font-medium text-slate-500">PDF</div>
              </div>

              <div className="flex flex-col items-center px-0.5">
                <span className="text-[11px] text-slate-300" aria-hidden="true">→</span>
                {kkWarmPct && (
                  <span className="mt-0.5 text-[10.5px] font-semibold text-slate-500 tabular-nums">
                    {kkWarmPct}
                  </span>
                )}
              </div>

              <div className="rounded-2xl bg-[#F6F7F9] px-2 py-3 ring-1 ring-inset ring-slate-900/[0.04]">
                <div className="text-[21px] font-semibold tracking-[-0.02em] text-emerald-600 tabular-nums">
                  {formatInt(kikarte.warm_leads)}
                </div>
                <div className="mt-0.5 text-[11.5px] font-medium text-slate-500">Warm</div>
              </div>
            </div>
          )}
        </Link>

        {/* 4. 7-Tage-UTM-Übersicht */}
        <section aria-label="UTM-Klicks 7 Tage" className="mobile-card rounded-[20px] p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="min-w-0">
              <h2 className="text-[15px] font-semibold tracking-[-0.01em] text-slate-950">
                UTM-Klicks
              </h2>
              <p className="mt-0.5 truncate text-[12px] text-slate-500 tabular-nums">
                Letzte 7 Tage{clicksDateRange ? ` · ${clicksDateRange}` : ''}
              </p>
            </div>
            <Link
              to="/m/zahlen"
              className="-mr-1.5 inline-flex min-h-[44px] items-center gap-0.5 px-2 text-[13px] font-medium text-indigo-600 active:opacity-70"
            >
              <span>Alle</span>
              <ChevronRight className="text-indigo-500" />
            </Link>
          </div>

          {clicks7d.length === 0 ? (
            <p className="text-sm text-slate-500">Keine Klickdaten für die letzten 7 Tage.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-[12.5px] tabular-nums">
                <thead>
                  <tr className="border-b border-slate-900/[0.06] text-[11px] font-medium text-slate-400">
                    <th className="pb-2 pr-2 text-left font-medium">Datum</th>
                    <th className="pb-2 px-1.5 text-right font-medium">KI-Auto</th>
                    <th className="pb-2 px-1.5 text-right font-medium">Profilf.</th>
                    <th className="pb-2 px-1.5 text-right font-medium">Autoh.</th>
                    <th className="pb-2 pl-2 text-right font-medium">Gesamt</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-900/[0.04]">
                  {clicks7d.map((row) => {
                    const total = Number(row.total) || 0;
                    const barPct = total > 0 ? Math.max(8, Math.round((total / maxClickTotal) * 100)) : 0;
                    return (
                      <tr key={row.date}>
                        <td className="py-2.5 pr-2 font-medium text-slate-700">
                          {formatShortDate(row.date)}
                        </td>
                        <td className="py-2.5 px-1.5 text-right text-slate-600">
                          {row.ki_automatisieren ? formatInt(row.ki_automatisieren) : <span className="text-slate-300">–</span>}
                        </td>
                        <td className="py-2.5 px-1.5 text-right text-slate-600">
                          {row.profilfoto ? formatInt(row.profilfoto) : <span className="text-slate-300">–</span>}
                        </td>
                        <td className="py-2.5 px-1.5 text-right text-slate-600">
                          {row.autohaus ? formatInt(row.autohaus) : <span className="text-slate-300">–</span>}
                        </td>
                        <td className="py-2.5 pl-2">
                          <div className="flex items-center justify-end gap-2">
                            <div className="h-[5px] w-12 overflow-hidden rounded-full bg-slate-100">
                              {barPct > 0 && (
                                <div
                                  className="h-full rounded-full bg-slate-900"
                                  style={{ width: `${barPct}%` }}
                                />
                              )}
                            </div>
                            <span
                              className={`w-6 text-right font-semibold ${
                                total > 0 ? 'text-slate-950' : 'text-slate-300'
                              }`}
                            >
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
      </div>
    </div>
  );
}
