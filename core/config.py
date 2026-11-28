# Paths, brain names, folder roles, the exclusion list, and the start-up guards.
from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent

# Every brain name, from a folder or from its .pmb. \Z, not $: `$` lets a trailing newline through.
# No '.': cognee refuses a dataset name holding one
BRAIN_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
_NAME_RULE = (
    "A brain name is lowercase letters, digits, '_' and '-', at most 64, starting with a "
    "letter or digit."
)

# Table, column and database names reach SQL by interpolation, so they must pass this allowlist
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")

# Graphify's raw graph.json, kept out of the folder being mapped
_graph_dir = os.getenv("PMB_GRAPH_DIR", "")
GRAPH_DIR = (
    Path(_graph_dir) if Path(_graph_dir).is_absolute() else REPO_ROOT / (_graph_dir or "graph")
).resolve()

# The one vault every brain generates into; a digested folder is only ever read. By default
# inside the ignored graph/, named so no brain matches it and a reset never deletes it
DOCS = (
    Path(os.environ["PMB_DOCS"]).resolve()
    if os.getenv("PMB_DOCS")
    else (REPO_ROOT / "graph" / "_vault").resolve()
)

# Where compose mounts PMB_WORKSPACE, read-only
WORKSPACE = Path(os.getenv("PMB_WORKSPACE_MOUNT", "/workspace"))

GENERATED = "graph"
GENERATED_SUBDIRS = ("code",)
HUMAN = "memory"

# A folder's role, and optionally its brain name, in a .pmb file inside it: `brain my-notes`
MARKER = ".pmb"
ROLES = ("root", "brain")

# pgvector builds no HNSW or IVFFlat index wider than this, and does not say so
MAX_INDEXABLE_DIMENSIONS = 2000

# auto, exact, ivfflat or hnsw; HNSW wants about 4 GiB to build
INDEX_KIND = os.getenv("PMB_INDEX", "auto")
FLAT_THRESHOLD = int(os.getenv("PMB_INDEX_THRESHOLD", "10000"))

# Embedding providers that run on this machine and need no key
LOCAL_PROVIDERS = frozenset({"ollama"})
# The stack's own ollama service, on the compose network only
OLLAMA_ENDPOINT = "http://ollama:11434/api/embed"
# The hosts an `ollama` endpoint may name and still keep every chunk on this machine
LOCAL_HOSTS = frozenset({"ollama", "localhost", "127.0.0.1", "::1", "host.docker.internal"})

# The most a chunk may hold, in the embedding model's tokens, so a hit points at a paragraph
MAX_CHUNK_TOKENS = 350

MIN_DB_PASSWORD = 16
# What setup's token_urlsafe generates; anything else, such as '@' or '/', breaks a database URL
_DB_PASSWORD_CHARS = re.compile(r"[A-Za-z0-9_-]+")

# An empty value, or one still holding an example's placeholder
_PLACEHOLDER = re.compile(r"(your[_-].*|.*placeholder.*|change[_-]?me|<.*>|\[.*\])?", re.IGNORECASE)

DOCUMENT_SUFFIXES = frozenset({".md"})

# Never read, whatever folder the tool is pointed at. Lowercased, on both a link and its target
EXCLUDED_DIRS = frozenset(
    {
        "keys",
        "backups",
        "exports",
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        "__pycache__",
        GENERATED,
        "graphify-out",
        ".obsidian",
    }
)
EXCLUDED_NAMES = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.tfvars",
    "*.tfstate*",
    "*.dump",
    "*.bak",
    "credentials.json",
    "env-vars.yaml",
    "jwt-secret.txt",
)

_GIT_BASH_DRIVE = re.compile(r"^/([a-zA-Z])/")
_WINDOWS_DRIVE = re.compile(r"^[a-zA-Z]:/")


def host_folder(target: Path) -> Path:
    """The folder as the host names it: the mount point erases the workspace's own name."""
    folder = target.resolve()
    if folder == WORKSPACE.resolve() and os.getenv("PMB_WORKSPACE"):
        return Path(_normalise(os.environ["PMB_WORKSPACE"]))
    return folder


def namespace(target: Path) -> str:
    """The brain name for a folder: the name in its .pmb, else its directory name, lowercased."""
    pmb_name = _marker(target)[1]
    if pmb_name is not None:
        # Never echoed: a cloned repository's .pmb is not text to hand an agent
        if not BRAIN_NAME.match(pmb_name):
            raise ValueError(f"the .pmb in {target} names an invalid brain. {_NAME_RULE}")
        return pmb_name

    folder = host_folder(target)
    name = folder.name.lower()
    if not BRAIN_NAME.match(name):
        raise ValueError(
            f"the folder name {folder.name!r} is not a brain name. {_NAME_RULE} Name the brain "
            "in the folder's .pmb instead, such as `brain my-notes`."
        )
    return name


def _anchored(root: Path, name: str, parts: tuple[str, ...]) -> Path:
    """`root/name/parts` resolved, refused unless it stays inside that brain's own folder."""
    if not BRAIN_NAME.match(name):
        raise ValueError(f"refusing a path from an invalid brain name. {_NAME_RULE}")
    path = root.joinpath(name, *parts).resolve()
    # Resolved first, so a `..` part or a linked brain folder cannot leave it
    if not path.is_relative_to(root / name):
        raise ValueError(f"refusing a path outside {root / name}")
    return path


def generated_path(kind: str, name: str, *parts: str) -> Path:
    """A path under the vault's generated area, refusing to escape it into `memory/`."""
    if kind not in GENERATED_SUBDIRS:
        raise ValueError(f"unknown generated kind {kind!r}. Use one of: {GENERATED_SUBDIRS}")
    return _anchored((DOCS / GENERATED / kind).resolve(), name, parts)


def graph_path(name: str, *parts: str) -> Path:
    """A path under GRAPH_DIR for one brain, resolved and confirmed inside that brain's folder."""
    return _anchored(GRAPH_DIR, name, parts)


def _excluded_name(name: str) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), pattern) for pattern in EXCLUDED_NAMES)


def is_excluded(path: Path) -> bool:
    """True when a path must never be sent to the embedding model.

    ponytail: name and directory matching only, so a secret pasted into an ordinary .md still
    gets through. Add a content scan here if that stops being an acceptable risk.
    """
    if any(part.lower() in EXCLUDED_DIRS for part in path.parts):
        return True
    return _excluded_name(path.name)


def collect_documents(root: Path) -> tuple[list[Path], list[Path]]:
    """The markdown to digest, and the files refused that a person would want to hear about.

    Refused: an exclusion-list match on a link or on its target, and any link out of `root`.
    """
    root = root.resolve()
    included: list[Path] = []
    refused: list[Path] = []
    for directory, subdirs, files in os.walk(root):
        # A real folder inside root: os.walk never enters a link, so only a link can lead out
        here = Path(directory)
        refused += [
            here / d
            for d in sorted(subdirs)
            if (here / d).is_symlink() and not (here / d).resolve().is_relative_to(root)
        ]
        # Pruned, never walked: node_modules and .git are most of a repository. keys/ is
        # walked so what it holds is reported
        subdirs[:] = sorted(
            d for d in subdirs if d.lower() not in EXCLUDED_DIRS or d.lower() == "keys"
        )
        for name in sorted(files):
            path = here / name
            target = path.resolve() if path.is_symlink() else path
            document = path.suffix.lower() in DOCUMENT_SUFFIXES
            if (
                target.is_relative_to(root)
                and not is_excluded(path.relative_to(root))
                and not is_excluded(target.relative_to(root))
            ):
                if document and target.is_file():
                    included.append(path)
            elif document or _excluded_name(name):
                refused.append(path)
    return included, refused


def _marker(target: Path) -> tuple[str | None, str | None]:
    """(role, brain name) from a folder's .pmb, such as `brain` or `brain my-notes`."""
    marker = target / MARKER
    # A .pmb that links out of its folder is never read
    if not marker.is_file() or not marker.resolve().is_relative_to(target.resolve()):
        return None, None
    with marker.open(encoding="utf-8", errors="replace") as file:
        words = file.read(256).lower().split()
    role = next((word for word in words if word in ROLES), None)
    names = [word for word in words if word not in ROLES]
    return role, " ".join(names) if names else None


def role_of(target: Path) -> str | None:
    """`root`, `brain`, or None for a folder that was never initialised."""
    return _marker(target)[0]


def children(root: Path) -> list[Path]:
    """A root's child folders to digest, in the order below; never a link out."""
    root = root.resolve()
    found = [
        path
        for path in sorted(root.iterdir())
        if path.is_dir()
        and root in path.resolve().parents
        and not path.name.startswith(".")
        and path.name.lower() not in EXCLUDED_DIRS
        and collect_documents(path)[0]
    ]

    # Folder-named brains, then other folder-named children, then a .pmb naming a brain: a
    # folder takes its own name before another folder's .pmb can claim it; a .pmb repeating its
    # own folder's name counts as named by its folder
    def order(path: Path) -> tuple[bool, bool]:
        role, name = _marker(path)
        return name is not None and name != path.name.lower(), role != "brain"

    return sorted(found, key=order)


def _normalise(path: str) -> str:
    """Forward slashes, no trailing slash, and Git Bash `/c/x` as `c:/x`."""
    path = path.strip().replace("\\", "/")
    path = _GIT_BASH_DRIVE.sub(lambda match: f"{match[1]}:/", path, count=1)
    return path.rstrip("/") if len(path) > 1 else path


def _under(path: str, root: str) -> bool:
    # Windows paths compare case-insensitively
    if _WINDOWS_DRIVE.match(root + "/"):
        path, root = path.lower(), root.lower()
    return path == root or path.startswith(root + "/")


def resolve_folder(path: str, host_root: str | None = None, mount: Path | None = None) -> Path:
    """Map a folder as the agent names it on the host to where the server sees it.

    Takes an absolute host path in Windows, Git Bash or POSIX form, a path relative to the
    workspace, or a path already under the mount.
    """
    host_root = os.getenv("PMB_WORKSPACE", "") if host_root is None else host_root
    mount = WORKSPACE if mount is None else mount
    given, root, inside = _normalise(path), _normalise(host_root), mount.as_posix()
    if not given:
        raise ValueError("name a folder: its path on this machine, or its path in the workspace")

    if given == inside or given.startswith(inside + "/"):
        relative = given[len(inside) :]
    elif root and _under(given, root):
        relative = given[len(root) :]
    elif given.startswith("/") or _WINDOWS_DRIVE.match(given + "/"):
        raise ValueError(
            f"{path} is outside PMB_WORKSPACE ({host_root or 'not set'}), the only folder the "
            "server can read. Move the folder under it, or widen PMB_WORKSPACE and restart."
        )
    else:
        relative = given

    resolved = (mount / relative.lstrip("/")).resolve()
    if not resolved.is_relative_to(mount.resolve()):
        raise ValueError(f"refusing {path}: it leaves the workspace")
    if not resolved.is_dir():
        raise ValueError(f"not a folder in the workspace: {path}")
    return resolved


def db_connect_kwargs() -> dict[str, object]:
    """asyncpg connection arguments."""
    return {
        "host": os.environ["DB_HOST"],
        "port": int(os.environ.get("DB_PORT", "5432")),
        "user": os.environ["DB_USERNAME"],
        "password": os.environ["DB_PASSWORD"],
        "database": os.environ["DB_NAME"],
    }


def chunk_size() -> int:
    """Tokens per chunk, counted by the embedding model's tokenizer, refused outside 1 to 350."""
    # Counted in tokens since 2026-11-22, so an old CHUNK_SIZE=1500, once characters, is refused
    size = os.getenv("CHUNK_SIZE") or str(MAX_CHUNK_TOKENS)
    if not (size.isdecimal() and 1 <= int(size) <= MAX_CHUNK_TOKENS):
        raise SystemExit(
            f"CHUNK_SIZE must be a whole number of tokens from 1 to {MAX_CHUNK_TOKENS}. It counts "
            "tokens now, not characters: delete an old CHUNK_SIZE=1500 line from .env."
        )
    return int(size)


def embedding_signature() -> str:
    """Which model and chunk size built the vectors; either one changed needs a reset."""
    model = ":".join(
        os.environ.get(key, "")
        for key in ("EMBEDDING_PROVIDER", "EMBEDDING_MODEL", "EMBEDDING_DIMENSIONS")
    )
    return f"{model}, {chunk_size()}-token chunks"


def is_local() -> bool:
    """True when the embedding never leaves this machine: Ollama in the stack or on this host."""
    endpoint = os.getenv("EMBEDDING_ENDPOINT") or OLLAMA_ENDPOINT
    provider = os.getenv("EMBEDDING_PROVIDER", "").lower()
    return provider in LOCAL_PROVIDERS and urlsplit(endpoint).hostname in LOCAL_HOSTS


def _refuse_unsafe(provider: str) -> None:
    """Stop start-up on a weak database password, a placeholder API key, or plain http off this
    machine.

    Each message names the variable, never its value.
    """
    password = os.environ.get("DB_PASSWORD", "")
    if _PLACEHOLDER.fullmatch(password.strip()) or len(password) < MIN_DB_PASSWORD:
        raise SystemExit(
            f"DB_PASSWORD in .env is a placeholder or shorter than {MIN_DB_PASSWORD} characters. "
            "Set a long random one; Postgres only reads it when it first creates its volume."
        )
    if not _DB_PASSWORD_CHARS.fullmatch(password):
        raise SystemExit(
            "DB_PASSWORD in .env holds a character other than a letter, a digit, '_' or '-', "
            "which breaks the database URL it is placed in. Set one of only those characters; "
            "Postgres only reads it when it first creates its volume."
        )
    if is_local():
        return
    # A remote Ollama has no key, but still needs https
    if provider not in LOCAL_PROVIDERS and _PLACEHOLDER.fullmatch(
        os.environ.get("EMBEDDING_API_KEY", "").strip()
    ):
        raise SystemExit(
            f"EMBEDDING_API_KEY is not set or still a placeholder, and {provider} is an API. Set "
            "it, or use EMBEDDING_PROVIDER=ollama to embed on this machine."
        )
    endpoint = os.getenv("EMBEDDING_ENDPOINT", "")
    parts = urlsplit(endpoint)
    if endpoint and (parts.scheme != "https" or not parts.netloc):
        raise SystemExit(
            "EMBEDDING_ENDPOINT is not an https URL, and it is off this machine: every chunk, and "
            "any key, would cross the network in the clear. Use its https address."
        )


def configure() -> None:
    """Load `.env`, set the invariants, and fail fast on a bad setup.

    Must run before `import cognee`, which reads its settings from the environment at import.
    """
    from dotenv import load_dotenv

    # A digest job inherits the flag below from the server, and must still read .env
    os.environ.pop("PYTHON_DOTENV_DISABLED", None)
    load_dotenv(REPO_ROOT / ".env")
    # Off once ours is loaded: cognee's import calls load_dotenv(override=True) on any .env up
    # from its own folder, or the cwd under a debugger, which would undo the switches below
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"

    # NFR-SEC-24: no search history, no chat-model turn analysis, no session cache.db
    os.environ["COGNEE_LOG_SEARCH_HISTORY"] = "false"
    os.environ["AUTO_FEEDBACK"] = "false"
    os.environ["CACHING"] = "false"
    # NFR-PRIV-01: litellm otherwise fetches its cost map from GitHub at import
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

    os.environ.setdefault("DB_PROVIDER", "postgres")
    os.environ.setdefault("VECTOR_DB_PROVIDER", "pgvector")
    os.environ.setdefault("GRAPH_DATABASE_PROVIDER", "postgres")
    os.environ.setdefault("TELEMETRY_DISABLED", "1")
    # One person's brain: cognee's per-user databases make `add` fail on a dead connection
    os.environ.setdefault("REQUIRE_AUTHENTICATION", "false")
    os.environ.setdefault("ENABLE_BACKEND_ACCESS_CONTROL", "false")
    # cognee's 30s pre-flight check times out against providers that answer in milliseconds
    os.environ.setdefault("COGNEE_SKIP_CONNECTION_TEST", "true")

    required = (
        "DB_HOST",
        "DB_NAME",
        "DB_USERNAME",
        "DB_PASSWORD",
        "EMBEDDING_PROVIDER",
        "EMBEDDING_MODEL",
    )
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise SystemExit(
            f"missing in .env: {', '.join(missing)}. Run python -m core.bootstrap, then set it "
            "in .env."
        )

    provider = os.environ["EMBEDDING_PROVIDER"].lower()
    _refuse_unsafe(provider)
    if provider in LOCAL_PROVIDERS:
        if not os.getenv("EMBEDDING_ENDPOINT"):
            os.environ["EMBEDDING_ENDPOINT"] = OLLAMA_ENDPOINT
        # Ollama embeds one input at a time; cognee sends one 60 s request per chunk for up to
        # 20 documents at once. One per document keeps the queue far under the timeout
        # ponytail: 20 in flight (cognee's data_per_batch); below ~0.35 embeddings/s it times out
        os.environ.setdefault("EMBEDDING_BATCH_SIZE", "1")
        os.environ.setdefault("EMBEDDING_MAX_CONCURRENT_DATA_POINTS", "1")

    # Refused at start-up, not at the first digest
    chunk_size()

    dimensions = int(os.getenv("EMBEDDING_DIMENSIONS") or "1024")
    os.environ["EMBEDDING_DIMENSIONS"] = str(dimensions)
    if dimensions > MAX_INDEXABLE_DIMENSIONS:
        raise SystemExit(
            f"EMBEDDING_DIMENSIONS={dimensions} exceeds {MAX_INDEXABLE_DIMENSIONS}, the widest "
            "vector pgvector will index. Every search would be a sequential scan. Use 1024."
        )

    if INDEX_KIND not in ("auto", "exact", "ivfflat", "hnsw"):
        raise SystemExit(f"PMB_INDEX={INDEX_KIND!r}. Use auto, exact, ivfflat or hnsw.")

    # The vector store is the same Postgres: one database, one backup
    for key in ("HOST", "PORT", "NAME", "USERNAME", "PASSWORD"):
        value = os.getenv(f"DB_{key}")
        if value:
            os.environ.setdefault(f"VECTOR_DB_{key}", value)
