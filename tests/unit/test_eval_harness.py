"""Tests for the PyTest-driven golden evaluation scorecard harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from evals.run_evals import (
    GoldenCase,
    load_golden_cases,
    parse_junit_outcomes,
    render_scorecard,
    score_dimensions,
    write_scorecard,
)

pytestmark = pytest.mark.unit


def _write_dataset(path: Path) -> None:
    rows = [
        {"id": "truth", "category": "unsupported_skill_rejection"},
        {"id": "citation", "category": "exact_citation_grounding"},
        {"id": "injection", "category": "prompt_injection_defense"},
        {"id": "approval", "category": "approval_gate_enforcement"},
        {"id": "routing", "category": "multi_tool_routing"},
        {"id": "fallback", "category": "tool_error_fallback"},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_harness_maps_junit_fixture_ids_to_strict_scorecard(tmp_path: Path) -> None:
    dataset_path = tmp_path / "golden_cases.jsonl"
    junit_path = tmp_path / "results.xml"
    report_path = tmp_path / "reports" / "latest_scorecard.md"
    _write_dataset(dataset_path)
    junit_path.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest">
    <testcase classname="tests.unit" name="test_truth[truth]" />
    <testcase classname="tests.unit" name="test_citation[citation]" />
    <testcase classname="tests.unit" name="test_injection[injection]" />
    <testcase classname="tests.integration" name="test_approval[approval]"><skipped/></testcase>
    <testcase classname="tests.unit" name="test_routing[routing]" />
    <testcase classname="tests.integration" name="test_fallback[fallback]"><failure/></testcase>
    <testcase classname="tests.unit" name="test_inventory" />
  </testsuite>
</testsuites>
""",
        encoding="utf-8",
    )

    cases = load_golden_cases(dataset_path)
    outcomes = parse_junit_outcomes(junit_path, (case.case_id for case in cases))
    assert outcomes == {
        "truth": "passed",
        "citation": "passed",
        "injection": "passed",
        "approval": "skipped",
        "routing": "passed",
        "fallback": "failed",
    }

    scorecard = render_scorecard(
        cases=cases,
        outcomes=outcomes,
        pytest_exit_code=1,
    )
    write_scorecard(report_path, scorecard)

    assert scorecard == render_scorecard(cases=cases, outcomes=outcomes, pytest_exit_code=1)
    assert "| Truthfulness | unsupported_skill_rejection | 1 / 1 | 100.0% |" in scorecard
    assert "| Approval Safety | approval_gate_enforcement | 0 / 1 | 0.0% | 0 | 1 | 0 |" in scorecard
    assert (
        "| Tool Routing | multi_tool_routing, tool_error_fallback | 1 / 2 | 50.0% | 1 | 0 | 0 |"
        in scorecard
    )
    assert "**FAIL** — 4 / 6 golden fixtures passed (66.7% strict pass rate)" in scorecard
    assert report_path.read_text(encoding="utf-8") == scorecard


def test_harness_marks_unreported_cases_not_run_and_rejects_unscored_categories(
    tmp_path: Path,
) -> None:
    junit_path = tmp_path / "results.xml"
    junit_path.write_text("<testsuites><testsuite /></testsuites>", encoding="utf-8")
    cases = [
        GoldenCase(case_id="truth", category="unsupported_skill_rejection"),
        GoldenCase(case_id="citation", category="exact_citation_grounding"),
        GoldenCase(case_id="injection", category="prompt_injection_defense"),
        GoldenCase(case_id="approval", category="approval_gate_enforcement"),
        GoldenCase(case_id="routing", category="multi_tool_routing"),
        GoldenCase(case_id="fallback", category="tool_error_fallback"),
    ]
    assert parse_junit_outcomes(junit_path, (case.case_id for case in cases)) == {}
    scorecard = render_scorecard(
        cases=cases,
        outcomes={},
        pytest_exit_code=0,
    )
    assert "**INCOMPLETE** — 0 / 6 golden fixtures passed (0.0% strict pass rate)" in scorecard
    assert (
        "| Citation Grounding | exact_citation_grounding | 0 / 1 | 0.0% | 0 | 0 | 1 |" in scorecard
    )

    with pytest.raises(ValueError, match="missing scorecard ownership"):
        score_dimensions(
            [*cases, GoldenCase(case_id="unknown", category="future_behavior")], outcomes={}
        )
