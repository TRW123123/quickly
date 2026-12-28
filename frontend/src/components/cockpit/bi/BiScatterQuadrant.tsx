import { useMemo } from 'react';
import {
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import BiChartCard from './BiChartCard';
import { formatBiCompact, formatBiExact, type BiMetricUnit } from './BiTimeSeriesChart';

export interface BiScatterPoint {
  id: string;
  label: string;
  sublabel?: string;
  x: number;
  y: number;
  z?: number;
  color: string;
  groupLabel?: string;
}

interface BiScatterQuadrantProps {
  title: string;
  subtitle?: string;
  points: BiScatterPoint[];
  xLabel: string;
  yLabel: string;
  xUnit?: BiMetricUnit;
  yUnit?: BiMetricUnit;
  xReversed?: boolean;
  refX?: number;
  refY?: number;
  quadrantHint?: string;
  onPointClick?: (point: BiScatterPoint) => void;
  loading?: boolean;
  emptyMessage?: string;
  height?: number;
  className?: string;
}

/**
 * Power BI Quadrant / Bubble Scatter Visual for spotting Quick Wins (SEO) & Viral Hits (Retention).
 */
export default function BiScatterQuadrant({
  title,
  subtitle,
  points,
  xLabel,
  yLabel,
  xUnit = 'count',
  yUnit = 'count',
  xReversed = false,
  refX,
  refY,
  quadrantHint,
  onPointClick,
  loading = false,
  emptyMessage = 'Zu wenige Datenpunkte für die Matrix.',
  height = 215,
  className = '',
}: BiScatterQuadrantProps) {
  const validPoints = useMemo(
    () =>
      (Array.isArray(points) ? points : []).filter(
        (p) => Number.isFinite(p.x) && Number.isFinite(p.y)
      ),
    [points]
  );

  const computedRefX = useMemo(() => {
    if (refX !== undefined) return refX;
    if (validPoints.length < 2) return undefined;
    const xs = validPoints.map((p) => p.x).sort((a, b) => a - b);
    return xs[Math.floor(xs.length / 2)];
  }, [refX, validPoints]);

  const computedRefY = useMemo(() => {
    if (refY !== undefined) return refY;
    if (validPoints.length < 2) return undefined;
    const ys = validPoints.map((p) => p.y).sort((a, b) => a - b);
    return ys[Math.floor(ys.length / 2)];
  }, [refY, validPoints]);

  const groups = useMemo(() => {
    const seen = new Map<string, string>();
    validPoints.forEach((p) => {
      if (p.groupLabel && !seen.has(p.groupLabel)) {
        seen.set(p.groupLabel, p.color);
      }
    });
    return Array.from(seen.entries());
  }, [validPoints]);

  return (
    <BiChartCard
      title={title}
      subtitle={subtitle}
      badge={validPoints.length > 0 ? `${validPoints.length} Punkte` : undefined}
      loading={loading && validPoints.length === 0}
      empty={validPoints.length === 0}
      emptyMessage={emptyMessage}
      className={className}
    >
      {(groups.length > 0 || quadrantHint) && (
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-500">
          <div className="flex flex-wrap items-center gap-2.5">
            {groups.map(([label, color]) => (
              <span key={label} className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
                <span>{label}</span>
              </span>
            ))}
          </div>
          {quadrantHint && (
            <span className="rounded-md bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
              {quadrantHint}
            </span>
          )}
        </div>
      )}

      <div style={{ width: '100%', height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 8, right: 10, bottom: 16, left: -12 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
            <XAxis
              type="number"
              dataKey="x"
              name={xLabel}
              reversed={xReversed}
              tick={{ fontSize: 10, fill: '#94A3B8' }}
              tickLine={false}
              axisLine={{ stroke: '#E2E8F0' }}
              tickFormatter={(v) => formatBiCompact(Number(v), xUnit)}
              label={{
                value: xLabel,
                position: 'insideBottom',
                offset: -10,
                fontSize: 10,
                fill: '#94A3B8',
              }}
            />
            <YAxis
              type="number"
              dataKey="y"
              name={yLabel}
              tick={{ fontSize: 10, fill: '#94A3B8' }}
              tickLine={false}
              axisLine={false}
              width={48}
              tickFormatter={(v) => formatBiCompact(Number(v), yUnit)}
            />
            <ZAxis type="number" dataKey="z" range={[42, 180]} />

            {computedRefX !== undefined && (
              <ReferenceLine x={computedRefX} stroke="#94A3B8" strokeDasharray="4 3" strokeOpacity={0.75} />
            )}
            {computedRefY !== undefined && (
              <ReferenceLine y={computedRefY} stroke="#94A3B8" strokeDasharray="4 3" strokeOpacity={0.75} />
            )}

            <Tooltip
              cursor={{ strokeDasharray: '3 3', stroke: '#94A3B8' }}
              content={({ active, payload }) => {
                if (!active || !payload || payload.length === 0) return null;
                const pt = payload[0].payload as BiScatterPoint;
                return (
                  <div className="max-w-[210px] rounded-xl border border-slate-700/80 bg-slate-950/95 px-3 py-2 text-[11px] text-white shadow-xl">
                    <div className="truncate font-semibold text-white">{pt.label}</div>
                    {pt.sublabel && (
                      <div className="mt-0.5 line-clamp-2 text-[10px] text-slate-300">
                        {pt.sublabel}
                      </div>
                    )}
                    <div className="mt-1.5 flex items-center justify-between gap-3 border-t border-white/10 pt-1 tabular-nums">
                      <span className="text-slate-400">{xLabel}</span>
                      <strong className="text-white">{formatBiExact(pt.x, xUnit)}</strong>
                    </div>
                    <div className="flex items-center justify-between gap-3 tabular-nums">
                      <span className="text-slate-400">{yLabel}</span>
                      <strong className="text-white">{formatBiExact(pt.y, yUnit)}</strong>
                    </div>
                    {onPointClick && (
                      <div className="mt-1 text-[9.5px] font-medium text-indigo-300">
                        Antippen zum Öffnen / Filtern
                      </div>
                    )}
                  </div>
                );
              }}
            />

            <Scatter
              data={validPoints}
              isAnimationActive={false}
              onClick={(entry) => {
                if (!onPointClick || !entry) return;
                const pt = (entry as unknown as { payload?: BiScatterPoint }).payload ?? (entry as unknown as BiScatterPoint);
                if (pt?.id) onPointClick(pt);
              }}
            >
              {validPoints.map((pt) => (
                <Cell
                  key={pt.id}
                  fill={pt.color}
                  fillOpacity={0.78}
                  stroke="#ffffff"
                  strokeWidth={1.25}
                  style={{ cursor: onPointClick ? 'pointer' : 'default' }}
                />
              ))}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </BiChartCard>
  );
}
