"""Approval API for pending action drafts (Sub-part 2.1.2a).

Listing is a read and rejecting never writes user data. Approving records the
decision, finishes the paused run, and then hands the approved draft to the
approved-only executors (Sub-slice 2.1.3), which materialize the tracker/calendar
side effect and the immutable audit record; the response reports that as
``execution``.

Approving is idempotent (Sub-part 2.1.2b): the same request re-sent after a
timeout, a retry, or a concurrent duplicate returns ``200`` with
``already_processed=true`` and the same ``approved_at``. It never applies the
decision twice, so it can never create a second tracker entry or calendar block.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from proofpath.api.routes import Session
from proofpath.approvals import (
    DraftConflictError,
    DraftDecisionResult,
    DraftNotFoundError,
    decide_draft,
    decision_response,
)
from proofpath.db.models import ActionDraftStatus, ActionType
from proofpath.db.repositories.draft import DraftDecision, DraftRepo, draft_record
from proofpath.db.repositories.tracker import TrackerRepo
from proofpath.graph.dependencies import GraphDependenciesError, create_graph_dependencies
from proofpath.schemas.actions import (
    ActionDraftRecord,
    DraftDecisionResponse,
    DraftOpportunityContext,
    DraftQueueItem,
    DraftTrackerSnapshot,
)

router = APIRouter(prefix="/api/v1", tags=["drafts"])


@router.get("/drafts", response_model=list[ActionDraftRecord])
async def list_drafts(
    session: Session,
    status: Annotated[ActionDraftStatus | None, Query()] = None,
    analysis_run_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ActionDraftRecord]:
    """List action drafts, typically `?status=pending_approval` for the review queue."""
    rows = await DraftRepo(session).list_drafts(
        status=status,
        analysis_run_id=analysis_run_id,
        limit=limit,
        offset=offset,
    )
    return [draft_record(row) for row in rows]


@router.get("/drafts/queue", response_model=list[DraftQueueItem])
async def list_draft_queue(
    session: Session,
    status: Annotated[ActionDraftStatus, Query()] = ActionDraftStatus.PENDING_APPROVAL,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DraftQueueItem]:
    """List drafts with opportunity context and current tracker state.

    Backs the human approval queue (Sub-part 3.1.2a): the client renders the
    exact persisted payload as a before/after diff and only then calls
    `/drafts/{id}/approve` or `/reject`. Reads only; no decision is made here.
    """
    rows = await DraftRepo(session).list_queue_rows(status=status, limit=limit, offset=offset)
    tracked_opportunity_ids = {
        run.opportunity_id
        for draft, run, _opportunity in rows
        if draft.action_type is ActionType.TRACKER_UPSERT
    }
    tracker_by_opportunity = {
        tracker.opportunity_id: tracker
        for tracker in await TrackerRepo(session).get_many_by_opportunity_ids(
            tracked_opportunity_ids
        )
    }
    items: list[DraftQueueItem] = []
    for draft, run, opportunity in rows:
        tracker = (
            tracker_by_opportunity.get(run.opportunity_id)
            if draft.action_type is ActionType.TRACKER_UPSERT
            else None
        )
        items.append(
            DraftQueueItem(
                draft=draft_record(draft),
                run_status=run.status,
                run_created_at=run.created_at,
                opportunity=DraftOpportunityContext(
                    id=opportunity.id,
                    company=opportunity.company,
                    role_title=opportunity.role_title,
                    source_url=opportunity.source_url,
                ),
                tracker_entry=(
                    DraftTrackerSnapshot(
                        stage=tracker.stage,
                        notes=tracker.notes,
                        updated_at=tracker.updated_at,
                    )
                    if tracker is not None
                    else None
                ),
            )
        )
    return items


async def _decide(
    draft_id: uuid.UUID, *, decision: DraftDecision, request: Request
) -> DraftDecisionResult:
    """Shared approve/reject flow: validate wiring, then commit the decision."""
    settings = request.app.state.settings
    try:
        dependencies = create_graph_dependencies(settings)
    except GraphDependenciesError as exc:
        # Fail before writing anything: the caller can retry once configured.
        raise HTTPException(503, "Analysis model is not configured.") from exc
    try:
        return await decide_draft(
            draft_id=draft_id,
            decision=decision,
            session_factory=request.app.state.session_factory,
            checkpointer=request.app.state.checkpointer,
            settings=settings,
            dependencies=dependencies,
        )
    except DraftNotFoundError as exc:
        raise HTTPException(404, "Action draft not found.") from exc
    except DraftConflictError as exc:
        raise HTTPException(409, "Action draft was already decided differently.") from exc


@router.post("/drafts/{draft_id}/approve", response_model=DraftDecisionResponse)
async def approve_draft(draft_id: uuid.UUID, request: Request) -> DraftDecisionResponse:
    """Approve one pending draft and resume its run on the bound `thread_id`."""
    return decision_response(await _decide(draft_id, decision="approved", request=request))


@router.post("/drafts/{draft_id}/reject", response_model=DraftDecisionResponse)
async def reject_draft(draft_id: uuid.UUID, request: Request) -> DraftDecisionResponse:
    """Reject one pending draft; the run resumes and ends with no side effects."""
    return decision_response(await _decide(draft_id, decision="rejected", request=request))
