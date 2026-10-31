# Languages

The user, 2026-10-15 and 2026-10-17: no language pulled from thin air; use the ones the user knows. Choose by where
the code runs:

- Python: tools that must run on any machine (a server, WSL, a work PC: Python is there, Node is not); Unreal and
  Blender scripts (those programs run only Python).
- TypeScript: where the host runs only JavaScript (VS Code extensions, web pages, Claude Code plugins), its JS
  output committed so installing needs no build tools; new tools only where Node is certain.
- C++: Unreal.
- Rust: where execution speed or a single standalone binary matters (a hook on every tool call, heavy data work);
  not small scripts. A new tool picks it by what it does; measure before porting (stacks: `rust` piece).
- No rewrite to change a language on Claude's initiative (it burns tokens on work already done). The user may decide
  to move a project to another language; then it moves.

