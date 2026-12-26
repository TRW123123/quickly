import { useMemo, useState } from 'react';
import { formatEur, formatInt } from '../../pages/mobile/mobileFormat';

export interface DrilldownColumn {
  key: string;
  label: string;
  format?: 'text' | 'count' | 'eur' | 'pct' | 'pos' | 'sec';
}

interface DrilldownTableProps {
  rows: Record<string, unknown>[];
  title?: string;
  columns?: DrilldownColumn[];
  loading?: boolean;
  emptyMessage?: string;
  initialLimit?: number;
}

const KNOWN_LABELS: Record<string, string> = {
  name: 'Name',
  label: 'Bezeichnung',
  title: 'Titel',
  campaign: 'Kampagne',
  channel: 'Kanal',
  domain: 'Domain',
  site: 'Website',
  brand: 'Marke',
  platform: 'Plattform',
  segment: 'Segment',
  reel: 'Reel',
  reel_id: 'Reel',
  piece_key: 'Reel',
  sent: 'Gesendet',
  delivered: 'Zugestellt',
  bounced: 'Bounced',
  dms: 'DMs',
  replies: 'Antworten',
  replied: 'Antworten',
  reply_rate: 'Antwort-%',
  reply_rate_pct: 'Antwort-%',
  positive: 'Positiv',
  warm: 'Warm',
  warm_hot: 'Warm/Hot',
  crm_converted: 'CRM',
  deals: 'Deals',
  deals_count: 'Deals',
  deals_eur: 'Deals €',
  angebote_count: 'Angebote',
  angebote_eur: 'Angebote €',
  paid_count: 'Bezahlt',
  paid_eur: 'Umsatz',
  due_followups: 'Follow-ups',
  won: 'Gewonnen',
  clicks: 'Klicks',
  clicks_delta_pct: 'Δ Klicks',
  impressions: 'Impr.',
  ctr: 'CTR',
  ctr_pct: 'CTR',
  position: 'Ø Pos.',
  avg_position: 'Ø Pos.',
  citations: 'GEO-Zitate',
  geo_citations: 'GEO-Zitate',
  pages_built: 'Seiten',
  trend: 'Trend',
  views: 'Views',
  watch_pct: 'Watch-%',
  hook_3s: '3s-Hook',
  hook_3s_pct: '3s-Hook',
  ret_3s_pct: '3s-Hold',
  ret_50_pct: '50%-Hold',
  completion_rate: 'Completion',
  skip_rate: 'Skip-%',
  avg_watch_sec: 'Ø Dauer',
  avg_watch_s: 'Ø Dauer',
  utm_clicks: 'UTM-Klicks',
  hook_type: 'Hook-Typ',
  published_at: 'Datum',
  has_curve: 'Kurve',
  visits: 'Besuche',
  signups: 'Signups',
  uploaders_corrected: 'Uploader',
  generations: 'Gen.',
  other_utm: 'Sonst. UTM',
  total: 'Gesamt',
  kind: 'Typ',
  revenue: 'Umsatz',
  revenue_eur: 'Umsatz',
  umsatz: 'Umsatz',
  value_eur: 'Wert',
  buyers: 'Käufer',
  orders: 'Bestell.',
  contacts: 'Kontakte',
  leads: 'Leads',
  rate_pct: 'Quote',
  conversion_pct: 'CVR',
  cvr_pct: 'CVR',
  status: 'Status',
};

const PRIMARY_KEY_PRIORITY = [
  'label',
  'name',
  'title',
  'piece_key',
  'campaign',
  'domain',
  'site',
  'channel',
  'brand',
  'segment',
  'reel',
  'reel_id',
  'platform',
];

function inferFormat(key: string): DrilldownColumn['format'] {
  const k = key.toLowerCase();
  if (k.includes('eur') || k.includes('revenue') || k.includes('umsatz') || k.includes('price')) {
    return 'eur';
  }
  if (k.includes('pct') || k.includes('rate') || k === 'ctr' || k.includes('cvr')) {
    return 'pct';
  }
  if (k === 'position' || k === 'avg_position' || k.endsWith('_pos')) {
    return 'pos';
  }
  if (k.endsWith('_sec') || k.endsWith('_s') || k.includes('duration_s')) {
    return 'sec';
  }
  return 'count';
}

function humanizeKey(key: string): string {
  if (KNOWN_LABELS[key]) return KNOWN_LABELS[key];
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatCell(value: unknown, format: DrilldownColumn['format']): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Ja' : 'Nein';
  if (typeof value === 'string') {
    const asNum = Number(value);
    if (format === 'text' || !Number.isFinite(asNum) || value.trim() === '') {
      return value;
    }
    return formatCell(asNum, format);
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '—';
    switch (format) {
      case 'eur':
        return formatEur(value);
      case 'pct':
        return value > 0 && value < 10
          ? `${value.toFixed(1).replace('.', ',')} %`
          : `${Math.round(value)} %`;
      case 'pos':
        return `#${value.toFixed(1).replace('.', ',')}`;
      case 'sec':
        return `${value.toFixed(1).replace('.', ',')} s`;
      case 'count':
      default:
        return formatInt(value);
    }
  }
  return String(value);
}

function inferColumns(rows: Record<string, unknown>[]): DrilldownColumn[] {
  const keysSet = new Set<string>();
  rows.slice(0, 15).forEach((row) => {
    Object.entries(row).forEach(([k, v]) => {
      if (k.startsWith('_') || k === 'id' || k === 'campaign_id' || k === 'url') return;
      if (v !== null && typeof v === 'object') return;
      keysSet.add(k);
    });
  });

  const keys = Array.from(keysSet);
  if (keys.length === 0) return [];

  const primary =
    PRIMARY_KEY_PRIORITY.find((k) => keysSet.has(k)) ??
    keys.find((k) => typeof rows[0]?.[k] === 'string') ??
    keys[0];

  const ordered = [primary, ...keys.filter((k) => k !== primary)];
  return ordered.map((key, idx) => {
    const sample = rows.find((r) => r[key] !== null && r[key] !== undefined)?.[key];
    const isText = idx === 0 || typeof sample === 'string';
    return {
      key,
      label: humanizeKey(key),
      format: isText ? 'text' : inferFormat(key),
    };
  });
}

export default function DrilldownTable({
  rows,
  title = 'Details',
  columns,
  loading = false,
  emptyMessage = 'Keine Einträge im gewählten Zeitraum.',
  initialLimit = 12,
}: DrilldownTableProps) {
  const resolvedColumns = useMemo(
    () => (columns && columns.length > 0 ? columns : inferColumns(rows ?? [])),
    [columns, rows]
  );

  const defaultSortKey = useMemo(() => {
    const firstNumeric = resolvedColumns.find((c, idx) => idx > 0 && c.format !== 'text');
    return firstNumeric?.key ?? resolvedColumns[0]?.key ?? '';
  }, [resolvedColumns]);

  const [sortKey, setSortKey] = useState<string>('');
  const [sortDir, setSortDir] = useState<'desc' | 'asc'>('desc');
  const [expandedRow, setExpandedRow] = useState<number | null>(null);
  const [showAll, setShowAll] = useState(false);

  const effectiveSortKey =
    sortKey && resolvedColumns.some((c) => c.key === sortKey) ? sortKey : defaultSortKey;

  const sortedRows = useMemo(() => {
    if (!Array.isArray(rows) || rows.length === 0) return [];
    if (!effectiveSortKey) return rows;
    return [...rows].sort((a, b) => {
      const av = a[effectiveSortKey];
      const bv = b[effectiveSortKey];
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      const an = Number(av);
      const bn = Number(bv);
      if (Number.isFinite(an) && Number.isFinite(bn)) {
        return sortDir === 'desc' ? bn - an : an - bn;
      }
      const cmp = String(av).localeCompare(String(bv), 'de');
      return sortDir === 'desc' ? -cmp : cmp;
    });
  }, [rows, effectiveSortKey, sortDir]);

  const visibleRows = showAll ? sortedRows : sortedRows.slice(0, initialLimit);

  const handleSort = (key: string) => {
    if (effectiveSortKey === key) {
      setSortDir((prev) => (prev === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortKey(key);
      setSortDir('desc');
    }
  };

  if (loading && (!rows || rows.length === 0)) {
    return (
      <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
        <div className="mb-3 h-3.5 w-32 animate-pulse rounded bg-slate-200" />
        <div className="space-y-2.5">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-14 w-full animate-pulse rounded-xl bg-slate-100" />
          ))}
        </div>
      </section>
    );
  }

  const primaryCol = resolvedColumns[0];
  const metricCols = resolvedColumns.slice(1);
  const highlightCol =
    metricCols.find((c) => c.key === effectiveSortKey) ?? metricCols[0] ?? null;
  const secondaryCols = metricCols.filter((c) => c.key !== highlightCol?.key);

  return (
    <section className="rounded-2xl border border-slate-200/75 bg-white px-4 py-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-400">
            {title}
          </h2>
          {sortedRows.length > 0 && (
            <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-slate-500 tabular-nums">
              {sortedRows.length}
            </span>
          )}
        </div>

        {/* Sort selector for mobile (fits cleanly inside 375px) */}
        {metricCols.length > 0 && sortedRows.length > 1 && (
          <div className="flex items-center gap-1.5">
            <label className="sr-only" htmlFor="drilldown-sort">
              Sortieren nach
            </label>
            <select
              id="drilldown-sort"
              value={effectiveSortKey}
              onChange={(e) => {
                setSortKey(e.target.value);
                setSortDir('desc');
              }}
              className="min-h-[36px] w-auto max-w-[144px] rounded-xl border border-slate-200/80 bg-slate-50/90 py-1 pl-2.5 pr-7 text-xs font-medium text-slate-700 focus:border-indigo-400 focus:bg-white focus:outline-none"
            >
              {resolvedColumns.map((col) => (
                <option key={col.key} value={col.key}>
                  {col.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))}
              aria-label={sortDir === 'desc' ? 'Absteigend sortiert' : 'Aufsteigend sortiert'}
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/80 bg-slate-50/90 text-xs font-semibold text-slate-600 transition-colors active:bg-slate-200/70"
            >
              {sortDir === 'desc' ? '↓' : '↑'}
            </button>
          </div>
        )}
      </div>

      {sortedRows.length === 0 || !primaryCol ? (
        <p className="py-5 text-center text-sm text-slate-400">{emptyMessage}</p>
      ) : (
        <>
          {/* Mobile card list (< sm): zero horizontal overflow on 375px */}
          <div className="divide-y divide-slate-100 sm:hidden">
            {visibleRows.map((row, idx) => {
              const isExpanded = expandedRow === idx;
              const inlineMetrics = secondaryCols.slice(0, 3);
              const extraMetrics = secondaryCols.slice(3);

              return (
                <div key={idx} className="py-3 first:pt-1 last:pb-0">
                  <button
                    type="button"
                    onClick={() =>
                      extraMetrics.length > 0
                        ? setExpandedRow((cur) => (cur === idx ? null : idx))
                        : undefined
                    }
                    className={`block min-h-[44px] w-full text-left ${
                      extraMetrics.length > 0 ? 'cursor-pointer' : 'cursor-default'
                    }`}
                    aria-expanded={extraMetrics.length > 0 ? isExpanded : undefined}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <span className="min-w-0 break-words text-[13.5px] font-semibold leading-snug text-slate-900">
                        {formatCell(row[primaryCol.key], primaryCol.format)}
                      </span>
                      {highlightCol && (
                        <div className="shrink-0 text-right tabular-nums">
                          <div className="text-[14px] font-bold leading-tight text-slate-950">
                            {formatCell(row[highlightCol.key], highlightCol.format)}
                          </div>
                          <div className="text-[9.5px] font-medium text-slate-400">
                            {highlightCol.label}
                          </div>
                        </div>
                      )}
                    </div>

                    {inlineMetrics.length > 0 && (
                      <div className="mt-2 flex flex-wrap items-center gap-x-3.5 gap-y-1 text-[11.5px] text-slate-500 tabular-nums">
                        {inlineMetrics.map((col) => (
                          <span key={col.key} className="inline-flex items-baseline gap-1">
                            <span className="text-slate-400">{col.label}</span>
                            <strong className="font-semibold text-slate-700">
                              {formatCell(row[col.key], col.format)}
                            </strong>
                          </span>
                        ))}
                        {extraMetrics.length > 0 && (
                          <span className="ml-auto inline-flex items-center gap-0.5 text-[11px] font-semibold text-indigo-600">
                            <span>{isExpanded ? 'Weniger' : `+${extraMetrics.length}`}</span>
                            <svg
                              viewBox="0 0 20 20"
                              className={`h-3.5 w-3.5 transition-transform ${isExpanded ? 'rotate-180' : ''}`}
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                              aria-hidden="true"
                            >
                              <path d="M5.5 7.5 10 12l4.5-4.5" />
                            </svg>
                          </span>
                        )}
                      </div>
                    )}
                  </button>

                  {isExpanded && extraMetrics.length > 0 && (
                    <div className="mt-2.5 grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-xl border border-slate-200/60 bg-slate-50/80 px-3 py-2.5 text-[11.5px] tabular-nums">
                      {extraMetrics.map((col) => (
                        <div key={col.key} className="flex items-baseline justify-between gap-2">
                          <span className="truncate text-slate-500">{col.label}</span>
                          <span className="shrink-0 text-right font-semibold text-slate-900">
                            {formatCell(row[col.key], col.format)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Wider screens (>= sm): compact sortable table */}
          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full text-xs tabular-nums">
              <thead>
                <tr className="border-b border-slate-100 text-[11px] font-medium text-slate-400">
                  {resolvedColumns.slice(0, 6).map((col, idx) => (
                    <th
                      key={col.key}
                      className={`pb-2.5 font-medium ${
                        idx === 0 ? 'pr-3 text-left' : 'px-2 text-right'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => handleSort(col.key)}
                        className="inline-flex items-center gap-0.5 hover:text-slate-700"
                      >
                        <span>{col.label}</span>
                        {effectiveSortKey === col.key && (
                          <span className="text-indigo-600">{sortDir === 'desc' ? '↓' : '↑'}</span>
                        )}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {visibleRows.map((row, idx) => (
                  <tr key={idx} className="transition-colors hover:bg-slate-50/70">
                    {resolvedColumns.slice(0, 6).map((col, cIdx) => {
                      const isSorted = col.key === effectiveSortKey && cIdx > 0;
                      return (
                        <td
                          key={col.key}
                          className={`py-2.5 ${
                            cIdx === 0
                              ? 'max-w-[240px] break-words pr-3 font-medium leading-snug text-slate-900'
                              : isSorted
                                ? 'px-2 text-right font-semibold text-slate-950'
                                : 'px-2 text-right text-slate-600'
                          }`}
                        >
                          {formatCell(row[col.key], col.format)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {sortedRows.length > initialLimit && (
            <button
              type="button"
              onClick={() => setShowAll((prev) => !prev)}
              className="mt-3.5 min-h-[44px] w-full rounded-xl border border-slate-200/80 bg-slate-50/80 py-2.5 text-xs font-semibold text-slate-700 transition-colors active:bg-slate-100"
            >
              {showAll ? 'Weniger anzeigen' : `Alle ${sortedRows.length} Einträge anzeigen`}
            </button>
          )}
        </>
      )}
    </section>
  );
}
