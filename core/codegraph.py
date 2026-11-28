# The code graph: each brain's Graphify map in Cognee's Postgres graph store, so `code_map`
# answers from the memory with no Graphify process (FR-CODE-14), from what a card may hold.
from __future__ import annotations

import json
import re
from collections import defaultdict

from core import config
from core.codecards import Node

# Fixed for every query (NFR-SEC-27): the matches a question picks, and the rows of the one hop
# out from each, the query's whole depth
SEEDS = 6
HOPS = 50
# NFR-PERF-03's 5 seconds, per query; past it asyncpg cancels the query on the server
TIMEOUT = 5
# Connections named per match and relation; past it a hub's list is counted, not named
SHOWN = 10

_WORD = re.compile(r"\w+")
# Filler, and the verbs that ask about a connection rather than name code
_STOP = frozenset(
    {"about", "all", "and", "any", "are", "can", "code", "does", "for", "from", "has", "have"}
    | {"how", "into", "its", "not", "one", "that", "the", "this", "what", "when", "where"}
    | {"which", "who", "why", "with", "call", "calls", "called", "use", "uses", "used"}
)
# How a connection reads from the match's side: (as its source, as its target)
_READS = {
    "calls": ("calls", "called by"),
    "imports": ("imports", "imported by"),
    "defines": ("defines", "defined in"),
}


def _type(brain: str) -> str:
    """The graph_node type of a brain's code: Cognee indexes it, so a query names its brain."""
    return f"code:{brain}"


def _mine(node_id: str, brain: str) -> bool:
    """True when a node's id names `brain`; a brain name holds no ':'. No brain, never mine."""
    return node_id.startswith(f"code:{brain}:")


def _label(node: Node) -> str | None:
    """What a node is called: a file by its path, anything else by its name."""
    return node.file if node.is_file else node.name


async def replace(brain: str, nodes: dict[str, Node]) -> tuple[int, int, int]:
    """Replace the brain's code graph, in one transaction, with `nodes` from the code cards'
    filter and the edges between them; no nodes deletes it. (nodes, edges, nodes deleted)."""
    import asyncpg

    kept = {nid: node for nid, node in nodes.items() if _label(node)}
    # The brain in every id, and never Graphify's own id, which may hold a path
    ids = {nid: f"code:{brain}:{n}" for n, nid in enumerate(kept)}
    files = {node.file: ids[nid] for nid, node in kept.items() if node.is_file}
    rows = [(ids[nid], _label(node), json.dumps(_fields(node))) for nid, node in kept.items()]
    edges = {
        (ids[nid], ids[other], relation)
        for nid, node in kept.items()
        for relation, others in (("calls", node.calls), ("imports", node.imports))
        for other in others
        if other in ids
    }
    edges |= {
        (files[node.file], ids[nid], "defines")
        for nid, node in kept.items()
        if not node.is_file and node.file in files
    }
    connection = await asyncpg.connect(**config.db_connect_kwargs())
    try:
        async with connection.transaction():
            # graph_edge cascades, so the old edges go with their nodes. Status: `DELETE <n>`
            done = await connection.execute("DELETE FROM graph_node WHERE type = $1", _type(brain))
            if rows:
                await connection.execute(
                    "INSERT INTO graph_node (id, name, type, properties) "
                    "SELECT id, name, $1, fields::jsonb "
                    "FROM unnest($2::text[], $3::text[], $4::text[]) AS n(id, name, fields)",
                    _type(brain),
                    *map(list, zip(*rows, strict=True)),
                )
            if edges:
                await connection.execute(
                    "INSERT INTO graph_edge (source_id, target_id, relationship_name) "
                    "SELECT * FROM unnest($1::text[], $2::text[], $3::text[])",
                    *map(list, zip(*edges, strict=True)),
                )
        # Fresh counts for the planner: stale ones, right after a large load, plan the one hop
        # as a scan of every edge per node, which took minutes on 10,000 nodes
        await connection.execute("ANALYZE graph_node, graph_edge")
    except asyncpg.exceptions.UndefinedTableError:
        # Cognee creates its graph tables at the first digest, so a reset before one deletes
        # nothing. A load comes after Cognee's pipeline, so it never lands here
        if rows:
            raise
        return 0, 0, 0
    finally:
        await connection.close()
    return len(rows), len(edges), int(done.split()[-1])


def _fields(node: Node) -> dict:
    """What a node holds past its name: the NFR-SEC-06 fields, and nothing Graphify wrote."""
    return {"file": node.file, "kind": "file" if node.is_file else node.kind, "line": node.line}


# Matches by the question's words: code before tests unless the question asks for tests, then
# the most words, exact names, and the most connected. strpos and =, so a word is compared as
# text and never compiled as a pattern
_MATCH = """
SELECT id, name, file, kind, line FROM (
    SELECT n.id, n.name, n.properties->>'file' AS file, n.properties->>'kind' AS kind,
           (n.properties->>'line')::int AS line, m.words, m.exact,
           NOT $4 AND (starts_with(n.properties->>'file', 'test')
                       OR strpos(n.properties->>'file', '/test') > 0) AS test
    FROM graph_node n CROSS JOIN LATERAL (
        SELECT count(*) FILTER (WHERE strpos(lower(n.name), t) > 0) AS words,
               count(*) FILTER (WHERE btrim(lower(n.name), '_()') = t) AS exact
        FROM unnest($2::text[]) AS t
    ) m
    WHERE n.type = $1 AND m.words > 0
) hit
ORDER BY test, words DESC, exact DESC,
    (SELECT count(*) FROM graph_edge e WHERE hit.id IN (e.source_id, e.target_id)) DESC,
    length(name), id
LIMIT $3
"""

# The most connected code that is not a file, as Graphify's god nodes
_HUBS = """
SELECT n.id, n.name, n.properties->>'file' AS file, n.properties->>'kind' AS kind,
       (n.properties->>'line')::int AS line, count(*) AS score
FROM graph_node n JOIN graph_edge e ON n.id IN (e.source_id, e.target_id)
WHERE n.type = $1 AND n.properties->>'kind' <> 'file'
GROUP BY n.id ORDER BY score DESC, n.id LIMIT $2
"""

# One hop out from each match, both ends in the brain, so no hub crowds the others out
_HOP = """
SELECT seed.id AS seed, hop.* FROM unnest($2::text[]) AS seed(id) CROSS JOIN LATERAL (
    SELECT e.source_id, e.target_id, e.relationship_name AS relation,
           s.name AS source, s.properties->>'file' AS source_file,
           (s.properties->>'line')::int AS source_line,
           t.name AS target, t.properties->>'file' AS target_file,
           (t.properties->>'line')::int AS target_line
    FROM graph_edge e
    JOIN graph_node s ON s.id = e.source_id
    JOIN graph_node t ON t.id = e.target_id
    WHERE seed.id IN (e.source_id, e.target_id) AND s.type = $1 AND t.type = $1
    ORDER BY e.relationship_name, s.name, t.name LIMIT $3
) hop
"""


def _terms(question: str) -> list[str]:
    """The question's words worth matching, lowercased; all of them when every one is filler."""
    words = [w for w in dict.fromkeys(_WORD.findall(question.lower())) if len(w) > 2]
    return ([w for w in words if w not in _STOP] or words)[:10]


async def ask(brain: str, question: str) -> str:
    """The code best matching the question in the brain's graph, each match with its connections
    one hop out; with no question, the most connected code. Names, paths and lines only."""
    import asyncpg

    words = _terms(question)
    connection = await asyncpg.connect(**config.db_connect_kwargs(), command_timeout=TIMEOUT)
    try:
        if not question.strip():
            seeds = await connection.fetch(_HUBS, _type(brain), SEEDS)
        elif words:
            tests = bool({"test", "tests"} & set(words))
            seeds = await connection.fetch(_MATCH, _type(brain), words, SEEDS, tests)
        else:
            seeds = []
        # Checked again by id, as recall checks each chunk's document
        seeds = [row for row in seeds if _mine(row["id"], brain)]
        ids = [row["id"] for row in seeds]
        hops = await connection.fetch(_HOP, _type(brain), ids, HOPS) if ids else []
        held = seeds or await connection.fetchval(
            "SELECT EXISTS (SELECT 1 FROM graph_node WHERE type = $1)", _type(brain)
        )
    except asyncpg.exceptions.UndefinedTableError:
        # Cognee creates its graph tables at the first digest
        held = False
    except TimeoutError:
        return f"The code graph did not answer within {TIMEOUT} seconds."
    finally:
        await connection.close()
    if not held:
        return f"No code map for {brain}. Digest it first; a folder with no source code has none."
    if not seeds:
        return (
            f"Nothing in the code map of {brain} matches that. Ask with the name of a function, "
            "class or file, or with no question for the most connected code."
        )
    hops = [h for h in hops if _mine(h["source_id"], brain) and _mine(h["target_id"], brain)]
    head = "matches for the question" if question.strip() else "most connected code"
    blocks = [_block(seed, [h for h in hops if h["seed"] == seed["id"]]) for seed in seeds]
    return f"Code map of {brain}, {head}, each with what it connects to:\n\n" + "\n\n".join(blocks)


def _ref(name: str, file: str | None, line: int | None, here: str | None) -> str:
    """A node as a reply names it: a file by its path, code in another file by both."""
    if name == file:
        return name
    where = f" L{line}" if line else ""
    return f"{name}{where}" if file in (here, None) else f"{file} {name}{where}"


def _block(seed, hops: list) -> str:
    """One match and its connections, grouped by how each reads from the match's side. A count
    past the row limit is a floor, so it reads `40+ more`."""
    here, floor = seed["file"], "+" if len(hops) == HOPS else ""
    lines = [f"{_ref(seed['name'], here, seed['line'], None)} ({seed['kind']})"]
    grouped: dict[str, list[str]] = defaultdict(list)
    for hop in hops:
        outward, inward = _READS[hop["relation"]]
        if hop["source_id"] == seed["id"]:
            ref = _ref(hop["target"], hop["target_file"], hop["target_line"], here)
            grouped[outward].append(ref)
        if hop["target_id"] == seed["id"]:
            ref = _ref(hop["source"], hop["source_file"], hop["source_line"], here)
            grouped[inward].append(ref)
    for reading, refs in grouped.items():
        refs = sorted(set(refs))
        more = f", and {len(refs) - SHOWN}{floor} more" if len(refs) > SHOWN else ""
        lines.append(f"  {reading}: {', '.join(refs[:SHOWN])}{more}")
    return "\n".join(lines)
