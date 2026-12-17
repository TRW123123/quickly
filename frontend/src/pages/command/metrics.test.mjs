import { test } from 'node:test';
import { strict as assert } from 'node:assert';
import { assembleAreas } from './metrics.mjs';

test('3 independent providers do not fabricate live metrics', () => {
  const areas = assembleAreas({ hours: 6, mode: 'connected' });
  assert.deepEqual(areas.map(a=>a.id), ['crm','quickly','profilfoto']);
  assert(areas.every(a=>a.status==='disconnected'&&a.metrics.every(m=>m.value===null)));
});
test('sample values are explicit and deterministic by range', () => {
  const six = assembleAreas({ hours: 6, mode: 'sample' });
  const four = assembleAreas({ hours: 4, mode: 'sample' });
  assert.equal(six[1].metrics[0].value, 36);
  assert.equal(four[1].metrics[0].value, 24);
  assert(six.every(a=>a.status==='sample'&&a.metrics.every(m=>m.status==='sample')));
});
test('unknown mode and time are rejected', () => {
  assert.throws(()=>assembleAreas({ hours: 6, mode:'demo' }));
  assert.throws(()=>assembleAreas({ hours: 24, mode:'sample' }));
});

test('separates daily Lab metric, validates zero and never contaminates sample mode', async () => {
  const { withLabDaily } = await import('./metrics.mjs');
  const daily = {status:'fresh',value:0,covered_days:7,start:'2026-12-10',end:'2026-12-16'};
  const a = assembleAreas({ hours: 6, mode: 'connected' });
  assert.equal(withLabDaily(a, 'connected', daily)[2].metrics.at(-1).value, 0);
  assert.match(withLabDaily(a, 'connected', daily)[2].metrics.at(-1).definition, /kein 4-\/6-Stunden/);
  assert.equal(withLabDaily(a, 'connected', {...daily,covered_days:6})[2].metrics.at(-1).value, null);
  const s = assembleAreas({ hours: 6, mode: 'sample' });
  assert.equal(withLabDaily(s,'sample',daily), s);
});
