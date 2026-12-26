import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api';
import { setDesktopView } from '../../utils/phone';
import { useAuth } from '../../context/AuthContext';
import {
  disablePush, enablePush, getDevicePushState, isIos, isStandalone,
} from '../../utils/push';

function Toggle({ label, hint, checked, onChange, disabled }) {
  return (
    <label className="flex min-h-[60px] cursor-pointer items-center justify-between gap-4 py-3.5">
      <span className="min-w-0">
        <span className="block text-[15px] font-medium text-slate-950">{label}</span>
        {hint && <span className="mt-0.5 block text-[12.5px] leading-snug text-slate-500">{hint}</span>}
      </span>
      <span className="relative inline-flex shrink-0 items-center">
        <input
          type="checkbox"
          role="switch"
          checked={Boolean(checked)}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          className="peer sr-only"
        />
        <span
          aria-hidden="true"
          className="h-[30px] w-[50px] rounded-full bg-slate-200 transition-colors duration-200 peer-checked:bg-indigo-600 peer-focus-visible:ring-2 peer-focus-visible:ring-indigo-500 peer-focus-visible:ring-offset-2 peer-disabled:opacity-50"
        />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-[3px] top-[3px] h-6 w-6 rounded-full bg-white shadow-[0_1px_3px_rgba(15,23,42,0.22)] transition-transform duration-200 peer-checked:translate-x-[20px]"
        />
      </span>
    </label>
  );
}

export default function MobileSettings() {
  const { logout } = useAuth();
  const [cfg, setCfg] = useState(null);
  const [device, setDevice] = useState({ supported: false, permission: 'default', subscribed: false });
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const ios = isIos();
  const standalone = isStandalone();

  const load = useCallback(async () => {
    try {
      setCfg(await api.get('/mobile/push/config'));
    } catch (e) {
      setMsg(e.message || 'Laden fehlgeschlagen');
    }
    setDevice(await getDevicePushState());
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const run = async (fn, okMsg) => {
    setBusy(true);
    setMsg('');
    try {
      await fn();
      if (okMsg) setMsg(okMsg);
    } catch (e) {
      setMsg(e.message || 'Fehlgeschlagen');
    } finally {
      setBusy(false);
      load();
    }
  };

  const setSetting = (patch) =>
    run(async () => {
      const r = await api.put('/mobile/push/settings', patch);
      setCfg((c) => ({ ...c, settings: r.settings }));
    });

  const needsInstall = ios && !standalone;

  const statusTone = !cfg?.configured || !device.supported
    ? 'bg-slate-300'
    : device.subscribed
      ? 'bg-emerald-500 ring-4 ring-emerald-500/15'
      : device.permission === 'denied'
        ? 'bg-amber-500 ring-4 ring-amber-500/15'
        : 'bg-slate-300';

  return (
    <div className="pb-10">
      <header
        className="mobile-glass-header sticky top-0 z-20 px-4 pb-3"
        style={{ paddingTop: 'max(0.5rem, env(safe-area-inset-top))' }}
      >
        <div className="mx-auto max-w-xl">
          <Link
            to="/m/heute"
            className="-ml-1.5 inline-flex min-h-[44px] items-center gap-1 px-1.5 text-[14px] font-medium text-indigo-600 active:opacity-70"
          >
            <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m15 18-6-6 6-6" />
            </svg>
            <span>Heute</span>
          </Link>
          <h1 className="text-[21px] font-semibold leading-tight tracking-[-0.02em] text-slate-950">
            Einstellungen
          </h1>
        </div>
      </header>

      <div className="mx-auto max-w-xl space-y-6 px-4 pt-5">
        {!cfg ? (
          <div className="mobile-card rounded-[20px] p-5 text-sm text-slate-500">
            {msg || 'Lade Einstellungen …'}
          </div>
        ) : (
          <>
            {needsInstall && (
              <div className="rounded-2xl border border-amber-200/80 bg-amber-50/90 p-4 text-[13.5px] leading-relaxed text-amber-950">
                <strong className="font-semibold">iPhone-Hinweis:</strong> Push geht erst, wenn die App auf dem Home-Bildschirm liegt (ab iOS 16.4).
                In Safari unten auf Teilen tippen, dann „Zum Home-Bildschirm“, und die App von dort öffnen.
              </div>
            )}

            {/* Group 1: Dieses Gerät */}
            <section aria-label="Dieses Gerät">
              <h2 className="mb-2 px-1 text-[12.5px] font-semibold text-slate-500">
                Dieses Gerät
              </h2>
              <div className="mobile-card rounded-[20px] p-4">
                <div className="flex items-start gap-3">
                  <span
                    className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${statusTone}`}
                    aria-hidden="true"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="text-[15px] font-semibold text-slate-950">Push-Benachrichtigungen</span>
                      <span className="shrink-0 text-[12px] text-slate-400 tabular-nums">
                        {cfg.devices} {cfg.devices === 1 ? 'Gerät' : 'Geräte'}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[13px] leading-snug text-slate-500">
                      {!cfg.configured
                        ? 'Push ist auf dem Server noch nicht eingerichtet.'
                        : !device.supported
                          ? 'Dieser Browser unterstützt keine Push-Nachrichten.'
                          : device.subscribed
                            ? 'Push ist auf diesem Gerät aktiv.'
                            : device.permission === 'denied'
                              ? 'Benachrichtigungen sind blockiert. In den Handy-Einstellungen für die App erlauben.'
                              : 'Push ist derzeit ausgeschaltet.'}
                    </p>
                  </div>
                </div>

                {cfg.configured && device.supported && (
                  <div className="mt-4 flex flex-wrap gap-2">
                    {cfg.configured && device.supported && !device.subscribed && (
                      <button
                        type="button"
                        disabled={busy || needsInstall}
                        onClick={() => run(() => enablePush(cfg.public_key), 'Push eingeschaltet.')}
                        className="mobile-press min-h-[44px] rounded-xl bg-indigo-600 px-4 text-[14px] font-semibold text-white shadow-sm active:bg-indigo-700 disabled:bg-indigo-600/85 disabled:text-white/95"
                      >
                        Push einschalten
                      </button>
                    )}
                    {device.subscribed && (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => run(async () => {
                            const r = await api.post('/mobile/push/test', {});
                            if (!r.sent && !r.telegram) throw new Error('Kein Gerät hat die Test-Nachricht erhalten.');
                          }, 'Test gesendet.')}
                          className="mobile-press min-h-[44px] rounded-xl border border-slate-900/[0.09] bg-white px-4 text-[14px] font-medium text-slate-800 active:bg-slate-50 disabled:opacity-40"
                        >
                          Test senden
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => run(disablePush, 'Push ausgeschaltet.')}
                          className="mobile-press min-h-[44px] rounded-xl border border-slate-900/[0.09] bg-white px-4 text-[14px] font-medium text-slate-600 active:bg-slate-50 disabled:opacity-40"
                        >
                          Ausschalten
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            </section>

            {/* Group 2: Benachrichtigungen */}
            <section aria-label="Benachrichtigungen">
              <h2 className="mb-2 px-1 text-[12.5px] font-semibold text-slate-500">
                Benachrichtigungen
              </h2>
              <div className="mobile-card divide-y divide-slate-900/[0.05] rounded-[20px] px-4">
                <Toggle
                  label="Push bei neuen Antworten"
                  hint="Gilt für alle deine Geräte."
                  checked={cfg.settings.enabled}
                  disabled={busy}
                  onChange={(v) => setSetting({ enabled: v })}
                />
                <Toggle
                  label="Auch automatische Antworten"
                  hint="Abwesenheitsnotizen und Unzustellbar-Meldungen. Standard: aus."
                  checked={cfg.settings.include_auto}
                  disabled={busy}
                  onChange={(v) => setSetting({ include_auto: v })}
                />
                {cfg.telegram_available && (
                  <Toggle
                    label="Zusätzlich per Telegram"
                    hint="Gleiche Meldung als Telegram-Nachricht."
                    checked={cfg.settings.telegram}
                    disabled={busy}
                    onChange={(v) => setSetting({ telegram: v })}
                  />
                )}
              </div>
            </section>

            {msg && (
              <p className="rounded-2xl bg-slate-900/[0.05] px-4 py-2.5 text-[13.5px] font-medium text-slate-700">
                {msg}
              </p>
            )}
          </>
        )}

        {/* Group 3: Ansicht & Konto */}
        <section aria-label="Ansicht und Konto">
          <h2 className="mb-2 px-1 text-[12.5px] font-semibold text-slate-500">
            Ansicht &amp; Konto
          </h2>
          <div className="mobile-card divide-y divide-slate-900/[0.05] overflow-hidden rounded-[20px]">
            <a
              href="/"
              onClick={() => setDesktopView(true)}
              className="flex min-h-[52px] w-full items-center justify-between px-4 text-[15px] font-medium text-slate-950 transition-colors active:bg-slate-50"
            >
              <span>Desktop-Ansicht öffnen</span>
              <svg viewBox="0 0 24 24" className="h-4 w-4 text-slate-300" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="m9 18 6-6-6-6" />
              </svg>
            </a>

            <button
              type="button"
              onClick={logout}
              className="flex min-h-[52px] w-full items-center justify-between px-4 text-left text-[15px] font-medium text-rose-600 transition-colors active:bg-rose-50/70"
            >
              <span>Abmelden</span>
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
