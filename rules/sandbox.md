# Working in a sandboxed Bash

- Every Bash command runs in a sandbox under a managed policy; own `allow` rules do nothing. This part overrides any
  advice to work through the shell.
- Read, search and write files with the tools, never through the shell.
- One plain command per Bash call, absolute paths: no `&&`, `;`, `|`, `$( )`, loops, `cd`, `VAR=value`, heredoc or
  `python -c`. More than that: one script file in the project, run once.
- Scratch and long output: inside the project (`<project>/.cache/scratch/<job>`, gitignored), never `/tmp`.
- Never work around a prompt or a block: no wrapper, no other interpreter path, no opting out of the sandbox.
  Blocked: give the user the exact command for their own terminal, and wait.
- Agent briefs repeat these rules.
- A command fails oddly: read `{rules}/sandbox.md` before a second try.

