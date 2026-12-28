import React from 'react';
import { Navigate, NavLink, Route, Routes } from 'react-router-dom';
import WalkthroughPage from './pages/WalkthroughPage.jsx';
import ReviewQueuePage from './pages/ReviewQueuePage.jsx';
import RulesPage from './pages/RulesPage.jsx';
import EvalPage from './pages/EvalPage.jsx';
import AuditLogPage from './pages/AuditLogPage.jsx';

const NAV = [
  { to: '/', label: 'Walkthrough', end: true },
  { to: '/review', label: 'Review queue' },
  { to: '/rules', label: 'Rules' },
  { to: '/eval', label: 'Eval' },
  { to: '/audit', label: 'Audit log' },
];

export default function App() {
  return (
    <div className="app-shell">
      <div className="synthetic-banner" role="banner">
        <strong>SYNTHETIC DEMO - NOT REAL DATA</strong>
        <span>
          Fictional companies, generated credit-agreement excerpts and synthetic demo results only.
        </span>
      </div>
      <header className="app-header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">MS</div>
          <div>
            <div className="brand-name">missing-source-demo</div>
            <div className="brand-sub">Evidence routing and a guarded learning loop for credit-agreement extraction</div>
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
