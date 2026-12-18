const hourUs=3600000000n;
function utc(value){
 if(typeof value!=='string')return null;
 const match=/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?Z$/.exec(value);
 if(!match)return null;
 const ms=Date.parse(match[1]+'Z');
 if(!Number.isFinite(ms)||new Date(ms).toISOString().slice(0,19)!==match[1])return null;
 return BigInt(ms)*1000n+BigInt((match[2]||'').padEnd(6,'0'));
}
const freshnessMs=300000;
export function dispatchEnvelope(request,hours,now=Date.now()){
 const data=request?.selectedHours===hours?request.data:null;
 if(![4,6].includes(hours)||data?.status!=='fresh'||data.hours!==hours||
    !Number.isSafeInteger(data.value)||data.value<0)return null;
 const start=utc(data.start),end=utc(data.end);
 if(start===null||end===null||end-start!==BigInt(hours)*hourUs)return null;
 const current=BigInt(Math.floor(now))*1000n;
 if(end>current+60000000n)return null;
 const endMs=Math.floor(Number(end)/1000);
 return {data,start,end,endMs,expires:endMs+freshnessMs+1,stale:end<current-BigInt(freshnessMs)*1000n};
}
export function normalizeDispatchHourly(dispatch,hours,now=Date.now()){
 const scope=dispatchEnvelope(dispatch,hours,now);
 if(!scope||scope.stale)return null;
 const {data:x,start}=scope;
 const buckets=x.series?.dispatches;
 if(!Array.isArray(buckets)||buckets.length!==hours)return null;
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
