---
description: Make a folder a PlugMyBrain root or brain, and scaffold its memory
argument-hint: root|brain [folder]
---

Initialise a folder for PlugMyBrain: $ARGUMENTS

The first word is the role. The folder is the path after it, or the current working directory. If no role was given, ask which one, and explain the two:

| Role | Is | Digested as |
| :- | :- | :- |
| `brain` | The rules and memory folder, such as a `docs/` | One memory named after the folder, digested before anything else |
| `root` | A parent folder holding many projects | Every child that has markdown, each its own memory, brains first |

A folder needs neither role to be digested. Roles exist so a parent can be digested in one call, and so a brain gets a `memory/` folder to write into.

Do the steps below with your own file tools. The server never writes into a project, on purpose.

1. Read `<folder>/.pmb` if it exists. If it names the other role, stop and tell the user: a role decides where the memory is built from, so they delete the file themselves if they mean to change it.
2. If `.pmb` is missing, write it holding the role and one newline.
3. For a brain only, create `memory/fact/`, `memory/decision/`, `memory/session/` and `memory/reference/`, each with an empty `.gitkeep`, and `memory/README.md` holding the text below. Never overwrite a file that already exists.
4. Call the `plugmybrain` MCP server's `status` tool with `folder` set to the folder as an absolute path. **If the `plugmybrain` tools are missing, or the call fails to connect, report the files you created, then reply with only this line and stop:** PlugMyBrain is not running. Start it with `docker compose up -d` in the plugmybrain checkout, with Docker running, then try again.
5. Read the provider on the `embedding:` line of that reply: the text after `embedding: `, up to the next `:`. **If it is anything other than `ollama`, or the line ends in `not local`, ask the user before digesting**, naming the provider: digesting sends the text of this folder's notes, and of its code map (file paths, names, lines and connections, never the source itself), to `<provider>`. If the user declines, report the files you created, offer `/pmb-digest` for later, and stop.
6. Call the `digest` tool with the same `folder`. It runs in the background: while the reply says it is still running, call `digest` again with the same folder to keep waiting.
7. Report every file you created, then the digest report per memory, as `/pmb-digest` does: the markdown digested, the code cards, what the exclusion list skipped, each index line, and the code map. Quote a failure verbatim; do not paraphrase it.

The `memory/README.md` to write:

````markdown
# Memory

Human-authored. This folder is the memory; everything PlugMyBrain builds from it is an index that a digest rebuilds and a reset throws away.

| Folder | Answers | Example |
| :- | :- | :- |
| `fact/` | What is true | The conda environment for this project is `env` |
| `decision/` | Why it is this way | Chose Polars over pandas, because the file is 40GB |
| `session/` | What happened | Debugged the scaler leak, found it in `preprocess.py` |
| `reference/` | Where to look | The paper the architecture came from |

One note holds one thing, and its title states that thing. Write a note here with `/pmb-memory-digest`, or by hand followed by `/pmb-digest`.
````
