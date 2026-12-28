import test from 'node:test';
import assert from 'node:assert/strict';
import { prevalenceProjection, silentErrorParts } from './evalSummary.js';

test('silent-error card and Level 2 headline are the same value', () => {
  const summary = {
    silent_errors: {
      count: 10,
      heldout_records: 110,
      rate: 10 / 110,
      rate_ci: [0.0501, 0.1593],
      auto_accepted: 44,
      rate_among_auto_accepted: 10 / 44,
      rate_among_auto_accepted_ci: [0.1284, 0.3699],
    },
  };
  const parts = silentErrorParts(summary);
  assert.equal(parts.cardHeadline, '10 of 110 held-out records');
  assert.equal(parts.level2Headline, parts.cardHeadline);
  assert.match(parts.rateText, /^9\.09%/);
});

test('silent-error headline uses all held-out records, not auto-accepted count', () => {
  const summary = {
    silent_errors: {
      count: 10,
      heldout_records: 110,
      rate: 10 / 110,
      rate_ci: [0.0501, 0.1593],
      auto_accepted: 44,
      rate_among_auto_accepted: 10 / 44,
      rate_among_auto_accepted_ci: [0.1284, 0.3699],
    },
  };
  const parts = silentErrorParts(summary);
  assert.equal(parts.headline, '10 of 110 held-out records');
  assert.notEqual(parts.headline, '10 of 44 held-out records');
  assert.match(parts.secondaryText, /^10 of 44 auto-accepted records/);
});

test('prevalence projection reproduces observed held-out rates at observed prevalence', () => {
  const routing = {
    tp: 36,
    fp: 30,
    fn: 10,
    tn: 34,
    recall: 36 / 46,
  };
  const observed = (routing.tp + routing.fn) / (routing.tp + routing.fp + routing.fn + routing.tn);
  const p = prevalenceProjection(routing, observed);
  assert.ok(Math.abs(p.reviewRate - 66 / 110) < 1e-12);
  assert.ok(Math.abs(p.routingPrecision - 36 / 66) < 1e-12);
  assert.ok(Math.abs(p.silentErrorRate - 10 / 110) < 1e-12);
  assert.ok(Math.abs(p.falsePositiveRate - 30 / 64) < 1e-12);

  // At 10% prevalence, precision and review rate change but sensitivity/FPR do not.
  const low = prevalenceProjection(routing, 0.10);
  assert.ok(Math.abs(low.reviewRate - (0.1 * (36 / 46) + 0.9 * (30 / 64))) < 1e-12);
  assert.ok(Math.abs(low.routingPrecision - (0.1 * (36 / 46)) / low.reviewRate) < 1e-12);
  assert.ok(Math.abs(low.silentErrorRate - 0.1 * (10 / 46)) < 1e-12);
});

test('at rare prevalence, false positives dominate the review load', () => {
  const routing = { tp: 36, fp: 30, fn: 10, tn: 34, recall: 36 / 46 };
  const atOne = prevalenceProjection(routing, 0.01);
  const expectedFpLoad = 0.99 * (30 / 64);
  const expectedReview = 0.01 * (36 / 46) + expectedFpLoad;
  assert.ok(Math.abs(atOne.falsePositiveLoad - expectedFpLoad) < 1e-12);
  assert.ok(Math.abs(atOne.reviewRate - expectedReview) < 1e-12);
  assert.ok(Math.abs(atOne.falsePositiveShareOfReview - expectedFpLoad / expectedReview) < 1e-12);
  assert.ok(atOne.falsePositiveShareOfReview > 0.98);
  assert.ok(atOne.routingPrecision < 0.02);

  const atObserved = prevalenceProjection(routing, 46 / 110);
  assert.ok(Math.abs(atObserved.falsePositiveShareOfReview - 30 / 66) < 1e-12);
});
