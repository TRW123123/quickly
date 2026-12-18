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

/** Crisp 7-day UTM click sparkline for the dark hero card. */
function UtmSparkline({ rows }) {
  const uid = useId().replace(/:/g, '');
  if (!Array.isArray(rows) || rows.length < 2) return null;

  const values = rows.map((r) => Math.max(0, Number(r.total) || 0));
  const maxVal = Math.max(1, ...values);
  const w = 112;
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

  const linePath = pts
    .map(([x, y], idx) => `${idx === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`)
    .join(' ');
  const areaPath = `${linePath} L${pts[pts.length - 1][0].toFixed(1)},${h} L${pts[0][0].toFixed(1)},${h} Z`;
  const [lastX, lastY] = pts[pts.length - 1];
  const gradId = `spark-${uid}`;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-[34px] w-[112px] overflow-visible" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#34d399" stopOpacity="0.32" />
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
      <circle cx={lastX} cy={lastY} r="3" fill="#34d399" stroke="#020617" strokeWidth="1.5" />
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
    <div className="pb-6">
      <MobileHeader
        title="Heute"
        subtitle={formatTodayLabel()}
        onRefresh={() => refreshOverview({ force: true })}
        refreshing={loading}
      />

      <div className="mx-auto max-w-xl space-y-4 px-4 pt-4">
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

        {/* 1. Dunkle Hero-Anker-Karte: Profilfoto-KI Umsatz + 7T UTM-Sparkline */}
        <section
          aria-label="Profilfoto-KI Umsatz"
          className="relative overflow-hidden rounded-2xl bg-slate-950 px-5 py-5 text-white shadow-[0_10px_30px_-12px_rgba(15,23,42,0.45)]"
        >
          {/* Subtle emerald hairline glow at top */}
          <div
            className="pointer-events-none absolute inset-x-0 top-0 h-[2px] bg-gradient-to-r from-transparent via-emerald-400/80 to-transparent"
            aria-hidden="true"
          />
          <div
            className="pointer-events-none absolute -right-10 -top-12 h-36 w-36 rounded-full bg-emerald-500/10 blur-2xl"
            aria-hidden="true"
          />

          <div className="relative flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
              <h2 className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                Profilfoto-KI Umsatz
              </h2>
            </div>
            <Link
              to="/m/zahlen"
              className="inline-flex min-h-[32px] items-center gap-0.5 text-xs font-medium text-emerald-400 transition-colors active:text-emerald-300"
            >
              <span>Zahlen</span>
              <ChevronRight className="text-emerald-400" />
            </Link>
          </div>

          {!overview && loading ? (
            <p className="mt-4 text-sm text-slate-400">Lade Umsatz …</p>
          ) : !revenue.available ? (
            <p className="mt-3 text-sm text-slate-400">Umsatzdaten aktuell nicht erreichbar.</p>
          ) : (
            <>
              <div className="relative mt-2.5 flex items-end justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-[34px] font-bold leading-none tracking-tight text-white tabular-nums">
                    {formatEur(revenue.total_eur)}
                  </div>
                  <div className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-300 ring-1 ring-inset ring-emerald-400/25 tabular-nums">
                    <span>30T: {formatEur(revenue.eur_30d)}</span>
                  </div>
                </div>

                {clicks7d.length >= 2 && (
                  <Link
                    to="/m/zahlen"
                    className="flex shrink-0 flex-col items-end gap-1 rounded-xl bg-white/[0.04] px-2.5 py-2 ring-1 ring-white/10 transition-colors active:bg-white/[0.08]"
                  >
                    <UtmSparkline rows={clicks7d} />
                    <span className="text-[10px] font-medium text-slate-400 tabular-nums">
                      7T UTM · <strong className="text-emerald-300">{formatInt(totalClicks7d)}</strong>
                    </span>
                  </Link>
                )}
              </div>

              <div className="relative mt-4 grid grid-cols-3 gap-2 border-t border-white/10 pt-3.5 text-xs">
                <div>
                  <div className="text-[11px] text-slate-400">Kunden</div>
                  <div className="mt-0.5 text-sm font-semibold text-white tabular-nums">
                    {formatInt(revenue.paying_customers)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-400">30T Käufe</div>
                  <div className="mt-0.5 text-sm font-semibold text-white tabular-nums">
                    {formatInt(revenue.orders_30d)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-400">Ø Wert</div>
                  <div className="mt-0.5 text-sm font-semibold text-emerald-300 tabular-nums">
                    {formatEur(revenue.avg_eur)}
                  </div>
                </div>
              </div>
            </>
          )}
        </section>

        {/* 2. Handlungsbedarf — 3 direkt antippbare Kacheln */}
        <section aria-label="Handlungsbedarf">
          <div className="mb-2 flex items-center justify-between px-0.5">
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
              className="flex min-h-[68px] items-center justify-between gap-3 px-4 py-3.5 transition-colors active:bg-slate-50"
            >
              <div className="flex min-w-0 items-center gap-3">
                <span
                  className={`h-8 w-1 shrink-0 rounded-full ${
                    quickly.unanswered_count > 0 ? 'bg-indigo-600' : 'bg-slate-200'
                  }`}
                  aria-hidden="true"
                />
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
              className="flex min-h-[68px] items-center justify-between gap-3 px-4 py-3.5 transition-colors active:bg-slate-50"
            >
              <div className="flex min-w-0 items-center gap-3">
                <span
                  className={`h-8 w-1 shrink-0 rounded-full ${
                    !crm.available
                      ? 'bg-slate-200'
                      : crm.overdue_count > 0
                        ? 'bg-rose-600'
                        : 'bg-emerald-500'
                  }`}
                  aria-hidden="true"
                />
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
              className="flex min-h-[68px] items-center justify-between gap-3 px-4 py-3.5 transition-colors active:bg-slate-50"
            >
              <div className="flex min-w-0 items-center gap-3">
                <span
                  className={`h-8 w-1 shrink-0 rounded-full ${
                    crm.available && openDealsAndOffers > 0 ? 'bg-slate-900' : 'bg-slate-200'
                  }`}
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <span className="block text-[15px] font-semibold text-slate-900">Offene Deals &amp; Angebote</span>
                  <p className="mt-0.5 text-xs text-slate-500 tabular-nums">
                    {crm.available
                      ? `${formatInt(crm.open_deals_count)} Deals (${formatEur(crm.open_deals_value)}) · ${formatInt(crm.open_offers_count)} Angebote`
                      : 'CRM aktuell nicht erreichbar'}
                  </p>
                </div>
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

        {/* 3. KI-Karte Mini-Trichter (komplett antippbar -> Zahlen) */}
        <Link
          to="/m/zahlen"
          aria-label="KI-Karte Mini-Trichter öffnen"
          className="block rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition-colors active:bg-slate-50"
        >
          <div className="mb-3 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                KI-Karte Trichter
              </h2>
              <p className="mt-0.5 text-[11px] text-slate-400">Letzte 14 Tage · tippen für Details</p>
            </div>
            <span className="inline-flex items-center gap-0.5 text-xs font-medium text-indigo-600">
              <span>Vollbild</span>
              <ChevronRight className="text-indigo-600" />
            </span>
          </div>

          {!kikarte.available ? (
            <p className="text-sm text-slate-500">KI-Karte Daten aktuell nicht erreichbar.</p>
          ) : (
            <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-1.5 text-center">
              <div className="rounded-xl bg-indigo-50/70 px-2 py-2.5">
                <div className="text-xl font-bold text-indigo-700 tabular-nums">
                  {formatInt(kikarte.comments_14d)}
                </div>
                <div className="mt-0.5 text-[11px] font-medium text-slate-600">Kommentare</div>
              </div>

              <div className="flex flex-col items-center">
                <span className="text-xs text-slate-300" aria-hidden="true">→</span>
                {kkPdfPct && (
                  <span className="text-[10px] font-semibold text-slate-400 tabular-nums">{kkPdfPct}</span>
                )}
              </div>

              <div className="rounded-xl bg-violet-50/75 px-2 py-2.5">
                <div className="text-xl font-bold text-violet-700 tabular-nums">
                  {formatInt(kikarte.pdfs_14d)}
                </div>
                <div className="mt-0.5 text-[11px] font-medium text-slate-600">PDF</div>
              </div>

              <div className="flex flex-col items-center">
                <span className="text-xs text-slate-300" aria-hidden="true">→</span>
                {kkWarmPct && (
                  <span className="text-[10px] font-semibold text-slate-400 tabular-nums">{kkWarmPct}</span>
                )}
              </div>

              <div className="rounded-xl bg-emerald-50/80 px-2 py-2.5">
                <div className="text-xl font-bold text-emerald-700 tabular-nums">
                  {formatInt(kikarte.warm_leads)}
                </div>
                <div className="mt-0.5 text-[11px] font-medium text-slate-600">Warm</div>
              </div>
            </div>
          )}
        </Link>

        {/* 4. 7-Tage-UTM-Übersicht mit klarem Zeitraum-Label */}
        <section aria-label="UTM-Klicks 7 Tage" className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">UTM-Klicks</h2>
              <span className="mt-1 inline-flex items-center gap-1 rounded-full border border-slate-200/90 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 tabular-nums">
                <span className="font-semibold text-slate-800">Letzte 7 Tage</span>
                {clicksDateRange && <span className="text-slate-400">· {clicksDateRange}</span>}
              </span>
            </div>
            <Link to="/m/zahlen" className="flex min-h-[32px] items-center text-xs font-medium text-indigo-600">
              Alle Zeiträume ›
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
      </div>
    </div>
  );
}
