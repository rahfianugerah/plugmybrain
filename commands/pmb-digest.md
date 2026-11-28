---
description: Digest a folder into PlugMyBrain memory, and map its code
argument-hint: [folder]
---

Digest into PlugMyBrain: $ARGUMENTS

Call the `plugmybrain` MCP server's `digest` tool with `folder` set to the folder named above, or to the current working directory as an absolute path.

**If the `plugmybrain` tools are missing, or a call fails to connect, reply with only this line and stop:** PlugMyBrain is not running. Start it with `docker compose up -d` in the plugmybrain checkout, with Docker running, then try again.

- **It runs in the background.** While the reply says it is still running, call `digest` again with the same folder to keep waiting. Do not start anything else against the memory meanwhile.
- **When it ends, report per memory**: how many markdown files were digested, how many code cards, one per source file, what the exclusion list kept out of both the memory and the code map, each index line, and the code map. Quote a failure verbatim; do not paraphrase it.
- **A root folder digests every child**, each into its own memory: brains named by their folder first, then the other children named by their folder, then the children named by a `.pmb`.
- **A folder outside the workspace is refused.** The server reads only `PMB_WORKSPACE`. Tell the user to move the folder under it, or widen it in `.env` and run `/pmb-setup` again.

The only cost is embedding: an embedding API bills per token, and Ollama costs nothing. No chat model is involved.
