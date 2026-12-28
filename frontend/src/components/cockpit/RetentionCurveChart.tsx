import { useId, useMemo, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import { formatInt } from '../../pages/mobile/mobileFormat';
import type {
  RetentionChannelSummary,
  RetentionPlatformSummary,
} from '../../types/cockpit';

export interface OverlayReelCurve {
  id: string;
  platform: string;
  label: string;
  points: number[];
  color?: string;
}

export type RetentionGroupMode = 'channel' | 'platform';
type SummarySortKey = 'views' | 'ret_3s_pct' | 'ret_50_pct' | 'completion_rate' | 'avg_watch_s' | 'reels_count';

interface RetentionCurveChartProps {
  series: unknown[];
  channelSeries?: unknown[];
  title?: string;
  loading?: boolean;
  hook3sPct?: number;
  groupMode?: RetentionGroupMode;
  onGroupModeChange?: (mode: RetentionGroupMode) => void;
  selectedPlatforms?: string[];
  onTogglePlatform?: (platformId: string) => void;
  onSelectAllPlatforms?: () => void;
  selectedBrands?: string[];
  onToggleBrand?: (brandId: string) => void;
  onSelectAllBrands?: () => void;
  backgroundCurves?: OverlayReelCurve[];
  comparedCurves?: OverlayReelCurve[];
  onRemoveCompared?: (id: string) => void;
  platformSummary?: RetentionPlatformSummary[];
  channelSummary?: RetentionChannelSummary[];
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

// High-contrast, strictly distinct colors (Instagram = Magenta, YouTube = Red, TikTok = Cyan, Facebook = Blue)
export const PLATFORM_COLORS: Record<string, { label: string; short: string; color: string }> = {
  ig: { label: 'Instagram', short: 'IG', color: '#C026D3' },
  instagram: { label: 'Instagram', short: 'IG', color: '#C026D3' },
  yt: { label: 'YouTube', short: 'YT', color: '#DC2626' },
  youtube: { label: 'YouTube', short: 'YT', color: '#DC2626' },
  tt: { label: 'TikTok', short: 'TT', color: '#06B6D4' },
  tiktok: { label: 'TikTok', short: 'TT', color: '#06B6D4' },
  fb: { label: 'Facebook', short: 'FB', color: '#2563EB' },
  facebook: { label: 'Facebook', short: 'FB', color: '#2563EB' },
  all: { label: 'Gesamt', short: 'Alle', color: '#0D9488' },
};

export const BRAND_COLORS: Record<string, string> = {
  kiauto: '#059669',
  autohaus: '#D97706',
  profilfoto: '#4F46E5',
  kikarte: '#0284C7',
  seogeo: '#7C3AED',
  aicarvideo: '#E11D48',
  linda: '#0D9488',
  pratik: '#EA580C',
};

const FALLBACK_COLORS = ['#059669', '#D97706', '#4F46E5', '#0284C7', '#7C3AED', '#E11D48', '#0D9488'];
const PINNED_COLORS = ['#0F172A', '#7C3AED', '#0284C7', '#EA580C', '#059669'];

export function normalizePlatformId(raw: string): string {
  const norm = (raw || '').toLowerCase().trim();
  return PLATFORM_CANONICAL[norm] ?? norm;
}

export function getBrandColor(brand: string, idx = 0): string {
  const norm = (brand || '').toLowerCase().trim();
  return BRAND_COLORS[norm] || FALLBACK_COLORS[idx % FALLBACK_COLORS.length];
}

function clampPct(val: unknown): number | null {
  if (val === null || val === undefined || val === '') return null;
  const num = Number(val);
  if (!Number.isFinite(num)) return null;
  const scaled = num > 0 && num <= 1 ? num * 100 : num;
  return Math.max(0, Math.min(200, scaled));
}

function getStyleForItem(key: string, idx: number, isChannel: boolean): { label: string; short: string; color: string } {
  const norm = key.toLowerCase().trim();
  if (isChannel) {
    return {
      label: key,
      short: key.slice(0, 3).toUpperCase(),
      color: getBrandColor(norm, idx),
    };
  }
  if (PLATFORM_COLORS[norm]) return PLATFORM_COLORS[norm];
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

function parseCurves(series: unknown[], isChannel = false): { curves: NormalizedCurve[]; xLabels: string[] } {
  if (!Array.isArray(series) || series.length === 0) {
    return { curves: [], xLabels: [] };
  }

  const first = series[0];
  if (!first || typeof first !== 'object') {
    return { curves: [], xLabels: [] };
  }

  const firstObj = first as Record<string, unknown>;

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

      const id = String(item.brand ?? item.platform ?? item.key ?? item.label ?? `curve-${idx}`);
      const normId = isChannel ? id.toLowerCase().trim() : normalizePlatformId(id);
      const meta = getStyleForItem(normId, idx, isChannel);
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

  return { curves: [], xLabels: [] };
}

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

const SORT_OPTIONS: { id: SummarySortKey; label: string }[] = [
  { id: 'views', label: 'Views' },
  { id: 'ret_3s_pct', label: '3s' },
  { id: 'ret_50_pct', label: '50%' },
  { id: 'completion_rate', label: 'Compl.' },
  { id: 'avg_watch_s', label: 'Ø s' },
  { id: 'reels_count', label: 'Reels' },
];

export default function RetentionCurveChart({
  series,
  channelSeries = [],
  title = 'Haltekurven übereinander',
  loading = false,
  hook3sPct = 10,
  groupMode,
  onGroupModeChange,
  selectedPlatforms,
  onTogglePlatform,
  onSelectAllPlatforms,
  selectedBrands,
  onToggleBrand,
  onSelectAllBrands,
  backgroundCurves = [],
  comparedCurves = [],
  onRemoveCompared,
  platformSummary = [],
  channelSummary = [],
}: RetentionCurveChartProps) {
  const uid = useId().replace(/:/g, '');
  const svgRef = useRef<SVGSVGElement | null>(null);
  const hasChannelOption = Array.isArray(channelSeries) && channelSeries.length > 0;
  const [localGroupMode, setLocalGroupMode] = useState<RetentionGroupMode>(
    hasChannelOption ? 'channel' : 'platform'
  );
  const activeMode: RetentionGroupMode =
    groupMode ?? (hasChannelOption ? localGroupMode : 'platform');
  const setMode = (next: RetentionGroupMode) => {
    if (onGroupModeChange) onGroupModeChange(next);
    else setLocalGroupMode(next);
  };

  const isChannelMode = activeMode === 'channel' && hasChannelOption;
  const rawSeriesForMode = isChannelMode ? channelSeries : series;

  const { curves, xLabels } = useMemo(
    () => parseCurves(rawSeriesForMode, isChannelMode),
    [rawSeriesForMode, isChannelMode]
  );

  const [localSelected, setLocalSelected] = useState<string[]>([]);
  const [showScatter, setShowScatter] = useState<boolean>(false);
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const [summarySort, setSummarySort] = useState<SummarySortKey>('views');

  const isControlled = isChannelMode
    ? Array.isArray(selectedBrands) && typeof onToggleBrand === 'function'
    : Array.isArray(selectedPlatforms) && typeof onTogglePlatform === 'function';

  const activeList = useMemo(() => {
    if (isChannelMode && isControlled && Array.isArray(selectedBrands)) {
      return selectedBrands.map((b) => b.toLowerCase().trim());
    }
    if (!isChannelMode && isControlled && Array.isArray(selectedPlatforms)) {
      return selectedPlatforms.map(normalizePlatformId);
    }
    return localSelected;
  }, [isChannelMode, isControlled, selectedBrands, selectedPlatforms, localSelected]);

  const isAllSelected = activeList.length === 0;
  const isItemActive = (normId: string) => isAllSelected || activeList.includes(normId);

  const handleToggle = (normId: string) => {
    if (isChannelMode && isControlled && onToggleBrand) {
      onToggleBrand(normId);
      return;
    }
    if (!isChannelMode && isControlled && onTogglePlatform) {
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
    if (isChannelMode && isControlled && onSelectAllBrands) {
      onSelectAllBrands();
      return;
    }
    if (!isChannelMode && isControlled && onSelectAllPlatforms) {
      onSelectAllPlatforms();
      return;
    }
    setLocalSelected([]);
  };

  const visibleCurves = useMemo(
    () => curves.filter((c) => isItemActive(c.normId)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [curves, activeList]
  );

  const visibleBackgroundCurves = useMemo(() => {
    if (!showScatter || backgroundCurves.length === 0) return [];
    return backgroundCurves
      .slice(0, 28)
      .map((bc, idx) => ({
        id: bc.id,
        color: bc.color || getStyleForItem(normalizePlatformId(bc.platform), idx, false).color,
        points: bc.points.map((p) => clampPct(p)),
      }));
  }, [showScatter, backgroundCurves]);

  const normalizedCompared: NormalizedCurve[] = useMemo(
    () =>
      comparedCurves.map((cc, idx) => {
        const normId = normalizePlatformId(cc.platform);
        const meta = getStyleForItem(normId, idx, false);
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
    () => [...visibleCurves, ...normalizedCompared],
    [visibleCurves, normalizedCompared]
  );

  const pointCount = Math.max(
    xLabels.length,
    ...curves.map((c) => c.points.length),
    ...normalizedCompared.map((c) => c.points.length),
    0
  );

  const maxY = useMemo(() => {
    let peak = 100;
    const scan = (pts: (number | null)[]) => {
      pts.forEach((v) => {
        if (v !== null && v > peak) peak = v;
      });
    };
    visibleCurves.forEach((c) => scan(c.points));
    normalizedCompared.forEach((c) => scan(c.points));
    if (showScatter) visibleBackgroundCurves.forEach((c) => scan(c.points));
    if (peak <= 100) return 100;
    return Math.min(200, Math.ceil(peak / 25) * 25);
  }, [visibleCurves, normalizedCompared, showScatter, visibleBackgroundCurves]);

  const yTicks = useMemo(() => {
    if (maxY <= 100) return [0, 25, 50, 75, 100];
    if (maxY <= 125) return [0, 25, 50, 75, 100, 125];
    if (maxY <= 150) return [0, 50, 100, 150];
    return [0, 50, 100, 150, 200];
  }, [maxY]);

  const sortedSummaryRows = useMemo(() => {
    const valOf = (row: Record<string, unknown>) => {
      const v = row[summarySort];
      return v !== null && v !== undefined && Number.isFinite(Number(v)) ? Number(v) : -Infinity;
    };
    if (isChannelMode && channelSummary.length > 0) {
      return [...channelSummary]
        .sort((a, b) => valOf(b as unknown as Record<string, unknown>) - valOf(a as unknown as Record<string, unknown>))
        .map((r, idx) => ({
          id: r.brand.toLowerCase(),
          label: r.handle || r.label,
          color: getBrandColor(r.brand, idx),
          curves_count: r.curves_count,
          reels_count: r.reels_count,
          views: r.views,
          ret_3s_pct: r.ret_3s_pct,
          ret_50_pct: r.ret_50_pct,
          completion_rate: r.completion_rate,
          avg_watch_s: r.avg_watch_s,
          platforms: r.platforms,
        }));
    }
    return [...platformSummary]
      .sort((a, b) => valOf(b as unknown as Record<string, unknown>) - valOf(a as unknown as Record<string, unknown>))
      .map((r, idx) => {
        const normId = normalizePlatformId(r.platform);
        const meta = getStyleForItem(normId, idx, false);
        return {
          id: normId,
          label: meta.label,
          color: meta.color,
          curves_count: r.curves_count,
          reels_count: r.reels_count,
          views: r.views,
          ret_3s_pct: r.ret_3s_pct,
          ret_50_pct: r.ret_50_pct,
          completion_rate: r.completion_rate,
          avg_watch_s: r.avg_watch_s,
          platforms: [] as string[],
        };
      });
  }, [isChannelMode, channelSummary, platformSummary, summarySort]);

  if (loading && curves.length === 0 && normalizedCompared.length === 0) {
    return (
      <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_14px_-6px_rgba(15,23,42,0.05)]">
        <div className="mb-3 h-4 w-48 animate-pulse rounded bg-slate-200" />
        <div className="h-52 w-full animate-pulse rounded-xl bg-slate-100" />
      </section>
    );
  }

  const vbW = 340;
  const vbH = 198;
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
    <section className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_14px_-6px_rgba(15,23,42,0.05)]">
      {/* Header: Title + Channel/Platform Switcher + Scatter Toggle */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-[13px] font-semibold tracking-[-0.01em] text-slate-900">
            {title}
          </h2>
          {maxY > 100 && (
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[9.5px] font-semibold text-slate-500 tabular-nums">
              bis {maxY}%
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {hasChannelOption && (
            <div
              className="inline-flex items-center rounded-lg border border-slate-200/80 bg-slate-100/80 p-0.5"
              role="group"
              aria-label="Haltekurven gruppieren nach"
            >
              <button
                type="button"
                onClick={() => setMode('channel')}
                aria-pressed={isChannelMode}
                className={`min-h-[26px] rounded-md px-2 text-[10.5px] font-semibold transition-all ${
                  isChannelMode
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-500 active:text-slate-800'
                }`}
              >
                Nach Kanal
              </button>
              <button
                type="button"
                onClick={() => setMode('platform')}
                aria-pressed={!isChannelMode}
                className={`min-h-[26px] rounded-md px-2 text-[10.5px] font-semibold transition-all ${
                  !isChannelMode
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-500 active:text-slate-800'
                }`}
              >
                Nach Plattform
              </button>
            </div>
          )}

          {hasScatterOption && (
            <button
              type="button"
              onClick={() => setShowScatter((prev) => !prev)}
              aria-pressed={showScatter}
              className={`inline-flex min-h-[28px] items-center gap-1 rounded-lg border px-2 text-[10.5px] font-semibold transition-colors ${
                showScatter
                  ? 'border-indigo-300 bg-indigo-50 text-indigo-700'
                  : 'border-slate-200/80 bg-slate-50 text-slate-500 active:bg-slate-100'
              }`}
            >
              Einzelkurven
            </button>
          )}
        </div>
      </div>

      {curves.length === 0 && normalizedCompared.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-400">
          Keine normierten Haltekurven für die aktuelle Auswahl vorhanden.
        </p>
      ) : (
        <>
          {/* Multi-Select Curve Toggles */}
          {curves.length > 0 && (
            <div
              className="mb-2.5 flex flex-wrap items-center gap-1.5"
              role="group"
              aria-label={isChannelMode ? 'Kanal-Kurven anwählen' : 'Plattform-Kurven anwählen'}
            >
              {curves.length > 1 && (
                <button
                  type="button"
                  onClick={handleSelectAll}
                  aria-pressed={isAllSelected}
                  className={`inline-flex min-h-[30px] items-center rounded-full border px-2.5 text-[11px] font-semibold transition-all ${
                    isAllSelected
                      ? 'border-indigo-500/50 bg-indigo-50 text-indigo-700 shadow-[0_1px_2px_rgba(79,70,229,0.12)]'
                      : 'border-slate-200/80 bg-slate-50 text-slate-500 active:bg-slate-100'
                  }`}
                >
                  Alle ({curves.length})
                </button>
              )}
              {curves.map((c) => {
                const active = isItemActive(c.normId);
                const explicitlySelected = !isAllSelected && activeList.includes(c.normId);
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => handleToggle(c.normId)}
                    aria-pressed={active}
                    className={`inline-flex min-h-[30px] items-center gap-1.5 rounded-full border px-2.5 text-[11.5px] font-medium transition-all ${
                      explicitlySelected
                        ? 'border-slate-900/20 bg-slate-900 text-white shadow-sm'
                        : active
                          ? 'border-slate-200/90 bg-white text-slate-800 shadow-[0_1px_2px_rgba(15,23,42,0.05)] active:bg-slate-50'
                          : 'border-slate-200/70 bg-slate-50 text-slate-400 opacity-50 active:opacity-80'
                    }`}
                  >
                    <span
                      className="h-2.5 w-2.5 rounded-full"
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
                    className="inline-flex min-h-[26px] items-center gap-1.5 rounded-full border border-slate-200/90 bg-slate-50 px-2.5 text-[10.5px] font-medium text-slate-700"
                  >
                    <span
                      className="h-0.5 w-3 rounded-full"
                      style={{ backgroundColor: cc.color }}
                      aria-hidden="true"
                    />
                    <span className="max-w-[130px] truncate font-mono">{cc.label}</span>
                    {onRemoveCompared && (
                      <button
                        type="button"
                        onClick={() => onRemoveCompared(rawId)}
                        aria-label={`${cc.label} entfernen`}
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

          {/* SVG Smooth Overlaid Retention Curves */}
          <div className="w-full touch-pan-y">
            <svg
              ref={svgRef}
              viewBox={`0 0 ${vbW} ${vbH}`}
              className="h-auto w-full select-none overflow-visible"
              role="img"
              aria-label="Übereinandergelegte Haltekurven"
              onPointerDown={handlePointerInspect}
              onPointerMove={(e) => {
                if (e.buttons > 0 || e.pointerType === 'mouse') {
                  handlePointerInspect(e);
                }
              }}
            >
              <defs>
                {visibleCurves.map((curve, idx) => (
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

              {/* 3s Hook Marker */}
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
                          strokeOpacity="0.2"
                          strokeWidth="1.1"
                          strokeLinecap="round"
                        />
                      ) : null;
                    })}
                  </g>
                );
              })}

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

              {visibleCurves.map((curve, cIdx) => {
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
                          {areaPath && <path d={areaPath} fill={`url(#rc-grad-${uid}-${cIdx})`} />}
                          {strokePath && (
                            <path
                              d={strokePath}
                              fill="none"
                              stroke={curve.color}
                              strokeWidth="2.4"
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

          {/* Interactive Inspector */}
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
                          className="h-2.5 w-2.5 rounded-full"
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
                ×
              </button>
            </div>
          ) : (
            <p className="mt-2 text-center text-[11px] text-slate-400">
              Tippen oder ziehen zum Vergleichen · Kurven oben nach Kanal oder Plattform anwählen
            </p>
          )}

          {/* Sortable Per-Channel / Per-Platform Comparison Table */}
          {sortedSummaryRows.length > 0 && (
            <div className="mt-3.5 border-t border-slate-100 pt-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="text-[10.5px] font-semibold uppercase tracking-[0.07em] text-slate-400">
                  {isChannelMode ? 'Vergleich pro Kanal (sortierbar)' : 'Vergleich pro Plattform (sortierbar)'}
                </span>
                <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Sortieren nach">
                  {SORT_OPTIONS.map((opt) => {
                    const active = summarySort === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setSummarySort(opt.id)}
                        aria-pressed={active}
                        className={`min-h-[24px] rounded-md px-2 text-[10px] font-semibold transition-colors ${
                          active
                            ? 'bg-slate-900 text-white'
                            : 'bg-slate-100 text-slate-500 active:bg-slate-200'
                        }`}
                      >
                        {opt.label} ↓
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="mb-1 grid grid-cols-[1fr_auto_auto_auto_auto] items-center gap-2 px-2 text-[9.5px] font-semibold uppercase tracking-wider text-slate-400">
                <span>{isChannelMode ? 'Kanal' : 'Plattform'}</span>
                <span className="text-right">Views</span>
                <span className="w-10 text-right">3s</span>
                <span className="w-10 text-right">50%</span>
                <span className="w-10 text-right">Ø s</span>
              </div>

              <div className="space-y-1">
                {sortedSummaryRows.map((row) => {
                  const active = isItemActive(row.id);
                  return (
                    <button
                      key={row.id}
                      type="button"
                      onClick={() => handleToggle(row.id)}
                      aria-pressed={active}
                      className={`grid w-full grid-cols-[1fr_auto_auto_auto_auto] items-center gap-2 rounded-xl px-2 py-1.5 text-left text-[11.5px] tabular-nums transition-all ${
                        active
                          ? 'bg-slate-50/90 text-slate-800 active:bg-slate-100'
                          : 'bg-transparent text-slate-400 opacity-50 active:opacity-80'
                      }`}
                    >
                      <span className="flex min-w-0 items-center gap-1.5 font-semibold">
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-full"
                          style={{ backgroundColor: row.color }}
                          aria-hidden="true"
                        />
                        <span className="truncate">{row.label}</span>
                        <span className="text-[10px] font-normal text-slate-400">
                          ({row.curves_count}/{row.reels_count})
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
