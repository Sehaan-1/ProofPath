/**
 * Shared fixtures for component tests. These are test doubles for the
 * network boundary only — never imported by application code.
 */

import type {
  AnalysisReport,
  AnalysisRunMetrics,
  ContributionSprintPlan,
  DraftQueueItem,
  EvidenceSnippet,
  EvidenceSource,
  OpportunityDetail,
  OpportunitySummary,
} from '../types';

export const sampleEvidenceSources: EvidenceSource[] = [
  {
    id: 'src-1',
    source_type: 'resume',
    title: 'Résumé — Sehaan',
    canonical_uri: 'file:///home/sehaan/resume.md',
    content_sha256: 'a'.repeat(64),
    ingested_at: '2026-11-20T10:00:00Z',
    chunk_count: 12,
  },
  {
    id: 'src-2',
    source_type: 'github_repo',
    title: 'sehaan/proofpath',
    canonical_uri: 'https://github.com/sehaan/proofpath#readme',
    content_sha256: 'b'.repeat(64),
    ingested_at: '2026-11-25T10:00:00Z',
    chunk_count: 31,
  },
];

export const sampleOpportunitySummary: OpportunitySummary = {
  id: 'opp-1',
  company: 'Palo Alto Networks',
  role_title: 'Software Engineer, AI',
  source_url: 'https://jobs.example.com/42',
  created_at: '2026-11-28T10:00:00Z',
  requirement_count: 2,
};

export const sampleOpportunityDetail: OpportunityDetail = {
  id: 'opp-1',
  company: 'Palo Alto Networks',
  role_title: 'Software Engineer, AI',
  source_url: 'https://jobs.example.com/42',
  created_at: '2026-11-28T10:00:00Z',
  requirements: [
    {
      id: 'req-1',
      opportunity_id: 'opp-1',
      requirement_text: 'Experience building React and TypeScript dashboards',
      entity: 'React',
      category: 'framework',
      priority: 'must_have',
    },
    {
      id: 'req-2',
      opportunity_id: 'opp-1',
      requirement_text: 'Deep, hands-on experience with SAP S/4HANA migrations',
      entity: 'SAP S/4HANA',
      category: 'domain',
      priority: 'must_have',
    },
  ],
};

export const sampleEvidenceSnippet: EvidenceSnippet = {
  chunk_id: 'chunk-1',
  source_id: 'src-2',
  canonical_uri: 'https://github.com/sehaan/proofpath#readme',
  content: 'Built the ProofPath dashboard in React 19 and TypeScript with Vite.',
  section_label: 'Projects',
  source_type: 'github_repo',
  source_title: 'sehaan/proofpath',
  chunk_index: 4,
  score: null,
  token_count: 87,
};

export const sampleContributionSprintPlan: ContributionSprintPlan = {
  title: 'SAP S/4HANA sandbox integration',
  scope:
    'Build a small read-only OData client against the public SAP S/4HANA trial tenant, ingesting business partners and purchase orders into a Postgres staging table.',
  repo_or_topic: 'https://github.com/sehaan/sap-lab',
  deliverables: [
    'PR adding the sandbox OData client with retries',
    'README with architecture notes and limits',
    'Recorded demo of the end-to-end sync',
  ],
  estimate_days: 4,
  target_gap_requirement_ids: ['req-2'],
  rationale: 'SAP S/4HANA is the only must-have gap; closing it derisks the interview loop.',
};

export const sampleAnalysisReport: AnalysisReport = {
  analysis_run_id: '11111111-1111-4111-8111-111111111111',
  opportunity_id: 'opp-1',
  thread_id: 'thread-abc',
  status: 'awaiting_approval',
  injection_detected: true,
  role: {
    company: 'Palo Alto Networks',
    role_title: 'Software Engineer, AI',
    source_url: 'https://jobs.example.com/42',
    summary: null,
    requirements: [],
  },
  requirements: sampleOpportunityDetail.requirements,
  verdicts: [
    {
      requirement_id: 'req-1',
      verdict: 'supported',
      claim_summary: 'Résumé and the proofpath repository both show React/TypeScript delivery.',
      cited_chunk_ids: ['chunk-1'],
      policy_downgraded: false,
      gap_notes: null,
      requirement_text: null,
    },
    {
      requirement_id: 'req-2',
      verdict: 'unsupported',
      claim_summary: 'No owned evidence mentions SAP S/4HANA anywhere in the ledger.',
      cited_chunk_ids: [],
      policy_downgraded: true,
      gap_notes: 'Ledger has no SAP source. A focused sandbox sprint is the fastest honest path.',
      requirement_text: null,
    },
  ],
  contribution_sprint: sampleContributionSprintPlan,
  action_drafts: [
    {
      id: 'draft-1',
      analysis_run_id: '11111111-1111-4111-8111-111111111111',
      action_type: 'contribution_sprint',
      status: 'pending_approval',
      payload: { action_type: 'contribution_sprint', plan: sampleContributionSprintPlan },
      idempotency_key: 'idem-draft-1',
      approved_at: null,
      executed_at: null,
    },
  ],
  total_tokens: 0,
  estimated_cost_usd: '0',
  latency_ms: 0,
  trace_id: null,
  errors: [],
};

export const sampleTrackerDraftItem: DraftQueueItem = {
  draft: {
    id: '22222222-2222-4222-8222-222222222222',
    analysis_run_id: '11111111-1111-4111-8111-111111111111',
    action_type: 'tracker_upsert',
    status: 'pending_approval',
    payload: {
      action_type: 'tracker_upsert',
      opportunity_id: 'opp-1',
      stage: 'preparing',
      notes: 'Prepare a SAP gap-closing demo before applying.',
    },
    idempotency_key: 'proofpath:11111111-1111-4111-8111-111111111111:tracker_upsert',
    approved_at: null,
    executed_at: null,
  },
  run_status: 'awaiting_approval',
  run_created_at: '2026-11-28T10:00:00Z',
  opportunity: {
    id: 'opp-1',
    company: 'Palo Alto Networks',
    role_title: 'Software Engineer, AI',
    source_url: 'https://jobs.example.com/42',
  },
  tracker_entry: {
    stage: 'saved',
    notes: 'Referred by a friend',
    updated_at: '2026-11-27T09:00:00Z',
  },
};

export const sampleSprintDraftItem: DraftQueueItem = {
  draft: {
    id: '33333333-3333-4333-8333-333333333333',
    analysis_run_id: '11111111-1111-4111-8111-111111111111',
    action_type: 'contribution_sprint',
    status: 'pending_approval',
    payload: { action_type: 'contribution_sprint', plan: sampleContributionSprintPlan },
    idempotency_key: 'proofpath:11111111-1111-4111-8111-111111111111:contribution_sprint',
    approved_at: null,
    executed_at: null,
  },
  run_status: 'awaiting_approval',
  run_created_at: '2026-11-28T10:00:00Z',
  opportunity: {
    id: 'opp-1',
    company: 'Palo Alto Networks',
    role_title: 'Software Engineer, AI',
    source_url: 'https://jobs.example.com/42',
  },
  tracker_entry: null,
};

export const sampleDraftQueue: DraftQueueItem[] = [
  sampleTrackerDraftItem,
  sampleSprintDraftItem,
];

export const sampleRunMetrics: AnalysisRunMetrics[] = [
  {
    analysis_run_id: '11111111-1111-4111-8111-111111111111',
    opportunity_id: 'opp-1',
    company: 'Palo Alto Networks',
    role_title: 'Software Engineer, AI',
    status: 'awaiting_approval',
    created_at: '2026-11-28T10:00:00Z',
    latency_ms: 2480,
    total_tokens: 15320,
    estimated_cost_usd: '0.0184',
    trace_id: '0123456789abcdef0123456789abcdef',
    trace_url:
      'https://cloud.langfuse.com/project/proj_01/traces/0123456789abcdef0123456789abcdef',
  },
  {
    analysis_run_id: '44444444-4444-4444-8444-444444444444',
    opportunity_id: 'opp-1',
    company: 'Palo Alto Networks',
    role_title: 'Software Engineer, AI',
    status: 'failed',
    created_at: '2026-11-27T10:00:00Z',
    latency_ms: 900,
    total_tokens: 0,
    estimated_cost_usd: '0',
    trace_id: null,
    trace_url: null,
  },
];
