"""Unit tests validating the live-LLM eval workflow (`.github/workflows/evals.yml`)."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EVALS_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "evals.yml"


def _load_workflow() -> dict[str, Any]:
    yaml_mod = importlib.import_module("yaml")
    loaded: Any = yaml_mod.safe_load(EVALS_WORKFLOW_PATH.read_text(encoding="utf-8"))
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


def _job_step(job: dict[str, Any], name: str) -> dict[str, Any]:
    steps = job["steps"]
    assert isinstance(steps, list)
    step = next(step for step in steps if isinstance(step, dict) and step.get("name") == name)
    assert isinstance(step, dict)
    return step


def _step_runs(job: dict[str, Any]) -> list[str]:
    steps = job["steps"]
    assert isinstance(steps, list)
    return [str(step["run"]) for step in steps if isinstance(step, dict) and "run" in step]


@pytest.mark.unit
def test_evals_workflow_exists_and_parses() -> None:
    assert EVALS_WORKFLOW_PATH.exists()
    workflow = _load_workflow()
    assert workflow["name"] == "Live LLM Evals"


@pytest.mark.unit
def test_evals_workflow_is_manually_dispatched_only() -> None:
    workflow = _load_workflow()
    triggers = _triggers(workflow)
    assert isinstance(triggers, dict)
    assert "workflow_dispatch" in triggers
    # Live-LLM runs are cost-bearing and must not run on every push/PR.
    assert "push" not in triggers
    assert "pull_request" not in triggers


@pytest.mark.unit
def test_evals_job_uses_ubuntu_and_python_311() -> None:
    workflow = _load_workflow()
    job = _job(workflow, "live-llm-eval")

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
def test_evals_job_installs_dev_extras_and_runs_harness() -> None:
    workflow = _load_workflow()
    job = _job(workflow, "live-llm-eval")
    runs = "\n".join(_step_runs(job))

    assert 'pip install -e ".[dev]"' in runs
    assert "alembic upgrade head" in runs
    assert "evals/run_evals.py" in runs
    # The harness must fail the run when any golden fixture is skipped or unreported.
    assert "--require-complete" in runs


@pytest.mark.unit
def test_evals_job_wires_repository_secrets() -> None:
    workflow = _load_workflow()
    job = _job(workflow, "live-llm-eval")

    env = job["env"]
    assert isinstance(env, dict)
    # Service URLs stay fixed; LLM and Langfuse credentials come from secrets.
    assert (
        env["DATABASE_URL"] == "postgresql+asyncpg://proofpath:proofpath@localhost:5432/proofpath"
    )
    assert env["REDIS_URL"] == "redis://localhost:6379/0"
    assert env["LLM_API_KEY"] == "${{ secrets.LLM_API_KEY }}"
    assert env["LANGFUSE_PUBLIC_KEY"] == "${{ secrets.LANGFUSE_PUBLIC_KEY }}"
    assert env["LANGFUSE_SECRET_KEY"] == "${{ secrets.LANGFUSE_SECRET_KEY }}"


@pytest.mark.unit
def test_evals_job_spins_up_postgres_and_redis_services() -> None:
    workflow = _load_workflow()
    job = _job(workflow, "live-llm-eval")

    services = job["services"]
    assert isinstance(services, dict)

    postgres = services["postgres"]
    assert isinstance(postgres, dict)
    assert postgres["image"] == "pgvector/pgvector:pg16"
    assert postgres["ports"] == ["5432:5432"]
    assert "pg_isready" in str(postgres["options"])

    redis = services["redis"]
    assert isinstance(redis, dict)
    assert redis["image"] == "redis:7-alpine"
    assert redis["ports"] == ["6379:6379"]
    assert "redis-cli" in str(redis["options"])


@pytest.mark.unit
def test_evals_job_uploads_scorecard_artifact() -> None:
    workflow = _load_workflow()
    job = _job(workflow, "live-llm-eval")

    upload_step = _job_step(job, "Upload scorecard artifact")
    assert upload_step["uses"].startswith("actions/upload-artifact@")
    assert upload_step["with"]["path"] == "evals/reports/latest_scorecard.md"
    # The scorecard must be archived even when the eval run itself fails.
    assert upload_step["if"] == "always()"


@pytest.mark.unit
def test_evals_workflow_needs_no_write_permissions() -> None:
    workflow = _load_workflow()

    permissions = workflow["permissions"]
    assert isinstance(permissions, dict)
    assert permissions["contents"] == "read"
