import React, { useEffect, useState } from 'react';
import { apiGet } from '../api.js';
import {
  AboutNumbers,
  DocumentPanel,
  ErrorBox,
  FieldTable,
  Loading,
  RouteBadge,
  RuleChip,
} from '../components/Common.jsx';

export default function WalkthroughPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = () => {
    setError(null);
    apiGet('/api/walkthrough').then(setData).catch((e) => setError(e.message));
  };

  useEffect(load, []);

  if (error) return <ErrorBox error={error} onRetry={load} />;
  if (!data) return <Loading label="Running the deterministic pipeline for the two walkthrough records…" />;

  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">Side-by-side walkthrough · Synthetic demo results</div>
        <h1>{data.question}</h1>
        <p className="lede">
          Two synthetic credit-agreement excerpts run through the same deterministic rules. The extractor
          supplies values, confidence and source quotes; the rule router alone decides whether a record is
          auto-accepted or sent to a human reviewer. The default extractor is a deterministic mock: this
          walkthrough shows workflow mechanics, not LLM extraction quality.
        </p>
      </div>

      <AboutNumbers
        items={[
          data.dataset?.label,
          `${data.results_label}. Fictional documents and figures only.`,
          'The 40-record walkthrough set is disjoint from the 300-record benchmark used for Eval and Rules numbers.',
          'Every field shows its extracted value, confidence, literal source span and provenance (Model or promoted Rule).',
        ]}
      />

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
    </div>
  );
}
