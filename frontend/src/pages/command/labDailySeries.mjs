const dayMs=86400000;
function day(value) {
  if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return NaN;
  const n=Date.parse(value+'T00:00:00Z');
  return Number.isFinite(n)&&new Date(n).toISOString().slice(0,10)===value?n:NaN;
}
const berlinFormatter = new Intl.DateTimeFormat('en-CA', {timeZone:'Europe/Berlin', year:'numeric', month:'2-digit', day:'2-digit'});
function berlinDay(now) {
  const p = Object.fromEntries(berlinFormatter.formatToParts(now).map(({type,value})=>[type,value]));
  return day(p.year+'-'+p.month+'-'+p.day);
}
export function matchesLabDailyWindow(daily, now=Date.now()) {
  const end=berlinDay(now)-dayMs;
  return day(daily?.start)===end-6*dayMs && day(daily?.end)===end;
}
export function nextBerlinDayStart(now=Date.now()) {
  const current=berlinDay(now);
  let lower=Math.floor(now), upper=lower+26*3600000;
  while(upper-lower>1){
    const mid=Math.floor((lower+upper)/2);
    if(berlinDay(mid)===current)lower=mid;
    else upper=mid;
  }
  return upper;
}
export function normalizeLabDaily(daily,now=Date.now()) {
  const rows=daily?.series?.utm_closed_days;
  if(!['fresh','partial'].includes(daily?.status)||!Array.isArray(rows)||rows.length!==7)return null;
  if(!matchesLabDailyWindow(daily,now))return null;
  const first=day(daily.start);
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
