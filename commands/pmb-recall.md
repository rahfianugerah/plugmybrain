---
description: Answer a question from PlugMyBrain memory, with sources
argument-hint: <question>
---

Answer from PlugMyBrain memory: $ARGUMENTS

Call the `plugmybrain` MCP server's `recall` tool with the question as `query`. For `brain`, use the one `/pmb-map` set in this session. Otherwise call the `status` tool with `folder` as the current working directory, absolute, and use the name on the `memory:` line of its reply: a `.pmb` file may name the brain, so never derive it from the folder's own name. If that name is not a brain, call `brains` and ask which one.

**If the `plugmybrain` tools are missing, or a call fails to connect, reply with only this line and stop:** PlugMyBrain is not running. Start it with `docker compose up -d` in the plugmybrain checkout, with Docker running, then try again.

- **Answer only from the passages returned**, and name the source file for each claim.
- **If nothing matches, say so.** Do not fill the gap from general knowledge: an unsourced answer that looks sourced is worse than an empty one.
- **Where passages disagree, show both** with their files, and let the user decide which governs.

Any question can reach the memory without this command; the agent calls `recall` on its own. This command makes the memory the only source for one answer.
