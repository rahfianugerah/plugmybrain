# Ingestion of the notes and the code cards: add, chunk, embed, drop what left the folder, then
# the index cognee does not create.
from __future__ import annotations

import hashlib
import io
import math
import re
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_OID, uuid5

from core import config

HNSW_M = 16
HNSW_EF_CONSTRUCTION = 64
HNSW_EF_SEARCH = 64

# pgvector's sizing guidance: lists = rows / 1000
IVFFLAT_ROWS_PER_LIST = 1000

_LISTS = re.compile(r"lists\s*=\s*'?(\d+)'?")


@dataclass
class IngestReport:
    dataset: str
    ingested: int = 0
    cards: int = 0
    # Notes and cards of this brain whose file was edited or deleted since the last digest
    removed: int = 0
    indexes_created: list[str] = field(default_factory=list)
    indexes_skipped: list[str] = field(default_factory=list)
    indexes_rebuild_due: list[str] = field(default_factory=list)
    indexes_refused: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)


def choose_index(rows: int, kind: str = config.INDEX_KIND) -> str:
    """exact, ivfflat or hnsw. Below the threshold an IVFFlat index is a scan with overhead."""
    if kind != "auto":
        return kind
    return "exact" if rows < config.FLAT_THRESHOLD else "ivfflat"


async def ensure_vector_index() -> IngestReport:
    """Give every pgvector column the index its row count deserves, and say which and why.

    Runs after every ingest: cognee makes a table per collection with no index, and IVFFlat
    trained on an empty table has near-useless recall.
    """
    import asyncpg

    report = IngestReport(dataset="")
    connection = await asyncpg.connect(**config.db_connect_kwargs())
    try:
        columns = await connection.fetch(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND udt_name = 'vector'"
        )
        existing = {
            row["tablename"]: row["indexdef"]
            for row in await connection.fetch(
                "SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = 'public' "
                "AND (indexdef ILIKE '%USING hnsw%' OR indexdef ILIKE '%USING ivfflat%')"
            )
        }
        built: set[str] = set()

        for row in columns:
            table, column = row["table_name"], row["column_name"]
            if not (config.IDENTIFIER.match(table) and config.IDENTIFIER.match(column)):
                report.indexes_refused.append(f"{table}.{column}")
                continue

            count = await connection.fetchval(f'SELECT count(*) FROM "{table}"')

            if table in existing:
                match = _LISTS.search(existing[table])
                # Reported, not rebuilt: dropping an index on a live database unasked is not ours
                if match and count > int(match.group(1)) * IVFFLAT_ROWS_PER_LIST * 10:
                    report.indexes_rebuild_due.append(
                        f"{table} has {count} rows against lists={match.group(1)}"
                    )
                continue

            kind = choose_index(count)
            if kind == "exact":
                report.indexes_skipped.append(f"{table} ({count} rows, exact search is faster)")
                continue

            # cosine, not the l2 default: cognee searches by cosine and ignores an l2 index
            if kind == "ivfflat":
                lists = max(1, count // IVFFLAT_ROWS_PER_LIST)
                index = f"{table}_{column}_ivfflat"
                await connection.execute(
                    f'CREATE INDEX IF NOT EXISTS "{index}" ON "{table}" '
                    f'USING ivfflat ("{column}" vector_cosine_ops) WITH (lists = {lists})'
                )
                report.indexes_created.append(f"{index} (lists={lists}, {count} rows)")
            else:
                index = f"{table}_{column}_hnsw"
                await connection.execute(
                    f'CREATE INDEX IF NOT EXISTS "{index}" ON "{table}" '
                    f'USING hnsw ("{column}" vector_cosine_ops) '
                    f"WITH (m = {HNSW_M}, ef_construction = {HNSW_EF_CONSTRUCTION})"
                )
                report.indexes_created.append(f"{index} ({count} rows)")
            built.add(kind)

        # cognee opens its own connections, so search depth is set on the database
        database = str(config.db_connect_kwargs()["database"])
        if not config.IDENTIFIER.match(database):
            report.indexes_refused.append(f"database {database}: search depth not set")
        elif "ivfflat" in built:
            lists = max(
                1,
                max(int(m.group(1)) for e in report.indexes_created if (m := _LISTS.search(e))),
            )
            probes = max(1, round(math.sqrt(lists)))
            await connection.execute(f'ALTER DATABASE "{database}" SET ivfflat.probes = {probes}')
            # The brain filter runs after the index scan; iterating keeps a small brain whole
            await connection.execute(
                f'ALTER DATABASE "{database}" SET ivfflat.iterative_scan = relaxed_order'
            )
        elif "hnsw" in built:
            await connection.execute(
                f'ALTER DATABASE "{database}" SET hnsw.ef_search = {HNSW_EF_SEARCH}'
            )
            await connection.execute(
                f'ALTER DATABASE "{database}" SET hnsw.iterative_scan = strict_order'
            )
    finally:
        await connection.close()
    return report


async def _pipeline():
    """cognee's default pipeline minus extract_graph_and_summarize, the one chat-model step.

    That step was the whole bill. Dropping it keeps chunking and embedding, which is all
    retrieval needs, and gives up the entity graph.
    """
    from cognee.modules.chunking.TextChunker import TextChunker
    from cognee.modules.pipelines.tasks.task import Task
    from cognee.tasks.documents import classify_documents, extract_chunks_from_documents
    from cognee.tasks.storage import add_data_points

    return [
        Task(classify_documents),
        Task(
            extract_chunks_from_documents,
            max_chunk_size=config.chunk_size(),
            chunker=TextChunker,
        ),
        Task(add_data_points, task_config={"batch_size": 2000}),
    ]


def _items(
    documents: list[Path], cards: dict[str, str], target: Path, dataset: str
) -> tuple[list, list[str]]:
    """One cognee DataItem per distinct content, and a line for each file that repeats one."""
    from cognee.tasks.ingestion.data_item import DataItem

    notes = ((p.relative_to(target).as_posix(), p.read_bytes()) for p in documents)
    code = ((label, text.encode()) for label, text in cards.items())

    # One row per brain and content, never cognee's shared one: an identical file in two brains
    # then keeps its own path, NodeSet tag and delete. Identical bytes in one brain are one row
    items: list[DataItem] = []
    duplicates: list[str] = []
    seen: dict[str, str] = {}
    for relative, content in chain(notes, code):
        digest = hashlib.sha256(content).hexdigest()
        if digest in seen:
            duplicates.append(f"{relative} is identical to {seen[digest]}")
            continue
        seen[digest] = relative
        data_id = uuid5(NAMESPACE_OID, f"{dataset}:{digest}")
        # The bytes, in cognee's upload shape: a str it reads by its look, as a URL to fetch, a
        # file inside its allowed roots, or else as text, which made a path the note's text
        upload = SimpleNamespace(file=io.BytesIO(content), filename=f"{digest}.txt")
        items.append(DataItem(data=upload, label=relative, data_id=data_id))
    return items, duplicates


async def claim(target: Path, dataset: str) -> None:
    """Refuse a digest that would mix the memory up: another model, or another folder's brain."""
    from core import manage

    problem = await manage.embedding_mismatch(record=True) or await manage.claim(dataset, target)
    if problem:
        raise SystemExit(problem)


async def ingest(
    target: Path, dataset: str, documents: list[Path], cards: dict[str, str]
) -> IngestReport:
    """Store the notes and code cards of `target` in `dataset`, drop what left it, then index.

    `claim` runs first. A card's label is its source path, which never ends like a note's.
    """
    import cognee
    from cognee.modules.pipelines import run_pipeline

    from core import manage

    items, duplicates = _items(documents, cards, target, dataset)
    # Each card opens with its own path, so no card repeats another
    report = IngestReport(
        dataset=dataset, ingested=len(items) - len(cards), cards=len(cards), duplicates=duplicates
    )

    # The NodeSet tag reaches every chunk, so a recall filters by brain inside the query
    await cognee.add(items, dataset_name=dataset, node_set=[dataset])

    # run_pipeline, not cognify: cognify hardcodes the chat-model step. Drained to the end
    async for _ in run_pipeline(
        tasks=await _pipeline(),
        datasets=[dataset],
        pipeline_name="pmb_pipeline",
        incremental_loading=True,
    ):
        pass

    # Only once the current files are in: an edited file's old row and a deleted file's row
    report.removed = await manage.remove(
        dataset, keep=frozenset(str(item.data_id) for item in items)
    )

    indexes = await ensure_vector_index()
    report.indexes_created = indexes.indexes_created
    report.indexes_skipped = indexes.indexes_skipped
    report.indexes_rebuild_due = indexes.indexes_rebuild_due
    report.indexes_refused = indexes.indexes_refused
    return report
