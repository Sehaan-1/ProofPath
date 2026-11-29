/**
 * Thin, typed wrapper around the ProofPath FastAPI service.
 *
 * All requests are same-origin relative URLs (`/api/...`, `/health`); in
 * development Vite proxies them to the local backend (see `vite.config.ts`),
 * so this code never hard-codes a host and works unchanged behind the
 * sandboxed preview proxy.
 */

import type {
  ActionDraftStatus,
  AnalysisReport,
  AnalysisRunMetrics,
  AnalysisRunStatus,
  AnalysisRunSummary,
  DraftDecisionResponse,
  DraftQueueItem,
  EvidenceSnippet,
  EvidenceSource,
  EvidenceSourceType,
  HealthResponse,
  IngestResponse,
  JobAcceptedResponse,
  JobStatusResponse,
  OpportunityCreateInput,
  OpportunityDetail,
  OpportunitySummary,
} from '../types';

export interface FieldViolation {
  location: (string | number)[];
  code: string;
}

/** RFC-7807 `application/problem+json` error raised for non-2xx responses. */
export class ApiProblemError extends Error {
  readonly status: number;
  readonly title: string;
  readonly detail: string;
  readonly violations: FieldViolation[];

  constructor(status: number, title: string, detail: string, violations: FieldViolation[] = []) {
    super(detail);
    this.name = 'ApiProblemError';
    this.status = status;
    this.title = title;
    this.detail = detail;
    this.violations = violations;
  }
}

/** Raised when the API cannot be reached at all (backend down, proxy off). */
export class ApiNetworkError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ApiNetworkError';
  }
}

/** Human-readable message for any failure this layer can produce. */
export function describeError(error: unknown): string {
  if (error instanceof ApiProblemError) return error.detail;
  if (error instanceof ApiNetworkError) return error.message;
  if (error instanceof Error) return error.message;
  return 'Something went wrong. Please try again.';
}

interface ProblemBody {
  title?: unknown;
  detail?: unknown;
  errors?: unknown;
}

function isFieldViolation(value: unknown): value is FieldViolation {
  if (typeof value !== 'object' || value === null) return false;
  const candidate = value as Record<string, unknown>;
  return Array.isArray(candidate['location']) && typeof candidate['code'] === 'string';
}

async function parseProblem(response: Response): Promise<ApiProblemError> {
  let body: ProblemBody | undefined;
  try {
    body = (await response.json()) as ProblemBody;
  } catch {
    body = undefined;
  }
  const title =
    typeof body?.title === 'string' && body.title.trim() ? body.title : `HTTP ${response.status}`;
  const detail =
    typeof body?.detail === 'string' && body.detail.trim()
      ? body.detail
      : `The request failed with status ${response.status}.`;
  const violations = Array.isArray(body?.errors)
    ? body.errors.filter(isFieldViolation)
    : [];
  return new ApiProblemError(response.status, title, detail, violations);
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    if ((error as DOMException | undefined)?.name === 'AbortError') {
      throw error;
    }
    throw new ApiNetworkError(
      'Could not reach the ProofPath API. Start the backend (`make up`, then `uvicorn proofpath.main:app --port 8000`) and try again.',
    );
  }
  if (!response.ok) {
    throw await parseProblem(response);
  }
  return (await response.json()) as T;
}

const JSON_HEADERS = { 'Content-Type': 'application/json' } as const;

export interface ListSourcesParams {
  sourceType?: EvidenceSourceType | 'all';
  limit?: number;
  offset?: number;
}

async function listEvidenceSources(params: ListSourcesParams = {}): Promise<EvidenceSource[]> {
  const search = new URLSearchParams();
  if (params.sourceType && params.sourceType !== 'all') {
    search.set('source_type', params.sourceType);
  }
  if (params.limit !== undefined) search.set('limit', String(params.limit));
  if (params.offset !== undefined) search.set('offset', String(params.offset));
  const suffix = search.size > 0 ? `?${search.toString()}` : '';
  return apiFetch<EvidenceSource[]>(`/api/v1/evidence/sources${suffix}`);
}

/** The backend caps `/evidence/chunks` at 32 ids per call; batch transparently. */
const CHUNK_ID_BATCH = 32;

async function fetchCitedChunks(ids: readonly string[]): Promise<EvidenceSnippet[]> {
  const unique = [...new Set(ids)];
  const collected: EvidenceSnippet[] = [];
  for (let start = 0; start < unique.length; start += CHUNK_ID_BATCH) {
    const batch = unique.slice(start, start + CHUNK_ID_BATCH);
    const query = batch.map(encodeURIComponent).join(',');
    const snippets = await apiFetch<EvidenceSnippet[]>(`/api/v1/evidence/chunks?ids=${query}`);
    collected.push(...snippets);
  }
  return collected;
}

export interface DraftQueueParams {
  status?: ActionDraftStatus;
  limit?: number;
  offset?: number;
}

export interface RunMetricsParams {
  status?: AnalysisRunStatus;
  opportunityId?: string;
  limit?: number;
  offset?: number;
}

async function listDraftQueue(params: DraftQueueParams = {}): Promise<DraftQueueItem[]> {
  const search = new URLSearchParams();
  if (params.status !== undefined) search.set('status', params.status);
  if (params.limit !== undefined) search.set('limit', String(params.limit));
  if (params.offset !== undefined) search.set('offset', String(params.offset));
  const suffix = search.size > 0 ? `?${search.toString()}` : '';
  return apiFetch<DraftQueueItem[]>(`/api/v1/drafts/queue${suffix}`);
}

async function listAnalysisRuns(params: RunMetricsParams = {}): Promise<AnalysisRunMetrics[]> {
  const search = new URLSearchParams();
  if (params.status !== undefined) search.set('status', params.status);
  if (params.opportunityId !== undefined) {
    search.set('opportunity_id', params.opportunityId);
  }
  if (params.limit !== undefined) search.set('limit', String(params.limit));
  if (params.offset !== undefined) search.set('offset', String(params.offset));
  const suffix = search.size > 0 ? `?${search.toString()}` : '';
  return apiFetch<AnalysisRunMetrics[]>(`/api/v1/analyses${suffix}`);
}

export const api = {
  health: () => apiFetch<HealthResponse>('/health'),

  listEvidenceSources,
  fetchCitedChunks,

  ingestText: (body: {
    title: string;
    content: string;
    canonical_uri: string;
    source_type: EvidenceSourceType;
  }) =>
    apiFetch<IngestResponse>('/api/v1/evidence/ingest/text', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(body),
    }),

  ingestFile: (file: File, canonicalUri: string, sourceType: EvidenceSourceType) => {
    const formData = new FormData();
    formData.append('file', file, file.name);
    formData.append('canonical_uri', canonicalUri);
    formData.append('source_type', sourceType);
    return apiFetch<IngestResponse>('/api/v1/evidence/ingest/file', {
      method: 'POST',
      body: formData,
    });
  },

  ingestGitHub: (repoUrl: string) =>
    apiFetch<IngestResponse>('/api/v1/evidence/ingest/github', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ repo_url: repoUrl }),
    }),

  listOpportunities: (company?: string) => {
    const suffix = company ? `?company=${encodeURIComponent(company)}` : '';
    return apiFetch<OpportunitySummary[]>(`/api/v1/opportunities${suffix}`);
  },

  getOpportunity: (opportunityId: string) =>
    apiFetch<OpportunityDetail>(`/api/v1/opportunities/${encodeURIComponent(opportunityId)}`),

  createOpportunity: (body: OpportunityCreateInput) =>
    apiFetch<OpportunityDetail>('/api/v1/opportunities', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(body),
    }),

  listOpportunityAnalyses: (opportunityId: string) =>
    apiFetch<AnalysisRunSummary[]>(
      `/api/v1/opportunities/${encodeURIComponent(opportunityId)}/analyses`,
    ),

  getAnalysis: (runId: string) =>
    apiFetch<AnalysisReport>(`/api/v1/analyses/${encodeURIComponent(runId)}`),

  runAnalysis: (opportunityId: string) =>
    apiFetch<AnalysisReport>('/api/v1/analyses/run', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ opportunity_id: opportunityId }),
    }),

  runAnalysisInBackground: (opportunityId: string) =>
    apiFetch<JobAcceptedResponse>('/api/v1/analyses/run?async=true', {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ opportunity_id: opportunityId }),
    }),

  getJob: (jobId: string) =>
    apiFetch<JobStatusResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}`),

  // Sub-part 3.1.2a — human approval queue.
  listDraftQueue,
  approveDraft: (draftId: string) =>
    apiFetch<DraftDecisionResponse>(
      `/api/v1/drafts/${encodeURIComponent(draftId)}/approve`,
      { method: 'POST' },
    ),
  rejectDraft: (draftId: string) =>
    apiFetch<DraftDecisionResponse>(
      `/api/v1/drafts/${encodeURIComponent(draftId)}/reject`,
      { method: 'POST' },
    ),

  // Sub-part 3.1.2b — run history with metrics + trace deep links.
  listAnalysisRuns,
};

export const delay = (ms: number): Promise<void> =>
  new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
