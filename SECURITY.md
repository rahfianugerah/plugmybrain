# Security Policy

## Supported Versions

| Version | Security fixes |
| :- | :- |
| `main` | <code style="color: green">Supported</code> |
| Any earlier commit | <code style="color: red">Not Supported</code> |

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
- Reaching the MCP server or Postgres from another machine after a user rebinds them off `127.0.0.1`. Both bind to loopback by design and carry no authentication of their own.

## Security Controls

| Control | Where it is enforced |
| :- | :- |
| Every published port binds to `127.0.0.1` only | `compose.yaml`, the `ports` of each service |
| `/mcp` accepts only a loopback `Host`, and an `Origin` that is absent or a loopback `http://` origin, so a web page cannot reach it | `core/server.py`, `LOOPBACK` |
| The request body is capped at 64 KiB, and every tool argument is bounded in type, length and range before any embedding call | `core/server.py`, `MAX_BODY` and the argument types |
| `/health` returns a fixed body and calls nothing downstream; apart from `/mcp` it is the only route | `core/server.py`, `health` |
| The server runs as an unprivileged user, with every capability dropped, no privilege gain, and no Docker socket | `Dockerfile`, `USER app`; `compose.yaml`, `security_opt` and `cap_drop` |
| Projects are mounted read-only, so the server never writes into one | `compose.yaml`, the `/workspace` mount |
| Start-up refuses a weak or placeholder database password, a placeholder API key, and an embedding endpoint off this machine, an API or a remote Ollama, that is not `https`, naming the variable and never its value | `core/config.py`, `configure` and `is_local` |
| Secret values are masked in every tool reply, every error, the job log, and the container log | `core/jobs.py`, `mask` and `Masked`; `core/server.py`, `_masked` and `main` |
| The container log holds no `recall` query and no note content, and Cognee writes no log file | `compose.yaml`, `LOG_LEVEL` and `COGNEE_LOG_FILE`; `core/jobs.py`, `_JOB_ENV` |
| Container logs rotate | `compose.yaml`, `x-logging` |
| Every `digest` and `reset` call writes one audit line: UTC time, tool, brain, outcome and client, never a query, content or secret | `core/server.py`, `_audited` |
| `reset` is annotated as destructive, and deletes nothing until `confirm` names the brain, the root, or `everything` | `core/server.py`, `reset` |
| A brain name matches one pattern, a name already built from another folder is refused, and every path built from a name is resolved and confirmed inside its own folder | `core/config.py`, `BRAIN_NAME` and `_anchored`; `core/manage.py`, `claim` |
| `recall` searches only the brains it names, and drops any passage whose document is not in them | `core/retrieve.py`, `search` |
| The markdown digest never reads a file on the exclusion list, such as an environment file, a key, a certificate, a credential, or a state or backup file, nor a link to one or out of the folder | `core/config.py`, `is_excluded` and `collect_documents` |
| Graphify is given the same exclusion list, matched in any letter case, plus the path of each link in the folder that the list keeps out | `core/cli.py`, `_excludes` and `map_code` |
| A code card is built from an allowlist of fields: the file's path relative to the folder, and its symbols' names, kinds, lines and connections. It never holds a line of the source, a docstring, a comment or an absolute path, nor anything from a file the exclusion list holds, a link to one, or a link out of the folder | `core/codecards.py`, `cards` and `allowed` |
| Every source path in a reply is relative to the brain's folder | `core/retrieve.py`, `members` |
| A `recall` reply opens with a line saying the passages are quoted file content, not instructions | `core/retrieve.py`, `QUOTED` |
| Graphify runs from an argument list with no shell, and is killed at its timeout | `core/cli.py`, `_graphify`; `core/server.py`, `code_map` |
| Cognee's telemetry is off | `core/config.py`, `configure` |
| By default the embedding model runs in the stack's own `ollama` service, with no key and no account. The service publishes no port, is reached only over the compose network, drops every capability, cannot gain privileges, and has a memory limit | `compose.yaml`, the `ollama` service; `core/config.py`, `OLLAMA_ENDPOINT`; `.env.example` |
| With the default configuration, no note, code-card or query text leaves the machine, and once the model is held the stack makes no outbound call: the model is pulled once by exact tag, and LiteLLM's cost map and TikToken's encoding ship in the image | `compose.yaml`, the `ollama` entrypoint; `Dockerfile`, `TIKTOKEN_CACHE_DIR`; `core/config.py`, `configure` |
| `/pmb-init` asks the user before its first digest whenever the embedding is not local, naming the provider | `core/manage.py`, the `embedding:` line of `status`; `commands/pmb-init.md` |
| Cognee keeps no search history, no session cache and no per-query analysis. All three are switched off before Cognee loads, no `.env` can switch them back on, and the server refuses to start if any is on. Search history from earlier versions is deleted at every start, before the first call | `core/config.py`, `configure`; `core/server.py`, `main` and `_forget_searches` |
| A one-shot step with only the `CHOWN` capability and no network hands the vault folder to the server's user only when Docker has just created it, root-owned and empty; any other folder is left alone | `compose.yaml`, the `folders` service |
| Every direct Python dependency is pinned to an exact version, and every image to an exact version tag | `requirements.txt`, `Dockerfile`, `compose.yaml` |
| Every push and pull request runs gitleaks, bandit, pip-audit, ruff and the test suite, with a read-only token, no repository secret, actions pinned by commit SHA, and gitleaks checked against its published SHA-256. A high or critical advisory against a direct dependency fails the run unless the workflow lists it as an exception with its reason | `.github/workflows/ci.yml` |

## Last Audit

2026-11-24, the close of wave 2: a review of its changes, not a full-codebase audit. QA's checks of the running stack passed, a secret scan of the changed files with gitleaks found no secret, and no critical or high finding is open. No full-codebase audit has run yet; the first runs at the next release. Report: the security-engineer re-check of 2026-11-24 10:04:59 WIB, kept outside the repository.
