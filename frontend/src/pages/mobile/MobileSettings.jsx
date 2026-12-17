import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api';
import { setDesktopView } from '../../utils/phone';
import { useAuth } from '../../context/AuthContext';
import {
  disablePush, enablePush, getDevicePushState, isIos, isStandalone,
} from '../../utils/push';

function Toggle({ label, hint, checked, onChange, disabled }) {
  return (
    <label className="flex items-start justify-between gap-4 py-3">
      <span>
        <span className="block text-sm font-medium">{label}</span>
        {hint && <span className="block text-xs text-gray-500">{hint}</span>}
      </span>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-1 h-5 w-5 rounded text-teal-500"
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

  useEffect(() => { load(); }, [load]);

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

  if (!cfg) return <p className="p-4 text-sm text-gray-500">{msg || 'Lade …'}</p>;

  const needsInstall = ios && !standalone;

  return (
    <div className="px-4 pb-8" style={{ paddingTop: 'max(1rem, env(safe-area-inset-top))' }}>
      <h1 className="mb-4 text-lg font-semibold">Einstellungen</h1>

      {needsInstall && (
        <div className="mb-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <strong>iPhone:</strong> Push geht erst, wenn die App auf dem Home-Bildschirm liegt (ab iOS 16.4).
          In Safari unten auf Teilen tippen, dann „Zum Home-Bildschirm“, und die App von dort öffnen.
        </div>
      )}

      <section className="rounded-lg bg-white px-4 shadow-sm">
        <div className="border-b border-gray-100 py-3">
          <div className="text-sm font-medium">Dieses Gerät</div>
          <div className="text-xs text-gray-500">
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
          <div className="mt-2 flex flex-wrap gap-2">
            {cfg.configured && device.supported && !device.subscribed && (
              <button
                type="button" disabled={busy || needsInstall}
                onClick={() => run(() => enablePush(cfg.public_key), 'Push eingeschaltet.')}
                className="rounded-lg bg-teal-500 px-3 py-2 text-sm font-medium text-white disabled:opacity-40"
              >
                Push einschalten
              </button>
            )}
            {device.subscribed && (
              <>
                <button
                  type="button" disabled={busy}
                  onClick={() => run(async () => {
                    const r = await api.post('/mobile/push/test', {});
                    if (!r.sent && !r.telegram) throw new Error('Kein Gerät hat die Test-Nachricht erhalten.');
                  }, 'Test gesendet.')}
                  className="rounded-lg border border-gray-300 px-3 py-2 text-sm"
                >
                  Test senden
                </button>
                <button
                  type="button" disabled={busy}
                  onClick={() => run(disablePush, 'Push ausgeschaltet.')}
                  className="rounded-lg border border-gray-300 px-3 py-2 text-sm"
                >
                  Ausschalten
                </button>
              </>
            )}
          </div>
        </div>

        <div className="divide-y divide-gray-100">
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

      <p className="mt-3 text-xs text-gray-500">{cfg.devices} Gerät(e) für Push registriert.</p>
      {msg && <p className="mt-2 text-sm text-gray-700">{msg}</p>}

      <a
        href="/"
        onClick={() => setDesktopView(true)}
        className="mt-8 block w-full rounded-lg border border-gray-300 bg-white py-3 text-center text-sm"
      >
        Desktop-Ansicht öffnen
      </a>

      <button
        type="button"
        onClick={logout}
        className="mt-3 w-full rounded-lg border border-gray-300 bg-white py-3 text-sm"
      >
        Abmelden
      </button>
    </div>
  );
}
