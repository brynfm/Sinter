# Choosing a stack or a piece

1. Run `python "${CLAUDE_SKILL_DIR}/stacks.py" index` (merged index, organisation's entries and hides applied; fallback in SKILL.md). Starting a project: the stack for this kind of app; shared or published: also the licences piece. One piece: the pieces of its realm and `any`.
   An office output (a deck, a dashboard, a recurring report): the office realm.
2. Read that stack with `python "${CLAUDE_SKILL_DIR}/stacks.py" show NAME`, then only the pieces it needs, each by name. A linked piece the index lacks, or `show` marks `hidden by <label>`: never propose it while choosing; say so in one line.
3. Adopt, swap or add pieces to fit the project: the project decides. Language: `Languages` below
   (where the code runs).
4. A choice off the catalog, or a stack not taken: the project's design or spec says why, in one line.
5. Status `suggested` or `gap`, or nothing fits: research as usual (the knowledge skill's research mode) and say the
   catalog had nothing proven for it.
6. An adopted entry's Lessons apply from day one: carry each one that fits into the project's rules or plan.
   Use the stack's `## Roles` map with `/sessions suggest`. Read `## Sessions` in older stacks as roles.
   Explain that a role stays with the project when the active harness session changes.
   Its `## Tools`: propose each that fits the work, one line each (a toolbox one through the toolbox skill); never
   a `declined` one.

## Languages

Of the languages the user knows (the profile rule), by where the code runs:

- Python: tools for any machine (server, WSL, work PC: Python is there, Node is not); scripts an app embeds Python for.
- TypeScript: where the host runs only JavaScript (VS Code extensions, web pages, Claude Code plugins), JS output
  committed so installing needs no build tools; new tools only where Node is certain.
- C++: where the host demands it.
- Rust: where speed or a single standalone binary matters (a hook on every tool call, heavy data work), not small
  scripts; a new tool picks it by what it does; measure before porting (stacks: `rust` piece).
- No rewrite to change language on Claude's initiative. The user may decide to move a project; then it moves.
