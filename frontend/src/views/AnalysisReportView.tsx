import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { ApiProblemError, api, describeError, delay } from '../lib/api';
import {
  CATEGORY_LABEL,
  PRIORITY_LABEL,
  collectCitedChunkIds,
  enrichVerdicts,
  formatDateTime,
  groupVerdicts,
  isHttpUrl,
  pendingDraftCount,
  policyDowngradeCount,
  shortId,
  RUN_STATUS_LABEL,
} from '../lib/report';
import type { EnrichedVerdict, VerdictGroups } from '../lib/report';
import type {
  AnalysisReport,
  AnalysisRunSummary,
  EvidenceSnippet,
  OpportunityDetail,
  OpportunitySummary,
  RequirementRecord,
} from '../types';
import { SprintCard } from '../components/SprintCard';
import { VerdictCard } from '../components/VerdictCard';
import {
  AlertTriangleIcon,
  CheckIcon,
  ClipboardListIcon,
  ExternalLinkIcon,
  GapIcon,
  PartialIcon,
} from '../components/Icon';

const JOB_POLL_INTERVAL_MS = 2_000;
const JOB_POLL_TIMEOUT_MS = 6 * 60_000;

const GROUP_META = [
  { key: 'supported', title: 'Supported', icon: CheckIcon, className: 'verdict-group--supported' },
  { key: 'partial', title: 'Partial', icon: PartialIcon, className: 'verdict-group--partial' },
  { key: 'unsupported', title: 'Unsupported (Gap)', icon: GapIcon, className: 'verdict-group--unsupported' },
] as const;

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function StatusPill({ status }: { status: AnalysisReport['status'] }) {
  return <span className={`status-pill status-pill--${status}`}>{RUN_STATUS_LABEL[status]}</span>;
}

function RequirementChips({ requirements }: { requirements: RequirementRecord[] }) {
  const mustHave = requirements.filter((item) => item.priority === 'must_have');
  const niceToHave = requirements.filter((item) => item.priority === 'nice_to_have');
  const renderGroup = (label: string, items: RequirementRecord[]) =>
    items.length === 0 ? null : (
      <div className="requirement-chip-group">
        <h4>
          {label} <span className="count-pill">{items.length}</span>
        </h4>
        <ul className="chip-row" aria-label={label}>
          {items.map((item) => (
            <li
              key={item.id}
              className="chip chip--requirement"
              title={`${CATEGORY_LABEL[item.category]} · ${PRIORITY_LABEL[item.priority]}`}
            >
              {item.entity}
            </li>
          ))}
        </ul>
      </div>
    );
  return (
    <div className="requirement-chips">
      {renderGroup('Must-have', mustHave)}
      {renderGroup('Nice-to-have', niceToHave)}
    </div>
  );
}

/**
 * 3.1.1b — Opportunity analysis screen. Requirements render grouped into
 * Supported / Partial / Unsupported (Gap) with expandable source citations
 * (a native <details> accordion) and the recommended contribution sprint.
 */
export function AnalysisReportView() {
  // --- opportunities -------------------------------------------------------
  const [opportunities, setOpportunities] = useState<OpportunitySummary[] | null>(null);
  const [opportunitiesError, setOpportunitiesError] = useState<string | null>(null);
  const [opportunitiesLoading, setOpportunitiesLoading] = useState(true);
  const [selectedId, setSelectedId] = useState('');

  const [detail, setDetail] = useState<OpportunityDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [runs, setRuns] = useState<AnalysisRunSummary[]>([]);

  // --- new opportunity form -------------------------------------------------
  const newOpportunityRef = useRef<HTMLDetailsElement | null>(null);
  const [newRawText, setNewRawText] = useState('');
  const [newSourceUrl, setNewSourceUrl] = useState('');
  const [newCompany, setNewCompany] = useState('');
  const [newRoleTitle, setNewRoleTitle] = useState('');
  const [newOpportunityBusy, setNewOpportunityBusy] = useState(false);
  const [newOpportunityError, setNewOpportunityError] = useState<string | null>(null);
  const [newOpportunityNote, setNewOpportunityNote] = useState<string | null>(null);

  // --- analysis run + report -------------------------------------------------
  const [backgroundRun, setBackgroundRun] = useState(false);
  const [runBusy, setRunBusy] = useState(false);
  const [jobNote, setJobNote] = useState<string | null>(null);
  const [report, setReport] = useState<AnalysisReport | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState<{ message: string; status?: number } | null>(
    null,
  );
  const [runIdDraft, setRunIdDraft] = useState('');

  // --- citation chunks ---------------------------------------------------------
  const [chunkMap, setChunkMap] = useState<Map<string, EvidenceSnippet> | null>(null);
  const [chunksError, setChunksError] = useState<string | null>(null);

  // --- citation expand/collapse-all -------------------------------------------
  const citationElements = useRef(new Map<string, HTMLDetailsElement>());
  const [allCitationsOpen, setAllCitationsOpen] = useState(false);

  const syncExpandAllState = useCallback(() => {
    const elements = [...citationElements.current.values()];
    setAllCitationsOpen(elements.length > 0 && elements.every((element) => element.open));
  }, []);

  const registerCitation = useCallback(
    (key: string, element: HTMLDetailsElement | null) => {
      if (element) {
        citationElements.current.set(key, element);
      } else {
        citationElements.current.delete(key);
      }
      syncExpandAllState();
    },
    [syncExpandAllState],
  );

  const toggleAllCitations = useCallback(() => {
    const next = !allCitationsOpen;
    citationElements.current.forEach((element) => {
      element.open = next;
    });
    setAllCitationsOpen(next);
  }, [allCitationsOpen]);

  // --- loaders -----------------------------------------------------------------
  const loadOpportunities = useCallback(async (preferredId?: string) => {
    setOpportunitiesLoading(true);
    setOpportunitiesError(null);
    try {
      const items = await api.listOpportunities();
      setOpportunities(items);
      if (preferredId !== undefined) {
        setSelectedId(preferredId);
      }
    } catch (error) {
      setOpportunitiesError(describeError(error));
      setOpportunities((previous) => previous ?? []);
    } finally {
      setOpportunitiesLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOpportunities();
  }, [loadOpportunities]);

  // Fetch requirement detail + run summaries whenever the selection changes.
  useEffect(() => {
    citationElements.current.clear();
    setAllCitationsOpen(false);
    if (!selectedId) {
      setDetail(null);
      setDetailError(null);
      setRuns([]);
      return;
    }
    let cancelled = false;
    const pending = (async () => {
      setDetailLoading(true);
      setDetailError(null);
      try {
        const [opportunity, opportunityRuns] = await Promise.all([
          api.getOpportunity(selectedId),
          api.listOpportunityAnalyses(selectedId).catch(() => [] as AnalysisRunSummary[]),
        ]);
        if (cancelled) return;
        setDetail(opportunity);
        setRuns(opportunityRuns);
      } catch (error) {
        if (!cancelled) {
          setDetail(null);
          setDetailError(describeError(error));
          setRuns([]);
        }
      } finally {
        if (!cancelled) setDetailLoading(false);
      }
    })();
    void pending;
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const refreshRuns = useCallback(async (opportunityId: string) => {
    try {
      setRuns(await api.listOpportunityAnalyses(opportunityId));
    } catch {
      // The runs list is a convenience; keep the report the user is looking at.
    }
  }, []);

  const loadReport = useCallback(async (runId: string) => {
    setReportLoading(true);
    setReportError(null);
    try {
      setReport(await api.getAnalysis(runId));
    } catch (error) {
      setReport(null);
      setReportError({
        message: describeError(error),
        ...(error instanceof ApiProblemError ? { status: error.status } : {}),
      });
    } finally {
      setReportLoading(false);
    }
  }, []);

  // Fetch the cited chunks in one batched request per report.
  useEffect(() => {
    setChunkMap(null);
    setChunksError(null);
    if (!report) return;
    const ids = collectCitedChunkIds(report);
    if (ids.length === 0) {
      setChunkMap(new Map());
      return;
    }
    let cancelled = false;
    api
      .fetchCitedChunks(ids)
      .then((chunks) => {
        if (!cancelled) {
          setChunkMap(new Map(chunks.map((chunk) => [chunk.chunk_id, chunk])));
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setChunksError(describeError(error));
          setChunkMap(new Map());
        }
      });
    return () => {
      cancelled = true;
    };
  }, [report]);

  // --- handlers -----------------------------------------------------------------
  const pollJobUntilDone = useCallback(async (jobId: string): Promise<string | null> => {
    const deadline = Date.now() + JOB_POLL_TIMEOUT_MS;
    for (;;) {
      await delay(JOB_POLL_INTERVAL_MS);
      const job = await api.getJob(jobId);
      setJobNote(
        `Job ${shortId(job.id)} — ${job.status}` +
          (job.attempt > 0 ? ` · attempt ${job.attempt}/${job.max_attempts}` : ''),
      );
      if (job.status === 'succeeded') {
        const runId = job.result?.['analysis_run_id'];
        return typeof runId === 'string' ? runId : null;
      }
      if (job.status === 'failed' || job.status === 'dead_letter') {
        throw new Error(job.last_error ?? 'The analysis job failed.');
      }
      if (Date.now() > deadline) {
        throw new Error('Timed out waiting for the job. Is the worker running (`make worker`)?');
      }
    }
  }, []);

  const handleRunAnalysis = useCallback(async () => {
    if (!selectedId) return;
    setRunBusy(true);
    setReportError(null);
    setJobNote(null);
    try {
      if (backgroundRun) {
        const accepted = await api.runAnalysisInBackground(selectedId);
        setJobNote(`Queued as job ${shortId(accepted.job_id)} — waiting for the worker…`);
        const runId = await pollJobUntilDone(accepted.job_id);
        if (runId) {
          setReport(await api.getAnalysis(runId));
        } else {
          setReportError({ message: 'The job finished but did not report a run id.' });
        }
      } else {
        setReport(await api.runAnalysis(selectedId));
      }
      await refreshRuns(selectedId);
    } catch (error) {
      setReportError({
        message: describeError(error),
        ...(error instanceof ApiProblemError ? { status: error.status } : {}),
      });
    } finally {
      setRunBusy(false);
      setJobNote(null);
    }
  }, [backgroundRun, pollJobUntilDone, refreshRuns, selectedId]);

  const handleOpenByRunId = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const runId = runIdDraft.trim();
      if (!UUID_PATTERN.test(runId)) {
        setReportError({ message: 'A run id looks like 3f6b1c2a-…-…-…-… (UUID).' });
        return;
      }
      await loadReport(runId);
    },
    [loadReport, runIdDraft],
  );

  const handleCreateOpportunity = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const rawText = newRawText.trim();
      const sourceUrl = newSourceUrl.trim();
      if (!rawText && !sourceUrl) {
        setNewOpportunityError('Paste the job description text or provide a posting URL.');
        return;
      }
      setNewOpportunityBusy(true);
      setNewOpportunityError(null);
      setNewOpportunityNote(null);
      try {
        const created = await api.createOpportunity({
          ...(rawText ? { raw_text: rawText } : {}),
          ...(sourceUrl ? { source_url: sourceUrl } : {}),
          ...(newCompany.trim() ? { company: newCompany.trim() } : {}),
          ...(newRoleTitle.trim() ? { role_title: newRoleTitle.trim() } : {}),
        });
        setNewOpportunityNote(
          `Extracted ${created.requirements.length} requirement${
            created.requirements.length === 1 ? '' : 's'
          } from ${created.company} — ${created.role_title}.`,
        );
        setNewRawText('');
        setNewSourceUrl('');
        setNewCompany('');
        setNewRoleTitle('');
        if (newOpportunityRef.current) newOpportunityRef.current.open = false;
        await loadOpportunities(created.id);
      } catch (error) {
        setNewOpportunityError(describeError(error));
      } finally {
        setNewOpportunityBusy(false);
      }
    },
    [loadOpportunities, newCompany, newRawText, newRoleTitle, newSourceUrl],
  );

  const jumpToGroup = useCallback((key: string) => {
    const heading = document.getElementById(`verdict-group-${key}`);
    if (!heading) return;
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    heading.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    heading.focus({ preventScroll: true });
  }, []);

  // --- derived report view-model --------------------------------------------------
  const enriched = useMemo(() => (report ? enrichVerdicts(report) : []), [report]);
  const groups = useMemo(() => groupVerdicts(enriched), [enriched]);
  const citedTotal = useMemo(() => (report ? collectCitedChunkIds(report).length : 0), [report]);
  const downgrades = report ? policyDowngradeCount(report) : 0;
  const pendingDrafts = report ? pendingDraftCount(report) : 0;
  const selectedOpportunity = opportunities?.find((item) => item.id === selectedId) ?? null;

  const reportHeading = report
    ? report.role
      ? `${report.role.role_title} · ${report.role.company}`
      : selectedOpportunity
        ? `${selectedOpportunity.role_title} · ${selectedOpportunity.company}`
        : 'Analysis report'
    : null;

  return (
    <div className="container page">
      <div className="page-intro">
        <h1>Opportunity Analysis</h1>
        <p>
          Every requirement is checked against your own evidence ledger — nothing is “supported”
          without a citation you own, and no action executes until you approve its draft.
        </p>
      </div>

      {/* Step 1 — choose or ingest the opportunity */}
      <section className="card" aria-labelledby="choose-opportunity-title">
        <header className="card-header">
          <span className="card-icon" aria-hidden="true">
            <ClipboardListIcon size={20} />
          </span>
          <div>
            <h2 id="choose-opportunity-title">1 · Target opportunity</h2>
            <p className="card-subtitle">
              Pick a persisted opportunity, or ingest a new job posting (LLM extraction — requires
              the OpenAI provider).
            </p>
          </div>
        </header>

        {opportunitiesLoading && opportunities === null && (
          <p className="panel-message" role="status">
            Loading opportunities…
          </p>
        )}

        {opportunitiesError !== null && (
          <div className="panel-message panel-message--error" role="alert">
            <p>{opportunitiesError}</p>
            <button type="button" className="btn btn-ghost" onClick={() => void loadOpportunities()}>
              Try again
            </button>
          </div>
        )}

        {opportunities !== null && opportunities.length > 0 && (
          <div className="field">
            <label className="field-label" htmlFor="opportunity-select">
              Opportunity
            </label>
            <select
              id="opportunity-select"
              name="opportunity_id"
              value={selectedId}
              onChange={(event) => setSelectedId(event.target.value)}
            >
              <option value="">Select an opportunity…</option>
              {opportunities.map((opportunity) => (
                <option key={opportunity.id} value={opportunity.id}>
                  {opportunity.company} — {opportunity.role_title} ({opportunity.requirement_count}{' '}
                  requirement{opportunity.requirement_count === 1 ? '' : 's'})
                </option>
              ))}
            </select>
          </div>
        )}

        {opportunities !== null && opportunities.length === 0 && opportunitiesError === null && (
          <p className="panel-message">
            No opportunities persisted yet — ingest one below to extract its requirements.
          </p>
        )}

        <details className="new-opportunity" ref={newOpportunityRef}>
          <summary>Ingest a new job posting</summary>
          <form className="ingest-form" onSubmit={handleCreateOpportunity}>
            <div className="field">
              <label className="field-label" htmlFor="new-jd-text">
                Job description text
              </label>
              <textarea
                id="new-jd-text"
                name="raw_text"
                rows={6}
                maxLength={200_000}
                placeholder="Paste the full posting. Untrusted text is wrapped in delimiters before any LLM sees it."
                value={newRawText}
                onChange={(event) => setNewRawText(event.target.value)}
              />
            </div>
            <div className="field">
              <label className="field-label" htmlFor="new-jd-url">
                …or posting URL
              </label>
              <input
                id="new-jd-url"
                name="source_url"
                type="url"
                inputMode="url"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                placeholder="https://jobs.example.com/posting/123"
                value={newSourceUrl}
                onChange={(event) => setNewSourceUrl(event.target.value)}
              />
            </div>
            <div className="field field--row">
              <div className="field">
                <label className="field-label" htmlFor="new-jd-company">
                  Company <span className="optional-tag">optional</span>
                </label>
                <input
                  id="new-jd-company"
                  name="company"
                  type="text"
                  maxLength={255}
                  autoComplete="off"
                  placeholder="Override extracted company"
                  value={newCompany}
                  onChange={(event) => setNewCompany(event.target.value)}
                />
              </div>
              <div className="field">
                <label className="field-label" htmlFor="new-jd-role">
                  Role title <span className="optional-tag">optional</span>
                </label>
                <input
                  id="new-jd-role"
                  name="role_title"
                  type="text"
                  maxLength={255}
                  autoComplete="off"
                  placeholder="Override extracted title"
                  value={newRoleTitle}
                  onChange={(event) => setNewRoleTitle(event.target.value)}
                />
              </div>
            </div>
            {newOpportunityError !== null && (
              <p className="outcome outcome--error" role="alert">
                {newOpportunityError}
              </p>
            )}
            {newOpportunityNote !== null && (
              <p className="outcome outcome--success" role="status">
                {newOpportunityNote}
              </p>
            )}
            <button type="submit" className="btn btn-primary" disabled={newOpportunityBusy}>
              {newOpportunityBusy ? 'Extracting requirements…' : 'Extract requirements'}
            </button>
          </form>
        </details>
      </section>

      {/* Step 2 — run analysis */}
      <section className="card" aria-labelledby="run-analysis-title">
        <header className="card-header">
          <div>
            <h2 id="run-analysis-title">2 · Analyze against your ledger</h2>
            <p className="card-subtitle">
              Runs the LangGraph workflow (retrieve → compare → verify) and stops at the approval
              gate. Nothing is written to your tracker or calendar.
            </p>
          </div>
        </header>

        {detailLoading && (
          <p className="panel-message" role="status">
            Loading requirements…
          </p>
        )}
        {detailError !== null && (
          <div className="panel-message panel-message--error" role="alert">
            <p>{detailError}</p>
          </div>
        )}
        {detail && detail.requirements.length > 0 && <RequirementChips requirements={detail.requirements} />}

        <div className="run-controls">
          <button
            type="button"
            className="btn btn-primary btn-large"
            disabled={!selectedId || detailLoading || runBusy}
            onClick={() => void handleRunAnalysis()}
          >
            {runBusy ? 'Analysis running…' : 'Run analysis'}
          </button>
          <label className="checkbox-field">
            <input
              type="checkbox"
              name="background_run"
              checked={backgroundRun}
              onChange={(event) => setBackgroundRun(event.target.checked)}
              disabled={runBusy}
            />
            <span>
              Run in the background <span className="field-hint-inline">(needs Redis + `make worker`)</span>
            </span>
          </label>
        </div>

        {runBusy && (
          <p className="panel-message panel-message--running" role="status">
            <span className="spinner" aria-hidden="true" />
            {jobNote ??
              'Querying your evidence, verifying citations, and drafting the sprint — this can take a minute or two.'}
          </p>
        )}

        {runs.length > 0 && (
          <div className="run-history">
            <h3 className="run-history-title">Previous runs for this opportunity</h3>
            <ul className="run-list">
              {runs.map((run) => (
                <li key={run.analysis_run_id}>
                  <button
                    type="button"
                    className="run-list-item"
                    onClick={() => void loadReport(run.analysis_run_id)}
                    disabled={reportLoading}
                  >
                    <span className={`run-dot run-dot--${run.status}`} aria-hidden="true" />
                    <span className="run-list-status">{RUN_STATUS_LABEL[run.status]}</span>
                    <span className="run-list-date">{formatDateTime(run.created_at)}</span>
                    <code className="run-list-id">{shortId(run.analysis_run_id)}</code>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <form className="open-by-id" onSubmit={(event) => void handleOpenByRunId(event)}>
          <label className="field-label" htmlFor="open-run-id">
            Open a report by run ID
          </label>
          <div className="open-by-id-row">
            <input
              id="open-run-id"
              name="run_id"
              type="text"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              placeholder="3f6b1c2a-…"
              value={runIdDraft}
              onChange={(event) => setRunIdDraft(event.target.value)}
            />
            <button type="submit" className="btn btn-ghost" disabled={reportLoading}>
              Open
            </button>
          </div>
        </form>
      </section>

      {/* Step 3 — the report itself */}
      {(reportLoading || reportError !== null || report) && (
        <section className="analysis-report" aria-labelledby="report-heading" aria-busy={reportLoading}>
          {reportLoading && (
            <p className="panel-message" role="status">
              Loading analysis report…
            </p>
          )}

          {reportError !== null && (
            <div className="panel-message panel-message--error" role="alert">
              <p>{reportError.message}</p>
              {reportError.status === 409 && selectedId && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={runBusy}
                  onClick={() => void handleRunAnalysis()}
                >
                  Run a fresh analysis
                </button>
              )}
            </div>
          )}

          {report && (
            <>
              <header className="card report-header">
                <div className="report-header-main">
                  <div>
                    <h2 id="report-heading">{reportHeading}</h2>
                    <p className="report-meta">
                      <StatusPill status={report.status} />
                      <span>Run <code>{shortId(report.analysis_run_id)}</code></span>
                      {report.role?.source_url && isHttpUrl(report.role.source_url) && (
                        <a
                          className="canonical-link"
                          href={report.role.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          Job posting <ExternalLinkIcon size={12} />
                        </a>
                      )}
                    </p>
                  </div>
                  {citedTotal > 0 && (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      aria-expanded={allCitationsOpen}
                      aria-controls="verdict-groups"
                      onClick={toggleAllCitations}
                    >
                      {allCitationsOpen ? 'Collapse all citations' : 'Expand all citations'}
                    </button>
                  )}
                </div>

                {report.injection_detected && (
                  <p className="banner banner--warning" role="alert">
                    <AlertTriangleIcon size={16} />
                    <span>
                      Prompt-injection patterns were detected in this job description. Its contents
                      were treated strictly as untrusted data; verify the verdicts below.
                    </span>
                  </p>
                )}
                {downgrades > 0 && (
                  <p className="banner banner--notice" role="status">
                    <AlertTriangleIcon size={16} />
                    <span>
                      Evidence Ledger policy rewrote {downgrades} ungrounded verdict
                      {downgrades === 1 ? '' : 's'} to Unsupported (cited chunks could not be
                      verified).
                    </span>
                  </p>
                )}
                {report.errors.length > 0 && (
                  <div className="banner banner--error" role="alert">
                    <AlertTriangleIcon size={16} />
                    <div>
                      <p>The run recorded {report.errors.length} error{report.errors.length === 1 ? '' : 's'}:</p>
                      <ul>
                        {report.errors.map((error, index) => (
                          <li key={`${error.node}-${error.code}-${index}`}>
                            <code>{error.node}</code> · {error.code} — {error.message}
                            {error.retryable ? ' (retryable)' : ''}
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                )}
              </header>

              <div className="verdict-summary-strip" aria-label="Verdict summary">
                {GROUP_META.map(({ key, title, icon: Icon, className }) => (
                  <button
                    key={key}
                    type="button"
                    className={`verdict-summary-item ${className}`}
                    onClick={() => jumpToGroup(key)}
                  >
                    <Icon size={18} />
                    <span className="verdict-summary-count">{groups[key].length}</span>
                    <span className="verdict-summary-label">{title}</span>
                  </button>
                ))}
              </div>

              <div className="verdict-groups" id="verdict-groups">
                {GROUP_META.map(({ key, title, icon: Icon, className }) => {
                  const verdicts = groups[key as keyof VerdictGroups] as EnrichedVerdict[];
                  return (
                    <section
                      key={key}
                      className={`verdict-group ${className}`}
                      aria-labelledby={`verdict-group-${key}`}
                    >
                      <h3 id={`verdict-group-${key}`} tabIndex={-1} className="verdict-group-title">
                        <Icon size={18} />
                        {title}
                        <span className="count-pill">{verdicts.length}</span>
                      </h3>
                      {verdicts.length === 0 ? (
                        <p className="verdict-group-empty">None — every ledger entry landed elsewhere.</p>
                      ) : (
                        <ul className="verdict-list">
                          {verdicts.map((verdict) => (
                            <VerdictCard
                              key={verdict.requirement_id}
                              verdict={verdict}
                              chunks={chunkMap}
                              chunksError={chunksError}
                              registerCitation={registerCitation}
                              onCitationToggle={syncExpandAllState}
                            />
                          ))}
                        </ul>
                      )}
                    </section>
                  );
                })}
              </div>

              {report.contribution_sprint && (
                <SprintCard sprint={report.contribution_sprint} requirements={report.requirements} />
              )}

              {pendingDrafts > 0 && (
                <p className="report-drafts-note" role="status">
                  {pendingDrafts} pending-approval draft{pendingDrafts === 1 ? '' : 's'} created by
                  this run — it stays inert until a human approves it.{' '}
                  <a href="#/approvals">Open the approval queue</a>.
                </p>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}
