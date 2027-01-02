import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  addGehirnTimelineEntry,
  getCachedGehirn,
  getGehirn,
  isGehirnFresh,
} from '../../api/cockpit';
import { MobileHeader } from './MobileShell';
import { useCockpitView } from './cockpitView';

const STATUS_TABS = [
  { id: 'all', label: 'Alle' },
  { id: 'AKTIV', label: 'AKTIV' },
  { id: 'WARTET_AUF_SAFAK', label: 'WARTET AUF SAFAK' },
  { id: 'IN_MESSUNG', label: 'IN MESSUNG' },
  { id: 'GESPERRT', label: 'GESPERRT' },
  { id: 'BEERDIGT', label: 'BEERDIGT' },
];

const TYP_FILTERS = [
  { id: 'all', label: 'Alle Typen' },
  { id: 'MILESTONE', label: 'MILESTONE' },
  { id: 'RELEASE', label: 'RELEASE' },
  { id: 'DECISION', label: 'DECISION' },
  { id: 'AUDIT', label: 'AUDIT' },
  { id: 'BLOCKER', label: 'BLOCKER' },
  { id: 'SWARM', label: 'SWARM' },
  { id: 'STRATEGIE', label: 'STRATEGIE' },
  { id: 'MD', label: 'MD' },
];

const STATUS_STYLE = {
  AKTIV: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  WARTET_AUF_SAFAK: 'bg-rose-50 text-rose-700 ring-rose-600/25',
  IN_MESSUNG: 'bg-sky-50 text-sky-700 ring-sky-600/20',
  GESPERRT: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  BEERDIGT: 'bg-slate-100 text-slate-600 ring-slate-500/20',
};

const STATUS_DOT = {
  AKTIV: 'bg-emerald-500',
  WARTET_AUF_SAFAK: 'bg-rose-500',
  IN_MESSUNG: 'bg-sky-500',
  GESPERRT: 'bg-amber-500',
  BEERDIGT: 'bg-slate-400',
};

const STATUS_LABEL = {
  AKTIV: 'AKTIV',
  WARTET_AUF_SAFAK: 'WARTET AUF SAFAK',
  IN_MESSUNG: 'IN MESSUNG',
  GESPERRT: 'GESPERRT',
  BEERDIGT: 'BEERDIGT',
};

const TYP_STYLE = {
  MILESTONE: 'bg-teal-50 text-teal-700 ring-teal-600/20',
  BLOCKER: 'bg-rose-50 text-rose-700 ring-rose-600/25',
  SWARM: 'bg-violet-50 text-violet-700 ring-violet-600/20',
  MD: 'bg-slate-100 text-slate-700 ring-slate-500/20',
  STRATEGIE: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20',
  AUDIT: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  DECISION: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
  RELEASE: 'bg-sky-50 text-sky-700 ring-sky-600/20',
};

const TYP_DOT = {
  MILESTONE: 'bg-teal-500',
  BLOCKER: 'bg-rose-500',
  SWARM: 'bg-violet-500',
  MD: 'bg-slate-400',
  STRATEGIE: 'bg-indigo-500',
  AUDIT: 'bg-amber-500',
  DECISION: 'bg-emerald-500',
  RELEASE: 'bg-sky-500',
};

const SIGNAL_TYP_STYLE = {
  HERMES: 'bg-indigo-50 text-indigo-700 ring-indigo-600/20',
  HEARTBEAT: 'bg-rose-50 text-rose-700 ring-rose-600/25',
  CODEX: 'bg-violet-50 text-violet-700 ring-violet-600/20',
  CLAUDE: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  ANTIGRAVITY: 'bg-sky-50 text-sky-700 ring-sky-600/20',
  BLOCKER: 'bg-rose-50 text-rose-700 ring-rose-600/25',
  MILESTONE: 'bg-teal-50 text-teal-700 ring-teal-600/20',
  SIGNAL: 'bg-slate-100 text-slate-700 ring-slate-500/20',
};

const SIGNAL_STATUS_STYLE = {
  offen: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  blocked: 'bg-rose-50 text-rose-700 ring-rose-600/25',
  delegiert: 'bg-sky-50 text-sky-700 ring-sky-600/20',
  done: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20',
};

const SIGNAL_FILTERS = [
  { id: 'all', label: 'Alle' },
  { id: 'HERMES', label: 'Hermes' },
  { id: 'HEARTBEAT', label: 'Heartbeat' },
  { id: 'CODEX', label: 'Codex' },
  { id: 'CLAUDE', label: 'Claude' },
];

const ANCHOR_STYLE = {
  REPO: 'bg-indigo-50 text-indigo-700 ring-indigo-500/20',
  DB: 'bg-emerald-50 text-emerald-700 ring-emerald-500/20',
  URL: 'bg-sky-50 text-sky-700 ring-sky-500/20',
  ORDNER: 'bg-amber-50 text-amber-800 ring-amber-500/20',
  DATEI: 'bg-slate-100 text-slate-700 ring-slate-500/20',
  SHEET: 'bg-teal-50 text-teal-700 ring-teal-500/20',
};

function formatDateDE(iso) {
  if (!iso || iso.length < 10) return iso || '—';
  return `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}`;
}

function todayIsoLocal() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function formatNr(nr) {
  return `#${String(nr).padStart(2, '0')}`;
}

function isExternalUrl(value) {
  return typeof value === 'string' && /^https?:\/\//i.test(value.trim());
}

function LiveSchalterStrip({ liveSchalter, counts, githubSync }) {
  if (!liveSchalter) return null;
  const bauStopp = Boolean(liveSchalter.bau_stopp);
  const s21An = Array.isArray(liveSchalter.s21_an) ? liveSchalter.s21_an : [];
  const s21Gesperrt = Array.isArray(liveSchalter.s21_s9_gesperrt)
    ? liveSchalter.s21_s9_gesperrt
    : [];

  return (
    <section
      aria-label="Live-Schalter 1-Gehirn-System"
      className="relative overflow-hidden rounded-[22px] bg-[#0B0F19] px-4 py-3.5 text-white ring-1 ring-white/[0.08]"
      style={{ boxShadow: 'var(--m-shadow-hero)' }}
    >
      <div
        className="pointer-events-none absolute -right-12 -top-14 h-36 w-36 rounded-full bg-indigo-400/[0.12] blur-3xl"
        aria-hidden="true"
      />

      <div className="relative flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${bauStopp ? 'bg-rose-400' : 'bg-emerald-400'}`}
            aria-hidden="true"
          />
          <span className="text-[12px] font-semibold tracking-[-0.01em] text-white">
            {bauStopp
              ? `BAU-STOPP AN${liveSchalter.bau_stopp_bis ? ` · bis ${formatDateDE(liveSchalter.bau_stopp_bis)}` : ''}`
              : 'BAU-STOPP AUS'}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          {githubSync && (
            <span
              className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                githubSync.live
                  ? 'bg-emerald-400/15 text-emerald-300'
                  : 'bg-white/[0.08] text-slate-300'
              }`}
            >
              {githubSync.live ? 'GitHub Live' : 'Lokaler Seed'}
            </span>
          )}
          <span className="rounded-md bg-white/[0.08] px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-slate-200">
            GUARD: {liveSchalter.guard_modus || 'warn'}
          </span>
          <span className="rounded-md bg-white/[0.08] px-2 py-0.5 text-[10.5px] font-semibold text-slate-300">
            Cloud: {liveSchalter.cloud_fabriken || 'AUS'}
          </span>
        </div>
      </div>

      {/* S21 Live Channels */}
      <div className="relative mt-2.5 flex flex-wrap items-center gap-1.5 text-[10.5px]">
        <span className="font-medium text-slate-400">S21 AN:</span>
        {s21An.map((handle) => (
          <span
            key={handle}
            className="rounded-full bg-emerald-400/15 px-2 py-0.5 font-semibold text-emerald-300 ring-1 ring-emerald-400/20"
          >
            @{handle}
          </span>
        ))}
        {s21Gesperrt.length > 0 && (
          <span className="rounded-full bg-rose-400/15 px-2 py-0.5 font-medium text-rose-200 ring-1 ring-rose-400/20 tabular-nums">
            {s21Gesperrt.length} Kanäle gesperrt
          </span>
        )}
      </div>

      {/* Totals strip */}
      {counts && (
        <div className="relative mt-3 grid grid-cols-4 gap-2 border-t border-white/[0.08] pt-2.5 tabular-nums">
          <div>
            <div className="text-[10px] text-slate-400">Projekte</div>
            <div className="text-[15px] font-semibold text-white">{counts.total}</div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">Anker</div>
            <div className="text-[15px] font-semibold text-white">{counts.anchors_total}</div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">Log</div>
            <div className="text-[15px] font-semibold text-white">{counts.timeline_total}</div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">Signale</div>
            <div className="text-[15px] font-semibold text-white">
              {counts.eingang_total ?? 0}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

function SignalInboxView({ signals, searchText, typFilter, onTypFilterChange, desktop = false }) {
  const [expandedIds, setExpandedIds] = useState({});

  const toggleExpand = (id) => {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const filtered = useMemo(() => {
    const q = (searchText || '').trim().toLowerCase();
    return (Array.isArray(signals) ? signals : []).filter((s) => {
      if (typFilter !== 'all' && String(s.typ || '').toUpperCase() !== typFilter) {
        return false;
      }
      if (q) {
        const hay = [
          s.titel,
          s.auszug,
          s.inhalt,
          s.absender,
          s.typ,
          s.status,
          s.projekt_id,
          s.datei,
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [signals, searchText, typFilter]);

  return (
    <div className="space-y-2.5">
      {/* Typ filter pills for Signal-Inbox */}
      <div className="no-scrollbar flex items-center gap-1.5 overflow-x-auto pb-0.5">
        {SIGNAL_FILTERS.map((sf) => {
          const active = typFilter === sf.id;
          return (
            <button
              key={sf.id}
              type="button"
              onClick={() => onTypFilterChange(sf.id)}
              aria-pressed={active}
              className={`min-h-[30px] shrink-0 rounded-lg border px-2.5 text-[11px] font-semibold transition-colors ${
                active
                  ? 'border-slate-900 bg-slate-900 text-white'
                  : 'border-slate-200/80 bg-white text-slate-600 active:bg-slate-50'
              }`}
            >
              {sf.label}
            </button>
          );
        })}
      </div>

      <div className={desktop ? 'grid grid-cols-1 items-start gap-3 lg:grid-cols-2 2xl:grid-cols-3' : 'space-y-2.5'}>
      {filtered.length === 0 ? (
        <div className="rounded-2xl border border-slate-200/75 bg-white px-4 py-8 text-center">
          <p className="text-sm font-semibold text-slate-700">
            Keine Signale in der Inbox
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Offene Berichte aus <span className="font-mono">eingang/*.md</span> erscheinen hier automatisch.
          </p>
        </div>
      ) : (
        filtered.map((sig) => {
          const isOpen = Boolean(expandedIds[sig.id]);
          const typCls = SIGNAL_TYP_STYLE[sig.typ] || SIGNAL_TYP_STYLE.SIGNAL;
          const stCls = SIGNAL_STATUS_STYLE[sig.status] || SIGNAL_STATUS_STYLE.offen;
          return (
            <article
              key={sig.id}
              className="rounded-2xl border border-slate-200/75 bg-white p-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <span
                  className={`rounded-md px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ring-1 ring-inset ${typCls}`}
                >
                  {sig.typ || 'SIGNAL'}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${stCls}`}
                >
                  {sig.status || 'offen'}
                </span>
                {sig.projekt_id && (
                  <span className="rounded-md bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                    {sig.projekt_id}
                  </span>
                )}
                <span className="ml-auto text-[11px] font-semibold text-slate-500 tabular-nums">
                  {formatDateDE(sig.datum)}
                </span>
              </div>

              <h3 className="mt-2 text-[14px] font-semibold leading-snug text-slate-950">
                {sig.titel}
              </h3>

              <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-slate-400">
                <span>Absender: <strong className="font-medium text-slate-600">{sig.absender}</strong></span>
                <span aria-hidden="true">·</span>
                <span className="truncate font-mono text-[10.5px]">{sig.datei}</span>
              </div>

              {sig.auszug && !isOpen && (
                <p className="mt-2 line-clamp-3 text-[12.5px] leading-relaxed text-slate-600">
                  {sig.auszug}
                </p>
              )}

              {isOpen && (
                <div className="mt-2.5 rounded-xl border border-slate-200/80 bg-slate-50/80 p-3">
                  <pre className="whitespace-pre-wrap break-words font-sans text-[12px] leading-relaxed text-slate-700">
                    {sig.inhalt}
                  </pre>
                </div>
              )}

              <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-slate-100 pt-2">
                <button
                  type="button"
                  onClick={() => toggleExpand(sig.id)}
                  aria-expanded={isOpen}
                  className="inline-flex min-h-[32px] items-center rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-semibold text-slate-700 active:bg-slate-50"
                >
                  {isOpen ? 'Volltext einklappen ▲' : 'Volltext anzeigen ▼'}
                </button>
                {sig.html_url && isExternalUrl(sig.html_url) && (
                  <a
                    href={sig.html_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex min-h-[32px] items-center rounded-lg bg-indigo-50 px-2.5 text-[11px] font-semibold text-indigo-700 active:bg-indigo-100"
                  >
                    GitHub ↗
                  </a>
                )}
              </div>
            </article>
          );
        })
      )}
      </div>
    </div>
  );
}

function ProjectDetailView({ projekt, onBack, onTimelineAdded }) {
  const [copiedIdx, setCopiedIdx] = useState(null);
  const [formOpen, setFormOpen] = useState(false);
  const [typ, setTyp] = useState('DECISION');
  const [datum, setDatum] = useState(todayIsoLocal);
  const [titel, setTitel] = useState('');
  const [zusammenfassung, setZusammenfassung] = useState('');
  const [quelle, setQuelle] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [submitSuccess, setSubmitSuccess] = useState('');

  const handleCopy = async (text, idx) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx((cur) => (cur === idx ? null : cur)), 1600);
    } catch {
      // Fallback: ignore if clipboard blocked
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (titel.trim().length < 2) {
      setSubmitError('Bitte einen kurzen Titel (mind. 2 Zeichen) angeben.');
      return;
    }
    setSubmitting(true);
    setSubmitError('');
    setSubmitSuccess('');
    try {
      const res = await addGehirnTimelineEntry({
        projekt_id: projekt.id,
        datum,
        typ,
        titel: titel.trim(),
        zusammenfassung: zusammenfassung.trim(),
        quelle: quelle.trim() || 'quickly:/m/gehirn',
        author_modell: 'safak',
      });
      if (!res || res.ok !== true || res.persisted_to !== 'postgres') {
        throw new Error(
          'Meilenstein wurde nicht dauerhaft in Postgres gespeichert. Bitte erneut versuchen.'
        );
      }
      setTitel('');
      setZusammenfassung('');
      setQuelle('');
      setFormOpen(false);
      setSubmitSuccess('Meilenstein gespeichert.');
      onTimelineAdded();
    } catch (err) {
      setSubmitError(err?.message || 'Eintrag konnte nicht gespeichert werden.');
    } finally {
      setSubmitting(false);
    }
  };

  const statusCls = STATUS_STYLE[projekt.status] || STATUS_STYLE.AKTIV;
  const statusDot = STATUS_DOT[projekt.status] || STATUS_DOT.AKTIV;

  return (
    <div className="space-y-3.5">
      {/* Back bar */}
      <button
        type="button"
        onClick={onBack}
        className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-slate-200/80 bg-white px-3 text-xs font-semibold text-slate-700 shadow-[0_1px_2px_rgba(15,23,42,0.03)] active:bg-slate-50"
      >
        <span aria-hidden="true">←</span>
        Alle Projekte
      </button>

      {/* Project Overview Card */}
      <section className="rounded-2xl border border-slate-200/75 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_12px_-4px_rgba(15,23,42,0.04)]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-lg bg-slate-900 px-2 py-0.5 font-mono text-[11.5px] font-bold text-white tabular-nums">
            {formatNr(projekt.nr)}
          </span>
          <span className="font-mono text-[11px] font-medium text-slate-400">
            {projekt.id}
          </span>
          <span
            className={`ml-auto inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10.5px] font-semibold ring-1 ring-inset ${statusCls}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${statusDot}`} aria-hidden="true" />
            {STATUS_LABEL[projekt.status] || projekt.status}
          </span>
        </div>

        <h2 className="mt-2.5 text-[18px] font-semibold leading-snug tracking-[-0.02em] text-slate-950">
          {projekt.name}
        </h2>

        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-slate-500">
          <span>{projekt.kategorie}</span>
          {projekt.owner_modell && (
            <>
              <span aria-hidden="true">·</span>
              <span className="font-medium text-slate-700">Owner: {projekt.owner_modell}</span>
            </>
          )}
        </div>

        {projekt.kurzstand && (
          <p className="mt-3 rounded-xl bg-slate-50/90 px-3 py-2.5 text-[13px] leading-relaxed text-slate-700 ring-1 ring-slate-200/60">
            {projekt.kurzstand}
          </p>
        )}

        {projekt.naechster_schritt && (
          <div className="mt-2.5 rounded-xl bg-indigo-50/80 px-3 py-2.5 text-[12.5px] leading-relaxed text-indigo-950 ring-1 ring-indigo-200/80">
            <span className="block text-[10px] font-bold uppercase tracking-wide text-indigo-600">
              Nächster Schritt
            </span>
            <span className="mt-0.5 block font-medium">{projekt.naechster_schritt}</span>
          </div>
        )}
      </section>

      {/* Rohdaten-Anker (Zeiger statt Kopien) */}
      <section className="rounded-2xl border border-slate-200/75 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[13.5px] font-semibold text-slate-900">
            Rohdaten-Anker
          </h3>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-semibold text-slate-600 tabular-nums">
            {projekt.daten_anker?.length || 0} Zeiger
          </span>
        </div>
        <p className="mt-0.5 text-[11px] text-slate-400">
          Originale liegen genau dort — keine Duplikate
        </p>

        {(!projekt.daten_anker || projekt.daten_anker.length === 0) ? (
          <p className="mt-3 text-xs text-slate-400">Keine Daten-Anker hinterlegt.</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {projekt.daten_anker.map((anker, idx) => {
              const badgeCls = ANCHOR_STYLE[anker.typ] || ANCHOR_STYLE.DATEI;
              const external = isExternalUrl(anker.pfad_oder_url);
              return (
                <li
                  key={`${anker.label}-${idx}`}
                  className="rounded-xl border border-slate-200/70 bg-slate-50/60 p-2.5"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded-md px-1.5 py-0.5 text-[9.5px] font-bold uppercase tracking-wide ring-1 ring-inset ${badgeCls}`}
                        >
                          {anker.typ}
                        </span>
                        <span className="text-[12.5px] font-semibold text-slate-900">
                          {anker.label}
                        </span>
                      </div>
                      <div className="mt-1 break-all font-mono text-[11px] text-slate-600">
                        {anker.pfad_oder_url}
                      </div>
                      {anker.umfang && (
                        <div className="mt-0.5 text-[11px] text-slate-400">
                          {anker.umfang}
                        </div>
                      )}
                    </div>

                    {external ? (
                      <a
                        href={anker.pfad_oder_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex min-h-[34px] shrink-0 items-center rounded-lg bg-indigo-600 px-2.5 text-[11px] font-semibold text-white active:bg-indigo-700"
                      >
                        Öffnen ↗
                      </a>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleCopy(anker.pfad_oder_url, idx)}
                        className="inline-flex min-h-[34px] shrink-0 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-semibold text-slate-700 active:bg-slate-100"
                      >
                        {copiedIdx === idx ? 'Kopiert ✓' : 'Kopieren'}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* Strategie- & Entscheidungs-Zeitstrahl */}
      <section className="rounded-2xl border border-slate-200/75 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="text-[13.5px] font-semibold text-slate-900">
              Strategie- &amp; Entscheidungs-Zeitstrahl
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Chronologisch · neueste Meilensteine zuerst
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setFormOpen((prev) => !prev);
              setSubmitError('');
              setSubmitSuccess('');
            }}
            className="min-h-[38px] shrink-0 rounded-xl bg-slate-900 px-3 text-[11.5px] font-semibold text-white active:bg-slate-800"
          >
            {formOpen ? 'Abbrechen' : '+ Eintrag'}
          </button>
        </div>

        {submitSuccess && (
          <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
            {submitSuccess}
          </div>
        )}

        {/* Inline + Eintrag Form */}
        {formOpen && (
          <form
            onSubmit={handleSubmit}
            className="mt-3 space-y-2.5 rounded-xl border border-indigo-200/80 bg-indigo-50/40 p-3"
          >
            <div className="grid grid-cols-2 gap-2">
              <label className="block">
                <span className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-600">
                  Typ
                </span>
                <select
                  value={typ}
                  onChange={(e) => setTyp(e.target.value)}
                  className="mt-1 min-h-[40px] w-full rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-800 focus:border-indigo-400 focus:outline-none"
                >
                  {TYP_FILTERS.filter((t) => t.id !== 'all').map((t) => (
                    <option key={t.id} value={t.id}>
                      [{t.label}]
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-600">
                  Datum
                </span>
                <input
                  type="date"
                  value={datum}
                  onChange={(e) => setDatum(e.target.value)}
                  required
                  className="mt-1 min-h-[40px] w-full rounded-xl border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-800 tabular-nums focus:border-indigo-400 focus:outline-none"
                />
              </label>
            </div>

            <label className="block">
              <span className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-600">
                Meilenstein-Titel
              </span>
              <input
                type="text"
                value={titel}
                onChange={(e) => setTitel(e.target.value)}
                placeholder="z.B. Welle-1-Posts live geschaltet"
                required
                minLength={2}
                maxLength={200}
                className="mt-1 min-h-[42px] w-full rounded-xl border border-slate-200 bg-white px-3 text-[13px] text-slate-900 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
              />
            </label>

            <label className="block">
              <span className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-600">
                Zusammenfassung
              </span>
              <textarea
                rows={3}
                value={zusammenfassung}
                onChange={(e) => setZusammenfassung(e.target.value)}
                placeholder="Was wurde entschieden, gemessen oder geändert?"
                maxLength={2000}
                className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-[13px] text-slate-900 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
              />
            </label>

            <label className="block">
              <span className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-600">
                Quelle / Pfad (optional)
              </span>
              <input
                type="text"
                value={quelle}
                onChange={(e) => setQuelle(e.target.value)}
                placeholder="z.B. VERLAUF.md oder GitHub PR #12"
                maxLength={500}
                className="mt-1 min-h-[40px] w-full rounded-xl border border-slate-200 bg-white px-3 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none"
              />
            </label>

            {submitError && (
              <div className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-xs font-medium text-rose-700 ring-1 ring-rose-200">
                {submitError}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="min-h-[44px] w-full rounded-xl bg-indigo-600 px-4 text-xs font-semibold text-white shadow-sm active:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? 'Speichert …' : 'Meilenstein speichern'}
            </button>
          </form>
        )}

        {/* Vertical Timeline */}
        {(!projekt.timeline || projekt.timeline.length === 0) ? (
          <p className="mt-4 text-xs text-slate-400">
            Noch keine Einträge im Zeitstrahl.
          </p>
        ) : (
          <ol className="relative mt-4 space-y-4 border-l-2 border-slate-200/80 pl-4">
            {projekt.timeline.map((item, idx) => {
              const badgeCls = TYP_STYLE[item.typ] || TYP_STYLE.MD;
              const dotCls = TYP_DOT[item.typ] || TYP_DOT.MD;
              return (
                <li key={`${item.datum}-${item.titel}-${idx}`} className="relative">
                  <span
                    className={`absolute -left-[22px] top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-white ${dotCls}`}
                    aria-hidden="true"
                  />
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`rounded-md px-1.5 py-0.5 text-[10px] font-bold tracking-wide ring-1 ring-inset ${badgeCls}`}
                    >
                      [{item.typ}]
                    </span>
                    <span className="text-[11px] font-semibold text-slate-500 tabular-nums">
                      {formatDateDE(item.datum)}
                    </span>
                    {item.author_modell && item.author_modell !== 'system' && (
                      <span className="text-[10.5px] text-slate-400">
                        · {item.author_modell}
                      </span>
                    )}
                  </div>
                  <h4 className="mt-1 text-[13.5px] font-semibold leading-snug text-slate-900">
                    {item.titel}
                  </h4>
                  {item.zusammenfassung && (
                    <p className="mt-1 text-[12.5px] leading-relaxed text-slate-600">
                      {item.zusammenfassung}
                    </p>
                  )}
                  {item.quelle && (
                    <div className="mt-1 break-all font-mono text-[10.5px] text-slate-400">
                      Quelle: {item.quelle}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </section>
    </div>
  );
}

function ProjectCard({ p, onSelect }) {
  const stCls = STATUS_STYLE[p.status] || STATUS_STYLE.AKTIV;
  const stDot = STATUS_DOT[p.status] || STATUS_DOT.AKTIV;
  const latest = p.timeline?.[0] || null;
  const latestTypCls = latest
    ? TYP_STYLE[latest.typ] || TYP_STYLE.MD
    : '';

  return (
    <button
      type="button"
      onClick={() => onSelect(p.id)}
      className="block w-full rounded-2xl border border-slate-200/75 bg-white p-3.5 text-left shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition-colors active:bg-slate-50/90"
    >
      <div className="flex items-center gap-2">
        <span className="rounded-md bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] font-bold text-white tabular-nums">
          {formatNr(p.nr)}
        </span>
        <span className="min-w-0 flex-1 truncate text-[14px] font-semibold tracking-[-0.01em] text-slate-950">
          {p.name}
        </span>
        <span
          className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${stCls}`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${stDot}`}
            aria-hidden="true"
          />
          {STATUS_LABEL[p.status] || p.status}
        </span>
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-slate-400">
        <span>{p.kategorie}</span>
        {p.owner_modell && (
          <>
            <span aria-hidden="true">·</span>
            <span className="text-slate-500">{p.owner_modell}</span>
          </>
        )}
      </div>

      {p.kurzstand && (
        <p className="mt-2 line-clamp-2 text-[12px] leading-relaxed text-slate-600">
          {p.kurzstand}
        </p>
      )}

      {p.naechster_schritt && (
        <div className="mt-2 rounded-lg bg-indigo-50/75 px-2.5 py-1.5 text-[11.5px] leading-snug text-indigo-950 ring-1 ring-indigo-200/70">
          <span className="font-bold text-indigo-700">Nächster Schritt: </span>
          <span>{p.naechster_schritt}</span>
        </div>
      )}

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2">
        {latest ? (
          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            <span
              className={`shrink-0 rounded px-1.5 py-0.5 text-[9.5px] font-bold ring-1 ring-inset ${latestTypCls}`}
            >
              {latest.typ}
            </span>
            <span className="truncate text-[11px] font-medium text-slate-600">
              {latest.titel}
            </span>
          </div>
        ) : (
          <span className="text-[11px] text-slate-400">
            Noch kein Zeitstrahl-Eintrag
          </span>
        )}

        <span className="shrink-0 text-[10.5px] font-medium text-slate-400 tabular-nums">
          {p.daten_anker?.length || 0} Anker · {p.timeline?.length || 0} Log
        </span>
      </div>
    </button>
  );
}

const KANBAN_CORE = ['AKTIV', 'IN_MESSUNG', 'GESPERRT', 'BEERDIGT'];

/** Desktop board: one column per status side by side (4 core columns, + "Wartet auf Safak" when used). */
function KanbanBoard({ projekte, onSelect }) {
  const cols = useMemo(() => {
    const ids = [...KANBAN_CORE];
    if (projekte.some((p) => p.status === 'WARTET_AUF_SAFAK')) ids.unshift('WARTET_AUF_SAFAK');
    // Unknown statuses must never disappear from the board.
    projekte.forEach((p) => {
      if (!ids.includes(p.status) && !STATUS_LABEL[p.status]) ids.push(p.status);
    });
    return ids.map((id) => ({ id, items: projekte.filter((p) => p.status === id) }));
  }, [projekte]);
  const gridCls =
    cols.length >= 5
      ? 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5'
      : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-4';

  return (
    <div className={`grid items-start gap-3.5 ${gridCls}`}>
      {cols.map((col) => (
        <section
          key={col.id}
          aria-label={`Spalte ${STATUS_LABEL[col.id] || col.id}`}
          className="min-w-0 rounded-[20px] bg-slate-900/[0.035] p-2.5 ring-1 ring-inset ring-slate-900/[0.05]"
        >
          <header className="mb-2.5 flex items-center gap-2 px-1.5 pt-0.5">
            <span className={`h-2 w-2 rounded-full ${STATUS_DOT[col.id] || 'bg-slate-400'}`} aria-hidden="true" />
            <h2 className="text-[12px] font-bold tracking-wide text-slate-700">
              {STATUS_LABEL[col.id] || col.id}
            </h2>
            <span className="ml-auto rounded-full bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-500 ring-1 ring-inset ring-slate-900/[0.06] tabular-nums">
              {col.items.length}
            </span>
          </header>
          <div className="space-y-2.5">
            {col.items.length === 0 ? (
              <p className="px-2 py-6 text-center text-[12px] text-slate-400">Keine Projekte</p>
            ) : (
              col.items.map((p) => <ProjectCard key={p.id} p={p} onSelect={onSelect} />)
            )}
          </div>
        </section>
      ))}
    </div>
  );
}

export default function MobileGehirn() {
  const { desktop } = useCockpitView();
  const wrapW = desktop ? 'max-w-[1600px] lg:px-8' : 'max-w-xl';
  const [ownerFilter, setOwnerFilter] = useState('all');
  const [activeView, setActiveView] = useState('projekte');
  const [statusFilter, setStatusFilter] = useState('all');
  const [typFilter, setTypFilter] = useState('all');
  const [signalTypFilter, setSignalTypFilter] = useState('all');
  const [searchText, setSearchText] = useState('');
  const [selectedId, setSelectedId] = useState(null);

  const [data, setData] = useState(() => getCachedGehirn() ?? null);
  const [loading, setLoading] = useState(() => getCachedGehirn() === undefined);
  const [error, setError] = useState('');

  const loadGehirn = useCallback(async ({ force = false } = {}) => {
    const cached = getCachedGehirn();
    if (cached && !force) {
      setData(cached);
      if (isGehirnFresh()) {
        setLoading(false);
        setError('');
        return;
      }
    }
    setLoading(true);
    setError('');
    try {
      const res = await getGehirn({}, { force });
      setData(res);
    } catch (err) {
      setError(err?.message || '1-Gehirn-Index konnte nicht geladen werden.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadGehirn({ force: false });
  }, [loadGehirn]);

  const allProjekte = useMemo(
    () => (Array.isArray(data?.projekte) ? data.projekte : []),
    [data]
  );

  const allSignals = useMemo(
    () => (Array.isArray(data?.eingang) ? data.eingang : []),
    [data]
  );

  const selectedProjekt = useMemo(
    () => (selectedId ? allProjekte.find((p) => p.id === selectedId) || null : null),
    [allProjekte, selectedId]
  );

  const filteredProjekte = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return allProjekte.filter((p) => {
      if (statusFilter !== 'all' && p.status !== statusFilter) return false;
      if (ownerFilter !== 'all' && (p.owner_modell || '—') !== ownerFilter) return false;
      if (typFilter !== 'all') {
        const hasTyp = (p.timeline || []).some((t) => t.typ === typFilter);
        if (!hasTyp) return false;
      }
      if (q) {
        const hay = [
          p.id,
          formatNr(p.nr),
          `#${p.nr}`,
          p.name,
          p.kategorie,
          p.kurzstand,
          p.naechster_schritt,
          p.owner_modell,
          ...(p.daten_anker || []).map((a) => `${a.label} ${a.pfad_oder_url}`),
          ...(p.timeline || []).map((t) => `${t.titel} ${t.zusammenfassung}`),
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [allProjekte, statusFilter, typFilter, searchText, ownerFilter]);

  const owners = useMemo(
    () => Array.from(new Set(allProjekte.map((p) => p.owner_modell || '—'))).sort(),
    [allProjekte]
  );

  const counts = data?.counts;
  const byStatus = counts?.by_status || {};
  const openSignalsCount = counts?.eingang_offen ?? allSignals.length;

  return (
    <div className="pb-8">
      <MobileHeader
        title="1-Gehirn"
        subtitle={
          counts
            ? `${counts.total} Projekte · ${counts.eingang_total ?? allSignals.length} Signale`
            : 'Zeiger + Zeitstrahl statt Kopien'
        }
        onRefresh={() => loadGehirn({ force: true })}
        refreshing={loading}
      >
        {!selectedProjekt && (
          <div className="border-t border-slate-900/[0.05]">
            {/* Primary View Switcher: Projekte vs Signal-Inbox */}
            <div className={`mx-auto flex ${wrapW} items-center gap-1.5 px-4 pt-2`}>
              <button
                type="button"
                onClick={() => setActiveView('projekte')}
                aria-pressed={activeView === 'projekte'}
                className={`min-h-[36px] ${desktop ? 'px-5' : 'flex-1 px-3'} rounded-xl border text-[12px] font-semibold transition-colors tabular-nums ${
                  activeView === 'projekte'
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200/80 bg-white text-slate-600 active:bg-slate-50'
                }`}
              >
                Projekte
                {counts?.total !== undefined && (
                  <span
                    className={`ml-1.5 text-[10.5px] ${
                      activeView === 'projekte' ? 'text-slate-300' : 'text-slate-400'
                    }`}
                  >
                    {counts.total}
                  </span>
                )}
              </button>
              <button
                type="button"
                onClick={() => setActiveView('inbox')}
                aria-pressed={activeView === 'inbox'}
                className={`min-h-[36px] ${desktop ? 'px-5' : 'flex-1 px-3'} rounded-xl border text-[12px] font-semibold transition-colors tabular-nums ${
                  activeView === 'inbox'
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200/80 bg-white text-slate-600 active:bg-slate-50'
                }`}
              >
                Signal-Inbox
                <span
                  className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                    activeView === 'inbox'
                      ? 'bg-white/20 text-white'
                      : openSignalsCount > 0
                        ? 'bg-rose-100 text-rose-700'
                        : 'bg-slate-100 text-slate-500'
                  }`}
                >
                  {counts?.eingang_total ?? allSignals.length}
                </span>
              </button>
            </div>

            {/* Search input */}
            <div className={`mx-auto ${wrapW} px-4 pt-2 pb-1.5 ${desktop ? 'flex items-center gap-2' : ''}`}>
              <div className={`relative ${desktop ? 'w-full max-w-xl' : ''}`}>
                <input
                  type="search"
                  value={searchText}
                  onChange={(e) => setSearchText(e.target.value)}
                  placeholder={
                    activeView === 'inbox'
                      ? 'Signale durchsuchen (Hermes, Heartbeat, Codex) …'
                      : 'Suche #99, LinkedIn, Motor Check, GitHub …'
                  }
                  aria-label={
                    activeView === 'inbox'
                      ? 'Signale durchsuchen'
                      : 'Projekte durchsuchen'
                  }
                  className="min-h-[40px] w-full rounded-xl border border-slate-200/80 bg-white pl-3 pr-9 text-[13px] text-slate-900 placeholder:text-slate-400 shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:border-indigo-400 focus:outline-none"
                />
                {searchText && (
                  <button
                    type="button"
                    onClick={() => setSearchText('')}
                    aria-label="Suche leeren"
                    className="absolute right-2 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 active:bg-slate-100"
                  >
                    ✕
                  </button>
                )}
              </div>
              {desktop && activeView === 'projekte' && (
                <select
                  aria-label="Owner filtern"
                  value={ownerFilter}
                  onChange={(e) => setOwnerFilter(e.target.value)}
                  className="min-h-[40px] rounded-xl border border-slate-200/80 bg-white py-1 pl-3 pr-8 text-[13px] font-medium text-slate-700 focus:border-indigo-400 focus:outline-none"
                >
                  <option value="all">Alle Owner</option>
                  {owners.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {activeView === 'projekte' && (
              <>
                {/* Status Filter Pills */}
                <div className={`no-scrollbar mx-auto flex ${wrapW} items-center gap-1.5 overflow-x-auto px-4 pb-1.5`}>
                  {STATUS_TABS.map((st) => {
                    const active = statusFilter === st.id;
                    const badgeCount =
                      st.id === 'all' ? counts?.total : byStatus[st.id];
                    return (
                      <button
                        key={st.id}
                        type="button"
                        onClick={() => setStatusFilter(st.id)}
                        aria-pressed={active}
                        className={`min-h-[32px] shrink-0 rounded-lg border px-2.5 text-[11.5px] font-semibold transition-colors tabular-nums ${
                          active
                            ? 'border-slate-900 bg-slate-900 text-white'
                            : 'border-slate-200/80 bg-white text-slate-600 active:bg-slate-50'
                        }`}
                      >
                        {st.label}
                        {badgeCount !== undefined && (
                          <span
                            className={`ml-1.5 text-[10.5px] ${
                              active ? 'text-slate-300' : 'text-slate-400'
                            }`}
                          >
                            {badgeCount}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>

                {/* Typ Filter Pills */}
                <div className={`no-scrollbar mx-auto flex ${wrapW} items-center gap-1 overflow-x-auto px-4 pb-2`}>
                  {TYP_FILTERS.map((tf) => {
                    const active = typFilter === tf.id;
                    return (
                      <button
                        key={tf.id}
                        type="button"
                        onClick={() => setTypFilter(tf.id)}
                        aria-pressed={active}
                        className={`min-h-[28px] shrink-0 rounded-lg border px-2 text-[10.5px] font-semibold transition-colors ${
                          active
                            ? 'border-indigo-500/40 bg-indigo-50 text-indigo-700'
                            : 'border-transparent bg-transparent text-slate-500 active:bg-slate-100'
                        }`}
                      >
                        {tf.id === 'all' ? tf.label : `[${tf.label}]`}
                      </button>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        )}
      </MobileHeader>

      <div className={`mx-auto ${wrapW} space-y-3.5 px-4 pt-3.5`}>
        {error && !data && (
          <div className="flex items-center justify-between gap-2 rounded-2xl border border-rose-200 bg-white px-4 py-3 text-xs text-rose-800">
            <span>{error}</span>
            <button
              type="button"
              onClick={() => loadGehirn({ force: true })}
              className="min-h-[36px] shrink-0 rounded-xl bg-rose-600 px-3 font-semibold text-white"
            >
              Erneut laden
            </button>
          </div>
        )}

        {selectedProjekt ? (
          <div className={desktop ? 'mx-auto max-w-4xl' : ''}>
            <ProjectDetailView
              projekt={selectedProjekt}
              onBack={() => setSelectedId(null)}
              onTimelineAdded={() => loadGehirn({ force: true })}
            />
          </div>
        ) : activeView === 'inbox' ? (
          <>
            <LiveSchalterStrip
              liveSchalter={data?.live_schalter}
              counts={counts}
              githubSync={data?.github_sync}
            />
            <SignalInboxView
              signals={allSignals}
              searchText={searchText}
              typFilter={signalTypFilter}
              onTypFilterChange={setSignalTypFilter}
              desktop={desktop}
            />
          </>
        ) : (
          <>
            <LiveSchalterStrip
              liveSchalter={data?.live_schalter}
              counts={counts}
              githubSync={data?.github_sync}
            />

            {loading && allProjekte.length === 0 ? (
              <div className="space-y-2.5">
                {[0, 1, 2, 3].map((idx) => (
                  <div
                    key={idx}
                    className="h-28 animate-pulse rounded-2xl border border-slate-200/70 bg-white"
                  />
                ))}
              </div>
            ) : filteredProjekte.length === 0 ? (
              <div className="rounded-2xl border border-slate-200/75 bg-white px-4 py-8 text-center">
                <p className="text-sm font-semibold text-slate-700">
                  Keine passenden Projekte
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  Suche oder Status-/Typ-Filter anpassen.
                </p>
              </div>
            ) : (
              desktop && statusFilter === 'all' ? (
                <KanbanBoard projekte={filteredProjekte} onSelect={setSelectedId} />
              ) : (
                <div
                  className={
                    desktop
                      ? 'grid grid-cols-1 items-start gap-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4'
                      : 'space-y-2.5'
                  }
                >
                  {filteredProjekte.map((p) => (
                    <ProjectCard key={p.id} p={p} onSelect={setSelectedId} />
                  ))}
                </div>
              )
            )}
          </>
        )}
      </div>
    </div>
  );
}
