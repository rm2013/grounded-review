import React from 'react';
import { Link } from 'react-router-dom';
import { DatasetChipRow } from '../components/Common.jsx';

const GITHUB_URL = 'https://github.com/rm2013/grounded-review';
const CASE_NOTE_URL = `${GITHUB_URL}/blob/main/docs/case-note.md`;

export default function AboutPage() {
  return (
    <div className="page">
      <div className="page-heading">
        <div className="eyebrow">About · Synthetic demo results</div>
        <div className="title-row">
          <h1>About grounded-review</h1>
          <DatasetChipRow labels={['40-record walkthrough set', '300-record benchmark']} />
        </div>
        <p className="lede">
          grounded-review asks: <strong>what happens when a financial review is missing a source?</strong>{' '}
          It is a synthetic, offline-first demonstration of deterministic evidence routing for
          credit-agreement extraction, with a held-out-gated learning loop. All companies, documents,
          figures and reviewer history are fictional.
        </p>
      </div>

      <section className="card">
        <h2>What is on this site</h2>
        <div className="table-wrap" tabIndex={0}>
          <table className="data-table compact-table">
            <thead>
              <tr>
                <th>Page</th>
                <th>Dataset</th>
                <th>Purpose</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><Link to="/">Walkthrough</Link></td>
                <td>40-record walkthrough set</td>
                <td>Compare record_complete (auto-accepted) with record_missing_source (sent to human review because R1 fires).</td>
              </tr>
              <tr>
                <td><Link to="/review">Review queue</Link></td>
                <td>40-record walkthrough set</td>
                <td>Inspect flagged fields and evidence gaps. In public mode, the visitor sandbox previews an audit event in the browser without any server write.</td>
              </tr>
              <tr>
                <td><Link to="/rules">Rules</Link></td>
                <td>300-record benchmark</td>
                <td>Promoted and rejected deterministic rules, R6 footnote validator, determinism share and held-out gate evidence.</td>
              </tr>
              <tr>
                <td><Link to="/eval">Eval</Link></td>
                <td>300-record benchmark</td>
                <td>Field P/R/F1, routing confusion matrix, review rate, routing precision/recall, silent errors, format drift and PR curve.</td>
              </tr>
              <tr>
                <td><Link to="/audit">Audit log</Link></td>
                <td>40-record walkthrough set</td>
                <td>Separate routing events and decisions, all timestamps in UTC.</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2>Extractor and public mode</h2>
        <p>
          The default extractor is a <strong>deterministic mock</strong> (pattern-based, not an LLM). The
          reported metrics demonstrate workflow mechanics - route decisions, evidence requirements, rule
          gates, intervals and learning-loop controls - not LLM extraction quality.
        </p>
        <p>
          Public deployments run in read-only mode. Visitor review submissions and rule toggles are
          disabled by the API, and the visitor sandbox never sends data to the server. Benchmark scores are
          synthetic demo results; the Claude extractor is optional and is not measured by them.
        </p>
      </section>

      <section className="card">
        <h2>Source and references</h2>
        <p>
          <a href={GITHUB_URL} target="_blank" rel="noreferrer">GitHub repository</a> ·{' '}
          <a href={CASE_NOTE_URL} target="_blank" rel="noreferrer">Case note template</a> ·{' '}
          <a href="https://ssc-i.com/" target="_blank" rel="noreferrer">SSC-i</a>
        </p>
        <p className="muted small">
          Documentation in the repository: README.md, docs/metrics.md, docs/site-audit.md and
          docs/case-note.md.
        </p>
      </section>
    </div>
  );
}
