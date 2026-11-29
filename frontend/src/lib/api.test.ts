import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiNetworkError, ApiProblemError, api, describeError } from './api';

const jsonResponse = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('apiFetch error handling', () => {
  it('parses RFC-7807 problem+json bodies into ApiProblemError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(409, {
          type: 'about:blank',
          title: 'Conflict',
          status: 409,
          detail: 'Evidence URI already exists with different content.',
          instance: '/api/v1/evidence/ingest/text',
        }),
      ),
    );
    const error = await api.listEvidenceSources().catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiProblemError);
    expect((error as ApiProblemError).status).toBe(409);
    expect((error as ApiProblemError).detail).toBe(
      'Evidence URI already exists with different content.',
    );
    expect(describeError(error)).toBe('Evidence URI already exists with different content.');
  });

  it('surfaces 422 violation metadata from the errors extension', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse(422, {
          title: 'Unprocessable Content',
          status: 422,
          detail: 'Request validation failed.',
          errors: [{ location: ['body', 'title'], code: 'missing' }],
        }),
      ),
    );
    const error = (await api.listEvidenceSources().catch((caught: unknown) => caught)) as ApiProblemError;
    expect(error).toBeInstanceOf(ApiProblemError);
    expect(error.violations).toEqual([{ location: ['body', 'title'], code: 'missing' }]);
  });

  it('falls back gracefully when the error body is not problem+json', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('boom', { status: 500 })));
    const error = (await api.listEvidenceSources().catch((caught: unknown) => caught)) as ApiProblemError;
    expect(error).toBeInstanceOf(ApiProblemError);
    expect(error.status).toBe(500);
    expect(error.detail).toContain('500');
  });

  it('raises ApiNetworkError when the backend is unreachable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('fetch failed');
      }),
    );
    const error = await api.listEvidenceSources().catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiNetworkError);
    expect(describeError(error)).toContain('ProofPath API');
  });
});

describe('request construction', () => {
  it('calls same-origin relative URLs, never absolute hosts', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) => jsonResponse(200, []));
    vi.stubGlobal('fetch', fetchMock);
    await api.listEvidenceSources({ sourceType: 'github_repo', limit: 5 });
    const [url] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toBe('/api/v1/evidence/sources?source_type=github_repo&limit=5');
  });

  it('batches cited-chunk lookups into groups of at most 32 ids', async () => {
    const ids = Array.from({ length: 70 }, (_, index) => `chunk-${index}`);
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const idParam = new URLSearchParams(url.split('?')[1] ?? '').get('ids') ?? '';
      const batch = idParam.split(',').filter(Boolean);
      return jsonResponse(
        200,
        batch.map((id) => ({
          chunk_id: id,
          source_id: 'source-1',
          canonical_uri: 'file:///resume.md',
          content: `payload ${id}`,
          section_label: null,
          source_type: 'resume',
          source_title: 'Resume',
          chunk_index: 0,
          score: null,
          token_count: 10,
        })),
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    const chunks = await api.fetchCitedChunks([...ids, ...ids.slice(0, 5)]);
    expect(fetchMock).toHaveBeenCalledTimes(3); // 32 + 32 + 6, deduplicated input
    expect(chunks).toHaveLength(70);
    const firstCall = String(fetchMock.mock.calls[0]?.[0]);
    expect(firstCall.startsWith('/api/v1/evidence/chunks?ids=')).toBe(true);
  });
});
