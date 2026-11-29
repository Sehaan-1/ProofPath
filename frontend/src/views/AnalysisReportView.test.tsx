import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiProblemError, api } from '../lib/api';
import { sampleAnalysisReport, sampleOpportunityDetail, sampleOpportunitySummary } from '../test/fixtures';
import { sampleEvidenceSnippet } from '../test/fixtures';
import { AnalysisReportView } from './AnalysisReportView';

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>();
  return {
    ...actual,
    api: {
      listOpportunities: vi.fn(),
      getOpportunity: vi.fn(),
      createOpportunity: vi.fn(),
      listOpportunityAnalyses: vi.fn(),
      runAnalysis: vi.fn(),
      runAnalysisInBackground: vi.fn(),
      getJob: vi.fn(),
      getAnalysis: vi.fn(),
      fetchCitedChunks: vi.fn(),
      health: vi.fn(),
    },
  };
});

beforeEach(() => {
  vi.mocked(api.listOpportunities).mockResolvedValue([sampleOpportunitySummary]);
  vi.mocked(api.getOpportunity).mockResolvedValue(sampleOpportunityDetail);
  vi.mocked(api.listOpportunityAnalyses).mockResolvedValue([]);
  vi.mocked(api.runAnalysis).mockResolvedValue(sampleAnalysisReport);
  vi.mocked(api.fetchCitedChunks).mockResolvedValue([sampleEvidenceSnippet]);
});

const selectOpportunityAndRun = async () => {
  render(<AnalysisReportView />);
  const select = await screen.findByLabelText('Opportunity');
  fireEvent.change(select, { target: { value: 'opp-1' } });
  await screen.findByText('Must-have');
  fireEvent.click(screen.getByRole('button', { name: 'Run analysis' }));
  await screen.findByRole('heading', {
    level: 2,
    name: 'Software Engineer, AI · Palo Alto Networks',
  });
};

describe('AnalysisReportView (3.1.1b)', () => {
  it('loads the report and groups verdicts into Supported / Partial / Unsupported', async () => {
    await selectOpportunityAndRun();

    expect(vi.mocked(api.fetchCitedChunks)).toHaveBeenCalledWith(['chunk-1']);

    // Summary strip: one supported, zero partial, one unsupported.
    expect(screen.getByRole('button', { name: /1\s*Supported/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /0\s*Partial/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /1\s*Unsupported/ })).toBeTruthy();

    // Group headings exist with counts.
    expect(screen.getByRole('heading', { name: /Supported/ })).toBeTruthy();
    expect(screen.getByRole('heading', { name: /Unsupported \(Gap\)/ })).toBeTruthy();

    // Claims render with their entities (requirement chip + verdict entity).
    expect(screen.getAllByText('SAP S/4HANA').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/No owned evidence mentions SAP S\/4HANA/)).toBeTruthy();

    // Injection + policy downgrade banners from the report are surfaced.
    expect(screen.getByText(/Prompt-injection patterns were detected/)).toBeTruthy();
    expect(screen.getByText(/rewrote 1 ungrounded verdict/)).toBeTruthy();

    // The recommended contribution sprint renders with its estimate and gap chip.
    expect(screen.getByText('SAP S/4HANA sandbox integration')).toBeTruthy();
    expect(screen.getByText('4-day sprint')).toBeTruthy();
    expect(screen.getByRole('link', { name: /sap-lab/ }).getAttribute('href')).toBe(
      'https://github.com/sehaan/sap-lab',
    );

    // Pending drafts note — nothing executes without approval.
    expect(screen.getByText(/pending-approval draft/)).toBeTruthy();
  });

  it('expands source citations through the report-level expand/collapse-all', async () => {
    await selectOpportunityAndRun();

    // Citation contents render in the DOM (jsdom applies no layout hiding).
    expect(await screen.findByText(/React 19 and TypeScript/)).toBeTruthy();
    expect(screen.getByText(/87 tokens/)).toBeTruthy();
    const details = () => screen.getByText('1 citation').closest('details');
    expect(details()?.open).toBe(false);

    const expandAll = screen.getByRole('button', { name: 'Expand all citations' });
    expect(expandAll.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(expandAll);
    expect(details()?.open).toBe(true);

    const collapseAll = screen.getByRole('button', { name: 'Collapse all citations' });
    expect(collapseAll.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(collapseAll);
    expect(details()?.open).toBe(false);
  });

  it('renders the 409 checkpoint problem honestly and offers a fresh run', async () => {
    vi.mocked(api.runAnalysis).mockRejectedValue(
      new ApiProblemError(
        409,
        'Conflict',
        'No validated output checkpoint; start a new analysis.',
      ),
    );
    render(<AnalysisReportView />);
    const select = await screen.findByLabelText('Opportunity');
    fireEvent.change(select, { target: { value: 'opp-1' } });
    await screen.findByText('Must-have');
    fireEvent.click(screen.getByRole('button', { name: 'Run analysis' }));

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/No validated output checkpoint/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Run a fresh analysis' })).toBeTruthy();
  });

  it('hides run controls until an opportunity is selected', async () => {
    render(<AnalysisReportView />);
    await screen.findByLabelText('Opportunity');
    const runButton = screen.getByRole('button', { name: 'Run analysis' }) as HTMLButtonElement;
    expect(runButton.disabled).toBe(true);
  });
});
