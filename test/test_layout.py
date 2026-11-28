# What a review of the files can prove: the F-015 layout, and the compose, Dockerfile and
# command settings that F-010 and F-005 rely on. The running stack is checked by QA by hand.
import json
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


def test_fr_dev_01_the_image_runs_core_from_app_so_the_mount_is_what_runs():
    # F-017: the project is no longer installed; python -m core.server runs /app/core, which
    # compose.dev.yaml mounts over
    dockerfile = (REPO / "Dockerfile").read_text("utf-8")
    assert "-e ." not in dockerfile
    assert "COPY --chown=app:app . /app" in dockerfile and "\nWORKDIR /app\n" in dockerfile
    assert compose("compose.dev.yaml")["services"]["mcp"]["volumes"] == ["./core:/app/core:ro"]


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
    # F-018: tag and multi-platform digest
    assert re.fullmatch(r"ollama/ollama:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", ollama["image"])
    assert "ports" not in ollama and "expose" not in ollama
    assert ollama["volumes"] == ["pmb-ollama:/home/ollama/.ollama"]
    assert ollama["mem_limit"]


def test_nfr_sec_07_the_model_is_pulled_by_its_exact_tag_and_matches_the_example():
    ollama = compose("compose.yaml")["services"]["ollama"]
    entry = " ".join(ollama["entrypoint"])
    # L6: the tag is written once, as PMB_MODEL, for the pull, the loop and the healthcheck
    assert ollama["environment"]["PMB_MODEL"] == MODEL
    assert 'ollama pull "$$PMB_MODEL"' in entry and 'ollama show "$$PMB_MODEL"' in entry
    assert "latest" not in entry
    assert ollama["healthcheck"]["test"] == ["CMD-SHELL", 'ollama show "$$PMB_MODEL"']
    assert (REPO / "compose.yaml").read_text("utf-8").count(MODEL) == 1
    example = (REPO / ".env.example").read_text("utf-8")
    assert f"\nEMBEDDING_MODEL={MODEL}\n" in example
    assert "\nEMBEDDING_PROVIDER=ollama\n" in example


@pytest.mark.parametrize("service", ["ollama", "ollama-volume", "folders"])
def test_nfr_sec_21_the_new_services_drop_every_capability(service):
    settings = compose("compose.yaml")["services"][service]
    assert "no-new-privileges:true" in settings["security_opt"]
    assert settings["cap_drop"] == ["ALL"]
    assert set(settings.get("cap_add") or []) <= {"CHOWN"}


@pytest.mark.parametrize("service", ["ollama", "ollama-volume", "folders"])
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
    assert git("ls-files", "--", "graph").stdout.split() == ["graph/.gitkeep"]
    # Nothing else under graph/ shows up, whether .gitkeep is committed yet or not
    listed = git("status", "--short", "-uall", "--", "graph").stdout.split("\n")
    assert [line[3:] for line in listed if line] in ([], ["graph/.gitkeep"])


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
    assert "docker compose up -d --no-deps folders ollama-volume ollama mcp" in readme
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
    # F-017's bumps, D13: graphifyy 0.9.70 or later
    assert runtime["cognee[postgres-binary]"] == "1.5.0"
    assert runtime["graphifyy"] == "0.9.70"
    assert runtime["mcp"] == "2.2.0"


@pytest.mark.parametrize("name", ["compose.yaml", "compose.override.yaml", "compose.dev.yaml"])
def test_nfr_sec_20_every_image_is_pinned_to_a_version_tag(name):
    for service, settings in (compose(name).get("services") or {}).items():
        if "image" in settings:
            image = settings["image"]
            assert ":" in image and not image.endswith(":latest"), f"{name} {service} {image}"


def dockerfile_base() -> str:
    """The base both stages use: the value of `ARG PYTHON=` (L10)."""
    text = (REPO / "Dockerfile").read_text("utf-8")
    return re.search(r"^ARG PYTHON=(\S+)$", text, re.MULTILINE).group(1)


def test_nfr_sec_20_both_dockerfile_stages_use_the_same_exact_python():
    froms = re.findall(r"^FROM (\S+)", (REPO / "Dockerfile").read_text("utf-8"), re.MULTILINE)
    assert froms == ["${PYTHON}", "${PYTHON}"]
    # F-017: exact tag and multi-platform index digest
    assert re.fullmatch(r"python:\d+\.\d+\.\d+-slim-\w+@sha256:[0-9a-f]{64}", dockerfile_base())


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
        'pip-audit -r "$lock" --require-hashes --disable-pip',
        "python .github/audit_gate.py",
        "ruff format --check .",
        "ruff check .",
        "python -m pytest",
        "--require-hashes --only-binary :all: --no-binary langdetect",
        "-r requirements.lock -r requirements-ci.lock",
        "pip install --no-deps --no-build-isolation -e .",
        "sha256sum --check --strict",
    ):
        assert command in script, command


def test_nfr_sec_20_ci_tests_on_the_image_python_and_a_pinned_gitleaks():
    job = next(iter(workflow()["jobs"].values()))
    setup = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/setup-python"))
    version = re.match(r"python:(\d+\.\d+\.\d+)-", dockerfile_base()).group(1)
    assert setup["with"]["python-version"] == version
    install = next(s for s in job["steps"] if "VERSION" in (s.get("env") or {}))
    assert re.fullmatch(r"\d+\.\d+\.\d+", install["env"]["VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", install["env"]["SHA256"])


# F-017: the hashed locks, the image's install, and the audit gate (NFR-SEC-20, NFR-MAINT-01)

LOCKS = ("requirements.lock", "requirements-ci.lock")


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.split("[")[0]).lower()


def locked(name: str) -> dict[str, dict]:
    """Each package of a uv lock by its canonical name: its exact version and its hashes."""
    packages: dict[str, dict] = {}
    current = None
    for line in (REPO / name).read_text("utf-8").splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            spec = line.split(";")[0].rstrip(" \\")
            package, version = spec.split("==")
            current = canonical(package)
            packages[current] = {"version": version.strip(), "hashes": []}
        elif "--hash=" in line:
            packages[current]["hashes"].append(line.strip(" \\").removeprefix("--hash="))
    return packages


@pytest.mark.parametrize("name", LOCKS)
def test_nfr_sec_20_every_locked_package_is_exact_and_hashed(name):
    packages = locked(name)
    assert len(packages) > 10, name
    for package, entry in packages.items():
        assert re.fullmatch(r"[0-9][\w.+!]*", entry["version"]), (package, entry["version"])
        assert entry["hashes"], package
        assert all(re.fullmatch(r"sha256:[0-9a-f]{64}", h) for h in entry["hashes"]), package


@pytest.mark.parametrize("name", LOCKS)
def test_nfr_sec_20_each_lock_was_generated_with_hashes_for_python_3_13(name):
    header = (REPO / name).read_text("utf-8").splitlines()[:3]
    command = next(line for line in header if "pip compile" in line)
    assert "--python-version 3.13" in command and "--generate-hashes" in command


def test_nfr_sec_20_the_image_lock_holds_every_runtime_pin_at_its_version():
    image = locked("requirements.lock")
    runtime = requirements((REPO / "requirements.txt").read_text("utf-8"))
    assert {canonical(n): image[canonical(n)]["version"] for n in runtime} == {
        canonical(n): v for n, v in runtime.items()
    }


def test_nfr_sec_20_the_ci_lock_holds_the_dev_pins_and_agrees_with_the_image_lock():
    image, tools = locked("requirements.lock"), locked("requirements-ci.lock")
    project = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))
    for line in project["project"]["optional-dependencies"]["dev"]:
        name, version = line.split("==")
        assert tools[canonical(name)]["version"] == version, name
    shared = set(image) & set(tools)
    assert {n: tools[n]["version"] for n in shared} == {n: image[n]["version"] for n in shared}


def test_nfr_sec_20_the_image_installs_only_from_the_lock_and_checks_every_hash():
    dockerfile = (REPO / "Dockerfile").read_text("utf-8")
    # One command per line once continuations are joined, then one per `&&`
    joined = dockerfile.replace("\\\n", " ").splitlines()
    installs = [cmd for line in joined for cmd in line.split("&&") if "pip install" in cmd]
    assert len(installs) == 2, installs
    assert all("--require-hashes" in step and "--only-binary :all:" in step for step in installs)
    assert "-r requirements.lock" in installs[1] and "requirements.txt" not in dockerfile
    assert "COPY requirements.lock ." in dockerfile


def test_nfr_sec_20_the_build_backend_is_the_locked_setuptools():
    project = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))
    [backend] = project["build-system"]["requires"]
    name, version = backend.split("==")
    assert locked("requirements.lock")[canonical(name)]["version"] == version


def ci_script() -> str:
    steps = next(iter(workflow()["jobs"].values()))["steps"]
    return "\n".join(step.get("run", "") for step in steps)


def test_nfr_maint_01_ci_lists_neither_d11_ignore():
    text = WORKFLOW.read_text("utf-8")
    for advisory in ("PYSEC-2026-3816", "CVE-2026-115563"):
        assert advisory not in text, advisory


def test_nfr_sec_20_every_audit_exception_is_written_with_its_reason_and_its_removal():
    script = ci_script()
    ignored = re.findall(r"--ignore-vuln (\S+)", script)
    assert ignored, "no exception, so this test holds nothing; delete it with the last one"
    comments = [line.strip() for line in script.splitlines() if line.strip().startswith("#")]
    for advisory in ignored:
        [written] = [line for line in comments if line.startswith(f"# {advisory}")]
        assert "Remove with" in written and len(written) > 80, written


def test_nfr_sec_20_ci_audits_both_locks_and_gates_both_reports():
    script = ci_script()
    assert "for lock in requirements.lock requirements-ci.lock; do" in script
    assert "--format json" in script
    gate_line = script[script.index("python .github/audit_gate.py") :]
    assert "requirements.lock.json" in gate_line and "requirements-ci.lock.json" in gate_line


# L9: the audit gate's Python in its own file, failing closed


def gate():
    import importlib.util

    path = REPO / ".github" / "audit_gate.py"
    spec = importlib.util.spec_from_file_location("audit_gate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def audit_report(tmp_path, dependencies, name="audit.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps({"dependencies": dependencies}), "utf-8")
    return str(path)


def vulnerable(advisory="GHSA-aaaa-bbbb-cccc"):
    return [{"name": "x", "version": "1", "vulns": [{"id": advisory, "aliases": []}]}]


@pytest.mark.parametrize(
    ("level", "code"), [("HIGH", 1), ("CRITICAL", 1), ("UNKNOWN", 1), ("MODERATE", 0), ("LOW", 0)]
)
def test_nfr_sec_20_the_gate_blocks_high_critical_and_unread_severities(tmp_path, level, code):
    module = gate()
    module.severity = lambda ids: level
    assert module.main([audit_report(tmp_path, vulnerable())]) == code


def test_nfr_sec_20_the_gate_blocks_a_package_it_could_not_audit(tmp_path):
    skipped = [{"name": "x", "version": "1", "skip_reason": "not on PyPI"}]
    assert gate().main([audit_report(tmp_path, skipped)]) == 1


def test_nfr_sec_20_the_gate_fails_on_a_missing_report_or_none(tmp_path):
    module = gate()
    with pytest.raises(FileNotFoundError):
        module.main([str(tmp_path / "missing.json")])
    with pytest.raises(SystemExit):
        module.main([])


def test_nfr_sec_20_the_gate_reads_an_advisory_without_a_ghsa_id_as_unknown():
    assert gate().severity(["PYSEC-2026-1", "CVE-2026-2"]) == "UNKNOWN"


def test_nfr_sec_20_the_gate_passes_a_clean_report_of_each_lock(tmp_path):
    clean = [{"name": "x", "version": "1", "vulns": []}]
    first = audit_report(tmp_path, clean, "a.json")
    assert gate().main([first, audit_report(tmp_path, clean, "b.json")]) == 0


def test_low_6_the_gate_grades_and_prints_each_advisory_once(tmp_path, capsys):
    # Round 1: one advisory listed twice in a report, and a package in both locks, was counted
    # and printed once per listing
    module = gate()
    graded = []
    module.severity = lambda ids: graded.append(ids[0]) or "HIGH"
    twice = [
        {
            "name": "x",
            "version": "1",
            "vulns": [{"id": "GHSA-aaaa-bbbb-cccc", "aliases": []}] * 2,
        }
    ]
    reports = [audit_report(tmp_path, twice, "a.json"), audit_report(tmp_path, twice, "b.json")]
    assert module.main(reports) == 1
    captured = capsys.readouterr()
    assert graded == ["GHSA-aaaa-bbbb-cccc"]
    assert captured.out.count("GHSA-aaaa-bbbb-cccc") == 1
    assert captured.err.startswith("1 blocking finding(s)")


# F-018: the ollama service hardening (NFR-SEC-20, NFR-SEC-25, NFR-RES-02, NFR-SEC-26)


def test_nfr_sec_20_every_compose_image_is_pinned_by_tag_and_digest():
    for service, settings in compose("compose.yaml")["services"].items():
        if "image" in settings:
            assert re.fullmatch(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", settings["image"]), service


def test_nfr_sec_25_ollama_runs_as_a_non_root_user_with_its_home_on_the_volume():
    ollama = compose("compose.yaml")["services"]["ollama"]
    uid, gid = ollama["user"].split(":")
    assert int(uid) > 0 and int(gid) > 0
    home = ollama["environment"]["HOME"]
    assert not home.startswith("/root") and ollama["volumes"] == [f"pmb-ollama:{home}/.ollama"]
    assert ollama["depends_on"] == {
        "ollama-volume": {"condition": "service_completed_successfully"}
    }


def test_nfr_sec_25_the_volume_step_mounts_one_volume_offline_and_chowns_links_not_targets():
    services = compose("compose.yaml")["services"]
    step, ollama = services["ollama-volume"], services["ollama"]
    assert step["image"] == ollama["image"]
    assert step["volumes"] == ["pmb-ollama:/v"] and step["network_mode"] == "none"
    assert step["cap_drop"] == ["ALL"] and step["cap_add"] == ["CHOWN"]
    assert step["security_opt"] == ["no-new-privileges:true"]
    owner = ollama["user"]
    # Every file not yet the user's; -h never follows a link; + exits non-zero on a refusal
    assert step["entrypoint"] == [
        *("find", "/v", "-xdev", "!", "-user", owner.split(":")[0]),
        *("-exec", "chown", "-h", owner, "{}", "+"),
    ]
    assert "restart" not in step


def test_nfr_res_02_ollama_and_its_step_sit_in_the_profile_the_example_turns_on():
    services = compose("compose.yaml")["services"]
    assert services["ollama"]["profiles"] == ["ollama"]
    assert services["ollama-volume"]["profiles"] == ["ollama"]
    assert all("profiles" not in services[s] for s in ("postgres", "folders", "mcp"))
    assert "ollama" not in services["mcp"]["depends_on"]
    assert "\nCOMPOSE_PROFILES=ollama\n" in (REPO / ".env.example").read_text("utf-8")


def test_nfr_sec_26_mcp_has_no_search_domain_and_sets_ndots():
    mcp = compose("compose.yaml")["services"]["mcp"]
    assert mcp["dns_search"] in (".", ["."])
    assert "ndots:1" in mcp["dns_opt"]
    assert "dns" not in mcp


def test_low_7_no_lock_holds_opentelemetry_sdk():
    # cognee 1.5.0 puts the query on a span, a no-op while no SDK is installed (security low 7)
    for name in LOCKS:
        assert "opentelemetry-sdk" not in locked(name), name
