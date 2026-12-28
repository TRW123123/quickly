import { useId, useMemo, useState } from 'react';
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import BiChartCard from './BiChartCard';

export type BiMetricUnit = 'count' | 'eur' | 'pct' | 'pos';

export interface BiSeriesDef {
  key: string;
  label: string;
  color: string;
  type: 'bar' | 'line' | 'area';
  unit?: BiMetricUnit;
  yAxisId?: 'left' | 'right';
  stackId?: string;
  defaultHidden?: boolean;
  dashed?: boolean;
}

interface BiTimeSeriesChartProps {
  title: string;
  subtitle?: string;
  data: Record<string, unknown>[];
  xKey?: string;
  series: BiSeriesDef[];
  loading?: boolean;
  emptyMessage?: string;
  allowCumulative?: boolean;
  defaultCumulative?: boolean;
  rightAxisReversed?: boolean;
  rightAxisUnit?: BiMetricUnit;
  leftAxisUnit?: BiMetricUnit;
  height?: number;
  badge?: string;
  className?: string;
}

export function formatBiCompact(value: number, unit: BiMetricUnit = 'count'): string {
  if (!Number.isFinite(value)) return '—';
  if (unit === 'pos') return `#${value.toFixed(1).replace('.', ',')}`;
  if (unit === 'pct') return `${Math.round(value)} %`;
  const abs = Math.abs(value);
  let numStr: string;
  if (abs >= 1_000_000) numStr = `${(value / 1_000_000).toFixed(1).replace('.', ',')}M`;
  else if (abs >= 10_000) numStr = `${Math.round(value / 1_000)}k`;
  else if (abs >= 1_000) numStr = `${(value / 1_000).toFixed(1).replace('.', ',')}k`;
  else if (unit === 'eur' && abs > 0 && abs < 100) numStr = value.toFixed(2).replace('.', ',');
  else numStr = new Intl.NumberFormat('de-DE').format(Math.round(value));
  return unit === 'eur' ? `${numStr} €` : numStr;
}

export function formatBiExact(value: number, unit: BiMetricUnit = 'count'): string {
  if (!Number.isFinite(value)) return '—';
  if (unit === 'eur') {
    return new Intl.NumberFormat('de-DE', {
      style: 'currency',
      currency: 'EUR',
      maximumFractionDigits: Math.abs(value) >= 1000 ? 0 : 2,
    }).format(value);
  }
  if (unit === 'pct') {
    return value > 0 && value < 10
      ? `${value.toFixed(1).replace('.', ',')} %`
      : `${Math.round(value)} %`;
  }
  if (unit === 'pos') return `#${value.toFixed(1).replace('.', ',')}`;
  return new Intl.NumberFormat('de-DE').format(Math.round(value));
}

function formatDateLabel(raw: unknown): string {
  const s = String(raw || '');
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) {
    return `${s.slice(8, 10)}.${s.slice(5, 7)}.`;
  }
  return s;
}

export default function BiTimeSeriesChart({
  title,
  subtitle,
  data,
  xKey = 'date',
  series,
  loading = false,
  emptyMessage = 'Noch keine Zeitreihen-Daten in diesem Zeitraum.',
  allowCumulative = false,
  defaultCumulative = false,
  rightAxisReversed = false,
  rightAxisUnit = 'count',
  leftAxisUnit = 'count',
  height = 210,
  badge,
  className = '',
}: BiTimeSeriesChartProps) {
  const uid = useId().replace(/:/g, '');
  const [mode, setMode] = useState<'daily' | 'cumulative'>(
    defaultCumulative ? 'cumulative' : 'daily'
  );
  const [hiddenKeys, setHiddenKeys] = useState<Record<string, boolean>>(() => {
    const init: Record<string, boolean> = {};
    series.forEach((s) => {
      if (s.defaultHidden) init[s.key] = true;
    });
    return init;
  });

  const toggleSeries = (key: string) => {
    setHiddenKeys((prev) => {
      const visibleCount = series.filter((s) => !prev[s.key]).length;
      // Prevent hiding the very last visible series
      if (!prev[key] && visibleCount <= 1) return prev;
      return { ...prev, [key]: !prev[key] };
    });
  };

  const chartData = useMemo(() => {
    if (!Array.isArray(data) || data.length === 0) return [];
    if (mode !== 'cumulative') {
      return data.map((row) => ({
        ...row,
        __xLabel: formatDateLabel(row[xKey]),
      }));
    }
    const running: Record<string, number> = {};
    return data.map((row) => {
      const next: Record<string, unknown> = {
        ...row,
        __xLabel: formatDateLabel(row[xKey]),
      };
      series.forEach((s) => {
        // Never cumulate averages/positions/percentages
        if (s.unit === 'pos' || s.unit === 'pct') return;
        const v = Number(row[s.key]);
        if (Number.isFinite(v)) {
          running[s.key] = (running[s.key] || 0) + v;
        }
        next[s.key] = Number((running[s.key] || 0).toFixed(2));
      });
      return next;
    });
  }, [data, xKey, mode, series]);

  const activeSeries = useMemo(
    () => series.filter((s) => !hiddenKeys[s.key]),
    [series, hiddenKeys]
  );

  const hasRightAxis = useMemo(
    () => activeSeries.some((s) => s.yAxisId === 'right'),
    [activeSeries]
  );

  const seriesByKey = useMemo(() => {
    const map = new Map<string, BiSeriesDef>();
    series.forEach((s) => map.set(s.key, s));
    return map;
  }, [series]);

  return (
    <BiChartCard
      title={title}
      subtitle={subtitle}
      badge={badge}
      tabs={
        allowCumulative
          ? [
              { id: 'daily', label: 'Täglich' },
              { id: 'cumulative', label: 'Kumuliert' },
            ]
          : undefined
      }
      activeTab={mode}
      onTabChange={(id) => setMode(id as 'daily' | 'cumulative')}
      loading={loading && chartData.length === 0}
      empty={chartData.length === 0}
      emptyMessage={emptyMessage}
      className={className}
    >
      {/* Interactive Power BI Series Legend Pills */}
      {series.length > 1 && (
        <div
          className="mb-2.5 flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="Datenreihen ein- und ausblenden"
        >
          {series.map((s) => {
            const hidden = Boolean(hiddenKeys[s.key]);
            return (
              <button
                key={s.key}
                type="button"
                onClick={() => toggleSeries(s.key)}
                aria-pressed={!hidden}
                className={`inline-flex min-h-[28px] items-center gap-1.5 rounded-full border px-2.5 text-[11px] font-medium transition-all ${
                  hidden
                    ? 'border-slate-200/70 bg-slate-50 text-slate-400 opacity-55'
                    : 'border-slate-200/90 bg-white text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.04)] active:bg-slate-50'
                }`}
              >
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: s.color }}
                  aria-hidden="true"
                />
                <span>{s.label}</span>
              </button>
            );
          })}
        </div>
      )}

      <div style={{ width: '100%', height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ top: 6, right: hasRightAxis ? 2 : 6, left: -14, bottom: 0 }}>
            <defs>
              {activeSeries
                .filter((s) => s.type === 'area' || (mode === 'cumulative' && s.type === 'bar'))
                .map((s) => (
                  <linearGradient key={s.key} id={`bi-grad-${uid}-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor={s.color} stopOpacity={0.24} />
                    <stop offset="95%" stopColor={s.color} stopOpacity={0.01} />
                  </linearGradient>
                ))}
            </defs>

            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#E2E8F0" />

            <XAxis
              dataKey="__xLabel"
              tick={{ fontSize: 10, fill: '#94A3B8' }}
              tickLine={false}
              axisLine={{ stroke: '#E2E8F0' }}
              minTickGap={22}
            />

            <YAxis
              yAxisId="left"
              tick={{ fontSize: 10, fill: '#94A3B8' }}
              tickLine={false}
              axisLine={false}
              width={46}
              tickFormatter={(v) => formatBiCompact(Number(v), leftAxisUnit)}
            />

            {hasRightAxis && (
              <YAxis
                yAxisId="right"
                orientation="right"
                reversed={rightAxisReversed}
                tick={{ fontSize: 10, fill: '#94A3B8' }}
                tickLine={false}
                axisLine={false}
                width={42}
                tickFormatter={(v) => formatBiCompact(Number(v), rightAxisUnit)}
              />
            )}

            <Tooltip
              cursor={{ fill: 'rgba(148, 163, 184, 0.12)', stroke: '#94A3B8', strokeDasharray: '3 3' }}
              content={({ active, payload, label }) => {
                if (!active || !payload || payload.length === 0) return null;
                return (
                  <div className="rounded-xl border border-slate-700/80 bg-slate-950/95 px-3 py-2 text-[11px] text-white shadow-xl backdrop-blur-sm">
                    <div className="mb-1 font-semibold text-slate-300 tabular-nums">{label}</div>
                    <div className="space-y-1 tabular-nums">
                      {payload.map((entry) => {
                        const def = seriesByKey.get(String(entry.dataKey));
                        const val = Number(entry.value);
                        return (
                          <div key={String(entry.dataKey)} className="flex items-center justify-between gap-3">
                            <span className="inline-flex items-center gap-1.5 text-slate-300">
                              <span
                                className="h-2 w-2 rounded-full"
                                style={{ backgroundColor: def?.color || String(entry.color || '#6366f1') }}
                              />
                              <span>{def?.label || entry.name}</span>
                            </span>
                            <strong className="font-semibold text-white">
                              {Number.isFinite(val) ? formatBiExact(val, def?.unit || 'count') : '—'}
                            </strong>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              }}
            />

            {activeSeries.map((s) => {
              const axis = s.yAxisId || 'left';
              // In cumulative mode, render bars as smooth area curves for crisp growth readability
              const effectiveType = mode === 'cumulative' && s.type === 'bar' ? 'area' : s.type;

              if (effectiveType === 'bar') {
                return (
                  <Bar
                    key={s.key}
                    yAxisId={axis}
                    dataKey={s.key}
                    name={s.label}
                    fill={s.color}
                    stackId={s.stackId}
                    radius={s.stackId ? [2, 2, 0, 0] : [4, 4, 0, 0]}
                    maxBarSize={20}
                    isAnimationActive={false}
                  />
                );
              }
              if (effectiveType === 'area') {
                return (
                  <Area
                    key={s.key}
                    yAxisId={axis}
                    type="monotone"
                    dataKey={s.key}
                    name={s.label}
                    stroke={s.color}
                    strokeWidth={2}
                    fill={`url(#bi-grad-${uid}-${s.key})`}
                    stackId={s.stackId}
                    dot={false}
                    activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 1.5 }}
                    isAnimationActive={false}
                  />
                );
              }
              return (
                <Line
                  key={s.key}
                  yAxisId={axis}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={s.color}
                  strokeWidth={2.2}
                  strokeDasharray={s.dashed ? '4 3' : undefined}
                  dot={false}
                  activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 1.5 }}
                  connectNulls
                  isAnimationActive={false}
                />
              );
            })}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </BiChartCard>
  );
}
