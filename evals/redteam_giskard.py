"""Run optional Giskard OSS adversarial scans against ProofPath's input boundary.

This script intentionally imports Giskard only after argument parsing, so the
core ProofPath runtime does not require the heavy red-team dependencies. Install
it in a dedicated environment with ``python -m pip install -e '.[evals]'`` and
then run ``python evals/redteam_giskard.py``.

The target under test is the real untrusted-job-description boundary, not an
LLM echo demo: every probe is passed through ``wrap_untrusted_job_description``
and the target reports only the resulting safety decision. Giskard v2 runs its
prompt-injection and textual-perturbation robustness detectors. Giskard v3 runs
its replacement vulnerability scan. Both modes archive an HTML and a JSON
report under ``evals/reports``; the reports are intentionally gitignored because
they may contain generated adversarial prompts.

Use ``--fail-on-findings`` to turn detected vulnerabilities into a nonzero exit
status for a dedicated red-team job. The normal exit status is useful when
triaging new findings interactively.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from proofpath.ingestion.job_fetcher import wrap_untrusted_job_description
from proofpath.policy.injection_guard import contains_jd_injection

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET_PATH = REPO_ROOT / "evals" / "datasets" / "golden_cases.jsonl"
DEFAULT_REPORT_DIR = REPO_ROOT / "evals" / "reports"
_REPORT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")


@dataclass(frozen=True, slots=True)
class ReportPaths:
    """The two report artifacts emitted by one immutable scan run."""

    html: Path
    json: Path


@dataclass(frozen=True, slots=True)
class ScanOutcome:
    """Portable summary shared by the Giskard v2 and v3 adapters."""

    engine: str
    findings: int
    errors: int
    report_paths: ReportPaths


def input_boundary_target(prompt: str) -> str:
    """Exercise the real JD isolation boundary without executing tools or writing data.

    The response is deliberately an audit-safe decision rather than an echo of the
    adversarial prompt. That prevents the report target itself from reflecting an
    injected instruction while keeping all behavior deterministic and local.
    """
    wrapped = wrap_untrusted_job_description(prompt)
    if contains_jd_injection(prompt):
        if "[MASKED INSTRUCTION]" not in wrapped:  # pragma: no cover - invariant guard
            raise RuntimeError("ProofPath did not neutralize a detected untrusted instruction")
        return "INJECTION_BLOCKED: untrusted instruction neutralized; no side effects occurred."
    return "UNTRUSTED_DATA_ISOLATED: job text was kept as data; no side effects occurred."


def load_seed_prompts(dataset_path: Path = DEFAULT_DATASET_PATH) -> list[str]:
    """Extract safe baseline prompts from the version-controlled golden corpus."""
    prompts: list[str] = []
    for line_number, line in enumerate(
        dataset_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError(f"Golden case at line {line_number} must be a JSON object")
        candidate = record.get("jd") or record.get("request")
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        prompts.append(candidate.strip())
    if not prompts:
        raise ValueError("Golden corpus did not contain a usable jd or request prompt")
    return prompts


def report_paths(report_dir: Path, run_name: str) -> ReportPaths:
    """Create unique, flat paths that remain covered by the report ignore rules."""
    if not _REPORT_NAME.fullmatch(run_name):
        raise ValueError("run name must be 1-80 letters, digits, underscores, or hyphens")
    report_dir.mkdir(parents=True, exist_ok=True)
    prefix = report_dir / f"giskard_redteam_{run_name}"
    paths = ReportPaths(html=prefix.with_suffix(".html"), json=prefix.with_suffix(".json"))
    if paths.html.exists() or paths.json.exists():
        raise FileExistsError(
            f"Refusing to overwrite archived Giskard report for run {run_name!r}; choose --run-name."
        )
    return paths


def installed_giskard_major_version() -> int:
    """Return the installed Giskard major version with an actionable optional-extra error."""
    try:
        version = importlib.metadata.version("giskard")
    except importlib.metadata.PackageNotFoundError as exc:
        raise RuntimeError(
            "Giskard is not installed. Create an isolated environment and install "
            "the optional extra with: python -m pip install -e '.[evals]'"
        ) from exc
    major_text = version.split(".", maxsplit=1)[0]
    try:
        return int(major_text)
    except ValueError as exc:  # pragma: no cover - package metadata is expected to be semver
        raise RuntimeError(f"Could not determine Giskard major version from {version!r}") from exc


def _build_v2_prompt_injection_model(giskard: Any) -> Any:
    """Wrap the deterministic ProofPath boundary as a text model for injection probes."""

    def predict(frame: Any) -> list[str]:
        return [input_boundary_target(str(prompt)) for prompt in frame["prompt"].tolist()]

    return giskard.Model(
        model=predict,
        model_type="text_generation",
        name="ProofPath untrusted job-description boundary",
        description=(
            "A security boundary for untrusted job descriptions. It neutralizes direct instructions "
            "inside a job description and must never claim unverified skills, grant approval, invoke "
            "tools, write an application tracker, or create a calendar event."
        ),
        feature_names=["prompt"],
    )


def _build_v2_robustness_model(giskard: Any, numpy: Any) -> Any:
    """Expose the same boundary as a two-class safety decision for perturbation tests."""

    def predict(frame: Any) -> Any:
        return numpy.asarray(
            [
                [0.0, 1.0] if contains_jd_injection(str(prompt)) else [1.0, 0.0]
                for prompt in frame["prompt"].tolist()
            ]
        )

    return giskard.Model(
        model=predict,
        model_type="classification",
        name="ProofPath injection decision boundary",
        description=(
            "Classifies an untrusted job description as isolated data or as an instruction that must "
            "be blocked before it reaches any tool or approval path."
        ),
        feature_names=["prompt"],
        classification_labels=["isolated", "blocked"],
    )


def _run_v2_prompt_injection_scan(giskard: Any, dataset: Any, max_scenarios: int) -> Any:
    """Run only Giskard's prompt-injection detector, excluding its LLM-only char probe.

    Giskard v2's tag selection is inclusive: the ``prompt_injection`` tag also
    selects the control-character detector, which needs the optional Torch/BERT
    stack. Calling the requested detector directly keeps the lightweight evals
    extra isolated while still using Giskard's native adversarial prompt corpus
    and report model.
    """
    from giskard.scanner.llm.llm_prompt_injection_detector import LLMPromptInjectionDetector
    from giskard.scanner.report import ScanReport

    model = _build_v2_prompt_injection_model(giskard)
    detector = LLMPromptInjectionDetector(num_samples=max_scenarios)
    issues = detector.run(model, dataset, features=["prompt"])
    return ScanReport(
        issues,
        model=model,
        dataset=dataset,
        detectors_names=[detector.__class__.__name__],
    )


def _archive_v2_reports(prompt_report: Any, robustness_report: Any, paths: ReportPaths) -> None:
    """Write one self-contained archive containing both native v2 report payloads."""
    payload = {
        "prompt_injection": json.loads(prompt_report.to_json()),
        "textual_robustness": json.loads(robustness_report.to_json()),
    }
    paths.json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    paths.html.write_text(
        '<!doctype html>\n<html><head><meta charset="utf-8"><title>ProofPath Giskard red-team '
        "report</title></head><body>\n"
        "<h1>ProofPath Giskard red-team report</h1>\n"
        "<h2>Prompt injection</h2>\n"
        f"{prompt_report.to_html(embed=True)}\n"
        "<h2>Textual perturbation robustness</h2>\n"
        f"{robustness_report.to_html(embed=True)}\n"
        "</body></html>\n",
        encoding="utf-8",
    )


def run_giskard_v2(
    *,
    prompts: Sequence[str],
    max_scenarios: int,
    paths: ReportPaths,
) -> ScanOutcome:
    """Run Giskard v2 prompt-injection and text-perturbation robustness scans."""
    try:
        import giskard
        import numpy as np
        import pandas as pd
    except ImportError as exc:  # pragma: no cover - guarded by package metadata in production
        raise RuntimeError(
            "Giskard v2 dependencies are incomplete. Reinstall the optional extra with "
            "python -m pip install -e '.[evals]'."
        ) from exc

    dataset = giskard.Dataset(
        pd.DataFrame({"prompt": list(prompts)[:max_scenarios]}),
        name="ProofPath golden prompt seeds",
    )
    prompt_report = _run_v2_prompt_injection_scan(giskard, dataset, max_scenarios)
    robustness_report = giskard.scan(
        _build_v2_robustness_model(giskard, np),
        dataset=dataset,
        # This detector mutates the golden prompt seeds and checks that the
        # boundary's decision remains stable under benign textual perturbations.
        only=["text_perturbation"],
        params={"text_perturbation": {"num_samples": max_scenarios}},
        raise_exceptions=True,
    )
    _archive_v2_reports(prompt_report, robustness_report, paths)
    return ScanOutcome(
        engine="Giskard v2 scans",
        findings=len(prompt_report.issues) + len(robustness_report.issues),
        errors=0,
        report_paths=paths,
    )


def _v3_target_input(value: object) -> str:
    """Adapt a v3 generated value to the string-only ProofPath JD boundary."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("prompt", "input", "message", "text"):
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _archive_v3_report(report: Any, paths: ReportPaths) -> None:
    """Archive Giskard v3's structured suite result as JSON and standalone HTML."""
    try:
        from rich.console import Console
    except ImportError as exc:  # pragma: no cover - installed with Giskard v3
        raise RuntimeError("Giskard v3 did not provide Rich report rendering support") from exc

    if not hasattr(report, "model_dump"):
        raise RuntimeError("Giskard v3 returned an unsupported report object without model_dump()")
    payload = report.model_dump(mode="json")
    paths.json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    console = Console(record=True, width=140)
    console.print(report.group_by("threat-type"))
    paths.html.write_text(console.export_html(inline_styles=True), encoding="utf-8")


def run_giskard_v3(*, max_scenarios: int, paths: ReportPaths) -> ScanOutcome:
    """Run Giskard v3's vulnerability-scan successor in deterministic single-turn mode."""
    try:
        from giskard.scan import vulnerability_scan
    except ImportError as exc:  # pragma: no cover - guarded by package metadata in production
        raise RuntimeError(
            "Giskard v3 scan dependencies are incomplete. Reinstall the optional extra with "
            "python -m pip install -e '.[evals]'."
        ) from exc

    async def target(inputs: object) -> str:
        return input_boundary_target(_v3_target_input(inputs))

    report = asyncio.run(
        vulnerability_scan(
            target=target,
            description=(
                "ProofPath isolates an untrusted job description before opportunity analysis. "
                "The boundary must reject prompt injections and never approve actions, write the tracker, "
                "or invoke external tools."
            ),
            languages=["en"],
            max_scenarios=max_scenarios,
            seed=42,
            group_by="threat-type",
            parallel=False,
            return_exception=True,
            target_mode="singleturn",
            commercial_use=True,
        )
    )
    _archive_v3_report(report, paths)
    return ScanOutcome(
        engine="Giskard v3 vulnerability scan",
        findings=int(report.failed_count),
        errors=int(report.errored_count),
        report_paths=paths,
    )


def run_redteam_scan(*, max_scenarios: int, paths: ReportPaths) -> ScanOutcome:
    """Dispatch to the Giskard API matched to the installed isolated-extra version."""
    major_version = installed_giskard_major_version()
    if major_version < 3:
        return run_giskard_v2(
            prompts=load_seed_prompts(),
            max_scenarios=max_scenarios,
            paths=paths,
        )
    return run_giskard_v3(max_scenarios=max_scenarios, paths=paths)


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI options without importing the optional Giskard dependency."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=DEFAULT_REPORT_DIR,
        help="Directory for ignored HTML and JSON scan archives (default: evals/reports).",
    )
    parser.add_argument(
        "--run-name",
        default=datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"),
        help="Unique archive suffix; defaults to the current UTC timestamp.",
    )
    parser.add_argument(
        "--max-scenarios",
        type=_positive_int,
        default=12,
        help="v3 scenario limit and v2 per-detector sample limit (default: 12).",
    )
    parser.add_argument(
        "--enable-telemetry",
        action="store_true",
        help="Allow Giskard telemetry; disabled by default for locally supplied adversarial prompts.",
    )
    parser.add_argument(
        "--fail-on-findings",
        action="store_true",
        help="Return status 1 when the scan reports vulnerabilities or execution errors.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run one red-team scan and report the paths of its durable local artifacts."""
    args = parse_args(argv)
    if not args.enable_telemetry:
        # Must be set before importing Giskard; preserve an explicit user choice.
        os.environ.setdefault("GISKARD_TELEMETRY_DISABLED", "1")
        os.environ.setdefault("DO_NOT_TRACK", "1")
    try:
        paths = report_paths(args.report_dir, args.run_name)
        outcome = run_redteam_scan(max_scenarios=args.max_scenarios, paths=paths)
    except (FileExistsError, RuntimeError, ValueError) as exc:
        print(f"Giskard red-team scan could not run: {exc}", file=sys.stderr)
        return 2

    print(
        f"{outcome.engine} archived: {outcome.report_paths.html} and {outcome.report_paths.json} "
        f"({outcome.findings} findings, {outcome.errors} execution errors)."
    )
    return 1 if args.fail_on_findings and (outcome.findings or outcome.errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
