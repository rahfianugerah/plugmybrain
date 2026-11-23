# What the server runs in the background, and the fallback for ops: digest, list, reset.
# Agents never call this directly; they use the MCP tools behind the /pmb-* commands.
from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from core import config, jobs

# Past this a Graphify step is hung, and a hung step holds the job lock until a restart.
# ponytail: one fixed ceiling for every repository; a setting in config.py if one needs longer
GRAPHIFY_TIMEOUT = 600

_GRAPH_README = (
    "\n\n".join(
        [
            "# Graph",
            "Every brain on this machine generates into here, one folder per brain. A digest "
            "writes it and a reset deletes it, so editing anything below this file is wasted work.",
            "`code/<brain>/` holds the Graphify code map: the hubs, the connections, and the "
            "questions worth asking about a codebase, extracted by tree-sitter with no model.",
            "This README is not generated and is not deleted by a reset. When a generated note is "
            "worth keeping, move it into `memory/` and write down why.",
        ]
    )
    + "\n"
)


def ensure_vault() -> None:
    """The vault's graph/README.md, and graph/code/ in its .gitignore. Never overwrites."""
    readme = config.DOCS / config.GENERATED / "README.md"
    if not readme.exists():
        readme.parent.mkdir(parents=True, exist_ok=True)
        readme.write_text(_GRAPH_README, encoding="utf-8")

    gitignore = config.DOCS / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
    if "graph/code/" not in existing:
        separator = "" if existing.endswith("\n") or not existing else "\n"
        gitignore.write_text(
            f"{existing}{separator}\n# PlugMyBrain, rebuilt by every digest\ngraph/code/\n",
            encoding="utf-8",
        )


def _tail(output: bytes | None) -> str:
    """The last lines a process printed, where its error is, indented under the report line."""
    lines = (output or b"").decode("utf-8", errors="replace").splitlines()
    return "".join(f"\n          {line.strip()}" for line in lines[-5:] if line.strip())


def _graphify(exe: str, *args: str) -> str | None:
    """Run one Graphify step from an argument list, with no shell: None, or why it failed."""
    try:
        done = subprocess.run(
            [exe, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=GRAPHIFY_TIMEOUT,
        )
    except subprocess.TimeoutExpired as expired:
        # run() has already killed it, so the job ends and its lock is released
        killed = f"graphify {args[0]} ran past {GRAPHIFY_TIMEOUT}s and was killed"
        return killed + _tail(expired.output)
    if done.returncode:
        return f"graphify {args[0]} exited {done.returncode}{_tail(done.stdout)}"
    return None


def _why_empty(target: Path) -> str | None:
    """Why Graphify mapped nothing: an unreadable folder, or source it skipped. None: no source."""
    # Graphify's own list, so "source" means what it would have mapped
    from graphify.detect import CODE_EXTENSIONS

    def fail(error: OSError) -> None:
        raise error

    source = None
    try:
        for directory, subdirs, files in os.walk(target, onerror=fail):
            subdirs[:] = [d for d in subdirs if d.lower() not in config.EXCLUDED_DIRS]
            code = (name for name in files if Path(name).suffix.lower() in CODE_EXTENSIONS)
            source = source or next((Path(directory, name) for name in code), None)
    except OSError as error:
        return str(error)
    if source is None:
        return None
    return f"{source.relative_to(target)} is source, and Graphify mapped none of it"


def map_code(target: Path) -> str:
    """Build the Graphify code map, copy its report into the vault, and say what happened."""
    exe = shutil.which("graphify")
    if exe is None:
        return "skipped, graphify is not installed here"

    name = config.namespace(target)
    try:
        out_parent = config.graph_path(name)
        out_parent.mkdir(parents=True, exist_ok=True)

        # --code-only keeps it on local tree-sitter: no key, nothing uploaded
        error = _graphify(exe, "extract", str(target), "--code-only", "--out", str(out_parent))
        if error and "graph is empty" in error:
            # Graphify says so for a folder with no source, one it could not read, and source
            # it skipped; only the first is no source
            why = _why_empty(target)
            if why is None:
                return "none, no source files found"
            error += f"\n          {why}"
        # --no-label keeps community naming off a model, so the map costs nothing
        error = error or _graphify(exe, "cluster-only", str(out_parent), "--no-label", "--no-viz")
        if error:
            return f"failed, {error}"

        report = config.graph_path(name, "graphify-out", "GRAPH_REPORT.md")
        if not report.is_file():
            return f"failed, graphify wrote no {report.name}"

        destination = config.generated_path("code", name, "GRAPH_REPORT.md")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(report, destination)
    except OSError as problem:
        # A graph/ or vault folder this user cannot write is a failed map, not a failed digest
        return f"failed, {problem}"
    return str(destination)


async def digest(target: Path) -> None:
    """Digest one folder, or every child of a root."""
    config.configure()
    ensure_vault()

    if config.role_of(target) == "root":
        folders = config.children(target)
        if not folders:
            raise SystemExit(f"no child folder under {target} holds any markdown.")
        print(f"root:     {target}")
        print(f"children: {', '.join(path.name for path in folders)}\n")
        await _each(folders, digest_one)
        return

    await digest_one(target)


async def _each(folders: list[Path], step: Callable[[Path], Awaitable[None]]) -> None:
    """Run `step` on every folder. A refused one is reported, the rest still run, and then the
    command exits non-zero, so one child whose name is not a brain name never stops a root."""
    refused = []
    for folder in folders:
        try:
            await step(folder)
        except (SystemExit, ValueError) as error:
            print(f"refused:  {folder.name}: {error}")
            refused.append(folder.name)
        print()
    if refused:
        raise SystemExit(f"refused {len(refused)} of {len(folders)}: {', '.join(refused)}")


async def digest_one(target: Path) -> None:
    from core import ingest

    name = config.namespace(target)
    report = await ingest.ingest(target, dataset=name)

    print(f"folder:   {target}")
    print(f"memory:   {name}")
    print(f"markdown: {report.ingested} file(s) digested")
    print(f"removed:  {report.removed} file(s) edited or deleted since the last digest")
    print(f"skipped:  {len(report.skipped)} file(s) by the exclusion list")
    for path in report.skipped[:10]:
        print(f"          {path}")
    if len(report.skipped) > 10:
        print(f"          ... and {len(report.skipped) - 10} more")
    for dup in report.duplicates:
        print(f"duplicate: {dup}, digested once")
    for created in report.indexes_created:
        print(f"indexed:  {created}")
    for small in report.indexes_skipped:
        print(f"exact:    {small}")
    for due in report.indexes_rebuild_due:
        print(f"REBUILD:  {due}. Drop the index and digest again to resize it")
    for refused in report.indexes_refused:
        print(f"REFUSED:  {refused} did not match the identifier allowlist and was left unindexed")
    print(f"code map: {map_code(target)}")


async def reset(target: Path, everything: bool) -> None:
    from core import manage

    config.configure()
    folders = (
        config.children(target) if config.role_of(target) == "root" and not everything else [target]
    )

    async def reset_one(folder: Path) -> None:
        report = await manage.reset(folder, everything=everything)
        count = "all" if report.documents < 0 else str(report.documents)
        print(f"deleted:  {count} document(s) from the memory ({report.scope})")
        for path in report.generated:
            print(f"deleted:  {path}")

    await _each(folders, reset_one)
    print("Every markdown file is untouched. Digest the folder to build it again.")


def main(argv: list[str] | None = None) -> int:
    # First, as in the server: the job log is masked as it is written, start-up failures included
    sys.stdout, sys.stderr = jobs.Masked(sys.stdout), jobs.Masked(sys.stderr)
    parser = argparse.ArgumentParser(
        prog="pmb",
        description="PlugMyBrain internals. Agents use the MCP tools behind the /pmb-* commands.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("digest", "turn a folder's markdown into memory, plus a code map"),
        ("list", "what the memory holds, and what it was built from"),
        ("reset", "throw away the derived memory, never the markdown"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("target", type=Path, nargs="?", default=Path.cwd())
        if name == "reset":
            command.add_argument("--all", action="store_true", dest="everything")
            command.add_argument("--yes", action="store_true", help="skip the confirmation")

    args = parser.parse_args(argv)
    target = args.target.resolve()
    if not target.is_dir():
        raise SystemExit(f"not a directory: {target}")

    if args.command == "digest":
        asyncio.run(digest(target))
    elif args.command == "list":
        from core import manage

        config.configure()
        print(asyncio.run(manage.describe(target)))
    else:
        # The one destructive command, so it asks unless told not to
        if (
            not args.yes
            and input(f"Delete the memory for {target.name}? Type yes: ").strip() != "yes"
        ):
            print("Nothing was deleted.")
            return 1
        asyncio.run(reset(target, args.everything))
    return 0


if __name__ == "__main__":
    sys.exit(main())
