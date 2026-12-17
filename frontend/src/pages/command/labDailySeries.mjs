const dayMs=86400000;
function day(value) {
  if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return NaN;
  const n=Date.parse(value+'T00:00:00Z');
  return Number.isFinite(n)&&new Date(n).toISOString().slice(0,10)===value?n:NaN;
}
export function normalizeLabDaily(daily,now=Date.now()) {
  const rows=daily?.series?.utm_closed_days;
  if(!['fresh','partial'].includes(daily?.status)||!Array.isArray(rows)||rows.length!==7)return null;
  const parts=Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Berlin',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(now).map(p=>[p.type,p.value]));
  const end=day(parts.year+'-'+parts.month+'-'+parts.day)-dayMs;
  const first=end-6*dayMs;
  if(day(daily.start)!==first||day(daily.end)!==end)return null;
  let covered=0,sum=0;
  let points=[];
  for(let i=0;i<rows.length;i++){
    const row=rows[i];
    if(day(row?.date)!==first+i*dayMs)return null;
    const value=row.value;
    if(value!==null&&(!Number.isSafeInteger(value)||value<0))return null;
    if(value!==null){ covered++; sum+=value; }
    points.push({date:row.date,value});
  }
  if(!Number.isSafeInteger(sum)||daily.covered_days!==covered)return null;
  if(covered===7&&(daily.status!=='fresh'||daily.value!==sum))return null;
  if(covered<7&&(daily.status!=='partial'||daily.value!==null))return null;
  return {points,covered,total:covered===7?sum:null};
}
