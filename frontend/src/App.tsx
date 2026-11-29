import { useEffect, useState } from 'react';
import { ApiStatus } from './components/ApiStatus';
import { BrandMark } from './components/Icon';
import { AnalysisReportView } from './views/AnalysisReportView';
import { ApprovalQueueView } from './views/ApprovalQueueView';
import { EvidenceLedgerView } from './views/EvidenceLedgerView';
import { RunMetricsView } from './views/RunMetricsView';

type ViewName = 'evidence' | 'analysis' | 'approvals' | 'runs';

/**
 * Page-level navigation for the Phase-3 dashboard uses plain links + hash
 * routing — never an ARIA tablist, which the ARIA authoring practices
 * restrict to in-page content switching.
 */
function resolveView(hash: string): ViewName {
  if (hash.startsWith('#/analysis')) return 'analysis';
  if (hash.startsWith('#/approvals')) return 'approvals';
  if (hash.startsWith('#/runs')) return 'runs';
  return 'evidence';
}

function View({ name }: { name: ViewName }) {
  switch (name) {
    case 'analysis':
      return <AnalysisReportView />;
    case 'approvals':
      return <ApprovalQueueView />;
    case 'runs':
      return <RunMetricsView />;
    case 'evidence':
      return <EvidenceLedgerView />;
  }
}

export default function App() {
  const [view, setView] = useState<ViewName>(() => resolveView(window.location.hash));

  useEffect(() => {
    const onHashChange = () => setView(resolveView(window.location.hash));
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="site-header">
        <div className="container header-inner">
          <a className="brand" href="#/evidence" aria-label="ProofPath — Evidence Ledger">
            <BrandMark size={32} />
            <span className="brand-text">
              ProofPath
              <small>evidence → opportunity</small>
            </span>
          </a>
          <nav aria-label="Dashboard views">
            <ul className="nav-list">
              <li>
                <a href="#/evidence" aria-current={view === 'evidence' ? 'page' : undefined}>
                  Evidence Ledger
                </a>
              </li>
              <li>
                <a href="#/analysis" aria-current={view === 'analysis' ? 'page' : undefined}>
                  Analysis Report
                </a>
              </li>
              <li>
                <a href="#/approvals" aria-current={view === 'approvals' ? 'page' : undefined}>
                  Approval Queue
                </a>
              </li>
              <li>
                <a href="#/runs" aria-current={view === 'runs' ? 'page' : undefined}>
                  Run Metrics
                </a>
              </li>
            </ul>
          </nav>
          <ApiStatus />
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        <View name={view} />
      </main>
      <footer className="site-footer">
        <div className="container footer-inner">
          <span>Local dashboard · talks to your local ProofPath API only</span>
          <span className="footer-invariant">
            Every supported claim cites your evidence · no action runs without approval
          </span>
        </div>
      </footer>
    </>
  );
}
