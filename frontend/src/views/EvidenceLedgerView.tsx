import { useState } from 'react';
import { EvidenceSourcesPanel } from '../components/EvidenceSourcesPanel';
import { IngestPanel } from '../components/IngestPanel';

/**
 * 3.1.1a — Evidence Ledger: ingest local resume/notes and GitHub repos,
 * then browse the indexed ledger with chunk counts and canonical links.
 */
export function EvidenceLedgerView() {
  const [refreshKey, setRefreshKey] = useState(0);

  return (
    <div className="container page">
      <div className="page-intro">
        <h1>Evidence Ledger</h1>
        <p>
          Everything the agent can claim about you lives here. Ingest your résumé, working notes,
          or a GitHub repository — each source is hashed, chunked, and indexed for citation.
        </p>
      </div>
      <div className="ledger-grid">
        <IngestPanel onIngested={() => setRefreshKey((key) => key + 1)} />
        <EvidenceSourcesPanel refreshKey={refreshKey} />
      </div>
    </div>
  );
}
