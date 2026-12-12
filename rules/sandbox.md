# Working in a sandboxed Bash

This machine's Claude Code runs every Bash command in a sandbox, under a managed policy (a Team or Enterprise plan's)
that overrides the user's own settings: an `allow` rule added here does nothing. `/permissions` lists the policy's
rules. On this machine this part overrides "Python from a tool call" and any advice to work through the shell.
Source: a Team plan sandbox on Ubuntu, 2026-10 (Sinter issue #21; for the person: Sinter `docs/linux-team-sandbox.md`).

How to run commands. Auto mode's classifier still prompts on compound commands (share prompted, 2 days, 2026-10:
one simple command 27%, a pipe 63%, `;` 61%, `&&` 79%, `cd X && ...` 87%, `VAR=value cmd` 77%, a loop 80%, a
heredoc 96%):
- Files through the tools: Read to read, Edit to change, Write to create, Grep and Glob to search. Never cat, head,
  tail or sed to read; never sed -i, echo >, tee or a heredoc to write.
- One plain command per Bash call, absolute paths. No `&&`, `;`, `|`, `$( )`, backticks, loops, `cd X && ...`,
  `VAR=value cmd` or `export`: use the command's own options (`git -C /abs/repo`, `pytest --basetemp=...`).
- A command the policy always prompts for (often python3, bash, sh, make, uv run, git fetch/pull/push/clone): batch
  the work into one script file in the project and run it once. Never `python -c` (often denied outright).
- Long output: redirect it to a file in the project's scratch folder, then Read the file.
- Scratch, downloads, source trees, test temp folders: inside the project (`<project>/.cache/<topic>`, gitignored),
  never `/tmp` (often noexec and small; a full `/tmp` fails every Bash call). A temp path that holds a Unix socket
  stays short, ~50 characters (a socket path is at most 108 bytes: headless Chrome exits at once otherwise).
- A server and its client, or anything that shares localhost: one script, one call.
- Never work around a prompt or a block: no wrapper, no other interpreter path, no opting out of the sandbox.
  Blocked: give the user the exact command for their own terminal, and wait.
- An agent brief that has it run commands repeats these rules.

What the sandbox blocks. Each command runs in its own PID and network namespace; Bash writes only the project and
`$TMPDIR`; the Read, Edit and Write tools are not sandboxed.

| Symptom | Cause | Do |
|---|---|---|
| `Read-only file system` under `~/.claude`, `~/.cache`, `~/.local` | home folders read-only to Bash | Edit/Write tools; installs and settings changes: the user's terminal |
| Read tool refuses a path outside the project | `blockReadsOutsideWorkingDirectories` | the user runs `/add-dir <folder>` |
| `git push`/`fetch`/`clone` over SSH fails or prompts | `~/.ssh` hidden; git network commands gated | the user runs them |
| a network call refused (403, `sandbox_violations`) | a filtering proxy | ask whether the host should be allowed; ssh, psql, ICMP ignore the proxy: the user runs them |
| `systemctl`: "Failed to connect to bus" | no system D-Bus | the user runs it; `journalctl` may still read logs |
| `ps` shows almost nothing | own PID namespace | never judge another process from inside; ask the user |
| a server started in one call is unreachable in the next | own network namespace | start, test, stop in one script; `curl --noproxy '*'`, `requests` with `trust_env=False` |
| multiprocessing `PermissionError [Errno 1]` | Unix sockets blocked (`forkserver`) | the `spawn` start method |
| `uv`: os error 30 on `~/.cache/uv` | home cache read-only | `[tool.uv] cache-dir = ".uv-cache"` in `pyproject.toml`, gitignored |
| a tool's plugin or RPC handshake fails (`ansible-playbook` "Local RPC server did not start", `terraform validate`) | Unix sockets blocked | a version without it (ansible-core 2.20), or the user runs it |
| `could not lock config file .git/config` | an empty read-only `.git/config.lock` mounted | branches with `--no-track`, push without `-u`; the user removes the empty lock after the session |
| a script or stub in `/tmp` silently does not run | `/tmp` noexec | keep it in the project |

