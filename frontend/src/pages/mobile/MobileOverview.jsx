import { useState } from 'react';
import { overviewWindow, hasMeasurement } from './overviewWindow.mjs';

const sections = [
  { title: 'Profilfoto-Lab', description: 'Verkehr und Umsatz', metrics: [
    { label: 'UTM-Klicks', definition: 'Klicks mit Kampagnenkennzeichnung. Referrer allein zählen nicht.' },
    { label: 'Bezahlte Bestellungen', definition: 'Aus bezahlten Bestellungen, ohne Testkonten.' },
    { label: 'Umsatz', definition: 'Währung und Berechnungsart werden mit dem verifizierten Datenanschluss ausgewiesen.' },
  ] },
  { title: 'Instagram', description: 'Veröffentlichungen und Reaktionen', metrics: [
    { label: 'Videos veröffentlicht', definition: 'Videos des verbundenen Kontos, nach Veröffentlichungszeit.' },
    { label: 'Kommentare eingegangen', definition: 'Neue Kommentare auf eigenen Beiträgen, nach Eingangszeit.' },
    { label: 'Antworten auf Kontaktaufnahmen', definition: 'Bestehende Kontaktverläufe mit einer ersten menschlichen Antwort im Zeitraum.' },
  ] },
];

export default function MobileOverview() {
  const [hours, setHours] = useState(6);
  const [asOf, setAsOf] = useState(() => Date.now());
  const range = overviewWindow(hours, asOf);

  return (
    <main className="mx-auto max-w-xl px-4 pb-8 pt-5">
      <header className="mb-5">
        <p className="text-sm font-semibold text-teal-700">Quickly · Intern</p>
        <h1 className="mt-1 break-words text-2xl font-semibold tracking-tight">Kommandozentrale</h1>
      </header>
      <fieldset className="mb-3">
        <legend className="mb-2 text-sm font-medium text-gray-800">Zeitraum</legend>
        <div className="flex flex-wrap gap-2">
          {[4, 6].map((h) => (
            <label key={h} className="relative min-h-12 cursor-pointer">
              <input type="radio" name="overview-range" checked={hours === h} onChange={() => { setHours(h); setAsOf(Date.now()); }} className="peer sr-only" />
              <span className="flex min-h-12 items-center rounded-xl border border-gray-300 bg-white px-4 font-medium peer-checked:border-teal-700 peer-checked:bg-teal-50 peer-checked:text-teal-900 peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2">{h} Std.</span>
            </label>
          ))}
        </div>
      </fieldset>
      <p role="status" className="mb-5 text-sm text-gray-700">{range.label}</p>
      <div className="grid gap-4">
        {sections.map((section) => (
          <section key={section.title} className="rounded-2xl border border-gray-200 bg-white p-4 shadow-sm" aria-label={section.title}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div><h2 className="font-semibold">{section.title}</h2><p className="text-sm text-gray-700">{section.description}</p></div>
              <span className="rounded-full bg-gray-100 px-2 py-1 text-xs font-medium text-gray-800">Nicht verbunden</span>
            </div>
            <dl className="mt-3 divide-y divide-gray-100">
              {section.metrics.map(({ label, definition }) => {
                const metric = { value: null, status: 'disconnected' };
                return <div key={label} className="py-2"><dt className="font-medium">{label}</dt><dd className="mt-0.5 text-sm text-gray-700">{hasMeasurement(metric) ? metric.value : 'Keine Daten verfügbar'}</dd><dd className="mt-0.5 text-sm text-gray-600">{definition}</dd></div>;
              })}
            </dl>
          </section>
        ))}
      </div>
    </main>
  );
}
