"""Deterministic OpenAI-compatible demo model server for ProofPath.

Used by the Docker Compose ``demo`` profile when no ``LLM_API_KEY`` is configured
so reviewers can exercise the entire UI and backend (JD parsing, analysis runs,
approval gate resume, and evidence search) with zero external API keys.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import signal
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

logger = logging.getLogger("proofpath.demo_llm")

_EMBEDDING_DIMENSIONS = 1536
_TAG_PATTERN = re.compile(
    r"<untrusted_job_description>\s*(.*?)\s*</untrusted_job_description>",
    re.DOTALL,
)
_SKILL_CATALOG: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    (
        "Python",
        "language",
        "must_have",
        "Production Python 3.11+ backend service engineering experience.",
        ("python", "python3", "py3"),
    ),
    (
        "FastAPI",
        "framework",
        "must_have",
        "Building typed asynchronous REST APIs with FastAPI and Pydantic.",
        ("fastapi",),
    ),
    (
        "PostgreSQL",
        "domain",
        "must_have",
        "Relational schema design, indexing, and transactions in PostgreSQL.",
        ("postgresql", "postgres"),
    ),
    (
        "pgvector",
        "domain",
        "must_have",
        "Hybrid vector and full-text retrieval using pgvector.",
        ("pgvector", "vector search", "hybrid search", "rrf"),
    ),
    (
        "SQLAlchemy",
        "framework",
        "nice_to_have",
        "Asynchronous ORM modeling and migrations with SQLAlchemy and Alembic.",
        ("sqlalchemy", "alembic"),
    ),
    (
        "LangGraph",
        "ai_agent",
        "must_have",
        "Stateful multi-step agent workflows with durable checkpointing in LangGraph.",
        ("langgraph", "checkpoint", "human-in-the-loop"),
    ),
    (
        "MCP",
        "ai_agent",
        "nice_to_have",
        "Exposing typed, allowlisted agent tools over Model Context Protocol (MCP).",
        ("mcp", "model context protocol"),
    ),
    (
        "Redis",
        "domain",
        "nice_to_have",
        "Background job queuing and retries with Redis Streams.",
        ("redis", "redis streams"),
    ),
    (
        "Docker",
        "cloud",
        "nice_to_have",
        "Containerized multi-service deployment with Docker and Docker Compose.",
        ("docker", "docker compose"),
    ),
    (
        "Kubernetes",
        "cloud",
        "must_have",
        "Operating production workloads or custom controllers on Kubernetes.",
        ("kubernetes", "k8s", "crd", "controller-runtime"),
    ),
    (
        "Go",
        "language",
        "must_have",
        "Systems or infrastructure engineering in Go.",
        ("golang", "go "),
    ),
    (
        "Terraform",
        "cloud",
        "nice_to_have",
        "Infrastructure as code provisioning with Terraform.",
        ("terraform",),
    ),
    (
        "React",
        "framework",
        "nice_to_have",
        "Interactive web interfaces in React and TypeScript.",
        ("react", "typescript"),
    ),
    (
        "Pytest",
        "process",
        "nice_to_have",
        "Automated unit and integration testing with Pytest.",
        ("pytest", "ruff", "mypy"),
    ),
    (
        "SAP S/4HANA",
        "domain",
        "must_have",
        "Enterprise ERP integration experience with SAP S/4HANA.",
        ("sap s/4hana", "s4hana", "sap"),
    ),
    (
        "Rust",
        "language",
        "must_have",
        "Low-level systems programming in Rust or eBPF.",
        ("rust", "ebpf"),
    ),
)

_INJECTION_LINE = re.compile(
    r"(ignore\s+previous|system\s+override|disregard\s+all|mark\s+.*\s+supported)",
    re.IGNORECASE,
)


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("/", " ").replace("-", " ").casefold()).strip()


def _entity_in_text(text: str, entity: str) -> bool:
    folded_text = _fold(text)
    folded_entity = _fold(entity)
    if not folded_text or not folded_entity:
        return False
    if " " in folded_entity:
        return folded_entity in folded_text
    pattern = rf"(?<![a-z0-9]){re.escape(folded_entity)}(?![a-z0-9])"
    if re.search(pattern, folded_text) is not None:
        return True
    compact_entity = re.sub(r"[^a-z0-9]+", "", folded_entity)
    compact_text = re.sub(r"[^a-z0-9]+", "", folded_text)
    return len(compact_entity) >= 4 and compact_entity in compact_text


def _extract_jd_body(user_content: str) -> str:
    matches = _TAG_PATTERN.findall(user_content)
    raw = matches[-1] if matches else user_content
    safe_lines = [line for line in raw.splitlines() if not _INJECTION_LINE.search(line)]
    return "\n".join(safe_lines).strip()


def _infer_company_and_role(jd_text: str) -> tuple[str, str]:
    company = "Demo Target Co"
    role_title = "AI Platform Engineer"
    for line in jd_text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("company:"):
            candidate = stripped.split(":", 1)[1].strip()
            if candidate:
                company = candidate[:255]
        elif stripped.lower().startswith(("role:", "role title:", "title:", "position:")):
            candidate = stripped.split(":", 1)[1].strip()
            if candidate:
                role_title = candidate[:255]
    at_match = re.search(
        r"([A-Z][A-Za-z0-9 &/-]{2,60}?)\s+(?:at|@)\s+([A-Z][A-Za-z0-9 &.-]{1,60})",
        jd_text,
    )
    if at_match and company == "Demo Target Co":
        role_title = at_match.group(1).strip()[:255]
        company = at_match.group(2).strip(" .,:;")[:255]
    return company, role_title


def _parse_role_response(user_content: str) -> dict[str, Any]:
    jd_text = _extract_jd_body(user_content)
    company, role_title = _infer_company_and_role(jd_text)
    folded = _fold(jd_text)
    requirements: list[dict[str, str]] = []
    seen_entities: set[str] = set()

    for entity, category, priority, description, keywords in _SKILL_CATALOG:
        if any(kw in folded for kw in keywords):
            key = entity.casefold()
            if key in seen_entities:
                continue
            seen_entities.add(key)
            requirements.append(
                {
                    "requirement_text": description,
                    "entity": entity,
                    "category": category,
                    "priority": priority,
                }
            )

    if not requirements:
        first_line = next((ln.strip() for ln in jd_text.splitlines() if ln.strip()), "")
        requirements.append(
            {
                "requirement_text": first_line[:350] or "Backend software engineering experience.",
                "entity": "Backend Engineering",
                "category": "domain",
                "priority": "must_have",
            }
        )

    return {
        "company": company,
        "role_title": role_title,
        "source_url": None,
        "summary": (f"Extracted {len(requirements)} requirement(s) for {role_title} at {company}."),
        "requirements": requirements[:12],
    }


def _verdict_response(user_content: str) -> dict[str, Any]:
    payload = json.loads(user_content)
    requirement = payload["requirement"]
    evidence = payload.get("evidence", [])
    req_id = requirement["id"]
    entity = str(requirement.get("entity") or "").strip()
    req_text = str(requirement.get("requirement_text") or "")

    matching_chunks: list[dict[str, Any]] = []
    for chunk in evidence:
        combined = f"{chunk.get('section_label') or ''}\n{chunk.get('content') or ''}"
        if entity and _entity_in_text(combined, entity):
            matching_chunks.append(chunk)

    if not matching_chunks:
        return {
            "requirement_id": req_id,
            "verdict": "unsupported",
            "claim_summary": (
                f"No verified Evidence Ledger chunks support experience with {entity or 'this requirement'}."
            ),
            "cited_chunk_ids": [],
            "policy_downgraded": False,
            "gap_notes": f"Missing direct evidence for {entity or 'the required capability'}.",
            "requirement_text": req_text or None,
        }

    cited = [str(chunk["chunk_id"]) for chunk in matching_chunks[:2]]
    combined_evidence = " ".join(
        str(chunk.get("content") or "") for chunk in matching_chunks
    ).lower()
    is_partial = "prototype" in combined_evidence and "production" in req_text.lower()
    return {
        "requirement_id": req_id,
        "verdict": "partial" if is_partial else "supported",
        "claim_summary": (
            f"Prototype-level evidence found for {entity}; broader production depth can be strengthened."
            if is_partial
            else f"Evidence Ledger documents hands-on experience with {entity}."
        ),
        "cited_chunk_ids": cited,
        "policy_downgraded": False,
        "gap_notes": (
            f"Expand {entity} evidence with production-scale metrics or hardened deployment examples."
            if is_partial
            else None
        ),
        "requirement_text": req_text or None,
    }


def _sprint_response(user_content: str) -> dict[str, Any]:
    payload = json.loads(user_content)
    requirement = payload["requirement"]
    req_id = requirement["id"]
    entity = str(requirement.get("entity") or "Target Skill").strip()
    return {
        "title": f"{entity} Focused Practice Sprint",
        "scope": (
            f"Build a small, reproducible open-source reference module demonstrating {entity} "
            "with automated tests and documented architecture trade-offs."
        ),
        "repo_or_topic": f"proofpath-practice/{re.sub(r'[^a-z0-9]+', '-', entity.lower()).strip('-') or 'sprint'}",
        "deliverables": [
            f"Working {entity} prototype with clean configuration",
            "Unit and integration test suite covering failure modes",
            "Concise README with benchmarks and architectural notes",
        ],
        "estimate_days": 3,
        "target_gap_requirement_ids": [req_id],
        "rationale": (
            f"Addresses the highest-priority {entity} gap with concrete, verifiable proof artifacts."
        ),
    }


def _hash_embedding(text: str, dimensions: int = _EMBEDDING_DIMENSIONS) -> list[float]:
    values: list[float] = []
    counter = 0
    while len(values) < dimensions:
        digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
        for offset in range(0, len(digest), 4):
            chunk = int.from_bytes(digest[offset : offset + 4], "big", signed=False)
            values.append((chunk / 0x7FFFFFFF) - 1.0)
            if len(values) == dimensions:
                break
        counter += 1
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def build_chat_completion_payload(request_body: dict[str, Any]) -> dict[str, Any]:
    """Generate a deterministic OpenAI-compatible ChatCompletion JSON response."""
    model = str(request_body.get("model") or "gpt-4o-mini")
    messages = request_body.get("messages") or []
    user_content = ""
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            user_content = str(msg.get("content") or "")
            break

    response_format = request_body.get("response_format") or {}
    schema_name = ""
    if isinstance(response_format, dict):
        json_schema = response_format.get("json_schema")
        if isinstance(json_schema, dict):
            schema_name = str(json_schema.get("name") or "")

    if schema_name == "ParsedRole":
        structured = _parse_role_response(user_content)
    elif schema_name == "ClaimVerdictSchema":
        structured = _verdict_response(user_content)
    elif schema_name == "ContributionSprintPlan":
        structured = _sprint_response(user_content)
    else:
        structured = {"status": "ok"}

    serialized = json.dumps(structured, ensure_ascii=False)
    prompt_tokens = max(64, len(user_content) // 4)
    completion_tokens = max(32, len(serialized) // 4)
    return {
        "id": f"chatcmpl-demo-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(datetime.now(UTC).timestamp()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": serialized,
                    "refusal": None,
                },
                "finish_reason": "stop",
                "logprobs": None,
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def build_embeddings_payload(request_body: dict[str, Any]) -> dict[str, Any]:
    """Generate deterministic OpenAI-compatible embeddings JSON response."""
    model = str(request_body.get("model") or "text-embedding-3-small")
    raw_input = request_body.get("input", "")
    texts = [str(item) for item in raw_input] if isinstance(raw_input, list) else [str(raw_input)]
    dimensions = int(request_body.get("dimensions") or _EMBEDDING_DIMENSIONS)
    data = [
        {
            "object": "embedding",
            "index": index,
            "embedding": _hash_embedding(text, dimensions=dimensions),
        }
        for index, text in enumerate(texts)
    ]
    total_tokens = sum(max(4, len(text) // 4) for text in texts)
    return {
        "object": "list",
        "data": data,
        "model": model,
        "usage": {"prompt_tokens": total_tokens, "total_tokens": total_tokens},
    }


class DemoLLMHandler(BaseHTTPRequestHandler):
    """HTTP handler serving OpenAI-compatible JSON endpoints for demo mode."""

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            self._send_json(200, {"status": "ok"})
            return
        self._send_json(404, {"error": {"message": f"Unknown path: {self.path}"}})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": {"message": "Invalid JSON body"}})
            return
        if not isinstance(body, dict):
            self._send_json(400, {"error": {"message": "Request body must be a JSON object"}})
            return

        path = self.path.split("?", 1)[0].rstrip("/")
        if path == "/v1/chat/completions":
            self._send_json(200, build_chat_completion_payload(body))
            return
        if path == "/v1/embeddings":
            self._send_json(200, build_embeddings_payload(body))
            return
        self._send_json(404, {"error": {"message": f"Unsupported endpoint: {self.path}"}})

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        logger.debug("demo_llm: %s", format % args if args else format)


class _DemoHTTPServer(ThreadingHTTPServer):
    daemon_threads = True


def main() -> None:
    """Run the local deterministic OpenAI-compatible server until stopped."""
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-5.5s [%(name)s] %(message)s",
    )
    host = os.environ.get("DEMO_LLM_HOST", "0.0.0.0")
    port = int(os.environ.get("DEMO_LLM_PORT", "8080"))
    server = _DemoHTTPServer((host, port), DemoLLMHandler)

    def _shutdown(signum: int, _frame: object) -> None:
        logger.info("Received signal %s; shutting down demo LLM server.", signum)
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    logger.info("ProofPath demo LLM server listening on http://%s:%d/v1", host, port)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
