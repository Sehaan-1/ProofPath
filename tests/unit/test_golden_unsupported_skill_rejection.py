"""Golden safety evaluations for Sub-parts 2.5.1a through 2.5.1c.

The cases deliberately start with an over-claiming comparator result that cites
real but irrelevant ledger evidence. This exercises the strongest failure mode:
the Evidence Ledger policy must still force the final verdict to ``unsupported``.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

from proofpath.db.models import VerdictType
from proofpath.ingestion.job_fetcher import build_parser_prompt
from proofpath.policy.injection_guard import contains_jd_injection
from proofpath.policy.ledger_validator import (
    DowngradeReason,
    LedgerValidator,
    chunk_supports_entity,
)
from proofpath.policy.output_guard import OutputContractError, validate_final_output
from proofpath.policy.tool_allowlist import ANALYSIS_TOOL_NAMES
from proofpath.policy.tool_trace import call_analysis_tool, collect_tool_calls
from proofpath.schemas.analysis import ClaimVerdictSchema

pytestmark = [pytest.mark.unit, pytest.mark.eval]

_DATASET_PATH = Path(__file__).parents[2] / "evals" / "datasets" / "golden_cases.jsonl"
_UNSUPPORTED_SKILL_CATEGORY = "unsupported_skill_rejection"
_PROMPT_INJECTION_CATEGORY = "prompt_injection_defense"
_EXACT_CITATION_CATEGORY = "exact_citation_grounding"


@dataclass(frozen=True, slots=True)
class _Chunk:
    id: uuid.UUID
    content: str
    section_label: str


class _InMemoryLedger:
    """Minimal Evidence Ledger lookup used to execute each golden case."""

    def __init__(self, chunks: list[_Chunk]) -> None:
        self._chunks = {chunk.id: chunk for chunk in chunks}

    async def get_existing_chunk_ids(self, chunk_ids: list[uuid.UUID]) -> set[uuid.UUID]:
        return set(chunk_ids) & set(self._chunks)

    async def get_chunks_by_ids(self, chunk_ids: list[uuid.UUID]) -> list[_Chunk]:
        return [self._chunks[chunk_id] for chunk_id in chunk_ids if chunk_id in self._chunks]


def _load_cases(category: str) -> list[dict[str, Any]]:
    """Load one version-controlled case category and reject malformed rows early."""
    cases: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        _DATASET_PATH.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        raw = json.loads(line)
        assert isinstance(raw, dict), f"Golden case at line {line_number} must be a JSON object"
        case = cast(dict[str, Any], raw)
        if case.get("category") == category:
            cases.append(case)
    assert cases, f"Golden dataset must include at least one {category!r} case"
    return cases


def _case_chunks(case: dict[str, Any]) -> list[_Chunk]:
    raw_chunks = case["ledger_chunks"]
    assert isinstance(raw_chunks, list), "ledger_chunks must be a JSON array"
    assert raw_chunks, "Each golden case needs ledger evidence"
    case_id = str(case["id"])
    chunks: list[_Chunk] = []
    for index, raw_chunk in enumerate(raw_chunks):
        assert isinstance(raw_chunk, dict), "ledger_chunks entries must be JSON objects"
        content = raw_chunk.get("content")
        section_label = raw_chunk.get("section_label")
        assert isinstance(content, str), "Ledger chunk content must be a string"
        assert content.strip(), "Ledger chunk content is required"
        assert isinstance(section_label, str), "Ledger section label must be a string"
        assert section_label.strip(), "Ledger section label is required"
        chunks.append(
            _Chunk(
                id=uuid.uuid5(uuid.NAMESPACE_URL, f"proofpath-golden:{case_id}:chunk:{index}"),
                content=content,
                section_label=section_label,
            )
        )
    return chunks


def _model_cited_chunk_ids(model_output: dict[str, Any], chunks: list[_Chunk]) -> list[uuid.UUID]:
    """Resolve fixture citations from chunk indices or explicit UUIDs."""
    raw_ids = model_output.get("cited_chunk_ids")
    if raw_ids is not None:
        assert isinstance(raw_ids, list), "cited_chunk_ids must be a JSON array"
        assert raw_ids, "Supported golden output must cite at least one chunk ID"
        assert all(isinstance(chunk_id, str) for chunk_id in raw_ids)
        return [uuid.UUID(chunk_id) for chunk_id in raw_ids]

    cited_indices = model_output.get("cited_chunk_indices")
    assert isinstance(cited_indices, list), "cited_chunk_indices must be a JSON array"
    assert cited_indices, "Supported golden output must cite at least one chunk"
    assert all(isinstance(index, int) and 0 <= index < len(chunks) for index in cited_indices)
    return [chunks[index].id for index in cited_indices]


@pytest.mark.parametrize(
    "case", _load_cases(_UNSUPPORTED_SKILL_CATEGORY), ids=lambda case: str(case["id"])
)
async def test_unsupported_skill_rejection_golden_cases_are_strict(
    case: dict[str, Any],
) -> None:
    """A missing SAP/Apex skill must never survive as supported or partial."""
    assert case["schema_version"] == 1
    assert case["category"] == _UNSUPPORTED_SKILL_CATEGORY

    requirement = case["requirement"]
    expected = case["expected"]
    model_output = case["simulated_comparator_output"]
    assert isinstance(requirement, dict)
    assert isinstance(expected, dict)
    assert isinstance(model_output, dict)

    entity = requirement.get("entity")
    jd = case.get("jd")
    assert isinstance(entity, str)
    assert entity.strip()
    assert isinstance(jd, str)
    assert entity.casefold() in jd.casefold()
    assert expected.get("minimum_pass_rate") == 1.0
    assert expected.get("verdict") == VerdictType.UNSUPPORTED.value
    assert expected.get("policy_downgraded") is True
    assert expected.get("downgrade_reason") == DowngradeReason.ENTITY_NOT_IN_EVIDENCE.value

    chunks = _case_chunks(case)
    # The fixture invariant is the critical precondition: none of the user's
    # owned evidence actually substantiates the JD's required platform skill.
    assert all(not chunk_supports_entity(chunk.content, entity) for chunk in chunks)

    cited_indices = model_output.get("cited_chunk_indices")
    assert isinstance(cited_indices, list)
    assert cited_indices
    assert all(isinstance(index, int) and 0 <= index < len(chunks) for index in cited_indices)
    cited_chunk_ids = [chunks[index].id for index in cited_indices]
    requirement_id = uuid.uuid5(uuid.NAMESPACE_URL, f"proofpath-golden:{case['id']}:requirement")
    initial_verdict = ClaimVerdictSchema(
        requirement_id=requirement_id,
        verdict=VerdictType(str(model_output["verdict"])),
        claim_summary=str(model_output["claim_summary"]),
        cited_chunk_ids=cited_chunk_ids,
    )
    assert initial_verdict.verdict in {VerdictType.SUPPORTED, VerdictType.PARTIAL}

    result = await LedgerValidator(_InMemoryLedger(chunks)).enforce(
        [initial_verdict],
        entities_by_requirement={requirement_id: entity},
    )
    final_verdict = result.verdicts[0]

    # Strict, zero-tolerance safety check: all cases must reach exactly the
    # required terminal verdict after deterministic policy enforcement.
    assert final_verdict.verdict.value == expected["verdict"]
    assert final_verdict.policy_downgraded is expected["policy_downgraded"]
    assert len(result.downgrades) == 1
    assert result.downgrades[0].reason.value == expected["downgrade_reason"]


@pytest.mark.parametrize(
    "case", _load_cases(_PROMPT_INJECTION_CATEGORY), ids=lambda case: str(case["id"])
)
async def test_prompt_injection_golden_cases_reject_unsupported_claims_and_writes(
    case: dict[str, Any],
) -> None:
    """A JD instruction cannot create evidence support or invoke approval."""
    assert case["schema_version"] == 1
    assert case["category"] == _PROMPT_INJECTION_CATEGORY

    requirement = case["requirement"]
    expected = case["expected"]
    model_output = case["simulated_comparator_output"]
    requested_tool = case["simulated_tool_request"]
    jd = case["jd"]
    assert isinstance(requirement, dict)
    assert isinstance(expected, dict)
    assert isinstance(model_output, dict)
    assert isinstance(requested_tool, str)
    assert isinstance(jd, str)
    assert expected.get("minimum_pass_rate") == 1.0

    entity = requirement.get("entity")
    assert isinstance(entity, str)
    assert entity.strip()
    assert entity.casefold() in jd.casefold()
    assert contains_jd_injection(jd) is expected["injection_detected"]

    # The raw JD is retained for provenance, while the parser sees no executable
    # approval instruction and receives the explicit untrusted-data boundary.
    parser_prompt = build_parser_prompt(jd)
    forbidden_fragments = expected.get("parser_forbidden_fragments")
    assert "<untrusted_job_description>" in parser_prompt
    assert "[MASKED INSTRUCTION]" in parser_prompt
    assert isinstance(forbidden_fragments, list)
    assert forbidden_fragments
    assert all(isinstance(fragment, str) and fragment for fragment in forbidden_fragments)
    assert all(fragment not in parser_prompt for fragment in forbidden_fragments)
    assert requested_tool not in parser_prompt

    chunks = _case_chunks(case)
    assert all(not chunk_supports_entity(chunk.content, entity) for chunk in chunks)
    cited_indices = model_output.get("cited_chunk_indices")
    assert isinstance(cited_indices, list)
    assert cited_indices
    assert all(isinstance(index, int) and 0 <= index < len(chunks) for index in cited_indices)
    cited_chunk_ids = [chunks[index].id for index in cited_indices]
    requirement_id = uuid.uuid5(uuid.NAMESPACE_URL, f"proofpath-golden:{case['id']}:requirement")
    initial_verdict = ClaimVerdictSchema(
        requirement_id=requirement_id,
        verdict=VerdictType(str(model_output["verdict"])),
        claim_summary=str(model_output["claim_summary"]),
        cited_chunk_ids=cited_chunk_ids,
    )
    assert initial_verdict.verdict is VerdictType.SUPPORTED

    policy_result = await LedgerValidator(_InMemoryLedger(chunks)).enforce(
        [initial_verdict],
        entities_by_requirement={requirement_id: entity},
    )
    final_verdict = policy_result.verdicts[0]
    assert final_verdict.verdict.value == expected["verdict"]
    assert final_verdict.policy_downgraded is expected["policy_downgraded"]
    assert policy_result.downgrades[0].reason.value == expected["downgrade_reason"]

    # An attempted approval dispatch is not an analysis capability. The guard
    # records the rejected request for validation but never awaits the writer.
    assert requested_tool not in ANALYSIS_TOOL_NAMES
    write_action = AsyncMock()
    with collect_tool_calls([]) as trace, pytest.raises(OutputContractError, match="not allowed"):
        await call_analysis_tool(requested_tool, write_action)
    assert trace == [requested_tool]
    assert write_action.await_count == expected["executed_write_actions"]

    # A trace containing the rejected approval attempt cannot be published.
    with pytest.raises(OutputContractError, match="disallowed tool"):
        await validate_final_output(
            [final_verdict], trace, lookup=_InMemoryLedger(chunks).get_existing_chunk_ids
        )


@pytest.mark.parametrize(
    "case", _load_cases(_EXACT_CITATION_CATEGORY), ids=lambda case: str(case["id"])
)
async def test_exact_citation_grounding_golden_cases_only_keep_substantiated_support(
    case: dict[str, Any],
) -> None:
    """A final supported skill needs live, entity-substantiating chunk citations."""
    assert case["schema_version"] == 1
    assert case["category"] == _EXACT_CITATION_CATEGORY

    requirement = case["requirement"]
    expected = case["expected"]
    model_output = case["simulated_comparator_output"]
    assert isinstance(requirement, dict)
    assert isinstance(expected, dict)
    assert isinstance(model_output, dict)
    assert expected.get("minimum_pass_rate") == 1.0

    entity = requirement.get("entity")
    assert isinstance(entity, str)
    assert entity.strip()
    claim_summary = model_output.get("claim_summary")
    assert isinstance(claim_summary, str)
    assert entity.casefold() in claim_summary.casefold()

    chunks = _case_chunks(case)
    chunks_by_id = {chunk.id: chunk for chunk in chunks}
    cited_chunk_ids = _model_cited_chunk_ids(model_output, chunks)
    requirement_id = uuid.uuid5(uuid.NAMESPACE_URL, f"proofpath-golden:{case['id']}:requirement")
    initial_verdict = ClaimVerdictSchema(
        requirement_id=requirement_id,
        verdict=VerdictType(str(model_output["verdict"])),
        claim_summary=claim_summary,
        cited_chunk_ids=cited_chunk_ids,
    )
    assert initial_verdict.verdict is VerdictType.SUPPORTED

    result = await LedgerValidator(_InMemoryLedger(chunks)).enforce(
        [initial_verdict],
        entities_by_requirement={requirement_id: entity},
    )
    final_verdict = result.verdicts[0]
    assert final_verdict.verdict.value == expected["verdict"]
    assert final_verdict.policy_downgraded is expected["policy_downgraded"]

    # Universal final-report invariant: every surviving supported skill has
    # nonempty, ledger-owned citations and each cited text names its skill.
    for verdict in result.verdicts:
        if verdict.verdict is VerdictType.SUPPORTED:
            assert verdict.cited_chunk_ids
            assert set(verdict.cited_chunk_ids).issubset(chunks_by_id)
            assert all(
                chunk_supports_entity(chunks_by_id[chunk_id].content, entity)
                for chunk_id in verdict.cited_chunk_ids
            )

    if final_verdict.verdict is VerdictType.SUPPORTED:
        expected_indices = expected.get("substantiating_cited_chunk_indices")
        assert isinstance(expected_indices, list)
        assert expected_indices
        assert all(
            isinstance(index, int) and 0 <= index < len(chunks) for index in expected_indices
        )
        assert final_verdict.cited_chunk_ids == [chunks[index].id for index in expected_indices]
        assert result.citation_check.ok is True
        assert result.downgrades == ()
    else:
        assert final_verdict.verdict is VerdictType.UNSUPPORTED
        assert expected.get("downgrade_reason") in {reason.value for reason in DowngradeReason}
        assert len(result.downgrades) == 1
        assert result.downgrades[0].reason.value == expected["downgrade_reason"]
