import { useId } from 'react';
import { formatKpiValue } from '../KpiStrip';
import type { CockpitKpi, CockpitKpiUnit } from '../../../types/cockpit';

export interface BiKpiItem extends CockpitKpi {
  sparkline?: number[];
  accentColor?: string;
}

interface BiKpiRibbonProps {
  items: BiKpiItem[];
  loading?: boolean;
}

const SHORT_LABELS: Record<string, string> = {
  sent: 'Gesendet',
  reply_rate: 'Antwortquote',
  positive_replies: 'Positiv',
  bounce_rate: 'Bounce-Rate',
  auto_paused_inboxes: 'Auto-Pausiert',
  clicks: 'Klicks',
  impressions: 'Impressionen',
  ctr: 'CTR',
  avg_position: 'Ø Position',
  geo_citations: 'GEO-Zitate',
  pages_built: 'Neue Seiten',
  views: 'Views',
  ret_3s_pct: 'Ø 3s-Hold',
  ret_50_pct: 'Ø 50%-Hold',
  completion_rate: 'Completion',
  avg_watch_s: 'Ø Zeit',
  pieces_count: 'Reels',
  kikarte_views: 'ki.karte Views',
  kikarte_pdfs: 'PDFs',
  kikarte_hot: 'Heiß / CRM',
  pf_visits: 'PF Besuche',
  pf_uploaders_corrected: 'Uploader',
  pf_buyers: 'PF Käufer',
  utm_clicks_total: 'UTM-Klicks',
  paid_revenue_eur: 'Bezahlt',
  angebote_eur: 'Angebote',
  open_deals_eur: 'Offene Deals',
  warm_hot_contacts: 'Warm / Heiß',
  due_followups: 'Fällig',
  app_downloads: 'iOS Downloads',
};

function formatDeltaBadge(delta: number | null | undefined, unit: CockpitKpiUnit) {
  if (delta === null || delta === undefined || !Number.isFinite(delta)) return null;
  const abs = Math.abs(delta);
  if (abs < 0.05) return null;
  const rounded = abs < 10 ? abs.toFixed(1).replace('.', ',') : String(Math.round(abs));
  const sign = delta > 0 ? '+' : '−';
  const isGood = unit === 'pos' ? delta < 0 : delta > 0;
  return {
    text: `${sign}${rounded}%`,
    cls: isGood
      ? 'bg-emerald-50 text-emerald-700 border-emerald-200/80'
      : 'bg-rose-50 text-rose-700 border-rose-200/80',
  };
}

function MiniSparkline({ values, color }: { values: number[]; color: string }) {
  const uid = useId().replace(/:/g, '');
  const clean = values.filter((v) => Number.isFinite(v));
  if (clean.length < 2) return null;

  const w = 68;
  const h = 24;
  const pad = 2;
  const min = Math.min(...clean);
  const max = Math.max(...clean);
  const span = max - min || 1;

  const pts = clean.map((v, i) => {
    const x = pad + (i / (clean.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - min) / span) * (h - pad * 2);
    return { x, y };
  });

  const line = pts
    .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
    .join(' ');
  const area = `${line} L ${pts[pts.length - 1].x.toFixed(1)} ${h} L ${pts[0].x.toFixed(1)} ${h} Z`;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-6 w-[68px] shrink-0 overflow-visible" aria-hidden="true">
      <defs>
        <linearGradient id={`spk-${uid}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.24" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#spk-${uid})`} />
      <path d={line} fill="none" stroke={color} strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * Power BI KPI Ribbon: compact 2-col (mobile) / 4-col (desktop) KPI cards with inline trend sparklines.
 */
export default function BiKpiRibbon({ items, loading = false }: BiKpiRibbonProps) {
  if (loading && items.length === 0) {
    return (
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4" aria-busy="true">
        {[0, 1, 2, 3].map((i) => (
          <div
            key={i}
            className="h-[82px] animate-pulse rounded-2xl border border-slate-200/75 bg-white p-3"
          >
            <div className="h-2.5 w-16 rounded bg-slate-100" />
            <div className="mt-3 h-6 w-20 rounded bg-slate-200/80" />
          </div>
        ))}
      </div>
    );
  }

  if (items.length === 0) return null;

  const gridCols =
    items.length === 3
      ? 'grid-cols-2 sm:grid-cols-3'
      : items.length === 5
        ? 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-5'
        : 'grid-cols-2 sm:grid-cols-4';

  return (
    <div className={`grid gap-2.5 ${gridCols}`} role="list" aria-label="KPI Übersicht">
      {items.map((kpi, idx) => {
        const accent = kpi.accentColor || '#2563EB';
        const delta = formatDeltaBadge(kpi.delta_pct, kpi.unit);
        const isLastOdd = items.length % 2 === 1 && idx === items.length - 1;
        return (
          <div
            key={kpi.key}
            role="listitem"
            className={`relative flex min-h-[80px] min-w-0 flex-col justify-between overflow-hidden rounded-2xl border border-slate-200/80 bg-white px-3.5 py-2.5 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-6px_rgba(15,23,42,0.05)] ${
              isLastOdd ? 'col-span-2 sm:col-span-1' : ''
            }`}
          >
            <span
              className="absolute inset-x-0 top-0 h-[2.5px]"
              style={{ backgroundColor: accent, opacity: 0.75 }}
              aria-hidden="true"
            />

            <div className="flex items-center justify-between gap-1.5">
              <span className="truncate text-[10.5px] font-semibold uppercase tracking-[0.05em] text-slate-400">
                {SHORT_LABELS[kpi.key] || kpi.label}
              </span>
              {delta && (
                <span
                  className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[9.5px] font-semibold leading-none tabular-nums ${delta.cls}`}
                >
                  {delta.text}
                </span>
              )}
            </div>

            <div className="mt-2 flex items-end justify-between gap-2">
              <span
                className={`truncate text-[20px] font-bold leading-none tracking-[-0.025em] tabular-nums ${
                  kpi.value === null || kpi.value === undefined ? 'text-slate-300' : 'text-slate-950'
                }`}
              >
                {formatKpiValue(kpi.value, kpi.unit)}
              </span>
              {Array.isArray(kpi.sparkline) && kpi.sparkline.length >= 2 && (
                <MiniSparkline values={kpi.sparkline} color={accent} />
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
