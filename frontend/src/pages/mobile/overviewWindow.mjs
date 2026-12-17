const berlin = new Intl.DateTimeFormat('de-DE', {
  timeZone: 'Europe/Berlin', day: '2-digit', month: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

export function overviewWindow(hours, now = Date.now()) {
  if (![4, 6].includes(hours) || !Number.isFinite(now)) throw new RangeError('Ungültiger Zeitraum');
  const end = new Date(now);
  const start = new Date(now - hours * 3600000);
  return { start: start.toISOString(), end: end.toISOString(), label: berlin.formatRange(start, end) + ' · Berlin' };
}

export const hasMeasurement = (metric) =>
  ['fresh', 'partial', 'stale'].includes(metric.status) && Number.isFinite(metric.value);
