# The guards that matter: never write outside the generated area, never ingest a secret,
# never read outside the workspace, never mix two brains or two embedding models.
from pathlib import Path

import pytest

from core import bootstrap, cli, config, ingest, manage, retrieve


def test_namespace_is_the_lowercased_directory_name():
    assert config.namespace(Path("C:/some/Path/My-Project")) == "my-project"


def test_the_workspace_itself_is_named_after_the_host_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE", tmp_path)
    monkeypatch.setenv("PMB_WORKSPACE", "C:/Users/me/Projects")
    assert config.namespace(tmp_path) == "projects"


def test_generated_path_lands_in_the_vault_under_the_brains_name():
    path = config.generated_path("code", "docs-standard", "GRAPH_REPORT.md")
    assert path.is_relative_to((config.DOCS / config.GENERATED / "code").resolve())
    assert path.name == "GRAPH_REPORT.md"


def test_generated_path_refuses_to_escape():
    # memory/ sits in the same vault, written by hand
    with pytest.raises(ValueError):
        config.generated_path("code", "../../memory", "stolen.md")
    with pytest.raises(ValueError):
        config.generated_path("memory", "anything")


@pytest.mark.parametrize(
    "name",
    [".env", ".env.local", "id_rsa.pem", "server.key", "credentials.json", "env-vars.yaml"],
)
def test_secret_filenames_are_excluded(name):
    assert config.is_excluded(Path("/project") / name)


@pytest.mark.parametrize("directory", ["keys", ".venv", "node_modules", ".git"])
def test_secret_directories_are_excluded(directory):
    assert config.is_excluded(Path("/project") / directory / "notes.md")


def test_the_generated_area_is_never_digested_back_into_itself(tmp_path):
    assert config.is_excluded(Path("/project") / config.GENERATED / "code" / "report.md")

    # Nor reported as a refused secret
    (tmp_path / config.GENERATED / "code").mkdir(parents=True)
    (tmp_path / config.GENERATED / "code" / "report.md").write_text("#", encoding="utf-8")
    (tmp_path / "real.md").write_text("#", encoding="utf-8")
    included, skipped = config.collect_documents(tmp_path)
    assert [p.name for p in included] == ["real.md"]
    assert skipped == []


def test_ordinary_documents_are_not_excluded():
    assert not config.is_excluded(Path("/project/docs/commit.rules.md"))


def test_collect_documents_takes_markdown_and_reports_the_secrets_it_refused(tmp_path):
    (tmp_path / "keep.md").write_text("hello", encoding="utf-8")
    (tmp_path / "ignore.py").write_text("x = 1", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=x", encoding="utf-8")
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "leak.md").write_text("secret", encoding="utf-8")

    included, skipped = config.collect_documents(tmp_path)

    # Source is Graphify's job, so .py is neither digested nor reported
    assert [p.name for p in included] == ["keep.md"]
    assert {p.name for p in skipped} == {".env", "leak.md"}


def test_the_counts_read_generated_notes_from_the_vault(tmp_path, monkeypatch):
    project = tmp_path / "some-service"
    (project / config.HUMAN).mkdir(parents=True)
    (project / "README.md").write_text("#", encoding="utf-8")
    (project / config.HUMAN / "a-decision.md").write_text("#", encoding="utf-8")

    vault = tmp_path / "vault" / config.GENERATED / "code" / "some-service"
    vault.mkdir(parents=True)
    (vault / "GRAPH_REPORT.md").write_text("#", encoding="utf-8")
    monkeypatch.setattr(config, "DOCS", tmp_path / "vault")

    markdown, skipped, human, generated = manage._on_disk(project)

    assert (markdown, human, generated, skipped) == (2, 1, 1, 0)


def test_dimension_guard_matches_the_pgvector_index_ceiling():
    assert config.MAX_INDEXABLE_DIMENSIONS == 2000


# Below the threshold IVFFlat gets one list, a sequential scan with overhead
@pytest.mark.parametrize(
    ("rows", "expected"),
    [(0, "exact"), (500, "exact"), (9_999, "exact"), (10_000, "ivfflat"), (250_000, "ivfflat")],
)
def test_auto_picks_exact_until_an_index_would_actually_help(rows, expected):
    assert ingest.choose_index(rows, kind="auto") == expected


@pytest.mark.parametrize("kind", ["exact", "ivfflat", "hnsw"])
def test_an_explicit_index_choice_is_never_overridden(kind):
    assert ingest.choose_index(50, kind=kind) == kind
    assert ingest.choose_index(5_000_000, kind=kind) == kind


def test_a_root_digests_its_brain_before_anything_else(tmp_path):
    for name in ("zeta-service", "the-rules", "alpha-service"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "README.md").write_text("#", encoding="utf-8")
    (tmp_path / "empty").mkdir()
    (tmp_path / "the-rules" / config.MARKER).write_text("brain\n", encoding="utf-8")

    assert config.role_of(tmp_path / "the-rules") == "brain"
    assert [p.name for p in config.children(tmp_path)] == [
        "the-rules",
        "alpha-service",
        "zeta-service",
    ]


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "work" / "billing").mkdir(parents=True)
    return tmp_path


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("C:\\Users\\me\\Projects\\docs", "docs"),
        ("C:/Users/me/Projects/work/billing/", "work/billing"),
        ("c:\\users\\me\\projects\\docs", "docs"),
        ("/c/Users/me/Projects/work/billing", "work/billing"),
        ("work/billing", "work/billing"),
        ("C:/Users/me/Projects", ""),
    ],
)
def test_a_host_path_maps_into_the_workspace(workspace, given, expected):
    resolved = config.resolve_folder(given, host_root="C:/Users/me/Projects", mount=workspace)
    assert resolved == (workspace / expected).resolve()


def test_a_path_already_inside_the_mount_is_kept(workspace):
    inside = (workspace / "docs").as_posix()
    assert config.resolve_folder(inside, host_root="C:/x", mount=workspace) == workspace / "docs"


@pytest.mark.parametrize(
    "given",
    ["C:/Users/me/Elsewhere/docs", "/home/me/docs", "../outside", "docs/../../outside", "missing"],
)
def test_nothing_outside_the_workspace_is_reachable(workspace, given):
    with pytest.raises(ValueError):
        config.resolve_folder(given, host_root="C:/Users/me/Projects", mount=workspace)


@pytest.fixture
def no_dotenv(tmp_path, monkeypatch):
    # configure() would otherwise load this checkout's real .env
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path)
    for key, value in {
        "DB_HOST": "db",
        "DB_NAME": "pmb",
        "DB_USERNAME": "pmb",
        # 16+ characters and no placeholder, so NFR-SEC-15 lets the case under test through
        "DB_PASSWORD": "qa-only-password-4d1f7c2e",
        "EMBEDDING_DIMENSIONS": "1024",
    }.items():
        monkeypatch.setenv(key, value)
    for key in ("EMBEDDING_API_KEY", "EMBEDDING_ENDPOINT", "CHUNK_SIZE"):
        monkeypatch.delenv(key, raising=False)


def test_ollama_needs_no_key_and_finds_the_host(no_dotenv, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    config.configure()
    assert config.os.environ["EMBEDDING_ENDPOINT"] == config.OLLAMA_ENDPOINT


def test_an_embedding_api_without_a_key_refuses_to_start(no_dotenv, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "voyage")
    monkeypatch.setenv("EMBEDDING_MODEL", "voyage/voyage-3.5")
    with pytest.raises(SystemExit, match="EMBEDDING_API_KEY"):
        config.configure()


def test_the_embedding_signature_changes_with_the_model(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1024")
    local = config.embedding_signature()
    monkeypatch.setenv("EMBEDDING_PROVIDER", "voyage")
    assert config.embedding_signature() != local


def test_a_chunk_belongs_to_a_brain_by_id_not_by_file_name():
    # Two brains both holding a README.md must not answer for each other
    ids = {"id-in-docs": "README.md"}
    assert retrieve.belongs({"document_id": "id-in-docs", "document_name": "README"}, ids)
    assert not retrieve.belongs({"document_id": "id-in-standard", "document_name": "README"}, ids)


def test_setup_installs_every_command_and_drops_the_retired_ones(tmp_path):
    home = tmp_path / "home"
    old = home / ".claude" / "commands"
    old.mkdir(parents=True)
    for name in ("pmbnotes.md", "pmb-note.md", "my-own-command.md"):
        (old / name).write_text("#", encoding="utf-8")

    report = bootstrap.setup(home=home, wire=False)

    shipped = {path.name for path in bootstrap.COMMANDS.glob("pmb*.md")}
    for agent in (home / ".claude" / "commands", home / ".codex" / "prompts"):
        assert shipped <= {path.name for path in agent.iterdir()}
    # Only the pmb- namespace is cleaned, never a command somebody wrote (fix 10: pmb-*.md)
    assert {path.name for path in report.removed} == {"pmb-note.md"}
    assert (old / "pmbnotes.md").exists()
    assert (old / "my-own-command.md").exists()


def test_the_vault_scaffold_never_overwrites(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    (vault / config.GENERATED).mkdir(parents=True)
    (vault / config.GENERATED / "README.md").write_text("mine", encoding="utf-8")
    (vault / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    monkeypatch.setattr(config, "DOCS", vault)

    cli.ensure_vault()
    cli.ensure_vault()

    assert (vault / config.GENERATED / "README.md").read_text(encoding="utf-8") == "mine"
    ignored = (vault / ".gitignore").read_text(encoding="utf-8")
    assert "node_modules/" in ignored and ignored.count("graph/code/") == 1


# NFR-SEC-15: the start-up checks. Each refusal names the variable, never its value


@pytest.mark.parametrize(
    "password",
    [
        "",
        " " * 20,
        "your_db_password_here",
        "changeme",
        "<password-goes-here>",
        "[password]",
        "placeholder-0123456789",
        "fifteen-chars-x",
    ],
)
def test_nfr_sec_15_a_weak_or_placeholder_db_password_stops_start_up(
    no_dotenv, monkeypatch, password
):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("DB_PASSWORD", password)
    with pytest.raises(SystemExit) as stopped:
        config.configure()
    assert "DB_PASSWORD" in str(stopped.value)
    if password.strip():
        assert password not in str(stopped.value)


def test_nfr_sec_15_a_sixteen_character_password_is_enough(no_dotenv, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("DB_PASSWORD", "x" * 16)
    config.configure()


@pytest.mark.parametrize("key", ["", "your-api-key", "your_voyage_key", "<key>", "CHANGE_ME"])
def test_nfr_sec_15_an_api_provider_with_an_empty_or_placeholder_key_stops(
    no_dotenv, monkeypatch, key
):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "voyage")
    monkeypatch.setenv("EMBEDDING_MODEL", "voyage/voyage-3.5")
    monkeypatch.setenv("EMBEDDING_API_KEY", key)
    with pytest.raises(SystemExit, match="EMBEDDING_API_KEY"):
        config.configure()


@pytest.mark.parametrize(
    "endpoint", ["http://ai.example.com/v1", "ftp://ai.example.com", "https://", "ai.example.com"]
)
def test_nfr_sec_15_an_api_provider_on_a_non_https_endpoint_stops(no_dotenv, monkeypatch, endpoint):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "voyage")
    monkeypatch.setenv("EMBEDDING_MODEL", "voyage/voyage-3.5")
    monkeypatch.setenv("EMBEDDING_API_KEY", "qa-marker-api-key")
    monkeypatch.setenv("EMBEDDING_ENDPOINT", endpoint)
    with pytest.raises(SystemExit) as stopped:
        config.configure()
    assert "EMBEDDING_ENDPOINT" in str(stopped.value)
    assert "qa-marker-api-key" not in str(stopped.value)


@pytest.mark.parametrize("endpoint", [None, "https://ai.example.com/v1"])
def test_nfr_sec_15_an_api_provider_with_a_key_and_https_starts(no_dotenv, monkeypatch, endpoint):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "voyage")
    monkeypatch.setenv("EMBEDDING_MODEL", "voyage/voyage-3.5")
    monkeypatch.setenv("EMBEDDING_API_KEY", "qa-marker-api-key")
    if endpoint:
        monkeypatch.setenv("EMBEDDING_ENDPOINT", endpoint)
    config.configure()


def test_nfr_sec_15_a_local_model_may_use_plain_http(no_dotenv, monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("EMBEDDING_ENDPOINT", "http://ollama:11434/api/embed")
    config.configure()


@pytest.mark.parametrize("size", ["0", "-1", "351", "1500", "abc", "3.5"])
def test_fr_dig_09_a_chunk_size_outside_1_to_350_stops_start_up(no_dotenv, monkeypatch, size):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("CHUNK_SIZE", size)
    with pytest.raises(SystemExit, match="CHUNK_SIZE"):
        config.configure()


@pytest.mark.parametrize(("size", "expected"), [(None, 350), ("1", 1), ("350", 350)])
def test_fr_dig_09_the_chunk_size_is_350_tokens_unless_set_lower(
    no_dotenv, monkeypatch, size, expected
):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    if size:
        monkeypatch.setenv("CHUNK_SIZE", size)
    config.configure()
    assert config.chunk_size() == expected


def test_fr_dig_09_the_chunk_size_is_part_of_the_embedding_signature(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1024")
    monkeypatch.setenv("CHUNK_SIZE", "350")
    at_350 = config.embedding_signature()
    monkeypatch.setenv("CHUNK_SIZE", "200")
    assert config.embedding_signature() != at_350
    assert "350" in at_350 and "200" in config.embedding_signature()


# NFR-SEC-03: one exclusion list, with the entries the design check added


@pytest.mark.parametrize(
    "relative",
    [
        "keys/a.md",
        "backups/db.md",
        "exports/dump.md",
        "KEYS/a.md",
        "Backups/x.md",
        "x.tfvars",
        "X.TFVARS",
        "prod.tfstate",
        "prod.tfstate.backup",
        "notes.tfstate.md",
        "db.dump",
        "old.bak",
        "a.pem",
        ".env",
        ".env.production",
    ],
)
def test_nfr_sec_03_the_exclusion_list_holds_the_new_entries(relative):
    assert config.is_excluded(Path(relative))


@pytest.mark.parametrize(
    "relative", ["docs/keyset.md", "backup-policy.md", "exported.md", "bakery.md"]
)
def test_nfr_sec_03_names_that_only_resemble_an_entry_are_digested(relative):
    assert not config.is_excluded(Path(relative))


def test_nfr_sec_03_the_list_applies_to_a_link_and_to_its_target(tmp_path):
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "secret.md").write_text("QA-MARKER", encoding="utf-8")
    (tmp_path / "ok.md").write_text("#", encoding="utf-8")
    # A harmless name pointing into keys/, and a secret's name pointing at a harmless file
    (tmp_path / "innocent.md").symlink_to(tmp_path / "keys" / "secret.md")
    (tmp_path / "a.pem").symlink_to(tmp_path / "ok.md")
    (tmp_path / "creds.md").symlink_to(tmp_path / "ok.md")

    included, refused = config.collect_documents(tmp_path)

    assert [p.name for p in included] == ["creds.md", "ok.md"]
    assert {"innocent.md", "secret.md", "a.pem"} <= {p.name for p in refused}


# NFR-SEC-05: nothing whose resolved path leaves the folder is read, and each one is reported


def test_nfr_sec_05_links_out_of_the_folder_are_refused_and_reported(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "outside.md").write_text("QA-MARKER-OUT", encoding="utf-8")
    (outside / "environ").write_text("QA-MARKER-ENV", encoding="utf-8")
    folder = tmp_path / "brain"
    folder.mkdir()
    (folder / "real.md").write_text("#", encoding="utf-8")
    (folder / "leak.md").symlink_to(outside / "environ")
    (folder / "up.md").symlink_to(Path("..") / "outside" / "outside.md")
    (folder / "x").symlink_to(outside, target_is_directory=True)

    included, refused = config.collect_documents(folder)

    assert [p.name for p in included] == ["real.md"]
    assert {p.name for p in refused} == {"leak.md", "up.md", "x"}


def test_nfr_sec_05_a_root_never_walks_a_child_linked_out_of_it(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.md").write_text("#", encoding="utf-8")
    root = tmp_path / "root"
    (root / "inside").mkdir(parents=True)
    (root / "inside" / "README.md").write_text("#", encoding="utf-8")
    (root / "linked").symlink_to(outside, target_is_directory=True)

    assert [p.name for p in config.children(root)] == ["inside"]


def test_nfr_sec_05_a_pmb_linked_out_of_its_folder_is_never_read(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "role").write_text("brain stolen-name", encoding="utf-8")
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / config.MARKER).symlink_to(tmp_path / "elsewhere" / "role")

    assert config.role_of(folder) is None
    assert config.namespace(folder) == "project"


# FR-DIG-11 and NFR-SEC-11: a .pmb may name the brain, and every name matches the pattern


@pytest.mark.parametrize(
    ("marker", "expected"),
    [
        ("brain docs-b\n", "docs-b"),
        ("docs-b\n", "docs-b"),
        ("root\n", "docs"),
        ("brain\n", "docs"),
        ("BRAIN Team_Notes-2\n", "team_notes-2"),
    ],
)
def test_fr_dig_11_a_pmb_may_name_the_brain(tmp_path, marker, expected):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / config.MARKER).write_text(marker, encoding="utf-8")
    assert config.namespace(folder) == expected


@pytest.mark.parametrize(
    "name", ["../../memory", "..", "my notes", "-x", "a" * 65, "evil\\path", "my.notes"]
)
def test_nfr_sec_11_a_pmb_naming_an_invalid_brain_is_refused_without_echoing_it(tmp_path, name):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / config.MARKER).write_text(f"brain {name}\n", encoding="utf-8")
    with pytest.raises(ValueError) as refused:
        config.namespace(folder)
    assert name not in str(refused.value)


def test_nfr_sec_11_a_folder_name_that_is_not_a_brain_name_is_refused(tmp_path):
    folder = tmp_path / "My Project"
    folder.mkdir()
    with pytest.raises(ValueError, match=r"\.pmb"):
        config.namespace(folder)


# Fix 6: '.' dropped from the pattern, because Cognee 1.4.2 refuses it in a dataset name
@pytest.mark.parametrize("name", ["docs", "a", "a" * 64, "my_notes-2", "x-1", "0day"])
def test_nfr_sec_09_the_brain_pattern_accepts_a_brain_name(name):
    assert config.BRAIN_NAME.match(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Docs",
        "-x",
        ".x",
        "_x",
        "a" * 65,
        "a/b",
        "a\\b",
        "..",
        "docs\n",
        "a b",
        "dö",
        "my.notes",
    ],
)
def test_nfr_sec_09_the_brain_pattern_refuses_anything_else(name):
    assert not config.BRAIN_NAME.match(name)


@pytest.mark.parametrize(
    "parts", [("..", "other"), ("..", "..", "etc"), ("graphify-out", "..", "..", "x")]
)
def test_nfr_sec_11_graph_path_never_leaves_the_brains_folder(tmp_path, monkeypatch, parts):
    monkeypatch.setattr(config, "GRAPH_DIR", tmp_path / "graph")
    with pytest.raises(ValueError):
        config.graph_path("docs", *parts)


@pytest.mark.parametrize("name", ["..", "../memory", "a/b", "", "."])
def test_nfr_sec_11_reset_refuses_a_name_that_would_resolve_outside_graph_dir(
    tmp_path, monkeypatch, name
):
    monkeypatch.setattr(config, "GRAPH_DIR", tmp_path / "graph")
    with pytest.raises(ValueError):
        config.graph_path(name)


def test_nfr_sec_11_a_brain_folder_linked_out_of_graph_dir_is_refused(tmp_path, monkeypatch):
    graph = tmp_path / "graph"
    graph.mkdir()
    (tmp_path / "victim").mkdir()
    (graph / "docs").symlink_to(tmp_path / "victim", target_is_directory=True)
    monkeypatch.setattr(config, "GRAPH_DIR", graph.resolve())
    with pytest.raises(ValueError):
        config.graph_path("docs", "graphify-out")


def test_nfr_sec_11_graph_path_inside_the_brain_is_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GRAPH_DIR", (tmp_path / "graph").resolve())
    path = config.graph_path("docs", "graphify-out", "graph.json")
    assert path == (tmp_path / "graph" / "docs" / "graphify-out" / "graph.json").resolve()


def test_status_reports_a_gone_file_in_words_not_as_a_negative_count(tmp_path):
    status = manage.Status(
        target=tmp_path,
        name="docs",
        markdown=3,
        skipped=0,
        human_notes=0,
        generated_notes=0,
        ingested=5,
    )
    lines = "\n".join(manage._folder_lines(status))
    assert "2 digested but gone from the folder" in lines
    assert "-2" not in lines
    assert "-2" not in manage._child_line(status)


# Fix 4 (solution analysis of 2026-11-22 22:22:47 WIB): DB_PASSWORD holds [A-Za-z0-9_-] only


@pytest.mark.parametrize(
    "password",
    [
        "qa+only+password+123456",
        "qa@only@password@123456",
        "qa only password 123456",
        "qa/only/password/123456",
    ],
)
def test_nfr_sec_15_a_password_outside_the_url_safe_set_stops(no_dotenv, monkeypatch, password):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("DB_PASSWORD", password)
    with pytest.raises(SystemExit) as stopped:
        config.configure()
    assert "DB_PASSWORD" in str(stopped.value)
    assert password not in str(stopped.value)


def test_nfr_sec_15_every_password_setup_generates_is_accepted(no_dotenv, monkeypatch):
    import secrets

    monkeypatch.setenv("EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("EMBEDDING_MODEL", "bge-m3")
    for _ in range(50):
        monkeypatch.setenv("DB_PASSWORD", secrets.token_urlsafe(32))
        config.configure()


# Fix 1.2: a root digests a folder-named brain before a .pmb that claims the same name


def test_fix_1_2_a_folder_named_brain_comes_before_a_pmb_naming_it(tmp_path):
    # Key (the .pmb names a brain, role != "brain"): folder-named brains, then other
    # folder-named children, then the ones whose .pmb names a brain
    for name, marker in (("aaa", "brain docs"), ("docs", "brain"), ("zzz", None)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "README.md").write_text("#", encoding="utf-8")
        if marker:
            (tmp_path / name / config.MARKER).write_text(marker, encoding="utf-8")
    assert [path.name for path in config.children(tmp_path)] == ["docs", "zzz", "aaa"]


# Fix round 3 (solution analysis of 2026-11-23 11:47:01 WIB)


@pytest.mark.parametrize("host", ["C:/Users/me/Projects", "/c/Users/me/Projects"])
def test_fix_r3_2_host_folder_names_the_mount_after_pmb_workspace(tmp_path, monkeypatch, host):
    monkeypatch.setattr(config, "WORKSPACE", tmp_path)
    monkeypatch.setenv("PMB_WORKSPACE", host)
    assert config.host_folder(config.WORKSPACE).name == "Projects"
    other = tmp_path / "docs"
    other.mkdir()
    assert config.host_folder(other) == other.resolve()


@pytest.mark.parametrize("host", [None, ""])
def test_fix_r3_2_without_pmb_workspace_host_folder_is_the_mount(tmp_path, monkeypatch, host):
    # .env.example ships PMB_WORKSPACE= empty, so empty must count as unset
    monkeypatch.setattr(config, "WORKSPACE", tmp_path)
    if host is None:
        monkeypatch.delenv("PMB_WORKSPACE", raising=False)
    else:
        monkeypatch.setenv("PMB_WORKSPACE", host)
    assert config.host_folder(config.WORKSPACE) == tmp_path.resolve()


@pytest.mark.parametrize("folder", ["docs", "Docs"])
def test_fix_r3_14_a_pmb_repeating_its_folder_name_sorts_as_folder_named(tmp_path, folder):
    # A .pmb naming its own folder's name, in any case, is named by its folder; aaa's .pmb
    # claiming the same name still comes after every folder-named child
    for name, marker in (("aaa", "brain docs"), (folder, "brain docs"), ("zzz", None)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "README.md").write_text("#", encoding="utf-8")
        if marker:
            (tmp_path / name / config.MARKER).write_text(marker, encoding="utf-8")
    assert [path.name for path in config.children(tmp_path)] == [folder, "zzz", "aaa"]


def test_pm_1_a_missing_setting_points_at_setup_not_at_copying_the_example(no_dotenv, monkeypatch):
    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
    with pytest.raises(SystemExit) as stopped:
        config.configure()
    assert "python -m core.bootstrap" in str(stopped.value)
    assert "Copy .env.example" not in str(stopped.value)


def test_pm_2_the_example_ships_pmb_workspace_empty():
    lines = (config.REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "PMB_WORKSPACE=" in lines
