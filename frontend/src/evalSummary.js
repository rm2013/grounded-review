import { pctCI } from './format.js';

/**
 * Single source for the silent-error headline used by both the Eval summary
 * card and the Level 2 box. Keeping both consumers on this helper prevents
 * the two places from showing different counts.
 */
export function silentErrorParts(summary) {
  const se = summary?.silent_errors;
  if (!se) {
    return {
      headline: 'undefined',
      cardHeadline: 'undefined',
      level2Headline: 'undefined',
      rateText: 'undefined',
      secondaryText: 'undefined',
    };
  }
  const headline = `${se.count} of ${se.heldout_records} held-out records`;
  return {
    headline,
    cardHeadline: headline,
    level2Headline: headline,
    rateText: pctCI(se.rate, se.rate_ci),
    secondaryText: `${se.count} of ${se.auto_accepted} auto-accepted records (${pctCI(
      se.rate_among_auto_accepted,
      se.rate_among_auto_accepted_ci,
    )})`,
  };
}

/**
 * Illustrative prevalence projection from held-out sensitivity (routing recall)
 * and false-positive rate. All outputs are rates, not confidence intervals.
 */
export function prevalenceProjection(routing, prevalence) {
  const pi = Number(prevalence);
  const sensitivity = routing?.recall;
  const fp = Number(routing?.fp ?? 0);
  const tn = Number(routing?.tn ?? 0);
  const fpr = fp + tn > 0 ? fp / (fp + tn) : null;
  if (sensitivity === null || sensitivity === undefined || fpr === null) {
    return {
      prevalence: pi,
      sensitivity,
      falsePositiveRate: fpr,
      truePositiveLoad: null,
      falsePositiveLoad: null,
      falsePositiveShareOfReview: null,
      reviewRate: null,
      routingPrecision: null,
      silentErrorRate: null,
    };
  }
  const reviewRate = pi * sensitivity + (1 - pi) * fpr;
  const truePositiveLoad = pi * sensitivity;
  const falsePositiveLoad = (1 - pi) * fpr;
  return {
    prevalence: pi,
    sensitivity,
    falsePositiveRate: fpr,
    truePositiveLoad,
    falsePositiveLoad,
    falsePositiveShareOfReview: reviewRate > 0 ? falsePositiveLoad / reviewRate : null,
    reviewRate,
    routingPrecision: reviewRate > 0 ? truePositiveLoad / reviewRate : null,
    silentErrorRate: pi * (1 - sensitivity),
  };
}
