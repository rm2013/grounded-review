import React, { useEffect, useState } from 'react';
import { apiGet } from '../api.js';
import {
  AboutNumbers,
  BootTag,
  ConfusionMatrix,
  DatasetChip,
  ErrorBox,
  Loading,
  RuleDecisionList,
  WilsonTag,
} from '../components/Common.jsx';
import PrCurve from '../components/PrCurve.jsx';
import { prevalenceProjection, silentErrorParts } from '../evalSummary.js';
import { ABSENT_FIELD_LABEL, FIELD_LABELS, delta, fmt, fmtCI, pct, pctCI } from '../format.js';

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
  const rows = [
    { label: 'Before learning (baseline)', m: before },
    { label: 'After learning (live state)', m: after },
    { label: 'Never-route baseline', m: neverRoute },
  ];
  return (
    <div className="table-wrap" tabIndex={0}>
      <table className="data-table compact-table">
        <thead>
          <tr>
            <th>System</th>
            <th>TP</th>
            <th>FP</th>
            <th>FN</th>
            <th>TN</th>
            <th>Precision [Wilson]</th>
            <th>Recall [Wilson]</th>
            <th>F1 [bootstrap]</th>
            <th>F2 [bootstrap]</th>
            <th>Accuracy [Wilson]</th>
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
              <td>{fmtCI(m.precision, m.precision_ci)}</td>
              <td>{fmtCI(m.recall, m.recall_ci)}</td>
              <td>{fmtCI(m.f1, m.f1_ci)}</td>
              <td>{fmtCI(m.f2, m.f2_ci)}</td>
              <td>{fmtCI(m.accuracy, m.accuracy_ci)}</td>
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

const BENCHMARK_CHIP = '300-record benchmark';

function FrontierTable({ title, subtitle, points, selectedThreshold }) {
  return (
    <div className="frontier-block">
      <h4>{title}</h4>
      <p className="muted small">{subtitle}</p>
      <div className="table-wrap" tabIndex={0}>
        <table className="data-table compact-table">
          <thead>
            <tr>
              <th>Threshold(s)</th>
              <th>Precision</th>
              <th>Recall</th>
              <th>Review rate</th>
              <th>F2</th>
              <th>Selected on learning?</th>
            </tr>
          </thead>
          <tbody>
            {(points || []).map((p) => {
              const thresholds = p.thresholds || [p.threshold];
              const isSelected = thresholds.some(
                (t) => Math.abs(t - selectedThreshold) < 1e-9,
              );
              return (
                <tr key={thresholds.join('-')} className={isSelected ? 'row-current' : ''}>
                  <td>{thresholds.map((t) => Number(t).toFixed(2)).join(', ')}</td>
                  <td>{fmtCI(p.precision, p.precision_ci)}</td>
                  <td>{fmtCI(p.recall, p.recall_ci)}</td>
                  <td>{pctCI(p.review_rate, p.review_rate_ci)}</td>
                  <td>{fmt(p.f2)}</td>
                  <td>{isSelected ? <strong>YES · selected</strong> : ''}</td>
                </tr>
              );
            })}
            {(points || []).length === 0 ? (
              <tr>
                <td colSpan={6} className="muted">No non-dominated points.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function FormatDriftSection({ drift, intervalNote }) {
  if (!drift) return null;
  if (!drift.targeted_slots || drift.targeted_slots === 0) {
    return (
      <p className="muted">
        No promoted extraction rules are active yet. Run <code>make learn RESET=1</code> to apply DR-001,
        DR-003 and DR-004; the format-drift slice then shows their coverage under unseen phrasing.
      </p>
    );
  }
  return (
    <>
      <div className="note-box">
        <strong>Rule coverage under drift</strong> = correct fires by promoted extraction rules on the
        held-out format-drift slice ÷ gold-positive drift field slots targeted by those rules.{' '}
        <strong>Point: {fmtCI(drift.rule_coverage_under_drift, drift.rule_coverage_under_drift_ci)}</strong>{' '}
        ({drift.resolved_by_promoted_rule}/{drift.targeted_slots} slots; Wilson 95% interval on drift
        field slots). Drift slice: {drift.record_count} records; routed to review:{' '}
        <strong>{drift.records_routed_to_review}</strong>; fell back to model:{' '}
        <strong>{drift.records_fell_back_to_model}</strong>.
      </div>
      <div className="table-wrap" tabIndex={0}>
        <table className="data-table compact-table">
          <thead>
            <tr>
              <th>Promoted rule</th>
              <th>Field</th>
              <th>Drift fires</th>
              <th>Drift slots</th>
              <th>Correct fires</th>
              <th>Coverage under drift <WilsonTag /></th>
            </tr>
          </thead>
          <tbody>
            {(drift.per_rule || []).map((r) => (
              <tr key={r.rule_id}>
                <td><strong>{r.rule_id}</strong></td>
                <td><code>{r.field}</code></td>
                <td>{r.fires}</td>
                <td>{r.slots}</td>
                <td>{r.correct}</td>
                <td>{fmtCI(r.coverage, r.wilson_ci)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(drift.examples || []).length > 0 ? (
        <div className="drift-examples">
          <h3>Drift examples (promoted rule did not match; provenance fell back to the model)</h3>
          {(drift.examples || []).map((ex) => (
            <div key={ex.record_id} className="drift-example">
              <div>
                <code>{ex.record_id}</code> · <strong>{ex.title}</strong> · route:{' '}
                <span className={`badge ${ex.route === 'human_review' ? 'badge-amber' : 'badge-green'}`}>
                  {ex.route}
                </span>{' '}
                {ex.rule_ids_fired.length > 0 ? (
                  <span className="muted">rules fired: {ex.rule_ids_fired.join(', ')}</span>
                ) : (
                  <span className="muted">no rule fired</span>
                )}
              </div>
              <div className="table-wrap" tabIndex={0}>
                <table className="data-table compact-table">
                  <thead>
                    <tr>
                      <th>Target field</th>
                      <th>Extracted raw</th>
                      <th>Normalized</th>
                      <th>Gold</th>
                      <th>Origin</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(ex.fields).map(([field, info]) => (
                      <tr key={field}>
                        <td><code>{field}</code></td>
                        <td>{info.raw === null ? <em>{ABSENT_FIELD_LABEL}</em> : info.raw}</td>
                        <td>{info.normalized === null ? <em>{ABSENT_FIELD_LABEL}</em> : info.normalized}</td>
                        <td>{info.gold === null ? <em>{ABSENT_FIELD_LABEL}</em> : info.gold}</td>
                        <td><span className="provenance provenance-model">Model fallback</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      ) : null}
      <p className="muted small">{intervalNote}</p>
    </>
  );
}

export default function EvalPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [prevalencePct, setPrevalencePct] = useState(null);

  const load = () => {
    setError(null);
    apiGet('/api/eval').then(setData).catch((e) => setError(e.message));
  };
  useEffect(load, []);

  if (error) {
    return (
      <div className="page">
        <div className="page-heading">
          <div className="eyebrow">Evaluation · Benchmark held-out split · Synthetic demo results</div>
          <div className="title-row">
            <h1>Evaluation</h1>
            <DatasetChip label={BENCHMARK_CHIP} />
          </div>
        </div>
        <ErrorBox error={error} onRetry={load} />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="page">
        <div className="page-heading">
          <div className="eyebrow">Evaluation · Benchmark held-out split · Synthetic demo results</div>
          <div className="title-row">
            <h1>Evaluation</h1>
            <DatasetChip label={BENCHMARK_CHIP} />
          </div>
          <p className="lede">Loading the held-out benchmark evaluation and precision-recall sweep…</p>
        </div>
        <Loading label="Evaluating the 300-record benchmark held-out split and sweeping the confidence threshold…" />
      </div>
    );
  }

  const { before, after, pr_curves: curves, learn_report: report } = data;
  const bfm = before.field_metrics;
  const afm = after.field_metrics;
  const notes = [...macroNotes(before, 'Before'), ...macroNotes(after, 'After')];
  const votes = data.live_drift;
  const r6 = data.r6_effect || {};
  const beforeSilent = silentErrorParts(before);
  const afterSilent = silentErrorParts(after);
  const prevalenceView = data.prevalence_view || { min: 0.01, max: 0.5, step: 0.0001, observed_prevalence: 0.418 };
  const observedPct = Number(prevalenceView.observed_prevalence) * 100;
  const observedSliderPct = Math.round(observedPct * 100) / 100;
  const prevalence = prevalencePct === null ? Math.min(50, Math.max(1, observedSliderPct)) : prevalencePct;
  const projection = prevalenceProjection(after.routing, prevalence / 100);
  const rareProjection = prevalenceProjection(after.routing, prevalenceView.min);
  const prevalencePresets = [
    { key: 'observed', label: `Observed (${observedPct.toFixed(2)}%)`, value: observedSliderPct },
    { key: '10', label: '10%', value: 10 },
    { key: '5', label: '5%', value: 5 },
    { key: '1', label: '1%', value: 1 },
  ];
  const selection = report?.threshold_selection || data.threshold_selection || null;
  const criteriaEntries = Object.entries(selection?.criteria || {});
  const learningCurve = curves.learning || null;
  const learningSelectedPoint = learningCurve?.points?.find(
    (p) => Math.abs(p.threshold - data.threshold) < 1e-9,
  );
  const heldoutSelectedPoint = curves.after?.points?.find(
    (p) => Math.abs(p.threshold - data.threshold) < 1e-9,
  );
  const learningCount = data.learning_split?.count ?? report?.learning_split?.count ?? null;
  const learningPositives = learningSelectedPoint
    ? learningSelectedPoint.tp + learningSelectedPoint.fn
    : null;
  const heldoutCount = data.evaluation_split?.count ?? null;
  const heldoutPositives = after.routing.tp + after.routing.fn;

  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">Evaluation · Benchmark held-out split · Synthetic demo results</div>
        <div className="title-row">
          <h1>Evaluation</h1>
          <DatasetChip label={data.dataset?.chip_label || BENCHMARK_CHIP} />
        </div>
        <p className="lede">
          Every number below is a <strong>synthetic demo result</strong> computed on the 300-record
          benchmark held-out split: {data.evaluation_split.count} records,{' '}
          {data.evaluation_split.field_slots} field slots. The 190 benchmark learning records and the
          disjoint 40-record walkthrough set never enter these evaluations. The default extractor is a
          deterministic mock: these metrics show workflow mechanics and learning-loop guardrails, not LLM
          extraction quality.
        </p>
      </div>

      <AboutNumbers
        defaultOpen={votes.differs || (report && !report.live_state_overwritten)}
        items={[
          data.dataset_label,
          `Synthetic demo results. ${data.split_note}`,
          data.interval_note,
          data.public_mode
            ? 'Public read-only mode: visitor actions are disabled; evaluation and rule state are read-only on this deployment.'
            : null,
          votes.differs ? (
            <>
              <strong>Live rule state differs from the reproducible learning baseline.</strong> {votes.banner}
            </>
          ) : null,
          report && !report.live_state_overwritten ? (
            <>
              <strong>The latest learn report has not been applied to live state.</strong> The “After
              learning” columns reflect the live state; run <code>make learn RESET=1</code> to apply the
              report’s accepted mock config and promoted rules.
            </>
          ) : null,
        ]}
      />

      <div className="metric-grid metric-grid-6">
        <MetricCard
          label={<>Micro-F1 (field extraction) <BootTag /></>}
          before={fmtCI(bfm.micro.f1, bfm.micro.f1_ci)}
          after={fmtCI(afm.micro.f1, afm.micro.f1_ci)}
          sub={`Change ${delta(bfm.micro.f1, afm.micro.f1)} · seeded record-level bootstrap`}
          tone="teal"
        />
        <MetricCard
          label={<>Routing recall (safety) <WilsonTag /></>}
          before={fmtCI(before.routing.recall, before.routing.recall_ci)}
          after={fmtCI(after.routing.recall, after.routing.recall_ci)}
          sub={`F2 ${fmtCI(before.routing.f2, before.routing.f2_ci)} → ${fmtCI(after.routing.f2, after.routing.f2_ci)}`}
          tone="amber"
        />
        <MetricCard
          label={<>Review rate <WilsonTag /></>}
          before={fmtCI(before.routing.review_rate, before.routing.review_rate_ci)}
          after={fmtCI(after.routing.review_rate, after.routing.review_rate_ci)}
          sub={`${before.routing.review_count} of ${before.routing.total} held-out records routed → ${after.routing.review_count} of ${after.routing.total}`}
          tone="blue"
        />
        <MetricCard
          label={<>Routing precision <WilsonTag /></>}
          before={fmtCI(before.routing.precision, before.routing.precision_ci)}
          after={fmtCI(after.routing.precision, after.routing.precision_ci)}
          sub={`TP / (TP + FP): ${before.routing.tp}/${before.routing.tp + before.routing.fp} → ${after.routing.tp}/${after.routing.tp + after.routing.fp}`}
          tone="blue"
        />
        <MetricCard
          label="Silent errors (auto-accepted with a wrong value)"
          before={beforeSilent.cardHeadline}
          after={afterSilent.cardHeadline}
          sub={`Held-out rate ${beforeSilent.rateText} → ${afterSilent.rateText} · secondary among auto-accepted ${beforeSilent.secondaryText} → ${afterSilent.secondaryText} (can fall merely because the denominator grew)`}
          tone="red"
        />
        <MetricCard
          label={<>Determinism share (rule-resolved fields) <WilsonTag /></>}
          before={pctCI(before.determinism.share, before.determinism.share_ci)}
          after={pctCI(after.determinism.share, after.determinism.share_ci)}
          sub={<>Rule-resolved accuracy <WilsonTag /> {fmtCI(before.determinism.rule_resolved_accuracy, before.determinism.rule_resolved_accuracy_ci)} → {fmtCI(after.determinism.rule_resolved_accuracy, after.determinism.rule_resolved_accuracy_ci)}</>}
          tone="blue"
        />
      </div>

      <section className="card">
        <div className="section-heading">
          <h2>Level 1 · Field extraction</h2>
          <span className="count-pill">P/R: Wilson 95% · F1/macro: bootstrap 95%</span>
        </div>
        <p className="muted">
          Strict matching. <strong>TP</strong>: non-null prediction equals gold. <strong>FP</strong>:
          non-null prediction with null or different gold. <strong>FN</strong>: non-null gold with null or
          different prediction. <strong>TN</strong>: both null. A wrong non-null value counts as both FP and
          FN. A zero denominator is shown as <code>undefined</code>, never 0.
        </p>
        <div className="table-wrap" tabIndex={0}>
          <table className="data-table eval-table">
            <thead>
              <tr>
                <th>Field</th>
                <th>Before P <WilsonTag /></th>
                <th>Before R <WilsonTag /></th>
                <th>Before F1 <BootTag /></th>
                <th>Before TP / FP / FN / TN</th>
                <th>After P <WilsonTag /></th>
                <th>After R <WilsonTag /></th>
                <th>After F1 <BootTag /></th>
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
                    <td>{fmtCI(b.precision, b.precision_ci)}</td>
                    <td>{fmtCI(b.recall, b.recall_ci)}</td>
                    <td>{fmtCI(b.f1, b.f1_ci)}</td>
                    <td>{b.tp} / {b.fp} / {b.fn} / {b.tn}</td>
                    <td>{fmtCI(a.precision, a.precision_ci)}</td>
                    <td>{fmtCI(a.recall, a.recall_ci)}</td>
                    <td>{fmtCI(a.f1, a.f1_ci)}</td>
                    <td>{a.tp} / {a.fp} / {a.fn} / {a.tn}</td>
                  </tr>
                );
              })}
              <tr className="row-total">
                <td>
                  <strong>Micro average (pooled field slots)</strong>
                  <div className="muted small">P/R <WilsonTag /> · F1 <BootTag /></div>
                </td>
                <td>{fmtCI(bfm.micro.precision, bfm.micro.precision_ci)}</td>
                <td>{fmtCI(bfm.micro.recall, bfm.micro.recall_ci)}</td>
                <td>{fmtCI(bfm.micro.f1, bfm.micro.f1_ci)}</td>
                <td>{bfm.micro.tp} / {bfm.micro.fp} / {bfm.micro.fn} / {bfm.micro.tn}</td>
                <td>{fmtCI(afm.micro.precision, afm.micro.precision_ci)}</td>
                <td>{fmtCI(afm.micro.recall, afm.micro.recall_ci)}</td>
                <td>{fmtCI(afm.micro.f1, afm.micro.f1_ci)}</td>
                <td>{afm.micro.tp} / {afm.micro.fp} / {afm.micro.fn} / {afm.micro.tn}</td>
              </tr>
              <tr className="row-total">
                <td>
                  <strong>Macro average (mean of defined fields)</strong>{' '}
                  <BootTag />
                  <div className="muted small">P/R/F1 all bootstrapped over records</div>
                </td>
                <td>{fmtCI(bfm.macro.precision, bfm.macro.precision_ci)}</td>
                <td>{fmtCI(bfm.macro.recall, bfm.macro.recall_ci)}</td>
                <td>{fmtCI(bfm.macro.f1, bfm.macro.f1_ci)}</td>
                <td className="muted">Mean counts</td>
                <td>{fmtCI(afm.macro.precision, afm.macro.precision_ci)}</td>
                <td>{fmtCI(afm.macro.recall, afm.macro.recall_ci)}</td>
                <td>{fmtCI(afm.macro.f1, afm.macro.f1_ci)}</td>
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
          <div><strong>Micro field accuracy (incl. TN):</strong> before {fmtCI(bfm.micro.accuracy, bfm.micro.accuracy_ci)} → after {fmtCI(afm.micro.accuracy, afm.micro.accuracy_ci)}</div>
          <div><strong>Correct field slots:</strong> before {bfm.micro.tp + bfm.micro.tn}/{before.field_slots} → after {afm.micro.tp + afm.micro.tn}/{after.field_slots}</div>
        </div>
        <div className="note-box" id="micro-interval-note">
          <strong>Why pooled micro intervals are approximate.</strong> Per-field and pooled micro precision/recall
          use Wilson 95% intervals over field slots, but the seven field slots within one record are correlated
          (they come from the same document and extractor run), so treating them as independent understates
          uncertainty. F1 and macro intervals use the seeded record-level bootstrap, which resamples whole
          records and preserves that correlation.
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
          review. Plain accuracy is shown beside them. Precision, recall and accuracy use Wilson 95%
          intervals at the record level; F1 and F2 use the seeded record bootstrap (point-inclusive, with
          Clopper-Pearson fallback if the bootstrap degenerates).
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
          <strong>Silent errors - headline: {afterSilent.level2Headline}</strong>{' '}
          ({afterSilent.rateText}); before: {beforeSilent.level2Headline} ({beforeSilent.rateText}). A silent
          error is an auto-accepted record with at least one wrong normalized value.
          <div className="muted small" style={{ marginTop: '6px' }}>
            Secondary rate among auto-accepted records: before {beforeSilent.secondaryText} → after{' '}
            {afterSilent.secondaryText}. This secondary rate can fall merely because the auto-accepted
            denominator grew, so the headline uses all held-out records.
          </div>
        </div>
        {r6.enabled_live ? (
          <div className="notice-strip notice-good">
            <strong>R6 validator effect on routing (held-out synthetic demo results).</strong> Without R6:
            precision {fmt(r6.routing_precision_without_r6)} · recall {fmt(r6.routing_recall_without_r6)}. With
            R6: precision {fmt(r6.routing_precision_with_r6)} · recall {fmt(r6.routing_recall_with_r6)}. R6
            flagged {r6.heldout_flags} records ({r6.correct_flags} true catches, {r6.false_positive_flags} benign
            false positives); <strong>cost per true catch: {fmt(r6.cost_per_true_catch, 2)} flags per true catch</strong>{' '}
            ({r6.heldout_flags} / {r6.correct_flags}); newly routed clean records: {r6.newly_routed_clean} (budget{' '}
            {data.learn_report?.r6_gate?.false_positive_budget ?? 8}). R6 is a validator and does not change
            determinism share. <strong>R6 targets the synthetic <code>Footnote N - …</code> format.</strong>
          </div>
        ) : null}
        {after.residual && after.residual.record_count > 0 ? (
          <div className="note-box">
            <strong>Residual category - errors no rule can catch ({after.residual.record_count} held-out records).</strong>{' '}
            {after.residual.silent_errors} remain silent errors after learning. These are prose step-downs
            with no configured label and no footnote, so R1-R6 and the promoted extraction regexes all
            pass. IDs: <code>{after.residual.silent_error_record_ids.join(', ')}</code>.
          </div>
        ) : null}
        {after.r6_format_drift && after.r6_format_drift.record_count > 0 ? (
          <div className="note-box">
            <strong>R6 format-drift slice ({after.r6_format_drift.record_count} held-out records).</strong>{' '}
            R6 targets the synthetic <code>Footnote N - …</code> format and detected{' '}
            {after.r6_format_drift.detected_by_r6} of {after.r6_format_drift.record_count} records;{' '}
            {after.r6_format_drift.missed_by_r6} using the nonstandard <code>Note 1 - …</code> form were
            missed and remain silent errors. IDs:{' '}
            <code>{after.r6_format_drift.silent_error_record_ids.join(', ')}</code>.
          </div>
        ) : null}
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Held-out format drift slice</h2>
          <span className="count-pill">Unseen phrasing · rule coverage under drift</span>
        </div>
        <p className="muted">
          The benchmark held-out split contains a seeded format-drift slice. Its records use wording the
          promoted regex rules were not trained on. A promoted rule that fails to match leaves the field to
          the model; if the model also misses, R1 sends the record to human review.
        </p>
        <FormatDriftSection drift={after.format_drift} intervalNote={data.interval_note} />
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Precision-recall curve for routing</h2>
          <span className="count-pill">Sweep: R4 confidence threshold</span>
        </div>
        <p className="muted">
          Only the R4 confidence threshold is swept (observed confidences plus 0.00, the current threshold
          and 1.00). R1, R2, R3, R5 and any active R6 stay fixed. The current threshold is marked on both
          curves.
        </p>
        <PrCurve baseline={curves.baseline} after={curves.after} />
        <div className="note-box" id="r4-threshold-selection">
          <strong>R4 threshold selection:</strong> selected at{' '}
          <strong>{Number(data.threshold).toFixed(2)}</strong> on the benchmark learning split, not on held-out.
          Baseline remains at <strong>{Number(data.baseline_threshold).toFixed(2)}</strong>. Active criterion:{' '}
          {selection?.criterion ||
            report?.threshold_selection?.criterion ||
            'maximize routing F2 on the learning split; tie-break lower review rate, then higher threshold.'}
          <div className="muted small" style={{ marginTop: '4px' }}>
            {selection?.note ||
              report?.threshold_selection?.note ||
              'The cliff between 0.90 and 0.91 is an artifact of the mock extractor’s discrete confidence values.'}
          </div>
          {criteriaEntries.length > 0 ? (
            <div className="table-wrap" tabIndex={0} style={{ marginTop: '8px' }}>
              <table className="data-table compact-table" id="r4-criteria-table">
                <thead>
                  <tr>
                    <th>Criterion</th>
                    <th>Selected threshold</th>
                    <th>Precision</th>
                    <th>Recall</th>
                    <th>F2</th>
                    <th>Review rate</th>
                    <th>Active</th>
                  </tr>
                </thead>
                <tbody>
                  {criteriaEntries.map(([key, item], index) => {
                    const row = item.selected_row || {};
                    return (
                      <tr key={key} className={item.selected ? 'row-current' : ''}>
                        <td>
                          <strong>{item.label || key}</strong>
                          <div className="muted small">{item.criterion}</div>
                        </td>
                        <td><strong>{Number(item.selected_threshold).toFixed(2)}</strong></td>
                        <td>{fmt(row.precision)}</td>
                        <td>{fmt(row.recall)}</td>
                        <td>{fmt(row.f2)}</td>
                        <td>{pct(row.review_rate)}</td>
                        <td>
                          {item.selected ? (
                            <span className="badge badge-green">ACTIVE</span>
                          ) : (
                            <span className="badge badge-gray">OPTION</span>
                          )}
                          {key === 'min_review_rate_recall_090' && item.feasible === false ? (
                            <div className="muted small">No threshold met recall ≥ 0.90; fell back to max recall.</div>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
          <div className="muted small" style={{ marginTop: '6px' }}>
            Two selection criteria are evaluated on the same learning-split sweep: <code>max_f2</code> (active
            by default) and <code>min_review_rate_recall_090</code> (lowest review rate with recall ≥ 0.90).
            Change the default with <code>make learn THRESHOLD_CRITERION=...</code> or the{' '}
            <code>R4_THRESHOLD_CRITERION</code> environment variable.
          </div>
        </div>
        <div className="frontier-grid" id="threshold-frontiers">
          <FrontierTable
            title="Efficient frontier · learning split (selection input)"
            subtitle={`${learningCount ?? '190'} benchmark learning records · ${learningPositives ?? 36} problem records. Used to select the R4 threshold; never the held-out split.`}
            points={learningCurve?.efficient_frontier}
            selectedThreshold={data.threshold}
          />
          <FrontierTable
            title="Efficient frontier · held-out split (reporting only)"
            subtitle={`${heldoutCount ?? 110} benchmark held-out records · ${heldoutPositives} problem records. Never used to choose the threshold.`}
            points={curves.after.efficient_frontier}
            selectedThreshold={data.threshold}
          />
        </div>
        <div className="note-box" id="frontier-difference-note">
          <strong>Why the learning and held-out frontiers differ.</strong> They are computed on disjoint
          samples: the learning split has {learningCount ?? 190} records ({learningPositives ?? 36} problem
          records) and the held-out split has {heldoutCount ?? 110} records ({heldoutPositives} problem
          records). The mock extractor’s confidences and the non-R4 rule flags also differ by record, so a
          threshold can be non-dominated on one split and dominated on the other. On the learning split, the
          selected threshold {Number(data.threshold).toFixed(2)} gives precision{' '}
          {fmt(learningSelectedPoint?.precision)} / recall {fmt(learningSelectedPoint?.recall)} / review rate{' '}
          {pct(learningSelectedPoint?.review_rate)}; on held-out it gives precision{' '}
          {fmt(heldoutSelectedPoint?.precision)} / recall {fmt(heldoutSelectedPoint?.recall)} / review rate{' '}
          {pct(heldoutSelectedPoint?.review_rate)}. The learning-split frontier is the selection input; the
          held-out frontier is reporting only and never tunes the threshold.
        </div>
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Prevalence view (illustrative)</h2>
          <span className="count-pill">Illustrative only · not a held-out re-evaluation</span>
        </div>
        <p className="muted">
          {prevalenceView.note} It uses held-out sensitivity (routing recall) and false-positive rate;
          it does not change the reported held-out metrics above.
        </p>
        <div className="prevalence-control">
          <label htmlFor="prevalence-slider">
            Assumed problem prevalence: <strong>{prevalence.toFixed(2)}%</strong>
          </label>
          <input
            id="prevalence-slider"
            type="range"
            min={prevalenceView.min * 100}
            max={prevalenceView.max * 100}
            step={prevalenceView.step * 100}
            value={prevalence}
            aria-valuetext={`${prevalence.toFixed(2)} percent assumed prevalence`}
            onChange={(e) => setPrevalencePct(Number(e.target.value))}
          />
          <div className="prevalence-ends">
            <span>{Math.round(prevalenceView.min * 100)}%</span>
            <span>{Math.round(prevalenceView.max * 100)}%</span>
          </div>
          <div className="prevalence-presets" role="group" aria-label="Prevalence presets">
            {prevalencePresets.map((preset) => {
              const active = Math.abs(prevalence - preset.value) < 1e-6;
              return (
                <button
                  key={preset.key}
                  type="button"
                  id={`prevalence-preset-${preset.key}`}
                  className={`filter-btn ${active ? 'filter-btn-active' : ''}`}
                  aria-pressed={active}
                  onClick={() => setPrevalencePct(preset.value)}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>
        </div>
        <div className="note-box" id="prevalence-inputs">
          <strong>Held-out inputs (fixed):</strong> sensitivity <strong>{fmtCI(after.routing.recall, after.routing.recall_ci)}</strong>{' '}
          · false-positive rate <strong>{fmt(projection.falsePositiveRate)}</strong> ({after.routing.fp}/
          {after.routing.fp + after.routing.tn}) · observed held-out prevalence{' '}
          <strong>{(Number(prevalenceView.observed_prevalence) * 100).toFixed(2)}%</strong>. At the observed
          prevalence the projection reproduces Level 2: precision {pct(after.routing.precision)}, review rate{' '}
          {pct(after.routing.review_rate)}, silent-error rate {pct(after.silent_errors.rate)}.
        </div>
        <div className="metric-grid metric-grid-3">
          <div className="metric-card metric-blue">
            <div className="metric-label">Routing precision</div>
            <div className="metric-values"><span className="metric-after" id="prevalence-precision">{pct(projection.routingPrecision)}</span></div>
            <div className="metric-sub">Illustrative · depends on assumed prevalence</div>
          </div>
          <div className="metric-card metric-amber">
            <div className="metric-label">Review rate</div>
            <div className="metric-values"><span className="metric-after" id="prevalence-review-rate">{pct(projection.reviewRate)}</span></div>
            <div className="metric-sub">Share of all records routed to human review</div>
          </div>
          <div className="metric-card metric-red">
            <div className="metric-label">Silent-error rate</div>
            <div className="metric-values"><span className="metric-after" id="prevalence-silent-rate">{pct(projection.silentErrorRate)}</span></div>
            <div className="metric-sub">Problem records not routed (assumes all missed problems are silent)</div>
          </div>
        </div>
        <div className="note-box prevalence-callout" id="prevalence-callout">
          <strong>Why false positives dominate review load when problems are rare.</strong> At{' '}
          <strong>{prevalence.toFixed(2)}%</strong> assumed prevalence, expected routed problems are{' '}
          <strong>{pct(projection.truePositiveLoad)}</strong> of all records while routed clean records (false
          positives) are <strong>{pct(projection.falsePositiveLoad)}</strong>; so{' '}
          <strong>{pct(projection.falsePositiveShareOfReview)}</strong> of the{' '}
          {pct(projection.reviewRate)} review load is false positives. Because the false-positive rate (
          {fmt(projection.falsePositiveRate)}) applies to the large clean share while sensitivity (
          {fmt(projection.sensitivity)}) applies only to the rare problem share, at the minimum{' '}
          {Math.round(prevalenceView.min * 100)}% prevalence{' '}
          <strong>{pct(rareProjection.falsePositiveShareOfReview)}</strong> of routed records would be false
          positives (precision {pct(rareProjection.routingPrecision)}).
        </div>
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
            promotion on the 300-record benchmark held-out split. Its report will appear here.
          </p>
        ) : (
          <>
            <p className="muted">
              The learning loop evaluates candidates against the reproducible baseline and writes a report.
              Live state was
              {report.live_state_overwritten ? ' applied with --reset.' : ' not overwritten by that run.'}
            </p>
            <p className="muted small">
              Intervals: Wilson 95% for every proportion (routing precision/recall/accuracy, per-field
              precision/recall, review rate, silent-error rates, determinism share, rule-resolved accuracy,
              rule precision/coverage); seeded record-level bootstrap 95% (1,000 resamples, seed 20260214)
              for F1, F2 and macro averages, with point-inclusive endpoints and Clopper-Pearson fallback
              when the bootstrap degenerates.
            </p>
            <h3>Soft extractor candidates</h3>
            <RuleDecisionList candidates={report.soft.candidates} />
            <h3>Rule promotion candidates and R6 validator</h3>
            <RuleDecisionList candidates={report.rules.candidates} />
          </>
        )}
      </section>
    </div>
  );
}
