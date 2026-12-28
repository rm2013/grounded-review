import React, { useEffect, useMemo, useState } from 'react';
import { apiGet } from '../api.js';
import {
  AboutNumbers,
  AuditChanges,
  DatasetChip,
  ErrorBox,
  EventTypeBadge,
  Loading,
  RuleChip,
  Time,
} from '../components/Common.jsx';
import { ABSENT_FIELD_LABEL, EVENT_LABEL, short } from '../format.js';

const WALKTHROUGH_CHIP = '40-record walkthrough set';

const FILTERS = [
  { value: 'all', label: 'All events' },
  { value: 'routing', label: 'Routing' },
  { value: 'auto_accept_decision', label: 'Auto-accept decisions' },
  { value: 'reviewer_decision', label: 'Reviewer decisions' },
];

export default function AuditLogPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState('all');

  const load = () => {
    setError(null);
    apiGet('/api/audit').then(setData).catch((e) => setError(e.message));
  };
  useEffect(load, []);

  const entries = useMemo(() => {
    if (!data) return [];
    return filter === 'all' ? data.entries : data.entries.filter((e) => e.event_type === filter);
  }, [data, filter]);

  const counts = useMemo(() => {
    const result = {};
    for (const e of data?.entries || []) {
      result[e.event_type] = (result[e.event_type] || 0) + 1;
    }
    return result;
  }, [data]);

  const heading = (
    <div className="page-heading">
      <div className="eyebrow">Audit trail · Synthetic demo results</div>
      <div className="title-row">
        <h1>Audit log</h1>
        <DatasetChip label={data?.dataset?.chip_label || WALKTHROUGH_CHIP} />
      </div>
      <p className="lede">
        Every entry is append-only JSONL. A <strong>routing</strong> event records the rule IDs that fired
        at routing time; a separate <strong>decision</strong> event records the reviewer action (or the
        deterministic auto-accept) with before and after values.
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
        <Loading label="Loading the audit log…" />
      </div>
    );
  }

  return (
    <div className="page">
      {heading}

      <AboutNumbers
        items={[
          data.dataset?.label,
          'Seeded entries are system-generated: fixed seed clock 2026-02-14T09:00:00Z, origin seeded_system. New runtime review events use current UTC time and origin runtime.',
          `Audit source: ${data.audit_source || 'runtime'} · all timestamps are displayed in UTC.`,
          'Benchmark records are never written to this audit log; benchmark evaluation runs do not create runtime audit events.',
          data.public_mode
            ? 'Public read-only mode: visitor review actions are disabled and cannot change this log.'
            : null,
        ]}
      />

      <div className="toolbar">
        {FILTERS.map((f) => (
          <button
            key={f.value}
            type="button"
            className={`filter-btn ${filter === f.value ? 'filter-btn-active' : ''}`}
            onClick={() => setFilter(f.value)}
          >
            {f.label}
            <span className="filter-count">
              {f.value === 'all' ? data.entries.length : counts[f.value] || 0}
            </span>
          </button>
        ))}
      </div>

      <section className="card">
        <div className="panel-heading">
          <h2>{FILTERS.find((f) => f.value === filter)?.label}</h2>
          <span className="count-pill">{entries.length} entries · newest first</span>
        </div>
        <div className="table-wrap" tabIndex={0}>
          <table className="data-table audit-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Event</th>
                <th>Record</th>
                <th>Rules fired</th>
                <th>Route</th>
                <th>Reviewer / action</th>
                <th>Before → after</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry, index) => (
                <tr key={`${entry.timestamp}-${entry.record_id}-${entry.event_type}-${index}`}>
                  <td className="nowrap">
                    <Time value={entry.timestamp} />
                    {entry.system_generated ? (
                      <div>
                        <span className="badge badge-gray">System-generated</span>
                      </div>
                    ) : (
                      <div>
                        <span className="badge badge-blue">Runtime</span>
                      </div>
                    )}
                  </td>
                  <td>
                    <EventTypeBadge type={entry.event_type} />
                    <div className="muted small">{EVENT_LABEL[entry.event_type] || entry.event_type}</div>
                  </td>
                  <td>
                    <div className="queue-item-title">{entry.title}</div>
                    <code className="field-key">{entry.record_id}</code>
                  </td>
                  <td>
                    {entry.rule_ids_fired && entry.rule_ids_fired.length > 0 ? (
                      <span className="chip-row">
                        {entry.rule_ids_fired.map((id) => (
                          <RuleChip key={id} ruleId={id} />
                        ))}
                      </span>
                    ) : (
                      <span className="muted">None</span>
                    )}
                  </td>
                  <td>
                    <span className={`badge ${entry.route === 'auto_accept' ? 'badge-green' : 'badge-amber'}`}>
                      {entry.route}
                    </span>
                  </td>
                  <td>
                    {entry.reviewer ? <strong>{entry.reviewer}</strong> : <span className="muted">—</span>}
                    <div className="small">{entry.reviewer_action || <span className="muted">Routing event only</span>}</div>
                  </td>
                  <td>
                    <AuditChanges entry={entry} />
                    {entry.event_type !== 'routing' && entry.before_values ? (
                      <details className="audit-details">
                        <summary>Full before/after values</summary>
                        <table className="mini-kv-table">
                          <thead>
                            <tr>
                              <th>Field</th>
                              <th>Before</th>
                              <th>After</th>
                            </tr>
                          </thead>
                          <tbody>
                            {Object.keys(entry.after_values || {}).map((field) => (
                              <tr key={field}>
                                <td><code>{field}</code></td>
                                <td>{entry.before_values?.[field] === null ? <em>{ABSENT_FIELD_LABEL}</em> : short(entry.before_values?.[field], 60)}</td>
                                <td>{entry.after_values?.[field] === null ? <em>{ABSENT_FIELD_LABEL}</em> : short(entry.after_values?.[field], 60)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </details>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
