"""Golden evaluation for Sub-part 2.5.1f: multi-tool graph routing."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from proofpath.config import Settings
from proofpath.db.models import (
    ActionDraftStatus,
    ActionType,
    ApplicationStage,
    RequirementCategory,
    RequirementPriority,
    VerdictType,
)
from proofpath.graph import nodes as graph_nodes
from proofpath.graph import workflow as workflow_module
from proofpath.graph.checkpointer import thread_config
from proofpath.graph.state import initial_state
from proofpath.ingestion.job_fetcher import build_parser_prompt
from proofpath.schemas.actions import (
    ActionDraftRecord,
    ContributionSprintPlan,
    TrackerUpsertPayload,
)
from proofpath.schemas.analysis import ClaimVerdictSchema
from proofpath.schemas.evidence import EvidenceSnippet
from proofpath.schemas.opportunity import ParsedRole, RequirementItem, RequirementRecord

pytestmark = [pytest.mark.unit, pytest.mark.eval]

_DATASET_PATH = Path(__file__).parents[2] / "evals" / "datasets" / "golden_cases.jsonl"
_CATEGORY = "multi_tool_routing"


def _golden_cases() -> list[dict[str, object]]:
    """Load every multi-tool routing scenario from the golden JSONL corpus."""
    matches: list[dict[str, object]] = []
    for line_number, line in enumerate(
        _DATASET_PATH.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        candidate = json.loads(line)
        assert isinstance(candidate, dict), f"Golden case at line {line_number} must be an object"
        if candidate.get("category") == _CATEGORY:
            matches.append(candidate)
    assert matches, "Expected at least one multi-tool routing golden case"
    return matches


@pytest.mark.parametrize("case", _golden_cases(), ids=lambda case: str(case["id"]))
async def test_multi_tool_routing_golden_cases_visit_analysis_retrieval_comparison_and_sprint(
    monkeypatch: pytest.MonkeyPatch,
    case: dict[str, object],
) -> None:
    assert case["schema_version"] == 1
    jd = case["jd"]
    requirements_data = case["requirements"]
    expected = case["expected"]
    assert isinstance(jd, str)
    assert all(entity in jd for entity in ("Python", "MCP", "RAG", "PyTest"))
    assert isinstance(requirements_data, list)
    assert isinstance(expected, dict)
    assert expected["minimum_pass_rate"] == 1.0

    requirements: list[RequirementItem] = []
    for item in requirements_data:
        assert isinstance(item, dict)
        entity = item.get("entity")
        requirement_text = item.get("requirement_text")
        category = item.get("category")
        priority = item.get("priority")
        assert isinstance(entity, str)
        assert isinstance(requirement_text, str)
        assert isinstance(category, str)
        assert isinstance(priority, str)
        requirements.append(
            RequirementItem(
                entity=entity,
                requirement_text=requirement_text,
                category=RequirementCategory(category),
                priority=RequirementPriority(priority),
            )
        )
    expected_entities = [item.entity for item in requirements]
    assert set(expected_entities) == {"Python", "MCP", "RAG", "PyTest"}

    expected_routes = expected["routed_nodes"]
    expected_queries = expected["retrieval_queries"]
    expected_sprint_count = expected["sprint_plan_count"]
    assert isinstance(expected_routes, list)
    assert isinstance(expected_queries, list)
    assert isinstance(expected_sprint_count, int)
    assert expected_routes == [
        "analyse_role",
        "retrieve_evidence",
        "compare_evidence",
        "recommend_contribution_sprint",
    ]
    assert expected_queries == [item.requirement_text for item in requirements]
    assert expected_sprint_count == 1

    settings = Settings(_env_file=None)
    thread_id = str(uuid4())
    opportunity_id, analysis_run_id = uuid4(), uuid4()
    session = MagicMock()

    @asynccontextmanager
    async def transaction():
        yield session

    factory = MagicMock()
    factory.begin = transaction
    analysis_repo = MagicMock()
    analysis_repo.get_run_by_id = AsyncMock(
        return_value=MagicMock(thread_id=thread_id, opportunity_id=opportunity_id)
    )
    analysis_repo.upsert_verdicts = AsyncMock()
    monkeypatch.setattr(workflow_module, "AnalysisRepo", lambda _session: analysis_repo)
    monkeypatch.setattr(workflow_module, "AsyncPostgresSaver", InMemorySaver)

    routed: list[str] = []

    class GoldenRoleParser:
        def __init__(self) -> None:
            self.prompts: list[str] = []

        async def parse(self, prompt: str) -> ParsedRole:
            self.prompts.append(prompt)
            assert jd in prompt
            return ParsedRole(
                company="Vector Labs",
                role_title="AI Platform Engineer",
                summary="Build reliable AI platform tooling.",
                requirements=requirements,
            )

    class RecordingSearcher:
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def search(self, query: str, *, top_k: int = 8) -> list[EvidenceSnippet]:
            assert top_k == 8
            self.queries.append(query)
            return []

    class UnsupportedComparator:
        async def compare(
            self,
            requirement: RequirementRecord,
            evidence: list[EvidenceSnippet],
            feedback: list[object],
        ) -> ClaimVerdictSchema:
            assert evidence == []
            assert feedback == []
            return ClaimVerdictSchema(
                requirement_id=requirement.id,
                verdict=VerdictType.UNSUPPORTED,
                claim_summary=f"No verified evidence yet for {requirement.entity}.",
            )

    class SprintPlanner:
        def __init__(self) -> None:
            self.targets: list[RequirementRecord] = []

        async def plan(
            self, requirement: RequirementRecord, verdict: ClaimVerdictSchema
        ) -> ContributionSprintPlan:
            assert verdict.verdict is VerdictType.UNSUPPORTED
            self.targets.append(requirement)
            return ContributionSprintPlan(
                title=f"Practice {requirement.entity}",
                scope=f"Create a focused {requirement.entity} proof of work.",
                repo_or_topic=requirement.entity,
                deliverables=["Working prototype", "PyTest coverage"],
                estimate_days=2,
                target_gap_requirement_ids=[requirement.id],
                rationale="Close a must-have requirement gap with verifiable work.",
            )

    parser = GoldenRoleParser()
    searcher = RecordingSearcher()
    sprint_planner = SprintPlanner()
    draft_id = uuid4()

    async def planner(state, **_kwargs):
        return {"step_budget": 50, "step_count": state.get("step_count", 0) + 1}

    async def analyse(state, *, parser, **_kwargs):
        routed.append("analyse_role")
        parsed = await parser.parse(build_parser_prompt(jd))
        return {
            "requirements": [
                RequirementRecord(
                    id=uuid4(),
                    opportunity_id=state["opportunity_id"],
                    requirement_text=item.requirement_text,
                    entity=item.entity,
                    category=item.category,
                    priority=item.priority,
                )
                for item in parsed.requirements
            ],
            "step_count": state.get("step_count", 0) + 1,
        }

    async def retrieve(state, *, searcher, top_k=8):
        routed.append("retrieve_evidence")
        return await graph_nodes.retrieve_evidence_node(state, searcher=searcher, top_k=top_k)

    async def compare(state, *, comparator):
        routed.append("compare_evidence")
        return await graph_nodes.compare_evidence_node(state, comparator=comparator)

    async def policy(state, **_kwargs):
        return {
            "policy_violations": [],
            "policy_retry": False,
            "policy_verified": True,
            "step_count": state.get("step_count", 0) + 1,
        }

    async def sprint(state, *, planner):
        routed.append("recommend_contribution_sprint")
        return await graph_nodes.recommend_contribution_sprint_node(state, planner=planner)

    async def drafts(state, **_kwargs):
        return {
            "draft_actions": [
                ActionDraftRecord(
                    id=draft_id,
                    analysis_run_id=analysis_run_id,
                    action_type=ActionType.TRACKER_UPSERT,
                    status=ActionDraftStatus.PENDING_APPROVAL,
                    payload=TrackerUpsertPayload(
                        action_type=ActionType.TRACKER_UPSERT,
                        opportunity_id=state["opportunity_id"],
                        stage=ApplicationStage.PREPARING,
                    ),
                    idempotency_key=f"proofpath:{analysis_run_id}:tracker_upsert",
                )
            ],
            "step_count": state.get("step_count", 0) + 1,
        }

    monkeypatch.setattr(workflow_module, "planner_router", planner)
    monkeypatch.setattr(workflow_module, "analyse_role_node", analyse)
    monkeypatch.setattr(workflow_module, "retrieve_evidence_node", retrieve)
    monkeypatch.setattr(workflow_module, "compare_evidence_node", compare)
    monkeypatch.setattr(workflow_module, "policy_verifier_node", policy)
    monkeypatch.setattr(workflow_module, "recommend_contribution_sprint_node", sprint)
    monkeypatch.setattr(workflow_module, "create_action_drafts_node", drafts)
    monkeypatch.setattr(workflow_module, "HybridSearcher", lambda _session, _embedder: searcher)

    graph = workflow_module.build_workflow(
        checkpointer=InMemorySaver(),
        session_factory=factory,
        settings=settings,
        analysis_run_id=analysis_run_id,
        thread_id=thread_id,
        parser=parser,
        embedder=MagicMock(),
        comparator=UnsupportedComparator(),
        sprint_planner=sprint_planner,
    )
    result = await graph.ainvoke(
        initial_state(opportunity_id, settings=settings), thread_config(thread_id)
    )

    assert routed == expected_routes
    assert parser.prompts
    assert jd in parser.prompts[0]
    assert searcher.queries == expected_queries
    assert len(sprint_planner.targets) == expected_sprint_count
    assert {item.entity for item in result["requirements"]} == set(expected_entities)
    assert all(verdict.verdict is VerdictType.UNSUPPORTED for verdict in result["verdicts"])
    assert result["contribution_sprint"] is not None
    assert result["contribution_sprint"].target_gap_requirement_ids == [
        sprint_planner.targets[0].id
    ]
    assert result["tool_trace"] == ["search_evidence"] * len(requirements)
    assert result["output_validated"] is True
    assert result["errors"] == []
    assert result["__interrupt__"]
    analysis_repo.upsert_verdicts.assert_awaited_once()
