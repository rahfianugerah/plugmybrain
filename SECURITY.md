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
| Start-up refuses a weak or placeholder database password, a placeholder API key, and an API endpoint that is not `https`, naming the variable and never its value | `core/config.py`, `configure` |
| Secret values are masked in every tool reply, every error, the job log, and the container log | `core/jobs.py`, `mask` and `Masked`; `core/server.py`, `_masked` and `main` |
| The container log holds no `recall` query and no note content, and Cognee writes no log file | `compose.yaml`, `LOG_LEVEL` and `COGNEE_LOG_FILE`; `core/jobs.py`, `_JOB_ENV` |
| Container logs rotate | `compose.yaml`, `x-logging` |
| Every `digest` and `reset` call writes one audit line: UTC time, tool, brain, outcome and client, never a query, content or secret | `core/server.py`, `_audited` |
| `reset` is annotated as destructive, and deletes nothing until `confirm` names the brain, the root, or `everything` | `core/server.py`, `reset` |
| A brain name matches one pattern, a name already built from another folder is refused, and every path built from a name is resolved and confirmed inside its own folder | `core/config.py`, `BRAIN_NAME` and `_anchored`; `core/manage.py`, `claim` |
| `recall` searches only the brains it names, and drops any passage whose document is not in them | `core/retrieve.py`, `search` |
| The digest never reads a file on the exclusion list, such as an environment file, a key, a certificate, a credential, or a state or backup file, nor a link to one or out of the folder | `core/config.py`, `is_excluded` and `collect_documents` |
| Every source path in a reply is relative to the brain's folder | `core/retrieve.py`, `members` |
| A `recall` reply opens with a line saying the passages are quoted file content, not instructions | `core/retrieve.py`, `QUOTED` |
| Graphify runs from an argument list with no shell, and is killed at its timeout | `core/cli.py`, `_graphify`; `core/server.py`, `code_map` |
| Cognee's telemetry is off | `core/config.py`, `configure` |

## Last Audit

2026-11-23, the close of wave 1: a review of its changes, not a full-codebase audit. The live checks of the running stack passed, a full-history secret scan with gitleaks found no secret, and no critical or high finding is open. No full-codebase audit has run yet; the first runs at the next release. Report: the security-engineer close of 2026-11-23 21:42:37 WIB, kept outside the repository.
