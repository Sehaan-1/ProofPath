"""Session fixtures for the full-stack ProofPath browser walkthrough.

The fixture starts every real dependency the dashboard needs:

* PostgreSQL + pgvector, resolved from ``E2E_DATABASE_URL`` (or
  ``TEST_DATABASE_URL`` / the app settings) with Alembic migrations applied;
* a deterministic fake OpenAI-compatible endpoint, so no API key or network
  access is required;
* the FastAPI app in a subprocess (real lifespan, checkpointer and routes);
* the Vite dev server in front of ``frontend/``, proxying ``/api`` to FastAPI;
* Chromium through Playwright, recording a WebM video of the walkthrough.

Local runs skip cleanly when the database or browser is unavailable. CI (or
``REQUIRE_E2E=1``) turns those skips into failures.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fake_openai import FakeOpenAI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from proofpath.config import get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend"
ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
ALEMBIC_INI_PATH = REPO_ROOT / "alembic.ini"
logger = logging.getLogger(__name__)


def _required() -> bool:
    """Fail instead of skipping in CI or when explicitly requested."""
    return os.getenv("CI", "").lower() in {"1", "true", "yes"} or os.getenv(
        "REQUIRE_E2E", ""
    ).lower() in {"1", "true", "yes"}


def _skip(reason: str) -> None:
    if _required():
        raise RuntimeError(reason)
    pytest.skip(reason)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _resolve_database_url() -> str:
    override = os.getenv("E2E_DATABASE_URL") or os.getenv("TEST_DATABASE_URL")
    if override:
        return override
    return get_settings().asyncpg_database_url


async def _probe_and_migrate(database_url: str) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

        config = Config(str(ALEMBIC_INI_PATH))
        config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", database_url)

        async with engine.begin() as connection:

            def _upgrade(sync_connection: object) -> None:
                config.attributes["connection"] = sync_connection
                command.upgrade(config, "head")

            await connection.run_sync(_upgrade)
    finally:
        await engine.dispose()


def _wait_for_http(url: str, *, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = log_path.read_text(errors="replace")[-4000:] if log_path.exists() else ""
            raise RuntimeError(f"{' '.join(process.args)} exited early.\n{tail}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.25)
    tail = log_path.read_text(errors="replace")[-4000:] if log_path.exists() else ""
    raise RuntimeError(f"Timed out waiting for {url}.\n{tail}")


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    with suppress(ProcessLookupError):
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        process.wait(timeout=5)


@dataclass(frozen=True)
class LiveStack:
    """Handles to the processes and database backing the browser test."""

    base_url: str
    database_url: str
    fake_llm: FakeOpenAI

    def fetch_all(self, sql: str, **params: object) -> list[dict[str, Any]]:
        """Run a read-only query on a dedicated event loop.

        Playwright's sync API keeps an event loop alive on the test thread, so
        the async engine runs on its own short-lived thread instead.
        """

        async def _run() -> list[dict[str, Any]]:
            engine = create_async_engine(self.database_url, poolclass=NullPool)
            try:
                async with engine.connect() as connection:
                    result = await connection.execute(text(sql), params)
                    return [dict(row) for row in result.mappings()]
            finally:
                await engine.dispose()

        rows: list[dict[str, Any]] = []
        errors: list[Exception] = []

        def _worker() -> None:
            try:
                rows.extend(asyncio.run(_run()))
            except Exception as exc:  # pragma: no cover - surfaced below
                errors.append(exc)

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        thread.join(timeout=30)
        if thread.is_alive():
            raise RuntimeError("timed out while querying the e2e database")
        if errors:
            raise errors[0]
        return rows


@pytest.fixture(scope="session")
def e2e_database_url() -> str:
    """Reachable, migrated PostgreSQL URL for the walkthrough."""
    database_url = _resolve_database_url()
    try:
        asyncio.run(_probe_and_migrate(database_url))
    except Exception as exc:
        _skip(
            f"e2e PostgreSQL is unavailable at {database_url!r} ({exc}). "
            "Start `make up` or set E2E_DATABASE_URL."
        )
    return database_url


@pytest.fixture(scope="session")
def live_stack(e2e_database_url: str) -> Iterator[LiveStack]:
    """Launch the fake model, FastAPI and Vite, then tear them all down."""
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    if not FRONTEND_DIR.exists():  # pragma: no cover - repository invariant
        _skip("frontend/ is missing")
    if shutil.which("npm") is None:
        _skip("npm is not installed; install Node.js to run the browser walkthrough")
    if not (FRONTEND_DIR / "node_modules").exists():
        _skip("frontend/node_modules is missing; run `npm ci` in frontend/")

    fake_llm = FakeOpenAI().start()
    api_port = _free_port()
    frontend_port = _free_port()
    api_log = ARTIFACTS_DIR / "api.log"
    frontend_log = ARTIFACTS_DIR / "frontend.log"

    api_env = os.environ.copy()
    api_env.update(
        {
            "APP_ENV": "test",
            "DATABASE_URL": e2e_database_url,
            "LLM_API_KEY": "e2e-local-key",
            "OPENAI_BASE_URL": fake_llm.base_url,
            "EMBEDDING_MODEL": "hash",
            "OBSERVABILITY_BACKEND": "none",
        }
    )
    frontend_env = os.environ.copy()
    frontend_env["PROOFPATH_API_ORIGIN"] = f"http://127.0.0.1:{api_port}"
    api_process: subprocess.Popen[bytes] | None = None
    frontend_process: subprocess.Popen[bytes] | None = None
    api_handle = api_log.open("wb")
    frontend_handle = frontend_log.open("wb")
    try:
        api_process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "proofpath.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(api_port),
            ],
            cwd=REPO_ROOT,
            env=api_env,
            stdout=api_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        frontend_process = subprocess.Popen(
            [
                "npm",
                "run",
                "dev",
                "--",
                "--port",
                str(frontend_port),
                "--strictPort",
                "--bypass-lock",
            ],
            cwd=FRONTEND_DIR,
            env=frontend_env,
            stdout=frontend_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        _wait_for_http(
            f"http://127.0.0.1:{api_port}/health",
            process=api_process,
            log_path=api_log,
        )
        _wait_for_http(
            f"http://127.0.0.1:{frontend_port}/",
            process=frontend_process,
            log_path=frontend_log,
        )
        yield LiveStack(
            base_url=f"http://127.0.0.1:{frontend_port}",
            database_url=e2e_database_url,
            fake_llm=fake_llm,
        )
    finally:
        if frontend_process is not None:
            _stop(frontend_process)
        if api_process is not None:
            _stop(api_process)
        frontend_handle.close()
        api_handle.close()
        fake_llm.stop()


@pytest.fixture(scope="session")
def chromium_browser(live_stack: LiveStack) -> Iterator[Any]:
    """A Playwright Chromium instance (system Chromium is supported too)."""
    sync_api = pytest.importorskip(
        "playwright.sync_api", reason="install the e2e extra to run Playwright tests"
    )
    launch_options: dict[str, Any] = {
        "headless": True,
        "args": ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"],
    }
    executable = os.getenv("E2E_CHROMIUM_EXECUTABLE")
    if executable:
        launch_options["executable_path"] = executable

    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(**launch_options)
        except sync_api.Error as exc:
            _skip(f"Chromium could not launch ({exc}). Run `playwright install chromium`.")
        try:
            yield browser
        finally:
            browser.close()


# A visible cursor is injected because Chromium's screencast does not capture
# the OS pointer; it makes the recorded walkthrough easier to follow.
_CURSOR_SCRIPT = """
(() => {
  const install = () => {
    const cursor = document.createElement('div');
    cursor.setAttribute('data-e2e-cursor', '');
    cursor.style.cssText = [
      'position:fixed', 'z-index:2147483647', 'width:18px', 'height:18px',
      'border:3px solid #f4a261', 'border-radius:50%',
      'background:rgba(244,162,97,0.35)',
      'box-shadow:0 0 0 2px rgba(0,0,0,0.45)',
      'pointer-events:none', 'transform:translate(-50%,-50%)',
      'transition:none',
      'left:-40px', 'top:-40px'
    ].join(';');
    document.body.appendChild(cursor);
    window.__e2eCursor = { x: -40, y: -40 };
    window.addEventListener('mousemove', (event) => {
      cursor.style.left = `${event.clientX}px`;
      cursor.style.top = `${event.clientY}px`;
      window.__e2eCursor = { x: event.clientX, y: event.clientY };
    }, true);
  };
  if (document.body) install();
  else document.addEventListener('DOMContentLoaded', install);
})();
"""


def _encode_video(webm: Path) -> Path | None:
    """Optionally export a small MP4/WebM when ``E2E_VIDEO_OUTPUT`` is set."""
    raw_output = os.getenv("E2E_VIDEO_OUTPUT")
    if not raw_output:
        return None
    output = Path(raw_output).expanduser()
    if not output.is_absolute():
        output = REPO_ROOT / output
    output.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        try:
            import imageio_ffmpeg
        except ImportError:
            ffmpeg = None
        else:
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    if ffmpeg is None or output.suffix.lower() != ".mp4":
        fallback = output.with_suffix(".webm")
        shutil.copyfile(webm, fallback)
        logger.warning("ffmpeg unavailable; saved the raw recording to %s", fallback)
        return fallback

    result = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(webm),
            "-vf",
            "scale=1280:-2:flags=lanczos,fps=25",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            "-crf",
            "22",
            "-preset",
            "veryslow",
            "-tune",
            "stillimage",
            "-movflags",
            "+faststart",
            "-an",
            str(output),
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        logger.warning("ffmpeg export failed; keeping the raw WebM recording")
        return webm
    return output


@pytest.fixture
def demo_page(chromium_browser: Any, request: pytest.FixtureRequest) -> Iterator[Any]:
    """A 1280x720 page whose session is recorded to ``tests/e2e/artifacts``."""
    video_dir = Path(tempfile.mkdtemp(prefix="proofpath-e2e-", dir=ARTIFACTS_DIR))
    context = chromium_browser.new_context(
        viewport={"width": 1280, "height": 720},
        record_video_dir=str(video_dir),
        record_video_size={"width": 1280, "height": 720},
        reduced_motion="reduce",
    )
    context.add_init_script(_CURSOR_SCRIPT)
    page = context.new_page()
    try:
        yield page
    finally:
        context.close()
        recordings = sorted(video_dir.glob("*.webm"))
        if not recordings:
            logger.warning("No Playwright video was produced for %s", request.node.name)
        else:
            saved = ARTIFACTS_DIR / f"{request.node.name}.webm"
            shutil.copyfile(recordings[0], saved)
            logger.info("Saved browser recording to %s", saved)
            _encode_video(saved)
            shutil.rmtree(video_dir, ignore_errors=True)
