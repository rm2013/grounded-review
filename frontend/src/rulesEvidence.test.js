import test from 'node:test';
import assert from 'node:assert/strict';
import {
  EVIDENCE_PREVIEW_ROWS,
  costPerTrueCatch,
  evidenceOutcome,
  summarizeRules,
  visibleEvidenceRows,
} from './rulesEvidence.js';

test('evidence tables show 3 rows by default and all rows when expanded', () => {
  const evidence = Array.from({ length: 21 }, (_, i) => ({ record_id: `r${i}` }));
  assert.equal(EVIDENCE_PREVIEW_ROWS, 3);
  assert.deepEqual(
    visibleEvidenceRows(evidence, false).map((r) => r.record_id),
    ['r0', 'r1', 'r2'],
  );
  assert.equal(visibleEvidenceRows(evidence, true).length, 21);
  assert.equal(visibleEvidenceRows(evidence.slice(0, 2), false).length, 2);
  assert.equal(visibleEvidenceRows([], false).length, 0);
});

test('validator evidence rows are labelled TRUE POSITIVE / FALSE POSITIVE', () => {
  assert.equal(evidenceOutcome(true, 'validator'), 'TRUE POSITIVE');
  assert.equal(evidenceOutcome(false, 'validator'), 'FALSE POSITIVE');
  assert.equal(evidenceOutcome(true, 'regex'), 'CORRECT');
  assert.equal(evidenceOutcome(false, 'regex'), 'WRONG');
});

test('candidate summary carries status, precision, support and blocking checks', () => {
  const rules = [
    {
      id: 'DR-001',
      kind: 'regex',
      field: 'facility_amount',
      status: 'promoted',
      enabled: true,
      live_present: true,
      blocking_checks: [],
      evidence: { heldout_split: { fires: 14, correct: 14, precision: 1, precision_ci: [0.78, 1] } },
    },
    {
      id: 'DR-005',
      kind: 'regex',
      field: 'maturity_date',
      status: 'rejected',
      enabled: false,
      live_present: false,
      blocking_checks: ['insufficient_support'],
      evidence: { heldout_split: { fires: 5, correct: 5, precision: 1, precision_ci: [0.56, 1] } },
    },
    {
      id: 'R6',
      kind: 'validator',
      field: null,
      status: 'promoted',
      enabled: true,
      live_present: true,
      blocking_checks: [],
      evidence: { heldout_split: { fires: 21, correct: 15, precision: 0.7143, precision_ci: [0.5, 0.86] } },
    },
  ];
  const rows = summarizeRules(rules, 10, 10);
  assert.equal(rows.length, 3);
  assert.equal(rows[0].status, 'promoted');
  assert.equal(rows[0].precision, 1);
  assert.equal(rows[0].fires, 14);
  assert.equal(rows[0].required, 10);
  assert.equal(rows[0].supportMet, true);
  assert.deepEqual(rows[0].blockedBy, []);
  assert.equal(rows[1].status, 'rejected');
  assert.equal(rows[1].fires, 5);
  assert.equal(rows[1].supportMet, false);
  assert.deepEqual(rows[1].blockedBy, ['insufficient_support']);
  assert.equal(rows[2].kind, 'validator');
  assert.equal(rows[2].fires, 21);
});

test('R6 cost per true catch is flags / correct', () => {
  const cost = costPerTrueCatch({ fires: 21, correct: 15 });
  assert.equal(cost.falsePositives, 6);
  assert.ok(Math.abs(cost.value - 21 / 15) < 1e-12);
  assert.equal(cost.text, '1.40 flags per true catch (21 / 15; 6 false positives)');
  const unavailable = costPerTrueCatch({ fires: 0, correct: 0 });
  assert.equal(unavailable.value, null);
  assert.match(unavailable.text, /^n\/a/);
});
