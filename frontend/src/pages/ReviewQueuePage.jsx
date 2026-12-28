import React, { useEffect, useMemo, useState } from 'react';
import { apiGet, apiPost } from '../api.js';
import {
  DocumentPanel,
  ErrorBox,
  FieldTable,
  Loading,
  RouteBadge,
  RuleChip,
  StatusBadge,
} from '../components/Common.jsx';
import { displayTimestamp, short } from '../format.js';

const ACTIONS = [
  { value: 'accept', label: 'Accept extracted value' },
  { value: 'edit', label: 'Edit value' },
  { value: 'not_stated', label: 'Not stated in document' },
];

export default function ReviewQueuePage() {
  const [queueData, setQueueData] = useState(null);
  const [queueError, setQueueError] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState(null);
  const [form, setForm] = useState({});
  const [reviewer, setReviewer] = useState('demo-reviewer');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [submission, setSubmission] = useState(null);
  const [reloadTick, setReloadTick] = useState(0);

  const loadQueue = () => {
    setQueueError(null);
    apiGet('/api/queue')
      .then((data) => {
        setQueueData(data);
        setSelectedId((current) => {
          if (current && data.queue.some((q) => q.record_id === current)) return current;
          return data.queue.length > 0 ? data.queue[0].record_id : null;
        });
      })
      .catch((e) => setQueueError(e.message));
  };

  useEffect(loadQueue, [reloadTick]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return undefined;
    }
    let cancelled = false;
    setDetailError(null);
    setDetail(null);
    setSubmitError(null);
    apiGet(`/api/records/${encodeURIComponent(selectedId)}`)
      .then((data) => {
        if (cancelled) return;
        setDetail(data);
        if (!submission || submission.record_id !== data.record_id) {
          const nextForm = {};
          Object.values(data.fields).forEach((f) => {
            const flagged = f.rule_ids && f.rule_ids.length > 0;
            nextForm[f.field] = {
              // Flagged fields deliberately have no default action: the reviewer
              // must make an explicit choice for each one.
              action: flagged ? '' : 'accept',
              value: f.value ?? '',
            };
          });
          setForm(nextForm);
        }
      })
      .catch((e) => {
        if (!cancelled) setDetailError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, reloadTick]);

  const flaggedCount = useMemo(() => {
    if (!detail) return 0;
    return Object.values(detail.fields).filter((f) => f.rule_ids.length > 0).length;
  }, [detail]);

  const selectRecord = (recordId) => {
    if (recordId === selectedId) return;
    setSubmission(null);
    setSelectedId(recordId);
  };

  const updateForm = (field, patch) => {
    setForm((prev) => ({ ...prev, [field]: { ...prev[field], ...patch } }));
  };

 const submit = async (event) => {
    event.preventDefault();
    if (!detail) return;
    if (!reviewer.trim()) {
      setSubmitError('Reviewer name is required.');
      return;
    }
    for (const f of Object.values(detail.fields)) {
      const choice = form[f.field];
      if (!choice?.action) {
        setSubmitError(`${f.label}: choose an explicit action (this field is flagged by a rule).`);
        return;
      }
      if (choice.action === 'edit' && !choice.value?.trim()) {
        setSubmitError(`${f.label}: enter a value when the decision is "Edit value".`);
        return;
      }
    }
    const fieldDecisions = {};
    for (const f of Object.values(detail.fields)) {
      const choice = form[f.field] || { action: 'accept', value: '' };
      if (!choice.action) {
        setSubmitError(`${f.label}: choose an explicit action.`);
        return;
      }
      if (choice.action === 'edit') {
        fieldDecisions[f.field] = { action: 'edit', value: choice.value.trim() };
      } else if (choice.action === 'not_stated') {
        fieldDecisions[f.field] = { action: 'not_stated' };
      } else {
        fieldDecisions[f.field] = { action: 'accept' };
      }
    }
    setSubmitting(true);
    setSubmitError(null);
    try {
      const result = await apiPost(`/api/records/${encodeURIComponent(detail.record_id)}/review`, {
        reviewer: reviewer.trim(),
        field_decisions: fieldDecisions,
      });
      setSubmission({
        record_id: detail.record_id,
        title: detail.title,
        review: result.review,
        audit_entry: result.audit_entry,
      });
      setReloadTick((n) => n + 1);
    } catch (e) {
      setSubmitError(e.message);
    } finally {
      setSubmitting(false);
    }
  };

  if (queueError) return <ErrorBox error={queueError} onRetry={() => setReloadTick((n) => n + 1)} />;
  if (!queueData) return <Loading label="Loading the review queue…" />;

  const queue = queueData.queue;
  const rejectedSubmission = submission && (!detail || submission.record_id !== detail.record_id);
  const isSubmitted = submission && detail && submission.record_id === detail.record_id;

  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">Human review · Synthetic demo results</div>
        <h1>Review queue</h1>
        <p className="lede">
          Records with any failed rule wait here. Open a record to see the extracted fields, the exact
          evidence gap and the source document, then accept, edit, or mark a field “not stated in
          document”.
        </p>
        {queueData.dataset ? <div className="dataset-line">{queueData.dataset.label}</div> : null}
        <div className="dataset-line dataset-note">
          Live reviews on this set write to the audit log only. They never feed corrections, clustering or
          rule promotion; those come from the scripted synthetic reviewer on the benchmark learning split.
        </div>
      </div>

      {queueData.public_mode ? (
        <div className="notice-strip notice-good" role="status">
          <strong>Public read-only mode.</strong> Visitor review actions are disabled on this deployment and
          do not change shared state. You can still inspect the flagged records, evidence gaps and source
          documents.
        </div>
      ) : null}

      {rejectedSubmission ? (
        <div className="success-box" role="status">
          <strong>Review submitted for {submission.title} ({submission.record_id}).</strong> The decision was
          written to the audit log at {displayTimestamp(submission.audit_entry.timestamp)}. Select another
          record to continue.
        </div>
      ) : null}

      <div className="review-layout">
        <aside className="card queue-panel">
          <div className="panel-heading">
            <h2>Flagged records</h2>
            <span className="count-pill">{queueData.pending_count} pending</span>
          </div>
          <p className="muted small">
            {queueData.completed_count} reviewed · {queueData.total_records} total synthetic records
          </p>
          {queue.length === 0 ? (
            <div className="empty-state">No records are waiting for review.</div>
          ) : (
            <ul className="queue-list">
              {queue.map((item) => (
                <li key={item.record_id}>
                  <button
                    type="button"
                    className={`queue-item ${item.record_id === selectedId ? 'queue-item-active' : ''}`}
                    onClick={() => selectRecord(item.record_id)}
                  >
                    <span className="queue-item-title">{item.title}</span>
                    <code className="queue-item-id">{item.record_id}</code>
                    <span className="chip-row">
                      {item.rule_ids_fired.map((id) => (
                        <RuleChip key={id} ruleId={id} />
                      ))}
                    </span>
                    <span className="queue-item-gap">{short(item.gap_summary, 110)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section className="card review-detail">
          {detailError ? <ErrorBox error={detailError} /> : null}
          {!selectedId ? <div className="empty-state">The queue is empty.</div> : null}
          {selectedId && !detail && !detailError ? <Loading label="Loading record…" /> : null}
          {detail ? (
            <>
              <div className="record-header">
                <div>
                  <div className="record-id">{detail.record_id}</div>
                  <h2>{detail.title}</h2>
                </div>
                <RouteBadge route={detail.route} />
              </div>

              <div className="gap-panel">
                <div className="gap-panel-title">
                  Evidence gaps · {flaggedCount} flagged field{flaggedCount === 1 ? '' : 's'}
                </div>
                {detail.evidence_gaps.length === 0 ? (
                  <p>No failed rule was recorded for this record.</p>
                ) : (
                  detail.evidence_gaps.map((gap) => (
                    <div key={gap.rule_id} className="gap-entry gap-entry-strong">
                      <div className="gap-entry-head">
                        <span className="badge badge-red">{gap.rule_id}</span> {gap.name}
                      </div>
                      <div className="gap-entry-desc">{gap.description}</div>
                      <div className="gap-entry-details">{gap.details}</div>
                    </div>
                  ))
                )}
              </div>

              <h3>Extracted fields and evidence</h3>
              <FieldTable fields={detail.fields} threshold={detail.validation.threshold} />

              {queueData.public_mode && !isSubmitted ? (
                <div className="notice-strip">
                  <strong>Read-only public demo.</strong> The review form is disabled. The API rejects
                  visitor review submissions with HTTP 403, and live corrections never feed rule promotion.
                </div>
              ) : null}

              {isSubmitted ? (
                <div className="success-box" role="status">
                  <h3>Decision recorded</h3>
                  <p>
                    <strong>{submission.review.reviewer_action}</strong>
                  </p>
                  <p className="muted">
                    Reviewer: {submission.review.reviewer} · {displayTimestamp(submission.audit_entry.timestamp)} ·
                    audit event: <code>{submission.audit_entry.event_type}</code>
                  </p>
                  <div className="mini-table-wrap" tabIndex={0}>
                    <table className="data-table compact-table">
                      <thead>
                        <tr>
                          <th>Field</th>
                          <th>Before</th>
                          <th>After</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.keys(submission.audit_entry.after_values || {}).map((field) => {
                          const before = submission.audit_entry.before_values?.[field];
                          const after = submission.audit_entry.after_values?.[field];
                          const changed = before !== after;
                          return (
                            <tr key={field} className={changed ? 'row-changed' : ''}>
                              <td><code>{field}</code></td>
                              <td>{before === null ? <em>not stated</em> : short(before, 70)}</td>
                              <td>{after === null ? <em>not stated</em> : short(after, 70)}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : queueData.public_mode ? null : (
                <form className="review-form" onSubmit={submit}>
                  <h3>Reviewer decision</h3>
                  <p className="muted small">
                    Every field flagged by a rule has <strong>no default action</strong> - you must choose
                    accept, edit, or “not stated in document”. Non-flagged fields default to accept, and you
                    may still change them. Submitting writes a reviewer-decision audit event; this live review
                    never feeds rule promotion.
                  </p>
                  <div className="reviewer-row">
                    <label htmlFor="reviewer-name">Reviewer</label>
                    <input
                      id="reviewer-name"
                      type="text"
                      value={reviewer}
                      onChange={(e) => setReviewer(e.target.value)}
                      autoComplete="off"
                    />
                  </div>

                  <div className="table-wrap" tabIndex={0}>
                    <table className="data-table decision-table">
                      <thead>
                        <tr>
                          <th>Field</th>
                          <th>Extracted</th>
                          <th>Decision</th>
                          <th>New value (edit only)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.values(detail.fields).map((f) => {
                          const choice = form[f.field] || { action: 'accept', value: '' };
                          const isFlagged = f.rule_ids.length > 0;
                          return (
                            <tr key={f.field} className={isFlagged ? 'row-flagged' : ''}>
                              <td>
                                <div className="field-label">{f.label}</div>
                                <code className="field-key">{f.field}</code>
                                {isFlagged ? (
                                  <div className="field-status-line">
                                    <StatusBadge status={f.status} />
                                    {f.rule_ids.map((id) => (
                                      <RuleChip key={id} ruleId={id} />
                                    ))}
                                  </div>
                                ) : null}
                              </td>
                              <td>
                                <span className={f.value === null ? 'value-missing' : 'value-primary'}>
                                  {f.value === null ? 'Not extracted' : f.value}
                                </span>
                                {f.alternatives.length > 0 ? (
                                  <div className="alternatives">
                                    <span className="alternatives-label">Alternatives in document:</span>
                                    {f.alternatives.map((alt, i) => (
                                      <button
                                        key={i}
                                        type="button"
                                        className="btn btn-small btn-ghost"
                                        onClick={() =>
                                          updateForm(f.field, { action: 'edit', value: alt.value })
                                        }
                                      >
                                        Use {alt.value}
                                      </button>
                                    ))}
                                  </div>
                                ) : null}
                              </td>
                              <td>
                                <select
                                  aria-label={`Decision for ${f.label}`}
                                  value={choice.action}
                                  onChange={(e) =>
                                    updateForm(f.field, {
                                      action: e.target.value,
                                      value:
                                        e.target.value === 'edit'
                                          ? choice.value || f.value || ''
                                          : choice.value,
                                    })
                                  }
                                >
                                  {choice.action === '' ? (
                                    <option value="" disabled>
                                      Choose an action…
                                    </option>
                                  ) : null}
                                  {ACTIONS.map((a) => (
                                    <option key={a.value} value={a.value}>
                                      {a.label}
                                    </option>
                                  ))}
                                </select>
                              </td>
                              <td>
                                <input
                                  type="text"
                                  aria-label={`New value for ${f.label}`}
                                  disabled={choice.action !== 'edit'}
                                  placeholder={choice.action === 'edit' ? 'Enter corrected value' : '—'}
                                  value={choice.value || ''}
                                  onChange={(e) => updateForm(f.field, { value: e.target.value })}
                                />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  {submitError ? (
                    <div className="inline-error" role="alert">
                      {submitError}
                    </div>
                  ) : null}
                  <div className="form-actions">
                    <button type="submit" className="btn btn-primary" disabled={submitting}>
                      {submitting ? 'Submitting…' : 'Submit review decision'}
                    </button>
                    <span className="muted small">
                      Writes one reviewer-decision audit event with before/after values.
                    </span>
                  </div>
                </form>
              )}

              <DocumentPanel document={detail.document} title="Source document" defaultOpen />
            </>
          ) : null}
        </section>
      </div>
    </div>
  );
}
