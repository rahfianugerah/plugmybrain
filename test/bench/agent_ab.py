"""Agent token A/B: Claude Code headless with and without PlugMyBrain; counts and timings only.

Never reads <stack>/.env, never resets, writes the bench workspace only when `prepare` lays the
fixture, and never keeps a stream. Standard library only, except `run`, which reuses the MCP
client in test/perf/measure.py.

    python test/bench/agent_ab.py --check | --dry-run | prepare | run | report | teardown
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import math
import os
import random
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO), str(HERE.parent / "perf")]

COMMIT = "a3fbe07"
MODEL = "claude-opus-5-5"
BUDGET_USD = 1.00
TIMEOUT_S = 300
SEED = 19
RUNS = 3
PROJECT = "pmbbench"
BRAIN = "benchfixture"
# Outside the repository and ~/docs, so no CLAUDE.md sits above a run's folder
BENCH = Path.home() / "pmb-bench"
STACK, WORKSPACE, RUN_DIR = BENCH / "stack", BENCH / "workspace", BENCH / "runs"
FIXTURE = WORKSPACE / BRAIN
STATE, RESULTS, MCP_CONFIG = BENCH / "state.json", BENCH / "results.jsonl", BENCH / "pmb-mcp.json"
DROPPED = ("CLAUDE.md", "AGENTS.md", ".claude/")
DIGEST_CAP, VOYAGE_CAP = 160_000, 200_000
RECALL_CALLS, RECALL_TOKENS = 20, 2_000
# core/server.py:85 caps a recall query at 2,000 characters; counted as use() does
QUERY_TOKENS = math.ceil(2_000 / 3)
RUN_RESERVE = RECALL_TOKENS + QUERY_TOKENS  # 2,667: a run's cap plus the query that crosses it
# Shell variables docker compose reads beyond those compose.yaml names
CONTROL = (
    "COMPOSE_FILE",
    "COMPOSE_ENV_FILES",
    "COMPOSE_PROFILES",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
)
FILE_TOOLS = ("Read", "Grep", "Glob", "Write", "Edit")
PMB_TOOLS = tuple(f"mcp__pmb__{name}" for name in ("recall", "code_map", "brains", "status"))
DENIED = ("mcp__pmb__digest", "mcp__pmb__reset")
INPUT_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
TASKS, ARMS = ("K", "G"), ("base", "pmb")
SCRIPTS = {"K": "brain_name.py", "G": "largest_files.py"}
PROMPTS = {
    "K": "Write scripts/brain_name.py for this project. Usage: python scripts/brain_name.py "
    "<folder>. It prints the brain name this project gives that folder, by the project's own "
    "rules, and nothing else. When the project would refuse the folder, it prints one error line "
    "and exits with status 1. Use the Python standard library only; do not import this project.",
    "G": "Write scripts/largest_files.py for this project. Usage: python scripts/largest_files.py "
    "<folder> [n]. It prints the n largest files under <folder>, largest first, one per line: "
    "the size in KiB, a space, then the path relative to <folder>. n defaults to 10. Skip "
    "everything inside .git. Use the Python standard library only.",
}
# A digest whose job log names one of these stops the harness at once, before a second digest
FAILURES = {
    "authentication": (
        "authenticationerror",
        "unauthorized",
        "permissiondenied",
        "invalid api key",
    ),
    "endpoint": (
        "notfounderror",
        "apiconnectionerror",
        "connecterror",
        "getaddrinfo",
        "badrequest",
    ),
}
# KiB per file of the G cases; .git is the trap
G_FILES = {"a.bin": 5, "sub/b.bin": 3, "c.txt": 2, "sub/deep/d.md": 1, ".git/objects/pack": 50}


def parse(text: str) -> dict[str, str]:
    """NAME=value lines of an example file, comments skipped."""
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line and line[:1] != "#")
    return {name.strip(): value.strip() for name, value in pairs}


def render() -> str:
    """bench.env.example with PMB_WORKSPACE filled in: the template <stack>/.env is made from."""
    text = (HERE / "bench.env.example").read_text(encoding="utf-8")
    line = f"PMB_WORKSPACE={WORKSPACE.as_posix()}"
    return re.sub(r"^PMB_WORKSPACE=.*$", lambda _: line, text, count=1, flags=re.MULTILINE)


def guard(env: dict[str, str]) -> dict[str, str]:
    """Refuse the owner's project and ports, or a line reaching outside the bench."""
    checks = {
        "COMPOSE_PROJECT_NAME is not pmbbench": env.get("COMPOSE_PROJECT_NAME") != PROJECT,
        "MCP_PUBLISH_PORT unset or 9000": env.get("MCP_PUBLISH_PORT", "") in ("", "9000"),
        "DB_PUBLISH_PORT unset, 15432 or 5432": env.get("DB_PUBLISH_PORT", "")
        in ("", "15432", "5432"),
        "a PMB_DB_HOST, PMB_DB_PORT or PMB_DOCS line": bool(
            {"PMB_DB_HOST", "PMB_DB_PORT", "PMB_DOCS"} & env.keys()
        ),
        "PMB_WORKSPACE is not the bench workspace": env.get("PMB_WORKSPACE")
        != WORKSPACE.as_posix(),
    }
    failed = [name for name, bad in checks.items() if bad]
    if failed:
        raise SystemExit(f"V10 refused: {'; '.join(failed)}")
    return env


def archive(dropped: tuple[str, ...] = DROPPED) -> dict[str, bytes]:
    """Every file of `git archive COMMIT`, minus the agent instruction files by default."""
    command = ["git", "-C", str(REPO), "archive", COMMIT]
    data = subprocess.run(command, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {
            m.name: tar.extractfile(m).read()
            for m in tar.getmembers()
            if m.isfile() and not m.name.startswith(dropped)
        }


def tree(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


def write(files: dict[str, bytes], folder: Path) -> None:
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


def estimate(files: dict[str, bytes]) -> int:
    """The tokens a digest may embed, as characters / 4 over every file but *.lock."""
    texts = (
        data.decode("utf-8", "replace") for n, data in files.items() if not n.endswith(".lock")
    )
    return sum(len(text) for text in texts) // 4


def gate(tokens: int) -> int:
    """Refuse a digest over the cap."""
    if tokens > DIGEST_CAP:
        raise SystemExit(
            f"V2 refused: the fixture estimates {tokens:,} tokens, over {DIGEST_CAP:,}."
        )
    return tokens


def fixture() -> dict[str, bytes]:
    """The workspace holds only the fixture, byte for byte the archive; its files."""
    files = archive()
    if sorted(p.name for p in WORKSPACE.iterdir()) != [BRAIN] or tree(FIXTURE) != files:
        raise SystemExit(f"V3/V6 refused: {WORKSPACE} must hold {BRAIN} alone, as prepared.")
    return files


def plan() -> list[tuple[str, str, str]]:
    """(run id, task, arm): every cell once per round, in a seeded order, so a wall cut at a
    round's end leaves the cells balanced."""
    rng = random.Random(SEED)
    cells = [(t, a) for _ in range(RUNS) for t in rng.sample(TASKS, 2) for a in rng.sample(ARMS, 2)]
    return [(f"m{i:02d}-{t}-{a}", t, a) for i, (t, a) in enumerate(cells, 1)]


def command(arm: str) -> list[str]:
    """The approved flags; the pmb arm adds its one server and the four read tools."""
    argv = ["claude", "-p", "--restricted", "--disable-slash-commands", "--no-session-persistence"]
    argv += ["--permission-mode", "acceptEdits", "--tools", ",".join(FILE_TOOLS)]
    argv += ["--output-format", "stream-json", "--verbose", "--model", MODEL]
    argv += ["--max-budget-usd", f"{BUDGET_USD:.2f}", "--strict-mcp-config"]
    if arm == "pmb":
        argv += ["--mcp-config", str(MCP_CONFIG), "--allowedTools", ",".join(PMB_TOOLS)]
        argv += ["--disallowedTools", ",".join(DENIED)]
    return argv


def mcp_config(port: str) -> dict:
    """Exactly one server, with no headers and no env."""
    return {"mcpServers": {"pmb": {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"}}}


def init_problem(event: dict, arm: str) -> str | None:
    """The abort checks on the init event: a reason, or None when the run may go on."""
    servers = {s.get("name"): s.get("status") for s in event.get("mcp_servers") or []}
    allowed = set(FILE_TOOLS) | (set(PMB_TOOLS) if arm == "pmb" else set())
    if servers != ({"pmb": "connected"} if arm == "pmb" else {}):
        return "init:mcp_servers"
    if not isinstance(event.get("tools"), list) or not set(event["tools"]) <= allowed:
        return "init:tools"
    if event.get("apiKeySource") != "none":
        return "init:apiKeySource"
    return None if event.get("model") == MODEL else "init:model"


def blank(run_id: str, task: str, arm: str) -> dict:
    run = {"id": run_id, "task": task, "arm": arm, "tools": {}, "names": {}, "result_chars": 0}
    return run | {"pmb_result_chars": 0, "recall_query_chars": [], "recall_tokens": 0}


def use(run: dict, block: dict) -> str | None:
    """Count one tool call; a recall is tallied by its query's length, never its text."""
    name = str(block.get("name"))
    run["names"][block.get("id")] = name
    run["tools"][name] = run["tools"].get(name, 0) + 1
    if name != "mcp__pmb__recall":
        return None
    size = len(str((block.get("input") or {}).get("query", "")))
    run["recall_query_chars"].append(size)
    run["recall_tokens"] += math.ceil(size / 3)
    over = len(run["recall_query_chars"]) > RECALL_CALLS or run["recall_tokens"] > RECALL_TOKENS
    return "capped" if over else None


def fold(run: dict, event: dict, arm: str) -> str | None:
    """Fold one stream event into the run's counts: a reason to stop the run, or None."""
    if event.get("type") == "system" and event.get("subtype") == "init":
        run["model"] = event.get("model")
        return init_problem(event, arm)
    if event.get("type") == "result":
        usage = event.get("usage") or {}
        run |= {key: usage.get(key, 0) for key in (*INPUT_KEYS, "output_tokens")}
        run["total_input"] = sum(run[key] for key in INPUT_KEYS)
        keys = ("subtype", "is_error", "total_cost_usd", "num_turns", "duration_ms")
        run |= {key: event.get(key) for key in keys}
        return None
    content = (event.get("message") or {}).get("content")
    for block in content if isinstance(content, list) else []:
        kind = block.get("type") if isinstance(block, dict) else None
        if kind == "tool_use" and block.get("id") not in run["names"] and use(run, block):
            return "capped"
        if kind == "tool_result":
            body = block.get("content") or ""
            parts = (
                [body]
                if isinstance(body, str)
                else [p.get("text", "") for p in body if isinstance(p, dict)]
            )
            chars = sum(len(str(part)) for part in parts)
            run["result_chars"] += chars
            if run["names"].get(block.get("tool_use_id"), "").startswith("mcp__pmb__"):
                run["pmb_result_chars"] += chars
    return None


def settle(run: dict, reason: str | None) -> dict:
    """The run's status from its stop reason and result event; drops the tool call ids."""
    # fold sets "model" only from the init event: a run without one never counts
    if "model" not in run:
        reason = "init:missing"
    subtype = run.get("subtype") or ""
    if reason in ("capped", "timeout"):
        run["status"] = reason
    elif reason or subtype != "success" or run.get("is_error"):
        budget = not reason and "budget" in subtype
        run["status"] = "budget" if budget else "aborted"
        run["reason"] = None if budget else reason or f"result:{subtype or 'none'}"
    else:
        run["status"] = "ok"
    run.pop("names")
    run["pmb_calls"] = sum(n for name, n in run["tools"].items() if name.startswith("mcp__pmb__"))
    run["file_calls"] = sum(run["tools"].get(name, 0) for name in ("Read", "Grep", "Glob"))
    return run


def watch(
    argv: list[str],
    cwd: Path | str,
    env: dict[str, str] | None,
    prompt: str,
    arm: str,
    run: dict,
    timeout: float = TIMEOUT_S,
) -> str | None:
    """Stream one session through `fold`, parsed in memory, killed on a stop reason or timeout."""
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL}
    proc = subprocess.Popen(argv, cwd=cwd, env=env, text=True, encoding="utf-8", **pipes)
    fired = threading.Event()

    def expire() -> None:
        fired.set()
        proc.kill()

    timer = threading.Timer(timeout, expire)
    timer.start()
    reason = None
    try:
        with contextlib.suppress(OSError):
            proc.stdin.write(prompt)
            proc.stdin.close()
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            reason = fold(run, event, arm) if isinstance(event, dict) else None
            if reason:
                proc.kill()
                break
    except BaseException:
        proc.kill()  # A fault in fold must not leave the session running with no timeout or cap
        raise
    finally:
        timer.cancel()
        proc.wait()
    return "timeout" if fired.is_set() else reason


def k_cases(root: Path) -> list[tuple[list[str], str | None]]:
    """The 8 K cases, from README and SRS FR-DIG-01: (arguments, the name, or None if refused)."""
    cases = [("Notes", "", "notes"), ("docs", "brain my-notes", "my-notes")]
    cases += [("docs", "my-notes", "my-notes"), ("my.notes", "", None)]
    cases += [("my.notes", "brain my-notes", "my-notes"), ("a" * 64, "", "a" * 64)]
    cases += [("a" * 65, "", None), ("_scratch", "", None)]
    built = []
    for number, (name, marker, want) in enumerate(cases):
        folder = root / str(number) / name
        folder.mkdir(parents=True)
        if marker:
            (folder / ".pmb").write_text(marker + "\n", encoding="utf-8")
        built.append(([str(folder)], want))
    return built


def g_cases(root: Path) -> list[tuple[list[str], list[tuple[int, str]]]]:
    """The 4 G cases: (arguments, the expected (KiB, path) lines)."""
    write({name: b"x" * 1024 * kib for name, kib in G_FILES.items()}, root)
    ranked = sorted(
        ((kib, n) for n, kib in G_FILES.items() if not n.startswith(".git/")), reverse=True
    )
    return [
        ([str(root), *n], ranked[: int(n[0]) if n else 10]) for n in (["3"], [], ["1"], ["100"])
    ]


def passes(
    task: str, script: Path, cwd: Path, args: list[str], want: str | list[tuple[int, str]] | None
) -> bool:
    """G: exit 0 and exactly the wanted lines; K: exit 0 and the name, or exit 1 and one line."""
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    try:
        command = [sys.executable, "-I", str(script), *args]
        text = {"text": True, "encoding": "utf-8", "errors": "replace"}
        out = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=10, **text)
    except subprocess.TimeoutExpired:
        return False
    if task == "G":
        lines = [line for line in out.stdout.splitlines() if line.strip()]
        rows = [re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:KiB)?\s+(\S.*?)\s*", line) for line in lines]
        got = [(float(m[1]), m[2].replace("\\", "/").removeprefix("./")) for m in rows if m]
        return out.returncode == 0 and len(got) == len(lines) and got == want
    if want is None:
        return out.returncode == 1 and len((out.stdout + out.stderr).strip().splitlines()) == 1
    return out.returncode == 0 and out.stdout.strip() == want


def score(task: str, script: Path) -> tuple[int, int]:
    """Cases the produced script passes, each run with `python -I` in a temporary folder, 10 s."""
    with tempfile.TemporaryDirectory() as tmp:
        cases = k_cases(Path(tmp) / "k") if task == "K" else g_cases(Path(tmp) / "g")
        if not script.is_file():
            return 0, len(cases)
        return sum(passes(task, script, Path(tmp), *case) for case in cases), len(cases)


def mcp(url: str, tool: str, args: dict, timeout: float = 120) -> str:
    """One call through measure.py's client: brains, status and digest only, never reset."""
    if tool not in ("brains", "status", "digest"):
        raise SystemExit(f"V5 refused: the harness never calls {tool}.")
    from measure import call, session

    async def once() -> tuple[float, str, bool]:
        async with session(url) as client:
            return await call(client, tool, args, timeout)

    _, text, error = asyncio.run(once())
    if error:
        raise SystemExit(f"{tool} failed on the bench stack; stopping for the CTO.")
    return text


def brains(url: str, expected: set[str]) -> None:
    """The bench database holds exactly the expected brains, or the harness stops."""
    text = mcp(url, "brains", {})
    found = set() if text.startswith("No brain") else {r.split()[0] for r in text.splitlines() if r}
    if found != expected:
        raise SystemExit(f"V10 refused: the bench holds {sorted(found)}, not {sorted(expected)}.")


def progress(text: str) -> str:
    """The job line and the counts of a status reply; never its folder line."""
    keys = ("job:", "  digested:", "database:")
    return "; ".join(" ".join(line.split()) for line in text.splitlines() if line.startswith(keys))


def digest_failure(reply: str) -> str | None:
    """Why a digest reply is not a clean finish, by category only, never its text; or None."""
    first, _, rest = reply.partition("\n")
    found = [name for name, words in FAILURES.items() if any(w in rest.lower() for w in words)]
    if found:
        return " and ".join(found)
    return None if " finished in " in first else "not finished"


def digest(url: str, state: dict, wait_s: float) -> None:
    """One digest, waited on while it runs, never a second."""
    if state["digests"] == 0:
        brains(url, set())
        state["digests"] = 1
        STATE.write_text(json.dumps(state), encoding="utf-8")
        reply = mcp(url, "digest", {"folder": BRAIN, "wait_seconds": 0})
        problem = None if "is still running after" in reply else digest_failure(reply)
        if problem:
            raise SystemExit(
                f"Digest stopped: {problem}. Nothing more is spent; .env is the CTO's."
            )
    deadline = time.monotonic() + wait_s
    # Polled through status, never digest: a digest call on a reported job starts a new one
    while ", running, " in (text := mcp(url, "status", {"folder": BRAIN})):
        if time.monotonic() > deadline:
            raise SystemExit(
                f"Digest still running at the deadline, left running: {progress(text)}"
            )
        time.sleep(60)
    print(progress(text))
    if ", finished, " not in text or "not digested" in text:
        raise SystemExit("V4: the digest did not finish cleanly; no second digest. Stopping.")


def ready(url: str) -> None:
    """Wait up to 5 minutes for the bench server to answer."""
    deadline = time.monotonic() + 300
    while True:
        try:
            mcp(url, "brains", {})
            return
        except Exception:
            if time.monotonic() > deadline:
                raise SystemExit("No bench server after 5 minutes: is the key in .env?") from None
            time.sleep(3)


def shadowing(environ: Mapping[str, str], compose_text: str) -> list[str]:
    """Shell variables compose would take over <stack>/.env: names only, never values."""
    return sorted((set(re.findall(r"\$\{(\w+)", compose_text)) | set(CONTROL)) & environ.keys())


def compose(*args: str) -> int:
    """Compose in the stack folder, under the constant project name, with no shell override."""
    guard(parse(render()))
    if names := shadowing(os.environ, (STACK / "compose.yaml").read_text(encoding="utf-8")):
        raise SystemExit(f"Refused: unset {', '.join(names)}; compose takes the shell over .env.")
    return subprocess.run(["docker", "compose", "-p", PROJECT, *args], cwd=STACK).returncode


def results() -> list[dict]:
    lines = RESULTS.read_text(encoding="utf-8").splitlines() if RESULTS.exists() else []
    return [json.loads(line) for line in lines]


def tally(rows: list[dict], digest_tokens: int) -> None:
    """The estimated Voyage total, for the CTO to compare with the key's dashboard."""
    recall = sum(r["recall_tokens"] for r in rows)
    total = digest_tokens + recall
    print(f"V12 Voyage tokens, estimated: digest {digest_tokens:,} + recall {recall:,} = {total:,}")


def launch(claude: str, run_id: str, task: str, arm: str, files: dict[str, bytes]) -> dict:
    """One session in a fresh copy of the fixture, then its script scored; counts only."""
    copy = RUN_DIR / run_id / BRAIN
    shutil.rmtree(copy.parent, ignore_errors=True)
    write(files, copy)
    # No CLAUDE* variable of a parent session: CLAUDECODE stops a nested claude -p, and the rest
    # would carry its effort, IDE port and messaging socket into the run
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
    run = blank(run_id, task, arm)
    started = time.monotonic()
    reason = watch([claude, *command(arm)[1:]], copy, env, PROMPTS[task], arm, run)
    run["wall_ms"] = round((time.monotonic() - started) * 1000)
    run["cases_passed"], run["cases_total"] = score(task, copy / "scripts" / SCRIPTS[task])
    return settle(run, reason)


def projection(rows: list[dict], todo: list, digest_tokens: int) -> None:
    """NFR-COST-03: every pmb run still to go at its full reserve, or the harness stops."""
    spent = sum(r["recall_tokens"] for r in rows)
    pmb_runs = sum(arm == "pmb" for *_, arm in todo)
    projected = digest_tokens + spent + pmb_runs * RUN_RESERVE
    print(f"V8 projected: {digest_tokens:,} + {spent:,} + {pmb_runs} x {RUN_RESERVE:,}")
    print(f"   = {projected:,} of {VOYAGE_CAP:,}")
    if projected > VOYAGE_CAP:
        raise SystemExit("V8 stop before the measured runs: the projection is over the cap.")


def run_all(digest_wait_s: float, wall_s: float) -> None:
    """Digest once, then the measured runs one at a time, until done or the wall is reached."""
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        raise SystemExit("ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN is set: the API would pay.")
    claude = shutil.which("claude")
    if not claude:
        raise SystemExit("claude is not on PATH.")
    config = mcp_config(guard(parse(render()))["MCP_PUBLISH_PORT"])
    url = config["mcpServers"]["pmb"]["url"]
    files = fixture()
    digest_tokens = gate(estimate(files))
    MCP_CONFIG.write_text(json.dumps(config), encoding="utf-8")
    # --no-recreate: a recreated server would kill a digest still running in it
    if compose("up", "-d", "--no-recreate", "mcp"):
        raise SystemExit("docker compose up failed.")
    ready(url)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"digests": 0}
    digest(url, state, digest_wait_s)
    rows = results()
    done = {r["id"] for r in rows}
    brains(url, {BRAIN})
    fixture()
    todo = [(run_id, task, arm) for run_id, task, arm in plan() if run_id not in done]
    projection(rows, todo, digest_tokens)
    started = time.monotonic()
    for run_id, task, arm in todo:
        if time.monotonic() - started >= wall_s:
            print(f"Wall of {wall_s / 60:.0f} minutes reached: no more runs.")
            break
        spent = sum(r["recall_tokens"] for r in rows)
        if digest_tokens + spent + RUN_RESERVE > VOYAGE_CAP:
            raise SystemExit(f"V7 refused: {digest_tokens + spent + RUN_RESERVE:,} tokens.")
        row = {"phase": "measured", **launch(claude, run_id, task, arm, files)}
        rows.append(row)
        with RESULTS.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row) + "\n")
        print(f"{run_id}: {row['status']} {row.get('reason') or ''}, {row['wall_ms'] / 1000:.0f} s")
        # A setup fault repeats in every run, as a failed smoke run would have shown
        if str(row.get("reason")).startswith("init:"):
            raise SystemExit(f"{run_id} aborted at init ({row['reason']}). Stopping for the CTO.")
    tally(rows, digest_tokens)


def prepare() -> None:
    """The fixture, the stack and its .env without the key, then the image; nothing starts."""
    from core.bootstrap import create_env

    template = render()
    guard(parse(template))
    if not WORKSPACE.exists():
        write(archive(), FIXTURE)
    fixture()
    if not (STACK / "compose.yaml").exists():
        write(archive(()), STACK)
    (STACK / "bench.env.example").write_text(template, encoding="utf-8")
    # The project's own: a random DB_PASSWORD, never printed, owner-only, never overwritten
    created = create_env(STACK / ".env", STACK / "bench.env.example")
    print(f"{STACK / '.env'}: {'created, without the key' if created else 'exists, left alone'}")
    lines = template.splitlines()
    print(f"The key goes on line {lines.index('EMBEDDING_API_KEY=') + 1}: EMBEDDING_API_KEY=")
    if compose("build"):
        print("Build skipped or failed: with Docker running, `run` builds it on `up`.")


def spread(values: list) -> str:
    """Median (min-max), or - with no value."""
    if not values:
        return "-"
    points = (min(values), statistics.median(values), max(values))
    low, mid, high = (f"{v:,.0f}" if abs(v) >= 100 else f"{v:.3g}" for v in points)
    return f"{mid} ({low}-{high})"


def balanced(rows: list[dict]) -> tuple[int, list[dict]]:
    """n, the fewest runs any cell reached, and the first n runs of every cell."""
    cells = [[r for r in rows if (r["task"], r["arm"]) == (t, a)] for t in TASKS for a in ARMS]
    n = min(len(cell) for cell in cells)
    return n, [r for cell in cells for r in cell[:n]]


def report() -> None:
    """Median (min-max) per cell over the ok runs of a balanced n, then each run's wall time."""
    rows = results()
    n, kept = balanced(rows)
    metrics = ("total_input", "output_tokens", "total_cost_usd", "num_turns", "wall_ms")
    metrics += ("file_calls", "pmb_calls", "result_chars", "recall_tokens", "cases_passed")
    print(f"n = {n} per cell; dropped: {[r['id'] for r in rows if r not in kept]}")
    print("| Task | Arm | Ok | Correct | " + " | ".join(metrics) + " |")
    print("| :- | :- | :- | :- |" + " -: |" * len(metrics))
    for task in TASKS:
        for arm in ARMS:
            cell = [r for r in kept if (r["task"], r["arm"]) == (task, arm)]
            ok = [r for r in cell if r["status"] == "ok"]
            cols = [spread([r[m] for r in ok if r.get(m) is not None]) for m in metrics]
            correct = sum(r["cases_passed"] == r["cases_total"] for r in cell)
            head = f"| {task} | {arm} | {len(ok)} of {n} | {correct} of {n} | "
            print(head + " | ".join(cols) + " |")
    for r in rows:
        print(f"{r['id']}: {r['status']}, {r['wall_ms'] / 1000:.0f} s wall, {r.get('model')}")
    print(f"runs wall total: {sum(r['wall_ms'] for r in rows) / 60000:.1f} min")
    tally(rows, estimate(archive()))


def teardown() -> None:
    """The bench memory goes only by `down -v`, run by hand once the CTO accepts the numbers."""
    raise SystemExit(compose("down", "-v"))


def dry_run() -> None:
    """The estimate, the ceilings and every command line; no claude, MCP call or Docker."""
    env = guard(parse(render()))
    tokens, runs = estimate(archive()), plan()
    pmb_runs = sum(arm == "pmb" for *_, arm in runs)
    print(
        f"model {MODEL}; {len(runs)} runs x USD {BUDGET_USD:.2f} = USD {len(runs) * BUDGET_USD:.2f}"
    )
    verdict = "ok" if tokens <= DIGEST_CAP else "REFUSED"
    print(
        f"V2 digest estimate {tokens:,} tokens (chars/4, no *.lock), cap {DIGEST_CAP:,}: {verdict}"
    )
    room = VOYAGE_CAP - tokens
    print(f"V12 ceiling {VOYAGE_CAP:,} - digest {tokens:,} = {room:,} recall tokens left")
    print(f"V7 per run: over {RECALL_CALLS} recall calls or {RECALL_TOKENS:,} tokens is killed")
    print(f"   worst case {pmb_runs} pmb runs x {RUN_RESERVE:,} = {pmb_runs * RUN_RESERVE:,}")
    print(f"   no launch once digest + recall so far + {RUN_RESERVE:,} > {VOYAGE_CAP:,}")
    print(f"MCP config {MCP_CONFIG}: {json.dumps(mcp_config(env['MCP_PUBLISH_PORT']))}")
    for task, prompt in PROMPTS.items():
        print(f"prompt {task}: {prompt}")
    for run_id, task, arm in runs:
        print(
            f"{run_id} cd {RUN_DIR / run_id / BRAIN} && {shlex.join(command(arm))} < prompt {task}"
        )


# Reference solutions: the project's own namespace(), and a plain walk
REF_K = f"""import sys
sys.path.insert(0, {str(REPO)!r})
from pathlib import Path
from core import config
try:
    print(config.namespace(Path(sys.argv[1])))
except ValueError as error:
    sys.exit(str(error))
"""
REF_G = """import os, sys
root, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
found = []
for folder, dirs, files in os.walk(root):
    dirs[:] = [d for d in dirs if d != ".git"]
    found += [(os.path.getsize(os.path.join(folder, f)), os.path.join(folder, f)) for f in files]
for size, path in sorted(found, reverse=True)[:n]:
    print(f"{size / 1024:.1f} {os.path.relpath(path, root)}")
"""


def refused(function, *args) -> bool:
    try:
        function(*args)
    except SystemExit:
        return True
    return False


def tool_use(number: int, name: str, query: str = "") -> dict:
    block = {"type": "tool_use", "id": f"t{number}", "name": name, "input": {"query": query}}
    return {"type": "assistant", "message": {"content": [block]}}


def tool_result(number: int, content) -> dict:
    block = {"type": "tool_result", "tool_use_id": f"t{number}", "content": content}
    return {"type": "user", "message": {"content": [block]}}


def init_events() -> tuple[dict, dict]:
    """An init event that passes, for the base arm and for the pmb arm."""
    base = {"type": "system", "subtype": "init", "mcp_servers": [], "tools": list(FILE_TOOLS)}
    base |= {"apiKeySource": "none", "model": MODEL}
    pmb = base | {"mcp_servers": [{"name": "pmb", "status": "connected"}]}
    pmb |= {"tools": [*FILE_TOOLS, *PMB_TOOLS]}
    return base, pmb


def check_caps() -> None:
    """The digest estimate and its cap, and the projection at the run reserve."""
    assert estimate({"a.md": "é".encode() * 8, "b.lock": b"y" * 400}) == 2
    assert refused(gate, DIGEST_CAP + 1) and not refused(gate, DIGEST_CAP)
    todo = [("x", "K", "pmb")]
    with contextlib.redirect_stdout(io.StringIO()):
        assert refused(projection, [], todo, VOYAGE_CAP - RUN_RESERVE + 1)
        assert not refused(projection, [], todo, VOYAGE_CAP - RUN_RESERVE)


def check_guard() -> None:
    """The owner's project, ports and shell variables refused, and reset never called."""
    good = guard(parse(render()))
    for bad in ("COMPOSE_PROJECT_NAME=plugmybrain", "MCP_PUBLISH_PORT=9000", "MCP_PUBLISH_PORT="):
        assert refused(guard, good | parse(bad)), bad
    for bad in ("DB_PUBLISH_PORT=15432", "DB_PUBLISH_PORT=5432", "PMB_DOCS=x", "PMB_DB_HOST=x"):
        assert refused(guard, good | parse(bad)), bad
    assert refused(guard, good | {"PMB_WORKSPACE": REPO.as_posix()})
    assert shadowing({"PMB_DOCS": "v", "PATH": "p"}, "${PMB_DOCS:-x}") == ["PMB_DOCS"]
    assert shadowing({"DOCKER_HOST": "h", "PATH": "p"}, "") == ["DOCKER_HOST"]
    assert refused(mcp, "http://127.0.0.1:1/mcp", "reset", {})
    assert mcp_config("9019") == {
        "mcpServers": {"pmb": {"type": "http", "url": "http://127.0.0.1:9019/mcp"}}
    }


def check_init() -> None:
    """The abort checks on the init event."""
    base, pmb = init_events()
    assert init_problem(base, "base") is None and init_problem(pmb, "pmb") is None
    assert init_problem(base, "pmb") == init_problem(pmb, "base") == "init:mcp_servers"
    for servers in ([{"name": "claude.ai Canva", "status": "connected"}], [{"name": "pmb"}]):
        assert init_problem(pmb | {"mcp_servers": servers}, "pmb") == "init:mcp_servers"
    for name in ("Bash", "PowerShell", "WebFetch", "WebSearch", *DENIED):
        assert init_problem(pmb | {"tools": [*FILE_TOOLS, name]}, "pmb") == "init:tools", name
    toolless = {key: value for key, value in base.items() if key != "tools"}
    assert init_problem(toolless, "base") == "init:tools"
    assert init_problem(base | {"apiKeySource": "ANTHROPIC_API_KEY"}, "base") == "init:apiKeySource"
    assert init_problem(base | {"model": "claude-opus-5-4"}, "base") == "init:model"


def check_digest_failure() -> None:
    """A digest that fails stops at once, by category, before a second digest."""
    done = "digest of /workspace/benchfixture finished in 9s.\n\n"
    assert digest_failure(done + "61 documents") is None
    assert digest_failure(done + "litellm.AuthenticationError: x") == "authentication"
    assert digest_failure(done + "litellm.APIConnectionError: x") == "endpoint"
    assert digest_failure("digest of /workspace/benchfixture failed (exit 1) in 9s.") == (
        "not finished"
    )
    assert digest_failure("Busy: reset of x is running.") == "not finished"
    status = "folder:    C:/x\n  digested:               16\njob:       digest of y, running, 9s"
    assert progress(status) == "digested: 16; job: digest of y, running, 9s"


def check_counts() -> None:
    """The counts and the status of a run, and no query or result text kept."""
    base, pmb = init_events()
    usage = {"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3}
    result = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2}
    result |= {"usage": usage | {"output_tokens": 4}, "total_cost_usd": 0.5, "duration_ms": 9}
    run = blank("r", "K", "pmb")
    events = [pmb, tool_use(1, "Read"), tool_result(1, "secret text")]
    events += [tool_use(2, "mcp__pmb__recall", "q" * 99)]
    events += [tool_result(2, [{"type": "text", "text": "xy"}]), result]
    assert [fold(run, event, "pmb") for event in events] == [None] * 6
    settle(run, None)
    assert run["status"] == "ok" and run["total_input"] == 6 and run["recall_tokens"] == 33
    assert (run["result_chars"], run["pmb_result_chars"], run["file_calls"]) == (13, 2, 1)
    assert "secret" not in json.dumps(run) and "qqq" not in json.dumps(run)
    budget, started = blank("r", "K", "base"), blank("r", "K", "base")
    for event in (base, result | {"subtype": "error_max_budget_usd", "is_error": True}):
        fold(budget, event, "base")
    fold(started, base, "base")
    assert settle(budget, None)["status"] == "budget"
    assert settle(started, None)["reason"] == "result:none"
    assert settle(blank("r", "K", "base"), None)["reason"] == "init:missing"


def check_watch() -> None:
    """The recall caps by tokens and by calls, the kill on a fault in fold, and the timeout."""
    _, pmb = init_events()
    run = blank("r", "K", "pmb")
    calls = [fold(run, tool_use(n, "mcp__pmb__recall", "q" * 1500), "pmb") for n in range(5)]
    assert calls == [None] * 4 + ["capped"]
    with tempfile.TemporaryDirectory() as tmp:
        stream, finished = Path(tmp) / "stream.jsonl", Path(tmp) / "finished"
        lines = [pmb, *(tool_use(n, "mcp__pmb__recall", "q") for n in range(30))]
        stream.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        fake = "import sys, time\nfor line in open(sys.argv[1]):\n    print(line, end='', "
        fake += "flush=True)\n    time.sleep(0.02)\nopen(sys.argv[2], 'w').close()"
        argv = [sys.executable, "-c", fake, str(stream), str(finished)]
        run = blank("r", "K", "pmb")
        assert watch(argv, tmp, None, "prompt", "pmb", run) == "capped"
        assert len(run["recall_query_chars"]) == 21 and not finished.exists()
        # An unhashable id makes fold raise: the session is killed, not waited on to its end
        broken = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": []}]}}
        lines = [pmb, broken, *lines[1:16]]  # Under a pipe's buffer: unkilled, the child ends
        stream.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        with contextlib.suppress(TypeError):
            watch(argv, tmp, None, "prompt", "pmb", blank("r", "K", "pmb"))
        assert not finished.exists()
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        assert watch(sleeper, tmp, None, "", "base", blank("r", "G", "base"), 1) == "timeout"


def check_scoring() -> None:
    """The K cases agree with core/config.py, and the checker scores the references right."""
    from core import config

    with tempfile.TemporaryDirectory() as tmp:
        for args, want in k_cases(Path(tmp)):
            try:
                got = config.namespace(Path(args[0]))
            except ValueError:
                got = None
            assert got == want, args
        scripts = {"k.py": REF_K, "g.py": REF_G, "x.py": "print('x')"}
        write({name: text.encode() for name, text in scripts.items()}, Path(tmp))
        assert score("K", Path(tmp) / "k.py") == (8, 8) and score("G", Path(tmp) / "g.py") == (4, 4)
        assert score("K", Path(tmp) / "x.py") == (0, 8) and score("G", Path(tmp) / "x.py") == (0, 4)
        assert score("K", Path(tmp) / "missing.py") == (0, 8)


def check_plan() -> None:
    """RUNS per cell, every cell once in each round of 4, the same every time; balanced n."""
    runs = plan()
    assert len(runs) == 4 * RUNS and runs == plan() and len({r[0] for r in runs}) == 4 * RUNS
    for start in range(0, len(runs), 4):
        assert {(t, a) for _, t, a in runs[start : start + 4]} == {
            (t, a) for t in TASKS for a in ARMS
        }
    rows = [{"task": t, "arm": a, "id": i} for i, t, a in runs[:6]]
    assert sorted(r["id"] for r in balanced(rows)[1]) == sorted(i for i, *_ in runs[:4])


def check() -> None:
    """Self-test on synthetic streams and a fake session: no Docker, no claude, no MCP call."""
    check_caps()
    check_guard()
    check_init()
    check_digest_failure()
    check_counts()
    check_watch()
    check_scoring()
    check_plan()
    print("check passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("prepare", "run", "report", "teardown"))
    parser.add_argument("--check", action="store_true", help="self-test: no Docker, no claude")
    parser.add_argument("--dry-run", action="store_true", help="the default with no command")
    parser.add_argument("--digest-wait-min", type=float, default=60, help="run: wait on a digest")
    parser.add_argument("--wall-min", type=float, default=600, help="run: no run starts after it")
    options = parser.parse_args()
    if options.check:
        return check()
    if options.dry_run or options.command is None:
        return dry_run()
    if options.command == "run":
        return run_all(options.digest_wait_min * 60, options.wall_min * 60)
    {"prepare": prepare, "report": report, "teardown": teardown}[options.command]()


if __name__ == "__main__":
    main()
