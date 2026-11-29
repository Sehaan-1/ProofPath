import { isHttpUrl } from '../lib/report';
import type { ContributionSprintPlan, RequirementRecord } from '../types';
import { CheckIcon, ExternalLinkIcon, SprintIcon } from './Icon';

interface SprintCardProps {
  sprint: ContributionSprintPlan;
  /** Full requirement list — used to resolve the sprint's target gap ids. */
  requirements: RequirementRecord[];
}

/**
 * The contribution sprint the agent recommends closing the gap with. Rendered
 * read-only: the plan is persisted as a pending-approval action draft and
 * never executes without an explicit human decision.
 */
export function SprintCard({ sprint, requirements }: SprintCardProps) {
  const byId = new Map(requirements.map((requirement) => [requirement.id, requirement]));
  const targetLabels = sprint.target_gap_requirement_ids.map((id) => ({
    id,
    label: byId.get(id)?.entity ?? id.slice(0, 8),
  }));

  return (
    <section className="card sprint-card" aria-labelledby="contribution-sprint-title">
      <header className="card-header">
        <span className="card-icon card-icon--sprint" aria-hidden="true">
          <SprintIcon size={20} />
        </span>
        <div>
          <h3 id="contribution-sprint-title">Recommended contribution sprint</h3>
          <p className="card-subtitle">
            Scoped at {sprint.estimate_days} days against your highest-impact gap
            {targetLabels.length > 1 ? 's' : ''}. Not executed — approving the draft is a separate,
            explicit step.
          </p>
        </div>
        <span className="estimate-pill">{sprint.estimate_days}-day sprint</span>
      </header>

      <div className="sprint-body">
        <h4 className="sprint-title">{sprint.title}</h4>
        <p className="sprint-scope">{sprint.scope}</p>

        <dl className="sprint-facts">
          <div>
            <dt>Target repo / topic</dt>
            <dd>
              {isHttpUrl(sprint.repo_or_topic) ? (
                <a
                  className="canonical-link"
                  href={sprint.repo_or_topic}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  <span className="canonical-text">{sprint.repo_or_topic}</span>
                  <ExternalLinkIcon size={12} />
                  <span className="visually-hidden"> (opens in a new tab)</span>
                </a>
              ) : (
                <code>{sprint.repo_or_topic}</code>
              )}
            </dd>
          </div>
          <div>
            <dt>Closes gaps</dt>
            <dd>
              <span className="chip-row">
                {targetLabels.map((target) => (
                  <span key={target.id} className="chip chip--gap-target">
                    {target.label}
                  </span>
                ))}
              </span>
            </dd>
          </div>
        </dl>

        <div className="sprint-deliverables">
          <h5>Deliverables</h5>
          <ul>
            {sprint.deliverables.map((deliverable) => (
              <li key={deliverable}>
                <CheckIcon size={14} />
                <span>{deliverable}</span>
              </li>
            ))}
          </ul>
        </div>

        <p className="sprint-rationale">
          <span className="sprint-rationale-label">Why this sprint: </span>
          {sprint.rationale}
        </p>
      </div>
    </section>
  );
}
