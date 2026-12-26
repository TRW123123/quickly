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
  'from-slate-800 to-indigo-600',
  'from-indigo-600 to-indigo-500',
  'from-indigo-500 to-violet-500',
  'from-violet-500 to-teal-500',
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
      <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
        <div className="mb-4 flex items-center justify-between gap-2">
          <div className="h-3.5 w-36 animate-pulse rounded bg-slate-200" />
          <div className="h-5 w-14 animate-pulse rounded-md bg-slate-100" />
        </div>
        <div className="space-y-3.5">
          {[100, 76, 54, 36, 22].map((w, i) => (
            <div key={i} className="space-y-1.5">
              <div className="flex justify-between">
                <div className="h-3 w-28 animate-pulse rounded bg-slate-100" />
                <div className="h-3 w-12 animate-pulse rounded bg-slate-100" />
              </div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full animate-pulse rounded-full bg-slate-200"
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
    <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
      <div className="mb-3.5 flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
            {funnel?.title || 'Trichter'}
          </h2>
          {overallRate && (
            <p className="mt-1 text-xs text-slate-500 tabular-nums">
              Gesamt-Conversion{' '}
              <span className="font-semibold text-emerald-700">{overallRate}</span>
            </p>
          )}
        </div>
        {periodLabel && (
          <span className="inline-flex shrink-0 items-center rounded-lg border border-slate-200/75 bg-slate-50/90 px-2 py-0.5 text-[11px] font-medium text-slate-500">
            {periodLabel}
          </span>
        )}
      </div>

      {stages.length === 0 ? (
        <p className="py-5 text-center text-sm text-slate-400">{emptyMessage}</p>
      ) : (
        <div className="space-y-1" role="list" aria-label={funnel?.title || 'Trichter-Stufen'}>
          {stages.map((stage, idx) => {
            const isMissing = Boolean(stage.missing_reason);
            const parentStage = stage.parent ? stageByKey.get(stage.parent) : null;
            const rateLabel = formatRatePct(stage.rate_pct);
            const isSelected = selectedKey === stage.key;

            if (isMissing) {
              return (
                <div key={stage.key} role="listitem" className="pt-1.5">
                  <div className="rounded-xl border border-dashed border-amber-300/80 bg-amber-50/45 px-3 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500"
                          aria-hidden="true"
                        />
                        <span className="truncate text-xs font-medium text-slate-700">
                          {stage.label}
                        </span>
                      </div>
                      <span className="shrink-0 rounded-md border border-amber-200/80 bg-white/80 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                        Daten fehlen
                      </span>
                    </div>
                    <p className="mt-1 pl-3.5 text-[11px] leading-snug text-amber-900/75">
                      {stage.missing_reason}
                    </p>
                  </div>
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
                {/* Crisp step-to-step conversion connector */}
                {idx > 0 && rateLabel && (
                  <div className="flex items-center gap-1.5 px-1 py-0.5 text-[10.5px] font-medium text-slate-400 tabular-nums">
                    <span className="text-slate-300" aria-hidden="true">
                      ↓
                    </span>
                    <span
                      className="text-slate-500"
                      title={parentStage ? `Quote von ${parentStage.label}` : 'Conversion-Rate'}
                    >
                      {rateLabel}
                    </span>
                    {parentStage && (
                      <span className="truncate text-[10px] text-slate-400">
                        von {parentStage.label}
                      </span>
                    )}
                  </div>
                )}

                <button
                  type="button"
                  onClick={() => setSelectedKey((cur) => (cur === stage.key ? null : stage.key))}
                  aria-pressed={isSelected}
                  className={`flex min-h-[44px] w-full flex-col justify-center rounded-xl px-2.5 py-2 text-left transition-colors ${
                    isSelected
                      ? 'bg-indigo-50/60 ring-1 ring-indigo-200/90'
                      : 'active:bg-slate-50'
                  }`}
                >
                  <div className="mb-1.5 flex items-baseline justify-between gap-2">
                    <span className="truncate text-[13px] font-medium text-slate-700">
                      {stage.label}
                    </span>
                    <span className="shrink-0 text-[13.5px] font-bold tracking-tight text-slate-950 tabular-nums">
                      {hasValue ? formatInt(numericCount) : '—'}
                    </span>
                  </div>
                  <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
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
        <div className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/90 px-3.5 py-2.5 text-xs">
          <div className="min-w-0">
            <div className="font-semibold text-slate-900">
              {selectedStage.label}{' '}
              <span className="ml-1 font-bold text-indigo-700 tabular-nums">
                {selectedStage.count !== null ? formatInt(selectedStage.count) : '—'}
              </span>
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-slate-500 tabular-nums">
              {selectedParent && (
                <span>
                  Bezug: <strong className="font-medium text-slate-700">{selectedParent.label}</strong>
                </span>
              )}
              {formatRatePct(selectedStage.rate_pct) && (
                <span>
                  Quote:{' '}
                  <strong className="font-semibold text-indigo-700">
                    {formatRatePct(selectedStage.rate_pct)}
                  </strong>
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setSelectedKey(null)}
            aria-label="Detail schließen"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors active:bg-slate-200/60 active:text-slate-700"
          >
            <svg viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
              <path d="M6 6l8 8M14 6l-8 8" />
            </svg>
          </button>
        </div>
      )}
    </section>
  );
}
