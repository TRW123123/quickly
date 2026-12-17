import { test } from 'node:test';
import assert from 'node:assert/strict';
import { overviewWindow, hasMeasurement } from './overviewWindow.mjs';

for (const date of ['2026-03-29T04:30:00Z', '2026-10-25T04:30:00Z']) {
  for (const hours of [4, 6]) {
    test(`elapsed ${hours}h at DST boundary ${date}`, () => {
      const now = Date.parse(date);
      const range = overviewWindow(hours, now);
      assert.equal(Date.parse(range.end) - Date.parse(range.start), hours * 3600000);
      assert.match(range.label, /Berlin$/);
    });
  }
}
test('rejects unknown window', () => assert.throws(() => overviewWindow(5)));
test('never renders unavailable data as zero', () => {
  assert.equal(hasMeasurement({ status: 'disconnected', value: 0 }), false);
  assert.equal(hasMeasurement({ status: 'fresh', value: null }), false);
  assert.equal(hasMeasurement({ status: 'fresh', value: 0 }), true);
});
