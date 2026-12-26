export type CockpitArea = 'outreach' | 'seo' | 'retention' | 'crm_revenue' | 'funnels';

export type CockpitPeriod = '7d' | '14d' | '30d' | '90d' | 'all';

export type CockpitKpiUnit = 'count' | 'eur' | 'pct' | 'pos' | 'sec';

export interface CockpitKpi {
  key: string;
  label: string;
  value: number | null;
  unit: CockpitKpiUnit;
  delta_pct?: number | null;
}

export interface CockpitFunnelStage {
  key: string;
  label: string;
  count: number | null;
  parent: string | null;
  rate_pct: number | null;
  missing_reason?: string | null;
}

export interface CockpitFunnel {
  title: string;
  stages: CockpitFunnelStage[];
}

export interface CockpitAlert {
  severity: 'warn' | 'error' | 'info';
  title: string;
  detail: string;
}

export interface CockpitGap {
  metric: string;
  reason: string;
  action: string;
  area?: string;
}

export interface CockpitResponse {
  area: CockpitArea;
  period: CockpitPeriod;
  updated_at: string;
  kpis: CockpitKpi[];
  funnel: CockpitFunnel;
  series: unknown[];
  breakdown: Record<string, unknown>[];
  alerts: CockpitAlert[];
  gaps: CockpitGap[];
  filters?: Record<string, string[]>;
}

export interface CockpitGapsResponse {
  updated_at?: string;
  gaps: CockpitGap[];
  alerts?: CockpitAlert[];
}

export interface OutreachParams {
  period?: CockpitPeriod;
  channel?: string;
}

export interface SeoParams {
  period?: CockpitPeriod;
  domain?: string;
}

export interface RetentionParams {
  period?: CockpitPeriod;
  brand?: string;
  platform?: string;
}

export interface CrmRevenueParams {
  period?: CockpitPeriod;
  segment?: string;
}

export interface FunnelsParams {
  period?: CockpitPeriod;
}

export interface CockpitQueryParams {
  period?: CockpitPeriod;
  channel?: string;
  domain?: string;
  brand?: string;
  platform?: string;
  segment?: string;
}
