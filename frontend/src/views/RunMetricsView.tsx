import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { api, describeError } from '../lib/api';
import { formatLatencyMs, formatTokens, formatUsd, summarizeRuns } from '../lib/metrics';
import { RUN_STATUS_LABEL, formatDateTime, shortId } from '../lib/report';
import type { AnalysisRunMetrics } from '../types';
import { ExternalLinkIcon, RefreshIcon, SprintIcon } from '../components/Icon';

function TraceCell({ run }: { run: AnalysisRunMetrics }) {
  if (run.trace_url) {
    return (
      <a className="canonical-link" href={run.trace_url} target="_blank" rel="noopener noreferrer">
        View trace
        <ExternalLinkIcon size={12} />
        <span className="visually-hidden"> (opens in a new tab)</span>
      </a>
    );
  }
  if (run.trace_id) {
    return (
      <span className="trace-plain">
        <code title={run.trace_id}>{shortId(run.trace_id, 12)}</code>
        <span className="field-hint-inline">
          {' '}
          tracing off — set <code>OBSERVABILITY_BACKEND=langfuse</code>
        </span>
      </span>
    );
  }
  return <span className="draft-empty-value">—</span>;
}

/**
 * 3.1.2b — Run history. One row per analysis run with status, latency, tokens,
 * estimated cost, and a deep link to the persisted Langfuse/OTel trace.
 */
export function RunMetricsView() {
  const uid = useId();
  const captionId = `${uid}-caption`;
  const [runs, setRuns] = useState<AnalysisRunMetrics[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestSeq = useRef(0);

  const load = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const rows = await api.listAnalysisRuns({ limit: 50 });
      if (seq === requestSeq.current) setRuns(rows);
    } catch (loadError) {
      if (seq === requestSeq.current) {
        setError(describeError(loadError));
        setRuns((previous) => previous ?? []);
      }
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const totals = useMemo(() => summarizeRuns(runs ?? []), [runs]);

  return (
    <div className="container page">
      <div className="page-intro">
        <h1>Run Metrics</h1>
        <p>
          Every analysis run with its status, latency, token usage, estimated cost, and a direct
          link to the Langfuse trace. Metrics are persisted even when tracing is switched off.
        </p>
      </div>

      <section className="card" aria-labelledby={`${uid}-heading`} aria-busy={loading}>
        <header className="card-header">
          <span className="card-icon" aria-hidden="true">
            <SprintIcon size={20} />
          </span>
          <div>
            <h2 id={`${uid}-heading`}>
              Run history{' '}
              {runs !== null && <span className="count-pill">{runs.length}</span>}
            </h2>
            <p className="card-subtitle">
              Newest first. Costs are estimates from recorded token usage; trace links appear only
              when Langfuse is the active observability backend.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-icon queue-refresh"
            onClick={() => void load()}
            aria-label="Refresh run history"
            disabled={loading}
          >
            <RefreshIcon size={16} />
          </button>
        </header>

        {runs !== null && runs.length > 0 && (
          <dl className="metric-strip" aria-label="Run totals for the rows shown">
            <div>
              <dt>Runs</dt>
              <dd>{totals.runs}</dd>
            </div>
            <div>
              <dt>Completed</dt>
              <dd>{totals.completed}</dd>
            </div>
            <div>
              <dt>Awaiting approval</dt>
              <dd>{totals.awaitingApproval}</dd>
            </div>
            <div>
              <dt>Failed</dt>
              <dd>{totals.failed}</dd>
            </div>
            <div>
              <dt>Tokens</dt>
              <dd>{formatTokens(totals.totalTokens)}</dd>
            </div>
            <div>
              <dt>Est. cost</dt>
              <dd>{formatUsd(totals.totalCostUsd)}</dd>
            </div>
          </dl>
        )}

        {error !== null && (
          <div className="panel-message panel-message--error" role="alert">
            <p>{error}</p>
            <button type="button" className="btn btn-ghost" onClick={() => void load()}>
              Try again
            </button>
          </div>
        )}

        {loading && runs === null ? (
          <p className="panel-message" role="status">
            <span className="spinner" aria-hidden="true" /> Loading run history…
          </p>
        ) : runs !== null && runs.length === 0 && error === null ? (
          <div className="panel-message panel-message--empty">
            <p className="empty-title">No analysis runs yet</p>
            <p>
              Run an analysis from the Analysis Report view. Each run lands here with its latency,
              token use, estimated cost, and trace link.
            </p>
            <p>
              <a className="canonical-link" href="#/analysis">
                Open the Analysis Report
              </a>
            </p>
          </div>
        ) : (
          <>
            <div
              className="table-wrapper"
              role="region"
              aria-labelledby={captionId}
              aria-busy={loading}
              tabIndex={0}
            >
              <table className="evidence-table run-metrics-table">
                <caption id={captionId} className="visually-hidden">
                  Analysis run history, newest first, with status, latency, tokens, estimated cost,
                  and trace links
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Run</th>
                    <th scope="col">Opportunity</th>
                    <th scope="col">Status</th>
                    <th scope="col" className="numeric">
                      Latency
                    </th>
                    <th scope="col" className="numeric">
                      Tokens
                    </th>
                    <th scope="col" className="numeric">
                      Est. cost
                    </th>
                    <th scope="col">Trace</th>
                  </tr>
                </thead>
                <tbody>
                  {(runs ?? []).map((run) => (
                    <tr key={run.analysis_run_id}>
                      <th scope="row">
                        <span className="artifact-title">
                          <code>{shortId(run.analysis_run_id)}</code>
                        </span>
                        <span className="run-list-date">{formatDateTime(run.created_at)}</span>
                      </th>
                      <td data-label="Opportunity">
                        <span className="artifact-title">{run.role_title}</span>
                        <span className="run-company">{run.company}</span>
                      </td>
                      <td data-label="Status">
                        <span className={`status-pill status-pill--${run.status}`}>
                          {RUN_STATUS_LABEL[run.status]}
                        </span>
                      </td>
                      <td data-label="Latency" className="numeric">
                        {formatLatencyMs(run.latency_ms)}
                      </td>
                      <td data-label="Tokens" className="numeric">
                        {formatTokens(run.total_tokens)}
                      </td>
                      <td data-label="Est. cost" className="numeric">
                        {formatUsd(run.estimated_cost_usd)}
                      </td>
                      <td data-label="Trace">
                        <TraceCell run={run} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="table-meta">
              Showing the latest {runs?.length ?? 0} run{(runs?.length ?? 0) === 1 ? '' : 's'}.
              Trace links open the observability backend in a new tab.
            </p>
          </>
        )}
      </section>
    </div>
  );
}
