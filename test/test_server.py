# The MCP surface in process: six tools, their annotations, every argument bounded before any
# embedding call, the default top_k, the audit line, the secret mask and code_map's argument list.
# test_http.py runs the real server process over HTTP for the transport checks.
import asyncio
import json
import logging
from urllib.parse import quote_plus

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from core import config, jobs, retrieve, server

SIX = {"recall", "brains", "status", "digest", "reset", "code_map"}
PASSWORD = "qa-pw/with+plus&amp=0123456789"
API_KEY = "qa-marker-api-key"


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.fixture
def searched(monkeypatch):
    """Every search the recall tool makes; an embedding happens only inside one."""
    calls = []

    async def fake(query, brain, top_k=5):
        calls.append({"query": query, "brain": brain, "top_k": top_k})
        return [{"document_id": "id", "path": "a.md", "text": "a passage"}]

    monkeypatch.setattr(retrieve, "search", fake)
    return calls


@pytest.fixture
def started(monkeypatch, tmp_path):
    """Every job the digest and reset tools start, finished at once, in a workspace of tmp_path."""
    calls = []

    class Done:
        returncode = 0

    async def start(action, target, *flags):
        calls.append((action, str(target), flags))
        job = jobs.Job(action, str(target), Done(), flags)
        monkeypatch.setattr(jobs, "_current", job)
        return job

    async def wait(job, seconds):
        return True

    monkeypatch.setattr(jobs, "start", start)
    monkeypatch.setattr(jobs, "wait", wait)
    monkeypatch.setattr(jobs, "_current", None)
    monkeypatch.setattr(jobs, "LOG", tmp_path / "job.log")
    monkeypatch.setattr(config, "WORKSPACE", tmp_path)
    monkeypatch.setenv("PMB_WORKSPACE", str(tmp_path))
    (tmp_path / "docs").mkdir()
    return calls


def tools() -> dict:
    return {tool.name: tool for tool in run(server.build().list_tools())}


def text(result) -> str:
    return "\n".join(item.text for item in result.content)


def call(name: str, arguments: dict) -> str:
    return text(run(server.build().call_tool(name, arguments)))


def test_f_015_the_server_registers_as_plugmybrain_with_six_tools():
    assert server.build().name == "plugmybrain"
    assert set(tools()) == SIX


def test_nfr_sec_13_the_annotations():
    found = tools()
    assert found["reset"].annotations.destructive_hint is True
    assert found["reset"].annotations.read_only_hint is False
    assert found["digest"].annotations.read_only_hint is False
    for name in ("recall", "brains", "status", "code_map"):
        assert found[name].annotations.read_only_hint is True, name


def test_nfr_sec_09_every_argument_is_bounded_in_its_schema():
    schema = {name: tool.input_schema["properties"] for name, tool in tools().items()}
    assert schema["recall"]["query"]["maxLength"] == 2000
    assert (schema["recall"]["top_k"]["minimum"], schema["recall"]["top_k"]["maximum"]) == (1, 10)
    assert schema["recall"]["top_k"]["default"] == 5
    assert schema["code_map"]["question"]["maxLength"] == 2000
    assert schema["code_map"]["brain"]["maxLength"] == 64
    assert schema["status"]["folder"]["maxLength"] == 1024
    assert schema["digest"]["folder"]["maxLength"] == 1024
    assert schema["reset"]["folder"]["maxLength"] == 1024
    assert schema["reset"]["confirm"]["maxLength"] == 64
    wait = schema["digest"]["wait_seconds"]
    assert (wait["minimum"], wait["maximum"]) == (0, 600)


@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "q" * 100_000, "brain": "docs"},
        {"query": "q" * 2001, "brain": "docs"},
        {"query": "q", "brain": "docs", "top_k": 0},
        {"query": "q", "brain": "docs", "top_k": -1},
        {"query": "q", "brain": "docs", "top_k": 1000},
        {"query": "q", "brain": "docs", "top_k": 11},
        {"query": "q", "brain": ",".join(f"b{i}" for i in range(11))},
        {"query": "q", "brain": "../memory"},
        {"query": "q", "brain": "docs,../x"},
        {"query": "q", "brain": ""},
        {"query": "q", "brain": " , "},
        {"query": "q", "brain": "a" * 65},
        {"query": "q", "brain": "x" * 700},
    ],
)
def test_nfr_sec_09_a_bad_recall_argument_errors_before_any_embedding_call(searched, arguments):
    with pytest.raises(ToolError):
        call("recall", arguments)
    assert searched == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("code_map", {"brain": "docs", "question": "q" * 2001}),
        ("code_map", {"brain": "docs,plugmybrain"}),
        ("code_map", {"brain": "../graph"}),
        ("status", {"folder": "f" * 1025}),
        ("digest", {"folder": "f" * 1025}),
        ("digest", {"folder": "docs", "wait_seconds": -1}),
        ("digest", {"folder": "docs", "wait_seconds": 601}),
        ("reset", {"folder": "docs", "confirm": "c" * 65}),
        ("reset", {"folder": "f" * 1025, "confirm": "docs"}),
    ],
)
def test_nfr_sec_09_a_bad_argument_to_another_tool_starts_nothing(started, name, arguments):
    with pytest.raises(ToolError):
        call(name, arguments)
    assert started == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "q" * 2000, "brain": "docs"},
        {"query": "q", "brain": "docs", "top_k": 1},
        {"query": "q", "brain": "docs", "top_k": 10},
        {"query": "q", "brain": ",".join(f"b{i}" for i in range(10))},
        {"query": "q", "brain": "a" * 64},
        {"query": "q", "brain": " Docs , PlugMyBrain "},
    ],
)
def test_nfr_sec_09_values_at_the_bounds_are_accepted(searched, arguments):
    assert call("recall", arguments).startswith(retrieve.QUOTED)
    assert len(searched) == 1


def test_nfr_sec_09_brain_names_are_normalised_before_the_search(searched):
    call("recall", {"query": "q", "brain": " Docs , PlugMyBrain "})
    assert searched[0]["brain"] == "docs,plugmybrain"


def test_fr_rec_07_recall_without_top_k_asks_for_5_passages(searched):
    call("recall", {"query": "where is the vector index created", "brain": "plugmybrain"})
    assert searched[0]["top_k"] == 5


def test_nfr_sec_22_the_recall_tool_replies_with_the_rendered_passages(searched):
    reply = call("recall", {"query": "q", "brain": "docs"})
    assert reply.splitlines()[:2] == [retrieve.QUOTED, "sources: a.md"]


# NFR-SEC-14: no reply, error or log line carries the value of either secret


@pytest.fixture
def secrets(monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", PASSWORD)
    monkeypatch.setenv("EMBEDDING_API_KEY", API_KEY)


def test_nfr_sec_14_mask_replaces_both_secrets_and_their_url_encoded_form(secrets):
    leaked = f"postgresql://pmb:{quote_plus(PASSWORD)}@db/x password={PASSWORD} key={API_KEY}"
    masked = server.mask(leaked)
    for value in (PASSWORD, quote_plus(PASSWORD), API_KEY):
        assert value not in masked
    assert "[DB_PASSWORD]" in masked and "[EMBEDDING_API_KEY]" in masked


def test_nfr_sec_14_mask_leaves_text_alone_when_no_secret_is_set(monkeypatch):
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    assert server.mask("nothing to hide") == "nothing to hide"


def test_nfr_sec_14_an_error_raised_inside_a_tool_reaches_the_client_masked(secrets, monkeypatch):
    async def failing(query, brain, top_k=5):
        raise RuntimeError(f"connection to postgresql://pmb:{PASSWORD}@db failed, key {API_KEY}")

    monkeypatch.setattr(retrieve, "search", failing)
    with pytest.raises(ToolError) as error:
        call("recall", {"query": "q", "brain": "docs"})
    assert PASSWORD not in str(error.value) and API_KEY not in str(error.value)
    # F-017, mcp 2.2.0: the tool's own text, masked, after the SDK's prefix; never the SDK's
    # generic message, and no cause that carries the original
    assert str(error.value) == (
        "Error executing tool recall: connection to postgresql://pmb:[DB_PASSWORD]@db failed, "
        "key [EMBEDDING_API_KEY]"
    )
    assert error.value.__cause__ is None or PASSWORD not in str(error.value.__cause__)


def test_nfr_sec_14_masked_raises_a_tool_error_with_no_cause(secrets):
    async def failing():
        raise RuntimeError(f"password {PASSWORD}")

    with pytest.raises(ToolError) as error:
        run(server._masked(failing)())
    assert str(error.value) == "password [DB_PASSWORD]"
    assert error.value.__cause__ is None and error.value.__suppress_context__


def test_nfr_sec_14_a_reply_quoting_a_secret_is_masked(secrets, monkeypatch):
    async def quoting(query, brain, top_k=5):
        return [{"document_id": "id", "path": "a.md", "text": f"DB_PASSWORD={PASSWORD} {API_KEY}"}]

    monkeypatch.setattr(retrieve, "search", quoting)
    reply = call("recall", {"query": "q", "brain": "docs"})
    assert PASSWORD not in reply and API_KEY not in reply


def test_nfr_sec_14_job_output_in_a_digest_reply_is_masked(secrets, started):
    jobs.LOG.write_text(f"error: password authentication failed {PASSWORD} {API_KEY}\n", "utf-8")
    reply = call("digest", {"folder": "docs"})
    assert "password authentication failed" in reply
    assert PASSWORD not in reply and API_KEY not in reply


def test_nfr_sec_14_the_server_streams_mask_every_write(secrets, capsys):
    import sys

    stream = server.Masked(sys.stdout)
    stream.write(f"traceback ... {PASSWORD}\n")
    stream.writelines([f"key={API_KEY}\n"])
    out = capsys.readouterr().out
    assert PASSWORD not in out and API_KEY not in out and "[DB_PASSWORD]" in out


# NFR-SEC-13: one JSON line per digest and reset, never a query, content or secret


def audit_lines(caplog) -> list[dict]:
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "plugmybrain.audit"]


def test_nfr_sec_13_a_digest_writes_one_audit_line(started, caplog):
    caplog.set_level(logging.INFO, logger="plugmybrain.audit")
    call("digest", {"folder": "docs"})
    [line] = audit_lines(caplog)
    assert set(line) == {"time", "tool", "brain", "outcome", "client"}
    assert (line["tool"], line["brain"], line["outcome"]) == ("digest", "docs", "finished")
    assert line["time"].endswith("+00:00")


@pytest.mark.parametrize(
    ("arguments", "outcome", "flags"),
    [
        ({"folder": "docs", "confirm": "docs"}, "finished", ("--yes",)),
        ({"folder": "docs", "confirm": "wrong"}, "not confirmed", None),
        ({"everything": True, "confirm": "everything"}, "finished", ("--yes", "--all")),
        ({"folder": "C:/elsewhere/x", "confirm": "x"}, "refused", None),
    ],
)
def test_nfr_sec_13_a_reset_writes_one_audit_line(started, caplog, arguments, outcome, flags):
    caplog.set_level(logging.INFO, logger="plugmybrain.audit")
    call("reset", arguments)
    [line] = audit_lines(caplog)
    assert (line["tool"], line["outcome"]) == ("reset", outcome)
    assert [job[2] for job in started] == ([flags] if flags else [])


def test_nfr_sec_13_no_read_tool_writes_an_audit_line(searched, caplog):
    caplog.set_level(logging.INFO, logger="plugmybrain.audit")
    call("recall", {"query": "a private question", "brain": "docs"})
    assert audit_lines(caplog) == []


def test_fr_adm_02_reset_without_the_brain_name_deletes_nothing(started):
    reply = call("reset", {"folder": "docs", "confirm": ""})
    assert "Nothing was reset" in reply and started == []


def test_fr_dig_05_a_second_job_is_refused_as_busy(started, monkeypatch):
    class Running:
        returncode = None

    monkeypatch.setattr(jobs, "_current", jobs.Job("digest", "/elsewhere", Running()))
    reply = call("digest", {"folder": "docs"})
    assert reply.startswith("Busy:") and started == []


@pytest.mark.parametrize("name", ["work.2026", "my projects"])
def test_fix_r2_1_reset_on_a_root_whose_own_name_is_no_brain_name_reaches_the_job(
    started, tmp_path, name
):
    # Code review round 1, medium: a root is no brain, so digest skips namespace() for it; reset
    # still calls it and refuses the root before any child is reset. Round 3: a root is
    # confirmed as root:<name>, so its bare name, which a brain could share, starts nothing
    root = tmp_path / name
    root.mkdir()
    (root / ".pmb").write_text("root\n", encoding="utf-8")
    reply = call("reset", {"folder": name, "confirm": name})
    assert "not a brain name" not in reply and started == []
    reply = call("reset", {"folder": name, "confirm": f"root:{name}"})
    assert "not a brain name" not in reply
    assert [(job[0], job[2]) for job in started] == [("reset", ("--yes",))]


def test_fix_r2_2_a_digest_losing_the_start_race_answers_busy_and_writes_an_audit_line(
    monkeypatch, tmp_path, caplog
):
    # Code review round 1, low: both calls pass _run's busy check before either job exists, and
    # the loser's RuntimeError from jobs.start escapes, with no Busy reply and no audit line
    caplog.set_level(logging.INFO, logger="plugmybrain.audit")
    monkeypatch.setattr(config, "WORKSPACE", tmp_path)
    monkeypatch.setenv("PMB_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(jobs, "LOG", tmp_path / "job.log")
    monkeypatch.setattr(jobs, "_current", None)
    # A fresh lock: the module's own binds to the first event loop that contends it
    monkeypatch.setattr(jobs, "_starting", asyncio.Lock())
    for name in ("docs", "notes"):
        (tmp_path / name).mkdir()

    class Process:
        returncode = None

        async def wait(self):
            await asyncio.sleep(0.2)
            self.returncode = 0
            return 0

    async def spawn(*args, **kwargs):
        await asyncio.sleep(0.05)
        return Process()

    monkeypatch.setattr(jobs.asyncio, "create_subprocess_exec", spawn)
    mcp = server.build()

    async def race():
        return await asyncio.gather(
            mcp.call_tool("digest", {"folder": "docs"}),
            mcp.call_tool("digest", {"folder": "notes"}),
            return_exceptions=True,
        )

    results = run(race())
    assert not [result for result in results if isinstance(result, BaseException)], results
    replies = [text(result) for result in results]
    assert sum(reply.startswith("Busy:") for reply in replies) == 1
    outcomes = sorted(line["outcome"] for line in audit_lines(caplog))
    assert outcomes == ["busy", "finished"]


# Fix round 3 (solution analysis of 2026-11-23 11:47:01 WIB): a root is confirmed and logged as
# root:<name>, its unconfirmed reset lists the child brains, and every digest and reset writes
# exactly one audit line however it ends


@pytest.fixture
def audit(caplog):
    """(tool, brain, outcome) of every audit line the test wrote."""
    caplog.set_level(logging.INFO, logger="plugmybrain.audit")
    return lambda: [(line["tool"], line["brain"], line["outcome"]) for line in audit_lines(caplog)]


@pytest.fixture
def root_docs(started, tmp_path):
    """docs as a root: alpha and Bad.Name named by their folder, beta named b2 by its .pmb."""
    (tmp_path / "docs" / ".pmb").write_text("root\n", encoding="utf-8")
    for child, marker in (("alpha", None), ("beta", "brain b2"), ("Bad.Name", None)):
        (tmp_path / "docs" / child).mkdir()
        (tmp_path / "docs" / child / "README.md").write_text("#", encoding="utf-8")
        if marker:
            (tmp_path / "docs" / child / ".pmb").write_text(marker, encoding="utf-8")
    return started


@pytest.mark.parametrize("folder", ["mount", "C:/Users/me/Projects"])
def test_fix_r3_4_the_workspace_root_is_confirmed_by_its_host_name(
    started, tmp_path, monkeypatch, folder
):
    # The mount point is /workspace for every user, so its own name would confirm nothing
    monkeypatch.setenv("PMB_WORKSPACE", "C:/Users/me/Projects")
    (tmp_path / ".pmb").write_text("root\n", encoding="utf-8")
    given = tmp_path.as_posix() if folder == "mount" else folder
    reply = call("reset", {"folder": given, "confirm": ""})
    assert "root:projects" in reply and started == []


def test_fix_r3_5_an_unconfirmed_root_reset_lists_its_child_brains(root_docs, audit):
    reply = call("reset", {"folder": "docs", "confirm": "docs"})
    assert "Nothing was reset" in reply and root_docs == []
    assert "root:docs" in reply and "alpha" in reply and "b2" in reply
    # A child the job refuses by name is not one the reset goes through
    assert "bad.name" not in reply.lower()
    assert audit() == [("reset", "root:docs", "not confirmed")]


@pytest.mark.parametrize("confirm", ["root:docs", " ROOT:DOCS "])
def test_fix_r3_6_a_root_reset_confirmed_as_root_name_reaches_the_job(root_docs, audit, confirm):
    call("reset", {"folder": "docs", "confirm": confirm})
    assert [(job[0], job[2]) for job in root_docs] == [("reset", ("--yes",))]
    assert audit() == [("reset", "root:docs", "finished")]


def test_fix_r3_8_a_root_digest_writes_one_audit_line_naming_the_root(root_docs, audit):
    call("digest", {"folder": "docs"})
    assert audit() == [("digest", "root:docs", "finished")]


DIGEST_AND_RESET = [
    ("digest", {"folder": "docs"}),
    ("reset", {"folder": "docs", "confirm": "docs"}),
]


@pytest.mark.parametrize(("tool", "arguments"), DIGEST_AND_RESET)
def test_fix_r3_9_10_a_call_cancelled_while_waiting_writes_one_cancelled_line(
    started, monkeypatch, audit, tool, arguments
):
    # Bound to a loop on first use, so made here and used inside run()
    reached = asyncio.Event()

    async def blocked(job, seconds):
        reached.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(jobs, "wait", blocked)

    async def cancel_after_the_start():
        task = asyncio.create_task(server.build().call_tool(tool, arguments))
        await asyncio.wait_for(reached.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(cancel_after_the_start())
    assert len(started) == 1
    assert audit() == [(tool, "docs", "cancelled")]


@pytest.mark.parametrize(("tool", "arguments"), DIGEST_AND_RESET)
def test_fix_r3_11_an_error_before_the_name_writes_one_error_line(
    started, monkeypatch, audit, tool, arguments
):
    def unreadable(target):
        raise PermissionError(f"cannot read {target}")

    monkeypatch.setattr(config, "role_of", unreadable)
    with pytest.raises(ToolError):
        call(tool, arguments)
    assert started == []
    assert audit() == [(tool, "", "error")]


def test_fix_r3_12_a_job_that_fails_to_start_writes_one_error_line(started, monkeypatch, audit):
    async def unstartable(action, target, *flags):
        raise OSError("no python to run the job")

    monkeypatch.setattr(jobs, "start", unstartable)
    with pytest.raises(ToolError):
        call("digest", {"folder": "docs"})
    assert audit() == [("digest", "docs", "error")]


@pytest.mark.parametrize(
    ("folder", "code", "expected"),
    [
        ("docs", None, ("digest", "docs", "running")),
        ("docs", 2, ("digest", "docs", "failed (exit 2)")),
        ("C:/elsewhere/x", 0, ("digest", "", "refused")),
    ],
)
def test_fix_r3_f010_every_other_ending_writes_one_audit_line(
    started, monkeypatch, audit, folder, code, expected
):
    async def ends(job, seconds):
        job.process.returncode = code
        return code is not None

    monkeypatch.setattr(jobs, "wait", ends)
    call("digest", {"folder": folder})
    assert audit() == [expected]


# F-013: code_map answers from the code graph, with no Graphify process, masked before the cut


@pytest.fixture
def graph_answers(monkeypatch):
    """codegraph.ask replaced by a recorder; any subprocess would fail the test."""
    from core import codegraph

    asked = []
    answer = {"text": "answer"}

    async def ask(brain, question):
        asked.append((brain, question))
        return answer["text"]

    async def no_process(*args, **kwargs):
        raise AssertionError("code_map started a process")

    monkeypatch.setattr(codegraph, "ask", ask)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", no_process)
    return asked, answer


def test_fr_code_14_code_map_asks_the_code_graph_and_starts_no_process(graph_answers):
    asked, _ = graph_answers
    question = "where is X; rm -rf / --graph /etc/passwd"
    assert call("code_map", {"brain": "Docs", "question": question}) == "answer"
    assert call("code_map", {"brain": "docs"}) == "answer"
    assert asked == [("docs", question), ("docs", "")]


def test_fr_code_02_a_long_code_map_reply_is_cut_at_a_line_end_within_2000_tokens(graph_answers):
    _, answer = graph_answers
    answer["text"] = "\n".join(f"name_{i:05d}() (function)" for i in range(2000))
    reply = call("code_map", {"brain": "docs", "question": "name"})
    assert len(reply) <= 8000
    assert reply.endswith("Cut at 2,000 tokens. Ask a narrower question for more.")
    kept = reply.split("\n\nCut at")[0].splitlines()
    assert kept[-1].endswith("() (function)") and kept[-1].startswith("name_")


def test_nfr_sec_14_a_secret_across_the_cut_is_masked_whole(secrets, graph_answers):
    _, answer = graph_answers
    # The password starts a few characters before where the cut would fall
    answer["text"] = "x" * 7930 + PASSWORD + "\n" + "y" * 200
    reply = call("code_map", {"brain": "docs", "question": "q"})
    assert len(reply) <= 8000
    for size in range(4, len(PASSWORD) + 1):
        assert PASSWORD[:size] not in reply, size


# F-016, the wave 1 hardening (the CTO's decision of 2026-11-23)


class Hanging:
    """A job process still running until the test sets its returncode."""

    returncode = None


def test_f_016_a_plain_reset_never_joins_a_running_reset_of_everything(started, monkeypatch, audit):
    # FR-DIG-04, FR-DIG-05, NFR-SEC-13: a job is its action, folder and flags
    async def hang(action, target, *flags):
        started.append((action, str(target), flags))
        job = jobs.Job(action, str(target), Hanging(), flags)
        monkeypatch.setattr(jobs, "_current", job)
        return job

    async def waits(job, seconds):
        return not job.running

    monkeypatch.setattr(jobs, "start", hang)
    monkeypatch.setattr(jobs, "wait", waits)

    first = call("reset", {"folder": "docs", "confirm": "everything", "everything": True})
    assert "still running" in first
    plain = call("reset", {"folder": "docs", "confirm": "docs"})
    assert plain.startswith("Busy:")
    assert [job[2] for job in started] == [("--yes", "--all")]
    assert audit() == [("reset", "everything", "running"), ("reset", "docs", "busy")]

    # Once the first job ends, a plain reset starts its own, with --yes alone
    jobs.current().process.returncode = 0
    call("reset", {"folder": "docs", "confirm": "docs"})
    assert [job[2] for job in started] == [("--yes", "--all"), ("--yes",)]


def test_f_016_the_same_reset_again_keeps_waiting_on_its_own_job(started, monkeypatch):
    async def hang(action, target, *flags):
        started.append((action, str(target), flags))
        job = jobs.Job(action, str(target), Hanging(), flags)
        monkeypatch.setattr(jobs, "_current", job)
        return job

    async def waits(job, seconds):
        return False

    monkeypatch.setattr(jobs, "start", hang)
    monkeypatch.setattr(jobs, "wait", waits)
    for _ in range(2):
        assert "still running" in call("reset", {"folder": "docs", "confirm": "docs"})
    assert len(started) == 1


def test_f_016_an_unconfirmed_root_reset_whose_child_scan_fails_logs_one_error(
    root_docs, monkeypatch, audit
):
    # FR-ADM-02, NFR-SEC-13: the outcome is set only after the child scan
    real = config.Path.iterdir

    def iterdir(self):
        if self.name == "docs":
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(config.Path, "iterdir", iterdir)
    with pytest.raises(ToolError):
        call("reset", {"folder": "docs", "confirm": ""})
    assert audit() == [("reset", "root:docs", "error")]
    assert root_docs == []


@pytest.mark.slow
def test_f_016_a_brains_call_answers_while_a_status_walk_runs(started, monkeypatch):
    # FR-ADM-01: the status walk of a folder and of a root run off the event loop
    import time

    from core import manage

    def slow_walk(*args, **kwargs):
        time.sleep(5)
        raise RuntimeError("walk ended")

    async def found():
        return [("docs", 1)]

    monkeypatch.setattr(manage, "_on_disk", slow_walk)
    monkeypatch.setattr(config, "children", slow_walk)
    monkeypatch.setattr(retrieve, "brains", found)
    assert brains_during("status", {"folder": "docs"}) < 2.0
    (config.WORKSPACE / "docs" / ".pmb").write_text("root\n", encoding="utf-8")
    assert brains_during("status", {"folder": "docs"}) < 2.0


@pytest.mark.slow
def test_f_016_a_brains_call_answers_while_an_unconfirmed_root_reset_walks(root_docs, monkeypatch):
    # FR-ADM-02: the child walk of an unconfirmed root reset runs off the event loop
    import time

    def slow_walk(*args, **kwargs):
        time.sleep(5)
        return []

    async def found():
        return [("docs", 1)]

    monkeypatch.setattr(config, "children", slow_walk)
    monkeypatch.setattr(retrieve, "brains", found)
    assert brains_during("reset", {"folder": "docs", "confirm": ""}) < 2.0


def brains_during(tool: str, arguments: dict) -> float:
    """Seconds a `brains` call took when made while `tool` was still walking."""
    import time

    async def scenario():
        built = server.build()
        slow = asyncio.create_task(built.call_tool(tool, arguments))
        await asyncio.sleep(0.3)
        started = time.monotonic()
        reply = await asyncio.wait_for(built.call_tool("brains", {}), timeout=4)
        took = time.monotonic() - started
        assert not slow.done(), "the walk ended before brains answered"
        assert "docs" in text(reply)
        await asyncio.gather(slow, return_exceptions=True)
        return took

    return run(scenario())


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("reset", {"folder": "docs", "confirm": "x" * 65}),
        ("reset", {"folder": "f" * 1025}),
        ("digest", {"folder": "docs", "wait_seconds": 601}),
        ("digest", {"folder": "docs", "wait_seconds": -1}),
    ],
)
def test_f_016_a_call_refused_at_argument_validation_logs_one_refused_line(
    started, audit, tool, arguments
):
    # NFR-SEC-13, the case its row does not check
    with pytest.raises(ToolError):
        call(tool, arguments)
    assert audit() == [(tool, "", "refused")]
    assert started == []


def test_f_016_a_reset_that_raises_inside_the_tool_logs_one_error_line(started, monkeypatch, audit):
    def broken(target):
        raise OSError("disk gone")

    monkeypatch.setattr(config, "resolve_folder", broken)
    with pytest.raises(ToolError):
        call("reset", {"folder": "docs", "confirm": "docs"})
    assert audit() == [("reset", "", "error")]


def test_f_016_a_bad_read_tool_argument_writes_no_audit_line(searched, audit):
    with pytest.raises(ToolError):
        call("recall", {"query": "q", "brain": "docs", "top_k": 0})
    assert audit() == []


def test_f_016_each_child_brain_is_named_once(started, tmp_path):
    # FR-ADM-02, item 1 of the routing of 2026-11-23 21:11:08 WIB
    root = tmp_path / "qa-root"
    for child, marker in (("qa-self", None), ("qa-alpha", None), ("aaa-claim", "brain qa-self")):
        (root / child).mkdir(parents=True)
        (root / child / "note.md").write_text("#", encoding="utf-8")
        if marker:
            (root / child / ".pmb").write_text(marker, encoding="utf-8")
    (root / ".pmb").write_text("root", encoding="utf-8")
    reply = call("reset", {"folder": "qa-root", "confirm": ""})
    listed = reply.split("each child brain: ", 1)[1].split(".")[0]
    assert sorted(listed.split(", ")) == ["qa-alpha", "qa-self"]
    assert started == []
