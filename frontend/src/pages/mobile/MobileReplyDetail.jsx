import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../../api';

function when(value) {
  if (!value) return '';
  const iso = /Z|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ''
    : d.toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

export default function MobileReplyDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [body, setBody] = useState('');
  const [note, setNote] = useState('');
  const [noteSaved, setNoteSaved] = useState(true);
  const [plan, setPlan] = useState(null); // set while the confirmation dialog is open
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState('');

  const load = useCallback(async () => {
    try {
      const d = await api.get(`/mobile/replies/${id}`);
      setData(d);
      setNote(d.note || '');
    } catch (e) {
      setError(e.message || 'Laden fehlgeschlagen');
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const flash = (msg) => {
    setToast(msg);
    setTimeout(() => setToast(''), 2500);
  };

  const lastInbound = data
    ? [...data.messages].reverse().find((m) => m.direction === 'inbound')
    : null;

  const copyLast = async () => {
    try {
      await navigator.clipboard.writeText(lastInbound ? lastInbound.body : '');
      flash('In die Zwischenablage kopiert');
    } catch {
      flash('Kopieren nicht möglich');
    }
  };

  const saveNote = async () => {
    try {
      await api.patch(`/mobile/replies/${id}`, { note });
      setNoteSaved(true);
      flash('Notiz gespeichert');
    } catch (e) {
      flash(e.message || 'Speichern fehlgeschlagen');
    }
  };

  const setStatus = async (status) => {
    try {
      await api.patch(`/mobile/replies/${id}`, { status });
      flash(status === 'erledigt' ? 'Als erledigt markiert' : 'Wieder geöffnet');
      load();
    } catch (e) {
      flash(e.message || 'Fehlgeschlagen');
    }
  };

  // Step 1: ask the server what WOULD be sent (dry run), then show the dialog.
  const askConfirm = async () => {
    setBusy(true);
    setError('');
    try {
      setPlan(await api.post(`/mobile/replies/${id}/send-preview`, { body }));
    } catch (e) {
      setError(e.message || 'Vorschau nicht möglich');
    } finally {
      setBusy(false);
    }
  };

  // Step 2: only the explicit "Ja, senden" sends, once.
  const reallySend = async () => {
    setBusy(true);
    try {
      await api.post(`/mobile/replies/${id}/send`, { body, confirm: true });
      setPlan(null);
      navigate('/m/replies', { replace: true });
    } catch (e) {
      setPlan(null);
      setError(e.message || 'Senden fehlgeschlagen');
    } finally {
      setBusy(false);
    }
  };

  if (error && !data) {
    return (
      <div className="p-4">
        <Link to="/m/replies" className="text-sm text-teal-600">‹ Zurück</Link>
        <p className="mt-4 text-sm text-red-600">{error}</p>
      </div>
    );
  }
  if (!data) return <p className="p-4 text-sm text-gray-500">Lade …</p>;

  const r = data.reply;
  const done = r.status === 'erledigt';

  return (
    <div className="pb-6">
      <div className="sticky top-0 z-10 border-b border-gray-200 bg-white px-4 pb-3" style={{ paddingTop: 'max(0.75rem, env(safe-area-inset-top))' }}>
        <Link to="/m/replies" className="text-sm text-teal-600">‹ Antworten</Link>
        <h1 className="truncate text-lg font-semibold">{r.from_name || r.company || r.from_email}</h1>
        <p className="truncate text-xs text-gray-500">
          {r.from_email}{r.campaign_name ? ` · ${r.campaign_name}` : ''}
        </p>
      </div>

      <div className="space-y-3 px-4 pt-4">
        {data.messages.map((m, i) => (
          <div
            key={`${m.message_id || i}-${i}`}
            className={`max-w-[92%] rounded-2xl px-3 py-2 text-sm ${
              m.direction === 'inbound'
                ? 'mr-auto rounded-bl-sm bg-white shadow-sm'
                : 'ml-auto rounded-br-sm bg-teal-50'
            }`}
          >
            <div className="mb-1 text-xs text-gray-500">
              {m.direction === 'inbound' ? 'Antwort' : m.kind === 'manual_reply' ? 'Du' : 'Kampagne'} · {when(m.date)}
            </div>
            {m.subject && <div className="mb-1 text-xs font-medium text-gray-700">{m.subject}</div>}
            <div className="whitespace-pre-wrap break-words">{m.body}</div>
            {m.body_truncated && <div className="mt-1 text-xs text-gray-400">… gekürzt</div>}
          </div>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap gap-2 px-4">
        <button type="button" onClick={copyLast} className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm">
          Antwort kopieren
        </button>
        {done ? (
          <button type="button" onClick={() => setStatus('gesehen')} className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm">
            Wieder öffnen
          </button>
        ) : (
          <button type="button" onClick={() => setStatus('erledigt')} className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm">
            Als erledigt markieren
          </button>
        )}
      </div>

      <div className="mt-4 px-4">
        <label className="mb-1 block text-xs font-medium text-gray-600" htmlFor="note">Notiz (nur für dich)</label>
        <textarea
          id="note"
          rows={2}
          value={note}
          onChange={(e) => { setNote(e.target.value); setNoteSaved(false); }}
          className="w-full rounded-lg border-gray-300 text-sm"
        />
        {!noteSaved && (
          <button type="button" onClick={saveNote} className="mt-1 text-sm text-teal-600">Notiz speichern</button>
        )}
      </div>

      <div className="mt-4 px-4">
        <label className="mb-1 block text-xs font-medium text-gray-600" htmlFor="answer">Deine Antwort</label>
        <textarea
          id="answer"
          rows={6}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder="Antwort schreiben …"
          className="w-full rounded-lg border-gray-300 text-base"
        />
        {error && <p className="mt-1 text-sm text-red-600">{error}</p>}
        <button
          type="button"
          disabled={busy || !body.trim()}
          onClick={askConfirm}
          className="mt-2 w-full rounded-lg bg-teal-500 py-3 text-base font-medium text-white disabled:opacity-40"
        >
          Senden …
        </button>
        <p className="mt-1 text-center text-xs text-gray-500">
          Vor dem Senden kommt noch eine Bestätigung.
        </p>
      </div>

      {plan && (
        <div className="fixed inset-0 z-30 flex items-end bg-black/40" role="dialog" aria-modal="true">
          <div className="w-full rounded-t-2xl bg-white p-4" style={{ paddingBottom: 'max(1rem, env(safe-area-inset-bottom))' }}>
            <h2 className="text-lg font-semibold">Wirklich senden?</h2>
            <dl className="mt-3 space-y-1 text-sm">
              <div><dt className="inline text-gray-500">Von: </dt><dd className="inline">{plan.from_inbox.email}</dd></div>
              <div><dt className="inline text-gray-500">An: </dt><dd className="inline">{plan.to}</dd></div>
              <div><dt className="inline text-gray-500">Betreff: </dt><dd className="inline">{plan.subject}</dd></div>
            </dl>
            <p className="mt-3 max-h-40 overflow-y-auto whitespace-pre-wrap rounded-lg bg-gray-50 p-2 text-sm">{body}</p>
            <div className="mt-4 flex gap-2">
              <button type="button" disabled={busy} onClick={() => setPlan(null)} className="flex-1 rounded-lg border border-gray-300 py-3 text-base">
                Abbrechen
              </button>
              <button type="button" disabled={busy} onClick={reallySend} className="flex-1 rounded-lg bg-teal-500 py-3 text-base font-medium text-white disabled:opacity-40">
                {busy ? 'Sende …' : 'Ja, senden'}
              </button>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className="fixed bottom-20 left-1/2 z-40 -translate-x-1/2 rounded-full bg-gray-900 px-4 py-2 text-sm text-white">
          {toast}
        </div>
      )}
    </div>
  );
}
