import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api';

const FILTERS = [
  { id: 'unanswered', label: 'Unbeantwortet' },
  { id: 'all', label: 'Alle' },
  { id: 'done', label: 'Erledigt' },
];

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

export default function MobileReplies() {
  const [filter, setFilter] = useState('unanswered');
  const [items, setItems] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      const data = await api.get(`/mobile/replies?filter=${filter}`);
      setItems(data.items);
    } catch (e) {
      setError(e.message || 'Laden fehlgeschlagen');
      setItems([]);
    }
  }, [filter]);

  useEffect(() => {
    setItems(null);
    load();
    const t = setInterval(load, 60000);
    const onVisible = () => document.visibilityState === 'visible' && load();
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      clearInterval(t);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [load]);

  return (
    <div>
      <div className="sticky top-0 z-10 border-b border-gray-200 bg-white px-4 pb-3 pt-4" style={{ paddingTop: 'max(1rem, env(safe-area-inset-top))' }}>
        <div className="mb-3 flex items-center justify-between">
          <h1 className="text-lg font-semibold">Antworten</h1>
          <button type="button" onClick={load} className="text-sm text-teal-600">Aktualisieren</button>
        </div>
        <div className="flex gap-2">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilter(f.id)}
              className={`rounded-full px-3 py-1 text-sm ${
                filter === f.id ? 'bg-teal-500 text-white' : 'bg-gray-100 text-gray-700'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="px-4 py-3 text-sm text-red-600">{error}</p>}
      {items === null && <p className="px-4 py-6 text-sm text-gray-500">Lade …</p>}
      {items && items.length === 0 && !error && (
        <p className="px-4 py-10 text-center text-sm text-gray-500">
          {filter === 'unanswered' ? 'Nichts offen. Alles beantwortet.' : 'Keine Antworten.'}
        </p>
      )}
      <ul className="divide-y divide-gray-200 bg-white">
        {(items || []).map((it) => (
          <li key={it.id}>
            <Link to={`/m/replies/${it.id}`} className="block px-4 py-3 active:bg-gray-50">
              <div className="flex items-baseline justify-between gap-3">
                <span className={`truncate ${it.status === 'neu' ? 'font-semibold' : 'font-medium'}`}>
                  {it.from_name || it.company || it.from_email}
                </span>
                <span className="shrink-0 text-xs text-gray-500">{formatWhen(it.received_at)}</span>
              </div>
              <div className="truncate text-xs text-teal-700">{it.campaign_name}</div>
              <div className="truncate text-sm text-gray-600">{it.snippet || it.subject}</div>
              {it.has_note && <span className="mt-1 inline-block text-xs text-amber-600">Notiz</span>}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
