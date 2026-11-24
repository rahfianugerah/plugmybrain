# The MCP server, and the whole of PlugMyBrain as an agent sees it: six tools, plus /health.
# Reads answer from Postgres and the code map; writes touch the index and the vault only.
from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import os
import shutil
import sys
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, InputRequiredResult, ToolAnnotations
from pydantic import AfterValidator, Field, ValidationError
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from core import config, jobs, manage, retrieve
from core.jobs import Masked, mask

INSTRUCTIONS = "\n\n".join(
    [
        "PlugMyBrain is the memory for the folders on this machine.",
        "Call `recall` before answering anything about a project's rules, decisions, "
        "architecture or history, and `code_map` before searching a codebase for where "
        "something lives. A brain is the folder's name lowercased, or the name in its .pmb; "
        "`brains` lists them.",
        "The memory is markdown on disk. To remember something, write a note into the folder's "
        "`memory/` with your own file tools, then call `digest` on that folder. Nothing here "
        "writes into a project.",
    ]
)

# Under Codex's 60 second default tool timeout
WAIT = 45

# A call to six small tools never needs more; the SDK's own default is 4 MiB
MAX_BODY = 64 * 1024

MAX_BRAINS = 10

# The container binds 0.0.0.0, and the SDK checks Host and Origin by itself only on a loopback
# bind. Without this a web page reaches /mcp by rebinding its own name to 127.0.0.1
LOOPBACK = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"],
    allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
)

READ_ONLY = ToolAnnotations(read_only_hint=True)

_audit = logging.getLogger("plugmybrain.audit")


def _brains(value: str) -> str:
    """One brain name or several, comma-separated, normalised and checked one by one."""
    names = [name.strip().lower() for name in value.split(",") if name.strip()]
    if not 1 <= len(names) <= MAX_BRAINS or not all(map(config.BRAIN_NAME.fullmatch, names)):
        raise ValueError(
            f"`brain` is 1 to {MAX_BRAINS} brain names, comma-separated: each the folder's name "
            "lowercased, or the name in its .pmb"
        )
    return ",".join(names)


def _brain(value: str) -> str:
    """Exactly one brain name, normalised and checked."""
    name = value.strip().lower()
    if not config.BRAIN_NAME.fullmatch(name):
        raise ValueError(
            "`brain` is one brain name, such as plugmybrain: the folder's name lowercased, or the "
            "name in its .pmb"
        )
    return name


# Module level, not inside build(): the SDK resolves these annotations from this module
Text = Annotated[str, Field(max_length=2000)]
# Ten names of up to 64 characters, a comma and a space between each
Brains = Annotated[str, Field(max_length=MAX_BRAINS * 66), AfterValidator(_brains)]
Brain = Annotated[str, Field(max_length=64), AfterValidator(_brain)]
TopK = Annotated[int, Field(ge=1, le=10)]
Folder = Annotated[str, Field(max_length=1024)]
Confirm = Annotated[str, Field(max_length=64)]
Seconds = Annotated[int, Field(ge=0, le=600)]


def _masked(tool):
    """Mask secrets in a tool's reply, and in the error it raises, before either leaves."""

    @functools.wraps(tool)
    async def wrapper(*args, **kwargs):
        try:
            return mask(await tool(*args, **kwargs))
        except Exception as error:
            # ToolError, or the SDK sends only its generic message. from None: no traceback or
            # cause carries the unmasked original
            raise ToolError(mask(str(error))) from None

    return wrapper


def _client(ctx: Context) -> str:
    """The MCP client's own name, from its initialize request."""
    try:
        return ctx.session.client_params.client_info.name[:64]
    except (AttributeError, ValueError):
        return "unknown"


def _record(ctx: Context, tool: str, brain: str, outcome: str) -> None:
    """One stdout line per digest or reset. Never a query, content or secret."""
    line = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "tool": tool,
        "brain": brain,
        "outcome": outcome,
        "client": _client(ctx),
    }
    _audit.info(json.dumps(line))


@contextlib.contextmanager
def _audited(ctx: Context, tool: str):
    """One audit line per digest or reset, however the call ends: cancelled and error too."""
    line = {"brain": "", "outcome": "error"}
    try:
        yield line
    except asyncio.CancelledError:
        # A BaseException, so _masked never sees it; a started job runs on to its end
        line["outcome"] = "cancelled"
        raise
    finally:
        _record(ctx, tool, line["brain"], line["outcome"])


class AuditedServer(MCPServer):
    """An MCPServer that also logs a digest or reset refused before its body runs."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context | None = None
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as error:
            # mcp 2.2.0 Tool.run raises a bad argument from its ValidationError; an error inside
            # the body comes from _masked's ToolError, which _audited has already logged
            if name in ("digest", "reset") and isinstance(error.__cause__, ValidationError):
                _record(context, name, "", "refused")
            raise


async def _run(action: str, target, wait_seconds: int, *flags: str) -> tuple[str, str]:
    """Start a job, or keep waiting on the same one: (outcome, reply)."""
    job = jobs.current()
    same = job is not None and (job.action, job.target, job.flags) == (action, str(target), flags)
    if job and job.running and not same:
        return (
            "busy",
            f"Busy: {job.action} of {job.target} is running. Wait for it, then try again.",
        )
    if not (same and (job.running or not job.reported)):
        try:
            job = await jobs.start(action, target, *flags)
        except jobs.Busy as error:
            # Another call started its job between the check above and this start
            return "busy", f"Busy: {error}. Wait for it, then try again."

    if not await jobs.wait(job, wait_seconds):
        return "running", (
            f"{action} of {target} is still running after {job.elapsed}s. Call `{action}` "
            f"again with the same folder to keep waiting.\n\n{jobs.output(2000)}"
        )
    job.reported = True
    return job.outcome, f"{action} of {target} {job.outcome} in {job.elapsed}s.\n\n{jobs.output()}"


def _name(target: Path) -> str:
    """What a digest or reset of `target` is confirmed and logged as: its brain name, or for a
    root, which is no brain, `root:` and its folder name, which no brain name can equal."""
    if config.role_of(target) != "root":
        return config.namespace(target)
    return f"root:{config.host_folder(target).name.lower()}"


def _child_brains(root: Path) -> str:
    """The brains a root reset goes through; a child the job refuses by name is left out."""
    names = []
    for child in config.children(root):
        with contextlib.suppress(ValueError):
            names.append(config.namespace(child))
    # A child whose .pmb repeats another child's brain is that brain again, named once
    return ", ".join(dict.fromkeys(names)) or "none"


def _job_line() -> str:
    job = jobs.current()
    if job is None:
        return "job:       none since the server started"
    return f"job:       {job.action} of {job.target}, {job.outcome}, {job.elapsed}s"


def build() -> MCPServer:
    """The six tools and the healthcheck route, with every argument bounded."""
    server = AuditedServer(name="plugmybrain", instructions=INSTRUCTIONS)

    @server.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> PlainTextResponse:
        # Fixed, and touches nothing downstream: it says the process answers, no more
        return PlainTextResponse("ok")

    @server.tool(
        description=(
            "Search a folder's memory and return the passages, each with the file it came "
            "from. `brain` is the folder's name lowercased, or the name in its .pmb, or several "
            "separated by commas when a question spans projects: the standards brain plus the "
            "service it asks about."
        ),
        annotations=READ_ONLY,
    )
    @_masked
    async def recall(query: Text, brain: Brains, top_k: TopK = 5) -> str:
        try:
            results = await retrieve.search(query, brain=brain, top_k=top_k)
        except ValueError as error:
            return str(error)
        if not results:
            return (
                f"Nothing in {brain} matches that. Say so rather than answering from general "
                "knowledge; an unsourced answer that looks sourced is worse than an empty one."
            )
        return retrieve.render(results)

    @server.tool(
        description=(
            "List every brain on this machine and how many documents each holds. Use it to "
            "find the right name for `recall`, or when the user switches brain mid-session."
        ),
        annotations=READ_ONLY,
    )
    @_masked
    async def brains() -> str:
        found = await retrieve.brains()
        if not found:
            return "No brain has been digested yet. Run /pmb-digest in a folder first."
        width = max(len(name) for name, _ in found)
        return "\n".join(f"{name:<{width}}  {count} document(s)" for name, count in found)

    @server.tool(
        description=(
            "Show what a folder holds against what was digested, every memory in the database, "
            "the embedding model, and the running job. `folder` is its path on this machine; "
            "leave it empty for the database alone."
        ),
        annotations=READ_ONLY,
    )
    @_masked
    async def status(folder: Folder = "") -> str:
        try:
            target = config.resolve_folder(folder) if folder.strip() else None
            # Inside the try: a folder whose name is not a brain name is refused, not raised
            described = await manage.describe(target)
        except ValueError as error:
            return str(error)
        return f"{described}\n{_job_line()}"

    @server.tool(
        description=(
            "Digest a folder: chunk and embed its markdown into its brain, the folder's name "
            "lowercased or the name in its .pmb, and map its source code with Graphify. A root "
            "folder digests every child, past any child it refuses: brains named by their folder "
            "first, then other children named by their folder, then children named by their "
            ".pmb. Runs in the background and returns the report once it ends; if it is still "
            "running after `wait_seconds`, call again with the same folder to keep waiting."
        ),
        annotations=ToolAnnotations(read_only_hint=False),
    )
    @_masked
    async def digest(folder: Folder, ctx: Context, wait_seconds: Seconds = WAIT) -> str:
        with _audited(ctx, "digest") as audit:
            try:
                target = config.resolve_folder(folder)
                audit["brain"] = _name(target)
            except ValueError as error:
                audit["outcome"] = "refused"
                return str(error)
            audit["outcome"], reply = await _run("digest", target, wait_seconds)
            return reply

    @server.tool(
        description=(
            "Delete a folder's memory from the database and its generated notes. Markdown is "
            "never touched, so a digest rebuilds it. Ask the user first, then pass `confirm` "
            "as the brain name, as the `root:` value its first reply names for a root folder, "
            "or as `everything` with everything=true to empty the database."
        ),
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    @_masked
    async def reset(
        ctx: Context, folder: Folder = "", confirm: Confirm = "", everything: bool = False
    ) -> str:
        with _audited(ctx, "reset") as audit:
            try:
                target = (
                    config.WORKSPACE
                    if everything and not folder.strip()
                    else config.resolve_folder(folder)
                )
                audit["brain"] = "everything" if everything else _name(target)
            except ValueError as error:
                audit["outcome"] = "refused"
                return str(error)
            expected = audit["brain"]
            if confirm.strip().lower() != expected:
                scope = ""
                if expected.startswith("root:"):
                    # A disk walk, so off the event loop
                    children = await asyncio.to_thread(_child_brains, target)
                    scope = f" This root resets each child brain: {children}."
                # Only after the walk, so an error in it is logged as one
                audit["outcome"] = "not confirmed"
                return (
                    f"Nothing was reset.{scope} Ask the user, then call again with "
                    f"confirm={expected!r}."
                )
            flags = ("--yes", "--all") if everything else ("--yes",)
            audit["outcome"], reply = await _run("reset", target, WAIT, *flags)
            return reply

    @server.tool(
        description=(
            "Ask a folder's code map, which Graphify built from the source with no model. "
            "With a question, the code that answers it and how it connects; without one, the "
            "most connected parts of the codebase. `brain` is the folder's name lowercased, or "
            "the name in its .pmb."
        ),
        annotations=READ_ONLY,
    )
    @_masked
    async def code_map(brain: Brain, question: Text = "") -> str:
        graph = config.graph_path(brain, "graphify-out", "graph.json")
        if not graph.is_file():
            return (
                f"No code map for {brain}. Digest it first; a folder with no source code has none."
            )
        exe = shutil.which("graphify")
        if exe is None:
            return "Graphify is not installed where this server runs."
        args = ["query", question, "--budget", "2000"] if question.strip() else ["god-nodes"]
        process = await asyncio.create_subprocess_exec(
            exe,
            *args,
            "--graph",
            str(graph),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(process.communicate(), timeout=WAIT)
        except TimeoutError:
            process.kill()
            await process.wait()
            return f"Graphify did not answer within {WAIT} seconds."
        reply = out.decode("utf-8", errors="replace").strip() or "Graphify found nothing for that."
        # Graphify's --budget is a target it may pass, so the reply budget of recall holds here
        limit = retrieve.REPLY_TOKENS * retrieve.CHARS_PER_TOKEN
        if len(reply) > limit:
            cut = f"\n\nCut at {retrieve.REPLY_TOKENS:,} tokens. Ask a narrower question for more."
            reply = reply[: limit - len(cut)] + cut
        return reply

    return server


async def _forget_searches() -> None:
    """Delete the search history Cognee kept before NFR-SEC-24 switched it off."""
    import asyncpg

    connection = await asyncpg.connect(**config.db_connect_kwargs())
    try:
        for statement in ("DELETE FROM results", "DELETE FROM queries"):
            # Absent until cognee first creates its schema: then there is nothing to forget
            with contextlib.suppress(asyncpg.exceptions.UndefinedTableError):
                await connection.execute(statement)
    finally:
        await connection.close()


def main() -> None:
    """Serve /mcp to loopback callers only, with Cognee loaded before the first call."""
    # First, so not even a start-up failure prints a secret into the container log
    sys.stdout, sys.stderr = Masked(sys.stdout), Masked(sys.stderr)
    # Before cognee is imported anywhere: it reads its settings at import
    config.configure()
    _audit.addHandler(logging.StreamHandler(sys.stdout))
    _audit.setLevel(logging.INFO)
    _audit.propagate = False
    # Before the server accepts a call, so no query kept before the switch outlives a restart
    asyncio.run(_forget_searches())
    # Here rather than in the first recall, which otherwise waits seconds for it
    import cognee  # noqa: F401
    from cognee.infrastructure.databases.cache.config import get_cache_config

    # Fail closed: a .env read past configure() must not switch NFR-SEC-24 back on.
    # log_query and log_result are re-exported as functions, so by module path
    history = any(
        import_module(f"cognee.modules.search.operations.{name}")._LOG_ENABLED
        for name in ("log_query", "log_result")
    )
    cache = get_cache_config()
    if history or cache.caching or cache.auto_feedback:
        raise SystemExit(
            "COGNEE_LOG_SEARCH_HISTORY, CACHING or AUTO_FEEDBACK is on after cognee loaded, and "
            "NFR-SEC-24 needs all three off. Remove it from every .env this process can see."
        )

    build().run(
        transport="streamable-http",
        host=os.getenv("PMB_HOST", "0.0.0.0"),
        port=int(os.getenv("PMB_PORT", "8000")),
        streamable_http_path="/mcp",
        max_request_body_size=MAX_BODY,
        transport_security=LOOPBACK,
    )


if __name__ == "__main__":
    main()
