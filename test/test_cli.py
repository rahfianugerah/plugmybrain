# Graphify inside a digest: an argument list with no shell, a timeout that kills it and frees
# the job, and a report that quotes the real error (NFR-SEC-16, FR-CODE-13).
import asyncio
import os
import subprocess
import sys
import time

import pytest

from core import cli, config, jobs


@pytest.fixture
def mapped(monkeypatch, tmp_path):
    """A folder to map, with graph/ and the vault under tmp_path, and Graphify found."""
    monkeypatch.setattr(config, "GRAPH_DIR", tmp_path / "graph")
    monkeypatch.setattr(config, "DOCS", tmp_path / "vault")
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/local/bin/graphify")
    target = tmp_path / "project"
    target.mkdir()
    return target


def fake_graphify(monkeypatch, outcomes):
    """Replace subprocess.run with one that answers each Graphify step from `outcomes`."""
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        step = args[1]
        code, output = outcomes.get(step, (0, b""))
        if step == "cluster-only" and code == 0:
            report = config.graph_path("project", "graphify-out", "GRAPH_REPORT.md")
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("# report", encoding="utf-8")
        return subprocess.CompletedProcess(args, code, stdout=output)

    monkeypatch.setattr(cli.subprocess, "run", run)
    return calls


def test_nfr_sec_16_graphify_runs_from_an_argument_list_with_its_flags(monkeypatch, mapped):
    calls = fake_graphify(monkeypatch, {})
    report = cli.map_code(mapped)

    (extract, extract_kwargs), (cluster, cluster_kwargs) = calls
    out = str(config.graph_path("project"))
    assert extract == [
        "/usr/local/bin/graphify",
        "extract",
        str(mapped),
        "--code-only",
        "--out",
        out,
        *cli._excludes(),
    ]
    assert cluster == ["/usr/local/bin/graphify", "cluster-only", out, "--no-label", "--no-viz"]
    for kwargs in (extract_kwargs, cluster_kwargs):
        assert kwargs.get("shell") is not True
        assert kwargs["timeout"] == cli.GRAPHIFY_TIMEOUT == 600
    assert report.endswith("GRAPH_REPORT.md")


def test_nfr_sec_16_a_hung_graphify_is_killed_at_the_timeout_and_reported(monkeypatch):
    monkeypatch.setattr(cli, "GRAPHIFY_TIMEOUT", 2)
    started = time.monotonic()
    # The interpreter itself as the hung step: a Windows .exe launcher would leave its child
    error = cli._graphify(sys.executable, "-c", "import time; print('working'); time.sleep(120)")
    assert time.monotonic() - started < 30
    assert error.startswith("graphify -c ran past 2s and was killed")


@pytest.mark.parametrize("step", ["extract", "cluster-only"])
def test_fr_code_13_a_graphify_failure_is_quoted_in_the_report(monkeypatch, mapped, step):
    (mapped / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")
    error = b"Traceback:\nPermissionError: [Errno 13] Permission denied: 'src'\n"
    fake_graphify(monkeypatch, {step: (2, error)})

    report = cli.map_code(mapped)

    assert report.startswith(f"failed, graphify {step} exited 2")
    assert "PermissionError: [Errno 13] Permission denied: 'src'" in report
    assert "no source files" not in report


def test_fr_code_13_an_empty_graph_over_an_unreadable_folder_quotes_the_os_error(
    monkeypatch, mapped
):
    (mapped / "src").mkdir()
    (mapped / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    fake_graphify(monkeypatch, {"extract": (1, b"[graphify extract] graph is empty\n")})
    walk = cli.os.walk

    def unreadable(top, onerror=None, **kwargs):
        for entry in walk(top, onerror=onerror, **kwargs):
            # os.walk without onerror skips what it cannot read, as kept_out's walk does
            if entry[0].endswith("src") and onerror:
                onerror(PermissionError(13, "Permission denied", entry[0]))
            yield entry

    monkeypatch.setattr(cli.os, "walk", unreadable)
    report = cli.map_code(mapped)

    assert report.startswith("failed, graphify extract exited 1")
    assert "Permission denied" in report
    assert "no source files" not in report


def test_fr_code_13_a_folder_of_markdown_only_reports_no_source(monkeypatch, mapped):
    (mapped / "README.md").write_text("#", encoding="utf-8")
    fake_graphify(monkeypatch, {"extract": (1, b"[graphify extract] graph is empty\n")})
    assert cli.map_code(mapped) == "none, no source files found"


def test_fr_code_13_an_empty_graph_over_a_folder_holding_source_is_not_no_source(
    monkeypatch, mapped
):
    # Graphify skips every file, as with an unreadable file or an ignore file excluding *.py
    (mapped / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")
    fake_graphify(monkeypatch, {"extract": (1, b"[graphify extract] graph is empty\n")})
    assert "no source files" not in cli.map_code(mapped)


def test_fr_code_13_graphify_missing_is_said_plainly(monkeypatch, mapped):
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert cli.map_code(mapped) == "skipped, graphify is not installed here"


def test_nfr_sec_16_a_job_holds_the_lock_while_it_runs_and_frees_it_when_it_ends(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(jobs, "LOG", tmp_path / "job.log")
    monkeypatch.setattr(jobs, "_current", None)
    real_exec = asyncio.create_subprocess_exec

    async def short(program, *args, **kwargs):
        # The job's own process, standing in for `python -m core.cli`: it ends after a second
        return await real_exec(sys.executable, "-c", "import time; time.sleep(1)", **kwargs)

    monkeypatch.setattr(jobs.asyncio, "create_subprocess_exec", short)

    async def scenario():
        first = await jobs.start("digest", tmp_path)
        with pytest.raises(RuntimeError, match="still running"):
            await jobs.start("digest", tmp_path)
        assert await jobs.wait(first, 30)
        second = await jobs.start("digest", tmp_path)
        await jobs.wait(second, 30)
        return first, second

    first, second = asyncio.run(scenario())
    assert first.outcome == "finished" and second.outcome == "finished"


# The fix round from the solution analysis of 2026-11-22 22:22:47 WIB


def test_fix_9_the_job_process_masks_a_secret_in_what_it_prints(app, tmp_path):
    marker = "qamarkerpassword0123456789"
    missing = tmp_path / marker / "folder"
    done = subprocess.run(
        [sys.executable, "-m", "core.cli", "digest", str(missing)],
        cwd=app,
        env={
            **{k: v for k, v in os.environ.items() if not k.startswith("DB_")},
            "PYTHONPATH": str(app),
            "DB_PASSWORD": marker,
        },
        capture_output=True,
        text=True,
        errors="replace",
    )
    output = done.stdout + done.stderr
    assert "not a directory" in output
    assert marker not in output and "[DB_PASSWORD]" in output


def test_fix_7_two_concurrent_starts_spawn_exactly_one_process(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "LOG", tmp_path / "job.log")
    monkeypatch.setattr(jobs, "_current", None)
    spawned = []

    class Running:
        returncode = None

        async def wait(self):
            return 0

    async def slow_spawn(*args, **kwargs):
        spawned.append(args)
        await asyncio.sleep(0.05)
        return Running()

    monkeypatch.setattr(jobs.asyncio, "create_subprocess_exec", slow_spawn)

    async def both():
        return await asyncio.gather(
            jobs.start("digest", tmp_path / "a"),
            jobs.start("digest", tmp_path / "b"),
            return_exceptions=True,
        )

    results = asyncio.run(both())
    assert len(spawned) == 1
    assert sum(isinstance(result, RuntimeError) for result in results) == 1
