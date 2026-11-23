# One-time host setup: creates .env, wires Claude Code, Codex and opencode to the server, and
# installs the /pmb-* commands. Standard library only, so any Python 3.10 or later runs it:
#
#   python -m core.bootstrap
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from core import config

SERVER = "plugmybrain"
COMMANDS = config.REPO_ROOT / "commands"
ENV = config.REPO_ROOT / ".env"
ENV_EXAMPLE = config.REPO_ROOT / ".env.example"
PORT_KEY = "MCP_PUBLISH_PORT"
DEFAULT_PORT = 9000
CODEX_TABLE = f"[mcp_servers.{SERVER}]"
# The tools that delete memory or spend on embeddings: every agent setup wires asks before them
ASK_FIRST = ("reset", "digest")

# Each agent's files, under the home folder.
# ponytail: default homes only; honour CODEX_HOME and XDG_CONFIG_HOME once a user moves them
CLAUDE_COMMANDS = Path(".claude", "commands")
CODEX_CONFIG = Path(".codex", "config.toml")
CODEX_PROMPTS = Path(".codex", "prompts")
OPENCODE = Path(".config", "opencode")


@dataclass
class SetupReport:
    """What setup wired, installed and removed, and what it left for the user to do."""

    wired: list[str] = field(default_factory=list)
    installed: list[Path] = field(default_factory=list)
    removed: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _owner_only(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def create_env(env: Path, example: Path) -> bool:
    """Create `.env` from the example with a random DB_PASSWORD; False when one already exists."""
    if os.path.lexists(env):
        return False
    text, count = re.subn(
        r"^DB_PASSWORD=.*$",
        # 32 random bytes, 43 URL-safe characters, never printed
        lambda _: f"DB_PASSWORD={secrets.token_urlsafe(32)}",
        example.read_text(encoding="utf-8"),
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise SystemExit(f"{example.name} has no DB_PASSWORD line, so .env was not created.")
    try:
        # Exclusive, so an existing .env is never replaced, even in a race. Owner-only: the 0o600
        # mode applies on POSIX; Windows ignores it, so icacls sets the ACL there instead
        with open(env, "x", encoding="utf-8", newline="\n", opener=_owner_only) as handle:
            # Before the password is written, so it never sits under an inherited ACL
            if os.name == "nt" and not _owner_acl(env):
                handle.close()
                env.unlink()
                raise SystemExit(
                    f"icacls could not make {env.name} readable by your account alone, so it was "
                    "not created. Run python -m core.bootstrap again from your own account."
                )
            handle.write(text)
    except FileExistsError:
        return False
    return True


def _owner_acl(path: Path) -> bool:
    """Windows: drop every inherited entry on `path` and give the current user full control."""
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}:F"
    try:
        return _run("icacls", str(path), "/inheritance:r", "/grant:r", user).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def publish_port(env: Path) -> int:
    """MCP_PUBLISH_PORT from `.env`, the one value setup reads there; 9000 when it is unset."""
    value = ""
    # Every other line is passed over and kept nowhere: it may hold a password or a key
    with env.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            key, separator, rest = line.partition("=")
            if separator and key.strip() == PORT_KEY:
                value = rest.strip()
    if value[:1] in ('"', "'") and len(value) > 1 and value.endswith(value[0]):
        value = value[1:-1]
    else:
        value = value.split(" #", 1)[0].strip()
    if not value:
        return DEFAULT_PORT
    if not (value.isascii() and value.isdigit() and 1 <= int(value) <= 65535):
        # The value is never echoed, in case something other than a port was pasted there
        raise SystemExit(
            f"{PORT_KEY} in .env must be a whole number from 1 to 65535. "
            "Fix it, then run python -m core.bootstrap again."
        )
    return int(value)


def mcp_url(port: int) -> str:
    """The one address setup writes into any agent: loopback, the published port, /mcp."""
    return f"http://127.0.0.1:{port}/mcp"


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command), capture_output=True, encoding="utf-8", errors="replace", timeout=60
    )


def _wire_claude(report: SetupReport, url: str) -> None:
    """Register the server through Claude Code's own CLI, so its config format stays its own."""
    claude = shutil.which("claude")
    add = ["mcp", "add", "--transport", "http", "--scope", "user", SERVER, url]
    if claude is None:
        report.warnings.append(f"claude is not on PATH. Run: claude {' '.join(add)}")
        return
    try:
        current = _run(claude, "mcp", "get", SERVER)
        if current.returncode == 0 and url in current.stdout:
            report.wired.append(f"Claude Code > {url} (unchanged)")
            return
        if current.returncode == 0:
            # Wired to another port, and the CLI has no update: replace our own entry
            _run(claude, "mcp", "remove", "--scope", "user", SERVER)
        result = _run(claude, *add)
    except subprocess.TimeoutExpired:
        report.warnings.append(f"claude did not answer in 60 seconds. Run: claude {' '.join(add)}")
        return
    if result.returncode:
        report.warnings.append(f"claude mcp add failed: {result.stderr.strip()[:200]}")
        return
    report.wired.append(f"Claude Code > {url}")


def _toml_key(line: str) -> str:
    return "".join(line.split("=", 1)[0].split())


def _wire_codex(report: SetupReport, home: Path, url: str) -> None:
    """Append our own table to Codex's config.toml, or set its keys in it; no other line moves."""
    path = home / CODEX_CONFIG
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True) if path.is_file() else []
    start = next((i for i, line in enumerate(lines) if line.strip() == CODEX_TABLE), None)
    body = range(0)
    if start is not None:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip()[:1] == "["), None)
        body = range(start + 1, len(lines) if end is None else end)
    wanted = {"url": f'"{url}"'} | _codex_asks(lines, body, path, report)
    setting = {key: f"{key} = {value}\n" for key, value in wanted.items()}
    if start is None:
        table = (
            f"{CODEX_TABLE}\n{setting.pop('url')}startup_timeout_sec = 60\ntool_timeout_sec = 120\n"
        )
        table += "".join(setting.values())
        if lines:
            table = ("\n" if lines[-1].endswith("\n") else "\n\n") + table
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(table)
        report.wired.append(f"Codex > {url}")
        return
    before = "".join(lines)
    missing = []
    for key, value in wanted.items():
        found = next((i for i in body if _toml_key(lines[i]) == key), None)
        if found is None:
            missing.append(setting[key])
        elif lines[found].partition("=")[2].split("#", 1)[0].strip() != value:
            lines[found] = setting[key]
    # Inserted under the header, the way the url always was; every other line stays put
    lines[start + 1 : start + 1] = missing
    if "".join(lines) == before:
        report.wired.append(f"Codex > {url} (unchanged)")
        return
    path.write_text("".join(lines), encoding="utf-8")
    report.wired.append(f"Codex > {url} (updated)")


def _codex_asks(lines: list[str], body: range, path: Path, report: SetupReport) -> dict[str, str]:
    """The approval_mode keys that make Codex ask before reset and digest; {} after a warning."""
    asks = {f"tools.{tool}.approval_mode": '"prompt"' for tool in ASK_FIRST}
    # TOML refuses dotted keys into a tools table already written as a [header] or inline table
    subtable = CODEX_TABLE[1:-1] + "."
    header = any("".join(line.split()).lstrip("[").startswith(subtable) for line in lines)
    tools = {"tools", *(f"tools.{tool}" for tool in ASK_FIRST)}
    if not header and not any(_toml_key(lines[i]) in tools for i in body):
        return asks
    by_hand = "; ".join(f"{key} = {value}" for key, value in asks.items())
    report.warnings.append(
        f"{path} already sets {SERVER} tools another way, so Codex was not told to ask "
        f"before reset and digest: set approval_mode by hand, as in {by_hand}"
    )
    return {}


def _wire_opencode(report: SetupReport, home: Path, url: str) -> None:
    """Merge the server into opencode's global JSON config, keeping every other entry."""
    folder = home / OPENCODE
    path = folder / "opencode.json"
    if not path.is_file() and (folder / "opencode.jsonc").is_file():
        path = folder / "opencode.jsonc"
    by_hand = f'add "{SERVER}": {{"type": "remote", "url": "{url}"}} under "mcp" by hand'
    try:
        settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except ValueError:
        report.warnings.append(f"{path} has comments or is not JSON, so it is unchanged: {by_hand}")
        return
    before = json.dumps(settings)
    mcp = settings.setdefault("mcp", {}) if isinstance(settings, dict) else None
    if not isinstance(mcp, dict):
        report.warnings.append(f"{path} has an unexpected shape, so it is unchanged: {by_hand}")
        return
    # opencode 2 nests servers under mcp.servers and still reads 1.x's mcp.<name>; never mix them
    native = mcp.get("servers")
    nested = isinstance(native, dict) and "type" not in native
    servers = native if nested else mcp
    entry = servers.get(SERVER)
    if not (isinstance(entry, dict) and entry.get("url") == url):
        servers[SERVER] = {
            **(entry if isinstance(entry, dict) else {}),
            "type": "remote",
            "url": url,
        }
    if not _opencode_asks(settings, nested):
        names = " and ".join(f"{SERVER}_{tool}" for tool in ASK_FIRST)
        report.warnings.append(
            f"{path} has its permission rules in an unexpected shape, so opencode was not told "
            f'to ask before {names}: add an "ask" rule for each by hand'
        )
    if json.dumps(settings) == before:
        report.wired.append(f"opencode > {url} (unchanged)")
        return
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report.wired.append(f"opencode > {url}")


def _opencode_asks(settings: dict, nested: bool) -> bool:
    """Make opencode ask before reset and digest; False when its rules have an unknown shape."""
    names = [f"{SERVER}_{tool}" for tool in ASK_FIRST]
    if nested:
        # opencode 2: a list of rules under "permissions"
        rules = settings.setdefault("permissions", [])
        if not isinstance(rules, list):
            return False
        for name in names:
            rule = {"action": name, "resource": "*", "effect": "ask"}
            # A user's own deny rule is stricter than ask, so it is left to govern alone
            if rule not in rules and {**rule, "effect": "deny"} not in rules:
                rules.append(rule)
        return True
    # opencode 1.x: one "permission" map, its bare-string form being the rule for "*"
    permission = settings.get("permission", {})
    if isinstance(permission, str):
        permission = {"*": permission}
    if not isinstance(permission, dict):
        return False
    for name in names:
        # Never written as allow; a user's own deny is stricter than ask, so it stays
        if permission.get(name) != "deny":
            permission[name] = "ask"
    settings["permission"] = permission
    return True


def stale_commands(directory: Path, keep: set[str]) -> list[Path]:
    """Commands this project installed once and no longer ships; the pmb- namespace is ours."""
    if not directory.is_dir():
        return []
    # pmb-*.md, never pmb*.md: a user's own pmbnotes.md is not ours to delete
    return [path for path in sorted(directory.glob("pmb-*.md")) if path.name not in keep]


def install_commands(report: SetupReport, home: Path) -> None:
    """Copy every /pmb-* command into all three agents, and remove the ones no longer shipped."""
    templates = sorted(COMMANDS.glob("pmb*.md"))
    if not templates:
        report.warnings.append(f"no commands in {COMMANDS}, so nothing was installed")
        return
    keep = {template.name for template in templates}
    for directory in (home / CLAUDE_COMMANDS, home / CODEX_PROMPTS, home / OPENCODE / "commands"):
        directory.mkdir(parents=True, exist_ok=True)
        for template in templates:
            target = directory / template.name
            shutil.copyfile(template, target)
            report.installed.append(target)
        for stale in stale_commands(directory, keep):
            stale.unlink()
            report.removed.append(stale)


def setup(home: Path | None = None, wire: bool = True) -> SetupReport:
    """Safe to re-run: an agent already on the right address is left as it is."""
    home = Path.home() if home is None else home
    report = SetupReport()
    if wire:
        # Read before any agent is touched, so a refused port changes nothing
        url = mcp_url(publish_port(ENV))
        _wire_claude(report, url)
        _wire_codex(report, home, url)
        _wire_opencode(report, home, url)
    install_commands(report, home)
    return report


def main() -> int:
    """Create `.env` on the first run; wire the agents and install the commands on every other."""
    if create_env(ENV, ENV_EXAMPLE):
        print("created:   .env, with a random DB_PASSWORD that is never shown")
        print("\nSet PMB_WORKSPACE and the embedding in .env, then run this again to wire agents.")
        return 0
    report = setup()
    for line in report.wired:
        print(f"wired:     {line}")
    commands = sorted({path.stem for path in report.installed})
    print(f"installed: {', '.join('/' + name for name in commands)}")
    for path in report.removed:
        print(f"removed:   {path}, no longer shipped")
    for warning in report.warnings:
        print(f"WARNING:   {warning}")
    print("\nRestart Claude Code, Codex and opencode: each loads servers and commands at start.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
