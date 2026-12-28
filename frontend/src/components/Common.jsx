import React from 'react';
import {
  STATUS_LABEL,
  displayUtcTimestamp,
  fmt,
  fmtCI,
  ruleShort,
  short,
} from '../format.js';
import { intervalLabel, intervalTip } from '../intervalMethods.js';

export const BOOT_TIP = intervalTip('record_bootstrap');
export const WILSON_TIP = intervalTip('wilson');

export function BootTag() {
  return (
    <abbr className="ci-tag" title={BOOT_TIP}>
      [BOOT]
    </abbr>
  );
}

export function WilsonTag() {
  return (
    <abbr className="ci-tag" title={WILSON_TIP}>
      [WILSON]
    </abbr>
  );
}

export function IntervalTag({ method }) {
  if (method === 'wilson') return <WilsonTag />;
  if (method === 'record_bootstrap') return <BootTag />;
  return (
    <abbr className="ci-tag" title={intervalTip(method)}>
      [{intervalLabel(method)}]
    </abbr>
  );
}

export function DatasetChip({ label }) {
  if (!label) return null;
  return (
    <span className="dataset-chip" title="Dataset used on this page">
      {label}
    </span>
  );
}

export function DatasetChipRow({ labels }) {
  const clean = (labels || []).filter(Boolean);
  if (clean.length === 0) return null;
  return (
    <span className="dataset-chip-row">
      {clean.map((label) => (
        <DatasetChip key={label} label={label} />
      ))}
    </span>
  );
}

export function AboutNumbers({ items, defaultOpen = false }) {
  const clean = (items || []).filter(Boolean);
  return (
    <details className="about-numbers" open={defaultOpen || undefined}>
      <summary>
        About these numbers
        <span className="about-numbers-hint">dataset · intervals · scope</span>
      </summary>
      <div className="about-numbers-body">
        {clean.map((item, index) => (
          <div key={index} className="about-numbers-item">
            {item}
          </div>
        ))}
      </div>
    </details>
  );
}

export function Loading({ label = 'Loading…' }) {
  return <div className="state-box">{label}</div>;
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="state-box state-error" role="alert">
      <strong>Could not load this view.</strong> {String(error)}
      {onRetry ? (
        <button type="button" className="btn btn-small" onClick={onRetry}>
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function RouteBadge({ route }) {
  return (
    <span className={`badge route-badge ${route === 'auto_accept' ? 'badge-green' : 'badge-amber'}`}>
      {route === 'auto_accept' ? 'AUTO-ACCEPTED' : 'SENT TO HUMAN REVIEW'}
    </span>
  );
}

export function RuleChip({ ruleId, details }) {
  return (
    <span className="rule-chip" title={details || ruleShort(ruleId)}>
      <strong>{ruleId}</strong> {ruleShort(ruleId)}
    </span>
  );
}

export function StatusBadge({ status }) {
  return (
    <span className={`badge status-badge status-${status}`}>
      {STATUS_LABEL[status] || status}
    </span>
  );
}

export function ProvenanceBadge({ provenance, ruleId }) {
  const p = provenance || {};
  if (p.origin === 'rule') {
    return (
      <span className="provenance provenance-rule">
        Rule {p.rule_id || ruleId || '?'}
        {p.rule_version ? ` · v${p.rule_version}` : ''}
      </span>
    );
  }
  return (
    <span
      className="provenance provenance-model"
      title={p.version ? `Extractor version: ${p.version}` : 'Extractor provenance'}
    >
      Model · {p.extractor || 'extractor'}
    </span>
  );
}

export function ConfidenceBar({ value, threshold = 0.8 }) {
  const numeric = Number(value || 0);
  const width = Math.max(0, Math.min(100, Math.round(numeric * 100)));
  const low = numeric < threshold;
  return (
    <div className="confidence">
      <div className="confidence-track" aria-hidden="true">
        <div
          className={`confidence-fill ${low ? 'confidence-low' : 'confidence-ok'}`}
          style={{ width: `${width}%` }}
        />
      </div>
      <span className={`confidence-value ${low ? 'text-danger' : ''}`}>{fmt(numeric, 2)}</span>
    </div>
  );
}

export function DocumentPanel({ document, title = 'Source document', defaultOpen = false }) {
  const words = document ? document.trim().split(/\s+/).length : 0;
  return (
    <details className="document-panel" open={defaultOpen}>
      <summary>
        {title} <span className="muted">· {words} words</span>
      </summary>
      <pre className="document-text" tabIndex={0} aria-label="Source document text">{document}</pre>
    </details>
  );
}

export function FieldTable({ fields, threshold = 0.8, dense = false }) {
  return (
    <div className="table-wrap" tabIndex={0}>
      <table className={`data-table field-table ${dense ? 'table-dense' : ''}`}>
        <colgroup>
          <col style={{ width: '23%' }} />
          <col style={{ width: '21%' }} />
          <col style={{ width: '15%' }} />
          <col style={{ width: '41%' }} />
        </colgroup>
        <thead>
          <tr>
            <th>Field</th>
            <th>Extracted value</th>
            <th>Confidence</th>
            <th>Source span</th>
          </tr>
        </thead>
        <tbody>
          {Object.values(fields).map((f) => {
            const flagged = f.rule_ids && f.rule_ids.length > 0;
            return (
              <tr key={f.field} className={flagged ? 'row-flagged' : ''}>
                <td className="field-name-cell">
                  <div className="field-label">{f.label}</div>
                  <code className="field-key">{f.field}</code>
                  {flagged ? (
                    <div className="chip-row">
                      {f.rule_ids.map((id) => (
                        <RuleChip key={id} ruleId={id} />
                      ))}
                    </div>
                  ) : null}
                  <div className="field-origin">
                    <ProvenanceBadge provenance={f.provenance} ruleId={f.rule_id} />
                  </div>
                </td>
                <td>
                  <div className={f.value === null ? 'value-missing' : 'value-primary'}>
                    {f.display}
                    {f.value !== null && f.value !== f.display ? (
                      <span className="raw-value"> (raw: {f.value})</span>
                    ) : null}
                  </div>
                  {flagged ? (
                    <div className="field-status-line">
                      <StatusBadge status={f.status} />
                    </div>
                  ) : null}
                  {f.alternatives && f.alternatives.length > 0 ? (
                    <div className="alternatives">
                      <span className="alternatives-label">Also stated in document:</span>
                      {f.alternatives.map((alt, i) => (
                        <div className="alternative" key={i}>
                          <strong>{alt.value}</strong>
                          {alt.source_span ? (
                            <span className="alt-quote">
                              “{alt.source_span.quote}” · {alt.source_span.section}
                            </span>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}
                </td>
                <td>
                  <ConfidenceBar value={f.confidence} threshold={threshold} />
                </td>
                <td>
                  {f.source_span ? (
                    <>
                      <div className="span-section">{f.source_span.section}</div>
                      <blockquote className="span-quote">{f.source_span.quote}</blockquote>
                    </>
                  ) : (
                    <span className="value-missing">No supporting text found in the document.</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function ConfusionMatrix({ metrics, title }) {
  if (!metrics) return null;
  return (
    <div className="confusion-card">
      <h3>{title}</h3>
      <table className="confusion-table">
        <thead>
          <tr>
            <th>Actual vs predicted</th>
            <th>Predicted: review</th>
            <th>Predicted: auto-accept</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th>Actual: problem</th>
            <td className="cm-tp">
              <strong>TP {metrics.tp}</strong>
              <span>problem &amp; routed</span>
            </td>
            <td className="cm-fn">
              <strong>FN {metrics.fn}</strong>
              <span>problem &amp; auto-accepted</span>
            </td>
          </tr>
          <tr>
            <th>Actual: clean</th>
            <td className="cm-fp">
              <strong>FP {metrics.fp}</strong>
              <span>clean &amp; routed</span>
            </td>
            <td className="cm-tn">
              <strong>TN {metrics.tn}</strong>
              <span>clean &amp; auto-accepted</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function ruleLabel(rule, index, decision) {
  const ident = rule.id || rule.proposal_id || `Candidate ${index}`;
  const field = rule.field ? ` · ${rule.field}` : '';
  return `${ident}${field} · ${decision}`;
}

export function RuleDecisionList({ candidates, emptyLabel = 'No candidates yet.' }) {
  if (!candidates || candidates.length === 0) return <p className="muted">{emptyLabel}</p>;
  return (
    <ul className="decision-list">
      {candidates.map((rule, index) => {
        const decision = rule.decision || rule.status || 'candidate';
        const rm = (rule.evidence && rule.evidence.heldout_split) || null;
        const blocking = rule.blocking_checks || [];
        return (
          <li key={rule.id || rule.proposal_id || index} className={`decision-item decision-${decision}`}>
            <div className="decision-head">
              <strong>{ruleLabel(rule, index + 1, decision.toUpperCase())}</strong>
              {blocking.length > 0 ? (
                <span className="badge badge-red">Blocked: {blocking.join(', ')}</span>
              ) : (
                <span className="badge badge-green">All gates passed</span>
              )}
            </div>
            <div className="decision-title">{rule.title || rule.description}</div>
            {rm ? (
              <div className="decision-metrics">
                Held-out fires <strong>{rm.fires}</strong> · correct <strong>{rm.correct}</strong> · precision{' '}
                <strong>{fmtCI(rm.precision, rm.precision_ci)}</strong> · coverage{' '}
                <strong>{fmtCI(rm.coverage, rm.coverage_ci)}</strong>
                {rule.evidence.learning_split ? (
                  <>
                    {' '}· learning-set fires <strong>{rule.evidence.learning_split.fires}</strong>, correct{' '}
                    <strong>{rule.evidence.learning_split.correct}</strong>
                  </>
                ) : null}
              </div>
            ) : null}
            {rule.before && rule.after && !rule.evidence ? (
              <div className="decision-metrics">
                Micro-F1{' '}
                <strong>{fmtCI(rule.before.micro_f1, rule.before.micro_f1_ci)}</strong> →{' '}
                <strong>{fmtCI(rule.after.micro_f1, rule.after.micro_f1_ci)}</strong> · routing recall{' '}
                <strong>{fmtCI(rule.before.routing_recall, rule.before.routing_recall_ci)}</strong> →{' '}
                <strong>{fmtCI(rule.after.routing_recall, rule.after.routing_recall_ci)}</strong>
              </div>
            ) : null}
            {rule.before && rule.after && rule.evidence ? (
              <div className="decision-metrics">
                Micro-F1 <strong>{fmtCI(rule.before.micro_f1, rule.before.micro_f1_ci)}</strong> →{' '}
                <strong>{fmtCI(rule.after.micro_f1, rule.after.micro_f1_ci)}</strong> · routing recall{' '}
                <strong>{fmtCI(rule.before.routing_recall, rule.before.routing_recall_ci)}</strong> →{' '}
                <strong>{fmtCI(rule.after.routing_recall, rule.after.routing_recall_ci)}</strong>
              </div>
            ) : null}
            <div className="decision-reason">{rule.reason || rule.decision_reason}</div>
          </li>
        );
      })}
    </ul>
  );
}

export function KeyValue({ label, value, mono = false }) {
  return (
    <div className="kv">
      <span className="kv-label">{label}</span>
      <span className={mono ? 'kv-value mono' : 'kv-value'}>{value}</span>
    </div>
  );
}

export function EventTypeBadge({ type }) {
  const cls =
    type === 'reviewer_decision'
      ? 'badge-blue'
      : type === 'routing'
        ? 'badge-gray'
        : 'badge-green';
  return <span className={`badge ${cls}`}>{type}</span>;
}

export function AuditChanges({ entry }) {
  const changed = entry.changed_fields || {};
  const keys = Object.keys(changed);
  if (keys.length === 0) {
    return <span className="muted">No value changes</span>;
  }
  return (
    <ul className="change-list">
      {keys.map((key) => (
        <li key={key}>
          <code>{key}</code>: <span className="before">{short(changed[key].before, 42)}</span>
          {' → '}
          <span className="after">{short(changed[key].after, 42)}</span>
        </li>
      ))}
    </ul>
  );
}

export function Time({ value }) {
  return <time title={value || ''}>{displayUtcTimestamp(value)}</time>;
}
