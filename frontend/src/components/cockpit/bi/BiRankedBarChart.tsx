import { useMemo } from 'react';
import BiChartCard, { type BiChartTabOption } from './BiChartCard';
import { formatBiCompact, formatBiExact, type BiMetricUnit } from './BiTimeSeriesChart';

export interface BiRankedBarItem {
  key: string;
  label: string;
  sublabel?: string;
  value: number;
  secondaryLabel?: string;
  color?: string;
}

interface BiRankedBarChartProps {
  title: string;
  subtitle?: string;
  items: BiRankedBarItem[];
  unit?: BiMetricUnit;
  maxItems?: number;
  selectedKey?: string | null;
  onSelect?: (key: string) => void;
  tabs?: BiChartTabOption[];
  activeTab?: string;
  onTabChange?: (id: string) => void;
  defaultColor?: string;
  loading?: boolean;
  emptyMessage?: string;
  className?: string;
}

const DEFAULT_PALETTE = [
  '#2563EB',
  '#4F46E5',
  '#7C3AED',
  '#0891B2',
  '#059669',
  '#D97706',
  '#E11D48',
  '#475569',
];

/**
 * Power BI / Apache Superset Ranked Horizontal Bar Visual with one-tap cross-filtering.
 */
export default function BiRankedBarChart({
  title,
  subtitle,
  items,
  unit = 'count',
  maxItems = 8,
  selectedKey,
  onSelect,
  tabs,
  activeTab,
  onTabChange,
  defaultColor,
  loading = false,
  emptyMessage = 'Keine Einträge im gewählten Zeitraum.',
  className = '',
}: BiRankedBarChartProps) {
  const sorted = useMemo(() => {
    const clean = (Array.isArray(items) ? items : []).filter(
      (i) => i && Number.isFinite(i.value) && i.value > 0
    );
    return [...clean].sort((a, b) => b.value - a.value).slice(0, maxItems);
  }, [items, maxItems]);

  const total = useMemo(
    () => sorted.reduce((acc, item) => acc + item.value, 0),
    [sorted]
  );

  const maxVal = useMemo(
    () => Math.max(1e-9, ...sorted.map((item) => item.value)),
    [sorted]
  );

  const activeItem = selectedKey ? sorted.find((i) => i.key === selectedKey) : null;

  return (
    <BiChartCard
      title={title}
      subtitle={subtitle}
      badge={sorted.length > 0 ? `Top ${sorted.length}` : undefined}
      tabs={tabs}
      activeTab={activeTab}
      onTabChange={onTabChange}
      activeFilterLabel={activeItem ? activeItem.label : selectedKey && selectedKey !== 'all' ? selectedKey : null}
      onClearFilter={onSelect && selectedKey && selectedKey !== 'all' ? () => onSelect('all') : undefined}
      loading={loading && sorted.length === 0}
      empty={sorted.length === 0}
      emptyMessage={emptyMessage}
      className={className}
    >
      <div className="space-y-2">
        {sorted.map((item, idx) => {
          const widthPct = Math.max(4, Math.round((item.value / maxVal) * 100));
          const sharePct = total > 0 ? Math.round((item.value / total) * 100) : 0;
          const barColor = item.color || defaultColor || DEFAULT_PALETTE[idx % DEFAULT_PALETTE.length];
          const hasSelection = Boolean(selectedKey && selectedKey !== 'all');
          const isSelected = hasSelection && selectedKey === item.key;
          const isDimmed = hasSelection && !isSelected;

          const Inner = (
            <div className="w-full space-y-1">
              <div className="flex items-baseline justify-between gap-2 text-[11.5px]">
                <div className="flex min-w-0 items-center gap-1.5">
                  <span
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ backgroundColor: barColor }}
                    aria-hidden="true"
                  />
                  <span className="truncate font-semibold text-slate-800">{item.label}</span>
                  {item.sublabel && (
                    <span className="hidden truncate text-[10.5px] text-slate-400 sm:inline">
                      {item.sublabel}
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-baseline gap-1.5 tabular-nums">
                  {item.secondaryLabel && (
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                      {item.secondaryLabel}
                    </span>
                  )}
                  <span className="font-bold text-slate-950" title={formatBiExact(item.value, unit)}>
                    {formatBiCompact(item.value, unit)}
                  </span>
                  <span className="w-8 text-right text-[10px] text-slate-400">{sharePct}%</span>
                </div>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{ width: `${widthPct}%`, backgroundColor: barColor }}
                />
              </div>
            </div>
          );

          if (!onSelect) {
            return (
              <div key={item.key} className="rounded-xl px-1.5 py-1">
                {Inner}
              </div>
            );
          }

          return (
            <button
              key={item.key}
              type="button"
              onClick={() => onSelect(isSelected ? 'all' : item.key)}
              aria-pressed={isSelected}
              className={`w-full rounded-xl px-2 py-1.5 text-left transition-all ${
                isSelected
                  ? 'bg-indigo-50/70 ring-1 ring-indigo-300/80'
                  : isDimmed
                    ? 'opacity-45 active:opacity-80'
                    : 'hover:bg-slate-50 active:bg-slate-100/80'
              }`}
            >
              {Inner}
            </button>
          );
        })}
      </div>
    </BiChartCard>
  );
}
