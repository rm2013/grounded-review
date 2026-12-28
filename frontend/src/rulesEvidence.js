/**
 * Pure helpers for the Rules page:
 *   - collapsed evidence tables (3 rows by default + show all)
 *   - validator evidence labels (TRUE POSITIVE / FALSE POSITIVE)
 *   - the all-candidate summary table
 *   - R6 cost per true catch (flags / correct)
 */
export const EVIDENCE_PREVIEW_ROWS = 3;

export function visibleEvidenceRows(evidence, expanded, limit = EVIDENCE_PREVIEW_ROWS) {
  const rows = Array.isArray(evidence) ? evidence : [];
  if (expanded || rows.length <= limit) return rows;
  return rows.slice(0, limit);
}

export function evidenceOutcome(correct, kind) {
  if (kind === 'validator') return correct ? 'TRUE POSITIVE' : 'FALSE POSITIVE';
  return correct ? 'CORRECT' : 'WRONG';
}

export function summarizeRules(rules, minSupport, r6MinFlags = minSupport) {
  return (rules || []).map((rule) => {
    const held = (rule.evidence && rule.evidence.heldout_split) || {};
    const required = rule.kind === 'validator' ? r6MinFlags : minSupport;
    const fires = held.fires === null || held.fires === undefined ? null : held.fires;
    return {
      id: rule.id,
      kind: rule.kind,
      field: rule.field || null,
      description: rule.description || '',
      status: rule.status,
      decision: rule.decision || rule.status,
      enabled: !!rule.enabled,
      livePresent: !!rule.live_present,
      precision: held.precision,
      precisionCi: held.precision_ci,
      fires,
      required,
      supportMet: fires !== null && fires >= required,
      blockedBy: rule.blocking_checks || [],
    };
  });
}

export function costPerTrueCatch(held) {
  const fires = Number(held?.fires ?? 0);
  const correct = Number(held?.correct ?? 0);
  const falsePositives = Math.max(0, fires - correct);
  const value = correct > 0 ? fires / correct : null;
  return {
    fires,
    correct,
    falsePositives,
    value,
    text:
      value === null
        ? `n/a (${fires} flags / ${correct} true catches)`
        : `${value.toFixed(2)} flags per true catch (${fires} / ${correct}; ${falsePositives} false positives)`,
  };
}
