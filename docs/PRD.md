# PRD: PlugMyBrain

| Field | Value |
| :- | :- |
| Owner | rahfianugerah |
| Date | 22 November 2026 |
| Status | <code style="color: green">Approved</code> by the CTO on 2026-11-22 |
| Goal | Every MCP coding agent on a machine, whoever makes it, answers from one shared, sourced memory of the projects it works on, their notes and their code, served from one Docker stack anyone can run for free, with nothing to pay per question |

## Problem

A coding agent starts every session with no memory of the project. It rereads the same rules, decisions and history each time, pays for that in tokens, and still answers from general knowledge when it reads the wrong file. A memory kept inside one vendor's product does not help either: it is gone the day the model changes.

The earlier version of PlugMyBrain solved the memory but not the friction. Every digest, status check and reset was a `docker compose run` typed by hand, with a different form for Git Bash and PowerShell and a mount path that had to repeat the folder name exactly. A chat-model extraction step also made one digest of a 3.6MB corpus cost about $9.

Three problems remain after that rework. **The memory and the code map do not meet.** Cognee holds the notes, while Graphify's map of the code sits in a file Cognee never reads, so an agent asking how the code is built makes a second call or falls back to searching the tree and reading files, which is the token cost the project exists to remove. Graphify drops environment files, keys and credential-named files by its own rules, but PlugMyBrain's exclusion list never reaches it, so a `keys/` folder, a database dump or a backup in a project is mapped, and docstrings and comments enter the map as text.

**The memory drifts from the disk and overspends.** A digest only adds, so a note edited or deleted keeps answering with its old text. A reply can carry fifteen passages of up to about 1,500 tokens each, because chunk sizes meant as characters are counted by Cognee in tokens. Two folders with the same name merge into one memory, a passage names only its file name, so the agent cannot tell which `README.md` it came from, and any web page open in the browser can call the server's tools through DNS rebinding.

**It runs well only for its author.** Setup wires two agents, Claude Code and Codex, and not opencode or any other MCP agent. It assumes a sibling Obsidian vault checkout, builds a large image on first run, defaults to an embedding API that needs a key, and carries no license, so a stranger may not legally reuse it. The owner does not reliably see the result while developing it either: in the intake session on 22 November 2026 the agent could not reach the server at all, and a code change reaches the running server only after an image rebuild.

## Users

- The owner, daily: one developer working across personal and work repositories with Claude Code and Codex on Windows, with the standards and decisions for each kept as markdown in an Obsidian vault.
- Any developer who clones the public repository to give their own MCP agent a memory: Claude Code, Codex, opencode, or another agent that speaks MCP, on Windows, macOS or Linux. They are assumed to run Docker, and are not assumed to have an embedding API key, Obsidian, or a sibling vault checkout. How many: To be confirmed <code style="color: yellow">Needs Confirmation</code>.

## What Is Built

Built today:

- Make any folder of markdown a memory named after the folder, from the agent, with `/pmb-digest`.
- Give a parent folder the `root` role so one digest makes every child project its own memory, the rules folder first.
- Answer a question from one memory or several, with the source file for every passage, through `recall` or `/pmb-recall`.
- Ask where something lives in a codebase through a code map Graphify extracts locally, through `code_map` or `/pmb-code`.
- Write what a session learned as one reviewed markdown note in the folder's `memory/`, and digest it or not, with `/pmb-memory-digest` and `/pmb-memory-no-digest`.
- See what a folder holds against what was digested, the embedding model, and the running job, with `/pmb-status`.
- Switch which memory a session reads with `/pmb-map`, and delete a memory with a confirmed `/pmb-reset`.
- Embed with an API, Voyage by default, or with a local Ollama model and no key.
- Set the machine up once with `/pmb-setup`, after which no terminal command is needed.
- Keep Postgres on an always-on VM when the database should outlive the laptop.

Planned in this phase:

- Map every source file in a folder with Graphify at `/pmb-init` as well as at `/pmb-digest`, while every file on the exclusion list, such as environment files, keys, credential files, dumps and backups, stays out of the map whatever the folder's own ignore files say.
- Ask one question with `recall` and get passages from both the notes and the code map, each naming its file by its path in the folder. The agent then opens the one file a passage names instead of searching the tree.
- Get each answer within a fixed token budget and a fixed time, so recalling costs fewer tokens than reading the files it points at.
- Recall what a folder holds now: a file edited or deleted since the last digest no longer answers with its old text.
- Keep two folders that share a name as two memories, by naming the brain in the folder's `.pmb`.
- Ask `code_map` how the code connects and get the answer from the memory itself, once a spike shows the memory answers in time.
- Connect any MCP agent: setup wires Claude Code, Codex and opencode, and any other agent that speaks MCP over HTTP connects from one documented snippet.
- Run from a fresh clone with Docker and an agent alone, on a local PC or the user's own VM: no embedding API key, no Obsidian vault and no sibling folder.
- Find the server running whenever the agent starts, or be told the one step that starts it.
- Keep the server closed to web pages and to other machines: only an agent on the same machine, or one coming through the user's own tunnel, reaches it.
- Have every change checked for failing tests, vulnerable dependencies and leaked secrets before it reaches `main`.
- While developing PlugMyBrain, see a source change in the running server without rebuilding the image.

## What Is Not Built

- **A chat model, or a written answer.** The agent asking already has a model. A second one would add a bill and a place for answers to drift from their sources.
- **An entity graph across markdown documents.** It needs a chat model to extract entities, which is the cost removed on purpose. The code gets its connections from Graphify instead, with no model.
- **Source file contents in the memory.** What enters Cognee from the code is Graphify's extracted structure: names, files, lines and connections. The code itself stays on disk, and the agent reads the one file a passage names. Embedding whole files would multiply the embedding bill and, with an API, send the code to the provider.
- **A seventh MCP tool for the code.** The code map reaches the agent through `recall` and `code_map`. Every tool an agent can see costs context on every turn.
- **Formats other than markdown and source code.** PDF, docx and csv are converted by the user first. Obsidian is the viewer and markdown is the substrate.
- **Writing into a project from the server.** The workspace is mounted read-only. Notes are written by the agent's own file tools, where the user sees and reviews them.
- **Writing into the index directly.** A note that exists only in the database is lost at the next rebuild.
- **Accounts, authentication or multiple tenants.** It is one person's memory behind loopback.
- **A web interface or a dashboard.** The agent's chat is the interface, and Obsidian is an optional viewer.
- **A hosted service.** It runs on the user's machine, or on the user's own VM.
- **A published image or an image registry.** Users clone the repository and build the image on their own machine. A registry is one more account and one more thing that can lapse.
- **Wiring every MCP agent by name.** Setup wires the agents this document names; any other connects through the documented snippet.
- **Questions about the past state of the memory.** Git history answers those.

## Success Measure

- From a fresh clone to a first sourced `recall` answer using only the setup step and slash commands, with no `docker` command typed by the user after `/pmb-setup`.
- A `recall` against one brain never returns a passage from another, including when both hold a file with the same name.
- With the default configuration, a digest and a `recall` send nothing off the machine and cost nothing.
- A second digest of an unchanged folder embeds nothing new.
- After a note is deleted and its folder digested, no `recall` returns a passage from it.
- Every digest, status and reset completes or reports progress within one tool call of 45 seconds, under Codex's default timeout.
- A `recall` asking where something lives in a digested codebase returns, in one call, a passage from its code map naming the source file.
- In a folder with no ignore file of its own, no file on the exclusion list appears in its code map or in any `recall` passage.
- Claude Code, Codex and opencode each list the six tools after setup and one restart.
- A `recall` reply holds at most 2,000 tokens and 5 passages by default, and answers within 3 seconds for 95% of calls on a warm server.
- From a fresh clone, on a Windows, macOS or Linux machine with Docker and an MCP agent installed, the first sourced `recall` is reached with no API key and no Obsidian, the image built on that machine.
- A request to the server carrying a non-loopback `Host` or `Origin`, as a web page would send, is refused.
- After the machine restarts, the first tool call of a new agent session succeeds with no command typed.
- A change to a Python file in the server's source answers in the running server after one command, with no image rebuild.

## Constraints

- One PostgreSQL 18 database with pgvector holds the relational, vector and graph stores.
- Embeddings are at most 2000 dimensions, the widest pgvector indexes; 1024 by default.
- The server is capped at 1500 MB and runs one job at a time. The stack runs its own embedding model by default, so it needs more than the earlier 2 GiB; the machine size it fits is To be confirmed <code style="color: yellow">Needs Confirmation</code> (proposed 4 GiB).
- Self-hosted only: the user clones the repository and runs the stack on a local PC with Windows, macOS or Linux, or on their own VM. There is no image registry.
- The server reads only the folder in `PMB_WORKSPACE`, read-only.
- Ingestion runs in the Linux container: on the Windows host Cognee's subprocess workers hang.
- Everything runs in Docker containers. The one-time agent wiring runs a Python 3.10 or later on the host, standard library only.
- Cognee is pinned at 1.5.0, `mcp` at 2.2.0 and Graphify at 0.9.70, each with its hashes in a lock file; all three are internal APIs this project depends on.
- Postgres as Cognee's graph store is released by Cognee as a demo feature. Whether its terms allow a public release that depends on it is To be confirmed <code style="color: yellow">Needs Confirmation</code>.
- Every port binds to loopback.
- No public release before the owner adds the license, which the owner does at the end of this phase.
- A change reaches `main` only through `dev` and `staging`, by a pull request the owner approves at each stage.

## Data

- **Read:** every markdown file under a digested folder, except paths on the exclusion list (environment files, keys, credential files, `keys/`, `.git`, `node_modules`, Terraform variables and state, dumps, backups and exports), and except a file or folder whose real path leaves the digested folder. Source files are read by Graphify, locally, and the same exclusion list applies to them.
- **Written:** chunk text, vectors and document links in Postgres; the code map report in the vault's `graph/code/`; `graph.json` in the checkout; and for each source file, the names, paths, lines and connections of its code, never its contents, in the same database as the notes. Nothing is written into a digested folder.
- **Leaves the machine:** with an API provider, the text of each chunk that passed the exclusion list, the code map's allowed fields (path in the folder, names and kinds, lines, connections), and each `recall` query. Never file contents, docstrings, comments, string literals, absolute paths or configuration values. With the default configuration, the stack's own Ollama model, nothing leaves.
- **Personal data:** whatever the user's markdown holds. The project collects none of its own, and the name-based exclusion list does not catch a secret pasted into an ordinary note.

## Open Questions

- **How many public users** are expected. Decided by the owner.
- **Which license** the owner adds at the end of this phase. Decided by the owner.
- **Cognee's terms for Postgres as a graph store** in a public release. Decided by the owner, before the public release.
- **The numbers not yet set:** the first `recall` after a start (proposed 15 seconds), the `code_map` response time (proposed 5 seconds for 95% of calls), the brain size the `recall` time holds for (proposed 10,000 chunks), the QA question set (proposed 20 questions), the machine size the stack fits (proposed 4 GiB), the spike's graph size (proposed about 10,000 nodes), and the first-run time. Decided by the owner; each is marked in `docs/SRS.md`.
- **Distribution as a Claude Code plugin**, which would install the commands and register the server in one step. Not planned in this phase. Decided by the owner.
