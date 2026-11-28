# Shared fixtures: one PostgreSQL 18 with pgvector for the run, a recording embedding stub, and a
# copy of core/ to run the digest, the server and recall from, the way production runs them.
#
# The copy exists for one reason: config.configure() loads REPO_ROOT/.env, and REPO_ROOT is the
# folder above core/. Run from the checkout, every subprocess would load the owner's real .env.
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
# The compose image by tag and digest, checked by test_layout.py
PGVECTOR = "pgvector/pgvector:0.8.6-pg18@sha256:2ba9ca5f2e7daa0f0e7723cba1ee9167bab54efd3640516a44ac1a928dd67e7a"  # noqa: E501
# A test value, not a secret: 24 characters, so the start-up check passes
DB_PASSWORD = "qa-only-password-4d1f7c2e"
DIMENSIONS = 256
_WORD = re.compile(r"[a-z0-9]+")
# A test using one of these starts PostgreSQL in a container and cognee in a process of its own
_SLOW_FIXTURES = {"stack", "postgres"}


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        'slow: PostgreSQL in a container, a cognee process or a 5 s walk; -m "not slow" skips it',
    )


def pytest_collection_modifyitems(items):
    """Every test on the real PostgreSQL is slow, so a new one is marked without a decorator."""
    for item in items:
        if _SLOW_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.slow)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def vector(text: str, dimensions: int = DIMENSIONS) -> list[float]:
    """A deterministic bag-of-words embedding: shared words, close vectors."""
    values = [0.0] * dimensions
    for word in _WORD.findall(text.lower()):
        values[int(hashlib.md5(word.encode()).hexdigest(), 16) % dimensions] += 1.0
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


class Embedder:
    """An Ollama-shaped embedding endpoint that records every request body."""

    def __init__(self) -> None:
        self.bodies: list[str] = []
        self._lock = threading.Lock()
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                text = body.decode("utf-8", errors="replace")
                with recorder._lock:
                    recorder.bodies.append(text)
                payload = json.loads(text or "{}")
                prompt = payload.get("input") or payload.get("prompt") or ""
                prompts = prompt if isinstance(prompt, list) else [prompt]
                answer = json.dumps({"embeddings": [vector(p) for p in prompts]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/api/embed"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def clear(self) -> None:
        with self._lock:
            self.bodies.clear()

    def count(self) -> int:
        with self._lock:
            return len(self.bodies)


@pytest.fixture(scope="session")
def embedder():
    stub = Embedder()
    yield stub
    stub.server.shutdown()


@pytest.fixture(scope="session")
def postgres():
    """PostgreSQL 18 with pgvector, the extension in template1 so every new database has it."""
    from testcontainers.postgres import PostgresContainer

    container = PostgresContainer(
        PGVECTOR, username="pmb", password=DB_PASSWORD, dbname="pmb", driver=None
    )
    with container:
        host = container.get_container_host_ip()
        if host == "localhost":
            host = "127.0.0.1"
        port = int(container.get_exposed_port(5432))
        asyncio.run(_sql(host, port, "template1", "CREATE EXTENSION IF NOT EXISTS vector"))
        yield host, port


async def _sql(host: str, port: int, database: str, query: str, *args):
    import asyncpg

    connection = await asyncpg.connect(
        host=host, port=port, user="pmb", password=DB_PASSWORD, database=database
    )
    try:
        return await connection.fetch(query, *args)
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def app(tmp_path_factory) -> Path:
    """core/ copied beside no .env, so REPO_ROOT/.env is a file that does not exist."""
    root = tmp_path_factory.mktemp("app")
    shutil.copytree(REPO / "core", root / "core", ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _clean_path(path: str) -> str:
    """PATH without Graphify, so a digest maps no code unless a test asks, and without Git
    Bash's MSYS runtime, which crashes cognee's subprocesses on Windows (TP_NUM_C_BUFS)."""
    return os.pathsep.join(
        entry
        for entry in path.split(os.pathsep)
        if entry
        and not shutil.which("graphify", path=entry)
        and not Path(entry, "msys-2.0.dll").exists()
    )


_DRIVER = """
import asyncio, json, sys
from core import config
config.configure()
from core import retrieve

async def one(query, brain, top_k):
    try:
        results = await retrieve.search(query, brain=brain, top_k=top_k)
    except ValueError as error:
        return {"error": str(error)}
    return {
        "results": [
            {"path": r["path"], "text": r.get("text") or "", "document_id": str(r["document_id"])}
            for r in results
        ],
        "reply": retrieve.render(results) if results else "",
    }

async def main():
    calls = json.loads(sys.stdin.read())
    return [await one(*call) for call in calls]

print("@@RESULT@@" + json.dumps(asyncio.run(main())))
"""

# Every stored chunk, counted by the tokenizer cognee resolves for the embedding model
_CHUNKS = """
import asyncio, json
from core import config
config.configure()
import asyncpg
from cognee.infrastructure.databases.vector.embeddings.get_embedding_engine import (
    get_embedding_engine,
)

async def main():
    connection = await asyncpg.connect(**config.db_connect_kwargs())
    try:
        rows = await connection.fetch('SELECT payload FROM "DocumentChunk_text"')
    finally:
        await connection.close()
    tokenizer = get_embedding_engine().tokenizer
    texts = [
        (json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"])["text"]
        for row in rows
    ]
    counts = [tokenizer.count_tokens(text) for text in texts]
    return {"tokenizer": type(tokenizer).__name__, "counts": counts}

print("@@RESULT@@" + json.dumps(asyncio.run(main())))
"""


@dataclass
class Stack:
    """One isolated memory: its own database, workspace, vault, graph and cognee folders."""

    root: Path
    app: Path
    env: dict[str, str]
    host: str
    port: int
    database: str
    log: list[str] = field(default_factory=list)

    @property
    def workspace(self) -> Path:
        return self.root / "workspace"

    def folder(self, relative: str, files: dict[str, str]) -> Path:
        """A folder under the workspace holding these files, relative path to text."""
        base = self.workspace / relative
        base.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return base

    def run(self, *args: str, extra: dict[str, str] | None = None, timeout: float = 600):
        done = subprocess.run(
            [sys.executable, *args],
            cwd=self.app,
            env={**self.env, **(extra or {})},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        self.log.append(done.stdout + done.stderr)
        return done

    def digest(self, folder: Path, extra: dict[str, str] | None = None):
        return self.run("-m", "core.cli", "digest", str(folder), extra=extra)

    def reset(self, folder: Path, everything: bool = False):
        flags = ["--yes", "--all"] if everything else ["--yes"]
        return self.run("-m", "core.cli", "reset", str(folder), *flags)

    def recall(self, calls: list[tuple[str, str, int]], extra: dict[str, str] | None = None):
        return self._driver(_DRIVER, calls, extra)

    def chunk_tokens(self, extra: dict[str, str] | None = None) -> dict:
        return self._driver(_CHUNKS, [], extra)

    def _driver(self, code: str, calls: list, extra: dict[str, str] | None = None):
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self.app,
            env={**self.env, **(extra or {})},
            input=json.dumps(calls),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
        marker = "@@RESULT@@"
        if marker not in done.stdout:
            raise AssertionError(f"driver failed:\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
        return json.loads(done.stdout.split(marker, 1)[1])

    def sql(self, query: str, *args):
        return asyncio.run(_sql(self.host, self.port, self.database, query, *args))


@pytest.fixture
def stack(tmp_path, postgres, embedder, app) -> Stack:
    """A fresh database and fresh folders per test, reached the way the server reaches them."""
    host, port = postgres
    database = f"t_{uuid.uuid4().hex[:12]}"
    asyncio.run(_sql(host, port, "pmb", f'CREATE DATABASE "{database}"'))
    for name in ("workspace", "vault", "graph", "cognee-data", "cognee-system"):
        (tmp_path / name).mkdir()
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PMB_", "DB_", "EMBEDDING_", "CHUNK_"))
        },
        "PATH": _clean_path(os.environ.get("PATH", "")),
        "PYTHONPATH": str(app),
        "PYTHONIOENCODING": "utf-8",
        "DB_HOST": host,
        "DB_PORT": str(port),
        "DB_NAME": database,
        "DB_USERNAME": "pmb",
        "DB_PASSWORD": DB_PASSWORD,
        "EMBEDDING_PROVIDER": "ollama",
        "EMBEDDING_MODEL": "qa-stub",
        "EMBEDDING_DIMENSIONS": str(DIMENSIONS),
        "EMBEDDING_ENDPOINT": embedder.url,
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "TELEMETRY_DISABLED": "1",
        # cognee writes and rotates log files in the home folder unless told not to
        "COGNEE_LOG_FILE": "false",
        "LOG_LEVEL": "ERROR",
        "DATA_ROOT_DIRECTORY": str(tmp_path / "cognee-data"),
        "SYSTEM_ROOT_DIRECTORY": str(tmp_path / "cognee-system"),
        "PMB_DOCS": str(tmp_path / "vault"),
        "PMB_GRAPH_DIR": str(tmp_path / "graph"),
        "PMB_WORKSPACE": str(tmp_path / "workspace"),
        "PMB_WORKSPACE_MOUNT": str(tmp_path / "workspace"),
        "POOL_ARGS": '{"pool_size": 2, "max_overflow": 3}',
        "VECTOR_POOL_ARGS": '{"pool_size": 2, "max_overflow": 2}',
    }
    return Stack(tmp_path, app, env, host, port, database)
