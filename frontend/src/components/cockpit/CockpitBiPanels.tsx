import { useMemo, useState } from 'react';
import {
  BiDonutChart,
  BiRankedBarChart,
  BiScatterQuadrant,
  BiStackedSourceBar,
  BiTimeSeriesChart,
  GscPerformanceChart,
  ReelTimelineChart,
  type BiDonutSlice,
  type BiRankedBarItem,
  type BiScatterPoint,
  type BiStackedSourceRow,
} from './bi';
import { getBrandColor, PLATFORM_COLORS } from './RetentionCurveChart';
import type {
  CockpitResponse,
  RetentionBreakdownRow,
  RetentionChannelSummary,
  RetentionPlatformSummary,
} from '../../types/cockpit';

const CHANNEL_LABELS: Record<string, { label: string; color: string }> = {
  quickly: { label: 'Quickly Mail', color: '#2563EB' },
  insta_autohaus: { label: 'IG Autohaus', color: '#D97706' },
  insta_kiauto: { label: 'IG KI-Auto', color: '#059669' },
  ki_karte_dm: { label: 'IG ki.karte', color: '#0284C7' },
  initiativ: { label: 'Initiativ Mail', color: '#7C3AED' },
  li_pratik: { label: 'LI Pratik', color: '#0891B2' },
  li_meltem: { label: 'LI Meltem', color: '#C026D3' },
  seo_geo_dm: { label: 'SEO/GEO DM', color: '#0D9488' },
};

const UTM_SOURCE_SEGMENTS = [
  { key: 'instagram', label: 'Instagram', color: '#C026D3' },
  { key: 'youtube', label: 'YouTube', color: '#DC2626' },
  { key: 'tiktok', label: 'TikTok', color: '#06B6D4' },
  { key: 'facebook', label: 'Facebook', color: '#2563EB' },
  { key: 'other_utm', label: 'Sonstige', color: '#94A3B8' },
];

/* ── 1. CASH BI PANELS ──────────────────────────────────────────────────────── */

export function CashBiPanels({
  crmData,
  loading,
  onJumpToCrmSegment,
}: {
  crmData: CockpitResponse | null;
  loading: boolean;
  onJumpToCrmSegment?: (seg: string) => void;
}) {
  const series = useMemo(
    () => (Array.isArray(crmData?.series) ? (crmData.series as Record<string, unknown>[]) : []),
    [crmData?.series]
  );

  const segmentSlices: BiDonutSlice[] = useMemo(() => {
    const rows = Array.isArray(crmData?.breakdown) ? crmData.breakdown : [];
    return rows
      .map((r) => ({
        key: String(r.segment || 'unbekannt'),
        label: String(r.segment || 'Unbekannt'),
        value: Number(r.paid_eur || 0) + Number(r.deals_eur || 0) + Number(r.angebote_eur || 0),
      }))
      .filter((s) => s.value > 0);
  }, [crmData?.breakdown]);

  return (
    <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
      <BiTimeSeriesChart
        title="Cash & Angebote im Zeitverlauf"
        subtitle="Bezahlter Umsatz vs. gesendete Angebote (30T)"
        data={series}
        allowCumulative
        leftAxisUnit="eur"
        rightAxisUnit="eur"
        loading={loading}
        series={[
          { key: 'paid_eur', label: 'Bezahlt €', color: '#059669', type: 'bar', unit: 'eur', yAxisId: 'left' },
          { key: 'angebote_eur', label: 'Angebote €', color: '#4F46E5', type: 'line', unit: 'eur', yAxisId: 'right' },
        ]}
      />

      <BiDonutChart
        title="Umsatz- & Pipeline-Mix"
        subtitle="Bezahlt + Deals + Angebote je Segment (Antippen → CRM)"
        slices={segmentSlices}
        unit="eur"
        centerLabel="Pipeline"
        loading={loading}
        onSelect={onJumpToCrmSegment ? (seg) => { if (seg !== 'all') onJumpToCrmSegment(seg); } : undefined}
      />
    </div>
  );
}

/* ── 2. OUTREACH BI PANELS ──────────────────────────────────────────────────── */

export function OutreachBiPanels({
  data,
  loading,
  selectedChannel,
  period,
  onSelectChannel,
  onSwitchPeriodAll,
}: {
  data: CockpitResponse | null;
  loading: boolean;
  selectedChannel: string;
  period: string;
  onSelectChannel: (ch: string) => void;
  onSwitchPeriodAll?: () => void;
}) {
  const [barMetric, setBarMetric] = useState<'sent' | 'reply_rate' | 'replied'>('sent');

  const series = useMemo(
    () => (Array.isArray(data?.series) ? (data.series as Record<string, unknown>[]) : []),
    [data?.series]
  );

  const breakdown = useMemo(
    () => (Array.isArray(data?.breakdown) ? data.breakdown : []),
    [data?.breakdown]
  );

  const channelSlices: BiDonutSlice[] = useMemo(() => {
    const byCh = new Map<string, number>();
    breakdown.forEach((row) => {
      const ch = String(row.channel || 'sonstige');
      byCh.set(ch, (byCh.get(ch) || 0) + Number(row.sent || 0));
    });
    return Array.from(byCh.entries()).map(([key, value]) => ({
      key,
      label: CHANNEL_LABELS[key]?.label || key,
      color: CHANNEL_LABELS[key]?.color,
      value,
    }));
  }, [breakdown]);

  const campaignBars: BiRankedBarItem[] = useMemo(() => {
    return breakdown.map((row, idx) => {
      const ch = String(row.channel || 'sonstige');
      const camp = String(row.campaign || row.label || `Kampagne ${idx + 1}`);
      const sent = Number(row.sent || 0);
      const replied = Number(row.replied || 0);
      const rate = Number(row.reply_rate_pct ?? (sent > 0 ? (replied / sent) * 100 : 0));
      const val = barMetric === 'reply_rate' ? rate : barMetric === 'replied' ? replied : sent;
      return {
        key: `${ch}:${camp}`,
        label: camp === 'weekly_sheet' || camp === 'local_smb_daily' || camp === 'default'
          ? (CHANNEL_LABELS[ch]?.label || ch)
          : `${CHANNEL_LABELS[ch]?.label || ch} · ${camp}`,
        value: val,
        secondaryLabel:
          barMetric === 'reply_rate'
            ? `${sent} ges.`
            : rate > 0
              ? `${rate.toFixed(1).replace('.', ',')} %`
              : undefined,
        color: CHANNEL_LABELS[ch]?.color,
      };
    });
  }, [breakdown, barMetric]);

  const isEmptyForPeriod = !loading && selectedChannel !== 'all' && period !== 'all' && breakdown.length === 0;

  return (
    <div className="space-y-3.5">
      {isEmptyForPeriod && onSwitchPeriodAll && (
        <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-2xl border border-amber-200/90 bg-amber-50/80 px-4 py-3 text-xs text-amber-950">
          <div className="min-w-0 flex-1">
            <strong className="font-semibold">
              {CHANNEL_LABELS[selectedChannel]?.label || selectedChannel}: 0 Einträge im Zeitraum {period.toUpperCase()}
            </strong>
            <p className="mt-0.5 text-[11px] text-amber-800/90">
              In diesem Zeitfenster wurden keine Kalt-Nachrichten geloggt (historische Zahlen liegen im Gesamtzeitraum).
            </p>
          </div>
          <button
            type="button"
            onClick={onSwitchPeriodAll}
            className="min-h-[34px] shrink-0 rounded-xl bg-amber-600 px-3 text-[11.5px] font-semibold text-white active:bg-amber-700"
          >
            Alle anzeigen
          </button>
        </div>
      )}

      <BiTimeSeriesChart
        title="Outreach-Volumen & Antworten"
        subtitle="Täglicher Versand (Balken) vs. Antworten & Bounces (Linien)"
        data={series}
        allowCumulative
        leftAxisUnit="count"
        rightAxisUnit="count"
        loading={loading}
        series={[
          { key: 'sent', label: 'Gesendet', color: '#2563EB', type: 'bar', unit: 'count', yAxisId: 'left' },
          { key: 'replied', label: 'Antworten', color: '#059669', type: 'line', unit: 'count', yAxisId: 'right' },
          { key: 'bounced', label: 'Bounces', color: '#DC2626', type: 'line', unit: 'count', yAxisId: 'right', dashed: true },
        ]}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiRankedBarChart
          title="Kanäle & Kampagnen"
          subtitle="Sortiert nach Volumen, Antworten oder Antwortquote"
          items={campaignBars}
          unit={barMetric === 'reply_rate' ? 'pct' : 'count'}
          loading={loading}
          tabs={[
            { id: 'sent', label: 'Gesendet' },
            { id: 'replied', label: 'Antworten' },
            { id: 'reply_rate', label: 'Quote %' },
          ]}
          activeTab={barMetric}
          onTabChange={(id) => setBarMetric(id as 'sent' | 'reply_rate' | 'replied')}
        />

        <BiDonutChart
          title="Versand nach Kanal"
          subtitle="Antippen zum Cross-Filtern auf einen Kanal"
          slices={channelSlices}
          unit="count"
          centerLabel="Gesendet"
          selectedKey={selectedChannel}
          onSelect={onSelectChannel}
          loading={loading}
        />
      </div>
    </div>
  );
}

/* ── 3. SEO BI PANELS (Authentic Google Search Console Style) ───────────────── */

export function SeoBiPanels({
  data,
  loading,
  selectedDomain,
  onSelectDomain,
}: {
  data: CockpitResponse | null;
  loading: boolean;
  selectedDomain: string;
  onSelectDomain: (d: string) => void;
}) {
  const [barMetric, setBarMetric] = useState<'clicks' | 'geo_citations' | 'impressions'>('clicks');

  const series = useMemo(
    () => (Array.isArray(data?.series) ? (data.series as Record<string, unknown>[]) : []),
    [data?.series]
  );

  const breakdown = useMemo(
    () => (Array.isArray(data?.breakdown) ? data.breakdown : []),
    [data?.breakdown]
  );

  const domainBars: BiRankedBarItem[] = useMemo(() => {
    return breakdown.map((row) => {
      const dom = String(row.domain || row.site || 'unbekannt');
      const val = Number(row[barMetric] || 0);
      const pos = row.avg_position !== null && row.avg_position !== undefined ? Number(row.avg_position) : null;
      const ctr = row.ctr_pct !== null && row.ctr_pct !== undefined ? Number(row.ctr_pct) : null;
      return {
        key: dom,
        label: dom,
        value: val,
        secondaryLabel:
          pos !== null && Number.isFinite(pos)
            ? `#${pos.toFixed(1).replace('.', ',')}`
            : ctr !== null && Number.isFinite(ctr)
              ? `${ctr.toFixed(1).replace('.', ',')}%`
              : undefined,
      };
    });
  }, [breakdown, barMetric]);

  const domainSlices: BiDonutSlice[] = useMemo(
    () =>
      breakdown.map((row) => ({
        key: String(row.domain || row.site || 'unbekannt'),
        label: String(row.domain || row.site || 'unbekannt'),
        value: Number(row[barMetric] || 0),
      })),
    [breakdown, barMetric]
  );

  const scatterPoints: BiScatterPoint[] = useMemo(() => {
    return breakdown
      .filter((row) => {
        const pos = Number(row.avg_position);
        const clicks = Number(row.clicks || 0);
        const impr = Number(row.impressions || 0);
        return Number.isFinite(pos) && pos > 0 && (clicks > 0 || impr > 0);
      })
      .map((row) => {
        const dom = String(row.domain || '');
        const trend = String(row.trend || 'stable');
        const color =
          trend === 'up' || trend === 'winner'
            ? '#059669'
            : trend === 'down' || trend === 'loser'
              ? '#DC2626'
              : '#1A73E8';
        return {
          id: dom,
          label: dom,
          sublabel: `${Number(row.impressions || 0).toLocaleString('de-DE')} Impr. · ${Number(row.geo_citations || 0).toLocaleString('de-DE')} GEO`,
          x: Number(row.avg_position),
          y: Number(row.clicks || 0),
          z: Math.max(10, Number(row.impressions || 0)),
          color,
          groupLabel: trend === 'up' ? 'Steigend' : trend === 'down' ? 'Fallend' : 'Stabil',
        };
      });
  }, [breakdown]);

  return (
    <div className="space-y-3.5">
      {/* Authentic Google Search Console Scorecard + Multi-Axis Line Chart */}
      <GscPerformanceChart
        kpis={Array.isArray(data?.kpis) ? data.kpis : []}
        series={series}
        selectedDomain={selectedDomain}
        onClearDomain={() => onSelectDomain('all')}
        loading={loading}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiRankedBarChart
          title="Top-Domains (GSC)"
          subtitle="Antippen filtert den gesamten Search-Console-Graphen"
          items={domainBars}
          unit="count"
          selectedKey={selectedDomain}
          onSelect={onSelectDomain}
          loading={loading}
          tabs={[
            { id: 'clicks', label: 'Klicks' },
            { id: 'impressions', label: 'Impr.' },
            { id: 'geo_citations', label: 'GEO' },
          ]}
          activeTab={barMetric}
          onTabChange={(id) => setBarMetric(id as 'clicks' | 'geo_citations' | 'impressions')}
        />

        <BiScatterQuadrant
          title="Ranking vs. Klicks (Quick Wins)"
          subtitle="Links oben = Top-Ranker · Mitte = Quick-Win-Potenzial"
          points={scatterPoints}
          xLabel="Ø Position (besser links)"
          yLabel="Klicks"
          xUnit="pos"
          yUnit="count"
          xReversed
          quadrantHint="Top-Links = #1 + Klicks"
          onPointClick={(pt) => onSelectDomain(selectedDomain === pt.id ? 'all' : pt.id)}
          loading={loading}
        />
      </div>

      <BiDonutChart
        title={
          barMetric === 'geo_citations'
            ? 'GEO-Zitate Verteilung'
            : barMetric === 'impressions'
              ? 'Impressionen nach Domain'
              : 'Klick-Anteil nach Domain'
        }
        subtitle="Antippen zum Filtern nach Domain"
        slices={domainSlices}
        unit="count"
        centerLabel={barMetric === 'geo_citations' ? 'GEO' : barMetric === 'impressions' ? 'Impr.' : 'Klicks'}
        selectedKey={selectedDomain}
        onSelect={onSelectDomain}
        loading={loading}
      />
    </div>
  );
}

/* ── 4. RETENTION EXTRA BI PANELS (Channel-First + Distinct Colors) ─────────── */

export function RetentionBiPanels({
  channelSummary,
  platformSummary,
  reels,
  selectedBrands,
  selectedPlatforms,
  onToggleBrand,
  onTogglePlatform,
  onSelectReel,
  loading,
}: {
  channelSummary: RetentionChannelSummary[];
  platformSummary: RetentionPlatformSummary[];
  reels: RetentionBreakdownRow[];
  selectedBrands: string[];
  selectedPlatforms: string[];
  onToggleBrand: (brand: string) => void;
  onTogglePlatform: (plat: string) => void;
  onSelectReel: (pieceKey: string, brand?: string) => void;
  loading: boolean;
}) {
  const [chanMetric, setChanMetric] = useState<'views' | 'ret_3s_pct' | 'ret_50_pct' | 'reels_count'>('views');
  const [donutMetric, setDonutMetric] = useState<'views' | 'reels_count' | 'curves_count'>('views');

  const channelBars: BiRankedBarItem[] = useMemo(
    () =>
      (Array.isArray(channelSummary) ? channelSummary : []).map((ch, idx) => ({
        key: ch.brand,
        label: ch.handle || ch.label,
        color: getBrandColor(ch.brand, idx),
        value: Number(ch[chanMetric] || 0),
        secondaryLabel:
          chanMetric === 'ret_3s_pct'
            ? `${ch.reels_count} Reels`
            : ch.ret_3s_pct !== null && ch.ret_3s_pct !== undefined
              ? `3s ${Math.round(ch.ret_3s_pct)}%`
              : undefined,
      })),
    [channelSummary, chanMetric]
  );

  const platformSlices: BiDonutSlice[] = useMemo(
    () =>
      (Array.isArray(platformSummary) ? platformSummary : []).map((row) => {
        const meta = PLATFORM_COLORS[row.platform.toLowerCase()] || {
          label: row.platform.toUpperCase(),
          color: '#64748B',
        };
        return {
          key: row.platform.toLowerCase(),
          label: meta.label,
          color: meta.color,
          value: Number(row[donutMetric] || 0),
        };
      }),
    [platformSummary, donutMetric]
  );

  const hookScatterPoints: BiScatterPoint[] = useMemo(() => {
    return (Array.isArray(reels) ? reels : [])
      .filter(
        (r) =>
          r.views !== null &&
          r.views !== undefined &&
          Number(r.views) > 0 &&
          r.ret_3s_pct !== null &&
          r.ret_3s_pct !== undefined &&
          Number(r.ret_3s_pct) > 0
      )
      .slice(0, 60)
      .map((r) => {
        const pl = String(r.platform || 'ig').toLowerCase();
        const meta = PLATFORM_COLORS[pl] || { label: pl.toUpperCase(), color: '#64748B' };
        const raw3s = Number(r.ret_3s_pct);
        const pct3s = raw3s > 0 && raw3s <= 1 ? raw3s * 100 : raw3s;
        return {
          id: r.piece_key,
          label: `${r.piece_key} (${meta.label})`,
          sublabel: r.hook_text || undefined,
          x: Math.min(100, Math.round(pct3s * 10) / 10),
          y: Number(r.views),
          z: Math.max(10, Number(r.ret_50_pct || 30)),
          color: meta.color,
          groupLabel: meta.label,
        };
      });
  }, [reels]);

  return (
    <div className="space-y-3.5">
      {/* Chronological per-Reel Upload Performance Timeline */}
      <ReelTimelineChart
        reels={reels}
        onSelectReel={onSelectReel}
        loading={loading}
      />

      {/* Primary: Channel-First Ranking (more important than platform!) */}
      {channelBars.length > 0 && (
        <BiRankedBarChart
          title="Kanal-Ranking (sortierbar)"
          subtitle="Antippen schaltet den Kanal in den Haltekurven um"
          items={channelBars}
          unit={chanMetric === 'ret_3s_pct' || chanMetric === 'ret_50_pct' ? 'pct' : 'count'}
          selectedKey={selectedBrands.length === 1 ? selectedBrands[0] : null}
          onSelect={(key) => onToggleBrand(key)}
          loading={loading}
          tabs={[
            { id: 'views', label: 'Views' },
            { id: 'ret_3s_pct', label: '3s' },
            { id: 'ret_50_pct', label: '50%' },
            { id: 'reels_count', label: 'Reels' },
          ]}
          activeTab={chanMetric}
          onTabChange={(id) => setChanMetric(id as 'views' | 'ret_3s_pct' | 'ret_50_pct' | 'reels_count')}
        />
      )}

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiDonutChart
          title="Plattform-Anteil"
          subtitle="IG Magenta · YT Rot · TT Cyan · FB Blau"
          slices={platformSlices}
          unit="count"
          centerLabel={donutMetric === 'views' ? 'Views' : donutMetric === 'curves_count' ? 'Kurven' : 'Reels'}
          selectedKey={selectedPlatforms.length === 1 ? selectedPlatforms[0] : null}
          onSelect={(key) => onTogglePlatform(key)}
          loading={loading}
          tabs={[
            { id: 'views', label: 'Views' },
            { id: 'reels_count', label: 'Reels' },
            { id: 'curves_count', label: 'Kurven' },
          ]}
          activeTab={donutMetric}
          onTabChange={(id) => setDonutMetric(id as 'views' | 'reels_count' | 'curves_count')}
        />

        <BiScatterQuadrant
          title="Hook vs. Reichweite (Quadrant)"
          subtitle="Oben rechts = Virale Hits · Antippen öffnet Reel"
          points={hookScatterPoints}
          xLabel="3s-Hold %"
          yLabel="Views"
          xUnit="pct"
          yUnit="count"
          refX={70}
          quadrantHint="Oben rechts = Gewinner"
          onPointClick={(pt) => onSelectReel(pt.id)}
          loading={loading}
        />
      </div>
    </div>
  );
}

/* ── 5. FUNNELS BI PANELS ───────────────────────────────────────────────────── */

export function FunnelsBiPanels({
  data,
  loading,
}: {
  data: CockpitResponse | null;
  loading: boolean;
}) {
  const series = useMemo(
    () => (Array.isArray(data?.series) ? (data.series as Record<string, unknown>[]) : []),
    [data?.series]
  );

  const breakdown = useMemo(
    () => (Array.isArray(data?.breakdown) ? data.breakdown : []),
    [data?.breakdown]
  );

  const utmSiteRows: BiStackedSourceRow[] = useMemo(() => {
    return breakdown
      .filter((r) => r.kind === 'utm_site')
      .map((r) => ({
        key: String(r.site || 'site'),
        label: String(r.site || 'Website'),
        values: {
          instagram: Number(r.instagram || 0),
          tiktok: Number(r.tiktok || 0),
          youtube: Number(r.youtube || 0),
          facebook: Number(r.facebook || 0),
          other_utm: Number(r.other_utm || 0),
        },
      }));
  }, [breakdown]);

  const brandSlices: BiDonutSlice[] = useMemo(() => {
    const totals = {
      profilfoto: 0,
      ki_automatisieren: 0,
      ki_karte: 0,
      autohaus: 0,
    };
    series.forEach((row) => {
      totals.profilfoto += Number(row.profilfoto || 0);
      totals.ki_automatisieren += Number(row.ki_automatisieren || 0);
      totals.ki_karte += Number(row.ki_karte || 0);
      totals.autohaus += Number(row.autohaus || 0);
    });
    return [
      { key: 'profilfoto', label: 'Profilfoto-KI', value: totals.profilfoto, color: '#4F46E5' },
      { key: 'ki_karte', label: 'ki.karte', value: totals.ki_karte, color: '#0284C7' },
      { key: 'ki_automatisieren', label: 'KI Automatisieren', value: totals.ki_automatisieren, color: '#059669' },
      { key: 'autohaus', label: 'Autohaus Video', value: totals.autohaus, color: '#D97706' },
    ];
  }, [series]);

  return (
    <div className="space-y-3.5">
      <BiTimeSeriesChart
        title="UTM-Klicks nach Marke (übereinander)"
        subtitle="Tägliche Klicks pro Produkt — Marken-Chips zum Ein-/Ausblenden"
        data={series}
        allowCumulative
        leftAxisUnit="count"
        loading={loading}
        series={[
          { key: 'ki_karte', label: 'ki.karte', color: '#0284C7', type: 'area', stackId: 'utm', unit: 'count' },
          { key: 'profilfoto', label: 'Profilfoto', color: '#4F46E5', type: 'area', stackId: 'utm', unit: 'count' },
          { key: 'ki_automatisieren', label: 'KI-Auto', color: '#059669', type: 'area', stackId: 'utm', unit: 'count' },
          { key: 'autohaus', label: 'Autohaus', color: '#D97706', type: 'area', stackId: 'utm', unit: 'count' },
        ]}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiStackedSourceBar
          title="Traffic-Quellen je Website"
          subtitle="Plattform-Mix pro Ziel-Domain (Absolut oder 100 %)"
          rows={utmSiteRows}
          segments={UTM_SOURCE_SEGMENTS}
          loading={loading}
        />

        <BiDonutChart
          title="UTM-Klick-Anteil nach Marke"
          subtitle="Verteilung aller getrackten Social-Klicks"
          slices={brandSlices}
          unit="count"
          centerLabel="UTM-Klicks"
          loading={loading}
        />
      </div>
    </div>
  );
}

/* ── 6. CRM & REVENUE BI PANELS ─────────────────────────────────────────────── */

export function CrmBiPanels({
  data,
  loading,
  selectedSegment,
  onSelectSegment,
}: {
  data: CockpitResponse | null;
  loading: boolean;
  selectedSegment: string;
  onSelectSegment: (seg: string) => void;
}) {
  const [segMetric, setSegMetric] = useState<'angebote_eur' | 'paid_eur' | 'deals_eur' | 'warm_hot'>('angebote_eur');

  const series = useMemo(
    () => (Array.isArray(data?.series) ? (data.series as Record<string, unknown>[]) : []),
    [data?.series]
  );

  const breakdown = useMemo(
    () => (Array.isArray(data?.breakdown) ? data.breakdown : []),
    [data?.breakdown]
  );

  const segmentBars: BiRankedBarItem[] = useMemo(() => {
    return breakdown.map((row) => {
      const seg = String(row.segment || 'unbekannt');
      const val = Number(row[segMetric] || 0);
      const countHint =
        segMetric === 'angebote_eur'
          ? row.angebote_count
            ? `${row.angebote_count} Ang.`
            : undefined
          : segMetric === 'paid_eur'
            ? row.paid_count
              ? `${row.paid_count}×`
              : undefined
            : segMetric === 'deals_eur'
              ? row.deals_count
                ? `${row.deals_count} Deals`
                : undefined
              : row.due_followups
                ? `${row.due_followups} fällig`
                : undefined;
      return {
        key: seg,
        label: seg,
        value: val,
        secondaryLabel: countHint,
      };
    });
  }, [breakdown, segMetric]);

  const segmentSlices: BiDonutSlice[] = useMemo(
    () =>
      breakdown.map((row) => ({
        key: String(row.segment || 'unbekannt'),
        label: String(row.segment || 'unbekannt'),
        value: Number(row[segMetric] || 0),
      })),
    [breakdown, segMetric]
  );

  const isEur = segMetric !== 'warm_hot';

  return (
    <div className="space-y-3.5">
      <BiTimeSeriesChart
        title="Bezahlter Umsatz & Angebote"
        subtitle="Täglicher Cashflow (Smaragd) + Angebote (Indigo) — umschaltbar auf Kumuliert"
        data={series}
        allowCumulative
        leftAxisUnit="eur"
        rightAxisUnit="eur"
        loading={loading}
        series={[
          { key: 'paid_eur', label: 'Bezahlt €', color: '#059669', type: 'bar', unit: 'eur', yAxisId: 'left' },
          { key: 'angebote_eur', label: 'Angebote €', color: '#4F46E5', type: 'line', unit: 'eur', yAxisId: 'right' },
        ]}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiRankedBarChart
          title="Segmente im Vergleich"
          subtitle="Antippen zum Cross-Filtern auf ein Segment"
          items={segmentBars}
          unit={isEur ? 'eur' : 'count'}
          selectedKey={selectedSegment}
          onSelect={onSelectSegment}
          loading={loading}
          tabs={[
            { id: 'angebote_eur', label: 'Angebote' },
            { id: 'paid_eur', label: 'Bezahlt' },
            { id: 'deals_eur', label: 'Deals' },
            { id: 'warm_hot', label: 'Warm' },
          ]}
          activeTab={segMetric}
          onTabChange={(id) => setSegMetric(id as 'angebote_eur' | 'paid_eur' | 'deals_eur' | 'warm_hot')}
        />

        <BiDonutChart
          title={
            segMetric === 'paid_eur'
              ? 'Bezahlter Umsatz nach Segment'
              : segMetric === 'deals_eur'
                ? 'Offene Deals nach Segment'
                : segMetric === 'warm_hot'
                  ? 'Warme Kontakte nach Segment'
                  : 'Angebots-Volumen nach Segment'
          }
          subtitle="Antippen zum Cross-Filtern"
          slices={segmentSlices}
          unit={isEur ? 'eur' : 'count'}
          centerLabel={segMetric === 'warm_hot' ? 'Kontakte' : 'Summe'}
          selectedKey={selectedSegment}
          onSelect={onSelectSegment}
          loading={loading}
        />
      </div>
    </div>
  );
}
