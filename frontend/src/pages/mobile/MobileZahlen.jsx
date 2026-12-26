import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../../api';
import {
  cockpitPathForArea,
  fetchRetentionChannels,
  getCachedCockpitArea,
  getCachedRetentionChannels,
  getCockpitArea,
  getCockpitGaps,
  isCockpitAreaFresh,
  isRetentionChannelsFresh,
} from '../../api/cockpit';
import {
  DrilldownTable,
  GapBanner,
  KpiStrip,
  ReelChannelPicker,
  RetentionCurveChart,
  VisualFunnelCard,
} from '../../components/cockpit';
import { MobileHeader } from './MobileShell';
import KikarteFunnelSvg from './KikarteFunnelSvg';
import { formatEur, formatInt, formatShortDate } from './mobileFormat';
import { MOBILE_CACHE_KEYS, fetchCached, getCached, isFresh } from './mobileCache';

const AREAS = [
  { id: 'outreach', label: 'Outreach', breakdownTitle: 'Kanäle & Kampagnen' },
  { id: 'seo', label: 'SEO', breakdownTitle: 'Domains & Sichtbarkeit' },
  { id: 'retention', label: 'Retention', breakdownTitle: 'Reels & Haltewerte' },
  { id: 'funnels', label: 'Funnels', breakdownTitle: 'Funnel-Aufschlüsselung' },
  { id: 'crm_revenue', label: 'CRM & Umsatz', breakdownTitle: 'Segmente & Umsatz' },
];

const VALID_AREAS = new Set(AREAS.map((a) => a.id));

const PERIODS = [
  { id: '7d', short: '7T', label: 'Letzte 7 Tage' },
  { id: '14d', short: '14T', label: 'Letzte 14 Tage' },
  { id: '30d', short: '30T', label: 'Letzte 30 Tage' },
  { id: '90d', short: '90T', label: 'Letzte 90 Tage' },
  { id: 'all', short: 'Alle', label: 'Gesamt' },
];

const DEFAULT_OUTREACH_CHANNELS = [
  { id: 'all', label: 'Alle Kanäle' },
  { id: 'quickly', label: 'Quickly Mail' },
  { id: 'insta_autohaus', label: 'IG Autohaus' },
  { id: 'insta_kiauto', label: 'IG KI-Auto' },
  { id: 'li_pratik', label: 'LI Pratik' },
  { id: 'li_meltem', label: 'LI Meltem' },
  { id: 'seo_geo_dm', label: 'SEO/GEO DM' },
];

const DEFAULT_RETENTION_PLATFORMS = [
  { id: 'all', label: 'Alle Plattformen' },
  { id: 'instagram', label: 'Instagram' },
  { id: 'tiktok', label: 'TikTok' },
  { id: 'youtube', label: 'YouTube' },
  { id: 'facebook', label: 'Facebook' },
];

const DEFAULT_CRM_SEGMENTS = [
  { id: 'all', label: 'Alle Segmente' },
];

function formatUpdatedAt(iso) {
  if (!iso) return '';
  try {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return '';
    return dt.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function mergeFilterOptions(baseOptions, dynamicValues) {
  const seen = new Set(baseOptions.map((o) => o.id));
  const merged = [...baseOptions];
  (dynamicValues || []).forEach((val) => {
    const str = typeof val === 'string' ? val.trim() : '';
    if (!str || seen.has(str)) return;
    seen.add(str);
    merged.push({ id: str, label: str });
  });
  return merged;
}

function extractValuesFromBreakdown(rows, keys) {
  if (!Array.isArray(rows)) return [];
  const out = [];
  rows.forEach((row) => {
    if (!row || typeof row !== 'object') return;
    for (const key of keys) {
      if (typeof row[key] === 'string' && row[key].trim()) {
        out.push(row[key].trim());
        break;
      }
    }
  });
  return out;
}

function FilterPillRow({ label, options, value, onChange }) {
  if (!options || options.length <= 1) return null;
  return (
    <div
      className="no-scrollbar flex items-center gap-1.5 overflow-x-auto px-4 pb-2.5"
      role="group"
      aria-label={label}
    >
      {options.map((opt) => {
        const active = value === opt.id;
        return (
          <button
            key={opt.id}
            type="button"
            onClick={() => onChange(opt.id)}
            aria-pressed={active}
            className={`min-h-[32px] shrink-0 rounded-full border px-3 text-xs font-medium transition-colors ${
              active
                ? 'border-indigo-600 bg-indigo-50 text-indigo-700'
                : 'border-slate-200 bg-white text-slate-600 active:bg-slate-100'
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Optional collapsible live detail block inside the Funnels tab that preserves
 * the existing `/mobile/hub/numbers` conical KI-Karte SVG funnel & UTM summary.
 */
function LegacyLiveNumbersDetail({ period }) {
  const legacyPeriod = period === '90d' ? '30d' : period;
  const cacheKey = MOBILE_CACHE_KEYS.numbers(legacyPeriod);
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(() => getCached(cacheKey) ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    const cached = getCached(cacheKey);
    if (cached !== undefined) {
      setData(cached);
      if (isFresh(cacheKey)) return;
    }
    let cancelled = false;
    setLoading(true);
    setError('');
    fetchCached(cacheKey, () => api.get(cacheKey))
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((e) => {
        if (!cancelled) setError(e.message || 'Live-Detail nicht erreichbar');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, cacheKey]);

  const kikarte = data?.kikarte || { available: false, steps: [], roles: null, total_views: 0 };
  const revenue = data?.revenue || { available: false, total_eur: 0, paying_customers: 0 };
  const appDownloads = Array.isArray(data?.app_downloads) ? data.app_downloads : [];
  const dateFrom = data?.date_from || '';
  const dateTo = data?.date_to || '';

  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            KI-Karte SVG-Trichter &amp; Live-Detail
          </h2>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Konischer Trichter inkl. Rollen-Split &amp; Profilfoto-Umsatz
          </p>
        </div>
        <span className="shrink-0 rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-600">
          {open ? 'Zuklappen ▲' : 'Öffnen ▼'}
        </span>
      </button>

      {open && (
        <div className="mt-3.5 space-y-4 border-t border-slate-100 pt-3.5">
          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          {loading && !data ? (
            <div className="h-40 w-full animate-pulse rounded-xl bg-slate-100" />
          ) : kikarte.available ? (
            <div>
              <div className="mb-2 flex items-center justify-between text-[11px] text-slate-400 tabular-nums">
                <span>
                  {Number(kikarte.total_views) > 0
                    ? `${formatInt(kikarte.total_views)} Reel-Views`
                    : 'KI-Karte Kohorte'}
                </span>
                {dateFrom && dateTo && (
                  <span>
                    {formatShortDate(dateFrom)} – {formatShortDate(dateTo)}
                  </span>
                )}
              </div>
              <KikarteFunnelSvg steps={kikarte.steps} roles={kikarte.roles} />
            </div>
          ) : (
            <p className="text-xs text-slate-500">KI-Karte Live-Trichter aktuell nicht erreichbar.</p>
          )}

          {revenue.available && (
            <div className="grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 text-xs tabular-nums">
              <div className="rounded-xl bg-slate-50 px-3 py-2">
                <div className="text-[11px] text-slate-500">Profilfoto-KI Umsatz</div>
                <div className="mt-0.5 text-base font-bold text-slate-900">
                  {formatEur(revenue.total_eur)}
                </div>
              </div>
              <div className="rounded-xl bg-slate-50 px-3 py-2">
                <div className="text-[11px] text-slate-500">Zahlende Kunden</div>
                <div className="mt-0.5 text-base font-bold text-slate-900">
                  {formatInt(revenue.paying_customers)}
                </div>
              </div>
            </div>
          )}

          {appDownloads.length > 0 && (
            <div className="border-t border-slate-100 pt-3">
              <h3 className="text-xs font-semibold text-slate-900">iPhone-Downloads</h3>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Neue Downloads · Apple-Stand {appDownloads[0].as_of.slice(8)}.{appDownloads[0].as_of.slice(5, 7)}.
              </p>
              <table className="mt-2 w-full text-xs tabular-nums">
                <thead>
                  <tr className="text-[11px] text-slate-400">
                    <th className="pb-1 text-left font-medium">App</th>
                    <th className="pb-1 text-right font-medium">Letzter Tag</th>
                    <th className="pb-1 text-right font-medium">30 Tage</th>
                    <th className="pb-1 text-right font-medium">Gesamt</th>
                  </tr>
                </thead>
                <tbody>
                  {appDownloads.map((a) => (
                    <tr key={a.app} className="border-t border-slate-100">
                      <td className="py-1.5 pr-2 text-slate-700">{a.app}</td>
                      <td className="py-1.5 text-right text-slate-500">{formatInt(a.last_day)}</td>
                      <td className="py-1.5 text-right font-bold text-slate-900">{formatInt(a.days_30)}</td>
                      <td className="py-1.5 text-right text-slate-500">{formatInt(a.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default function MobileZahlen() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialArea = VALID_AREAS.has(searchParams.get('area') || '')
    ? searchParams.get('area')
    : 'outreach';

  const [area, setArea] = useState(initialArea);
  const [period, setPeriod] = useState('30d');
  const [channel, setChannel] = useState('all');
  const [domain, setDomain] = useState('all');
  const [brand, setBrand] = useState('all');
  const [platform, setPlatform] = useState('all');
  const [pieceKey, setPieceKey] = useState('');
  const [segment, setSegment] = useState('all');

  const queryParams = useMemo(() => {
    switch (area) {
      case 'outreach':
        return { period, channel };
      case 'seo':
        return { period, domain };
      case 'retention':
        return pieceKey ? { period, brand, platform, piece_key: pieceKey } : { period, brand, platform };
      case 'crm_revenue':
        return { period, segment };
      case 'funnels':
      default:
        return { period };
    }
  }, [area, period, channel, domain, brand, platform, pieceKey, segment]);

  const requestKey = cockpitPathForArea(area, queryParams);
  const [data, setData] = useState(() => getCachedCockpitArea(area, queryParams) ?? null);
  const [loading, setLoading] = useState(() => getCachedCockpitArea(area, queryParams) === undefined);
  const [error, setError] = useState('');

  // Retention channels list (Stage 1) + cached breakdown rows for smooth back navigation
  const [retentionChannels, setRetentionChannels] = useState(
    () => getCachedRetentionChannels(period)?.channels ?? []
  );
  const [retentionChannelsLoading, setRetentionChannelsLoading] = useState(false);
  const [cachedRetentionReels, setCachedRetentionReels] = useState([]);

  // Optional system-wide gaps loader
  const [globalGaps, setGlobalGaps] = useState(null);
  const [globalGapsLoading, setGlobalGapsLoading] = useState(false);
  const [globalGapsError, setGlobalGapsError] = useState('');

  const activeKeyRef = useRef(requestKey);
  activeKeyRef.current = requestKey;

  const handleSelectArea = (nextArea) => {
    setArea(nextArea);
    if (nextArea !== 'retention') {
      setPieceKey('');
    }
    setSearchParams({ area: nextArea }, { replace: true });
  };

  const handleSelectRetentionBrand = (nextBrand) => {
    setBrand(nextBrand);
    setPieceKey('');
  };

  const loadRetentionChannels = useCallback(
    async ({ force = false } = {}) => {
      const cached = getCachedRetentionChannels(period);
      if (cached !== undefined) {
        setRetentionChannels(Array.isArray(cached.channels) ? cached.channels : []);
        if (!force && isRetentionChannelsFresh(period)) {
          setRetentionChannelsLoading(false);
          return;
        }
      }
      setRetentionChannelsLoading(true);
      try {
        const res = await fetchRetentionChannels(period, { force });
        setRetentionChannels(Array.isArray(res?.channels) ? res.channels : []);
      } catch {
        // Channel overview failure shouldn't block the retention cockpit itself
      } finally {
        setRetentionChannelsLoading(false);
      }
    },
    [period]
  );

  useEffect(() => {
    if (area === 'retention') {
      loadRetentionChannels({ force: false });
    }
  }, [area, loadRetentionChannels]);

  useEffect(() => {
    if (area === 'retention' && !pieceKey && Array.isArray(data?.breakdown)) {
      setCachedRetentionReels(data.breakdown);
    }
  }, [area, pieceKey, data]);

  const loadArea = useCallback(
    async ({ force = false } = {}) => {
      const key = cockpitPathForArea(area, queryParams);
      const cached = getCachedCockpitArea(area, queryParams);
      if (cached !== undefined) {
        setData(cached);
        if (!force && isCockpitAreaFresh(area, queryParams)) {
          setLoading(false);
          setError('');
          return;
        }
      } else {
        setData(null);
      }

      setLoading(true);
      setError('');
      try {
        const res = await getCockpitArea(area, queryParams, { force });
        if (activeKeyRef.current === key) {
          setData(res);
        }
      } catch (e) {
        if (activeKeyRef.current === key) {
          setError(e?.message || 'Cockpit-Daten konnten nicht geladen werden.');
        }
      } finally {
        if (activeKeyRef.current === key) {
          setLoading(false);
        }
      }
    },
    [area, queryParams]
  );

  useEffect(() => {
    loadArea({ force: false });
  }, [loadArea]);

  const loadGlobalGaps = useCallback(async (force = false) => {
    setGlobalGapsLoading(true);
    setGlobalGapsError('');
    try {
      const res = await getCockpitGaps({ force });
      setGlobalGaps(res);
    } catch (e) {
      setGlobalGapsError(e?.message || 'System-Lücken konnten nicht geladen werden.');
    } finally {
      setGlobalGapsLoading(false);
    }
  }, []);

  const areaMeta = AREAS.find((a) => a.id === area) || AREAS[0];
  const periodMeta = PERIODS.find((p) => p.id === period) || PERIODS[2];
  const updatedTime = formatUpdatedAt(data?.updated_at);

  const channelOptions = useMemo(() => {
    const dyn = [
      ...(data?.filters?.channel || []),
      ...extractValuesFromBreakdown(data?.breakdown, ['channel']),
    ];
    return mergeFilterOptions(DEFAULT_OUTREACH_CHANNELS, dyn);
  }, [data]);

  const domainOptions = useMemo(() => {
    const dyn = [
      ...(data?.filters?.domain || []),
      ...extractValuesFromBreakdown(data?.breakdown, ['domain', 'site']),
    ];
    return mergeFilterOptions([{ id: 'all', label: 'Alle Domains' }], dyn);
  }, [data]);

  const segmentOptions = useMemo(() => {
    const dyn = [
      ...(data?.filters?.segment || []),
      ...extractValuesFromBreakdown(data?.breakdown, ['segment']),
    ];
    return mergeFilterOptions(DEFAULT_CRM_SEGMENTS, dyn);
  }, [data]);

  const errorAlerts = useMemo(() => {
    if (!error) return [];
    return [
      {
        severity: 'error',
        title: `${areaMeta.label}-Endpunkt nicht erreichbar`,
        detail: error,
      },
    ];
  }, [error, areaMeta.label]);

  const combinedAlerts = useMemo(
    () => [...errorAlerts, ...(Array.isArray(data?.alerts) ? data.alerts : [])],
    [errorAlerts, data]
  );

  const areaGaps = Array.isArray(data?.gaps) ? data.gaps : [];

  return (
    <div className="pb-6">
      <MobileHeader
        title="Cockpit"
        subtitle={
          updatedTime
            ? `${areaMeta.label} · ${periodMeta.label} · Stand ${updatedTime}`
            : `${areaMeta.label} · ${periodMeta.label}`
        }
        onRefresh={() => {
          loadArea({ force: true });
          if (area === 'retention') {
            loadRetentionChannels({ force: true });
          }
        }}
        refreshing={loading}
      >
        {/* 5 Bereichs-Pills */}
        <div
          className="no-scrollbar flex items-center gap-1.5 overflow-x-auto px-4 pb-2.5"
          role="tablist"
          aria-label="Cockpit-Bereich wählen"
        >
          {AREAS.map((a) => {
            const active = area === a.id;
            return (
              <button
                key={a.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => handleSelectArea(a.id)}
                className={`min-h-[36px] shrink-0 rounded-full px-3.5 text-xs font-semibold transition-colors ${
                  active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-600 active:bg-slate-200'
                }`}
              >
                {a.label}
              </button>
            );
          })}
        </div>

        {/* Zeitraum-Pills: 7T | 14T | 30T | 90T | Alle */}
        <div
          className="flex items-center gap-1 px-4 pb-2.5"
          role="group"
          aria-label="Zeitraum wählen"
        >
          {PERIODS.map((p) => {
            const active = period === p.id;
            return (
              <button
                key={p.id}
                type="button"
                aria-pressed={active}
                onClick={() => setPeriod(p.id)}
                className={`min-h-[34px] flex-1 rounded-full px-2 text-xs font-medium transition-colors ${
                  active
                    ? 'bg-slate-900 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-600 active:bg-slate-200'
                }`}
              >
                {p.short}
              </button>
            );
          })}
        </div>

        {/* Bereichsspezifische Filter-Pills */}
        {area === 'outreach' && (
          <FilterPillRow
            label="Kanal filtern"
            options={channelOptions}
            value={channel}
            onChange={setChannel}
          />
        )}
        {area === 'seo' && (
          <FilterPillRow
            label="Domain filtern"
            options={domainOptions}
            value={domain}
            onChange={setDomain}
          />
        )}
        {area === 'retention' && (
          <FilterPillRow
            label="Plattform filtern"
            options={DEFAULT_RETENTION_PLATFORMS}
            value={platform}
            onChange={setPlatform}
          />
        )}
        {area === 'crm_revenue' && (
          <FilterPillRow
            label="Segment filtern"
            options={segmentOptions}
            value={segment}
            onChange={setSegment}
          />
        )}
      </MobileHeader>

      <div className="mx-auto max-w-xl space-y-4 px-4 pt-4">
        {/* Ehrlicher Fehlerzustand + Retry */}
        {error && !data && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-rose-200 bg-rose-50 px-3.5 py-3 text-xs text-rose-900">
            <span className="min-w-0 flex-1">{error}</span>
            <button
              type="button"
              onClick={() => loadArea({ force: true })}
              className="shrink-0 rounded-full bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white active:bg-rose-700"
            >
              Erneut laden
            </button>
          </div>
        )}

        {/* Retention: 2-stufige Kanal → Reel Auswahl + Einzel-Reel-Ansicht */}
        {area === 'retention' && (
          <ReelChannelPicker
            channels={retentionChannels}
            channelsLoading={retentionChannelsLoading}
            selectedBrand={brand}
            onSelectBrand={handleSelectRetentionBrand}
            reels={
              pieceKey
                ? cachedRetentionReels
                : Array.isArray(data?.breakdown)
                  ? data.breakdown
                  : cachedRetentionReels
            }
            reelsLoading={loading && !data}
            selectedPieceKey={pieceKey}
            selectedReel={data?.selected_reel ?? null}
            selectedSeries={Array.isArray(data?.series) ? data.series : []}
            selectedLoading={loading}
            onSelectReel={(nextKey) => setPieceKey(nextKey)}
            onBackToChannel={() => setPieceKey('')}
          />
        )}

        {/* KPI-Leiste (bei Einzel-Reel-Inspektion im Retention-Tab ausgeblendet) */}
        {!(area === 'retention' && pieceKey) && (
          <KpiStrip kpis={data?.kpis || []} loading={loading && !data} />
        )}

        {/* Visueller Trichter im ki.karte-Muster */}
        {!(area === 'retention' && pieceKey) && (
          <VisualFunnelCard
            funnel={data?.funnel}
            periodLabel={periodMeta.short}
            loading={loading && !data}
            emptyMessage={
              error
                ? 'Trichter nicht verfügbar, solange der Endpunkt nicht antwortet.'
                : 'Keine Trichter-Stufen im gewählten Zeitraum.'
            }
          />
        )}

        {/* Aggregierte Retention-Haltekurven (wenn kein Einzel-Reel gewählt) */}
        {area === 'retention' && !pieceKey && (
          <RetentionCurveChart
            series={Array.isArray(data?.series) ? data.series : []}
            loading={loading && !data}
          />
        )}

        {/* Sortierbare Drilldown-Tabelle / Kartenliste (in Retention ersetzt durch ReelChannelPicker Stufe 2) */}
        {area !== 'retention' && (
          <DrilldownTable
            rows={Array.isArray(data?.breakdown) ? data.breakdown : []}
            title={areaMeta.breakdownTitle}
            loading={loading && !data}
            emptyMessage={
              error
                ? 'Detaildaten konnten nicht geladen werden.'
                : 'Keine Einträge im gewählten Zeitraum.'
            }
          />
        )}

        {/* Bestehender KI-Karte SVG-Trichter als aufklappbares Live-Detail im Funnels-Tab */}
        {area === 'funnels' && <LegacyLiveNumbersDetail period={period} />}

        {/* Bereichsspezifische Datenlücken & Alerts */}
        <GapBanner alerts={combinedAlerts} gaps={areaGaps} />

        {/* Systemweite Datenlücken (/api/mobile/hub/gaps) auf Abruf */}
        <section className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="text-xs font-semibold text-slate-700">Systemweite Datenlücken</div>
              <div className="text-[11px] text-slate-400">
                Alle offenen Lücken über alle 5 Bereiche
              </div>
            </div>
            <button
              type="button"
              onClick={() => loadGlobalGaps(Boolean(globalGaps))}
              disabled={globalGapsLoading}
              className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 active:bg-slate-100 disabled:opacity-50"
            >
              {globalGapsLoading
                ? 'Lädt …'
                : globalGaps
                  ? 'Aktualisieren'
                  : 'Alle Lücken prüfen'}
            </button>
          </div>

          {globalGapsError && (
            <p className="mt-2 text-xs text-rose-700">{globalGapsError}</p>
          )}

          {globalGaps && (
            <div className="mt-3">
              {Array.isArray(globalGaps.gaps) && globalGaps.gaps.length > 0 ? (
                <GapBanner
                  title="Alle System-Lücken"
                  alerts={globalGaps.alerts || []}
                  gaps={globalGaps.gaps}
                  defaultOpen
                />
              ) : (
                <p className="rounded-xl bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
                  Keine offenen Datenlücken gemeldet.
                </p>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
