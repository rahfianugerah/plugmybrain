# What the brain holds, the folder and model it was built from, and how to throw it away.
# The markdown on disk is the memory; the database is an index rebuilt from it.
from __future__ import annotations

import asyncio
import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from uuid import UUID

from core import codegraph, config, retrieve

_META = "CREATE TABLE IF NOT EXISTS pmb_meta (key text PRIMARY KEY, value text NOT NULL)"
# pmb_meta key holding the folder a brain is built from
_BRAIN_KEY = "brain:{}"


@dataclass
class DatasetRow:
    name: str
    documents: int
    created: str


@dataclass
class Status:
    target: Path
    name: str
    markdown: int
    # Distinct contents: a digest stores byte-identical files once
    distinct: int
    skipped: int
    human_notes: int
    generated_notes: int
    ingested: int
    datasets: list[DatasetRow] = field(default_factory=list)
    chunks: int = 0
    database: str = ""
    size: str = ""


@dataclass
class ResetReport:
    scope: str
    documents: int
    generated: list[Path]


async def _connect():
    import asyncpg

    return await asyncpg.connect(**config.db_connect_kwargs())


async def embedding_mismatch(record: bool = False) -> str | None:
    """Why this database must not be read or written with the current model, or None.

    `record` stores the current model on first use; a read never writes.
    """
    import asyncpg

    current = config.embedding_signature()
    connection = await _connect()
    try:
        if record:
            await connection.execute(_META)
        try:
            stored = await connection.fetchval("SELECT value FROM pmb_meta WHERE key = 'embedding'")
        except asyncpg.exceptions.UndefinedTableError:
            stored = None
        if stored is None and record:
            await connection.execute("INSERT INTO pmb_meta VALUES ('embedding', $1)", current)
    finally:
        await connection.close()

    if stored and stored != current:
        return (
            f"this database was embedded with {stored}, and the setting is now {current}. "
            "Vectors from two models, or chunks of two sizes, rank each other wrong without any "
            "error. Switch back, or run /pmb-reset all and then /pmb-digest each brain."
        )
    return None


def _held_elsewhere(holder: str | None, name: str, folder: Path) -> bool:
    """True when `holder` is another folder that still exists and still names the brain `name`."""
    if holder is None or holder == str(folder.resolve()) or not Path(holder).is_dir():
        return False
    try:
        return config.namespace(Path(holder)) == name
    except ValueError:
        # A .pmb or folder name no longer valid names no brain at all
        return False


async def claim(name: str, folder: Path) -> str | None:
    """Record the folder a brain is built from; why not, when another folder already holds it."""
    key, path = _BRAIN_KEY.format(name), str(folder.resolve())
    connection = await _connect()
    try:
        await connection.execute(_META)
        await connection.execute(
            "INSERT INTO pmb_meta VALUES ($1, $2) ON CONFLICT (key) DO NOTHING", key, path
        )
        holder = await connection.fetchval("SELECT value FROM pmb_meta WHERE key = $1", key)
    finally:
        await connection.close()
    if holder == path:
        return None
    rename = f"name this folder's brain in its .pmb, such as `brain {name}-2`."
    # Resetting a live holder would hand its brain to this folder, so only a stale one is offered
    if _held_elsewhere(holder, name, folder):
        return f"the brain {name} is already built from {holder}. Instead, {rename}"
    return (
        f"the brain {name} is already built from {holder}, which is gone or no longer names it. "
        f"Run /pmb-reset on this folder to free the name, or {rename}"
    )


async def remove(name: str, keep: frozenset[str] = frozenset()) -> int:
    """Delete this brain's documents except the ids in `keep`, unlinking only this brain."""
    import cognee

    rows = await retrieve.fetch(
        "SELECT d.id AS data_id, d.dataset_id FROM data d "
        "JOIN datasets ds ON ds.id = d.dataset_id WHERE ds.name = $1",
        name,
    )
    stale = [row for row in rows if str(row["data_id"]) not in keep]
    # cognee's own delete: one row is three stores, and a raw DELETE orphans two of them.
    # uuid.UUID, not asyncpg's own type, which cognee compares against its rows
    for row in stale:
        await cognee.datasets.delete_data(
            dataset_id=UUID(str(row["dataset_id"])),
            data_id=UUID(str(row["data_id"])),
            # A reset keeps nothing, so its brain leaves `brains`; a digest keeps its dataset
            delete_dataset_if_empty=not keep,
        )
    return len(stale)


def _on_disk(target: Path) -> tuple[int, int, int, int, int]:
    """(markdown, distinct contents, skipped, human notes, generated notes), from the files."""
    included, skipped = config.collect_documents(target)
    # ponytail: hashes every markdown file on each status, by the sha256 ingest keys a document
    # by; slow on a very large vault, so store the digest's hashes if that bites
    distinct = len({hashlib.sha256(path.read_bytes()).hexdigest() for path in included})
    human = target / config.HUMAN
    name = config.namespace(target)
    written = sum(
        len(list(directory.rglob("*.md")))
        for sub in config.GENERATED_SUBDIRS
        if (directory := config.generated_path(sub, name)).is_dir()
    )
    return (
        len(included),
        distinct,
        len(skipped),
        len(list(human.rglob("*.md"))) if human.is_dir() else 0,
        written,
    )


async def status(target: Path, scan: bool = True) -> Status:
    """The database, and the folder it came from. `scan=False` skips the disk walk."""
    import asyncpg

    target = target.resolve()
    # Without a scan only the database is shown, so a folder whose name is refused still works
    name = config.namespace(target) if scan else ""
    # A disk walk, so off the event loop
    on_disk = await asyncio.to_thread(_on_disk, target) if scan else (0, 0, 0, 0, 0)
    markdown, distinct, skipped, human, generated = on_disk

    connection = await _connect()
    try:
        try:
            rows = await connection.fetch(
                "SELECT ds.name, count(d.id) AS documents, min(ds.created_at) AS created "
                "FROM datasets ds LEFT JOIN data d ON d.dataset_id = ds.id "
                "GROUP BY ds.name ORDER BY ds.name"
            )
        except asyncpg.exceptions.UndefinedTableError:
            # cognee creates its schema on the first digest: empty, not broken
            rows = []
        database = str(config.db_connect_kwargs()["database"])
        size = await connection.fetchval("SELECT pg_size_pretty(pg_database_size($1))", database)

        # One table per collection, so the chunk total sums every vector table. A name reaches
        # the SQL by interpolation, so one outside the allowlist is never counted
        chunks = 0
        for row in await connection.fetch(
            "SELECT DISTINCT table_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND udt_name = 'vector'"
        ):
            table = row["table_name"]
            if config.IDENTIFIER.match(table):
                chunks += await connection.fetchval(f'SELECT count(*) FROM "{table}"')
    finally:
        await connection.close()
    # The path each document of this brain is labelled with, as `recall` names it
    paths = (await retrieve.members([name])).values() if name else []

    datasets = [
        DatasetRow(r["name"], r["documents"], str(r["created"])[:19] if r["created"] else "")
        for r in rows
    ]
    return Status(
        target=target,
        name=name,
        markdown=markdown,
        distinct=distinct,
        skipped=skipped,
        human_notes=human,
        generated_notes=generated,
        # Notes only: a code card is labelled by its source path, never by a markdown suffix
        ingested=sum(
            PurePosixPath(path).suffix.lower() in config.DOCUMENT_SUFFIXES for path in paths
        ),
        datasets=datasets,
        chunks=chunks,
        database=database,
        size=size or "",
    )


def _folder_lines(status: Status) -> list[str]:
    lines = [
        f"folder:    {status.target}",
        f"memory:    {status.name}",
        "",
        f"markdown in the folder:   {status.markdown}",
        f"  of which memory/:       {status.human_notes} (human-authored, survives a reset)",
        f"  digested:               {status.ingested}",
        f"  generated into graph/:  {status.generated_notes} (rebuilt by digest)",
        f"  skipped as a secret:    {status.skipped}",
    ]
    if gap := _gap(status):
        lines.append(f"  {gap}. Digest this folder.")
    return [*lines, ""]


def _gap(status: Status) -> str:
    """What a digest of the folder would change, or nothing when the counts agree."""
    difference = status.distinct - status.ingested
    if difference > 0:
        return f"{difference} not digested"
    if difference < 0:
        return f"{-difference} digested but gone from the folder"
    return ""


def _child_line(status: Status) -> str:
    gap = _gap(status)
    note = f"  ({gap})" if gap else "  up to date" if status.markdown else ""
    return f"  {status.name:<26} {status.ingested:>4} of {status.markdown:>4} markdown{note}"


def _database_lines(status: Status, highlight: set[str]) -> list[str]:
    lines = [
        f"database:  {status.database} ({status.size}), {status.chunks} chunk(s) embedded",
        f"embedding: {config.embedding_signature()}{'' if config.is_local() else ', not local'}",
    ]
    if not status.datasets:
        return [*lines, "           empty. Nothing has been digested yet."]
    width = max(len(d.name) for d in status.datasets)
    for row in status.datasets:
        here = "  <-" if row.name in highlight else ""
        lines.append(
            f"           {row.name:<{width}}  {row.documents:>4} doc(s)  {row.created}{here}"
        )
    return lines


async def describe(target: Path | None) -> str:
    """What `status` and `pmb list` print: a folder, a root's children, or the database alone."""
    if target is None:
        return "\n".join(_database_lines(await status(config.WORKSPACE, scan=False), set()))

    if config.role_of(target) == "root":
        lines = [f"root:      {target}", ""]
        names = set()
        # A disk walk, so off the event loop
        for path in await asyncio.to_thread(config.children, target):
            try:
                child = await status(path)
            except ValueError as error:
                lines.append(f"  {path.name:<26} refused: {error}")
                continue
            lines.append(_child_line(child))
            names.add(child.name)
        lines.append("")
        return "\n".join(lines + _database_lines(await status(target, scan=False), names))

    folder = await status(target)
    return "\n".join(_folder_lines(folder) + _database_lines(folder, {folder.name}))


async def _release(name: str, folder: Path) -> None:
    """Forget the folder a brain was built from, refused while another folder still names it."""
    key = _BRAIN_KEY.format(name)
    connection = await _connect()
    try:
        await connection.execute(_META)
        holder = await connection.fetchval("SELECT value FROM pmb_meta WHERE key = $1", key)
        # A .pmb naming another folder's brain must not delete that brain and take its name
        if _held_elsewhere(holder, name, folder):
            raise SystemExit(
                f"the brain {name} is built from {holder}, which still names it, so this folder "
                f"cannot reset it. Name this folder's brain in its .pmb instead, such as "
                f"`brain {name}-2`."
            )
        await connection.execute("DELETE FROM pmb_meta WHERE key = $1", key)
    finally:
        await connection.close()


async def reset(target: Path, everything: bool = False) -> ResetReport:
    """Throw away the derived memory and its generated notes. Never the markdown."""
    import cognee

    if everything:
        # Read before the prune drops the table the names live in. Names only, which every cognee
        # schema holds, so this reset also clears a database an older cognee left
        rows = await retrieve.fetch("SELECT name FROM datasets")
        names = [row["name"] for row in rows if config.BRAIN_NAME.match(row["name"])]
        await cognee.prune.prune_data()
        await cognee.prune.prune_system(graph=True, vector=True, metadata=True)
        connection = await _connect()
        try:
            # Nothing is embedded any more: any model, chunk size or folder may come next
            await connection.execute("DROP TABLE IF EXISTS pmb_meta")
        finally:
            await connection.close()
        documents = -1
    else:
        names = [config.namespace(target)]
        # Refuses before anything is deleted when another folder still names this brain
        await _release(names[0], target)
        documents = await remove(names[0])
        # No document owns the code graph, so Cognee's delete above leaves it
        *_, nodes = await codegraph.replace(names[0], {})
        if not documents and not nodes:
            raise SystemExit(
                f"nothing named {names[0]!r} in the database. `status` shows what is there."
            )

    # Each brain's own folders only: other brains and the hand-written graph/README.md stay
    removed = []
    for name in names:
        subdirs = [config.generated_path(sub, name) for sub in config.GENERATED_SUBDIRS]
        for directory in [*subdirs, config.graph_path(name)]:
            if directory.is_dir():
                shutil.rmtree(directory)
                removed.append(directory)

    return ResetReport(
        scope="everything" if everything else names[0], documents=documents, generated=removed
    )
