import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiProblemError, api } from '../lib/api';
import type { DraftDecisionResponse } from '../types';
import {
  sampleDraftQueue,
  sampleSprintDraftItem,
  sampleTrackerDraftItem,
} from '../test/fixtures';
import { ApprovalQueueView } from './ApprovalQueueView';

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>();
  return {
    ...actual,
    api: {
      listDraftQueue: vi.fn(),
      approveDraft: vi.fn(),
      rejectDraft: vi.fn(),
      health: vi.fn(),
    },
  };
});

const decision = (overrides: Partial<DraftDecisionResponse> = {}): DraftDecisionResponse => ({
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
  ...overrides,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listDraftQueue).mockResolvedValue(sampleDraftQueue);
  vi.mocked(api.approveDraft).mockResolvedValue(decision());
  vi.mocked(api.rejectDraft).mockResolvedValue(
    decision({ decision: 'rejected', execution: null }),
  );
});

describe('ApprovalQueueView (3.1.2a)', () => {
  it('renders pending drafts with the semantic diff and exact JSON preview', async () => {
    render(<ApprovalQueueView />);

    expect(
      (await screen.findAllByRole('heading', { name: /Software Engineer, AI/ })).length,
    ).toBe(2);
    expect(vi.mocked(api.listDraftQueue)).toHaveBeenCalledWith({
      status: 'pending_approval',
      limit: 50,
    });

    // Action type + draft status are both named, never color-only.
    expect(screen.getByText('Tracker update')).toBeTruthy();
    expect(screen.getAllByText('Awaiting approval')).toHaveLength(2);
    expect(screen.getByText('Contribution sprint')).toBeTruthy();

    // Human-readable before/after rows.
    expect(screen.getByText('Saved')).toBeTruthy();
    expect(screen.getByText(/Preparing/)).toBeTruthy();
    expect(screen.getAllByText(/Referred by a friend/).length).toBeGreaterThanOrEqual(1);

    // Exact persisted payload is rendered as a real JSON diff.
    const trackerDiff = screen.getByLabelText(/JSON diff for the tracker update draft/);
    expect(trackerDiff.textContent).toContain('"stage": "saved"');
    expect(trackerDiff.textContent).toContain('"stage": "preparing"');
    expect(trackerDiff.textContent).toContain('"opportunity_id": "opp-1"');

    // Advisory drafts say so up front.
    expect(screen.getByText(/unsupported_action_type/)).toBeTruthy();
    expect(screen.getAllByText(/advisory/i).length).toBeGreaterThanOrEqual(1);
  });

  it('approves through the decision API and reports the executed side effect', async () => {
    render(<ApprovalQueueView />);
    const approve = await screen.findByRole('button', {
      name: /^Approve tracker update for Software Engineer, AI/,
    });

    fireEvent.click(approve);

    await waitFor(() =>
      expect(vi.mocked(api.approveDraft)).toHaveBeenCalledWith(sampleTrackerDraftItem.draft.id),
    );
    expect(await screen.findByText(/Approved and executed/)).toBeTruthy();
    expect(screen.getByText(/55555555/)).toBeTruthy();
    // The queue refetches after a decision so decided drafts disappear.
    await waitFor(() => expect(vi.mocked(api.listDraftQueue)).toHaveBeenCalledTimes(2));
  });

  it('rejects through the decision API without claiming a side effect', async () => {
    render(<ApprovalQueueView />);
    const reject = await screen.findByRole('button', { name: /^Reject tracker update/ });

    fireEvent.click(reject);

    await waitFor(() =>
      expect(vi.mocked(api.rejectDraft)).toHaveBeenCalledWith(sampleTrackerDraftItem.draft.id),
    );
    expect(await screen.findByText(/Rejected tracker update/)).toBeTruthy();
    expect(vi.mocked(api.approveDraft)).not.toHaveBeenCalled();
  });

  it('surfaces a failed execution honestly', async () => {
    vi.mocked(api.approveDraft).mockResolvedValue(
      decision({
        draft: sampleSprintDraftItem.draft,
        execution: {
          draft_id: sampleSprintDraftItem.draft.id,
          action_type: 'contribution_sprint',
          outcome: 'failed',
          approved_at: '2026-11-29T10:00:00Z',
          executed_at: null,
          audit_log_id: '66666666-6666-4666-8666-666666666666',
          calendar_task_id: null,
          error_code: 'unsupported_action_type',
          error_message: 'Contribution sprints have no side effect.',
        },
      }),
    );
    render(<ApprovalQueueView />);
    const approve = await screen.findByRole('button', {
      name: /^Approve contribution sprint/,
    });

    fireEvent.click(approve);

    expect(await screen.findByText(/execution failed \(unsupported_action_type\)/)).toBeTruthy();
    expect(screen.getByText(/Contribution sprints have no side effect/)).toBeTruthy();
  });

  it('shows a decision error from the API as an alert', async () => {
    vi.mocked(api.approveDraft).mockRejectedValue(
      new ApiProblemError(503, 'Service Unavailable', 'Analysis model is not configured.'),
    );
    render(<ApprovalQueueView />);
    fireEvent.click(
      await screen.findByRole('button', { name: /^Approve tracker update/ }),
    );

    expect(await screen.findByText('Analysis model is not configured.')).toBeTruthy();
  });

  it('renders an empty queue without inventing drafts', async () => {
    vi.mocked(api.listDraftQueue).mockResolvedValue([]);
    render(<ApprovalQueueView />);

    expect(await screen.findByText('Nothing is waiting for approval')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open the Analysis Report' })).toBeTruthy();
  });

  it('renders a load failure with a retry action', async () => {
    vi.mocked(api.listDraftQueue).mockRejectedValue(
      new ApiProblemError(502, 'Bad Gateway', 'The ProofPath API is unreachable.'),
    );
    render(<ApprovalQueueView />);

    expect(await screen.findByText('The ProofPath API is unreachable.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});
