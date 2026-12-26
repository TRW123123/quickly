import { useMemo, useState } from 'react';
import { formatInt, formatShortDate } from '../../pages/mobile/mobileFormat';
import type {
  RetentionBreakdownRow,
  RetentionChannel,
  RetentionReelPlatformDetail,
  RetentionSelectedReel,
} from '../../types/cockpit';
import RetentionCurveChart from './RetentionCurveChart';

interface ReelChannelPickerProps {
  channels: RetentionChannel[];
  channelsLoading?: boolean;
  selectedBrand: string;
  onSelectBrand: (brand: string) => void;
  reels: RetentionBreakdownRow[];
  reelsLoading?: boolean;
  selectedPieceKey: string;
  selectedReel?: RetentionSelectedReel | null;
  selectedSeries?: unknown[];
  selectedLoading?: boolean;
  onSelectReel: (pieceKey: string, brand?: string) => void;
  onBackToChannel: () => void;
}

type SortKey = 'views' | 'ret_3s_pct' | 'published_at' | 'ret_50_pct' | 'completion_rate';

const PLATFORM_BADGES: Record<string, { short: string; label: string; badgeClass: string; dotColor: string }> = {
  ig: {
    short: 'IG',
    label: 'Instagram',
    badgeClass: 'bg-rose-50 text-rose-700 border-rose-200/80',
    dotColor: '#e11d48',
  },
  instagram: {
    short: 'IG',
    label: 'Instagram',
    badgeClass: 'bg-rose-50 text-rose-700 border-rose-200/80',
    dotColor: '#e11d48',
  },
  tt: {
    short: 'TT',
    label: 'TikTok',
    badgeClass: 'bg-slate-900 text-white border-slate-800',
    dotColor: '#0f172a',
  },
  tiktok: {
    short: 'TT',
    label: 'TikTok',
    badgeClass: 'bg-slate-900 text-white border-slate-800',
    dotColor: '#0f172a',
  },
  yt: {
    short: 'YT',
    label: 'YouTube',
    badgeClass: 'bg-red-50 text-red-700 border-red-200/80',
    dotColor: '#dc2626',
  },
  youtube: {
    short: 'YT',
    label: 'YouTube',
    badgeClass: 'bg-red-50 text-red-700 border-red-200/80',
    dotColor: '#dc2626',
  },
  fb: {
    short: 'FB',
    label: 'Facebook',
    badgeClass: 'bg-indigo-50 text-indigo-700 border-indigo-200/80',
    dotColor: '#4f46e5',
  },
  facebook: {
    short: 'FB',
    label: 'Facebook',
    badgeClass: 'bg-indigo-50 text-indigo-700 border-indigo-200/80',
    dotColor: '#4f46e5',
  },
};

const BRAND_MONOGAMS: Record<string, { abbr: string; bg: string; text: string }> = {
  profilfoto: { abbr: 'PF', bg: 'bg-indigo-100', text: 'text-indigo-700' },
  autohaus: { abbr: 'AH', bg: 'bg-amber-100', text: 'text-amber-800' },
  kiauto: { abbr: 'KA', bg: 'bg-emerald-100', text: 'text-emerald-800' },
  kikarte: { abbr: 'KK', bg: 'bg-sky-100', text: 'text-sky-800' },
  seogeo: { abbr: 'SG', bg: 'bg-violet-100', text: 'text-violet-800' },
  seo_geo: { abbr: 'SG', bg: 'bg-violet-100', text: 'text-violet-800' },
};

function getPlatformMeta(platform: string) {
  const norm = (platform || '').toLowerCase().trim();
  return (
    PLATFORM_BADGES[norm] ?? {
      short: (platform || '?').slice(0, 2).toUpperCase(),
      label: platform || 'Unbekannt',
      badgeClass: 'bg-slate-100 text-slate-700 border-slate-200',
      dotColor: '#64748b',
    }
  );
}

function getRowPlatforms(row: RetentionBreakdownRow): string[] {
  const raw = Array.isArray(row.platforms) && row.platforms.length > 0
    ? row.platforms
    : row.platform
      ? [row.platform]
      : [];
  const seen = new Set<string>();
  const out: string[] = [];
  raw.forEach((p) => {
    const meta = getPlatformMeta(String(p));
    if (!seen.has(meta.short)) {
      seen.add(meta.short);
      out.push(String(p));
    }
  });
  return out;
}

function formatCompactCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  const num = Number(value);
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1).replace('.', ',')}M`;
  if (num >= 10_000) return `${Math.round(num / 1_000)}k`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1).replace('.', ',')}k`;
  return formatInt(num);
}

function formatPctValue(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  const num = Number(value);
  const scaled = num > 0 && num <= 1 ? num * 100 : num;
  return scaled > 0 && scaled < 10
    ? `${scaled.toFixed(1).replace('.', ',')} %`
    : `${Math.round(scaled)} %`;
}

function formatSecValue(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
  const num = Number(value);
  return `${num.toFixed(1).replace('.', ',')} s`;
}

function MiniThumb({
  thumbUrl,
  brand,
  platform,
  alt,
  size = 'sm',
}: {
  thumbUrl?: string | null;
  brand?: string;
  platform?: string;
  alt: string;
  size?: 'sm' | 'md';
}) {
  const [failed, setFailed] = useState(false);
  const dimClass = size === 'md' ? 'w-11 h-20' : 'w-9 h-16';
  const brandNorm = (brand || '').toLowerCase().trim();
  const mono = BRAND_MONOGAMS[brandNorm] ?? {
    abbr: platform ? getPlatformMeta(platform).short : (brand || 'RL').slice(0, 2).toUpperCase(),
    bg: 'bg-slate-100',
    text: 'text-slate-600',
  };

  if (!thumbUrl || failed) {
    return (
      <div
        className={`${dimClass} flex shrink-0 flex-col items-center justify-center rounded border border-slate-200/80 ${mono.bg} ${mono.text}`}
        aria-hidden="true"
      >
        <span className="text-[10px] font-bold leading-none tracking-tight">{mono.abbr}</span>
        {platform && (
          <span className="mt-1 text-[8px] font-semibold uppercase opacity-75">
            {getPlatformMeta(platform).short}
          </span>
        )}
      </div>
    );
  }

  return (
    <img
      src={thumbUrl}
      alt={alt}
      loading="lazy"
      decoding="async"
      onError={() => setFailed(true)}
      className={`${dimClass} shrink-0 rounded border border-slate-200/60 bg-slate-100 object-cover`}
    />
  );
}

function PlatformDetailCard({ detail }: { detail: RetentionReelPlatformDetail }) {
  const meta = getPlatformMeta(detail.platform);
  const engagementItems: { label: string; value: string }[] = [];
  if (detail.likes !== null && detail.likes !== undefined) {
    engagementItems.push({ label: 'Likes', value: formatInt(detail.likes) });
  }
  if (detail.comments !== null && detail.comments !== undefined) {
    engagementItems.push({ label: 'Komm.', value: formatInt(detail.comments) });
  }
  if (detail.shares !== null && detail.shares !== undefined) {
    engagementItems.push({ label: 'Shares', value: formatInt(detail.shares) });
  }
  if (detail.saves !== null && detail.saves !== undefined) {
    engagementItems.push({ label: 'Saves', value: formatInt(detail.saves) });
  }
  if (detail.utm_clicks !== null && detail.utm_clicks !== undefined) {
    engagementItems.push({ label: 'UTM', value: formatInt(detail.utm_clicks) });
  }

  return (
    <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3 py-2.5">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-900">
          <span
            className="h-2 w-2 rounded-full"
            style={{ backgroundColor: meta.dotColor }}
            aria-hidden="true"
          />
          {meta.label}
        </span>
        <span className="text-xs font-bold text-slate-900 tabular-nums">
          {detail.views !== null && detail.views !== undefined
            ? `${formatInt(detail.views)} Views`
            : '—'}
        </span>
      </div>

      <div className="grid grid-cols-4 gap-1.5 text-center tabular-nums">
        <div className="rounded-lg bg-white px-1.5 py-1.5 shadow-[0_1px_1px_rgba(15,23,42,0.03)]">
          <div className="text-[10px] text-slate-400">3s-Hold</div>
          <div className="text-xs font-bold text-slate-900">
            {formatPctValue(detail.ret_3s_pct)}
          </div>
        </div>
        <div className="rounded-lg bg-white px-1.5 py-1.5 shadow-[0_1px_1px_rgba(15,23,42,0.03)]">
          <div className="text-[10px] text-slate-400">50%-Hold</div>
          <div className="text-xs font-bold text-slate-900">
            {formatPctValue(detail.ret_50_pct)}
          </div>
        </div>
        <div className="rounded-lg bg-white px-1.5 py-1.5 shadow-[0_1px_1px_rgba(15,23,42,0.03)]">
          <div className="text-[10px] text-slate-400">Compl.</div>
          <div className="text-xs font-bold text-slate-900">
            {formatPctValue(detail.completion_rate)}
          </div>
        </div>
        <div className="rounded-lg bg-white px-1.5 py-1.5 shadow-[0_1px_1px_rgba(15,23,42,0.03)]">
          <div className="text-[10px] text-slate-400">Ø Zeit</div>
          <div className="text-xs font-bold text-slate-900">
            {formatSecValue(detail.avg_watch_s)}
          </div>
        </div>
      </div>

      {engagementItems.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-500 tabular-nums">
          {engagementItems.map((item) => (
            <span key={item.label}>
              {item.label}: <strong className="font-semibold text-slate-700">{item.value}</strong>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ReelChannelPicker({
  channels,
  channelsLoading = false,
  selectedBrand,
  onSelectBrand,
  reels,
  reelsLoading = false,
  selectedPieceKey,
  selectedReel,
  selectedSeries = [],
  selectedLoading = false,
  onSelectReel,
  onBackToChannel,
}: ReelChannelPickerProps) {
  const [search, setSearch] = useState('');
  const [sortBy, setSortBy] = useState<SortKey>('views');
  const [showAll, setShowAll] = useState(false);
  const [showScript, setShowScript] = useState(false);

  const activeChannel = useMemo(
    () => channels.find((c) => c.brand === selectedBrand) ?? null,
    [channels, selectedBrand]
  );

  const totalSummary = useMemo(() => {
    const totalReels = channels.reduce((sum, c) => sum + (Number(c.reels_count) || 0), 0);
    const totalViews = channels.reduce((sum, c) => sum + (Number(c.total_views) || 0), 0);
    const valid3s = channels.filter(
      (c) => c.avg_ret_3s_pct !== null && c.avg_ret_3s_pct !== undefined
    );
    const avg3s =
      valid3s.length > 0
        ? valid3s.reduce((sum, c) => sum + Number(c.avg_ret_3s_pct), 0) / valid3s.length
        : null;
    return { totalReels, totalViews, avg3s };
  }, [channels]);

  const filteredReels = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = (Array.isArray(reels) ? reels : []).filter((row) => {
      if (!row || !row.piece_key) return false;
      if (!q) return true;
      const hay = [
        row.piece_key,
        row.hook_text || '',
        row.brand || '',
        row.platform || '',
        ...(Array.isArray(row.platforms) ? row.platforms : []),
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });

    return [...list].sort((a, b) => {
      if (sortBy === 'published_at') {
        const da = String(a.published_at || '');
        const db = String(b.published_at || '');
        return db.localeCompare(da);
      }
      const av = a[sortBy] !== null && a[sortBy] !== undefined ? Number(a[sortBy]) : -Infinity;
      const bv = b[sortBy] !== null && b[sortBy] !== undefined ? Number(b[sortBy]) : -Infinity;
      return bv - av;
    });
  }, [reels, search, sortBy]);

  const visibleReels = showAll ? filteredReels : filteredReels.slice(0, 15);

  // Fallback reel row from breakdown if selected_reel hasn't arrived yet
  const fallbackRow = useMemo(
    () => reels.find((r) => r.piece_key === selectedPieceKey) ?? null,
    [reels, selectedPieceKey]
  );

  // STAGE 3: Single Reel Detail View
  if (selectedPieceKey) {
    const displayReel = selectedReel ?? (fallbackRow
      ? {
          piece_key: fallbackRow.piece_key,
          brand: fallbackRow.brand || selectedBrand,
          thumb_url: fallbackRow.thumb_url,
          hook_text: fallbackRow.hook_text,
          script_text: null,
          published_at: fallbackRow.published_at,
          platforms_detail: [],
        }
      : {
          piece_key: selectedPieceKey,
          brand: selectedBrand,
          thumb_url: null,
          hook_text: null,
          script_text: null,
          published_at: null,
          platforms_detail: [],
        });

    const reelChannel = channels.find((c) => c.brand === displayReel.brand);
    const platformsDetail = Array.isArray(displayReel.platforms_detail)
      ? displayReel.platforms_detail
      : [];

    return (
      <div className="space-y-3.5">
        {/* Selected Reel Card */}
        <section className="rounded-2xl border border-indigo-200/80 bg-white px-4 py-3.5 shadow-[0_1px_3px_rgba(15,23,42,0.05)]">
          <button
            type="button"
            onClick={() => {
              setShowScript(false);
              onBackToChannel();
            }}
            className="mb-3 inline-flex min-h-[32px] items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-700 active:bg-slate-100"
          >
            <span>←</span>
            <span>
              {activeChannel
                ? `Zurück zu ${activeChannel.handle || activeChannel.label}`
                : 'Zurück zu allen Reels im Kanal'}
            </span>
          </button>

          <div className="flex items-start gap-3">
            <MiniThumb
              key={`${displayReel.piece_key}-${displayReel.thumb_url || ''}`}
              thumbUrl={displayReel.thumb_url}
              brand={displayReel.brand}
              platform={platformsDetail[0]?.platform}
              alt={displayReel.piece_key}
              size="md"
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="truncate font-mono text-xs font-bold text-slate-900">
                  {displayReel.piece_key}
                </span>
                {reelChannel?.handle && (
                  <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                    {reelChannel.handle}
                  </span>
                )}
                {displayReel.published_at && (
                  <span className="text-[10px] text-slate-400 tabular-nums">
                    {formatShortDate(displayReel.published_at)}
                  </span>
                )}
              </div>

              {displayReel.hook_text ? (
                <p className="mt-1 text-xs leading-snug text-slate-700">
                  „{displayReel.hook_text}“
                </p>
              ) : (
                <p className="mt-1 text-xs italic text-slate-400">Kein Hook-Text hinterlegt.</p>
              )}

              {displayReel.script_text && (
                <div className="mt-2">
                  <button
                    type="button"
                    onClick={() => setShowScript((prev) => !prev)}
                    className="text-[11px] font-semibold text-indigo-600"
                  >
                    {showScript ? 'Skript ausblenden ▲' : 'Skript anzeigen ▼'}
                  </button>
                  {showScript && (
                    <p className="mt-1.5 max-h-36 overflow-y-auto whitespace-pre-line rounded-xl bg-slate-50 px-2.5 py-2 text-[11px] leading-relaxed text-slate-600">
                      {displayReel.script_text}
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>
        </section>

        {/* Individual Retention Curve Chart */}
        <RetentionCurveChart
          series={selectedSeries}
          title={`Haltekurve · ${displayReel.piece_key}`}
          loading={selectedLoading}
        />

        {/* Per-Platform Detail Metrics */}
        <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Plattform-Vergleich
            </h3>
            <span className="text-[11px] text-slate-400 tabular-nums">
              {platformsDetail.length}{' '}
              {platformsDetail.length === 1 ? 'Plattform' : 'Plattformen'}
            </span>
          </div>

          {selectedLoading && platformsDetail.length === 0 ? (
            <div className="space-y-2">
              <div className="h-24 w-full animate-pulse rounded-xl bg-slate-100" />
              <div className="h-24 w-full animate-pulse rounded-xl bg-slate-100" />
            </div>
          ) : platformsDetail.length > 0 ? (
            <div className="space-y-2.5">
              {platformsDetail.map((detail) => (
                <PlatformDetailCard key={detail.platform} detail={detail} />
              ))}
            </div>
          ) : (
            <p className="py-3 text-xs text-slate-500">
              Keine Plattform-Detailkennzahlen für dieses Reel vorhanden.
            </p>
          )}
        </section>
      </div>
    );
  }

  // STAGE 1 + STAGE 2: Channel Cards + Searchable Reel List with 9:16 Mini-Thumbnails
  return (
    <div className="space-y-4">
      {/* Stage 1: Channel Cards */}
      <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            1. Kanal wählen
          </h2>
          {selectedBrand !== 'all' && (
            <button
              type="button"
              onClick={() => onSelectBrand('all')}
              className="text-[11px] font-semibold text-indigo-600"
            >
              Alle Kanäle
            </button>
          )}
        </div>

        {channelsLoading && channels.length === 0 ? (
          <div className="grid grid-cols-2 gap-2">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-[74px] animate-pulse rounded-xl bg-slate-100" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-2">
            {/* "Alle Kanäle" card */}
            <button
              type="button"
              onClick={() => onSelectBrand('all')}
              aria-pressed={selectedBrand === 'all'}
              className={`flex flex-col justify-between rounded-xl border px-2.5 py-2 text-left transition-colors ${
                selectedBrand === 'all'
                  ? 'border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600/20'
                  : 'border-slate-200 bg-slate-50/60 active:bg-slate-100'
              }`}
            >
              <div className="min-w-0">
                <div className="truncate text-xs font-bold text-slate-900">Alle Kanäle</div>
                <div className="truncate text-[10px] text-slate-500">
                  {channels.length} {channels.length === 1 ? 'Kanal' : 'Kanäle'}
                </div>
              </div>
              <div className="mt-2 flex items-baseline justify-between gap-1 text-[10px] tabular-nums">
                <span className="font-semibold text-slate-700">
                  {formatInt(totalSummary.totalReels)} Reels
                </span>
                <span className="text-slate-500">
                  {formatCompactCount(totalSummary.totalViews)} · Ø{' '}
                  {formatPctValue(totalSummary.avg3s)}
                </span>
              </div>
            </button>

            {channels.map((ch) => {
              const active = selectedBrand === ch.brand;
              return (
                <button
                  key={ch.brand}
                  type="button"
                  onClick={() => onSelectBrand(ch.brand)}
                  aria-pressed={active}
                  className={`flex flex-col justify-between rounded-xl border px-2.5 py-2 text-left transition-colors ${
                    active
                      ? 'border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600/20'
                      : 'border-slate-200 bg-white active:bg-slate-50'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-xs font-bold text-slate-900">
                        {ch.handle || ch.label}
                      </span>
                      {ch.curves_count > 0 && (
                        <span
                          className="shrink-0 rounded bg-emerald-50 px-1 py-0.5 text-[9px] font-semibold text-emerald-700 tabular-nums"
                          title={`${ch.curves_count} Haltekurven`}
                        >
                          {ch.curves_count}K
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 flex items-center gap-1">
                      <span className="truncate text-[10px] text-slate-500">{ch.label}</span>
                    </div>
                  </div>

                  <div className="mt-2 flex items-baseline justify-between gap-1 text-[10px] tabular-nums">
                    <span className="font-semibold text-slate-700">
                      {formatInt(ch.reels_count)} Reels
                    </span>
                    <span className="truncate text-slate-500">
                      {formatCompactCount(ch.total_views)} · 3s {formatPctValue(ch.avg_ret_3s_pct)}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* Stage 2: Reel List with 9:16 Mini-Thumbnails */}
      <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-baseline gap-1.5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              2. Reel wählen
            </h2>
            <span className="text-[11px] font-medium text-slate-400 tabular-nums">
              {filteredReels.length}
            </span>
          </div>

          <select
            aria-label="Reels sortieren"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortKey)}
            className="w-auto rounded-lg border border-slate-200 bg-slate-50 py-1 pl-2 pr-6 text-[11px] font-medium text-slate-700 focus:border-indigo-400 focus:outline-none"
          >
            <option value="views">Views ↓</option>
            <option value="ret_3s_pct">3s-Hold ↓</option>
            <option value="ret_50_pct">50%-Hold ↓</option>
            <option value="completion_rate">Completion ↓</option>
            <option value="published_at">Neueste ↓</option>
          </select>
        </div>

        {/* Compact Search Input */}
        <div className="mb-2.5">
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setShowAll(false);
            }}
            placeholder={
              activeChannel
                ? `In ${activeChannel.handle || activeChannel.label} suchen (ID, Hook)…`
                : 'Reel-ID, Hook oder Plattform suchen…'
            }
            className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-400 focus:bg-white focus:outline-none"
          />
        </div>

        {reelsLoading && reels.length === 0 ? (
          <div className="space-y-2">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="flex items-center gap-2.5 py-1.5">
                <div className="h-16 w-9 shrink-0 animate-pulse rounded bg-slate-200" />
                <div className="flex-1 space-y-1.5">
                  <div className="h-3.5 w-32 animate-pulse rounded bg-slate-200" />
                  <div className="h-3 w-48 animate-pulse rounded bg-slate-100" />
                </div>
              </div>
            ))}
          </div>
        ) : visibleReels.length === 0 ? (
          <p className="py-5 text-center text-xs text-slate-500">
            {search.trim()
              ? 'Kein Reel passt zur Suche.'
              : 'Keine Reels im gewählten Kanal & Zeitraum.'}
          </p>
        ) : (
          <>
            <div className="divide-y divide-slate-100">
              {visibleReels.map((row, idx) => {
                const platforms = getRowPlatforms(row);
                const rowKey = `${row.piece_key}-${row.platform || ''}-${idx}`;
                return (
                  <button
                    key={rowKey}
                    type="button"
                    onClick={() => onSelectReel(row.piece_key, row.brand)}
                    className="flex w-full items-center gap-2.5 py-2.5 text-left transition-colors first:pt-1 last:pb-0 active:bg-slate-50"
                  >
                    <MiniThumb
                      thumbUrl={row.thumb_url}
                      brand={row.brand}
                      platform={platforms[0]}
                      alt={row.piece_key}
                    />

                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-mono text-xs font-semibold text-slate-900">
                          {row.piece_key}
                        </span>
                        {row.published_at && (
                          <span className="shrink-0 text-[10px] text-slate-400 tabular-nums">
                            {formatShortDate(row.published_at)}
                          </span>
                        )}
                      </div>

                      {row.hook_text && (
                        <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-slate-600">
                          {row.hook_text}
                        </p>
                      )}

                      <div className="mt-1 flex flex-wrap items-center gap-1">
                        {platforms.map((p) => {
                          const meta = getPlatformMeta(p);
                          return (
                            <span
                              key={meta.short}
                              className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[9px] font-bold leading-none ${meta.badgeClass}`}
                            >
                              {meta.short}
                            </span>
                          );
                        })}
                        {row.has_curve && (
                          <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[9px] font-semibold leading-none text-emerald-700">
                            Kurve
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="shrink-0 text-right tabular-nums">
                      <div className="text-xs font-bold text-slate-900">
                        {formatCompactCount(row.views)}
                      </div>
                      <div className="text-[10px] text-slate-500">Views</div>
                      <div className="mt-1 text-[11px] font-semibold text-indigo-700">
                        {formatPctValue(row.ret_3s_pct)}
                      </div>
                      <div className="text-[9px] text-slate-400">3s-Hold</div>
                    </div>
                  </button>
                );
              })}
            </div>

            {filteredReels.length > 15 && (
              <button
                type="button"
                onClick={() => setShowAll((prev) => !prev)}
                className="mt-3 w-full rounded-xl border border-slate-200 bg-slate-50 py-2 text-xs font-semibold text-slate-700 active:bg-slate-100"
              >
                {showAll
                  ? 'Weniger anzeigen'
                  : `Alle ${filteredReels.length} Reels anzeigen`}
              </button>
            )}
          </>
        )}
      </section>
    </div>
  );
}
