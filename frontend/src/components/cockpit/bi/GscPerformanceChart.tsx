import { useMemo, useState } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { CockpitKpi } from '../../../types/cockpit';
import { formatBiCompact, formatBiExact, type BiMetricUnit } from './BiTimeSeriesChart';

interface GscMetricDef {
  id: 'clicks' | 'impressions' | 'ctr_pct' | 'avg_position' | 'geo_citations';
  kpiKey: string;
  label: string;
  shortLabel: string;
  color: string;
  unit: BiMetricUnit;
  reversed?: boolean;
  defaultActive: boolean;
}

const GSC_METRICS: GscMetricDef[] = [
  {
    id: 'clicks',
    kpiKey: 'clicks',
    label: 'Klicks gesamt',
    shortLabel: 'Klicks',
    color: '#1A73E8', // Official Google Search Console Blue
    unit: 'count',
    defaultActive: true,
  },
  {
    id: 'impressions',
    kpiKey: 'impressions',
    label: 'Impressionen',
    shortLabel: 'Impr.',
    color: '#7B1FA2', // Official Google Search Console Purple
    unit: 'count',
    defaultActive: true,
  },
  {
    id: 'ctr_pct',
    kpiKey: 'ctr',
    label: 'Ø CTR',
    shortLabel: 'CTR',
    color: '#00897B', // Official Google Search Console Teal
    unit: 'pct',
    defaultActive: false,
  },
  {
    id: 'avg_position',
    kpiKey: 'avg_position',
    label: 'Ø Position',
    shortLabel: 'Pos.',
    color: '#E65100', // Official Google Search Console Orange
    unit: 'pos',
    reversed: true,
    defaultActive: false,
  },
  {
    id: 'geo_citations',
    kpiKey: 'geo_citations',
    label: 'GEO-Zitate',
    shortLabel: 'GEO',
    color: '#059669', // AI Search Emerald
    unit: 'count',
    defaultActive: false,
  },
];

interface GscPerformanceChartProps {
  kpis: CockpitKpi[];
  series: Record<string, unknown>[];
  selectedDomain?: string;
  onClearDomain?: () => void;
  loading?: boolean;
}

function formatDateLabel(raw: unknown): string {
  const s = String(raw || '');
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) {
    return `${s.slice(8, 10)}.${s.slice(5, 7)}.`;
  }
  return s;
}

function formatDeltaText(delta: number | null | undefined, reversed?: boolean) {
  if (delta === null || delta === undefined || !Number.isFinite(delta) || Math.abs(delta) < 0.05) {
    return null;
  }
  const abs = Math.abs(delta);
  const num = abs < 10 ? abs.toFixed(1).replace('.', ',') : String(Math.round(abs));
  const sign = delta > 0 ? '+' : '−';
  const good = reversed ? delta < 0 : delta > 0;
  return { text: `${sign}${num}%`, good };
}

/**
 * Authentic Google Search Console (GSC) Performance Chart:
 * Full-color toggleable scorecard tiles across the top seamlessly attached to
 * a multi-axis synchronized line graph (including inverted Position axis).
 */
export default function GscPerformanceChart({
  kpis,
  series,
  selectedDomain,
  onClearDomain,
  loading = false,
}: GscPerformanceChartProps) {
  const [activeIds, setActiveIds] = useState<string[]>(() =>
    GSC_METRICS.filter((m) => m.defaultActive).map((m) => m.id)
  );

  const toggleMetric = (id: string) => {
    setActiveIds((prev) => {
      if (prev.includes(id)) {
        if (prev.length <= 1) return prev; // Keep at least 1 metric visible
        return prev.filter((x) => x !== id);
      }
      return [...prev, id];
    });
  };

  const kpiByKey = useMemo(() => {
    const m = new Map<string, CockpitKpi>();
    (Array.isArray(kpis) ? kpis : []).forEach((k) => m.set(k.key, k));
    return m;
  }, [kpis]);

  const chartData = useMemo(() => {
    return (Array.isArray(series) ? series : []).map((row) => {
      const clicks = Number(row.clicks || 0);
      const impressions = Number(row.impressions || 0);
      const ctr =
        row.ctr_pct !== undefined && row.ctr_pct !== null
          ? Number(row.ctr_pct)
          : impressions > 0
            ? Math.round((clicks / impressions) * 10000) / 100
            : 0;
      const pos =
        row.avg_position !== undefined && row.avg_position !== null && Number(row.avg_position) > 0
          ? Number(row.avg_position)
          : null;
      return {
        ...row,
        __xLabel: formatDateLabel(row.date),
        clicks,
        impressions,
        ctr_pct: ctr,
        avg_position: pos,
        geo_citations: Number(row.geo_citations || 0),
      };
    });
  }, [series]);

  const activeMetrics = useMemo(
    () => GSC_METRICS.filter((m) => activeIds.includes(m.id)),
    [activeIds]
  );

  // First active metric uses visible left Y-axis; second uses visible right Y-axis;
  // 3rd+ metrics each get their own hidden scaled Y-axis so every curve keeps full vertical shape (just like GSC!).
  const leftMetric = activeMetrics[0] ?? GSC_METRICS[0];
  const rightMetric = activeMetrics[1] ?? null;

  return (
    <section
      aria-label="Google Search Console Leistung"
      className="overflow-hidden rounded-2xl border border-slate-200/85 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04),0_6px_18px_-8px_rgba(15,23,42,0.07)]"
    >
      {/* GSC Top Bar: Title + Domain Filter Badge */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-5 w-5 items-center justify-center rounded-md bg-[#1A73E8]/10 text-[11px] font-bold text-[#1A73E8]">
            G
          </span>
          <span className="text-[12.5px] font-semibold text-slate-800">
            Search Console · Leistung
          </span>
          <span className="hidden text-[11px] text-slate-400 sm:inline">
            Kacheln antippen zum Ein-/Ausblenden der Kurven
          </span>
        </div>

        {selectedDomain && selectedDomain !== 'all' && onClearDomain && (
          <button
            type="button"
            onClick={onClearDomain}
            className="inline-flex min-h-[26px] items-center gap-1 rounded-full border border-[#1A73E8]/30 bg-[#1A73E8]/10 px-2.5 text-[11px] font-semibold text-[#1A73E8] active:bg-[#1A73E8]/20"
          >
            <span>{selectedDomain}</span>
            <span aria-hidden="true">×</span>
          </button>
        )}
      </div>

      {/* GSC Signature Full-Color Clickable Scorecard Strip */}
      <div className="grid grid-cols-2 border-b border-slate-200/80 sm:grid-cols-5">
        {GSC_METRICS.map((m, idx) => {
          const isActive = activeIds.includes(m.id);
          const kpi = kpiByKey.get(m.kpiKey);
          const val = kpi?.value;
          const delta = formatDeltaText(kpi?.delta_pct, m.reversed);
          const isLastOdd = idx === GSC_METRICS.length - 1;

          return (
            <button
              key={m.id}
              type="button"
              onClick={() => toggleMetric(m.id)}
              aria-pressed={isActive}
              style={isActive ? { backgroundColor: m.color } : undefined}
              className={`group relative flex min-h-[82px] flex-col justify-between border-b border-r border-slate-200/70 px-3.5 py-3 text-left transition-all last:border-r-0 sm:border-b-0 ${
                isLastOdd ? 'col-span-2 sm:col-span-1' : ''
              } ${
                isActive
                  ? 'text-white'
                  : 'bg-white text-slate-700 hover:bg-slate-50/90 active:bg-slate-100/80'
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <span className="flex min-w-0 items-center gap-1.5">
                  <span
                    className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] border text-[10px] font-bold ${
                      isActive
                        ? 'border-white/70 bg-white/20 text-white'
                        : 'border-slate-300 bg-white text-transparent'
                    }`}
                    style={!isActive ? { borderColor: m.color } : undefined}
                    aria-hidden="true"
                  >
                    ✓
                  </span>
                  <span
                    className={`truncate text-[11px] font-semibold ${
                      isActive ? 'text-white/95' : 'text-slate-600'
                    }`}
                  >
                    {m.label}
                  </span>
                </span>
              </div>

              <div className="mt-2 flex items-baseline justify-between gap-1.5 tabular-nums">
                {loading && val === undefined ? (
                  <div
                    className={`h-6 w-16 animate-pulse rounded ${
                      isActive ? 'bg-white/25' : 'bg-slate-200'
                    }`}
                  />
                ) : (
                  <span
                    className={`truncate text-[22px] font-bold leading-none tracking-[-0.02em] ${
                      isActive ? 'text-white' : 'text-slate-900'
                    }`}
                  >
                    {val !== null && val !== undefined && Number.isFinite(val)
                      ? formatBiCompact(val, m.unit)
                      : '—'}
                  </span>
                )}

                {delta && (
                  <span
                    className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                      isActive
                        ? 'bg-white/20 text-white'
                        : delta.good
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-rose-50 text-rose-700'
                    }`}
                  >
                    {delta.text}
                  </span>
                )}
              </div>
            </button>
          );
        })}
      </div>

      {/* GSC Multi-Line Chart Area */}
      <div className="px-3 pb-3 pt-4 sm:px-4">
        {loading && chartData.length === 0 ? (
          <div className="h-[250px] w-full animate-pulse rounded-xl bg-slate-100" />
        ) : chartData.length === 0 ? (
          <div className="flex h-[200px] items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/60 text-xs text-slate-400">
            Keine täglichen Search-Console-Daten im gewählten Zeitraum.
          </div>
        ) : (
          <div style={{ width: '100%', height: 255 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 8, right: rightMetric ? 4 : 12, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="2 3" vertical={false} stroke="#E2E8F0" />

                <XAxis
                  dataKey="__xLabel"
                  tick={{ fontSize: 10.5, fill: '#64748B' }}
                  tickLine={false}
                  axisLine={{ stroke: '#CBD5E1' }}
                  minTickGap={22}
                />

                {/* Visible Left Y-Axis colored to first active GSC metric */}
                <YAxis
                  yAxisId={leftMetric.id}
                  orientation="left"
                  reversed={Boolean(leftMetric.reversed)}
                  tick={{ fontSize: 10.5, fill: leftMetric.color, fontWeight: 500 }}
                  tickLine={false}
                  axisLine={false}
                  width={48}
                  tickFormatter={(v) => formatBiCompact(Number(v), leftMetric.unit)}
                />

                {/* Visible Right Y-Axis colored to second active GSC metric */}
                {rightMetric && (
                  <YAxis
                    yAxisId={rightMetric.id}
                    orientation="right"
                    reversed={Boolean(rightMetric.reversed)}
                    tick={{ fontSize: 10.5, fill: rightMetric.color, fontWeight: 500 }}
                    tickLine={false}
                    axisLine={false}
                    width={46}
                    tickFormatter={(v) => formatBiCompact(Number(v), rightMetric.unit)}
                  />
                )}

                {/* Independent hidden Y-Axes for 3rd/4th/5th active GSC metrics so each curve keeps full scale */}
                {activeMetrics.slice(2).map((m) => (
                  <YAxis
                    key={m.id}
                    yAxisId={m.id}
                    hide
                    reversed={Boolean(m.reversed)}
                  />
                ))}

                <Tooltip
                  cursor={{ stroke: '#64748B', strokeWidth: 1, strokeDasharray: '3 3' }}
                  content={({ active, payload, label }) => {
                    if (!active || !payload || payload.length === 0) return null;
                    return (
                      <div className="min-w-[168px] rounded-xl border border-slate-700/80 bg-slate-950/95 px-3 py-2.5 text-[11.5px] text-white shadow-xl">
                        <div className="mb-1.5 border-b border-white/10 pb-1 font-semibold text-slate-300 tabular-nums">
                          {label}
                        </div>
                        <div className="space-y-1 tabular-nums">
                          {activeMetrics.map((m) => {
                            const entry = payload.find((p) => p.dataKey === m.id);
                            const v = entry ? Number(entry.value) : NaN;
                            return (
                              <div key={m.id} className="flex items-center justify-between gap-4">
                                <span className="inline-flex items-center gap-1.5 text-slate-300">
                                  <span
                                    className="h-2.5 w-2.5 rounded-[3px]"
                                    style={{ backgroundColor: m.color }}
                                  />
                                  <span>{m.shortLabel}</span>
                                </span>
                                <strong className="font-semibold text-white">
                                  {Number.isFinite(v) ? formatBiExact(v, m.unit) : '—'}
                                </strong>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    );
                  }}
                />

                {activeMetrics.map((m) => (
                  <Line
                    key={m.id}
                    yAxisId={m.id}
                    type="monotone"
                    dataKey={m.id}
                    name={m.label}
                    stroke={m.color}
                    strokeWidth={2.25}
                    dot={false}
                    activeDot={{ r: 4.5, fill: m.color, stroke: '#ffffff', strokeWidth: 2 }}
                    connectNulls
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}

        {/* Axis Color Legend Footer */}
        {activeMetrics.length > 0 && (
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-[10.5px] text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: leftMetric.color }} />
              <span>Linke Achse: {leftMetric.label}{leftMetric.reversed ? ' (#1 oben)' : ''}</span>
            </span>
            {rightMetric && (
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: rightMetric.color }} />
                <span>Rechte Achse: {rightMetric.label}{rightMetric.reversed ? ' (#1 oben)' : ''}</span>
              </span>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
