"""Idempotent demo data seeder for ProofPath (Sub-part 3.3.1a).

Populates realistic Evidence Ledger sources, embeddings, opportunities, and
LangGraph-checkpointed analysis runs (one awaiting human approval with a policy
downgrade + sprint + pending drafts, and one completed run with executed
tracker and calendar tasks).

Usage:
    python scripts/seed_demo.py            # idempotent seed
    python scripts/seed_demo.py --reset    # reset demo records and re-seed
    python scripts/seed_demo.py --check-only
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
import sys
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import AnyHttpUrl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from proofpath.approvals import decide_draft
from proofpath.config import Settings, get_settings
from proofpath.db.models import (
    AnalysisRunStatus,
    ApplicationStage,
    EvidenceSourceType,
    Opportunity,
    RequirementCategory,
    RequirementPriority,
    VerdictType,
)
from proofpath.db.repositories.analysis import AnalysisRepo
from proofpath.db.repositories.evidence import EvidenceRepo
from proofpath.db.repositories.opportunity import OpportunityRepo
from proofpath.db.repositories.tracker import TrackerRepo
from proofpath.db.session import create_db_engine, create_session_factory
from proofpath.graph.checkpointer import postgres_checkpointer
from proofpath.graph.dependencies import GraphDependencies
from proofpath.graph.state import PolicyViolation
from proofpath.ingestion.markdown_ingester import persist_parsed_document
from proofpath.ingestion.resume_parser import parse_resume_text
from proofpath.jobs import execute_analysis_graph
from proofpath.observability.tracing import shutdown_tracing
from proofpath.observability.usage import record_llm_usage
from proofpath.policy.injection_guard import neutralize_jd_instructions
from proofpath.retrieval.embeddings import EmbeddingClient, create_embedding_client
from proofpath.schemas.actions import ContributionSprintPlan
from proofpath.schemas.analysis import ClaimVerdictSchema
from proofpath.schemas.evidence import EvidenceSnippet
from proofpath.schemas.opportunity import ParsedRole, RequirementItem, RequirementRecord

logger = logging.getLogger("proofpath.seed_demo")

_DEMO_MODEL = "gpt-4o-mini"

PRIMARY_OPPORTUNITY_URL = (
    "https://jobs.example.com/palo-alto-networks/senior-ai-agent-platform-engineer"
)
COMPLETED_OPPORTUNITY_URL = (
    "https://jobs.example.com/cascade-security-ai/staff-agentic-systems-engineer"
)
DEMO_OPPORTUNITY_URLS: tuple[str, ...] = (
    PRIMARY_OPPORTUNITY_URL,
    COMPLETED_OPPORTUNITY_URL,
)


@dataclass(frozen=True, slots=True)
class _DemoSourceSpec:
    source_type: EvidenceSourceType
    title: str
    canonical_uri: str
    content: str


_DEMO_SOURCES: tuple[_DemoSourceSpec, ...] = (
    _DemoSourceSpec(
        source_type=EvidenceSourceType.RESUME,
        title="Alex Rivera — Senior AI & Platform Engineer",
        canonical_uri="demo://evidence/alex-rivera-profile",
        content="""# Summary
Senior backend and AI platform engineer with 7 years of production experience building typed Python 3.11+ microservices with FastAPI, asynchronous SQLAlchemy 2.0, PostgreSQL with pgvector, Redis Streams, and stateful LangGraph workflows.

# Experience - Meridian Cloud (2023-2026)
Staff AI Platform Engineer leading retrieval and agent safety infrastructure:
- Built high-throughput FastAPI APIs backed by PostgreSQL, pgvector HNSW indexes, and Alembic migrations.
- Designed hybrid Reciprocal Rank Fusion (RRF) search combining vector similarity with PostgreSQL tsvector full-text ranking.
- Implemented durable LangGraph workflows persisted via AsyncPostgresSaver with interrupt()-gated human approval for tracker and calendar actions.
- Operated multi-container deployments with Docker, Docker Compose, and AWS ECS using Terraform.

# Experience - Harbor Telemetry (2020-2023)
Senior Backend Engineer owning ingestion pipelines and reliability:
- Built Redis Streams background workers with exponential backoff retries, stale-message reclamation, and dead-letter audit logs.
- Enforced CI quality gates using Pytest, Ruff, strict mypy, and Playwright end-to-end verification.

# Skills
Python, FastAPI, Pydantic, PostgreSQL, pgvector, SQLAlchemy, Alembic, Redis Streams, LangGraph, Docker, Terraform, Pytest, React, TypeScript.
""",
    ),
    _DemoSourceSpec(
        source_type=EvidenceSourceType.GITHUB_REPO,
        title="alexrivera-demo/agentic-retrieval-gateway",
        canonical_uri="https://github.com/alexrivera-demo/agentic-retrieval-gateway",
        content="""# Architecture
FastAPI + LangGraph retrieval gateway separating untrusted job descriptions from verified Evidence Ledger citations.

# Hybrid RRF Retrieval
Combines pgvector cosine distance with PostgreSQL GIN tsvector ranking over chunked Markdown, text, and PDF sources, including deterministic hash-embedding support for offline CI verification.

# LangGraph Approval Gate
Checkpoints every workflow step in PostgreSQL via AsyncPostgresSaver and pauses with native interrupt() before persisting pending action drafts.
""",
    ),
    _DemoSourceSpec(
        source_type=EvidenceSourceType.README,
        title="guardrail-eval-harness/README.md",
        canonical_uri="demo://evidence/guardrail-eval-harness-readme",
        content="""# Groundedness Policy
Deterministic LedgerValidator verifies every cited_chunk_id exists in the Evidence Ledger and checks entity mention support, downgrading ungrounded claims to unsupported with immutable audit_logs entries.

# Prompt-Injection & PII Defense
Screens untrusted job posting inputs with regex/heuristic instruction neutralization and optional PII masking before external LLM calls.
""",
    ),
    _DemoSourceSpec(
        source_type=EvidenceSourceType.EXPERIENCE_NOTE,
        title="Observability, Reliability & MCP Notes",
        canonical_uri="demo://evidence/observability-mcp-notes",
        content="""# MCP Tool Registry Prototype
Built a local prototype MCP (Model Context Protocol) server exposing allowlisted read/draft tools and shared approval handlers alongside FastAPI REST routes.

# Cost, Latency & Trace Accounting
Tracks prompt/completion token usage per node, computes estimated_cost_usd, records end-to-end latency_ms, and emits unified trace IDs for optional Langfuse export.
""",
    ),
)


@dataclass(frozen=True, slots=True)
class _DemoOpportunitySpec:
    company: str
    role_title: str
    source_url: str
    raw_text: str
    requirements: tuple[tuple[str, str, RequirementCategory, RequirementPriority], ...]
    approve_drafts: bool
    initial_tracker_stage: ApplicationStage | None = None


_DEMO_OPPORTUNITIES: tuple[_DemoOpportunitySpec, ...] = (
    _DemoOpportunitySpec(
        company="Palo Alto Networks",
        role_title="Senior AI Agent & Platform Engineer",
        source_url=PRIMARY_OPPORTUNITY_URL,
        raw_text=(
            "Palo Alto Networks is hiring a Senior AI Agent & Platform Engineer.\n"
            "Requirements:\n"
            "- Production Python and FastAPI microservices with asynchronous PostgreSQL.\n"
            "- Hybrid search experience combining pgvector similarity and full-text ranking.\n"
            "- Stateful LangGraph agent workflows with human-in-the-loop approval gates.\n"
            "- Production Model Context Protocol (MCP) tool servers with strict allowlists.\n"
            "- Custom Kubernetes CRD operators written with Go controller-runtime.\n"
        ),
        requirements=(
            (
                "Production Python and FastAPI microservices with asynchronous PostgreSQL.",
                "FastAPI",
                RequirementCategory.FRAMEWORK,
                RequirementPriority.MUST_HAVE,
            ),
            (
                "Hybrid search experience combining pgvector similarity and full-text ranking.",
                "pgvector",
                RequirementCategory.DOMAIN,
                RequirementPriority.MUST_HAVE,
            ),
            (
                "Stateful LangGraph agent workflows with human-in-the-loop approval gates.",
                "LangGraph",
                RequirementCategory.AI_AGENT,
                RequirementPriority.MUST_HAVE,
            ),
            (
                "Production Model Context Protocol (MCP) tool servers with strict allowlists.",
                "MCP",
                RequirementCategory.AI_AGENT,
                RequirementPriority.NICE_TO_HAVE,
            ),
            (
                "Custom Kubernetes CRD operators written with Go controller-runtime.",
                "Kubernetes",
                RequirementCategory.CLOUD,
                RequirementPriority.MUST_HAVE,
            ),
        ),
        approve_drafts=False,
        initial_tracker_stage=ApplicationStage.SAVED,
    ),
    _DemoOpportunitySpec(
        company="Cascade Security AI",
        role_title="Staff Agentic Systems Engineer",
        source_url=COMPLETED_OPPORTUNITY_URL,
        raw_text=(
            "Cascade Security AI seeks a Staff Agentic Systems Engineer.\n"
            "Requirements:\n"
            "- Expert Python 3.11+ backend architecture.\n"
            "- Relational data modeling and indexing in PostgreSQL.\n"
            "- Asynchronous job queues and retries using Redis Streams.\n"
            "- Systems telemetry agents in Rust and eBPF.\n"
        ),
        requirements=(
            (
                "Expert Python 3.11+ backend architecture.",
                "Python",
                RequirementCategory.LANGUAGE,
                RequirementPriority.MUST_HAVE,
            ),
            (
                "Relational data modeling and indexing in PostgreSQL.",
                "PostgreSQL",
                RequirementCategory.DOMAIN,
                RequirementPriority.MUST_HAVE,
            ),
            (
                "Asynchronous job queues and retries using Redis Streams.",
                "Redis Streams",
                RequirementCategory.DOMAIN,
                RequirementPriority.MUST_HAVE,
            ),
            (
                "Systems telemetry agents in Rust and eBPF.",
                "Rust",
                RequirementCategory.LANGUAGE,
                RequirementPriority.MUST_HAVE,
            ),
        ),
        approve_drafts=True,
    ),
)

_OPPORTUNITIES_BY_MARKER: dict[str, _DemoOpportunitySpec] = {
    spec.company: spec for spec in _DEMO_OPPORTUNITIES
}


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("/", " ").replace("-", " ").casefold()).strip()


def _snippet_mentions(snippet: EvidenceSnippet, entity: str) -> bool:
    combined = f"{snippet.section_label or ''}\n{snippet.content}"
    folded_text = _fold(combined)
    folded_entity = _fold(entity)
    if " " in folded_entity:
        return folded_entity in folded_text
    pattern = rf"(?<![a-z0-9]){re.escape(folded_entity)}(?![a-z0-9])"
    return re.search(pattern, folded_text) is not None


class DemoRoleParser:
    """Deterministic `RoleParserBackend` for seeding the showcase opportunities."""

    async def parse(self, parser_prompt: str) -> ParsedRole:
        for company, spec in _OPPORTUNITIES_BY_MARKER.items():
            if company in parser_prompt:
                record_llm_usage(model=_DEMO_MODEL, prompt_tokens=320, completion_tokens=190)
                return ParsedRole(
                    company=spec.company,
                    role_title=spec.role_title,
                    source_url=AnyHttpUrl(spec.source_url),
                    summary=f"Structured requirements for {spec.role_title} at {spec.company}.",
                    requirements=[
                        RequirementItem(
                            requirement_text=req_text,
                            entity=entity,
                            category=category,
                            priority=priority,
                        )
                        for req_text, entity, category, priority in spec.requirements
                    ],
                )
        raise ValueError("DemoRoleParser received an unrecognized demo opportunity prompt.")


class DemoComparator:
    """Deterministic `EvidenceComparator` exercising grounded claims and policy downgrades."""

    async def compare(
        self,
        requirement: RequirementRecord,
        evidence: Sequence[EvidenceSnippet],
        feedback: Sequence[PolicyViolation],
    ) -> ClaimVerdictSchema:
        logger.debug("DemoComparator checking %s (feedback=%d)", requirement.entity, len(feedback))
        record_llm_usage(model=_DEMO_MODEL, prompt_tokens=280, completion_tokens=95)
        matching = [item for item in evidence if _snippet_mentions(item, requirement.entity)]

        if requirement.entity == "Kubernetes":
            # Intentionally propose an ungrounded claim with zero citations so
            # ProofPath's deterministic LedgerValidator downgrades it and writes an
            # immutable `policy.claim_downgraded` audit record.
            return ClaimVerdictSchema(
                requirement_id=requirement.id,
                verdict=VerdictType.SUPPORTED,
                claim_summary="Candidate has operated containerized cloud workloads.",
                cited_chunk_ids=[],
                requirement_text=requirement.requirement_text,
            )

        if not matching:
            return ClaimVerdictSchema(
                requirement_id=requirement.id,
                verdict=VerdictType.UNSUPPORTED,
                claim_summary=(
                    f"No Evidence Ledger chunks substantiate {requirement.entity} experience."
                ),
                cited_chunk_ids=[],
                gap_notes=f"Missing documented experience with {requirement.entity}.",
                requirement_text=requirement.requirement_text,
            )

        cited = [item.chunk_id for item in matching[:2]]
        if requirement.entity == "MCP":
            return ClaimVerdictSchema(
                requirement_id=requirement.id,
                verdict=VerdictType.PARTIAL,
                claim_summary=(
                    "Built a local prototype MCP server with allowlisted tools; production "
                    "multi-tenant auth hardening is not yet demonstrated."
                ),
                cited_chunk_ids=cited,
                gap_notes="Add production deployment metrics or hardened remote MCP auth examples.",
                requirement_text=requirement.requirement_text,
            )

        return ClaimVerdictSchema(
            requirement_id=requirement.id,
            verdict=VerdictType.SUPPORTED,
            claim_summary=(
                f"Evidence Ledger verifies production experience with {requirement.entity}."
            ),
            cited_chunk_ids=cited,
            requirement_text=requirement.requirement_text,
        )


class DemoSprintPlanner:
    """Deterministic `SprintPlanner` generating 3-day practice plans for gaps."""

    async def plan(
        self, requirement: RequirementRecord, verdict: ClaimVerdictSchema
    ) -> ContributionSprintPlan:
        logger.debug(
            "DemoSprintPlanner planning %s (%s)", requirement.entity, verdict.verdict.value
        )
        record_llm_usage(model=_DEMO_MODEL, prompt_tokens=240, completion_tokens=130)
        slug = re.sub(r"[^a-z0-9]+", "-", requirement.entity.lower()).strip("-") or "gap"
        return ContributionSprintPlan(
            title=f"{requirement.entity} Hands-On Reference Sprint",
            scope=(
                f"Build a focused, reproducible reference project demonstrating {requirement.entity} "
                "with automated tests and clear failure-mode documentation."
            ),
            repo_or_topic=f"alexrivera-demo/{slug}-sprint",
            deliverables=[
                f"Minimal working {requirement.entity} implementation",
                "Automated test suite covering core edge cases",
                "README documenting architecture trade-offs and verification output",
            ],
            estimate_days=3,
            target_gap_requirement_ids=[requirement.id],
            rationale=(
                f"Directly addresses the highest-priority {requirement.entity} requirement gap."
            ),
        )


def resolve_seed_settings(settings: Settings) -> Settings:
    """Force hash embeddings when no LLM API key is configured."""
    if settings.llm_api_key is None or settings.llm_api_key.get_secret_value() == "demo-local-key":
        return settings.model_copy(update={"embedding_model": "hash"})
    return settings


def resolve_embedder(settings: Settings) -> EmbeddingClient:
    """Select the configured embedding client (hash fallback when keyless)."""
    return create_embedding_client(resolve_seed_settings(settings))


async def _ensure_checkpointer_setup(settings: Settings, *, attempts: int = 5) -> None:
    """Serialize/retry LangGraph checkpointer DDL in case worker boots concurrently."""
    for attempt in range(1, attempts + 1):
        try:
            async with postgres_checkpointer(settings=settings):
                return
        except Exception as exc:
            if attempt >= attempts:
                raise
            logger.warning(
                "Checkpointer setup contended (%s); retrying (%d/%d).",
                type(exc).__name__,
                attempt,
                attempts,
            )
            await asyncio.sleep(0.5 * attempt)


async def _seed_evidence(
    session_factory: async_sessionmaker[AsyncSession],
    embedder: EmbeddingClient,
) -> tuple[int, int]:
    """Ingest and embed all demo evidence sources idempotently."""
    created_or_reindexed = 0
    embedded_chunks = 0

    for spec in _DEMO_SOURCES:
        document = parse_resume_text(
            spec.content,
            title=spec.title,
            canonical_uri=spec.canonical_uri,
            source_type=spec.source_type,
        )
        async with session_factory.begin() as session:
            repo = EvidenceRepo(session)
            result = await persist_parsed_document(repo, document, replace_existing=True)
            if result.status.value != "skipped_unchanged":
                created_or_reindexed += 1
            chunks = await repo.list_chunks_for_source(result.source_id)
            unembedded = [chunk for chunk in chunks if chunk.embedding is None]
            if unembedded:
                vectors = await embedder.embed([chunk.content for chunk in unembedded])
                for chunk, vector in zip(unembedded, vectors, strict=True):
                    chunk.embedding = vector
                await session.flush()
                embedded_chunks += len(unembedded)

    return created_or_reindexed, embedded_chunks


async def _find_demo_opportunities(
    session: AsyncSession,
) -> dict[str, list[Opportunity]]:
    stmt = select(Opportunity).where(Opportunity.source_url.in_(DEMO_OPPORTUNITY_URLS))
    rows = (await session.execute(stmt)).scalars().all()
    grouped: dict[str, list[Opportunity]] = {url: [] for url in DEMO_OPPORTUNITY_URLS}
    for row in rows:
        if row.source_url in grouped:
            grouped[row.source_url].append(row)
    return grouped


async def _reset_demo_data(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    delete_thread_fn: Callable[[str], Awaitable[None]] | None = None,
) -> None:
    async with session_factory() as session:
        grouped = await _find_demo_opportunities(session)
        opp_ids = [opp.id for opps in grouped.values() for opp in opps]
        thread_ids: list[str] = []
        for opp_id in opp_ids:
            runs = await AnalysisRepo(session).list_runs_for_opportunity(opp_id, limit=50)
            thread_ids.extend(run.thread_id for run in runs)

    if delete_thread_fn is not None:
        for thread_id in thread_ids:
            await delete_thread_fn(thread_id)

    async with session_factory.begin() as session:
        opp_repo = OpportunityRepo(session)
        for opp_id in opp_ids:
            await opp_repo.delete_opportunity(opp_id)
        evidence_repo = EvidenceRepo(session)
        for spec in _DEMO_SOURCES:
            source = await evidence_repo.get_source_by_uri(spec.canonical_uri)
            if source is not None:
                await evidence_repo.delete_source(source.id)

    logger.info("Cleared existing demo records (%d opportunities).", len(opp_ids))


async def _seed_opportunities(
    *,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    embedder: EmbeddingClient,
) -> int:
    await _ensure_checkpointer_setup(settings)
    dependencies = GraphDependencies(
        parser=DemoRoleParser(),
        embedder=embedder,
        comparator=DemoComparator(),
        sprint_planner=DemoSprintPlanner(),
    )
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    seeded_runs = 0

    async with postgres_checkpointer(settings=settings) as checkpointer:
        for offset, spec in enumerate(_DEMO_OPPORTUNITIES):
            async with session_factory() as session:
                existing = (await _find_demo_opportunities(session))[spec.source_url]
                valid_run_exists = False
                stale_ids: list[uuid.UUID] = []
                stale_threads: list[str] = []
                for opp in existing:
                    runs = await AnalysisRepo(session).list_runs_for_opportunity(opp.id, limit=20)
                    if any(
                        run.status
                        in {AnalysisRunStatus.AWAITING_APPROVAL, AnalysisRunStatus.COMPLETED}
                        for run in runs
                    ):
                        valid_run_exists = True
                    else:
                        stale_ids.append(opp.id)
                        stale_threads.extend(run.thread_id for run in runs)

            if valid_run_exists:
                logger.info("Demo opportunity '%s' already seeded; skipping.", spec.company)
                continue

            for thread_id in stale_threads:
                await checkpointer.adelete_thread(thread_id)
            if stale_ids:
                async with session_factory.begin() as session:
                    opp_repo = OpportunityRepo(session)
                    for opp_id in stale_ids:
                        await opp_repo.delete_opportunity(opp_id)

            thread_id = str(uuid.uuid4())
            run_id = uuid.uuid4()
            async with session_factory.begin() as session:
                opp = await OpportunityRepo(session).create_opportunity(
                    company=spec.company,
                    role_title=spec.role_title,
                    raw_text=spec.raw_text,
                    sanitized_text=neutralize_jd_instructions(spec.raw_text),
                    source_url=spec.source_url,
                )
                if spec.initial_tracker_stage is not None:
                    await TrackerRepo(session).upsert(
                        opportunity_id=opp.id,
                        stage=spec.initial_tracker_stage,
                        notes="Initial demo bookmark prior to analysis approval.",
                    )
                await AnalysisRepo(session).create_run(
                    opportunity_id=opp.id,
                    thread_id=thread_id,
                    run_id=run_id,
                )

            cal_start = tomorrow + timedelta(days=offset)
            cal_end = cal_start + timedelta(minutes=90)
            status = await execute_analysis_graph(
                settings=settings,
                session_factory=session_factory,
                checkpointer=checkpointer,
                dependencies=dependencies,
                opportunity_id=opp.id,
                run_id=run_id,
                thread_id=thread_id,
                calendar_start=cal_start,
                calendar_end=cal_end,
            )
            logger.info(
                "Seeded analysis run %s for '%s' (status=%s).",
                run_id,
                spec.company,
                status.value,
            )

            if spec.approve_drafts:
                async with session_factory() as session:
                    run = await AnalysisRepo(session).get_run_by_id(run_id, include_drafts=True)
                    draft_ids = [draft.id for draft in (run.action_drafts if run else [])]
                for draft_id in draft_ids:
                    await decide_draft(
                        draft_id=draft_id,
                        decision="approved",
                        session_factory=session_factory,
                        checkpointer=checkpointer,
                        settings=settings,
                        dependencies=dependencies,
                    )
                logger.info(
                    "Approved and executed %d draft(s) for completed demo run %s.",
                    len(draft_ids),
                    run_id,
                )

            seeded_runs += 1

    return seeded_runs


async def check_demo_data(settings: Settings | None = None) -> bool:
    """Return True when all demo evidence sources and runs are present."""
    active_settings = resolve_seed_settings(settings or get_settings())
    engine = create_db_engine(active_settings.asyncpg_database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            evidence_repo = EvidenceRepo(session)
            for spec in _DEMO_SOURCES:
                if await evidence_repo.get_source_by_uri(spec.canonical_uri) is None:
                    return False
            grouped = await _find_demo_opportunities(session)
            for url in DEMO_OPPORTUNITY_URLS:
                opps = grouped[url]
                if not opps:
                    return False
                has_valid_run = False
                for opp in opps:
                    runs = await AnalysisRepo(session).list_runs_for_opportunity(opp.id, limit=20)
                    if any(
                        run.status
                        in {AnalysisRunStatus.AWAITING_APPROVAL, AnalysisRunStatus.COMPLETED}
                        for run in runs
                    ):
                        has_valid_run = True
                if not has_valid_run:
                    return False
        return True
    finally:
        await engine.dispose()


async def seed_demo(*, reset: bool = False, settings: Settings | None = None) -> None:
    """Seed ProofPath demo evidence, opportunities, and LangGraph runs."""
    active_settings = resolve_seed_settings(settings or get_settings())
    embedder = resolve_embedder(active_settings)
    engine = create_db_engine(active_settings.asyncpg_database_url)
    session_factory = create_session_factory(engine)
    try:
        if reset:
            await _ensure_checkpointer_setup(active_settings)
            async with postgres_checkpointer(settings=active_settings) as checkpointer:
                await _reset_demo_data(
                    session_factory, delete_thread_fn=checkpointer.adelete_thread
                )

        source_changes, chunk_embeddings = await _seed_evidence(session_factory, embedder)
        runs_seeded = await _seed_opportunities(
            settings=active_settings,
            session_factory=session_factory,
            embedder=embedder,
        )
        logger.info(
            "ProofPath demo seed complete (evidence_updated=%d, chunks_embedded=%d, runs_seeded=%d).",
            source_changes,
            chunk_embeddings,
            runs_seeded,
        )
    finally:
        await shutdown_tracing()
        await engine.dispose()


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser for `scripts/seed_demo.py`."""
    parser = argparse.ArgumentParser(
        description="Idempotently seed ProofPath demo evidence, opportunities, and analysis runs."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete previously seeded demo data before re-seeding.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Verify demo data is seeded and exit non-zero if missing.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for seeding ProofPath demo data."""
    args = build_arg_parser().parse_args(list(argv) if argv is not None else None)
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.value,
        format="%(asctime)s %(levelname)-5.5s [%(name)s] %(message)s",
    )
    if args.check_only:
        ok = asyncio.run(check_demo_data(settings))
        logger.info("Demo seed check: %s", "present" if ok else "missing")
        return 0 if ok else 1

    asyncio.run(seed_demo(reset=bool(args.reset), settings=settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
