# What a review of the files can prove: the F-015 layout, and the compose, Dockerfile and
# command settings that F-010 and F-005 rely on. The running stack is checked by QA by hand.
import re
import shutil
import subprocess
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


# F-006: the stack's own Ollama service (NFR-SEC-02, NFR-SEC-07, NFR-SEC-21, NFR-RES-01)

MODEL = "bge-m3:567m"


def test_nfr_sec_07_the_ollama_image_is_pinned_and_reached_only_on_the_network():
    ollama = compose("compose.yaml")["services"]["ollama"]
    image, tag = ollama["image"].rsplit(":", 1)
    assert image == "ollama/ollama" and re.fullmatch(r"\d+\.\d+\.\d+", tag)
    assert "ports" not in ollama and "expose" not in ollama
    assert ollama["volumes"] == ["pmb-ollama:/root/.ollama"]
    assert ollama["mem_limit"]


def test_nfr_sec_07_the_model_is_pulled_by_its_exact_tag_and_matches_the_example():
    ollama = compose("compose.yaml")["services"]["ollama"]
    entry = " ".join(ollama["entrypoint"])
    assert f"ollama pull {MODEL}" in entry and "latest" not in entry
    assert ollama["healthcheck"]["test"] == ["CMD", "ollama", "show", MODEL]
    example = (REPO / ".env.example").read_text("utf-8")
    assert f"\nEMBEDDING_MODEL={MODEL}\n" in example
    assert "\nEMBEDDING_PROVIDER=ollama\n" in example


@pytest.mark.parametrize("service", ["ollama", "folders"])
def test_nfr_sec_21_the_new_services_drop_every_capability(service):
    settings = compose("compose.yaml")["services"][service]
    assert "no-new-privileges:true" in settings["security_opt"]
    assert settings["cap_drop"] == ["ALL"]
    assert set(settings.get("cap_add") or []) <= {"CHOWN"}


@pytest.mark.parametrize("service", ["ollama", "folders"])
def test_nfr_sec_13_the_new_services_rotate_their_log(service):
    assert compose("compose.yaml")["services"][service]["logging"]["options"]["max-size"]


def test_fr_set_09_the_vault_mount_defaults_inside_the_checkout():
    services = compose("compose.yaml")["services"]
    assert "${PMB_DOCS:-./graph/_vault}:/docs" in services["mcp"]["volumes"]
    assert services["folders"]["volumes"] == ["${PMB_DOCS:-./graph/_vault}:/docs"]
    assert "../docs" not in (REPO / "compose.yaml").read_text("utf-8")


# Round 1 of wave 2 (F-006): graph/ ships in the clone, folders hands over only an empty root dir


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)


@pytest.mark.skipif(
    shutil.which("git") is None or not (REPO / ".git").exists(), reason="not a git checkout"
)
def test_c1_graph_gitkeep_is_tracked_and_everything_else_in_graph_is_ignored():
    assert git("check-ignore", "-q", "graph/.gitkeep").returncode == 1
    assert git("check-ignore", "-q", "graph/docs/x.json").returncode == 0
    assert git("check-ignore", "-q", "graph/_vault/graph/code/x/GRAPH_REPORT.md").returncode == 0
    listed = git("status", "--short", "-uall", "--", "graph").stdout.split("\n")
    assert [line[3:] for line in listed if line] == ["graph/.gitkeep"]


def test_c2_folders_hands_over_only_an_empty_root_owned_vault():
    folders = compose("compose.yaml")["services"]["folders"]
    command = folders["command"]
    assert command[:2] == ["find", "/docs"] and "/app/graph" not in command
    assert command[command.index("-user") + 1] == "0" and "-empty" in command
    assert command[-4:] == ["chown", "app:app", "{}", ";"]


def test_c3_setup_no_longer_says_followed_by_pmb_digest():
    setup = (REPO / ".claude" / "commands" / "pmb-setup.md").read_text("utf-8")
    assert "followed by `/pmb-digest`" not in setup and "followed by /pmb-digest" not in setup


def test_c4_ollama_truncates_at_a_2048_token_context():
    ollama = compose("compose.yaml")["services"]["ollama"]
    assert ollama["environment"]["OLLAMA_CONTEXT_LENGTH"] == "2048"


def test_c_readme_starts_folders_with_no_deps():
    readme = (REPO / "README.md").read_text("utf-8")
    assert "docker compose up -d --no-deps folders ollama mcp" in readme
    assert "--no-deps ollama mcp" not in readme


def test_fr_set_09_the_folders_service_reaches_nothing_and_gates_the_server():
    services = compose("compose.yaml")["services"]
    assert services["folders"]["network_mode"] == "none"
    assert services["mcp"]["depends_on"]["folders"]["condition"] == "service_completed_successfully"


def test_nfr_res_01_the_memory_limits_fit_the_proposed_machine():
    services = compose("compose.yaml")["services"]
    sizes = {"m": 2**20, "g": 2**30}
    total = 0
    for name in ("ollama", "mcp"):
        limit = str(services[name]["mem_limit"])
        total += int(limit[:-1]) * sizes[limit[-1]]
    # Postgres, sized for 2 GiB with 256 MB of shared buffers, fits beside both within 4 GiB
    assert total + 512 * 2**20 <= 4 * 2**30


def test_fr_emb_04_setup_no_longer_pulls_a_model_on_the_host():
    setup = (REPO / ".claude" / "commands" / "pmb-setup.md").read_text("utf-8")
    assert "ollama pull" not in setup and "ollama list" not in setup
    assert "`postgres`, `ollama` and `mcp` are all healthy" in setup


# F-012: every dependency and image pinned (NFR-SEC-20, NFR-MAINT-01)


def requirements(text: str) -> dict[str, str]:
    lines = [line.split("#")[0].strip() for line in text.splitlines()]
    return dict(line.split("==", 1) for line in lines if line)


def test_nfr_sec_20_every_runtime_requirement_is_pinned_exactly():
    lines = [
        line.strip()
        for line in (REPO / "requirements.txt").read_text("utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    pinned = re.compile(r"[A-Za-z0-9_.\-\[\]]+==[0-9][\w.]*")
    assert lines and all(pinned.fullmatch(line) for line in lines), lines


def test_nfr_sec_20_environment_mirrors_the_requirements_and_pins_the_tools():
    env = yaml.safe_load((REPO / "environment.yml").read_text("utf-8"))
    pip = next(item["pip"] for item in env["dependencies"] if isinstance(item, dict))
    assert all("==" in line for line in pip)
    runtime = requirements((REPO / "requirements.txt").read_text("utf-8"))
    pinned = dict(line.split("==", 1) for line in pip)
    assert {name: pinned.get(name) for name in runtime} == runtime
    project = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))
    dev = dict(line.split("==", 1) for line in project["project"]["optional-dependencies"]["dev"])
    conda = dict(
        item.split("=", 1) for item in env["dependencies"] if isinstance(item, str) and "=" in item
    )
    assert conda["ruff"] == dev["ruff"] and conda["pytest"] == dev["pytest"]
    assert pinned["testcontainers"] == dev["testcontainers"]
    assert pinned["PyYAML"] == dev["PyYAML"]
    assert set(dev) >= {"pytest", "testcontainers", "PyYAML", "ruff", "pip-audit", "bandit"}
    assert all(re.fullmatch(r"[0-9][\w.]*", version) for version in dev.values())


def test_nfr_maint_01_cognee_graphify_and_mcp_stay_pinned():
    runtime = requirements((REPO / "requirements.txt").read_text("utf-8"))
    assert runtime["cognee[postgres-binary]"] == "1.4.2"
    assert runtime["graphifyy"] == "0.9.38"
    assert runtime["mcp"] == "2.0.0"


@pytest.mark.parametrize("name", ["compose.yaml", "compose.override.yaml", "compose.dev.yaml"])
def test_nfr_sec_20_every_image_is_pinned_to_a_version_tag(name):
    for service, settings in (compose(name).get("services") or {}).items():
        if "image" in settings:
            image = settings["image"]
            assert ":" in image and not image.endswith(":latest"), f"{name} {service} {image}"


def test_nfr_sec_20_both_dockerfile_stages_use_the_same_exact_python():
    froms = re.findall(r"^FROM (\S+)", (REPO / "Dockerfile").read_text("utf-8"), re.MULTILINE)
    assert len(froms) == 2 and froms[0] == froms[1]
    assert re.fullmatch(r"python:\d+\.\d+\.\d+-slim-\w+", froms[0])


def test_contract_5_the_postgres_tag_matches_the_suite():
    conftest = (REPO / "test" / "conftest.py").read_text("utf-8")
    tag = re.search(r'^PGVECTOR = "([^"]+)"', conftest, re.MULTILINE).group(1)
    assert compose("compose.yaml")["services"]["postgres"]["image"] == tag


# F-012: the CI workflow (NFR-SEC-20, NFR-TEST-02)

WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text("utf-8"))


def test_nfr_sec_20_ci_runs_on_push_and_pull_request_with_a_read_only_token():
    flow = workflow()
    # PyYAML reads the bare `on` key as True
    triggers = flow.get("on", flow.get(True))
    assert set(triggers) == {"push", "pull_request"}
    assert flow["permissions"] == {"contents": "read"}
    assert all("permissions" not in job for job in flow["jobs"].values())
    text = WORKFLOW.read_text("utf-8")
    assert "pull_request_target" not in text
    assert "secrets." not in text


def test_nfr_sec_20_every_action_is_pinned_to_a_commit_sha():
    steps = [step for job in workflow()["jobs"].values() for step in job["steps"]]
    uses = [step["uses"] for step in steps if "uses" in step]
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", use) for use in uses), uses
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["persist-credentials"] is False


def test_nfr_sec_20_and_nfr_test_02_ci_runs_every_gate_on_linux():
    job = next(iter(workflow()["jobs"].values()))
    assert job["runs-on"].startswith("ubuntu")
    script = "\n".join(step.get("run", "") for step in job["steps"])
    for command in (
        '/gitleaks" git --redact',
        "bandit -c pyproject.toml -r core --severity-level high",
        "pip-audit --skip-editable",
        "ruff format --check .",
        "ruff check .",
        "python -m pytest",
        'pip install -r requirements.txt -e ".[dev]"',
        "sha256sum --check --strict",
    ):
        assert command in script, command


def test_nfr_sec_20_ci_tests_on_the_image_python_and_a_pinned_gitleaks():
    job = next(iter(workflow()["jobs"].values()))
    setup = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/setup-python"))
    dockerfile = (REPO / "Dockerfile").read_text("utf-8")
    froms = re.findall(r"^FROM python:(\d+\.\d+\.\d+)", dockerfile, re.MULTILINE)
    assert setup["with"]["python-version"] == froms[0]
    install = next(s for s in job["steps"] if "VERSION" in (s.get("env") or {}))
    assert re.fullmatch(r"\d+\.\d+\.\d+", install["env"]["VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", install["env"]["SHA256"])
