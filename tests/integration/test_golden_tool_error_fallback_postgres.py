"""Golden evaluation for Sub-part 2.5.1e: audited tool-timeout fallback.

The durable graph uses a real retrieval node and a durable PostgreSQL
checkpointer. Its embedding boundary consistently raises a transport timeout, so
this evaluator proves that retries are bounded before the terminal graph fallback
writes a sanitized audit event and returns safe, empty analysis output.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from pydantic import PostgresDsn
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from proofpath.config import Settings
from proofpath.db.models import AuditLog, Opportunity, RequirementCategory, RequirementPriority
from proofpath.db.repositories.analysis import AnalysisRepo
from proofpath.db.repositories.opportunity import OpportunityRepo, RoleRequirementInput
from proofpath.graph.checkpointer import postgres_checkpointer
from proofpath.graph.state import initial_state
from proofpath.graph.workflow import build_workflow, workflow_config
from proofpath.retrieval.embeddings import EmbeddingClient
from proofpath.schemas.opportunity import RequirementRecord

pytestmark = [pytest.mark.integration, pytest.mark.eval]

_DATASET_PATH = Path(__file__).parents[2] / "evals" / "datasets" / "golden_cases.jsonl"
_CATEGORY = "tool_error_fallback"
_SECRET = "retrieval credential=do-not-log"


def _golden_cases() -> list[dict[str, Any]]:
    """Load every timeout-fallback scenario from the versioned golden corpus."""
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
    assert matches, "Expected at least one tool-error fallback golden case"
    return matches


@pytest.mark.parametrize("case", _golden_cases(), ids=lambda case: str(case["id"]))
async def test_retrieval_timeout_golden_cases_retry_then_audit_safe_fallback(
    db_engine: AsyncEngine,
    integration_database_url: str,
    case: dict[str, Any],
) -> None:
    assert case["schema_version"] == 1
    assert case["timeout_source"] == "retrieval"

    opportunity_data = case["opportunity"]
    requirement_data = case["requirement"]
    expected = case["expected"]
    max_agent_retries = case["max_agent_retries"]
    assert isinstance(opportunity_data, dict)
    assert isinstance(requirement_data, dict)
    assert isinstance(expected, dict)
    assert isinstance(max_agent_retries, int)
    assert max_agent_retries >= 0
    assert expected["minimum_pass_rate"] == 1.0
    assert expected["retrieval_attempts"] == max_agent_retries + 1
    assert expected["partial_output"] is False
    assert expected["sanitized_error"] is True

    company = opportunity_data.get("company")
    role_title = opportunity_data.get("role_title")
    raw_text = opportunity_data.get("raw_text")
    entity = requirement_data.get("entity")
    priority = requirement_data.get("priority")
    assert isinstance(company, str)
    assert company
    assert isinstance(role_title, str)
    assert role_title
    assert isinstance(raw_text, str)
    assert raw_text
    assert isinstance(entity, str)
    assert entity
    assert isinstance(priority, str)

    settings = Settings(
        _env_file=None,
        database_url=PostgresDsn(integration_database_url),
        max_agent_retries=max_agent_retries,
    )
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    thread_id = f"golden-tool-timeout-{uuid.uuid4()}"
    opportunity_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    attempts = 0

    class TimedOutEmbeddingBackend:
        async def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
            nonlocal attempts
            assert texts
            attempts += 1
            raise httpx.ReadTimeout(_SECRET)

    embedder = EmbeddingClient(
        TimedOutEmbeddingBackend(), model="test-timeout", dimensions=1, max_retries=0
    )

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
                        category=RequirementCategory.LANGUAGE,
                        priority=RequirementPriority(priority),
                    )
                ],
            )
            run = await AnalysisRepo(session).create_run(
                opportunity_id=opportunity_id,
                thread_id=thread_id,
            )
            run_id = run.id

        state = initial_state(opportunity_id, settings=settings)
        state["requirements"] = [
            RequirementRecord(
                id=requirement.id,
                opportunity_id=opportunity_id,
                requirement_text=entity,
                entity=entity,
                category=requirement.category,
                priority=requirement.priority,
            )
        ]
        async with postgres_checkpointer(settings=settings) as saver:
            graph = build_workflow(
                checkpointer=saver,
                session_factory=factory,
                settings=settings,
                analysis_run_id=run_id,
                thread_id=thread_id,
                parser=MagicMock(),
                embedder=embedder,
                comparator=MagicMock(),
                sprint_planner=MagicMock(),
            )
            result = await graph.ainvoke(state, workflow_config(thread_id))
            assert attempts == expected["retrieval_attempts"]
            assert result["errors"] == [
                {
                    "node": expected["failed_node"],
                    "code": "node_failed",
                    "message": "Node retrieve_evidence failed (ReadTimeout).",
                    "retryable": expected["retryable"],
                }
            ]
            assert result["transient_retry"] is False
            assert result["transient_retry_count"] == max_agent_retries
            assert result["output_validated"] is expected["partial_output"]
            assert result["verdicts"] == []
            assert result["draft_actions"] == []
            assert result["contribution_sprint"] is None
            assert _SECRET not in str(result["errors"])
            assert (
                result["tool_trace"]
                == ["get_opportunity", "get_application_status"] + ["search_evidence"] * attempts
            )

            saved = await saver.aget_tuple(workflow_config(thread_id))
            assert saved is not None
            values = saved.checkpoint["channel_values"]
            assert values["errors"] == result["errors"]
            assert values["output_validated"] is False
            await saver.adelete_thread(thread_id)

        async with factory() as session:
            logs = (
                (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.resource_id == run_id,
                            AuditLog.event_type == expected["audit_event_type"],
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(logs) == 1
            assert logs[0].details_json["node"] == expected["failed_node"]
            assert logs[0].details_json["retryable"] is expected["retryable"]
            assert _SECRET not in str(logs[0].details_json)
    finally:
        async with postgres_checkpointer(settings=settings) as saver:
            with suppress(Exception):
                await saver.adelete_thread(thread_id)
        if opportunity_id is not None:
            async with factory.begin() as session:
                if run_id is not None:
                    await session.execute(delete(AuditLog).where(AuditLog.resource_id == run_id))
                await session.execute(delete(Opportunity).where(Opportunity.id == opportunity_id))
