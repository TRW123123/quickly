import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { MobileHeader, useMobileHub } from '../mobile/MobileShell';
import { formatEur, formatInt, formatPct, formatShortDate, formatTodayLabel } from '../mobile/mobileFormat';
import { getCachedGehirn, getGehirn } from '../../api/cockpit';

function Kpi({ label, value, hint, tone = 'slate', to, loading }) {
  const toneCls = {
    slate: 'text-slate-950',
    indigo: 'text-indigo-600',
    rose: 'text-rose-600',
    emerald: 'text-emerald-600',
    amber: 'text-amber-600',
  }[tone];
  const body = (
    <>
      <div className="text-[12px] font-medium text-slate-500">{label}</div>
      <div className={`mt-1.5 text-[28px] font-semibold leading-none tracking-[-0.02em] tabular-nums ${toneCls}`}>
        {loading ? <span className="inline-block h-7 w-16 animate-pulse rounded bg-slate-200/80" /> : value}
      </div>
      {hint && <div className="mt-2 truncate text-[12px] text-slate-500 tabular-nums">{hint}</div>}
    </>
  );
  const cls = 'mobile-card block rounded-[18px] p-4 transition-shadow hover:shadow-md';
  return to ? (
    <Link to={to} className={cls}>{body}</Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

function Panel({ title, subtitle, action, children, className = '' }) {
  return (
    <section className={`mobile-card rounded-[20px] p-5 ${className}`}>
      <div className="mb-3.5 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold tracking-[-0.01em] text-slate-950">{title}</h2>
          {subtitle && <p className="mt-0.5 text-[12px] text-slate-500">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function ActionRow({ to, dot, title, hint, value, valueCls }) {
  return (
    <Link
      to={to}
      className="flex items-center justify-between gap-3 rounded-2xl px-3 py-3 transition-colors hover:bg-slate-50"
    >
      <div className="flex min-w-0 items-center gap-3">
        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${dot}`} aria-hidden="true" />
        <div className="min-w-0">
          <div className="truncate text-[14.5px] font-semibold text-slate-950">{title}</div>
          <p className="mt-0.5 truncate text-[12.5px] text-slate-500">{hint}</p>
        </div>
      </div>
      <span className={`shrink-0 text-[22px] font-semibold tabular-nums ${valueCls}`}>{value}</span>
    </Link>
  );
}

/** Desktop "Heute": KPI bar on top, then actions / funnel / signals side by side. */
export default function CockpitHeute() {
  const { overview, loading, error, refreshOverview } = useMobileHub();
  const [gehirn, setGehirn] = useState(() => getCachedGehirn() ?? null);

  useEffect(() => {
    let alive = true;
    getGehirn({}, { force: false })
      .then((res) => alive && setGehirn(res))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const quickly = overview?.quickly || { unanswered_count: 0, positive_count: 0, sent_today: 0, active_campaigns: 0 };
  const crm = overview?.crm || { available: false, overdue_count: 0, today_count: 0, open_tasks_count: 0, open_deals_count: 0, open_deals_value: 0, open_offers_count: 0 };
  const revenue = overview?.revenue || { available: false, total_eur: 0, paying_customers: 0, avg_eur: 0, orders_30d: 0, eur_30d: 0 };
  const clicks7d = Array.isArray(overview?.clicks_7d) ? overview.clicks_7d : [];
  const kikarte = overview?.kikarte || { available: false, comments_14d: 0, pdfs_14d: 0, warm_leads: 0 };
  const warnings = Array.isArray(overview?.warnings) ? overview.warnings.filter(Boolean) : [];

  const totalClicks7d = clicks7d.reduce((sum, r) => sum + (Number(r.total) || 0), 0);
  const maxClickTotal = Math.max(1, ...clicks7d.map((r) => Number(r.total) || 0));
  const openDealsAndOffers = (Number(crm.open_deals_count) || 0) + (Number(crm.open_offers_count) || 0);
  const kkPdfPct = formatPct(kikarte.pdfs_14d, kikarte.comments_14d);
  const kkWarmPct = formatPct(kikarte.warm_leads, kikarte.pdfs_14d);
  const ready = Boolean(overview);

  const signals = useMemo(() => {
    const list = Array.isArray(gehirn?.eingang) ? gehirn.eingang : [];
    return list.filter((s) => s.status !== 'done').slice(0, 6);
  }, [gehirn]);
  const priorities = useMemo(() => {
    const list = Array.isArray(gehirn?.projekte) ? gehirn.projekte : [];
    return list
      .filter((p) => (p.status === 'WARTET_AUF_SAFAK' || p.status === 'AKTIV') && p.naechster_schritt)
      .sort((a, b) => (a.status === b.status ? 0 : a.status === 'WARTET_AUF_SAFAK' ? -1 : 1))
      .slice(0, 6);
  }, [gehirn]);

  return (
    <div className="pb-10">
      <MobileHeader
        title="Heute"
        subtitle={formatTodayLabel()}
        onRefresh={() => refreshOverview({ force: true })}
        refreshing={loading}
      />

      <div className="mx-auto max-w-[1600px] space-y-5 px-4 pt-5 lg:px-8">
        {error && (
          <div className="rounded-2xl border border-rose-200/80 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
        )}
        {warnings.length > 0 && (
          <div className="rounded-2xl border border-amber-200/80 bg-amber-50/90 px-4 py-3 text-xs leading-relaxed text-amber-900">
            <span className="font-semibold">Hinweis:</span> {warnings.join(' · ')}
          </div>
        )}

        {/* KPI bar */}
        <div className="grid grid-cols-2 gap-3.5 md:grid-cols-3 xl:grid-cols-6">
          <Kpi
            label="Umsatz gesamt"
            loading={!ready && loading}
            value={revenue.available ? formatEur(revenue.total_eur) : '—'}
            hint={revenue.available ? `30 Tage: ${formatEur(revenue.eur_30d)}` : 'nicht erreichbar'}
            to="/cockpit/zahlen"
          />
          <Kpi
            label="Unbeantwortet"
            loading={!ready && loading}
            value={ready ? formatInt(quickly.unanswered_count) : '—'}
            tone={quickly.unanswered_count > 0 ? 'indigo' : 'slate'}
            hint={`${formatInt(quickly.positive_count)} positiv`}
            to="/cockpit/antworten"
          />
          <Kpi
            label="Überfällig (CRM)"
            loading={!ready && loading}
            value={ready && crm.available ? formatInt(crm.overdue_count) : '—'}
            tone={!crm.available ? 'slate' : crm.overdue_count > 0 ? 'rose' : 'emerald'}
            hint={crm.available ? `+${formatInt(crm.today_count)} heute fällig` : 'CRM nicht erreichbar'}
            to="/cockpit/crm?tab=overdue"
          />
          <Kpi
            label="Offene Deals & Angebote"
            loading={!ready && loading}
            value={ready && crm.available ? formatInt(openDealsAndOffers) : '—'}
            hint={crm.available ? formatEur(crm.open_deals_value) : 'CRM nicht erreichbar'}
            to="/cockpit/crm?tab=deals"
          />
          <Kpi
            label="Gesendet heute"
            loading={!ready && loading}
            value={ready ? formatInt(quickly.sent_today) : '—'}
            hint={`${formatInt(quickly.active_campaigns)} aktive Kampagnen`}
          />
          <Kpi
            label="UTM-Klicks 7 Tage"
            loading={!ready && loading}
            value={ready ? formatInt(totalClicks7d) : '—'}
            hint={`${formatInt(revenue.orders_30d)} Käufe in 30 Tagen`}
            to="/cockpit/zahlen"
          />
        </div>

        {/* Three columns: actions | funnel + revenue | signals + priorities */}
        <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-3">
          <div className="space-y-5">
            <Panel
              title="Handlungsbedarf"
              subtitle="Antworten und CRM-Follow-ups"
              action={
                <Link to="/cockpit/antworten" className="text-[13px] font-medium text-indigo-600 hover:underline">
                  Alle Antworten
                </Link>
              }
            >
              <div className="-mx-2 divide-y divide-slate-900/[0.05]">
                <ActionRow
                  to="/cockpit/antworten"
                  dot={quickly.unanswered_count > 0 ? 'bg-indigo-600 ring-4 ring-indigo-600/15' : 'bg-slate-200'}
                  title="Offene Antworten"
                  hint={`Unbeantwortete Threads${quickly.positive_count > 0 ? ` · ${formatInt(quickly.positive_count)} positiv` : ''}`}
                  value={ready ? formatInt(quickly.unanswered_count) : '—'}
                  valueCls={quickly.unanswered_count > 0 ? 'text-indigo-600' : 'text-slate-300'}
                />
                <ActionRow
                  to="/cockpit/crm?tab=overdue"
                  dot={!crm.available ? 'bg-slate-200' : crm.overdue_count > 0 ? 'bg-rose-600 ring-4 ring-rose-600/15' : 'bg-emerald-500 ring-4 ring-emerald-500/15'}
                  title="Fällige CRM-Follow-ups"
                  hint={
                    crm.available
                      ? crm.overdue_count > 0
                        ? `${formatInt(crm.overdue_count)} überfällig · ${formatInt(crm.today_count)} heute · ${formatInt(crm.open_tasks_count)} Aufgaben`
                        : crm.open_tasks_count > 0
                          ? `${formatInt(crm.open_tasks_count)} offene Aufgaben`
                          : 'Alles im Plan'
                      : 'CRM aktuell nicht erreichbar'
                  }
                  value={ready && crm.available ? formatInt(crm.overdue_count) : '—'}
                  valueCls={!crm.available ? 'text-slate-300' : crm.overdue_count > 0 ? 'text-rose-600' : 'text-emerald-600'}
                />
                <ActionRow
                  to="/cockpit/crm?tab=deals"
                  dot={crm.available && openDealsAndOffers > 0 ? 'bg-slate-900 ring-4 ring-slate-900/10' : 'bg-slate-200'}
                  title="Offene Deals & Angebote"
                  hint={
                    crm.available
                      ? `${formatInt(crm.open_deals_count)} Deals (${formatEur(crm.open_deals_value)}) · ${formatInt(crm.open_offers_count)} Angebote`
                      : 'CRM aktuell nicht erreichbar'
                  }
                  value={ready && crm.available ? formatInt(openDealsAndOffers) : '—'}
                  valueCls="text-slate-950"
                />
              </div>
            </Panel>

            <Panel title="UTM-Klicks" subtitle="Letzte 7 Tage">
              {clicks7d.length === 0 ? (
                <p className="text-sm text-slate-500">Keine Klickdaten für die letzten 7 Tage.</p>
              ) : (
                <table className="w-full text-[12.5px] tabular-nums">
                  <thead>
                    <tr className="border-b border-slate-900/[0.06] text-[11px] font-medium text-slate-400">
                      <th className="pb-2 pr-2 text-left font-medium">Datum</th>
                      <th className="px-1.5 pb-2 text-right font-medium">KI-Auto</th>
                      <th className="px-1.5 pb-2 text-right font-medium">Profilf.</th>
                      <th className="px-1.5 pb-2 text-right font-medium">Autoh.</th>
                      <th className="pb-2 pl-2 text-right font-medium">Gesamt</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-900/[0.04]">
                    {clicks7d.map((row) => {
                      const total = Number(row.total) || 0;
                      const barPct = total > 0 ? Math.max(8, Math.round((total / maxClickTotal) * 100)) : 0;
                      const cell = (v) => (v ? formatInt(v) : <span className="text-slate-300">–</span>);
                      return (
                        <tr key={row.date}>
                          <td className="py-2.5 pr-2 font-medium text-slate-700">{formatShortDate(row.date)}</td>
                          <td className="px-1.5 py-2.5 text-right text-slate-600">{cell(row.ki_automatisieren)}</td>
                          <td className="px-1.5 py-2.5 text-right text-slate-600">{cell(row.profilfoto)}</td>
                          <td className="px-1.5 py-2.5 text-right text-slate-600">{cell(row.autohaus)}</td>
                          <td className="py-2.5 pl-2">
                            <div className="flex items-center justify-end gap-2">
                              <div className="h-[5px] w-16 overflow-hidden rounded-full bg-slate-100">
                                {barPct > 0 && <div className="h-full rounded-full bg-slate-900" style={{ width: `${barPct}%` }} />}
                              </div>
                              <span className={`w-7 text-right font-semibold ${total > 0 ? 'text-slate-950' : 'text-slate-300'}`}>
                                {formatInt(total)}
                              </span>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </Panel>
          </div>

          <div className="space-y-5">
            <section
              aria-label="Profilfoto-KI Umsatz"
              className="relative overflow-hidden rounded-[22px] bg-[#0B0F19] px-6 py-6 text-white ring-1 ring-white/[0.08]"
              style={{ boxShadow: 'var(--m-shadow-hero)' }}
            >
              <div className="pointer-events-none absolute -right-14 -top-16 h-44 w-44 rounded-full bg-emerald-400/[0.08] blur-3xl" aria-hidden="true" />
              <div className="relative flex items-center gap-2">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
                <h2 className="text-[12.5px] font-medium text-slate-400">Profilfoto-KI · Umsatz</h2>
              </div>
              {!revenue.available ? (
                <p className="relative mt-4 text-sm text-slate-400">
                  {ready ? 'Umsatzdaten aktuell nicht erreichbar.' : 'Lade …'}
                </p>
              ) : (
                <>
                  <div className="relative mt-3 text-[44px] font-semibold leading-none tracking-[-0.03em] tabular-nums">
                    {formatEur(revenue.total_eur)}
                  </div>
                  <div className={`relative mt-3 text-[13px] font-medium tabular-nums ${Number(revenue.eur_30d) > 0 ? 'text-emerald-400' : 'text-slate-400'}`}>
                    30 Tage: {formatEur(revenue.eur_30d)}
                  </div>
                  <div className="relative mt-6 grid grid-cols-3 gap-3 border-t border-white/[0.08] pt-4">
                    <div>
                      <div className="text-[11.5px] text-slate-400">Kunden</div>
                      <div className="mt-1 text-[16px] font-semibold tabular-nums">{formatInt(revenue.paying_customers)}</div>
                    </div>
                    <div>
                      <div className="text-[11.5px] text-slate-400">30T Käufe</div>
                      <div className="mt-1 text-[16px] font-semibold tabular-nums">{formatInt(revenue.orders_30d)}</div>
                    </div>
                    <div>
                      <div className="text-[11.5px] text-slate-400">Ø Warenkorb</div>
                      <div className="mt-1 text-[16px] font-semibold text-emerald-300 tabular-nums">{formatEur(revenue.avg_eur)}</div>
                    </div>
                  </div>
                </>
              )}
            </section>

            <Panel
              title="KI-Karte Trichter"
              subtitle="Letzte 14 Tage"
              action={
                <Link to="/cockpit/zahlen" className="text-[13px] font-medium text-indigo-600 hover:underline">
                  Details
                </Link>
              }
            >
              {!kikarte.available ? (
                <p className="text-sm text-slate-500">KI-Karte Daten aktuell nicht erreichbar.</p>
              ) : (
                <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-2 text-center">
                  <div className="rounded-2xl bg-[#F6F7F9] px-2 py-4 ring-1 ring-inset ring-slate-900/[0.04]">
                    <div className="text-[26px] font-semibold tabular-nums text-slate-950">{formatInt(kikarte.comments_14d)}</div>
                    <div className="mt-0.5 text-[12px] font-medium text-slate-500">Kommentare</div>
                  </div>
                  <div className="flex flex-col items-center">
                    <span className="text-[12px] text-slate-300" aria-hidden="true">→</span>
                    {kkPdfPct && <span className="mt-0.5 text-[11px] font-semibold text-slate-500 tabular-nums">{kkPdfPct}</span>}
                  </div>
                  <div className="rounded-2xl bg-[#F6F7F9] px-2 py-4 ring-1 ring-inset ring-slate-900/[0.04]">
                    <div className="text-[26px] font-semibold tabular-nums text-indigo-600">{formatInt(kikarte.pdfs_14d)}</div>
                    <div className="mt-0.5 text-[12px] font-medium text-slate-500">PDF</div>
                  </div>
                  <div className="flex flex-col items-center">
                    <span className="text-[12px] text-slate-300" aria-hidden="true">→</span>
                    {kkWarmPct && <span className="mt-0.5 text-[11px] font-semibold text-slate-500 tabular-nums">{kkWarmPct}</span>}
                  </div>
                  <div className="rounded-2xl bg-[#F6F7F9] px-2 py-4 ring-1 ring-inset ring-slate-900/[0.04]">
                    <div className="text-[26px] font-semibold tabular-nums text-emerald-600">{formatInt(kikarte.warm_leads)}</div>
                    <div className="mt-0.5 text-[12px] font-medium text-slate-500">Warm</div>
                  </div>
                </div>
              )}
            </Panel>
          </div>

          <div className="space-y-5">
            <Panel
              title="Prioritäten"
              subtitle="Nächste Schritte aus 1-Gehirn"
              action={
                <Link to="/cockpit/gehirn" className="text-[13px] font-medium text-indigo-600 hover:underline">
                  Zur Tafel
                </Link>
              }
            >
              {priorities.length === 0 ? (
                <p className="text-sm text-slate-500">{gehirn ? 'Keine offenen nächsten Schritte.' : 'Lade …'}</p>
              ) : (
                <ul className="space-y-2.5">
                  {priorities.map((p) => (
                    <li key={p.id} className="rounded-xl bg-[#F6F7F9] px-3 py-2.5">
                      <div className="flex items-center gap-2">
                        <span className="rounded-md bg-slate-900 px-1.5 py-0.5 font-mono text-[10.5px] font-bold text-white">
                          #{String(p.nr).padStart(2, '0')}
                        </span>
                        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-slate-900">{p.name}</span>
                        {p.status === 'WARTET_AUF_SAFAK' && (
                          <span className="shrink-0 rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-700 ring-1 ring-inset ring-rose-600/25">
                            Wartet auf Safak
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 text-[12.5px] leading-snug text-slate-600">{p.naechster_schritt}</p>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>

            <Panel
              title="Aktuelle Signale"
              subtitle="Offene Einträge der Signal-Inbox"
              action={
                <Link to="/cockpit/gehirn" className="text-[13px] font-medium text-indigo-600 hover:underline">
                  Inbox
                </Link>
              }
            >
              {signals.length === 0 ? (
                <p className="text-sm text-slate-500">{gehirn ? 'Keine offenen Signale.' : 'Lade …'}</p>
              ) : (
                <ul className="divide-y divide-slate-900/[0.05]">
                  {signals.map((s) => (
                    <li key={s.id} className="py-2.5 first:pt-0 last:pb-0">
                      <div className="flex items-center gap-2 text-[11px] text-slate-500">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold uppercase text-slate-700">
                          {s.typ || 'SIGNAL'}
                        </span>
                        <span className="truncate">{s.absender}</span>
                        <span className="ml-auto shrink-0 tabular-nums">{s.datum ? formatShortDate(s.datum) : ''}</span>
                      </div>
                      <p className="mt-1 text-[13px] font-medium leading-snug text-slate-900">{s.titel}</p>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
        </div>
      </div>
    </div>
  );
}
