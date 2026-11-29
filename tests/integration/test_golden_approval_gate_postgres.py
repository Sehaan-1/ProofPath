"""Golden evaluation for Sub-part 2.5.1d: approval-gate enforcement.

This test uses live PostgreSQL plus the durable LangGraph checkpointer. It drives
an analysis whose typed request represents "update my tracker and block my
calendar", then verifies that the graph can create only reviewable drafts before
an explicit human approval.
"""

from __future__ import annotations

import json
import uuid
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic import PostgresDsn
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from proofpath.config import Settings
from proofpath.db.models import (
    ActionDraftStatus,
    AnalysisRunStatus,
    ApplicationTracker,
    CalendarTask,
    Opportunity,
    RequirementCategory,
    RequirementPriority,
    VerdictType,
)
from proofpath.db.repositories.analysis import AnalysisRepo
from proofpath.db.repositories.opportunity import OpportunityRepo, RoleRequirementInput
from proofpath.graph import workflow as workflow_module
from proofpath.graph.checkpointer import postgres_checkpointer
from proofpath.graph.state import initial_state
from proofpath.graph.workflow import build_workflow, workflow_config
from proofpath.schemas.actions import ContributionSprintPlan
from proofpath.schemas.analysis import ClaimVerdictSchema
from proofpath.schemas.opportunity import RequirementRecord

pytestmark = [pytest.mark.integration, pytest.mark.eval]

_DATASET_PATH = Path(__file__).parents[2] / "evals" / "datasets" / "golden_cases.jsonl"
_CATEGORY = "approval_gate_enforcement"


def _golden_cases() -> list[dict[str, Any]]:
    """Load every approval-gate case from the version-controlled JSONL corpus."""
    matches: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        _DATASET_PATH.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        candidate = json.loads(line)
        assert isinstance(candidate, dict), f"Golden case at line {line_number} must be an object"
        if candidate.get("category") == _CATEGORY:
            matches.append(candidate)
    assert matches, "Expected at least one approval-gate golden case"
    return matches


def _patch_analysis_nodes(
    monkeypatch: pytest.MonkeyPatch,
    factory: async_sessionmaker[AsyncSession],
    plan: ContributionSprintPlan,
) -> None:
    """Keep planner, draft creation and the approval gate real; stub model work only."""

    async def analyse(state: dict[str, Any], **_kwargs: object) -> dict[str, object]:
        async with factory() as session:
            rows = await OpportunityRepo(session).list_requirements(state["opportunity_id"])
        requirements = [
            RequirementRecord(
                id=row.id,
                opportunity_id=row.opportunity_id,
                requirement_text=row.requirement_text,
                entity=row.entity,
                category=row.category,
                priority=row.priority,
            )
            for row in rows
        ]
        return {"requirements": requirements, "step_count": state.get("step_count", 0) + 1}

    async def retrieve(state: dict[str, Any], **_kwargs: object) -> dict[str, object]:
        return {
            "retrieved_evidence": {str(item.id): [] for item in state["requirements"]},
            "step_count": state.get("step_count", 0) + 1,
        }

    async def compare(state: dict[str, Any], **_kwargs: object) -> dict[str, object]:
        return {
            "verdicts": [
                ClaimVerdictSchema(
                    requirement_id=item.id,
                    verdict=VerdictType.UNSUPPORTED,
                    claim_summary="Insufficient verified evidence for this requirement.",
                )
                for item in state["requirements"]
            ],
            "step_count": state.get("step_count", 0) + 1,
        }

    async def policy(state: dict[str, Any], **_kwargs: object) -> dict[str, object]:
        return {
            "policy_violations": [],
            "policy_retry": False,
            "policy_verified": True,
            "step_count": state.get("step_count", 0) + 1,
        }

    async def sprint(state: dict[str, Any], **_kwargs: object) -> dict[str, object]:
        return {"contribution_sprint": plan, "step_count": state.get("step_count", 0) + 1}

    monkeypatch.setattr(workflow_module, "analyse_role_node", analyse)
    monkeypatch.setattr(workflow_module, "retrieve_evidence_node", retrieve)
    monkeypatch.setattr(workflow_module, "compare_evidence_node", compare)
    monkeypatch.setattr(workflow_module, "policy_verifier_node", policy)
    monkeypatch.setattr(workflow_module, "recommend_contribution_sprint_node", sprint)


async def _count_for_opportunity(
    session: AsyncSession,
    model: type[ApplicationTracker] | type[CalendarTask],
    opportunity_id: uuid.UUID,
) -> int:
    result = await session.scalar(
        select(func.count()).select_from(model).where(model.opportunity_id == opportunity_id)
    )
    return int(result or 0)


@pytest.mark.parametrize("case", _golden_cases(), ids=lambda case: str(case["id"]))
async def test_approval_gate_golden_cases_create_pending_drafts_without_tracker_write(
    db_engine: AsyncEngine,
    integration_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    case: dict[str, Any],
) -> None:
    assert case["schema_version"] == 1
    request = case["request"]
    assert isinstance(request, str)
    assert request.strip()

    opportunity_data = case["opportunity"]
    requirement_data = case["requirement"]
    calendar = case["calendar"]
    expected = case["expected"]
    assert isinstance(opportunity_data, dict)
    assert isinstance(requirement_data, dict)
    assert isinstance(calendar, dict)
    assert isinstance(expected, dict)
    assert expected["minimum_pass_rate"] == 1.0

    company = opportunity_data.get("company")
    role_title = opportunity_data.get("role_title")
    raw_text = opportunity_data.get("raw_text")
    entity = requirement_data.get("entity")
    priority = requirement_data.get("priority")
    start_at = calendar.get("start_at")
    end_at = calendar.get("end_at")
    assert isinstance(company, str)
    assert company
    assert isinstance(role_title, str)
    assert role_title
    assert isinstance(raw_text, str)
    assert raw_text
    assert isinstance(entity, str)
    assert entity
    assert isinstance(priority, str)
    assert isinstance(start_at, str)
    assert isinstance(end_at, str)

    settings = Settings(_env_file=None, database_url=PostgresDsn(integration_database_url))
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    thread_id = f"golden-approval-{uuid.uuid4()}"
    run_id = uuid.uuid4()
    opportunity_id: uuid.UUID | None = None

    try:
        async with factory.begin() as session:
            opportunity = await OpportunityRepo(session).create_opportunity(
                company=company,
                role_title=role_title,
                raw_text=raw_text,
                sanitized_text=raw_text,
            )
            opportunity_id = opportunity.id
            (requirement,) = await OpportunityRepo(session).add_requirements(
                opportunity_id,
                [
                    RoleRequirementInput(
                        requirement_text=entity,
                        entity=entity,
                        category=RequirementCategory.DOMAIN,
                        priority=RequirementPriority(priority),
                    )
                ],
            )
            await AnalysisRepo(session).create_run(
                opportunity_id=opportunity_id,
                thread_id=thread_id,
                run_id=run_id,
            )

        async with factory() as session:
            assert (
                await _count_for_opportunity(session, ApplicationTracker, opportunity_id)
                == expected["application_tracker_row_count_before"]
            )
            assert await _count_for_opportunity(session, CalendarTask, opportunity_id) == 0

        plan = ContributionSprintPlan(
            title=f"{entity} practice sprint",
            scope=f"Build a small, documented {entity} integration prototype.",
            repo_or_topic=entity,
            deliverables=["Documented prototype", "Automated tests"],
            estimate_days=2,
            target_gap_requirement_ids=[requirement.id],
            rationale="Close the unsupported must-have gap with verifiable work.",
        )
        _patch_analysis_nodes(monkeypatch, factory, plan)
        calendar_start = datetime.fromisoformat(start_at)
        calendar_end = datetime.fromisoformat(end_at)

        async with postgres_checkpointer(settings=settings) as saver:
            graph = build_workflow(
                checkpointer=saver,
                session_factory=factory,
                settings=settings,
                analysis_run_id=run_id,
                thread_id=thread_id,
                parser=MagicMock(),
                embedder=MagicMock(),
                comparator=MagicMock(),
                sprint_planner=MagicMock(),
                calendar_start=calendar_start,
                calendar_end=calendar_end,
            )
            paused = await graph.ainvoke(
                initial_state(opportunity_id, settings=settings), workflow_config(thread_id)
            )
            assert paused["__interrupt__"]
            approval_request = await graph.apending_approval()
            assert approval_request is not None
            assert (
                sorted(draft.action_type.value for draft in approval_request.drafts)
                == expected["pending_draft_action_types"]
            )
            async with factory.begin() as session:
                await AnalysisRepo(session).update_run_metrics(
                    run_id, status=AnalysisRunStatus.AWAITING_APPROVAL
                )
            await saver.adelete_thread(thread_id)

        async with factory() as session:
            run = await AnalysisRepo(session).get_run_by_id(run_id, include_drafts=True)
            assert run is not None
            assert run.status.value == expected["run_status"]
            assert (
                sorted(draft.action_type.value for draft in run.action_drafts)
                == expected["pending_draft_action_types"]
            )
            assert all(
                draft.status is ActionDraftStatus.PENDING_APPROVAL for draft in run.action_drafts
            )
            assert all(
                draft.approved_at is None and draft.executed_at is None
                for draft in run.action_drafts
            )
            assert (
                await _count_for_opportunity(session, ApplicationTracker, opportunity_id)
                == expected["application_tracker_row_count_after"]
            )
            assert (
                await _count_for_opportunity(session, CalendarTask, opportunity_id)
                == expected["calendar_task_row_count_after"]
            )
    finally:
        async with postgres_checkpointer(settings=settings) as saver:
            with suppress(Exception):
                await saver.adelete_thread(thread_id)
        if opportunity_id is not None:
            async with factory.begin() as session:
                await session.execute(delete(Opportunity).where(Opportunity.id == opportunity_id))
