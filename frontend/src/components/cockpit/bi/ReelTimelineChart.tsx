import { useMemo, useState } from 'react';
import {
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { RetentionBreakdownRow } from '../../../types/cockpit';
import { PLATFORM_COLORS } from '../RetentionCurveChart';
import BiChartCard from './BiChartCard';
import { formatBiCompact, formatBiExact } from './BiTimeSeriesChart';

interface ReelTimelineChartProps {
  reels: RetentionBreakdownRow[];
  onSelectReel?: (pieceKey: string, brand?: string) => void;
  loading?: boolean;
  className?: string;
}

type WindowSize = '15' | '30' | 'all';

const LINE_SERIES = [
  { key: 'ret_3s', label: '3s-Hold %', color: '#059669', defaultOn: true },
  { key: 'ret_50', label: '50%-Hold %', color: '#2563EB', defaultOn: true },
  { key: 'completion', label: 'Completion %', color: '#D97706', defaultOn: false },
] as const;

function normPct(val: number | null | undefined): number | null {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return null;
  const n = Number(val);
  const scaled = n > 0 && n <= 1 ? n * 100 : n;
  return Math.max(0, Math.min(100, Math.round(scaled * 10) / 10));
}

function shortDate(raw: string | null | undefined): string {
  const s = String(raw || '');
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return `${s.slice(8, 10)}.${s.slice(5, 7)}.`;
  return s;
}

/**
 * Chronological per-Reel Upload Performance Chart (Power BI Combo):
 * X = each uploaded Reel in upload order, Bars = Views (colored by platform),
 * Lines = 3s-Hold %, 50%-Hold %, Completion % + automatic trend badge (latest 5 vs previous 5).
 */
export default function ReelTimelineChart({
  reels,
  onSelectReel,
  loading = false,
  className = '',
}: ReelTimelineChartProps) {
  const [windowSize, setWindowSize] = useState<WindowSize>('15');
  const [showViews, setShowViews] = useState(true);
  const [activeLines, setActiveLines] = useState<Record<string, boolean>>({
    ret_3s: true,
    ret_50: true,
    completion: false,
  });

  const toggleLine = (key: string) => {
    setActiveLines((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const chronological = useMemo(() => {
    const dated = (Array.isArray(reels) ? reels : [])
      .filter((r) => r && r.piece_key && r.published_at)
      .map((r) => {
        const pl = String(r.platform || 'ig').toLowerCase();
        const meta = PLATFORM_COLORS[pl] || { label: pl.toUpperCase(), short: pl.toUpperCase(), color: '#64748B' };
        return {
          id: `${r.piece_key}:${pl}`,
          piece_key: r.piece_key,
          brand: r.brand,
          platform: pl,
          platformShort: meta.short,
          platformLabel: meta.label,
          platformColor: meta.color,
          published_at: String(r.published_at),
          xLabel: `${shortDate(r.published_at)}`,
          views: Number(r.views || 0),
          ret_3s: normPct(r.ret_3s_pct),
          ret_50: normPct(r.ret_50_pct),
          completion: normPct(r.completion_rate),
          avg_watch_s: r.avg_watch_s !== null && r.avg_watch_s !== undefined ? Number(r.avg_watch_s) : null,
          hook_text: r.hook_text || '',
          has_curve: Boolean(r.has_curve),
        };
      })
      .sort((a, b) => a.published_at.localeCompare(b.published_at) || a.piece_key.localeCompare(b.piece_key));

    if (windowSize === '15') return dated.slice(-15);
    if (windowSize === '30') return dated.slice(-30);
    return dated.slice(-60);
  }, [reels, windowSize]);

  // Compute trend delta of latest 5 uploads vs previous 5 uploads on 3s-Hold
  const trendBadge = useMemo(() => {
    const with3s = chronological.filter((r) => r.ret_3s !== null);
    if (with3s.length < 6) return null;
    const recent = with3s.slice(-5);
    const prev = with3s.slice(-10, -5);
    if (prev.length === 0) return null;
    const avg = (arr: typeof recent) => arr.reduce((s, x) => s + (x.ret_3s || 0), 0) / arr.length;
    const diff = avg(recent) - avg(prev);
    if (Math.abs(diff) < 0.3) return null;
    return {
      diff,
      text: `3s-Trend ${diff > 0 ? '+' : '−'}${Math.abs(diff).toFixed(1).replace('.', ',')} PP`,
      positive: diff > 0,
    };
  }, [chronological]);

  const anyLineVisible = Object.values(activeLines).some(Boolean);

  return (
    <BiChartCard
      title="Upload-Verlauf pro Reel"
      subtitle="Chronologisch je hochgeladenem Video · Balken = Views · Linien = Haltewerte"
      badge={chronological.length > 0 ? `${chronological.length} Uploads` : undefined}
      tabs={[
        { id: '15', label: 'Letzte 15' },
        { id: '30', label: 'Letzte 30' },
        { id: 'all', label: 'Alle' },
      ]}
      activeTab={windowSize}
      onTabChange={(id) => setWindowSize(id as WindowSize)}
      rightSlot={
        trendBadge ? (
          <span
            className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold tabular-nums ${
              trendBadge.positive
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : 'border-rose-200 bg-rose-50 text-rose-700'
            }`}
          >
            {trendBadge.text}
          </span>
        ) : undefined
      }
      loading={loading && chronological.length === 0}
      empty={chronological.length === 0}
      emptyMessage="Keine datierten Reel-Uploads im gewählten Zeitraum."
      className={className}
    >
      {/* Interactive Metric Toggle Chips */}
      <div className="mb-2.5 flex flex-wrap items-center gap-1.5" role="group" aria-label="Metriken im Upload-Verlauf">
        <button
          type="button"
          onClick={() => setShowViews((v) => !v)}
          aria-pressed={showViews}
          className={`inline-flex min-h-[28px] items-center gap-1.5 rounded-full border px-2.5 text-[11px] font-medium transition-all ${
            showViews
              ? 'border-slate-200/90 bg-white text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.04)]'
              : 'border-slate-200/70 bg-slate-50 text-slate-400 opacity-55'
          }`}
        >
          <span className="h-2.5 w-2.5 rounded-[3px] bg-slate-700" aria-hidden="true" />
          <span>Views (Plattformfarbe)</span>
        </button>

        {LINE_SERIES.map((s) => {
          const on = Boolean(activeLines[s.key]);
          return (
            <button
              key={s.key}
              type="button"
              onClick={() => toggleLine(s.key)}
              aria-pressed={on}
              className={`inline-flex min-h-[28px] items-center gap-1.5 rounded-full border px-2.5 text-[11px] font-medium transition-all ${
                on
                  ? 'border-slate-200/90 bg-white text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.04)]'
                  : 'border-slate-200/70 bg-slate-50 text-slate-400 opacity-55'
              }`}
            >
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: s.color }} aria-hidden="true" />
              <span>{s.label}</span>
            </button>
          );
        })}
      </div>

      <div style={{ width: '100%', height: 225 }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={chronological}
            margin={{ top: 6, right: anyLineVisible ? 2 : 8, left: -12, bottom: 0 }}
            onClick={(state) => {
              if (!onSelectReel || !state?.activePayload?.length) return;
              const row = state.activePayload[0]?.payload as (typeof chronological)[number] | undefined;
              if (row?.piece_key) onSelectReel(row.piece_key, row.brand);
            }}
          >
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#E2E8F0" />

            <XAxis
              dataKey="xLabel"
              tick={{ fontSize: 10, fill: '#94A3B8' }}
              tickLine={false}
              axisLine={{ stroke: '#E2E8F0' }}
              minTickGap={16}
            />

            <YAxis
              yAxisId="views"
              hide={!showViews}
              tick={{ fontSize: 10, fill: '#94A3B8' }}
              tickLine={false}
              axisLine={false}
              width={44}
              tickFormatter={(v) => formatBiCompact(Number(v), 'count')}
            />

            {anyLineVisible && (
              <YAxis
                yAxisId="pct"
                orientation="right"
                domain={[0, 100]}
                tick={{ fontSize: 10, fill: '#64748B' }}
                tickLine={false}
                axisLine={false}
                width={38}
                tickFormatter={(v) => `${v}%`}
              />
            )}

            <Tooltip
              cursor={{ fill: 'rgba(148, 163, 184, 0.14)' }}
              content={({ active, payload }) => {
                if (!active || !payload || payload.length === 0) return null;
                const row = payload[0].payload as (typeof chronological)[number];
                return (
                  <div className="max-w-[235px] rounded-xl border border-slate-700/80 bg-slate-950/95 px-3 py-2 text-[11px] text-white shadow-xl">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[11.5px] font-bold text-white">
                        {row.piece_key}
                      </span>
                      <span className="inline-flex shrink-0 items-center gap-1 rounded bg-white/10 px-1.5 py-0.5 text-[9.5px] font-semibold">
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{ backgroundColor: row.platformColor }}
                        />
                        {row.platformShort} · {row.xLabel}
                      </span>
                    </div>
                    {row.hook_text && (
                      <p className="mt-1 line-clamp-2 text-[10px] leading-snug text-slate-300">
                        „{row.hook_text}“
                      </p>
                    )}
                    <div className="mt-1.5 space-y-0.5 border-t border-white/10 pt-1.5 tabular-nums">
                      <div className="flex justify-between gap-3">
                        <span className="text-slate-400">Views</span>
                        <strong className="text-white">{formatBiExact(row.views, 'count')}</strong>
                      </div>
                      {row.ret_3s !== null && (
                        <div className="flex justify-between gap-3">
                          <span className="text-emerald-300">3s-Hold</span>
                          <strong className="text-white">{row.ret_3s} %</strong>
                        </div>
                      )}
                      {row.ret_50 !== null && (
                        <div className="flex justify-between gap-3">
                          <span className="text-sky-300">50%-Hold</span>
                          <strong className="text-white">{row.ret_50} %</strong>
                        </div>
                      )}
                      {row.completion !== null && (
                        <div className="flex justify-between gap-3">
                          <span className="text-amber-300">Completion</span>
                          <strong className="text-white">{row.completion} %</strong>
                        </div>
                      )}
                    </div>
                    {onSelectReel && (
                      <div className="mt-1 text-[9.5px] font-medium text-indigo-300">
                        Antippen öffnet Reel-Kurve
                      </div>
                    )}
                  </div>
                );
              }}
            />

            {showViews && (
              <Bar
                yAxisId="views"
                dataKey="views"
                name="Views"
                radius={[4, 4, 0, 0]}
                maxBarSize={22}
                isAnimationActive={false}
              >
                {chronological.map((row) => (
                  <Cell
                    key={row.id}
                    fill={row.platformColor}
                    fillOpacity={0.62}
                    style={{ cursor: onSelectReel ? 'pointer' : 'default' }}
                  />
                ))}
              </Bar>
            )}

            {LINE_SERIES.map((s) =>
              activeLines[s.key] ? (
                <Line
                  key={s.key}
                  yAxisId="pct"
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={s.color}
                  strokeWidth={2.2}
                  dot={{ r: 2.5, fill: s.color, strokeWidth: 0 }}
                  activeDot={{ r: 4.5, fill: s.color, stroke: '#ffffff', strokeWidth: 1.75 }}
                  connectNulls
                  isAnimationActive={false}
                />
              ) : null
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </BiChartCard>
  );
}
