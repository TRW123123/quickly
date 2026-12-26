import { useMemo, useState } from 'react';
import { formatInt } from '../../pages/mobile/mobileFormat';
import type { CockpitFunnel, CockpitFunnelStage } from '../../types/cockpit';

interface VisualFunnelCardProps {
  funnel: CockpitFunnel | null | undefined;
  periodLabel?: string;
  loading?: boolean;
  emptyMessage?: string;
}

const STAGE_BAR_STYLES = [
  'from-indigo-700 to-indigo-500',
  'from-indigo-600 to-violet-500',
  'from-violet-600 to-purple-500',
  'from-purple-600 to-teal-500',
  'from-teal-600 to-emerald-500',
  'from-emerald-600 to-emerald-400',
];

function formatRatePct(rate: number | null | undefined): string | null {
  if (rate === null || rate === undefined || !Number.isFinite(rate)) return null;
  if (rate > 0 && rate < 10) {
    return `${rate.toFixed(1).replace('.', ',')} %`;
  }
  return `${Math.round(rate)} %`;
}

export default function VisualFunnelCard({
  funnel,
  periodLabel,
  loading = false,
  emptyMessage = 'Keine Trichter-Daten im gewählten Zeitraum.',
}: VisualFunnelCardProps) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  const stages: CockpitFunnelStage[] = useMemo(
    () => (Array.isArray(funnel?.stages) ? funnel.stages : []),
    [funnel]
  );

  const stageByKey = useMemo(() => {
    const map = new Map<string, CockpitFunnelStage>();
    stages.forEach((s) => map.set(s.key, s));
    return map;
  }, [stages]);

  const maxCount = useMemo(() => {
    const nums = stages
      .filter((s) => !s.missing_reason && typeof s.count === 'number' && Number.isFinite(s.count))
      .map((s) => s.count as number);
    return Math.max(1, ...nums);
  }, [stages]);

  const availableStages = useMemo(
    () => stages.filter((s) => !s.missing_reason && s.count !== null && Number.isFinite(s.count)),
    [stages]
  );

  const overallRate = useMemo(() => {
    if (availableStages.length < 2) return null;
    const first = availableStages[0].count ?? 0;
    const last = availableStages[availableStages.length - 1].count ?? 0;
    if (first <= 0) return null;
    return formatRatePct((last / first) * 100);
  }, [availableStages]);

  const selectedStage = selectedKey ? stageByKey.get(selectedKey) ?? null : null;
  const selectedParent =
    selectedStage && selectedStage.parent ? stageByKey.get(selectedStage.parent) ?? null : null;

  if (loading && stages.length === 0) {
    return (
      <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="mb-4 flex items-center justify-between gap-2">
          <div className="h-3.5 w-36 animate-pulse rounded bg-slate-200" />
          <div className="h-5 w-16 animate-pulse rounded-full bg-slate-100" />
        </div>
        <div className="space-y-3">
          {[100, 78, 56, 38, 24].map((w, i) => (
            <div key={i} className="space-y-1.5">
              <div className="flex justify-between">
                <div className="h-3 w-28 animate-pulse rounded bg-slate-100" />
                <div className="h-3 w-12 animate-pulse rounded bg-slate-100" />
              </div>
              <div className="h-8 w-full overflow-hidden rounded-xl bg-slate-100">
                <div
                  className="h-full animate-pulse rounded-xl bg-slate-200"
                  style={{ width: `${w}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate text-xs font-semibold uppercase tracking-wider text-slate-500">
            {funnel?.title || 'Trichter'}
          </h2>
          {overallRate && (
            <p className="mt-0.5 text-[11px] text-slate-400 tabular-nums">
              Gesamt-Quote: <span className="font-semibold text-emerald-700">{overallRate}</span>
            </p>
          )}
        </div>
        {periodLabel && (
          <span className="inline-flex shrink-0 items-center rounded-full border border-slate-200/90 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
            {periodLabel}
          </span>
        )}
      </div>

      {stages.length === 0 ? (
        <p className="py-4 text-sm text-slate-500">{emptyMessage}</p>
      ) : (
        <div className="space-y-2.5" role="list" aria-label={funnel?.title || 'Trichter-Stufen'}>
          {stages.map((stage, idx) => {
            const isMissing = Boolean(stage.missing_reason);
            const parentStage = stage.parent ? stageByKey.get(stage.parent) : null;
            const rateLabel = formatRatePct(stage.rate_pct);
            const isSelected = selectedKey === stage.key;

            if (isMissing) {
              return (
                <div
                  key={stage.key}
                  role="listitem"
                  className="rounded-xl border border-dashed border-amber-300 bg-amber-50/85 px-3 py-2.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-amber-200 text-[10px] font-bold text-amber-900"
                        aria-hidden="true"
                      >
                        !
                      </span>
                      <span className="truncate text-xs font-semibold text-amber-950">
                        {stage.label}
                      </span>
                    </div>
                    <span className="shrink-0 rounded-full bg-amber-200/80 px-2 py-0.5 text-[10px] font-semibold text-amber-950">
                      Daten fehlen
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] leading-snug text-amber-900/90">
                    {stage.missing_reason}
                  </p>
                </div>
              );
            }

            const hasValue = stage.count !== null && Number.isFinite(stage.count);
            const numericCount = hasValue ? Math.max(0, stage.count as number) : 0;
            // Subtle root-scaled width so small bottom-of-funnel stages remain visible on mobile.
            const barWidthPct = hasValue
              ? numericCount > 0
                ? Math.max(8, Math.round(Math.pow(numericCount / maxCount, 0.58) * 100))
                : 0
              : 0;
            const gradient =
              STAGE_BAR_STYLES[
                Math.min(
                  STAGE_BAR_STYLES.length - 1,
                  Math.floor((idx / Math.max(1, stages.length - 1)) * (STAGE_BAR_STYLES.length - 1))
                )
              ];

            return (
              <div key={stage.key} role="listitem">
                <button
                  type="button"
                  onClick={() => setSelectedKey((cur) => (cur === stage.key ? null : stage.key))}
                  aria-pressed={isSelected}
                  className={`block w-full rounded-xl p-1.5 -mx-1.5 text-left transition-colors active:bg-slate-50 ${
                    isSelected ? 'bg-indigo-50/70 ring-1 ring-indigo-200' : ''
                  }`}
                >
                  <div className="mb-1 flex items-baseline justify-between gap-2 text-xs">
                    <span className="truncate font-medium text-slate-700">{stage.label}</span>
                    <div className="flex shrink-0 items-baseline gap-2 tabular-nums">
                      {rateLabel && (
                        <span
                          className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600"
                          title={parentStage ? `Quote von ${parentStage.label}` : 'Conversion-Rate'}
                        >
                          {rateLabel}
                        </span>
                      )}
                      <span className="font-bold text-slate-900">
                        {hasValue ? formatInt(numericCount) : '—'}
                      </span>
                    </div>
                  </div>
                  <div className="h-3 w-full overflow-hidden rounded-full bg-slate-100">
                    {barWidthPct > 0 && (
                      <div
                        className={`h-full rounded-full bg-gradient-to-r transition-all duration-300 ${gradient}`}
                        style={{ width: `${barWidthPct}%` }}
                      />
                    )}
                  </div>
                </button>
              </div>
            );
          })}
        </div>
      )}

      {selectedStage && !selectedStage.missing_reason && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-100 bg-indigo-50/70 px-3 py-2 text-xs">
          <div className="font-semibold text-slate-900">
            {selectedStage.label}:{' '}
            <span className="tabular-nums">
              {selectedStage.count !== null ? formatInt(selectedStage.count) : '—'}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600 tabular-nums">
            {selectedParent && (
              <span>
                Bezug: <strong className="text-slate-800">{selectedParent.label}</strong>
              </span>
            )}
            {formatRatePct(selectedStage.rate_pct) && (
              <span>
                Quote:{' '}
                <strong className="text-indigo-700">{formatRatePct(selectedStage.rate_pct)}</strong>
              </span>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
