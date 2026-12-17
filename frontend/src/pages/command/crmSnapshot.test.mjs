import test from 'node:test';
import assert from 'node:assert/strict';
import { assembleAreas, withCrmSnapshot } from './metrics.mjs';

const data = {status:'fresh',scope:'snapshot',metrics:{open_count:15,won_count:0},read_at:'2026-12-17T13:40:00.123456+00:00'};
const areas = (hours,mode='connected') => assembleAreas({hours,mode});
const crm = input => input.find(x => x.id==='crm');
const model = (data,hours=6) => crm(withCrmSnapshot(areas(hours),'connected',data));
test('snapshot uses UTC query time, preserves a real zero, and does not change with period', () => {
  const x = model(data);
  assert.deepEqual(x, model(data,4));
  assert.equal(x.dataThrough,'Bestand abgerufen: 2026-12-17 13:40:00 UTC');
  assert.equal(x.status,'partial');
  assert.deepEqual(x.metrics.map(y=>[y.value,y.status]),[[15,'fresh'],[0,'fresh'],[null,'disconnected']]);
  assert.match(x.metrics[0].label,/aktueller Bestand/);
  assert.match(x.metrics[1].definition,/Kein Gewinnzeitpunkt und kein 4-\/6-Stunden-Wert/);
});
test('off, loading, denied, and malformed payloads never yield a number or a data time', ()=> {
  for (const [payload,state] of [
    [null,'disconnected'],[{status:'loading'},'loading'],[{status:'disconnected'},'disconnected'],[{status:'error'},'error'],
    [{...data,scope:'window'},'error'],[{...data,read_at:'2026-02-31T13:40:00Z'},'error'],
    [{...data,read_at:'2026-12-17T14:40:00+01:00'},'error'],[{...data,read_at:1},'error'],
    [{...data,metrics:{open_count:'15',won_count:0}},'error'],[{...data,metrics:{open_count:15,won_count:-1}},'error'],
    [{...data,metrics:{open_count:15}},'error'],
  ]) {
    const x = model(payload);
    assert.equal(x.status,state);
    assert.equal(x.dataThrough,undefined);
    assert.deepEqual(x.metrics.map(y=>y.value),[null,null,null]);
  }
});
test('sample is isolated and existing other source states stay unchanged', ()=>{
  const sample = areas(6,'sample');
  assert.strictEqual(withCrmSnapshot(sample,'sample',data),sample);
  const a = areas(6);
  assert.deepEqual(withCrmSnapshot(a,'connected',data).slice(1),a.slice(1));
});
