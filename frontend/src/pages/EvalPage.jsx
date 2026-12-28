import React, { useEffect, useState } from 'react';
import { apiGet } from '../api.js';
import {
  ConfusionMatrix,
  ErrorBox,
  Loading,
  RuleDecisionList,
} from '../components/Common.jsx';
import PrCurve from '../components/PrCurve.jsx';
import { FIELD_LABELS, delta, fmt, pct } from '../format.js';

const FIELDS = [
  'borrower_name',
  'facility_amount',
  'currency',
  'maturity_date',
  'interest_rate_margin',
  'governing_law',
  'financial_covenant_leverage_max',
];

function MetricCard({ label, before, after, sub, tone = 'neutral' }) {
  return (
    <div className={`metric-card metric-${tone}`}>
      <div className="metric-label">{label}</div>
      <div className="metric-values">
        <span className="metric-before">{before}</span>
        <span className="metric-arrow">→</span>
        <span className="metric-after">{after}</span>
      </div>
      {sub ? <div className="metric-sub">{sub}</div> : null}
    </div>
  );
}

function RoutingTable({ before, after, neverRoute }) {
  const nr = neverRoute;
  const rows = [
    { label: 'Before learning (baseline)', m: before },
    { label: 'After learning (live state)', m: after },
    { label: 'Never-route baseline', m: nr },
  ];
  return (
    <div className="table-wrap">
      <table className="data-table compact-table">
        <thead>
          <tr>
            <th>System</th>
            <th>TP</th>
            <th>FP</th>
            <th>FN</th>
            <th>TN</th>
            <th>Precision</th>
            <th>Recall</th>
            <th>F1</th>
            <th>F2</th>
            <th>Accuracy</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ label, m }) => (
            <tr key={label} className={label === 'Never-route baseline' ? 'row-muted' : ''}>
              <td><strong>{label}</strong></td>
              <td>{m.tp}</td>
              <td>{m.fp}</td>
              <td>{m.fn}</td>
              <td>{m.tn}</td>
              <td>{fmt(m.precision)}</td>
              <td>{fmt(m.recall)}</td>
              <td>{fmt(m.f1)}</td>
              <td>{fmt(m.f2)}</td>
              <td>{fmt(m.accuracy)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function macroNotes(summary, label) {
  const notes = [];
  const mac = summary.field_metrics.macro;
  for (const name of ['precision', 'recall', 'f1']) {
    const excluded = mac.excluded?.[name] || [];
    if (excluded.length > 0) {
      notes.push(`${label} macro ${name} excludes ${excluded.length} undefined field(s): ${excluded.join(', ')}`);
    }
  }
  return notes;
}

export default function EvalPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = () => {
    setError(null);
    apiGet('/api/eval').then(setData).catch((e) => setError(e.message));
  };
  useEffect(load, []);

  if (error) return <ErrorBox error={error} onRetry={load} />;
  if (!data) return <Loading label="Evaluating the held-out split and sweeping the confidence threshold…" />;

  const { before, after, pr_curves: curves, learn_report: report } = data;
  const bfm = before.field_metrics;
  const afm = after.field_metrics;
  const notes = [...macroNotes(before, 'Before'), ...macroNotes(after, 'After')];
  const votes = data.live_drift;

  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">Evaluation · Held-out split · Synthetic demo results</div>
        <h1>Evaluation</h1>
        <p className="lede">
          All numbers below are computed on the held-out split of {data.evaluation_split.count} records
          ({data.evaluation_split.field_slots} field slots). The 28 learning records never enter these
          evaluations. <strong>All figures are synthetic demo results.</strong>
        </p>
      </div>

      <div className="notice-strip">
        <strong>Synthetic demo results.</strong> {data.split_note}
      </div>

      {votes.differs ? (
        <div className="drift-banner" role="status">
          <strong>Live rule state differs from the reproducible learning baseline.</strong> {votes.banner}
        </div>
      ) : null}

      {report && !report.live_state_overwritten ? (
        <div className="drift-banner">
          <strong>The latest learn report has not been applied to live state.</strong> The “After learning”
          columns reflect the live state; run <code>make learn RESET=1</code> to apply the report’s accepted
          mock config and promoted rules.
        </div>
      ) : null}

      <div className="metric-grid">
        <MetricCard
          label="Micro-F1 (field extraction)"
          before={fmt(bfm.micro.f1)}
          after={fmt(afm.micro.f1)}
          sub={`Change ${delta(bfm.micro.f1, afm.micro.f1)}`}
          tone="teal"
        />
        <MetricCard
          label="Routing recall (safety)"
          before={fmt(before.routing.recall)}
          after={fmt(after.routing.recall)}
          sub={`F2 ${fmt(before.routing.f2)} → ${fmt(after.routing.f2)}`}
          tone="amber"
        />
        <MetricCard
          label="Silent errors (auto-accepted with a wrong value)"
          before={`${before.silent_errors.count} / ${before.silent_errors.auto_accepted}`}
          after={`${after.silent_errors.count} / ${after.silent_errors.auto_accepted}`}
          sub={`Rate among auto-accepted: ${pct(before.silent_errors.rate)} → ${pct(after.silent_errors.rate)}`}
          tone="red"
        />
        <MetricCard
          label="Determinism share (rule-resolved fields)"
          before={pct(before.determinism.share)}
          after={pct(after.determinism.share)}
          sub={`Rule-resolved accuracy: ${fmt(after.determinism.rule_resolved_accuracy)} (${after.determinism.rule_fields_correct}/${after.determinism.resolved_by_rule})`}
          tone="blue"
        />
      </div>

      <section className="card">
        <div className="section-heading">
          <h2>Level 1 · Field extraction</h2>
          <span className="count-pill">Per field, micro average, macro average</span>
        </div>
        <p className="muted">
          Strict matching. <strong>TP</strong>: non-null prediction equals gold. <strong>FP</strong>:
          non-null prediction with null or different gold. <strong>FN</strong>: non-null gold with null or
          different prediction. <strong>TN</strong>: both null. A wrong non-null value counts as both FP and
          FN. A zero denominator is shown as <code>undefined</code>, never 0.
        </p>
        <div className="table-wrap">
          <table className="data-table eval-table">
            <thead>
              <tr>
                <th>Field</th>
                <th>Before P</th>
                <th>Before R</th>
                <th>Before F1</th>
                <th>After P</th>
                <th>After R</th>
                <th>After F1</th>
                <th>After TP / FP / FN / TN</th>
              </tr>
            </thead>
            <tbody>
              {FIELDS.map((field) => {
                const b = bfm.per_field[field];
                const a = afm.per_field[field];
                return (
                  <tr key={field}>
                    <td>
                      <div className="field-label">{FIELD_LABELS[field]}</div>
                      <code className="field-key">{field}</code>
                    </td>
                    <td>{fmt(b.precision)}</td>
                    <td>{fmt(b.recall)}</td>
                    <td>{fmt(b.f1)}</td>
                    <td>{fmt(a.precision)}</td>
                    <td>{fmt(a.recall)}</td>
                    <td>{fmt(a.f1)}</td>
                    <td>{a.tp} / {a.fp} / {a.fn} / {a.tn}</td>
                  </tr>
                );
              })}
              <tr className="row-total">
                <td><strong>Micro average (pooled counts)</strong></td>
                <td>{fmt(bfm.micro.precision)}</td>
                <td>{fmt(bfm.micro.recall)}</td>
                <td>{fmt(bfm.micro.f1)}</td>
                <td>{fmt(afm.micro.precision)}</td>
                <td>{fmt(afm.micro.recall)}</td>
                <td>{fmt(afm.micro.f1)}</td>
                <td>{afm.micro.tp} / {afm.micro.fp} / {afm.micro.fn} / {afm.micro.tn}</td>
              </tr>
              <tr className="row-total">
                <td><strong>Macro average (mean of defined fields)</strong></td>
                <td>{fmt(bfm.macro.precision)}</td>
                <td>{fmt(bfm.macro.recall)}</td>
                <td>{fmt(bfm.macro.f1)}</td>
                <td>{fmt(afm.macro.precision)}</td>
                <td>{fmt(afm.macro.recall)}</td>
                <td>{fmt(afm.macro.f1)}</td>
                <td className="muted">Mean over defined fields</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div className="formula-box">
          <div><strong>Precision</strong> = TP / (TP + FP)</div>
          <div><strong>Recall</strong> = TP / (TP + FN)</div>
          <div><strong>F1</strong> = 2PR / (P + R)</div>
          <div><strong>Micro</strong> pools TP/FP/FN across fields before dividing. <strong>Macro</strong> averages each field’s score equally.</div>
          <div><strong>Micro field accuracy (incl. TN):</strong> before {fmt(bfm.micro.accuracy)} → after {fmt(afm.micro.accuracy)}</div>
          <div><strong>Correct field slots:</strong> before {bfm.micro.tp + bfm.micro.tn}/{before.field_slots} → after {afm.micro.tp + afm.micro.tn}/{after.field_slots}</div>
        </div>
        {notes.length > 0 ? (
          <div className="note-box">
            <strong>Undefined-metric note.</strong>
            <ul>
              {notes.map((n) => <li key={n}>{n}</li>)}
            </ul>
          </div>
        ) : (
          <p className="muted small">
            Undefined-metric note: no field was excluded from the before or after macro averages on this held-out split.
          </p>
        )}
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Level 2 · Routing (error detection)</h2>
          <span className="count-pill">Positive class = golden needs_review</span>
        </div>
        <p className="muted">
          Predicted positive means the router sent the record to <code>human_review</code>.{' '}
          <strong>Precision</strong> is the share of routed records that truly had a problem (reviewer
          efficiency). <strong>Recall</strong> is the share of problem records that were routed (safety).
          <strong> F2</strong> weights recall more heavily because a missed error costs more than an extra
          review. Plain accuracy is shown beside them.
        </p>
        <div className="matrix-grid">
          <ConfusionMatrix metrics={before.routing} title="Confusion matrix · before learning" />
          <ConfusionMatrix metrics={after.routing} title="Confusion matrix · after learning (live)" />
        </div>
        <RoutingTable before={before.routing} after={after.routing} neverRoute={after.never_route_baseline} />
        <div className="note-box">
          <strong>Accuracy paradox.</strong> The never-route baseline sends nothing to review. It catches 0
          of {after.routing.fn + after.routing.tp} problem records (recall {fmt(after.never_route_baseline.recall)})
          yet scores accuracy {fmt(after.never_route_baseline.accuracy)} on the held-out split. A high
          accuracy can simply mean most records are clean; it must not replace recall or F2 when missed errors
          are costly.
        </div>
        <div className="silent-box">
          <strong>Silent errors (auto-accepted records with at least one wrong value).</strong> Before:{' '}
          {before.silent_errors.count} of {before.silent_errors.auto_accepted} auto-accepted records (
          {pct(before.silent_errors.rate)}). After (live): {after.silent_errors.count} of{' '}
          {after.silent_errors.auto_accepted} ({pct(after.silent_errors.rate)}).
          {after.silent_errors.record_ids.length > 0 ? (
            <span> Records: <code>{after.silent_errors.record_ids.join(', ')}</code>.</span>
          ) : null}
        </div>
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Precision-recall curve for routing</h2>
          <span className="count-pill">Sweep: R4 confidence threshold</span>
        </div>
        <p className="muted">
          Only the R4 confidence threshold is swept (observed confidences plus 0.00, the current threshold
          and 1.00). R1, R2, R3 and R5 stay fixed. The current threshold is marked on both curves.
        </p>
        <PrCurve baseline={curves.baseline} after={curves.after} />
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Before / after learning comparison</h2>
          {report ? (
            <span className="count-pill">Report generated {report.generated_at}</span>
          ) : (
            <span className="count-pill">No learn report yet</span>
          )}
        </div>
        {!report ? (
          <p className="muted">
            Run <code>make learn</code> to evaluate soft extractor candidates and deterministic rule
            promotion on the held-out split. Its report will appear here.
          </p>
        ) : (
          <>
            <p className="muted">
              The learning loop evaluates candidates against the reproducible baseline and writes a report.
              Report run directory: <code>{report.run_dir}</code>. Live state was
              {report.live_state_overwritten ? ' applied with --reset.' : ' not overwritten by that run.'}
            </p>
            <h3>Soft extractor candidates</h3>
            <RuleDecisionList candidates={report.soft.candidates} />
            <h3>Rule promotion candidates</h3>
            <RuleDecisionList candidates={report.rules.candidates} />
          </>
        )}
      </section>
    </div>
  );
}
