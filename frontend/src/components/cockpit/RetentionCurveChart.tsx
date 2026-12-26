import { useMemo, useState } from 'react';

interface RetentionCurveChartProps {
  series: unknown[];
  title?: string;
  loading?: boolean;
  hook3sPct?: number;
}

interface NormalizedCurve {
  id: string;
  label: string;
  color: string;
  points: (number | null)[];
  sampleCount?: number;
}

const PLATFORM_META: Record<string, { label: string; color: string }> = {
  ig: { label: 'Instagram', color: '#e11d48' },
  instagram: { label: 'Instagram', color: '#e11d48' },
  tt: { label: 'TikTok', color: '#0f172a' },
  tiktok: { label: 'TikTok', color: '#0f172a' },
  yt: { label: 'YouTube', color: '#dc2626' },
  youtube: { label: 'YouTube', color: '#dc2626' },
  fb: { label: 'Facebook', color: '#4f46e5' },
  facebook: { label: 'Facebook', color: '#4f46e5' },
  all: { label: 'Gesamt', color: '#0d9488' },
};

const FALLBACK_COLORS = ['#0d9488', '#7c3aed', '#2563eb', '#d97706', '#059669'];

function clampPct(val: unknown): number | null {
  if (val === null || val === undefined || val === '') return null;
  const num = Number(val);
  if (!Number.isFinite(num)) return null;
  // Support both 0..1 ratios and 0..100 percentages
  const scaled = num > 0 && num <= 1 ? num * 100 : num;
  return Math.max(0, Math.min(100, scaled));
}

function getPlatformStyle(key: string, idx: number): { label: string; color: string } {
  const norm = key.toLowerCase().trim();
  if (PLATFORM_META[norm]) return PLATFORM_META[norm];
  return {
    label: key,
    color: FALLBACK_COLORS[idx % FALLBACK_COLORS.length],
  };
}

/**
 * Normalizes flexible backend `series` shapes into comparable 20-point curves:
 * Shape A (per-platform object): [{ platform: 'instagram', points: [100, 82, ...], count?: 12 }]
 * Shape B (per-platform curve objects): [{ platform: 'ig', curve: [{ pct: 0, value: 100 }, ...] }]
 * Shape C (point-indexed rows): [{ pct: 0, instagram: 100, tiktok: 94, youtube: 88 }, ...]
 */
function parseCurves(series: unknown[]): { curves: NormalizedCurve[]; xLabels: string[] } {
  if (!Array.isArray(series) || series.length === 0) {
    return { curves: [], xLabels: [] };
  }

  const first = series[0];
  if (!first || typeof first !== 'object') {
    return { curves: [], xLabels: [] };
  }

  const firstObj = first as Record<string, unknown>;

  // Shape A or B: each item describes a platform curve
  if (
    Array.isArray(firstObj.points) ||
    Array.isArray(firstObj.values) ||
    Array.isArray(firstObj.curve) ||
    Array.isArray(firstObj.retention)
  ) {
    const curves: NormalizedCurve[] = [];
    let maxLen = 0;

    series.forEach((raw, idx) => {
      if (!raw || typeof raw !== 'object') return;
      const item = raw as Record<string, unknown>;
      const rawArr = (item.points ?? item.values ?? item.curve ?? item.retention) as unknown[];
      if (!Array.isArray(rawArr) || rawArr.length === 0) return;

      const points = rawArr.map((p) => {
        if (typeof p === 'number' || typeof p === 'string') return clampPct(p);
        if (p && typeof p === 'object') {
          const po = p as Record<string, unknown>;
          return clampPct(po.value ?? po.retention ?? po.pct_remaining ?? po.y);
        }
        return null;
      });

      if (!points.some((v) => v !== null)) return;
      maxLen = Math.max(maxLen, points.length);

      const id = String(item.platform ?? item.key ?? item.label ?? `curve-${idx}`);
      const meta = getPlatformStyle(id, idx);
      curves.push({
        id,
        label: typeof item.label === 'string' && item.label.trim() ? item.label : meta.label,
        color: typeof item.color === 'string' && item.color.trim() ? item.color : meta.color,
        points,
        sampleCount:
          typeof item.sample_size === 'number'
            ? item.sample_size
            : typeof item.count === 'number'
              ? item.count
              : typeof item.reels === 'number'
                ? item.reels
                : undefined,
      });
    });

    const xLabels = Array.from({ length: maxLen }, (_, i) =>
      maxLen > 1 ? `${Math.round((i / (maxLen - 1)) * 100)} %` : '0 %'
    );
    return { curves, xLabels };
  }

  // Shape C: each item is a point along the x-axis with platform keys
  const reservedKeys = new Set(['pct', 'step', 'index', 'x', 'sec', 'label', 'bucket']);
  const platformKeys = new Set<string>();
  series.forEach((raw) => {
    if (!raw || typeof raw !== 'object') return;
    Object.entries(raw as Record<string, unknown>).forEach(([k, v]) => {
      if (!reservedKeys.has(k) && (typeof v === 'number' || v === null)) {
        platformKeys.add(k);
      }
    });
  });

  if (platformKeys.size === 0) {
    return { curves: [], xLabels: [] };
  }

  const xLabels = series.map((raw, i) => {
    const obj = (raw ?? {}) as Record<string, unknown>;
    if (typeof obj.label === 'string') return obj.label;
    if (typeof obj.pct === 'number') return `${Math.round(obj.pct)} %`;
    if (typeof obj.sec === 'number') return `${obj.sec}s`;
    return series.length > 1 ? `${Math.round((i / (series.length - 1)) * 100)} %` : '0 %';
  });

  const curves: NormalizedCurve[] = [];
  Array.from(platformKeys).forEach((key, idx) => {
    const points = series.map((raw) => {
      const obj = (raw ?? {}) as Record<string, unknown>;
      return clampPct(obj[key]);
    });
    if (!points.some((v) => v !== null)) return;
    const meta = getPlatformStyle(key, idx);
    curves.push({
      id: key,
      label: meta.label,
      color: meta.color,
      points,
    });
  });

  return { curves, xLabels };
}

export default function RetentionCurveChart({
  series,
  title = 'Haltekurve (0–100 %)',
  loading = false,
  hook3sPct = 10,
}: RetentionCurveChartProps) {
  const { curves, xLabels } = useMemo(() => parseCurves(series), [series]);
  const [hiddenIds, setHiddenIds] = useState<Record<string, boolean>>({});
  const [activeIdx, setActiveIdx] = useState<number | null>(null);

  const visibleCurves = useMemo(
    () => curves.filter((c) => !hiddenIds[c.id]),
    [curves, hiddenIds]
  );

  const pointCount = Math.max(
    xLabels.length,
    ...curves.map((c) => c.points.length),
    0
  );

  if (loading && curves.length === 0) {
    return (
      <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="mb-3 h-3.5 w-40 animate-pulse rounded bg-slate-200" />
        <div className="h-44 w-full animate-pulse rounded-xl bg-slate-100" />
      </section>
    );
  }

  // SVG coordinate system
  const vbW = 340;
  const vbH = 176;
  const padL = 30;
  const padR = 12;
  const padT = 16;
  const padB = 24;
  const plotW = vbW - padL - padR;
  const plotH = vbH - padT - padB;

  const xForIndex = (idx: number, total: number) =>
    total <= 1 ? padL : padL + (idx / (total - 1)) * plotW;
  const yForPct = (pct: number) => padT + ((100 - pct) / 100) * plotH;

  const hookX = padL + (Math.max(0, Math.min(100, hook3sPct)) / 100) * plotW;

  const toggleCurve = (id: string) => {
    setHiddenIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</h2>
        <span className="text-[11px] font-medium text-amber-700">3s-Hook markiert</span>
      </div>

      {curves.length === 0 || pointCount === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">
          Keine normierten Haltekurven für die aktuelle Auswahl vorhanden.
        </p>
      ) : (
        <>
          {/* Platform legend / toggles */}
          <div className="mb-2.5 flex flex-wrap gap-1.5">
            {curves.map((c) => {
              const hidden = Boolean(hiddenIds[c.id]);
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => toggleCurve(c.id)}
                  aria-pressed={!hidden}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-opacity ${
                    hidden
                      ? 'border-slate-200 bg-slate-50 text-slate-400 opacity-60'
                      : 'border-slate-200/90 bg-white text-slate-700 shadow-[0_1px_1px_rgba(15,23,42,0.04)]'
                  }`}
                >
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: c.color }}
                    aria-hidden="true"
                  />
                  <span>{c.label}</span>
                  {c.sampleCount !== undefined && (
                    <span className="text-slate-400 tabular-nums">({c.sampleCount})</span>
                  )}
                </button>
              );
            })}
          </div>

          {/* Responsive SVG Chart */}
          <div className="w-full">
            <svg
              viewBox={`0 0 ${vbW} ${vbH}`}
              className="h-auto w-full select-none overflow-visible"
              role="img"
              aria-label="Normierte Haltekurven nach Plattform"
            >
              {/* Horizontal gridlines (0, 25, 50, 75, 100%) */}
              {[0, 25, 50, 75, 100].map((tick) => {
                const y = yForPct(tick);
                return (
                  <g key={tick}>
                    <line
                      x1={padL}
                      x2={vbW - padR}
                      y1={y}
                      y2={y}
                      stroke={tick === 0 ? '#cbd5e1' : '#e2e8f0'}
                      strokeDasharray={tick === 0 || tick === 100 ? undefined : '2 3'}
                      strokeWidth="1"
                    />
                    <text
                      x={padL - 5}
                      y={y + 3}
                      textAnchor="end"
                      className="fill-slate-400 text-[9px] tabular-nums"
                    >
                      {tick}%
                    </text>
                  </g>
                );
              })}

              {/* 3s Hook Marker */}
              <line
                x1={hookX}
                x2={hookX}
                y1={padT}
                y2={vbH - padB}
                stroke="#d97706"
                strokeWidth="1.25"
                strokeDasharray="3 3"
              />
              <text
                x={hookX + 3}
                y={padT + 8}
                className="fill-amber-700 text-[9px] font-semibold"
              >
                3s
              </text>

              {/* X-Axis ticks */}
              {[0, 25, 50, 75, 100].map((pct) => {
                const x = padL + (pct / 100) * plotW;
                return (
                  <text
                    key={pct}
                    x={x}
                    y={vbH - 6}
                    textAnchor={pct === 0 ? 'start' : pct === 100 ? 'end' : 'middle'}
                    className="fill-slate-400 text-[9px] tabular-nums"
                  >
                    {pct}%
                  </text>
                );
              })}

              {/* Active vertical guide */}
              {activeIdx !== null && (
                <line
                  x1={xForIndex(activeIdx, pointCount)}
                  x2={xForIndex(activeIdx, pointCount)}
                  y1={padT}
                  y2={vbH - padB}
                  stroke="#94a3b8"
                  strokeWidth="1"
                />
              )}

              {/* Platform curves */}
              {visibleCurves.map((curve) => {
                const segments: string[] = [];
                let currentCmd = '';
                curve.points.forEach((val, idx) => {
                  if (val === null) {
                    currentCmd = '';
                    return;
                  }
                  const x = xForIndex(idx, curve.points.length).toFixed(1);
                  const y = yForPct(val).toFixed(1);
                  if (!currentCmd) {
                    currentCmd = `M ${x} ${y}`;
                    segments.push(currentCmd);
                  } else {
                    segments.push(`L ${x} ${y}`);
                  }
                });

                const pathD = segments.join(' ');
                const activeVal =
                  activeIdx !== null && activeIdx < curve.points.length
                    ? curve.points[activeIdx]
                    : null;

                return (
                  <g key={curve.id}>
                    {pathD && (
                      <path
                        d={pathD}
                        fill="none"
                        stroke={curve.color}
                        strokeWidth="2.2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    )}
                    {activeIdx !== null && activeVal !== null && (
                      <circle
                        cx={xForIndex(activeIdx, curve.points.length)}
                        cy={yForPct(activeVal)}
                        r="3.5"
                        fill={curve.color}
                        stroke="#ffffff"
                        strokeWidth="1.5"
                      />
                    )}
                  </g>
                );
              })}

              {/* Invisible tap/hover columns for inspecting any point */}
              {Array.from({ length: pointCount }, (_, idx) => {
                const colW = plotW / Math.max(1, pointCount);
                const x = xForIndex(idx, pointCount) - colW / 2;
                return (
                  <rect
                    key={idx}
                    x={Math.max(padL, x)}
                    y={padT}
                    width={colW}
                    height={plotH}
                    fill="transparent"
                    className="cursor-pointer"
                    onClick={() => setActiveIdx((cur) => (cur === idx ? null : idx))}
                    onMouseEnter={() => setActiveIdx(idx)}
                  />
                );
              })}
            </svg>
          </div>

          {/* Selected point inspector */}
          {activeIdx !== null && (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50 px-3 py-2 text-xs">
              <span className="font-semibold text-slate-700 tabular-nums">
                Position {xLabels[activeIdx] ?? `${activeIdx + 1}/${pointCount}`}
              </span>
              <div className="flex flex-wrap items-center gap-3 tabular-nums">
                {visibleCurves.map((c) => {
                  const val = activeIdx < c.points.length ? c.points[activeIdx] : null;
                  return (
                    <span key={c.id} className="inline-flex items-center gap-1 text-slate-700">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: c.color }}
                        aria-hidden="true"
                      />
                      <span className="text-slate-500">{c.label}:</span>
                      <strong className="text-slate-900">
                        {val !== null ? `${Math.round(val)} %` : '—'}
                      </strong>
                    </span>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
