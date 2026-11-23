---
description: Set this machine up for PlugMyBrain - the stack, the agent wiring, and the /pmb commands
---

Set up PlugMyBrain on this machine. Run every step from the root of the plugmybrain checkout, which is the current working directory. It is safe to run again after pulling an update.

**Never open, print, search, copy or edit `.env`**: it holds the database password and any API key. Only `python -m core.bootstrap` touches it. It creates `.env` when there is none, and from an existing one it reads `MCP_PUBLISH_PORT` and nothing else.

1. **Configuration and the agents.** Run `python -m core.bootstrap` and show its output. It needs any Python 3.10 or later and no packages.
   - **When it says it created `.env`**, the file already holds a random `DB_PASSWORD` that nobody needs to see. Tell the user to set these in `.env` by hand, stop until they say it is done, then run `python -m core.bootstrap` again:
     - `PMB_WORKSPACE`, the absolute path of the folder holding every project to remember.
     - The embedding: an API with its key, or Ollama with a local model.
     - `MCP_PUBLISH_PORT`, only when port 9000 is already taken on this machine.
   - **Otherwise** it has wired Claude Code, Codex and opencode to `http://127.0.0.1:<port>/mcp` and installed the `/pmb-*` commands into all three. Each `WARNING` line names what it could not do and the step to do it by hand; pass those on.
   - **If it refuses `MCP_PUBLISH_PORT`**, tell the user to set it to a whole number from 1 to 65535, then run it again. Run it again too whenever the user changes the port.
   - It adds no PlugMyBrain tool to any agent's auto-approve list, so each agent asks before a call. Never add one yourself.
   - It makes opencode and Codex ask before every `reset` and `digest` call; where it cannot, a `WARNING` names the line to add by hand.
2. **Ollama.** Ask whether they chose Ollama. If so, run `ollama list`, and `ollama pull <model>` for the model they set if it is not there. If `ollama` is not installed, tell them to install it from ollama.com first.
3. **The stack.** Run `docker compose up -d --build`, then `docker compose ps` until `postgres` and `mcp` are both healthy. If Docker is not running, ask the user to start Docker Desktop and try again. Never pass `-f compose.yaml`: compose then skips `compose.override.yaml` and recreates Postgres on a port the machine may already use. Tell the user to let Docker start at login (Docker Desktop's setting, or `sudo systemctl enable docker` on Linux), so the server is up whenever an agent starts.
4. **Next.** Tell the user to restart Claude Code, Codex and opencode, which load servers and commands at start, then run `/pmb-init brain` or `/pmb-init root` in each folder to remember, followed by `/pmb-digest`.
