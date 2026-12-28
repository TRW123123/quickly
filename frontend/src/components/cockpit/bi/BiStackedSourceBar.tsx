import { useMemo, useState } from 'react';
import BiChartCard from './BiChartCard';
import { formatBiCompact } from './BiTimeSeriesChart';

export interface BiStackedSourceSegment {
  key: string;
  label: string;
  color: string;
}

export interface BiStackedSourceRow {
  key: string;
  label: string;
  values: Record<string, number>;
}

interface BiStackedSourceBarProps {
  title: string;
  subtitle?: string;
  rows: BiStackedSourceRow[];
  segments: BiStackedSourceSegment[];
  loading?: boolean;
  emptyMessage?: string;
  className?: string;
}

/**
 * Power BI 100% / Absolute Stacked Horizontal Bar Chart with interactive source toggles.
 */
export default function BiStackedSourceBar({
  title,
  subtitle,
  rows,
  segments,
  loading = false,
  emptyMessage = 'Keine Quellen-Verteilung vorhanden.',
  className = '',
}: BiStackedSourceBarProps) {
  const [mode, setMode] = useState<'abs' | 'pct'>('abs');
  const [hidden, setHidden] = useState<Record<string, boolean>>({});

  const visibleSegments = useMemo(
    () => segments.filter((s) => !hidden[s.key]),
    [segments, hidden]
  );

  const toggleSeg = (key: string) => {
    setHidden((prev) => {
      const visibleCount = segments.filter((s) => !prev[s.key]).length;
      if (!prev[key] && visibleCount <= 1) return prev;
      return { ...prev, [key]: !prev[key] };
    });
  };

  const prepared = useMemo(() => {
    return (Array.isArray(rows) ? rows : [])
      .map((row) => {
        const total = visibleSegments.reduce(
          (sum, seg) => sum + Math.max(0, Number(row.values[seg.key]) || 0),
          0
        );
        return { ...row, total };
      })
      .filter((r) => r.total > 0)
      .sort((a, b) => b.total - a.total);
  }, [rows, visibleSegments]);

  const maxRowTotal = useMemo(
    () => Math.max(1, ...prepared.map((r) => r.total)),
    [prepared]
  );

  return (
    <BiChartCard
      title={title}
      subtitle={subtitle}
      tabs={[
        { id: 'abs', label: 'Absolut' },
        { id: 'pct', label: '100 %' },
      ]}
      activeTab={mode}
      onTabChange={(id) => setMode(id as 'abs' | 'pct')}
      loading={loading && prepared.length === 0}
      empty={prepared.length === 0}
      emptyMessage={emptyMessage}
      className={className}
    >
      {/* Interactive source legend */}
      <div className="mb-3 flex flex-wrap gap-1.5">
        {segments.map((seg) => {
          const isHidden = Boolean(hidden[seg.key]);
          return (
            <button
              key={seg.key}
              type="button"
              onClick={() => toggleSeg(seg.key)}
              aria-pressed={!isHidden}
              className={`inline-flex min-h-[26px] items-center gap-1.5 rounded-full border px-2 text-[10.5px] font-medium transition-all ${
                isHidden
                  ? 'border-slate-200/70 bg-slate-50 text-slate-400 opacity-50'
                  : 'border-slate-200/90 bg-white text-slate-700 shadow-[0_1px_1px_rgba(15,23,42,0.04)]'
              }`}
            >
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: seg.color }}
                aria-hidden="true"
              />
              <span>{seg.label}</span>
            </button>
          );
        })}
      </div>

      <div className="space-y-3">
        {prepared.map((row) => {
          const barContainerWidthPct =
            mode === 'pct' ? 100 : Math.max(12, Math.round((row.total / maxRowTotal) * 100));

          return (
            <div key={row.key} className="space-y-1">
              <div className="flex items-baseline justify-between gap-2 text-[11.5px]">
                <span className="truncate font-semibold text-slate-800">{row.label}</span>
                <span className="shrink-0 font-bold text-slate-950 tabular-nums">
                  {formatBiCompact(row.total, 'count')} Klicks
                </span>
              </div>

              <div className="h-3.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="flex h-full overflow-hidden rounded-full transition-all duration-300"
                  style={{ width: `${barContainerWidthPct}%` }}
                >
                  {visibleSegments.map((seg) => {
                    const val = Math.max(0, Number(row.values[seg.key]) || 0);
                    if (val <= 0) return null;
                    const segPct = (val / row.total) * 100;
                    return (
                      <div
                        key={seg.key}
                        style={{ width: `${segPct}%`, backgroundColor: seg.color }}
                        title={`${seg.label}: ${val} (${Math.round(segPct)} %)`}
                        className="h-full border-r border-white/60 last:border-r-0"
                      />
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[10px] text-slate-500 tabular-nums">
                {visibleSegments.map((seg) => {
                  const val = Math.max(0, Number(row.values[seg.key]) || 0);
                  if (val <= 0) return null;
                  const pct = Math.round((val / row.total) * 100);
                  return (
                    <span key={seg.key} className="inline-flex items-center gap-1">
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: seg.color }}
                      />
                      <span>{seg.label}</span>
                      <strong className="font-semibold text-slate-700">
                        {mode === 'pct' ? `${pct}%` : val}
                      </strong>
                    </span>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </BiChartCard>
  );
}
