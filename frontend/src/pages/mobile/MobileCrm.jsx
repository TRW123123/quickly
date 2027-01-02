import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../../api';
import { MobileHeader, useMobileHub } from './MobileShell';
import { useCockpitView } from './cockpitView';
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
  hot: 'Heiß',
  warm: 'Warm',
  cold: 'Kalt',
  meeting: 'Meeting',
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

const STAGE_TONES = {
  hot: { dot: 'bg-rose-500', text: 'text-rose-700' },
  warm: { dot: 'bg-amber-500', text: 'text-amber-700' },
  qualifying: { dot: 'bg-amber-500', text: 'text-amber-700' },
  diagnosed: { dot: 'bg-amber-500', text: 'text-amber-700' },
  versendet: { dot: 'bg-amber-500', text: 'text-amber-700' },
  meeting: { dot: 'bg-emerald-500', text: 'text-emerald-700' },
  won: { dot: 'bg-emerald-500', text: 'text-emerald-700' },
  angenommen: { dot: 'bg-emerald-500', text: 'text-emerald-700' },
  bezahlt: { dot: 'bg-emerald-500', text: 'text-emerald-700' },
  lost: { dot: 'bg-slate-400', text: 'text-slate-500' },
  abgelehnt: { dot: 'bg-slate-400', text: 'text-slate-500' },
  cold: { dot: 'bg-slate-400', text: 'text-slate-500' },
  offer_sent: { dot: 'bg-indigo-500', text: 'text-indigo-700' },
  negotiation: { dot: 'bg-indigo-500', text: 'text-indigo-700' },
  new: { dot: 'bg-indigo-500', text: 'text-indigo-700' },
};

function getStageTone(stage, isOverdue) {
  const key = String(stage || '').toLowerCase().trim();
  if (STAGE_TONES[key]) return STAGE_TONES[key];
  if (isOverdue) return { dot: 'bg-rose-500', text: 'text-rose-700' };
  return { dot: 'bg-slate-400', text: 'text-slate-600' };
}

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
  const { desktop } = useCockpitView();
  const wrapCls = desktop ? 'mx-auto max-w-[1600px] lg:px-8' : 'mx-auto max-w-xl';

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
    <div className="pb-8">
      <MobileHeader
        title="CRM"
        onRefresh={() => {
          load({ force: true });
          refreshOverview({ force: true });
        }}
        refreshing={loading}
      >
        <div className={`${wrapCls} px-4 pb-3`}>
          <div
            className={`no-scrollbar flex gap-1 ${desktop ? 'max-w-2xl' : ''} overflow-x-auto rounded-xl bg-slate-900/[0.055] p-1`}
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
                  className={`flex min-h-[38px] shrink-0 flex-1 items-center justify-center gap-1.5 rounded-[9px] px-2.5 text-[13px] transition-all ${
                    active
                      ? 'bg-white font-semibold text-slate-950 shadow-[0_1px_2px_rgba(15,23,42,0.08)]'
                      : 'font-medium text-slate-500 active:text-slate-800'
                  }`}
                >
                  <span>{t.label}</span>
                  <span
                    className={`text-[11.5px] font-semibold tabular-nums ${
                      count > 0 && t.countTone === 'rose'
                        ? 'text-rose-600'
                        : active
                          ? 'text-slate-500'
                          : 'text-slate-400'
                    }`}
                  >
                    {formatInt(count)}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </MobileHeader>

      <div className={`${wrapCls} px-4 pt-3.5`}>
        {error && (
          <div className="mb-3 rounded-2xl border border-rose-200/80 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {!available && (
          <div className="mb-3 rounded-2xl border border-amber-200/80 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            CRM-Datenbank ist aktuell nicht erreichbar. Bitte später erneut versuchen.
          </div>
        )}

        {!data && loading && (
          <div className="space-y-3">
            {[0, 1, 2].map((i) => (
              <div key={i} className="mobile-card space-y-2.5 rounded-[20px] p-4">
                <div className="flex justify-between gap-4">
                  <div className="h-4 w-44 animate-pulse rounded bg-slate-200/80" />
                  <div className="h-4 w-16 animate-pulse rounded bg-slate-100" />
                </div>
                <div className="h-3 w-36 animate-pulse rounded bg-slate-100" />
                <div className="h-9 w-full animate-pulse rounded-xl bg-slate-100/80" />
              </div>
            ))}
          </div>
        )}

        {data && available && items.length === 0 && !error && (
          <div className="mobile-card rounded-[20px] px-6 py-14 text-center">
            <p className="text-[15px] font-semibold text-slate-800">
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
          <ul className={desktop ? 'grid grid-cols-1 items-start gap-3.5 md:grid-cols-2 2xl:grid-cols-3' : 'space-y-3'}>
            {items.map((item) => {
              const duePast = isPastDate(item.due_date);
              const dueToday = isTodayDate(item.due_date);
              const canAct = item.entity_type === 'contact' || item.entity_type === 'deal' || item.entity_type === 'task';
              const itemBusy = busyKey.startsWith(`${item.entity_type}:${item.id}:`);

              const metaParts = [ENTITY_LABELS[item.entity_type] || item.entity_type];
              if (item.status && item.status !== item.stage) metaParts.push(labelStage(item.status));
              if (item.channel) metaParts.push(item.channel);

              const stageTone = getStageTone(item.stage, duePast);
              const showSubtitle = Boolean(
                item.subtitle &&
                  (!item.title ||
                    !String(item.title)
                      .toLowerCase()
                      .includes(String(item.subtitle).trim().toLowerCase()))
              );

              return (
                <li
                  key={`${item.entity_type}-${item.id}`}
                  className="mobile-card rounded-[20px] p-4"
                >
                  {/* Card Header: Title + Value */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate text-[15.5px] font-semibold leading-snug tracking-[-0.01em] text-slate-950">
                        {item.title || 'Ohne Namen'}
                      </div>
                      {showSubtitle && (
                        <div className="mt-0.5 truncate text-[12.5px] text-slate-500">
                          {item.subtitle}
                        </div>
                      )}
                    </div>
                    {Number(item.value) > 0 && (
                      <span className="shrink-0 text-[15px] font-semibold text-slate-950 tabular-nums">
                        {formatEur(item.value)}
                      </span>
                    )}
                  </div>

                  {/* Calm Metadata + Priority Due Date (semantic stage tones) */}
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[12px]">
                    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-slate-500">
                      {item.stage && (
                        <span className={`inline-flex items-center gap-1.5 font-semibold ${stageTone.text}`}>
                          <span className={`h-1.5 w-1.5 rounded-full ${stageTone.dot}`} aria-hidden="true" />
                          <span>{labelStage(item.stage)}</span>
                        </span>
                      )}
                      {item.stage && metaParts.length > 0 && (
                        <span className="text-slate-300" aria-hidden="true">·</span>
                      )}
                      <span className="truncate">{metaParts.join(' · ')}</span>
                    </div>

                    {item.due_date && (
                      <span
                        className={`shrink-0 font-semibold tabular-nums ${
                          duePast
                            ? 'text-rose-600'
                            : dueToday
                              ? 'text-amber-700'
                              : 'text-slate-500'
                        }`}
                      >
                        {duePast ? 'Fällig ' : dueToday ? 'Heute · ' : ''}
                        {formatShortDate(item.due_date)}
                      </span>
                    )}
                  </div>

                  {/* Next Step Callout */}
                  {item.next_step && (
                    <div className="mt-3 rounded-xl bg-[#F6F7F9] px-3 py-2 text-[12.5px] leading-relaxed text-slate-600">
                      <span className="font-semibold text-slate-700">Nächster Schritt:</span>{' '}
                      {item.next_step}
                    </div>
                  )}

                  {/* 1-Tap Actions (all >= 44px touch target) */}
                  {canAct && (
                    <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-slate-900/[0.05] pt-3">
                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => runAction(item, 'complete')}
                        className="mobile-press min-h-[44px] rounded-xl bg-emerald-600/[0.11] px-3.5 text-[13px] font-semibold text-emerald-800 active:bg-emerald-600/[0.18] disabled:opacity-40"
                      >
                        Erledigt
                      </button>

                      {/* Grouped snooze control */}
                      <div
                        className="inline-flex items-center rounded-xl bg-[#F4F5F7] p-0.5 ring-1 ring-inset ring-slate-900/[0.06]"
                        role="group"
                        aria-label="Verschieben"
                      >
                        {[1, 3, 7].map((days) => (
                          <button
                            key={days}
                            type="button"
                            disabled={itemBusy}
                            onClick={() => runAction(item, 'snooze', { days })}
                            className="min-h-[40px] min-w-[40px] rounded-[9px] px-2 text-[12.5px] font-medium text-slate-700 tabular-nums transition-colors active:bg-white disabled:opacity-40"
                          >
                            +{days}T
                          </button>
                        ))}
                      </div>

                      <button
                        type="button"
                        disabled={itemBusy}
                        onClick={() => {
                          setNoteTarget({ entity_type: item.entity_type, id: item.id, title: item.title });
                          setNoteText('');
                        }}
                        className="mobile-press ml-auto min-h-[44px] rounded-xl border border-slate-900/[0.08] bg-white px-3 text-[13px] font-medium text-slate-700 active:bg-slate-50 disabled:opacity-40"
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
        <div
          className={`fixed inset-0 z-30 flex bg-slate-950/40 backdrop-blur-[2px] ${desktop ? 'items-center justify-center p-4' : 'items-end'}`}
          role="dialog"
          aria-modal="true"
        >
          <div
            className={`mx-auto w-full max-w-xl bg-white px-5 pt-3 shadow-2xl ${desktop ? 'rounded-[24px] pb-5' : 'rounded-t-[24px]'}`}
            style={{ paddingBottom: 'max(1.25rem, env(safe-area-inset-bottom))' }}
          >
            <div className="mx-auto mb-3.5 h-1 w-9 rounded-full bg-slate-300/80" aria-hidden="true" />
            <h2 className="truncate text-[17px] font-semibold tracking-[-0.01em] text-slate-950">
              Notiz · {noteTarget.title}
            </h2>
            <textarea
              rows={3}
              autoFocus
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              placeholder="Kurze Notiz zum Stand …"
              className="mt-3 w-full rounded-2xl border border-slate-900/[0.08] bg-[#F6F7F9] px-3.5 py-3 text-[15.5px] text-slate-900 shadow-none placeholder:text-slate-400 focus:border-indigo-500/60 focus:bg-white focus:ring-2 focus:ring-indigo-500/15"
            />
            <div className="mt-4 flex gap-2.5">
              <button
                type="button"
                onClick={() => setNoteTarget(null)}
                className="mobile-press min-h-[48px] flex-1 rounded-2xl border border-slate-900/[0.1] bg-white text-[15px] font-medium text-slate-700 active:bg-slate-50"
              >
                Abbrechen
              </button>
              <button
                type="button"
                disabled={!noteText.trim()}
                onClick={submitNote}
                className="mobile-press min-h-[48px] flex-1 rounded-2xl bg-indigo-600 text-[15px] font-semibold text-white active:bg-indigo-700 disabled:opacity-35"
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
          className="fixed bottom-20 left-1/2 z-40 -translate-x-1/2 whitespace-nowrap rounded-full bg-slate-950/95 px-4 py-2.5 text-[13.5px] font-medium text-white shadow-lg"
        >
          {toast}
        </div>
      )}
    </div>
  );
}
