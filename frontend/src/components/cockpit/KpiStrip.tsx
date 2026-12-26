import { formatEur, formatInt } from '../../pages/mobile/mobileFormat';
import type { CockpitKpi, CockpitKpiUnit } from '../../types/cockpit';

interface KpiStripProps {
  kpis: CockpitKpi[];
  loading?: boolean;
}

function formatKpiValue(value: number | null, unit: CockpitKpiUnit): string {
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
  const rounded = Math.abs(delta) < 10 ? delta.toFixed(1).replace('.', ',') : String(Math.round(delta));
  const prefix = delta > 0 ? '+' : '';
  const isNeutral = Math.abs(delta) < 0.05;
  // For search position (`pos`), lower numbers are better, so negative delta is positive progress.
  const isGood = unit === 'pos' ? delta < 0 : delta > 0;
  const tone = isNeutral
    ? 'bg-slate-100 text-slate-500'
    : isGood
      ? 'bg-emerald-50 text-emerald-700'
      : 'bg-rose-50 text-rose-700';

  return {
    text: `${prefix}${rounded} %`,
    tone,
  };
}

export default function KpiStrip({ kpis, loading = false }: KpiStripProps) {
  if (loading && (!kpis || kpis.length === 0)) {
    return (
      <div className="grid grid-cols-2 gap-2.5">
        {[0, 1, 2, 3].map((idx) => (
          <div
            key={idx}
            className="rounded-2xl border border-slate-200/80 bg-white px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
          >
            <div className="h-3 w-20 animate-pulse rounded bg-slate-100" />
            <div className="mt-2.5 h-6 w-16 animate-pulse rounded bg-slate-200" />
          </div>
        ))}
      </div>
    );
  }

  if (!Array.isArray(kpis) || kpis.length === 0) {
    return null;
  }

  return (
    <div className="grid grid-cols-2 gap-2.5" role="list" aria-label="Kennzahlen">
      {kpis.map((kpi) => {
        const delta = formatDelta(kpi.delta_pct, kpi.unit);
        const valueText = formatKpiValue(kpi.value, kpi.unit);
        const isMissing = kpi.value === null || kpi.value === undefined;

        return (
          <div
            key={kpi.key}
            role="listitem"
            className="min-w-0 rounded-2xl border border-slate-200/80 bg-white px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
          >
            <div className="truncate text-[11px] font-medium text-slate-500">{kpi.label}</div>
            <div className="mt-1.5 flex items-baseline justify-between gap-1.5">
              <span
                className={`truncate text-lg font-bold tracking-tight tabular-nums ${
                  isMissing ? 'text-slate-300' : 'text-slate-900'
                }`}
              >
                {valueText}
              </span>
              {delta && (
                <span
                  className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${delta.tone}`}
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
