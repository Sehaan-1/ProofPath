/**
 * TypeScript mirrors of the ProofPath backend Pydantic contracts
 * (`src/proofpath/schemas/`). Keep these in sync with the API — the
 * dashboard talks to the real FastAPI service, never to fixtures.
 */

export type EvidenceSourceType =
  | 'resume'
  | 'readme'
  | 'github_repo'
  | 'certificate'
  | 'experience_note';

export type RequirementCategory =
  | 'language'
  | 'framework'
  | 'cloud'
  | 'ai_agent'
  | 'process'
  | 'domain';

export type RequirementPriority = 'must_have' | 'nice_to_have';

export type VerdictType = 'supported' | 'partial' | 'unsupported';

export type AnalysisRunStatus = 'running' | 'awaiting_approval' | 'completed' | 'failed';

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'dead_letter';

export type ActionDraftStatus =
  | 'pending_approval'
  | 'approved'
  | 'rejected'
  | 'executed'
  | 'failed';

export type ActionType = 'tracker_upsert' | 'calendar_block' | 'contribution_sprint';

export type ApplicationStage =
  | 'saved'
  | 'preparing'
  | 'ready_to_apply'
  | 'applied'
  | 'interviewing'
  | 'archived';

export interface EvidenceSource {
  id: string;
  source_type: EvidenceSourceType;
  title: string;
  canonical_uri: string;
  content_sha256: string;
  ingested_at: string;
  chunk_count: number;
}

export interface EvidenceSnippet {
  chunk_id: string;
  source_id: string;
  canonical_uri: string;
  content: string;
  section_label: string | null;
  source_type: EvidenceSourceType | null;
  source_title: string | null;
  chunk_index: number | null;
  score: number | null;
  token_count: number | null;
}

export interface IngestResponse {
  source_id: string;
  created: boolean;
  chunk_count: number;
  content_sha256: string;
  source_type: EvidenceSourceType;
  canonical_uri: string;
}

export interface RequirementRecord {
  id: string;
  opportunity_id: string;
  requirement_text: string;
  entity: string;
  category: RequirementCategory;
  priority: RequirementPriority;
}

export interface OpportunitySummary {
  id: string;
  company: string;
  role_title: string;
  source_url: string | null;
  created_at: string;
  requirement_count: number;
}

export interface OpportunityDetail {
  id: string;
  company: string;
  role_title: string;
  source_url: string | null;
  created_at: string;
  requirements: RequirementRecord[];
}

export interface OpportunityCreateInput {
  raw_text?: string;
  source_url?: string;
  company?: string;
  role_title?: string;
}

export interface AnalysisRunSummary {
  analysis_run_id: string;
  opportunity_id: string;
  status: AnalysisRunStatus;
  created_at: string;
}

export interface ClaimVerdict {
  requirement_id: string;
  verdict: VerdictType;
  claim_summary: string;
  cited_chunk_ids: string[];
  policy_downgraded: boolean;
  gap_notes: string | null;
  requirement_text: string | null;
}

export interface ContributionSprintPlan {
  title: string;
  scope: string;
  repo_or_topic: string;
  deliverables: string[];
  estimate_days: number;
  target_gap_requirement_ids: string[];
  rationale: string;
}

export interface TrackerUpsertPayload {
  action_type: 'tracker_upsert';
  opportunity_id: string;
  stage: ApplicationStage;
  notes: string | null;
}

export interface CalendarBlockPayload {
  action_type: 'calendar_block';
  title: string;
  start_at: string;
  end_at: string;
  description: string | null;
  timezone: string;
}

export interface ContributionSprintDraftPayload {
  action_type: 'contribution_sprint';
  plan: ContributionSprintPlan;
}

/** Discriminated payload persisted on an action draft (backend-validated). */
export type ActionDraftPayload =
  | TrackerUpsertPayload
  | CalendarBlockPayload
  | ContributionSprintDraftPayload;

export interface ActionDraftRecord {
  id: string;
  analysis_run_id: string;
  action_type: ActionType;
  status: ActionDraftStatus;
  payload: ActionDraftPayload;
  idempotency_key: string;
  approved_at: string | null;
  executed_at: string | null;
}

export interface DraftOpportunityContext {
  id: string;
  company: string;
  role_title: string;
  source_url: string | null;
}

export interface DraftTrackerSnapshot {
  stage: ApplicationStage;
  notes: string | null;
  updated_at: string;
}

/** One row of `GET /api/v1/drafts/queue` (Sub-part 3.1.2a). */
export interface DraftQueueItem {
  draft: ActionDraftRecord;
  run_status: AnalysisRunStatus;
  run_created_at: string;
  opportunity: DraftOpportunityContext;
  tracker_entry: DraftTrackerSnapshot | null;
}

export type DraftDecision = 'approved' | 'rejected';
export type ExecutionOutcomeName = 'executed' | 'already_executed' | 'failed';

export interface DraftExecutionResponse {
  draft_id: string;
  action_type: ActionType;
  outcome: ExecutionOutcomeName;
  approved_at: string | null;
  executed_at: string | null;
  audit_log_id: string | null;
  calendar_task_id: string | null;
  error_code: string | null;
  error_message: string | null;
}

export interface DraftDecisionResponse {
  draft: ActionDraftRecord;
  decision: DraftDecision;
  already_processed: boolean;
  run_status: AnalysisRunStatus;
  thread_id: string;
  execution: DraftExecutionResponse | null;
}

/** One row of `GET /api/v1/analyses` (Sub-part 3.1.2b). */
export interface AnalysisRunMetrics {
  analysis_run_id: string;
  opportunity_id: string;
  company: string;
  role_title: string;
  status: AnalysisRunStatus;
  created_at: string;
  latency_ms: number;
  total_tokens: number;
  estimated_cost_usd: string;
  trace_id: string | null;
  trace_url: string | null;
}

export interface ParsedRole {
  company: string;
  role_title: string;
  source_url?: string | null;
  summary?: string | null;
  requirements: unknown[];
}

export interface AnalysisError {
  node: string;
  code: string;
  message: string;
  retryable: boolean;
}

export interface AnalysisReport {
  analysis_run_id: string;
  opportunity_id: string;
  thread_id: string;
  status: AnalysisRunStatus;
  injection_detected: boolean;
  role: ParsedRole | null;
  requirements: RequirementRecord[];
  verdicts: ClaimVerdict[];
  contribution_sprint: ContributionSprintPlan | null;
  action_drafts: ActionDraftRecord[];
  total_tokens: number;
  estimated_cost_usd: string;
  latency_ms: number;
  trace_id: string | null;
  errors: AnalysisError[];
}

export interface JobAcceptedResponse {
  job_id: string;
  job_type: string;
  status: JobStatus;
}

export interface JobStatusResponse {
  id: string;
  job_type: string;
  status: JobStatus;
  attempt: number;
  max_attempts: number;
  last_error: string | null;
  result: Record<string, unknown> | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface HealthResponse {
  status: string;
  postgres?: string;
  pgvector?: string;
}
