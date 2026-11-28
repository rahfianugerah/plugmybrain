# Security Policy

## Supported Versions

| Version | Security fixes |
| :- | :- |
| The latest release on `main` | <code style="color: green">Supported</code> |
| Earlier releases, and any other branch or commit | <code style="color: red">Not Supported</code> |

## Reporting a Vulnerability

**Never report a vulnerability in a public issue, a pull request, or a discussion.** Report it privately through GitHub private vulnerability reporting on this repository, under the Security tab, with:

- What the vulnerability is, and where it is.
- The steps to reproduce it.
- The version or commit it affects.
- The impact you expect.

Do not access, change, or delete data that is not yours while testing, and stop as soon as you have shown the issue.

## What Happens Next

| Step | Within |
| :- | :- |
| Acknowledgement of your report | 3 business days |
| An assessment, with a severity | 7 days |
| A fix or a mitigation for a critical or high finding | 30 days |
| A fix for a medium or low finding | The next release |

You are kept informed at every step, and credited in the release notes if you wish.

## Disclosure

Details are published only after a fix is released, or after 90 days, whichever comes first, on a date agreed with you.

## Out of Scope

- A finding that needs physical access to a device, or a device already compromised.
- Social engineering of anyone involved in the project.
- Denial of service by volume.
- A scanner's output with no demonstrated impact.
- A host shared with users or processes you do not trust. The MCP server has no authentication: anything that can reach `127.0.0.1` on its host can call every tool, so the host is single-user by design. Reaching the server or Postgres from another machine after a bind is widened off `127.0.0.1`, or through a proxy put in front of either, is out of scope for the same reason; a stack on a VM is reached through an SSH or IAP tunnel whose forwards bind to `127.0.0.1`.
- Instructions written inside a file you chose to digest, reaching your agent as a passage of a `recall` reply. A passage is quoted file content, and the reply's first line says so; what the agent does with it is up to the agent and to you, so never let an agent run `digest` or `reset` without asking you. A passage that makes the server itself read, fetch, write or run anything is in scope.

## Security Controls

| Control | Where it is enforced |
| :- | :- |
| Every published port binds to `127.0.0.1` only | `compose.yaml`, the `ports` of each service |
| `/mcp` accepts only a loopback `Host`, and an `Origin` that is absent or a loopback `http://` origin, so a web page cannot reach it | `core/server.py`, `LOOPBACK` |
| The request body is capped at 64 KiB, and every tool argument is bounded in type, length and range before any embedding call | `core/server.py`, `MAX_BODY` and the argument types |
| `/health` returns a fixed body and calls nothing downstream; apart from `/mcp` it is the only route | `core/server.py`, `health` |
| The server runs as an unprivileged user, with every capability dropped, no privilege gain, and no Docker socket | `Dockerfile`, `USER app`; `compose.yaml`, `security_opt` and `cap_drop` |
| Projects are mounted read-only, so the server never writes into one | `compose.yaml`, the `/workspace` mount |
| Setup creates `.env` readable by your account alone, mode `600` on Linux and macOS and an owner-only ACL on Windows, with a random database password it never prints, and never replaces an existing `.env` | `core/bootstrap.py`, `create_env` |
| Start-up refuses a weak or placeholder database password, a placeholder API key, and an embedding endpoint off this machine, an API or a remote Ollama, that is not `https`, naming the variable and never its value | `core/config.py`, `configure` and `is_local` |
| Secret values are masked in every tool reply, every error, the job log, and the container log | `core/jobs.py`, `mask` and `Masked`; `core/server.py`, `_masked` and `main` |
| The container log holds no `recall` query and no note content, and Cognee writes no log file | `compose.yaml`, `LOG_LEVEL` and `COGNEE_LOG_FILE`; `core/jobs.py`, `_JOB_ENV` |
| Container logs rotate | `compose.yaml`, `x-logging` |
| Every `digest` and `reset` call writes one audit line: UTC time, tool, brain, outcome and client, never a query, content or secret | `core/server.py`, `_audited` |
| `reset` is annotated as destructive, and deletes nothing until `confirm` names the brain, the root, or `everything` | `core/server.py`, `reset` |
| A brain name matches one pattern, a name already built from another folder is refused, and every path built from a name is resolved and confirmed inside its own folder | `core/config.py`, `BRAIN_NAME` and `_anchored`; `core/manage.py`, `claim` |
| `recall` searches only the brains it names, and drops any passage whose document is not in them | `core/retrieve.py`, `search` |
| The markdown digest never reads a file on the exclusion list, such as an environment file, a key, a certificate, a credential, or a state or backup file, nor a link to one or out of the folder | `core/config.py`, `is_excluded` and `collect_documents` |
| Graphify is given the same exclusion list, matched in any letter case, plus the exact path of each link in the folder that the list keeps out, whatever characters the link's name holds | `core/cli.py`, `_excludes`, `_literal` and `map_code` |
| A code card is built from an allowlist of fields: the file's path relative to the folder, and its symbols' names, kinds, lines and connections. It never holds a line of the source, a docstring, a comment or an absolute path, nor anything from a file the exclusion list holds, a link to one, or a link out of the folder | `core/codecards.py`, `cards` and `allowed` |
| A note or a code card reaches the embedding pipeline as its own bytes, never as a path or a URL, so nothing a note holds can make Cognee fetch a page or read another file, and no absolute path is stored or embedded | `core/ingest.py`, `_items` |
| Every source path in a reply is relative to the brain's folder | `core/retrieve.py`, `members` |
| A `recall` reply opens with a line saying the passages are quoted file content, not instructions | `core/retrieve.py`, `QUOTED` |
| Graphify runs only inside a digest, from an argument list with no shell, and is killed at its timeout | `core/cli.py`, `_graphify` |
| `code_map` answers from each brain's code graph, built at every digest through the same filter as the code cards, so it holds only names, kinds, relative paths, lines and connections. Every query names its brain and every result is checked again by its id; the question reaches the database only as bound words, never as a pattern or a query; and each query has a fixed depth, row limits and a 5-second limit. A digest replaces a brain's code graph, a reset deletes it, and a reply is masked before it is cut to its budget | `core/codegraph.py`, `replace` and `ask`; `core/codecards.py`, `nodes`; `core/manage.py`, `reset`; `core/server.py`, `code_map` |
| Cognee's telemetry is off | `core/config.py`, `configure` |
| By default the embedding model runs in the stack's own `ollama` service, with no key and no account, started by the Compose profile `ollama`, so a stack embedding through an API never pulls it. The service runs as an unprivileged user, publishes no port, is reached only over the compose network, drops every capability, cannot gain privileges, and has a memory limit | `compose.yaml`, the `ollama` service; `.env.example`, `COMPOSE_PROFILES`; `core/config.py`, `OLLAMA_ENDPOINT` |
| The server resolves the name `ollama` only to the stack's own service: it has no DNS search domain, and a one-label name the compose network does not hold is never asked of another resolver. With the service stopped, a digest or `recall` fails to connect rather than send text elsewhere | `compose.yaml`, the `mcp` service's `dns_search` and `dns_opt` |
| With the default configuration, no note, code-card or query text leaves the machine. Once the model is held the stack makes no registry or cloud call: the model is pulled by exact tag only while it is not held, Ollama's cloud features are off, and LiteLLM's cost map and TikToken's encoding ship in the image | `compose.yaml`, the `ollama` entrypoint and `OLLAMA_NO_CLOUD`; `Dockerfile`, `TIKTOKEN_CACHE_DIR`; `core/config.py`, `configure` |
| `/pmb-init` asks the user before its first digest whenever the embedding is not local, naming the provider | `core/manage.py`, the `embedding:` line of `status`; `commands/pmb-init.md` |
| Cognee keeps no search history, no session cache and no per-query analysis. All three are switched off before Cognee loads, no `.env` can switch them back on, and the server refuses to start if any is on. Search history from earlier versions is deleted at every start, before the first call | `core/config.py`, `configure`; `core/server.py`, `main` and `_forget_searches` |
| A one-shot step with only the `CHOWN` capability and no network hands the vault folder to the server's user only when Docker has just created it, root-owned and empty; any other folder is left alone | `compose.yaml`, the `folders` service |
| A one-shot step with only the `CHOWN` capability, no network, and the model volume as its only mount hands that volume to the `ollama` service's user. It changes the owner of a link and never of its target, finishes a run an earlier one left partway, and changes nothing on a volume already handed over; if it fails, `ollama` does not start | `compose.yaml`, the `ollama-volume` service |
| Every Python package the image installs, direct and transitive, comes from `requirements.lock`, and every test and audit tool from `requirements-ci.lock`, each holding its exact version and SHA-256 hashes and installed with `--require-hashes`, so no package or build tool an install downloads arrives unhashed. The image is hash-checked end to end; a local environment keeps a package `environment.yml` already installed at the locked version without checking it again. Every image, the `Dockerfile` base and each compose image, is pinned by an exact version tag and its multi-platform digest | `requirements.lock`, `requirements-ci.lock`, `Dockerfile`, `compose.yaml`, and the install commands in `CONTRIBUTING.md` |
| Before each release, `gitleaks` over the full history, `bandit`, `pip-audit` over each lock and the test suite run locally, with the commands `CONTRIBUTING.md` lists; no hosted CI runs them. A secret `gitleaks` finds, or a high-severity `bandit` finding in `core/`, blocks the release. `pip-audit` audits every package in each lock, direct and transitive alike, and each advisory it lists is looked up by its GHSA id: a high or critical one, one whose severity cannot be found, or a package it could not audit blocks the release. The only exceptions are advisories PlugMyBrain cannot reach, each accepted by the maintainer with its reason and the change that removes it, and not named here while it is open. An advisory PlugMyBrain can reach is never an exception, and goes to the maintainer | The release run, with the commands in `CONTRIBUTING.md` |
| The benchmark harness, test code that no image ships, runs an agent-written script only with `python -I`, in a temporary folder, with `PATH` and `SYSTEMROOT` as its whole environment and a 10-second timeout. It kills a session at its recall cap, at its timeout or on any fault, refuses a shell variable that would point Docker Compose elsewhere, and never calls `reset` | `test/bench/agent_ab.py`, `passes`, `watch`, `shadowing` and `mcp` |

## Last Audit

2026-11-28, the close of wave 4: a review of every change in the wave, the README's What It Is For and Known Limitations text and the benchmark harness, not a full-codebase audit. The wave adds no dependency, and no critical or high finding is open. No full-codebase audit has run yet; the first runs at the next release. Reports: the security-engineer review of 2026-11-28 11:35:14 WIB, and the close of 11:40:59 WIB, kept outside the repository. Later the same day the GitHub Actions workflow and its audit gate were removed, so the hashed installs and the local pre-release run now carry what CI enforced, per the security-engineer report of 12:28:43 WIB.
