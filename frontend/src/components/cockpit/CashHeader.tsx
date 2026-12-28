import { useCallback, useEffect, useState } from 'react';
import {
  getCachedCashSummary,
  getCashSummary,
  isCashSummaryFresh,
} from '../../api/cockpit';
import type { CashPeriod, CashSummaryResponse } from '../../types/cockpit';

const CASH_PERIODS: { id: CashPeriod; label: string }[] = [
  { id: 'yesterday', label: 'Gestern' },
  { id: '7d', label: '7T' },
  { id: '14d', label: '14T' },
  { id: '30d', label: '30T' },
];

const AMPEL_DOT: Record<'green' | 'amber' | 'red', string> = {
  green: 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.75)]',
  amber: 'bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.65)]',
  red: 'bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.65)]',
};

function formatCashVal(value: number, unit: 'eur' | 'count'): string {
  if (!Number.isFinite(value)) return '—';
  if (unit === 'eur') {
    return new Intl.NumberFormat('de-DE', {
      style: 'currency',
      currency: 'EUR',
      maximumFractionDigits: value >= 1000 ? 0 : 2,
    }).format(value);
  }
  return new Intl.NumberFormat('de-DE').format(Math.round(value));
}

export interface CashHeaderProps {
  refreshNonce?: number;
}

export default function CashHeader({ refreshNonce = 0 }: CashHeaderProps) {
  const [period, setPeriod] = useState<CashPeriod>('14d');
  const [data, setData] = useState<CashSummaryResponse | null>(
    () => getCachedCashSummary('14d') ?? null
  );
  const [loading, setLoading] = useState<boolean>(() => !getCachedCashSummary('14d'));
  const [error, setError] = useState<string>('');
  const [gapsOpen, setGapsOpen] = useState<boolean>(false);

  const load = useCallback(
    async (force: boolean) => {
      const cached = getCachedCashSummary(period);
      if (cached) {
        setData(cached);
        if (!force && isCashSummaryFresh(period)) {
          setLoading(false);
          setError('');
          return;
        }
      }
      setLoading(true);
      setError('');
      try {
        const res = await getCashSummary(period, { force });
        setData(res);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : 'Cash-Header nicht erreichbar');
      } finally {
        setLoading(false);
      }
    },
    [period]
  );

  useEffect(() => {
    load(refreshNonce > 0);
  }, [load, refreshNonce]);

  const metrics = data?.metrics ?? [];
  const spuren = data?.spuren ?? [];
  const gaps = data?.gaps ?? [];
  const zombieExcluded = data?.meta?.zombie_deals_excluded ?? 0;

  return (
    <section
      aria-label="5-Zahlen Cash-Header"
      className="relative overflow-hidden rounded-[22px] border border-slate-900/10 bg-gradient-to-br from-[#0F172A] via-[#0B0F19] to-[#111827] px-4 py-3.5 text-white shadow-[0_10px_28px_-14px_rgba(15,23,42,0.55)]"
    >
      <div
        className="pointer-events-none absolute -left-10 -top-12 h-32 w-32 rounded-full bg-emerald-400/[0.10] blur-3xl"
        aria-hidden="true"
      />

      {/* Top Strip: Title + Period Selector */}
      <div className="relative flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-400" aria-hidden="true" />
          <div className="min-w-0">
            <h2 className="truncate text-[12px] font-semibold tracking-[-0.01em] text-white">
              Cash-Header · 5 Zahlen
            </h2>
            <p className="truncate text-[10.5px] text-slate-400 tabular-nums">
              {data?.date_from && data?.date_to
                ? `${data.date_from.slice(8, 10)}.${data.date_from.slice(5, 7)}. – ${data.date_to.slice(8, 10)}.${data.date_to.slice(5, 7)}.`
                : '0 Vanity · nur Geld & Pipeline'}
            </p>
          </div>
        </div>

        <div
          className="flex shrink-0 items-center gap-0.5 rounded-lg bg-white/[0.07] p-0.5 ring-1 ring-white/[0.08]"
          role="group"
          aria-label="Cash-Zeitraum"
        >
          {CASH_PERIODS.map((p) => {
            const active = period === p.id;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => setPeriod(p.id)}
                aria-pressed={active}
                className={`min-h-[28px] rounded-md px-2 text-[10.5px] font-semibold transition-colors tabular-nums ${
                  active
                    ? 'bg-white text-slate-950 shadow-sm'
                    : 'text-slate-300 active:bg-white/10'
                }`}
              >
                {p.label}
              </button>
            );
          })}
        </div>
      </div>

      {error && !data && (
        <div className="mt-2.5 rounded-xl bg-rose-500/15 px-3 py-2 text-[11.5px] text-rose-200 ring-1 ring-rose-400/25">
          {error}
        </div>
      )}

      {/* 5 Cash Numbers */}
      {loading && metrics.length === 0 ? (
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
          {[0, 1, 2, 3, 4].map((idx) => (
            <div
              key={idx}
              className="h-14 animate-pulse rounded-xl bg-white/[0.07]"
            />
          ))}
        </div>
      ) : (
        <div className="relative mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
          {metrics.map((m, idx) => (
            <div
              key={m.key}
              className={`min-w-0 rounded-xl border border-white/[0.08] bg-white/[0.05] px-2.5 py-2 ${
                idx === 0 ? 'col-span-2 sm:col-span-1 border-emerald-400/25 bg-emerald-400/[0.07]' : ''
              }`}
            >
              <div className="truncate text-[10px] font-medium uppercase tracking-[0.04em] text-slate-400">
                {m.label}
              </div>
              <div
                className={`mt-0.5 truncate font-semibold leading-tight tracking-[-0.02em] tabular-nums ${
                  idx === 0 ? 'text-[22px] text-emerald-300' : 'text-[17px] text-white'
                }`}
              >
                {formatCashVal(m.value, m.unit)}
              </div>
              {m.sublabel && (
                <div className="mt-0.5 truncate text-[10px] text-slate-400">
                  {m.sublabel}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* 3 Spur-Ampeln with Power BI Bullet Progress Bars */}
      {spuren.length > 0 && (
        <div className="relative mt-3 space-y-2 border-t border-white/[0.08] pt-2.5">
          {spuren.map((sp) => {
            const barTone =
              sp.tone === 'green'
                ? 'bg-emerald-400'
                : sp.tone === 'amber'
                  ? 'bg-amber-400'
                  : 'bg-rose-400';
            // Estimate visual progress bar width from first EUR/number in summary vs target when parseable
            const parseNum = (txt: string) => {
              const eur = txt.match(/([\d.]+(?:,\d+)?)\s*€|([\d.]+(?:,\d+)?)\s*EUR/i);
              if (eur) {
                const raw = (eur[1] || eur[2]).replace(/\./g, '').replace(',', '.');
                return Number(raw);
              }
              const cnt = txt.match(/(\d+)/);
              return cnt ? Number(cnt[1]) : null;
            };
            const curVal = parseNum(sp.summary || '');
            const tgtVal = parseNum(sp.target || '');
            const pct =
              curVal !== null && tgtVal !== null && tgtVal > 0
                ? Math.max(4, Math.min(100, Math.round((curVal / tgtVal) * 100)))
                : sp.tone === 'green'
                  ? 88
                  : sp.tone === 'amber'
                    ? 35
                    : 8;

            return (
              <div
                key={sp.id}
                className="rounded-xl bg-white/[0.04] px-3 py-2 ring-1 ring-white/[0.05]"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-start gap-2">
                    <span
                      className={`mt-1 h-2 w-2 shrink-0 rounded-full ${AMPEL_DOT[sp.tone] || AMPEL_DOT.amber}`}
                      aria-label={`Ampel ${sp.tone}`}
                    />
                    <div className="min-w-0">
                      <div className="truncate text-[11.5px] font-semibold text-slate-100">
                        {sp.label}
                      </div>
                      <div className="truncate text-[10.5px] text-slate-400 tabular-nums">
                        {sp.summary}
                      </div>
                    </div>
                  </div>
                  <span className="shrink-0 rounded bg-white/[0.07] px-1.5 py-0.5 text-right text-[9.5px] font-medium text-slate-300 tabular-nums">
                    {sp.target}
                  </span>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.09]">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${barTone}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Honest Gap & Zombie Footer */}
      {(gaps.length > 0 || zombieExcluded > 0) && (
        <div className="relative mt-2.5 border-t border-white/[0.08] pt-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            {gaps.length > 0 ? (
              <button
                type="button"
                onClick={() => setGapsOpen((prev) => !prev)}
                aria-expanded={gapsOpen}
                className="inline-flex min-h-[28px] items-center gap-1.5 rounded-full bg-amber-400/15 px-2.5 py-0.5 text-[10.5px] font-semibold text-amber-200 ring-1 ring-amber-400/25 active:bg-amber-400/25"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-amber-300" aria-hidden="true" />
                {gaps.length} offene Cash-Quelle{gaps.length === 1 ? '' : 'n'}
                <span>{gapsOpen ? '▴' : '▾'}</span>
              </button>
            ) : (
              <span className="text-[10.5px] font-medium text-emerald-300">
                Alle Cash-Quellen aktiv
              </span>
            )}
            {zombieExcluded > 0 && (
              <span className="text-[10px] text-slate-400 tabular-nums">
                {zombieExcluded} Alt-Deals (&gt;90T) ausgeblendet
              </span>
            )}
          </div>

          {gapsOpen && gaps.length > 0 && (
            <ul className="mt-2 space-y-1.5 rounded-xl bg-black/30 p-2.5 text-[11px] text-slate-300 ring-1 ring-white/[0.07]">
              {gaps.map((g, idx) => (
                <li key={`${g.metric}-${idx}`} className="leading-snug">
                  <span className="font-semibold text-amber-200">{g.metric}:</span>{' '}
                  <span>{g.reason}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
