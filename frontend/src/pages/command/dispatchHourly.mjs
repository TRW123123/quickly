const hourUs=3600000000n;
function utc(value){
 if(typeof value!=='string')return null;
 const match=/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?Z$/.exec(value);
 if(!match)return null;
 const ms=Date.parse(match[1]+'Z');
 if(!Number.isFinite(ms)||new Date(ms).toISOString().slice(0,19)!==match[1])return null;
 return BigInt(ms)*1000n+BigInt((match[2]||'').padEnd(6,'0'));
}
export function normalizeDispatchHourly(dispatch,hours,now=Date.now()){
 const x=dispatch?.selectedHours===hours?dispatch.data:null;
 const buckets=x?.series?.dispatches;
 if(![4,6].includes(hours)||x?.status!=='fresh'||x.hours!==hours||!Array.isArray(buckets)||buckets.length!==hours)return null;
 const start=utc(x.start),end=utc(x.end);
 if(start===null||end===null||end-start!==BigInt(hours)*hourUs)return null;
 const current=BigInt(Math.floor(now))*1000n;
 if(end>current+60000000n||end<current-300000000n)return null;
 let total=0;
 const points=[];
 for(let i=0;i<hours;i++){
  const bucket=buckets[i];
  if(utc(bucket?.start)!==start+BigInt(i)*hourUs||utc(bucket?.end)!==start+BigInt(i+1)*hourUs||
     !Number.isSafeInteger(bucket?.value)||bucket.value<0)return null;
  total+=bucket.value;
  points.push({start:bucket.start,end:bucket.end,value:bucket.value});
 }
 return Number.isSafeInteger(total)&&total===x.value?{points,total}:null;
}
