# F-003: one recall from the notes and the code map. The code card builder and Graphify's one
# exclusion list as units, then the digest and recall against PostgreSQL with the real Graphify
# and the recording embedding stub. Every name and marker here is made up for the test.
import fnmatch
import json
import os
import re
import shutil
from pathlib import Path

import pytest

from core import cli, codecards, config, retrieve

REPO = Path(__file__).resolve().parents[1]
GRAPHIFY = shutil.which("graphify")
needs_graphify = pytest.mark.skipif(GRAPHIFY is None, reason="graphify is not on PATH")


def graph(nodes: list[dict], links: list[dict]) -> dict:
    return {"nodes": nodes, "links": links}


def node(nid, label, source, line, kind="code", callable_=None, cls=None) -> dict:
    return {
        "id": nid,
        "label": label,
        "file_type": kind,
        "source_file": source,
        "source_location": f"L{line}",
        "_callable": callable_,
        "_callable_class": cls,
    }


@pytest.fixture
def brain(monkeypatch, tmp_path):
    """A folder `project` and a writer for its graph.json under a GRAPH_DIR in tmp_path."""
    monkeypatch.setattr(config, "GRAPH_DIR", (tmp_path / "graph").resolve())
    target = tmp_path / "project"
    target.mkdir()

    def write(data: dict) -> Path:
        path = config.graph_path("project", "graphify-out", "graph.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return target

    return write


# NFR-SEC-06 and FR-CODE-12: a card holds the allowlisted fields only


def test_nfr_sec_06_a_card_holds_paths_names_kinds_lines_and_edges_only(brain):
    target = brain(
        graph(
            [
                node("svc", "service.py", "service.py", 1),
                node("ledger", "Ledger", "service.py", 4, callable_=True, cls=True),
                node("post", ".post()", "service.py", 7, callable_=True),
                node("record", "record()", "service.py", 13, callable_=True),
                node("doc", "Service module. qamarkerdocstring", "service.py", 1, kind="rationale"),
                node("note", "# NOTE: qamarkercomment", "service.py", 8, kind="rationale"),
                node("util", "util.py", "util.py", 1),
                node("helper", "helper()", "util.py", 2, callable_=True),
            ],
            [
                {"source": "svc", "target": "ledger", "relation": "contains"},
                {"source": "ledger", "target": "post", "relation": "method"},
                {"source": "post", "target": "record", "relation": "calls"},
                {"source": "record", "target": "helper", "relation": "calls"},
                {"source": "svc", "target": "util", "relation": "imports_from"},
                {"source": "doc", "target": "svc", "relation": "rationale_for"},
            ],
        )
    )
    cards = codecards.cards(target, "project")

    assert set(cards) == {"service.py", "util.py"}
    assert cards["service.py"].splitlines() == [
        "source: service.py",
        "imports: util.py",
        "Ledger (class, L4)",
        "Ledger.post() (method, L7); calls: record()",
        "record() (function, L13); calls: util.py helper(); used by: Ledger.post()",
    ]
    assert cards["util.py"].splitlines() == [
        "source: util.py",
        "helper() (function, L2); used by: service.py record()",
    ]
    assert "qamarker" not in json.dumps(cards)


@pytest.mark.parametrize(
    "label",
    [
        "C:/Users/someone/secret.py",
        "/etc/passwd",
        "~/notes",
        "\\\\server\\share",
        "x" * 121,
        "two\nlines",
    ],
)
def test_nfr_sec_06_a_label_that_is_no_name_is_never_sent(brain, label):
    target = brain(graph([node("a", label, "a.py", 3, callable_=True)], []))
    card = codecards.cards(target, "project").get("a.py", "")
    assert label not in card
    assert "/etc" not in card and "Users" not in card


def test_nfr_sec_06_an_absolute_source_inside_the_folder_is_named_relative(brain, tmp_path):
    source = (tmp_path / "project" / "pkg" / "mod.py").as_posix()
    target = brain(graph([node("f", "run()", source, 9, callable_=True)], []))
    assert codecards.cards(target, "project") == {
        "pkg/mod.py": "source: pkg/mod.py\nrun() (function, L9)"
    }


@pytest.mark.parametrize(
    "source",
    [
        "../outside.py",
        "/elsewhere/leak.py",
        ".env",
        "keys/loader.py",
        "Backups/dump.py",
        "node_modules/x/index.js",
        "readme.md",
    ],
)
def test_nfr_sec_03_and_05_a_file_outside_or_on_the_list_gets_no_card(brain, source):
    target = brain(
        graph(
            [
                node("bad", "qamarker_fn()", source, 2, callable_=True),
                node("ok", "fine()", "app.py", 1, callable_=True),
            ],
            [{"source": "ok", "target": "bad", "relation": "calls"}],
        )
    )
    cards = codecards.cards(target, "project")
    assert list(cards) == ["app.py"]
    # Dropped whole, so it is no callee either
    assert "qamarker" not in cards["app.py"]


def test_nfr_sec_05_a_link_out_of_the_folder_gets_no_card(brain, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("def qamarker_outside():\n    pass\n", encoding="utf-8")
    target = brain(graph([node("x", "qamarker_outside()", "linked.py", 1, callable_=True)], []))
    (target / "linked.py").symlink_to(outside)
    assert codecards.cards(target, "project") == {}
    assert target / "linked.py" in codecards.kept_out(target)


def test_fr_code_05_kept_out_counts_what_the_list_keeps_from_the_code_map(tmp_path):
    for name in ("app.py", ".env", "credentials.json", "keys/id.pem", "node_modules/m/i.js"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    kept = {p.relative_to(tmp_path).as_posix() for p in codecards.kept_out(tmp_path)}
    # node_modules/ is pruned unwalked, as in the markdown digest; keys/ is walked and counted
    assert kept == {".env", "credentials.json", "keys/id.pem"}


# NFR-SEC-03 and NFR-SEC-16: Graphify gets the one list as --exclude, in any letter case


def test_nfr_sec_03_every_entry_of_the_one_list_reaches_graphify():
    args = cli._excludes()
    assert args[0::2] == ["--exclude"] * (len(args) // 2)
    patterns = args[1::2]
    assert len(patterns) == len(config.EXCLUDED_NAMES) + len(config.EXCLUDED_DIRS)
    for name in config.EXCLUDED_NAMES:
        assert cli._any_case(name) in patterns
    for directory in config.EXCLUDED_DIRS:
        assert cli._any_case(f"{directory}/") in patterns


@pytest.mark.parametrize(
    ("pattern", "path"),
    [
        (".env", ".ENV"),
        (".env.*", ".Env.Local"),
        ("*.pem", "ID.PEM"),
        ("*.tfstate*", "prod.TFSTATE.backup"),
        ("credentials.json", "Credentials.JSON"),
        ("keys/", "KEYS/"),
        ("backups/", "Backups/"),
    ],
)
def test_nfr_sec_03_an_any_case_pattern_matches_every_case_on_a_case_sensitive_host(pattern, path):
    assert fnmatch.fnmatchcase(path, cli._any_case(pattern))
    assert not fnmatch.fnmatchcase("app.py", cli._any_case(pattern))


# FR-CODE-13, item 6 of the routing of 2026-11-23 21:11:08 WIB: JSON is no source


@pytest.fixture
def mapped(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "GRAPH_DIR", tmp_path / "graph")
    monkeypatch.setattr(config, "DOCS", tmp_path / "vault")
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/local/bin/graphify")
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda args, **kwargs: cli.subprocess.CompletedProcess(
            args, 1, stdout=b"[graphify extract] graph is empty\n"
        ),
    )
    target = tmp_path / "project"
    target.mkdir()
    return target


def test_fr_code_13_a_vault_whose_only_mapped_files_are_json_reports_no_source(mapped):
    (mapped / "README.md").write_text("#", encoding="utf-8")
    (mapped / "template").mkdir()
    (mapped / "template" / "cleanup-policy.template.json").write_text("{}", encoding="utf-8")
    assert cli.map_code(mapped) == "none, no source files found"


def test_fr_code_13_source_the_list_keeps_out_is_not_source(mapped):
    (mapped / "keys").mkdir()
    (mapped / "keys" / "loader.py").write_text("x = 1\n", encoding="utf-8")
    assert cli.map_code(mapped) == "none, no source files found"


# The (code) and (note) labels of 3.3.1


def test_fr_code_06_a_card_is_labelled_code_and_a_note_note():
    reply = retrieve.render(
        [
            {"document_id": "1", "path": "docs/a.md", "text": "a note"},
            {"document_id": "2", "path": "core/ingest.py", "text": "source: core/ingest.py"},
            {"document_id": "3", "path": "docs:rules/B.MD", "text": "upper case note"},
        ]
    )
    assert "--- docs/a.md (note)" in reply
    assert "--- core/ingest.py (code)" in reply
    assert "--- docs:rules/B.MD (note)" in reply


# FR-MEM-03 and NFR-SEC-23: /pmb-init ends with a digest, and asks first for a remote provider


def test_fr_mem_03_and_nfr_sec_23_pmb_init_reads_the_provider_then_digests():
    text = (REPO / "commands" / "pmb-init.md").read_text(encoding="utf-8")
    status = text.index("`status` tool")
    provider = text.index("`embedding:` line")
    ask = text.index("ask the user before digesting")
    digest = text.index("Call the `digest` tool")
    assert status < provider < ask < digest
    assert "other than `ollama`" in text
    assert frozenset({"ollama"}) == config.LOCAL_PROVIDERS


def test_nfr_sec_23_the_status_embedding_line_starts_with_the_provider(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "voyage")
    monkeypatch.setenv("EMBEDDING_MODEL", "voyage/voyage-3.5")
    assert config.embedding_signature().split(":", 1)[0] == "voyage"
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3:567m")
    assert config.embedding_signature().split(":", 1)[0] == "ollama"


# Against PostgreSQL with the real Graphify: the digest stores one card per source file


def ok(done) -> str:
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return done.stdout


def with_graphify(stack) -> dict[str, str]:
    """The stack's PATH plus Graphify's own folder, and nothing else from the full PATH."""
    return {"PATH": os.pathsep.join([str(Path(GRAPHIFY).parent), stack.env["PATH"]])}


BILLING = """def compute_invoice_total(items):
    return sum(apply_vat_rate(i) for i in items)


def apply_vat_rate(item):
    return item * 1.11


def legacy_rounding_qa(value):
    return round(value, 2)
"""


@needs_graphify
def test_fr_code_06_to_09_a_recall_finds_code_and_follows_the_source(stack, embedder):
    folder = stack.folder(
        "billing",
        {
            "README.md": "# Billing\n\nInvoices are computed by the billing module.",
            "billing.py": BILLING,
        },
    )
    report = ok(stack.digest(folder, extra=with_graphify(stack)))
    assert "markdown: 1 file(s) digested" in report
    assert "code:     1 code card(s) digested" in report

    [answer] = stack.recall([("where is compute_invoice_total defined", "billing", 5)])
    reply = answer["reply"]
    # FR-CODE-06: the same reply holds a code passage naming the file and a line
    assert "--- billing.py (code)" in reply
    assert "compute_invoice_total() (function, L1)" in reply
    # FR-CODE-07: its connections
    assert "calls: apply_vat_rate()" in reply
    assert "used by: compute_invoice_total()" in reply
    # FR-CODE-12: no line of a body
    for line in ("return sum(", "item * 1.11", "round(value, 2)"):
        assert line not in reply and not any(line in body for body in embedder.bodies)

    # FR-CODE-08: a deleted function is named by no passage after the next digest
    (folder / "billing.py").write_text(BILLING.split("\n\n\ndef legacy")[0] + "\n", "utf-8")
    report = ok(stack.digest(folder, extra=with_graphify(stack)))
    assert "removed:  1 note(s) or card(s)" in report
    [answer] = stack.recall([("legacy_rounding_qa rounding", "billing", 10)])
    assert "legacy_rounding_qa" not in answer["reply"]
    stored = 'SELECT count(*) AS n FROM "DocumentChunk_text" WHERE payload::text LIKE $1'
    assert stack.sql(stored, "%legacy_rounding_qa%")[0]["n"] == 0
    assert stack.sql(stored, "%apply_vat_rate%")[0]["n"] > 0

    # FR-CODE-09: a reset takes the cards with the notes
    ok(stack.reset(folder))
    [answer] = stack.recall([("where is compute_invoice_total defined", "billing", 5)])
    assert answer.get("error", "").startswith("no documents in billing")


@needs_graphify
def test_fr_code_04_05_the_list_keeps_secrets_out_of_the_code_map(stack, embedder):
    folder = stack.folder(
        "excl",
        {
            "app.py": "def handler():\n    return helper()\n\n\ndef helper():\n    return 1\n",
            ".env": "API_TOKEN=qamarkerexclenv",
            "credentials.json": '{"token": "qamarkerexclcred"}',
            "keys/id.pem": "qamarkerexclpem",
        },
    )
    embedder.clear()
    report = ok(stack.digest(folder, extra=with_graphify(stack)))
    assert "skipped:  3 file(s) by the exclusion list" in report
    assert "markdown: 0 file(s) digested" in report and "code:     1 code card(s)" in report

    graph_file = stack.root / "graph" / "excl" / "graphify-out" / "graph.json"
    nodes = json.loads(graph_file.read_text("utf-8"))["nodes"]
    assert {Path(n["source_file"]).name for n in nodes if n.get("source_file")} == {"app.py"}
    for root in (stack.root / "graph", stack.root / "vault"):
        for path in root.rglob("*"):
            if path.is_file():
                assert b"qamarker" not in path.read_bytes(), path
    assert embedder.bodies and not any("qamarker" in body for body in embedder.bodies)


@needs_graphify
def test_nfr_sec_03_05_06_no_marker_or_absolute_path_reaches_the_embedder(stack, embedder):
    outside = stack.root / "outside"
    outside.mkdir()
    (outside / "leak.py").write_text("def qamarker_linked_fn():\n    pass\n", encoding="utf-8")
    folder = stack.folder(
        "sec",
        {
            "notes.md": "# Service notes\n\nThe ledger posts amounts through record.",
            "service.py": '"""Service module. qamarkerdocstring"""\n\n\nclass Ledger:\n'
            '    """A ledger. qamarkerclassdoc"""\n\n    def post(self, amount):\n'
            '        # NOTE: qamarkercomment\n        label = "qamarkerliteral"\n'
            "        return record(label, amount)\n\n\ndef record(label, amount):\n"
            "    total = amount * 3 + 17\n    return total\n",
            ".env": "SECRET=qamarkerenv",
            "keys/a.json": '{"k": "qamarkerkeys"}',
            "x.tfvars": 'pw = "qamarkertfvars"',
            "backups/db.sql": "-- qamarkerbackup",
            "a.pem": "qamarkerpem",
        },
    )
    (folder / "linked.py").symlink_to(outside / "leak.py")
    embedder.clear()
    report = ok(stack.digest(folder, extra=with_graphify(stack)))
    sent = "\n".join(embedder.bodies)
    assert "code:     1 code card(s)" in report
    assert "Ledger.post() (method, L7)" in sent
    assert "qamarker" not in sent
    assert "amount * 3 + 17" not in sent
    for prefix in ("/workspace", str(stack.root), stack.root.as_posix(), str(Path.home())):
        assert prefix not in sent, prefix
    assert not re.search(r"[A-Za-z]:[\\/]", sent)
    # NFR-SEC-05: the link out is reported by path
    assert str(folder / "linked.py") in report
    [answer] = stack.recall([("qamarkerdocstring ledger record post", "sec", 10)])
    assert "qamarker" not in answer["reply"]


@needs_graphify
def test_fr_code_10_and_fr_adm_01_markdown_only_and_cards_counted_apart(stack):
    notes = stack.folder("notes-only", {"a.md": "# A\n\nOnly a note."})
    report = ok(stack.digest(notes, extra=with_graphify(stack)))
    assert "code:     0 code card(s)" in report
    assert "code map: none, no source files found" in report

    # Contract 12: a card never reads as a note, so status shows no gap
    mixed = stack.folder(
        "mixed", {"a.md": "# A\n\nA note.", "app.py": "def run():\n    return 1\n"}
    )
    ok(stack.digest(mixed, extra=with_graphify(stack)))
    listed = ok(stack.run("-m", "core.cli", "list", str(mixed)))
    assert re.search(r"digested:\s+1\n", listed)
    assert "not digested" not in listed and "gone from the folder" not in listed


def test_f_003_a_folder_with_nothing_to_remember_holds_no_brain_name(stack):
    empty = stack.folder("empty", {"picture.png": "not text"})
    done = stack.digest(empty)
    assert done.returncode != 0
    assert f"no markdown or source under {empty}, so there is nothing to remember." in (
        done.stdout + done.stderr
    )
    table = stack.sql("SELECT to_regclass('pmb_meta') AS t")[0]["t"]
    claimed = stack.sql("SELECT key FROM pmb_meta WHERE key = 'brain:empty'") if table else []
    assert claimed == []


# Round 1 of wave 2 (F-003): links to listed files, the first source, empty cards


def test_b3_pmb_init_asks_when_the_line_says_not_local():
    text = (REPO / "commands" / "pmb-init.md").read_text(encoding="utf-8")
    step = next(line for line in text.splitlines() if line.startswith("5. "))
    assert "other than `ollama`" in step and "ends in `not local`" in step
    assert "ask the user before digesting" in step


def test_b2_why_empty_returns_at_the_first_source(monkeypatch, tmp_path):
    seen = []

    def walk(top, onerror=None, **kwargs):
        seen.append("first")
        yield str(tmp_path), [], ["notes.md", "app.py"]
        seen.append("second")
        onerror(PermissionError(13, "Permission denied", "later"))

    monkeypatch.setattr(cli.os, "walk", walk)
    assert cli._why_empty(tmp_path) == "app.py is source, and Graphify mapped none of it"
    assert seen == ["first"]


def test_b4_an_empty_file_gets_no_card_and_an_imports_only_file_does(brain):
    target = brain(
        graph(
            [
                node("init", "__init__.py", "__init__.py", 1),
                node("a", "a.py", "a.py", 1),
                node("b", "b.py", "b.py", 1),
            ],
            [
                {"source": "a", "target": "b", "relation": "imports"},
                {"source": "b", "target": "a", "relation": "imports_from"},
            ],
        )
    )
    cards = codecards.cards(target, "project")
    assert cards == {"a.py": "source: a.py\nimports: b.py", "b.py": "source: b.py\nimports: a.py"}


@pytest.mark.slow
@needs_graphify
def test_b1_a_link_to_a_listed_file_is_kept_from_graphify(monkeypatch, tmp_path):
    # Security round 1, item 4: x.py -> keys/secrets.py was mapped although keys/ is listed
    monkeypatch.setattr(config, "GRAPH_DIR", (tmp_path / "graph").resolve())
    monkeypatch.setattr(config, "DOCS", (tmp_path / "vault").resolve())
    target = (tmp_path / "links").resolve()
    (target / "keys").mkdir(parents=True)
    (target / "keys" / "secrets.py").write_text(
        "def qamarker_secret():\n    return 'qamarker-value'\n", encoding="utf-8"
    )
    (target / "a1.py").write_text("def a1_function():\n    return 1\n", encoding="utf-8")
    (target / "x.py").symlink_to(target / "keys" / "secrets.py")
    (target / "a[1].py").symlink_to(target / "keys" / "secrets.py")

    calls = []
    real = cli.subprocess.run

    def record(args, **kwargs):
        calls.append(list(args))
        return real(args, **kwargs)

    monkeypatch.setattr(cli.subprocess, "run", record)
    report = cli.map_code(target)
    assert report.endswith("GRAPH_REPORT.md"), report

    extract = calls[0]
    pairs = list(zip(extract[6::2], extract[7::2], strict=True))
    assert ("--exclude", "/x.py") in pairs
    assert ("--exclude", "/a[[]1].py") in pairs
    graph_file = config.graph_path("links", "graphify-out", "graph.json")
    assert "qamarker" not in graph_file.read_text(encoding="utf-8")
    answer = real(
        [GRAPHIFY, "query", "qamarker_secret", "--graph", str(graph_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    # The answer may echo the question; it names no node of the secret file or its links
    for name in ("secrets.py", "x.py", "a[1].py", "qamarker-value"):
        assert name not in answer.stdout, answer.stdout
    kept = {path.name for path in codecards.kept_out(target)}
    assert {"x.py", "a[1].py", "secrets.py"} <= kept
    cards = codecards.cards(target, "links")
    assert list(cards) == ["a1.py"] and "qamarker" not in json.dumps(cards)


# D12, fixed in F-017: a link whose name holds a character Graphify's exclude parser reads as
# syntax (trailing whitespace, a carriage return, a tab, a backslash, a space before #). The
# names are made up here; the documents name the class only. Linux, which can create them

SYNTAX_NAMES = ["s ", "r\r", "c #d", "e\\#f", "t\tu", "\\", "c #d.py", "e\\#f.py", "t\tu.py"]


def test_d12_literal_puts_each_parser_syntax_character_in_a_one_character_class():
    assert cli._literal("s ") == "s[ ]"
    assert cli._literal("r\r") == "r[\r]"
    assert cli._literal("t\tu") == "t[\t]u"
    assert cli._literal("e\\#f") == "e[\\]#f"
    assert cli._literal("\\") == "[\\]"
    assert cli._literal("c #d") == "c[ ]#d"
    # glob.escape first: a metacharacter is already a class, and stays one
    assert cli._literal("a[1]*.py") == "a[[]1][*].py"
    assert cli._literal("plain/name.py") == "plain/name.py"


@pytest.mark.slow
@needs_graphify
@pytest.mark.skipif(os.name == "nt", reason="Windows cannot create these file names")
def test_d12_links_named_with_parser_syntax_are_kept_from_graphify(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "GRAPH_DIR", (tmp_path / "graph").resolve())
    monkeypatch.setattr(config, "DOCS", (tmp_path / "vault").resolve())
    target = (tmp_path / "syntax").resolve()
    (target / "keys").mkdir(parents=True)
    (target / "keys" / "secrets.py").write_text(
        "def qamarker_keys_fn():\n    return 'qamarker-keys'\n", encoding="utf-8"
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.py").write_text("def qamarker_out_fn():\n    return 1\n", encoding="utf-8")
    (target / "a1.py").write_text("def a1_function():\n    return 1\n", encoding="utf-8")
    for i, name in enumerate(SYNTAX_NAMES):
        aim = target / "keys" / "secrets.py" if i % 2 else outside / "leak.py"
        (target / name).symlink_to(aim)

    calls = []
    real = cli.subprocess.run

    def record(args, **kwargs):
        calls.append(list(args))
        return real(args, **kwargs)

    monkeypatch.setattr(cli.subprocess, "run", record)
    kept = codecards.kept_out(target)
    assert {p.name for p in kept} >= set(SYNTAX_NAMES)
    report = cli.map_code(target, kept)
    assert report.endswith("GRAPH_REPORT.md"), report

    pairs = list(zip(calls[0][6::2], calls[0][7::2], strict=True))
    for name in SYNTAX_NAMES:
        assert ("--exclude", "/" + cli._literal(name)) in pairs, repr(name)
    graph_file = config.graph_path("syntax", "graphify-out", "graph.json")
    assert "qamarker" not in graph_file.read_text(encoding="utf-8")
    for question in ("qamarker_keys_fn", "qamarker_out_fn"):
        answer = real(
            [GRAPHIFY, "query", question, "--graph", str(graph_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert "qamarker-keys" not in answer.stdout and "leak.py" not in answer.stdout
        assert "secrets.py" not in answer.stdout, answer.stdout
    cards = codecards.cards(target, "syntax")
    assert list(cards) == ["a1.py"] and "qamarker" not in json.dumps(cards)


@needs_graphify
def test_a8_three_notes_and_two_cards_read_as_three_digested(stack):
    folder = stack.folder(
        "mixed3",
        {
            "a.md": "# A\n\nThe first note.",
            "b.md": "# B\n\nThe second note.",
            "c.md": "# C\n\nThe third note.",
            "one.py": "def one():\n    return two()\n",
            "two.py": "def two():\n    return 2\n",
        },
    )
    report = ok(stack.digest(folder, extra=with_graphify(stack)))
    assert "markdown: 3 file(s) digested" in report and "code:     2 code card(s)" in report
    listed = ok(stack.run("-m", "core.cli", "list", str(folder)))
    assert re.search(r"digested:\s+3\n", listed), listed
    assert "not digested" not in listed and "gone from the folder" not in listed


# F-013: code_map from the code graph in Cognee's Postgres tables (FR-CODE-14, FR-CODE-02,
# NFR-SEC-10, NFR-SEC-27). The server's own code_map tool runs in a process of its own, against
# the stack's database, the way the container runs it

_CODE_MAP = """
import asyncio, json, sys, time
from core import config
config.configure()
from core import server

async def main():
    tool, out = server.build(), []
    for brain, question in json.loads(sys.stdin.read()):
        started = time.perf_counter()
        result = await tool.call_tool("code_map", {"brain": brain, "question": question})
        text = "\\n".join(item.text for item in result.content)
        out.append({"reply": text, "ms": (time.perf_counter() - started) * 1000})
    return out

print("@@RESULT@@" + json.dumps(asyncio.run(main())))
"""

# Rebuilds a brain's code graph from its graph.json on disk, as a digest does
_LOAD = """
import asyncio, json, sys
from pathlib import Path
from core import config
config.configure()
from core import codecards, codegraph

async def main():
    return [list(await codegraph.replace(b, codecards.nodes(Path(t), b)))
            for b, t in json.loads(sys.stdin.read())]

print("@@RESULT@@" + json.dumps(asyncio.run(main())))
"""


def code_map(stack, calls: list[tuple[str, str]]) -> list[dict]:
    return stack._driver(_CODE_MAP, calls, with_graphify(stack))


def graph_rows(stack, brain: str | None = None) -> tuple[list, list]:
    """Every code node and edge in the store, or one brain's, as text rows."""
    pattern = f"code:{brain}:%" if brain else "code:%"
    nodes = stack.sql(
        "SELECT id, name, type, properties::text AS props FROM graph_node WHERE id LIKE $1",
        pattern,
    )
    edges = stack.sql(
        "SELECT source_id, target_id, relationship_name FROM graph_edge "
        "WHERE source_id LIKE $1 OR target_id LIKE $1",
        pattern,
    )
    return [dict(row) for row in nodes], [dict(row) for row in edges]


MAIN_A = "def helper_a():\n    return 1\n\n\ndef main():\n    return helper_a()\n"
MAIN_B = "def helper_b():\n    return 2\n\n\ndef main():\n    return helper_b()\n"


@pytest.mark.slow
@needs_graphify
def test_fr_code_14_and_nfr_sec_10_code_map_answers_from_each_brains_own_graph(stack):
    alpha = stack.folder("qa-alpha", {"app.py": MAIN_A})
    beta = stack.folder("qa-beta", {"tool.py": MAIN_B})
    for folder in (alpha, beta):
        report = ok(stack.digest(folder, extra=with_graphify(stack)))
        assert re.search(r"graph:    \d+ code node\(s\) and \d+ connection\(s\)", report), report

    [one, hubs, other] = code_map(
        stack, [("qa-alpha", "main"), ("qa-alpha", ""), ("qa-beta", "main")]
    )
    assert "main" in one["reply"] and "helper_a" in one["reply"], one
    assert "helper_b" not in one["reply"] and "tool.py" not in one["reply"]
    assert "helper_b" in other["reply"] and "helper_a" not in other["reply"]
    assert "most connected code" in hubs["reply"]
    # NFR-SEC-27: two main nodes, one per brain, and no edge joins the brains
    mains = stack.sql("SELECT id FROM graph_node WHERE id LIKE 'code:%' AND name LIKE 'main%'")
    assert sorted(row["id"].split(":")[1] for row in mains) == ["qa-alpha", "qa-beta"]
    crossing = stack.sql(
        "SELECT count(*) AS n FROM graph_edge WHERE source_id LIKE 'code:%' "
        "AND split_part(source_id, ':', 2) <> split_part(target_id, ':', 2)"
    )
    assert crossing[0]["n"] == 0
    # Every stored property is a NFR-SEC-06 field
    nodes, _ = graph_rows(stack)
    assert all(set(json.loads(row["props"])) <= {"file", "kind", "line"} for row in nodes)


@pytest.mark.slow
@needs_graphify
def test_nfr_sec_27_a_deleted_function_and_a_reset_brain_leave_no_node(stack):
    folder = stack.folder(
        "qa-gone",
        {
            "m.py": "def qagone_keep():\n    return qagone_drop()\n\n\ndef qagone_drop():\n"
            "    return 1\n"
        },
    )
    ok(stack.digest(folder, extra=with_graphify(stack)))
    assert any("qagone_drop" in row["name"] for row in graph_rows(stack, "qa-gone")[0])

    (folder / "m.py").write_text("def qagone_keep():\n    return 1\n", encoding="utf-8")
    ok(stack.digest(folder, extra=with_graphify(stack)))
    nodes, _ = graph_rows(stack, "qa-gone")
    assert nodes and not any("qagone_drop" in row["name"] for row in nodes)
    [after] = code_map(stack, [("qa-gone", "qagone_drop")])
    assert "qagone_drop" not in after["reply"], after

    ok(stack.reset(folder))
    assert graph_rows(stack, "qa-gone") == ([], [])
    [reset] = code_map(stack, [("qa-gone", "")])
    assert reset["reply"].startswith("No code map for qa-gone"), reset


@pytest.mark.slow
@needs_graphify
def test_nfr_sec_27_only_what_a_card_may_hold_reaches_the_store(stack):
    folder = stack.folder(
        "qa-filter",
        {
            "svc.py": "def qafilter_ok():\n    return qafilter_util()\n\n\n"
            "def qafilter_util():\n    return 1\n",
            "keys/k.py": "def qamarker_keyfn():\n    return 1\n",
        },
    )
    ok(stack.digest(folder, extra=with_graphify(stack)))
    graph_file = stack.root / "graph" / "qa-filter" / "graphify-out" / "graph.json"
    graph = json.loads(graph_file.read_text(encoding="utf-8"))
    svc = next(n for n in graph["nodes"] if n.get("label") == "qafilter_ok()")
    source = svc["source_file"]
    graph["nodes"] += [
        # A rationale node, a node whose label is an absolute path, and a node from keys/
        {
            "id": "qa_rat",
            "label": "qamarker rationale text",
            "file_type": "rationale",
            "source_file": source,
            "source_location": "L1",
        },
        {
            "id": "qa_abs",
            "label": "/home/someone/qamarker_abs.py",
            "file_type": "code",
            "source_file": source,
            "source_location": "L2",
            "_callable": True,
        },
        {
            "id": "qa_key",
            "label": "qamarker_keyed()",
            "file_type": "code",
            "source_file": str(folder / "keys" / "k.py"),
            "source_location": "L1",
            "_callable": True,
        },
    ]
    graph["links"] += [
        {"source": svc["id"], "target": "qa_key", "relation": "calls"},
        {"source": "qa_rat", "target": svc["id"], "relation": "rationale_for"},
    ]
    graph_file.write_text(json.dumps(graph), encoding="utf-8")
    stack._driver(_LOAD, [("qa-filter", str(folder))], with_graphify(stack))

    nodes, edges = graph_rows(stack, "qa-filter")
    assert nodes and "qamarker" not in json.dumps(nodes) + json.dumps(edges)
    assert not any(":" in row["name"] or row["name"].startswith("/") for row in nodes)
    dumped = stack.sql("SELECT string_agg(t::text, ' ') AS all FROM graph_node t")[0]["all"]
    dumped += stack.sql("SELECT string_agg(t::text, ' ') AS all FROM graph_edge t")[0]["all"]
    assert "qamarker" not in dumped
    replies = code_map(
        stack, [("qa-filter", q) for q in ("qamarker", "keyed", "rationale", "abs", "")]
    )
    assert all("qamarker" not in r["reply"] for r in replies), replies


@pytest.mark.slow
@needs_graphify
def test_nfr_sec_27_a_question_is_data_never_sql_or_a_pattern(stack):
    folder = stack.folder("qa-inject", {"m.py": MAIN_A})
    ok(stack.digest(folder, extra=with_graphify(stack)))
    before = graph_rows(stack)
    questions = [
        "') OR 1=1 --",
        "MATCH (n) DETACH DELETE n",
        "'; DROP TABLE graph_node; --",
        ".*",
        "%",
        "main_",
    ]
    replies = code_map(stack, [("qa-inject", q) for q in questions])
    assert graph_rows(stack) == before
    assert all(r["ms"] < 5000 for r in replies), [r["ms"] for r in replies]
    # A pattern character matches only itself: no question above names a symbol here
    for reply in replies[:5]:
        assert "helper_a" not in reply["reply"], reply


@pytest.mark.slow
@needs_graphify
def test_fr_code_02_a_dense_graph_answers_within_2000_tokens(stack):
    names = [f"step_{i:02d}" for i in range(30)]
    body = "".join(
        f"def {name}(x):\n    return "
        + " + ".join(f"{other}(x)" for other in names if other != name)
        + "\n\n\n"
        for name in names
    )
    folder = stack.folder("qa-dense", {"dense.py": body})
    ok(stack.digest(folder, extra=with_graphify(stack)))
    replies = code_map(stack, [("qa-dense", "step"), ("qa-dense", "step_00"), ("qa-dense", "")])
    for reply in replies:
        assert "step_" in reply["reply"]
        assert len(reply["reply"]) / 4 <= 2000, len(reply["reply"])


# F-013 fix round 1: code_map has a time limit (code review M1), and a reset clears a code graph
# its documents no longer hold (the security-engineer's low)


def test_m1_ask_sets_the_time_limit_and_says_so_when_it_passes(monkeypatch):
    import asyncio

    import asyncpg

    from core import codegraph

    seen = {}

    class Slow:
        async def fetch(self, *args):
            raise TimeoutError

        async def fetchval(self, *args):
            raise TimeoutError

        async def close(self):
            seen["closed"] = True

    async def connect(**kwargs):
        seen.update(kwargs)
        return Slow()

    monkeypatch.setenv("DB_HOST", "h")
    monkeypatch.setenv("DB_USERNAME", "u")
    monkeypatch.setenv("DB_PASSWORD", "p" * 20)
    monkeypatch.setenv("DB_NAME", "d")
    monkeypatch.setattr(asyncpg, "connect", connect)
    for question in ("main", ""):
        reply = asyncio.run(codegraph.ask("docs", question))
        assert reply == "The code graph did not answer within 5 seconds."
    assert seen["command_timeout"] == codegraph.TIMEOUT == 5 and seen["closed"]


def hold_graph_lock(stack, seconds: float):
    """A second session holding graph_node locked, so every code_map query waits on it."""
    import asyncio
    import threading

    import asyncpg

    held = threading.Event()

    async def hold():
        connection = await asyncpg.connect(
            host=stack.host,
            port=stack.port,
            user=stack.env["DB_USERNAME"],
            password=stack.env["DB_PASSWORD"],
            database=stack.database,
        )
        try:
            async with connection.transaction():
                await connection.execute("LOCK TABLE graph_node IN ACCESS EXCLUSIVE MODE")
                held.set()
                await asyncio.sleep(seconds)
        finally:
            await connection.close()

    thread = threading.Thread(target=lambda: asyncio.run(hold()), daemon=True)
    thread.start()
    assert held.wait(30)
    return thread


@pytest.mark.slow
@needs_graphify
def test_m1_a_blocked_code_graph_answers_with_the_timeout_within_the_limit(stack):
    folder = stack.folder("qa-slow", {"app.py": MAIN_A})
    ok(stack.digest(folder, extra=with_graphify(stack)))
    thread = hold_graph_lock(stack, 20)
    [reply] = code_map(stack, [("qa-slow", "main")])
    thread.join()
    assert reply["reply"] == "The code graph did not answer within 5 seconds.", reply
    assert 4500 <= reply["ms"] < 10000, reply["ms"]
    [after] = code_map(stack, [("qa-slow", "main")])
    assert "helper_a" in after["reply"], after


@pytest.mark.slow
@needs_graphify
def test_security_low_a_reset_clears_a_graph_whose_documents_are_gone(stack):
    folder = stack.folder("qa-orphan", {"app.py": MAIN_A})
    ok(stack.digest(folder, extra=with_graphify(stack)))
    assert graph_rows(stack, "qa-orphan")[0]
    # As a reset that failed after Cognee's delete leaves it: documents gone, graph kept
    stack.sql(
        "DELETE FROM data WHERE dataset_id IN (SELECT id FROM datasets WHERE name = 'qa-orphan')"
    )
    stack.sql("DELETE FROM datasets WHERE name = 'qa-orphan'")

    report = ok(stack.reset(folder))
    assert "deleted:  0 document(s) from the memory (qa-orphan)" in report, report
    assert graph_rows(stack, "qa-orphan") == ([], [])
    [reply] = code_map(stack, [("qa-orphan", "main")])
    assert reply["reply"].startswith("No code map for qa-orphan"), reply


@pytest.mark.slow
def test_security_low_a_reset_before_any_graph_table_still_refuses_cleanly(stack):
    folder = stack.folder("qa-never", {"n.md": "# Never digested\n\nA note."})
    done = stack.reset(folder)
    assert done.returncode != 0
    output = done.stdout + done.stderr
    assert "nothing named 'qa-never'" in output, output
    assert "Traceback" not in output and "UndefinedTable" not in output, output
