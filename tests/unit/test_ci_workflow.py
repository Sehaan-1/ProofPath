"""Unit tests validating the CI workflow (`.github/workflows/ci.yml`)."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _load_workflow() -> dict[str, Any]:
    yaml_mod = importlib.import_module("yaml")
    loaded: Any = yaml_mod.safe_load(CI_WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _triggers(workflow: dict[str, Any]) -> Any:
    # PyYAML parses the unquoted `on:` key as boolean True (YAML 1.1); GitHub
    # Actions accepts both spellings, so accept either here.
    if "on" in workflow:
        return workflow["on"]
    return workflow.get(True)


def _job(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    job = jobs[name]
    assert isinstance(job, dict)
    return job


def _fast_checks_job(workflow: dict[str, Any]) -> dict[str, Any]:
    return _job(workflow, "fast-checks")


def _integration_job(workflow: dict[str, Any]) -> dict[str, Any]:
    return _job(workflow, "integration")


def _step_runs(job: dict[str, Any]) -> list[str]:
    steps = job["steps"]
    assert isinstance(steps, list)
    return [str(step["run"]) for step in steps if isinstance(step, dict) and "run" in step]


@pytest.mark.unit
def test_ci_workflow_exists_and_parses() -> None:
    assert CI_WORKFLOW_PATH.exists()
    workflow = _load_workflow()
    assert workflow["name"] == "CI"


@pytest.mark.unit
def test_ci_workflow_runs_on_every_push_and_pull_request() -> None:
    workflow = _load_workflow()
    triggers = _triggers(workflow)
    assert isinstance(triggers, dict)
    assert "push" in triggers
    assert "pull_request" in triggers


@pytest.mark.unit
def test_fast_checks_job_uses_ubuntu_and_python_311() -> None:
    workflow = _load_workflow()
    job = _fast_checks_job(workflow)

    assert job["runs-on"] == "ubuntu-latest"

    steps = job["steps"]
    assert isinstance(steps, list)
    uses = [str(step["uses"]) for step in steps if isinstance(step, dict) and "uses" in step]
    assert any(action.startswith("actions/checkout@") for action in uses)
    assert any(action.startswith("actions/setup-python@") for action in uses)

    setup_step = next(
        step
        for step in steps
        if isinstance(step, dict) and str(step.get("uses", "")).startswith("actions/setup-python@")
    )
    assert str(setup_step["with"]["python-version"]) == "3.11"


@pytest.mark.unit
def test_fast_checks_install_dev_extras_and_run_ruff_mypy_pytest() -> None:
    workflow = _load_workflow()
    job = _fast_checks_job(workflow)
    runs = "\n".join(_step_runs(job))

    assert 'pip install -e ".[dev]"' in runs
    assert "ruff check" in runs
    assert "mypy src/" in runs
    assert "pytest tests/unit" in runs


@pytest.mark.unit
def test_fast_checks_need_no_services_or_secrets() -> None:
    workflow = _load_workflow()
    job = _fast_checks_job(workflow)

    # Fast checks are service-free; service-backed integration checks run in the
    # separate `integration` job and must not slow this job down.
    assert "services" not in job

    # Least privilege: the workflow only reads the repository and needs no secrets.
    permissions = workflow["permissions"]
    assert isinstance(permissions, dict)
    assert permissions["contents"] == "read"
    assert "${{ secrets." not in CI_WORKFLOW_PATH.read_text(encoding="utf-8")


@pytest.mark.unit
def test_integration_job_spins_up_postgres_and_redis_services() -> None:
    workflow = _load_workflow()
    job = _integration_job(workflow)

    services = job["services"]
    assert isinstance(services, dict)

    postgres = services["postgres"]
    assert isinstance(postgres, dict)
    assert postgres["image"] == "pgvector/pgvector:pg16"
    assert postgres["ports"] == ["5432:5432"]
    assert "pg_isready" in str(postgres["options"])
    postgres_env = postgres["env"]
    assert isinstance(postgres_env, dict)
    assert postgres_env["POSTGRES_USER"] == "proofpath"
    assert postgres_env["POSTGRES_PASSWORD"] == "proofpath"
    assert postgres_env["POSTGRES_DB"] == "proofpath"

    redis = services["redis"]
    assert isinstance(redis, dict)
    assert redis["image"] == "redis:7-alpine"
    assert redis["ports"] == ["6379:6379"]
    assert "redis-cli" in str(redis["options"])
    assert "ping" in str(redis["options"])


@pytest.mark.unit
def test_integration_job_wires_database_and_redis_urls() -> None:
    workflow = _load_workflow()
    job = _integration_job(workflow)

    env = job["env"]
    assert isinstance(env, dict)
    assert (
        env["DATABASE_URL"] == "postgresql+asyncpg://proofpath:proofpath@localhost:5432/proofpath"
    )
    assert env["REDIS_URL"] == "redis://localhost:6379/0"


@pytest.mark.unit
def test_integration_job_runs_migrations_integration_tests_and_mcp_smoke() -> None:
    workflow = _load_workflow()
    job = _integration_job(workflow)
    runs = "\n".join(_step_runs(job))

    assert "alembic upgrade head" in runs
    assert "pytest tests/integration" in runs
    # The MCP client smoke test drives the real `mcp.Client` (stdio subprocess
    # and Streamable HTTP) against live PostgreSQL.
    assert "test_mcp_server_postgres.py" in runs
    assert "test_mcp_actions_postgres.py" in runs


@pytest.mark.unit
def test_integration_job_uses_ubuntu_and_python_311() -> None:
    workflow = _load_workflow()
    job = _integration_job(workflow)

    assert job["runs-on"] == "ubuntu-latest"

    steps = job["steps"]
    assert isinstance(steps, list)
    setup_step = next(
        step
        for step in steps
        if isinstance(step, dict) and str(step.get("uses", "")).startswith("actions/setup-python@")
    )
    assert str(setup_step["with"]["python-version"]) == "3.11"
