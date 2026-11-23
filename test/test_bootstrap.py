# Setup (F-005): .env created once with a random password and never read again but for the port,
# Claude Code, Codex and opencode wired to that port without losing their other entries, and the
# /pmb-* commands installed. The claude CLI is stubbed and every home folder is a temporary one.
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from core import bootstrap

EXAMPLE = bootstrap.ENV_EXAMPLE
SECRET = "qa-marker-secret"
UNREACHABLE = (
    "PlugMyBrain is not running. Start it with `docker compose up -d` in the plugmybrain "
    "checkout, with Docker running, then try again."
)


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """A test checkout's .env, holding a port and two values setup must never copy anywhere."""

    def write(port_line: str | None = "MCP_PUBLISH_PORT=9123") -> Path:
        path = tmp_path / "checkout" / ".env"
        path.parent.mkdir(exist_ok=True)
        lines = [f"DB_PASSWORD={SECRET}", f"EMBEDDING_API_KEY={SECRET}-key"]
        if port_line is not None:
            lines.append(port_line)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        monkeypatch.setattr(bootstrap, "ENV", path)
        return path

    return write


@pytest.fixture
def claude(monkeypatch):
    """The claude CLI, stubbed: records every call, and answers `mcp get` with `registered`."""
    state = {"registered": None, "calls": []}

    def run(*command):
        state["calls"].append(list(command))
        verb = command[2]
        if verb == "get":
            if state["registered"] is None:
                return subprocess.CompletedProcess(command, 1, "", "No MCP server found")
            return subprocess.CompletedProcess(command, 0, f"  URL: {state['registered']}\n", "")
        if verb == "add":
            state["registered"] = command[-1]
        if verb == "remove":
            state["registered"] = None
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(
        bootstrap.shutil, "which", lambda name: "claude" if name == "claude" else None
    )
    monkeypatch.setattr(bootstrap, "_run", run)
    return state


def written(home: Path) -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in home.rglob("*") if path.is_file())


# FR-SET-01 and NFR-SEC-15: .env is created from the example, once


def test_nfr_sec_15_setup_creates_env_with_a_random_password(tmp_path):
    env = tmp_path / ".env"
    assert bootstrap.create_env(env, EXAMPLE) is True

    text = env.read_text(encoding="utf-8")
    [password] = re.findall(r"^DB_PASSWORD=(.*)$", text, flags=re.MULTILINE)
    assert len(password) >= 32 and re.fullmatch(r"[A-Za-z0-9_-]{43}", password)
    # Every other line is the example's own
    example = EXAMPLE.read_text(encoding="utf-8")
    assert text.replace(f"DB_PASSWORD={password}", "DB_PASSWORD=") == example


def test_nfr_sec_15_two_setups_never_share_a_password(tmp_path):
    for name in ("a", "b"):
        bootstrap.create_env(tmp_path / name, EXAMPLE)
    assert (tmp_path / "a").read_text("utf-8") != (tmp_path / "b").read_text("utf-8")


def test_fr_set_01_an_existing_env_is_left_unchanged_and_never_opened(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_bytes(b"DB_PASSWORD=mine\r\nWHATEVER=1\r\n")
    before = env.read_bytes()

    def forbidden(*args, **kwargs):
        raise AssertionError("setup opened an existing .env")

    monkeypatch.setattr(bootstrap, "open", forbidden, raising=False)
    monkeypatch.setattr(bootstrap.os, "open", forbidden)
    assert bootstrap.create_env(env, EXAMPLE) is False
    assert env.read_bytes() == before


def test_fr_set_01_an_env_that_is_a_dangling_link_is_not_written_through(tmp_path):
    env = tmp_path / ".env"
    env.symlink_to(tmp_path / "elsewhere" / "target")
    assert bootstrap.create_env(env, EXAMPLE) is False
    assert not (tmp_path / "elsewhere").exists()


def test_fr_set_01_an_example_without_a_password_line_creates_nothing(tmp_path):
    example = tmp_path / "example"
    example.write_text("PMB_WORKSPACE=\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="DB_PASSWORD"):
        bootstrap.create_env(tmp_path / ".env", example)
    assert not (tmp_path / ".env").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX mode bits")
def test_nfr_sec_15_the_new_env_is_readable_by_its_owner_only(tmp_path):
    bootstrap.create_env(tmp_path / ".env", EXAMPLE)
    assert (tmp_path / ".env").stat().st_mode & 0o077 == 0


def test_nfr_sec_15_the_first_run_creates_env_prints_no_password_and_wires_nothing(
    tmp_path, monkeypatch, capsys
):
    env = tmp_path / ".env"
    monkeypatch.setattr(bootstrap, "ENV", env)

    def no_setup(*args, **kwargs):
        raise AssertionError("the first run wired agents")

    monkeypatch.setattr(bootstrap, "setup", no_setup)
    assert bootstrap.main() == 0

    [password] = re.findall(r"^DB_PASSWORD=(.*)$", env.read_text("utf-8"), flags=re.MULTILINE)
    out = capsys.readouterr()
    assert password not in out.out + out.err
    assert "created:   .env" in out.out


# NFR-SEC-17: the port is the one value read, an integer from 1 to 65535


@pytest.mark.parametrize(
    ("line", "port"),
    [
        (None, 9000),
        ("MCP_PUBLISH_PORT=", 9000),
        ("# MCP_PUBLISH_PORT=9100", 9000),
        ("MCP_PUBLISH_PORT=9100", 9100),
        ("MCP_PUBLISH_PORT = 9100", 9100),
        ('MCP_PUBLISH_PORT="9100"', 9100),
        ("MCP_PUBLISH_PORT='9100'", 9100),
        ("MCP_PUBLISH_PORT=9100 # another app owns 9000", 9100),
        ("MCP_PUBLISH_PORT=1", 1),
        ("MCP_PUBLISH_PORT=65535", 65535),
    ],
)
def test_nfr_sec_17_the_port_is_read_from_env(env_file, line, port):
    assert bootstrap.publish_port(env_file(line)) == port


@pytest.mark.parametrize(
    "value", ['9000"', "0", "65536", "-1", "abc", "90.5", "9 000", "٩٠٠٠", "0x2328"]
)
def test_nfr_sec_17_a_port_that_is_not_1_to_65535_is_refused_without_echoing_it(env_file, value):
    with pytest.raises(SystemExit) as refused:
        bootstrap.publish_port(env_file(f"MCP_PUBLISH_PORT={value}"))
    assert "MCP_PUBLISH_PORT" in str(refused.value)
    assert value not in str(refused.value) or value in ("0", "1")


def test_nfr_sec_17_a_refused_port_changes_no_agent(env_file, claude, tmp_path):
    env_file('MCP_PUBLISH_PORT=9000"')
    home = tmp_path / "home"
    with pytest.raises(SystemExit):
        bootstrap.setup(home=home)
    assert claude["calls"] == []
    assert not home.exists()


# FR-SET-12, NFR-SEC-17 and NFR-SEC-13: every agent wired to that port, and nothing else


def test_fr_set_12_every_agent_is_wired_to_the_port_in_env(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    report = bootstrap.setup(home=home)

    url = "http://127.0.0.1:9123/mcp"
    assert [
        "claude",
        "mcp",
        "add",
        "--transport",
        "http",
        "--scope",
        "user",
        "plugmybrain",
        url,
    ] in claude["calls"]
    codex = tomllib.loads((home / ".codex" / "config.toml").read_text("utf-8"))
    assert codex["mcp_servers"]["plugmybrain"]["url"] == url
    opencode = json.loads((home / ".config" / "opencode" / "opencode.json").read_text("utf-8"))
    assert opencode["mcp"]["plugmybrain"] == {"type": "remote", "url": url}
    assert report.warnings == []
    assert len(report.wired) == 3


def test_fr_set_12_an_unset_port_wires_9000(env_file, claude, tmp_path):
    env_file(None)
    home = tmp_path / "home"
    bootstrap.setup(home=home)
    assert claude["registered"] == "http://127.0.0.1:9000/mcp"
    assert "http://127.0.0.1:9000/mcp" in (home / ".codex" / "config.toml").read_text("utf-8")


def test_nfr_sec_17_no_secret_and_no_auto_approve_reaches_any_agent(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    bootstrap.setup(home=home)

    everything = written(home) + json.dumps(claude["calls"])
    assert SECRET not in everything
    codex = tomllib.loads((home / ".codex" / "config.toml").read_text("utf-8"))
    table = codex["mcp_servers"]["plugmybrain"]
    assert set(table) <= {"url", "startup_timeout_sec", "tool_timeout_sec", "tools"}
    # Fix 2 adds approval settings; every one of them may only make Codex ask
    for tool in table.get("tools", {}).values():
        assert tool == {"approval_mode": "prompt"}
    opencode = json.loads((home / ".config" / "opencode" / "opencode.json").read_text("utf-8"))
    assert set(opencode["mcp"]["plugmybrain"]) == {"type", "url"}
    permission = opencode.get("permission", {})
    assert all(
        value != "allow" for key, value in permission.items() if key.startswith("plugmybrain")
    )
    for word in ("approve", "allow", "trust", "permission"):
        assert word not in json.dumps(claude["calls"]).lower()


def test_fr_set_02_a_second_setup_leaves_every_agent_unchanged(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    bootstrap.setup(home=home)
    codex = (home / ".codex" / "config.toml").read_bytes()
    opencode = (home / ".config" / "opencode" / "opencode.json").read_bytes()
    adds = sum(call[2] == "add" for call in claude["calls"])

    report = bootstrap.setup(home=home)

    assert (home / ".codex" / "config.toml").read_bytes() == codex
    assert (home / ".config" / "opencode" / "opencode.json").read_bytes() == opencode
    assert sum(call[2] == "add" for call in claude["calls"]) == adds
    assert all(line.endswith("(unchanged)") for line in report.wired)


def test_fr_set_12_a_changed_port_moves_every_agent(env_file, claude, tmp_path):
    home = tmp_path / "home"
    env_file("MCP_PUBLISH_PORT=9123")
    bootstrap.setup(home=home)
    env_file("MCP_PUBLISH_PORT=9555")
    bootstrap.setup(home=home)

    url = "http://127.0.0.1:9555/mcp"
    assert claude["registered"] == url
    assert ["claude", "mcp", "remove", "--scope", "user", "plugmybrain"] in claude["calls"]
    codex_text = (home / ".codex" / "config.toml").read_text("utf-8")
    assert tomllib.loads(codex_text)["mcp_servers"]["plugmybrain"]["url"] == url
    assert codex_text.count("[mcp_servers.plugmybrain]") == 1
    opencode = json.loads((home / ".config" / "opencode" / "opencode.json").read_text("utf-8"))
    assert opencode["mcp"]["plugmybrain"]["url"] == url


def test_fr_set_01_without_the_claude_cli_setup_names_the_command_to_run(
    env_file, monkeypatch, tmp_path
):
    env_file("MCP_PUBLISH_PORT=9123")
    monkeypatch.setattr(bootstrap.shutil, "which", lambda name: None)
    report = bootstrap.setup(home=tmp_path / "home")
    [warning] = report.warnings
    assert (
        "claude mcp add --transport http --scope user plugmybrain http://127.0.0.1:9123/mcp"
        in warning
    )
    assert len(report.wired) == 2


def test_nfr_sec_17_codex_keeps_every_other_line_when_its_table_is_appended(
    env_file, claude, tmp_path
):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    config = home / ".codex" / "config.toml"
    config.parent.mkdir(parents=True)
    original = (
        'model = "o4"\n\n[mcp_servers.other]\ncommand = "npx"\nargs = ["-y", "other"]\n\n'
        '[profiles.work]\napproval_policy = "on-request"'
    )
    config.write_text(original, encoding="utf-8")

    bootstrap.setup(home=home)

    text = config.read_text("utf-8")
    assert text.startswith(original)
    parsed = tomllib.loads(text)
    assert parsed["mcp_servers"]["other"] == {"command": "npx", "args": ["-y", "other"]}
    assert parsed["profiles"]["work"] == {"approval_policy": "on-request"}
    assert parsed["mcp_servers"]["plugmybrain"]["url"] == "http://127.0.0.1:9123/mcp"


def test_nfr_sec_17_codex_updates_only_the_url_of_its_own_table(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    config = home / ".codex" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        '[mcp_servers.plugmybrain]\nurl = "http://127.0.0.1:9000/mcp"\ntool_timeout_sec = 300\n\n'
        '[mcp_servers.other]\nurl = "http://127.0.0.1:7000/mcp"\n',
        encoding="utf-8",
    )
    bootstrap.setup(home=home)
    parsed = tomllib.loads(config.read_text("utf-8"))
    assert parsed["mcp_servers"]["plugmybrain"]["url"] == "http://127.0.0.1:9123/mcp"
    assert parsed["mcp_servers"]["plugmybrain"]["tool_timeout_sec"] == 300
    assert parsed["mcp_servers"]["other"] == {"url": "http://127.0.0.1:7000/mcp"}


def test_nfr_sec_17_an_opencode_json_with_two_other_servers_keeps_both(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    original = {
        "$schema": "https://opencode.ai/config.json",
        "theme": "dark",
        "mcp": {
            "github": {"type": "local", "command": ["gh-mcp"], "enabled": True},
            "search": {"type": "remote", "url": "https://search.example/mcp"},
        },
    }
    path.write_text(json.dumps(original), encoding="utf-8")

    bootstrap.setup(home=home)

    merged = json.loads(path.read_text("utf-8"))
    assert merged["mcp"]["github"] == original["mcp"]["github"]
    assert merged["mcp"]["search"] == original["mcp"]["search"]
    assert merged["$schema"] == original["$schema"] and merged["theme"] == "dark"
    assert merged["mcp"]["plugmybrain"] == {"type": "remote", "url": "http://127.0.0.1:9123/mcp"}


def test_fr_set_04_the_mcp_servers_shape_is_kept_when_it_exists(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"mcp": {"servers": {"other": {"type": "remote", "url": "x"}}}}), "utf-8"
    )

    bootstrap.setup(home=home)

    merged = json.loads(path.read_text("utf-8"))
    assert set(merged["mcp"]) == {"servers"}
    assert merged["mcp"]["servers"]["plugmybrain"]["url"] == "http://127.0.0.1:9123/mcp"
    assert merged["mcp"]["servers"]["other"] == {"type": "remote", "url": "x"}


def test_fr_set_04_an_existing_entry_keeps_its_own_keys(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"mcp": {"plugmybrain": {"type": "remote", "url": "old", "enabled": False}}}),
        "utf-8",
    )
    bootstrap.setup(home=home)
    entry = json.loads(path.read_text("utf-8"))["mcp"]["plugmybrain"]
    assert entry == {"type": "remote", "url": "http://127.0.0.1:9123/mcp", "enabled": False}


@pytest.mark.parametrize("name", ["opencode.json", "opencode.jsonc"])
def test_nfr_sec_17_an_opencode_file_with_comments_is_left_untouched(
    env_file, claude, tmp_path, name
):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / name
    path.parent.mkdir(parents=True)
    original = '{\n  // my servers\n  "mcp": {}\n}\n'
    path.write_text(original, encoding="utf-8")

    report = bootstrap.setup(home=home)

    assert path.read_text("utf-8") == original
    assert any("comments" in warning and "by hand" in warning for warning in report.warnings)
    assert not (home / ".config" / "opencode" / "opencode.json").exists() or name == "opencode.json"


# FR-SET-04 and FR-SET-02: the commands land where each agent reads them, and retired ones go


def test_fr_set_04_the_commands_are_installed_into_all_three_agents(tmp_path):
    home = tmp_path / "home"
    for directory in (
        home / ".claude" / "commands",
        home / ".codex" / "prompts",
        home / ".config" / "opencode" / "commands",
    ):
        directory.mkdir(parents=True)
        (directory / "pmb-retired.md").write_text("#", encoding="utf-8")
        (directory / "mine.md").write_text("#", encoding="utf-8")

    report = bootstrap.setup(home=home, wire=False)

    shipped = {path.name for path in bootstrap.COMMANDS.glob("pmb*.md")}
    assert len(shipped) == 9
    for directory in (
        home / ".claude" / "commands",
        home / ".codex" / "prompts",
        home / ".config" / "opencode" / "commands",
    ):
        names = {path.name for path in directory.iterdir()}
        assert names == shipped | {"mine.md"}
        for name in shipped:
            assert (directory / name).read_bytes() == (bootstrap.COMMANDS / name).read_bytes()
    assert len(report.removed) == 3


# FR-SET-08: every command that calls the server names the step that brings it back


@pytest.mark.parametrize("path", sorted(bootstrap.COMMANDS.glob("pmb*.md")), ids=lambda p: p.stem)
def test_fr_set_08_a_command_that_calls_the_server_says_how_to_bring_it_back(path):
    text = path.read_text(encoding="utf-8")
    calls_the_server = "`plugmybrain` MCP server" in text
    assert calls_the_server == (path.stem != "pmb-memory-no-digest")
    if calls_the_server:
        assert UNREACHABLE in text
        assert "reply with only this line and stop" in text


def test_the_setup_script_runs_on_the_host_python_with_no_packages(tmp_path):
    # Any Python 3.10 or later, standard library only: import it with -I and no site packages
    done = subprocess.run(
        # -S: no site-packages; -E: no PYTHONPATH. The checkout itself is on the path as cwd
        [sys.executable, "-E", "-S", "-c", "import core.bootstrap"],
        cwd=bootstrap.config.REPO_ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": ""},
    )
    assert done.returncode == 0, done.stderr


# The fix round from the solution analysis of 2026-11-22 22:22:47 WIB. Each test fails until
# its fix lands; the numbers are the analysis's own


def test_fix_10_stale_commands_are_only_the_pmb_dash_namespace(tmp_path):
    for name in ("pmbnotes.md", "pmb-old.md", "pmb-recall.md", "mine.md"):
        (tmp_path / name).write_text("#", encoding="utf-8")
    stale = bootstrap.stale_commands(tmp_path, keep={"pmb-recall.md"})
    assert [path.name for path in stale] == ["pmb-old.md"]


def test_fix_2_opencode_1_asks_before_reset_and_digest_and_keeps_everything_else(
    env_file, claude, tmp_path
):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    others = {
        "github": {"type": "local", "command": ["gh-mcp"]},
        "search": {"type": "remote", "url": "https://search.example/mcp"},
    }
    path.write_text(json.dumps({"mcp": others, "permission": {"*": "allow"}}), "utf-8")

    bootstrap.setup(home=home)
    first = path.read_bytes()
    merged = json.loads(first)

    assert {name: merged["mcp"][name] for name in others} == others
    permission = merged["permission"]
    assert list(permission)[0] == "*" and permission["*"] == "allow"
    assert set(list(permission)[1:]) == {"plugmybrain_reset", "plugmybrain_digest"}
    assert permission["plugmybrain_reset"] == permission["plugmybrain_digest"] == "ask"

    bootstrap.setup(home=home)
    assert path.read_bytes() == first


def test_fix_2_a_bare_string_opencode_permission_becomes_the_star_rule(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"permission": "allow"}), "utf-8")

    bootstrap.setup(home=home)

    permission = json.loads(path.read_text("utf-8"))["permission"]
    assert permission == {"*": "allow", "plugmybrain_reset": "ask", "plugmybrain_digest": "ask"}


def test_fix_2_opencode_2_gets_ask_rules_and_never_an_allow(env_file, claude, tmp_path):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    path = home / ".config" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"mcp": {"servers": {}}}), "utf-8")

    bootstrap.setup(home=home)

    rules = json.loads(path.read_text("utf-8")).get("permissions", [])
    for action in ("plugmybrain_reset", "plugmybrain_digest"):
        assert {"action": action, "resource": "*", "effect": "ask"} in rules
    assert not any(rule.get("effect") == "allow" for rule in rules)


def test_fix_2_codex_prompts_before_reset_and_digest_and_keeps_every_other_table(
    env_file, claude, tmp_path
):
    env_file("MCP_PUBLISH_PORT=9123")
    home = tmp_path / "home"
    config = home / ".codex" / "config.toml"
    config.parent.mkdir(parents=True)
    original = '[mcp_servers.other]\ncommand = "npx"\n\n[profiles.work]\nmodel = "o4"\n'
    config.write_text(original, encoding="utf-8")

    report = bootstrap.setup(home=home)

    text = config.read_text("utf-8")
    assert text.startswith(original)
    tools = tomllib.loads(text)["mcp_servers"]["plugmybrain"].get("tools", {})
    prompted = {name: tool.get("approval_mode") for name, tool in tools.items()}
    if prompted != {"reset": "prompt", "digest": "prompt"}:
        # The analysis allows a WARNING naming the line to add by hand instead
        assert any("approval_mode" in warning for warning in report.warnings), prompted


@pytest.mark.parametrize("name", ["pmb-reset.md", "pmb-recall.md", "pmb-code.md", "pmb-map.md"])
def test_fix_1_4_a_command_takes_the_brain_from_status_not_the_folder_name(name):
    # The brain may be named in .pmb, so the folder's own name is not the brain's name
    text = (bootstrap.COMMANDS / name).read_text(encoding="utf-8")
    assert "memory:" in text, name
    assert "name lowercased" not in text, name


def test_fix_r3_16_pmb_reset_steps_1_to_3_cover_a_root():
    # Fix round 3: a root has no memory: line, so the first reset names its children and the
    # root:<name> confirm value, and the confirmed reset passes exactly that value
    text = (bootstrap.COMMANDS / "pmb-reset.md").read_text(encoding="utf-8")
    one, two, three = (text[text.index(f"\n{n}. ") : text.index(f"\n{n + 1}. ")] for n in (1, 2, 3))
    assert "root" in one and "child" in one and "root:<name>" in one
    assert "root" in two and "child" in two
    assert any("root" in line and "confirm" in line for line in three.splitlines())


@pytest.mark.skipif(sys.platform != "win32", reason="the ACL step runs on Windows only")
def test_fix_5_on_windows_the_new_env_is_readable_by_the_current_user_only(tmp_path):
    env = tmp_path / ".env"
    bootstrap.create_env(env, EXAMPLE)
    listing = subprocess.run(
        ["icacls", str(env)], capture_output=True, text=True, errors="replace"
    ).stdout
    entries = [line.strip() for line in listing.splitlines()[:-2] if ":" in line]
    entries = [entry.replace(str(env), "").strip() for entry in entries]
    user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}".lower()
    assert entries and all(entry.lower().startswith(user + ":") for entry in entries), entries
    assert not any("(I)" in entry for entry in entries), entries


@pytest.mark.skipif(sys.platform != "win32", reason="the ACL step runs on Windows only")
def test_fix_5_a_failed_acl_step_leaves_no_env_and_stops(tmp_path, monkeypatch):
    def failing(command, *args, **kwargs):
        if "icacls" in str(command[0]).lower():
            if kwargs.get("check"):
                raise subprocess.CalledProcessError(5, command, "", "Access is denied.")
            return subprocess.CompletedProcess(command, 5, "", "Access is denied.")
        raise AssertionError(f"unexpected command {command}")

    monkeypatch.setattr(bootstrap.subprocess, "run", failing)
    env = tmp_path / ".env"
    with pytest.raises(SystemExit):
        bootstrap.create_env(env, EXAMPLE)
    assert not env.exists()
