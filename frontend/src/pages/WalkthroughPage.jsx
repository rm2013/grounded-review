import React, { useEffect, useState } from 'react';
import { apiGet } from '../api.js';
import {
  AboutNumbers,
  DatasetChip,
  DocumentPanel,
  ErrorBox,
  FieldTable,
  Loading,
  RouteBadge,
  RuleChip,
} from '../components/Common.jsx';

const WALKTHROUGH_CHIP = '40-record walkthrough set';

export default function WalkthroughPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = () => {
    setError(null);
    apiGet('/api/walkthrough').then(setData).catch((e) => setError(e.message));
  };

  useEffect(load, []);

  const r6 = data?.r6_summary || {};
  const r6Cost =
    r6.cost_per_true_catch === null || r6.cost_per_true_catch === undefined
      ? null
      : Number(r6.cost_per_true_catch);

  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">Side-by-side walkthrough · Synthetic demo results</div>
        <div className="title-row">
          <h1>{data?.question || 'What happens when a financial review is missing a source?'}</h1>
          <DatasetChip label={data?.dataset?.chip_label || WALKTHROUGH_CHIP} />
        </div>
        <p className="lede">
          Two synthetic credit-agreement excerpts run through the same deterministic rules. The extractor
          supplies values, confidence and source quotes; the rule router alone decides whether a record is
          auto-accepted or sent to a human reviewer. The default extractor is a deterministic mock: this
          walkthrough shows workflow mechanics, not LLM extraction quality.
        </p>
      </div>

      {error ? <ErrorBox error={error} onRetry={load} /> : null}
      {!data && !error ? (
        <Loading label="Running the deterministic pipeline for the two walkthrough records…" />
      ) : null}
      {data ? (
        <>
      <AboutNumbers
        items={[
          data.dataset?.label,
          `${data.results_label}. Fictional documents and figures only.`,
          'The 40-record walkthrough set is disjoint from the 300-record benchmark used for Eval and Rules numbers.',
          'Every field shows its extracted value, confidence, literal source span and provenance (Model or promoted Rule).',
        ]}
      />

      <section className="card start-here" id="start-here" aria-labelledby="start-here-title">
        <div className="section-heading">
          <h2 id="start-here-title">Start here</h2>
          <span className="count-pill">3 takeaways</span>
        </div>
        <ol className="start-here-takeaways">
          <li>
            <strong>The model only proposes; deterministic rules route.</strong> The extractor supplies
            values, confidence and literal source quotes, but it never chooses a route. Below,{' '}
            <code>record_complete</code> passes R1–R5 and is auto-accepted, while{' '}
            <code>record_missing_source</code> has no leverage-covenant source, so R1 fires and sends it to
            human review.
          </li>
          <li>
            <strong>Evidence is explicit and reviewable.</strong> Every field shows its source span,
            confidence and provenance; absent fields display <em>Not stated</em>. Flagged fields demand an
            explicit reviewer action (accept, edit, not stated, or request source document), and live
            reviews only append to the audit log.
          </li>
          <li>
            <strong>The learning loop is guarded and never free.</strong> Promotion is gated on the
            separate 300-record benchmark held-out split, not this 40-record walkthrough set. Rejected
            candidates never change live rules, and even the promoted R6 validator pays for true catches
            with false positives.
          </li>
        </ol>
        <div className="r6-cost" id="r6-cost">
          <strong>R6 cost per true catch (flags / correct):</strong>{' '}
          {r6Cost === null ? (
            <span>not available yet</span>
          ) : (
            <>
              <strong>{r6Cost.toFixed(2)} flags per true catch</strong> — {r6.fires} flags / {r6.correct}{' '}
              true catches, including {r6.false_positives} benign false positives on the 300-record benchmark
              held-out split.
            </>
          )}
        </div>
      </section>

      <div className="rule-caption" role="note">
        <div className="rule-caption-icon">!</div>
        <div>
          <div className="rule-caption-title">The rule that changes the outcome</div>
          <p>{data.outcome_caption}</p>
        </div>
      </div>

      <div className="walkthrough-grid">
        {data.records.map((record) => (
          <section
            key={record.record_id}
            className={`card record-card ${record.route === 'auto_accept' ? 'card-complete' : 'card-missing'}`}
          >
            <div className="record-header">
              <div>
                <div className="record-id">{record.record_id}</div>
                <h2>{record.title}</h2>
              </div>
              <RouteBadge route={record.route} />
            </div>

            <div className="record-outcome-line">
              {record.rule_ids_fired.length === 0 ? (
                <span className="passed-line">All five rules passed (R1–R5).</span>
              ) : (
                <span className="fired-line">
                  Rules fired:{' '}
                  {record.rule_ids_fired.map((id) => (
                    <RuleChip
                      key={id}
                      ruleId={id}
                      details={
                        record.evidence_gaps.find((g) => g.rule_id === id)?.description
                      }
                    />
                  ))}
                </span>
              )}
            </div>

            {record.evidence_gaps.length > 0 ? (
              <div className="gap-box">
                {record.evidence_gaps.map((gap) => (
                  <div key={gap.rule_id} className="gap-entry">
                    <div className="gap-entry-head">
                      <strong>{gap.rule_id}</strong> {gap.name}
                    </div>
                    <div className="gap-entry-desc">{gap.description}</div>
                    <div className="gap-entry-details">{gap.details}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="pass-box">
                <strong>No rule fired.</strong> Every required field is present, grounded by a literal quote,
                free of conflicting duplicates, above the confidence threshold, and normalizable.
              </div>
            )}

            <FieldTable fields={record.fields} threshold={record.validation.threshold} />
            <DocumentPanel document={record.document} title="Source document" />
          </section>
        ))}
      </div>

      <section className="card rule-catalog">
        <h2>The deterministic rule catalog</h2>
        <p className="muted">
          The router sends a record to human review if any rule fails. There is no model-provided route or
          approval field.
        </p>
        <div className="table-wrap" tabIndex={0}>
          <table className="data-table compact-table">
            <thead>
              <tr>
                <th>Rule</th>
                <th>Name</th>
                <th>Plain-English rule</th>
              </tr>
            </thead>
            <tbody>
              {data.rule_catalog.map((rule) => (
                <tr key={rule.rule_id}>
                  <td><strong>{rule.rule_id}</strong></td>
                  <td><code>{rule.name}</code></td>
                  <td>{rule.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
        </>
      ) : null}
    </div>
  );
}
