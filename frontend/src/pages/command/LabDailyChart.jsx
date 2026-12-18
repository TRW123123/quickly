import React,{useState} from 'react';
const print=n=>new Intl.NumberFormat('de-DE').format(n);
const date=d=>d.slice(8,10)+'.'+d.slice(5,7)+'.';
export default function LabDailyChart({series}){
 const [index,setIndex]=useState(6);
 const {points,total,covered}=series;
 const max=Math.max(2,...points.map(p=>p.value??0));
 const chosen=points[index];
 return <figure className="qc-daily" aria-labelledby="qc-daily-title">
 <figcaption className="qc-panel-head">
   <h3 id="qc-daily-title">UTM-Klicks · 7 abgeschlossene Tage</h3>
   <span>{date(points[0].date)}–{date(points[6].date)} · Berlin</span>
 </figcaption>
 <div className="qc-daily-readout">
  <span>{date(chosen.date)} <strong>{chosen.value===null?'Keine Daten':print(chosen.value)}</strong></span>
  <span>{total===null?covered+' von 7 Tagen erfasst':print(total)+' gesamt'}</span>
 </div>
 <div className="qc-daily-plot">
  <div className="qc-daily-axis" aria-hidden="true"><span>{print(max)}</span><span>0</span></div>
  <div className="qc-daily-bars">
  {points.map((p,i)=><button type="button" className={'qc-daily-bucket'+(p.value===null?' qc-daily-missing':p.value===0?' qc-daily-zero':'')} key={p.date}
    tabIndex={i===index?0:-1} aria-pressed={i===index} aria-label={date(p.date)+', '+(p.value===null?'Keine Daten':print(p.value)+' Klicks')}
    onClick={()=>setIndex(i)} onFocus={()=>setIndex(i)}
    onPointerEnter={e=>{if(e.pointerType==='mouse' && !e.currentTarget.parentElement.contains(e.currentTarget.ownerDocument.activeElement))setIndex(i);}}
    onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const n=e.key==='Home'?0:e.key==='End'?6:Math.max(0,Math.min(6,i+(e.key==='ArrowLeft'?-1:1)));e.currentTarget.parentElement.children[n].focus();}}}
  ><span aria-hidden="true" style={{'--qc-height':p.value===null?'100%':(100*p.value/max)+'%'}}/><small aria-hidden="true">{p.date.slice(-2)}</small></button>)}
  </div>
 </div>
 </figure>;
}
