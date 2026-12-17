import {test} from 'node:test';
import assert from 'node:assert/strict';
import {normalizeLabDaily} from './labDailySeries.mjs';
const now=Date.parse('2026-03-30T22:30:00Z'); // Mar 31 00:30 in Berlin, after DST switch
const values=[5,0,3,9,1,1,2], days=Array.from({length:7},(_,i)=>'2026-03-'+(24+i));
const valid={start:days[0],end:days[6],status:'fresh',covered_days:7,value:21,series:{utm_closed_days:days.map((date,i)=>({date,value:values[i]}))}};
test('anchors seven complete calendar days across a Berlin DST transition',()=>{
 const s=normalizeLabDaily(valid,now);
 assert.equal(s.points[1].value,0);
 assert.equal(s.total,21);
 assert.equal(s.points[0].date,days[0]);
 assert.equal(s.points[6].date,days[6]);
});
test('partial coverage preserves null but excludes the incomplete total',()=>{
 const p=structuredClone(valid);
 p.status='partial'; p.covered_days=6;p.value=null;p.series.utm_closed_days[0].value=null;
 const s=normalizeLabDaily(p,now);
 assert.equal(s.points[0].value,null);
 assert.equal(s.points[1].value,0);
 assert.equal(s.total,null);
});
test('rejects unknown / stale range, bad total, bad dates, malformed counts',()=>{
 for (const edit of [
  x=>{x.status='disconnected'},x=>{x.value=20},x=>{x.series.utm_closed_days[1].date=x.start},
  x=>{x.series.utm_closed_days[2].value=-1},x=>{x.series.utm_closed_days.reverse()},
  x=>{delete x.series},x=>{x.series.utm_closed_days[3].value=undefined}
 ]){
  const copy=structuredClone(valid);edit(copy);assert.equal(normalizeLabDaily(copy,now),null);
 }
 assert.equal(normalizeLabDaily(valid,now+86400000),null);
});
