import { api } from '../api';
import {
  DEFAULT_TTL_MS,
  fetchCached,
  getCached,
  invalidatePrefix,
  isFresh,
} from '../pages/mobile/mobileCache';
import type {
  CashPeriod,
  CashSummaryResponse,
  CockpitArea,
  CockpitGapsResponse,
  CockpitPeriod,
  CockpitQueryParams,
  CockpitResponse,
  CrmRevenueParams,
  FunnelsParams,
  GehirnResponse,
  GehirnTimelineCreatePayload,
  OutreachParams,
  RetentionChannelsResponse,
  RetentionParams,
  SeoParams,
} from '../types/cockpit';

const HUB_BASE = '/mobile/hub';

export interface FetchCockpitOptions {
  force?: boolean;
  ttlMs?: number;
}

function buildQuery(params: Record<string, string | undefined>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== '') {
      sp.set(key, val);
    }
  });
  const qs = sp.toString();
  return qs ? `?${qs}` : '';
}

export function cockpitPathForArea(area: CockpitArea, params: CockpitQueryParams = {}): string {
  const period: CockpitPeriod = params.period ?? '30d';
  switch (area) {
    case 'outreach':
      return `${HUB_BASE}/outreach${buildQuery({
        period,
        channel: params.channel ?? 'all',
      })}`;
    case 'seo':
      return `${HUB_BASE}/seo${buildQuery({
        period,
        domain: params.domain ?? 'all',
      })}`;
    case 'retention':
      return `${HUB_BASE}/retention${buildQuery({
        period,
        brand: params.brand ?? 'all',
        platform: params.platform ?? 'all',
        piece_key: params.piece_key || undefined,
      })}`;
    case 'crm_revenue':
      return `${HUB_BASE}/crm-revenue${buildQuery({
        period,
        segment: params.segment ?? 'all',
      })}`;
    case 'funnels':
      return `${HUB_BASE}/funnels${buildQuery({ period })}`;
  }
}

export const COCKPIT_GAPS_PATH = `${HUB_BASE}/gaps`;

function fetchWithCache<T>(path: string, opts: FetchCockpitOptions = {}): Promise<T> {
  return fetchCached(path, () => api.get(path), {
    force: opts.force ?? false,
    ttlMs: opts.ttlMs ?? DEFAULT_TTL_MS,
  }) as Promise<T>;
}

export function getCachedCockpitArea(
  area: CockpitArea,
  params: CockpitQueryParams = {}
): CockpitResponse | undefined {
  return getCached(cockpitPathForArea(area, params)) as CockpitResponse | undefined;
}

export function isCockpitAreaFresh(
  area: CockpitArea,
  params: CockpitQueryParams = {},
  ttlMs: number = DEFAULT_TTL_MS
): boolean {
  return isFresh(cockpitPathForArea(area, params), ttlMs);
}

export function invalidateCockpitCache(): void {
  invalidatePrefix(`${HUB_BASE}/outreach`);
  invalidatePrefix(`${HUB_BASE}/seo`);
  invalidatePrefix(`${HUB_BASE}/retention`);
  invalidatePrefix(`${HUB_BASE}/crm-revenue`);
  invalidatePrefix(`${HUB_BASE}/funnels`);
  invalidatePrefix(`${HUB_BASE}/cash-summary`);
  invalidatePrefix(`${HUB_BASE}/gehirn`);
  invalidatePrefix(COCKPIT_GAPS_PATH);
}

export function getOutreachCockpit(
  params: OutreachParams = {},
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return fetchWithCache<CockpitResponse>(cockpitPathForArea('outreach', params), opts);
}

export function getSeoCockpit(
  params: SeoParams = {},
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return fetchWithCache<CockpitResponse>(cockpitPathForArea('seo', params), opts);
}

export function retentionChannelsPath(period: CockpitPeriod = '30d'): string {
  return `${HUB_BASE}/retention/channels${buildQuery({ period })}`;
}

export function getCachedRetentionChannels(
  period: CockpitPeriod = '30d'
): RetentionChannelsResponse | undefined {
  return getCached(retentionChannelsPath(period)) as RetentionChannelsResponse | undefined;
}

export function isRetentionChannelsFresh(
  period: CockpitPeriod = '30d',
  ttlMs: number = DEFAULT_TTL_MS
): boolean {
  return isFresh(retentionChannelsPath(period), ttlMs);
}

export function fetchRetentionChannels(
  period: CockpitPeriod = '30d',
  opts?: FetchCockpitOptions
): Promise<RetentionChannelsResponse> {
  return fetchWithCache<RetentionChannelsResponse>(retentionChannelsPath(period), opts);
}

export function getRetentionCockpit(
  params: RetentionParams = {},
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return fetchWithCache<CockpitResponse>(cockpitPathForArea('retention', params), opts);
}

export function fetchRetentionCockpit(
  period: CockpitPeriod = '30d',
  brand: string = 'all',
  platform: string = 'all',
  piece_key?: string,
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return getRetentionCockpit({ period, brand, platform, piece_key }, opts);
}

export function getCrmRevenueCockpit(
  params: CrmRevenueParams = {},
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return fetchWithCache<CockpitResponse>(cockpitPathForArea('crm_revenue', params), opts);
}

export function getFunnelsCockpit(
  params: FunnelsParams = {},
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return fetchWithCache<CockpitResponse>(cockpitPathForArea('funnels', params), opts);
}

export function getCockpitArea(
  area: CockpitArea,
  params: CockpitQueryParams = {},
  opts?: FetchCockpitOptions
): Promise<CockpitResponse> {
  return fetchWithCache<CockpitResponse>(cockpitPathForArea(area, params), opts);
}

export function getCockpitGaps(opts?: FetchCockpitOptions): Promise<CockpitGapsResponse> {
  return fetchWithCache<CockpitGapsResponse>(COCKPIT_GAPS_PATH, opts);
}

export function cashSummaryPath(period: CashPeriod = '14d'): string {
  return `${HUB_BASE}/cash-summary${buildQuery({ period })}`;
}

export function getCachedCashSummary(period: CashPeriod = '14d'): CashSummaryResponse | undefined {
  return getCached(cashSummaryPath(period)) as CashSummaryResponse | undefined;
}

export function isCashSummaryFresh(period: CashPeriod = '14d', ttlMs: number = DEFAULT_TTL_MS): boolean {
  return isFresh(cashSummaryPath(period), ttlMs);
}

export function getCashSummary(
  period: CashPeriod = '14d',
  opts?: FetchCockpitOptions
): Promise<CashSummaryResponse> {
  return fetchWithCache<CashSummaryResponse>(cashSummaryPath(period), opts);
}

export function gehirnPath(params: { status?: string; typ?: string; q?: string } = {}): string {
  return `${HUB_BASE}/gehirn${buildQuery({
    status: params.status || 'all',
    typ: params.typ || 'all',
    q: params.q || undefined,
  })}`;
}

export function getCachedGehirn(
  params: { status?: string; typ?: string; q?: string } = {}
): GehirnResponse | undefined {
  return getCached(gehirnPath(params)) as GehirnResponse | undefined;
}

export function isGehirnFresh(
  params: { status?: string; typ?: string; q?: string } = {},
  ttlMs: number = DEFAULT_TTL_MS
): boolean {
  return isFresh(gehirnPath(params), ttlMs);
}

export function getGehirn(
  params: { status?: string; typ?: string; q?: string } = {},
  opts?: FetchCockpitOptions
): Promise<GehirnResponse> {
  return fetchWithCache<GehirnResponse>(gehirnPath(params), opts);
}

export async function addGehirnTimelineEntry(payload: GehirnTimelineCreatePayload) {
  const res = await api.post(`${HUB_BASE}/gehirn/timeline`, payload);
  invalidatePrefix(`${HUB_BASE}/gehirn`);
  return res;
}
