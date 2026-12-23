# Graphify: who calls what, from a graph of the code

github.com/Graphify-Labs/graphify, Apache-2.0, Graphify Labs; PyPI `graphifyy`, a release most days. Tree-sitter reads
~25 languages into one graph file per repository: definitions, calls, imports, tests, with file:line. Sinter runs only
its lookups, through its own wrapper `~/.claude/skills/toolbox/graph/graph.py`, pinned to the release in
`graph/graphify.lock`. No model, no key, no network after the install.

## Use when

A project of some size where sessions often ask narrow questions about code: where a name is defined, what calls it,
what it calls, what imports a file, which tests cover it, what a change reaches.
`graph.py def|callers|callees|tests|affected NAME`, `importers|outline FILE`; `--depth N` on callers and affected.

## Not for

A broad question (what does this part do, why is it so): grep and read, a graph makes those slower. A small project:
grep is as fast. Text, config, docs: not in the graph. Nor is code in the project's top-level `docs/` and
`third-party/`, or in any `build/`, `dist/` or `target/` folder, and no answer says so: grep there. A symbol the branch
just changed: a worktree is answered from the main tree's graph, and the answer names the files it leaves out.
Upstream's own installer, plugin, skill, hooks, MCP server and `graphify` command: never, they write user-wide settings
or fetch code at use time.

## Needs

- Python 3.11.5 up to 3.14: `python --version` (`python3` where `python` is absent; `py -0` lists them on Windows).
- git, and a git repository; about 200 MB for the install, and the graph's own size per project (Cost and trust).
- ripgrep (`rg`), optional: without it Graphify skips its text cross-check and says that `callers` may miss some.
- Network to PyPI once, for the install. A sandbox that blocks PyPI: the user runs Setup in their own terminal.

## Cost and trust

- Always loaded: nothing. A lookup: ~1 s, 400-600 bytes (Windows 11, 2026-12-19).
- Sinter's own repository, 1,754 code files, 2026-12-19: install 181 MB; first build 30 s, 168 MB; after an edit that
  touches the question 15 s, no change 1 s.
- Same six questions with and without it, 24 Sonnet runs, 2026-12-19: every answer right both ways, cost about equal
  (+4%), a third slower overall; callers, trace and impact questions took fewer turns, broad ones more.
- About 30 packages, most of them compiled parsers from separate maintainers. The lock pins every version and hash;
  pip refuses anything else, and builds nothing from source. Sinter reads each new release before the pin moves.
- The wrapper passes no keys on, turns off every model backend, refuses other commands, flags, URLs and paths outside
  the repository, and answers only in a project set up on this machine.

## Setup

On the user's yes, from the project's main tree (not a worktree): `python ~/.claude/skills/toolbox/graph/graph.py setup`
(`$CLAUDE_CONFIG_DIR/skills/...` when set). Run it in the background or with the longest timeout: the first time takes
minutes, then the build, and a stopped one starts over. Unlike the other entries, the wrapper comes with Sinter and its
Python environment is made once per machine, shared by projects; turning it on is per project, nothing goes in settings
and no restart is needed. It adds `graphify-out/` and `.graphifyignore` to the project, both kept out of commits
through `.git/info/exclude`. Folders to leave out of the graph: edit `.graphifyignore`, then `graph.py update`.
Then one line in the project's notes (toolbox step 6): narrow code lookups go to `graph.py` first, broad ones to grep.

## Check

`python ~/.claude/skills/toolbox/graph/graph.py status` names the version and the graph's age;
`... callers <a function you know>` prints file:line of a call you can find with grep.

## Update

Never by hand: the pin moves with Sinter after its safety read. After a Sinter update that moved it, lookups say the
pinned Graphify is not installed: run `graph.py setup` again. The graph refreshes itself when a changed file touches the
question; on a large project that lookup can take minutes.

## Remove

From the project's main tree: `python ~/.claude/skills/toolbox/graph/graph.py remove` deletes the graph, its ignore file
and exclude lines; with no other project left it deletes the install too. Then drop the line from the project's notes.
