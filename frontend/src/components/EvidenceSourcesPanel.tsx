import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { api, describeError } from '../lib/api';
import { formatDateTime, isHttpUrl, shortSha, SOURCE_TYPE_LABEL } from '../lib/report';
import type { EvidenceSource, EvidenceSourceType } from '../types';
import { CopyButton } from './CopyButton';
import { ExternalLinkIcon, RefreshIcon } from './Icon';

type TypeFilter = EvidenceSourceType | 'all';

interface EvidenceSourcesPanelProps {
  /** Bump to refetch (e.g. after a successful ingest). */
  refreshKey: number;
}

const TYPE_FILTER_OPTIONS: { value: TypeFilter; label: string }[] = [
  { value: 'all', label: 'All types' },
  { value: 'resume', label: 'Résumés' },
  { value: 'readme', label: 'READMEs' },
  { value: 'github_repo', label: 'GitHub repos' },
  { value: 'certificate', label: 'Certificates' },
  { value: 'experience_note', label: 'Notes' },
];

/** Canonical URI rendered as an external link when it is http(s), else mono + copy. */
function CanonicalLocator({ uri }: { uri: string }) {
  if (isHttpUrl(uri)) {
    return (
      <a className="canonical-link" href={uri} target="_blank" rel="noopener noreferrer">
        <span className="canonical-text">{uri}</span>
        <ExternalLinkIcon size={12} />
        <span className="visually-hidden"> (opens in a new tab)</span>
      </a>
    );
  }
  return (
    <span className="canonical-plain">
      <code className="canonical-text">{uri}</code>
      <CopyButton value={uri} label="Copy canonical URI" />
    </span>
  );
}

/**
 * 3.1.1a — Indexed evidence list. Shows chunk counts and canonical links;
 * filterable client-side. Data comes from `GET /api/v1/evidence/sources`.
 */
export function EvidenceSourcesPanel({ refreshKey }: EvidenceSourcesPanelProps) {
  const uid = useId();
  const captionId = `${uid}-caption`;
  const [sources, setSources] = useState<EvidenceSource[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');

  const requestSeq = useRef(0);
  const load = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const items = await api.listEvidenceSources({ limit: 50 });
      if (seq === requestSeq.current) setSources(items);
    } catch (loadError) {
      if (seq === requestSeq.current) {
        setError(describeError(loadError));
        setSources((previous) => previous ?? []);
      }
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const filtered = useMemo(() => {
    const list = sources ?? [];
    const needle = query.trim().toLowerCase();
    return list.filter((source) => {
      if (typeFilter !== 'all' && source.source_type !== typeFilter) return false;
      if (!needle) return true;
      return (
        source.title.toLowerCase().includes(needle) ||
        source.canonical_uri.toLowerCase().includes(needle)
      );
    });
  }, [sources, query, typeFilter]);

  const totalChunks = useMemo(
    () => filtered.reduce((sum, source) => sum + source.chunk_count, 0),
    [filtered],
  );

  return (
    <section className="card evidence-panel" aria-labelledby={`${uid}-title`}>
      <header className="card-header">
        <div>
          <h2 id={`${uid}-title`}>
            Indexed evidence{' '}
            {sources !== null && <span className="count-pill">{sources.length}</span>}
          </h2>
          <p className="card-subtitle">
            Newest first. Chunk counts come from <code>evidence_chunks</code>; the canonical URI is
            what citations in your analysis report link back to.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-icon"
          onClick={() => void load()}
          aria-label="Refresh evidence list"
        >
          <RefreshIcon size={16} />
        </button>
      </header>

      <search className="list-toolbar">
        <form method="GET" action="#/evidence" onSubmit={(event) => event.preventDefault()}>
          <label className="visually-hidden" htmlFor={`${uid}-filter`}>
            Filter evidence by title or URI
          </label>
          <input
            id={`${uid}-filter`}
            name="filter"
            type="search"
            inputMode="search"
            autoComplete="off"
            enterKeyHint="search"
            placeholder="Filter by title or URI…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </form>
        <label className="visually-hidden" htmlFor={`${uid}-type`}>
          Filter by evidence type
        </label>
        <select
          id={`${uid}-type`}
          name="source_type"
          value={typeFilter}
          onChange={(event) => setTypeFilter(event.target.value as TypeFilter)}
        >
          {TYPE_FILTER_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </search>

      {error !== null && (
        <div className="panel-message panel-message--error" role="alert">
          <p>{error}</p>
          <button type="button" className="btn btn-ghost" onClick={() => void load()}>
            Try again
          </button>
        </div>
      )}

      {loading && sources === null ? (
        <p className="panel-message" role="status">
          Loading evidence…
        </p>
      ) : filtered.length === 0 && error === null ? (
        <div className="panel-message panel-message--empty">
          {sources !== null && sources.length === 0 ? (
            <>
              <p className="empty-title">No evidence indexed yet</p>
              <p>
                Ingest your résumé or a GitHub repository on the left — sources appear here with
                their chunk counts and provenance URIs.
              </p>
            </>
          ) : (
            <>
              <p className="empty-title">Nothing matches “{query.trim()}”</p>
              <p>Clear the filter, or switch the type dropdown back to “All types”.</p>
            </>
          )}
        </div>
      ) : (
        <>
          <div
            className="table-wrapper"
            role="region"
            aria-labelledby={captionId}
            tabIndex={0}
          >
            <table className="evidence-table">
              <caption id={captionId} className="visually-hidden">
                Indexed evidence sources, newest first, with chunk counts and canonical links
              </caption>
              <thead>
                <tr>
                  <th scope="col">Artifact</th>
                  <th scope="col">Type</th>
                  <th scope="col" className="numeric">
                    Chunks
                  </th>
                  <th scope="col">Ingested</th>
                  <th scope="col">SHA-256</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((source) => (
                  <tr key={source.id}>
                    <th scope="row">
                      <span className="artifact-title">{source.title}</span>
                      <CanonicalLocator uri={source.canonical_uri} />
                    </th>
                    <td data-label="Type">
                      <span className={`type-badge type-badge--${source.source_type}`}>
                        {SOURCE_TYPE_LABEL[source.source_type]}
                      </span>
                    </td>
                    <td data-label="Chunks" className="numeric">
                      {source.chunk_count}
                    </td>
                    <td data-label="Ingested">{formatDateTime(source.ingested_at)}</td>
                    <td data-label="SHA-256">
                      <code title={source.content_sha256}>{shortSha(source.content_sha256)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="table-meta" aria-live="polite">
            {filtered.length} source{filtered.length === 1 ? '' : 's'} · {totalChunks} chunk
            {totalChunks === 1 ? '' : 's'}
            {sources !== null && filtered.length !== sources.length
              ? ` (filtered from ${sources.length})`
              : ''}
          </p>
        </>
      )}
    </section>
  );
}
