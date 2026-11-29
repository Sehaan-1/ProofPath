import { describe, expect, it } from 'vitest';
import {
  buildDraftPreview,
  describeDecision,
  jsonDiffLines,
  prettyJson,
} from './draftPreview';
import type { DraftDecisionResponse, DraftQueueItem } from '../types';
import { sampleSprintDraftItem, sampleTrackerDraftItem } from '../test/fixtures';

const trackerItem = (overrides: Partial<DraftQueueItem> = {}): DraftQueueItem => ({
  ...sampleTrackerDraftItem,
  ...overrides,
});

describe('buildDraftPreview — tracker_upsert', () => {
  it('previews a brand-new tracker entry as additions', () => {
    const preview = buildDraftPreview(trackerItem({ tracker_entry: null }));

    expect(preview.beforeJson).toBeNull();
    expect(preview.afterJson).toEqual(sampleTrackerDraftItem.draft.payload);
    expect(preview.effectiveJson).toEqual({
      stage: 'preparing',
      notes: 'Prepare a SAP gap-closing demo before applying.',
    });
    expect(preview.rows.find((row) => row.label === 'Tracker entry')).toMatchObject({
      before: null,
      after: 'Created',
      change: 'added',
    });
    expect(preview.rows.find((row) => row.label === 'Stage')).toMatchObject({
      before: null,
      after: 'Preparing',
      change: 'added',
    });
    expect(preview.warnings).toEqual([]);
  });

  it('diffs an existing tracker row against the proposed stage and notes', () => {
    const preview = buildDraftPreview(sampleTrackerDraftItem);
    const stage = preview.rows.find((row) => row.label === 'Stage');
    const notes = preview.rows.find((row) => row.label === 'Notes');

    expect(preview.beforeJson).toMatchObject({ stage: 'saved', notes: 'Referred by a friend' });
    expect(stage).toMatchObject({ before: 'Saved', after: 'Preparing', change: 'updated' });
    expect(notes).toMatchObject({
      before: 'Referred by a friend',
      after: 'Prepare a SAP gap-closing demo before applying.',
      change: 'updated',
    });
  });

  it('honors the forward-only tracker stage and preserves existing notes', () => {
    const item = trackerItem({
      tracker_entry: {
        stage: 'applied',
        notes: 'Referred by a friend',
        updated_at: '2026-11-27T09:00:00Z',
      },
      draft: {
        ...sampleTrackerDraftItem.draft,
        payload: {
          action_type: 'tracker_upsert',
          opportunity_id: 'opp-1',
          stage: 'preparing',
          notes: null,
        },
      },
    });
    const preview = buildDraftPreview(item);

    expect(preview.effectiveJson).toEqual({ stage: 'applied', notes: 'Referred by a friend' });
    expect(preview.rows.find((row) => row.label === 'Stage')).toMatchObject({
      before: 'Applied',
      after: 'Applied (kept — forward-only)',
      change: 'unchanged',
    });
    expect(preview.rows.find((row) => row.label === 'Notes')).toMatchObject({
      before: 'Referred by a friend',
      after: 'Referred by a friend (kept)',
      change: 'unchanged',
    });
    expect(preview.warnings[0]).toMatch(/never regresses/);
    expect(preview.notes).toContain('The payload has no notes, so your existing notes are preserved.');
  });
});

describe('buildDraftPreview — other action types', () => {
  it('warns that contribution sprints are advisory and fail closed on execution', () => {
    const preview = buildDraftPreview(sampleSprintDraftItem);

    expect(preview.beforeJson).toBeNull();
    expect(preview.rows.map((row) => row.label)).toContain('Deliverables');
    expect(preview.warnings.join(' ')).toMatch(/unsupported_action_type/);
    expect(preview.notes.join(' ')).toMatch(/advisory/);
  });

  it('previews a calendar block as a new local task', () => {
    const item: DraftQueueItem = {
      ...sampleTrackerDraftItem,
      draft: {
        ...sampleTrackerDraftItem.draft,
        action_type: 'calendar_block',
        payload: {
          action_type: 'calendar_block',
          title: 'SAP demo prep',
          start_at: '2026-12-01T09:00:00Z',
          end_at: '2026-12-01T11:00:00Z',
          description: 'Wire the OData client into the demo.',
          timezone: 'UTC',
        },
      },
    };
    const preview = buildDraftPreview(item);

    expect(preview.beforeJson).toBeNull();
    expect(preview.rows.find((row) => row.label === 'Title')).toMatchObject({
      after: 'SAP demo prep',
      change: 'added',
    });
    expect(preview.notes.join(' ')).toMatch(/downloadable \.ics invite/);
  });
});

describe('jsonDiffLines', () => {
  it('marks every payload line as added when there is no current state', () => {
    const lines = jsonDiffLines(null, { stage: 'preparing' });

    expect(lines).toEqual([
      { kind: 'added', text: '{' },
      { kind: 'added', text: '  "stage": "preparing"' },
      { kind: 'added', text: '}' },
    ]);
  });

  it('emits removed and added lines around the change', () => {
    const lines = jsonDiffLines(
      { stage: 'saved', notes: 'keep me' },
      { stage: 'preparing', notes: 'keep me' },
    );

    expect(lines.filter((line) => line.kind === 'removed')).toEqual([
      { kind: 'removed', text: '  "stage": "saved",' },
    ]);
    expect(lines.filter((line) => line.kind === 'added')).toEqual([
      { kind: 'added', text: '  "stage": "preparing",' },
    ]);
    expect(lines.some((line) => line.kind === 'context' && line.text.includes('keep me'))).toBe(true);
  });

  it('pretty-prints the exact persisted payload', () => {
    expect(prettyJson({ a: 1 })).toBe('{\n  "a": 1\n}');
  });
});

describe('describeDecision', () => {
  const base: DraftDecisionResponse = {
    draft: sampleTrackerDraftItem.draft,
    decision: 'approved',
    already_processed: false,
    run_status: 'completed',
    thread_id: 'thread-abc',
    execution: {
      draft_id: sampleTrackerDraftItem.draft.id,
      action_type: 'tracker_upsert',
      outcome: 'executed',
      approved_at: '2026-11-29T10:00:00Z',
      executed_at: '2026-11-29T10:00:01Z',
      audit_log_id: '55555555-5555-4555-8555-555555555555',
      calendar_task_id: null,
      error_code: null,
      error_message: null,
    },
  };

  it('reports a rejection with no side effect', () => {
    const notice = describeDecision({
      ...base,
      decision: 'rejected',
      execution: null,
    });
    expect(notice.tone).toBe('info');
    expect(notice.message).toMatch(/no side effect was written/);
  });

  it('reports an executed approval with its audit id', () => {
    const notice = describeDecision(base);
    expect(notice.tone).toBe('success');
    expect(notice.message).toMatch(/Approved and executed/);
    expect(notice.message).toMatch(/55555555/);
  });

  it('reports a replayed execution without claiming a second write', () => {
    const notice = describeDecision({
      ...base,
      execution: { ...base.execution!, outcome: 'already_executed' },
    });
    expect(notice.message).toMatch(/no duplicate was written/);
  });

  it('surfaces a failed execution as an error with its code', () => {
    const notice = describeDecision({
      ...base,
      execution: {
        ...base.execution!,
        outcome: 'failed',
        executed_at: null,
        error_code: 'unsupported_action_type',
        error_message: 'contribution sprints have no side effect',
      },
    });
    expect(notice.tone).toBe('error');
    expect(notice.message).toMatch(/unsupported_action_type/);
  });

  it('does not pretend an advisory approval executed anything', () => {
    const notice = describeDecision({
      ...base,
      draft: sampleSprintDraftItem.draft,
      execution: null,
    });
    expect(notice.tone).toBe('warning');
    expect(notice.message).toMatch(/no executable side effect/);
  });
});
