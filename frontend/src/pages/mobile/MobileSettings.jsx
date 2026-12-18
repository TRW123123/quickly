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
    <label className="flex min-h-[56px] cursor-pointer items-center justify-between gap-4 py-3">
      <span>
        <span className="block text-sm font-medium text-slate-900">{label}</span>
        {hint && <span className="mt-0.5 block text-xs text-slate-500">{hint}</span>}
      </span>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="h-5 w-5 shrink-0 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
      />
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

  return (
    <div className="pb-8">
      <header
        className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/95 px-4 pb-3 backdrop-blur-sm"
        style={{ paddingTop: 'max(0.5rem, env(safe-area-inset-top))' }}
      >
        <div className="mx-auto max-w-xl">
          <Link to="/m/heute" className="inline-flex min-h-[40px] items-center gap-1 text-sm font-medium text-indigo-600">
            <span aria-hidden="true">‹</span>
            <span>Heute</span>
          </Link>
          <h1 className="text-[19px] font-semibold tracking-tight text-slate-900">Einstellungen</h1>
        </div>
      </header>

      <div className="mx-auto max-w-xl px-4 pt-4">
        {!cfg ? (
          <p className="py-6 text-sm text-slate-500">{msg || 'Lade Einstellungen …'}</p>
        ) : (
          <>
            {needsInstall && (
              <div className="mb-4 rounded-2xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-amber-900">
                <strong>iPhone:</strong> Push geht erst, wenn die App auf dem Home-Bildschirm liegt (ab iOS 16.4).
                In Safari unten auf Teilen tippen, dann „Zum Home-Bildschirm“, und die App von dort öffnen.
              </div>
            )}

            <section className="rounded-2xl border border-slate-200/80 bg-white px-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
              <div className="border-b border-slate-100 py-3.5">
                <div className="text-sm font-semibold text-slate-900">Dieses Gerät</div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {!cfg.configured
                    ? 'Push ist auf dem Server noch nicht eingerichtet.'
                    : !device.supported
                      ? 'Dieser Browser unterstützt keine Push-Nachrichten.'
                      : device.subscribed
                        ? 'Push ist eingeschaltet.'
                        : device.permission === 'denied'
                          ? 'Benachrichtigungen sind blockiert. In den Handy-Einstellungen für die App erlauben.'
                          : 'Push ist aus.'}
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {cfg.configured && device.supported && !device.subscribed && (
                    <button
                      type="button"
                      disabled={busy || needsInstall}
                      onClick={() => run(() => enablePush(cfg.public_key), 'Push eingeschaltet.')}
                      className="min-h-[44px] rounded-xl bg-indigo-600 px-4 text-sm font-semibold text-white active:bg-indigo-700 disabled:opacity-40"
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
                        className="min-h-[44px] rounded-xl border border-slate-200 bg-white px-3.5 text-sm font-medium text-slate-700 active:bg-slate-50"
                      >
                        Test senden
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => run(disablePush, 'Push ausgeschaltet.')}
                        className="min-h-[44px] rounded-xl border border-slate-200 bg-white px-3.5 text-sm font-medium text-slate-700 active:bg-slate-50"
                      >
                        Ausschalten
                      </button>
                    </>
                  )}
                </div>
              </div>

              <div className="divide-y divide-slate-100">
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

            <p className="mt-3 px-1 text-xs text-slate-500">{cfg.devices} Gerät(e) für Push registriert.</p>
            {msg && <p className="mt-2 px-1 text-sm font-medium text-slate-700">{msg}</p>}
          </>
        )}

        <div className="mt-6 space-y-2.5">
          <a
            href="/"
            onClick={() => setDesktopView(true)}
            className="flex min-h-[48px] w-full items-center justify-center rounded-xl border border-slate-200 bg-white text-sm font-medium text-slate-700 active:bg-slate-50"
          >
            Desktop-Ansicht öffnen
          </a>

          <button
            type="button"
            onClick={logout}
            className="min-h-[48px] w-full rounded-xl border border-rose-200 bg-white text-sm font-medium text-rose-700 active:bg-rose-50"
          >
            Abmelden
          </button>
        </div>
      </div>
    </div>
  );
}
