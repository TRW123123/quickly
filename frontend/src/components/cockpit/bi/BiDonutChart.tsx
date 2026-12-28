import { useMemo } from 'react';
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts';
import BiChartCard, { type BiChartTabOption } from './BiChartCard';
import { formatBiCompact, formatBiExact, type BiMetricUnit } from './BiTimeSeriesChart';

export interface BiDonutSlice {
  key: string;
  label: string;
  value: number;
  color?: string;
}

interface BiDonutChartProps {
  title: string;
  subtitle?: string;
  slices: BiDonutSlice[];
  unit?: BiMetricUnit;
  centerLabel?: string;
  selectedKey?: string | null;
  onSelect?: (key: string) => void;
  tabs?: BiChartTabOption[];
  activeTab?: string;
  onTabChange?: (id: string) => void;
  loading?: boolean;
  emptyMessage?: string;
  className?: string;
}

const SLICE_PALETTE = [
  '#2563EB',
  '#059669',
  '#7C3AED',
  '#D97706',
  '#E11D48',
  '#0891B2',
  '#64748B',
];

export default function BiDonutChart({
  title,
  subtitle,
  slices,
  unit = 'count',
  centerLabel = 'Gesamt',
  selectedKey,
  onSelect,
  tabs,
  activeTab,
  onTabChange,
  loading = false,
  emptyMessage = 'Keine Anteile im gewählten Zeitraum.',
  className = '',
}: BiDonutChartProps) {
  const prepared = useMemo(() => {
    const valid = (Array.isArray(slices) ? slices : [])
      .filter((s) => s && Number.isFinite(s.value) && s.value > 0)
      .sort((a, b) => b.value - a.value);

    // Group long tail into "Sonstige" so the ring stays Power-BI crisp
    if (valid.length <= 6) {
      return valid.map((s, idx) => ({
        ...s,
        color: s.color || SLICE_PALETTE[idx % SLICE_PALETTE.length],
      }));
    }
    const top = valid.slice(0, 5).map((s, idx) => ({
      ...s,
      color: s.color || SLICE_PALETTE[idx % SLICE_PALETTE.length],
    }));
    const restVal = valid.slice(5).reduce((acc, s) => acc + s.value, 0);
    return [
      ...top,
      { key: '__other', label: 'Sonstige', value: restVal, color: '#94A3B8' },
    ];
  }, [slices]);

  const total = useMemo(
    () => prepared.reduce((acc, s) => acc + s.value, 0),
    [prepared]
  );

  const hasSelection = Boolean(selectedKey && selectedKey !== 'all');
  const activeSlice = hasSelection ? prepared.find((s) => s.key === selectedKey) : null;

  return (
    <BiChartCard
      title={title}
      subtitle={subtitle}
      tabs={tabs}
      activeTab={activeTab}
      onTabChange={onTabChange}
      activeFilterLabel={activeSlice?.label ?? null}
      onClearFilter={onSelect && hasSelection ? () => onSelect('all') : undefined}
      loading={loading && prepared.length === 0}
      empty={prepared.length === 0 || total <= 0}
      emptyMessage={emptyMessage}
      className={className}
    >
      <div className="flex flex-col items-center gap-3 sm:flex-row sm:items-center">
        <div className="relative h-[168px] w-[168px] shrink-0">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={prepared}
                dataKey="value"
                nameKey="label"
                cx="50%"
                cy="50%"
                innerRadius={52}
                outerRadius={74}
                paddingAngle={prepared.length > 1 ? 2.5 : 0}
                stroke="#ffffff"
                strokeWidth={2}
                isAnimationActive={false}
                onClick={(entry) => {
                  if (!onSelect || !entry?.key || entry.key === '__other') return;
                  onSelect(selectedKey === entry.key ? 'all' : String(entry.key));
                }}
              >
                {prepared.map((slice) => {
                  const dimmed = hasSelection && selectedKey !== slice.key;
                  return (
                    <Cell
                      key={slice.key}
                      fill={slice.color}
                      fillOpacity={dimmed ? 0.3 : 1}
                      style={{ cursor: onSelect && slice.key !== '__other' ? 'pointer' : 'default' }}
                    />
                  );
                })}
              </Pie>
              <Tooltip
                content={({ active, payload }) => {
                  if (!active || !payload || payload.length === 0) return null;
                  const item = payload[0].payload as BiDonutSlice & { color: string };
                  const pct = total > 0 ? Math.round((item.value / total) * 100) : 0;
                  return (
                    <div className="rounded-xl border border-slate-700/80 bg-slate-950/95 px-2.5 py-1.5 text-[11px] text-white shadow-xl tabular-nums">
                      <div className="flex items-center gap-1.5 font-semibold">
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: item.color }}
                        />
                        <span>{item.label}</span>
                      </div>
                      <div className="mt-0.5 text-slate-300">
                        <strong className="text-white">{formatBiExact(item.value, unit)}</strong> · {pct} %
                      </div>
                    </div>
                  );
                }}
              />
            </PieChart>
          </ResponsiveContainer>

          {/* Center KPI Readout */}
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
            <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">
              {activeSlice ? activeSlice.label.slice(0, 12) : centerLabel}
            </span>
            <span className="mt-0.5 text-[16px] font-bold leading-none tracking-tight text-slate-950 tabular-nums">
              {formatBiCompact(activeSlice ? activeSlice.value : total, unit)}
            </span>
          </div>
        </div>

        {/* Interactive Legend */}
        <div className="w-full min-w-0 flex-1 space-y-1">
          {prepared.map((slice) => {
            const pct = total > 0 ? Math.round((slice.value / total) * 100) : 0;
            const isSelected = hasSelection && selectedKey === slice.key;
            const dimmed = hasSelection && !isSelected;
            const clickable = Boolean(onSelect && slice.key !== '__other');

            return (
              <button
                key={slice.key}
                type="button"
                disabled={!clickable}
                onClick={() => {
                  if (!clickable || !onSelect) return;
                  onSelect(isSelected ? 'all' : slice.key);
                }}
                className={`flex min-h-[30px] w-full items-center justify-between gap-2 rounded-lg px-2 py-1 text-left text-[11.5px] tabular-nums transition-all ${
                  isSelected
                    ? 'bg-indigo-50/80 ring-1 ring-indigo-300/80'
                    : dimmed
                      ? 'opacity-45'
                      : clickable
                        ? 'hover:bg-slate-50 active:bg-slate-100'
                        : ''
                }`}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: slice.color }}
                    aria-hidden="true"
                  />
                  <span className="truncate font-medium text-slate-700">{slice.label}</span>
                </span>
                <span className="flex shrink-0 items-baseline gap-1.5">
                  <strong className="font-semibold text-slate-950">
                    {formatBiCompact(slice.value, unit)}
                  </strong>
                  <span className="w-8 text-right text-[10.5px] text-slate-400">{pct}%</span>
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </BiChartCard>
  );
}
