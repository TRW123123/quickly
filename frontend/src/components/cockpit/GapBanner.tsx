import { useState } from 'react';
import type { CockpitAlert, CockpitGap } from '../../types/cockpit';

interface GapBannerProps {
  alerts?: CockpitAlert[];
  gaps?: CockpitGap[];
  defaultOpen?: boolean;
  title?: string;
}

const ALERT_TONE: Record<CockpitAlert['severity'], { box: string; badge: string; label: string }> = {
  error: {
    box: 'border-rose-200 bg-rose-50/90 text-rose-950',
    badge: 'bg-rose-200 text-rose-900',
    label: 'Fehler',
  },
  warn: {
    box: 'border-amber-200 bg-amber-50/90 text-amber-950',
    badge: 'bg-amber-200 text-amber-900',
    label: 'Hinweis',
  },
  info: {
    box: 'border-sky-200 bg-sky-50/90 text-sky-950',
    badge: 'bg-sky-200 text-sky-900',
    label: 'Info',
  },
};

export default function GapBanner({
  alerts = [],
  gaps = [],
  defaultOpen,
  title = 'Datenlücken & Hinweise',
}: GapBannerProps) {
  const safeAlerts = Array.isArray(alerts) ? alerts : [];
  const safeGaps = Array.isArray(gaps) ? gaps : [];
  const hasError = safeAlerts.some((a) => a.severity === 'error');
  const [open, setOpen] = useState<boolean>(defaultOpen ?? hasError);

  if (safeAlerts.length === 0 && safeGaps.length === 0) {
    return null;
  }

  const summaryParts: string[] = [];
  if (safeAlerts.length > 0) {
    summaryParts.push(`${safeAlerts.length} ${safeAlerts.length === 1 ? 'Hinweis' : 'Hinweise'}`);
  }
  if (safeGaps.length > 0) {
    summaryParts.push(`${safeGaps.length} ${safeGaps.length === 1 ? 'Datenlücke' : 'Datenlücken'}`);
  }

  const borderTone = hasError
    ? 'border-rose-200/90 bg-rose-50/70'
    : 'border-amber-200/90 bg-amber-50/70';
  const headingTone = hasError ? 'text-rose-950' : 'text-amber-950';

  return (
    <section className={`rounded-2xl border px-3.5 py-3 ${borderTone}`}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 text-left"
      >
        <div className="min-w-0">
          <div className={`text-xs font-semibold ${headingTone}`}>{title}</div>
          <div className="mt-0.5 text-[11px] text-slate-600">{summaryParts.join(' · ')}</div>
        </div>
        <span className="shrink-0 rounded-full bg-white/80 px-2.5 py-1 text-[11px] font-semibold text-slate-700 shadow-[0_1px_1px_rgba(15,23,42,0.05)]">
          {open ? 'Einklappen ▲' : 'Details ▼'}
        </span>
      </button>

      {open && (
        <div className="mt-3 space-y-2.5 border-t border-amber-200/60 pt-3">
          {safeAlerts.length > 0 && (
            <div className="space-y-2">
              {safeAlerts.map((alert, idx) => {
                const tone = ALERT_TONE[alert.severity] ?? ALERT_TONE.warn;
                return (
                  <div
                    key={`${alert.title}-${idx}`}
                    className={`rounded-xl border px-3 py-2 text-xs ${tone.box}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{alert.title}</span>
                      <span
                        className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${tone.badge}`}
                      >
                        {tone.label}
                      </span>
                    </div>
                    {alert.detail && (
                      <p className="mt-1 text-[11px] leading-relaxed opacity-90">{alert.detail}</p>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {safeGaps.length > 0 && (
            <div className="space-y-2">
              {safeGaps.map((gap, idx) => (
                <div
                  key={`${gap.metric}-${idx}`}
                  className="rounded-xl border border-dashed border-amber-300 bg-white/85 px-3 py-2 text-xs text-slate-800"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="font-semibold text-slate-900">{gap.metric}</span>
                    <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                      Daten fehlen
                    </span>
                  </div>
                  {gap.reason && (
                    <p className="mt-1 text-[11px] leading-snug text-slate-600">{gap.reason}</p>
                  )}
                  {gap.action && (
                    <p className="mt-1 text-[11px] leading-snug text-amber-900">
                      <strong className="font-semibold">Nötig:</strong> {gap.action}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
