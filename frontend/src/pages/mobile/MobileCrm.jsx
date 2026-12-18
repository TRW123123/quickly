import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../../api';
import { MobileHeader, useMobileHub } from './MobileShell';
import { formatEur, formatInt, formatShortDate } from './mobileFormat';
import {
  MOBILE_CACHE_KEYS,
  fetchCached,
  getCached,
  invalidateKey,
  invalidatePrefix,
  isFresh,
} from './mobileCache';

const TABS = [
  { id: 'overdue', label: 'Überfällig', countTone: 'rose' },
  { id: 'today', label: 'Heute', countTone: 'amber' },
  { id: 'deals', label: 'Deals', countTone: 'indigo' },
  { id: 'offers', label: 'Angebote', countTone: 'slate' },
];

const STAGE_LABELS = {
  new: 'Neu',
  qualifying: 'Qualifizierung',
  diagnosed: 'Diagnose',
  offer_sent: 'Angebot raus',
  negotiation: 'Verhandlung',
  won: 'Gewonnen',
  lost: 'Verloren',
  versendet: 'Versendet',
  angenommen: 'Angenommen',
  abgelehnt: 'Abgelehnt',
  bezahlt: 'Bezahlt',
};

const ENTITY_LABELS = {
  contact: 'Kontakt',
  deal: 'Deal',
  task: 'Aufgabe',
  offer: 'Angebot',
};

function labelStage(value) {
  if (!value) return '';
  const key = String(value).toLowerCase().trim();
  return STAGE_LABELS[key] || value;
}

function isPastDate(isoDate) {
  if (!isoDate) return false;
  const today = new Date().toISOString().slice(0, 10);
  return String(isoDate).slice(0, 10) < today;
}

function isTodayDate(isoDate) {
  if (!isoDate) return false;
  const today = new Date().toISOString().slice(0, 10);
  return String(isoDate).slice(0, 10) === today;
}

export default function MobileCrm() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { refreshOverview } = useMobileHub();

  const rawTab = searchParams.get('tab') || 'overdue';
  const tab = TABS.some((t) => t.id === rawTab) ? rawTab : 'overdue';
  const cacheKey = MOBILE_CACHE_KEYS.crm(tab);

  const [data, setData] = useState(() => getCached(cacheKey) ?? null);
  const [lastCounts, setLastCounts] = useState(() => getCached(cacheKey)?.counts || null);
  const [loading, setLoading] = useState(() => getCached(cacheKey) === undefined);
  const [error, setError] = useState('');
  const [busyKey, setBusyKey] = useState('');
  const [noteTarget, setNoteTarget] = useState(null); // { entity_type, id, title }
  const [noteText, setNoteText] = useState('');
  const [toast, setToast] = useState('');
  const activeKeyRef = useRef(cacheKey);
  activeKeyRef.current = cacheKey;

  const flash = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? '' : cur)), 2800);
  }, []);

  const load = useCallback(async ({ force = false } = {}) => {
    const key = MOBILE_CACHE_KEYS.crm(tab);
    const cached = getCached(key);
    if (cached !== undefined) {
      setData(cached);
      if (cached?.counts) setLastCounts(cached.counts);
      if (!force && isFresh(key)) {
        setLoading(false);
        return;
      }
    } else {
      setData(null);
    }

    setLoading(true);
    setError('');
    try {
      const res = await fetchCached(key, () => api.get(key), { force });
      if (activeKeyRef.current === key) {
        setData(res);
        if (res?.counts) setLastCounts(res.counts);
      }
    } catch (e) {
      if (activeKeyRef.current === key) {
        setError(e.message || 'CRM konnte nicht geladen werden');
      }
    } finally {
      if (activeKeyRef.current === key) {
        setLoading(false);
      }
    }
  }, [tab]);

  useEffect(() => {
    load({ force: false });
  }, [load]);

  const setTab = (nextTab) => {
    setSearchParams({ tab: nextTab }, { replace: true });
  };

  const runAction = async (item, action, extra = {}) => {
    const key = `${item.entity_type}:${item.id}:${action}:${extra.days || ''}`;
    setBusyKey(key);
    try {
      const res = await api.post('/mobile/hub/crm/action', {
        entity_type: item.entity_type,
        id: String(item.id),
        action,
        ...extra,
      });
      if (res?.ok === false) {
        flash(res.warnings?.[0] || 'Aktion fehlgeschlagen');
        return;
      }
      invalidatePrefix(MOBILE_CACHE_KEYS.crmPrefix);
      invalidateKey(MOBILE_CACHE_KEYS.overview);
      if (action === 'complete') flash('Als erledigt markiert');
      else if (action === 'snooze') flash(`Um +${extra.days}T verschoben`);
      else if (action === 'note') flash('Notiz gespeichert');
      await load({ force: true });
      refreshOverview({ force: true });
    } catch (e) {
      flash(e.message || 'Aktion fehlgeschlagen');
    } finally {
      setBusyKey('');
    }
  };

  const submitNote = async () => {
    if (!noteTarget || !noteText.trim()) return;
    const target = noteTarget;
    const text = noteText.trim();
    setNoteTarget(null);
    setNoteText('');
    await runAction(target, 'note', { note: text });
  };

  const counts = data?.counts || lastCounts || { overdue: 0, today: 0, deals: 0, offers: 0 };
  const items = Array.isArray(data?.items) ? data.items : [];
  const available = data ? data.available !== false : true;

  return (
    <div className="pb-6">
      <MobileHeader
        title="CRM"
        onRefresh={() => {
          load({ force: true });
          refreshOverview({ force: true });
        }}
        refreshing={loading}
      >
        <div
          className="flex gap-1.5 overflow-x-auto px-4 pb-3"
          role="tablist"
          aria-label="CRM-Ansichten"
        >
          {TABS.map((t) => {
            const active = tab === t.id;
            const count = Number(counts[t.id]) || 0;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setTab(t.id)}
                className={`flex min-h-[40px] shrink-0 items-center gap-1.5 rounded-full px-3.5 text-sm font-medium transition-colors ${
                  active
                    ? 'bg-slate-900 text-white'
                    : 'bg-slate-100 text-slate-600 active:bg-slate-200'
                }`}
              >
                <span>{t.label}</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[11px] font-semibold leading-none tabular-nums ${
                    active
                      ? 'bg-white/20 text-white'
                      : count > 0 && t.countTone === 'rose'
                        ? 'bg-rose-100 text-rose-700'
                        : 'bg-slate-200/80 text-slate-700'
                  }`}
                >
                  {formatInt(count)}
                </span>
              </button>
            );
          })}
        </div>
      </MobileHeader>

      <div className="mx-auto max-w-xl">
        {error && (
          <div className="mx-4 mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        {!available && (
          <div className="mx-4 mt-4 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-3 text-sm text-amber-900">
            CRM-Datenbank ist aktuell nicht erreichbar. Bitte später erneut versuchen.
          </div>
        )}

        {!data && loading && (
          <p className="px-4 py-8 text-center text-sm text-slate-400">Lade CRM …</p>
        )}

        {data && available && items.length === 0 && !error && (
          <div className="px-6 py-14 text-center">
            <p className="text-sm font-medium text-slate-700">
              {tab === 'overdue'
                ? 'Nichts überfällig.'
                : tab === 'today'
                  ? 'Heute nichts offen.'
                  : tab === 'deals'
                    ? 'Keine offenen Deals.'
                    : 'Keine offenen Angebote.'}
            </p>
          </div>
        )}

        {available && items.length > 0 && (
          <ul className="divide-y divide-slate-100 border-b border-slate-200/80 bg-white">
            {items.map((item) => {
              const duePast = isPastDate(item.due_date);
              const dueToday = isTodayDate(item.due_date);
              const canAct = item.entity_type === 'contact' || item.entity_type === 'deal' || item.entity_type === 'task';
              const itemBusy = busyKey.startsWith(`${item.entity_type}:${item.id}:`);

              return (
                <li key={`${item.entity_type}-${item.id}`} className="px-4 py-3.5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate text-[15px] font-semibold text-slate-900">
                        {item.title || 'Ohne Namen'}
                      </div>
                      {item.subtitle && (
                        <div className="mt-0.5 truncate text-xs text-slate-500">{item.subtitle}</div>
                      )}
                    </div>
                    {Number(item.value) > 0 && (
                      <span className="shrink-0 text-sm font-bold text-slate-900 tabular-nums">
                        {formatEur(item.value)}
                      </span>
                    )}
                  </div>

                  {/* Metadata row */}
                  <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
                      {ENTITY_LABELS[item.entity_type] || item.entity_type}
                    </span>
                    {item.stage && (
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700">
                        {labelStage(item.stage)}
                      </span>
                    )}
                    {item.status && item.status !== item.stage && (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
                        {labelStage(item.status)}
                      </span>
                    )}
                    {item.channel && (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-500">
                        {item.channel}
                      </span>
                    )}
                    {item.due_date && (
                      <span
                        className={`ml-auto font-semibold tabular-nums ${
                          duePast
                            ? 'text-rose-600'
                            : dueToday
                              ? 'text-amber-700'
                              : 'text-slate-500'
                        }`}
                      >
                        {duePast ? 'Fällig ' : ''}{formatShortDate(item.due_date)}
                      </span>
                    )}
                  </div>

                  {item.next_step && (
                    <p className="mt-2 text-xs leading-snug text-slate-600">
                      <span className="font-medium text-slate-700">Nächster Schritt:</span> {item.next_step}
                    </p>
                  )}

                  {/* 1-Tap Actions */}
                  {canAct && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => runAction(item, 'complete')}
                        className="min-h-[40px] rounded-xl border border-emerald-200 bg-emerald-50 px-3 text-xs font-semibold text-emerald-800 active:bg-emerald-100 disabled:opacity-40"
                      >
                        Erledigt
                      </button>
                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => runAction(item, 'snooze', { days: 1 })}
                        className="min-h-[40px] rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 tabular-nums active:bg-slate-50 disabled:opacity-40"
                      >
                        +1T
                      </button>
                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => runAction(item, 'snooze', { days: 3 })}
                        className="min-h-[40px] rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 tabular-nums active:bg-slate-50 disabled:opacity-40"
                      >
                        +3T
                      </button>
                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => runAction(item, 'snooze', { days: 7 })}
                        className="min-h-[40px] rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 tabular-nums active:bg-slate-50 disabled:opacity-40"
                      >
                        +7T
                      </button>
                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => {
                          setNoteTarget({ entity_type: item.entity_type, id: item.id, title: item.title });
                          setNoteText('');
                        }}
                        className="ml-auto min-h-[40px] rounded-xl border border-slate-200 bg-white px-3 text-xs font-medium text-slate-700 active:bg-slate-50 disabled:opacity-40"
                      >
                        Notiz
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Note Bottom Sheet */}
      {noteTarget && (
        <div className="fixed inset-0 z-30 flex items-end bg-slate-900/40 backdrop-blur-[1px]" role="dialog" aria-modal="true">
          <div
            className="mx-auto w-full max-w-xl rounded-t-2xl bg-white p-5 shadow-xl"
            style={{ paddingBottom: 'max(1.25rem, env(safe-area-inset-bottom))' }}
          >
            <h2 className="truncate text-base font-semibold text-slate-900">
              Notiz · {noteTarget.title}
            </h2>
            <textarea
              rows={3}
              autoFocus
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              placeholder="Kurze Notiz zum Stand …"
              className="mt-3 w-full rounded-xl border-slate-200 bg-slate-50 text-base text-slate-900 focus:border-indigo-500 focus:bg-white focus:ring-indigo-500"
            />
            <div className="mt-4 flex gap-2.5">
              <button
                type="button"
                onClick={() => setNoteTarget(null)}
                className="min-h-[48px] flex-1 rounded-xl border border-slate-200 bg-white text-sm font-medium text-slate-700"
              >
                Abbrechen
              </button>
              <button
                type="button"
                disabled={!noteText.trim()}
                onClick={submitNote}
                className="min-h-[48px] flex-1 rounded-xl bg-indigo-600 text-sm font-semibold text-white disabled:opacity-40"
              >
                Speichern
              </button>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div
          role="status"
          className="fixed bottom-20 left-1/2 z-40 -translate-x-1/2 whitespace-nowrap rounded-full bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-lg"
        >
          {toast}
        </div>
      )}
    </div>
  );
}
