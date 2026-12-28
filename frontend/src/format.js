export const FIELD_LABELS = {
  borrower_name: 'Borrower name',
  facility_amount: 'Facility amount',
  currency: 'Currency',
  maturity_date: 'Maturity date',
  interest_rate_margin: 'Interest rate margin',
  governing_law: 'Governing law',
  financial_covenant_leverage_max: 'Financial covenant leverage maximum',
};

export function fmt(value, digits = 4) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return 'undefined';
  }
  return Number(value).toFixed(digits);
}

export function pct(value, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return 'undefined';
  }
  return `${(Number(value) * 100).toFixed(digits)}%`;
}

export function delta(before, after, digits = 4) {
  if (before === null || before === undefined || after === null || after === undefined) {
    return 'undefined';
  }
  const d = Number(after) - Number(before);
  return `${d >= 0 ? '+' : ''}${d.toFixed(digits)}`;
}

export function displayTimestamp(value) {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function short(value, max = 90) {
  if (value === null || value === undefined) return 'null';
  const s = String(value);
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

export const ROUTE_LABEL = {
  auto_accept: 'Auto-accepted',
  human_review: 'Sent to human review',
};

export const EVENT_LABEL = {
  routing: 'Routing',
  auto_accept_decision: 'Auto-accept decision',
  reviewer_decision: 'Reviewer decision',
};

export const STATUS_LABEL = {
  clear: 'Clear',
  missing: 'Missing',
  ungrounded: 'Ungrounded',
  conflict: 'Conflict',
  low_confidence: 'Low confidence',
  normalization: 'Format',
  flagged: 'Flagged',
};

export function ruleShort(ruleId) {
  const names = {
    R1: 'Required field present',
    R2: 'Source quote grounded',
    R3: 'No conflicting duplicates',
    R4: 'Confidence threshold',
    R5: 'Currency/date normalize',
  };
  return names[ruleId] || ruleId;
}
