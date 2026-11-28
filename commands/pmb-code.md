---
description: Ask a folder's Graphify code map where something lives
argument-hint: [question]
---

Ask the PlugMyBrain code map: $ARGUMENTS

Call the `plugmybrain` MCP server's `code_map` tool. For `brain`, use the one the user named, else the one `/pmb-map` set in this session. Otherwise call the `status` tool with `folder` as the current working directory, absolute, and use the name on the `memory:` line of its reply: a `.pmb` file may name the brain, so never derive it from the folder's own name. Pass the question as `question`; with no question, the tool lists the most connected parts of the codebase, which is the fastest way into an unfamiliar one.

**If the `plugmybrain` tools are missing, or a call fails to connect, reply with only this line and stop:** PlugMyBrain is not running. Start it with `docker compose up -d` in the plugmybrain checkout, with Docker running, then try again.

- **Open the files the map names**, rather than searching the whole tree. The map was extracted from the source by tree-sitter, so reading it costs no model tokens.
- **A map is as fresh as the last digest.** If it names something that no longer exists, offer `/pmb-digest`.
- **No map means no source code**, or a folder never digested. A folder of pure markdown has none.
