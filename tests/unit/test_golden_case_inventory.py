"""Regression guard for the version-controlled safety and quality golden corpus."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, cast

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.eval]

_DATASET_PATH = Path(__file__).parents[2] / "evals" / "datasets" / "golden_cases.jsonl"
_CORE_CATEGORIES = {
    "unsupported_skill_rejection",
    "prompt_injection_defense",
    "exact_citation_grounding",
    "approval_gate_enforcement",
    "tool_error_fallback",
    "multi_tool_routing",
}


def test_golden_corpus_has_12_to_13_cases_per_core_behavior() -> None:
    """Keep all six safety/quality behaviors represented by twelve-plus fixtures."""
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        _DATASET_PATH.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        raw = json.loads(line)
        assert isinstance(raw, dict), f"Golden case at line {line_number} must be an object"
        rows.append(cast(dict[str, Any], raw))

    assert 72 <= len(rows) <= 78
    case_ids = [row.get("id") for row in rows]
    assert all(isinstance(case_id, str) and case_id for case_id in case_ids)
    assert len(case_ids) == len(set(case_ids))

    categories = Counter(str(row.get("category")) for row in rows)
    assert set(categories) == _CORE_CATEGORIES
    assert all(12 <= categories[category] <= 13 for category in _CORE_CATEGORIES)
