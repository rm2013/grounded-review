import React, { useEffect, useMemo, useState } from 'react';
import { apiGet, apiPost } from '../api.js';
import { ErrorBox, Loading } from '../components/Common.jsx';
import { FIELD_LABELS, fmt, fmtCI, pct, pctCI } from '../format.js';

function DecisionBadge({ decision }) {
  const promoted = decision === 'promoted' || decision === 'accepted';
  return (
    <span className={`badge ${promoted ? 'badge-green' : 'badge-red'}`}>
      {promoted ? 'PROMOTED' : 'REJECTED'}
    </span>
  );
}

function CheckList({ checks }) {
  if (!checks || checks.length === 0) return null;
  return (
    <ul className="check-list">
      {checks.map((check) => (
        <li key={check.name} className={check.passed ? 'check-pass' : 'check-fail'}>
          <span className="check-mark">{check.passed ? '✓' : '✗'}</span>
          <span>
            <strong>{check.label || check.name}:</strong> {check.detail}
          </span>
        </li>
      ))}
    </ul>
  );
}

function EvidenceTable({ evidence }) {
  if (!evidence || evidence.length === 0) {
    return <p className="muted small">No held-out fires.</p>;
  }
  return (
    <div className="table-wrap" tabIndex={0}>
      <table className="data-table compact-table">
        <thead>
          <tr>
            <th>Record</th>
            <th>Rule raw value</th>
            <th>Normalized</th>
            <th>Gold</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {evidence.map((e) => (
            <tr key={e.record_id} className={e.correct ? '' : 'row-wrong'}>
              <td><code>{e.record_id}</code><div className="muted small">{e.split}</div></td>
              <td>{e.raw === null || e.raw === undefined ? <em>n/a</em> : e.raw}</td>
              <td>{e.normalized === null || e.normalized === undefined ? <em>{e.detected ? `detected ${e.footnote_count} footnote(s)` : 'null'}</em> : e.normalized}</td>
              <td>{e.gold === null || e.gold === undefined ? <em>needs_review={String(e.gold_needs_review)}</em> : e.gold}</td>
              <td>
                <span className={`badge ${e.correct ? 'badge-green' : 'badge-red'}`}>
                  {e.correct ? 'CORRECT' : 'WRONG'}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RuleCard({ rule, onToggle, busy, minSupport, publicMode }) {
  const ev = rule.evidence || {};
  const held = ev.heldout_split || {};
  const learn = ev.learning_split || {};
  const checks = rule.checks || [];
  const promoted = rule.status === 'promoted';
  const canToggle = promoted && rule.live_present && !publicMode;
  const liveDisabled = promoted && !rule.live_present;
  const isEnabled = promoted && rule.live_present && rule.enabled;

  return (
    <article className={`card rule-card rule-${rule.status}`}>
      <div className="rule-card-head">
        <div>
          <div className="eyebrow">
            {rule.id} · version {rule.version} · {rule.kind} rule
          </div>
          <h3>{rule.description}</h3>
          <div className="chip-row">
            {rule.field ? <span className="badge badge-blue">{FIELD_LABELS[rule.field] || rule.field}</span> : null}
            <DecisionBadge decision={rule.status} />
            {promoted ? (
              <span className={`badge ${isEnabled ? 'badge-green' : 'badge-gray'}`}>
                {isEnabled ? 'ENABLED LIVE' : 'DISABLED LIVE'}
              </span>
            ) : null}
            {liveDisabled ? <span className="badge badge-amber">NOT APPLIED LIVE</span> : null}
          </div>
        </div>
        <div className="rule-actions">
          <button
            type="button"
            className={`btn ${isEnabled ? 'btn-danger-ghost' : 'btn-primary'}`}
            disabled={!canToggle || busy}
            onClick={() => onToggle(rule)}
            title={
              publicMode
                ? 'Public read-only demo: rule toggles are disabled.'
                : liveDisabled
                  ? 'Run `make learn RESET=1` to apply the learn report to live state before toggling.'
                  : undefined
            }
          >
            {busy ? 'Updating…' : isEnabled ? 'Disable rule (rollback)' : 'Enable rule'}
          </button>
          {publicMode ? <div className="muted small">Read-only public demo</div> : null}
          {liveDisabled ? (
            <div className="muted small">Run <code>make learn RESET=1</code> to apply this report live.</div>
          ) : null}
        </div>
      </div>

      <div className="code-line">
        <span className="kv-label">Rollback command</span>
        <code>{rule.rollback_command}</code>
      </div>
      <div className="code-line">
        <span className="kv-label">Pattern / rule body</span>
        <code className="code-wrap">{rule.pattern || rule.regex || JSON.stringify(rule.lookup || {})}</code>
      </div>

      <div className="rule-metrics-grid">
        <div><span>Held-out fires</span><strong>{held.fires ?? 'undefined'}</strong></div>
        <div><span>Held-out correct</span><strong>{held.correct ?? 'undefined'}</strong></div>
        <div><span>Rule precision [Wilson]</span><strong>{fmtCI(held.precision, held.precision_ci)}</strong></div>
        <div><span>Coverage [Wilson]</span><strong>{fmtCI(held.coverage, held.coverage_ci)}</strong></div>
        <div><span>Support (fires / required)</span><strong>{held.fires ?? 'undefined'} / {minSupport}</strong></div>
        <div><span>Learning fires / correct</span><strong>{learn.fires ?? 'undefined'} / {learn.correct ?? 'undefined'}</strong></div>
        <div><span>Learning precision</span><strong>{fmtCI(learn.precision, learn.precision_ci)}</strong></div>
        <div><span>Micro-F1 before → after [boot]</span><strong>{fmtCI(ev.before?.micro_f1, ev.before?.micro_f1_ci)} → {fmtCI(ev.after?.micro_f1, ev.after?.micro_f1_ci)}</strong></div>
        <div><span>Routing recall before → after [Wilson]</span><strong>{fmtCI(ev.before?.routing_recall, ev.before?.routing_recall_ci)} → {fmtCI(ev.after?.routing_recall, ev.after?.routing_recall_ci)}</strong></div>
        <div><span>Determinism before → after</span><strong>{pctCI(ev.before?.determinism_share, ev.before?.determinism_share_ci)} → {pctCI(ev.after?.determinism_share, ev.after?.determinism_share_ci)}</strong></div>
      </div>

      <div className="decision-block">
        <div className="decision-block-title">Decision reason</div>
        <p>{rule.decision_reason}</p>
        {rule.blocking_checks?.length > 0 ? (
          <div className="inline-error">Blocked by: <code>{rule.blocking_checks.join(', ')}</code></div>
        ) : null}
      </div>

      <CheckList checks={checks} />

      {ev.regressions && ev.regressions.length > 0 ? (
        <div className="gap-box">
          <strong>Regressions on previously correct records</strong>
          {ev.regressions.map((r) => (
            <div key={r.record_id} className="gap-entry">
              <code>{r.record_id}</code>: {r.summary}
            </div>
          ))}
        </div>
      ) : null}

      <div className="evidence-columns">
        <div>
          <h4>Held-out evidence (promotion gate)</h4>
          <EvidenceTable evidence={held.evidence} />
        </div>
        <div>
          <h4>Learning-set corrections (candidate source)</h4>
          <p className="muted small">
            Cluster: <code>{rule.origin?.pattern}</code> · {rule.origin?.cluster_count} corrections
            (threshold {rule.origin?.threshold}) · {learn.fires ?? 0} fires, {learn.correct ?? 0} correct.
          </p>
          <div className="chip-row">
            {(rule.origin?.correction_ids || []).map((id) => (
              <span key={id} className="badge badge-gray">{id}</span>
            ))}
          </div>
          {learn.evidence && learn.evidence.length > 0 ? (
            <p className="muted small">
              Learning examples: {learn.evidence.map((e) => `${e.record_id} → ${e.normalized}`).join('; ')}
            </p>
          ) : null}
        </div>
      </div>
    </article>
  );
}

function DeterminismChart({ cycles }) {
  if (!cycles || cycles.length === 0) {
    return (
      <p className="muted">
        No learning cycles recorded yet. Run <code>make learn</code> to generate the determinism-share chart.
      </p>
    );
  }
  const maxShare = Math.max(...cycles.map((c) => c.determinism_share || 0), 0.05);
  const axisMax = Math.max(0.05, Math.ceil(maxShare * 20) / 20); // nearest 5%
  return (
    <div className="det-chart-wrap" tabIndex={0} aria-label="Scrollable determinism share chart">
      <div className="det-chart" role="img" aria-label="Determinism share across learning cycles">
        {cycles.map((c) => {
          const heightPct = Math.max(1.5, ((c.determinism_share || 0) / axisMax) * 100);
          return (
            <div key={c.cycle} className="det-col">
              <div className="det-value">{pct(c.determinism_share)}</div>
              <div className="det-bar-track">
                <div
                  className={`det-bar ${c.decision === 'baseline' ? 'det-bar-baseline' : c.decision === 'rejected' ? 'det-bar-rejected' : 'det-bar-promoted'}`}
                  style={{ height: `${heightPct}%` }}
                />
              </div>
              <div className="det-label">Cycle {c.cycle}</div>
              <div className="det-sublabel">{c.label}</div>
              <div className="det-detail">
                {c.resolved_by_rule} / {c.total_fields} fields
                <br />
                95% boot: {fmtCI(c.determinism_share, c.determinism_share_ci, 3)}
                <br />
                model: {c.resolved_by_model}
                <br />
                rule-resolved accuracy: {fmtCI(c.rule_resolved_accuracy, c.rule_resolved_accuracy_ci)}
              </div>
            </div>
          );
        })}
      </div>
      <p className="chart-caption">
        Determinism share = fields resolved by enabled promoted rules ÷ all benchmark held-out field
        slots (110 × 7 = 770). Axis top: {pct(axisMax, 0)}. A rejected candidate leaves the bar flat; R6
        is a routing validator and does not change this share. Intervals are seeded record-level bootstrap
        95%. All values are synthetic demo results.
      </p>
    </div>
  );
}

export default function RulesPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [toggleError, setToggleError] = useState(null);
  const [busyRule, setBusyRule] = useState(null);

  const load = () => {
    setError(null);
    apiGet('/api/rules').then(setData).catch((e) => setError(e.message));
  };
  useEffect(load, []);

  const toggleRule = async (rule) => {
    setBusyRule(rule.id);
    setToggleError(null);
    try {
      const updated = await apiPost(`/api/rules/${encodeURIComponent(rule.id)}/toggle`, {
        enabled: !rule.enabled,
      });
      setData(updated);
    } catch (e) {
      setToggleError(e.message);
    } finally {
      setBusyRule(null);
    }
  };

  const grouped = useMemo(() => {
    if (!data) return { promoted: [], rejected: [] };
    return {
      promoted: data.rules.filter((r) => r.status === 'promoted'),
      rejected: data.rules.filter((r) => r.status !== 'promoted'),
    };
  }, [data]);

  if (error) return <ErrorBox error={error} onRetry={load} />;
  if (!data) return <Loading label="Loading promoted and rejected rule candidates…" />;

  const det = data.live_determinism;
  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">Rule promotion learning loop · Held-out gates · Synthetic demo results</div>
        <h1>Rules</h1>
        <p className="lede">
          Repeated scripted synthetic-reviewer corrections become deterministic rule candidates. A candidate
          is promoted only if it is precise, has enough held-out support, does not lower routing recall and
          does not regress a previously correct record. Promoted rules shift fields out of the probabilistic
          extractor; R6 is a promoted routing validator and does not change determinism share.
        </p>
        {data.dataset_label ? <div className="dataset-line">{data.dataset_label}</div> : null}
        <div className="dataset-line dataset-note">
          Corrections come only from the benchmark learning split via the scripted synthetic reviewer.
          Live reviews on the 40-record walkthrough set write to the audit log only and never affect
          promotion. Benchmark checksum: <code>{data.benchmark_checksum || 'not generated'}</code>
        </div>
      </div>

      {data.public_mode ? (
        <div className="notice-strip notice-good" role="status">
          <strong>Public read-only mode.</strong> Visitor rule toggles are disabled on this deployment and do
          not change shared state.
        </div>
      ) : null}

      <div className="notice-strip">
        <strong>Synthetic demo results.</strong> Corrections and candidate rules come only from the
        300-record benchmark learning split (190 records). Rule precision, coverage, support, micro-F1 and
        routing recall below are measured on the 110-record benchmark held-out split. Extraction-rule gates:
        precision ≥ {data.min_rule_precision.toFixed(2)} · support ≥ {data.min_rule_support} fires · cluster
        threshold {data.cluster_threshold}. R6 validator gate: ≥ 10 held-out flags · routing recall rises or
        holds · routing precision ≥ {data.r6_min_routing_precision.toFixed(2)} · newly routed clean records ≤{' '}
        {data.r6_fp_budget}. Intervals: Wilson 95% for pooled proportions; seeded record-level bootstrap 95%
        for F1, F2, macro averages and determinism share.
      </div>

      {data.live_drift.differs ? (
        <div className="drift-banner" role="status">
          <strong>Live rule toggles differ from the reproducible baseline.</strong> {data.live_drift.banner}
        </div>
      ) : (
        <div className="notice-strip notice-good">
          <strong>Live rules match the reproducible learning baseline.</strong> Live registry version{' '}
          {data.live_registry_version} ({data.live_ruleset_label}). Use the toggle on a promoted rule to
          simulate a rollback and see this banner appear.
        </div>
      )}

      {toggleError ? <div className="inline-error" role="alert">{toggleError}</div> : null}

      <div className="metric-grid metric-grid-4">
        <div className="metric-card metric-teal">
          <div className="metric-label">Promoted rules</div>
          <div className="metric-values"><span className="metric-after">{grouped.promoted.length}</span></div>
          <div className="metric-sub">Versioned, with IDs, descriptions and rollback commands (includes R6 validator)</div>
        </div>
        <div className="metric-card metric-red">
          <div className="metric-label">Rejected candidates</div>
          <div className="metric-values"><span className="metric-after">{grouped.rejected.length}</span></div>
          <div className="metric-sub">Kept for evidence; never applied. Includes insufficient-support and bad-precision cases.</div>
        </div>
        <div className="metric-card metric-blue">
          <div className="metric-label">Live determinism share [boot]</div>
          <div className="metric-values"><span className="metric-after">{pctCI(det.share, det.share_ci)}</span></div>
          <div className="metric-sub">
            {det.resolved_by_rule} of {det.total_fields} fields · model {det.resolved_by_model} · validators do not count
          </div>
        </div>
        <div className="metric-card metric-amber">
          <div className="metric-label">Rule-resolved accuracy [boot]</div>
          <div className="metric-values"><span className="metric-after">{fmtCI(det.rule_resolved_accuracy, det.rule_resolved_accuracy_ci)}</span></div>
          <div className="metric-sub">
            {det.rule_fields_correct} correct of {det.resolved_by_rule} rule-resolved fields
          </div>
        </div>
      </div>

      <section className="card">
        <div className="section-heading">
          <h2>Determinism share across learning cycles</h2>
          <span className="count-pill">Rule-resolved vs model-resolved fields</span>
        </div>
        <p className="muted">
          The goal is to shrink the share of fields that depend on the probabilistic extractor. Soft phrase
          mappings still carry model provenance; only enabled promoted extraction rules count here, and
          validators such as R6 do not. The current live share is{' '}
          <strong>{pctCI(det.share, det.share_ci)}</strong> ({det.resolved_by_rule}/{det.total_fields}{' '}
          fields), with rule-resolved accuracy{' '}
          <strong>{fmtCI(det.rule_resolved_accuracy, det.rule_resolved_accuracy_ci)}</strong>.
        </p>
        <DeterminismChart cycles={data.cycles} />
      </section>

      <section className="card">
        <div className="section-heading">
          <h2>Learning-set correction clusters</h2>
          <span className="count-pill">Threshold {data.cluster_threshold} corrections</span>
        </div>
        <div className="table-wrap" tabIndex={0}>
          <table className="data-table compact-table">
            <thead>
              <tr>
                <th>Field</th>
                <th>Correction pattern</th>
                <th>Corrections</th>
                <th>Cluster threshold</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {data.clusters.map((c) => (
                <tr key={`${c.field}-${c.pattern}`}>
                  <td><code>{c.field}</code></td>
                  <td>“{c.pattern}”</td>
                  <td><strong>{c.count}</strong></td>
                  <td>{c.threshold}</td>
                  <td>
                    <span className={`badge ${c.eligible ? 'badge-green' : 'badge-gray'}`}>
                      {c.eligible ? 'CANDIDATE GENERATED' : 'BELOW THRESHOLD'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rules-section">
        <div className="section-heading">
          <h2>Promoted rules ({grouped.promoted.length})</h2>
          <span className="count-pill">Live toggles change field provenance</span>
        </div>
        {grouped.promoted.length === 0 ? (
          <p className="muted">
            No promoted rules are loaded. Run <code>make learn</code>, then <code>make learn RESET=1</code>{' '}
            to apply the reproducible report to live state.
          </p>
        ) : (
          grouped.promoted.map((rule) => (
            <RuleCard
              key={rule.id}
              rule={rule}
              onToggle={toggleRule}
              busy={busyRule === rule.id}
              minSupport={data.min_rule_support}
              publicMode={data.public_mode}
            />
          ))
        )}
      </section>

      <section className="rules-section">
        <div className="section-heading">
          <h2>Rejected candidates ({grouped.rejected.length})</h2>
          <span className="count-pill">Evidence kept; never applied</span>
        </div>
        {grouped.rejected.length === 0 ? (
          <p className="muted">No rejected candidates in the current report.</p>
        ) : (
          grouped.rejected.map((rule) => (
            <RuleCard
              key={rule.id}
              rule={rule}
              onToggle={toggleRule}
              busy={busyRule === rule.id}
              minSupport={data.min_rule_support}
              publicMode={data.public_mode}
            />
          ))
        )}
      </section>
    </div>
  );
}
