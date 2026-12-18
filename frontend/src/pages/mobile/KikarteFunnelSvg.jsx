import { useId, useState } from 'react';
import { formatInt, formatPct } from './mobileFormat';

// Rich Indigo -> Violet -> Emerald stage palette for the conical funnel.
const STAGE_GRADIENTS = [
  ['#4338ca', '#4f46e5'], // 0: Kommentare (deep indigo)
  ['#4f46e5', '#6366f1'], // 1: 1. Auto-DM (indigo)
  ['#6366f1', '#7c3aed'], // 2: Gefolgt & PDF (indigo -> violet)
  ['#7c3aed', '#8b5cf6'], // 3: Rollenfrage (violet)
  ['#6d28d9', '#0d9488'], // 4: Antwort Rolle (violet -> teal)
  ['#0d9488', '#059669'], // 5: Pers. Antwort (teal -> emerald)
  ['#059669', '#10b981'], // 6: Warm / Heiß CRM (vivid emerald)
];

const ROLE_META = [
  { key: 'business', label: 'Business', bar: 'bg-indigo-600', dot: 'bg-indigo-600', text: 'text-indigo-700' },
  { key: 'work', label: 'Arbeit', bar: 'bg-violet-500', dot: 'bg-violet-500', text: 'text-violet-700' },
  { key: 'browsing', label: 'Stöbern', bar: 'bg-emerald-500', dot: 'bg-emerald-500', text: 'text-emerald-700' },
];

function computeWidths(steps) {
  const n = steps.length;
  if (n === 0) return [];
  const maxVal = Math.max(1, ...steps.map((s) => Number(s.count) || 0));

  // Blend real proportional width with a gentle geometric taper so the funnel
  // stays visually legible and conical even when drop-offs are steep or 0.
  const widths = steps.map((s, idx) => {
    const val = Math.max(0, Number(s.count) || 0);
    const ratio = val / maxVal;
    const geom = 1 - (idx / Math.max(1, n - 1)) * 0.52; // 1.0 -> 0.48
    const dataScaled = 0.34 + Math.pow(ratio, 0.55) * 0.66; // 0.34 -> 1.0
    const blended = idx === 0 ? 1.0 : Math.min(1.0, Math.max(0.32, geom * 0.45 + dataScaled * 0.55));
    return blended;
  });

  // Enforce monotonic non-increasing widths so each stage flows cleanly downward.
  for (let i = 1; i < widths.length; i += 1) {
    if (widths[i] > widths[i - 1] - 0.02) {
      widths[i] = Math.max(0.3, widths[i - 1] - 0.045);
    }
  }
  return widths;
}

function RoleSplitCard({ roles }) {
  const business = Number(roles?.business) || 0;
  const work = Number(roles?.work) || 0;
  const browsing = Number(roles?.browsing) || 0;
  const total = business + work + browsing;

  const entries = ROLE_META.map((meta) => {
    const count = Number(roles?.[meta.key]) || 0;
    const pct = total > 0 ? Math.round((count / total) * 100) : 0;
    return { ...meta, count, pct };
  });

  return (
    <div className="my-2.5 rounded-xl border border-slate-200/90 bg-slate-50/90 px-3.5 py-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Rollen-Split
        </span>
        <span className="text-[11px] font-medium text-slate-400 tabular-nums">
          {formatInt(total)} Antworten
        </span>
      </div>

      {/* Segmented bar */}
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-200/80">
        {total > 0 ? (
          entries.map((e) =>
            e.count > 0 ? (
              <div
                key={e.key}
                className={`h-full transition-all duration-300 ${e.bar}`}
                style={{ width: `${Math.max(4, (e.count / total) * 100)}%` }}
                title={`${e.label}: ${formatInt(e.count)} (${e.pct} %)`}
              />
            ) : null
          )
        ) : (
          <div className="h-full w-full bg-slate-200" />
        )}
      </div>

      {/* 3-column breakdown */}
      <div className="mt-2.5 grid grid-cols-3 gap-2">
        {entries.map((e) => (
          <div key={e.key} className="rounded-lg bg-white px-2.5 py-2 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="flex items-center gap-1.5">
              <span className={`h-2 w-2 shrink-0 rounded-full ${e.dot}`} aria-hidden="true" />
              <span className="truncate text-[11px] font-medium text-slate-600">{e.label}</span>
            </div>
            <div className="mt-1 flex items-baseline justify-between gap-1 tabular-nums">
              <span className="text-sm font-bold text-slate-900">{formatInt(e.count)}</span>
              <span className={`text-[11px] font-semibold ${e.count > 0 ? e.text : 'text-slate-300'}`}>
                {total > 0 ? `${e.pct} %` : '—'}
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Interactive conical SVG funnel for the KI-Karte conversion pipeline.
 * Renders trapezoid stages with Indigo -> Violet -> Emerald gradients,
 * step-to-step conversion badges, tap-to-inspect details, and an inline
 * 3-way role split right after the "Antwort Rolle" stage.
 */
export default function KikarteFunnelSvg({ steps = [], roles = null }) {
  const uid = useId().replace(/:/g, '');
  const [selectedIdx, setSelectedIdx] = useState(null);

  if (!Array.isArray(steps) || steps.length === 0) {
    return <p className="text-sm text-slate-500">Keine Trichter-Daten im Zeitraum.</p>;
  }

  const widths = computeWidths(steps);
  const firstCount = Number(steps[0]?.count) || 0;
  const roleStepIdx = steps.findIndex(
    (s) => s.key === 'role_replied' || String(s.label || '').toLowerCase().includes('antwort rolle')
  );
  const hasRoles = roles && typeof roles === 'object';

  const selectedStep = selectedIdx !== null ? steps[selectedIdx] : null;
  const selectedPrev = selectedIdx !== null && selectedIdx > 0 ? steps[selectedIdx - 1] : null;

  return (
    <div>
      <div className="space-y-0">
        {steps.map((step, idx) => {
          const count = Number(step.count) || 0;
          const prevCount = idx > 0 ? Number(steps[idx - 1].count) || 0 : null;
          const stepConv = prevCount !== null ? formatPct(count, prevCount) : null;

          const topW = widths[idx];
          const botW = idx < widths.length - 1 ? widths[idx + 1] : Math.max(0.24, topW - 0.08);

          const vbW = 340;
          const vbH = 44;
          const cx = vbW / 2;
          const halfTop = (vbW * topW) / 2;
          const halfBot = (vbW * botW) / 2;
          const x1 = (cx - halfTop).toFixed(1);
          const x2 = (cx + halfTop).toFixed(1);
          const x3 = (cx + halfBot).toFixed(1);
          const x4 = (cx - halfBot).toFixed(1);
          const points = `${x1},1 ${x2},1 ${x3},${vbH - 1} ${x4},${vbH - 1}`;

          const [cStart, cEnd] = STAGE_GRADIENTS[Math.min(idx, STAGE_GRADIENTS.length - 1)];
          const gradId = `kkf-${uid}-${idx}`;
          const isSelected = selectedIdx === idx;

          return (
            <div key={step.key || step.label || idx}>
              {/* Conversion connector pill between stages */}
              {idx > 0 && (
                <div className="flex items-center justify-center py-0.5">
                  <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600 tabular-nums">
                    <span className="text-slate-400" aria-hidden="true">→</span>
                    <span>{stepConv ?? '0 %'}</span>
                  </span>
                </div>
              )}

              {/* Conical SVG trapezoid stage */}
              <button
                type="button"
                onClick={() => setSelectedIdx((cur) => (cur === idx ? null : idx))}
                className={`group relative block w-full rounded-xl text-left transition-transform active:scale-[0.99] focus:outline-none ${
                  isSelected ? 'ring-2 ring-indigo-500/70 ring-offset-1' : ''
                }`}
                aria-pressed={isSelected}
              >
                <div className="relative h-[46px] w-full">
                  <svg
                    viewBox={`0 0 ${vbW} ${vbH}`}
                    preserveAspectRatio="none"
                    className="h-full w-full overflow-visible"
                    aria-hidden="true"
                  >
                    <defs>
                      <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="0%">
                        <stop offset="0%" stopColor={cStart} />
                        <stop offset="100%" stopColor={cEnd} />
                      </linearGradient>
                    </defs>
                    <polygon
                      points={points}
                      fill={`url(#${gradId})`}
                      stroke="rgba(255,255,255,0.28)"
                      strokeWidth="1"
                      strokeLinejoin="round"
                    />
                  </svg>

                  {/* Crisp overlaid label & bold tabular count */}
                  <div className="pointer-events-none absolute inset-0 flex items-center justify-center px-3">
                    <div className="flex items-baseline gap-2 text-white drop-shadow-[0_1px_1px_rgba(15,23,42,0.25)]">
                      <span className="text-base font-bold tracking-tight tabular-nums">
                        {formatInt(count)}
                      </span>
                      <span className="truncate text-xs font-medium text-white/90">
                        {step.label}
                      </span>
                    </div>
                  </div>
                </div>
              </button>

              {/* Inline 3-way Role Split directly beneath "Antwort Rolle" */}
              {hasRoles && idx === roleStepIdx && <RoleSplitCard roles={roles} />}
            </div>
          );
        })}

        {/* Fallback: if roles exist but role_replied step wasn't matched by key/label */}
        {hasRoles && roleStepIdx === -1 && <RoleSplitCard roles={roles} />}
      </div>

      {/* Tap-to-inspect stage detail strip */}
      {selectedStep && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-100 bg-indigo-50/70 px-3.5 py-2.5 text-xs">
          <div className="font-semibold text-slate-900">
            {selectedStep.label}: <span className="tabular-nums">{formatInt(selectedStep.count)}</span>
          </div>
          <div className="flex items-center gap-3 text-slate-600 tabular-nums">
            {selectedPrev && (
              <span>
                Vorstufe: <strong className="text-indigo-700">{formatPct(selectedStep.count, selectedPrev.count) ?? '0 %'}</strong>
              </span>
            )}
            {firstCount > 0 && selectedIdx > 0 && (
              <span>
                Gesamt: <strong className="text-emerald-700">{formatPct(selectedStep.count, firstCount) ?? '0 %'}</strong>
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
