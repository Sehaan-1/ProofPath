import {
  CATEGORY_LABEL,
  PRIORITY_LABEL,
  isHttpUrl,
  shortId,
  verdictEntity,
  verdictRequirementText,
} from '../lib/report';
import type { EnrichedVerdict } from '../lib/report';
import type { EvidenceSnippet } from '../types';
import { CopyButton } from './CopyButton';
import { AlertTriangleIcon, ExternalLinkIcon } from './Icon';

interface VerdictCardProps {
  verdict: EnrichedVerdict;
  /** null while the citation batch request is in flight. */
  chunks: Map<string, EvidenceSnippet> | null;
  chunksError: string | null;
  /** Registers this card's <details> for the report-level expand/collapse-all. */
  registerCitation: (key: string, element: HTMLDetailsElement | null) => void;
  onCitationToggle: () => void;
}

function CitationSource({ chunk }: { chunk: EvidenceSnippet }) {
  const title = chunk.source_title ?? 'Evidence source';
  if (isHttpUrl(chunk.canonical_uri)) {
    return (
      <a className="canonical-link" href={chunk.canonical_uri} target="_blank" rel="noopener noreferrer">
        <span className="canonical-text">{chunk.canonical_uri}</span>
        <ExternalLinkIcon size={12} />
        <span className="visually-hidden"> (opens in a new tab)</span>
      </a>
    );
  }
  return (
    <span className="canonical-plain">
      <span className="citation-source-title">{title}</span>
      <code className="canonical-text">{chunk.canonical_uri}</code>
    </span>
  );
}

export function VerdictCard({
  verdict,
  chunks,
  chunksError,
  registerCitation,
  onCitationToggle,
}: VerdictCardProps) {
  const entity = verdictEntity(verdict);
  const requirementText = verdictRequirementText(verdict);
  const category = verdict.requirement?.category;
  const priority = verdict.requirement?.priority;
  const citedCount = verdict.cited_chunk_ids.length;
  const isUnsupported = verdict.verdict === 'unsupported';

  return (
    <li className="verdict-card">
      <div className="verdict-card-head">
        <div className="verdict-entity-row">
          <span className="verdict-entity">{entity}</span>
          {category && <span className="chip chip--category">{CATEGORY_LABEL[category]}</span>}
          {priority && (
            <span className={`chip chip--${priority}`}>{PRIORITY_LABEL[priority]}</span>
          )}
          {verdict.policy_downgraded && (
            <span
              className="chip chip--downgrade"
              title="The Evidence Ledger validator rewrote this verdict to Unsupported — it had no verifier-accepted citation."
            >
              <AlertTriangleIcon size={12} /> Ledger policy · downgraded
            </span>
          )}
        </div>
        {requirementText && requirementText !== entity && (
          <p className="verdict-requirement">{requirementText}</p>
        )}
      </div>

      <p className="verdict-summary">{verdict.claim_summary}</p>

      {verdict.gap_notes && (
        <p className="verdict-gap-notes">
          <span className="verdict-gap-label">What&rsquo;s missing: </span>
          {verdict.gap_notes}
        </p>
      )}

      {citedCount === 0 ? (
        isUnsupported && (
          <p className="verdict-no-citations">
            No evidence chunk supports this requirement — flagged as a gap.
          </p>
        )
      ) : (
        <details
          className="citations"
          ref={(element) => registerCitation(verdict.requirement_id, element)}
          onToggle={onCitationToggle}
        >
          <summary>
            <span className="citations-label">
              {citedCount} citation{citedCount === 1 ? '' : 's'}
            </span>
          </summary>
          <div className="citations-body">
            {chunksError !== null && (
              <p className="panel-message panel-message--error" role="alert">
                Citations could not be loaded: {chunksError}
              </p>
            )}
            {chunks === null && chunksError === null && (
              <p className="panel-message" role="status">
                Loading citations…
              </p>
            )}
            {chunks !== null && (
              <ol className="citation-list">
                {verdict.cited_chunk_ids.map((chunkId) => {
                  const chunk = chunks.get(chunkId);
                  if (!chunk) {
                    return (
                      <li key={chunkId} className="citation citation--missing">
                        <AlertTriangleIcon size={14} />
                        <span>
                          Cited chunk <code>{shortId(chunkId, 8)}</code> is no longer present in the
                          ledger (deleted or re-ingested).
                        </span>
                      </li>
                    );
                  }
                  return (
                    <li key={chunkId} className="citation">
                      <div className="citation-meta">
                        {chunk.section_label && (
                          <span className="chip chip--section">{chunk.section_label}</span>
                        )}
                        <strong className="citation-source-title">
                          {chunk.source_title ?? 'Evidence source'}
                        </strong>
                        <span className="citation-meta-dim">
                          chunk #{chunk.chunk_index ?? '—'}
                          {chunk.token_count !== null ? ` · ${chunk.token_count} tokens` : ''}
                        </span>
                      </div>
                      <div
                        className="citation-body"
                        tabIndex={0}
                        aria-label={`Evidence chunk from ${chunk.source_title ?? 'evidence source'}`}
                      >
                        <p>{chunk.content}</p>
                      </div>
                      <div className="citation-footer">
                        <CitationSource chunk={chunk} />
                        <span className="citation-id">
                          <code title={chunk.chunk_id}>chunk {shortId(chunk.chunk_id)}</code>
                          <CopyButton value={chunk.chunk_id} label="Copy chunk ID" />
                        </span>
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </div>
        </details>
      )}
    </li>
  );
}
