import { describe, expect, it } from 'vitest';
import type { AnalysisReport, ClaimVerdict, RequirementRecord } from '../types';
import {
  collectCitedChunkIds,
  enrichVerdicts,
  groupVerdicts,
  isHttpUrl,
  pendingDraftCount,
  policyDowngradeCount,
  shortSha,
  verdictEntity,
} from './report';

const requirement = (id: string, entity: string): RequirementRecord => ({
  id,
  opportunity_id: 'opp-1',
  requirement_text: `Experience with ${entity}`,
  entity,
  category: 'framework',
  priority: 'must_have',
});

const verdict = (
  requirementId: string,
  verdictType: ClaimVerdict['verdict'],
  cited: string[] = [],
  downgraded = false,
): ClaimVerdict => ({
  requirement_id: requirementId,
  verdict: verdictType,
  claim_summary: `Evidence ${verdictType === 'supported' ? 'shows' : 'lacks'} coverage`,
  cited_chunk_ids: cited,
  policy_downgraded: downgraded,
  gap_notes: verdictType === 'supported' ? null : 'No substantiating chunk in ledger',
  requirement_text: null,
});

const report = (verdicts: ClaimVerdict[]): AnalysisReport => ({
  analysis_run_id: '11111111-1111-4111-8111-111111111111',
  opportunity_id: '22222222-2222-4222-8222-222222222222',
  thread_id: 'thread-1',
  status: 'completed',
  injection_detected: false,
  role: null,
  requirements: [requirement('req-react', 'React'), requirement('req-sap', 'SAP S/4HANA')],
  verdicts,
  contribution_sprint: null,
  action_drafts: [],
  total_tokens: 0,
  estimated_cost_usd: '0',
  latency_ms: 0,
  trace_id: null,
  errors: [],
});

describe('enrichVerdicts', () => {
  it('joins persisted requirement records by requirement_id', () => {
    const enriched = enrichVerdicts(report([verdict('req-react', 'supported', ['c-1'])]));
    expect(enriched[0]?.requirement?.entity).toBe('React');
    expect(verdictEntity(enriched[0]!)).toBe('React');
  });

  it('falls back to requirement_text when the requirement is missing', () => {
    const [enriched] = enrichVerdicts(report([verdict('req-unknown', 'unsupported')]));
    expect(enriched?.requirement).toBeUndefined();
    expect(verdictEntity(enriched!)).toBe('Unknown requirement');
  });
});

describe('groupVerdicts', () => {
  it('buckets verdicts into supported / partial / unsupported preserving order', () => {
    const grouped = groupVerdicts(
      enrichVerdicts(
        report([
          verdict('req-react', 'supported', ['c-1']),
          verdict('req-sap', 'unsupported'),
          verdict('req-react', 'partial', ['c-2']),
        ]),
      ),
    );
    expect(grouped.supported.map((item) => item.requirement_id)).toEqual(['req-react']);
    expect(grouped.partial.map((item) => item.requirement_id)).toEqual(['req-react']);
    expect(grouped.unsupported.map((item) => item.requirement_id)).toEqual(['req-sap']);
  });
});

describe('collectCitedChunkIds', () => {
  it('deduplicates chunk ids across verdicts in first-seen order', () => {
    const ids = collectCitedChunkIds(
      report([
        verdict('req-react', 'supported', ['c-1', 'c-2']),
        verdict('req-sap', 'partial', ['c-2', 'c-3']),
      ]),
    );
    expect(ids).toEqual(['c-1', 'c-2', 'c-3']);
  });

  it('returns an empty list when nothing is cited', () => {
    expect(collectCitedChunkIds(report([verdict('req-sap', 'unsupported')]))).toEqual([]);
  });
});

describe('policyDowngradeCount', () => {
  it('counts only policy-downgraded verdicts', () => {
    const value = policyDowngradeCount(
      report([
        verdict('req-react', 'supported', ['c-1']),
        verdict('req-sap', 'unsupported', [], true),
      ]),
    );
    expect(value).toBe(1);
  });
});

describe('pendingDraftCount', () => {
  it('counts drafts still awaiting approval', () => {
    const base = report([]);
    const withDrafts: AnalysisReport = {
      ...base,
      action_drafts: [
        {
          id: 'd-1',
          analysis_run_id: base.analysis_run_id,
          action_type: 'tracker_upsert',
          status: 'pending_approval',
          payload: {
            action_type: 'tracker_upsert',
            opportunity_id: 'opp-1',
            stage: 'preparing',
            notes: null,
          },
          idempotency_key: 'k-1',
          approved_at: null,
          executed_at: null,
        },
        {
          id: 'd-2',
          analysis_run_id: base.analysis_run_id,
          action_type: 'calendar_block',
          status: 'rejected',
          payload: {
            action_type: 'calendar_block',
            title: 'SAP demo prep',
            start_at: '2026-12-01T09:00:00Z',
            end_at: '2026-12-01T11:00:00Z',
            description: null,
            timezone: 'UTC',
          },
          idempotency_key: 'k-2',
          approved_at: null,
          executed_at: null,
        },
      ],
    };
    expect(pendingDraftCount(withDrafts)).toBe(1);
  });
});

describe('isHttpUrl', () => {
  it('accepts only http(s) URLs', () => {
    expect(isHttpUrl('https://github.com/sehaan/proofpath')).toBe(true);
    expect(isHttpUrl('http://localhost:8000')).toBe(true);
    expect(isHttpUrl('file:///home/sehaan/resume.md')).toBe(false);
    expect(isHttpUrl('note://private-ledger')).toBe(false);
    expect(isHttpUrl('not a url')).toBe(false);
    expect(isHttpUrl('javascript:alert(1)')).toBe(false);
  });
});

describe('shortSha', () => {
  it('truncates digests for display', () => {
    expect(shortSha('a'.repeat(64))).toBe('aaaaaaaaaa');
    expect(shortSha('b'.repeat(64), 12)).toBe('bbbbbbbbbbbb');
  });
});
