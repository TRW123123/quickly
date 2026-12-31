import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../../api';
import {
  cockpitPathForArea,
  fetchRetentionChannels,
  getCachedCockpitArea,
  getCachedRetentionChannels,
  getCockpitArea,
  getCockpitGaps,
  getCrmRevenueCockpit,
  isCockpitAreaFresh,
  isRetentionChannelsFresh,
} from '../../api/cockpit';
import {
  BiKpiRibbon,
  CashBiPanels,
  CashHeader,
  CrmBiPanels,
  DrilldownTable,
  FunnelsBiPanels,
  GapBanner,
  OutreachBiPanels,
  ReelChannelPicker,
  RetentionBiPanels,
  RetentionCurveChart,
  SeoBiPanels,
  VisualFunnelCard,
} from '../../components/cockpit';
import { getBrandColor } from '../../components/cockpit/RetentionCurveChart';
import { formatKpiValue } from '../../components/cockpit/KpiStrip';
import { MobileHeader } from './MobileShell';
import AppStorePanel from '../../components/cockpit/AppStorePanel';
import KikarteFunnelSvg from './KikarteFunnelSvg';
import { formatEur, formatInt, formatShortDate } from './mobileFormat';
import { MOBILE_CACHE_KEYS, fetchCached, getCached, isFresh } from './mobileCache';

const AREAS = [
  { id: 'cash', label: 'Cash', breakdownTitle: '5-Zahlen Cash-Header', accentDot: 'bg-emerald-400' },
  { id: 'apps', label: 'Apps', breakdownTitle: 'Apps in den Stores', accentDot: 'bg-sky-400' },
  { id: 'outreach', label: 'Outreach', breakdownTitle: 'Kanäle & Kampagnen', accentDot: 'bg-indigo-400' },
  { id: 'seo', label: 'SEO', breakdownTitle: 'Domains & Sichtbarkeit', accentDot: 'bg-emerald-400' },
  { id: 'retention', label: 'Retention', breakdownTitle: 'Reels & Haltewerte', accentDot: 'bg-violet-400' },
  { id: 'funnels', label: 'Funnels', breakdownTitle: 'Funnel-Aufschlüsselung', accentDot: 'bg-sky-400' },
  { id: 'crm_revenue', label: 'CRM', breakdownTitle: 'Segmente & Umsatz', accentDot: 'bg-emerald-400' },
];

const HERO_LAYOUT = {
  outreach: {
    eyebrow: 'Outreach · Versand',
    primaryKey: 'sent',
    subKeys: [
      { key: 'reply_rate', label: 'Antwortquote' },
      { key: 'bounce_rate', label: 'Bounce-Rate' },
    ],
    gridKeys: ['positive_replies', 'auto_paused_inboxes'],
  },
  seo: {
    eyebrow: 'SEO & GEO · Suche',
    primaryKey: 'clicks',
    subKeys: [
      { key: 'impressions', label: 'Impressionen' },
      { key: 'ctr', label: 'CTR' },
      { key: 'avg_position', label: 'Ø Position' },
    ],
    gridKeys: ['geo_citations', 'pages_built'],
  },
  retention: {
    eyebrow: 'Retention · Reichweite',
    primaryKey: 'views',
    subKeys: [
      { key: 'ret_3s_pct', label: 'Ø 3s-Hold' },
      { key: 'ret_50_pct', label: 'Ø 50%-Hold' },
      { key: 'pieces_count', label: 'Reels' },
    ],
    gridKeys: ['completion_rate', 'avg_watch_s'],
  },
  funnels: {
    eyebrow: 'ki.karte · Trichter',
    primaryKey: 'kikarte_views',
    subKeys: [
      { key: 'kikarte_pdfs', label: 'PDFs' },
      { key: 'kikarte_hot', label: 'Heiß / CRM' },
    ],
    gridKeys: ['pf_visits', 'pf_uploaders_corrected', 'pf_buyers', 'utm_clicks_total'],
  },
  crm_revenue: {
    eyebrow: 'CRM & Umsatz',
    primaryKey: 'paid_revenue_eur',
    subKeys: [
      { key: 'angebote_eur', label: 'Angebote' },
      { key: 'open_deals_eur', label: 'Offene Deals' },
      { key: 'due_followups', label: 'Fällig' },
    ],
    gridKeys: ['warm_hot_contacts', 'app_downloads'],
  },
};

const VALID_AREAS = new Set(AREAS.map((a) => a.id));

const PERIODS = [
  { id: '7d', short: '7T', label: 'Letzte 7 Tage' },
  { id: '14d', short: '14T', label: 'Letzte 14 Tage' },
  { id: '30d', short: '30T', label: 'Letzte 30 Tage' },
  { id: '90d', short: '90T', label: 'Letzte 90 Tage' },
  { id: 'all', short: 'Alle', label: 'Gesamt' },
];

const DEFAULT_OUTREACH_CHANNELS = [
  { id: 'all', label: 'Alle Kanäle' },
  { id: 'quickly', label: 'Quickly Mail' },
  { id: 'insta_autohaus', label: 'IG Autohaus' },
  { id: 'insta_kiauto', label: 'IG KI-Auto' },
  { id: 'ki_karte_dm', label: 'IG ki.karte' },
  { id: 'initiativ', label: 'Initiativ Mail' },
  { id: 'li_pratik', label: 'LI Pratik' },
  { id: 'li_meltem', label: 'LI Meltem' },
  { id: 'seo_geo_dm', label: 'SEO/GEO DM' },
];

// Strictly distinct colors: Instagram = Magenta, YouTube = Red, TikTok = Cyan, Facebook = Blue
const DEFAULT_RETENTION_PLATFORMS = [
  { id: 'ig', label: 'Instagram', color: '#C026D3' },
  { id: 'yt', label: 'YouTube', color: '#DC2626' },
  { id: 'tt', label: 'TikTok', color: '#06B6D4' },
  { id: 'fb', label: 'Facebook', color: '#2563EB' },
];

function RetentionDualSlicerBar({
  channels,
  channelSummary,
  selectedBrands,
  onToggleBrand,
  onSelectAllBrands,
  selectedPlatforms,
  onTogglePlatform,
  onSelectAllPlatforms,
  platformSummary,
}) {
  const channelList = useMemo(() => {
    const src =
      Array.isArray(channelSummary) && channelSummary.length > 0
        ? channelSummary
        : Array.isArray(channels)
          ? channels
          : [];
    return src.map((c, idx) => ({
      id: String(c.brand || '').toLowerCase(),
      label: c.handle || c.label || c.brand,
      color: getBrandColor(String(c.brand || ''), idx),
      curves: c.curves_count ?? null,
    }));
  }, [channelSummary, channels]);

  const countByPlat = useMemo(() => {
    const m = new Map();
    (Array.isArray(platformSummary) ? platformSummary : []).forEach((p) => {
      if (p?.platform) m.set(String(p.platform).toLowerCase(), p);
    });
    return m;
  }, [platformSummary]);

  const isAllBrands = selectedBrands.length === 0;
  const isAllPlats = selectedPlatforms.length === 0;

  return (
    <div className="border-t border-slate-900/[0.05]">
      {/* Row A (Primary): Kanäle Multi-Select (wichtiger!) */}
      {channelList.length > 0 && (
        <div className="relative border-b border-slate-900/[0.04]">
          <div
            className="no-scrollbar mx-auto flex max-w-6xl items-center gap-1.5 overflow-x-auto px-4 py-1.5 pr-8"
            role="group"
            aria-label="Kanäle übereinander anwählen"
          >
            <button
              type="button"
              onClick={onSelectAllBrands}
              aria-pressed={isAllBrands}
              className={`min-h-[29px] shrink-0 rounded-lg border px-2.5 text-[11.5px] font-medium transition-colors ${
                isAllBrands
                  ? 'border-indigo-500/40 bg-indigo-50/90 font-semibold text-indigo-700'
                  : 'border-transparent bg-transparent text-slate-500 active:bg-slate-100'
              }`}
            >
              Alle Kanäle
            </button>
            {channelList.map((ch) => {
              const active = !isAllBrands && selectedBrands.includes(ch.id);
              return (
                <button
                  key={ch.id}
                  type="button"
                  onClick={() => onToggleBrand(ch.id)}
                  aria-pressed={isAllBrands || active}
                  className={`inline-flex min-h-[29px] shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-[11.5px] font-medium transition-colors ${
                    active
                      ? 'border-slate-900/20 bg-slate-900 font-semibold text-white shadow-sm'
                      : isAllBrands
                        ? 'border-slate-200/75 bg-white/85 text-slate-700 active:bg-slate-100'
                        : 'border-transparent bg-transparent text-slate-400 active:bg-slate-100'
                  }`}
                >
                  <span
                    className="h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: ch.color }}
                    aria-hidden="true"
                  />
                  <span>{ch.label}</span>
                  {ch.curves !== null && ch.curves > 0 && (
                    <span
                      className={`text-[10px] tabular-nums ${
                        active ? 'text-slate-300' : 'text-slate-400'
                      }`}
                    >
                      {ch.curves}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          <div
            className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-[#F3F5F8] via-[#F3F5F8]/80 to-transparent"
            aria-hidden="true"
          />
        </div>
      )}

      {/* Row B (Secondary): Plattformen Multi-Select with distinct colors */}
      <div className="relative">
        <div
          className="no-scrollbar mx-auto flex max-w-6xl items-center gap-1.5 overflow-x-auto px-4 py-1.5 pr-8"
          role="group"
          aria-label="Plattformen übereinander anwählen"
        >
          <button
            type="button"
            onClick={onSelectAllPlatforms}
            aria-pressed={isAllPlats}
            className={`min-h-[28px] shrink-0 rounded-lg border px-2.5 text-[11px] font-medium transition-colors ${
              isAllPlats
                ? 'border-indigo-500/40 bg-indigo-50/90 font-semibold text-indigo-700'
                : 'border-transparent bg-transparent text-slate-500 active:bg-slate-100'
            }`}
          >
            Alle Plattformen
          </button>

          {DEFAULT_RETENTION_PLATFORMS.map((opt) => {
            const active = !isAllPlats && selectedPlatforms.includes(opt.id);
            const stat = countByPlat.get(opt.id);
            const curvesCount = stat?.curves_count ?? null;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => onTogglePlatform(opt.id)}
                aria-pressed={isAllPlats || active}
                className={`inline-flex min-h-[28px] shrink-0 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-medium transition-colors ${
                  active
                    ? 'border-slate-900/20 bg-slate-900 font-semibold text-white shadow-sm'
                    : isAllPlats
                      ? 'border-slate-200/75 bg-white/85 text-slate-700 active:bg-slate-100'
                      : 'border-transparent bg-transparent text-slate-400 active:bg-slate-100'
                }`}
              >
                <span
                  className="h-2.5 w-2.5 rounded-full"
                  style={{ backgroundColor: opt.color }}
                  aria-hidden="true"
                />
                <span>{opt.label}</span>
                {curvesCount !== null && curvesCount > 0 && (
                  <span
                    className={`text-[10px] tabular-nums ${
                      active ? 'text-slate-300' : 'text-slate-400'
                    }`}
                  >
                    {curvesCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>
        <div
          className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-[#F3F5F8] via-[#F3F5F8]/80 to-transparent"
          aria-hidden="true"
        />
      </div>
    </div>
  );
}

const DEFAULT_CRM_SEGMENTS = [{ id: 'all', label: 'Alle Segmente' }];

function formatUpdatedAt(iso) {
  if (!iso) return '';
  try {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function mergeFilterOptions(baseOptions, dynamicValues) {
  const seen = new Set(baseOptions.map((o) => o.id));
  const merged = [...baseOptions];
  (dynamicValues || []).forEach((val) => {
    const str = typeof val === 'string' ? val.trim() : '';
    if (!str || seen.has(str)) return;
    seen.add(str);
    merged.push({ id: str, label: str });
  });
  return merged;
}

function extractValuesFromBreakdown(rows, keys) {
  if (!Array.isArray(rows)) return [];
  const out = [];
  rows.forEach((row) => {
    if (!row || typeof row !== 'object') return;
    for (const key of keys) {
      if (typeof row[key] === 'string' && row[key].trim()) {
        out.push(row[key].trim());
        break;
      }
    }
  });
  return out;
}

function FilterPillRow({ label, options, value, onChange }) {
  if (!options || options.length <= 1) return null;
  return (
    <div className="relative border-t border-slate-900/[0.05]">
      <div
        className="no-scrollbar mx-auto flex max-w-6xl items-center gap-1.5 overflow-x-auto px-4 py-1.5 pr-8"
        role="group"
        aria-label={label}
      >
        {options.map((opt) => {
          const active = value === opt.id;
          return (
            <button
              key={opt.id}
              type="button"
              onClick={() => onChange(opt.id)}
              aria-pressed={active}
              className={`min-h-[30px] shrink-0 rounded-lg border px-2.5 text-[11.5px] font-medium transition-colors ${
                active
                  ? 'border-indigo-500/40 bg-indigo-50/90 font-semibold text-indigo-700'
                  : 'border-transparent bg-transparent text-slate-500 active:bg-slate-100'
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
      <div
        className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-[#F4F5F7] via-[#F4F5F7]/80 to-transparent"
        aria-hidden="true"
      />
    </div>
  );
}

function CockpitHeroCard({ area, areaMeta, periodShort, kpis, loading }) {
  const layout = HERO_LAYOUT[area] || HERO_LAYOUT.outreach;
  const kpiMap = useMemo(() => {
    const m = new Map();
    (Array.isArray(kpis) ? kpis : []).forEach((k) => m.set(k.key, k));
    return m;
  }, [kpis]);

  const primary = kpiMap.get(layout.primaryKey) || (Array.isArray(kpis) ? kpis[0] : null);
  const subs = layout.subKeys
    .map((s) => {
      const found = kpiMap.get(s.key);
      return found ? { ...found, displayLabel: s.label } : null;
    })
    .filter(Boolean);

  const deltaNum = primary?.delta_pct;
  const hasDelta = deltaNum !== null && deltaNum !== undefined && Number.isFinite(deltaNum);
  const deltaPositive = primary?.unit === 'pos' ? deltaNum < 0 : deltaNum > 0;

  return (
    <section
      aria-label={layout.eyebrow}
      className="relative overflow-hidden rounded-[22px] bg-[#0B0F19] px-4 py-4 text-white ring-1 ring-white/[0.08]"
      style={{ boxShadow: 'var(--m-shadow-hero)' }}
    >
      <div
        className="pointer-events-none absolute -right-12 -top-14 h-36 w-36 rounded-full bg-indigo-400/[0.10] blur-3xl"
        aria-hidden="true"
      />
      <div className="relative flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className={`h-1.5 w-1.5 rounded-full ${areaMeta.accentDot || 'bg-emerald-400'}`} aria-hidden="true" />
          <h2 className="text-[12px] font-medium text-slate-400">{layout.eyebrow}</h2>
        </div>
        <span className="rounded-md bg-white/[0.07] px-2 py-0.5 text-[10.5px] font-semibold text-slate-300 tabular-nums">
          {periodShort}
        </span>
      </div>

      {loading && !primary ? (
        <div className="mt-3 space-y-2.5">
          <div className="h-8 w-32 animate-pulse rounded-lg bg-white/10" />
          <div className="h-4 w-48 animate-pulse rounded bg-white/[0.06]" />
        </div>
      ) : (
        <>
          <div className="relative mt-2 flex items-baseline gap-2.5">
            <span className="text-[32px] font-semibold leading-none tracking-[-0.03em] text-white tabular-nums">
              {primary ? formatKpiValue(primary.value, primary.unit) : '—'}
            </span>
            {primary && (
              <span className="truncate text-[12px] font-medium text-slate-400">
                {primary.label}
              </span>
            )}
            {hasDelta && Math.abs(deltaNum) >= 0.05 && (
              <span
                className={`ml-auto shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-semibold tabular-nums ${
                  deltaPositive
                    ? 'bg-emerald-400/15 text-emerald-300'
                    : 'bg-rose-400/15 text-rose-300'
                }`}
              >
                {deltaNum > 0 ? '+' : '−'}
                {Math.abs(deltaNum) < 10
                  ? Math.abs(deltaNum).toFixed(1).replace('.', ',')
                  : Math.round(Math.abs(deltaNum))}{' '}
                %
              </span>
            )}
          </div>

          {subs.length > 0 && (
            <div
              className={`relative mt-3.5 grid gap-3 border-t border-white/[0.08] pt-3 ${
                subs.length === 2 ? 'grid-cols-2' : 'grid-cols-3'
              }`}
            >
              {subs.map((s) => (
                <div key={s.key} className="min-w-0">
                  <div className="truncate text-[10.5px] text-slate-400">{s.displayLabel}</div>
                  <div className="mt-0.5 truncate text-[14.5px] font-semibold text-white tabular-nums">
                    {formatKpiValue(s.value, s.unit)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}

/**
 * Optional collapsible live detail block inside the Funnels tab that preserves
 * the existing `/mobile/hub/numbers` conical KI-Karte SVG funnel & UTM summary.
 */
function LegacyLiveNumbersDetail({ period }) {
  const legacyPeriod = period === '90d' ? '30d' : period;
  const cacheKey = MOBILE_CACHE_KEYS.numbers(legacyPeriod);
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(() => getCached(cacheKey) ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    const cached = getCached(cacheKey);
    if (cached !== undefined) {
      setData(cached);
      if (isFresh(cacheKey)) return;
    }
    let cancelled = false;
    setLoading(true);
    setError('');
    fetchCached(cacheKey, () => api.get(cacheKey))
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((e) => {
        if (!cancelled) setError(e.message || 'Live-Detail nicht erreichbar');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, cacheKey]);

  const kikarte = data?.kikarte || { available: false, steps: [], roles: null, total_views: 0 };
  const revenue = data?.revenue || { available: false, total_eur: 0, paying_customers: 0 };
  const appDownloads = Array.isArray(data?.app_downloads) ? data.app_downloads : [];
  const dateFrom = data?.date_from || '';
  const dateTo = data?.date_to || '';

  return (
    <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="flex min-h-[44px] w-full items-center justify-between gap-3 text-left"
      >
        <div className="min-w-0">
          <h2 className="text-[13px] font-semibold text-slate-900">
            KI-Karte SVG-Trichter &amp; Live-Detail
          </h2>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Konischer Trichter inkl. Rollen-Split &amp; Profilfoto-Umsatz
          </p>
        </div>
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-50 text-slate-400">
          <svg
            viewBox="0 0 20 20"
            className={`h-4 w-4 transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M5.5 7.5 10 12l4.5-4.5" />
          </svg>
        </span>
      </button>

      {open && (
        <div className="mt-3 space-y-4 border-t border-slate-100 pt-3.5">
          {error && (
            <div className="rounded-xl border border-rose-200/80 bg-rose-50/70 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          {loading && !data ? (
            <div className="h-40 w-full animate-pulse rounded-xl bg-slate-100" />
          ) : kikarte.available ? (
            <div>
              <div className="mb-2.5 flex items-center justify-between text-[11px] text-slate-400 tabular-nums">
                <span>
                  {Number(kikarte.total_views) > 0
                    ? `${formatInt(kikarte.total_views)} Reel-Views`
                    : 'KI-Karte Kohorte'}
                </span>
                {dateFrom && dateTo && (
                  <span>
                    {formatShortDate(dateFrom)} – {formatShortDate(dateTo)}
                  </span>
                )}
              </div>
              <KikarteFunnelSvg steps={kikarte.steps} roles={kikarte.roles} />
            </div>
          ) : (
            <p className="text-xs text-slate-400">KI-Karte Live-Trichter aktuell nicht erreichbar.</p>
          )}

          {revenue.available && (
            <div className="grid grid-cols-2 gap-2.5 border-t border-slate-100 pt-3.5 text-xs tabular-nums">
              <div className="rounded-xl border border-slate-200/60 bg-slate-50/70 px-3 py-2.5">
                <div className="text-[10.5px] font-medium uppercase tracking-wider text-slate-400">
                  Profilfoto-KI
                </div>
                <div className="mt-1 text-base font-bold text-slate-950">
                  {formatEur(revenue.total_eur)}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200/60 bg-slate-50/70 px-3 py-2.5">
                <div className="text-[10.5px] font-medium uppercase tracking-wider text-slate-400">
                  Zahlende Kunden
                </div>
                <div className="mt-1 text-base font-bold text-slate-950">
                  {formatInt(revenue.paying_customers)}
                </div>
              </div>
            </div>
          )}

          {appDownloads.length > 0 && (
            <div className="border-t border-slate-100 pt-3.5">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-xs font-semibold text-slate-900">iPhone-Downloads</h3>
                <span className="text-[11px] text-slate-400 tabular-nums">
                  Apple-Stand {appDownloads[0].as_of.slice(8)}.{appDownloads[0].as_of.slice(5, 7)}.
                </span>
              </div>
              <table className="mt-2.5 w-full text-xs tabular-nums">
                <thead>
                  <tr className="border-b border-slate-100 text-[10.5px] text-slate-400">
                    <th className="pb-1.5 text-left font-medium">App</th>
                    <th className="pb-1.5 text-right font-medium">Tag</th>
                    <th className="pb-1.5 text-right font-medium">30T</th>
                    <th className="pb-1.5 text-right font-medium">Gesamt</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {appDownloads.map((a) => (
                    <tr key={a.app}>
                      <td className="py-2 pr-2 font-medium text-slate-700">{a.app}</td>
                      <td className="py-2 text-right text-slate-500">{formatInt(a.last_day)}</td>
                      <td className="py-2 text-right font-bold text-slate-950">{formatInt(a.days_30)}</td>
                      <td className="py-2 text-right text-slate-500">{formatInt(a.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default function MobileZahlen() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialArea = VALID_AREAS.has(searchParams.get('area') || '')
    ? searchParams.get('area')
    : 'cash';

  const [area, setArea] = useState(initialArea);
  const [period, setPeriod] = useState('30d');
  const [channel, setChannel] = useState('all');
  const [domain, setDomain] = useState('all');
  const [selectedBrands, setSelectedBrands] = useState([]);
  const [selectedPlatforms, setSelectedPlatforms] = useState([]);
  const [retentionGroupMode, setRetentionGroupMode] = useState('channel');
  const [comparedReels, setComparedReels] = useState([]);
  const [pieceKey, setPieceKey] = useState('');
  const [segment, setSegment] = useState('all');

  const brandParam = useMemo(
    () => (selectedBrands.length === 0 ? 'all' : [...selectedBrands].sort().join(',')),
    [selectedBrands]
  );

  const platformParam = useMemo(
    () => (selectedPlatforms.length === 0 ? 'all' : [...selectedPlatforms].sort().join(',')),
    [selectedPlatforms]
  );

  const queryParams = useMemo(() => {
    switch (area) {
      case 'cash':
      case 'apps':
        return null;
      case 'outreach':
        return { period, channel };
      case 'seo':
        return { period, domain };
      case 'retention':
        // In single-reel detail view, always fetch all platforms so every platform curve overlays
        return pieceKey
          ? { period, brand: 'all', platform: 'all', piece_key: pieceKey }
          : { period, brand: brandParam, platform: platformParam };
      case 'crm_revenue':
        return { period, segment };
      case 'funnels':
      default:
        return { period };
    }
  }, [area, period, channel, domain, brandParam, platformParam, pieceKey, segment]);

  const ownView = area === 'cash' || area === 'apps';
  const requestKey = ownView ? area : cockpitPathForArea(area, queryParams);
  const [data, setData] = useState(() =>
    area === 'cash' || area === 'apps' ? null : (getCachedCockpitArea(area, queryParams) ?? null)
  );
  const [loading, setLoading] = useState(() =>
    area === 'cash' || area === 'apps' ? false : getCachedCockpitArea(area, queryParams) === undefined
  );
  const [error, setError] = useState('');

  // Retention channels list (Stage 1) + cached breakdown rows for smooth back navigation
  const [retentionChannels, setRetentionChannels] = useState(
    () => getCachedRetentionChannels(period)?.channels ?? []
  );
  const [retentionChannelsLoading, setRetentionChannelsLoading] = useState(false);
  const [cachedRetentionReels, setCachedRetentionReels] = useState([]);

  // Optional system-wide gaps loader + background CRM trend for Cash BI charts
  const [globalGaps, setGlobalGaps] = useState(null);
  const [globalGapsLoading, setGlobalGapsLoading] = useState(false);
  const [globalGapsError, setGlobalGapsError] = useState('');
  const [cashRefreshNonce, setCashRefreshNonce] = useState(0);
  const [cashCrmData, setCashCrmData] = useState(
    () => getCachedCockpitArea('crm_revenue', { period: '30d', segment: 'all' }) ?? null
  );
  const [cashCrmLoading, setCashCrmLoading] = useState(false);

  const loadCashCrm = useCallback(async (force = false) => {
    setCashCrmLoading(true);
    try {
      const res = await getCrmRevenueCockpit({ period: '30d', segment: 'all' }, { force });
      setCashCrmData(res);
    } catch {
      // CashHeader stays usable even if CRM series is temporarily offline
    } finally {
      setCashCrmLoading(false);
    }
  }, []);

  useEffect(() => {
    if (area === 'cash') {
      loadCashCrm(cashRefreshNonce > 0);
    }
  }, [area, cashRefreshNonce, loadCashCrm]);

  const activeKeyRef = useRef(requestKey);
  activeKeyRef.current = requestKey;
  const loadedAreaRef = useRef(area);

  const handleSelectArea = (nextArea) => {
    setArea(nextArea);
    if (nextArea !== 'retention') {
      setPieceKey('');
    }
    setSearchParams({ area: nextArea }, { replace: true });
  };

  const handleSelectRetentionBrand = useCallback((nextBrand) => {
    const norm = String(nextBrand || 'all').toLowerCase().trim();
    if (!norm || norm === 'all') {
      setSelectedBrands([]);
      setRetentionGroupMode('channel');
    } else {
      setSelectedBrands([norm]);
      // Selecting a single channel automatically switches the curve view to individual uploaded Reels
      setRetentionGroupMode('reel');
    }
    setPieceKey('');
  }, []);

  const handleToggleBrand = useCallback((rawBrand) => {
    const norm = String(rawBrand || 'all').toLowerCase().trim();
    if (!norm || norm === 'all') {
      setSelectedBrands([]);
      setRetentionGroupMode('channel');
      return;
    }
    setSelectedBrands((prev) => {
      const next =
        prev.length === 0
          ? [norm]
          : prev.includes(norm)
            ? prev.filter((b) => b !== norm)
            : [...prev, norm];
      if (next.length === 1) {
        setRetentionGroupMode('reel');
      } else if (next.length === 0) {
        setRetentionGroupMode('channel');
      }
      return next;
    });
    setPieceKey('');
  }, []);

  const handleSelectAllBrands = useCallback(() => {
    setSelectedBrands([]);
    setRetentionGroupMode('channel');
  }, []);

  const handleTogglePlatform = useCallback((rawPlat) => {
    const map = { instagram: 'ig', tiktok: 'tt', youtube: 'yt', facebook: 'fb' };
    const norm = map[String(rawPlat).toLowerCase()] || String(rawPlat).toLowerCase();
    if (norm === 'all') {
      setSelectedPlatforms([]);
      return;
    }
    setSelectedPlatforms((prev) => {
      if (prev.length === 0) return [norm];
      if (prev.includes(norm)) return prev.filter((p) => p !== norm);
      return [...prev, norm];
    });
  }, []);

  const handleSelectAllPlatforms = useCallback(() => {
    setSelectedPlatforms([]);
  }, []);

  const handleToggleCompareReel = useCallback((row) => {
    if (!row?.piece_key || !Array.isArray(row.curve_20) || row.curve_20.length === 0) return;
    const plat = row.platform || (Array.isArray(row.platforms) ? row.platforms[0] : 'all') || 'all';
    const id = `${row.piece_key}:${plat}`;
    setComparedReels((prev) => {
      if (prev.some((item) => item.id === id)) {
        return prev.filter((item) => item.id !== id);
      }
      // Keep up to 8 pinned comparison reels
      const next = [...prev, { id, platform: plat, label: row.piece_key, points: row.curve_20 }];
      return next.slice(-8);
    });
  }, []);

  const handleRemoveComparedReel = useCallback((id) => {
    setComparedReels((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const loadRetentionChannels = useCallback(
    async ({ force = false } = {}) => {
      const cached = getCachedRetentionChannels(period);
      if (cached !== undefined) {
        setRetentionChannels(Array.isArray(cached.channels) ? cached.channels : []);
        if (!force && isRetentionChannelsFresh(period)) {
          setRetentionChannelsLoading(false);
          return;
        }
      }
      setRetentionChannelsLoading(true);
      try {
        const res = await fetchRetentionChannels(period, { force });
        setRetentionChannels(Array.isArray(res?.channels) ? res.channels : []);
      } catch {
        // Channel overview failure shouldn't block the retention cockpit itself
      } finally {
        setRetentionChannelsLoading(false);
      }
    },
    [period]
  );

  useEffect(() => {
    if (area === 'retention') {
      loadRetentionChannels({ force: false });
    }
  }, [area, loadRetentionChannels]);

  useEffect(() => {
    if (area === 'retention' && !pieceKey && Array.isArray(data?.breakdown)) {
      setCachedRetentionReels(data.breakdown);
    }
  }, [area, pieceKey, data]);

  const loadArea = useCallback(
    async ({ force = false } = {}) => {
      if (!queryParams) {
        setLoading(false);
        setError('');
        return;
      }
      const key = cockpitPathForArea(area, queryParams);
      const cached = getCachedCockpitArea(area, queryParams);
      if (cached !== undefined) {
        loadedAreaRef.current = area;
        setData(cached);
        if (!force && isCockpitAreaFresh(area, queryParams)) {
          setLoading(false);
          setError('');
          return;
        }
      } else if (loadedAreaRef.current !== area) {
        // Only clear data when switching to another cockpit area; keep same-area filter transitions flicker-free
        setData(null);
      }

      setLoading(true);
      setError('');
      try {
        const res = await getCockpitArea(area, queryParams, { force });
        if (activeKeyRef.current === key) {
          loadedAreaRef.current = area;
          setData(res);
        }
      } catch (e) {
        if (activeKeyRef.current === key) {
          setError(e?.message || 'Cockpit-Daten konnten nicht geladen werden.');
        }
      } finally {
        if (activeKeyRef.current === key) {
          setLoading(false);
        }
      }
    },
    [area, queryParams]
  );

  useEffect(() => {
    loadArea({ force: false });
  }, [loadArea]);

  const loadGlobalGaps = useCallback(async (force = false) => {
    setGlobalGapsLoading(true);
    setGlobalGapsError('');
    try {
      const res = await getCockpitGaps({ force });
      setGlobalGaps(res);
    } catch (e) {
      setGlobalGapsError(e?.message || 'System-Lücken konnten nicht geladen werden.');
    } finally {
      setGlobalGapsLoading(false);
    }
  }, []);

  const areaMeta = AREAS.find((a) => a.id === area) || AREAS[0];
  const periodMeta = PERIODS.find((p) => p.id === period) || PERIODS[2];
  const updatedTime = formatUpdatedAt(data?.updated_at);

  const channelOptions = useMemo(() => {
    const dyn = [
      ...(data?.filters?.channel || []),
      ...extractValuesFromBreakdown(data?.breakdown, ['channel']),
    ];
    return mergeFilterOptions(DEFAULT_OUTREACH_CHANNELS, dyn);
  }, [data]);

  const domainOptions = useMemo(() => {
    const dyn = [
      ...(data?.filters?.domain || []),
      ...extractValuesFromBreakdown(data?.breakdown, ['domain', 'site']),
    ];
    return mergeFilterOptions([{ id: 'all', label: 'Alle Domains' }], dyn);
  }, [data]);

  const segmentOptions = useMemo(() => {
    const dyn = [
      ...(data?.filters?.segment || []),
      ...extractValuesFromBreakdown(data?.breakdown, ['segment']),
    ];
    return mergeFilterOptions(DEFAULT_CRM_SEGMENTS, dyn);
  }, [data]);

  const errorAlerts = useMemo(() => {
    if (!error) return [];
    return [
      {
        severity: 'error',
        title: `${areaMeta.label}-Endpunkt nicht erreichbar`,
        detail: error,
      },
    ];
  }, [error, areaMeta.label]);

  const combinedAlerts = useMemo(
    () => [...errorAlerts, ...(Array.isArray(data?.alerts) ? data.alerts : [])],
    [errorAlerts, data]
  );

  const areaGaps = Array.isArray(data?.gaps) ? data.gaps : [];

  const ribbonKpis = useMemo(() => {
    const all = Array.isArray(data?.kpis) ? data.kpis : [];
    const ser = Array.isArray(data?.series) ? data.series : [];
    const spark = (field) =>
      ser
        .map((row) => Number(row?.[field]))
        .filter((n) => Number.isFinite(n));

    const sparkMap = {
      outreach: {
        sent: { field: 'sent', color: '#2563EB' },
        reply_rate: { field: 'replied', color: '#059669' },
        positive_replies: { color: '#7C3AED' },
        bounce_rate: { field: 'bounced', color: '#E11D48' },
      },
      seo: {
        clicks: { field: 'clicks', color: '#059669' },
        impressions: { field: 'impressions', color: '#2563EB' },
        ctr: { color: '#0891B2' },
        avg_position: { field: 'avg_position', color: '#D97706' },
        geo_citations: { field: 'geo_citations', color: '#7C3AED' },
      },
      retention: {
        views: { color: '#7C3AED' },
        ret_3s_pct: { color: '#059669' },
        ret_50_pct: { color: '#2563EB' },
        completion_rate: { color: '#0891B2' },
        avg_watch_s: { color: '#D97706' },
      },
      funnels: {
        kikarte_views: { color: '#0284C7' },
        kikarte_pdfs: { color: '#4F46E5' },
        kikarte_hot: { color: '#E11D48' },
        pf_buyers: { color: '#059669' },
        utm_clicks_total: { field: 'total', color: '#D97706' },
      },
      crm_revenue: {
        paid_revenue_eur: { field: 'paid_eur', color: '#059669' },
        angebote_eur: { field: 'angebote_eur', color: '#4F46E5' },
        open_deals_eur: { color: '#2563EB' },
        warm_hot_contacts: { color: '#D97706' },
        due_followups: { color: '#E11D48' },
      },
    };

    const areaCfg = sparkMap[area] || {};
    const orderedKeys = Object.keys(areaCfg);
    const byKey = new Map(all.map((k) => [k.key, k]));
    const picked = orderedKeys
      .map((key) => {
        const found = byKey.get(key);
        if (!found) return null;
        const cfg = areaCfg[key];
        return {
          ...found,
          accentColor: cfg.color,
          sparkline: cfg.field ? spark(cfg.field) : undefined,
        };
      })
      .filter(Boolean);

    return picked.length > 0 ? picked : all.slice(0, 4);
  }, [area, data?.kpis, data?.series]);

  const retentionBackgroundCurves = useMemo(() => {
    const rows = Array.isArray(data?.breakdown) ? data.breakdown : [];
    return rows
      .filter((r) => Array.isArray(r?.curve_20) && r.curve_20.length > 0)
      .slice(0, 28)
      .map((r) => ({
        id: `${r.piece_key}:${r.platform || 'all'}`,
        platform: String(r.platform || 'all'),
        label: String(r.piece_key || ''),
        points: r.curve_20,
      }));
  }, [data?.breakdown]);

  const comparedIds = useMemo(() => comparedReels.map((c) => c.id), [comparedReels]);

  return (
    <div className="min-h-screen bg-[#F3F5F8] pb-12">
      <MobileHeader
        title="Cockpit"
        wide
        subtitle={
          area === 'apps'
            ? 'Apps · Google Play und App Store'
            : area === 'cash'
            ? 'Cash · 5 Zahlen · BI-Übersicht'
            : updatedTime
              ? `${areaMeta.label} · ${periodMeta.label} · ${updatedTime}`
              : `${areaMeta.label} · ${periodMeta.label}`
        }
        onRefresh={() => {
          if (ownView) {
            setCashRefreshNonce((n) => n + 1);
            return;
          }
          loadArea({ force: true });
          if (area === 'retention') {
            loadRetentionChannels({ force: true });
          }
        }}
        refreshing={loading}
      >
        {/* Row 1: Compact Area Bar with soft right fade + compact Period Select */}
        <div className="mx-auto flex max-w-6xl items-center gap-2 px-4 pb-2">
          <div className="relative min-w-0 flex-1">
            <div
              className="no-scrollbar flex items-center gap-1 overflow-x-auto rounded-xl border border-slate-200/70 bg-slate-100/85 p-0.5 pr-6"
              role="tablist"
              aria-label="Cockpit-Bereich wählen"
            >
              {AREAS.map((a) => {
                const active = area === a.id;
                return (
                  <button
                    key={a.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => handleSelectArea(a.id)}
                    className={`min-h-[34px] shrink-0 rounded-[9px] px-2.5 text-[12px] transition-all ${
                      active
                        ? 'bg-white font-semibold text-slate-950 shadow-[0_1px_2px_rgba(15,23,42,0.08),0_0_0_1px_rgba(15,23,42,0.04)]'
                        : 'font-medium text-slate-500 active:text-slate-800'
                    }`}
                  >
                    {a.label}
                  </button>
                );
              })}
            </div>
            <div
              className="pointer-events-none absolute inset-y-0.5 right-0.5 w-6 rounded-r-[10px] bg-gradient-to-l from-slate-100 via-slate-100/85 to-transparent"
              aria-hidden="true"
            />
          </div>

          {!ownView && (
            <select
              aria-label="Zeitraum wählen"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              className="min-h-[38px] w-auto shrink-0 rounded-xl border border-slate-200/80 bg-white py-1 pl-2.5 pr-7 text-[12px] font-semibold text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.04)] tabular-nums focus:border-indigo-400 focus:outline-none"
            >
              {PERIODS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.short}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Row 2 (only when filter options exist): Compact Filter-Pills with soft right fade */}
        {area === 'outreach' && (
          <FilterPillRow
            label="Kanal filtern"
            options={channelOptions}
            value={channel}
            onChange={setChannel}
          />
        )}
        {area === 'seo' && (
          <FilterPillRow
            label="Domain filtern"
            options={domainOptions}
            value={domain}
            onChange={setDomain}
          />
        )}
        {area === 'retention' && !pieceKey && (
          <RetentionDualSlicerBar
            channels={retentionChannels}
            channelSummary={data?.channel_summary}
            selectedBrands={selectedBrands}
            onToggleBrand={handleToggleBrand}
            onSelectAllBrands={handleSelectAllBrands}
            selectedPlatforms={selectedPlatforms}
            onTogglePlatform={handleTogglePlatform}
            onSelectAllPlatforms={handleSelectAllPlatforms}
            platformSummary={data?.platform_summary}
          />
        )}
        {area === 'crm_revenue' && (
          <FilterPillRow
            label="Segment filtern"
            options={segmentOptions}
            value={segment}
            onChange={setSegment}
          />
        )}
      </MobileHeader>

      <div className="mx-auto max-w-6xl space-y-3.5 px-4 pt-3.5">
        {area === 'apps' && <AppStorePanel refreshNonce={cashRefreshNonce} />}

        {/* Dedicated Cash Tab: 5-Number Cash Header + Power BI Cash Trend & Pipeline Mix */}
        {area === 'cash' && (
          <>
            <CashHeader refreshNonce={cashRefreshNonce} />
            <CashBiPanels
              crmData={cashCrmData}
              loading={cashCrmLoading && !cashCrmData}
              onJumpToCrmSegment={(seg) => {
                setSegment(seg);
                handleSelectArea('crm_revenue');
              }}
            />
          </>
        )}

        {/* Honest Error State + Retry */}
        {!ownView && error && !data && (
          <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-2xl border border-rose-200/80 bg-white px-4 py-3 text-xs shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
            <div className="flex min-w-0 flex-1 items-center gap-2 text-rose-900">
              <span className="h-2 w-2 shrink-0 rounded-full bg-rose-500" aria-hidden="true" />
              <span className="min-w-0 flex-1">{error}</span>
            </div>
            <button
              type="button"
              onClick={() => loadArea({ force: true })}
              className="min-h-[38px] shrink-0 rounded-xl bg-rose-600 px-3.5 text-xs font-semibold text-white active:bg-rose-700"
            >
              Erneut laden
            </button>
          </div>
        )}

        {/* Power BI KPI Ribbon with inline Sparklines (hidden on Cash & SEO where GSC has full-color scorecards) */}
        {!ownView && area !== 'seo' && !(area === 'retention' && pieceKey) && (
          <BiKpiRibbon items={ribbonKpis} loading={loading && !data} />
        )}

        {/* Area-Specific Power BI Interactive Chart Grids */}
        {area === 'outreach' && (
          <OutreachBiPanels
            data={data}
            loading={loading && !data}
            selectedChannel={channel}
            period={period}
            onSelectChannel={setChannel}
            onSwitchPeriodAll={() => setPeriod('all')}
          />
        )}

        {area === 'seo' && (
          <SeoBiPanels
            data={data}
            loading={loading && !data}
            selectedDomain={domain}
            onSelectDomain={setDomain}
          />
        )}

        {area === 'funnels' && <FunnelsBiPanels data={data} loading={loading && !data} />}

        {area === 'crm_revenue' && (
          <CrmBiPanels
            data={data}
            loading={loading && !data}
            selectedSegment={segment}
            onSelectSegment={setSegment}
          />
        )}

        {/* Retention: Channel-First + Multi-Platform Overlaid Curves & BI Panels */}
        {area === 'retention' && !pieceKey && (
          <>
            <RetentionCurveChart
              series={
                Array.isArray(data?.all_series) && data.all_series.length > 0
                  ? data.all_series
                  : Array.isArray(data?.series)
                    ? data.series
                    : []
              }
              channelSeries={Array.isArray(data?.channel_series) ? data.channel_series : []}
              reels={Array.isArray(data?.breakdown) ? data.breakdown : cachedRetentionReels}
              loading={loading && !data}
              groupMode={retentionGroupMode}
              onGroupModeChange={setRetentionGroupMode}
              selectedBrands={selectedBrands}
              onToggleBrand={handleToggleBrand}
              onSelectAllBrands={handleSelectAllBrands}
              selectedPlatforms={selectedPlatforms}
              onTogglePlatform={handleTogglePlatform}
              onSelectAllPlatforms={handleSelectAllPlatforms}
              backgroundCurves={retentionBackgroundCurves}
              comparedCurves={comparedReels}
              onRemoveCompared={handleRemoveComparedReel}
              platformSummary={Array.isArray(data?.platform_summary) ? data.platform_summary : []}
              channelSummary={Array.isArray(data?.channel_summary) ? data.channel_summary : []}
              onOpenReel={(nextKey) => setPieceKey(nextKey)}
            />

            <RetentionBiPanels
              channelSummary={Array.isArray(data?.channel_summary) ? data.channel_summary : []}
              platformSummary={Array.isArray(data?.platform_summary) ? data.platform_summary : []}
              reels={Array.isArray(data?.breakdown) ? data.breakdown : cachedRetentionReels}
              selectedBrands={selectedBrands}
              selectedPlatforms={selectedPlatforms}
              onToggleBrand={handleToggleBrand}
              onTogglePlatform={handleTogglePlatform}
              onSelectReel={(nextKey) => setPieceKey(nextKey)}
              loading={loading && !data}
            />
          </>
        )}

        {/* Retention: Compact Horizontal Channel Strip -> Reel List with 9:16 Mini-Thumbs */}
        {area === 'retention' && (
          <ReelChannelPicker
            channels={retentionChannels}
            channelsLoading={retentionChannelsLoading}
            selectedBrand={selectedBrands.length === 1 ? selectedBrands[0] : 'all'}
            onSelectBrand={handleSelectRetentionBrand}
            reels={
              pieceKey
                ? cachedRetentionReels
                : Array.isArray(data?.breakdown)
                  ? data.breakdown
                  : cachedRetentionReels
            }
            reelsLoading={loading && !data}
            selectedPieceKey={pieceKey}
            selectedReel={data?.selected_reel ?? null}
            selectedSeries={Array.isArray(data?.series) ? data.series : []}
            selectedLoading={loading}
            onSelectReel={(nextKey) => setPieceKey(nextKey)}
            onBackToChannel={() => setPieceKey('')}
            comparedIds={comparedIds}
            onToggleCompare={handleToggleCompareReel}
          />
        )}

        {/* Visual Funnel + Drilldown Table (side-by-side on desktop BI canvas) */}
        {!ownView && !(area === 'retention' && pieceKey) && (
          <div className={area !== 'retention' ? 'grid grid-cols-1 gap-3.5 lg:grid-cols-2' : ''}>
            <VisualFunnelCard
              funnel={data?.funnel}
              periodLabel={periodMeta.short}
              loading={loading && !data}
              emptyMessage={
                error
                  ? 'Trichter nicht verfügbar, solange der Endpunkt nicht antwortet.'
                  : 'Keine Trichter-Stufen im gewählten Zeitraum.'
              }
            />

            {area !== 'retention' && (
              <DrilldownTable
                rows={Array.isArray(data?.breakdown) ? data.breakdown : []}
                title={areaMeta.breakdownTitle}
                loading={loading && !data}
                emptyMessage={
                  error
                    ? 'Detaildaten konnten nicht geladen werden.'
                    : 'Keine Einträge im gewählten Zeitraum.'
                }
              />
            )}
          </div>
        )}

        {/* Existing KI-Karte SVG Funnel as collapsible Live Detail in Funnels tab */}
        {area === 'funnels' && <LegacyLiveNumbersDetail period={period} />}

        {/* Area-specific Data Gaps & Alerts */}
        {!ownView && <GapBanner alerts={combinedAlerts} gaps={areaGaps} />}

        {/* System-wide Data Gaps (/api/mobile/hub/gaps) on demand */}
        <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
          <div className="flex min-h-[44px] items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="text-[13px] font-semibold text-slate-800">Systemweite Datenlücken</div>
              <div className="text-[11px] text-slate-400">
                Alle offenen Lücken über alle 5 Bereiche
              </div>
            </div>
            <button
              type="button"
              onClick={() => loadGlobalGaps(Boolean(globalGaps))}
              disabled={globalGapsLoading}
              className="min-h-[38px] shrink-0 rounded-xl border border-slate-200/80 bg-slate-50/90 px-3 text-xs font-semibold text-slate-700 transition-colors active:bg-slate-100 disabled:opacity-50"
            >
              {globalGapsLoading
                ? 'Lädt …'
                : globalGaps
                  ? 'Aktualisieren'
                  : 'Prüfen'}
            </button>
          </div>

          {globalGapsError && (
            <p className="mt-2 text-xs text-rose-700">{globalGapsError}</p>
          )}

          {globalGaps && (
            <div className="mt-3">
              {Array.isArray(globalGaps.gaps) && globalGaps.gaps.length > 0 ? (
                <GapBanner
                  title="Alle System-Lücken"
                  alerts={globalGaps.alerts || []}
                  gaps={globalGaps.gaps}
                  defaultOpen
                />
              ) : (
                <p className="rounded-xl border border-emerald-200/70 bg-emerald-50/70 px-3 py-2 text-xs font-medium text-emerald-800">
                  Keine offenen Datenlücken gemeldet.
                </p>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
