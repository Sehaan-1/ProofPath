/**
 * Pure, deterministic preview + diff helpers for the human approval queue
 * (Sub-part 3.1.2a). Nothing here fetches or mutates: the queue renders the
 * exact persisted payload as a JSON diff first, and only the explicit Approve /
 * Reject buttons call the decision API.
 */

import type {
  ActionDraftPayload,
  ActionDraftStatus,
  ActionType,
  ApplicationStage,
  DraftDecisionResponse,
  DraftQueueItem,
} from '../types';
import { formatDateTime, shortId } from './report';

export const ACTION_TYPE_LABEL: Record<ActionType, string> = {
  tracker_upsert: 'Tracker update',
  calendar_block: 'Calendar block',
  contribution_sprint: 'Contribution sprint',
};

export const ACTION_TYPE_HINT: Record<ActionType, string> = {
  tracker_upsert: 'Advances your personal application tracker.',
  calendar_block: 'Creates a local calendar task and a downloadable .ics invite.',
  contribution_sprint: 'Advisory plan for closing a gap; writes no side effect.',
};

export const DRAFT_STATUS_LABEL: Record<ActionDraftStatus, string> = {
  pending_approval: 'Awaiting approval',
  approved: 'Approved',
  rejected: 'Rejected',
  executed: 'Executed',
  failed: 'Failed',
};

export const TRACKER_STAGE_LABEL: Record<ApplicationStage, string> = {
  saved: 'Saved',
  preparing: 'Preparing',
  ready_to_apply: 'Ready to apply',
  applied: 'Applied',
  interviewing: 'Interviewing',
  archived: 'Archived',
};

/** Mirrors the forward-only ordering enforced by `TrackerRepo.advance`. */
const STAGE_RANK: Record<ApplicationStage, number> = {
  saved: 0,
  preparing: 1,
  ready_to_apply: 2,
  applied: 3,
  interviewing: 4,
  archived: 5,
};

export type DiffChange = 'added' | 'updated' | 'removed' | 'unchanged';

export interface PreviewRow {
  label: string;
  before: string | null;
  after: string | null;
  change: DiffChange;
}

export interface DraftPreview {
  actionLabel: string;
  /** Human-readable before/after rows, in a stable order. */
  rows: PreviewRow[];
  /** Current state snapshot; null when approving would create it. */
  beforeJson: Record<string, unknown> | null;
  /** Exact persisted payload, unmodified. */
  afterJson: Record<string, unknown>;
  /** What the side effect will actually converge to (tracker only). */
  effectiveJson: Record<string, unknown> | null;
  notes: string[];
  warnings: string[];
}

function sameValue(before: string | null, after: string | null): boolean {
  return before === after;
}

function changeFor(before: string | null, after: string | null): DiffChange {
  if (before === null && after === null) return 'unchanged';
  if (before === null) return 'added';
  if (after === null) return 'removed';
  return sameValue(before, after) ? 'unchanged' : 'updated';
}

function trackerPreview(item: DraftQueueItem): DraftPreview {
  const payload = item.draft.payload as Extract<ActionDraftPayload, { action_type: 'tracker_upsert' }>;
  const current = item.tracker_entry;
  const proposedRank = STAGE_RANK[payload.stage];
  const forwardOnlyBlocked = current !== null && proposedRank < STAGE_RANK[current.stage];
  const effectiveStage = forwardOnlyBlocked ? current.stage : payload.stage;
  const effectiveNotes = payload.notes ?? current?.notes ?? null;
  const notesKept = payload.notes === null && (current?.notes ?? null) !== null;

  const stageBefore = current ? TRACKER_STAGE_LABEL[current.stage] : null;
  const stageAfter = TRACKER_STAGE_LABEL[effectiveStage];
  const notesBefore = current?.notes ?? null;
  const notesAfter = effectiveNotes;

  const rows: PreviewRow[] = [
    {
      label: 'Tracker entry',
      before: current ? 'Exists' : null,
      after: current ? 'Updated' : 'Created',
      change: current ? 'updated' : 'added',
    },
    {
      label: 'Stage',
      before: stageBefore,
      after: forwardOnlyBlocked ? `${stageAfter} (kept — forward-only)` : stageAfter,
      change: changeFor(stageBefore, stageAfter),
    },
    {
      label: 'Notes',
      before: notesBefore,
      after: notesKept ? `${notesAfter ?? ''} (kept)`.trim() : notesAfter,
      change: changeFor(notesBefore, notesAfter),
    },
  ];

  const warnings: string[] = [];
  if (forwardOnlyBlocked) {
    warnings.push(
      `This draft proposes “${TRACKER_STAGE_LABEL[payload.stage]}”, but the tracker never regresses: your current stage “${TRACKER_STAGE_LABEL[current.stage]}” is kept.`,
    );
  }

  const notes: string[] = [
    'Approving advances the single tracker entry for this opportunity and appends an immutable audit record.',
  ];
  if (notesKept) {
    notes.push('The payload has no notes, so your existing notes are preserved.');
  }

  return {
    actionLabel: ACTION_TYPE_LABEL.tracker_upsert,
    rows,
    beforeJson: current
      ? { stage: current.stage, notes: current.notes, updated_at: current.updated_at }
      : null,
    afterJson: payload as unknown as Record<string, unknown>,
    effectiveJson: { stage: effectiveStage, notes: effectiveNotes },
    notes,
    warnings,
  };
}

function calendarPreview(item: DraftQueueItem): DraftPreview {
  const payload = item.draft.payload as Extract<ActionDraftPayload, { action_type: 'calendar_block' }>;
  const rows: PreviewRow[] = [
    { label: 'Title', before: null, after: payload.title, change: 'added' },
    { label: 'Starts', before: null, after: formatDateTime(payload.start_at), change: 'added' },
    { label: 'Ends', before: null, after: formatDateTime(payload.end_at), change: 'added' },
    { label: 'Timezone', before: null, after: payload.timezone, change: 'added' },
    {
      label: 'Description',
      before: null,
      after: payload.description,
      change: payload.description ? 'added' : 'unchanged',
    },
  ];
  return {
    actionLabel: ACTION_TYPE_LABEL.calendar_block,
    rows,
    beforeJson: null,
    afterJson: payload as unknown as Record<string, unknown>,
    effectiveJson: null,
    notes: [
      'Approving writes a local calendar task served as a downloadable .ics invite. Nothing is pushed to a live calendar unless the operator opted in.',
    ],
    warnings: [],
  };
}

function sprintPreview(item: DraftQueueItem): DraftPreview {
  const payload = item.draft.payload as Extract<
    ActionDraftPayload,
    { action_type: 'contribution_sprint' }
  >;
  const plan = payload.plan;
  const rows: PreviewRow[] = [
    { label: 'Title', before: null, after: plan.title, change: 'added' },
    { label: 'Scope', before: null, after: plan.scope, change: 'added' },
    { label: 'Repo / topic', before: null, after: plan.repo_or_topic, change: 'added' },
    {
      label: 'Deliverables',
      before: null,
      after: plan.deliverables.join(' · '),
      change: plan.deliverables.length > 0 ? 'added' : 'unchanged',
    },
    {
      label: 'Estimate',
      before: null,
      after: `${plan.estimate_days}-day sprint`,
      change: 'added',
    },
    { label: 'Rationale', before: null, after: plan.rationale, change: 'added' },
  ];
  return {
    actionLabel: ACTION_TYPE_LABEL.contribution_sprint,
    rows,
    beforeJson: null,
    afterJson: payload as unknown as Record<string, unknown>,
    effectiveJson: null,
    notes: [
      'A contribution sprint is advisory: approving records your decision, but it creates no tracker entry or calendar task.',
    ],
    warnings: [
      'The approved-only executor fails closed for contribution sprints (`unsupported_action_type`), so approval will be recorded but no side effect is written.',
    ],
  };
}

/** Build the "what approval does" summary and exact JSON diff for one draft. */
export function buildDraftPreview(item: DraftQueueItem): DraftPreview {
  switch (item.draft.payload.action_type) {
    case 'tracker_upsert':
      return trackerPreview(item);
    case 'calendar_block':
      return calendarPreview(item);
    case 'contribution_sprint':
      return sprintPreview(item);
  }
}

// --------------------------------------------------------------------------
// Exact JSON diff
// --------------------------------------------------------------------------

export type JsonDiffKind = 'context' | 'added' | 'removed';

export interface JsonDiffLine {
  kind: JsonDiffKind;
  text: string;
}

export function prettyJson(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? 'null';
}

function splitJsonLines(value: unknown, empty: boolean): string[] {
  if (empty) return [];
  return prettyJson(value).split('\n');
}

const MAX_DIFF_PRODUCT = 400_000;

/**
 * Unified line diff between the current state and the exact proposed payload.
 * A small LCS keeps the output minimal; pathological inputs fall back to a
 * whole-block remove/add rather than spending unbounded work.
 */
export function jsonDiffLines(before: unknown | null, after: unknown): JsonDiffLine[] {
  const beforeLines = splitJsonLines(before, before === null);
  const afterLines = splitJsonLines(after, false);

  if (beforeLines.length * afterLines.length > MAX_DIFF_PRODUCT) {
    return [
      ...beforeLines.map((text) => ({ kind: 'removed' as const, text })),
      ...afterLines.map((text) => ({ kind: 'added' as const, text })),
    ];
  }

  const rows = beforeLines.length;
  const cols = afterLines.length;
  const table: number[][] = Array.from({ length: rows + 1 }, () => Array<number>(cols + 1).fill(0));
  for (let i = rows - 1; i >= 0; i -= 1) {
    const currentRow = table[i]!;
    const nextRow = table[i + 1]!;
    for (let j = cols - 1; j >= 0; j -= 1) {
      currentRow[j] =
        beforeLines[i] === afterLines[j]
          ? nextRow[j + 1]! + 1
          : Math.max(nextRow[j]!, currentRow[j + 1]!);
    }
  }

  const lines: JsonDiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < rows && j < cols) {
    if (beforeLines[i] === afterLines[j]) {
      lines.push({ kind: 'context', text: beforeLines[i]! });
      i += 1;
      j += 1;
    } else if (table[i + 1]![j]! >= table[i]![j + 1]!) {
      lines.push({ kind: 'removed', text: beforeLines[i]! });
      i += 1;
    } else {
      lines.push({ kind: 'added', text: afterLines[j]! });
      j += 1;
    }
  }
  while (i < rows) {
    lines.push({ kind: 'removed', text: beforeLines[i]! });
    i += 1;
  }
  while (j < cols) {
    lines.push({ kind: 'added', text: afterLines[j]! });
    j += 1;
  }
  return lines;
}

// --------------------------------------------------------------------------
// Decision feedback
// --------------------------------------------------------------------------

export type NoticeTone = 'success' | 'warning' | 'error' | 'info';

export interface DecisionNotice {
  tone: NoticeTone;
  message: string;
}

/** Honest one-line outcome for an approve/reject response. */
export function describeDecision(result: DraftDecisionResponse): DecisionNotice {
  const label = ACTION_TYPE_LABEL[result.draft.action_type];

  if (result.decision === 'rejected') {
    return {
      tone: 'info',
      message: `Rejected ${label.toLowerCase()} — the run resumed and no side effect was written.`,
    };
  }

  const execution = result.execution;
  if (execution === null) {
    return {
      tone: 'warning',
      message: result.already_processed
        ? 'This approval was already recorded; nothing ran twice.'
        : `Approved ${label.toLowerCase()}, but no executable side effect was materialized.`,
    };
  }

  const replay = result.already_processed ? ' Already processed — nothing ran twice.' : '';
  switch (execution.outcome) {
    case 'executed': {
      const audit = execution.audit_log_id ? ` (audit ${shortId(execution.audit_log_id)})` : '';
      const calendar = execution.calendar_task_id ? ' Calendar invite is ready.' : '';
      return {
        tone: 'success',
        message: `Approved and executed: ${label.toLowerCase()}${audit}.${calendar}${replay}`,
      };
    }
    case 'already_executed':
      return {
        tone: 'success',
        message: `Approved — this side effect was already in place; no duplicate was written.${replay}`,
      };
    case 'failed':
      return {
        tone: 'error',
        message: `Approved, but execution failed (${execution.error_code ?? 'unknown'}): ${
          execution.error_message ?? 'no further detail was recorded.'
        }${replay}`,
      };
  }
}
