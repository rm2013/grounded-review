import React, { useEffect, useMemo, useState } from 'react';
import { apiGet, apiPost } from '../api.js';
import {
  AboutNumbers,
  BootTag,
  DatasetChip,
  ErrorBox,
  Loading,
  WilsonTag,
} from '../components/Common.jsx';
import { ABSENT_FIELD_LABEL, FIELD_LABELS, fmt, fmtCI, pct, pctCI } from '../format.js';
import {
  costPerTrueCatch,
  evidenceOutcome,
  summarizeRules,
  visibleEvidenceRows,
} from '../rulesEvidence.js';

const BENCHMARK_CHIP = '300-record benchmark';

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

function EvidenceTable({ evidence, kind }) {
  const [expanded, setExpanded] = useState(false);
  if (!evidence || evidence.length === 0) {
    return <p className="muted small">No held-out fires.</p>;
  }
  const rows = visibleEvidenceRows(evidence, expanded);
  const collapsible = evidence.length > 3;
  return (
    <div className="evidence-table-block" data-kind={kind || 'rule'}>
      <div className="table-wrap" tabIndex={0}>
        <table className="data-table compact-table evidence-table">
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
            {rows.map((e) => (
              <tr key={e.record_id} className={e.correct ? '' : 'row-wrong'}>
                <td><code>{e.record_id}</code><div className="muted small">{e.split || 'held-out'}</div></td>
                <td>
                  {e.detected ? (
                    <em>detected</em>
                  ) : e.raw === null || e.raw === undefined ? (
                    <em>{ABSENT_FIELD_LABEL}</em>
                  ) : (
                    e.raw
                  )}
                </td>
                <td>
                  {e.detected ? (
                    <em>{e.footnotes?.join(', ') || `${e.footnote_count} footnote(s)`}</em>
                  ) : e.normalized === null || e.normalized === undefined ? (
                    <em>{ABSENT_FIELD_LABEL}</em>
                  ) : (
                    e.normalized
                  )}
                </td>
                <td>
                  {e.detected ? (
                    <em>{e.gold_needs_review ? 'needs review' : 'benign/clean'}</em>
                  ) : e.gold === null || e.gold === undefined ? (
                    <em>{ABSENT_FIELD_LABEL}</em>
                  ) : (
                    e.gold
                  )}
                </td>
                <td>
                  <span className={`badge ${e.correct ? 'badge-green' : 'badge-red'}`}>
                    {evidenceOutcome(e.correct, kind)}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {collapsible ? (
        <button
          type="button"
          className="btn btn-small evidence-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? 'Show fewer rows' : `Show all ${evidence.length} rows`}
        </button>
      ) : (
        <div className="muted small evidence-count">{evidence.length} row{evidence.length === 1 ? '' : 's'} shown</div>
      )}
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
    <article id={`rule-${rule.id}`} className={`card rule-card rule-${rule.status}`}>
      <div className="rule-card-head">
        <div>
          <div className="eyebrow">
            {rule.id} · version {rule.version} · {rule.kind === 'validator' ? 'routing validator' : `${rule.kind} rule`}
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
        <span className="kv-label">
          {rule.kind === 'validator' ? 'Detection logic' : 'Pattern / rule body'}
        </span>
        <code className="code-wrap">
          {rule.kind === 'validator'
            ? rule.detection_logic || `validator: ${rule.validator || 'unspecified'}`
            : rule.pattern || rule.regex || JSON.stringify(rule.lookup || {})}
        </code>
      </div>

      <div className="rule-metrics-grid">
        <div><span>Held-out fires</span><strong>{held.fires ?? 'undefined'}</strong></div>
        <div><span>Held-out correct</span><strong>{held.correct ?? 'undefined'}</strong></div>
        <div><span>Rule precision [Wilson]</span><strong>{fmtCI(held.precision, held.precision_ci)}</strong></div>
        <div><span>Coverage [Wilson]</span><strong>{fmtCI(held.coverage, held.coverage_ci)}</strong></div>
        <div><span>Support (fires / required)</span><strong>{held.fires ?? 'undefined'} / {minSupport}</strong></div>
        <div><span>Learning fires / correct</span><strong>{learn.fires ?? 'undefined'} / {learn.correct ?? 'undefined'}</strong></div>
        <div><span>Learning precision</span><strong>{fmtCI(learn.precision, learn.precision_ci)}</strong></div>
        <div><span>Micro-F1 before → after <BootTag /></span><strong>{fmtCI(ev.before?.micro_f1, ev.before?.micro_f1_ci)} → {fmtCI(ev.after?.micro_f1, ev.after?.micro_f1_ci)}</strong></div>
        <div><span>Routing recall before → after <WilsonTag /></span><strong>{fmtCI(ev.before?.routing_recall, ev.before?.routing_recall_ci)} → {fmtCI(ev.after?.routing_recall, ev.after?.routing_recall_ci)}</strong></div>
        <div><span>Determinism before → after <WilsonTag /></span><strong>{pctCI(ev.before?.determinism_share, ev.before?.determinism_share_ci)} → {pctCI(ev.after?.determinism_share, ev.after?.determinism_share_ci)}</strong></div>
        {rule.kind === 'validator' ? (
          <div>
            <span>Cost per true catch (flags / correct)</span>
            <strong>{costPerTrueCatch(held).text}</strong>
          </div>
        ) : null}
      </div>

      {ev.marginal ? (
        <div className="note-box">
          <strong>Marginal contribution (if promoted / applied):</strong> micro-F1 Δ{' '}
          {fmt(ev.marginal.micro_f1_delta)} · routing precision Δ{' '}
          {fmt(ev.marginal.routing_precision_delta)} · routing recall Δ{' '}
          {fmt(ev.marginal.routing_recall_delta)} · determinism share Δ{' '}
          {ev.marginal.determinism_share_delta === null || ev.marginal.determinism_share_delta === undefined
            ? 'n/a'
            : `${(ev.marginal.determinism_share_delta * 100).toFixed(2)} pp`}{' '}
          · rule-resolved fields Δ {ev.marginal.resolved_by_rule_delta ?? 'n/a'}
          {ev.marginal_note ? <div className="muted small">{ev.marginal_note}</div> : null}
        </div>
      ) : null}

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
          <EvidenceTable evidence={held.evidence} kind={rule.kind} />
        </div>
        <div>
          <h4>Learning-set evidence (candidate source)</h4>
          {rule.kind === 'validator' ? (
            <p className="muted small">
              Validator candidate: <code>{rule.validator}</code> ·{' '}
              <strong>0 corrections</strong> (not generated from a correction cluster; cluster threshold{' '}
              {rule.origin?.threshold ?? 'n/a'}; promotion requires at least 10 held-out flags) ·{' '}
              {learn.fires ?? 0} learning fires, {learn.correct ?? 0} correct.
            </p>
          ) : (
            <>
              <p className="muted small">
                Cluster: <code>{rule.origin?.pattern}</code> ·{' '}
                <strong>{rule.origin?.cluster_count ?? 0} corrections</strong> (threshold{' '}
                {rule.origin?.threshold ?? 'n/a'}) · {learn.fires ?? 0} fires, {learn.correct ?? 0} correct.
              </p>
              <div className="chip-row">
                {(rule.origin?.correction_ids || []).map((id) => (
                  <span key={id} className="badge badge-gray">{id}</span>
                ))}
              </div>
            </>
          )}
          {ev.support_records_note ? (
            <p className="muted small"><strong>Support:</strong> {ev.support_records_note}</p>
          ) : null}
          {ev.guard_records && ev.guard_records.length > 0 ? (
            <p className="muted small">
              <strong>Guards:</strong>{' '}
              {ev.guard_records.map((g) => (
                <span key={g.record_id}>
                  <code>{g.record_id}</code>{' '}
                  ({g.gold_needs_review ? 'needs review' : 'clean'};{' '}
                  {g.rule_fired ? 'rule fired' : 'rule did not fire'}){' '}
                </span>
              ))}
            </p>
          ) : null}
          {learn.evidence && learn.evidence.length > 0 ? (
            <p className="muted small">
              Learning examples:{' '}
              {learn.evidence
                .slice(0, 6)
                .map((e) =>
                  e.detected
                    ? `${e.record_id} → ${e.footnotes?.join(', ') || 'detected'}`
                    : `${e.record_id} → ${e.normalized ?? ABSENT_FIELD_LABEL}`,
                )
                .join('; ')}
              {learn.evidence.length > 6 ? `; … (${learn.evidence.length - 6} more)` : ''}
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
    <div className="det-chart-wrap" tabIndex={0} aria-label="Determinism share chart for all learning cycles">
      <div className="det-chart-indicator" id="det-chart-indicator">
        Showing all <strong>{cycles.length}</strong> cycles: Cycle 0 (baseline) through Cycle{' '}
        <strong>{cycles[cycles.length - 1].cycle}</strong> ({cycles[cycles.length - 1].label}). The chart wraps
        onto multiple rows on narrow screens so every bar stays visible.
      </div>
      <div
        className="det-chart"
        role="img"
        aria-label="Determinism share across learning cycles"
        data-cycle-count={cycles.length}
      >
        {cycles.map((c) => {
          const heightPct = Math.max(1.5, ((c.determinism_share || 0) / axisMax) * 100);
          return (
            <div key={c.cycle} className="det-col" data-cycle={c.cycle} data-label={c.label}>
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
                95% Wilson: {fmtCI(c.determinism_share, c.determinism_share_ci, 3)}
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
        is a routing validator and does not change this share. Determinism-share intervals are Wilson 95%.
        All values are synthetic demo results.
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

  const heading = (
    <div className="page-heading">
      <div className="eyebrow">Rule promotion learning loop · Held-out gates · Synthetic demo results</div>
      <div className="title-row">
        <h1>Rules</h1>
        <DatasetChip label={data?.dataset?.chip_label || BENCHMARK_CHIP} />
      </div>
      <p className="lede">
        Repeated scripted synthetic-reviewer corrections become deterministic rule candidates. A candidate
        is promoted only if it is precise, has enough held-out support, does not lower routing recall and
        does not regress a previously correct record. Promoted rules shift fields out of the probabilistic
        extractor; R6 is a promoted routing validator and does not change determinism share.
      </p>
    </div>
  );

  if (error) {
    return (
      <div className="page">
        {heading}
        <ErrorBox error={error} onRetry={load} />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="page">
        {heading}
        <Loading label="Loading promoted and rejected rule candidates…" />
      </div>
    );
  }

  const det = data.live_determinism;
  const summaryRows = summarizeRules(
    data.rules,
    data.min_rule_support,
    data.r6_min_heldout_flags ?? 10,
  );
  return (
    <div className="page">
      {heading}

      <AboutNumbers
        defaultOpen={data.live_drift.differs}
        items={[
          data.dataset_label,
          `Synthetic demo results. Corrections and candidate rules come only from the 300-record benchmark learning split (190 records) via the scripted synthetic reviewer. Rule precision, coverage, support, micro-F1 and routing recall are measured on the 110-record held-out split.`,
          `Extraction-rule gates: precision ≥ ${data.min_rule_precision.toFixed(2)} · support ≥ ${data.min_rule_support} fires · cluster threshold ${data.cluster_threshold} · routing recall does not drop · no correct record regresses. R6 validator gate: ≥ 10 held-out flags · routing recall rises or holds · routing precision ≥ ${data.r6_min_routing_precision.toFixed(2)} · newly routed clean records ≤ ${data.r6_fp_budget}.`,
          'Intervals: Wilson 95% for every proportion (rule precision/coverage, routing precision/recall/accuracy, determinism share, rule-resolved accuracy); seeded record-level bootstrap 95% for F1, F2 and macro averages, with point-inclusive endpoints and Clopper-Pearson fallback if degenerate.',
          'Live reviews on the 40-record walkthrough set write to the audit log only and never affect promotion. Validators (R6) do not change determinism share.',
          `Benchmark checksum: ${data.benchmark_checksum || 'not generated'}. Live registry version ${data.live_registry_version} (${data.live_ruleset_label}).`,
          data.public_mode
            ? 'Public read-only mode: visitor rule toggles are disabled on this deployment and do not change shared state.'
            : null,
          data.live_drift.differs ? (
            <>
              <strong>Live rule toggles differ from the reproducible baseline.</strong> {data.live_drift.banner}
            </>
          ) : (
            'Live rules match the reproducible learning baseline. Use the toggle on a promoted rule to simulate a rollback and see the drift banner appear.'
          ),
        ]}
      />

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
          <div className="metric-label">Live determinism share <WilsonTag /></div>
          <div className="metric-values"><span className="metric-after">{pctCI(det.share, det.share_ci)}</span></div>
          <div className="metric-sub">
            {det.resolved_by_rule} of {det.total_fields} fields · model {det.resolved_by_model} · validators do not count
          </div>
        </div>
        <div className="metric-card metric-amber">
          <div className="metric-label">Rule-resolved accuracy <WilsonTag /></div>
          <div className="metric-values"><span className="metric-after">{fmtCI(det.rule_resolved_accuracy, det.rule_resolved_accuracy_ci)}</span></div>
          <div className="metric-sub">
            {det.rule_fields_correct} correct of {det.resolved_by_rule} rule-resolved fields
          </div>
        </div>
      </div>

      <nav className="jump-links" aria-label="Jump to Rules page sections" id="rules-jump-links">
        <strong>Jump to:</strong>
        <a href="#candidate-summary">Candidate summary</a>
        <a href="#determinism-chart">Determinism chart</a>
        <a href="#correction-clusters">Correction clusters</a>
        <a href="#promoted-rules">Promoted rules</a>
        <a href="#rejected-candidates">Rejected candidates</a>
        {data.rules.map((rule) => (
          <a key={rule.id} href={`#rule-${rule.id}`}>{rule.id}</a>
        ))}
      </nav>

      <section className="card" id="candidate-summary">
        <div className="section-heading">
          <h2>All candidates at a glance</h2>
          <span className="count-pill">{summaryRows.length} candidates · held-out gates</span>
        </div>
        <p className="muted">
          Every extraction-rule and validator candidate with its held-out precision, support and blocking
          checks. Select an ID to jump to its full evidence card.
        </p>
        <div className="table-wrap" tabIndex={0}>
          <table className="data-table compact-table summary-table" id="candidate-summary-table">
            <thead>
              <tr>
                <th>Candidate</th>
                <th>Field / validator</th>
                <th>Status</th>
                <th>Precision [Wilson]</th>
                <th>Support (fires / required)</th>
                <th>Blocked by</th>
              </tr>
            </thead>
            <tbody>
              {summaryRows.map((row) => (
                <tr key={row.id} data-rule-id={row.id}>
                  <td>
                    <a href={`#rule-${row.id}`}><strong>{row.id}</strong></a>
                    <div className="muted small">
                      {row.kind === 'validator' ? 'routing validator' : `${row.kind} rule`}
                    </div>
                  </td>
                  <td>
                    {row.kind === 'validator' ? (
                      <code>validator</code>
                    ) : (
                      <>
                        <div>{FIELD_LABELS[row.field] || row.field}</div>
                        <code className="field-key">{row.field}</code>
                      </>
                    )}
                  </td>
                  <td>
                    <DecisionBadge decision={row.status} />
                    {row.status === 'promoted' ? (
                      <div className="muted small">{row.enabled ? 'enabled live' : 'disabled live'}</div>
                    ) : null}
                  </td>
                  <td>{fmtCI(row.precision, row.precisionCi)}</td>
                  <td>
                    <strong>{row.fires === null ? 'undefined' : row.fires}</strong> / {row.required}{' '}
                    <span className={`badge ${row.supportMet ? 'badge-green' : 'badge-red'}`}>
                      {row.supportMet ? 'MET' : 'BELOW'}
                    </span>
                  </td>
                  <td>
                    {row.blockedBy.length > 0 ? (
                      <code>{row.blockedBy.join(', ')}</code>
                    ) : (
                      <span className="muted">None</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card" id="determinism-chart">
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

      <section className="card" id="correction-clusters">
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

      <section className="rules-section" id="promoted-rules">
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

      <section className="rules-section" id="rejected-candidates">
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
