import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { api, describeError } from '../lib/api';
import type { EvidenceSourceType, IngestResponse } from '../types';
import { FileTextIcon, RepoIcon } from './Icon';

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
const MAX_TEXT_CHARS = 500_000;
const MAX_TITLE_CHARS = 512;
const MAX_URI_CHARS = 2048;

type IngestMode = 'file' | 'text' | 'github';
type SourceKind = Extract<
  EvidenceSourceType,
  'resume' | 'readme' | 'experience_note' | 'certificate'
>;

interface IngestPanelProps {
  /** Called after a successful ingest so the ledger list can refetch. */
  onIngested: () => void;
}

const SOURCE_KIND_OPTIONS: { value: SourceKind; label: string }[] = [
  { value: 'resume', label: 'Résumé / CV' },
  { value: 'experience_note', label: 'Experience note' },
  { value: 'readme', label: 'Project README' },
  { value: 'certificate', label: 'Certificate' },
];

type Outcome =
  | { kind: 'success'; message: string; key: number }
  | { kind: 'error'; message: string; key: number };

function outcomeMessage(result: IngestResponse, titleHint: string): string {
  const verb = result.created ? 'Indexed' : 'Already indexed (SHA-256 match)';
  return `${verb} “${titleHint}” — ${result.chunk_count} chunk${
    result.chunk_count === 1 ? '' : 's'
  } stored at ${result.canonical_uri}`;
}

/**
 * 3.1.1a — Ingest form for local resume/notes (file upload or pasted text)
 * and GitHub repository URLs. Talks to `/api/v1/evidence/ingest/*`.
 */
export function IngestPanel({ onIngested }: IngestPanelProps) {
  const uid = useId();
  const [mode, setMode] = useState<IngestMode>('file');

  // Shared fields
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [canonicalUri, setCanonicalUri] = useState('');
  const [sourceKind, setSourceKind] = useState<SourceKind>('resume');
  const [repoUrl, setRepoUrl] = useState('');

  const [submitting, setSubmitting] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);

  const resetOutcome = () => setOutcome(null);

  const handleFileChange = (value: File | null) => {
    setFile(value);
    resetOutcome();
    if (value && !canonicalUri.trim()) {
      setCanonicalUri(`file:///${value.name}`);
    }
  };

  const finish = (result: IngestResponse, label: string) => {
    setOutcome({ kind: 'success', message: outcomeMessage(result, label), key: Date.now() });
    onIngested();
  };

  const fail = (error: unknown) => {
    setOutcome({ kind: 'error', message: describeError(error), key: Date.now() });
  };

  const submitFile = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!file) {
      setOutcome({ kind: 'error', message: 'Choose a .pdf, .md, or .txt file to index.', key: Date.now() });
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setOutcome({
        kind: 'error',
        message: `“${file.name}” is larger than the 5 MiB upload cap. Export a smaller file or paste its text instead.`,
        key: Date.now(),
      });
      return;
    }
    setSubmitting(true);
    resetOutcome();
    try {
      const result = await api.ingestFile(file, canonicalUri.trim(), sourceKind);
      finish(result, file.name);
      setFile(null);
      setCanonicalUri('');
      form.reset();
    } catch (error) {
      fail(error);
    } finally {
      setSubmitting(false);
    }
  };

  const submitText = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitting(true);
    resetOutcome();
    try {
      const result = await api.ingestText({
        title: title.trim(),
        content,
        canonical_uri: canonicalUri.trim(),
        source_type: sourceKind,
      });
      finish(result, title.trim());
      setTitle('');
      setContent('');
      setCanonicalUri('');
    } catch (error) {
      fail(error);
    } finally {
      setSubmitting(false);
    }
  };

  const submitGitHub = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = repoUrl.trim();
    if (!/^https:\/\/github\.com\/[^/\s]+\/[^/\s]+\/?$/i.test(trimmed)) {
      setOutcome({
        kind: 'error',
        message: 'Enter a full repository URL, e.g. https://github.com/owner/repo',
        key: Date.now(),
      });
      return;
    }
    setSubmitting(true);
    resetOutcome();
    try {
      const result = await api.ingestGitHub(trimmed);
      finish(result, trimmed);
      setRepoUrl('');
    } catch (error) {
      fail(error);
    } finally {
      setSubmitting(false);
    }
  };

  const outcomeRegion = outcome ? (
    <p
      key={outcome.key}
      className={`outcome outcome--${outcome.kind}`}
      role={outcome.kind === 'error' ? 'alert' : 'status'}
    >
      {outcome.message}
    </p>
  ) : null;

  return (
    <section className="card ingest-panel" aria-labelledby={`${uid}-title`}>
      <header className="card-header">
        <span className="card-icon" aria-hidden="true">
          <FileTextIcon size={20} />
        </span>
        <div>
          <h2 id={`${uid}-title`}>Ingest evidence</h2>
          <p className="card-subtitle">
            Resume, notes, READMEs, certificates, or a public GitHub repo. Content is hashed —
            re-ingesting an unchanged artifact deduplicates automatically.
          </p>
        </div>
      </header>

      <fieldset className="mode-picker">
        <legend>Source</legend>
        <div className="mode-options">
          {(
            [
              { value: 'file', label: 'Upload file' },
              { value: 'text', label: 'Paste text' },
              { value: 'github', label: 'GitHub repo' },
            ] as const
          ).map((option) => (
            <span key={option.value} className="mode-option">
              <input
                id={`${uid}-mode-${option.value}`}
                className="visually-hidden-input"
                type="radio"
                name={`${uid}-ingest-mode`}
                value={option.value}
                checked={mode === option.value}
                onChange={() => {
                  setMode(option.value);
                  resetOutcome();
                }}
              />
              <label htmlFor={`${uid}-mode-${option.value}`}>{option.label}</label>
            </span>
          ))}
        </div>
      </fieldset>

      {mode !== 'github' && (
        <div className="field field--row">
          <div className="field">
            <label className="field-label" htmlFor={`${uid}-kind`}>
              Evidence type
            </label>
            <select
              id={`${uid}-kind`}
              name="source_type"
              value={sourceKind}
              onChange={(event) => setSourceKind(event.target.value as SourceKind)}
            >
              {SOURCE_KIND_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="field-label" htmlFor={`${uid}-uri`}>
              Canonical URI <span aria-hidden="true">*</span>
            </label>
            <input
              id={`${uid}-uri`}
              name="canonical_uri"
              type="text"
              required
              maxLength={MAX_URI_CHARS}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-describedby={`${uid}-uri-hint`}
              placeholder="file:///~/resume.md"
              value={canonicalUri}
              onChange={(event) => setCanonicalUri(event.target.value)}
            />
            <span className="field-hint" id={`${uid}-uri-hint`}>
              Stable provenance link shown on every citation (e.g.{' '}
              <code>file:///home/you/notes.md</code>).
            </span>
          </div>
        </div>
      )}

      {mode === 'file' && (
        <form className="ingest-form" onSubmit={submitFile} aria-label="Upload an evidence file">
          <div className="field">
            <label className="field-label" htmlFor={`${uid}-file`}>
              Document <span aria-hidden="true">*</span>
            </label>
            <input
              id={`${uid}-file`}
              name="file"
              type="file"
              required
              accept=".pdf,.md,.markdown,.txt"
              aria-describedby={`${uid}-file-hint`}
              onChange={(event) => handleFileChange(event.target.files?.[0] ?? null)}
            />
            <span className="field-hint" id={`${uid}-file-hint`}>
              PDF, Markdown, or plain text — up to 5 MiB. The title is taken from the filename.
            </span>
          </div>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? 'Indexing…' : 'Ingest file'}
          </button>
        </form>
      )}

      {mode === 'text' && (
        <form className="ingest-form" onSubmit={submitText} aria-label="Paste evidence text">
          <div className="field">
            <label className="field-label" htmlFor={`${uid}-text-title`}>
              Title <span aria-hidden="true">*</span>
            </label>
            <input
              id={`${uid}-text-title`}
              name="title"
              type="text"
              required
              maxLength={MAX_TITLE_CHARS}
              autoComplete="off"
              placeholder="API design notes — payments migration"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="field">
            <label className="field-label" htmlFor={`${uid}-text-content`}>
              Content <span aria-hidden="true">*</span>
            </label>
            <textarea
              id={`${uid}-text-content`}
              name="content"
              required
              rows={9}
              maxLength={MAX_TEXT_CHARS}
              spellCheck={false}
              placeholder="Paste the notes or résumé section here…"
              value={content}
              onChange={(event) => setContent(event.target.value)}
            />
            <span className="field-hint">
              Section-aware chunking keeps Experience / Projects / Skills headings as anchors.
            </span>
          </div>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? 'Indexing…' : 'Ingest text'}
          </button>
        </form>
      )}

      {mode === 'github' && (
        <form className="ingest-form" onSubmit={submitGitHub} aria-label="Ingest a GitHub repository">
          <div className="field">
            <label className="field-label" htmlFor={`${uid}-repo`}>
              Repository URL <span aria-hidden="true">*</span>
            </label>
            <input
              id={`${uid}-repo`}
              name="repo_url"
              type="url"
              required
              inputMode="url"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-describedby={`${uid}-repo-hint`}
              placeholder="https://github.com/owner/repo"
              value={repoUrl}
              onChange={(event) => setRepoUrl(event.target.value)}
            />
            <span className="field-hint" id={`${uid}-repo-hint`}>
              Public repos only (or private ones visible to your <code>GITHUB_TOKEN</code>). Fetches
              README, languages, releases, and recent PRs — this runs synchronously and can take a
              minute.
            </span>
          </div>
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? (
              'Fetching from GitHub…'
            ) : (
              <>
                <RepoIcon size={16} /> Ingest repository
              </>
            )}
          </button>
        </form>
      )}

      {outcomeRegion}
    </section>
  );
}
