import { useMemo, useState } from 'react';
import {
  BiDonutChart,
  BiRankedBarChart,
  BiScatterQuadrant,
  BiStackedSourceBar,
  BiTimeSeriesChart,
  type BiDonutSlice,
  type BiRankedBarItem,
  type BiScatterPoint,
  type BiStackedSourceRow,
} from './bi';
import type {
  CockpitResponse,
  RetentionBreakdownRow,
  RetentionChannel,
  RetentionPlatformSummary,
} from '../../types/cockpit';

const PLATFORM_LABELS: Record<string, { label: string; color: string }> = {
  ig: { label: 'Instagram', color: '#E11D48' },
  instagram: { label: 'Instagram', color: '#E11D48' },
  tt: { label: 'TikTok', color: '#0F172A' },
  tiktok: { label: 'TikTok', color: '#0F172A' },
  yt: { label: 'YouTube', color: '#DC2626' },
  youtube: { label: 'YouTube', color: '#DC2626' },
  fb: { label: 'Facebook', color: '#4F46E5' },
  facebook: { label: 'Facebook', color: '#4F46E5' },
};

const CHANNEL_LABELS: Record<string, { label: string; color: string }> = {
  quickly: { label: 'Quickly Mail', color: '#2563EB' },
  insta_autohaus: { label: 'IG Autohaus', color: '#E11D48' },
  insta_kiauto: { label: 'IG KI-Auto', color: '#DB2777' },
  li_pratik: { label: 'LI Pratik', color: '#0284C7' },
  li_meltem: { label: 'LI Meltem', color: '#0891B2' },
  seo_geo_dm: { label: 'SEO/GEO DM', color: '#7C3AED' },
};

const UTM_SOURCE_SEGMENTS = [
  { key: 'instagram', label: 'Instagram', color: '#E11D48' },
  { key: 'tiktok', label: 'TikTok', color: '#0F172A' },
  { key: 'youtube', label: 'YouTube', color: '#DC2626' },
  { key: 'facebook', label: 'Facebook', color: '#4F46E5' },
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
        subtitle="Bezahlt + Deals + Angebote je Segment"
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
  onSelectChannel,
}: {
  data: CockpitResponse | null;
  loading: boolean;
  selectedChannel: string;
  onSelectChannel: (ch: string) => void;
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
        label: camp,
        sublabel: CHANNEL_LABELS[ch]?.label || ch,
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

  return (
    <div className="space-y-3.5">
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
          { key: 'bounced', label: 'Bounces', color: '#E11D48', type: 'line', unit: 'count', yAxisId: 'right', dashed: true },
        ]}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiRankedBarChart
          title="Kampagnen-Ranking"
          subtitle="Vergleich nach Versandvolumen, Antworten oder Quote"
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

/* ── 3. SEO BI PANELS ───────────────────────────────────────────────────────── */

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
              ? '#E11D48'
              : '#2563EB';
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
      <BiTimeSeriesChart
        title="SEO Klicks, GEO-Zitate & Ranking"
        subtitle="Klicks & Impressionen (links) · GEO-Zitate & Ø Position (rechts, #1 oben)"
        data={series}
        allowCumulative
        leftAxisUnit="count"
        rightAxisUnit="count"
        loading={loading}
        series={[
          { key: 'clicks', label: 'Klicks', color: '#059669', type: 'area', unit: 'count', yAxisId: 'left' },
          { key: 'geo_citations', label: 'GEO-Zitate', color: '#7C3AED', type: 'line', unit: 'count', yAxisId: 'right' },
          { key: 'impressions', label: 'Impressionen', color: '#2563EB', type: 'line', unit: 'count', yAxisId: 'right', defaultHidden: true },
        ]}
      />

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiRankedBarChart
          title="Top-Domains"
          subtitle="Antippen zum Cross-Filtern auf eine Domain"
          items={domainBars}
          unit="count"
          selectedKey={selectedDomain}
          onSelect={onSelectDomain}
          loading={loading}
          tabs={[
            { id: 'clicks', label: 'Klicks' },
            { id: 'geo_citations', label: 'GEO' },
            { id: 'impressions', label: 'Impr.' },
          ]}
          activeTab={barMetric}
          onTabChange={(id) => setBarMetric(id as 'clicks' | 'geo_citations' | 'impressions')}
        />

        <BiScatterQuadrant
          title="Ranking vs. Klicks Matrix"
          subtitle="Links oben = Top-Gewinner · Mitte = Quick Wins"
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
              ? 'Impressionen Verteilung'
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

/* ── 4. RETENTION EXTRA BI PANELS (alongside overlaid curves) ───────────────── */

export function RetentionBiPanels({
  platformSummary,
  channels,
  reels,
  selectedPlatforms,
  selectedBrand,
  onTogglePlatform,
  onSelectBrand,
  onSelectReel,
  loading,
}: {
  platformSummary: RetentionPlatformSummary[];
  channels: RetentionChannel[];
  reels: RetentionBreakdownRow[];
  selectedPlatforms: string[];
  selectedBrand: string;
  onTogglePlatform: (plat: string) => void;
  onSelectBrand: (brand: string) => void;
  onSelectReel: (pieceKey: string, brand?: string) => void;
  loading: boolean;
}) {
  const [donutMetric, setDonutMetric] = useState<'views' | 'reels_count' | 'curves_count'>('views');
  const [chanMetric, setChanMetric] = useState<'total_views' | 'avg_ret_3s_pct' | 'reels_count'>('total_views');

  const platformSlices: BiDonutSlice[] = useMemo(
    () =>
      (Array.isArray(platformSummary) ? platformSummary : []).map((row) => {
        const meta = PLATFORM_LABELS[row.platform.toLowerCase()] || {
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

  const channelBars: BiRankedBarItem[] = useMemo(
    () =>
      (Array.isArray(channels) ? channels : []).map((ch) => ({
        key: ch.brand,
        label: ch.handle || ch.label,
        value: Number(ch[chanMetric] || 0),
        secondaryLabel:
          chanMetric === 'avg_ret_3s_pct'
            ? `${ch.reels_count} Reels`
            : ch.avg_ret_3s_pct !== null && ch.avg_ret_3s_pct !== undefined
              ? `3s ${Math.round(ch.avg_ret_3s_pct)}%`
              : undefined,
      })),
    [channels, chanMetric]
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
        const meta = PLATFORM_LABELS[pl] || { label: pl.toUpperCase(), color: '#64748B' };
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
      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <BiDonutChart
          title="Plattform-Anteil"
          subtitle="Antippen schaltet die Plattform in der Kurve um"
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

      {channelBars.length > 1 && (
        <BiRankedBarChart
          title="Kanal-Ranking"
          subtitle="Antippen filtert Kurven & Reels auf diesen Kanal"
          items={channelBars}
          unit={chanMetric === 'avg_ret_3s_pct' ? 'pct' : 'count'}
          selectedKey={selectedBrand}
          onSelect={onSelectBrand}
          loading={loading}
          tabs={[
            { id: 'total_views', label: 'Views' },
            { id: 'avg_ret_3s_pct', label: '3s-Hold' },
            { id: 'reels_count', label: 'Reels' },
          ]}
          activeTab={chanMetric}
          onTabChange={(id) => setChanMetric(id as 'total_views' | 'avg_ret_3s_pct' | 'reels_count')}
        />
      )}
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
