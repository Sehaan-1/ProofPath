import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiProblemError, api } from '../lib/api';
import { sampleRunMetrics } from '../test/fixtures';
import { RunMetricsView } from './RunMetricsView';

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>();
  return {
    ...actual,
    api: {
      listAnalysisRuns: vi.fn(),
      health: vi.fn(),
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listAnalysisRuns).mockResolvedValue(sampleRunMetrics);
});

describe('RunMetricsView (3.1.2b)', () => {
  it('renders status, latency, tokens, cost, and trace deep links per run', async () => {
    render(<RunMetricsView />);

    expect(await screen.findByRole('heading', { name: /Run history/ })).toBeTruthy();
    expect(vi.mocked(api.listAnalysisRuns)).toHaveBeenCalledWith({ limit: 50 });

    // Table headers make every metric explicit.
    for (const header of ['Run', 'Opportunity', 'Status', 'Latency', 'Tokens', 'Est. cost', 'Trace']) {
      expect(screen.getByRole('columnheader', { name: header })).toBeTruthy();
    }

    // Status labels appear in both the summary strip and the table rows.
    expect(screen.getAllByText('Awaiting approval').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Failed').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('2.48 s')).toBeTruthy();
    expect(screen.getAllByText('15,320').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('$0.0184').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('900 ms')).toBeTruthy();

    // Deep link goes straight to the persisted Langfuse trace in a new tab.
    const traceLink = screen.getByRole('link', { name: /View trace/ });
    expect(traceLink.getAttribute('href')).toBe(
      'https://cloud.langfuse.com/project/proj_01/traces/0123456789abcdef0123456789abcdef',
    );
    expect(traceLink.getAttribute('target')).toBe('_blank');
    expect(traceLink.getAttribute('rel')).toBe('noopener noreferrer');

    // Totals strip mirrors the displayed rows.
    expect(screen.getByText('Runs')).toBeTruthy();
    expect(screen.getAllByText('2').length).toBeGreaterThanOrEqual(1);
  });

  it('shows a trace id with an honest "tracing off" hint when no link exists', async () => {
    vi.mocked(api.listAnalysisRuns).mockResolvedValue([
      {
        ...sampleRunMetrics[0]!,
        trace_url: null,
      },
    ]);
    render(<RunMetricsView />);

    expect(await screen.findByText(/tracing off/)).toBeTruthy();
    expect(screen.getByText(/0123456789ab/)).toBeTruthy();
    expect(screen.queryByRole('link', { name: /View trace/ })).toBeNull();
  });

  it('renders an empty history without fabricating rows', async () => {
    vi.mocked(api.listAnalysisRuns).mockResolvedValue([]);
    render(<RunMetricsView />);

    expect(await screen.findByText('No analysis runs yet')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open the Analysis Report' })).toBeTruthy();
  });

  it('offers a retry after a load failure', async () => {
    vi.mocked(api.listAnalysisRuns).mockRejectedValue(
      new ApiProblemError(502, 'Bad Gateway', 'The ProofPath API is unreachable.'),
    );
    render(<RunMetricsView />);

    expect(await screen.findByText('The ProofPath API is unreachable.')).toBeTruthy();
    const retry = screen.getByRole('button', { name: 'Try again' });
    fireEvent.click(retry);
    await waitFor(() => expect(vi.mocked(api.listAnalysisRuns)).toHaveBeenCalledTimes(2));
  });
});
