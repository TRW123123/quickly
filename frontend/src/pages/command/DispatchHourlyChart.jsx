import React,{useState} from 'react';
const format=new Intl.NumberFormat('de-DE');
const axis=new Intl.DateTimeFormat('de-DE',{timeZone:'Europe/Berlin',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const exact=new Intl.DateTimeFormat('de-DE',{timeZone:'Europe/Berlin',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',timeZoneName:'shortOffset',hourCycle:'h23'});
const label=p=>exact.format(new Date(p.start))+' bis '+exact.format(new Date(p.end));
export default function DispatchHourlyChart({series}){
 const {points,total}=series;
 const [selected, setSelected]=useState(points.length-1);
 const max=Math.max(2,...points.map(p=>p.value));
 const p=points[selected];
 return <figure className="qc-daily qc-dispatch" aria-label="Erfasste Versände pro Stunde">
  <figcaption className="qc-panel-head"><h3>Erfasste Versände · je Stunde</h3><span>{format.format(total)} gesamt</span></figcaption>
  <div className="qc-daily-readout"><span title={p.start+' – '+p.end}>{label(p)}</span><strong>{format.format(p.value)}</strong></div>
  <div className="qc-daily-plot">
   <div className="qc-daily-axis" aria-hidden="true"><span>{format.format(max)}</span><span>0</span></div>
   <div className="qc-daily-bars" style={{gridTemplateColumns:'repeat('+points.length+',minmax(0,1fr))'}}>
    {points.map((bucket,i)=><button type="button" className={'qc-daily-bucket'+(bucket.value===0?' qc-daily-zero':'')} key={bucket.start}
     tabIndex={i===selected?0:-1} aria-pressed={i===selected} aria-label={label(bucket)+', '+format.format(bucket.value)+' erfasste Versände'}
     onClick={()=>setSelected(i)} onFocus={()=>setSelected(i)}
     onPointerEnter={e=>{if(e.pointerType==='mouse' && !e.currentTarget.parentElement.contains(e.currentTarget.ownerDocument.activeElement))setSelected(i);}}
     onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const n=e.key==='Home'?0:e.key==='End'?points.length-1:Math.max(0,Math.min(points.length-1,i+(e.key==='ArrowLeft'?-1:1)));e.currentTarget.parentElement.children[n].focus();}}}
     ><span aria-hidden="true" style={{'--qc-height':(100*bucket.value/max)+'%'}}/><small aria-hidden="true">{axis.format(new Date(bucket.start))}</small></button>)}
   </div>
  </div>
  <p className="qc-dispatch-caption">Versandprotokoll · keine Zustell- oder Antwortdaten</p>
 </figure>;
}
