import { formatEur, formatInt } from '../../pages/mobile/mobileFormat';
import type { CockpitKpi, CockpitKpiUnit } from '../../types/cockpit';

interface KpiStripProps {
  kpis: CockpitKpi[];
  loading?: boolean;
}

const SHORT_KPI_LABELS: Record<string, string> = {
  auto_paused_inboxes: 'Auto-Pausiert',
  positive_replies: 'Positiv',
  warm_hot_contacts: 'Warm / Hot',
  due_followups: 'Fällig',
  app_downloads: 'iOS Downloads',
  pf_uploaders_corrected: 'Uploader (korr.)',
  pf_visits: 'PF Besuche',
  pf_buyers: 'PF Käufer',
  utm_clicks_total: 'UTM-Klicks',
  paid_revenue_eur: 'Bezahlter Umsatz',
  angebote_eur: 'Angebote (netto)',
  open_deals_eur: 'Offene Deals',
  pieces_count: 'Reels',
};

function shortKpiLabel(kpi: CockpitKpi): string {
  return SHORT_KPI_LABELS[kpi.key] || kpi.label;
}

export function formatKpiValue(value: number | null, unit: CockpitKpiUnit): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return '—';
  }
  switch (unit) {
    case 'eur':
      return formatEur(value);
    case 'pct':
      return value > 0 && value < 10
        ? `${value.toFixed(1).replace('.', ',')} %`
        : `${Math.round(value)} %`;
    case 'pos':
      return `#${value.toFixed(1).replace('.', ',')}`;
    case 'sec':
      return `${value.toFixed(1).replace('.', ',')} s`;
    case 'count':
    default:
      return formatInt(value);
  }
}

function formatDelta(delta: number | null | undefined, unit: CockpitKpiUnit) {
  if (delta === null || delta === undefined || !Number.isFinite(delta)) {
    return null;
  }
  const abs = Math.abs(delta);
  const rounded = abs < 10 ? abs.toFixed(1).replace('.', ',') : String(Math.round(abs));
  const isNeutral = abs < 0.05;
  const sign = isNeutral ? '' : delta > 0 ? '+' : '−';
  // For search position (`pos`), lower numbers are better, so negative delta is positive progress.
  const isGood = unit === 'pos' ? delta < 0 : delta > 0;
  const tone = isNeutral
    ? 'border-slate-200/80 bg-slate-100/80 text-slate-500'
    : isGood
      ? 'border-emerald-200/70 bg-emerald-50/80 text-emerald-700'
      : 'border-rose-200/70 bg-rose-50/80 text-rose-700';

  return {
    text: `${sign}${rounded} %`,
    tone,
  };
}

export default function KpiStrip({ kpis, loading = false }: KpiStripProps) {
  if (loading && (!kpis || kpis.length === 0)) {
    return (
      <div className="grid grid-cols-2 gap-2.5" aria-busy="true">
        {[0, 1].map((idx) => (
          <div
            key={idx}
            className="flex min-h-[76px] flex-col justify-between rounded-2xl border border-slate-200/75 bg-white px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]"
          >
            <div className="h-2.5 w-20 animate-pulse rounded bg-slate-100" />
            <div className="flex items-baseline justify-between gap-2">
              <div className="h-6 w-16 animate-pulse rounded-md bg-slate-200/80" />
              <div className="h-4 w-10 animate-pulse rounded-full bg-slate-100" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (!Array.isArray(kpis) || kpis.length === 0) {
    return null;
  }

  const hasTrailingOdd = kpis.length > 1 && kpis.length % 2 === 1;

  return (
    <div className="grid grid-cols-2 gap-2.5" role="list" aria-label="Kennzahlen">
      {kpis.map((kpi, idx) => {
        const delta = formatDelta(kpi.delta_pct, kpi.unit);
        const valueText = formatKpiValue(kpi.value, kpi.unit);
        const isMissing = kpi.value === null || kpi.value === undefined;
        const spanFull = hasTrailingOdd && idx === kpis.length - 1;

        return (
          <div
            key={kpi.key}
            role="listitem"
            className={`flex min-h-[76px] min-w-0 flex-col justify-between rounded-2xl border border-slate-200/75 bg-gradient-to-b from-white to-slate-50/35 px-3.5 py-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.9),0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)] ${
              spanFull ? 'col-span-2' : ''
            }`}
          >
            <div className="truncate text-[10.5px] font-semibold uppercase tracking-[0.06em] text-slate-400">
              {shortKpiLabel(kpi)}
            </div>
            <div className="mt-2 flex items-baseline justify-between gap-1.5">
              <span
                className={`truncate text-[21px] font-bold leading-none tracking-[-0.025em] tabular-nums ${
                  isMissing ? 'text-slate-300' : 'text-slate-950'
                }`}
              >
                {valueText}
              </span>
              {delta && (
                <span
                  className={`inline-flex shrink-0 items-center rounded-full border px-1.5 py-0.5 text-[10px] font-semibold leading-none tabular-nums ${delta.tone}`}
                >
                  {delta.text}
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
