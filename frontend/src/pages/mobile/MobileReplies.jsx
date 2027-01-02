import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, Outlet, useParams } from 'react-router-dom';
import { api } from '../../api';
import { MobileHeader, useMobileHub } from './MobileShell';
import { useCockpitView, useShellPath } from './cockpitView';
import { MOBILE_CACHE_KEYS, fetchCached, getCached, isFresh } from './mobileCache';

const FILTERS = [
  { id: 'unanswered', label: 'Offen' },
  { id: 'all', label: 'Alle' },
  { id: 'done', label: 'Erledigt' },
];

const CLASSIFICATION_MAP = {
  interested: { label: 'Interessiert', dot: 'bg-emerald-500', text: 'text-emerald-700', chip: 'border-emerald-200/80 bg-emerald-50/90 text-emerald-800' },
  meeting_request: { label: 'Termin', dot: 'bg-emerald-500', text: 'text-emerald-700', chip: 'border-emerald-200/80 bg-emerald-50/90 text-emerald-800' },
  positive: { label: 'Positiv', dot: 'bg-emerald-500', text: 'text-emerald-700', chip: 'border-emerald-200/80 bg-emerald-50/90 text-emerald-800' },
  referral: { label: 'Weiterleitung', dot: 'bg-indigo-600', text: 'text-indigo-700', chip: 'border-indigo-200/80 bg-indigo-50/90 text-indigo-800' },
  question: { label: 'Rückfrage', dot: 'bg-indigo-600', text: 'text-indigo-700', chip: 'border-indigo-200/80 bg-indigo-50/90 text-indigo-800' },
  unklassifiziert_echt: { label: 'Offen / Neu', dot: 'bg-indigo-600', text: 'text-indigo-700', chip: 'border-indigo-200/80 bg-indigo-50/90 text-indigo-800' },
  new: { label: 'Offen / Neu', dot: 'bg-indigo-600', text: 'text-indigo-700', chip: 'border-indigo-200/80 bg-indigo-50/90 text-indigo-800' },
  open: { label: 'Offen / Neu', dot: 'bg-indigo-600', text: 'text-indigo-700', chip: 'border-indigo-200/80 bg-indigo-50/90 text-indigo-800' },
  not_interested: { label: 'Absage', dot: 'bg-slate-400', text: 'text-slate-500', chip: 'border-slate-200/80 bg-slate-100/80 text-slate-600' },
  unsubscribed: { label: 'Abgemeldet', dot: 'bg-rose-500', text: 'text-rose-700', chip: 'border-rose-200/80 bg-rose-50/90 text-rose-800' },
  bounce: { label: 'Bounce', dot: 'bg-amber-500', text: 'text-amber-700', chip: 'border-amber-200/80 bg-amber-50/90 text-amber-800' },
  out_of_office: { label: 'Abwesenheit', dot: 'bg-amber-500', text: 'text-amber-700', chip: 'border-amber-200/80 bg-amber-50/90 text-amber-800' },
  auto_reply: { label: 'Auto', dot: 'bg-amber-500', text: 'text-amber-700', chip: 'border-amber-200/80 bg-amber-50/90 text-amber-800' },
  wrong_person: { label: 'Falscher Kontakt', dot: 'bg-slate-400', text: 'text-slate-500', chip: 'border-slate-200/80 bg-slate-100/80 text-slate-600' },
};

export function formatWhen(value) {
  if (!value) return '';
  const iso = /Z|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  return sameDay
    ? d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' });
}

function getClassificationMeta(classification, isPositive, status) {
  if (classification) {
    const key = String(classification).toLowerCase().trim();
    if (CLASSIFICATION_MAP[key]) return CLASSIFICATION_MAP[key];
    return isPositive
      ? {
          label: key.replace(/_/g, ' '),
          dot: 'bg-emerald-500',
          text: 'text-emerald-700',
          chip: 'border-emerald-200/80 bg-emerald-50/90 text-emerald-800',
        }
      : {
          label: key.replace(/_/g, ' '),
          dot: 'bg-slate-400',
          text: 'text-slate-600',
          chip: 'border-slate-200/80 bg-slate-100/80 text-slate-600',
        };
  }
  if (isPositive) {
    return CLASSIFICATION_MAP.positive;
  }
  if (status === 'neu') {
    return CLASSIFICATION_MAP.new;
  }
  return null;
}

export default function MobileReplies() {
  const { refreshOverview } = useMobileHub();
  const { desktop } = useCockpitView();
  const shellPath = useShellPath();
  const { id: activeId } = useParams();
  const [filter, setFilter] = useState('unanswered');
  const [includeAuto, setIncludeAuto] = useState(false);
  const cacheKey = MOBILE_CACHE_KEYS.replies(filter, includeAuto);
  const [items, setItems] = useState(() => {
    const cached = getCached(cacheKey);
    return cached !== undefined ? cached : null;
  });
  const [loading, setLoading] = useState(() => getCached(cacheKey) === undefined);
  const [error, setError] = useState('');
  const activeKeyRef = useRef(cacheKey);
  activeKeyRef.current = cacheKey;

  const load = useCallback(async ({ force = false } = {}) => {
    const key = MOBILE_CACHE_KEYS.replies(filter, includeAuto);
    const cached = getCached(key);
    if (cached !== undefined) {
      setItems(cached);
      if (!force && isFresh(key)) {
        setLoading(false);
        return;
      }
    } else {
      setItems(null);
    }

    setLoading(true);
    setError('');
    try {
      const data = await fetchCached(key, async () => {
        const res = await api.get(key);
        return Array.isArray(res?.items) ? res.items : [];
      }, { force });
      if (activeKeyRef.current === key) {
        setItems(data);
      }
    } catch (e) {
      if (activeKeyRef.current === key) {
        setError(e.message || 'Laden fehlgeschlagen');
        if (cached === undefined) setItems([]);
      }
    } finally {
      if (activeKeyRef.current === key) {
        setLoading(false);
      }
    }
  }, [filter, includeAuto]);

  useEffect(() => {
    load({ force: false });
    const t = setInterval(() => load({ force: false }), 60000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') load({ force: false });
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      clearInterval(t);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [load]);

  const handleRefresh = () => {
    load({ force: true });
    refreshOverview({ force: true });
  };

  const listPane = (
    <div className="pb-8">
      <MobileHeader title="Antworten" onRefresh={handleRefresh} refreshing={loading}>
        <div className="mx-auto flex max-w-xl items-center justify-between gap-2 px-4 pb-3">
          {/* Segmented filter control */}
          <div
            className="inline-flex flex-1 items-center rounded-xl bg-slate-900/[0.055] p-1"
            role="tablist"
            aria-label="Antworten-Filter"
          >
            {FILTERS.map((f) => {
              const active = filter === f.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setFilter(f.id)}
                  className={`min-h-[36px] flex-1 rounded-[9px] px-2.5 text-[13px] transition-all ${
                    active
                      ? 'bg-white font-semibold text-slate-950 shadow-[0_1px_2px_rgba(15,23,42,0.08)]'
                      : 'font-medium text-slate-500 active:text-slate-800'
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>

          {/* Quiet Auto/Bounces toggle */}
          <button
            type="button"
            role="switch"
            aria-checked={includeAuto}
            onClick={() => setIncludeAuto((v) => !v)}
            className={`flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-xl border px-3 text-[12.5px] font-medium transition-colors ${
              includeAuto
                ? 'border-amber-300/90 bg-amber-50 text-amber-900'
                : 'border-slate-900/[0.08] bg-white text-slate-600 active:bg-slate-50'
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full transition-colors ${
                includeAuto ? 'bg-amber-500' : 'bg-slate-300'
              }`}
              aria-hidden="true"
            />
            <span>Auto</span>
          </button>
        </div>
      </MobileHeader>

      <div className="mx-auto max-w-xl px-4 pt-3.5">
        {error && (
          <div className="mb-3 rounded-2xl border border-rose-200/80 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {items === null && (
          <div className="mobile-card divide-y divide-slate-900/[0.05] overflow-hidden rounded-[20px]">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="space-y-2 px-4 py-4">
                <div className="flex items-center justify-between gap-4">
                  <div className="h-4 w-36 animate-pulse rounded bg-slate-200/80" />
                  <div className="h-3 w-10 animate-pulse rounded bg-slate-100" />
                </div>
                <div className="h-3 w-48 animate-pulse rounded bg-slate-100" />
                <div className="h-3.5 w-full animate-pulse rounded bg-slate-100" />
              </div>
            ))}
          </div>
        )}

        {items && items.length === 0 && !error && (
          <div className="mobile-card rounded-[20px] px-6 py-14 text-center">
            <p className="text-[15px] font-semibold text-slate-800">
              {filter === 'unanswered' ? 'Alles beantwortet.' : 'Keine Antworten in dieser Ansicht.'}
            </p>
            {!includeAuto && filter !== 'done' && (
              <p className="mt-1 text-[13px] text-slate-500">
                Automatische Mails &amp; Bounces sind ausgeblendet.
              </p>
            )}
          </div>
        )}

        {items && items.length > 0 && (
          <ul className="mobile-card divide-y divide-slate-900/[0.05] overflow-hidden rounded-[20px]">
            {items.map((it) => {
              const clsMeta = getClassificationMeta(it.classification, it.is_positive, it.status);
              const isNew = it.status === 'neu';
              const sender = it.from_name || it.company || it.from_email;

              return (
                <li key={it.id}>
                  <Link
                    to={shellPath(`/m/replies/${it.id}`)}
                    className={`block min-h-[78px] px-4 py-3.5 transition-colors active:bg-slate-50 ${
                      desktop ? 'hover:bg-slate-50' : ''
                    } ${desktop && String(activeId) === String(it.id) ? 'bg-indigo-50/70' : ''}`}
                  >
                    {/* Top row: Unread dot + Sender + Timestamp */}
                    <div className="flex items-baseline justify-between gap-3">
                      <div className="flex min-w-0 items-center gap-2">
                        {isNew && (
                          <span
                            className={`h-2 w-2 shrink-0 rounded-full ${
                              it.is_positive ? 'bg-emerald-500' : 'bg-indigo-600'
                            }`}
                            aria-label="Neu"
                          />
                        )}
                        <span
                          className={`truncate text-[15px] tracking-[-0.01em] ${
                            isNew ? 'font-semibold text-slate-950' : 'font-semibold text-slate-800'
                          }`}
                        >
                          {sender}
                        </span>
                      </div>
                      <span className="shrink-0 text-[12px] font-medium text-slate-500 tabular-nums">
                        {formatWhen(it.received_at)}
                      </span>
                    </div>

                    {/* Meta row: Campaign · Semantic Classification Chip · Note */}
                    {(it.campaign_name || clsMeta || it.has_note) && (
                      <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px]">
                        {it.campaign_name && (
                          <span className="max-w-[175px] truncate font-medium text-slate-700">
                            {it.campaign_name}
                          </span>
                        )}
                        {clsMeta && (
                          <span
                            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-semibold leading-none ${clsMeta.chip}`}
                          >
                            <span className={`h-1.5 w-1.5 rounded-full ${clsMeta.dot}`} aria-hidden="true" />
                            <span>{clsMeta.label}</span>
                          </span>
                        )}
                        {it.has_note && (
                          <span className="font-medium text-amber-700">· Notiz</span>
                        )}
                      </div>
                    )}

                    {/* Snippet */}
                    <p className="mt-1.5 line-clamp-2 text-[13.5px] leading-[1.45] text-slate-600">
                      {it.snippet || it.subject || 'Ohne Vorschau'}
                    </p>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );

  if (!desktop) return listPane;

  // Desktop: list on the left, thread + composer on the right.
  return (
    <div className="flex min-h-0 flex-1">
      <aside className="flex w-[400px] shrink-0 flex-col overflow-y-auto border-r border-slate-900/[0.07] xl:w-[460px]">
        {listPane}
      </aside>
      <section className="min-w-0 flex-1 overflow-y-auto">
        {activeId ? (
          <div key={activeId}>
            <Outlet />
          </div>
        ) : (
          <div className="flex h-full items-center justify-center px-6 text-center text-[14px] text-slate-400">
            Antwort links auswählen, um den Verlauf zu sehen und zu antworten.
          </div>
        )}
      </section>
    </div>
  );
}
