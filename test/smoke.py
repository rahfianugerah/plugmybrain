"""NFR-TEST-01: one command starts the stack, digests a sample of markdown and source, and
recalls one note passage and one code-map passage. Not a pytest file: it needs Docker and the
stack's own .env, which this script never reads.

    python test/smoke.py --workspace C:/Users/you/projects
    python test/smoke.py --workspace /home/you/projects --url http://127.0.0.1:9000/mcp

`--workspace` is the PMB_WORKSPACE folder the stack mounts. The sample folder is created inside
it, digested, recalled, reset and deleted again. Exit 0 on a pass, 1 with the reason otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NOTE = "# Smoke relay\n\nThe smoke relay hands every answer to smoke_relay in relay.py.\n"
SOURCE = "def smoke_relay(answer):\n    return relay_once(answer)\n\n\ndef relay_once(answer):\n"
SOURCE += "    return answer\n"


def up(checkout: Path, url: str, timeout: float) -> None:
    """Start the stack, then wait for the server and, when the stack runs it, for Ollama."""
    subprocess.run(["docker", "compose", "up", "-d", "--build"], cwd=checkout, check=True)
    health = url.rsplit("/mcp", 1)[0] + "/health"
    deadline = time.monotonic() + timeout
    while True:
        states = subprocess.run(
            ["docker", "compose", "ps", "--format", "json"],
            cwd=checkout,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        rows = [json.loads(line) for line in states.splitlines() if line.strip().startswith("{")]
        ollama = [row.get("Health") for row in rows if row.get("Service") == "ollama"]
        try:
            with urllib.request.urlopen(health, timeout=4) as response:
                served = response.status == 200
        except OSError:
            served = False
        if served and all(state == "healthy" for state in ollama):
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"the stack was not ready within {timeout:.0f}s: {rows}")
        time.sleep(5)


async def calls(url: str, steps: list[tuple[str, dict]]) -> list[str]:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    replies = []
    async with (
        streamable_http_client(url) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        for tool, arguments in steps:
            result = await session.call_tool(tool, arguments, read_timeout_seconds=900)
            text = "\n".join(c.text for c in result.content if getattr(c, "text", None))
            if result.is_error:
                raise SystemExit(f"{tool} failed: {text[-2000:]}")
            replies.append(text)
    return replies


def smoke(workspace: Path, url: str) -> str:
    name = f"pmb-smoke-{uuid.uuid4().hex[:8]}"
    folder = workspace / name
    folder.mkdir()
    try:
        (folder / "notes.md").write_text(NOTE, encoding="utf-8")
        (folder / "relay.py").write_text(SOURCE, encoding="utf-8")
        given = folder.as_posix()
        digest, recall = asyncio.run(
            calls(
                url,
                [
                    ("digest", {"folder": given, "wait_seconds": 600}),
                    ("recall", {"query": "where is smoke_relay defined", "brain": name}),
                ],
            )
        )
        if " finished in " not in digest:
            raise SystemExit(f"the digest did not finish:\n{digest[-2000:]}")
        for header in ("--- notes.md (note)", "--- relay.py (code)"):
            if header not in recall:
                raise SystemExit(f"the recall holds no {header!r} passage:\n{recall[-2000:]}")
        return f"pass: {name} digested, and recall returned a note and a code-map passage"
    finally:
        try:
            asyncio.run(calls(url, [("reset", {"folder": folder.as_posix(), "confirm": name})]))
        finally:
            shutil.rmtree(folder, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=Path, required=True, help="the PMB_WORKSPACE folder")
    parser.add_argument("--url", default="http://127.0.0.1:9000/mcp")
    parser.add_argument("--checkout", type=Path, default=REPO, help="where compose runs")
    parser.add_argument("--no-up", action="store_true", help="the stack is already running")
    parser.add_argument("--timeout", type=float, default=1800, help="seconds to wait for it")
    options = parser.parse_args()
    if not options.no_up:
        up(options.checkout, options.url, options.timeout)
    print(smoke(options.workspace.resolve(), options.url))
    return 0


if __name__ == "__main__":
    sys.exit(main())
