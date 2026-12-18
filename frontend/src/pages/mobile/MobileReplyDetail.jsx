import { Fragment, useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../../api';
import { useMobileHub } from './MobileShell';
import {
  MOBILE_CACHE_KEYS,
  fetchCached,
  getCached,
  invalidateKey,
  invalidatePrefix,
} from './mobileCache';

const LINK_REGEX = /(https?:\/\/[^\s<>()]+|mailto:[^\s<>()]+)/gi;

function parseMessageTime(value) {
  if (!value) return 0;
  const iso = /Z|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
  const ts = Date.parse(iso);
  return Number.isNaN(ts) ? 0 : ts;
}

function when(value) {
  if (!value) return '';
  const iso = /Z|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`;
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ''
    : d.toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function splitTrailingPunctuation(url) {
  let clean = url;
  let trailing = '';
  while (/[.,;:!?)\]]$/.test(clean)) {
    trailing = clean.slice(-1) + trailing;
    clean = clean.slice(0, -1);
  }
  return [clean, trailing];
}

function linkifyLine(line, keyPrefix) {
  const parts = line.split(LINK_REGEX);
  return parts.map((part, idx) => {
    if (!part) return null;
    if (/^(https?:\/\/|mailto:)/i.test(part)) {
      const [href, trailing] = splitTrailingPunctuation(part);
      return (
        <Fragment key={`${keyPrefix}-${idx}`}>
          <a
            href={href}
            target={href.startsWith('mailto:') ? undefined : '_blank'}
            rel={href.startsWith('mailto:') ? undefined : 'noopener noreferrer'}
            className="break-all font-medium text-indigo-600 underline decoration-indigo-300 underline-offset-2"
          >
            {href}
          </a>
          {trailing}
        </Fragment>
      );
    }
    return <Fragment key={`${keyPrefix}-${idx}`}>{part}</Fragment>;
  });
}

function RichPlainText({ text, className = '' }) {
  const normalized = String(text || '').replace(/\r\n?/g, '\n').trim();
  if (!normalized) return null;
  const paragraphs = normalized.split(/\n{2,}/);

  return (
    <div className={`space-y-2.5 text-[15px] leading-relaxed break-words ${className}`}>
      {paragraphs.map((para, pIdx) => {
        const lines = para.split('\n');
        return (
          <p key={pIdx} className="m-0">
            {lines.map((line, lIdx) => (
              <Fragment key={lIdx}>
                {lIdx > 0 && <br />}
                {linkifyLine(line, `${pIdx}-${lIdx}`)}
              </Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}

function MessageBubble({ m }) {
  const [showQuoted, setShowQuoted] = useState(false);
  const isInbound = m.direction === 'inbound';
  const quoted = (m.quoted_body || '').trim();

  return (
    <article
      className={`max-w-[94%] rounded-2xl px-4 py-3 ${
        isInbound
          ? 'mr-auto rounded-bl-md border border-slate-200/90 bg-white text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.04)]'
          : 'ml-auto rounded-br-md border border-indigo-100 bg-indigo-50/75 text-slate-900'
      }`}
    >
      <div className="mb-1.5 flex items-center justify-between gap-3 text-xs text-slate-500">
        <span className="font-medium text-slate-700">
          {isInbound ? 'Antwort' : m.kind === 'manual_reply' ? 'Du' : 'Kampagne'}
        </span>
        <span className="tabular-nums">{when(m.date)}</span>
      </div>

      {m.subject && (
        <div className="mb-2 text-xs font-medium text-slate-500">{m.subject}</div>
      )}

      <RichPlainText text={m.body || '(Kein Text)'} />

      {m.body_truncated && (
        <div className="mt-2 text-xs text-slate-400">… Nachricht gekürzt</div>
      )}

      {quoted && (
        <div className="mt-2.5 border-t border-slate-100 pt-1">
          <button
            type="button"
            onClick={() => setShowQuoted((v) => !v)}
            className="flex min-h-[40px] items-center gap-1.5 text-xs font-medium text-slate-500 active:text-slate-800"
          >
            <span>{showQuoted ? 'Vorherige Nachricht ausblenden' : 'Vorherige Nachricht anzeigen'}</span>
            <span aria-hidden="true">{showQuoted ? '▴' : '▾'}</span>
          </button>
          {showQuoted && (
            <div className="mt-1 border-l-2 border-slate-200 pl-3 text-xs text-slate-500">
              <RichPlainText text={quoted} className="!text-xs !leading-relaxed text-slate-500" />
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export default function MobileReplyDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { refreshOverview } = useMobileHub();

  const detailKey = MOBILE_CACHE_KEYS.replyDetail(id);
  const [data, setData] = useState(() => getCached(detailKey) ?? null);
  const [error, setError] = useState('');
  const [body, setBody] = useState('');
  const [note, setNote] = useState(() => getCached(detailKey)?.note || '');
  const [noteSaved, setNoteSaved] = useState(true);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [crmBusy, setCrmBusy] = useState(false);
  const [crmAdded, setCrmAdded] = useState(false);
  const [toast, setToast] = useState('');

  const flash = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? '' : cur)), 3000);
  }, []);

  const load = useCallback(async ({ force = false } = {}) => {
    const key = MOBILE_CACHE_KEYS.replyDetail(id);
    const cached = getCached(key);
    if (cached !== undefined) {
      setData(cached);
    }
    try {
      const d = await fetchCached(key, () => api.get(key), { force });
      setData(d);
      setNote(d.note || '');
      setNoteSaved(true);
    } catch (e) {
      setError(e.message || 'Laden fehlgeschlagen');
    }
  }, [id]);

  useEffect(() => {
    load({ force: false });
  }, [load]);

  const lastInbound = data
    ? [...data.messages].reverse().find((m) => m.direction === 'inbound')
    : null;

  const copyLast = async () => {
    try {
      await navigator.clipboard.writeText(lastInbound ? lastInbound.body : '');
      flash('Antwort kopiert');
    } catch {
      flash('Kopieren nicht möglich');
    }
  };

  const saveNote = async () => {
    try {
      await api.patch(`/mobile/replies/${id}`, { note });
      invalidatePrefix(MOBILE_CACHE_KEYS.repliesPrefix);
      setNoteSaved(true);
      flash('Notiz gespeichert');
    } catch (e) {
      flash(e.message || 'Speichern fehlgeschlagen');
    }
  };

  const setStatus = async (status) => {
    try {
      await api.patch(`/mobile/replies/${id}`, { status });
      invalidatePrefix(MOBILE_CACHE_KEYS.repliesPrefix);
      invalidateKey(MOBILE_CACHE_KEYS.overview);
      flash(status === 'erledigt' ? 'Als erledigt markiert' : 'Wieder geöffnet');
      await load({ force: true });
      refreshOverview({ force: true });
    } catch (e) {
      flash(e.message || 'Status-Änderung fehlgeschlagen');
    }
  };

  const sendToCrm = async () => {
    setCrmBusy(true);
    try {
      const res = await api.post(`/mobile/hub/crm/from-reply/${id}`, {});
      if (res?.ok === false) {
        flash(res.warnings?.[0] || 'CRM-Übergabe fehlgeschlagen');
        return;
      }
      invalidatePrefix(MOBILE_CACHE_KEYS.crmPrefix);
      invalidateKey(MOBILE_CACHE_KEYS.overview);
      setCrmAdded(true);
      if (res?.created_contact === false) {
        flash('Bereits im CRM — Aktivität ergänzt');
      } else {
        flash('Ins CRM übernommen');
      }
      refreshOverview({ force: true });
    } catch (e) {
      flash(e.message || 'CRM-Übergabe fehlgeschlagen');
    } finally {
      setCrmBusy(false);
    }
  };

  // Step 1: dry-run preview before sending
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

  // Step 2: explicit confirmation send
  const reallySend = async () => {
    setBusy(true);
    try {
      await api.post(`/mobile/replies/${id}/send`, { body, confirm: true });
      invalidatePrefix(MOBILE_CACHE_KEYS.repliesPrefix);
      invalidateKey(MOBILE_CACHE_KEYS.overview);
      setPlan(null);
      refreshOverview({ force: true });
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
      <div className="mx-auto max-w-xl p-4">
        <Link to="/m/replies" className="inline-flex min-h-[44px] items-center text-sm font-medium text-indigo-600">
          ‹ Antworten
        </Link>
        <p className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">{error}</p>
      </div>
    );
  }

  if (!data) {
    return <p className="p-6 text-center text-sm text-slate-400">Lade Verlauf …</p>;
  }

  const r = data.reply;
  const done = r.status === 'erledigt';
  // Show newest message (the latest reply) at the very top without scrolling.
  const orderedMessages = [...(data.messages || [])]
    .map((m, idx) => ({ m, idx, ts: parseMessageTime(m.date) }))
    .sort((a, b) => (b.ts !== a.ts ? b.ts - a.ts : b.idx - a.idx))
    .map((entry) => entry.m);

  return (
    <div className="pb-8">
      <header
        className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/95 px-4 pb-3 backdrop-blur-sm"
        style={{ paddingTop: 'max(0.5rem, env(safe-area-inset-top))' }}
      >
        <div className="mx-auto max-w-xl">
          <Link
            to="/m/replies"
            className="inline-flex min-h-[40px] items-center gap-1 text-sm font-medium text-indigo-600"
          >
            <span aria-hidden="true">‹</span>
            <span>Antworten</span>
          </Link>
          <div className="flex items-center gap-2">
            <h1 className="truncate text-lg font-semibold text-slate-900">
              {r.from_name || r.company || r.from_email}
            </h1>
            {r.is_positive && (
              <span className="shrink-0 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                Positiv
              </span>
            )}
          </div>
          <p className="truncate text-xs text-slate-500">
            {r.from_email}
            {r.campaign_name ? ` · ${r.campaign_name}` : ''}
          </p>
        </div>
      </header>

      <div className="mx-auto max-w-xl space-y-5 px-4 pt-4">
        {/* Thread bubbles (newest first) */}
        <div className="space-y-3">
          {orderedMessages.map((m, i) => (
            <MessageBubble key={`${m.message_id || i}-${i}`} m={m} />
          ))}
        </div>

        {/* Action buttons */}
        <div className="grid grid-cols-3 gap-2">
          <button
            type="button"
            disabled={crmBusy}
            onClick={sendToCrm}
            className={`min-h-[44px] rounded-xl border px-3 text-sm font-semibold transition-colors disabled:opacity-50 ${
              crmAdded
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : 'border-indigo-200 bg-indigo-50 text-indigo-700 active:bg-indigo-100'
            }`}
          >
            {crmBusy ? 'Sende …' : crmAdded ? 'Im CRM ✓' : 'Ins CRM'}
          </button>

          {done ? (
            <button
              type="button"
              onClick={() => setStatus('gesehen')}
              className="min-h-[44px] rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 active:bg-slate-50"
            >
              Öffnen
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setStatus('erledigt')}
              className="min-h-[44px] rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 active:bg-slate-50"
            >
              Erledigt
            </button>
          )}

          <button
            type="button"
            onClick={copyLast}
            className="min-h-[44px] rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 active:bg-slate-50"
          >
            Kopieren
          </button>
        </div>

        {/* Note */}
        <section className="rounded-2xl border border-slate-200/80 bg-white p-3.5">
          <div className="mb-1.5 flex items-center justify-between">
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-500" htmlFor="note">
              Interne Notiz
            </label>
            {!noteSaved && (
              <button
                type="button"
                onClick={saveNote}
                className="min-h-[36px] rounded-lg bg-slate-900 px-3 text-xs font-semibold text-white"
              >
                Speichern
              </button>
            )}
          </div>
          <textarea
            id="note"
            rows={2}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
              setNoteSaved(false);
            }}
            placeholder="Notiz für dich …"
            className="w-full rounded-xl border-slate-200 bg-slate-50/70 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:ring-indigo-500"
          />
        </section>

        {/* Reply Composer */}
        <section className="rounded-2xl border border-slate-200/80 bg-white p-3.5">
          <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-slate-500" htmlFor="answer">
            Deine Antwort
          </label>
          <textarea
            id="answer"
            rows={5}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Antwort schreiben …"
            className="w-full rounded-xl border-slate-200 bg-slate-50/70 text-base text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:ring-indigo-500"
          />
          {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
          <button
            type="button"
            disabled={busy || !body.trim()}
            onClick={askConfirm}
            className="mt-3 min-h-[48px] w-full rounded-xl bg-indigo-600 px-4 text-base font-semibold text-white transition-colors active:bg-indigo-700 disabled:opacity-40"
          >
            {busy ? 'Prüfe …' : 'Vorschau & Senden'}
          </button>
          <p className="mt-1.5 text-center text-xs text-slate-400">
            Vor dem Versand erscheint eine Bestätigung.
          </p>
        </section>
      </div>

      {/* Confirmation Sheet */}
      {plan && (
        <div className="fixed inset-0 z-30 flex items-end bg-slate-900/40 backdrop-blur-[1px]" role="dialog" aria-modal="true">
          <div
            className="mx-auto w-full max-w-xl rounded-t-2xl bg-white p-5 shadow-xl"
            style={{ paddingBottom: 'max(1.25rem, env(safe-area-inset-bottom))' }}
          >
            <h2 className="text-lg font-semibold text-slate-900">Wirklich senden?</h2>
            <dl className="mt-3 space-y-1 text-sm">
              <div>
                <dt className="inline text-slate-500">Von: </dt>
                <dd className="inline font-medium text-slate-900">{plan.from_inbox.email}</dd>
              </div>
              <div>
                <dt className="inline text-slate-500">An: </dt>
                <dd className="inline font-medium text-slate-900">{plan.to}</dd>
              </div>
              <div>
                <dt className="inline text-slate-500">Betreff: </dt>
                <dd className="inline font-medium text-slate-900">{plan.subject}</dd>
              </div>
            </dl>
            <div className="mt-3 max-h-44 overflow-y-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-800">
              {body}
            </div>
            <div className="mt-4 flex gap-2.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => setPlan(null)}
                className="min-h-[48px] flex-1 rounded-xl border border-slate-200 bg-white text-base font-medium text-slate-700 active:bg-slate-50"
              >
                Abbrechen
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={reallySend}
                className="min-h-[48px] flex-1 rounded-xl bg-indigo-600 text-base font-semibold text-white active:bg-indigo-700 disabled:opacity-40"
              >
                {busy ? 'Sende …' : 'Ja, senden'}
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
