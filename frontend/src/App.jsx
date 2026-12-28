import React, { useEffect } from 'react';
import { Link, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import WalkthroughPage from './pages/WalkthroughPage.jsx';
import ReviewQueuePage from './pages/ReviewQueuePage.jsx';
import RulesPage from './pages/RulesPage.jsx';
import EvalPage from './pages/EvalPage.jsx';
import AuditLogPage from './pages/AuditLogPage.jsx';
import AboutPage from './pages/AboutPage.jsx';

const NAV = [
  { to: '/', label: 'Walkthrough', end: true },
  { to: '/review', label: 'Review queue' },
  { to: '/rules', label: 'Rules' },
  { to: '/eval', label: 'Eval' },
  { to: '/audit', label: 'Audit log' },
];

const SITE_URL = 'https://grounded-review.ssc-i.com';
const GITHUB_URL = 'https://github.com/rm2013/grounded-review';
const CASE_NOTE_URL = `${GITHUB_URL}/blob/main/docs/case-note.md`;

const ROUTE_META = {
  '/': {
    title: 'Walkthrough · grounded-review',
    description:
      'What happens when a financial review is missing a source? Side-by-side synthetic walkthrough of deterministic evidence routing.',
  },
  '/review': {
    title: 'Review queue · grounded-review',
    description:
      'Synthetic review queue: inspect flagged fields, evidence gaps and source spans, then choose an explicit decision or preview a client-side visitor sandbox decision.',
  },
  '/rules': {
    title: 'Rules · grounded-review',
    description:
      'Promoted and rejected deterministic rules, R6 footnote validator, determinism share and held-out gate evidence.',
  },
  '/eval': {
    title: 'Evaluation · grounded-review',
    description:
      'Held-out benchmark evaluation: field P/R/F1, routing confusion matrix, review rate, silent errors, format drift and PR curve.',
  },
  '/audit': {
    title: 'Audit log · grounded-review',
    description:
      'Append-only synthetic audit log of routing events, auto-accept decisions and reviewer decisions.',
  },
  '/about': {
    title: 'About · grounded-review',
    description:
      'About grounded-review: a synthetic demo of deterministic evidence routing, guarded rule promotion and public read-only evaluation.',
  },
};

function setMeta(attribute, key, content) {
  let element = document.head.querySelector(`meta[${attribute}="${key}"]`);
  if (!element) {
    element = document.createElement('meta');
    element.setAttribute(attribute, key);
    document.head.appendChild(element);
  }
  element.setAttribute('content', content);
}

function updateDocumentMeta(pathname) {
  const meta = ROUTE_META[pathname] || ROUTE_META['/'];
  const canonicalUrl = `${SITE_URL}${pathname === '/' ? '/' : pathname}`;
  document.title = meta.title;
  setMeta('name', 'description', meta.description);
  setMeta('property', 'og:title', meta.title);
  setMeta('property', 'og:description', meta.description);
  setMeta('property', 'og:url', canonicalUrl);
  setMeta('name', 'twitter:title', meta.title);
  setMeta('name', 'twitter:description', meta.description);
  let canonical = document.head.querySelector('link[rel="canonical"]');
  if (!canonical) {
    canonical = document.createElement('link');
    canonical.setAttribute('rel', 'canonical');
    document.head.appendChild(canonical);
  }
  canonical.setAttribute('href', canonicalUrl);
}

export default function App() {
  const location = useLocation();
  useEffect(() => {
    updateDocumentMeta(location.pathname);
  }, [location.pathname]);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="header-top">
          <div className="brand">
            <div className="brand-mark" aria-hidden="true">GR</div>
            <div>
              <div className="brand-name">grounded-review</div>
              <div className="brand-sub">Evidence routing and a guarded learning loop for credit-agreement extraction</div>
            </div>
          </div>
          <div className="header-actions">
            <div className="synthetic-banner" aria-label="Synthetic demo notice">
              <strong>SYNTHETIC DEMO - NOT REAL DATA</strong>
            </div>
            <div className="header-links" aria-label="Project links">
              <a href={GITHUB_URL} target="_blank" rel="noreferrer">GitHub</a>
              <a href={CASE_NOTE_URL} target="_blank" rel="noreferrer">Case note</a>
              <Link to="/about">About</Link>
              <a href="https://ssc-i.com/" target="_blank" rel="noreferrer">SSC-i</a>
            </div>
          </div>
        </div>
        <nav className="main-nav" aria-label="Main navigation">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `nav-link ${isActive ? 'nav-link-active' : ''}`}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="app-main">
        <Routes>
          <Route path="/" element={<WalkthroughPage />} />
          <Route path="/review" element={<ReviewQueuePage />} />
          <Route path="/rules" element={<RulesPage />} />
          <Route path="/eval" element={<EvalPage />} />
          <Route path="/audit" element={<AuditLogPage />} />
          <Route path="/about" element={<AboutPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <footer className="app-footer">
        <strong>SYNTHETIC DEMO - NOT REAL DATA.</strong> Deterministic rules route records; the optional LLM
        never self-approves. All accuracy, precision, recall and F1 numbers are synthetic demo results
        computed on this repository’s synthetic held-out golden set.
      </footer>
    </div>
  );
}
