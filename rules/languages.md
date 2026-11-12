# Languages

No language from thin air; those the user knows, by where the code runs:

- Python: tools for any machine (server, WSL, work PC: Python is there, Node is not); scripts an app embeds Python for.
- TypeScript: where the host runs only JavaScript (VS Code extensions, web pages, Claude Code plugins), JS output
  committed so installing needs no build tools; new tools only where Node is certain.
- C++: where the host demands it (a game engine, a native library).
- Rust: where speed or a single standalone binary matters (a hook on every tool call, heavy data work), not small
  scripts; a new tool picks it by what it does; measure before porting (stacks: `rust` piece).
- No rewrite to change language on Claude's initiative. The user may decide to move a project; then it moves.

