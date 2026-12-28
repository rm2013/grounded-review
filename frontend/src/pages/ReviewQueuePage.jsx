import React, { useEffect, useMemo, useState } from 'react';
import { apiGet, apiPost } from '../api.js';
import {
  AboutNumbers,
  DatasetChip,
  DocumentPanel,
  ErrorBox,
  FieldTable,
  Loading,
  RouteBadge,
  RuleChip,
  StatusBadge,
} from '../components/Common.jsx';
import { ABSENT_FIELD_LABEL, displayUtcTimestamp, short } from '../format.js';

const WALKTHROUGH_CHIP = '40-record walkthrough set';

const ACTIONS = [
  { value: 'accept', label: 'Accept extracted value' },
  { value: 'edit', label: 'Edit value' },
  { value: 'not_stated', label: 'Not stated in document' },
  { value: 'request_source_document', label: 'Request source document' },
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
  const [sandboxPreview, setSandboxPreview] = useState(null);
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
    setSandboxPreview(null);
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
    setSandboxPreview(null);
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
      } else if (choice.action === 'request_source_document') {
        fieldDecisions[f.field] = { action: 'request_source_document' };
      } else {
        fieldDecisions[f.field] = { action: 'accept' };
      }
    }

    if (queueData.public_mode) {
      // Visitor sandbox: build the audit event entirely in the browser. This
      // branch returns before any fetch/apiPost, so there is no server write.
      const beforeValues = {};
      const afterValues = {};
      const changedFields = {};
      const requestedDocuments = [];
      Object.values(detail.fields).forEach((f) => {
        const choice = fieldDecisions[f.field];
        beforeValues[f.field] = f.value;
        let next = null;
        if (choice.action === 'accept') next = f.value;
        else if (choice.action === 'edit') next = choice.value;
        else if (choice.action === 'not_stated') next = null;
        else if (choice.action === 'request_source_document') {
          next = f.value;
          requestedDocuments.push(f.field);
        }
        afterValues[f.field] = next;
        if (next !== f.value) {
          changedFields[f.field] = { before: f.value, after: next };
        }
      });
      const actionParts = [];
      let remaining = 0;
      Object.values(detail.fields).forEach((f) => {
        const choice = fieldDecisions[f.field];
        if (choice.action === 'accept') remaining += 1;
        else if (choice.action === 'edit') actionParts.push(`edited ${f.field} to '${choice.value}'`);
        else if (choice.action === 'not_stated') {
          actionParts.push(`marked ${f.field} as not stated in document`);
        } else if (choice.action === 'request_source_document') {
          actionParts.push(`requested source document for ${f.field}`);
        }
      });
      if (actionParts.length === 0) {
        actionParts.push('accepted all extracted values');
      } else if (remaining > 0) {
        actionParts.push(`accepted remaining ${remaining} fields`);
      }
      setSandboxPreview({
        event_type: 'reviewer_decision',
        timestamp: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
        record_id: detail.record_id,
        title: detail.title,
        route: 'human_review',
        rule_ids_fired: detail.rule_ids_fired,
        reviewer: reviewer.trim() || 'sandbox-visitor',
        reviewer_action: actionParts.join('; '),
        before_values: beforeValues,
        after_values: afterValues,
        changed_fields: changedFields,
        requested_source_documents: requestedDocuments,
        system_generated: false,
        origin: 'visitor_sandbox_client_only',
        persisted: false,
        note: 'Preview generated in the browser only. Nothing was sent to the server and shared state is unchanged.',
      });
      setSubmitError(null);
      return;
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

  const heading = (
    <div className="page-heading">
      <div className="eyebrow">Human review · Synthetic demo results</div>
      <div className="title-row">
        <h1>Review queue</h1>
        <DatasetChip label={queueData?.dataset?.chip_label || WALKTHROUGH_CHIP} />
      </div>
      <p className="lede">
        Records with any failed rule wait here. Open a record to see the extracted fields, the exact
        evidence gap and the source document, then accept, edit, mark a field “not stated in
        document”, or request the source document.
      </p>
    </div>
  );

  if (queueError) {
    return (
      <div className="page">
        {heading}
        <ErrorBox error={queueError} onRetry={() => setReloadTick((n) => n + 1)} />
      </div>
    );
  }
  if (!queueData) {
    return (
      <div className="page">
        {heading}
        <Loading label="Loading the review queue…" />
      </div>
    );
  }

  const queue = queueData.queue;
  const rejectedSubmission = submission && (!detail || submission.record_id !== detail.record_id);
  const isSubmitted = submission && detail && submission.record_id === detail.record_id;

  return (
    <div className="page">
      {heading}

      <AboutNumbers
        items={[
          queueData.dataset?.label,
          'The default extractor is a deterministic mock. This page uses the 40-record walkthrough set; it is disjoint from the 300-record benchmark.',
          'Live reviews on this set write to the audit log only. They never feed corrections, clustering or rule promotion; those come from the scripted synthetic reviewer on the benchmark learning split.',
          queueData.public_mode
            ? 'Public read-only mode: visitor actions are disabled and do not change shared state. Use the client-side visitor sandbox below to preview an audit event without any server write.'
            : 'Submitting writes one reviewer-decision audit event with before/after values.',
        ]}
      />

      {rejectedSubmission ? (
        <div className="success-box" role="status">
          <strong>Review submitted for {submission.title} ({submission.record_id}).</strong> The decision was
          written to the audit log at {displayUtcTimestamp(submission.audit_entry.timestamp)}. Select another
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

              {isSubmitted ? (
                <div className="success-box" role="status">
                  <h3>Decision recorded</h3>
                  <p>
                    <strong>{submission.review.reviewer_action}</strong>
                  </p>
                  <p className="muted">
                    Reviewer: {submission.review.reviewer} · {displayUtcTimestamp(submission.audit_entry.timestamp)} ·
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
                              <td>{before === null ? <em>{ABSENT_FIELD_LABEL}</em> : short(before, 70)}</td>
                              <td>{after === null ? <em>{ABSENT_FIELD_LABEL}</em> : short(after, 70)}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <form className="review-form" onSubmit={submit}>
                  <h3>
                    {queueData.public_mode ? 'Visitor sandbox - preview audit event' : 'Reviewer decision'}
                    {queueData.public_mode ? (
                      <span className="badge badge-amber" style={{ marginLeft: '8px' }}>
                        CLIENT-SIDE ONLY · NO SERVER WRITE
                      </span>
                    ) : null}
                  </h3>
                  <p className="muted small">
                    Every field flagged by a rule has <strong>no default action</strong> - you must choose
                    accept, edit, “not stated in document”, or “request source document”. Requesting the
                    source document keeps the extracted value in place and records the request in the
                    audit event. Non-flagged fields default to accept, and you may still change them.{' '}
                    {queueData.public_mode
                      ? 'In this public demo the form never calls the API: it builds a preview audit event in your browser only. The shared audit log and rule state stay unchanged.'
                      : 'Submitting writes one reviewer-decision audit event with before/after values; live reviews never feed rule promotion.'}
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
                                  {f.value === null ? ABSENT_FIELD_LABEL : f.value}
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
                      {submitting
                        ? 'Preparing…'
                        : queueData.public_mode
                          ? 'Preview audit event (no server write)'
                          : 'Submit review decision'}
                    </button>
                    <span className="muted small">
                      {queueData.public_mode
                        ? 'Client-side preview only: no HTTP request, no shared-state change.'
                        : 'Writes one reviewer-decision audit event with before/after values.'}
                    </span>
                  </div>
                </form>
              )}

              {queueData.public_mode && sandboxPreview ? (
                <div className="success-box sandbox-preview" role="status">
                  <h3>
                    Sandbox audit preview{' '}
                    <span className="badge badge-amber">NOT SENT · CLIENT-SIDE ONLY</span>
                  </h3>
                  <p>
                    No server request was made. This event exists only in this browser tab; the shared audit
                    log and rule state are unchanged.
                  </p>
                  <pre className="sandbox-json">{JSON.stringify(sandboxPreview, null, 2)}</pre>
                </div>
              ) : null}

              <DocumentPanel document={detail.document} title="Source document" defaultOpen />
            </>
          ) : null}
        </section>
      </div>
    </div>
  );
}
