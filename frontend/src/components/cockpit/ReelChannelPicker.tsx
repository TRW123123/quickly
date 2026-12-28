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
  comparedIds?: string[];
  onToggleCompare?: (row: RetentionBreakdownRow) => void;
}

type SortKey = 'views' | 'ret_3s_pct' | 'published_at' | 'ret_50_pct' | 'completion_rate';

const PLATFORM_META: Record<string, { short: string; label: string; dotColor: string }> = {
  ig: { short: 'IG', label: 'Instagram', dotColor: '#C026D3' },
  instagram: { short: 'IG', label: 'Instagram', dotColor: '#C026D3' },
  tt: { short: 'TT', label: 'TikTok', dotColor: '#06B6D4' },
  tiktok: { short: 'TT', label: 'TikTok', dotColor: '#06B6D4' },
  yt: { short: 'YT', label: 'YouTube', dotColor: '#DC2626' },
  youtube: { short: 'YT', label: 'YouTube', dotColor: '#DC2626' },
  fb: { short: 'FB', label: 'Facebook', dotColor: '#2563EB' },
  facebook: { short: 'FB', label: 'Facebook', dotColor: '#2563EB' },
};

const BRAND_MONOGRAMS: Record<string, { abbr: string; accent: string }> = {
  profilfoto: { abbr: 'PF', accent: '#4f46e5' },
  autohaus: { abbr: 'AH', accent: '#d97706' },
  kiauto: { abbr: 'KA', accent: '#059669' },
  kikarte: { abbr: 'KK', accent: '#0284c7' },
  seogeo: { abbr: 'SG', accent: '#7c3aed' },
  seo_geo: { abbr: 'SG', accent: '#7c3aed' },
};

function getPlatformMeta(platform: string) {
  const norm = (platform || '').toLowerCase().trim();
  return (
    PLATFORM_META[norm] ?? {
      short: (platform || '?').slice(0, 2).toUpperCase(),
      label: platform || 'Unbekannt',
      dotColor: '#64748b',
    }
  );
}

function dedupePlatforms(raw: string[] | undefined): string[] {
  if (!Array.isArray(raw)) return [];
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

function getRowPlatforms(row: RetentionBreakdownRow): string[] {
  const raw =
    Array.isArray(row.platforms) && row.platforms.length > 0
      ? row.platforms
      : row.platform
        ? [row.platform]
        : [];
  return dedupePlatforms(raw);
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
  const dimClass = size === 'md' ? 'w-11 h-[78px]' : 'w-10 h-[70px]';
  const brandNorm = (brand || '').toLowerCase().trim();
  const mono = BRAND_MONOGRAMS[brandNorm] ?? {
    abbr: platform ? getPlatformMeta(platform).short : (brand || 'RL').slice(0, 2).toUpperCase(),
    accent: '#64748b',
  };

  if (!thumbUrl || failed) {
    return (
      <div
        className={`${dimClass} relative flex shrink-0 flex-col items-center justify-center overflow-hidden rounded-lg border border-slate-200/80 bg-gradient-to-b from-slate-50 to-slate-100/90 text-slate-500`}
        aria-hidden="true"
      >
        <span
          className="mb-1 h-1.5 w-1.5 rounded-full"
          style={{ backgroundColor: mono.accent }}
        />
        <span className="text-[10.5px] font-bold leading-none tracking-tight text-slate-700">
          {mono.abbr}
        </span>
        {platform && (
          <span className="mt-1 text-[8px] font-semibold uppercase tracking-wider text-slate-400">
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
      className={`${dimClass} shrink-0 rounded-lg border border-slate-200/80 bg-slate-100 object-cover shadow-[0_1px_2px_rgba(15,23,42,0.06)]`}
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
    <div className="rounded-xl border border-slate-200/75 bg-slate-50/60 px-3.5 py-3">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-2 text-[13px] font-semibold text-slate-900">
          <span
            className="h-2 w-2 rounded-full"
            style={{ backgroundColor: meta.dotColor }}
            aria-hidden="true"
          />
          {meta.label}
        </span>
        <span className="text-[13px] font-bold text-slate-950 tabular-nums">
          {detail.views !== null && detail.views !== undefined
            ? `${formatInt(detail.views)} Views`
            : '—'}
        </span>
      </div>

      <div className="grid grid-cols-4 gap-1.5 text-center tabular-nums">
        <div className="rounded-lg border border-slate-200/60 bg-white px-1.5 py-2">
          <div className="text-[9.5px] font-medium uppercase tracking-wider text-slate-400">
            3s-Hold
          </div>
          <div className="mt-0.5 text-xs font-bold text-slate-950">
            {formatPctValue(detail.ret_3s_pct)}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200/60 bg-white px-1.5 py-2">
          <div className="text-[9.5px] font-medium uppercase tracking-wider text-slate-400">
            50%
          </div>
          <div className="mt-0.5 text-xs font-bold text-slate-950">
            {formatPctValue(detail.ret_50_pct)}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200/60 bg-white px-1.5 py-2">
          <div className="text-[9.5px] font-medium uppercase tracking-wider text-slate-400">
            Compl.
          </div>
          <div className="mt-0.5 text-xs font-bold text-slate-950">
            {formatPctValue(detail.completion_rate)}
          </div>
        </div>
        <div className="rounded-lg border border-slate-200/60 bg-white px-1.5 py-2">
          <div className="text-[9.5px] font-medium uppercase tracking-wider text-slate-400">
            Ø Zeit
          </div>
          <div className="mt-0.5 text-xs font-bold text-slate-950">
            {formatSecValue(detail.avg_watch_s)}
          </div>
        </div>
      </div>

      {engagementItems.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-x-3.5 gap-y-1 border-t border-slate-200/60 pt-2 text-[11px] text-slate-500 tabular-nums">
          {engagementItems.map((item) => (
            <span key={item.label}>
              {item.label}{' '}
              <strong className="font-semibold text-slate-800">{item.value}</strong>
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
  comparedIds = [],
  onToggleCompare,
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

  const fallbackRow = useMemo(
    () => reels.find((r) => r.piece_key === selectedPieceKey) ?? null,
    [reels, selectedPieceKey]
  );

  // STAGE 3: Single Reel Detail View
  if (selectedPieceKey) {
    const displayReel =
      selectedReel ??
      (fallbackRow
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
      <div className="space-y-4">
        {/* Selected Reel Header Card */}
        <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
          <button
            type="button"
            onClick={() => {
              setShowScript(false);
              onBackToChannel();
            }}
            className="mb-3.5 inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-slate-200/80 bg-slate-50/90 px-3 text-xs font-semibold text-slate-700 transition-colors active:bg-slate-100"
          >
            <svg
              viewBox="0 0 20 20"
              className="h-3.5 w-3.5 text-slate-500"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12.5 5 7.5 10l5 5" />
            </svg>
            <span>
              {activeChannel
                ? `Zurück zu ${activeChannel.handle || activeChannel.label}`
                : 'Zurück zur Übersicht'}
            </span>
          </button>

          <div className="flex items-start gap-3.5">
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
                <span className="truncate font-mono text-[13px] font-bold tracking-tight text-slate-950">
                  {displayReel.piece_key}
                </span>
                {reelChannel?.handle && (
                  <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10.5px] font-medium text-slate-600">
                    {reelChannel.handle}
                  </span>
                )}
              </div>

              {displayReel.published_at && (
                <div className="mt-0.5 text-[11px] text-slate-400 tabular-nums">
                  Veröffentlicht {formatShortDate(displayReel.published_at)}
                </div>
              )}

              {displayReel.hook_text ? (
                <p className="mt-2 rounded-xl bg-slate-50/90 px-3 py-2 text-xs leading-relaxed text-slate-700">
                  „{displayReel.hook_text}“
                </p>
              ) : (
                <p className="mt-2 text-xs text-slate-400">Kein Hook-Text hinterlegt.</p>
              )}

              {displayReel.script_text && (
                <div className="mt-2.5">
                  <button
                    type="button"
                    onClick={() => setShowScript((prev) => !prev)}
                    className="inline-flex min-h-[34px] items-center gap-1 text-xs font-semibold text-indigo-600 active:text-indigo-800"
                  >
                    <span>{showScript ? 'Skript ausblenden' : 'Skript anzeigen'}</span>
                    <svg
                      viewBox="0 0 20 20"
                      className={`h-3.5 w-3.5 transition-transform ${showScript ? 'rotate-180' : ''}`}
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="M5.5 7.5 10 12l4.5-4.5" />
                    </svg>
                  </button>
                  {showScript && (
                    <p className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-line rounded-xl border border-slate-200/70 bg-slate-50 px-3 py-2.5 text-[11.5px] leading-relaxed text-slate-600">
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
        <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
              Plattform-Vergleich
            </h3>
            <span className="text-[11px] font-medium text-slate-400 tabular-nums">
              {platformsDetail.length}{' '}
              {platformsDetail.length === 1 ? 'Plattform' : 'Plattformen'}
            </span>
          </div>

          {selectedLoading && platformsDetail.length === 0 ? (
            <div className="space-y-2.5">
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
            <p className="py-4 text-center text-xs text-slate-400">
              Keine Plattform-Detailkennzahlen für dieses Reel vorhanden.
            </p>
          )}
        </section>
      </div>
    );
  }

  // STAGE 1 + STAGE 2: Compact Horizontal Channel Strip + Reel List with 9:16 Mini-Thumbnails
  return (
    <div className="space-y-3.5">
      {/* Stage 1: Compact Horizontal Channel Strip (~68px tall cards) */}
      <section className="rounded-2xl border border-slate-200/75 bg-white py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
        <div className="mb-2 flex items-center justify-between gap-2 px-3.5">
          <div className="flex items-center gap-1.5">
            <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
              Kanäle
            </h2>
            <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500 tabular-nums">
              {channels.length}
            </span>
          </div>
          {selectedBrand !== 'all' && (
            <button
              type="button"
              onClick={() => onSelectBrand('all')}
              className="text-xs font-semibold text-indigo-600 active:text-indigo-800"
            >
              Alle anzeigen
            </button>
          )}
        </div>

        {channelsLoading && channels.length === 0 ? (
          <div className="no-scrollbar flex gap-2 overflow-x-auto px-3.5">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-[68px] w-[156px] shrink-0 animate-pulse rounded-xl bg-slate-100" />
            ))}
          </div>
        ) : (
          <div className="relative">
            <div className="no-scrollbar flex gap-2 overflow-x-auto px-3.5 pr-8">
              {/* "Alle Kanäle" compact card */}
              <button
                type="button"
                onClick={() => onSelectBrand('all')}
                aria-pressed={selectedBrand === 'all'}
                className={`flex h-[68px] w-[148px] shrink-0 flex-col justify-between rounded-xl border px-3 py-2 text-left transition-all ${
                  selectedBrand === 'all'
                    ? 'border-indigo-500/80 bg-indigo-50/55 shadow-[0_0_0_1px_rgba(79,70,229,0.18)]'
                    : 'border-slate-200/80 bg-slate-50/50 active:bg-slate-100/80'
                }`}
              >
                <div className="flex min-w-0 items-center justify-between gap-1.5">
                  <span className="min-w-0 flex-1 truncate text-[12.5px] font-semibold tracking-tight text-slate-900">
                    Alle Kanäle
                  </span>
                  <span className="shrink-0 text-[10px] font-semibold text-indigo-600 tabular-nums">
                    {formatPctValue(totalSummary.avg3s)}
                  </span>
                </div>
                <div className="flex items-baseline justify-between gap-1 text-[11px] tabular-nums">
                  <span className="font-semibold text-slate-700">
                    {formatInt(totalSummary.totalReels)} Reels
                  </span>
                  <span className="truncate text-slate-500">
                    {formatCompactCount(totalSummary.totalViews)}
                  </span>
                </div>
              </button>

              {channels.map((ch) => {
                const active = selectedBrand === ch.brand;
                const chPlatforms = dedupePlatforms(ch.platforms);
                return (
                  <button
                    key={ch.brand}
                    type="button"
                    onClick={() => onSelectBrand(ch.brand)}
                    aria-pressed={active}
                    className={`flex h-[68px] w-[168px] shrink-0 flex-col justify-between rounded-xl border px-3 py-2 text-left transition-all ${
                      active
                        ? 'border-indigo-500/80 bg-indigo-50/55 shadow-[0_0_0_1px_rgba(79,70,229,0.18)]'
                        : 'border-slate-200/80 bg-white active:bg-slate-50'
                    }`}
                  >
                    <div className="flex min-w-0 items-center justify-between gap-1.5">
                      <span className="min-w-0 flex-1 truncate text-[12.5px] font-semibold tracking-tight text-slate-900">
                        {ch.handle || ch.label}
                      </span>
                      {chPlatforms.length > 0 && (
                        <span className="flex shrink-0 items-center gap-1" aria-hidden="true">
                          {chPlatforms.map((p) => {
                            const meta = getPlatformMeta(p);
                            return (
                              <span
                                key={meta.short}
                                className="h-1.5 w-1.5 rounded-full"
                                style={{ backgroundColor: meta.dotColor }}
                                title={meta.label}
                              />
                            );
                          })}
                        </span>
                      )}
                    </div>

                    <div className="flex items-baseline justify-between gap-1.5 text-[11px] tabular-nums">
                      <span className="shrink-0 font-semibold text-slate-700">
                        {formatInt(ch.reels_count)} Reels
                      </span>
                      <span className="min-w-0 truncate text-slate-500">
                        {formatCompactCount(ch.total_views)}
                        {ch.avg_ret_3s_pct !== null && ch.avg_ret_3s_pct !== undefined
                          ? ` · ${formatPctValue(ch.avg_ret_3s_pct)}`
                          : ''}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
            <div
              className="pointer-events-none absolute inset-y-0 right-0 w-7 bg-gradient-to-l from-white via-white/85 to-transparent"
              aria-hidden="true"
            />
          </div>
        )}
      </section>

      {/* Stage 2: Reel List with 9:16 Mini-Thumbnails */}
      <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-baseline gap-2">
            <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
              Reels
            </h2>
            <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-slate-500 tabular-nums">
              {filteredReels.length}
            </span>
          </div>

          <select
            aria-label="Reels sortieren"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as SortKey)}
            className="min-h-[36px] w-auto rounded-xl border border-slate-200/80 bg-slate-50/90 py-1 pl-2.5 pr-7 text-xs font-medium text-slate-700 focus:border-indigo-400 focus:bg-white focus:outline-none"
          >
            <option value="views">Views ↓</option>
            <option value="ret_3s_pct">3s-Hold ↓</option>
            <option value="ret_50_pct">50%-Hold ↓</option>
            <option value="completion_rate">Completion ↓</option>
            <option value="published_at">Neueste ↓</option>
          </select>
        </div>

        {/* Refined Search Input */}
        <div className="relative mb-3">
          <svg
            viewBox="0 0 20 20"
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <circle cx="9" cy="9" r="5.5" />
            <path d="m13.5 13.5 3 3" />
          </svg>
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setShowAll(false);
            }}
            placeholder={
              activeChannel
                ? `In ${activeChannel.handle || activeChannel.label} suchen…`
                : 'Reel-ID, Hook oder Plattform suchen…'
            }
            className="min-h-[40px] w-full rounded-xl border border-slate-200/80 bg-slate-50/80 py-2 pl-9 pr-3 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-400 focus:bg-white focus:outline-none"
          />
        </div>

        {reelsLoading && reels.length === 0 ? (
          <div className="space-y-3">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="flex items-center gap-3 py-1">
                <div className="h-[70px] w-10 shrink-0 animate-pulse rounded-lg bg-slate-100" />
                <div className="flex-1 space-y-2">
                  <div className="h-3.5 w-32 animate-pulse rounded bg-slate-200/80" />
                  <div className="h-3 w-48 animate-pulse rounded bg-slate-100" />
                </div>
              </div>
            ))}
          </div>
        ) : visibleReels.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-400">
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
                const compareId = `${row.piece_key}:${row.platform || platforms[0] || 'all'}`;
                const isCompared = comparedIds.includes(compareId);
                const canCompare =
                  Boolean(onToggleCompare) &&
                  Boolean(row.has_curve) &&
                  Array.isArray(row.curve_20) &&
                  row.curve_20.length > 0;
                const ret3s = formatPctValue(row.ret_3s_pct);
                return (
                  <div
                    key={rowKey}
                    className="flex min-h-[76px] w-full items-center gap-2 py-2.5 first:pt-1 last:pb-0"
                  >
                    <button
                      type="button"
                      onClick={() => onSelectReel(row.piece_key, row.brand)}
                      className="flex min-w-0 flex-1 items-center gap-3 rounded-xl py-0.5 text-left transition-colors active:bg-slate-50/90"
                    >
                      <MiniThumb
                        thumbUrl={row.thumb_url}
                        brand={row.brand}
                        platform={platforms[0]}
                        alt={row.piece_key}
                      />

                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-mono text-[12.5px] font-semibold tracking-tight text-slate-900">
                            {row.piece_key}
                          </span>
                          {row.published_at && (
                            <span className="shrink-0 text-[10.5px] text-slate-400 tabular-nums">
                              {formatShortDate(row.published_at)}
                            </span>
                          )}
                        </div>

                        {row.hook_text && (
                          <p className="mt-1 line-clamp-2 text-[12px] leading-snug text-slate-600">
                            {row.hook_text}
                          </p>
                        )}

                        <div className="mt-1.5 flex flex-wrap items-center gap-2">
                          {platforms.map((p) => {
                            const meta = getPlatformMeta(p);
                            return (
                              <span
                                key={meta.short}
                                className="inline-flex items-center gap-1 text-[10.5px] font-medium text-slate-500"
                              >
                                <span
                                  className="h-1.5 w-1.5 rounded-full"
                                  style={{ backgroundColor: meta.dotColor }}
                                  aria-hidden="true"
                                />
                                <span>{meta.short}</span>
                              </span>
                            );
                          })}
                          {row.has_curve && (
                            <span className="inline-flex items-center gap-1 text-[10.5px] font-medium text-emerald-700">
                              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
                              Kurve
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex shrink-0 flex-col items-end justify-center gap-1.5 text-right tabular-nums">
                        <div>
                          <div className="text-[13.5px] font-bold leading-none text-slate-950">
                            {formatCompactCount(row.views)}
                          </div>
                          <div className="mt-0.5 text-[10px] text-slate-400">Views</div>
                        </div>
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10.5px] font-semibold leading-none ${
                            ret3s !== '—'
                              ? 'border-indigo-200/70 bg-indigo-50/80 text-indigo-700'
                              : 'border-slate-200/70 bg-slate-50 text-slate-400'
                          }`}
                        >
                          3s {ret3s}
                        </span>
                      </div>
                    </button>

                    {canCompare && onToggleCompare && (
                      <button
                        type="button"
                        onClick={() => onToggleCompare(row)}
                        aria-pressed={isCompared}
                        title={
                          isCompared
                            ? 'Aus Haltekurven-Vergleich entfernen'
                            : 'Kurve im Chart oben übereinanderlegen'
                        }
                        className={`flex h-9 shrink-0 items-center justify-center rounded-xl border px-2 text-[10.5px] font-semibold transition-colors ${
                          isCompared
                            ? 'border-indigo-500 bg-indigo-600 text-white shadow-sm'
                            : 'border-slate-200/80 bg-slate-50 text-slate-600 active:bg-slate-100'
                        }`}
                      >
                        {isCompared ? '✓ Chart' : '+ Kurve'}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>

            {filteredReels.length > 15 && (
              <button
                type="button"
                onClick={() => setShowAll((prev) => !prev)}
                className="mt-3.5 min-h-[44px] w-full rounded-xl border border-slate-200/80 bg-slate-50/80 py-2.5 text-xs font-semibold text-slate-700 transition-colors active:bg-slate-100"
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
