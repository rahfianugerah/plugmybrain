---
description: Delete a folder's PlugMyBrain memory, or all of it, never the markdown
argument-hint: [folder | all]
---

Reset PlugMyBrain memory: $ARGUMENTS

The argument is a folder, `all`, or nothing for the current working directory.

**If the `plugmybrain` tools are missing, or a call fails to connect, reply with only this line and stop:** PlugMyBrain is not running. Start it with `docker compose up -d` in the plugmybrain checkout, with Docker running, then try again.

1. **For a folder, find its brain first.** Call the `plugmybrain` MCP server's `status` tool with `folder` as its absolute path, and take the brain's name from the `memory:` line of the reply. A `.pmb` file may name the brain, so never derive it from the folder's own name. For a root, whose reply shows `root:` and its children with no `memory:` line, call `reset` with `folder` alone instead: it deletes nothing, and its reply lists every child brain the reset would delete and names the value to pass as `confirm` in step 3, `root:<name>`. If `status` returns an error instead, show it and stop.
2. **Ask the user first, every time.** Name the brain and exactly what goes: that brain's memory, or every memory in the database for `all`, plus its generated notes under the vault's `graph/`. For a root, name every child brain that first `reset` reply lists, and say each one's memory and generated notes go. Say that no markdown file is touched, and that `/pmb-digest` rebuilds it at the cost of embedding it again.
3. **Only after a clear yes**, call the `reset` tool:
   - For a folder: `folder` as its absolute path, and `confirm` as the brain's name from the `memory:` line.
   - For `all`: `everything` true, and `confirm` as `everything`.
   - For a root: `folder` as its absolute path, and `confirm` as exactly the value the first `reset` reply named.
4. If the reply says it is still running, call `reset` again with the same arguments to keep waiting.
5. Report what was deleted, and offer `/pmb-digest`.

`all` is the step that lets the embedding model change, since a database cannot mix two.
