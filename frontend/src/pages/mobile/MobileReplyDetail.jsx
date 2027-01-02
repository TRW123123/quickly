import { Fragment, useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../../api';
import { useMobileHub } from './MobileShell';
import { useCockpitView, useShellPath } from './cockpitView';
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
    <div className={`space-y-2.5 text-[15px] leading-[1.55] break-words ${className}`}>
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
      className={`max-w-[94%] px-4 py-3.5 ${
        isInbound
          ? 'mobile-card mr-auto rounded-[20px] rounded-tl-[6px] text-slate-900'
          : 'ml-auto rounded-[20px] rounded-tr-[6px] border border-indigo-500/15 bg-[#EEF2FF]/75 text-slate-900'
      }`}
    >
      <div className="mb-1.5 flex items-center justify-between gap-3 text-[12px]">
        <span className={`font-semibold ${isInbound ? 'text-slate-700' : 'text-indigo-900'}`}>
          {isInbound ? 'Antwort' : m.kind === 'manual_reply' ? 'Du' : 'Kampagne'}
        </span>
        <span className="text-slate-400 tabular-nums">{when(m.date)}</span>
      </div>

      {m.subject && (
        <div className="mb-2 text-[12.5px] font-medium text-slate-500">{m.subject}</div>
      )}

      <RichPlainText text={m.body || '(Kein Text)'} />

      {m.body_truncated && (
        <div className="mt-2 text-xs text-slate-400">… Nachricht gekürzt</div>
      )}

      {quoted && (
        <div className="mt-2.5 border-t border-slate-900/[0.06] pt-1">
          <button
            type="button"
            onClick={() => setShowQuoted((v) => !v)}
            className="flex min-h-[44px] items-center gap-1.5 text-[12.5px] font-medium text-slate-500 transition-colors active:text-slate-900"
          >
            <span>{showQuoted ? 'Vorherige Nachricht ausblenden' : 'Vorherige Nachricht anzeigen'}</span>
            <span aria-hidden="true" className="text-[10px]">{showQuoted ? '▴' : '▾'}</span>
          </button>
          {showQuoted && (
            <div className="mt-1 border-l-2 border-slate-200 pl-3 text-slate-500">
              <RichPlainText text={quoted} className="!text-[12.5px] !leading-relaxed text-slate-500" />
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
  const { desktop } = useCockpitView();
  const shellPath = useShellPath();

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
      navigate(shellPath('/m/replies'), { replace: true });
    } catch (e) {
      setPlan(null);
      setError(e.message || 'Senden fehlgeschlagen');
    } finally {
      setBusy(false);
    }
  };

  if (error && !data) {
    return (
      <div className={`mx-auto ${desktop ? 'max-w-3xl' : 'max-w-xl'} p-4`}>
        <Link to={shellPath('/m/replies')} className="inline-flex min-h-[44px] items-center gap-1 text-sm font-medium text-indigo-600">
          <span aria-hidden="true">‹</span>
          <span>Antworten</span>
        </Link>
        <p className="mt-3 rounded-2xl border border-rose-200/80 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          {error}
        </p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className={`mx-auto ${desktop ? 'max-w-3xl' : 'max-w-xl'} px-4 py-12 text-center text-sm text-slate-400`}>
        Lade Verlauf …
      </div>
    );
  }

  const r = data.reply;
  const done = r.status === 'erledigt';
  // Show newest message (the latest reply) at the very top without scrolling.
  const orderedMessages = [...(data.messages || [])]
    .map((m, idx) => ({ m, idx, ts: parseMessageTime(m.date) }))
    .sort((a, b) => (b.ts !== a.ts ? b.ts - a.ts : b.idx - a.idx))
    .map((entry) => entry.m);

  return (
    <div className="pb-10">
      <header
        className="mobile-glass-header sticky top-0 z-20 px-4 pb-3"
        style={{ paddingTop: desktop ? '0.5rem' : 'max(0.5rem, env(safe-area-inset-top))' }}
      >
        <div className={`mx-auto ${desktop ? 'max-w-3xl' : 'max-w-xl'}`}>
          <div className="flex items-center justify-between gap-2">
            <Link
              to={shellPath('/m/replies')}
              className="-ml-1.5 inline-flex min-h-[44px] items-center gap-1 px-1.5 text-[14px] font-medium text-indigo-600 active:opacity-70"
            >
              <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="m15 18-6-6 6-6" />
              </svg>
              <span>Antworten</span>
            </Link>

            {r.is_positive && (
              <span className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-emerald-700">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
                Positiv
              </span>
            )}
          </div>

          <h1 className="truncate text-[19px] font-semibold leading-tight tracking-[-0.02em] text-slate-950">
            {r.from_name || r.company || r.from_email}
          </h1>
          <p className="mt-0.5 truncate text-[12.5px] text-slate-500">
            {r.from_email}
            {r.campaign_name ? ` · ${r.campaign_name}` : ''}
          </p>
        </div>
      </header>

      <div className={`mx-auto ${desktop ? 'max-w-3xl' : 'max-w-xl'} space-y-5 px-4 pt-4`}>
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
            className={`mobile-press min-h-[46px] rounded-2xl border px-3 text-[13.5px] font-semibold disabled:opacity-50 ${
              crmAdded
                ? 'border-emerald-200/80 bg-emerald-50 text-emerald-800'
                : 'border-indigo-500/20 bg-indigo-600/[0.09] text-indigo-700 active:bg-indigo-600/[0.16]'
            }`}
          >
            {crmBusy ? 'Sende …' : crmAdded ? 'Im CRM ✓' : 'Ins CRM'}
          </button>

          {done ? (
            <button
              type="button"
              onClick={() => setStatus('gesehen')}
              className="mobile-press mobile-card min-h-[46px] rounded-2xl px-3 text-[13.5px] font-medium text-slate-800 active:bg-slate-50"
            >
              Öffnen
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setStatus('erledigt')}
              className="mobile-press mobile-card min-h-[46px] rounded-2xl px-3 text-[13.5px] font-medium text-slate-800 active:bg-slate-50"
            >
              Erledigt
            </button>
          )}

          <button
            type="button"
            onClick={copyLast}
            className="mobile-press mobile-card min-h-[46px] rounded-2xl px-3 text-[13.5px] font-medium text-slate-800 active:bg-slate-50"
          >
            Kopieren
          </button>
        </div>

        {/* Internal Note */}
        <section className="mobile-card rounded-[20px] p-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <label className="text-[13px] font-semibold text-slate-800" htmlFor="note">
              Interne Notiz
            </label>
            {!noteSaved && (
              <button
                type="button"
                onClick={saveNote}
                className="min-h-[36px] rounded-xl bg-slate-950 px-3.5 text-xs font-semibold text-white active:opacity-85"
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
            placeholder="Kurze Notiz für dich …"
            className="w-full rounded-2xl border border-slate-900/[0.07] bg-[#F6F7F9] px-3.5 py-2.5 text-[14.5px] text-slate-900 shadow-none placeholder:text-slate-400 focus:border-indigo-500/60 focus:bg-white focus:ring-2 focus:ring-indigo-500/15"
          />
        </section>

        {/* Reply Composer */}
        <section className="mobile-card rounded-[20px] p-4">
          <label className="mb-2 block text-[13px] font-semibold text-slate-800" htmlFor="answer">
            Deine Antwort
          </label>
          <textarea
            id="answer"
            rows={5}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Antwort schreiben …"
            className="w-full rounded-2xl border border-slate-900/[0.07] bg-[#F6F7F9] px-3.5 py-3 text-[15.5px] leading-relaxed text-slate-900 shadow-none placeholder:text-slate-400 focus:border-indigo-500/60 focus:bg-white focus:ring-2 focus:ring-indigo-500/15"
          />
          {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
          <button
            type="button"
            disabled={busy || !body.trim()}
            onClick={askConfirm}
            className="mobile-press mt-3.5 min-h-[48px] w-full rounded-2xl bg-indigo-600 px-4 text-[15px] font-semibold text-white shadow-[0_6px_18px_-6px_rgba(79,70,229,0.55)] active:bg-indigo-700 disabled:opacity-35 disabled:shadow-none"
          >
            {busy ? 'Prüfe …' : 'Vorschau & Senden'}
          </button>
          <p className="mt-2 text-center text-[12px] text-slate-400">
            Vor dem Versand erscheint eine Bestätigung.
          </p>
        </section>
      </div>

      {/* Confirmation Sheet */}
      {plan && (
        <div
          className={`fixed inset-0 z-30 flex bg-slate-950/40 backdrop-blur-[2px] ${desktop ? 'items-center justify-center p-4' : 'items-end'}`}
          role="dialog"
          aria-modal="true"
        >
          <div
            className={`mx-auto w-full max-w-xl bg-white px-5 pt-3 shadow-2xl ${desktop ? 'rounded-[24px]' : 'rounded-t-[24px]'}`}
            style={{ paddingBottom: 'max(1.25rem, env(safe-area-inset-bottom))' }}
          >
            <div className="mx-auto mb-3.5 h-1 w-9 rounded-full bg-slate-300/80" aria-hidden="true" />
            <h2 className="text-[18px] font-semibold tracking-[-0.02em] text-slate-950">
              Wirklich senden?
            </h2>

            <dl className="mt-3 divide-y divide-slate-900/[0.05] rounded-2xl bg-[#F6F7F9] px-3.5 py-1 text-[13.5px]">
              <div className="flex gap-2 py-2">
                <dt className="w-14 shrink-0 text-slate-500">Von</dt>
                <dd className="min-w-0 truncate font-medium text-slate-900">{plan.from_inbox.email}</dd>
              </div>
              <div className="flex gap-2 py-2">
                <dt className="w-14 shrink-0 text-slate-500">An</dt>
                <dd className="min-w-0 truncate font-medium text-slate-900">{plan.to}</dd>
              </div>
              <div className="flex gap-2 py-2">
                <dt className="w-14 shrink-0 text-slate-500">Betreff</dt>
                <dd className="min-w-0 truncate font-medium text-slate-900">{plan.subject}</dd>
              </div>
            </dl>

            <div className="mt-3 max-h-44 overflow-y-auto whitespace-pre-wrap rounded-2xl border border-slate-900/[0.07] bg-white p-3.5 text-[14px] leading-relaxed text-slate-800">
              {body}
            </div>

            <div className="mt-4 flex gap-2.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => setPlan(null)}
                className="mobile-press min-h-[48px] flex-1 rounded-2xl border border-slate-900/[0.1] bg-white text-[15px] font-medium text-slate-700 active:bg-slate-50"
              >
                Abbrechen
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={reallySend}
                className="mobile-press min-h-[48px] flex-1 rounded-2xl bg-indigo-600 text-[15px] font-semibold text-white active:bg-indigo-700 disabled:opacity-40"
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
          className="fixed bottom-20 left-1/2 z-40 -translate-x-1/2 whitespace-nowrap rounded-full bg-slate-950/95 px-4 py-2.5 text-[13.5px] font-medium text-white shadow-lg"
        >
          {toast}
        </div>
      )}
    </div>
  );
}
