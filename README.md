# PlugMyBrain

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-18-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-2.2-000000?logo=modelcontextprotocol&logoColor=white)
![Cognee](https://img.shields.io/badge/Cognee-1.5.0-0F766E)
![Graphify](https://img.shields.io/badge/Graphify-0.9.70-B45309)
![Ollama](https://img.shields.io/badge/Ollama-0.40.17-000000?logo=ollama&logoColor=white)
![Obsidian](https://img.shields.io/badge/Obsidian-Optional-7C3AED?logo=obsidian&logoColor=white)
![Status](https://img.shields.io/badge/Status-Active-2EA043)

A plug-and-play memory for coding agents, served entirely over MCP. Point it at a folder of markdown and that folder becomes a brain the agent searches, plus a code map it reads instead of grepping the tree. **Everything runs from `/pmb-*` slash commands, and there is no chat model anywhere in it**: the agent asking the question already has one.

It exists because an agent with no memory relearns the same context every session and pays for that in tokens every time, and because a memory kept inside one vendor's product is lost the day you switch models.

## Table of Contents

1. [Setup](#setup)
2. [Usage](#usage)
3. [How It Works](#how-it-works)
4. [Why It Holds Up](#why-it-holds-up)
5. [Embeddings Come From Ollama or an API](#embeddings-come-from-ollama-or-an-api)
6. [Configuration](#configuration)
7. [Data](#data)
8. [Postgres Can Live on a VM](#postgres-can-live-on-a-vm)
9. [Project Structure](#project-structure)
10. [Development](#development)
11. [Known Limitations](#known-limitations)
12. [License](#license)

## Setup

Five steps, once per machine. After step 3 nothing is typed into a terminal again: every operation is a slash command.

**1. Prerequisites.** Docker Desktop, or Docker Engine with Compose v2 on Linux, then Claude Code, Codex or opencode, and any Python from 3.10 for the one-time wiring. Nothing else: the embedding model runs inside the stack, with no API key and no account. Obsidian is optional, for browsing the generated notes.

**2. Configuration.** Clone the checkout and let setup create `.env`. On its first run it writes `.env` from `.env.example` with a random `DB_PASSWORD`, which it never shows, and stops.

```bash
git clone https://github.com/rahfianugerah/plugmybrain.git
cd plugmybrain
python -m core.bootstrap
```

Then set one thing in `.env` by hand: `PMB_WORKSPACE`. The embedding needs nothing, because `.env` starts on the stack's own Ollama service. To embed through Voyage or another API instead, see [Embeddings](#embeddings-come-from-ollama-or-an-api). Every name and its meaning is in [Configuration](#configuration).

**Keep the generated `DB_PASSWORD`, and never delete `.env` once the stack has run.** Postgres takes the password once, when it first creates its volume, and keeps it. A new value, or a new `.env` with a new random one, fails every connection with `password authentication failed for user`.

**`PMB_WORKSPACE` must contain every folder you want remembered.** The server mounts it read-only and can see nothing else. A folder outside it is refused with `is outside PMB_WORKSPACE`, so point it at the parent of all your projects, such as `C:/Users/you`.

**3. Start it from the agent.** Open Claude Code in this checkout and type:

```text
/pmb-setup
```

The agent runs `python -m core.bootstrap` again, which now registers the server with Claude Code, Codex and opencode and installs the `/pmb-*` commands into all three. From `.env` it reads `MCP_PUBLISH_PORT` and nothing else. No PlugMyBrain tool goes on an auto-approve list, and Codex and opencode are set to ask before `digest` and `reset`. The agent then builds and starts the stack, and waits until `postgres`, `ollama` and `mcp` are healthy. The same thing without Claude Code is two commands:

```bash
docker compose up -d --build
python -m core.bootstrap
```

**The first start downloads the local model, once.** The `ollama/ollama` image is about 3.4 GB on amd64 and 2.9 GB on arm64, and the service then pulls the `bge-m3:567m` model, about 1.2 GB, into the `pmb-ollama` volume. `ollama` reports healthy only once the model is held, which can take several minutes; `docker compose logs ollama` shows the pull. Later starts download nothing for it.

**Wait for `ollama` to be healthy before the first `/pmb-digest`.** The server does not wait for it, so that a stack embedding through an API never pulls Ollama at all.

**Run compose from this checkout, and never name the file with `-f`.** Compose only reads `compose.override.yaml` when it finds the file itself, so `-f compose.yaml` drops the override and recreates Postgres on port 5432, which a development machine usually already owns.

**Step 2 has to come first.** Without `.env`, `docker compose up` stops with `env file ... not found`, and with `PMB_WORKSPACE` empty with `set PMB_WORKSPACE in .env`. That is deliberate: a server started on defaults would quietly serve the wrong database or no folders at all.

**4. Restart Claude Code, Codex and opencode.** Each loads servers and commands only at start.

**5. Give each folder a role, and digest it.** In the agent, from inside the folder:

```text
/pmb-init brain
```

`/pmb-init` ends with the first digest. After a change to the folder, `/pmb-digest` digests it again.

**On a CPU, the default local embedding digests about 1.6 chunks a second.** A repository of about 1,090 chunks takes about 11 minutes. The digest runs as a background job: the command returns within 45 seconds with a still-running notice, `/pmb-digest` on the same folder keeps waiting on that job, and `/pmb-status` shows it until it ends.

Generated notes go into the vault: `graph/_vault/` in this checkout, which is gitignored, unless `PMB_DOCS` names another folder, such as your own Obsidian vault. The code map report sits under `graph/code/<brain>/` inside it, and Obsidian, pointed at that vault, shows it beside the notes a person wrote.

## Usage

Type `/pmb` in the agent and the commands complete. Each one is a markdown prompt that tells the agent which MCP tool to call, so the same commands work in Claude Code, Codex and opencode.

| Command | Does |
| :- | :- |
| `/pmb-setup` | Once per machine, from this checkout: starts the stack, wires the three agents, installs the commands |
| `/pmb-init root\|brain [folder]` | Writes the folder's one-word `.pmb` role, scaffolds `memory/` for a brain, then digests the folder. With an embedding API it asks first, naming the provider |
| `/pmb-digest [folder]` | Chunks and embeds the folder's markdown into the memory named after it, maps its code, and stores one code card per source file beside the notes |
| `/pmb-status [folder]` | Markdown on disk against what was digested, every memory in the database, the embedding model, and the running job |
| `/pmb-recall <question>` | Answers only from the memory, notes and code cards alike, with the source file for every claim |
| `/pmb-code [question]` | Asks the Graphify code map where something lives; with no question, the codebase's hubs |
| `/pmb-map [brain]` | Switches which memory this session reads from |
| `/pmb-memory-digest` | Writes what the session learned as one note in `memory/`, then digests it |
| `/pmb-memory-no-digest` | Writes the note only, for a batch of notes or a review before digesting |
| `/pmb-reset [folder\|all]` | Deletes a memory from the database after asking you. Never touches a markdown file |

**Asking a question needs no command.** The server's instructions tell the agent to call `recall` before answering anything about a project's rules or history. `/pmb-recall` is for when the memory must be the only source.

The commands are thin. The work is six MCP tools, which any MCP client can call directly:

| Tool | Writes | Does |
| :- | :- | :- |
| `recall(query, brain, top_k)` | Nothing | Passages from one brain, or several comma-separated, each labelled `(note)` or `(code)` with the file it came from |
| `brains()` | Nothing | Every memory and its document count |
| `status(folder)` | Nothing | What `/pmb-status` shows |
| `code_map(brain, question)` | Nothing | Graphify's answer from the folder's code map |
| `digest(folder, wait_seconds)` | The index and the vault | Starts a digest in the background and returns the report when it ends |
| `reset(folder, confirm, everything)` | The index and the vault | Deletes a memory; `confirm` must repeat the brain name, or `root:<name>` for a root |

**A long digest is waited on, not timed out.** `digest` returns within 45 seconds, under Codex's default tool timeout. If the job is still running it says so, and calling `digest` again with the same folder keeps waiting on the same job instead of starting another.

The report counts the markdown digested and, on its `code:` line, the code cards, one per source file. Its `skipped:` line names every file the exclusion list kept out of both the memory and the code map. A folder holding neither markdown nor source is refused with `no markdown or source under ..., so there is nothing to remember`.

## How It Works

```mermaid
flowchart LR
  A["Agent: Claude Code, Codex or opencode"] -->|"/pmb-* command"| T["MCP tools on 127.0.0.1:9000"]
  T -->|recall, status| R["Retrieval, scoped per brain"]
  T -->|digest, reset| J["One background job"]
  T -->|code_map| G["Graphify query"]
  J --> C["Cognee pipeline: classify, chunk, embed"]
  J --> GX["Graphify extract: tree-sitter"]
  W[("PMB_WORKSPACE, read-only")] --> J
  C --> P[("Postgres 18 with pgvector")]
  R --> P
  GX -->|code cards| C
  GX --> V[("Obsidian vault: graph/code/brain")]
  E["Embedding: the ollama service or an API"] --- C
```

One Docker stack runs three services: Postgres, the `ollama` embedding service, and the MCP server, after a one-shot `folders` step that makes the server's two writable folders its own on Linux. The server is the only process an agent talks to, and it does everything: it answers searches from Postgres, runs digests as a background subprocess, and queries the code map.

**The folder is the unit, and its name is the memory unless its `.pmb` names one.** `docs/` becomes the memory `docs`. A `.pmb` holding `brain my-notes`, or the bare name `my-notes`, makes it the memory `my-notes`, so two folders called `docs` can be two memories. A brain name is lowercase letters, digits, `_` and `-`, at most 64 characters, starting with a letter or a digit, so a folder whose own name has a dot or a space needs a name in its `.pmb`. A folder whose name another folder already holds is refused, naming the folder that holds it. A `.pmb` holding `root` makes every child its own memory, digested in three groups: brains named by their own folder, then other children named by their folder, then children named by their `.pmb`, so the vault, whose `.pmb` holds only `brain`, goes first. One database holds every memory, and `brain` on each call chooses which one answers.

### What Cognee Does Here

Cognee is the ingestion and retrieval engine. On a digest it reads each markdown file and each code card, classifies it, splits it into chunks of at most 350 tokens, embeds every chunk, and stores the text, the vectors and the document links in Postgres, which holds the relational, vector and graph stores at once. On `recall` it embeds the question and returns the nearest chunks.

PlugMyBrain runs three of Cognee's five default pipeline steps. The step it removes, `extract_graph_and_summarize`, is the only one that calls a chat model, and it was the whole bill: structured JSON per chunk, roughly $9 for a 3.6MB corpus. Without it Cognee is a chunker, an embedder and a store, which is all retrieval needs.

Two things Cognee does not do, so PlugMyBrain does them:

- **Scoping a search to one brain.** Cognee keeps every memory in one vector collection and its `datasets` argument does not filter a search. A digest tags every chunk with its brain, so `recall` asks for that brain's chunks in the query itself, before the result count is cut, then keeps only chunks whose document id belongs to the brain in Postgres. By id rather than by file name, so two brains that both hold a `README.md` never answer for each other, and a small brain answers the same however large the others grow.
- **The vector index.** Cognee creates vector tables with no index. After every digest PlugMyBrain gives each table the index its row count deserves: exact search below 10,000 rows, where an approximate index is slower, and IVFFlat above it.

### What Graphify Does Here

Graphify builds the code map. On every digest it parses the folder's source with tree-sitter, locally and with no model, into a graph of files, classes, functions, imports and calls, then clusters it into communities and writes a report. The raw `graph.json` stays in this checkout's `graph/<brain>/`, and the report is copied into the vault so Obsidian shows it beside the notes.

`code_map` queries that graph. A question returns the code that answers it and how it connects; no question returns the most connected nodes, the hubs that explain an unfamiliar codebase fastest. An agent reads that instead of walking the tree, so finding where something lives costs no model tokens and no grep output.

**A digest also turns the graph into one code card per source file**, stored in the same brain as the notes, so one `recall` answers from both. A card holds the file's path relative to the folder, the names and kinds of its symbols, their line numbers, and what each calls, is used by and imports. **It never holds a line of the source.** The exclusion list that keeps a file out of the memory keeps it out of the code map too, in any letter case; the checkout's `.graphifyignore` matters only when Graphify is run by hand.

**Cognee answers "what do we know about X". Graphify answers "where in the code is X".** Markdown and code cards go to Cognee, and source goes only to Graphify, so the source itself is never embedded. With an API for the embedding, a card's paths, names, lines and connections leave the machine, and `/pmb-init` asks before its first digest for that reason.

### The Markdown Is the Memory

Postgres and the code map are indexes. Delete either and a digest rebuilds it from the files. Nothing writes into Cognee except a digest of a file on disk, so a note an agent wants to keep is written as markdown into the folder's `memory/` by `/pmb-memory-digest`, reviewed like any other file, and committed.

The server mounts `PMB_WORKSPACE` read-only. It cannot change a project even by mistake; its only writes are the database and the vault's `graph/`.

## Why It Holds Up

- **No terminal after setup.** Digest, status, reset, recall and the code map are all MCP tools behind slash commands. Nobody types `docker` again.
- **Nothing to pay per question.** Retrieval embeds the question and reads Postgres. With Ollama, digesting costs nothing either.
- **Portable across models.** The memory is markdown in git. Switching agent, embedding model or database costs a reindex, not a migration, and a model that has never seen this project reads the same files.
- **Sourced answers.** Every passage carries the file it came from, and an empty result says so rather than letting the agent guess.
- **Small surface, on purpose.** Six tools, four of them read-only. Every tool an agent can see costs context on every turn, which is why Cognee's own MCP server, with eleven tools and three that write into the index behind the markdown's back, was replaced.
- **Safe by construction.** A read-only workspace, a secret exclusion list applied before anything is embedded, loopback-only ports, a confirmation that must repeat the brain name before a reset, and a refusal to mix two embedding models in one database.
- **One stack, many memories.** Every project on the machine lives in one database; switching is a word on the next call, not a restart.
- **Obsidian as the window.** The notes a person wrote and the code maps a digest generated sit in one vault and one graph view.

## Embeddings Come From Ollama or an API

The embedding model is the only model in PlugMyBrain. `.env` starts on Ollama; an API is a choice made in `.env`:

| | Ollama, the default | API |
| :- | :- | :- |
| `EMBEDDING_PROVIDER` | `ollama` | `voyage`, or any LiteLLM embedding provider |
| `EMBEDDING_MODEL` | `bge-m3:567m`, pulled by the stack's `ollama` service | `voyage/voyage-3.5` |
| `EMBEDDING_DIMENSIONS` | `1024` | `1024` |
| `EMBEDDING_API_KEY` | Not used | Required |
| `EMBEDDING_ENDPOINT` | Unset, for the stack's service; set only for an Ollama installed on the host | Only for an Atlas-issued Voyage key |
| `COMPOSE_PROFILES` | `ollama`, which starts the stack's `ollama` service | Empty, so Ollama is never pulled |
| Start the stack with | `docker compose up -d --build` | `docker compose up -d --build` |
| Text leaves the machine | No | Yes, every chunk |
| Cost | None | Per token; the Voyage free tier covers a personal corpus |

The `ollama` service publishes no port: only the server reaches it, over the compose network. It runs as an unprivileged user, and pulls `bge-m3:567m` by that exact tag: 1024 dimensions, multilingual, and an 8,192-token context. Another Ollama model needs `docker compose exec ollama ollama pull <model>` before `.env` names it. On the first start after an upgrade, a one-shot `ollama-volume` step hands the model volume an earlier version wrote over to that user, so the model is not downloaded again.

**To stay on Voyage, or move to it, set the Voyage lines and leave `COMPOSE_PROFILES` empty.** In `.env`, replace the three Ollama lines with the Voyage block `.env.example` shows, with your key in `EMBEDDING_API_KEY`, set `COMPOSE_PROFILES=` with nothing after it, then run `docker compose up -d --build`. The empty profile keeps the `ollama` service out of the stack, so it is never downloaded. A `.env` that already names Voyage and has no `COMPOSE_PROFILES` line needs no change.

**An existing install that embeds with the stack's Ollama adds one line to `.env` before its first rebuild after this version.** The `ollama` service now starts only under the Compose profile `ollama`, and a `.env` written before it lacks the line, so the stack would come up without Ollama and every digest and `recall` would fail to connect. Add:

```text
COMPOSE_PROFILES=ollama
```

A `.env` that names an API provider leaves it empty.

**Every existing install rebuilds its memory once after updating to this version.** Cognee 1.5.0 changes the database schema, so once the stack is rebuilt, run `/pmb-reset all`, confirming `everything`, then `/pmb-digest` once for each brain. No markdown file is touched: the memory is rebuilt from them. With an API embedding, that digest embeds every note and code card again, which a paid provider bills.

**An earlier checkout embedding with Ollama on the host names that endpoint, or moves to the service.** With `EMBEDDING_ENDPOINT` unset, the server now reaches the stack's `ollama` service rather than the host, and an untagged `EMBEDDING_MODEL=bge-m3` means `bge-m3:latest`, which the service does not hold. Either keep the host's Ollama with `EMBEDDING_ENDPOINT=http://host.docker.internal:11434/api/embed`, or set `EMBEDDING_MODEL=bge-m3:567m` and rebuild the memory, as below.

**Changing the model means re-embedding everything.** Vectors from two models rank each other wrong without any error, so the server records which model built the database and refuses a digest or a search with another one. To switch, run `/pmb-reset all`, change `.env`, restart the stack, and `/pmb-digest` again.

**Keep `EMBEDDING_DIMENSIONS` at 2000 or below.** pgvector will not index a wider vector, and it does not fail loudly: every search becomes a sequential scan. The server refuses to start above it.

## Configuration

Every variable the project reads. Names only; the values live in `.env`, which is never committed.

| Variable | Required | Description |
| :- | :- | :- |
| `PMB_WORKSPACE` | Yes | Absolute path of the folder holding every project to remember. Mounted read-only. The only value set by hand |
| `DB_PASSWORD` | Yes | Postgres password: 16 characters or more, letters, digits, `_` and `-` only. Setup generates one, and Postgres keeps the first one its volume was created with |
| `DB_NAME` `DB_USERNAME` | Yes | Postgres database and user. `plugmybrain` by default |
| `DB_HOST` `DB_PORT` | No | Postgres as the host sees it, for the development CLI. Compose sets the server's own |
| `EMBEDDING_PROVIDER` `EMBEDDING_MODEL` | Yes | The embedding model, `ollama` and `bge-m3:567m` as `.env.example` sets them. See [Embeddings](#embeddings-come-from-ollama-or-an-api) |
| `EMBEDDING_DIMENSIONS` | Yes | `1024`. Above 2000 the server refuses to start |
| `EMBEDDING_API_KEY` | For an API | The embedding provider's key |
| `EMBEDDING_ENDPOINT` | No | An Atlas-issued Voyage key, or an Ollama installed on the host. Unset, Ollama is the stack's `ollama` service |
| `COMPOSE_PROFILES` | For Ollama | `ollama`, as `.env.example` sets it, starts the stack's `ollama` service. Empty when embedding through an API, so Ollama is never pulled |
| `EMBEDDING_RATE_LIMIT_*` `EMBEDDING_BATCH_SIZE` | No | Throttling, for the Voyage free tier without a payment method |
| `PMB_DOCS` | No | The vault generated notes go into, such as an Obsidian vault. Defaults to `graph/_vault` in this checkout. A checkout that relied on the earlier default, a `docs` folder beside it, sets this to that folder's absolute path |
| `MCP_PUBLISH_PORT` | No | Host port for the MCP server. Default `9000` |
| `DB_PUBLISH_PORT` | No | Host port for Postgres. `15432` on a laptop through `compose.override.yaml` |
| `PMB_DB_HOST` `PMB_DB_PORT` | No | Postgres somewhere else, such as a VM through the tunnel |
| `POOL_ARGS` `VECTOR_POOL_ARGS` | No | Connection pool sizing |
| `CHUNK_SIZE` | No | Tokens per chunk, 1 to 350, default 350. Outside that the server refuses to start, and a change needs `/pmb-reset all` and a digest of each brain |
| `PMB_INDEX` `PMB_INDEX_THRESHOLD` | No | `auto`, `exact`, `ivfflat` or `hnsw`, and the row count where `auto` switches |
| `BACKUP_BUCKET` `BACKUP_KEEP_DAYS` | No | VM only. Nightly `pg_dump` target and retention |
| `PMB_VM` `PMB_ZONE` `PMB_PROJECT` | No | Laptop only, for `scripts/tunnel.ps1` |
| `COMPOSE_FILE` | No | Development only: the three compose files that mount `core/` into the server. See [Development](#development) |

| Port | Service | Bound to |
| :- | :- | :- |
| `9000` | MCP server, streamable HTTP at `/mcp` | `127.0.0.1` |
| `15432` | Postgres on a laptop, `5432` on a VM | `127.0.0.1` |

## Data

| Item | Location | Notes |
| :- | :- | :- |
| The memory itself | `<folder>/memory/` | Committed in that folder's repository. Human-authored, the source of truth |
| Folder role | `<folder>/.pmb` | Committed, so a clone on another machine knows the layout |
| Chunks and vectors | Docker volume `pmb-pgdata` | Rebuilt by a digest |
| Cognee system state | Docker volume `pmb-cognee` | Rebuilt by a digest |
| The local embedding model | Docker volume `pmb-ollama` | Pulled by the `ollama` service on its first start. A reset never touches it |
| Code map, raw | `graph/<brain>/` in this checkout | Gitignored. Rebuilt by a digest |
| The vault | `graph/_vault/` in this checkout, or `PMB_DOCS` | Gitignored here, under `graph/`. A reset never deletes it |
| Code map report | `<vault>/graph/code/<brain>/` | Gitignored in the vault. Rebuilt by a digest, deleted by a reset |
| `.env` | This checkout | Gitignored. Holds the keys |

## Postgres Can Live on a VM

The default is everything on the laptop. When the database should outlive the laptop, Postgres moves to a small always-on VM and **the server stays on the laptop**, because it has to read the folders it digests.

On the VM, from a checkout with its own `.env` (mode `600`):

```bash
sudo bash scripts/provision-vm.sh
sudo docker compose up -d postgres
```

`provision-vm.sh` adds swap, refuses a disk under 25GB, enables Docker at boot and sets the timezone. Nothing on the VM listens beyond loopback; the only way in is SSH through IAP.

On the laptop, open the tunnel and point the server at it:

```powershell
$env:PMB_VM="plugmybrain"; $env:PMB_ZONE="asia-southeast1-a"; $env:PMB_PROJECT="your-project"
.\scripts\tunnel.ps1
```

Then set `PMB_DB_HOST=host.docker.internal` and `PMB_DB_PORT=25432` in `.env`, and start the server and the local embedding without Postgres. `--no-deps` starts only the services named, so each one-shot step is named too, before the service that waits on it: `folders` before `mcp`, and `ollama-volume` before `ollama`:

```bash
docker compose up -d --no-deps folders ollama-volume ollama mcp
```

With an API for the embedding, leave out `ollama-volume` and `ollama`.

`scripts/backup.sh` runs a nightly `pg_dump` to a GCS bucket from cron on the VM and exits non-zero on an empty dump or a nearly full disk. **Restore once into a scratch database before trusting it.** The markdown remains the real backup: the whole database comes back from a digest.

## Project Structure

```text
core/
  server.py      # the MCP server: six tools, and the only thing an agent talks to
  jobs.py        # one background digest or reset at a time, as a subprocess
  ingest.py      # Cognee add, chunk and embed, then the vector index
  codecards.py   # one code card per source file, from Graphify's graph
  retrieve.py    # search scoped to a brain by document id
  manage.py      # status, reset, and the embedding model guard
  config.py      # paths, folder roles, workspace mapping, the exclusion list, startup checks
  cli.py         # what a job runs inside the container: digest, list, reset
  bootstrap.py   # once per machine: creates .env, wires Claude Code, Codex and opencode, installs the commands
commands/        # the /pmb-* slash commands, installed into Claude Code, Codex and opencode
.claude/commands/pmb-setup.md   # /pmb-setup, available inside this checkout
compose.yaml     # postgres, the ollama embedding service, and the mcp server
.github/workflows/ci.yml   # the checks every push and pull request runs
scripts/         # provision-vm.sh, tunnel.ps1, backup.sh, init-pgvector.sql
test/
docs/PRD.md      # what this is for, and what it deliberately is not
```

## Development

Conda, an environment named `env`, Python 3.13. The image does not need it; it is for tests, the linter and the audits. Then run the install lines CI runs: `setuptools` from `requirements.lock` first, then `requirements.lock` for the server and `requirements-ci.lock` for the test and audit tools, then the project with no dependencies; a package `environment.yml` already installed at the locked version is kept as it is, so only CI and the image are hash-checked end to end.

```bash
conda env update -f environment.yml
conda activate env
python -m pip install --require-hashes --only-binary :all: -c requirements.lock setuptools
python -m pip install --require-hashes --only-binary :all: --no-binary langdetect --no-build-isolation -r requirements.lock -r requirements-ci.lock
python -m pip install --no-deps --no-build-isolation -e .
ruff format --check .
ruff check .
pytest
```

**`pytest` needs Docker running, and nothing else.** The suite starts its own PostgreSQL with pgvector through testcontainers and embeds with a stub, so it needs no key, no `.env` and no running stack.

CI runs these on every push and pull request, together with `gitleaks`, `bandit` and `pip-audit`. [CONTRIBUTING.md](CONTRIBUTING.md#code-style-and-tests) shows how to run every one of them locally.

**A change to the server's Python is live after a restart, with no image rebuild.** Name all three compose files in `COMPOSE_FILE` in `.env`, with `;` between them on Windows and `:` elsewhere:

```dotenv
# Windows
COMPOSE_FILE=compose.yaml;compose.override.yaml;compose.dev.yaml
# macOS and Linux
COMPOSE_FILE=compose.yaml:compose.override.yaml:compose.dev.yaml
```

**Name `compose.override.yaml` too.** A set `COMPOSE_FILE` stops Compose loading `compose.override.yaml` by itself, so leaving it out recreates Postgres on port 5432, which a development machine usually already owns.

Then recreate the server once, which mounts the checkout's `core/` read-only over the image's copy, and restart it after each change:

```bash
docker compose up -d
docker compose restart mcp
```

A change to a dependency or the `Dockerfile` still needs `docker compose up -d --build`. A change to a command in `commands/` is live after `python -m core.bootstrap` and an agent restart.

The branches follow a promotion path, `dev` to `staging` to `main`. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Known Limitations

- **Only markdown is digested as text.** Source enters the memory only as code cards, and PDF, docx and csv are not read at all. Convert them first.
- **There is no entity graph.** `recall` matches text within documents. A question answered only by traversing between documents is not answered; Graphify covers that for code, and for prose it is the price of having no chat model.
- **The server sees only `PMB_WORKSPACE`.** A folder elsewhere is refused. Widening it means editing `.env` and recreating the server, and everything inside it becomes readable by the container.
- **A root with a long folder name cannot be reset as a root.** `confirm` is capped at 64 characters and a root's is `root:<name>`, so a root whose folder name runs past 59 characters is refused. Reset each child brain instead.
- **One job at a time.** A second digest or a reset while one runs is refused with `Busy`. Searches still work during a digest.
- **The embedding model and the chunk size are locked to the database.** Changing either is a full reset and re-digest; the server refuses to mix two.
- **A database digested before this guard existed is not protected.** The first digest records whichever model is configured at that moment, so switch models only after `/pmb-reset all`.
- **The secret filter matches names, not contents.** `.env`, keys and credential files are never read, but a secret pasted into an ordinary `.md` is embedded like any other text, and with an API it leaves the machine.
- **The first corpus gets no vector index, on purpose.** Below 10,000 chunks exact search is faster than IVFFlat. `/pmb-digest` reports which index each table got and why.
- **HNSW is opt-in and wants about 4 GiB to build.** On a 2 GiB machine the build is what gets killed. Set `PMB_INDEX=hnsw` only after resizing.
- **Postgres-as-graph is a Cognee demo feature.** It is used so one database holds every store. If it proves unstable, `GRAPH_DATABASE_PROVIDER=kuzu` works locally with no other change.
- **`host.docker.internal` reaches loopback ports only on Docker Desktop.** On Linux the remote-Postgres tunnel, and an Ollama installed on the host, must listen on the Docker bridge instead.
- **No temporal layer.** Nothing here answers "what did I know in March". Git history does.

## License

To be confirmed.
