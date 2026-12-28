import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { INTERVAL_METHODS, intervalLabel, intervalTip } from './intervalMethods.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));

function readSource(relative) {
  return fs.readFileSync(path.join(HERE, relative), 'utf8');
}

test('badge labels map exactly to the interval methods returned by the backend', () => {
  assert.equal(intervalLabel('wilson'), 'WILSON');
  assert.equal(intervalLabel('record_bootstrap'), 'BOOT');
  assert.match(intervalTip('wilson'), /Wilson/);
  assert.match(intervalTip('record_bootstrap'), /bootstrap/);
});

test('determinism share and rule-resolved accuracy use Wilson, not bootstrap', () => {
  assert.equal(INTERVAL_METHODS.determinism_share, 'wilson');
  assert.equal(INTERVAL_METHODS.rule_resolved_accuracy, 'wilson');
  assert.notEqual(
    intervalLabel(INTERVAL_METHODS.determinism_share),
    intervalLabel('record_bootstrap'),
  );
});

test('field P/R and routing proportion intervals use Wilson; F1/F2 and macro use bootstrap', () => {
  assert.equal(INTERVAL_METHODS.field_precision, 'wilson');
  assert.equal(INTERVAL_METHODS.field_recall, 'wilson');
  assert.equal(INTERVAL_METHODS.field_f1, 'record_bootstrap');
  assert.equal(INTERVAL_METHODS.micro_precision, 'wilson');
  assert.equal(INTERVAL_METHODS.micro_recall, 'wilson');
  assert.equal(INTERVAL_METHODS.micro_f1, 'record_bootstrap');
  assert.equal(INTERVAL_METHODS.macro_precision, 'record_bootstrap');
  assert.equal(INTERVAL_METHODS.macro_recall, 'record_bootstrap');
  assert.equal(INTERVAL_METHODS.macro_f1, 'record_bootstrap');
  assert.equal(INTERVAL_METHODS.routing_precision, 'wilson');
  assert.equal(INTERVAL_METHODS.routing_recall, 'wilson');
  assert.equal(INTERVAL_METHODS.routing_accuracy, 'wilson');
  assert.equal(INTERVAL_METHODS.routing_f1, 'record_bootstrap');
  assert.equal(INTERVAL_METHODS.routing_f2, 'record_bootstrap');
});

test('Rules page badges match backend interval methods', () => {
  const src = readSource('pages/RulesPage.jsx');
  assert.match(src, /Live determinism share <WilsonTag \/>/);
  assert.match(src, /Rule-resolved accuracy <WilsonTag \/>/);
  assert.match(src, /Determinism before → after <WilsonTag \/>/);
  assert.doesNotMatch(src, /Live determinism share <BootTag/);
  assert.doesNotMatch(src, /Rule-resolved accuracy <BootTag/);
});

test('Eval Level 1 table labels per-field and micro P/R as WILSON and F1 as BOOT', () => {
  const src = readSource('pages/EvalPage.jsx');
  for (const label of [
    'Before P',
    'Before R',
    'After P',
    'After R',
  ]) {
    assert.match(src, new RegExp(`<th>${label} <WilsonTag \\/>`));
  }
  for (const label of ['Before F1', 'After F1']) {
    assert.match(src, new RegExp(`<th>${label} <BootTag \\/>`));
  }
  assert.doesNotMatch(src, /<th>Before P <BootTag/);
  assert.doesNotMatch(src, /<th>After R <BootTag/);
  // Macro row is bootstrapped and labelled as such.
  assert.match(src, /Macro average \(mean of defined fields\)<\/strong>\{' '\}\s*<BootTag \/>/);
});
