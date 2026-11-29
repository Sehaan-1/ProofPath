"""Full-stack browser walkthrough of the ProofPath evidence → approval gate.

Real PostgreSQL + pgvector, real Alembic migrations, the real FastAPI process
and the real React dashboard run under Chromium. Only the model provider is
stubbed (``tests/e2e/fake_openai.py``), so the test is deterministic and needs
no API key or internet access.

Flow:
1. ingest sample evidence through the Evidence Ledger form;
2. submit a job description whose only must-have skill is unsupported (SAP);
3. assert the report renders SAP as Unsupported (Gap);
4. open the pending tracker draft in the Approval Queue and inspect its diff;
5. click Approve and assert the tracker advances to "preparing";
6. assert ``audit_logs`` records the human-approved execution.
"""

from __future__ import annotations

import os
import re
import uuid
from typing import Any

import pytest

playwright_sync = pytest.importorskip(
    "playwright.sync_api", reason="install the e2e extra to run the browser walkthrough"
)
expect = playwright_sync.expect

pytestmark = pytest.mark.e2e

# The recording should be readable rather than a jump-cut. `E2E_PACE` scales
# every deliberate pause (and typing speed) without changing what is asserted.
PACE = float(os.getenv("E2E_PACE", "1"))


def _pause(page: Any, milliseconds: int) -> None:
    page.wait_for_timeout(round(milliseconds * PACE))


def _metrics(page: Any) -> dict[str, float]:
    values = page.evaluate(
        """() => ({
            y: window.scrollY,
            height: document.documentElement.scrollHeight,
            viewport: window.innerHeight,
        })"""
    )
    return {key: float(value) for key, value in values.items()}


def _smooth_scroll_to(page: Any, target_y: float, duration_ms: int = 1_100) -> None:
    """Ease the page to a scroll offset instead of teleporting there."""
    metrics = _metrics(page)
    start = metrics["y"]
    limit = max(0.0, metrics["height"] - metrics["viewport"])
    target = min(max(target_y, 0.0), limit)
    delta = target - start
    if abs(delta) < 2:
        return
    steps = max(8, min(90, round(duration_ms / 25)))
    for index in range(1, steps + 1):
        t = index / steps
        eased = t * t * (3 - 2 * t)
        page.evaluate("y => window.scrollTo(0, y)", start + delta * eased)
        page.wait_for_timeout(25)


def _scroll_to(page: Any, locator: Any, duration_ms: int = 1_200) -> None:
    """Scroll just enough to centre an element, unless it is already visible."""
    box = locator.bounding_box()
    metrics = _metrics(page)
    if box is not None:
        top = box["y"]
        bottom = box["y"] + box["height"]
        if top >= 0 and bottom <= metrics["viewport"]:
            return
    _pause(page, 150)
    box = locator.bounding_box()
    if box is None:  # pragma: no cover - only for detached elements
        locator.scroll_into_view_if_needed()
        return
    target = metrics["y"] + box["y"] - max(80.0, (metrics["viewport"] - box["height"]) / 2)
    _smooth_scroll_to(page, target, duration_ms)
    _pause(page, 200)


def _human_move(page: Any, x: float, y: float, duration_ms: int = 650) -> None:
    """Move the cursor along an eased arc so the recording looks human."""
    position = page.evaluate("window.__e2eCursor || { x: 8, y: 8 }")
    start_x, start_y = float(position["x"]), float(position["y"])
    steps = max(8, round(duration_ms / 16))
    for index in range(1, steps + 1):
        t = index / steps
        eased = t * t * (3 - 2 * t)
        page.mouse.move(start_x + (x - start_x) * eased, start_y + (y - start_y) * eased)
        page.wait_for_timeout(16)


def _click(page: Any, locator: Any) -> None:
    """Scroll and glide the pointer to a control before clicking it."""
    _scroll_to(page, locator)
    _pause(page, 500)
    box = locator.bounding_box()
    if box is not None:
        _human_move(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    _pause(page, 400)
    locator.click()


def _type(page: Any, locator: Any, text: str, *, delay_ms: int = 28) -> None:
    """Focus a field like a person would, then type visibly."""
    _click(page, locator)
    _pause(page, 250)
    locator.press_sequentially(text, delay=max(1, round(delay_ms * PACE)))


def _tour_page(page: Any, duration_ms: int = 6_000) -> None:
    """Show the whole page once: glide to the top, then slowly read downward."""
    _smooth_scroll_to(page, 0, 700)
    _pause(page, 700)
    metrics = _metrics(page)
    limit = max(0.0, metrics["height"] - metrics["viewport"])
    if limit > 0:
        _smooth_scroll_to(page, limit, duration_ms)
    _pause(page, 900)


def test_evidence_to_approved_tracker_draft(demo_page: Any, live_stack: Any) -> None:
    page = demo_page
    tag = uuid.uuid4().hex[:8]
    company = f"Northwind E2E {tag}"
    resume_title = f"E2E resume {tag}"
    resume_uri = f"file:///e2e/resume-{tag}.md"

    # 1 — Seed a résumé through the UI. The unique content avoids the ledger's
    # SHA-256 dedupe so the test can assert a fresh ingest every run.
    page.goto(f"{live_stack.base_url}/#/evidence")
    expect(page.get_by_role("heading", name="Evidence Ledger")).to_be_visible()
    _pause(page, 1_200)
    _tour_page(page, 6_000)

    _click(page, page.get_by_text("Paste text", exact=True))
    _pause(page, 700)
    _type(page, page.get_by_label(re.compile("Canonical URI")), resume_uri, delay_ms=38)
    _pause(page, 500)
    _type(page, page.get_by_label(re.compile("^Title")), resume_title, delay_ms=42)
    _pause(page, 500)
    _type(
        page,
        page.get_by_label(re.compile("^Content")),
        "# Experience\n\n"
        f"Built Python and PostgreSQL services for release {tag}.\n\n"
        "# Skills\n\nPython, PostgreSQL, FastAPI",
        delay_ms=26,
    )
    _pause(page, 1_200)
    _click(page, page.get_by_role("button", name="Ingest text"))

    expect(page.locator(".outcome--success")).to_contain_text(f"Indexed “{resume_title}”")
    _pause(page, 1_200)
    _tour_page(page, 7_000)

    # 2 — Paste a JD whose must-have skill is absent from the ledger.
    _click(page, page.get_by_role("link", name="Analysis Report", exact=True))
    expect(page.get_by_role("heading", name="Opportunity Analysis")).to_be_visible()
    _pause(page, 800)
    _tour_page(page, 5_000)
    _click(page, page.get_by_text("Ingest a new job posting", exact=True))
    _pause(page, 800)

    job_description = (
        f"{company} is hiring an Integration Engineer. "
        "Must have hands-on SAP S/4HANA integration experience with internal services."
    )
    _type(page, page.locator("#new-jd-text"), job_description, delay_ms=26)
    _pause(page, 500)
    _type(page, page.locator("#new-jd-company"), company, delay_ms=38)
    _pause(page, 900)
    _click(page, page.get_by_role("button", name="Extract requirements"))
    expect(page.get_by_text(re.compile(r"Extracted 1 requirement"))).to_be_attached()
    _pause(page, 1_200)
    _tour_page(page, 5_500)

    run_button = page.get_by_role("button", name="Run analysis")
    expect(run_button).to_be_enabled(timeout=15_000)
    _pause(page, 1_000)
    _click(page, run_button)

    # 3 — The run stops at the approval gate with SAP marked Unsupported.
    unsupported = page.get_by_role("region", name="Unsupported (Gap)")
    expect(unsupported).to_be_visible(timeout=60_000)
    expect(unsupported).to_contain_text("SAP")
    expect(unsupported).to_contain_text("No evidence chunk supports this requirement")
    _pause(page, 500)
    _tour_page(page, 9_000)
    _scroll_to(page, unsupported, 1_300)
    _pause(page, 5_500)

    # 4 — Inspect the pending tracker draft and its exact payload diff.
    _click(page, page.get_by_role("link", name="Approval Queue", exact=True))
    expect(page.get_by_role("heading", name="Approval Queue")).to_be_visible()
    _pause(page, 800)
    _tour_page(page, 5_000)

    card = page.locator(".draft-card", has_text=company)
    expect(card).to_be_visible(timeout=15_000)
    expect(card).to_contain_text("Tracker update")
    expect(card).to_contain_text("Awaiting approval")
    expect(card).to_contain_text("Preparing")
    expect(card.get_by_role("heading", name="What approval does")).to_be_visible()
    _scroll_to(page, card, 1_300)
    _pause(page, 4_000)

    _click(page, card.locator("summary").filter(has_text="Exact JSON diff"))
    expect(card.locator(".json-diff")).to_be_visible()
    expect(card.locator(".json-diff")).to_contain_text("tracker_upsert")
    _scroll_to(page, card.locator(".json-diff"), 900)
    _pause(page, 5_500)

    # 5 — Approve through the only control that can materialize the side effect.
    _click(page, card.get_by_role("button", name=re.compile(r"^Approve ")))
    expect(page.locator(".outcome--success")).to_contain_text("Approved and executed")
    expect(page.locator(".draft-card", has_text=company)).to_have_count(0)
    _pause(page, 1_200)
    _tour_page(page, 6_000)

    # 6 — Verify persisted side effects directly in PostgreSQL.
    rows = live_stack.fetch_all(
        """
        SELECT d.id AS draft_id, d.status AS draft_status, t.stage AS tracker_stage
        FROM action_drafts AS d
        JOIN analysis_runs AS r ON r.id = d.analysis_run_id
        JOIN opportunities AS o ON o.id = r.opportunity_id
        LEFT JOIN application_tracker AS t ON t.opportunity_id = o.id
        WHERE o.company = :company
        ORDER BY d.id DESC
        """,
        company=company,
    )
    assert rows, f"no action draft was persisted for {company!r}"
    draft = rows[0]
    assert draft["draft_status"] == "executed"
    assert draft["tracker_stage"] == "preparing"

    audit_rows = live_stack.fetch_all(
        """
        SELECT actor, event_type, details_json
        FROM audit_logs
        WHERE resource_id = :draft_id
        """,
        draft_id=uuid.UUID(str(draft["draft_id"])),
    )
    assert len(audit_rows) == 1, f"expected exactly one audit record, got {audit_rows!r}"
    audit = audit_rows[0]
    assert audit["actor"] == "agent"
    assert audit["event_type"] == "action_draft.executed"
    details = audit["details_json"]
    assert details["action_type"] == "tracker_upsert"
    assert details["approved_by"] == "human"
    assert details["target"]["stage"] == "preparing"

    # The browser flow exercised all three model calls through the stub.
    assert {"ParsedRole", "ClaimVerdictSchema", "ContributionSprintPlan"} <= set(
        live_stack.fake_llm.requests
    )

    _pause(page, 3_000)
