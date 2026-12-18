import React,{useState} from 'react';
import './CommandCenterView.css';
import DispatchHourlyChart from './DispatchHourlyChart.jsx';
import LabDailyChart from './LabDailyChart.jsx';

const demo={
 sent:[5,7,5,8,4,7], replies:[1,1,1,0,2,1],
 clicks:[13,15,7,15,12,15], comments:[3,4,2,4,1,5]
};
const labels={sample:'Beispiel',fresh:'Verifiziert',loading:'Lädt',stale:'Veraltet',partial:'Teilweise verfügbar',disconnected:'Nicht verbunden',error:'Fehler',unavailable:'Nicht verfügbar'};
const get=(a,id)=>a?.metrics?.find(m=>m.id===id);
const num=(m,s)=>typeof m?.value==='number'&&Number.isFinite(m.value)&&(s||m.status==='fresh'||m.status==='stale')?m.value:null;
const form=(n,u)=>n==null?'—':new Intl.NumberFormat('de-DE',u==='EUR'?{style:'currency',currency:'EUR'}:{maximumFractionDigits:2}).format(n);
const tracks={
 quickly:[{id:'sent',label:'Versände',max:8,color:'lime'},{id:'replies',label:'Antworten',max:4,color:'aqua'}],
 lab:[{id:'clicks',label:'UTM-Klicks',max:16,color:'lime'},{id:'comments',label:'IG-Kommentare',max:8,color:'aqua'}]
};
function times(rangeLabel,hours){
 const end=[...(rangeLabel||'').matchAll(/(\d{2}):(\d{2})/g)].at(-1);
 return Array.from({length:hours},(_,i)=>{
 const time=(d)=>{const t=(+end[1]*60 + +end[2]+d*60+1440)%1440;return String(Math.floor(t/60)).padStart(2,'0')+':'+String(t%60).padStart(2,'0');};
 return end?[time(i-hours),time(i-hours)+'–'+time(i-hours+1)]:['−'+(hours-i)+' h','vor '+(hours-i)+' Stunden'];
 });
}
function Track({item,hours,index,select,windowLabels,bars}){
 const series=demo[item.id].slice(-hours);
 const dots=series.map((v,i)=>[100*(i+.5)/hours,100-v/item.max*100]);
 return <div className={'qc-track qc-'+item.color}>
  <header><span>{item.label}</span><strong>{series[index]}</strong><small>{windowLabels[index]?.[1]} · {series.reduce((a,b)=>a+b,0)} gesamt</small></header>
  <div className="qc-plot">
   <div className="qc-yaxis" aria-hidden="true"><span>{item.max}</span><span>{item.max/2}</span><span>0</span></div>
   <div className="qc-graph">
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
     <path className="qc-lines" d="M0 1H100 M0 50H100 M0 99H100" vectorEffect="non-scaling-stroke"/>
     {bars?dots.map(([x,y],i)=><rect key={i} x={x-26/hours} y={y} width={52/hours} height={100-y} className={index===i?'qc-lit':'qc-bar'}/>):<>
      <polygon points={'0,100 '+dots.map(d=>d.join(',')).join(' ')+' 100,100'} className="qc-area"/>
      <polyline points={dots.map(d=>d.join(',')).join(' ')} className="qc-trace" vectorEffect="non-scaling-stroke"/>
     </>}
     <path d={'M '+dots[index][0]+' 0V100'} className="qc-cross" vectorEffect="non-scaling-stroke"/>
    </svg>
    <div className="qc-scrub">{windowLabels.map(([stamp,full],i)=><button type="button" key={i} tabIndex={i===index?0:-1} aria-pressed={i===index} aria-label={item.label+' '+full+', '+series[i]} onFocus={()=>select(i)} onPointerEnter={e=>{if(e.pointerType==='mouse') select(i);}} onClick={()=>select(i)} onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const step=e.key==='Home'?0:e.key==='End'?hours-1:Math.max(0,Math.min(hours-1,i+(e.key==='ArrowLeft'?-1:1)));e.currentTarget.parentElement.children[step].focus();}}}><small>{stamp}</small></button>)}</div>
   </div>
  </div>
 </div>;
}
function MetricDetails({area,sample}){
 if(!area)return null;
 return <details className="qc-details"><summary>Kennzahlen & Definitionen</summary><table aria-label={'Kennzahlen '+area.title}><tbody>{(area.metrics||[]).map(m=><tr key={m.id}><th scope="row">{m.label}<small>{m.definition}</small></th><td>{form(num(m,sample),m.unit)}{!sample&&<small>{labels[m.status]||'Nicht verifiziert'}</small>}</td></tr>)}</tbody></table></details>;
}
export function CommandCenterView({areas=[],hours,rangeLabel,onHoursChange,mode='sample',surface,labDailySeries,dispatchHourly,onLabRetry}){
 const sample=mode==='sample'||mode==='demo';
 const [pick,setPick]=useState(null), [anchor,setAnchor]=useState(0);
 const index=Math.max(0,hours-1-anchor);
 const select=i=>setAnchor(hours-1-i);
 const windows=times(rangeLabel,hours);
 const [lab,quick,crm]=['profilfoto','quickly','crm'].map(id=>areas.find(a=>a.id===id));
 const show=id=>!pick||pick===id;
 const val=(a,id)=>{const m=get(a,id);return m?.status==='stale'&&!sample?null:num(m,sample);};
 const source=(a)=>sample?labels.sample:labels[a?.status]||'Nicht verifiziert';
 const primary=sample?[['UTM-Klicks',val(lab,'clicks')],['Instagram-Kommentare',val(lab,'comments')],['Menschliche Antworten',val(quick,'replies')]]:[['UTM-Klicks · 7 Tage',val(lab,'utm_closed_days')],['Instagram-Kommentare',val(lab,'comments')],['Erfasste Versände',val(quick,'sent')]];
 const missing=(a,key)=>{
   const metrics=key==='lab' ? [['revenue','Umsatz'],['comments','Instagram-Kommentare']] : [['replies','Menschliche Antworten']];
   return metrics.filter(([id])=>val(a,id)===null).map(([,label])=>label).join(' · ');
 };
 const plot=(a,key,title)=>a&&show(a.id)&&<section className={'qc-panel qc-'+key} aria-label={title}><div className="qc-panel-head"><h2>{title}</h2><span>{!sample && key==='lab' && labDailySeries ? (labDailySeries.covered>0 ? labels.partial : 'Keine bestätigten Werte') : source(a)}</span></div>
   {sample?<><p className="qc-time">{windows[index]?.[1]} · Berlin</p>{tracks[key].map(item=><Track key={item.id} item={item} hours={hours} index={index} select={select} windowLabels={windows} bars={key==='quickly'}/>)}</>:key==='quickly'&&dispatchHourly?<DispatchHourlyChart key={dispatchHourly.points[0].start} series={dispatchHourly}/>:key==='lab'&&labDailySeries?<LabDailyChart key={labDailySeries.points[6].date} series={labDailySeries}/>:<div className="qc-empty">Kein bestätigter Stundenverlauf.{val(a,'sent')!==null&&<strong>{form(val(a,'sent'))} erfasste Versände im Zeitraum</strong>}{val(a,'utm_closed_days')!==null&&<strong>{form(val(a,'utm_closed_days'))} UTM-Klicks · 7 abgeschlossene Tage</strong>}</div>}
   {!sample && missing(a,key) && <p className="qc-missing"><strong>Nicht verfügbar:</strong> {missing(a,key)}</p>}
   {!sample && key==='lab' && onLabRetry && <button type="button" className="qc-retry" onClick={onLabRetry}>Profilfoto-Lab erneut laden</button>}
   <MetricDetails area={a} sample={sample}/></section>;
 const crmBars=sample?[['Offene Chancen',12],['Gewonnen (Beispielbestand)',3],['Fällige Nachfassaktionen',3]]:[['Offene Chancen',val(crm,'open')],['Gewonnene Chancen',val(crm,'won')]].filter(x=>x[1]!==null);
 const maxCRM=Math.max(12,...crmBars.map(x=>x[1]));
 return <section className="qc" data-surface={surface} aria-label="Kommandozentrale"><header className="qc-head">
  <div><p className="qc-brand">QUICKLY / KOMMANDOZENTRALE</p><h1>Aktivität</h1></div>
  <fieldset><legend>{sample?'Zeitraum':'Versandzeitraum'}</legend>{[4,6].map(h=><button type="button" key={h} aria-pressed={hours===h} onClick={()=>onHoursChange?.(h)}>{h} Std.</button>)}</fieldset>
 </header><div className="qc-tools"><span className={sample?'qc-badge':'qc-range'}>{sample?'BEISPIELDATEN':rangeLabel}</span>{sample&&<span className="qc-range">{rangeLabel}</span>}
 <nav aria-label="Arbeitsbereiche"><button type="button" aria-pressed={!pick} onClick={()=>setPick(null)}>Alle</button>{[lab,quick,crm].filter(Boolean).map(a=><button type="button" key={a.id} aria-pressed={pick===a.id} onClick={()=>setPick(a.id)}>{a.title}</button>)}</nav></div>
 {!pick&&<div className="qc-summary">{primary.map(([label,n])=><div key={label}><strong>{form(n)}</strong><span>{label}</span></div>)}</div>}
 <div className="qc-deck">
 {plot(lab,'lab','Profilfoto-Lab & Instagram')}
 <div className="qc-stack" hidden={!show('quickly')&&!show('crm')}>
 {plot(quick,'quickly','Quickly · E-Mail-Aktivität')}
 {crm&&show('crm')&&<section className="qc-panel qc-crm" aria-label="CRM"><div className="qc-panel-head"><h2>CRM · Bestand</h2><span>{source(crm)}{!sample&&crm.dataThrough?' · '+crm.dataThrough:''}</span></div>
 <div className="qc-crm-chart">{crmBars.length?crmBars.map(([label,n])=><div key={label} className="qc-crm-row"><span>{label}</span><strong>{form(n)}</strong><meter aria-label={label} min="0" max={maxCRM} value={n}/></div>):<div className="qc-empty">Kein bestätigter CRM-Bestand.</div>}</div><MetricDetails area={crm} sample={sample}/></section>}
 </div></div></section>;
}
export default CommandCenterView;
