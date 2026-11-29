import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { api, describeError } from '../lib/api';
import {
  ACTION_TYPE_HINT,
  ACTION_TYPE_LABEL,
  DRAFT_STATUS_LABEL,
  buildDraftPreview,
  describeDecision,
  jsonDiffLines,
  prettyJson,
} from '../lib/draftPreview';
import type { DecisionNotice, DiffChange } from '../lib/draftPreview';
import { formatDateTime, shortId } from '../lib/report';
import type { DraftQueueItem } from '../types';
import { CopyButton } from '../components/CopyButton';
import { AlertTriangleIcon, CheckIcon, ClipboardListIcon, GapIcon, RefreshIcon } from '../components/Icon';

const CHANGE_LABEL: Record<DiffChange, string> = {
  added: 'Added',
  updated: 'Changed',
  removed: 'Removed',
  unchanged: 'Unchanged',
};

function changeText(change: DiffChange): string {
  return `${CHANGE_LABEL[change]}:`;
}

interface DraftCardProps {
  item: DraftQueueItem;
  /** This card's decision is in flight. */
  busy: boolean;
  /** Any card's decision is in flight; block a second concurrent decision. */
  disabled: boolean;
  onApprove: (item: DraftQueueItem) => void;
  onReject: (item: DraftQueueItem) => void;
}

/**
 * One pending draft: exact persisted payload as a JSON diff, the semantic
 * before/after summary, and the only two controls that can resolve it.
 */
function DraftCard({ item, busy, disabled, onApprove, onReject }: DraftCardProps) {
  const uid = useId();
  const preview = useMemo(() => buildDraftPreview(item), [item]);
  const diff = useMemo(
    () => jsonDiffLines(preview.beforeJson, preview.afterJson),
    [preview.beforeJson, preview.afterJson],
  );
  const actionLabel = ACTION_TYPE_LABEL[item.draft.action_type];
  const target = `${actionLabel.toLowerCase()} for ${item.opportunity.role_title} at ${item.opportunity.company}`;

  return (
    <article className="card draft-card" aria-labelledby={`${uid}-title`} aria-busy={busy}>
      <header className="draft-card-header">
        <div className="draft-card-badges">
          <span className={`type-badge type-badge--${item.draft.action_type}`}>{actionLabel}</span>
          <span className={`status-pill status-pill--${item.draft.status}`}>
            {DRAFT_STATUS_LABEL[item.draft.status]}
          </span>
        </div>
        <h2 id={`${uid}-title`}>
          {item.opportunity.role_title} <span className="draft-company">· {item.opportunity.company}</span>
        </h2>
        <p className="draft-card-meta">
          <span>
            Draft <code>{shortId(item.draft.id)}</code>
          </span>
          <span>
            Run <code>{shortId(item.draft.analysis_run_id)}</code>
          </span>
          <span>{formatDateTime(item.run_created_at)}</span>
        </p>
        <p className="draft-card-hint">{ACTION_TYPE_HINT[item.draft.action_type]}</p>
      </header>

      {preview.warnings.map((warning) => (
        <p key={warning} className="banner banner--warning" role="alert">
          <AlertTriangleIcon size={16} />
          <span>{warning}</span>
        </p>
      ))}

      <section className="draft-preview" aria-labelledby={`${uid}-effect`}>
        <h3 id={`${uid}-effect`}>What approval does</h3>
        <div className="table-wrapper">
          <table className="evidence-table draft-diff-table">
            <caption className="visually-hidden">
              Proposed change from the current state to the state after approval
            </caption>
            <thead>
              <tr>
                <th scope="col">Field</th>
                <th scope="col">Current</th>
                <th scope="col">After approval</th>
              </tr>
            </thead>
            <tbody>
              {preview.rows.map((row) => (
                <tr key={row.label}>
                  <th scope="row">{row.label}</th>
                  <td data-label="Current">
                    {row.before ?? <span className="draft-empty-value">—</span>}
                  </td>
                  <td data-label="After approval" className={`draft-change draft-change--${row.change}`}>
                    <span className="visually-hidden">{changeText(row.change)} </span>
                    {row.after ?? <span className="draft-empty-value">—</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ul className="draft-notes">
          {preview.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      </section>

      <details className="draft-json">
        <summary>
          Exact JSON diff
          <span className="field-hint-inline">
            {' '}
            — {preview.beforeJson ? 'current state → persisted payload' : 'new record → persisted payload'}
          </span>
        </summary>
        <div className="draft-json-body">
          <div className="draft-json-toolbar">
            <span className="field-hint">
              Payload is shown exactly as persisted. Lines marked <code>−</code> are the current
              state; <code>+</code> lines are what is proposed.
            </span>
            <CopyButton value={prettyJson(item.draft.payload)} label="Copy exact draft payload JSON" />
          </div>
          <pre
            className="json-diff"
            aria-label={`JSON diff for the ${actionLabel.toLowerCase()} draft`}
            tabIndex={0}
          >
            {diff.map((line, index) => (
              <span key={`${index}-${line.kind}`} className={`json-diff-line json-diff-line--${line.kind}`}>
                {line.kind === 'added' ? '+ ' : line.kind === 'removed' ? '- ' : '  '}
                {line.text}
                {'\n'}
              </span>
            ))}
          </pre>
          {preview.effectiveJson !== null && (
            <p className="field-hint draft-effective">
              Effective tracker state after approval:{' '}
              <code>{prettyJson(preview.effectiveJson)}</code>
            </p>
          )}
        </div>
      </details>

      <div className="draft-actions">
        <button
          type="button"
          className="btn btn-primary"
          aria-label={`Approve ${target}`}
          disabled={disabled}
          onClick={() => onApprove(item)}
        >
          <CheckIcon size={16} />
          {busy ? 'Approving…' : 'Approve'}
        </button>
        <button
          type="button"
          className="btn btn-ghost draft-reject"
          aria-label={`Reject ${target}`}
          disabled={disabled}
          onClick={() => onReject(item)}
        >
          <GapIcon size={16} />
          Reject
        </button>
        <span className="field-hint-inline">
          Approve is the only path that can materialize this side effect.
        </span>
      </div>
    </article>
  );
}

/**
 * 3.1.2a — Human Approval Queue. Pending action drafts render the exact JSON
 * payload plus a before/after diff, and can only be resolved by an explicit
 * Approve or Reject call. Nothing is auto-approved.
 */
export function ApprovalQueueView() {
  const [items, setItems] = useState<DraftQueueItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<DecisionNotice | null>(null);
  const requestSeq = useRef(0);

  const load = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const queue = await api.listDraftQueue({ status: 'pending_approval', limit: 50 });
      if (seq === requestSeq.current) setItems(queue);
    } catch (loadError) {
      if (seq === requestSeq.current) {
        setError(describeError(loadError));
        setItems((previous) => previous ?? []);
      }
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const decide = useCallback(
    async (item: DraftQueueItem, decision: 'approved' | 'rejected') => {
      if (busyId !== null) return;
      setBusyId(item.draft.id);
      setNotice(null);
      try {
        const result =
          decision === 'approved'
            ? await api.approveDraft(item.draft.id)
            : await api.rejectDraft(item.draft.id);
        setNotice(describeDecision(result));
        await load();
      } catch (decisionError) {
        setNotice({ tone: 'error', message: describeError(decisionError) });
      } finally {
        setBusyId(null);
      }
    },
    [busyId, load],
  );

  const counts = useMemo(() => {
    const base = { tracker_upsert: 0, calendar_block: 0, contribution_sprint: 0 };
    for (const item of items ?? []) base[item.draft.action_type] += 1;
    return base;
  }, [items]);

  return (
    <div className="container page">
      <div className="page-intro">
        <h1>Approval Queue</h1>
        <p>
          Every side effect the agent proposes stops here. Review the exact JSON payload and the
          before/after diff, then approve or reject — nothing runs on its own.
        </p>
      </div>

      <section
        className="card"
        aria-labelledby="queue-heading"
        aria-busy={loading || busyId !== null}
      >
        <header className="card-header">
          <span className="card-icon" aria-hidden="true">
            <ClipboardListIcon size={20} />
          </span>
          <div>
            <h2 id="queue-heading">
              Pending action drafts{' '}
              {items !== null && <span className="count-pill">{items.length}</span>}
            </h2>
            <p className="card-subtitle">
              Newest analysis run first. Approving is idempotent: a retry can never apply the same
              side effect twice.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-icon queue-refresh"
            onClick={() => void load()}
            aria-label="Refresh approval queue"
            disabled={loading || busyId !== null}
          >
            <RefreshIcon size={16} />
          </button>
        </header>

        {items !== null && items.length > 0 && (
          <dl className="metric-strip" aria-label="Pending drafts by action type">
            <div>
              <dt>Pending</dt>
              <dd>{items.length}</dd>
            </div>
            <div>
              <dt>Tracker updates</dt>
              <dd>{counts.tracker_upsert}</dd>
            </div>
            <div>
              <dt>Calendar blocks</dt>
              <dd>{counts.calendar_block}</dd>
            </div>
            <div>
              <dt>Contribution sprints</dt>
              <dd>{counts.contribution_sprint}</dd>
            </div>
          </dl>
        )}

        {notice !== null && (
          <div
            className={`outcome outcome--${
              notice.tone === 'error' ? 'error' : notice.tone === 'success' ? 'success' : 'notice'
            }`}
            role={notice.tone === 'error' ? 'alert' : 'status'}
          >
            {notice.message}
          </div>
        )}

        {error !== null && (
          <div className="panel-message panel-message--error" role="alert">
            <p>{error}</p>
            <button type="button" className="btn btn-ghost" onClick={() => void load()}>
              Try again
            </button>
          </div>
        )}

        {loading && items === null ? (
          <p className="panel-message" role="status">
            <span className="spinner" aria-hidden="true" /> Loading pending drafts…
          </p>
        ) : items !== null && items.length === 0 && error === null ? (
          <div className="panel-message panel-message--empty">
            <p className="empty-title">Nothing is waiting for approval</p>
            <p>
              Run an analysis to produce pending tracker, calendar, or sprint drafts. They will
              appear here and stay inert until you decide.
            </p>
            <p>
              <a className="canonical-link" href="#/analysis">
                Open the Analysis Report
              </a>
            </p>
          </div>
        ) : (
          <div className="draft-list">
            {(items ?? []).map((item) => (
              <DraftCard
                key={item.draft.id}
                item={item}
                busy={busyId === item.draft.id}
                disabled={busyId !== null}
                onApprove={(target) => void decide(target, 'approved')}
                onReject={(target) => void decide(target, 'rejected')}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
