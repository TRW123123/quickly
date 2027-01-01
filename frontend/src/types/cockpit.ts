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

export interface RetentionChannel {
  brand: string;
  label: string;
  handle: string;
  reels_count: number;
  curves_count: number;
  total_views: number;
  avg_ret_3s_pct: number | null;
  platforms: string[];
}

export interface RetentionChannelsResponse {
  period: string;
  channels: RetentionChannel[];
}

export interface RetentionReelPlatformDetail {
  platform: string;
  views: number | null;
  likes?: number | null;
  comments?: number | null;
  shares?: number | null;
  saves?: number | null;
  avg_watch_s?: number | null;
  ret_3s_pct?: number | null;
  ret_50_pct?: number | null;
  completion_rate?: number | null;
  utm_clicks?: number | null;
}

export interface RetentionSelectedReel {
  piece_key: string;
  brand: string;
  thumb_url?: string | null;
  hook_text?: string | null;
  script_text?: string | null;
  published_at?: string | null;
  platforms_detail: RetentionReelPlatformDetail[];
}

export interface RetentionPlatformSummary {
  platform: string;
  views: number;
  reels_count: number;
  curves_count: number;
  ret_3s_pct: number | null;
  ret_50_pct: number | null;
  completion_rate: number | null;
  avg_watch_s: number | null;
}

export interface RetentionChannelSummary {
  brand: string;
  label: string;
  handle: string;
  views: number;
  reels_count: number;
  curves_count: number;
  ret_3s_pct: number | null;
  ret_50_pct: number | null;
  completion_rate: number | null;
  avg_watch_s: number | null;
  platforms: string[];
}

export interface RetentionBreakdownRow {
  piece_key: string;
  brand?: string;
  platform?: string;
  platforms?: string[];
  views?: number | null;
  ret_3s_pct?: number | null;
  ret_50_pct?: number | null;
  completion_rate?: number | null;
  avg_watch_s?: number | null;
  published_at?: string | null;
  hook_text?: string | null;
  thumb_url?: string | null;
  has_curve?: boolean;
  curve_20?: number[] | null;
  [key: string]: unknown;
}

export interface CockpitResponse {
  area: CockpitArea;
  period: CockpitPeriod;
  updated_at: string;
  kpis: CockpitKpi[];
  funnel: CockpitFunnel;
  series: unknown[];
  all_series?: unknown[];
  platform_summary?: RetentionPlatformSummary[];
  channel_series?: unknown[];
  channel_summary?: RetentionChannelSummary[];
  breakdown: Record<string, unknown>[];
  alerts: CockpitAlert[];
  gaps: CockpitGap[];
  filters?: Record<string, string[]>;
  selected_reel?: RetentionSelectedReel | null;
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
  piece_key?: string;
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
  piece_key?: string;
  segment?: string;
}

export type CashPeriod = 'yesterday' | '7d' | '14d' | '30d' | '90d' | 'all';

export interface CashSummaryMetric {
  key: string;
  label: string;
  value: number;
  unit: 'eur' | 'count';
  sublabel?: string;
}

export interface CashSpurAmpel {
  id: string;
  label: string;
  tone: 'green' | 'amber' | 'red';
  summary: string;
  target: string;
}

export interface CashSummaryResponse {
  area: 'cash_summary';
  period: CashPeriod;
  date_from: string;
  date_to: string;
  updated_at: string;
  metrics: CashSummaryMetric[];
  spuren: CashSpurAmpel[];
  meta?: {
    zombie_deals_excluded?: number;
    pf_orders_connected?: boolean;
    pf_orders_rows?: number;
  };
  gaps: CockpitGap[];
}

export type GehirnStatus =
  | 'AKTIV'
  | 'WARTET_AUF_SAFAK'
  | 'IN_MESSUNG'
  | 'GESPERRT'
  | 'BEERDIGT';

export type GehirnTimelineTyp =
  | 'SWARM'
  | 'MD'
  | 'STRATEGIE'
  | 'AUDIT'
  | 'DECISION'
  | 'RELEASE'
  | 'MILESTONE'
  | 'BLOCKER';

export interface GehirnDataAnchor {
  typ: string;
  label: string;
  pfad_oder_url: string;
  umfang?: string;
}

export interface GehirnTimelineEntry {
  id?: number | null;
  datum: string;
  typ: GehirnTimelineTyp;
  titel: string;
  zusammenfassung: string;
  quelle: string;
  author_modell?: string;
}

export interface GehirnProjekt {
  id: string;
  nr: number;
  name: string;
  kategorie: string;
  status: GehirnStatus;
  kurzstand: string;
  naechster_schritt?: string;
  owner_modell: string;
  daten_anker: GehirnDataAnchor[];
  timeline: GehirnTimelineEntry[];
}

export interface GehirnSignalItem {
  id: string;
  datei: string;
  titel: string;
  datum: string;
  zeit?: string;
  absender: string;
  typ: string;
  status: string;
  projekt_id?: string | null;
  quelle?: string;
  auszug: string;
  inhalt: string;
  html_url?: string | null;
}

export interface GehirnGithubSyncMeta {
  enabled: boolean;
  live: boolean;
  repo: string;
  branch: string;
  fetched_at?: string | null;
}

export interface GehirnLiveSchalter {
  bau_stopp: boolean;
  bau_stopp_bis?: string | null;
  guard_modus: string;
  s21_an: string[];
  s21_an_hinweis?: string | null;
  s21_s9_gesperrt: string[];
  cloud_fabriken: string;
  updated_at?: string | null;
}

export interface GehirnResponse {
  area: 'gehirn';
  updated_at: string;
  source: string;
  github_sync?: GehirnGithubSyncMeta;
  prinzip: string;
  live_schalter: GehirnLiveSchalter;
  counts: {
    total: number;
    filtered: number;
    anchors_total: number;
    timeline_total: number;
    eingang_total?: number;
    eingang_offen?: number;
    by_status: Record<string, number>;
    by_typ: Record<string, number>;
  };
  facets: {
    statuses: GehirnStatus[];
    typen: GehirnTimelineTyp[];
    kategorien: string[];
  };
  projekte: GehirnProjekt[];
  eingang?: GehirnSignalItem[];
}

export interface GehirnTimelineCreatePayload {
  projekt_id: string;
  datum?: string;
  typ: GehirnTimelineTyp;
  titel: string;
  zusammenfassung?: string;
  quelle?: string;
  author_modell?: string;
}
