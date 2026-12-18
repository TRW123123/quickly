import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api';
import { MobileHeader, useMobileHub } from './MobileShell';
import { MOBILE_CACHE_KEYS, fetchCached, getCached, isFresh } from './mobileCache';

const FILTERS = [
  { id: 'unanswered', label: 'Offen' },
  { id: 'all', label: 'Alle' },
  { id: 'done', label: 'Erledigt' },
];

const CLASSIFICATION_MAP = {
  interested: { label: 'Interessiert', cls: 'bg-emerald-50 text-emerald-700' },
  meeting_request: { label: 'Termin', cls: 'bg-emerald-50 text-emerald-700' },
  positive: { label: 'Positiv', cls: 'bg-emerald-50 text-emerald-700' },
  referral: { label: 'Weiterleitung', cls: 'bg-indigo-50 text-indigo-700' },
  question: { label: 'Rückfrage', cls: 'bg-indigo-50 text-indigo-700' },
  not_interested: { label: 'Absage', cls: 'bg-slate-100 text-slate-600' },
  unsubscribed: { label: 'Abgemeldet', cls: 'bg-rose-50 text-rose-700' },
  bounce: { label: 'Bounce', cls: 'bg-amber-50 text-amber-800' },
  out_of_office: { label: 'Abwesenheit', cls: 'bg-amber-50 text-amber-800' },
  auto_reply: { label: 'Auto', cls: 'bg-amber-50 text-amber-800' },
  wrong_person: { label: 'Falscher Kontakt', cls: 'bg-slate-100 text-slate-600' },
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

function getClassificationBadge(classification, isPositive) {
  if (classification) {
    const key = String(classification).toLowerCase().trim();
    if (CLASSIFICATION_MAP[key]) return CLASSIFICATION_MAP[key];
    return {
      label: key.replace(/_/g, ' '),
      cls: isPositive ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600',
    };
  }
  return null;
}

export default function MobileReplies() {
  const { refreshOverview } = useMobileHub();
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

  return (
    <div className="pb-6">
      <MobileHeader title="Antworten" onRefresh={handleRefresh} refreshing={loading}>
        <div className="flex items-center justify-between gap-2 px-4 pb-3">
          <div className="flex items-center gap-1.5" role="tablist" aria-label="Antworten-Filter">
            {FILTERS.map((f) => {
              const active = filter === f.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setFilter(f.id)}
                  className={`min-h-[40px] rounded-full px-3.5 text-sm font-medium transition-colors ${
                    active
                      ? 'bg-slate-900 text-white'
                      : 'bg-slate-100 text-slate-600 active:bg-slate-200'
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            role="switch"
            aria-checked={includeAuto}
            onClick={() => setIncludeAuto((v) => !v)}
            className={`flex min-h-[40px] shrink-0 items-center gap-2 rounded-full border px-3 text-xs font-medium transition-colors ${
              includeAuto
                ? 'border-amber-300 bg-amber-50 text-amber-900'
                : 'border-slate-200 bg-white text-slate-600 active:bg-slate-50'
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${includeAuto ? 'bg-amber-500' : 'bg-slate-300'}`}
              aria-hidden="true"
            />
            <span>Auto/Bounces</span>
          </button>
        </div>
      </MobileHeader>

      <div className="mx-auto max-w-xl">
        {error && (
          <div className="mx-4 mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}

        {items === null && (
          <p className="px-4 py-8 text-center text-sm text-slate-400">Lade Antworten …</p>
        )}

        {items && items.length === 0 && !error && (
          <div className="px-6 py-14 text-center">
            <p className="text-sm font-medium text-slate-700">
              {filter === 'unanswered' ? 'Alles beantwortet.' : 'Keine Antworten in dieser Ansicht.'}
            </p>
            {!includeAuto && filter !== 'done' && (
              <p className="mt-1 text-xs text-slate-400">
                Automatische Mails &amp; Bounces sind ausgeblendet.
              </p>
            )}
          </div>
        )}

        {items && items.length > 0 && (
          <ul className="divide-y divide-slate-100 border-b border-slate-200/80 bg-white">
            {items.map((it) => {
              const clsBadge = getClassificationBadge(it.classification, it.is_positive);
              const showPositive = Boolean(it.is_positive) && clsBadge?.label !== 'Positiv';
              const isNew = it.status === 'neu';

              return (
                <li key={it.id}>
                  <Link
                    to={`/m/replies/${it.id}`}
                    className="block min-h-[72px] px-4 py-3.5 transition-colors active:bg-slate-50"
                  >
                    <div className="flex items-baseline justify-between gap-3">
                      <div className="flex min-w-0 items-center gap-2">
                        {isNew && (
                          <span
                            className="h-2 w-2 shrink-0 rounded-full bg-indigo-600"
                            aria-label="Neu"
                          />
                        )}
                        <span
                          className={`truncate text-[15px] text-slate-900 ${
                            isNew ? 'font-semibold' : 'font-medium'
                          }`}
                        >
                          {it.from_name || it.company || it.from_email}
                        </span>
                      </div>
                      <span className="shrink-0 text-xs text-slate-400 tabular-nums">
                        {formatWhen(it.received_at)}
                      </span>
                    </div>

                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                      {it.campaign_name && (
                        <span className="max-w-[200px] truncate text-xs font-medium text-indigo-700">
                          {it.campaign_name}
                        </span>
                      )}
                      {showPositive && (
                        <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                          Positiv
                        </span>
                      )}
                      {clsBadge && (
                        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${clsBadge.cls}`}>
                          {clsBadge.label}
                        </span>
                      )}
                      {it.has_note && (
                        <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                          Notiz
                        </span>
                      )}
                    </div>

                    <p className="mt-1.5 line-clamp-2 text-sm leading-snug text-slate-600">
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
}
