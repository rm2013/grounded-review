import test from 'node:test';
import assert from 'node:assert/strict';
import { PR_CHART, placePrAnnotations } from './chartLayout.js';

const plotRight = PR_CHART.left + PR_CHART.plotWidth;

test('annotation near recall 1.0 flips left and stays inside the plot', () => {
  const [placed] = placePrAnnotations([
    {
      id: 'near-one',
      text: 'live @ 0.90: P 0.42, R 1.00',
      recall: 1.0,
      precision: 0.42,
    },
  ]);
  assert.equal(placed.textAnchor, 'end');
  assert.ok(placed.box.right <= plotRight + 1e-9);
  assert.ok(placed.box.left >= PR_CHART.left);
  assert.ok(placed.box.top >= PR_CHART.top);
  assert.ok(placed.box.bottom <= PR_CHART.top + PR_CHART.plotHeight);
});

test('two annotations near recall 1.0 do not overlap each other', () => {
  const placed = placePrAnnotations([
    {
      id: 'baseline',
      text: 'baseline @ 0.80',
      recall: 0.98,
      precision: 0.55,
    },
    {
      id: 'current',
      text: 'live @ 0.90: P 0.42, R 1.00',
      recall: 1.0,
      precision: 0.42,
    },
  ]);
  assert.equal(placed.length, 2);
  for (const p of placed) {
    assert.equal(p.textAnchor, 'end');
    assert.ok(p.box.right <= plotRight + 1e-9);
  }
  const [a, b] = placed.map((p) => p.box);
  const overlap = !(
    a.right <= b.left ||
    b.right <= a.left ||
    a.bottom <= b.top ||
    b.bottom <= a.top
  );
  assert.equal(overlap, false);
});

test('annotations near the top-left stay within the plot', () => {
  const [placed] = placePrAnnotations([
    { id: 'top', text: 'baseline @ 0.80', recall: 0.2, precision: 1.0 },
  ]);
  assert.equal(placed.textAnchor, 'start');
  assert.ok(placed.box.left >= PR_CHART.left);
  assert.ok(placed.box.top >= PR_CHART.top);
});
