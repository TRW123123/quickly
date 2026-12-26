import { useState } from 'react';
import type { CockpitAlert, CockpitGap } from '../../types/cockpit';

interface GapBannerProps {
  alerts?: CockpitAlert[];
  gaps?: CockpitGap[];
  defaultOpen?: boolean;
  title?: string;
}

const ALERT_TONE: Record<
  CockpitAlert['severity'],
  { dot: string; badge: string; label: string; border: string }
> = {
  error: {
    dot: 'bg-rose-500',
    badge: 'border-rose-200/80 bg-rose-50 text-rose-700',
    label: 'Fehler',
    border: 'border-rose-200/70 bg-rose-50/35',
  },
  warn: {
    dot: 'bg-amber-500',
    badge: 'border-amber-200/80 bg-amber-50 text-amber-800',
    label: 'Hinweis',
    border: 'border-amber-200/70 bg-amber-50/30',
  },
  info: {
    dot: 'bg-sky-500',
    badge: 'border-sky-200/80 bg-sky-50 text-sky-700',
    label: 'Info',
    border: 'border-slate-200/80 bg-slate-50/70',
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

  const dotClass = hasError ? 'bg-rose-500' : 'bg-amber-500';
  const containerBorder = hasError
    ? 'border-rose-200/80 bg-white'
    : 'border-slate-200/80 bg-white';

  return (
    <section
      className={`rounded-2xl border px-4 py-2.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)] ${containerBorder}`}
    >
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        className="flex min-h-[44px] w-full items-center justify-between gap-3 text-left"
      >
        <div className="flex min-w-0 items-center gap-2.5">
          <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} aria-hidden="true" />
          <div className="min-w-0">
            <div className="truncate text-[13px] font-semibold text-slate-800">{title}</div>
            <div className="text-[11px] text-slate-400 tabular-nums">
              {summaryParts.join(' · ')}
            </div>
          </div>
        </div>
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-50 text-slate-400">
          <svg
            viewBox="0 0 20 20"
            className={`h-4 w-4 transition-transform duration-200 ${open ? 'rotate-180' : ''}`}
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M5.5 7.5 10 12l4.5-4.5" />
          </svg>
        </span>
      </button>

      {open && (
        <div className="mt-2 space-y-2 border-t border-slate-100 pt-3 pb-1">
          {safeAlerts.length > 0 && (
            <div className="space-y-2">
              {safeAlerts.map((alert, idx) => {
                const tone = ALERT_TONE[alert.severity] ?? ALERT_TONE.warn;
                return (
                  <div
                    key={`${alert.title}-${idx}`}
                    className={`rounded-xl border px-3 py-2.5 text-xs ${tone.border}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex min-w-0 items-center gap-2 font-semibold text-slate-900">
                        <span
                          className={`h-1.5 w-1.5 shrink-0 rounded-full ${tone.dot}`}
                          aria-hidden="true"
                        />
                        <span className="truncate">{alert.title}</span>
                      </span>
                      <span
                        className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold ${tone.badge}`}
                      >
                        {tone.label}
                      </span>
                    </div>
                    {alert.detail && (
                      <p className="mt-1 pl-3.5 text-[11px] leading-relaxed text-slate-600">
                        {alert.detail}
                      </p>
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
                  className="rounded-xl border border-dashed border-amber-300/75 bg-amber-50/35 px-3 py-2.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="font-semibold text-slate-800">{gap.metric}</span>
                    <span className="rounded-md border border-amber-200/80 bg-white/80 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                      Daten fehlen
                    </span>
                  </div>
                  {gap.reason && (
                    <p className="mt-1 text-[11px] leading-snug text-slate-600">{gap.reason}</p>
                  )}
                  {gap.action && (
                    <p className="mt-1 text-[11px] leading-snug text-slate-700">
                      <span className="font-semibold text-amber-900">Nötig:</span> {gap.action}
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
