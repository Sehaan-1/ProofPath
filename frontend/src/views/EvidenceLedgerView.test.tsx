import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../lib/api';
import { EvidenceLedgerView } from './EvidenceLedgerView';
import { sampleEvidenceSources } from '../test/fixtures';

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>();
  return {
    ...actual,
    api: {
      listEvidenceSources: vi.fn(),
      ingestText: vi.fn(),
      ingestFile: vi.fn(),
      ingestGitHub: vi.fn(),
      fetchCitedChunks: vi.fn(),
      health: vi.fn(),
    },
  };
});

beforeEach(() => {
  vi.mocked(api.listEvidenceSources).mockResolvedValue(sampleEvidenceSources);
});

describe('EvidenceLedgerView (3.1.1a)', () => {
  it('renders indexed sources with chunk counts and canonical links', async () => {
    render(<EvidenceLedgerView />);

    // GitHub source: title, chunk count, http link out to the canonical URI.
    expect(await screen.findByText('sehaan/proofpath')).toBeTruthy();
    expect(screen.getByText('31')).toBeTruthy();
    const repoLink = screen.getByRole('link', { name: /proofpath#readme/i });
    expect(repoLink.getAttribute('href')).toBe('https://github.com/sehaan/proofpath#readme');
    expect(repoLink.getAttribute('rel')).toContain('noopener');

    // File source: canonical URI is not http, so it renders inline with a copy button.
    expect(screen.getByText('Résumé — Sehaan')).toBeTruthy();
    expect(screen.getByText('12')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Copy canonical URI' })).toBeTruthy();
  });

  it('filters the ledger by evidence type', async () => {
    render(<EvidenceLedgerView />);
    await screen.findByText('sehaan/proofpath');

    fireEvent.change(screen.getByLabelText('Filter by evidence type'), {
      target: { value: 'github_repo' },
    });

    expect(screen.queryByText('Résumé — Sehaan')).toBeNull();
    expect(screen.getByText('sehaan/proofpath')).toBeTruthy();
  });

  it('shows an honest empty state when nothing is indexed', async () => {
    vi.mocked(api.listEvidenceSources).mockResolvedValue([]);
    render(<EvidenceLedgerView />);
    expect(await screen.findByText('No evidence indexed yet')).toBeTruthy();
  });

  it('shows the API error and retries on demand', async () => {
    vi.mocked(api.listEvidenceSources)
      .mockRejectedValueOnce(new Error('Could not reach the ProofPath API.'))
      .mockResolvedValueOnce(sampleEvidenceSources);
    render(<EvidenceLedgerView />);

    expect(await screen.findByRole('alert')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('sehaan/proofpath')).toBeTruthy();
  });

  it('ingests pasted text and refreshes the ledger', async () => {
    vi.mocked(api.listEvidenceSources).mockResolvedValue([]);
    vi.mocked(api.ingestText).mockResolvedValue({
      source_id: 'src-9',
      created: true,
      chunk_count: 3,
      content_sha256: 'c'.repeat(64),
      source_type: 'experience_note',
      canonical_uri: 'note://payments-migration',
    });
    render(<EvidenceLedgerView />);

    await screen.findByText('No evidence indexed yet');
    fireEvent.click(screen.getByRole('radio', { name: 'Paste text' }));
    fireEvent.change(screen.getByLabelText('Evidence type'), {
      target: { value: 'experience_note' },
    });
    fireEvent.change(screen.getByLabelText(/^Title/), {
      target: { value: 'Payments migration notes' },
    });
    fireEvent.change(screen.getByLabelText(/^Content/), {
      target: { value: 'Migrated the ledger schema to pgvector with HNSW indexes…' },
    });
    fireEvent.change(screen.getByLabelText(/^Canonical URI/), {
      target: { value: 'note://payments-migration' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Ingest text' }));

    expect(await screen.findByText(/Indexed “Payments migration notes”/)).toBeTruthy();
    await waitFor(() =>
      expect(api.ingestText).toHaveBeenCalledWith({
        title: 'Payments migration notes',
        content: 'Migrated the ledger schema to pgvector with HNSW indexes…',
        canonical_uri: 'note://payments-migration',
        source_type: 'experience_note',
      }),
    );
    // Initial load + post-ingest refresh.
    expect(vi.mocked(api.listEvidenceSources).mock.calls.length).toBeGreaterThanOrEqual(2);
  });
});
