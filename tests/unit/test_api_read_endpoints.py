"""Read-only dashboard endpoints (Sub-slice 3.1.1) without external services."""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from proofpath.api import analysis_routes, routes
from proofpath.config import Settings
from proofpath.db.models import AnalysisRunStatus, EvidenceSourceType
from proofpath.main import create_app

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


@pytest.fixture
def client():
    app = create_app(settings=Settings(_env_file=None))
    app.state.settings = Settings(_env_file=None, embedding_model="hash", github_token=None)

    async def provide_session():
        yield MagicMock()

    app.dependency_overrides[routes.session_dependency] = provide_session
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        test_client.close()


def _evidence_source(**overrides):
    base = {
        "id": uuid4(),
        "source_type": EvidenceSourceType.RESUME,
        "title": "Resume — Sehaan",
        "canonical_uri": "file:///resume.md",
        "content_sha256": "a" * 64,
        "ingested_at": NOW,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_list_evidence_sources_maps_chunk_counts(client, monkeypatch):
    source = _evidence_source()
    repo = MagicMock()
    repo.list_sources_with_chunk_counts = AsyncMock(return_value=[(source, 7)])
    monkeypatch.setattr(routes, "EvidenceRepo", lambda _session: repo)

    response = client.get("/api/v1/evidence/sources")

    assert response.status_code == 200
    payload = response.json()
    assert payload == [
        {
            "id": str(source.id),
            "source_type": "resume",
            "title": "Resume — Sehaan",
            "canonical_uri": "file:///resume.md",
            "content_sha256": "a" * 64,
            "ingested_at": NOW.isoformat().replace("+00:00", "Z"),
            "chunk_count": 7,
        }
    ]
    repo.list_sources_with_chunk_counts.assert_awaited_once_with(
        source_type=None, limit=50, offset=0
    )


def test_list_evidence_sources_passes_filters(client, monkeypatch):
    repo = MagicMock()
    repo.list_sources_with_chunk_counts = AsyncMock(return_value=[])
    monkeypatch.setattr(routes, "EvidenceRepo", lambda _session: repo)

    response = client.get("/api/v1/evidence/sources?source_type=github_repo&limit=5&offset=10")

    assert response.status_code == 200
    assert response.json() == []
    repo.list_sources_with_chunk_counts.assert_awaited_once_with(
        source_type=EvidenceSourceType.GITHUB_REPO, limit=5, offset=10
    )


def _chunk(chunk_id, *, section="Experience", index=3, source=None):
    parent = source or SimpleNamespace(
        id=uuid4(),
        canonical_uri="https://github.com/sehaan/proofpath#readme",
        source_type=EvidenceSourceType.GITHUB_REPO,
        title="proofpath",
    )
    return SimpleNamespace(
        id=chunk_id,
        source_id=parent.id,
        canonical_uri=parent.canonical_uri,
        content="Built a FastAPI service with pgvector retrieval.",
        section_label=section,
        chunk_index=index,
        token_count=42,
        source=parent,
    )


def test_get_evidence_chunks_returns_snippets_in_request_order(client, monkeypatch):
    first, second = uuid4(), uuid4()
    chunks = [_chunk(second, index=1), _chunk(first, index=0)]
    repo = MagicMock()
    repo.get_chunks_by_ids = AsyncMock(return_value=chunks)
    monkeypatch.setattr(routes, "EvidenceRepo", lambda _session: repo)

    response = client.get(f"/api/v1/evidence/chunks?ids={first},{second},{first}")

    assert response.status_code == 200
    payload = response.json()
    # Deduplicated, in request order, with parent-source provenance attached.
    assert [item["chunk_id"] for item in payload] == [str(first), str(second)]
    assert payload[0]["canonical_uri"].startswith("https://github.com/")
    assert payload[0]["source_title"] == "proofpath"
    assert payload[0]["source_type"] == "github_repo"
    assert payload[0]["section_label"] == "Experience"
    assert payload[0]["token_count"] == 42
    assert payload[0]["score"] is None


def test_get_evidence_chunks_omits_unknown_ids(client, monkeypatch):
    known = uuid4()
    repo = MagicMock()
    repo.get_chunks_by_ids = AsyncMock(return_value=[_chunk(known)])
    monkeypatch.setattr(routes, "EvidenceRepo", lambda _session: repo)

    response = client.get(f"/api/v1/evidence/chunks?ids={known},{uuid4()}")

    assert response.status_code == 200
    assert [item["chunk_id"] for item in response.json()] == [str(known)]


def test_get_evidence_chunks_rejects_bad_input(client, monkeypatch):
    repo = MagicMock()
    repo.get_chunks_by_ids = AsyncMock(return_value=[])
    monkeypatch.setattr(routes, "EvidenceRepo", lambda _session: repo)

    response = client.get("/api/v1/evidence/chunks?ids=not-a-uuid")
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"

    too_many = ",".join(str(uuid4()) for _ in range(33))
    response = client.get(f"/api/v1/evidence/chunks?ids={too_many}")
    assert response.status_code == 422
    repo.get_chunks_by_ids.assert_not_awaited()


def test_list_opportunities_maps_summaries(client, monkeypatch):
    row = SimpleNamespace(
        id=uuid4(),
        company="Palo Alto Networks",
        role_title="Software Engineer, AI",
        source_url="https://jobs.example.com/123",
        created_at=NOW,
        requirement_count=9,
    )
    repo = MagicMock()
    repo.list_with_requirement_counts = AsyncMock(return_value=[row])
    monkeypatch.setattr(routes, "OpportunityRepo", lambda _session: repo)

    response = client.get("/api/v1/opportunities")

    assert response.status_code == 200
    payload = response.json()
    assert payload == [
        {
            "id": str(row.id),
            "company": "Palo Alto Networks",
            "role_title": "Software Engineer, AI",
            "source_url": "https://jobs.example.com/123",
            "created_at": NOW.isoformat().replace("+00:00", "Z"),
            "requirement_count": 9,
        }
    ]
    repo.list_with_requirement_counts.assert_awaited_once_with(company=None, limit=50, offset=0)


def test_list_opportunity_analyses_returns_runs(client, monkeypatch):
    opportunity_id = uuid4()
    run = SimpleNamespace(
        id=uuid4(),
        opportunity_id=opportunity_id,
        status=AnalysisRunStatus.AWAITING_APPROVAL,
        created_at=NOW,
    )
    opportunity_repo = MagicMock()
    opportunity_repo.get_by_id = AsyncMock(return_value=SimpleNamespace(id=opportunity_id))
    analysis_repo = MagicMock()
    analysis_repo.list_runs_for_opportunity = AsyncMock(return_value=[run])
    monkeypatch.setattr(routes, "OpportunityRepo", lambda _session: opportunity_repo)
    monkeypatch.setattr(routes, "AnalysisRepo", lambda _session: analysis_repo)

    response = client.get(f"/api/v1/opportunities/{opportunity_id}/analyses")

    assert response.status_code == 200
    assert response.json() == [
        {
            "analysis_run_id": str(run.id),
            "opportunity_id": str(opportunity_id),
            "status": "awaiting_approval",
            "created_at": NOW.isoformat().replace("+00:00", "Z"),
        }
    ]
    analysis_repo.list_runs_for_opportunity.assert_awaited_once_with(
        opportunity_id, limit=20, offset=0
    )


def test_list_opportunity_analyses_404s_for_missing_opportunity(client, monkeypatch):
    opportunity_repo = MagicMock()
    opportunity_repo.get_by_id = AsyncMock(return_value=None)
    analysis_repo = MagicMock()
    analysis_repo.list_runs_for_opportunity = AsyncMock(return_value=[])
    monkeypatch.setattr(routes, "OpportunityRepo", lambda _session: opportunity_repo)
    monkeypatch.setattr(routes, "AnalysisRepo", lambda _session: analysis_repo)

    response = client.get(f"/api/v1/opportunities/{uuid4()}/analyses")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    analysis_repo.list_runs_for_opportunity.assert_not_awaited()


def _metric_row(**overrides):
    base = {
        "analysis_run_id": uuid4(),
        "opportunity_id": uuid4(),
        "company": "Palo Alto Networks",
        "role_title": "Software Engineer, AI",
        "status": AnalysisRunStatus.COMPLETED,
        "created_at": NOW,
        "latency_ms": 4321,
        "total_tokens": 12345,
        "estimated_cost_usd": Decimal("0.0184"),
        "trace_id": "0123456789abcdef0123456789abcdef",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_list_analysis_runs_returns_metrics_without_trace_link_by_default(client, monkeypatch):
    row = _metric_row()
    repo = MagicMock()
    repo.list_run_metrics = AsyncMock(return_value=[row])
    monkeypatch.setattr(analysis_routes, "AnalysisRepo", lambda _session: repo)

    response = client.get("/api/v1/analyses?limit=10&offset=5")

    assert response.status_code == 200
    assert response.json() == [
        {
            "analysis_run_id": str(row.analysis_run_id),
            "opportunity_id": str(row.opportunity_id),
            "company": "Palo Alto Networks",
            "role_title": "Software Engineer, AI",
            "status": "completed",
            "created_at": NOW.isoformat().replace("+00:00", "Z"),
            "latency_ms": 4321,
            "total_tokens": 12345,
            "estimated_cost_usd": "0.0184",
            "trace_id": "0123456789abcdef0123456789abcdef",
            # `OBSERVABILITY_BACKEND=none`: never link to a trace that was not exported.
            "trace_url": None,
        }
    ]
    repo.list_run_metrics.assert_awaited_once_with(
        status=None, opportunity_id=None, limit=10, offset=5
    )


def test_list_analysis_runs_builds_langfuse_trace_link_when_configured(client, monkeypatch):
    row = _metric_row()
    repo = MagicMock()
    repo.list_run_metrics = AsyncMock(return_value=[row])
    monkeypatch.setattr(analysis_routes, "AnalysisRepo", lambda _session: repo)
    client.app.state.settings = Settings(
        _env_file=None,
        observability_backend="langfuse",
        langfuse_public_key="pk-lf-test",
        langfuse_secret_key="sk-lf-test",
        langfuse_host="https://langfuse.example.com",
        langfuse_project_id="proj_01",
    )

    body = client.get("/api/v1/analyses").json()

    assert body[0]["trace_url"] == (
        "https://langfuse.example.com/project/proj_01/traces/0123456789abcdef0123456789abcdef"
    )


def test_list_analysis_runs_passes_status_and_opportunity_filters(client, monkeypatch):
    repo = MagicMock()
    repo.list_run_metrics = AsyncMock(return_value=[])
    monkeypatch.setattr(analysis_routes, "AnalysisRepo", lambda _session: repo)
    opportunity_id = uuid4()

    response = client.get(
        f"/api/v1/analyses?status=failed&opportunity_id={opportunity_id}&limit=200"
    )

    assert response.status_code == 422
    repo.list_run_metrics.assert_not_awaited()

    assert (
        client.get(f"/api/v1/analyses?status=failed&opportunity_id={opportunity_id}").status_code
        == 200
    )
    repo.list_run_metrics.assert_awaited_once_with(
        status=AnalysisRunStatus.FAILED,
        opportunity_id=opportunity_id,
        limit=50,
        offset=0,
    )
