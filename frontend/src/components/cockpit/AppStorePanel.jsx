import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api';

/** App-Kennzahlen aus Google Play und App Store. Genutzt in /m/zahlen (Handy) und /apps (Desktop). */

const PERIODS = [
  { id: '7d', label: '7T' },
  { id: '30d', label: '30T' },
  { id: '90d', label: '90T' },
  { id: 'all', label: 'Alle' },
];

const STORES = [
  { id: 'apple', label: 'App Store', color: '#4F46E5' },
  { id: 'google', label: 'Google Play', color: '#059669' },
];

const int = (v) => (v === undefined || v === null ? '–' : Math.round(v).toLocaleString('de-DE'));
const eur = (v) =>
  v === undefined || v === null ? '–' : v.toLocaleString('de-DE', { style: 'currency', currency: 'EUR' });
const pct = (v) =>
  v === undefined || v === null ? '–' : `${(v * 100).toLocaleString('de-DE', { maximumFractionDigits: 2 })} %`;
const buys = (n) => `${int(n)} ${n === 1 ? 'Kauf' : 'Käufe'}`;
const day = (v) => (v ? new Date(v).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' }) : '–');

const CARD = 'rounded-2xl border border-slate-200/75 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)]';

function Stat({ label, value, hint }) {
  return (
    <div className="min-w-0">
      <div className="truncate text-[11px] text-slate-500">{label}</div>
      <div className="text-[17px] font-semibold tabular-nums text-slate-900">{value}</div>
      {hint && <div className="truncate text-[10.5px] text-slate-400">{hint}</div>}
    </div>
  );
}

function DownloadsChart({ series }) {
  if (!series.length) return null;
  const max = Math.max(...series.map((p) => p.apple + p.google), 1);
  return (
    <section className={`${CARD} p-4`}>
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 className="text-[13px] font-semibold text-slate-800">Downloads je Tag</h2>
        <div className="flex gap-3 text-[11px] text-slate-500">
          {STORES.map((s) => (
            <span key={s.id} className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ background: s.color }} />
              {s.label}
            </span>
          ))}
        </div>
      </div>
      <div className="flex h-28 items-end gap-px">
        {series.map((p) => (
          <div
            key={p.day}
            className="flex h-full min-w-0 flex-1 flex-col justify-end"
            title={`${day(p.day)}: App Store ${p.apple}, Google Play ${p.google}`}
          >
            {STORES.map((s) => (
              <div key={s.id} style={{ height: `${(p[s.id] / max) * 100}%`, background: s.color }} />
            ))}
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[10.5px] tabular-nums text-slate-400">
        <span>{day(series[0].day)}</span>
        <span>max. {int(max)}</span>
        <span>{day(series[series.length - 1].day)}</span>
      </div>
    </section>
  );
}

function StoreBlock({ store, data }) {
  const m = data.metrics;
  const live = data.status === 'Live';
  return (
    <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-3">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="text-[12px] font-semibold" style={{ color: store.color }}>
          {store.label}
          {data.live_version ? ` · ${data.live_version}` : ''}
        </span>
        <span
          className={`rounded-full px-2 py-0.5 text-[10.5px] font-semibold ${
            live ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-900'
          }`}
        >
          {data.pending_version ? `${data.pending_version}: ` : ''}
          {data.status || 'unbekannt'}
        </span>
      </div>
      {(data.data_until || live) && (
        <div className="mt-2 grid grid-cols-3 gap-x-2 gap-y-2">
          <Stat label="Downloads" value={int(m.downloads ?? (data.data_until ? 0 : null))} />
          <Stat
            label="Aktive Geräte"
            value={int(m.active_devices)}
            hint={data.active_as_of ? `Stand ${day(data.active_as_of)}` : null}
          />
          <Stat label="Umsatz" value={eur(m.revenue_eur ?? (data.data_until ? 0 : null))} hint={m.purchases ? buys(m.purchases) : null} />
          <Stat label="Seitenbesuche" value={int(m.store_views)} />
          <Stat
            label="Bewertung"
            value={data.rating_avg ? `${data.rating_avg.toLocaleString('de-DE')} ★` : '–'}
            hint={data.rating_count ? `${data.rating_count} Stimmen` : null}
          />
          {store.id === 'google' ? (
            <Stat label="Abstürze / ANR" value={pct(m.crash_rate)} hint={`ANR ${pct(m.anr_rate)}`} />
          ) : (
            <Stat label="Abstürze" value={int(m.crashes)} />
          )}
          {store.id === 'google' ? (
            <Stat label="Deinstalliert" value={int(m.uninstalls)} />
          ) : (
            <Stat label="Erneut geladen" value={int(m.redownloads)} />
          )}
          <Stat label="Updates" value={int(m.updates)} />
          {store.id === 'apple' && <Stat label="Sitzungen" value={int(m.sessions)} />}
        </div>
      )}
      {data.data_until && (
        <div className="mt-2 text-[10.5px] text-slate-400">Zahlen bis {day(data.data_until)}</div>
      )}
    </div>
  );
}

export default function AppStorePanel({ refreshNonce = 0 }) {
  const [period, setPeriod] = useState('30d');
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setData(await api.get(`/mobile/hub/apps?period=${period}`));
    } catch (e) {
      setError(e?.message || 'App-Zahlen konnten nicht geladen werden.');
    }
  }, [period]);

  useEffect(() => {
    load();
  }, [load, refreshNonce]);

  const released = (data?.apps || []).filter((a) => Object.values(a.stores).some((s) => s.live_version));
  const other = (data?.apps || []).filter((a) => !released.includes(a));
  const names = Object.fromEntries((data?.apps || []).map((a) => [a.app_id, a.name]));
  const t = data?.totals;

  return (
    <div className="space-y-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex gap-1 rounded-xl border border-slate-200/70 bg-slate-100/85 p-0.5">
          {PERIODS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => setPeriod(p.id)}
              aria-pressed={period === p.id}
              className={`min-h-[34px] rounded-[9px] px-3 text-[12px] ${
                period === p.id ? 'bg-white font-semibold text-slate-950 shadow-sm' : 'text-slate-500'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
        {data?.updated_at && (
          <span className="text-[11px] text-slate-400">Abgerufen {day(data.updated_at)}</span>
        )}
      </div>

      {error && <div className={`${CARD} px-4 py-3 text-xs text-rose-800`}>{error}</div>}
      {!data && !error && <div className={`${CARD} px-4 py-6 text-center text-xs text-slate-400`}>Lädt …</div>}

      {t && (
        <section className={`${CARD} grid grid-cols-2 gap-3 p-4 sm:grid-cols-4`}>
          <Stat
            label="Downloads"
            value={int(t.downloads)}
            hint={period === 'all' ? null : `davor ${int(t.downloads_prev)}`}
          />
          <Stat label="Umsatz (Kundenpreis)" value={eur(t.revenue_eur)} hint={buys(t.purchases)} />
          <Stat label="Aktive Geräte" value={int(t.active_devices)} />
          <Stat label="Apps im Store" value={int(released.length)} />
        </section>
      )}

      {data && <DownloadsChart series={data.series} />}

      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        {released.map((app) => (
          <section key={app.app_id} className={`${CARD} space-y-2 p-3.5`}>
            <h2 className="truncate text-[14px] font-semibold text-slate-900">{app.name}</h2>
            {STORES.filter((s) => app.stores[s.id]).map((s) => (
              <StoreBlock key={s.id} store={s} data={app.stores[s.id]} />
            ))}
          </section>
        ))}
      </div>

      {data?.reviews?.length > 0 && (
        <section className={`${CARD} p-4`}>
          <h2 className="mb-2 text-[13px] font-semibold text-slate-800">Rezensionen</h2>
          <ul className="divide-y divide-slate-100">
            {data.reviews.map((r, i) => (
              <li key={`${r.store}-${i}`} className="py-2 text-xs">
                <div className="flex flex-wrap justify-between gap-1 text-slate-500">
                  <span>
                    <span className="text-amber-500">{'★'.repeat(r.rating || 0)}</span> {names[r.app_id] || r.app_id} ·{' '}
                    {r.store === 'apple' ? 'App Store' : 'Google Play'}
                  </span>
                  <span>{day(r.created_at)}</span>
                </div>
                <p className="mt-0.5 text-slate-800">
                  {r.title && <b>{r.title} </b>}
                  {r.body || 'Nur Sterne, kein Text.'}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {other.length > 0 && (
        <section className={`${CARD} p-4`}>
          <h2 className="mb-1.5 text-[13px] font-semibold text-slate-800">Noch nicht veröffentlicht</h2>
          {other.map((app) => (
            <div key={app.app_id} className="flex flex-wrap justify-between gap-1 py-1 text-xs">
              <span className="text-slate-800">{app.name}</span>
              <span className="text-slate-500">
                {STORES.filter((s) => app.stores[s.id])
                  .map((s) => `${s.label}: ${app.stores[s.id].status || 'unbekannt'}`)
                  .join(' · ')}
              </span>
            </div>
          ))}
        </section>
      )}

      {data?.gaps?.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          Letzter Abruf unvollständig: {data.gaps.join(' ')}
        </div>
      )}

      {data && (
        <p className="px-1 text-[11px] leading-relaxed text-slate-400">
          Die Stores liefern Zahlen mit ein bis drei Tagen Verzug. „–“ heißt: der Store liefert dafür (noch) nichts. Apple meldet Nutzung und Abstürze nur von Geräten,
          die das Teilen erlaubt haben, und blendet sehr kleine Mengen aus. Umsatz ist der Preis, den Kunden gezahlt
          haben, vor Store-Anteil und Steuern, in Euro umgerechnet.
        </p>
      )}
    </div>
  );
}
