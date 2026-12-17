import React, { useState } from 'react';
import './CommandCenterView.css';

const labels = {
  fresh: 'Aktuell', ready: 'Aktuell', verified: 'Aktuell',
  sample: 'Beispieldaten', demo: 'Beispieldaten', loading: 'Wird geladen',
  stale: 'Letzter bekannter Stand', partial: 'Unvollständig',
  disconnected: 'Nicht verbunden', error: 'Derzeit nicht verfügbar',
  unavailable: 'Nicht verfügbar', unknown: 'Noch nicht verifiziert',
};
const statusLabel = (status) => labels[status] || labels.unknown;
const verified = ['fresh', 'ready', 'verified', 'stale'];
function formatValue(value, unit) {
  if (typeof value !== 'number') return String(value);
  if (unit === 'EUR') return new Intl.NumberFormat('de-DE',{style:'currency',currency:'EUR'}).format(value);
  return new Intl.NumberFormat('de-DE',{maximumFractionDigits:2}).format(value) + (unit ? ' ' + unit : '');
}

export function CommandCenterView({ areas = [], hours, rangeLabel, onHoursChange, mode = 'sample', surface }) {
  const [pickedArea, setPickedArea] = useState(null);
  const selected = areas.some(area => area.id === pickedArea) ? pickedArea : null;
  const sample = mode === 'sample' || mode === 'demo';
  return (
    <section className="qc" data-surface={surface} aria-label="Kommandozentrale">
      <header className="qc-head">
        <div>
          <p className="qc-kicker">Quickly · Arbeitsbereich</p>
          <h1>Kommandozentrale</h1>
          {sample && <p className="qc-demo">Beispieldaten · keine Live-Kennzahlen</p>}
        </div>
        <div>
          <fieldset className="qc-field">
            <legend>Zeitraum</legend>
            <div className="qc-filters">
              {[4,6].map(h => <button key={h} type="button" onClick={() => onHoursChange?.(h)} aria-pressed={hours === h}>{h} Std.</button>)}
            </div>
          </fieldset>
          <p className="qc-window" aria-live="polite">{rangeLabel}</p>
        </div>
      </header>
      <nav className="qc-tabs" aria-label="Bereiche der Übersicht">
        <button type="button" onClick={() => setPickedArea(null)} aria-pressed={selected === null}>Übersicht</button>
        {areas.map(area => <button key={area.id} type="button" onClick={() => setPickedArea(area.id)} aria-pressed={selected === area.id}>{area.title}</button>)}
      </nav>
      <div className="qc-grid">
        {areas.map(area => (
          <section className={'qc-card' + (selected && selected !== area.id ? ' qc-desktop-hidden' : '')} key={area.id} aria-labelledby={'qc-area-' + area.id}>
            <h2 id={'qc-area-' + area.id}>{area.title}</h2>
            <p>{area.description}</p>
            <p><span className="qc-chip">{sample ? labels.sample : statusLabel(area.status)}</span></p>
            {area.dataThrough && !sample && <p>Erfasst bis {area.dataThrough}</p>}
            {area.metrics?.length ? <dl className="qc-metrics">
              {area.metrics.map(metric => {
                const state = metric.status || area.status;
                const actual = metric.value != null &&
                  (typeof metric.value !== 'number' || Number.isFinite(metric.value)) &&
                  (sample || verified.includes(state));
                return <div className="qc-row" key={metric.id}>
                  <dt>{metric.label}</dt>
                  <dd>
                    <span className="qc-value">{actual ? formatValue(metric.value,metric.unit) : '—'}</span>
                    {!sample && state !== area.status && <span className="qc-note">{statusLabel(state)}</span>}
                    {metric.definition && <span className="qc-note">{metric.definition}</span>}
                  </dd>
                </div>;
              })}
            </dl> : <p>{sample ? 'Keine Beispiel-Kennzahlen für diesen Bereich.' : 'Keine verifizierten Kennzahlen für diesen Zeitraum.'}</p>}
          </section>
        ))}
      </div>
    </section>
  );
}

export default CommandCenterView;
