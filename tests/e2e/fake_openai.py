"""Deterministic, local stand-in for the OpenAI structured-output endpoints.

The browser flow under test is real end to end: a real FastAPI process, a real
PostgreSQL + pgvector database, real Alembic migrations, and the real React
dashboard in Chromium. The only thing that is not real is the model provider —
these tests must run offline and deterministically, so the OpenAI SDK is pointed
at this process through ``OPENAI_BASE_URL``.

The fake understands the three JSON-schema requests ProofPath makes during the
walkthrough (``ParsedRole``, ``ClaimVerdictSchema`` and
``ContributionSprintPlan``) and answers with canned, schema-valid payloads:

* the pasted job description requires SAP integration experience;
* no ledger evidence mentions SAP, so the verdict is ``unsupported``;
* the sprint plan targets that single gap.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _user_content(messages: list[Mapping[str, Any]]) -> str:
    for message in messages:
        if message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content
    return ""


def _payload(content: str) -> Mapping[str, Any]:
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _parsed_role() -> dict[str, Any]:
    return {
        "company": "Northwind Logistics",
        "role_title": "Integration Engineer",
        "summary": "Own integrations between SAP and internal services.",
        "requirements": [
            {
                "requirement_text": (
                    "Hands-on experience integrating SAP S/4HANA with internal services."
                ),
                "entity": "SAP",
                "category": "domain",
                "priority": "must_have",
            }
        ],
    }


def _claim_verdict(content: str) -> dict[str, Any]:
    requirement = _payload(content).get("requirement")
    requirement = requirement if isinstance(requirement, dict) else {}
    return {
        "requirement_id": requirement.get("id"),
        "verdict": "unsupported",
        "claim_summary": "No ledger evidence mentions SAP integration work.",
        "cited_chunk_ids": [],
        "policy_downgraded": False,
        "gap_notes": "The ledger has no SAP integration experience to cite.",
        "requirement_text": requirement.get("requirement_text"),
    }


def _sprint_plan(content: str) -> dict[str, Any]:
    verdict = _payload(content).get("verdict")
    verdict = verdict if isinstance(verdict, dict) else {}
    return {
        "title": "Practice SAP integration against a public sandbox",
        "scope": "Sync mock customer records through an SAP OData sandbox service.",
        "repo_or_topic": "SAP OData integration sandbox",
        "deliverables": ["Working sync script", "README", "Short demo"],
        "estimate_days": 3,
        "target_gap_requirement_ids": [verdict.get("requirement_id")],
        "rationale": "SAP integration is the only unresolved must-have gap.",
    }


def build_completion(schema_name: str, body: Mapping[str, Any]) -> dict[str, Any]:
    """Build an OpenAI ``chat.completion`` body for one structured-output call."""
    messages = body.get("messages")
    content = _user_content(messages if isinstance(messages, list) else [])
    if schema_name == "ParsedRole":
        parsed = _parsed_role()
    elif schema_name == "ClaimVerdictSchema":
        parsed = _claim_verdict(content)
    elif schema_name == "ContributionSprintPlan":
        parsed = _sprint_plan(content)
    else:  # pragma: no cover - a new schema should fail loudly in the e2e run
        raise ValueError(f"Fake OpenAI received an unknown schema: {schema_name!r}")
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": str(body.get("model", "gpt-4o-mini")),
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": json.dumps(parsed),
                    "refusal": None,
                },
                "finish_reason": "stop",
                "logprobs": None,
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
    }


class _FakeOpenAIHandler(BaseHTTPRequestHandler):
    server: _FakeOpenAIServer

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self.send_error(400, "invalid JSON")
            return
        response_format = body.get("response_format") or {}
        schema = response_format.get("json_schema") or {}
        schema_name = str(schema.get("name", ""))
        self.server.fake.requests.append(schema_name)
        try:
            completion = build_completion(schema_name, body)
        except ValueError:
            self.send_error(400, "unknown schema")
            return
        payload = json.dumps(completion).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - http.server API
        """Silence the default stderr request log."""


class _FakeOpenAIServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, fake: FakeOpenAI) -> None:
        super().__init__(("127.0.0.1", 0), _FakeOpenAIHandler)
        self.fake = fake


class FakeOpenAI:
    """A thread-backed OpenAI-compatible endpoint on an ephemeral local port."""

    def __init__(self) -> None:
        self._server = _FakeOpenAIServer(self)
        self.requests: list[str] = []
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def start(self) -> FakeOpenAI:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
