/**
 * Single source of truth for interval-method labels shown as badges.
 *
 * The backend returns `interval_method` metadata alongside its intervals
 * (`backend/app/metrics.py`, `backend/app/eval_runner.py`). These constants
 * mirror that mapping so every badge can be tested against the method the
 * backend actually used:
 *   - proportions (P, R, accuracy, review rate, determinism share,
 *     rule-resolved accuracy, silent-error rate, rule precision/coverage):
 *     Wilson 95% (with Clopper-Pearson exact fallback) -> [WILSON]
 *   - F1, F2 and macro averages: seeded record-level bootstrap 95% -> [BOOT]
 */
export const METHOD_LABELS = {
  wilson: 'WILSON',
  record_bootstrap: 'BOOT',
};

export const METHOD_TIPS = {
  wilson: '95% Wilson score interval (Clopper-Pearson exact fallback).',
  record_bootstrap:
    '95% interval from seeded record-level bootstrap (1,000 resamples, seed 20260214).',
};

export const INTERVAL_METHODS = {
  // Level 1 field metrics
  field_precision: 'wilson',
  field_recall: 'wilson',
  field_f1: 'record_bootstrap',
  field_accuracy: 'wilson',
  // Level 1 micro averages (pooled slots)
  micro_precision: 'wilson',
  micro_recall: 'wilson',
  micro_f1: 'record_bootstrap',
  // Level 1 macro averages (all three are bootstrapped over records)
  macro_precision: 'record_bootstrap',
  macro_recall: 'record_bootstrap',
  macro_f1: 'record_bootstrap',
  // Level 2 routing
  routing_precision: 'wilson',
  routing_recall: 'wilson',
  routing_accuracy: 'wilson',
  routing_f1: 'record_bootstrap',
  routing_f2: 'record_bootstrap',
  review_rate: 'wilson',
  // Other proportions
  determinism_share: 'wilson',
  rule_resolved_accuracy: 'wilson',
  silent_error_rate: 'wilson',
  rule_precision: 'wilson',
  rule_coverage: 'wilson',
  drift_coverage: 'wilson',
};

export function intervalLabel(method) {
  return METHOD_LABELS[method] || String(method || 'unknown').toUpperCase();
}

export function intervalTip(method) {
  return METHOD_TIPS[method] || 'Interval method not specified.';
}
