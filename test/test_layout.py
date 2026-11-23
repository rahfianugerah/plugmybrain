# What a review of the files can prove: the F-015 layout, and the compose, Dockerfile and
# command settings that F-010 and F-005 rely on. The running stack is checked by QA by hand.
import re
import tomllib
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]


class _Compose(yaml.SafeLoader):
    """Compose's own YAML: `!override` and `!reset` tags on a value."""


_Compose.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
_Compose.add_constructor("!reset", lambda loader, node: None)


def compose(name: str) -> dict:
    return yaml.load((REPO / name).read_text(encoding="utf-8"), Loader=_Compose)


# F-015: the package is core/, the tests are test/


def test_f_015_no_old_package_or_test_folder_remains():
    assert not (REPO / "plugmybrain").exists()
    assert not (REPO / "tests").exists()
    assert (REPO / "core" / "__init__.py").is_file()


def test_f_015_test_has_no_init_file():
    assert list((REPO / "test").rglob("__init__.py")) == []


def test_f_015_no_module_imports_plugmybrain():
    pattern = re.compile(r"^\s*(from|import)\s+plugmybrain\b", re.MULTILINE)
    offenders = [
        path.relative_to(REPO).as_posix()
        for folder in ("core", "test")
        for path in (REPO / folder).rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_f_015_pytest_collects_from_test_and_the_entry_point_is_core_cli():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["name"] == "plugmybrain"
    assert project["project"]["scripts"]["pmb"] == "core.cli:main"
    assert project["tool"]["pytest"]["ini_options"]["testpaths"] == ["test"]
    assert "--import-mode=importlib" in project["tool"]["pytest"]["ini_options"]["addopts"]


def test_f_015_the_image_and_compose_run_core_server():
    assert 'CMD ["python", "-m", "core.server"]' in (REPO / "Dockerfile").read_text("utf-8")
    assert compose("compose.yaml")["services"]["mcp"]["command"] == ["python", "-m", "core.server"]


def test_f_015_the_image_leaves_the_tests_out():
    ignored = (REPO / ".dockerignore").read_text("utf-8").split()
    # Fix 9 prefixes every pattern with **/, so either form keeps the tests out today
    assert {"test", "**/test"} & set(ignored) and {".env", "**/.env"} & set(ignored)


# FR-SET-11 and NFR-SEC-18: the healthcheck


def test_fr_set_11_the_mcp_service_has_a_healthcheck_against_health():
    check = compose("compose.yaml")["services"]["mcp"]["healthcheck"]
    assert any("/health" in part for part in check["test"])
    assert "127.0.0.1:8000/health" in " ".join(check["test"])


# NFR-SEC-13: Docker log rotation on every service


@pytest.mark.parametrize("service", ["postgres", "mcp"])
def test_nfr_sec_13_every_service_rotates_its_log(service):
    logging = compose("compose.yaml")["services"][service]["logging"]
    assert logging["driver"] == "json-file"
    assert logging["options"]["max-size"]


# NFR-SEC-21: the mcp service gains no privilege, and nothing mounts the Docker socket


def test_nfr_sec_21_the_mcp_service_drops_every_capability():
    mcp = compose("compose.yaml")["services"]["mcp"]
    assert "no-new-privileges:true" in mcp["security_opt"]
    assert mcp["cap_drop"] == ["ALL"]


@pytest.mark.parametrize("name", ["compose.yaml", "compose.override.yaml", "compose.dev.yaml"])
def test_nfr_sec_21_no_service_mounts_the_docker_socket(name):
    assert "docker.sock" not in (REPO / name).read_text("utf-8")


# NFR-SEC-02: every published port binds to loopback


@pytest.mark.parametrize("name", ["compose.yaml", "compose.override.yaml", "compose.dev.yaml"])
def test_nfr_sec_02_every_published_port_binds_to_loopback(name):
    for service, settings in (compose(name).get("services") or {}).items():
        for port in settings.get("ports") or []:
            assert str(port).startswith("127.0.0.1:"), f"{name} {service} {port}"


# NFR-SEC-19 and FR-DEV-01: the dev overlay mounts core/ read-only and changes nothing else


def test_nfr_sec_19_the_dev_overlay_only_mounts_core_read_only():
    dev = compose("compose.dev.yaml")
    assert dev == {"services": {"mcp": {"volumes": ["./core:/app/core:ro"]}}}


def test_nfr_sec_19_the_dev_overlay_applies_only_through_compose_file():
    # Compose loads compose.override.yaml by itself, never compose.dev.yaml
    text = (REPO / "compose.dev.yaml").read_text("utf-8")
    assert "COMPOSE_FILE=compose.yaml:compose.override.yaml:compose.dev.yaml" in text
    assert "COMPOSE_FILE=compose.yaml;compose.override.yaml;compose.dev.yaml" in text


def test_fr_dev_01_the_image_installs_core_editable_so_the_mount_is_what_runs():
    assert "pip install --no-cache-dir --no-deps -e ." in (REPO / "Dockerfile").read_text("utf-8")


# The fix round from the solution analysis of 2026-11-22 22:22:47 WIB


def test_fix_3_the_server_writes_no_cognee_log_file_and_logs_no_query():
    environment = compose("compose.yaml")["services"]["mcp"]["environment"]
    assert str(environment.get("COGNEE_LOG_FILE")).lower() == "false"
    assert environment.get("LOG_LEVEL") == "WARNING"


def test_fix_9_every_dockerignore_pattern_matches_at_any_depth():
    patterns = [
        line.strip()
        for line in (REPO / ".dockerignore").read_text("utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert patterns and all(pattern.startswith("**/") for pattern in patterns), patterns
    wanted = {
        "**/*.p12",
        "**/*.tfvars",
        "**/*.tfstate*",
        "**/*.dump",
        "**/*.bak",
        "**/credentials.json",
        "**/jwt-secret.txt",
        "**/keys",
        "**/backups",
        "**/exports",
        "**/node_modules",
        "**/report",
        "**/.env",
        "**/*.pem",
        "**/*.key",
    }
    assert wanted <= set(patterns), wanted - set(patterns)


# Fix round 3 (solution analysis of 2026-11-23 11:47:01 WIB)


def test_fix_r3_3_only_config_reads_pmb_workspace():
    # config.host_folder is the one place the host's name for the mount comes from
    read = re.compile(r"""(getenv|environ)\b[^\n]{0,24}["']PMB_WORKSPACE["']""")
    assert read.search((REPO / "core" / "config.py").read_text("utf-8"))
    offenders = [
        path.name
        for path in (REPO / "core").glob("*.py")
        if path.name != "config.py" and read.search(path.read_text("utf-8"))
    ]
    assert offenders == []


def test_fix_r3_15_the_jobs_module_header_is_at_most_three_comment_lines():
    lines = (REPO / "core" / "jobs.py").read_text("utf-8").splitlines()
    header = lines[: lines.index("from __future__ import annotations")]
    assert all(line.startswith("#") for line in header) and len(header) <= 3, header
