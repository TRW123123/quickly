import { useId, useMemo, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import { formatInt } from '../../pages/mobile/mobileFormat';
import type { RetentionPlatformSummary } from '../../types/cockpit';

export interface OverlayReelCurve {
  id: string;
  platform: string;
  label: string;
  points: number[];
  color?: string;
}

interface RetentionCurveChartProps {
  series: unknown[];
  title?: string;
  loading?: boolean;
  hook3sPct?: number;
  selectedPlatforms?: string[];
  onTogglePlatform?: (platformId: string) => void;
  onSelectAllPlatforms?: () => void;
  backgroundCurves?: OverlayReelCurve[];
  comparedCurves?: OverlayReelCurve[];
  onRemoveCompared?: (id: string) => void;
  platformSummary?: RetentionPlatformSummary[];
}

interface NormalizedCurve {
  id: string;
  normId: string;
  label: string;
  color: string;
  points: (number | null)[];
  sampleCount?: number;
  isPinned?: boolean;
}

interface PlotPoint {
  x: number;
  y: number;
}

const PLATFORM_CANONICAL: Record<string, string> = {
  ig: 'ig',
  instagram: 'ig',
  tt: 'tt',
  tiktok: 'tt',
  yt: 'yt',
  youtube: 'yt',
  fb: 'fb',
  facebook: 'fb',
};

const PLATFORM_META: Record<string, { label: string; short: string; color: string }> = {
  ig: { label: 'Instagram', short: 'IG', color: '#e11d48' },
  instagram: { label: 'Instagram', short: 'IG', color: '#e11d48' },
  tt: { label: 'TikTok', short: 'TT', color: '#0f172a' },
  tiktok: { label: 'TikTok', short: 'TT', color: '#0f172a' },
  yt: { label: 'YouTube', short: 'YT', color: '#dc2626' },
  youtube: { label: 'YouTube', short: 'YT', color: '#dc2626' },
  fb: { label: 'Facebook', short: 'FB', color: '#4f46e5' },
  facebook: { label: 'Facebook', short: 'FB', color: '#4f46e5' },
  all: { label: 'Gesamt', short: 'Alle', color: '#0d9488' },
};

const FALLBACK_COLORS = ['#4f46e5', '#0d9488', '#7c3aed', '#d97706', '#059669'];
const PINNED_COLORS = ['#7c3aed', '#0284c7', '#d97706', '#059669', '#db2777'];

export function normalizePlatformId(raw: string): string {
  const norm = (raw || '').toLowerCase().trim();
  return PLATFORM_CANONICAL[norm] ?? norm;
}

function clampPct(val: unknown): number | null {
  if (val === null || val === undefined || val === '') return null;
  const num = Number(val);
  if (!Number.isFinite(num)) return null;
  // Support both 0..1 ratios and 0..200% (YouTube Shorts loops can exceed 100%)
  const scaled = num > 0 && num <= 1 ? num * 100 : num;
  return Math.max(0, Math.min(200, scaled));
}

function getPlatformStyle(key: string, idx: number): { label: string; short: string; color: string } {
  const norm = key.toLowerCase().trim();
  if (PLATFORM_META[norm]) return PLATFORM_META[norm];
  return {
    label: key,
    short: key.slice(0, 2).toUpperCase(),
    color: FALLBACK_COLORS[idx % FALLBACK_COLORS.length],
  };
}

function formatCompactCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  const num = Number(value);
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1).replace('.', ',')}M`;
  if (num >= 10_000) return `${Math.round(num / 1_000)}k`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1).replace('.', ',')}k`;
  return formatInt(num);
}

function formatPctShort(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  const num = Number(value);
  const scaled = num > 0 && num <= 1 ? num * 100 : num;
  return `${Math.round(scaled)} %`;
}

function formatSecShort(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  return `${Number(value).toFixed(1).replace('.', ',')} s`;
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
      const normId = normalizePlatformId(id);
      const meta = getPlatformStyle(normId, idx);
      curves.push({
        id,
        normId,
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
    const normId = normalizePlatformId(key);
    const meta = getPlatformStyle(normId, idx);
    curves.push({
      id: key,
      normId,
      label: meta.label,
      color: meta.color,
      points,
    });
  });

  return { curves, xLabels };
}

/**
 * Builds a Fritsch-Carlson monotone cubic Bézier path through a contiguous
 * run of points so retention curves are silky smooth without vertical overshoot.
 */
function buildMonotonePath(pts: PlotPoint[]): string {
  const n = pts.length;
  if (n === 0) return '';
  if (n === 1) return `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  if (n === 2) {
    return `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)} L ${pts[1].x.toFixed(1)} ${pts[1].y.toFixed(1)}`;
  }

  const dx: number[] = new Array(n - 1);
  const slopes: number[] = new Array(n - 1);
  for (let i = 0; i < n - 1; i++) {
    dx[i] = pts[i + 1].x - pts[i].x;
    slopes[i] = dx[i] !== 0 ? (pts[i + 1].y - pts[i].y) / dx[i] : 0;
  }

  const tangents: number[] = new Array(n);
  tangents[0] = slopes[0];
  tangents[n - 1] = slopes[n - 2];

  for (let i = 1; i < n - 1; i++) {
    if (slopes[i - 1] * slopes[i] <= 0) {
      tangents[i] = 0;
    } else {
      const w1 = 2 * dx[i] + dx[i - 1];
      const w2 = dx[i] + 2 * dx[i - 1];
      tangents[i] = (w1 + w2) / (w1 / slopes[i - 1] + w2 / slopes[i]);
    }
  }

  const cmds: string[] = [`M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`];
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    const c1x = pts[i].x + h;
    const c1y = pts[i].y + tangents[i] * h;
    const c2x = pts[i + 1].x - h;
    const c2y = pts[i + 1].y - tangents[i + 1] * h;
    cmds.push(
      `C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${pts[i + 1].x.toFixed(1)} ${pts[i + 1].y.toFixed(1)}`
    );
  }
  return cmds.join(' ');
}

function splitContiguousRuns(
  points: (number | null)[],
  xForIndex: (idx: number, total: number) => number,
  yForPct: (pct: number) => number
): PlotPoint[][] {
  const runs: PlotPoint[][] = [];
  let current: PlotPoint[] = [];
  points.forEach((val, idx) => {
    if (val === null) {
      if (current.length > 0) {
        runs.push(current);
        current = [];
      }
      return;
    }
    current.push({ x: xForIndex(idx, points.length), y: yForPct(val) });
  });
  if (current.length > 0) runs.push(current);
  return runs;
}

export default function RetentionCurveChart({
  series,
  title = 'Haltekurven übereinander',
  loading = false,
  hook3sPct = 10,
  selectedPlatforms,
  onTogglePlatform,
  onSelectAllPlatforms,
  backgroundCurves = [],
  comparedCurves = [],
  onRemoveCompared,
  platformSummary = [],
}: RetentionCurveChartProps) {
  const uid = useId().replace(/:/g, '');
  const svgRef = useRef<SVGSVGElement | null>(null);
  const { curves, xLabels } = useMemo(() => parseCurves(series), [series]);
  const [localSelected, setLocalSelected] = useState<string[]>([]);
  const [showScatter, setShowScatter] = useState<boolean>(false);
  const [activeIdx, setActiveIdx] = useState<number | null>(null);

  const isControlled = Array.isArray(selectedPlatforms) && typeof onTogglePlatform === 'function';
  const activePlatformList = useMemo(
    () => (isControlled ? selectedPlatforms.map(normalizePlatformId) : localSelected),
    [isControlled, selectedPlatforms, localSelected]
  );

  const isAllSelected = activePlatformList.length === 0;

  const isPlatformActive = (normId: string) =>
    isAllSelected || activePlatformList.includes(normId);

  const handleToggle = (normId: string) => {
    if (isControlled && onTogglePlatform) {
      onTogglePlatform(normId);
      return;
    }
    setLocalSelected((prev) => {
      if (prev.length === 0) return [normId];
      if (prev.includes(normId)) return prev.filter((p) => p !== normId);
      return [...prev, normId];
    });
  };

  const handleSelectAll = () => {
    if (isControlled && onSelectAllPlatforms) {
      onSelectAllPlatforms();
      return;
    }
    setLocalSelected([]);
  };

  const visiblePlatformCurves = useMemo(
    () => curves.filter((c) => isPlatformActive(c.normId)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [curves, activePlatformList]
  );

  const visibleBackgroundCurves = useMemo(() => {
    if (!showScatter || backgroundCurves.length === 0) return [];
    return backgroundCurves
      .filter((bc) => isPlatformActive(normalizePlatformId(bc.platform)))
      .slice(0, 28)
      .map((bc, idx) => ({
        id: bc.id,
        normId: normalizePlatformId(bc.platform),
        color: getPlatformStyle(normalizePlatformId(bc.platform), idx).color,
        points: bc.points.map((p) => clampPct(p)),
      }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showScatter, backgroundCurves, activePlatformList]);

  const normalizedCompared: NormalizedCurve[] = useMemo(
    () =>
      comparedCurves.map((cc, idx) => {
        const normId = normalizePlatformId(cc.platform);
        const meta = getPlatformStyle(normId, idx);
        return {
          id: `pin-${cc.id}`,
          normId,
          label: `${cc.label} (${meta.short})`,
          color: cc.color || PINNED_COLORS[idx % PINNED_COLORS.length],
          points: cc.points.map((p) => clampPct(p)),
          isPinned: true,
        };
      }),
    [comparedCurves]
  );

  const inspectableCurves = useMemo(
    () => [...visiblePlatformCurves, ...normalizedCompared],
    [visiblePlatformCurves, normalizedCompared]
  );

  const pointCount = Math.max(
    xLabels.length,
    ...curves.map((c) => c.points.length),
    ...normalizedCompared.map((c) => c.points.length),
    0
  );

  // Dynamic Y-axis ceiling so YouTube Shorts loop retention (>100%) is never clipped flat
  const maxY = useMemo(() => {
    let peak = 100;
    const scan = (pts: (number | null)[]) => {
      pts.forEach((v) => {
        if (v !== null && v > peak) peak = v;
      });
    };
    visiblePlatformCurves.forEach((c) => scan(c.points));
    normalizedCompared.forEach((c) => scan(c.points));
    if (showScatter) {
      visibleBackgroundCurves.forEach((c) => scan(c.points));
    }
    if (peak <= 100) return 100;
    return Math.min(200, Math.ceil(peak / 25) * 25);
  }, [visiblePlatformCurves, normalizedCompared, showScatter, visibleBackgroundCurves]);

  const yTicks = useMemo(() => {
    if (maxY <= 100) return [0, 25, 50, 75, 100];
    if (maxY <= 125) return [0, 25, 50, 75, 100, 125];
    if (maxY <= 150) return [0, 50, 100, 150];
    return [0, 50, 100, 150, 200];
  }, [maxY]);

  if (loading && curves.length === 0 && normalizedCompared.length === 0) {
    return (
      <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
        <div className="mb-3 h-3.5 w-44 animate-pulse rounded bg-slate-200" />
        <div className="h-48 w-full animate-pulse rounded-xl bg-slate-100" />
      </section>
    );
  }

  // SVG coordinate system
  const vbW = 340;
  const vbH = 196;
  const padL = 34;
  const padR = 12;
  const padT = 20;
  const padB = 24;
  const plotW = vbW - padL - padR;
  const plotH = vbH - padT - padB;
  const baseY = vbH - padB;

  const xForIndex = (idx: number, total: number) =>
    total <= 1 ? padL : padL + (idx / (total - 1)) * plotW;
  const yForPct = (pct: number) => padT + ((maxY - pct) / maxY) * plotH;

  const hookX = padL + (Math.max(0, Math.min(100, hook3sPct)) / 100) * plotW;

  const resolveIndexFromPointer = (clientX: number): number | null => {
    const svg = svgRef.current;
    if (!svg || pointCount <= 0) return null;
    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0) return null;
    const relX = ((clientX - rect.left) / rect.width) * vbW;
    const norm = Math.max(0, Math.min(1, (relX - padL) / plotW));
    return Math.round(norm * Math.max(0, pointCount - 1));
  };

  const handlePointerInspect = (e: ReactPointerEvent<SVGSVGElement>) => {
    const idx = resolveIndexFromPointer(e.clientX);
    if (idx !== null) setActiveIdx(idx);
  };

  const effectiveXLabels =
    xLabels.length >= pointCount
      ? xLabels
      : Array.from({ length: pointCount }, (_, i) =>
          pointCount > 1 ? `${Math.round((i / (pointCount - 1)) * 100)} %` : '0 %'
        );

  const hasScatterOption = backgroundCurves.length > 1;

  return (
    <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
            {title}
          </h2>
          {maxY > 100 && (
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[9.5px] font-semibold text-slate-500 tabular-nums">
              bis {maxY}%
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {hasScatterOption && (
            <button
              type="button"
              onClick={() => setShowScatter((prev) => !prev)}
              aria-pressed={showScatter}
              className={`inline-flex min-h-[26px] items-center gap-1 rounded-md border px-2 py-0.5 text-[10.5px] font-medium transition-colors ${
                showScatter
                  ? 'border-indigo-300 bg-indigo-50 text-indigo-700'
                  : 'border-slate-200/80 bg-slate-50 text-slate-500 active:bg-slate-100'
              }`}
            >
              <span>Einzelkurven</span>
            </button>
          )}
          <span className="inline-flex items-center gap-1 rounded-md border border-amber-200/70 bg-amber-50/70 px-2 py-0.5 text-[10.5px] font-medium text-amber-800">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-500" aria-hidden="true" />
            3s-Hook
          </span>
        </div>
      </div>

      {curves.length === 0 && normalizedCompared.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-400">
          Keine normierten Haltekurven für die aktuelle Auswahl vorhanden.
        </p>
      ) : (
        <>
          {/* Multi-Select Platform Toggles (overlaid) */}
          {curves.length > 0 && (
            <div className="mb-2.5 flex flex-wrap items-center gap-1.5" role="group" aria-label="Plattform-Kurven ein- und ausblenden">
              {curves.length > 1 && (
                <button
                  type="button"
                  onClick={handleSelectAll}
                  aria-pressed={isAllSelected}
                  className={`inline-flex min-h-[32px] items-center rounded-full border px-2.5 text-[11px] font-semibold transition-all ${
                    isAllSelected
                      ? 'border-indigo-500/50 bg-indigo-50 text-indigo-700 shadow-[0_1px_2px_rgba(79,70,229,0.12)]'
                      : 'border-slate-200/80 bg-slate-50 text-slate-500 active:bg-slate-100'
                  }`}
                >
                  Alle ({curves.length})
                </button>
              )}
              {curves.map((c) => {
                const active = isPlatformActive(c.normId);
                const explicitlySelected = !isAllSelected && activePlatformList.includes(c.normId);
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => handleToggle(c.normId)}
                    aria-pressed={active}
                    className={`inline-flex min-h-[32px] items-center gap-1.5 rounded-full border px-2.5 text-[11.5px] font-medium transition-all ${
                      explicitlySelected
                        ? 'border-slate-800/30 bg-slate-900 text-white shadow-sm'
                        : active
                          ? 'border-slate-200/90 bg-white text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.05)] active:bg-slate-50'
                          : 'border-slate-200/70 bg-slate-50 text-slate-400 opacity-55 active:opacity-80'
                    }`}
                  >
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{ backgroundColor: c.color }}
                      aria-hidden="true"
                    />
                    <span>{c.label}</span>
                    {c.sampleCount !== undefined && (
                      <span
                        className={`text-[10px] tabular-nums ${
                          explicitlySelected ? 'text-slate-300' : 'text-slate-400'
                        }`}
                      >
                        {c.sampleCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {/* Pinned Individual Reel Comparison Chips */}
          {normalizedCompared.length > 0 && (
            <div className="mb-2.5 flex flex-wrap items-center gap-1.5">
              {normalizedCompared.map((cc) => {
                const rawId = cc.id.replace(/^pin-/, '');
                return (
                  <span
                    key={cc.id}
                    className="inline-flex min-h-[28px] items-center gap-1.5 rounded-full border border-slate-200/90 bg-slate-50 px-2.5 text-[11px] font-medium text-slate-700"
                  >
                    <span
                      className="h-0.5 w-3 rounded-full"
                      style={{ backgroundColor: cc.color }}
                      aria-hidden="true"
                    />
                    <span className="max-w-[130px] truncate font-mono text-[10.5px]">{cc.label}</span>
                    {onRemoveCompared && (
                      <button
                        type="button"
                        onClick={() => onRemoveCompared(rawId)}
                        aria-label={`${cc.label} aus Vergleich entfernen`}
                        className="ml-0.5 flex h-4 w-4 items-center justify-center rounded-full text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                      >
                        ×
                      </button>
                    )}
                  </span>
                );
              })}
            </div>
          )}

          {/* Responsive Smooth Analytics SVG Chart */}
          <div className="w-full touch-pan-y">
            <svg
              ref={svgRef}
              viewBox={`0 0 ${vbW} ${vbH}`}
              className="h-auto w-full select-none overflow-visible"
              role="img"
              aria-label="Übereinandergelegte Haltekurven nach Plattform"
              onPointerDown={handlePointerInspect}
              onPointerMove={(e) => {
                if (e.buttons > 0 || e.pointerType === 'mouse') {
                  handlePointerInspect(e);
                }
              }}
            >
              <defs>
                {visiblePlatformCurves.map((curve, idx) => (
                  <linearGradient
                    key={curve.id}
                    id={`rc-grad-${uid}-${idx}`}
                    x1="0"
                    y1="0"
                    x2="0"
                    y2="1"
                  >
                    <stop offset="0%" stopColor={curve.color} stopOpacity="0.14" />
                    <stop offset="85%" stopColor={curve.color} stopOpacity="0.02" />
                    <stop offset="100%" stopColor={curve.color} stopOpacity="0" />
                  </linearGradient>
                ))}
              </defs>

              {/* Horizontal gridlines */}
              {yTicks.map((tick) => {
                const y = yForPct(tick);
                const isBaseline100 = tick === 100 && maxY > 100;
                return (
                  <g key={tick}>
                    <line
                      x1={padL}
                      x2={vbW - padR}
                      y1={y}
                      y2={y}
                      stroke={tick === 0 ? '#cbd5e1' : isBaseline100 ? '#94a3b8' : '#e2e8f0'}
                      strokeDasharray={tick === 0 ? undefined : isBaseline100 ? '4 3' : '2 3'}
                      strokeWidth={isBaseline100 ? '1.1' : '1'}
                    />
                    <text
                      x={padL - 5}
                      y={y + 3}
                      textAnchor="end"
                      className={`text-[9px] tabular-nums ${
                        isBaseline100 ? 'fill-slate-600 font-semibold' : 'fill-slate-400'
                      }`}
                    >
                      {tick}%
                    </text>
                  </g>
                );
              })}

              {/* 3s Hook Vertical Reference Line + Compact Badge */}
              <g>
                <line
                  x1={hookX}
                  x2={hookX}
                  y1={padT}
                  y2={baseY}
                  stroke="#d97706"
                  strokeOpacity="0.7"
                  strokeWidth="1.2"
                  strokeDasharray="3 3"
                />
                <rect
                  x={hookX - 11}
                  y={4}
                  width={22}
                  height={13}
                  rx={4}
                  fill="#fef3c7"
                  stroke="#fcd34d"
                  strokeWidth="0.75"
                />
                <text
                  x={hookX}
                  y={13}
                  textAnchor="middle"
                  className="fill-amber-800 text-[8.5px] font-bold tabular-nums"
                >
                  3s
                </text>
              </g>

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

              {/* Optional Faint Individual Reel Curves (Spread Overlay) */}
              {visibleBackgroundCurves.map((bc) => {
                const runs = splitContiguousRuns(bc.points, xForIndex, yForPct);
                return (
                  <g key={`bg-${bc.id}`}>
                    {runs.map((run, rIdx) => {
                      const strokePath = buildMonotonePath(run);
                      return strokePath ? (
                        <path
                          key={rIdx}
                          d={strokePath}
                          fill="none"
                          stroke={bc.color}
                          strokeOpacity="0.22"
                          strokeWidth="1.15"
                          strokeLinecap="round"
                        />
                      ) : null;
                    })}
                  </g>
                );
              })}

              {/* Active vertical crosshair */}
              {activeIdx !== null && (
                <line
                  x1={xForIndex(activeIdx, pointCount)}
                  x2={xForIndex(activeIdx, pointCount)}
                  y1={padT}
                  y2={baseY}
                  stroke="#64748b"
                  strokeOpacity="0.55"
                  strokeWidth="1"
                />
              )}

              {/* Smooth Monotone Platform Curves + Soft Vertical Area Gradient */}
              {visiblePlatformCurves.map((curve, cIdx) => {
                const runs = splitContiguousRuns(curve.points, xForIndex, yForPct);
                const activeVal =
                  activeIdx !== null && activeIdx < curve.points.length
                    ? curve.points[activeIdx]
                    : null;

                return (
                  <g key={curve.id}>
                    {runs.map((run, rIdx) => {
                      const strokePath = buildMonotonePath(run);
                      const areaPath =
                        run.length >= 2
                          ? `${strokePath} L ${run[run.length - 1].x.toFixed(1)} ${baseY.toFixed(1)} L ${run[0].x.toFixed(1)} ${baseY.toFixed(1)} Z`
                          : '';
                      return (
                        <g key={rIdx}>
                          {areaPath && (
                            <path
                              d={areaPath}
                              fill={`url(#rc-grad-${uid}-${cIdx})`}
                            />
                          )}
                          {strokePath && (
                            <path
                              d={strokePath}
                              fill="none"
                              stroke={curve.color}
                              strokeWidth="2.3"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            />
                          )}
                        </g>
                      );
                    })}

                    {activeIdx !== null && activeVal !== null && (
                      <g>
                        <circle
                          cx={xForIndex(activeIdx, curve.points.length)}
                          cy={yForPct(activeVal)}
                          r="6.5"
                          fill={curve.color}
                          fillOpacity="0.16"
                        />
                        <circle
                          cx={xForIndex(activeIdx, curve.points.length)}
                          cy={yForPct(activeVal)}
                          r="3.5"
                          fill={curve.color}
                          stroke="#ffffff"
                          strokeWidth="1.75"
                        />
                      </g>
                    )}
                  </g>
                );
              })}

              {/* Pinned Individual Reel Comparison Curves (dashed accents on top) */}
              {normalizedCompared.map((curve) => {
                const runs = splitContiguousRuns(curve.points, xForIndex, yForPct);
                const activeVal =
                  activeIdx !== null && activeIdx < curve.points.length
                    ? curve.points[activeIdx]
                    : null;

                return (
                  <g key={curve.id}>
                    {runs.map((run, rIdx) => {
                      const strokePath = buildMonotonePath(run);
                      return strokePath ? (
                        <path
                          key={rIdx}
                          d={strokePath}
                          fill="none"
                          stroke={curve.color}
                          strokeWidth="2"
                          strokeDasharray="5 3"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        />
                      ) : null;
                    })}

                    {activeIdx !== null && activeVal !== null && (
                      <circle
                        cx={xForIndex(activeIdx, curve.points.length)}
                        cy={yForPct(activeVal)}
                        r="3.2"
                        fill={curve.color}
                        stroke="#ffffff"
                        strokeWidth="1.5"
                      />
                    )}
                  </g>
                );
              })}

              {/* Transparent hit targets for crisp keyboard/click inspection */}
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
                  />
                );
              })}
            </svg>
          </div>

          {/* Interactive Touch Inspector Bar */}
          {activeIdx !== null ? (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/90 px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-md bg-white px-1.5 py-0.5 text-[11px] font-semibold text-slate-800 shadow-[0_1px_1px_rgba(15,23,42,0.06)] tabular-nums">
                  {effectiveXLabels[activeIdx] ?? `${activeIdx + 1}/${pointCount}`}
                </span>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 tabular-nums">
                  {inspectableCurves.map((c) => {
                    const val = activeIdx < c.points.length ? c.points[activeIdx] : null;
                    return (
                      <span key={c.id} className="inline-flex items-center gap-1.5 text-slate-600">
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: c.color }}
                          aria-hidden="true"
                        />
                        <span className="text-[11px]">{c.label}</span>
                        <strong className="font-semibold text-slate-950">
                          {val !== null ? `${Math.round(val)} %` : '—'}
                        </strong>
                      </span>
                    );
                  })}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setActiveIdx(null)}
                aria-label="Inspektor zurücksetzen"
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-400 active:bg-slate-200/70 active:text-slate-700"
              >
                <svg viewBox="0 0 20 20" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
                  <path d="M6 6l8 8M14 6l-8 8" />
                </svg>
              </button>
            </div>
          ) : (
            <p className="mt-2 text-center text-[11px] text-slate-400">
              Tippen oder ziehen zum Vergleichen · Plattform-Chips oben zum Ein-/Ausblenden
            </p>
          )}

          {/* Per-Platform Metric Comparison Strip (clickable to toggle each platform) */}
          {platformSummary.length > 1 && (
            <div className="mt-3 border-t border-slate-100 pt-3">
              <div className="mb-1.5 grid grid-cols-[1fr_auto_auto_auto_auto] items-center gap-2 px-2 text-[9.5px] font-semibold uppercase tracking-wider text-slate-400">
                <span>Plattform</span>
                <span className="text-right">Views</span>
                <span className="w-10 text-right">3s</span>
                <span className="w-10 text-right">50%</span>
                <span className="w-10 text-right">Ø s</span>
              </div>
              <div className="space-y-1">
                {platformSummary.map((row, idx) => {
                  const normId = normalizePlatformId(row.platform);
                  const meta = getPlatformStyle(normId, idx);
                  const active = isPlatformActive(normId);
                  return (
                    <button
                      key={row.platform}
                      type="button"
                      onClick={() => handleToggle(normId)}
                      aria-pressed={active}
                      className={`grid w-full grid-cols-[1fr_auto_auto_auto_auto] items-center gap-2 rounded-xl px-2 py-1.5 text-left text-[11.5px] tabular-nums transition-all ${
                        active
                          ? 'bg-slate-50/90 text-slate-800 active:bg-slate-100'
                          : 'bg-transparent text-slate-400 opacity-55 active:opacity-80'
                      }`}
                    >
                      <span className="flex min-w-0 items-center gap-1.5 font-semibold">
                        <span
                          className="h-2 w-2 shrink-0 rounded-full"
                          style={{ backgroundColor: meta.color }}
                          aria-hidden="true"
                        />
                        <span className="truncate">{meta.label}</span>
                        <span className="text-[10px] font-normal text-slate-400">
                          ({row.curves_count})
                        </span>
                      </span>
                      <span className="text-right font-semibold text-slate-900">
                        {formatCompactCount(row.views)}
                      </span>
                      <span className="w-10 text-right">{formatPctShort(row.ret_3s_pct)}</span>
                      <span className="w-10 text-right">{formatPctShort(row.ret_50_pct)}</span>
                      <span className="w-10 text-right text-slate-500">
                        {formatSecShort(row.avg_watch_s)}
                      </span>
                    </button>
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
