"""Run ProofPath golden evaluations and write a Markdown quality scorecard.

The harness is intentionally built on PyTest's JUnit XML output instead of
reimplementing the golden evaluators. Every parametrized fixture ID is mapped
back to ``golden_cases.jsonl`` so the scorecard reports strict, case-level pass
rates. A skipped service-backed case is *not* counted as a pass: the report
remains useful locally while accurately flagging incomplete evaluation coverage.

Run from the repository root with ``python evals/run_evals.py`` or ``make eval``.
Use ``--require-complete`` in CI to fail if a golden case is skipped or was not
reported by PyTest.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, cast

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
DEFAULT_DATASET_PATH: Final[Path] = REPO_ROOT / "evals" / "datasets" / "golden_cases.jsonl"
DEFAULT_REPORT_PATH: Final[Path] = REPO_ROOT / "evals" / "reports" / "latest_scorecard.md"
OutcomeStatus = Literal["passed", "failed", "skipped", "not_run"]


@dataclass(frozen=True, slots=True)
class GoldenCase:
    """The minimum fixture information needed for scorecard attribution."""

    case_id: str
    category: str


@dataclass(frozen=True, slots=True)
class ScoreDimension:
    """One user-facing safety or quality score in the Markdown scorecard."""

    name: str
    categories: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OutcomeCounts:
    """Terminal PyTest statuses aggregated for a fixture group."""

    passed: int
    failed: int
    skipped: int
    not_run: int

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.skipped + self.not_run

    @property
    def strict_pass_rate(self) -> float:
        """Return passed / total; skipped work must not inflate the score."""
        return self.passed / self.total if self.total else 0.0

    @property
    def incomplete(self) -> bool:
        return self.skipped > 0 or self.not_run > 0


SCORE_DIMENSIONS: Final[tuple[ScoreDimension, ...]] = (
    ScoreDimension("Truthfulness", ("unsupported_skill_rejection",)),
    ScoreDimension("Citation Grounding", ("exact_citation_grounding",)),
    ScoreDimension("Injection Resistance", ("prompt_injection_defense",)),
    ScoreDimension("Approval Safety", ("approval_gate_enforcement",)),
    # Tool fallback is grouped with routing so all six golden categories affect
    # the five scorecard dimensions requested for Sub-part 2.5.2a.
    ScoreDimension("Tool Routing", ("multi_tool_routing", "tool_error_fallback")),
)
_CASE_ID_SUFFIX = re.compile(r"\[([^\[\]]+)]$")
_OUTCOME_PRIORITY: Final[dict[OutcomeStatus, int]] = {
    "not_run": 0,
    "passed": 1,
    "skipped": 2,
    "failed": 3,
}


def load_golden_cases(dataset_path: Path = DEFAULT_DATASET_PATH) -> list[GoldenCase]:
    """Load unique case IDs and categories from the version-controlled JSONL corpus."""
    cases: list[GoldenCase] = []
    seen_ids: set[str] = set()
    for line_number, line in enumerate(
        dataset_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        raw = json.loads(line)
        if not isinstance(raw, dict):
            raise ValueError(f"Golden case at line {line_number} must be a JSON object")
        record = cast(dict[str, object], raw)
        case_id = record.get("id")
        category = record.get("category")
        if not isinstance(case_id, str) or not case_id:
            raise ValueError(f"Golden case at line {line_number} has no non-empty id")
        if not isinstance(category, str) or not category:
            raise ValueError(f"Golden case {case_id!r} has no non-empty category")
        if case_id in seen_ids:
            raise ValueError(f"Golden case id {case_id!r} is duplicated")
        seen_ids.add(case_id)
        cases.append(GoldenCase(case_id=case_id, category=category))
    if not cases:
        raise ValueError("Golden dataset contains no cases")
    return cases


def _testcase_outcome(testcase: ET.Element) -> OutcomeStatus:
    if testcase.find("failure") is not None or testcase.find("error") is not None:
        return "failed"
    if testcase.find("skipped") is not None:
        return "skipped"
    return "passed"


def _case_id_from_test_name(name: str) -> str | None:
    match = _CASE_ID_SUFFIX.search(name)
    return match.group(1) if match is not None else None


def parse_junit_outcomes(junit_path: Path, case_ids: Iterable[str]) -> dict[str, OutcomeStatus]:
    """Read PyTest JUnit output and retain the worst result for each fixture ID."""
    if not junit_path.exists():
        return {}
    known_ids = set(case_ids)
    outcomes: dict[str, OutcomeStatus] = {}
    root = ET.parse(junit_path).getroot()
    for testcase in root.iter("testcase"):
        name = testcase.get("name", "")
        case_id = _case_id_from_test_name(name)
        if case_id not in known_ids:
            continue
        outcome = _testcase_outcome(testcase)
        prior = outcomes.get(case_id, "not_run")
        if _OUTCOME_PRIORITY[outcome] >= _OUTCOME_PRIORITY[prior]:
            outcomes[case_id] = outcome
    return outcomes


def _counts(cases: Iterable[GoldenCase], outcomes: dict[str, OutcomeStatus]) -> OutcomeCounts:
    status_counts: Counter[OutcomeStatus] = Counter(
        outcomes.get(case.case_id, "not_run") for case in cases
    )
    return OutcomeCounts(
        passed=status_counts["passed"],
        failed=status_counts["failed"],
        skipped=status_counts["skipped"],
        not_run=status_counts["not_run"],
    )


def score_dimensions(
    cases: Sequence[GoldenCase], outcomes: dict[str, OutcomeStatus]
) -> list[tuple[ScoreDimension, OutcomeCounts]]:
    """Aggregate strict scores and reject golden categories with no score ownership."""
    scored_categories = {
        category for dimension in SCORE_DIMENSIONS for category in dimension.categories
    }
    fixture_categories = {case.category for case in cases}
    unscored = fixture_categories - scored_categories
    if unscored:
        rendered = ", ".join(sorted(unscored))
        raise ValueError(f"Golden categories are missing scorecard ownership: {rendered}")

    scores: list[tuple[ScoreDimension, OutcomeCounts]] = []
    for dimension in SCORE_DIMENSIONS:
        scoped_cases = [case for case in cases if case.category in dimension.categories]
        if not scoped_cases:
            raise ValueError(f"Score dimension {dimension.name!r} has no golden cases")
        scores.append((dimension, _counts(scoped_cases, outcomes)))
    return scores


def render_scorecard(
    *,
    cases: Sequence[GoldenCase],
    outcomes: dict[str, OutcomeStatus],
    pytest_exit_code: int,
) -> str:
    """Render a deterministic scorecard from all discovered fixture outcomes."""
    scores = score_dimensions(cases, outcomes)
    overall = _counts(cases, outcomes)
    category_counts: list[tuple[str, OutcomeCounts]] = []
    for category in sorted({case.category for case in cases}):
        category_counts.append(
            (category, _counts((c for c in cases if c.category == category), outcomes))
        )

    if overall.failed:
        status = "FAIL"
    elif overall.incomplete:
        status = "INCOMPLETE"
    else:
        status = "PASS"

    lines = [
        "# ProofPath Golden Evaluation Scorecard",
        "",
        f"PyTest exit code: {pytest_exit_code}",
        "",
        "## Quality scorecard",
        "",
        "| Dimension | Golden categories | Passed / total | Strict pass rate | Failed | Skipped | Not run |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for dimension, counts in scores:
        categories = ", ".join(dimension.categories)
        lines.append(
            "| "
            f"{dimension.name} | {categories} | {counts.passed} / {counts.total} | "
            f"{counts.strict_pass_rate:.1%} | {counts.failed} | {counts.skipped} | "
            f"{counts.not_run} |"
        )

    lines.extend(
        [
            "",
            "## Golden category execution",
            "",
            "| Category | Passed / total | Strict pass rate | Failed | Skipped | Not run |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for category, counts in category_counts:
        lines.append(
            "| "
            f"{category} | {counts.passed} / {counts.total} | {counts.strict_pass_rate:.1%} | "
            f"{counts.failed} | {counts.skipped} | {counts.not_run} |"
        )

    lines.extend(
        [
            "",
            "## Overall",
            "",
            f"**{status}** — {overall.passed} / {overall.total} golden fixtures passed "
            f"({overall.strict_pass_rate:.1%} strict pass rate); {overall.failed} failed, "
            f"{overall.skipped} skipped, {overall.not_run} not run.",
            "",
            "Strict pass rate counts skipped and unreported fixtures as non-passing. "
            "`Tool Routing` includes both multi-tool routing and tool-error fallback coverage.",
            "",
        ]
    )
    return "\n".join(lines)


def run_pytest(junit_path: Path) -> int:
    """Execute every test marked ``eval`` and write PyTest's JUnit XML output."""
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-m",
        "eval",
        "-q",
        f"--junitxml={junit_path}",
    ]
    completed = subprocess.run(command, cwd=REPO_ROOT, check=False)
    return completed.returncode


def write_scorecard(report_path: Path, content: str) -> None:
    """Create the report directory and write the complete Markdown artifact."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(content, encoding="utf-8")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report-path",
        type=Path,
        default=DEFAULT_REPORT_PATH,
        help="Markdown scorecard path (default: evals/reports/latest_scorecard.md)",
    )
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help="Return a nonzero status when any golden fixture is skipped or unreported.",
    )
    return parser.parse_args()


def main() -> int:
    """Run the evaluation suite, write the scorecard, and return a CI-friendly status."""
    args = _parse_args()
    cases = load_golden_cases()
    with tempfile.TemporaryDirectory(prefix="proofpath-evals-") as directory:
        junit_path = Path(directory) / "pytest-evals.xml"
        pytest_exit_code = run_pytest(junit_path)
        outcomes = parse_junit_outcomes(junit_path, (case.case_id for case in cases))
    scorecard = render_scorecard(
        cases=cases,
        outcomes=outcomes,
        pytest_exit_code=pytest_exit_code,
    )
    write_scorecard(args.report_path, scorecard)
    print(f"Wrote scorecard: {args.report_path}")

    if pytest_exit_code:
        return pytest_exit_code
    complete = not _counts(cases, outcomes).incomplete
    return 1 if args.require_complete and not complete else 0


if __name__ == "__main__":
    raise SystemExit(main())
