"""Recall and code_map budgets over the live MCP endpoint: tokens per reply, and latency.

Keeps counts and timings only, never reply text. Needs the stack up and the brains in
questions.json digested. Not a pytest file, so the unit suite never calls a live server.

    python test/perf/measure.py --out report/<report-name>-perf.json
    python test/perf/measure.py --check      # the parser's self-check, no server
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# The folders a digest never reads: core/config.py EXCLUDED_DIRS, with backups/ and exports/ from
# wave 1. A copy, so the harness runs on any Python with no package installed
SKIP_DIRS = {"keys", ".git", ".venv", "venv", "node_modules", "dist", "build", "__pycache__"}
SKIP_DIRS |= {"graph", "graphify-out", ".obsidian", "backups", "exports"}


def tokenizer():
    """cl100k_base when tiktoken is installed; the SRS measure, characters / 4, always."""
    try:
        import tiktoken
    except ImportError:
        return None
    return tiktoken.get_encoding("cl100k_base")


ENCODING = tokenizer()


def count(text: str) -> dict:
    return {
        "chars": len(text),
        "tokens": round(len(text) / 4),
        "cl100k": len(ENCODING.encode(text, disallowed_special=())) if ENCODING else None,
    }


def parse(reply: str) -> tuple[str, list[str], int]:
    """(status, cited files, passage count) of a recall reply."""
    lines = reply.splitlines()
    line = next((line for line in lines if line.startswith("sources: ")), None)
    if line is None:
        return ("empty" if "matches that" in reply else "error"), [], 0
    cited = [name for name in line[len("sources: ") :].split(", ") if name]
    # A header names a cited file: a passage quoting a reply's format holds `--- ` lines too
    headers = {f"--- {name}{kind}" for name in cited for kind in ("", " (note)", " (code)")}
    return "ok", cited, sum(1 for line in lines if line in headers)


def corpus(folder: Path) -> tuple[dict[str, int], dict[str, list[int]]]:
    """Characters of every file a reply may cite, notes and source alike, by relative path and
    by name: a code card cites its source file since wave 2."""
    by_path: dict[str, int] = {}
    by_name: dict[str, list[int]] = {}
    for path in folder.rglob("*"):
        relative = path.relative_to(folder)
        if not path.is_file() or any(part in SKIP_DIRS for part in relative.parts[:-1]):
            continue
        size = len(path.read_text(encoding="utf-8", errors="replace"))
        by_path[relative.as_posix()] = size
        by_name.setdefault(path.name, []).append(size)
    return by_path, by_name


def cited_chars(cited: list[str], files: tuple[dict, dict]) -> tuple[int, int]:
    """(characters of the cited files, files not found). A name held by several files counts
    its smallest one, so the sum is a lower bound and the NFR-COST-02 check stays strict."""
    by_path, by_name = files
    total = missing = 0
    for name in cited:
        if name in by_path:
            total += by_path[name]
        elif name in by_name:
            total += min(by_name[name])
        else:
            missing += 1
    return total, missing


def cost(status: str, chars: int, cited: int, missing: int) -> str:
    """NFR-COST-02: the reply is shorter than the files it cites. With a cited file not on disk
    the sum is short, so a reply above it proves nothing."""
    if status != "ok":
        return "unknown"
    if chars < cited:
        return "pass"
    return "fail" if missing == 0 else "unknown"


def stats(values: list) -> dict:
    values = [value for value in values if value is not None]
    if not values:
        return {"n": 0}
    out = {"n": len(values), "median": statistics.median(values), "max": max(values)}
    if len(values) >= 20:
        out["p95"] = statistics.quantiles(values, n=100, method="inclusive")[94]
    return {
        key: round(value, 1) if isinstance(value, float) else value for key, value in out.items()
    }


async def call(session, tool: str, args: dict, timeout: float) -> tuple[float, str, bool]:
    started = time.perf_counter()
    result = await session.call_tool(tool, args, read_timeout_seconds=timeout)
    elapsed = (time.perf_counter() - started) * 1000
    text = "\n".join(c.text for c in getattr(result, "content", []) if getattr(c, "text", None))
    # MCP SDK 2 names it is_error; the 1.x isError read as False for every call
    return elapsed, text, bool(getattr(result, "is_error", getattr(result, "isError", False)))


def session(url: str):
    from contextlib import asynccontextmanager

    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    @asynccontextmanager
    async def opened():
        async with (
            streamable_http_client(url) as streams,
            ClientSession(streams[0], streams[1]) as client,
        ):
            await client.initialize()
            yield client

    return opened()


async def cold(url: str, container: str, question: dict) -> dict:
    """Restart the server, wait for the endpoint, then time the first recall."""
    started = time.perf_counter()
    subprocess.run(["docker", "restart", container], check=True, capture_output=True)
    while True:
        try:
            async with session(url):
                break
        except Exception:
            if time.perf_counter() - started > 300:
                raise
            await asyncio.sleep(0.5)
    ready = time.perf_counter() - started
    async with session(url) as client:
        args = {"query": question["text"], "brain": question["brain"]}
        elapsed, text, error = await call(client, "recall", args, 300)
    return {"ready_s": round(ready, 1), "first_recall_ms": round(elapsed), "status": parse(text)[0]}


async def run(options) -> dict:
    plan = json.loads(options.questions.read_text(encoding="utf-8"))
    questions = plan["questions"]
    # A folder is relative to the checkout, or absolute, as in a plan for a test stack
    files = {brain: corpus((REPO / rel).resolve()) for brain, rel in plan["folders"].items()}
    code = [q for q in questions if q["code"]]

    cold_runs = [
        await cold(options.url, options.container, questions[0]) for _ in range(options.cold)
    ]

    recalls, maps = [], []
    async with session(options.url) as client:
        for brain in plan["folders"]:  # one unmeasured call per brain and tool
            await call(client, "recall", {"query": "warm up", "brain": brain}, 120)
        await call(client, "code_map", {"brain": code[0]["brain"], "question": "warm up"}, 120)

        for round_no in range(options.rounds):
            for q in questions:
                # No top_k: the server's own default is what an agent gets
                args = {"query": q["text"], "brain": q["brain"]}
                elapsed, text, error = await call(client, "recall", args, 120)
                status, cited, passages = parse(text)
                total, missing = cited_chars(cited, files[q["brain"]])
                recalls.append(
                    {
                        "id": q["id"],
                        "brain": q["brain"],
                        "round": round_no,
                        "ms": round(elapsed),
                        "status": "error" if error else status,
                        **count(text),
                        "passages": passages,
                        "cited_files": len(cited),
                        "cited_chars": total,
                        "cited_missing": missing,
                        "cost": cost(status, len(text), total, missing),
                    }
                )
        for round_no in range(options.rounds):
            for q in code:
                args = {"brain": q["brain"], "question": q["text"]}
                elapsed, text, error = await call(client, "code_map", args, 120)
                maps.append(
                    {
                        "id": q["id"],
                        "round": round_no,
                        "ms": round(elapsed),
                        "error": error,
                        **count(text),
                    }
                )

    first = [r for r in recalls if r["round"] == 0]  # replies repeat per round; tokens once
    summary = {
        "recall_tokens": {
            brain: {
                key: stats([r[key] for r in first if brain in ("all", r["brain"])])
                for key in ("tokens", "cl100k", "chars", "passages", "cited_files")
            }
            for brain in ["all", *plan["folders"]]
        },
        "recall_status": {
            s: sum(r["status"] == s for r in first) for s in ("ok", "empty", "error")
        },
        "recall_over_2000_tokens": sum(r["tokens"] > 2000 for r in first),
        "nfr_cost_02": {c: sum(r["cost"] == c for r in first) for c in ("pass", "fail", "unknown")},
        "recall_ms_warm": stats([r["ms"] for r in recalls]),
        "recall_cold": cold_runs,
        "code_map_ms": stats([r["ms"] for r in maps]),
        "code_map_tokens": stats([r["tokens"] for r in maps if r["round"] == 0]),
        "code_map_errors": sum(r["error"] for r in maps),
    }
    meta = {
        "url": options.url,
        "commit": subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"], capture_output=True, text=True
        ).stdout.strip(),
        "top_k": "server default, not sent",
        "tokens": "characters / 4, the SRS definition; cl100k is tiktoken cl100k_base",
        "rounds": options.rounds,
    }
    return {"meta": meta, "summary": summary, "recall": recalls, "code_map": maps}


def check() -> None:
    reply = "sources: a.md, rules/b.md\n\n--- a.md\nx\n--- rules/b.md\ny"
    assert parse(reply) == ("ok", ["a.md", "rules/b.md"], 2)
    quoting = "sources: a.md\n\n--- a.md (note)\n--- [path/file-1.md] (note)\n--- [path/src."
    assert parse(quoting) == ("ok", ["a.md"], 1)
    code = (
        "sources: a.md, core/x.py\n\n--- a.md (note)\nx\n\n--- core/x.py (code)\nsource: core/x.py"
    )
    assert parse(code) == ("ok", ["a.md", "core/x.py"], 2)
    assert parse("Nothing in docs matches that.")[0] == "empty"
    assert parse("no documents in docs")[0] == "error"
    files = ({"rules/b.md": 50}, {"a.md": [30, 10], "b.md": [50]})
    assert cited_chars(["a.md", "rules/b.md", "gone.md"], files) == (60, 1)
    assert cost("ok", 10, 5, 0) == "fail" and cost("ok", 10, 5, 1) == "unknown"
    assert 94 < stats(list(range(1, 101)))["p95"] < 96
    print("check passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:9000/mcp")
    parser.add_argument("--container", default="plugmybrain-mcp-1")
    parser.add_argument("--cold", type=int, default=3, help="server restarts, each timed")
    parser.add_argument("--rounds", type=int, default=5, help="passes over the question set")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--questions", type=Path, default=HERE / "questions.json")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    if options.check:
        return check()
    result = asyncio.run(run(options))
    if options.out:
        options.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({"meta": result["meta"], "summary": result["summary"]}, indent=1))


if __name__ == "__main__":
    main()
