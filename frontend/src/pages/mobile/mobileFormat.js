export function formatEur(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '0 €';
  return new Intl.NumberFormat('de-DE', {
    style: 'currency',
    currency: 'EUR',
    maximumFractionDigits: num >= 100 || Number.isInteger(num) ? 0 : 2,
  }).format(num);
}

export function formatInt(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '0';
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 0 }).format(num);
}

export function formatShortDate(isoDate) {
  if (!isoDate) return '—';
  const parts = String(isoDate).slice(0, 10).split('-');
  if (parts.length !== 3) return String(isoDate);
  return `${parts[2]}.${parts[1]}.`;
}

export function formatTodayLabel() {
  return new Date().toLocaleDateString('de-DE', {
    weekday: 'long',
    day: 'numeric',
    month: 'short',
  });
}

export function formatPct(part, whole) {
  const p = Number(part);
  const w = Number(whole);
  if (!Number.isFinite(p) || !Number.isFinite(w) || w <= 0) return null;
  const pct = (p / w) * 100;
  return pct < 10 && pct > 0 ? `${pct.toFixed(1).replace('.', ',')} %` : `${Math.round(pct)} %`;
}
