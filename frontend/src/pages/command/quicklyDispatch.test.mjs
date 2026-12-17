
import { test } from 'node:test';
import { strict as assert } from 'node:assert';
import { assembleAreas, withQuicklyDispatch } from './metrics.mjs';

test('uses scoped dispatch measurement only for exact selected UTC window', () => {
  const a = assembleAreas({ hours: 6, mode: 'connected' });
  const result = {status:'fresh',value:0,hours:6,start:'2026-12-17T06:00:00Z',end:'2026-12-17T12:00:00Z'};
  const metric = (selectedHours, data) => withQuicklyDispatch(a,'connected',6,{selectedHours,data})[1].metrics[0];
  assert.equal(metric(6,result).value, 0);
  assert.match(metric(6,result).definition, /Keine Zustellbestätigung/);
  assert.equal(metric(4,result).status, 'loading');
  assert.equal(metric(6,{...result,start:'2026-12-17T08:00:00Z'}).value, null);
  const s = assembleAreas({hours:6,mode:'sample'});
  assert.equal(withQuicklyDispatch(s,'sample',6,{selectedHours:6,data:result}),s);
});
