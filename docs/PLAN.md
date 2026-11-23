# Plan: PlugMyBrain

Derived from `docs/PRD.md` and `docs/SRS.md`. Updated 2026-11-23. Status: <code style="color: green">Approved</code> by the CTO on 2026-11-22.

## Timeline

| No | Milestone | Features | Target date | Status |
| :-: | :- | :- | :- | :- |
| 0 | Wave 0: `qa-engineer` measures the baseline on the real vault: tokens per `recall` (median, and maximum at `top_k` 15), and p95 of `recall` and `code_map`. Counts and timings only, never passage text | None | Before wave 1 is launched, inside milestone 1 | <code style="color: green">Done</code> on 2026-11-22 |
| 1 | F-015 first and alone: the package moves to `core/` and the tests to `test/`. Then wave 1: a server that is safe and up, a correct and token-lean memory, and opencode wired | F-015, then F-010, F-011, F-005 | 2026-11-29 | <code style="color: green">Done</code> on 2026-11-23: QA's live run from 20:44:47 WIB passed criteria 2 and 4, and the checks only the CTO can run were waived by the CTO and carried to milestone 4, per Checks Carried to Milestone 4 |
| 2 | Wave 2: code cards in `recall` with one exclusion list, keyless embedding in the stack, and CI with pinned dependencies, then the wave 1 hardening and live-run fixes on the F-012 instance | F-003, F-006, F-012, then F-016 | 2026-12-06 | <code style="color: yellow">Planned</code>, next: launched once the wave 1 close is committed |
| 3 | Wave 3: `code_map` from the code graph after a spike, and the quickstart and security documents | F-013, F-014 | 2026-12-13 | <code style="color: yellow">Planned</code> |
| 4 | Release to `main`: a pull request `dev` to `staging`, then `staging` to `main`, each approved by the CTO; the CTO adds the `LICENSE`; the CTO runs the wave 1 checks carried below; version To be confirmed <code style="color: yellow">Needs Confirmation</code> | F-003, F-005, F-006, F-010 to F-016 | 2026-12-17 | <code style="color: yellow">Planned</code> |

### Checks Carried to Milestone 4

The CTO waived these wave 1 checks on 2026-11-23, because only the CTO can run them, and carried them to the milestone 4 release regression. The offline tests cover the setup and reload logic. Each check is the one in `docs/SRS.md` 3.4.

| No | Feature | Requirement | Needs |
| :-: | :- | :- | :- |
| 1 | F-010 | `FR-SET-07` | A machine restart |
| 2 | F-010 | `FR-DEV-01` | A temporary edit of `core/server.py` for the dev reload |
| 3 | F-005 | `FR-SET-01` | Setup rewriting the CTO's agent configs |
| 4 | F-005 | `FR-SET-04` | An opencode restart |
| 5 | F-005 | `FR-SET-08` | The stack stopped |
| 6 | F-005 | `FR-SET-12` | A test checkout with another `MCP_PUBLISH_PORT` |
| 7 | F-005 | `NFR-SEC-13`, the setup part: no auto-approve entry, and the `ask` rule in the opencode and Codex configs | Setup rewriting the CTO's agent configs |
| 8 | F-005 | `NFR-SEC-17`, the setup part: an `opencode.json` with two other servers keeps both | Setup rewriting the CTO's agent configs |
| 9 | F-005 | `NFR-COMP-01` for Codex and opencode; Claude Code passed on 2026-11-23 | Both agents wired and called |
| 10 | F-010 | `NFR-SEC-02` from a second machine on the same network | A second machine |

## Features

The approved feature number is the system-analyst's build order of 2026-11-22. Every code is in `docs/SRS.md`, with its check in 3.4.

| ID | Feature | Owner | Depends on | Wave | Status | Acceptance |
| :- | :- | :- | :- | :- | :- | :- |
| F-001 | Baseline: the memory server as shipped at `f67b0e1`, with digest, recall, code map, notes, status, reset, setup for Claude Code and Codex, API or Ollama embedding, and Postgres on a VM | `backend-engineer` | None | Before this plan | <code style="color: green">Done</code> | `FR-DIG-01` to `08`, `FR-REC-01`, `FR-REC-03` to `05`, `FR-CODE-01` to `03`, `FR-MEM-01`, `FR-MEM-02`, `FR-ADM-01` to `03`, `FR-SET-02`, `FR-SET-03`, `FR-EMB-01` to `03`, `NFR-PERF-04`, `NFR-COST-01`, `NFR-SEC-01`, `NFR-MAINT-01` |
| F-002 | Graphify maps every source file except the exclusion list, at `/pmb-init` as well as at `/pmb-digest` | `backend-engineer` | None | None | <code style="color: red">Removed</code>: merged into F-003 on 2026-11-22 | Moved to F-003 |
| F-003 | One `recall` answers from the notes and the code map through one code card per source file; Graphify gets the one exclusion list; `/pmb-init` ends with a digest. Approved feature 4. Also item 6 of the system-analyst's routing of 2026-11-23, 21:11:08 WIB, a defect QA's live run found: in `core/cli.py`, `_why_empty` checks `CODE_EXTENSIONS - {".json"}`, with a comment that a JSON file maps to no node, so a folder whose only mapped-extension files are JSON reports no source files | `backend-engineer` | F-010, F-011 | 2, 2026-12-06 | <code style="color: yellow">To Do</code> | `FR-CODE-04` to `13`, `FR-MEM-03`, `NFR-SEC-03`, `NFR-SEC-05`, `NFR-SEC-06`, `NFR-SEC-16`, `NFR-SEC-23` |
| F-004 | A `recall` reply within a token budget and a response time | `backend-engineer` | F-003 | None | <code style="color: red">Removed</code>: merged into F-011 on 2026-11-22 | Moved to F-011 |
| F-005 | Any MCP agent connects: setup wires Claude Code, Codex and opencode on the port in `.env`, and every `/pmb-*` command names the step that brings the server back. Approved feature 3 | `backend-engineer` | None | 1, 2026-11-29 | <code style="color: green">Done</code> on 2026-11-23; `FR-SET-01`, `04`, `08` and `12`, `NFR-COMP-01` for Codex and opencode, and the setup parts of `NFR-SEC-13` and `NFR-SEC-17` carried to milestone 4 by the CTO's waiver | `FR-SET-01`, `FR-SET-04`, `FR-SET-08`, `FR-SET-12`, `NFR-COMP-01`, `NFR-SEC-13`, `NFR-SEC-15`, `NFR-SEC-17` |
| F-006 | A fresh clone runs with no API key, no Obsidian vault and no sibling folder, embedding through the stack's own Ollama service. Approved feature 5 | `backend-engineer` | F-010, F-011 | 2, 2026-12-06 | <code style="color: yellow">To Do</code> | `FR-EMB-04`, `FR-SET-09`, `NFR-PORT-01`, `NFR-PRIV-01`, `NFR-RES-01`, `NFR-SEC-02`, `NFR-SEC-07`, `NFR-SEC-21` |
| F-007 | A fresh clone pulls a published image instead of building one | `backend-engineer` | F-006 | None | <code style="color: red">Removed</code>: the CTO chose self-hosting with no image registry on 2026-11-22 | `FR-SET-10`, removed; `NFR-OSS-01` moved to milestone 4 |
| F-008 | The server is up whenever the agent starts, or the agent names the one step that starts it | `backend-engineer` | None | None | <code style="color: red">Removed</code>: merged into F-010 and F-005 on 2026-11-22 | `FR-SET-07` moved to F-010, `FR-SET-08` to F-005 |
| F-009 | A source change is live in the running server without an image rebuild | `backend-engineer` | None | None | <code style="color: red">Removed</code>: merged into F-010 on 2026-11-22 | `FR-DEV-01` moved to F-010 |
| F-010 | The server is safe and up: it refuses web pages, bounds every tool argument, answers a healthcheck, loads Cognee at start, reports Graphify's real errors within a timeout, and reloads source in development without a rebuild. Approved feature 1 | `backend-engineer` | None | 1, 2026-11-29 | <code style="color: green">Done</code> on 2026-11-23; `FR-SET-07`, `FR-DEV-01` and `NFR-SEC-02` from a second machine carried to milestone 4 by the CTO's waiver | `FR-REC-07`, `FR-SET-07`, `FR-SET-11`, `FR-CODE-13`, `FR-DEV-01`, `FR-ADM-02` for a root, `NFR-PERF-02`, `NFR-SEC-02`, `NFR-SEC-04`, `NFR-SEC-09`, `NFR-SEC-13`, `NFR-SEC-14`, `NFR-SEC-16`, `NFR-SEC-18`, `NFR-SEC-19`, `NFR-SEC-21` |
| F-011 | The memory is correct and token-lean: each brain scoped in the query, edited and deleted files stop answering, chunks of 350 tokens, relative paths, a 2,000-token reply, and one brain per folder path. Approved feature 2 | `backend-engineer` | None | 1, 2026-11-29 | <code style="color: green">Done</code> on 2026-11-23 | `FR-DIG-02` for a `.pmb` repeating its folder's name, `FR-DIG-09` to `11`, `FR-REC-02`, `FR-REC-06`, `FR-REC-08`, `FR-REC-09`, `NFR-PERF-01`, `NFR-COST-02`, `NFR-SEC-03`, `NFR-SEC-05`, `NFR-SEC-06`, `NFR-SEC-09`, `NFR-SEC-10`, `NFR-SEC-11`, `NFR-SEC-12`, `NFR-SEC-15`, `NFR-SEC-22` |
| F-012 | Every push and pull request runs the tests and the audits in CI, and every dependency and image is pinned. Approved feature 6, with no license and no registry | `backend-engineer` | None; wave 2 because wave 1 already runs three instances | 2, 2026-12-06 | <code style="color: yellow">To Do</code> | `NFR-SEC-20`, `NFR-TEST-01`, `NFR-TEST-02`, `NFR-MAINT-01` |
| F-013 | `code_map` answers from the code graph held in Cognee, after a spike. Approved feature 7 | `backend-engineer` | F-003, F-016, which changes `core/server.py` first, and a passed spike | 3, 2026-12-13 | <code style="color: yellow">To Do</code> | The spike, then `FR-CODE-14`, `NFR-PERF-03`, `NFR-SEC-10` |
| F-014 | A quickstart for a local PC and a VM, a snippet per agent, and `SECURITY.md`. Approved feature 8 | `project-manager` for `README.md`, `security-engineer` for `SECURITY.md` | F-005, F-006, F-012 | 3, 2026-12-13 | <code style="color: yellow">To Do</code> | `FR-DOC-01`, `FR-SET-05`, `NFR-SEC-08` |
| F-015 | Refactor: the package lives in `core/` and the tests in `test/`. The pip distribution, the MCP server, the brain and the `/pmb-*` commands keep the name `plugmybrain`; the CTO accepted that `core` is a generic import name | `backend-engineer` | None | Alone, before wave 1, inside milestone 1 | <code style="color: green">Done</code> on 2026-11-23 | No requirement changes, as for any refactor per `srs.rules.md`; `FR-DEV-01` and the 3.4 checks now name `core/`. QA checks that no `plugmybrain/` package folder and no `tests/` folder remain, no module imports `plugmybrain`, `pytest` collects from `test/`, and after a rebuild the server still registers as `plugmybrain` and lists six tools |
| F-016 | Fix: the wave 1 hardening left after round 3. A job is identified by its action, folder and flags, so a plain `reset` never joins a running `reset` of everything (security S4); an unconfirmed `reset` sets its audit outcome only after its child scan (review item 6); the root child walk and the `status` file count run off the event loop (review item 7); a `digest` or `reset` call refused at argument validation writes its audit line (the security observation against `NFR-SEC-13`). The CTO's decision of 2026-11-23. Also items 1 to 3 of the system-analyst's routing of 2026-11-23, 21:11:08 WIB, defects QA's live run found: `_child_brains` in `core/server.py` names each child brain once, with `", ".join(dict.fromkeys(names))`; `manage.remove` in `core/manage.py` passes `delete_dataset_if_empty=not keep`, so a reset brain leaves `brains` and `status`, present since the baseline; and `status` in `core/manage.py` counts distinct contents, by sha256, against the ingested count, so byte-identical files such as `CLAUDE.md` and `AGENTS.md` no longer leave "1 not digested", present since the baseline | `backend-engineer`, the F-012 instance once F-012 is built | F-012, which pins the `mcp` SDK version the `call_tool` override relies on | 2, 2026-12-06 | <code style="color: yellow">To Do</code> | `FR-DIG-04`, `FR-DIG-05`, `FR-DIG-10`, `FR-ADM-01`, `FR-ADM-02`, `NFR-SEC-13`, with the seven F-016 checks in `docs/SRS.md` 3.4. No requirement text changes |

A status is one of: To Do, In Progress, In QA (yellow), Done (green), or Blocked (red). An ID is never reused; a dropped feature keeps its row with the red status Removed. A bug fix gets a row too, its title starting with `Fix:`. Depends on tells the orchestrator which features can be built in parallel.

## File Owners

No two parallel instances own one file. An instance changes only the files listed for it in its wave. In every wave, `qa-engineer` owns `test/`, `project-manager` owns `README.md`, `CONTRIBUTING.md`, `CLAUDE.md`, `AGENTS.md` and `docs/`, and `security-engineer` owns the content of `SECURITY.md`.

| Wave | Instance | Feature | Files owned |
| :-: | :-: | :- | :- |
| Before 1 | 1, alone | F-015 | `plugmybrain/` moved to `core/`, `tests/` moved to `test/`, and every other file that names the old import path: `pyproject.toml`, `Dockerfile`, `compose.yaml`, `environment.yml`, `.graphifyignore`, `.claude/commands/pmb-setup.md` |
| 1 | 1 | F-010 | `core/server.py`, `core/jobs.py`, `core/cli.py`, `compose.yaml`, `compose.override.yaml`, `compose.dev.yaml` (new), `Dockerfile`, `requirements.txt`, `pyproject.toml`, `environment.yml`, and `.dockerignore` for the wave 1 fix round |
| 1 | 2 | F-011 | `core/ingest.py`, `core/retrieve.py`, `core/manage.py`, `core/config.py`, `.env.example` |
| 1 | 3 | F-005 | `core/bootstrap.py`, `commands/*.md`, `.claude/commands/pmb-setup.md` |
| 2 | 1 | F-003 | `core/cli.py`, `core/ingest.py`, `core/codecards.py` (new), `commands/pmb-init.md` |
| 2 | 2 | F-006 | `compose.yaml`, `compose.override.yaml`, `.env.example`, `core/config.py` |
| 2 | 3 | F-012 | `.github/workflows/*` (new), `requirements.txt`, `pyproject.toml`, `environment.yml`, `Dockerfile` |
| 2 | 3, after F-012 | F-016 | `core/server.py`, `core/jobs.py`, `core/manage.py` |
| 3 | 1 | F-013 | `core/codegraph.py` (new), `core/server.py` |

Where a security requirement touches a file another instance owns, the file's owner builds that part:

- **`README.md`, `CONTRIBUTING.md`, `CLAUDE.md` and `AGENTS.md`** stay with the `project-manager`, who moved their paths to `core` after F-015's handoff; F-015 did not edit them.
- **`core/config.py`** belongs to F-011 in wave 1 and F-006 in wave 2. So F-011 builds the start-up checks of `NFR-SEC-15`, which the security-engineer named for feature 1, and the exclusion-list entries and symlink rule of `NFR-SEC-03`, approved under feature 4. F-010 and F-003 use them and do not edit the file.
- **`.env.example`** belongs to F-011 in wave 1, because `CHUNK_SIZE` becomes tokens and the unread `CHUNK_OVERLAP` goes, and to F-006 in wave 2 for the Ollama default. F-005 reads its `DB_PASSWORD` placeholder to create `.env` and does not edit it.
- **`compose.yaml` and `compose.override.yaml`** belong to F-010 in wave 1 and F-006 in wave 2. F-012 edits no compose file; an unpinned image it finds there is a finding for F-006.
- **`requirements.txt`, `pyproject.toml`, `environment.yml` and `Dockerfile`** belong to F-010 in wave 1, where no change is expected, and to F-012 in wave 2, which pins them.
- **`commands/pmb-init.md`** belongs to F-005 in wave 1 and F-003 in wave 2.
- **`core/server.py`** belongs to F-010 in wave 1, F-016 in wave 2 and F-013 in wave 3, so F-016 lands before F-013 is built.
- **`core/jobs.py` and `core/manage.py`** belong to F-010 and F-011 in wave 1 and to F-016 in wave 2. No other wave 2 feature owns them.

## Wave 1 Contracts

F-010 and F-011 are built at the same time against these four interfaces in the `core` package. F-011 provides each one, and F-010 calls it.

| Provided by F-011 | What it is | Used by F-010 |
| :- | :- | :- |
| `core.retrieve.render(results)`, in `core/retrieve.py` | The `recall` reply text, ready to send: the `NFR-SEC-22` line, the `sources:` line and the passages, with relative paths, within the `FR-REC-06` budget | The `recall` tool in `core/server.py` |
| `core.config.BRAIN_NAME`, in `core/config.py` | The compiled brain pattern `^[a-z0-9][a-z0-9_-]{0,63}\Z`, with no dot | Every `brain` argument in `core/server.py`, in place of its own pattern |
| `core.config.graph_path(name, *parts)`, in `core/config.py` | A path under `GRAPH_DIR` built from a brain name, resolved and confirmed inside it, per `NFR-SEC-11` | Every path built from a brain name in `core/cli.py` and `core/server.py` |
| `core.config.host_folder(target) -> Path`, in `core/config.py` | The folder as the host names it: the `PMB_WORKSPACE` host path when `target` is the workspace mount, whose mount point erases the folder's own name, else `target` resolved. Added in round 3 so the name is taken in one place | `config.namespace` in `core/config.py`, and `_name` in `core/server.py`, the name a digest or reset is confirmed and logged as |

## Rollout and Notes

- **Wave 1 on 2026-11-22:** the code passed the `code-reviewer` at 22:59:12 WIB, and QA's offline suite, run from 22:53:28 WIB, gave 329 passed and 1 skipped (`report/report-qa-engineer-to-user-plugmybrain-graph-memory-limits-20261122-22_53_28-pytest.xml`). The live checks waited on CTO Actions 1 to 3 below, which only the CTO can do, and ran on 2026-11-23. Round 2 was built and reviewed: the `code-reviewer` at 23:19:33 WIB found one lint error, one duplicated helper, and lows.
- **Round 3 on 2026-11-23,** the last of the three fix rounds per feature, built from the system-analyst's plan of 11:47:01 WIB, closed the fix loop with no engineer rework. QA's offline run from 11:54:00 WIB gave 355 passed, 1 skipped (`test/test_bootstrap.py:120`, since Windows has no POSIX mode bits) and 0 failed, with cases 1 to 17 passed and `ruff format` and `ruff check` clean over 38 files (`report/report-qa-engineer-to-user-plugmybrain-graph-memory-limits-20261123-11_54_00-pytest.xml`). The `code-reviewer` passed it at 11:54:29 WIB with R1 to R5 closed, and the `security-engineer` at 11:59:34 WIB with S1 to S3 closed. The two new low review items, the open low S4, and the audit observation against `NFR-SEC-13` became F-016 in wave 2, by the CTO's decision of 2026-11-23. QA's criterion 2, the live checks of compose and the rollout, and criterion 4, the performance budget measured by `test/perf/measure.py` against the wave 0 baseline, passed in QA's live run from 20:44:47 WIB the same day, and wave 1 closed, per the Done Log.
- **QA's live run of 2026-11-23 found four lows,** which the system-analyst routed at 21:11:08 WIB as defect fixes in files their rows already own, adding no feature: items 1 to 3 to F-016 and item 6 to F-003.
- **After wave 1 is built,** QA runs `/pmb-reset all` and then `/pmb-digest` once per brain. The chunk size and the brain scoping change what is stored, and the signature check of `FR-DIG-09` refuses the old data until then.
- **Before the wave 1 digest,** every digested workspace folder whose name holds a dot needs a brain name in its `.pmb`, such as `brain my-notes`. The brain pattern of `NFR-SEC-09` has no dot, so the digest refuses that folder otherwise.
- **The CTO fixes his own `.env` before any rebuild,** because no agent reads it. On 2026-11-22 `docker compose up -d` failed on this machine with `required variable PMB_WORKSPACE is missing a value`. The three actions are in CTO Actions Before a Rebuild below.
- **For F-010:** a set `COMPOSE_FILE` stops Compose loading `compose.override.yaml` on its own, so the documented value for the dev loop names it as well.
- **For F-016:** the `MCPServer` subclass in `core/server.py` overrides `call_tool` and reads a `ToolError`'s `__cause__`, both of which depend on the `mcp` SDK version, so it is built against the exact version F-012 pins, where `requirements.txt` allows any 2.x today. A later bump of `mcp` re-runs the F-016 checks.
- **The spike, before F-013 is built:** the `backend-engineer` builds the smallest loader of one Graphify graph into Cognee's graph store, and the `qa-engineer` times `code_map` through it on a graph of To be confirmed <code style="color: yellow">Needs Confirmation</code>, proposed about 10,000 nodes. It passes when `NFR-PERF-03` holds within the server's 1,500 MB limit. The result goes to the CTO; on a fail, F-013 is proposed for removal and `code_map` stays on Graphify, with F-003's code cards unchanged.
- **The release** waits for QA's full regression, the security-engineer's audit in `SECURITY.md`, the code-reviewer's review of every change, the CTO's `LICENSE` (`NFR-OSS-01`), and the full-history `gitleaks` scan (`NFR-SEC-20`).

## CTO Actions Before a Rebuild

No agent opens `.env`, so these are the CTO's own. QA's checks of F-015 and of wave 1 need a rebuilt stack, and the stack does not start until action 1 is done.

| No | Action in `.env` | Why | Status |
| :-: | :- | :- | :- |
| 1 | Set `PMB_WORKSPACE` to the host folder the server reads | `docker compose up -d` stops with `required variable PMB_WORKSPACE is missing a value` | <code style="color: green">Done</code>: QA's live run of 2026-11-23 started the stack |
| 2 | Make `DB_PASSWORD` 16 characters or longer, letters, digits, `_` and `-` only | `NFR-SEC-15`, built in F-011, stops the server on a shorter one, or on one holding any other character. Postgres reads the password only when it first creates its volume, so on an existing volume the database user's password changes too, in the database or by recreating the volume before the wave 1 reset and digest | <code style="color: green">Done</code>: on 2026-11-23 the server started and reached the database with the new `DB_PASSWORD` |
| 3 | Remove the old `CHUNK_SIZE` line | F-011 makes `CHUNK_SIZE` count tokens, so a `CHUNK_SIZE=1500` copied from the old `.env.example` would become 1,500-token chunks instead of the 350 of `FR-DIG-09` | <code style="color: green">Done</code>: on 2026-11-23 `status` showed 350-token chunks |

## Open Decisions

| No | Decision | Status |
| :-: | :- | :- |
| D1 | The counter `FR-DIG-09` names for a chunk's 350 tokens | <code style="color: green">Decided</code> by the CTO on 2026-11-23, option A, per the Scope Log |
| D2 | An amendment of `NFR-SEC-14` so no `recall` query stays in Cognee's `public.queries`, with a purge built in F-016 and `core/retrieve.py` added to F-016's files | <code style="color: yellow">Needs Decision</code>: the security-engineer words it, then the CTO decides. Until then `NFR-SEC-14` keeps its text and F-016 does not own `core/retrieve.py` |

## Scope Log

| Date | Change | Approved by |
| :- | :- | :- |
| 2026-11-22 | F-015 added at the CTO's request, alone before wave 1: the package folder `plugmybrain/` becomes `core/`, the core module of the product, and `tests/` becomes `test/`, the CTO's standing decision. The distribution, the MCP server, the brain and the `/pmb-*` commands keep `plugmybrain`, and `core` is accepted as a generic import name. Every path in this plan and in `docs/SRS.md` follows | CTO |
| 2026-11-22 | Features realigned to the system-analyst's build order: F-010 to F-014 added; F-002 merged into F-003, F-004 into F-011, F-008 into F-010 and F-005, and F-009 into F-010 | CTO |
| 2026-11-22 | F-007, the published image, removed with `FR-SET-10`: self-hosted, with no image registry | CTO |
| 2026-11-22 | `FR-SET-06` removed: setup wires Claude Code, Codex and opencode only, and every other agent gets a snippet | CTO |
| 2026-11-22 | No `LICENSE` in the waves; the CTO adds it at the release | CTO |
| 2026-11-22 | The CTO's intake answers, now stated in the PRD's sections and in `docs/SRS.md`: code-map names, paths, lines and connections may reach an embedding API, never file contents; keyless embedding through an Ollama service in the stack by default, needing more than 2 GiB; the code graph in Cognee only after a spike; no entity graph and no chat model; a `recall` within 2,000 tokens, 5 passages by default and 3 seconds for 95% of calls on a warm server, with chunks of 350 tokens; Windows, macOS and Linux hosts; the target dates in Timeline; the release through `dev`, `staging` and `main`, each step a pull request the CTO approves | CTO |
| 2026-11-22 | `NFR-SEC-04` to `23` added, and `NFR-SEC-02`, `NFR-SEC-03` and `NFR-PRIV-01` amended, from the security design check | CTO |
| 2026-11-23 | F-016 added, options 1A, 2A, 3A, 4A and 5A of the system-analyst's Needs Decision of 12:03:55 WIB: one `Fix:` row in wave 2 for security S4, review items 6 and 7 of round 3, and the audit line of a call refused at argument validation, built by the F-012 instance after F-012 in `core/server.py`, `core/jobs.py` and `core/manage.py`. No requirement text changes; `docs/SRS.md` 3.4 gains the four F-016 checks, one of them the validation-failure case of `NFR-SEC-13`. Wave 1 stays In QA, its live checks waiting on CTO Actions 1 to 3 | CTO |
| 2026-11-23 | The wave 1 checks only the CTO can run waived and carried to the milestone 4 release regression, listed in Checks Carried to Milestone 4: `FR-SET-07` and `FR-DEV-01` of F-010; `FR-SET-01`, `FR-SET-04`, `FR-SET-08`, `FR-SET-12` and the setup parts of `NFR-SEC-13` and `NFR-SEC-17` of F-005; `NFR-COMP-01` for Codex and opencode; `NFR-SEC-02` from a second machine. The offline tests cover the setup and reload logic. F-015, F-010, F-011 and F-005 closed on QA's live run | CTO |
| 2026-11-23 | Items 1 to 3 of the system-analyst's routing of 21:11:08 WIB folded into F-016 and item 6 into F-003, as defect fixes in files their rows already own, adding no feature. `FR-DIG-10` joins F-016's acceptance and `FR-CODE-13` F-003's, and `docs/SRS.md` 3.4 gains three F-016 checks and one F-003 check. No requirement text changes | Not needed: a defect fix, per the system-analyst's routing |
| 2026-11-23 | D1, option A: `docs/SRS.md` 1.3, `FR-DIG-09` and its line in 3.4 name one counter, the tokenizer Cognee's chunker uses, which is the embedding model's own where Cognee can load it, else TikToken. Cognee 1.4.2 does not read `HUGGINGFACE_TOKENIZER` for Voyage, and its HF tokenizer needs `transformers`. Measured with Voyage's own tokenizer, the largest chunk is 300 of the 350 limit, and 0 of 1,802 chunks are over. No code and no dependency change | CTO |

## Done Log

| Date | What was finished | Evidence |
| :- | :- | :- |
| 2026-11-22 | F-001 recorded at intake as the baseline: the server as shipped before this plan existed. It was not verified by QA under this plan; the release regression in milestone 4 verifies it | `git show f67b0e1` |
| 2026-11-22 | Wave 0, the baseline, measured by the `qa-engineer` at `f67b0e1` on the real vault, starting 21:32:06 WIB, counts and timings only. `recall` reply: median 10,591 tokens, maximum 13,354 at the server's default `top_k` of 15, 20 of 20 replies over 2,000 tokens, about 712 tokens per passage. Warm `recall` p95 515 ms over 100 calls. First `recall` after a restart 6.4 to 6.5 s, three times. `code_map` p95 508 ms over 50 calls, largest reply 1,670 tokens. `NFR-COST-02` 17 pass, 2 fail, 1 unknown. The `plugmybrain` brain is stale, 22 documents against 20 files, which `FR-DIG-10` fixes. The question set and harness are `test/perf/questions.json` and `test/perf/measure.py`, moved from `tests/perf/` by F-015 | `report/report-qa-engineer-to-user-plugmybrain-graph-memory-limits-20261122-21_32_06-perf.json` |
| 2026-11-23 | Wave 1 closed: F-015, F-010, F-011 and F-005, on QA's live run from 20:44:47 WIB. Criterion 4, against the wave 0 baseline: `recall` median 10,591 to 1,012 tokens and maximum 13,354 to 1,102, within 2,000; replies over 2,000 tokens 20 to 0; warm `recall` p95 515 to 442 ms, within 3 s; `NFR-COST-02` 17 pass, 2 fail, 1 unknown to 20, 0, 0; `code_map` p95 508 to 431 ms, its largest reply 1,670 to 1,710 tokens, within 2,000; `NFR-PERF-02`, the first answer after a restart, 9.1 to 11.1 s against 15 s. Criterion 2: every live check QA could run passed. No failure, and no critical, high or medium finding. Offline round 3: 355 passed, 1 skipped. Code review Pass at 11:54:29 WIB, security Pass at 11:59:34 WIB, and the full-history `gitleaks` scan, v8.30.1 over 40 commits, Pass at 20:43:26 WIB. The checks only the CTO can run were waived and carried to milestone 4. QA changed its own harness, `test/perf/measure.py`, to count only cited-file headers as passages; that is QA's file, not a scope item | `report/report-qa-engineer-to-user-plugmybrain-graph-memory-limits-20261123-20_44_47-live.json`, `-perf.json` of the same run, `report/report-qa-engineer-to-user-plugmybrain-graph-memory-limits-20261123-11_54_00-pytest.xml`, `report/report-security-engineer-to-user-plugmybrain-graph-memory-limits-20261123-20_43_26-gitleaks.json` |
