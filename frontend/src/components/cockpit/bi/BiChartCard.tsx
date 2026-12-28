import type { ReactNode } from 'react';

export interface BiChartTabOption {
  id: string;
  label: string;
}

interface BiChartCardProps {
  title: string;
  subtitle?: string;
  badge?: string;
  tabs?: BiChartTabOption[];
  activeTab?: string;
  onTabChange?: (id: string) => void;
  activeFilterLabel?: string | null;
  onClearFilter?: () => void;
  rightSlot?: ReactNode;
  loading?: boolean;
  empty?: boolean;
  emptyMessage?: string;
  className?: string;
  children: ReactNode;
}

/**
 * Power BI / Apache Superset inspired visual tile container:
 * clean hairline frame, crisp header with view switcher & active cross-filter chip.
 */
export default function BiChartCard({
  title,
  subtitle,
  badge,
  tabs,
  activeTab,
  onTabChange,
  activeFilterLabel,
  onClearFilter,
  rightSlot,
  loading = false,
  empty = false,
  emptyMessage = 'Keine Daten im gewählten Zeitraum.',
  className = '',
  children,
}: BiChartCardProps) {
  return (
    <section
      className={`flex flex-col rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03),0_4px_14px_-6px_rgba(15,23,42,0.05)] ${className}`}
    >
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <h2 className="truncate text-[13px] font-semibold tracking-[-0.01em] text-slate-900">
              {title}
            </h2>
            {badge && (
              <span className="shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 tabular-nums">
                {badge}
              </span>
            )}
          </div>
          {subtitle && (
            <p className="mt-0.5 truncate text-[11px] text-slate-400">{subtitle}</p>
          )}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {activeFilterLabel && onClearFilter && (
            <button
              type="button"
              onClick={onClearFilter}
              className="inline-flex min-h-[26px] items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10.5px] font-semibold text-indigo-700 transition-colors active:bg-indigo-100"
              title="Filter zurücksetzen"
            >
              <span className="max-w-[110px] truncate">{activeFilterLabel}</span>
              <span aria-hidden="true">×</span>
            </button>
          )}

          {tabs && tabs.length > 1 && onTabChange && (
            <div
              className="inline-flex items-center rounded-lg border border-slate-200/80 bg-slate-100/80 p-0.5"
              role="group"
              aria-label={`${title} Ansicht wählen`}
            >
              {tabs.map((t) => {
                const active = t.id === activeTab;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => onTabChange(t.id)}
                    aria-pressed={active}
                    className={`min-h-[24px] rounded-md px-2 text-[10.5px] font-semibold transition-all ${
                      active
                        ? 'bg-white text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.08)]'
                        : 'text-slate-500 active:text-slate-800'
                    }`}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>
          )}

          {rightSlot}
        </div>
      </div>

      {loading ? (
        <div className="space-y-2.5 py-2">
          <div className="flex gap-2">
            <div className="h-5 w-20 animate-pulse rounded-full bg-slate-100" />
            <div className="h-5 w-24 animate-pulse rounded-full bg-slate-100" />
          </div>
          <div className="h-44 w-full animate-pulse rounded-xl bg-slate-100/90" />
        </div>
      ) : empty ? (
        <div className="flex min-h-[140px] items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/50 px-4 py-6 text-center text-xs text-slate-400">
          {emptyMessage}
        </div>
      ) : (
        <div className="min-w-0 flex-1">{children}</div>
      )}
    </section>
  );
}
