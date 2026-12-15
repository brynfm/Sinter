---
name: setup-sinter
description: Use when the user asks to set up or install Sinter on this machine, or is given Sinter's repository link and asked to install it; never for Sinter development.
---

# setup-sinter: install Sinter on this machine, guided

Session folder holds `sinter.py` -> `<sinter>` = it; else read `elsewhere.md` beside this file first (where Sinter is,
location, sandbox stop). Doctor fields are jq-style: `.claude_dir.record_machine` = that key of `doctor --json`.

Talking to the user: plain words, short; ONE decision per message (4e's preferences: one list), each with a
recommendation and why (from the probe). Every path quoted in commands (`"<sinter>"`, `"<root>"`: a space is likely).

Never: write `settings.json` or anything under `~/.claude` by hand (only `sinter.py` writes there); make, move or
delete a folder without a yes; touch an existing repo. `adopt` on a `local` machine writes a setting into the local
list and refuses a file adopt; before the apply, edit `machine.local.json` instead.

## 0. Python

In this session's Bash (PowerShell where no Bash), in order: `py -3 --version`, `python --version`,
`python3 --version`, then `python3.12`, `python3.13` (macOS: after the python.org install this shell can still find
Apple's 3.9 as `python3`). First one where `<cmd> -c "import sys; print(sys.version_info >= (3, 10))"` prints `True` = `<py>`
(sinterlib needs 3.10+). The Windows Store stub prints nothing; an older Python counts as missing
(say which was found).
- None works: tell the user how (Windows: `winget install Python.Python.3.12`, or python.org with "Add to PATH"
  ticked; Ubuntu: `sudo apt install python3`; macOS: the python.org 3.12 installer), then stop.
- `<py>` runs every command below and is the local list's `"python"` (hooks run `{python} "<script>"`, split on
  spaces, so `py -3` works). Not doctor's `.python.command`: an absolute path, may hold a space.

## 1. Probe

`<py> "<sinter>/sinter.py" doctor --json` (read-only; any machine state) and `echo "${SANDBOX_RUNTIME:-}"` (PowerShell:
`$env:SANDBOX_RUNTIME`).
- Old install (doctor, status or install says so): the user closes every Claude window and in their own
  terminal runs `sinter.py migrate`, `--apply`, then install. Stop.
- `.claude_dir.record_machine` set: say "Sinter is installed here as `<name>`; nothing to set up." Stop. (Update path:
  step 7's update lines.)
- `.git.present` false: Windows `winget install Git.Git`; Ubuntu `sudo apt install git`; macOS
  `xcode-select --install` (its `python3` is 3.9: step 0 still needs python.org). Stop.
- `.claude.present` false: no `claude` binary found for `marketplace add` (this session is Claude Code): copies path,
  or ask where their `claude` is (that path = `<claude>`, then step 3 as usual). Say which; never end the setup here.
- `.sinter.location` not empty: `elsewhere.md`, "Location".
- Sandboxed = `.sandbox` set, or `SANDBOX_RUNTIME` is `1`.
- `<claude>` = `.claude.path` when its `.claude.source` is `vscode-extension` or `local-bin`, else `claude`.

## 2. Report

A few plain lines: git, Claude Code, VS Code (`.code.present`), Python versions; sandboxed or not; a marketplace
policy (`.marketplace_policy` not null); Sinter `.sinter.kind` (clone or zip) at `.sinter.folder`; an existing config folder
(`.claude_dir.path`, `.claude_dir.exists`) with its own items: `.claude_dir.settings_json`, `.claude_dir.plugins`,
`.claude_dir.unrecorded.skills`, `.claude_dir.unrecorded.agents`, `.claude_dir.unrecorded.hooks`.

## 3. Path: plugins or copies

- Sandboxed, or `.marketplace_policy` not null (`[]` = a policy allowing no marketplace): copies path (no
  marketplace can be added; plugin skills come as `third_party` copies). Say so; no question.
- Else ask (the try writes `~/.claude/plugins`): "Try installing Sinter's mods and the official plugins?" Recommend
  yes.
  - Yes: `"<claude>" plugin marketplace add "<sinter>/mods"`. Succeeds: plugins path. Says "No external marketplaces
    are allowed": copies path.
  - No: copies path.

## 4. Decisions

One per message; e and h are one list each. Answers fill the local list (step 5).

a. Template, a kind list: Windows with plugins `windows`; Linux on copies `linux-sandbox`; Linux with plugins
   `linux` (its `remote`: c); macOS `macos`; Windows on copies `windows` with f's copies fields. Read the chosen
   `machines/<name>.json`.
b. Projects folder `<root>`. List doctor's `.folders[].path` with `.folders[].why`, `.folders[].entries` and
   `.folders[].repos.count` (`.folders[].repos.names`; `.folders[].partial` true = survey cut short). Recommend the
   one with most repos; none holds a repo: `<home>/dev`, even when Sinter's parent is listed. Existing folder: used as
   it is, nothing made inside. New folder: made on yes, before the plan (`--root` must exist). Not sandboxed: `mkdir` it
   now. Sandboxed: hand them `mkdir -p "<root>"` as its own command for their terminal; wait until they say it ran.
c. VS Code: "Is VS Code on this machine, or on another (Remote-SSH)?" Another = `"remote": true` (fonts install
   where the window is: INSTALL.md step 6). Extensions: the template's `vscode_extensions` (Sinter's `sinter.sinter`,
   `anthropic.claude-code`); any other id in the template: ask. No VS Code (a terminal, Desktop's Code tab): keep the
   list (installs nothing there); the board opens in a browser (step 7).
d. Mods (plugins path only; copies path: none run, skip), one question: `guard` yes (agent context cap);
   `coordinator` yes (session board, pacing the team; recommend it); `screen-share` when they present. With
   coordinator: ask for heavy programs (pauses heavy work while one runs); none = left out.
e. Preferences: ONE message, the eight below as a list, each with its line. Recommend keeping all: Sinter's checks and
   reviews assume them. End "Reply with the ones to drop, or say keep them all." A dropped rule leaves `rules`.
   - `agents`: which model and effort each agent gets, how review rounds run; rows follow h's tier.
   - `working-with-the-user`: process weighed by risk, usable steps, reviews launched unasked.
   - `writing`: docs Claude reads are terse, for Claude; text for people plain.
   - `languages`: of h's languages, which by where code runs.
   - `budget`: spend usage evenly over the week.
   - `attribution`: no AI credit in commits or PRs. Drop also puts `attribution` in `settings_remove`.
   - `values`: a changeable value lives in one source; docs name it.
   - `compacting`: sessions compact when the conversation reaches a set size (`autoCompactWindow` tokens per
     model: read the value from `settings/shared.json` now, never from memory). Drop also puts `modelSettings` in
     `settings_remove` (Sinter sets only the window there).
   Kept without asking (how Sinter runs): `profile` (h), `heavy-work`,
   `testing`, `python`, `compact-instructions`. Per system: `.sandbox` when sandboxed.
f. Fields the template fixes; name each and its answer in one message:
   - `root`: left out of the file; `--root` is recorded and wins.
   - `python`: `<py>` (step 0).
   - `remote`: c (omit when false).
   - `settings.permissions.additionalDirectories`: `["{claude}"]`. Never a path from another machine. No `deny`:
     the kind's deny lines (login file, command history) come by `base`.
   - `vscode_extensions`: c.
   - `settings.enabledPlugins`: plugins path: d's three mods, `true` or `false`. Copies path: every plugin `false`,
     the three mods and the official ones (`linux-sandbox`'s list, mods turned off too).
   - `third_party`: plugins path: the template's (Linux with plugins: `linux`'s packs, superpowers and frontend-design
     copies included; their plugins stay off); copies path: `linux-sandbox`'s packs.
   - `settings_remove`: Copies path: `extraKnownMarketplaces.sinter-mods` (the only marketplace shared.json sets; no
     marketplace can be added; left in, the plan says to take the copies path already taken), plus e's keys.
   - `skills`: as the template, less `redesign-page`.
g. Working language: "Which language should Claude write to you in?" English = left out. Another: `settings.language`
   = its English name, lowercase (`"french"`), Claude Code's own setting: replies and text for them in it; code,
   commits and Sinter's docs stay English; the humanizer pass skips it.
h. Profile (the profile rule renders from it): ONE message, three questions, into `profile`:
   - "Do you read or review code Claude writes?" -> `"reviews_code"`: true or false.
   - "Which Claude plan: Pro, Max 5x, Max 20x, Team (standard or premium seat), Enterprise or API?" -> `"tier"`:
     `"full"` for Max 20x, Team premium, Enterprise, API; else `"standard"`.
   - "Which programming languages do you know?" -> `"languages"`: a list of names; none -> leave `languages` out.

## 5. Write and plan

Write `<sinter>/machine.local.json` (gitignored; the working folder is writable even when sandboxed):
`base` (the template's kind), `system`, `python`, `remote` if true, `skills`, `third_party`, `vscode_extensions`,
`rules`, `profile` (h), `settings`, `settings_remove` if any. Then run the plan (writes nothing):

`<py> "<sinter>/sinter.py" install --harness claude --machine-file "<sinter>/machine.local.json" --root "<root>"`

Show its `Machine "` line (machine, Sinter folder, projects folder; find it by that prefix, never by position: a sandbox
or policy line may come first) and a count of adds. `extra` VS Code lines = their own extensions, left
alone; never offer `--remove-extension`. Any `remove` or `replace` line on a first install: Stop section.
Plugins path: check the plan's `sinter-mods` marketplace path is `<sinter>/mods`.
A `Contribute back to Sinter?` line: ask it as written, one message; never answer it; their answer ->
`--contribute yes|no` on the apply.

Existing config: an `edited ... (no record)` line = theirs differs from Sinter's: read `existing-config.md` beside this
file, ask per item, re-plan.

Run, once the plan shows no unanswered `edited` line:
- Not sandboxed: on yes, step 5's plan command plus `--apply` and each `--discard <id>`.
- Sandboxed (`~/.claude` is read-only to this Bash): give ONE command for their terminal:
  `<py> "<sinter>/sinter.py" install --harness claude --machine-file "<sinter>/machine.local.json" --root "<root>" --apply --discard <id>`.
  Wait for them to say it ran; ask for its last lines.

## 6. After

- Plugins path: INSTALL.md step 5 with the real `"<sinter>"` and `"<claude>"`: `marketplace add` (done in
  step 3), `"<claude>" plugin marketplace add anthropics/claude-plugins-official` (a fresh Claude Code may lack
  it), `"<claude>" plugin install guard@sinter-mods`, the coordinator (`--config "heavyPrograms=<programs>"` only
  with d's list) and screen-share when chosen, and each official plugin `settings/shared.json` `enabledPlugins` turns
  on. Copies path: skip it all; with no coordinator mod the board needs `sessions.py board --publish --loop` (INSTALL.md
  step 5).
- `N userConfig options not yet set` after a plugin install: optional settings, nothing to do now (`/plugin configure
  <plugin>` later); say so.
- Reload once, after the plugins (not at the apply's reload line): VS Code "Developer: Reload Window" in each window;
  a terminal: a new session (`/reload-plugins` can miss a new mod); Desktop's Code tab: the same, not yet checked.
  Claude Code 2.1.339+ loads new plugins in open sessions itself: the reload only makes sure.
- `<py> "<sinter>/sinter.py" status` until it reads "This machine matches Sinter.". Each `here but unknown to Sinter` path
  (their own skills, hooks, agents) they keep: `<py> "<sinter>/sinter.py" keep-local "<path>"` (sandboxed: their terminal).
  `recorded but missing here: settings:...`: INSTALL.md step 7.
- The user types `/status` in a new session (a session cannot run it) and reads its warnings: a broken agent,
  skill, command or output-style file, or a hook matcher that never matches. One Sinter installed: Stop section. Their
  own: say so, leave it.

## Stop

Plan or apply exits non-zero, prints a `Refusal` line (for example "Nothing was written", a bad list, the record
naming another machine), shows `remove` or `replace` lines on a first install, or prints anything this skill does not
cover: stop. Show the output; say plainly what it means and what to do next. Never guess past one: no retry with
other flags, no hand edit of `~/.claude`. An apply that wrote files and then exits 1 (VS Code's command line `code`
not found): say what was written (the `Written:` line) and what was not (the extension
commands it printed; hand those to the user), then step 6. Anything left unexplained: point at README
"Problems"; write `"<sinter>/issues/<YYYY-MM-DD>-<short name>.md"` only on a contribute yes (step 5's or the
record's); the user reads and posts it, never post.

## 7. End

One paragraph to the user: what was installed (rules kept, mods or copies, skills); projects go in `"<root>"`; update:
- a clone: `git -C "<sinter>" pull`, then `<py> "<sinter>/sinter.py" install --harness claude`, read it, then `--apply`;
- a zip: rename the old folder away, unpack the new zip at the same path (the install records that path), then the
  same two install commands.
Then, each its own line:
- A line from WHY.md, "What the session team costs and buys". Full install. Templates start with the Coordinator.
  Keep existing teams and user choices.
- Board = `<project>/.claude/session-roles/dashboard/index.html` (workspace style: the folder's), written by the
  coordinator (no coordinator mod: `sessions.py board --publish --loop`); VS Code shows it in Sinter's side bar,
  elsewhere open it in a browser, Claude Code on the web has none; never build another.
- "Start your first project now: say "new project" in an empty folder." An existing project: `/sessions` there.
