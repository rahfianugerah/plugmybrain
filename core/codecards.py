# Code cards: one text per source file from Graphify's graph.json, so `recall` answers from code.
# A card holds names, kinds, lines and connections only, never a line of the source (NFR-SEC-06).
from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from core import config

# Longer than any identifier: a label past this is text, not a name
MAX_NAME = 120
# A name that reads as a path outside the brain's folder: root, home or drive
_ABSOLUTE = re.compile(r"^([/\\~]|[A-Za-z]:)")
_LINE = re.compile(r"L(\d+)")
_CALLS = ("calls", "indirect_call")
_IMPORTS = ("imports", "imports_from")


@dataclass
class Node:
    file: str | None
    name: str | None
    kind: str
    line: int
    is_file: bool
    calls: set[str] = field(default_factory=set)
    used_by: set[str] = field(default_factory=set)
    imports: set[str] = field(default_factory=set)


def allowed(target: Path, relative: str) -> bool:
    """True when `relative` stays inside `target`, and the exclusion list holds neither it nor
    its resolved target."""
    path = (target / relative).resolve()
    return (
        path.is_relative_to(target)
        and not config.is_excluded(Path(relative))
        and not config.is_excluded(path.relative_to(target))
    )


def kept_out(target: Path) -> list[Path]:
    """Every file the exclusion list, or a link out of `target`, keeps out of the code map."""
    target = target.resolve()
    out: list[Path] = []
    for directory, subdirs, files in os.walk(target):
        here = Path(directory)
        # Pruned unwalked, as in the markdown digest; keys/ is walked so what it holds is counted
        subdirs[:] = [
            d for d in subdirs if d.lower() == "keys" or d.lower() not in config.EXCLUDED_DIRS
        ]
        for path in (here / name for name in files):
            if not allowed(target, path.relative_to(target).as_posix()):
                out.append(path)
    return out


def cards(target: Path, brain: str) -> dict[str, str]:
    """One card per source file in the brain's graph.json, keyed by its path relative to
    `target`, built from the allowlisted fields only: paths, names, kinds, lines and edges.
    A card that says nothing past its source line is dropped, so it never takes a recall rank."""
    index = nodes(target, brain)
    by_file: dict[str, list[str]] = defaultdict(list)
    for nid, node in index.items():
        if node.file and node.name:
            by_file[node.file].append(nid)
    return {
        relative: card
        for relative, ids in sorted(by_file.items())
        if "\n" in (card := _card(relative, ids, index))
    }


def nodes(target: Path, brain: str) -> dict[str, Node]:
    """Every code node of the brain's graph.json a card may name, with its connections: the one
    filter the cards and the code graph both pass through (NFR-SEC-27)."""
    graph_file = config.graph_path(brain, "graphify-out", "graph.json")
    return _index(json.loads(graph_file.read_text(encoding="utf-8")), target.resolve())


def _index(graph: dict, target: Path) -> dict[str, Node]:
    """Every code node, with its connections. A rationale node is a docstring or a comment."""
    code = [node for node in graph.get("nodes", []) if node.get("file_type") == "code"]
    files = {source: _relative(target, source) for source in {n.get("source_file") for n in code}}
    # A node of a file no card may name is dropped whole, so it is no caller or callee either
    index = {
        node["id"]: _node(node, files[node.get("source_file")])
        for node in code
        if not node.get("source_file") or files[node.get("source_file")]
    }
    for edge in graph.get("links", []):
        source, other = index.get(edge.get("source")), index.get(edge.get("target"))
        if source is None or other is None:
            continue
        relation = edge.get("relation")
        # A method's label is `.write()`; its class makes it findable as `Masked.write()`
        if relation == "method" and source.name and (other.name or "").startswith("."):
            other.name, other.kind = _safe(source.name + other.name), "method"
        elif relation in _CALLS:
            source.calls.add(edge["target"])
            other.used_by.add(edge["source"])
        elif relation in _IMPORTS:
            source.imports.add(edge["target"])
    return index


def _node(node: dict, file: str | None) -> Node:
    callable_ = bool(node.get("_callable"))
    kind = "class" if node.get("_callable_class") else "function" if callable_ else "symbol"
    is_file = bool(file) and not callable_ and node.get("label") == PurePosixPath(file).name
    match = _LINE.match(str(node.get("source_location") or ""))
    line = int(match.group(1)) if match else 0
    return Node(file, _safe(node.get("label")), kind, line, is_file)


def _relative(target: Path, source: str | None) -> str | None:
    """A node's file relative to `target`, or None when no card may name it."""
    if not source:
        return None
    path = Path(source)
    if path.is_absolute():
        if not path.is_relative_to(target):
            return None
        path = path.relative_to(target)
    relative = path.as_posix()
    # A note's suffix would make a card count as a note (contract 12)
    if relative.lower().endswith(tuple(config.DOCUMENT_SUFFIXES)):
        return None
    return relative if allowed(target, relative) else None


def _safe(label: object) -> str | None:
    """A label fit to send as a name: one printable line, short, and no absolute path."""
    text = str(label or "")
    if not text or len(text) > MAX_NAME or not text.isprintable() or _ABSOLUTE.match(text):
        return None
    return text


def _ref(node: Node, here: str) -> str | None:
    """How the card of `here` names a node: a file by its path, another file's element by both."""
    if node.is_file:
        return node.file
    if node.name is None:
        return None
    return node.name if node.file in (here, None) else f"{node.file} {node.name}"


def _card(relative: str, ids: list[str], index: dict[str, Node]) -> str:
    """One file's card: its imports, then each element in line order with its connections."""

    def refs(targets: set[str]) -> str:
        return ", ".join(sorted({ref for nid in targets if (ref := _ref(index[nid], relative))}))

    lines = [f"source: {relative}"]
    if imports := refs({nid for own in ids for nid in index[own].imports}):
        lines.append(f"imports: {imports}")
    elements = sorted((index[nid] for nid in ids if not index[nid].is_file), key=_order)
    for node in elements:
        text = f"{node.name} ({node.kind}{f', L{node.line}' if node.line else ''})"
        if calls := refs(node.calls):
            text += f"; calls: {calls}"
        if used := refs(node.used_by):
            text += f"; used by: {used}"
        lines.append(text)
    return "\n".join(lines)


def _order(node: Node) -> tuple[int, str]:
    return node.line, node.name or ""
