/**
 * Pure presentation helpers for the analysis report. Everything here is
 * deterministic and unit-tested; no fetch or DOM access happens in this file.
 */

import type {
  AnalysisReport,
  ClaimVerdict,
  EvidenceSourceType,
  RequirementCategory,
  RequirementPriority,
  RequirementRecord,
} from '../types';

export interface EnrichedVerdict extends ClaimVerdict {
  /** The persisted requirement, joined from `report.requirements` by id. */
  requirement: RequirementRecord | undefined;
}

export function enrichVerdicts(report: AnalysisReport): EnrichedVerdict[] {
  const byId = new Map(report.requirements.map((requirement) => [requirement.id, requirement]));
  return report.verdicts.map((verdict) => ({
    ...verdict,
    requirement: byId.get(verdict.requirement_id),
  }));
}

export interface VerdictGroups {
  supported: EnrichedVerdict[];
  partial: EnrichedVerdict[];
  unsupported: EnrichedVerdict[];
}

/** Group verdicts into the three ledger buckets, preserving report order. */
export function groupVerdicts(verdicts: readonly EnrichedVerdict[]): VerdictGroups {
  const groups: VerdictGroups = { supported: [], partial: [], unsupported: [] };
  for (const verdict of verdicts) {
    groups[verdict.verdict].push(verdict);
  }
  return groups;
}

/** Unique cited chunk ids across all verdicts, in first-seen order. */
export function collectCitedChunkIds(report: AnalysisReport): string[] {
  const seen = new Set<string>();
  const ordered: string[] = [];
  for (const verdict of report.verdicts) {
    for (const chunkId of verdict.cited_chunk_ids) {
      if (!seen.has(chunkId)) {
        seen.add(chunkId);
        ordered.push(chunkId);
      }
    }
  }
  return ordered;
}

/** Number of verdicts the Evidence Ledger policy downgraded to unsupported. */
export function policyDowngradeCount(report: AnalysisReport): number {
  return report.verdicts.filter((verdict) => verdict.policy_downgraded).length;
}

/** Pending-approval drafts the run persisted (never auto-executed). */
export function pendingDraftCount(report: AnalysisReport): number {
  return report.action_drafts.filter((draft) => draft.status === 'pending_approval').length;
}

export function isHttpUrl(uri: string): boolean {
  try {
    const url = new URL(uri);
    return url.protocol === 'http:' || url.protocol === 'https:';
  } catch {
    return false;
  }
}

export function shortSha(sha256: string, length = 10): string {
  return sha256.slice(0, length);
}

export function shortId(id: string, length = 8): string {
  return id.slice(0, length);
}

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function verdictEntity(verdict: EnrichedVerdict): string {
  return verdict.requirement?.entity ?? verdict.requirement_text ?? 'Unknown requirement';
}

export function verdictRequirementText(verdict: EnrichedVerdict): string {
  return verdict.requirement?.requirement_text ?? verdict.requirement_text ?? '';
}

export const SOURCE_TYPE_LABEL: Record<EvidenceSourceType, string> = {
  resume: 'Resume',
  readme: 'README',
  github_repo: 'GitHub repo',
  certificate: 'Certificate',
  experience_note: 'Note',
};

export const CATEGORY_LABEL: Record<RequirementCategory, string> = {
  language: 'Language',
  framework: 'Framework',
  cloud: 'Cloud',
  ai_agent: 'AI agent',
  process: 'Process',
  domain: 'Domain',
};

export const PRIORITY_LABEL: Record<RequirementPriority, string> = {
  must_have: 'Must-have',
  nice_to_have: 'Nice-to-have',
};

export const RUN_STATUS_LABEL: Record<AnalysisReport['status'], string> = {
  running: 'Running',
  awaiting_approval: 'Awaiting approval',
  completed: 'Completed',
  failed: 'Failed',
};
