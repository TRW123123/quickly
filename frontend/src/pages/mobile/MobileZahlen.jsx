import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { MobileHeader } from './MobileShell';
import KikarteFunnelSvg from './KikarteFunnelSvg';
import { formatEur, formatInt, formatPct, formatShortDate } from './mobileFormat';
import { MOBILE_CACHE_KEYS, fetchCached, getCached, isFresh } from './mobileCache';

const PERIODS = [
  { id: '7d', short: '7T', label: 'Letzte 7 Tage' },
  { id: '14d', short: '14T', label: 'Letzte 14 Tage' },
  { id: '30d', short: '30T', label: 'Letzte 30 Tage' },
  { id: 'all', short: 'Gesamt', label: 'Gesamt' },
];

const CHANNELS = [
  { key: 'instagram', label: 'Instagram', bar: 'bg-rose-500' },
  { key: 'tiktok', label: 'TikTok', bar: 'bg-slate-800' },
  { key: 'youtube', label: 'YouTube', bar: 'bg-red-500' },
  { key: 'facebook', label: 'Facebook', bar: 'bg-indigo-500' },
  { key: 'other_utm', label: 'Sonstige', bar: 'bg-slate-400' },
];

function PeriodBadge({ label, dateFrom, dateTo }) {
  const range =
    dateFrom && dateTo ? `${formatShortDate(dateFrom)} – ${formatShortDate(dateTo)}` : '';
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200/90 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 tabular-nums">
      <span className="font-semibold text-slate-800">{label}</span>
      {range && <span className="text-slate-400">· {range}</span>}
    </span>
  );
}

function HorizontalFunnel({ steps, barColor = 'bg-emerald-500' }) {
  const maxVal = Math.max(1, ...steps.map((s) => Number(s.count) || 0));

  return (
    <div className="space-y-3">
      {steps.map((step, idx) => {
        const count = Number(step.count) || 0;
        const prevCount = idx > 0 ? Number(steps[idx - 1].count) || 0 : null;
        const conv = prevCount !== null ? formatPct(count, prevCount) : null;
        const pct = count > 0 ? Math.max(4, Math.round((count / maxVal) * 100)) : 0;

        return (
          <div key={step.label}>
            <div className="mb-1 flex items-baseline justify-between gap-2 text-xs">
              <span className="font-medium text-slate-700">{step.label}</span>
              <div className="flex items-baseline gap-2 tabular-nums">
                {conv && <span className="text-[11px] text-slate-400">{conv}</span>}
                <span className="font-semibold text-slate-900">{formatInt(count)}</span>
              </div>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
              {pct > 0 && (
                <div
                  className={`h-full rounded-full transition-all duration-300 ${barColor}`}
                  style={{ width: `${pct}%` }}
                />
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function MobileZahlen() {
  const [period, setPeriod] = useState('14d');
  const cacheKey = MOBILE_CACHE_KEYS.numbers(period);
  const [data, setData] = useState(() => getCached(cacheKey) ?? null);
  const [loading, setLoading] = useState(() => getCached(cacheKey) === undefined);
  const [error, setError] = useState('');
  const activeKeyRef = useRef(cacheKey);
  activeKeyRef.current = cacheKey;

  const load = useCallback(async ({ force = false } = {}) => {
    const key = MOBILE_CACHE_KEYS.numbers(period);
    const cached = getCached(key);
    if (cached !== undefined) {
      setData(cached);
      if (!force && isFresh(key)) {
        setLoading(false);
        return;
      }
    }

    setLoading(true);
    setError('');
    try {
      const res = await fetchCached(key, () => api.get(key), { force });
      if (activeKeyRef.current === key) {
        setData(res);
      }
    } catch (e) {
      if (activeKeyRef.current === key) {
        setError(e.message || 'Zahlen konnten nicht geladen werden');
      }
    } finally {
      if (activeKeyRef.current === key) {
        setLoading(false);
      }
    }
  }, [period]);

  useEffect(() => {
    load({ force: false });
  }, [load]);

  const periodMeta = PERIODS.find((p) => p.id === period) || PERIODS[1];
  const periodLabel = data?.period_label || periodMeta.label;
  const dateFrom = data?.date_from || '';
  const dateTo = data?.date_to || '';

  const revenue = data?.revenue || {
    available: false,
    total_eur: 0,
    paying_customers: 0,
    avg_eur: 0,
    funnel: { visits: 0, signups: 0, generations: 0, buyers: 0 },
  };
  const utmDaily = Array.isArray(data?.utm_daily) ? data.utm_daily : [];
  const utmByChannel = Array.isArray(data?.utm_by_channel) ? data.utm_by_channel : [];
  const kikarte = data?.kikarte || { available: false, steps: [], roles: null, total_views: 0 };
  const appDownloads = Array.isArray(data?.app_downloads) ? data.app_downloads : [];
  const warnings = Array.isArray(data?.warnings) ? data.warnings.filter(Boolean) : [];

  const funnelSteps = [
    { label: 'Besuche', count: revenue.funnel?.visits || 0 },
    { label: 'Signups', count: revenue.funnel?.signups || 0 },
    { label: 'Fotos', count: revenue.funnel?.generations || 0 },
    { label: 'Käufe', count: revenue.funnel?.buyers || 0 },
  ];

  const maxDailyTotal = Math.max(1, ...utmDaily.map((r) => Number(r.total) || 0));
  const totalUtmClicks = utmDaily.reduce((sum, r) => sum + (Number(r.total) || 0), 0);

  return (
    <div className="pb-6">
      <MobileHeader
        title="Zahlen"
        subtitle={
          dateFrom && dateTo
            ? `${periodLabel} · ${formatShortDate(dateFrom)} – ${formatShortDate(dateTo)}`
            : periodLabel
        }
        onRefresh={() => load({ force: true })}
        refreshing={loading}
      >
        <div
          className="flex items-center gap-1.5 px-4 pb-3"
          role="tablist"
          aria-label="Zeitraum wählen"
        >
          {PERIODS.map((p) => {
            const active = period === p.id;
            return (
              <button
                key={p.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setPeriod(p.id)}
                className={`min-h-[38px] flex-1 rounded-full px-3 text-sm font-medium transition-colors ${
                  active
                    ? 'bg-slate-900 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-600 active:bg-slate-200'
                }`}
              >
                {p.short}
              </button>
            );
          })}
        </div>
      </MobileHeader>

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

        {/* Block 1: Interaktiver KI-Karte-Trichter (SVG) */}
        <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                KI-Karte Trichter
              </h2>
              {Number(kikarte.total_views) > 0 && (
                <p className="mt-0.5 text-[11px] text-slate-400 tabular-nums">
                  {formatInt(kikarte.total_views)} Reel-Views
                </p>
              )}
            </div>
            <PeriodBadge
              label={kikarte.period_label || periodLabel}
              dateFrom={dateFrom}
              dateTo={dateTo}
            />
          </div>

          {!data && loading ? (
            <p className="py-6 text-center text-sm text-slate-400">Lade Trichter …</p>
          ) : !kikarte.available ? (
            <p className="text-sm text-slate-500">KI-Karte Trichter aktuell nicht erreichbar.</p>
          ) : (
            <KikarteFunnelSvg steps={kikarte.steps} roles={kikarte.roles} />
          )}
        </section>

        {appDownloads.length > 0 && (
          <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <h2 className="text-sm font-semibold text-slate-900">iPhone-Downloads</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Neue Downloads · Apple-Stand {appDownloads[0].as_of.slice(8)}.{appDownloads[0].as_of.slice(5, 7)}.
            </p>
            <table className="mt-3 w-full text-sm tabular-nums">
              <thead>
                <tr className="text-xs text-slate-400">
                  <th className="pb-1 text-left font-medium">App</th>
                  <th className="pb-1 text-right font-medium">Letzter Tag</th>
                  <th className="pb-1 text-right font-medium">30 Tage</th>
                  <th className="pb-1 text-right font-medium">Gesamt</th>
                </tr>
              </thead>
              <tbody>
                {appDownloads.map((a) => (
                  <tr key={a.app} className="border-t border-slate-100">
                    <td className="py-1.5 pr-2 text-slate-700">{a.app}</td>
                    <td className="py-1.5 text-right text-slate-500">{formatInt(a.last_day)}</td>
                    <td className="py-1.5 text-right font-bold text-slate-900">{formatInt(a.days_30)}</td>
                    <td className="py-1.5 text-right text-slate-500">{formatInt(a.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        {/* Block 2: UTM-Klicks pro Tag (bereinigte echte Social-/UTM-Klicks) */}
        <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                UTM-Klicks pro Tag
              </h2>
              <p className="mt-0.5 text-[11px] text-slate-400 tabular-nums">
                Echte Social-/UTM-Klicks · {formatInt(totalUtmClicks)} gesamt
              </p>
            </div>
            <PeriodBadge label={periodLabel} dateFrom={dateFrom} dateTo={dateTo} />
          </div>

          {!data && loading ? (
            <p className="py-4 text-sm text-slate-400">Lade Klickdaten …</p>
          ) : utmDaily.length === 0 ? (
            <p className="text-sm text-slate-500">Keine Tagesdaten im gewählten Zeitraum.</p>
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
                  {utmDaily.map((row) => {
                    const total = Number(row.total) || 0;
                    const barPct = total > 0 ? Math.max(6, Math.round((total / maxDailyTotal) * 100)) : 0;
                    return (
                      <tr key={row.date}>
                        <td className="py-1.5 pr-2 font-medium text-slate-700">{formatShortDate(row.date)}</td>
                        <td className="py-1.5 px-1.5 text-right text-slate-600">
                          {row.ki_automatisieren ? formatInt(row.ki_automatisieren) : '·'}
                        </td>
                        <td className="py-1.5 px-1.5 text-right text-slate-600">
                          {row.profilfoto ? formatInt(row.profilfoto) : '·'}
                        </td>
                        <td className="py-1.5 px-1.5 text-right text-slate-600">
                          {row.autohaus ? formatInt(row.autohaus) : '·'}
                        </td>
                        <td className="py-1.5 pl-2">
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

        {/* Block 3: Kanal-Aufschlüsselung je Website (mit eigenem Zeitraum-Badge) */}
        {utmByChannel.length > 0 && (
          <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Kanäle je Website
              </h2>
              <PeriodBadge label={periodLabel} dateFrom={dateFrom} dateTo={dateTo} />
            </div>

            <div className="divide-y divide-slate-100">
              {utmByChannel.map((siteRow) => {
                const siteTotal = Number(siteRow.total) || 0;
                const activeChannels = CHANNELS.filter((ch) =>
                  ch.key !== 'other_utm' ? true : Number(siteRow[ch.key]) > 0
                );
                const maxCh = Math.max(1, ...activeChannels.map((ch) => Number(siteRow[ch.key]) || 0));

                return (
                  <div key={siteRow.site} className="py-3 first:pt-1 last:pb-0">
                    <div className="mb-2 flex items-baseline justify-between">
                      <span className="text-sm font-semibold text-slate-900">{siteRow.site}</span>
                      <span className="text-xs font-semibold text-slate-500 tabular-nums">
                        {formatInt(siteTotal)} Klicks
                      </span>
                    </div>
                    <div className="space-y-1.5">
                      {activeChannels.map((ch) => {
                        const val = Number(siteRow[ch.key]) || 0;
                        const pct = val > 0 ? Math.max(4, Math.round((val / maxCh) * 100)) : 0;
                        return (
                          <div key={ch.key} className="grid grid-cols-[72px_1fr_32px] items-center gap-2 text-xs">
                            <span className="truncate text-slate-500">{ch.label}</span>
                            <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                              {pct > 0 && (
                                <div className={`h-full rounded-full ${ch.bar}`} style={{ width: `${pct}%` }} />
                              )}
                            </div>
                            <span className={`text-right tabular-nums ${val > 0 ? 'font-semibold text-slate-800' : 'text-slate-300'}`}>
                              {formatInt(val)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* Block 4: Profilfoto-KI Umsatz & Funnel */}
        <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Profilfoto-KI Umsatz &amp; Funnel
            </h2>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-500">
              Gesamt
            </span>
          </div>

          {!data && loading ? (
            <p className="mt-3 text-sm text-slate-400">Lade Umsatzdaten …</p>
          ) : !revenue.available ? (
            <p className="mt-2 text-sm text-slate-500">Umsatz- und Funneldaten aktuell nicht erreichbar.</p>
          ) : (
            <>
              <div className="mt-3 grid grid-cols-3 gap-3 border-b border-slate-100 pb-4">
                <div>
                  <div className="text-xs text-slate-500">Umsatz</div>
                  <div className="mt-0.5 text-xl font-bold tracking-tight text-slate-900 tabular-nums">
                    {formatEur(revenue.total_eur)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500">Kunden</div>
                  <div className="mt-0.5 text-xl font-bold tracking-tight text-slate-900 tabular-nums">
                    {formatInt(revenue.paying_customers)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500">Ø Wert</div>
                  <div className="mt-0.5 text-xl font-bold tracking-tight text-emerald-700 tabular-nums">
                    {formatEur(revenue.avg_eur)}
                  </div>
                </div>
              </div>

              <div className="mt-4">
                <HorizontalFunnel steps={funnelSteps} barColor="bg-emerald-500" />
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
