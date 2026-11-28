# SRS: PlugMyBrain

| Field | Value |
| :- | :- |
| Derived from | `docs/PRD.md`, approved 2026-11-22 |
| Date | 2026-11-28 |
| Status | <code style="color: green">Approved</code> by the CTO on 2026-11-22 |

## 1. Introduction

### 1.1 Purpose

This document turns `docs/PRD.md` into numbered requirements that can each be checked as true or false. The owner approves it, the engineers build to it, QA tests against it, and every commit and test cites the codes it satisfies. `docs/PLAN.md` maps each feature to its codes.

### 1.2 Scope

PlugMyBrain is an MCP server in one Docker stack. It digests folders of markdown into Cognee, maps source code with Graphify, and answers a coding agent's questions with passages that name their source file.

- **Inside:** the MCP server and its six tools, the `/pmb-*` slash commands, the one-time setup that wires the agents, the Postgres container, the Ollama embedding service, and the optional Postgres on a VM.
- **Outside:** the agents themselves, an API embedding provider, Obsidian, the user's markdown and source, the `LICENSE` text, which the owner adds, and everything in the PRD's What Is Not Built.

### 1.3 Definitions and Acronyms

| Term | Meaning |
| :- | :- |
| Brain, memory | Everything digested from one folder, named after the folder, lowercased, or by the name in its `.pmb` (`FR-DIG-11`) |
| Brain pattern | `^[a-z0-9][a-z0-9_-]{0,63}\Z`, which every brain name matches: no dot, because Cognee refuses a dotted dataset name |
| Root | A folder whose `.pmb` file holds `root`; a digest of it digests every child |
| Digest | The job that chunks and embeds a folder's markdown and maps its code |
| Recall | The `recall` tool: a search over one or more brains that returns passages with their source files |
| Passage | One retrieved piece of text and the file it came from |
| Code map | The graph Graphify extracts from a folder's source: files, classes, functions, imports and calls |
| Code card | The text built from the code map for one source file: its path relative to the brain's folder, the names, kinds and lines of what it defines, and its connections, limited to the fields in `NFR-SEC-06` |
| Code-map passage | A passage built from a code card, naming a code element, its file and line, and its connections |
| Exclusion list | The file names and directories that are never read. Today: `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `credentials.json`, `env-vars.yaml`, `jwt-secret.txt`, and the directories `keys`, `.git`, `.venv`, `venv`, `node_modules`, `dist`, `build`, `__pycache__`, `graph`, `graphify-out`, `.obsidian`. `NFR-SEC-03` adds `*.tfvars`, `*.tfstate*`, `*.dump`, `*.bak`, `backups/` and `exports/` |
| Workspace | The host folder named by `PMB_WORKSPACE`, mounted read-only into the server |
| Vault | The folder named by `PMB_DOCS`, where the code map report is written |
| Local model | An embedding model running on the user's machine with no key: the stack's own Ollama service, or Ollama on the host |
| API provider | An embedding provider reached over the network with a key, such as Voyage; any provider but the local model |
| Default configuration | `.env` as setup creates it from `.env.example`, with only `PMB_WORKSPACE` set by the user. It embeds with the stack's own Ollama service |
| Spike | A short build that measures one risk before a feature depends on it |
| MCP | Model Context Protocol, the protocol agents use to call the server's tools |
| Streamable HTTP | The MCP transport the server speaks, at `/mcp` |
| Token count | Of a reply: its characters divided by 4, the measure every reply budget here uses. A chunk's size is counted by the tokenizer Cognee's chunker uses, which is the embedding model's own where Cognee can load it, else TikToken, per `FR-DIG-09` |
| Warm server | A server that has already answered one `recall` since it started |
| p95 | The time within which 95% of measured calls answer |

### 1.4 References

| Reference | Where |
| :- | :- |
| Product requirements | `docs/PRD.md` |
| Plan, features and waves | `docs/PLAN.md` |
| Setup, usage and configuration | `README.md`, `.env.example` |
| Vulnerability reporting | `SECURITY.md` |
| Model Context Protocol | https://modelcontextprotocol.io |
| Cognee | https://docs.cognee.ai |
| Graphify | The `graphifyy` package, version 0.9.70, on PyPI |
| pgvector | https://github.com/pgvector/pgvector |
| Ollama | https://ollama.com |
| opencode | https://opencode.ai/docs |

## 2. Overall Description

### 2.1 Product Perspective

Standalone, and local to the user's machine or the user's own VM. It talks to:

- MCP agents, which call its tools: Claude Code, Codex and opencode, which setup wires, and any other MCP client.
- PostgreSQL with pgvector, in the same stack, or on the user's own VM through a tunnel.
- An embedding provider: an API provider, or a local model, by default the stack's own Ollama service.
- Graphify, run by the server as a local process.
- The host filesystem: the workspace, read-only, and the vault, writable.

### 2.2 Product Functions

| Function | Traces to the PRD's What Is Built | Requirements |
| :- | :- | :- |
| Digest a folder, or every child of a root, into its own memory | Make any folder a memory; give a parent the `root` role | `FR-DIG-01` to `08` |
| Keep the memory current, and each brain separate | Recall what a folder holds now; keep two folders that share a name as two memories | `FR-DIG-09` to `11`, `FR-REC-02`, `FR-REC-08`, `FR-REC-09` |
| Recall sourced passages from one brain or several | Answer a question with the source file for every passage | `FR-REC-01` to `05` |
| Keep a recall within a token budget and a time | Get each answer within a fixed token budget and time | `FR-REC-06`, `FR-REC-07`, `NFR-PERF-01`, `NFR-PERF-02`, `NFR-COST-02` |
| State what an agent spent with and without pmb, measured, in one paragraph | Get each answer within a fixed token budget and a fixed time, so a reply stays smaller than the files it cites | `FR-DOC-02`, `NFR-COST-03` |
| State what the memory is for: answers to why from the record, and one memory across one user's own computers | Answer a question with the source file for every passage; run on a local PC or the user's own VM; only an agent on the same machine, or one through the user's own tunnel, reaches the server | `FR-DOC-03`, `NFR-SEC-28`, `NFR-SEC-29` |
| Map a folder's code at init and digest, keeping excluded files out | Ask where something lives; map every source file except the exclusion list | `FR-CODE-01` to `05`, `FR-CODE-13`, `FR-MEM-03` |
| Hold the code map in the memory, so one recall answers from notes and code | Ask one question and get passages from the notes and the code map | `FR-CODE-06` to `12` |
| Answer `code_map` from the code graph in the memory | Ask `code_map` how the code connects | `FR-CODE-14`, `NFR-PERF-03`, `NFR-SEC-27` |
| Write notes and scaffold a brain | Write what a session learned as one note | `FR-MEM-01`, `FR-MEM-02` |
| Show status, switch brain, reset | See what a folder holds; switch; delete | `FR-ADM` |
| Set up once and wire the agents | Set the machine up once; connect any MCP agent; find the server running | `FR-SET-01` to `08`, `FR-SET-11`, `FR-SET-12` |
| Run from a fresh clone with no key, vault or sibling folder | Run from a fresh clone with Docker and an agent alone, on a local PC or a VM | `FR-SET-09`, `FR-EMB-04`, `FR-DOC-01` |
| Embed with an API or a local model | Embed with an API or a local Ollama model | `FR-EMB`, `NFR-RES-02` |
| Keep the server closed to web pages and other machines | Keep the server closed to web pages and to other machines | `NFR-SEC-01` to `29` |
| Check every change before it reaches `main` | Have every change checked before it reaches `main` | `NFR-TEST-01`, `NFR-TEST-02`, `NFR-SEC-20` |
| Keep Postgres on a VM | Keep Postgres on an always-on VM | `FR-SET-03` |
| Develop PlugMyBrain against the running server | See a source change without rebuilding the image | `FR-DEV` |

### 2.3 User Characteristics

| User | Access | Familiarity |
| :- | :- | :- |
| The owner | Everything on the machine; edits `.env`; runs setup | Expert in the stack, Cognee and Graphify |
| A public user | Clones the repository, runs setup from the README on Windows, macOS or Linux | Runs Docker and an MCP agent; may know nothing of Postgres, Cognee or Graphify |
| The agent | Calls the six tools; reads their descriptions and the server's instructions | Knows only what the tool descriptions and replies say |

There are no roles. Anything that can reach `127.0.0.1` on the machine, or on any of the user's devices while its tunnel to the VM is open, can call every tool, except a web page in the user's browser, which `NFR-SEC-04` refuses.

### 2.4 Constraints

The PRD's Constraints apply in full. At the interfaces, they mean: every port binds to `127.0.0.1`; the workspace is mounted read-only; the server container is capped at 1,500 MB, and the Ollama service runs with its own memory limit; one digest or reset runs at a time; a tool call that starts a job returns within 45 seconds; embeddings are at most 2000 dimensions; the hosts are Windows, macOS and Linux; the image is built on the user's machine, with no registry.

### 2.5 Assumptions and Dependencies

| Assumed | When it is not there |
| :- | :- |
| Docker is running, and the stack is up | The agent's MCP client fails to connect, as in the intake session: `ECONNREFUSED` on `127.0.0.1:9000` |
| `host.docker.internal` reaches the host, for Ollama on the host | A local model on the host cannot be reached, and every digest and recall fails |
| The pinned Ollama image and model tag stay downloadable | A first start cannot embed, and digest and recall fail until the model is pulled |
| The embedding provider answers | Digest and recall fail; nothing else is affected |
| Cognee 1.5.0's internal pipeline and search APIs keep their shape | An upgrade breaks digest or recall; the versions stay pinned |
| Cognee's Postgres graph adapter answers a code graph of about 10,000 nodes in time | The spike fails, `FR-CODE-14` is not built, and `code_map` stays on Graphify |
| Graphify 0.9.70 is installed in the image | The digest reports no code map, and `code_map` replies that the brain has none |
| The agent supports MCP over streamable HTTP | That agent cannot connect; it is out of scope |
| opencode reads a remote MCP server from its `opencode.json` and commands from its command folder | Setup cannot wire opencode, and `FR-SET-04` fails |
| Codex's default tool timeout stays 60 seconds | A tool call over 60 seconds is cut off by Codex |

## 3. Specific Requirements

### 3.1 Functional Requirements

**Digest**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-DIG-01` | Given a folder under the workspace, `digest` chunks and embeds every markdown file under it into the memory named after the folder, lowercased | Must | <code style="color: green">Done</code> |
| `FR-DIG-02` | Given a folder whose `.pmb` holds `root`, `digest` digests every child folder holding markdown, each into its own memory, in three groups: the brains named by their own folder, then the other children named by their own folder, then the children named by their `.pmb`. So a vault whose `.pmb` holds only `brain` digests first, as `NFR-SEC-11` requires of a folder-named child. A child whose `.pmb` repeats its own folder's name, lowercased, counts as named by its folder | Must | <code style="color: green">Done</code> |
| `FR-DIG-03` | `digest` reads no markdown file that matches the exclusion list, and its report lists the files it refused | Must | <code style="color: green">Done</code> |
| `FR-DIG-04` | `digest` returns within 45 seconds: the report if the job ended, otherwise a still-running notice with the log tail; a repeat call with the same folder waits on the same job instead of starting another | Must | <code style="color: green">Done</code> |
| `FR-DIG-05` | While a digest or a reset runs, another digest or reset is refused with a reply starting `Busy:`, and `recall` still answers | Must | <code style="color: green">Done</code> |
| `FR-DIG-06` | A folder outside `PMB_WORKSPACE` is refused with a reply containing `is outside PMB_WORKSPACE` | Must | <code style="color: green">Done</code> |
| `FR-DIG-07` | A second digest of an unchanged folder embeds no new chunk | Must | <code style="color: green">Done</code> |
| `FR-DIG-08` | Files with identical bytes are digested once, and the report names each duplicate | Should | <code style="color: green">Done</code> |
| `FR-DIG-09` | A chunk holds at most 350 tokens, counted by the tokenizer Cognee's chunker uses, which is the embedding model's own where Cognee can load it, else TikToken. The chunk size is part of the recorded embedding signature, so a digest or a `recall` under a different chunk size is refused, naming both, until the memory is reset | Must | <code style="color: green">Done</code> |
| `FR-DIG-10` | After a file is edited or deleted and its folder digested again, no `recall` returns a passage of its old text, and `status` counts only the current files | Must | <code style="color: green">Done</code> |
| `FR-DIG-11` | A folder's `.pmb` may name its brain; the digest then uses that name instead of the folder name, so two folders with the same name can be two brains | Must | <code style="color: green">Done</code> |

**Recall**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-REC-01` | `recall(query, brain, top_k)` returns passages only from the named brain, or from each of several comma-separated brains, each passage headed by its source file, after a `sources:` line listing those files | Must | <code style="color: green">Done</code> |
| `FR-REC-02` | Two brains that each hold a file of the same name never return each other's passages | Must | <code style="color: green">Done</code> |
| `FR-REC-03` | When nothing matches, `recall` returns no passage and replies that nothing in the brain matches | Must | <code style="color: green">Done</code> |
| `FR-REC-04` | `recall` against a brain with no documents replies `no documents in <brain>` and names the fix | Must | <code style="color: green">Done</code> |
| `FR-REC-05` | `brains()` lists every memory in the database with its document count | Must | <code style="color: green">Done</code> |
| `FR-REC-06` | By default a `recall` reply holds at most 2,000 tokens, as the owner decided on 2026-11-22; when passages were left out to stay within it, the reply says how many and how to ask for more | Must | <code style="color: green">Done</code> |
| `FR-REC-07` | `recall` returns at most 5 passages when `top_k` is not given | Must | <code style="color: green">Done</code> |
| `FR-REC-08` | Every passage, and the `sources:` line, names its file by its path relative to the brain's folder, so two `README.md` files in one brain are told apart | Must | <code style="color: green">Done</code> |
| `FR-REC-09` | A `recall` against one brain returns the same passages however many other brains the database holds | Must | <code style="color: green">Done</code> |

**Code map**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-CODE-01` | `digest` builds a code map of the folder's source with Graphify, locally and with no model, and copies its report into the vault's `graph/code/<brain>/` | Must | <code style="color: green">Done</code> |
| `FR-CODE-02` | `code_map(brain, question)` returns the code map's answer, from the brain's code graph, within a 2,000-token budget; with no question, the most connected parts of the codebase. Reworded on 2026-11-24 to match the build, per D18 in `docs/PLAN.md` | Must | <code style="color: green">Done</code> |
| `FR-CODE-03` | `code_map` for a brain with no code map replies that there is none and that a digest builds one | Should | <code style="color: green">Done</code> |
| `FR-CODE-04` | Graphify reads no file on the exclusion list in any digested folder, whether or not that folder has an ignore file of its own | Must | <code style="color: green">Done</code> |
| `FR-CODE-05` | The digest report states how many files the exclusion list kept out of the code map | Should | <code style="color: green">Done</code> |
| `FR-CODE-06` | After a digest, a `recall` asking where a function, class or file in that brain's code is defined returns, in the same reply, at least one code-map passage naming the source file and line | Must | <code style="color: green">Done</code> |
| `FR-CODE-07` | A code-map passage names the connections Graphify recorded for its element: what it calls, what calls it, and what it imports | Should | <code style="color: green">Done</code> |
| `FR-CODE-08` | The code map in the memory follows the source: after a function is deleted and the folder digested again, no `recall` returns a passage naming it | Must | <code style="color: green">Done</code> |
| `FR-CODE-09` | `reset` of a brain removes its code-map passages with its notes, so `recall` on that brain returns nothing afterwards | Must | <code style="color: green">Done</code> |
| `FR-CODE-10` | A folder with no source code digests with no code-map passage and no error | Must | <code style="color: green">Done</code> |
| `FR-CODE-11` | Code-map text reaches an embedding API always, limited to the field allowlist in `NFR-SEC-06`, as the owner decided on 2026-11-22 | Must | <code style="color: yellow">Partial</code> |
| `FR-CODE-12` | No code-map passage holds a source file's contents: it holds names, paths, lines and connections, never a function body | Must | <code style="color: green">Done</code> |
| `FR-CODE-13` | When Graphify fails or runs past its timeout, the digest report says the code map failed and quotes the error, masked per `NFR-SEC-14`; it reports no source files only when the folder holds none | Must | <code style="color: yellow">Partial</code> |
| `FR-CODE-14` | `code_map` answers from the code graph held in the memory for the named brain, without starting a Graphify process; built only if the spike in `docs/PLAN.md` passes | Should | <code style="color: green">Done</code> |

**Roles and notes**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-MEM-01` | `/pmb-init root\|brain` writes the folder's `.pmb` with the role, and for a brain creates `memory/fact/`, `memory/decision/`, `memory/session/`, `memory/reference/` and `memory/README.md`, never overwriting a file that exists | Must | <code style="color: green">Done</code> |
| `FR-MEM-02` | `/pmb-memory-digest` writes one note as `memory/<type>/<slug>.<type>.memory.md` with the agent's own file tools, then digests the folder; `/pmb-memory-no-digest` writes the note only | Must | <code style="color: green">Done</code> |
| `FR-MEM-03` | `/pmb-init` ends with the folder digested: after writing the role and the scaffold, it calls `digest` on the folder and reports the result, so the memory and the code map exist with no second command | Must | <code style="color: yellow">Partial</code> |

**Status, switch and reset**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-ADM-01` | `status(folder)` shows the folder's markdown count against the digested count, its notes in `memory/`, the files skipped as secrets, every memory in the database, the embedding model, and the running job; with no folder, the database alone | Must | <code style="color: green">Done</code> |
| `FR-ADM-02` | `reset` deletes nothing unless `confirm` equals the brain name; for a root, `root:<folder name>`, lowercased, and the reply refusing an unconfirmed root reset lists the child brains it would delete; for everything, `everything` with `everything` true. It then deletes that memory and its generated files, and no markdown file | Must | <code style="color: green">Done</code> |
| `FR-ADM-03` | After `/pmb-map <brain>`, every later `recall` and `code_map` in the session uses that brain, and a name `brains` does not list is refused | Should | <code style="color: green">Done</code> |

**Setup and agents**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-SET-01` | `/pmb-setup`, run in the checkout, checks that `.env` exists, or creates it per `NFR-SEC-15`, reading from it only what `NFR-SEC-17` allows; it starts the stack, registers the server with Claude Code and Codex, and installs the `/pmb-*` commands into both | Must | <code style="color: yellow">Partial</code> |
| `FR-SET-02` | Running setup again leaves an agent already wired unchanged, and removes `/pmb-*` commands no longer shipped | Must | <code style="color: green">Done</code> |
| `FR-SET-03` | Postgres may run on another host, reached through `PMB_DB_HOST` and `PMB_DB_PORT`, with the server otherwise unchanged | Should | <code style="color: green">Done</code> |
| `FR-SET-04` | Setup registers the server with opencode and installs the `/pmb-*` commands where opencode reads commands; after one opencode restart, opencode lists the six tools | Must | <code style="color: yellow">Partial</code> |
| `FR-SET-05` | The README gives the server's address, its transport, and one configuration example with which any MCP client that speaks streamable HTTP connects and lists the six tools, with no other step | Must | <code style="color: green">Done</code> |
| `FR-SET-06` | Setup wires, by name, the further agents the owner lists. Removed on 2026-11-22: setup wires Claude Code, Codex and opencode only, and every other agent connects through `FR-SET-05` | Should | <code style="color: red">Removed</code> |
| `FR-SET-07` | After the machine restarts and Docker is running, the first tool call of a new agent session succeeds with no command typed by the user | Must | <code style="color: yellow">Partial</code> |
| `FR-SET-08` | When the server cannot be reached, every `/pmb-*` command tells the user, in one line, the step that brings it back, instead of only the client's connection error | Must | <code style="color: yellow">Partial</code> |
| `FR-SET-09` | With `PMB_DOCS` unset and no sibling `docs` folder, the stack starts, a digest succeeds, and no folder is created outside the checkout | Must | <code style="color: green">Done</code> |
| `FR-SET-10` | `docker compose up -d` on a fresh clone pulls the published server image for the checked-out version and builds nothing. Removed on 2026-11-22: there is no image registry, and the image is built on the user's machine | Must | <code style="color: red">Removed</code> |
| `FR-SET-11` | The `mcp` service carries a healthcheck against `/health`, and `docker compose ps` shows it healthy once the server answers | Must | <code style="color: green">Done</code> |
| `FR-SET-12` | Setup wires every agent to the port `MCP_PUBLISH_PORT` names in `.env`, or to 9000 when it is unset | Must | <code style="color: yellow">Partial</code> |

**Embedding**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-EMB-01` | The embedding comes from an API provider with a key, or from a local Ollama model with no key | Must | <code style="color: green">Done</code> |
| `FR-EMB-02` | The server records which model built the database, and refuses a digest or a `recall` with another model, naming both | Must | <code style="color: green">Done</code> |
| `FR-EMB-03` | The server refuses to start with `EMBEDDING_DIMENSIONS` above 2000, or with an API provider and no `EMBEDDING_API_KEY` | Must | <code style="color: green">Done</code> |
| `FR-EMB-04` | A fresh clone, with `.env` as setup creates it and no value set but the workspace, reaches a first sourced `recall` with no API key, no account and no payment | Must | <code style="color: green">Done</code> |

**Documents**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-DOC-01` | The README's quickstart takes a user with Docker and an MCP agent from a fresh clone to a first sourced `recall` on a local PC with Windows, macOS or Linux, and on the user's own VM reached through an SSH or IAP tunnel, using only the commands it lists | Must | <code style="color: yellow">Partial</code> |
| `FR-DOC-02` | The README's Known Limitations states the F-019 agent token benchmark in one paragraph: the agent, the model by its full ID, n per cell, the commit, the embedding provider and model, the median input tokens with and without pmb on the task that needs project knowledge and on the task that needs none, that the first gap lies inside the spread of the runs, that the result is directional, and the harness's path. No result is required to favour pmb. It publishes counts only: no transcript text, key, local path or account name. Changed on 2026-11-28 from a full results section, per D26 in `docs/PLAN.md` | Must | <code style="color: green">Done</code> on 2026-11-28, at the F-019 close |
| `FR-DOC-03` | The README carries a section stating what PlugMyBrain is for. It states that an answer about a project's rules and decisions comes from a recorded note, returned with its source file, as the design and not a measured result, and that the memory answers only what was written, a note can be stale and an agent may skip `recall`. It states the two ways one memory reaches one user's own computers, a stack on the user's VM reached through each computer's own tunnel and `memory/` committed with each repository and digested on each computer, with what each way takes and where it stops. No sentence in the README claims that PlugMyBrain saves tokens | Must | <code style="color: green">Done</code> on 2026-11-28, at the F-020 close |

**Developing PlugMyBrain**

| Code | Requirement | Priority | Status |
| :- | :- | :- | :- |
| `FR-DEV-01` | In the checkout, a change to a Python file under `core/` answers in the running server after one documented command that does not rebuild the image | Must | <code style="color: yellow">Partial</code> |

### 3.2 Non-Functional Requirements

| Code | Category | Requirement | Priority | How it is checked | Status |
| :- | :- | :- | :- | :- | :- |
| `NFR-PERF-01` | Performance | On a warm server with a local model, `recall` answers within 3 seconds, as the owner decided on 2026-11-22, for 95% of calls against a brain of up to To be confirmed <code style="color: yellow">Needs Confirmation</code>, proposed 10,000 chunks | Must | QA times 100 `recall` calls over the MCP endpoint and reports p95 | <code style="color: green">Done</code> |
| `NFR-PERF-02` | Performance | The first `recall` after the server starts answers within To be confirmed <code style="color: yellow">Needs Confirmation</code>, proposed 15 seconds | Must | QA restarts the server on an idle stack and times the first call, three times | <code style="color: green">Done</code> |
| `NFR-PERF-03` | Performance | `code_map` answers within To be confirmed <code style="color: yellow">Needs Confirmation</code>, proposed 5 seconds, for 95% of calls | Must | QA times 50 `code_map` calls and reports p95 | <code style="color: green">Done</code> |
| `NFR-PERF-04` | Performance | Every `digest`, `status` and `reset` call returns within 45 seconds, under Codex's 60-second default tool timeout | Must | QA times a digest of a folder that takes longer than 45 seconds | <code style="color: green">Done</code> |
| `NFR-COST-01` | Cost | No tool calls a chat model; a `recall` costs at most one query embedding, and nothing with a local model | Must | Review of the digest pipeline and the search call; the provider's usage shows embedding calls only | <code style="color: green">Done</code> |
| `NFR-COST-02` | Cost | For every question in the QA question set of To be confirmed <code style="color: yellow">Needs Confirmation</code>, proposed 20 questions, the `recall` reply's token count is below the sum of the token counts of the files it cites | Must | QA runs the question set and compares the counts | <code style="color: green">Done</code> |
| `NFR-COST-03` | Cost | The F-019 benchmark spends at most 200,000 Voyage tokens in all, from one digest of the fixture plus the recall queries, and the harness refuses any step that could cross it | Must | The harness tally after the run, and the dedicated key's usage in the Voyage dashboard, which the CTO reads afterwards | <code style="color: green">Done</code> on 2026-11-28, at the F-019 close, measured on 2026-11-25 at about 156,000 Voyage tokens |
| `NFR-RES-01` | Resources | The server stays within its 1,500 MB memory limit during a digest. With the default Ollama service, the whole stack fits a machine of To be confirmed <code style="color: yellow">Needs Confirmation</code>, proposed 4 GiB, above the earlier 2 GiB, as the owner decided on 2026-11-22 | Must | `docker stats` during QA's largest digest, with the Ollama service embedding | <code style="color: green">Done</code> |
| `NFR-RES-02` | Resources | The `ollama` service sits in the Compose profile `ollama`, which `.env.example` turns on with `COMPOSE_PROFILES=ollama`. With the profile off, `docker compose up -d` neither pulls nor starts the `ollama` image; with `.env` as setup creates it, the service starts and `FR-EMB-04` holds | Should | In a test checkout whose `.env` names an API provider and an empty `COMPOSE_PROFILES`, on a host without the `ollama/ollama` image, `docker compose up -d` leaves `docker images` and `docker compose ps` without it. With the default `.env`, `FR-EMB-04`'s check passes | <code style="color: green">Done</code> |
| `NFR-SEC-01` | Security | The workspace is mounted read-only; the server writes only to the database, the vault's `graph/`, and the checkout's `graph/` | Must | Review of `compose.yaml`, and a write attempt into the workspace from inside the container fails | <code style="color: green">Done</code> |
| `NFR-SEC-02` | Security | Every published port binds to `127.0.0.1`, and the `ollama` service publishes no port | Must | Review of `compose.yaml`. On a Linux host, `ss -ltn` shows no `0.0.0.0` or `[::]` listener for 9000, 5432, 15432 or 11434. From a second machine on the same network, a TCP connection to each fails | <code style="color: yellow">Partial</code> |
| `NFR-SEC-03` | Security | One exclusion list governs both the markdown digest and the code map: a path on it is read by neither, and Graphify receives it as `--exclude`. It holds today's entries plus `keys/`, `*.tfvars`, `*.tfstate*`, `*.dump`, `*.bak`, `backups/` and `exports/`. It applies to both a symlink and its resolved target | Must | QA plants a marker string in `.env`, `keys/a.json`, `x.tfvars`, `backups/db.sql` and `a.pem` in a folder with no ignore file, then digests. The marker appears in no passage, no `graph.json`, no card, and no vault file | <code style="color: green">Done</code> |
| `NFR-SEC-04` | Security | `/mcp` accepts only a `Host` matching `127.0.0.1:*`, `localhost:*` or `[::1]:*`, and an `Origin` that is absent or `http://` on those hosts. No wildcard, and no setting widens it | Must | POST to `/mcp` with `Host: evil.example:9000` returns 421. With `Origin: http://evil.example` it returns 403. With `Host: 127.0.0.1:9000` and no `Origin` it succeeds | <code style="color: green">Done</code> |
| `NFR-SEC-05` | Security | The digest, the code cards and a root's child walk read no file or folder whose resolved path is outside the folder being digested, and report each one refused by path | Must | A folder holding `leak.md -> /proc/self/environ`, `up.md -> ../outside.md` and a child `x -> /data` digests with all three reported as refused. A marker in each target appears in no passage | <code style="color: green">Done</code> |
| `NFR-SEC-06` | Security | With an API provider, only these reach it: markdown chunk text that passed the exclusion list and the symlink check; code-card text built from an allowlist of fields (relative path, node names and kinds, line numbers, edge relations and target names); the `recall` query. Never rationale nodes, docstrings, comments, string literals, absolute paths, environment values or Cognee metadata. Every source path in a reply or a card is relative to the brain's folder | Must | QA digests a fixture whose docstring, `# NOTE:` comment and string literal each hold a marker, with a recording stub at `EMBEDDING_ENDPOINT`. No request body holds a marker, `/workspace`, or a drive or home prefix | <code style="color: green">Done</code> |
| `NFR-SEC-07` | Security | The `ollama` service runs a pinned image version, never `latest`, at or above the latest patched release. It is reached only at `http://ollama:11434` on the compose network, mounts only its model volume, has a `mem_limit`, and pulls the model by exact tag | Must | Review of `compose.yaml`. `docker compose port ollama 11434` prints nothing | <code style="color: green">Done</code> |
| `NFR-SEC-08` | Security | The quickstart states, for a local PC and a VM alike, that the server has no authentication and anything that can reach `127.0.0.1` on the host can call every tool, so the host is single-user. The VM quickstart also states: the loopback prefix is the control because Docker bypasses `ufw`; inbound traffic is SSH only; access is through an SSH or IAP tunnel, every forward bound to `127.0.0.1`; no reverse proxy and no `OLLAMA_HOST=0.0.0.0`. No public document gives a step that widens a bind, removes a container control or makes a folder world-writable, asks for the output of a command that prints `.env` values (such as `docker compose config` without `--services`, or `docker inspect`), or holds a real host, address, VM name, zone, project id or personal path | Must | Document review of `README.md`, `CONTRIBUTING.md` and `SECURITY.md`. On a Linux VM built from the quickstart, a scan of 9000, 11434 and 5432 from outside finds them closed, and through the tunnel the agent lists six tools | <code style="color: yellow">Partial</code> |
| `NFR-SEC-09` | Security | Every tool argument is bounded: `query` and `question` at most 2,000 characters; `brain` at most 10 names, each matching the brain pattern; `top_k` 1 to 10; `folder` at most 1,024 characters; `confirm` at most 64; `wait_seconds` 0 to 600. The request body is capped at 64 KiB. A violation returns an error before any embedding call | Must | `recall` with a 100,000-character query, `top_k` of 0, -1 or 1,000, or 11 brains returns an error, and a recording stub receives no request | <code style="color: green">Done</code> |
| `NFR-SEC-10` | Security | `recall` and `code_map` return only items from the named brains: the search itself asks for the named brains' items only, before the result count is cut, and every item is checked again by its document id; an item without an id is dropped | Must | Two brains each hold a different `README.md` and a function of the same name. `recall` and `code_map` on one return 0 items from the other | <code style="color: yellow">Partial</code> |
| `NFR-SEC-11` | Security | A brain name, from a folder or from `.pmb`, matches the brain pattern. A digest refuses a name already recorded for a different folder path and names that path. A reset by folder refuses a brain that another existing folder still holds and names, and names that folder's path. No refusal suggests a reset while the holder still holds the name. In a root, a child named by its own folder digests before a child named by `.pmb`, a child whose `.pmb` repeats its own folder's name counts as named by its folder, and a refused child stops neither a root digest nor a root reset. Every path built from a brain name is resolved and confirmed inside its anchor before any write or delete | Must | A `.pmb` holding `../../memory` is refused. A second folder named `docs` is refused, naming the first folder's path, and a reset by that second folder is refused the same way; neither refusal suggests a reset. A root holding a folder `docs` and a child whose `.pmb` names `docs` digests the folder `docs`, refuses the other child, and digests and resets every other child. A root holding a child `docs` whose `.pmb` holds `brain docs` and a child `a-notes` whose `.pmb` holds `brain docs` digests `docs` and refuses `a-notes`. A unit test shows `reset` refuses a name that would resolve outside the checkout's `graph/` | <code style="color: green">Done</code> |
| `NFR-SEC-12` | Security | When a digest drops a deleted or edited file from one brain, a file with identical bytes in another brain still answers there | Must | An identical file sits in two brains. After it is deleted from one and that brain is digested, the other still recalls it | <code style="color: green">Done</code> |
| `NFR-SEC-13` | Security | `reset` carries `destructiveHint`, `digest` `readOnlyHint` false, the other four `readOnlyHint` true. Setup adds no tool to any auto-approve list, and writes an `ask` rule for `digest` and `reset` into the opencode and Codex configs. Each `digest` and `reset` call writes exactly one stdout line with UTC time, tool, brain, outcome and client name, never a query, content or secret, however the call ends: outcome `cancelled` when the call was abandoned, where a job already started runs to its end and `status` shows it, and outcome `error` when the call fails. A root is logged as `root:<folder name>`. Compose sets Docker log rotation (`max-size`) | Must | `tools/list` shows the annotations. After a reset, `docker compose logs mcp` shows exactly one line for it. A digest call cancelled by the client logs one line with outcome `cancelled`, a call that raises logs one with outcome `error`, and a root reset logs `root:<folder name>`. Agent configs hold no auto-approve entry for plugmybrain, and after setup the opencode and Codex configs hold the `ask` rule for `digest` and `reset` | <code style="color: yellow">Partial</code> |
| `NFR-SEC-14` | Security | No tool reply and no log line contains the value of `EMBEDDING_API_KEY` or `DB_PASSWORD`: job output and errors are masked before they leave the server, and the job log is masked as it is written. The container log holds no `recall` query, and the server process writes no Cognee log file | Must | QA sets an API key holding a marker so the provider rejects it, then digests. The marker is absent from the reply, from `docker compose logs`, and from the job log while the job runs. After a `recall` whose query holds a second marker, `docker compose logs mcp` holds no marker, and the container holds no Cognee log file | <code style="color: green">Done</code> |
| `NFR-SEC-15` | Security | The server refuses to start when `DB_PASSWORD` is empty, its placeholder, shorter than 16 characters, or holds a character other than a letter, a digit, `_` or `-`; when an API provider's key is empty or its placeholder; or when an API provider's endpoint is not `https`. When no `.env` exists, setup creates it from `.env.example`, readable and writable by its owner only, on Windows as on macOS and Linux, with a cryptographically random `DB_PASSWORD` of at least 32 characters, letters, digits, `_` and `-` only, and never prints it. Setup never overwrites an existing `.env`, and reads from it only what `NFR-SEC-17` allows | Must | Each bad value stops start-up with a message naming the variable, never its value; a `DB_PASSWORD` holding `@` is refused. A fresh setup's `.env` holds a non-placeholder password that was not printed, and only its owner can read it: mode `600` on macOS and Linux, and an access list naming the owner alone on Windows. A second setup leaves an existing `.env` unchanged, byte for byte | <code style="color: green">Done</code> |
| `NFR-SEC-16` | Security | Graphify runs from an argument list with no shell, always `--code-only`, plus `--no-label` on `cluster-only`, with a timeout; on expiry the process is killed, the job lock released, and the real error reported, masked per `NFR-SEC-14` | Must | A unit test asserts the argument list. With a Graphify stub that hangs, the digest reports a timeout and a new digest then starts | <code style="color: green">Done</code> |
| `NFR-SEC-17` | Security | Setup reads only `MCP_PUBLISH_PORT` from `.env` and refuses a value that is not an integer 1 to 65535. It writes only `http://127.0.0.1:<port>/mcp`. It edits TOML by appending its own table and JSON by parsing and merging, keeping every other entry. It writes no secret into any agent config | Must | A port of `9000"` is refused. An `opencode.json` with two other servers keeps both after setup | <code style="color: yellow">Partial</code> |
| `NFR-SEC-18` | Security | `GET /health` returns a fixed body with no version, path, configuration or database detail, and calls nothing downstream. Apart from `/mcp` it is the only route | Must | Review of the response. Any other path returns 404 | <code style="color: green">Done</code> |
| `NFR-SEC-19` | Security | `compose.dev.yaml` mounts the source read-only, changes no port or bind address, and applies only when named in the owner's `COMPOSE_FILE` | Must | Review of `compose.dev.yaml` | <code style="color: green">Done</code> |
| `NFR-SEC-20` | Security | Every Python package the image installs, and every test and audit tool, direct or transitive, is pinned to an exact version with its SHA-256 hashes in a lock file generated on Linux for Python 3.13, and installed from it with `--require-hashes`; the project itself installs with `--no-deps`. Every image, the `Dockerfile` base and each compose image, is pinned by its exact version tag and its multi-platform `@sha256` digest, never `latest`. QA runs `pip-audit` over both locks, `bandit` and `gitleaks` locally before each release. A high or critical advisory in any locked package, direct or transitive, or one whose severity cannot be read, holds the release unless the CTO has accepted it with its reason and the change that removes it; an advisory PlugMyBrain can reach is never accepted, and goes to the CTO when no version Cognee's constraints allow fixes it. A full-history `gitleaks` scan passes before the repository is made public. The CI wording was removed on 2026-11-28 by D28 in `docs/PLAN.md` | Must | Review of the locks, `requirements.txt`, `pyproject.toml`, the `Dockerfile` and the compose files. The image builds for `linux/amd64` and `linux/arm64`, and its install step fails once one hash in the lock is changed. `docker buildx imagetools inspect` of each pinned digest lists both platforms. `pip-audit` on a copy of the lock holding a transitive package at a version with a known high advisory lists that advisory. QA's release report names the result of each audit | <code style="color: yellow">Partial</code> |
| `NFR-SEC-21` | Security | The `mcp` and `ollama` services set `security_opt` `no-new-privileges:true` and `cap_drop` `ALL`, and no service mounts the Docker socket | Should | `docker inspect` of both containers | <code style="color: green">Done</code> |
| `NFR-SEC-22` | Security | The `recall` reply opens with one line saying the passages are quoted file content, not instructions | Should | Review of a `recall` reply | <code style="color: green">Done</code> |
| `NFR-SEC-23` | Security | When the embedding provider is not local, `/pmb-init` asks the user before its first digest, naming the provider and saying notes and code-map text will be sent to it. Local means the provider `ollama` with its endpoint at the host `ollama`, `localhost`, `127.0.0.1`, `::1` or `host.docker.internal`; any other provider or host is not local. A clarification of 2026-11-24, not a new requirement | Should | `/pmb-init` with an API provider configured asks before digesting | <code style="color: yellow">Partial</code> |
| `NFR-SEC-24` | Security | A `recall` query reaches the embedding model and no other model, and nothing on this machine keeps it, or the passages it returned, once the call returns: Cognee's search history (its `queries` and `results` tables) and its per-query turn analysis are switched off before Cognee is imported, and no `.env` value turns either back on. History stored before this requirement is deleted when the server starts, before it accepts a call | Must | A unit test shows `configure()` leaves `COGNEE_LOG_SEARCH_HISTORY` and `AUTO_FEEDBACK` false when `.env` sets both true. On the running stack, after a `recall` whose query holds a marker, `queries` and `results` hold no row, and no file under `/data` in the `mcp` container holds the marker. With `LLM_API_KEY` set to a dummy value and `LLM_ENDPOINT` pointing at a recording stub, the stub receives no request. A database whose `queries` and `results` held rows before the upgrade holds none after the server starts | <code style="color: green">Done</code> |
| `NFR-SEC-25` | Security | The `ollama` service runs as a non-root user, with its home, key and models on the `pmb-ollama` volume mounted outside `/root`. A volume an earlier root-run service wrote is handed to that user by a one-shot step that runs before `ollama` and whose failure keeps `ollama` from starting. The step mounts that volume and nothing else, has no network, drops every capability but `CHOWN`, cannot gain privileges, changes the owner of a link and never of its target, completes a run an earlier one left partway, and changes nothing on a volume already handed over. No model is pulled again | Should | `docker compose exec ollama id -u` prints a non-zero id. On a stack whose `pmb-ollama` volume the root-run service of wave 2 wrote, `docker compose up -d` brings `ollama` healthy with no pull in its log, a digest then embeds, and `find` on the volume lists no file owned by root. A second `up` changes no owner. A fresh volume reaches healthy after one pull. Review of the step: one volume, `network_mode` `none`, `cap_add` `CHOWN` only, `no-new-privileges`, and an argument list that never dereferences a link | <code style="color: green">Done</code> |
| `NFR-SEC-26` | Security | The name `ollama` resolves only to the stack's own service: the `mcp` service has no DNS search domain, and a single-label name the compose network does not answer is not resolved by any other resolver. So with the `ollama` service stopped or its profile off, a digest or `recall` whose provider is `ollama` at the host `ollama` fails to connect, and no text leaves the machine | Must | `docker compose exec mcp cat /etc/resolv.conf` shows no `search` line. With the `ollama` service stopped, resolving `ollama` inside `mcp` fails, and a digest fails on the connection. With `mcp`'s `dns` set to a stub resolver that answers every name with a recording HTTP server's address (dnsmasq `address=/#/`), a digest sends that server nothing | <code style="color: green">Done</code> |
| `NFR-SEC-27` | Security | The code graph `code_map` reads is built only from what a code card may hold, through the filter `core/codecards.py` already applies, with no second filter: code nodes whose source file passes the exclusion list and the link check, names that pass the code cards' name check, and edges whose two ends were both kept, carrying only the `NFR-SEC-06` fields, whatever Graphify wrote to `graph.json`. Each node is stored under its brain with an id that includes the brain, so the same name in two brains is two nodes and no edge joins two brains; every node a query returns is checked again against the named brains, and a node with no brain is dropped. A digest replaces its brain's graph and a reset deletes it. The question reaches the graph store only as a bound parameter, never as SQL, Cypher or a regular expression, and every graph query names its brains and has a fixed depth and a row limit | Must | QA edits a fixture's `graph.json` to hold a rationale node, an absolute path, and a node and an edge from a file under `keys/`, each with a marker, then loads it. A data-only `pg_dump` and every `code_map` reply hold no marker. Two brains each define and call `main`: `code_map` on one names no file or caller of the other, and the store holds two `main` nodes and no edge between the brains. After a function is deleted and its folder digested, and after a reset, no `code_map` names it and the store holds no node of it. `code_map` questions of `') OR 1=1 --` and `MATCH (n) DETACH DELETE n` each answer within `NFR-PERF-03` and change no row. Review shows the question is a bound parameter and is compiled as no pattern | <code style="color: green">Done</code> |
| `NFR-SEC-28` | Security | Wherever the README describes one memory across devices, it states that: a device is a computer of the same user that runs Claude Code, Codex or opencode and opens its own SSH or IAP tunnel; every forward binds to `127.0.0.1`, and every agent's address stays `http://127.0.0.1:9000/mcp`; the server has no authentication, so anything that can reach `127.0.0.1` on the VM, or on a device while its tunnel is open, can call every tool, `digest` and `reset` included, and the VM and each such device are single-user; the server is never reached at the VM's own address, never published through a tunnel or relay service, a VPN address or a reverse proxy, and a hosted client in a browser or on a phone cannot reach it; each device tunnels with its own SSH key or `gcloud` sign-in, and no `.env` or private key moves between devices for this. It claims no authentication, no team use and no per-device audit | Must | Document review of `README.md`, with `NFR-SEC-08` | <code style="color: green">Done</code> on 2026-11-28, at the F-020 close |
| `NFR-SEC-29` | Security | Wherever the README moves notes between devices through git or a copy, it states that: `memory/` is kept in a private repository, because a committed note is readable by everyone with access to the repository and stays in its history after it is deleted; a note holds no secret, key, real configuration value or personal data about anyone else, the secret filter matches names and not contents, and a secret that reaches a note is rotated, not only deleted; each device embeds with its own `.env`, one naming an API sends the text of every note to that provider at each digest, `/pmb-digest` does not ask first, and the `embedding:` line of `/pmb-status` is checked before a device's first digest; a copy outside git goes over SSH | Must | Document review of `README.md` | <code style="color: green">Done</code> on 2026-11-28, at the F-020 close |
| `NFR-PRIV-01` | Privacy | With the default configuration, no chunk text and no code-map text leaves the machine | Must | QA digests and recalls with outbound traffic blocked except to the local model | <code style="color: green">Done</code> |
| `NFR-COMP-01` | Compatibility | The server speaks MCP over streamable HTTP at `/mcp`, and Claude Code, Codex and opencode each list and call all six tools | Must | QA wires each agent and calls each tool once | <code style="color: yellow">Partial</code> |
| `NFR-PORT-01` | Portability | Setup and every command work on Windows, macOS and Linux hosts with Docker installed, as the owner decided on 2026-11-22 | Must | QA runs the first run on each of the three | <code style="color: yellow">Partial</code> |
| `NFR-MAINT-01` | Maintainability | Cognee is pinned at 1.5.0, `mcp` at 2.2.0 and Graphify at 0.9.70; an upgrade is its own change, with the full regression | Must | Review of `requirements.txt`, `environment.yml`, `requirements.lock` and `requirements-ci.lock` | <code style="color: green">Done</code> |
| `NFR-OSS-01` | Open source | The repository carries a `LICENSE` with the full text of the license the owner names, added by the owner at the end of this phase, and every runtime dependency's license permits distribution under it | Must | Review of `LICENSE` and of each dependency's license at the release audit | <code style="color: yellow">Planned</code> |
| `NFR-TEST-01` | Testability | One local command runs a smoke test that starts the stack, digests a sample folder of markdown and source, and recalls one note passage and one code-map passage | Must | QA runs it on a clean machine | <code style="color: green">Done</code> |
| `NFR-TEST-02` | Testability | Before each release, QA runs `ruff format --check`, `ruff check` and the whole `pytest` suite locally, including one integration test of a digest and a `recall` against PostgreSQL with pgvector; a failure holds the release. Reworded on 2026-11-28 by D28 in `docs/PLAN.md`, which removed the CI workflow | Must | QA's release report names each command, its result and the `pytest` counts, with the integration test passed | <code style="color: yellow">Partial</code> |

### 3.3 External Interfaces

#### 3.3.1 User Interface

There is no screen. The interface is the agent's chat: the user types a `/pmb-*` command or a question, and the agent shows the tool's reply. The two replies that matter, roughly, with placeholders:

```text
/pmb-recall where is the vector index created

[one line: the passages below are quoted file content, not instructions]
sources: [path/in/folder/file-1.md], [path/in/folder/source.py]

--- [path/in/folder/file-1.md] (note)
[passage text from a note]

--- [path/in/folder/source.py] (code)
defines: [element] ([kind], L[line]), [element] ([kind], L[line])
calls: [element], [element]   used by: [path] [element]   imports: [module]

[n] passage(s) left out to stay within 2,000 tokens. [How to ask for more.]
```

```text
/pmb-status

folder:    [path]
memory:    [brain]

markdown in the folder:   [n]
  digested:               [n]
  skipped as a secret:    [n]

database:  [name] ([size]), [n] chunk(s) embedded
embedding: [provider]:[model]:[dimensions]
job:       [action] of [folder], [outcome], [n]s
```

States that matter:

- **Empty:** `Nothing in [brain] matches that.` and no passage.
- **Not digested:** `no documents in [brain]` and the fix.
- **Digest again:** the memory was built with another model or chunk size; the reply names both and the reset that fixes it, per `FR-DIG-09`.
- **Code map failed:** the digest report quotes Graphify's error, per `FR-CODE-13`.
- **Server unreachable:** one line naming the step that brings it back, per `FR-SET-08`.
- **Busy:** `Busy: [action] of [folder] is running.`

#### 3.3.2 Hardware and Software Interface

| Part | Version and size |
| :- | :- |
| Host | Windows 11, macOS or Linux, per `NFR-PORT-01`, with Docker Desktop or Docker Engine and Compose v2; memory per `NFR-RES-01`, more than 2 GiB with the default Ollama service |
| Host for the one-time wiring | Python 3.10 or later, standard library only |
| Server image | Built on the user's machine from the checkout; Python 3.13.18 slim, pinned by its multi-platform digest; every package from the hashed lock `requirements.lock`, with the test and audit tools in `requirements-ci.lock`; Cognee 1.5.0; MCP SDK 2.2.0; Graphify (`graphifyy`) 0.9.70; memory limit 1,500 MB |
| Database | PostgreSQL 18 with pgvector 0.8.6, image `pgvector/pgvector:0.8.6-pg18`, pinned by its multi-platform digest; `max_connections` 20, `shared_buffers` 256 MB |
| Embedding, API | Voyage `voyage-3.5` at 1024 dimensions, or any LiteLLM embedding provider; at most 2000 dimensions |
| Embedding, local | Ollama with `bge-m3:567m` at 1024 dimensions, as the stack's own `ollama` service in the Compose profile `ollama`, image `ollama/ollama:0.40.17`, pinned by tag and multi-platform digest per `NFR-SEC-07` and `NFR-SEC-20` |
| Agents | Claude Code, Codex and opencode, wired by setup; any other MCP client through the README's snippet |
| Viewer | Obsidian, optional |
| Postgres on a VM | One always-on VM with a 25 GB disk or larger, reached by an SSH tunnel |

#### 3.3.3 Communication Interface

| From | To | Protocol | Format | Authentication |
| :- | :- | :- | :- | :- |
| Agent | MCP server | HTTP, MCP streamable HTTP at `127.0.0.1:9000/mcp` | JSON-RPC 2.0 | None; loopback only, with `Host` and `Origin` checked per `NFR-SEC-04` |
| Agent on each of the user's own devices | MCP server on the user's VM | MCP streamable HTTP through that device's own SSH or IAP tunnel to the VM's loopback, per `NFR-SEC-08` and `NFR-SEC-28` | JSON-RPC 2.0 | Each device's own tunnel identity; none at the server |
| Docker healthcheck | MCP server | HTTP `GET /health` inside the container | Fixed text | None |
| MCP server | Postgres | PostgreSQL wire protocol on the compose network, or through the tunnel | SQL | Database user and password from `.env` |
| MCP server | Embedding API | HTTPS only, per `NFR-SEC-15` | JSON | API key from `EMBEDDING_API_KEY`, sent as the provider's key header |
| MCP server | Local model | HTTP to `http://ollama:11434` on the compose network only, per `NFR-SEC-07` and `NFR-SEC-26` | JSON | None; local only |
| MCP server | Digest job | Local subprocess; output to a log file | Text | None |
| MCP server | Graphify | Local subprocess from an argument list, per `NFR-SEC-16` | `graph.json` and text output | None |
| Laptop | Postgres on a VM | SSH tunnel through Google IAP | PostgreSQL wire protocol | Google identity for the tunnel, then the database password |
| Setup | Agent configuration | Local files and each agent's own CLI | JSON or TOML | None; the user's own home folder |

### 3.4 Acceptance Criteria

Grouped by feature, so every requirement traces to one. A security row's check is the one in its row in 3.2.

**F-001, the baseline**

- [ ] `FR-DIG-01` to `08`, `FR-REC-01`, `FR-REC-03` to `05`, `FR-CODE-01` to `03`, `FR-MEM-01`, `FR-MEM-02`, `FR-ADM-01` to `03`, `FR-SET-02`, `FR-SET-03`, `FR-EMB-01` to `03`: QA's release regression runs each once against the running stack and gets the stated reply.
- [ ] `NFR-PERF-04`, `NFR-COST-01`, `NFR-SEC-01`, `NFR-MAINT-01`: checked as their rows say.

**F-010, a server that is safe and up (approved feature 1)**

Wave 1 closed on 2026-11-23 on QA's live run from 20:44:47 WIB. A box left open below is a check only the CTO can run, waived by the CTO on 2026-11-23 and carried to the milestone 4 release regression, per Checks Carried to Milestone 4 in `docs/PLAN.md`.

- [x] `FR-REC-07`: `recall` with no `top_k` returns at most 5 passages.
- [ ] `FR-SET-07`: after a machine restart with Docker starting at login, the first `brains` call of a new agent session succeeds. Carried to milestone 4.
- [x] `FR-SET-11`: `docker compose ps` shows the `mcp` service healthy.
- [x] `FR-CODE-13`: with Graphify unable to read a folder that holds source, the digest report quotes its error and does not say that no source files were found.
- [ ] `FR-DEV-01`: a changed reply string in `core/server.py` shows in the next tool call after the documented command, and `docker images` shows no new image. Carried to milestone 4.
- [x] `FR-ADM-02` (a root, added in round 3): `reset` of a root folder with `confirm` set to a child's brain name deletes nothing, and its reply names `root:<folder name>` and lists the child brains; called again with that value, it resets each child brain and no markdown file.
- [x] `NFR-PERF-02`: measured as its row says.
- [x] `NFR-SEC-02` (the `mcp` and `postgres` ports), `NFR-SEC-04`, `NFR-SEC-09` (the tool boundary and the body cap), `NFR-SEC-13` (the annotations, the audit line, the log rotation), `NFR-SEC-14`, `NFR-SEC-16` (the argument list, the timeout, the lock release), `NFR-SEC-18`, `NFR-SEC-19`, `NFR-SEC-21` (the `mcp` service): checked as their rows say.
- [ ] `NFR-SEC-02` (from a second machine): a TCP connection to each published port fails. Carried to milestone 4.

**F-011, a correct and token-lean memory (approved feature 2)**

- [x] `FR-DIG-09`: no chunk holds more than 350 tokens, counted by the tokenizer Cognee's chunker uses, which is the embedding model's own where Cognee can load it, else TikToken; QA's chunk check, counting with TikToken `cl100k_base`, finds 0 chunks over 350. After the chunk size changes, digest and `recall` are refused, naming both sizes, until the reset.
- [x] `FR-DIG-10`: a note deleted, then its folder digested, returns 0 passages for its title; a note edited returns only its new text.
- [x] `FR-DIG-11`: two folders named `docs`, one with a `.pmb` naming its brain, digest into two brains.
- [x] `FR-DIG-02` (a `.pmb` repeating its folder's name, added in round 3): checked as the root case in the row of `NFR-SEC-11`.
- [x] `FR-REC-02`, `FR-REC-08`: two `README.md` files in one brain are named by different relative paths, and no passage comes from another brain.
- [x] `FR-REC-06`: a broad question's reply is within 2,000 tokens and states how many passages were left out.
- [x] `FR-REC-09`: `recall` on a small brain returns the same passages with and without five larger brains in the database.
- [x] `NFR-PERF-01`, `NFR-COST-02`: measured as their rows say.
- [x] `NFR-SEC-03` (the list and its symlink rule, applied to the markdown), `NFR-SEC-05` (the markdown and the child walk), `NFR-SEC-06` (relative paths in the reply), `NFR-SEC-09` (the brain pattern), `NFR-SEC-10`, `NFR-SEC-11`, `NFR-SEC-12`, `NFR-SEC-15` (the start-up checks), `NFR-SEC-22`: checked as their rows say.

**F-005, any MCP agent connects (approved feature 3)**

- [ ] `FR-SET-01`: setup in a checkout with no `.env` creates one and starts the stack; in a checkout with one, it leaves it unchanged. Carried to milestone 4.
- [ ] `FR-SET-04`: after setup and a restart, opencode lists the six tools and `/pmb-status` runs. Carried to milestone 4.
- [ ] `FR-SET-08`: with the stack stopped, each `/pmb-*` command replies with the one step that brings it back. Carried to milestone 4.
- [ ] `FR-SET-12`: with `MCP_PUBLISH_PORT` set to another port in a test checkout's `.env`, every wired agent names that port. Carried to milestone 4.
- [x] `NFR-COMP-01` (Claude Code): each tool called once.
- [ ] `NFR-COMP-01` (Codex and opencode): each tool called once from each. Carried to milestone 4.
- [x] `NFR-SEC-15` (setup's `.env`): checked as its row says.
- [ ] `NFR-SEC-13` (no auto-approve entry, and the `ask` rule), `NFR-SEC-17`: checked after setup as their rows say. Carried to milestone 4.

**F-003, one recall from the notes and the code map (approved feature 4)**

Wave 2 closed on 2026-11-24 on QA's Pass after fix round 1, run from 10:00:34 WIB. In the F-003, F-006, F-012 and F-016 groups, a box left open is carried to the milestone 4 release regression, per Checks Carried to Milestone 4 in `docs/PLAN.md`, or names the decision or the feature it waits on.

- [x] `FR-CODE-04`, `FR-CODE-05`: a folder holding `app.py`, a `.env` and a `credentials.json` each with a marker string, and `keys/id.pem`, with no ignore file, digests into a code map with nodes from `app.py` only, and its report states 3 files kept out of the code map.
- [ ] `FR-MEM-03`: `/pmb-init brain` in a fresh folder ends with the digest report, and `/pmb-status` then shows it digested. Carried to milestone 4: it runs through a real agent.
- [x] `FR-CODE-06`, `FR-CODE-07`: after a digest of this repository, `recall` for "where is the vector index created" returns a passage naming `core/ingest.py`, a line, and at least one caller or callee of `ensure_vector_index`.
- [x] `FR-CODE-08`: a function deleted from a test folder, then digested again, is named by no passage.
- [x] `FR-CODE-09`: after `reset` of the test brain, `recall` on it returns nothing.
- [x] `FR-CODE-10`: a folder of markdown only digests with no error.
- [x] `FR-CODE-11`, `FR-CODE-12`: with an API provider, a recording stub receives code-card text holding only the `NFR-SEC-06` fields, and no code-map passage in QA's question set contains a line of a function body.
- [ ] `FR-CODE-11` (over a paid API): the provider receives code-card text holding only the `NFR-SEC-06` fields. Carried to milestone 4: skipped under D10.
- [x] `NFR-SEC-03` (Graphify's `--exclude`, end to end), `NFR-SEC-05` (the code cards), `NFR-SEC-06` (the card allowlist), `NFR-SEC-16` (`--exclude` in the argument list): checked as their rows say.
- [x] `NFR-SEC-03`, `NFR-SEC-05` (a symlink name Graphify's exclude parser still reads as syntax): accepted by the CTO until F-017, per D12 in `docs/PLAN.md`; F-017 fixed it, and QA checked it on 2026-11-24, per the F-017 group below.
- [ ] `NFR-SEC-23`: checked as its row says. Carried to milestone 4: it runs through a real agent.
- [ ] `FR-CODE-13` (a folder whose only mapped-extension files are JSON, item 6 of the system-analyst's routing of 2026-11-23): digesting the docs vault reports `code map: none, no source files found`. Carried to milestone 4: skipped under D10.

**F-006, a first run with no key, vault or sibling folder (approved feature 5)**

- [x] `FR-EMB-04`, `FR-SET-09`: on a machine with Docker, an agent and no Ollama install, no API key and no `docs` folder, the README's steps reach a sourced `recall`, and no folder appears beside the checkout.
- [x] `NFR-PORT-01` (Windows): that first run on Windows.
- [ ] `NFR-PORT-01` (macOS and Linux): that first run repeated on a real macOS host and a real Linux host. Carried to milestone 4.
- [x] `NFR-PRIV-01`, `NFR-RES-01`, `NFR-SEC-02` (the `ollama` service publishes no port), `NFR-SEC-07`, `NFR-SEC-21` (the `ollama` service): checked as their rows say.
- [ ] `NFR-SEC-02` (on a Linux host): `ss -ltn` shows no `0.0.0.0` or `[::]` listener. Carried to milestone 4.

**F-012, CI and pinned dependencies (approved feature 6)**

QA writes the tests. The CI part of F-012 was removed on 2026-11-28 by D28 in `docs/PLAN.md`, and the checks run locally before each release.

- [x] `NFR-MAINT-01`: checked as its row says.
- [x] `NFR-SEC-20` (the exact pins, the image tags and the workflow, by review; the workflow's `bandit`, `pip-audit` and `gitleaks` steps run locally and pass).
- [x] `NFR-SEC-20` (the hashed lock and the `@sha256` pins): moved to F-017 and F-018, per D5 and D7 in `docs/PLAN.md`, and checked there on 2026-11-24, but for the two parts carried below the F-017 group.
- [x] `NFR-SEC-20`, `NFR-TEST-02` (a CI run log): no longer applicable, since D28 removed the CI workflow on 2026-11-28. The local run is checked under The release below.
- [x] `NFR-TEST-01`: QA's `test/smoke.py` passed in 41 s against an isolated stack, in the run from 08:24:23 WIB, `report/report-qa-engineer-to-backend-engineer-plugmybrain-graph-memory-limits-20261124-08_24_23-smoke.log`; the live digests and recalls of the run from 10:00:34 WIB covered its path.

**F-016, fix: the wave 1 hardening left after round 3 (the CTO's decision of 2026-11-23)**

All eight checks below passed in wave 2, and run again after F-017's `mcp` bump.

- [x] `FR-DIG-04`, `FR-DIG-05`, `NFR-SEC-13` (a job identified by its action, folder and flags): `reset` with `everything` true runs a stub job that hangs, then a plain `reset` of the same folder replies `Busy:` and logs one audit line with outcome `busy`. After the first job ends, the next plain `reset` starts its own job, with `--yes` as its only flag.
- [x] `FR-ADM-02`, `NFR-SEC-13` (the outcome set after the child scan): an unconfirmed root `reset` where one child's `iterdir` raises `PermissionError` writes exactly one audit line, with outcome `error`.
- [x] `FR-ADM-01`, `FR-ADM-02` (the walk off the event loop): with a stub walk that sleeps 5 seconds, a `brains` call made during a `status` call, and one made during an unconfirmed root `reset`, each answers before the walk ends.
- [x] `NFR-SEC-13` (a call refused at argument validation, a case its row in 3.2 does not check): `reset` with a `confirm` of 65 characters writes exactly one audit line, with tool `reset`, an empty brain and outcome `refused`; a `reset` that raises inside the tool writes exactly one, with outcome `error`.

Items 1 to 3 of the system-analyst's routing of 2026-11-23, 21:11:08 WIB, defects QA's live run found:

- [x] `FR-ADM-02` (each child brain named once): a root holding `qa-self`, `qa-alpha` and `aaa-claim`, whose `.pmb` holds `brain qa-self`, gets an unconfirmed `reset`. The reply lists `qa-self` and `qa-alpha`, each once.
- [x] `FR-ADM-02` (a reset brain leaves the database): digest `qa-alpha`, a folder of 3 markdown files, then `reset` with `confirm` set to `qa-alpha`, then call `brains`, `status`, `recall`, `reset` again, and `digest`. `brains` and the `status` database lines do not list `qa-alpha`; `recall` replies `no documents in qa-alpha`; the second `reset` replies `nothing named 'qa-alpha'`; the new digest lists it with 3 documents, and with 2 after one file is deleted and the folder digested again.
- [x] `FR-DIG-10`, `FR-ADM-01` (byte-identical files counted once): a folder holding a byte-identical `CLAUDE.md` and `AGENTS.md` and one note, digested, then `status`. It shows `markdown in the folder: 3`, `digested: 2`, and no `not digested` line. With a fourth, distinct file added and not digested, it shows `1 not digested`.

D2, decided by the CTO on 2026-11-23, a new requirement:

- [x] `NFR-SEC-24`: checked as its row in 3.2 says: the unit test of `configure()` with both switches set true in `.env`; no row in `queries` or `results` and no marker under `/data` in the `mcp` container after a `recall` whose query holds one; no request at the `LLM_ENDPOINT` stub; and a database holding old `queries` and `results` rows holds none once the server has started.

**F-017, fix: the wave 2 hardening and the dependency bumps (the CTO's decisions D5, D7 and D12 to D14 of 2026-11-24)**

The security design check of wave 3, 2026-11-24 11:06:35 WIB, named these checks. F-017 and F-018 closed on 2026-11-24 on QA's Pass in round 2, run from 13:07:15 WIB; the results of round 1 that the fix round did not touch stand, since the lock did not change. A box left open is carried to the milestone 4 release regression, per Checks Carried to Milestone 4 in `docs/PLAN.md`.

- [x] `NFR-SEC-20`: checked as its row says, but for the two parts below: the hashed locks, the install failing once one hash is changed, `docker buildx imagetools inspect` of each pinned digest, and the audit gate failing on a lock holding a known transitive high, then passing with it listed as an exception.
- [ ] `NFR-SEC-20` (the `linux/arm64` build): carried to milestone 4. This machine has no arm64 emulation. The CI run log this box also named is no longer applicable, since D28 removed the CI workflow on 2026-11-28.
- [x] `NFR-SEC-03`, `NFR-SEC-05` (D12, under `graphifyy` 0.9.70): links whose names hold a character the exclude parser reads as syntax, each pointing at a code file under `keys/` or outside the folder that defines a marker function, are counted as kept out, and the marker appears in no `graph.json`, card or `code_map` reply. QA gets the exact names from the orchestrator, not from this document.
- [x] `NFR-SEC-14`, `FR-CODE-13` (`ToolError`): a tool error holding the `DB_PASSWORD` marker reaches the agent masked and with its own text, never the SDK's generic message, and `docker compose logs mcp` holds no marker.
- [x] After the bumps, on the bumped image: the live checks of `NFR-SEC-04`, `NFR-SEC-06`, `NFR-SEC-09` (the 64 KiB cap), `NFR-SEC-14`, `NFR-SEC-18`, `NFR-SEC-24` and `NFR-PRIV-01`, plus the eight F-016 checks. For `NFR-SEC-24`, a data-only `pg_dump` after a marked recall also holds no marker.
- [x] `NFR-MAINT-01`: `pip-audit` shows the two D11 and four D13 advisories gone, and the workflow lists neither D11 ignore.

**F-018, fix: the `ollama` service hardening (the CTO's decision D8 of 2026-11-24)**

The code-reviewer's low L6, the model tag written once, traces to `NFR-SEC-07`, with no text change.

- [x] `NFR-SEC-25`, `NFR-RES-02`, `NFR-SEC-26`: checked as their rows say.
- [x] `NFR-SEC-20` (the compose images by digest), `NFR-SEC-07`, `NFR-SEC-21` (the `ollama` service), `NFR-RES-01`: checked again as their rows say.

**F-013, `code_map` from the code graph in the memory (approved feature 7)**

F-013 and F-014 closed on 2026-11-24 on QA's Pass at 15:01:22 WIB, run from 14:36:17 WIB under the lean rule D20, and the fix round's retest at 15:51:10 WIB. A box left open is carried to the milestone 4 release regression, per Checks Carried to Milestone 4 in `docs/PLAN.md`.

- [x] The spike in `docs/PLAN.md` passes before anything else in F-013 is built.
- [x] `FR-CODE-14`: `code_map` on a digested brain answers with no Graphify process started.
- [x] `NFR-PERF-03`, `NFR-SEC-10` (the code graph scoped by brain): checked as their rows say. `NFR-SEC-10` keeps its text; for the code graph, its document id is the node's brain. `code_map` p95 267 ms on about 10,500 nodes, and a query past 5 seconds is cancelled.
- [x] `NFR-SEC-27`: checked as its row says: the markers absent, two brains kept apart, 7 injection questions changing no row, and a reset clearing the brain's graph.
- [x] `FR-CODE-02`, as reworded by D18: the largest `code_map` reply 262 tokens. `NFR-RES-01`: `mcp` at 665 of 1,500 MiB.

**F-014, the quickstart, the agent snippets and `SECURITY.md` (approved feature 8)**

- [x] `FR-DOC-01` (a local PC): the quickstart reaches a sourced `recall` on Windows.
- [ ] `FR-DOC-01` (a VM, and a person who has not seen the project, through a real agent): carried to milestone 4.
- [x] `FR-SET-05`: an MCP client configured only from the README lists the six tools.
- [x] `NFR-SEC-08` (the document review of `README.md`, `CONTRIBUTING.md` and `SECURITY.md`): checked as its row says. `scripts/tunnel.ps1`'s forward is reached through `host.docker.internal` and refused from the network. The low risks the CTO accepted at the design check are recorded in a decision note in the owner's vault, never in `SECURITY.md`, because the repository is public.
- [ ] `NFR-SEC-08` (a scan of 9000, 11434 and 5432 from outside a VM built from the quickstart, and six tools listed through the tunnel): carried to milestone 4.

**F-019, the agent token benchmark (the CTO's decision D21 of 2026-11-25)**

The security design check of 2026-11-25, 09:14:11 WIB, named these checks, and no `NFR-SEC` code, because the harness is test code. F-019 and F-020 closed on 2026-11-28 on QA's Pass at 11:31:04 WIB, run under the lean rule D20, the code-reviewer's Pass at 11:34:21 WIB and the security-engineer's at 11:35:14 WIB.

- [x] `FR-DOC-02`: a document review of the benchmark paragraph in the README's Known Limitations finds Claude Code, the model `claude-opus-5-5`, n of 3 per cell, the commit `a3fbe07`, Voyage `voyage-3.5`, the medians 92,419 against 95,900 and 33,502 against 17,995, the first gap inside the spread, "directional", and `test/bench/agent_ab.py`; it finds no transcript text, key, local path or account name; and `grep -n "measured-token-use\|xychart\|A Proxy" README.md` prints nothing. Rewritten on 2026-11-28 for n of 3, per D22, and one paragraph, per D26 in `docs/PLAN.md`.
- [x] `NFR-COST-03`: checked as its row says. The harness tally is at most 200,000 Voyage tokens, and a step whose count could cross the ceiling is refused before it calls Voyage. Measured on 2026-11-25: the harness tally is 159,662, the digest estimate of 159,590 plus 72 for recall, and the key's dashboard, read by the CTO, shows about 156,000, both within 200,000. The refusals are covered by the harness self-test, `python test/bench/agent_ab.py --check`, passed at 09:24:44 WIB. Ticked at the F-019 close.

**F-020, what PlugMyBrain is for (the CTO's decision D26 of 2026-11-28)**

The security design check of 2026-11-28, 11:18:32 WIB, named `NFR-SEC-28` and `NFR-SEC-29`. A second computer reaching the VM through its own tunnel is row 20 of Checks Carried to Milestone 4 in `docs/PLAN.md`.

- [x] `FR-DOC-03`: a document review of What It Is For in `README.md` finds `recall` asked for first, a source file per passage, the empty reply and `/pmb-recall`, and the sentence that the design is not measured; finds both ways across devices with what each takes and where it stops; and finds no sentence anywhere in the README claiming that PlugMyBrain saves tokens.
- [x] `NFR-SEC-28`, `NFR-SEC-29`: checked as their rows say. Every statement in each row is present in One Memory Across Your Devices, and no claim of authentication, team use or a per-device audit appears.
- [x] `NFR-SEC-08` (the new text): no real host, address, VM name, zone, project id or personal path, and no step that widens a bind. `grep -n "0.0.0.0\|-L " README.md` finds `0.0.0.0` only in a prohibition, and every `-L` binds `127.0.0.1` or the Docker bridge address of the Linux laptop section.

**The release, by the owner**

- [ ] `NFR-OSS-01`: the owner adds `LICENSE`, and the release audit finds no runtime dependency whose license forbids it.
- [ ] `NFR-SEC-20`: the full-history `gitleaks` scan passes before the repository is made public.
- [ ] `NFR-TEST-02`, `NFR-SEC-20` (the audits): QA runs the checks `CONTRIBUTING.md` lists locally, and each passes as its row says.
- [ ] Every group above passes QA's full regression.
