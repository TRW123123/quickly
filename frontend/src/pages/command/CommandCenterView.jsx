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

const themes = {crm:['01','Beziehungen'],quickly:['02','Outreach'],profilfoto:['03','Akquise']};
function usable(item, area, sample) {
 return item?.value != null && (typeof item.value !== 'number' || Number.isFinite(item.value))
 && (sample || verified.includes(item.status || area.status));
}
const sampleSeries = {utm:[13,15,7,15,12,15],ig:[3,4,2,4,1,5]};
function Pulse({rangeLabel,hours}) {
 const [kind,setKind]=useState('utm');
 const counts=sampleSeries[kind].slice(-hours);
 const max=kind==='utm'?20:8;
 const [index,setIndex]=useState(counts.length-1);
 const selected=Math.min(index,counts.length-1);
 const parsed=[...(rangeLabel||'').matchAll(/(\d{2}):(\d{2})/g)].at(-1);
 const label=i=>{
  const delta=counts.length-i;
  if(!parsed) return 'vor '+delta+' Std.';
  const hour=(n)=>{const total=(+parsed[1]*60 + +parsed[2]-n*60+1440)%1440;return String(Math.floor(total/60)).padStart(2,'0')+':'+String(total%60).padStart(2,'0');};
  return hour(delta)+'–'+hour(delta-1)+' Uhr';
 };
 const dots=counts.map((n,i)=>[18+i*564/(counts.length-1),120-n/max*100]);
 return <figure>
  <div className="qc-series" aria-label="Trend-Kennzahl">
    <button type="button" aria-pressed={kind==='utm'} onClick={()=>setKind('utm')}>UTM-Klicks</button>
    <button type="button" aria-pressed={kind==='ig'} onClick={()=>setKind('ig')}>IG-Kommentare</button>
  </div>
  <figcaption>Beispielverlauf · je Stunde · Skala 0–{max}</figcaption>
  <div className="qc-readout"><p className="qc-reading"><strong>{counts.reduce((sum,n)=>sum+n,0)}</strong> gesamt · {hours} Std.</p><p className="qc-reading" aria-live="polite"><strong>{counts[selected]}</strong> {kind==='utm'?'Klicks':'Kommentare'} <span>· {label(selected)}</span></p></div>
  <div className="qc-chart"><div className="qc-yaxis" aria-hidden="true">{[max,max*.75,max*.5,max*.25,0].map(n=><span key={n}>{n}</span>)}</div>
   <svg viewBox="0 0 600 132" width="600" height="132" preserveAspectRatio="none" aria-hidden="true">
     {[20,45,70,95,120].map(y=><path key={y} d={'M0 '+y+'H600'} stroke="currentColor" vectorEffect="non-scaling-stroke" className="qc-gridline"/>)}
     <path d={'M '+dots.map(point=>point.join(' ')).join(' L ')} fill="none" stroke="currentColor" strokeLinejoin="round" strokeWidth="2.5" vectorEffect="non-scaling-stroke"/>
     <path d={'M '+dots[selected][0]+' 12V120'} stroke="currentColor" strokeDasharray="3 4" vectorEffect="non-scaling-stroke"/>
   </svg>
   <div className="qc-hotspots" aria-label="Stunde auswählen">{counts.map((n,i)=><button type="button" key={i} onPointerEnter={()=>setIndex(i)} onClick={()=>setIndex(i)} onFocus={()=>setIndex(i)} onKeyDown={e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const step=e.key==='ArrowLeft'?-1:1;e.currentTarget.parentElement.children[Math.max(0,Math.min(counts.length-1,i+step))].focus();}}} aria-pressed={i===selected} aria-label={label(i)+', '+n}><small>−{counts.length-i} h</small></button>)}</div>
  </div>
 </figure>;
}

export function CommandCenterView({areas=[],hours,rangeLabel,onHoursChange,mode='sample',surface}){
 const [pick,setPick]=useState(null);
 const sample=mode==='sample'||mode==='demo';
 const current=areas.find(x=>x.id===pick);
 const rows=areas.flatMap(a=>(a.metrics||[]).map(m=>({a,m})));
 const find=(area,match)=>rows.find(({a,m})=>a.id===area&&match.test(m.label));
 const signal=[
 ['CRM','Fällige Nachfassaktionen',find('crm',/Nachfass/i)],
 ['Quickly','Positive Rückmeldungen',find('quickly',/Positiv/i)],
 ['Instagram','Neue Kommentare',find('profilfoto',/Kommentare/i)],
 ];
 const totals=[find('quickly',/Menschliche Antworten/i),find('profilfoto',/^UTM-Klicks$/i),find('profilfoto',/Kommentare/i)];
 return <section className="qc" data-surface={surface} aria-label="Kommandozentrale">
  <aside className="qc-rail">
    <strong className="qc-brand"><b aria-hidden="true">Q</b> Quickly</strong>
    <p>ARBEITSBEREICH</p>
    <nav aria-label="Bereiche der Übersicht">
     <button type="button" aria-pressed={!current} onClick={()=>setPick(null)}><i aria-hidden="true">◈</i><span>Übersicht</span></button>
     {areas.map(a=><button type="button" key={a.id} aria-pressed={pick===a.id} onClick={()=>setPick(a.id)}><i aria-hidden="true">{themes[a.id]?.[0]||'—'}</i><span>{a.title}</span></button>)}
    </nav>
    <small>Nur Ansicht · kein Versand</small>
  </aside>
  <div className="qc-main">
   <header className="qc-head">
    <div><p className="qc-kicker">OPERATIVE ÜBERSICHT / {current?.title||'ALLE BEREICHE'}</p><h1>{current?.title||'Kommandozentrale'}</h1>
     <p className="qc-muted">{current?.description||'Was reinkam. Was offen ist. Was sich bewegt.'}</p></div>
    <div className="qc-clock">
     <fieldset><legend>Zeitraum</legend>{[4,6].map(h=><button key={h} type="button" onClick={()=>onHoursChange?.(h)} aria-pressed={hours===h}>{h} Std.</button>)}</fieldset>
     <p aria-live="polite">{rangeLabel}</p>
    </div>
   </header>
   {sample&&<p className="qc-demo">VORSCHAU · Beispieldaten, keine Live-Kennzahlen</p>}
   {!current&&<section className="qc-summary" aria-label="Kennzahlen im gewählten Zeitraum">{totals.map((entry,i)=><div key={i}><strong>{entry&&usable(entry.m,entry.a,sample)?formatValue(entry.m.value):'—'}</strong><span>{['Menschliche Antworten','UTM-Klicks','Instagram-Kommentare'][i]}</span></div>)}</section>}
   {!current&&<div className="qc-front">
    <section className="qc-brief" aria-labelledby="qc-focus"><p className="qc-kicker">PRIORITÄTEN</p><h2 id="qc-focus">Zuerst ansehen</h2>
      <ul>{signal.map(([label,action,row])=><li key={label}>
        <button type="button" disabled={!row} onClick={()=>setPick(row.a.id)}>
          <span><small>{label}</small><strong>{action}</strong></span>
          <b>{row&&usable(row.m,row.a,sample)?formatValue(row.m.value):'—'}</b><span aria-hidden="true">›</span>
        </button>
      </li>)}</ul>
    </section>
    <section className="qc-pulse" aria-labelledby="qc-trend">
      <p className="qc-kicker">ZEITVERLAUF</p><h2 id="qc-trend">Aktivität über Zeit</h2>
      {sample&&[4,6].includes(hours)?<Pulse key={hours} rangeLabel={rangeLabel} hours={hours}/>:
       <p className="qc-quiet">Kein bestätigter Stundenverlauf verfügbar.</p>}
    </section>
   </div>}
   <section aria-labelledby="qc-work">
    <div className="qc-section-head"><div><p className="qc-kicker">ARBEITSBEREICHE</p><h2 id="qc-work">{current?'Kennzahlen':'Alle Kennzahlen'}</h2></div>
     {current&&<button type="button" onClick={()=>setPick(null)}>Alle Bereiche</button>}</div>
    <div className="qc-grid">
     {(current?[current]:areas).map(a=><section className="qc-card" key={a.id} aria-labelledby={'qc-area-'+a.id}>
      <header><span>{themes[a.id]?.[1]||'Metriken'}</span><h3 id={'qc-area-'+a.id}>{a.title}</h3>
       <p className="qc-chip">{sample?labels.sample:statusLabel(a.status)}{a.dataThrough&&!sample?' · '+a.dataThrough:''}</p></header>
      {a.metrics?.length?<table aria-label={'Kennzahlen '+a.title}><thead><tr><th scope="col">Kennzahl</th><th scope="col">Wert</th></tr></thead><tbody>
       {a.metrics.map(m=><tr key={m.id}><th scope="row">{m.label}{m.definition&&<small>{m.definition}</small>}</th><td>
        <strong>{usable(m,a,sample)?formatValue(m.value,m.unit==='Anzahl'?null:m.unit):'—'}</strong>
        {!sample&&m.status&&m.status!==a.status&&<small>{statusLabel(m.status)}</small>}
       </td></tr>)}</tbody></table>:<p className="qc-quiet">Keine verifizierten Kennzahlen für diesen Zeitraum.</p>}
     </section>)}
    </div>
   </section>
  </div>
 </section>;
}
export default CommandCenterView;
