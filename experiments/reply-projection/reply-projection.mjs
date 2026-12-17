// Offline, forward-only validator. No provider, routes or storage.
// Trusted complete scans must pin one authorization + normalizer revision per
// scope, page exhaustively and classify every message. Keys are scoped HMACs
// of canonical physical messages; all times are exact UTC epoch milliseconds.
export function project(enabled,baseline,start,end,through,scopes,scans){
 const t=x=>Number.isSafeInteger(x)&&x>=0;
 const token=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
 if(enabled!==true||![baseline,start,end,through].every(t)||!(baseline<=start&&start<end&&end<=through)||
    !Array.isArray(scopes)||!scopes.length||!scopes.every(token)||new Set(scopes).size!==scopes.length||
    !Array.isArray(scans)||scans.some(s=>!s||!scopes.includes(s.scope)))return null;
 let count=0;
 for(const scope of scopes){
  const events=new Map(), spans=[];
  for(const s of scans.filter(s=>s.scope===scope)){
   if(!t(s.start)||!t(s.end)||!(baseline<=s.start&&s.start<s.end&&s.end<=through))return null;
   if(s.end<=start||s.start>=end)continue;
   if(s.complete!==true||!Array.isArray(s.events))return null;
   const keys=new Set();
   for(const e of s.events){
    if(!e||!token(e.key)||!t(e.at)||!(s.start<=e.at&&e.at<s.end)||
       !['human','automated','non-reply'].includes(e.kind))return null;
    const prev=events.get(e.key);
    if(prev&&(prev.at!==e.at||prev.kind!==e.kind))return null;
    events.set(e.key,{at:e.at,kind:e.kind});keys.add(e.key);
   }
   spans.push([s.start,s.end,keys]);
  }
  let cursor=start;
  for(const [lo,hi,keys] of spans.sort((a,b)=>a[0]-b[0])){
   if(lo>cursor)return null;
   for(const [key,e] of events)if(lo<=e.at&&e.at<hi&&!keys.has(key))return null;
   cursor=Math.max(cursor,hi);
  }
  if(cursor<end)return null;
  for(const e of events.values())if(start<=e.at&&e.at<end&&e.kind==='human')count++;
 }
 return count;
}