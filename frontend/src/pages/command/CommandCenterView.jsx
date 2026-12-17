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
const fixture = {4:[9,17,12,16],6:[8,15,12,18,14,10]};
function Pulse({series,rangeLabel}) {
 const [index,setIndex]=useState(series.length-1);
 const selected=Math.min(index,series.length-1);
 const parsed=[...(rangeLabel||'').matchAll(/(\d{2}):(\d{2})/g)].at(-1);
 const label=i=>{
  const delta=series.length-i;
  if(!parsed) return 'vor '+delta+' Std.';
  const hour=(n)=>{const total=(+parsed[1]*60 + +parsed[2]-n*60+1440)%1440;return String(Math.floor(total/60)).padStart(2,'0')+':'+String(total%60).padStart(2,'0');};
  return hour(delta)+'–'+hour(delta-1)+' Uhr';
 };
 return <figure><figcaption>Beispielverlauf · je Stunde · Skala 0–20</figcaption>
 <p className="qc-reading" aria-live="polite"><strong>{series[selected]}</strong> Klicks <span>· {label(selected)}</span></p>
 <ol aria-hidden="true">{series.map((n,i)=><li data-pick={i===selected} key={i} onPointerEnter={()=>setIndex(i)} onClick={()=>setIndex(i)}><span style={{'--n':n*5+'%'}}/><small>−{series.length-i} h</small></li>)}</ol>
 <input aria-label="Stunde im Beispielverlauf" aria-valuetext={label(selected)+', '+series[selected]+' Klicks'} type="range" min="0" max={series.length-1} value={selected} onChange={e=>setIndex(Number(e.target.value))}/>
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
 const series=fixture[hours];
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
   {!current&&<div className="qc-front">
    <section className="qc-brief" aria-labelledby="qc-focus"><p className="qc-kicker">01 / PRIORITÄTEN</p><h2 id="qc-focus">Zuerst ansehen</h2>
      <ul>{signal.map(([label,action,row])=><li key={label}>
        <button type="button" disabled={!row} onClick={()=>setPick(row.a.id)}>
          <span><small>{label}</small><strong>{action}</strong></span>
          <b>{row&&usable(row.m,row.a,sample)?formatValue(row.m.value):'—'}</b><span aria-hidden="true">›</span>
        </button>
      </li>)}</ul>
    </section>
    <section className="qc-pulse" aria-labelledby="qc-trend">
      <p className="qc-kicker">02 / ZEITVERLAUF</p><h2 id="qc-trend">Profilfoto-Lab · UTM-Klicks</h2>
      {sample&&series?<Pulse key={hours} series={series} rangeLabel={rangeLabel}/>:
       <p className="qc-quiet">Kein bestätigter Stundenverlauf verfügbar.</p>}
    </section>
   </div>}
   <section aria-labelledby="qc-work">
    <div className="qc-section-head"><div><p className="qc-kicker">03 / ARBEITSBEREICHE</p><h2 id="qc-work">{current?'Kennzahlen':'Alle Kennzahlen'}</h2></div>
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
