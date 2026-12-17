import {test} from 'node:test';
import assert from 'node:assert/strict';
import {normalizeDispatchHourly as read} from './dispatchHourly.mjs';
const end=Date.parse('2026-10-25T02:30:12.123Z'), values=[2,4,0,1,2,0];
const iso=x=>new Date(x).toISOString().replace('.123Z','.123456Z');
const hour=3600000;
const fixture=n=>{
 const begin=end-n*hour,v=values.slice(-n);
 return {selectedHours:n,data:{status:'fresh',hours:n,start:iso(begin),end:iso(end),value:v.reduce((a,b)=>a+b,0),
 series:{dispatches:v.map((value,i)=>({start:iso(begin+i*hour),end:iso(begin+(i+1)*hour),value}))}}};
};
test('real zero, exact microseconds and overlapping rolling windows across DST',()=>{
 const six=read(fixture(6),6,end),four=read(fixture(4),4,end);
 assert.equal(six.total,9);assert.equal(four.total,3);
 assert.deepEqual(six.points.slice(-4),four.points);assert.equal(six.points[5].value,0);
});
test('rejects unknown, stale, wrong hours, gaps, nonnumbers and sum mismatch',()=>{
 for(const patch of [
  x=>{x.data.status='partial'}, x=>{delete x.data.series}, x=>{x.selectedHours=4},
  x=>{x.data.series.dispatches[3].value=null},x=>{x.data.series.dispatches[3].value=-1},
  x=>{x.data.series.dispatches[3].start=x.data.start},
  x=>{x.data.series.dispatches[3].end=x.data.series.dispatches[3].end.replace('456Z','457Z')},
  x=>{x.data.value++}
 ]){
  const copy=fixture(6);patch(copy);assert.equal(read(copy,6,end),null);
 }
 assert.equal(read(fixture(6),6,end+300001),null);
});
