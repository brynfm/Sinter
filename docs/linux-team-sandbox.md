# Sinter under a Team plan's Linux sandbox

A Team plan's server-managed policy can sandbox every Bash command Claude Code runs. This page says what that
changes for Sinter and what to run where. Observed on Ubuntu with Claude Code 2.1.299 over VS Code Remote-SSH
(CIDE #9; the fixes it lists are #5, #6, #7).

## Is this machine sandboxed?

Inside a session, `python "<sinter>/skills/sessions/skill/sessions.py" check` (`<sinter>`: the folder holding `sinter.py`; or the installed copy) prints a
`Bash sandboxed` line when it is, naming which `.claude` folders are read-only and the commands that need your own
terminal. It fails when the project's sessions state cannot be written yet, with the one command that fixes it.

A sandboxed command sees `SANDBOX_RUNTIME=1`, plus `CLAUDE_CODE_HOST_HTTP_PROXY_PORT` and
`CLAUDE_CODE_HOST_SOCKS_PROXY_PORT`.

## What the policy sets

- Every Bash command runs in bubblewrap; `dangerouslyDisableSandbox` is turned off, so no command can opt out.
- `strictKnownMarketplaces: []` (an admin can still approve the mods: `sinter.py admin-kit`, INSTALL.md): no plugin marketplace can be added, Sinter's own or the official one. So neither mod
  runs: no guard (no subagent context cap) and no coordinator mod (no board writer, wakes or notices).
- `blockReadsOutsideWorkingDirectories`, and the managed env `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB`.
- Network goes through a filtering proxy. `allowed_domains` is refused, and so is a GitHub API POST: issues are
  posted from your own terminal, not by Claude.

## Files

- Writable from Bash: the session's working folder (Unix ownership still applies: a root-owned project root stays
  read-only), `$TMPDIR`, a few caches, and folders you own inside the project (`<project>/.sinter`).
- Read-only from Bash: every `.claude` folder, the project's and `~/.claude` (`findmnt -T <project>/.claude` shows
  the `ro` mount). That blocks `sinter.py install` and any `sessions.py` command that writes under `.claude`.
- The Write and Edit tools are not sandboxed (permission rules govern them): they can edit a file Bash cannot.
- The writable `.` follows the shell's current folder: a scratch folder outside the repo a command runs in prompts
  for each write, and each yes adds a one-off path to settings that the next install removes. Put the workspace's
  scratch folder in your local list's `settings.permissions.additionalDirectories` (`<sinter>/machine.local.json`
  over `machines/linux-sandbox.json`, INSTALL.md; CIDE #15).

## Tool caches

The home folder is locked or hidden for sandboxed commands, so a tool that keeps its cache in `~/.cache` fails or
prompts. The install points `XDG_CACHE_HOME` (uv, pip, pre-commit, Hugging Face, Playwright) and `npm_config_cache` at one
folder beside your projects: `cache` in INSTALL.md. These go into your user settings, since Claude Code ignores such
variables in a project's.

On a machine already set up: run the install in your own terminal, restart Claude, then have it run `sessions.py check`,
which tries the folder from inside the sandbox. Each tool starts with an empty cache there, so its first run downloads
again. The old caches in `~/.cache` stay until you delete them. Hugging Face's library keeps its login token under the
cache folder by default; the install leaves the token where it was (`HF_TOKEN_PATH`), so commands in the sandbox cannot
read it. If your shell sets `HF_HOME`, put `HF_TOKEN_PATH` with your token's place in your user settings before the install,
which then keeps yours.

The folder is shared by all projects. A command in one project can leave a file there that a command in another, or a
hook or MCP server outside the sandbox, later runs. Your own terminal is not affected: it keeps `~/.cache`. To keep a
project's cache apart, set uv's `cache-dir` in its `pyproject.toml`; to turn the shared folder off, `"cache": false`.

## Processes

- Each command gets its own PID namespace and procfs: the session's own process (`$CLAUDE_PID`) is invisible.
- A fake sandbox (`bwrap --dev-bind / / --unshare-pid --proc /proc`) is not faithful (PID 1 is bwrap there): test
  detection in the real one.

## What Sinter does about it

- Rules: the machine's CLAUDE.md takes `rules/sandbox.md`: how Claude runs commands so the policy prompts less (one
  plain command per call, files through its own tools, prompted interpreters batched into one script, scratch inside
  the project) and what each sandbox block means (CIDE #21). The install adds it when the machine list names
  `sandbox` (`machines/linux-sandbox.json`), a managed settings file turns the sandbox on, or you pass
  `install --sandbox` once: a Team plan's policy lives on the server, so nothing on disk says so. Inside a session,
  `check` fails while it is missing and names that command.

- Session records: a record written outside the sandbox is trusted, not checked against a process (#5). `check`
  says so.
- Sessions state: run `sessions.py setup --state-dir .sinter/session-roles` once from your own terminal. It moves the
  state out of `.claude` and links it back, so every later `sessions.py` command works from inside the sandbox
  (#6). A write that still meets a read-only `.claude` prints one line saying what to run, not a traceback.
- Plugins: the machine list takes the plugins' skills as copies instead (`third_party`, see
  `machines/linux-sandbox.json`), and turns the plugins off.
- Security audits (`third-party/cloudflare`): the skill runs target code only with no external network, which
  this sandbox's filtering proxy does not give, so its leads stay `needs_validation` here.
- Board: with no coordinator mod, run `sessions.py board --publish --loop` as a background command in the
  coordinator's session (#7). Display only: no wakes, notices or side-bar controls.

## Where the Sinter folder goes

Keep `<sinter>` out of any sandboxed session's writable folder once setup is done: no session opened in it or in a parent
of it, such as a workspace at the projects root. The session-start notice runs Sinter's own installed copy
(`<claude>/sinter/notice/`) and reads `<sinter>` only as data, but your next install or `sinter.py` command from your own
terminal runs what is in that folder, outside the sandbox.

## What runs from your own terminal

`check`'s `Bash sandboxed` line lists them (`TERMINAL_ONLY` in `skills/sessions/skill/sessions_base.py`). Each writes
under `.claude` (install, setup and its options, spaces) or is refused by the proxy (posting an issue). A Claude
session gives you the command; you run it in a VS Code terminal on that machine. A problem to report goes in
`"<sinter>/issues/"` (README, "Problems") for you to post.

## For you: checks and fixes only you can make (CIDE #21)

- Mode: the picker at the bottom of the Claude panel. Sessions have opened in Manual although Auto was the default,
  and a window reload reset one to Manual; answering a file-edit prompt with "allow edits" moved one to Accept
  edits. Check it in each window; Auto prompts least. `/status` shows which account the session uses.
- Prompts that keep coming: your own `allow` rules do nothing under the policy; `/permissions` lists its `ask`
  rules, which prompt in every mode. The fix is how Claude writes commands, which `rules/sandbox.md` sets.
- Tools in `~/.local/bin` vanish in a new terminal or tmux: the sandbox can leave an empty `~/.bash_profile` or
  `~/.bash_login`, so a login shell skips `.profile` and `.bashrc`. Once, from your terminal: put
  `[ -f "$HOME/.profile" ] && . "$HOME/.profile"` in `~/.bash_profile`.
- `git push -u` or `git branch -u` says "could not lock config file": the sandbox mounted an empty `.git/config.lock`.
  After the session ends, delete the empty lock from your terminal.
- Memory: each open session takes roughly 300-600 MB and the VS Code server grows over days ("Developer: Reload
  Window" gives it back). Close sessions you are not using; they keep their conversation.
