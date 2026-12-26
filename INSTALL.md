# Installing Sinter by hand

Sinter installs into the AI tool you use. Go to its part of this page:

- Claude Code: "Steps", below. The [README](README.md#claude-code) covers the guided install, where a Claude session runs
  these steps for you.
- Google Antigravity: [its section](#google-antigravity).
- OpenAI Codex: [its section](#openai-codex).
- Pi: start it once, then follow "Steps". After them, [its section](#pi) gives Pi chats the rules and skills, and step 9
  adds models.
- Claude chat, Claude Code on the web and Coder workspaces: their own sections, below.

`"<sinter>"` stands for the folder that holds `sinter.py`, wherever you put it; keep the quotes.

The install shows a plan first and writes nothing until you run it again with `--apply`. It backs up each file it
replaces. In Claude Code, `sinter.py rollback` or `sinter.py uninstall` undoes it (README, "Removing Sinter"), and "What
the install writes", after the steps, lists every file, setting, hook, marketplace and plugin it adds.

Terms used on this page:

- Machine list: a JSON file that says what one machine gets (skills, rules, settings, VS Code extensions).
- Kind: one of Sinter's own machine lists in `machines/`, named for a kind of machine ("Machine lists", below).
- Profile: three answers in your machine list about how you work. Some rules take their wording from it.
- Canary: the one machine that installs each Sinter update first. Other machines install only what it installed
  cleanly.
- Autonomous project: a project whose guide (`CLAUDE.md` or `AGENTS.md`) lets its lead and coordinator sessions
  answer design questions for you.

## Steps

These are the steps for Claude Code.

1. Install Git, Python 3 and Claude Code. `sinter.py` refuses a Python older than the minimum in its version check at
   the top of the file, and its message names that version. Add VS Code if you want the side bar.
   - Ubuntu: also install tmux (`sudo apt install tmux`), so the terminals the side bar opens (`term`) keep each
     session's shell alive between visits.
   - macOS: Git comes with Apple's developer tools (`xcode-select --install`). Install Python from python.org; the
     `python3` those tools bring is too old.
   - Windows: on python.org's download page, take "Windows installer (64-bit)" and tick "Add python.exe to PATH" on its
     first screen. The install refuses a Python found only under `AppData\Local\Microsoft\WindowsApps` (the Microsoft
     Store alias, and possibly python.org's newer install manager).
   - Ubuntu and macOS have no `python` command (Ubuntu gets one from `python-is-python3`): type `python3` wherever this
     page says `python`.
2. Clone Sinter into a folder you can keep. The [README](README.md#install) gives the folder rule and default.
3. `python "<sinter>/sinter.py" install --machine <kind> --root "<folder>"` shows the plan and writes nothing. `<kind>`
   names one of Sinter's machine lists, and `<folder>` is your projects folder, which must exist. "Machine lists",
   below, also covers writing your own list and machines whose policy sandboxes Bash. Read the plan. The plan also
   asks whether to contribute back to Sinter (README, "Problems"). Contributing stays off, and the plan asks again,
   until you answer. An AI installing for you asks you; it never answers for you.
4. `python "<sinter>/sinter.py" install --machine <kind> --root "<folder>" --apply` writes it; the plan's `Write it:`
   line prints this command. Add `--contribute yes` or `--contribute no` to answer the question once; change it later
   with `python "<sinter>/sinter.py" install --contribute yes --apply` (or `no`). That runs a full install of your
   Sinter folder as it is now, with the same checks as an update. The apply checks its own work and
   ends with `Check: pass` or `Check: FAIL`. Its "Reload Window" line can wait until after step 5.
5. Add the two marketplaces, then install the mods and plugins:

   ```
   claude plugin marketplace add anthropics/claude-plugins-official
   claude plugin marketplace add "<sinter>/mods"
   claude plugin install guard@sinter-mods
   claude plugin install coordinator@sinter-mods
   claude plugin install <plugin>
   ```

   Run the last line once for each plugin your machine list turns on ("What the install writes", "Marketplaces and
   plugins"). Adding a marketplace that is already there does no harm. Then run VS Code's "Developer: Reload Window",
   or restart open sessions. Claude Code 2.1.339 and later load a new plugin in open sessions by themselves; the
   reload makes sure, since `/reload-plugins` can miss a new mod.
6. VS Code: step 4 installs Sinter's extension, `sinter.sinter` (the side bar and the Sinter themes, with the
   JetBrains Mono font), along with the other extensions. Reload each VS Code window. Sinter's colour theme and chat
   font set themselves once, and only where you had chosen neither; otherwise pick Sinter in Preferences: Color Theme
   (`mods/README.md`, "The look"). Fonts are drawn, and installed, on the machine that shows the window: with VS Code
   and Claude Code on different machines, follow "VS Code on one machine, Claude Code on another", below.
   Claude Code's own extension moves a chat that has been quiet for some days to its archive, also a role that is only
   paused (its setting `claudeCode.archiveInactiveSessions`). Sinter's extension asks once whether to turn that off;
   without Sinter's extension, set it to Never yourself to keep them all in the list.
7. `python "<sinter>/sinter.py" status` reads clean when the install is done. If it shows `recorded but missing here:
   settings:...` after step 5, a Claude Code command rewrote settings.json without one of Sinter's keys: run step 4
   again. A later `claude plugin` command can do the same, so check status after running one.
8. Optional, Linux and macOS: after install, run `sessions.py store setup` in
   your own terminal. It sets up the admin-protected store for privacy rules and destination trust, with one admin
   prompt. `sessions.py check` reports the store's state. On Windows the store helper is not built yet, so
   `store setup` only says so. Marks stay `restricted` meanwhile, and there is nothing to run.
9. Optional: Pi and models. Start a Claude session and ask it to set up Pi. It scans the machine without changing
   anything, shows what it found (local model servers, API keys) and writes a proposal for each choice you make. Run the
   printed commands in your own terminal to apply them. Skipping this leaves the machine on Claude only, and you can ask
   again at any time. Download and memory limits are the values in `local-limits.json`.

### VS Code on one machine, Claude Code on another

This covers Remote-SSH, with any operating system on either side. Install on the remote host first: steps 1 to 5 and
step 7. If step 4 found no `code` command there, run `python "<sinter>/mods/sinter-extension/install.py" --part board`
from a VS Code terminal connected to the host. Then, on the machine running VS Code, run
`python "<sinter>/mods/sinter-extension/install.py"` for the extension and the fonts.

A remote host's machine list says `"remote": true` and leaves the fonts out (`machines/linux.json`), and the install
there says where they go. An install on the remote host alone installs no fonts.

### If step 4 stops or warns

- A file edited on this machine blocks the apply. The plan lists each one with two ways out: `--discard <id>` takes
  Sinter's version, and `adopt <id>` keeps this machine's (only after the first install). To keep a setting of yours,
  put your value in your own list's `settings`, or leave Sinter's out with `settings_remove` ("Machine lists"). To keep
  a Sinter skill you edited, leave it out of `skills`.
- A setting whose value is a list, such as `permissions.deny`, is one item compared whole. If this machine's
  settings.json already holds a different list under that key, the plan marks it edited here.
  `install --apply --discard settings:<key>` replaces the whole list with Sinter's (settings.json is backed up first),
  and `adopt settings:<key>` keeps this machine's list instead of Sinter's. To keep both, put the joined list in your
  own list's `settings`.
- The plan warns when a core piece is left out ("What you can leave out", below). Leave one out only if you accept
  what it loses.
- Install and uninstall leave your own skills as they were (test: `tests/test_uninstall.py`,
  `test_uninstall_after_two_applies_leaves_the_machine_as_it_was`). `status` lists your own skills, hook scripts and
  agents as "here but unknown to Sinter" (test: `tests/test_status.py`, `test_each_list_gets_its_items`). After the
  apply, run `keep-local "<path>"` for each one to mark it as yours.
- The apply also installs the VS Code extensions the machine needs (`vscode_extensions`) and lists the others as
  `extra`. Those are yours and Sinter never removes them. `--remove-extension <id>` is for an old Sinter extension the
  plan names; check first that no other project uses it.
- If you manage editor extensions separately, add `--skip-editor-extensions` to both the plan and the apply.
  It leaves VS Code and code-server extensions alone for that run. Pi's session integration still updates.
  This option cannot remove extensions or mark a build as proven. A later ordinary install checks editors again.
- After `Check: FAIL`, fix what it names and run `install`, then `--apply`, again. To undo the install, run
  `sinter.py rollback` and then add `--apply`. Rollback refuses an item you edited since, and names it.
- On a machine other than the canary, `--apply` refuses a commit the canary has not installed cleanly, and the plan
  says so (UPDATING.md, "Updates are proven on one machine first"). Once the canary has installed it and the soak has
  passed, `good` on the repository you cloned holds it, and `git fetch origin good` lets it through. `--unproven`
  installs it anyway; use it only when you mean to. A clone of the public repository has no `good` branch, so this
  check does not apply to it.
- If the plan names a list Sinter has renamed, or a projects folder that would move, see "A machine with an older
  install".

### If step 5 does not go through

- The coordinator takes `--config` to name heavy programs; while one runs, heavy work waits. With none to name, leave
  out `--config`. `N userConfig options not yet set` after an install means optional settings with nothing to do now;
  set one later with `/plugin configure <plugin>`.
- No `claude` command (Claude Code only from the VS Code extension, as on a Mac or a Remote-SSH host): use the
  extension's own binary, the newest under `~/.vscode/extensions` (on a remote host, `~/.vscode-server/extensions`).
  Its folder changes with each extension update. On macOS and Linux, run
  `C=$(ls -dt ~/.vscode*/extensions/anthropic.claude-code-*/resources/native-binary/claude | head -n 1)`, then
  `"$C" plugin ...` (`ls -dt` because macOS `sort` may lack `-V`).
  On Windows the binary is
  `%USERPROFILE%\.vscode\extensions\anthropic.claude-code-*\resources\native-binary\claude.exe`; in PowerShell, run
  `$C = (Get-ChildItem "$env:USERPROFILE\.vscode\extensions\anthropic.claude-code-*\resources\native-binary\claude.exe" |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName`, then `& $C plugin ...`.
- An account whose managed policy limits marketplaces (`strictKnownMarketplaces`) must allow both: a `directory`
  entry for `"<sinter>/mods"` and `anthropics/claude-plugins-official`. Otherwise `marketplace add` and the installs
  fail ("No external marketplaces are allowed"), and the mods do not run although the install enables them. Such a
  machine takes the plugins' skills as copies instead: its list names the packs in `third_party` and turns the plugins
  off (`machines/linux-sandbox.json`). It gets only the packs of plugins `shared.json` turns on; the `toolbox` skill
  sets up the others (off by default, such as claude-code-setup) per project. Install reminds you when a copy may be
  behind its source (`mods/README.md`, "Updating", says how the copies are refreshed).
- Without the coordinator mod the VS Code session board stays empty. In the coordinator's session, run `sessions.py
  board --publish --loop` as a background command. It keeps writing the board page and its data until the session
  ends. That board is display only: no wakes, notices or side-bar controls.
- Where an organization's policy refuses mods a user installs, an administrator can approve them instead. `python
  sinter.py admin-kit [--out <folder>]` builds a zip to hand over, holding the mods, the managed settings, what each
  mod does and what each policy changes. Check first what the policy sets: `/status`, `/plugin`, and `refused by`
  lines in a debug log. With only the built-in guard, the mods run as they are.

## What the install writes

<!-- generated: sinter.py install-doc; edit sinterlib/install_doc.py -->
Generated from `settings/shared.json`, `settings/levels/`, `machines/*.json`, `hooks/` and `agents/`.

### Files

Into the Claude config folder (`~/.claude`, or the folder `CLAUDE_CONFIG_DIR` names). Each file it replaces is backed up first under `sinter/backup/`.

- `CLAUDE.md`: the rules the machine list names (`rules/<name>.md`), joined. The part you write yourself lives in `sinter/own.md` and is kept. On a contribute yes it also takes `rules/contribute.md`.
- `sinter/rules/`: the full text of the rules that `CLAUDE.md` holds in short form (`rules/on-demand/<name>.md`). Claude reads one when it needs it.
- `skills/<name>/`: the Sinter skills the list names (`skills/<name>/skill/`) and the skills in its third-party packs (`third-party/<pack>/`).
- `hooks/`: `compact-handoff.py`, `knowledge-nudge.py`, `sinter-notice.py`, `worktree-create.py`, `worktree-remove.py`. They run only from the hook entries below.
- `agents/`: `lean-worker.md`.
- `sinter/notice/sinterlib/`: a copy of `sinterlib/` that the startup notice runs.
- `sinter/installed.json`: the record of what Sinter wrote, and your contribute answer. `status`, `rollback` and `uninstall` read it.
- `settings.json`: the keys below, merged into yours. Keys Sinter did not write stay as they are.

A files-only list (`cloud`) writes `CLAUDE.md`, skills, agents and `sinter/installed.json`, and nothing else.

| List | Sinter skills | Third-party packs | Rules | Settings on top of `settings/shared.json` |
|---|---|---|---|---|
| `cloud` | 18 | mattpocock, superpowers, frontend-design, cloudflare, humanizer | 13 | none (files only) |
| `linux-sandbox` | 20 | mattpocock, superpowers, frontend-design, cloudflare, humanizer | 14 | `enabledPlugins`, `permissions.additionalDirectories`, `permissions.deny` |
| `linux` | 19 | mattpocock, superpowers, frontend-design, cloudflare, humanizer | 13 | `enabledPlugins`, `permissions.additionalDirectories`, `permissions.deny`, `hooks.WorktreeCreate`, `hooks.WorktreeRemove` |
| `macos` | 20 | mattpocock, cloudflare, humanizer | 13 | `permissions.deny`, `enabledPlugins`, `hooks.WorktreeCreate`, `hooks.WorktreeRemove` |
| `windows` | 20 | mattpocock, cloudflare, humanizer | 13 | `permissions.deny`, `enabledPlugins`, `hooks.WorktreeCreate`, `hooks.WorktreeRemove` |

### Settings

`{claude}` and `{sinter}` are the Claude config and Sinter folders. The rules use `{pi_state_rule}` for Pi state, `{handoff_rule}` for Pi handoffs, `{high_water_rule}` for OS-backed high-water records and `{claude_rule}` for the Claude config folder. Install uses `~/...` under the home folder and `//...` elsewhere.

| Key | Value | Lists | Why |
|---|---|---|---|
| `env.PYTHON_BASIC_REPL` | `"1"` | all but `cloud` | a `python` started with no script exits at once, instead of printing an error without end when no console is attached |
| `env.SINTER_FABLE_SHARE` | by level (Levels, below) | all but `cloud` | the share of the week's Fable allowance after which Sinter moves work off Fable; put your own value in your list's `settings` `env` |
| `env.CLAUDE_CODE_SUBAGENT_EFFORT` | `"high"` | all but `cloud` | the effort a subagent runs at when its caller names none |
| `attribution` | `{"commit": "", "pr": "", "sessionUrl": false}` | all but `cloud` | no AI credit line or session link in commits and pull requests |
| `permissions.allow` | `["Edit(~/.claude/sinter/handoffs/**)", "Bash(python \"$HOME/.claude/skills/knowledge/knowledge.py\" decide *)", "Bash(python3 \"$HOME/.claude/skills/knowledge/knowledge.py\" decide *)", "PowerShell(python \"$HOME/.claude/skills/knowledge/knowledge.py\" decide *)", "Bash(python ~/.claude/skills/knowledge/knowledge.py decide *)", "Bash(python3 ~/.claude/skills/knowledge/knowledge.py decide *)"]` | all but `cloud` | sessions write their handoff notes and record decision notes (knowledge.py decide) without a prompt |
| `skillOverrides` | off: diagnosing-bugs, tdd, grill-with-docs; name-only: dataviz, update-config, keybindings-help, fewer-permission-prompts, claude-approvals, schedule, loop, run, workflow-authoring, production-change, project-tracker, project-analysis, project-design, project-report, redesign-page, routine | all but `cloud` | off: a skill another installed skill duplicates; name-only: a skill used now and then, listed by name only so its description stays out of every session |
| `modelSettings` | by level (Levels, below) | all but `cloud` | the conversation size at which a session compacts, per model |
| `outputStyle` | `"Concise"` | all but `cloud` | shorter answers, so fewer output tokens |
| `permissions.additionalDirectories` | `["{claude}"]` | `linux-sandbox`, `linux` | sessions may edit the Claude config folder, where handoff notes and Sinter's state live |
| `permissions.deny` | `["Read(~/.claude/.credentials.json)", "Read(~/.claude/history*)", "Read(~/.claude-accounts/*/.credentials*)", "Read(~/.claude-accounts/*/history*)", "Read(~/.claude-accounts/*/.claude.json*)", "Read(~/.claude-accounts/*/backups/**)", "Read(~/.claude-*/.credentials*)", "Read(~/.claude-*/history*)", "Read(~/.claude-*/.claude.json*)", "Read(~/.claude-*/backups/**)", "Read({pi_state_rule}/private/**)", "Read(~/.pi/agent/sessions/**)", "Read({handoff_rule}/**)", "Edit({high_water_rule}/**)"]` | `linux-sandbox`, `linux`, `macos` | protect login files, prompt history (account folders too), Pi sessions, private runs, handoffs and high-water records. Windows also denies reads of other tools' logins and chat records and of high-water records, and edits to privacy metadata and the guard's path list |
| `permissions.deny` | `["Read(~/.claude/.credentials.json)", "Read(~/.claude/history*)", "Read(~/.claude-accounts/*/.credentials*)", "Read(~/.claude-accounts/*/history*)", "Read(~/.claude-accounts/*/.claude.json*)", "Read(~/.claude-accounts/*/backups/**)", "Read(~/.claude-*/.credentials*)", "Read(~/.claude-*/history*)", "Read(~/.claude-*/.claude.json*)", "Read(~/.claude-*/backups/**)", "Read({pi_state_rule}/private/**)", "Read(~/.pi/agent/sessions/**)", "Read({handoff_rule}/**)", "Edit({high_water_rule}/**)", "Read({high_water_rule}/**)", "Edit({claude_rule}/sinter/guard-paths.json)", "Edit(//**/.claude/privacy.json)", "Edit(//**/.sinter-project)", "Edit(**/.claude/privacy.json)", "Edit(**/.sinter-project)", "Edit({claude_rule}/sinter/pi-proposals/**)", "Read(~/.codex/auth.json)", "Read(~/.codex/.credentials*)", "Read(~/.codex/.sandbox-secrets/**)", "Read(~/.pi/agent/auth.json)", "Read(~/.gemini/oauth_creds.json)", "Read(~/.gemini/*-oauth-tokens.json)", "Read(~/.gemini/google_accounts.json)", "Read(~/.gemini/**/antigravity-oauth-token*)", "Read(~/.gemini/antigravity*/plugin_data/**/token.json)", "Read(~/.codex/history.jsonl)", "Read(~/.codex/sessions/**)", "Read(~/.codex/archived_sessions/**)", "Read(~/.codex/*.sqlite*)", "Read(~/.pi/agent/pi-debug.log)", "Read(~/.gemini/tmp/*/chats/**)", "Read(~/.gemini/tmp/*/shell_history)", "Read(~/.gemini/antigravity*/conversations/**)", "Read(~/.gemini/antigravity*/brain/**)", "Read(~/.gemini/antigravity*/conversation_summaries.db*)", "Read(~/.claude.json*)", "Read(~/.claude/backups/**)"]` | `windows` | protect login files, prompt history (account folders too), Pi sessions, private runs, handoffs and high-water records. Windows also denies reads of other tools' logins and chat records and of high-water records, and edits to privacy metadata and the guard's path list |

### Levels

The level is the `tier` in your list's `profile`. It decides how large a conversation grows before Claude Code compacts it, and how much of the week's Fable allowance is used before Sinter moves work off Fable: with a share of 0, Sinter sends nothing to Fable. A list that names no level gets the values of `full`. A files-only list gets neither setting.

| Level | Compacts at (tokens) | Fable share (percent) | Values from |
|---|---|---|---|
| 1 `economy` | 300000 | 0 | `settings/levels/economy.json` |
| 2 `standard` | 350000 | 0 | `settings/levels/standard.json` |
| 3 `full` | 400000 | 50 | `settings/shared.json` |
| 4 `extended` | 500000 | 50 | `settings/levels/extended.json`, `settings/shared.json` |

### Hooks

Each runs a script Sinter installed, with the Python the machine list names.

| Event | When (matcher): what runs | Lists | Why |
|---|---|---|---|
| SessionStart | `compact`, `clear`, `resume`: `hooks/compact-handoff.py`; `startup`: `hooks/sinter-notice.py`, `hooks/compact-handoff.py` | all but `cloud` | after a compaction or `/clear`, feeds the session its handoff note back; at startup and resume, tells it where that note lives; at startup, also one line when this machine differs from Sinter |
| SessionEnd | `clear`: `hooks/compact-handoff.py`, `skills/sessions/sessions.py after-clear` | all but `cloud` | on `/clear`, records the old conversation, so its handoff note and its session file carry over to the next one |
| Stop | always: `hooks/knowledge-nudge.py`, `skills/sessions/sessions.py background --hook` | all but `cloud` | after web research with nothing recorded, the turn end asks for a record (projects with a knowledge rule only); records whether the turn left background work running, so the board does not read the session as idle |
| PreToolUse | `AskUserQuestion`: `skills/sessions/sessions.py remote --hook` | all but `cloud` | while you are away with Remote Control, a question goes to the board instead of a dialog |
| PreModelSwitch | `.*fable.*`: `skills/sessions/sessions.py fable --hook` | all but `cloud` | refuses a switch to Fable past the week's Fable share |
| PermissionRequest | always: `skills/sessions/sessions.py permission --hook` | all but `cloud` | in a project switched to autonomous, refuses a step that would wait on a permission prompt; elsewhere it does nothing |
| WorktreeCreate | always: `hooks/worktree-create.py` | `linux`, `macos`, `windows` | makes agent worktrees with the path spelled as git spells it (a Windows drive-letter case mismatch made Claude Code refuse them) |
| WorktreeRemove | always: `hooks/worktree-remove.py` | `linux`, `macos`, `windows` | removes such a worktree only when nothing in it would be lost |

### Marketplaces and plugins

Marketplaces added: these and no others.

- `claude-plugins-official`: Anthropic's official marketplace, `anthropics/claude-plugins-official`.
- `sinter-mods`: a `directory` marketplace at `{sinter}/mods`.

| Plugin | Default (`settings/shared.json`) | Lists that change it |
|---|---|---|
| `superpowers@claude-plugins-official` | on | `linux-sandbox` off, `linux` off |
| `frontend-design@claude-plugins-official` | on | `linux-sandbox` off, `linux` off |
| `code-simplifier@claude-plugins-official` | on | `linux-sandbox` off, `linux` off |
| `claude-security@claude-plugins-official` | off | none |
| `playwright@claude-plugins-official` | off | none |
| `claude-code-setup@claude-plugins-official` | off | none |
| `guard@sinter-mods` | not set | `linux-sandbox` on, `linux` on, `macos` on, `windows` on |
| `screen-share@sinter-mods` | not set | `linux-sandbox` off, `linux` off, `macos` off, `windows` off |
| `coordinator@sinter-mods` | not set | `linux-sandbox` on, `linux` on, `macos` on, `windows` on |

VS Code extensions: `anthropic.claude-code`, `sinter.sinter`. Others you have are left alone.

### What you can leave out

Core pieces (skills `sessions`, `new-project`, `knowledge`, `testing`, `backup`; mods `guard`, `coordinator`; the extension `sinter.sinter`): keep them. The session team, its checks and the board rest on them. An install that leaves one out warns once and records it.

Guided setup asks about `attribution` and `modelSettings`. Any other setting leaves with `settings_remove` in your own list, and any list item with `<key>_remove` (Machine lists, below).
<!-- end generated -->

## Machine lists

`--machine <kind>` takes one of Sinter's lists in `machines/`:

- `windows`, `macos`
- `linux`, for a remote Linux host
- `linux-sandbox`, for a Linux machine whose policy sandboxes Bash and blocks marketplaces
- `cloud`, for a Claude Code cloud session ("Claude Code cloud sessions", below)

`--machine-file "<file>"` installs from your own file instead (default `"<sinter>/machine.local.json"`, which the
guided setup writes). A file with `"base"` lies over that kind, as below; a file without one is the whole list and
names every key itself. `--root "<folder>"` names your projects folder; it must exist, and the install records it. The list's
`"python"` is the command the hooks run.

On a machine whose policy sandboxes Bash (a Team plan on Linux), docs/linux-team-sandbox.md says which steps to run
from your own terminal. Its CLAUDE.md takes `rules/sandbox.md`. A policy kept on the server leaves nothing on the
machine to detect, so pass `--sandbox` to `install` once there.

A kind list holds no profile and no projects folder; the rules that read the profile keep their generic lines. Put
yours in `<sinter>/machine.local.json` (gitignored) with `"base"` naming the kind, and install with `--machine <kind>`
or `--machine-file` and that file. The file lies over that list: each key it names replaces the list's (a list whole, an object key by key).

- `settings` keeps a value of yours over Sinter's, and `settings_remove` leaves one of Sinter's out. Objects in
  `settings` merge key by key, and a list replaces Sinter's whole list, with one exception: a `permissions.deny` of
  yours adds to the kind's deny entries, so an entry Sinter adds later still reaches you. To drop one of the kind's
  entries, name it in `settings.permissions.deny_remove`.
- `<key>_add` and `<key>_remove` add to or drop from the kind's lists (for example `"skills_remove": ["redesign-page"]`),
  so later additions to the kind still reach you. They work only for lists the kind has, and an item named in both ends
  up removed. A whole `third_party` list of yours still gets the skill copies of the plugins the kind turns off;
  `third_party_remove` leaves one out.
- `install --sandbox` records the sandbox rule in this file. `adopt` writes a key here when the file names it, else
  into the kind list.
- `"canary": true` marks the canary (UPDATING.md, "Updates are proven on one machine first"). Leave it out on every
  other machine.
- `"cache"` names one folder for the caches of uv, pip, npm and similar tools. Where the sandbox rule is installed and
  you named a projects folder, it is `<projects folder>/.cache` without this key; elsewhere Sinter sets none. The install
  makes the folder, points `XDG_CACHE_HOME` and `npm_config_cache` at it in your user settings, and adds it to the paths
  sandboxed commands may write. Your own paths there stay, and so does an `XDG_CACHE_HOME` you set yourself. All projects
  share the folder, so a file one project's command puts there can reach another's: docs/linux-team-sandbox.md says how.
  `false` turns it off; the folder stays until you delete it.
- `"cache_access"`: `"commands"` (the default) opens that folder to sandboxed commands only; `"folder"` opens it to
  Claude's file tools too. Use `"folder"` when commands can write there but not read.
- `"defender_offer": false` hides the install plan's Windows Defender / Dev Drive offer once you have read it.

An example, placeholders in angle brackets:

```json
{
  "base": "windows",
  "root": "<your projects folder>",
  "profile": {"reviews_code": <true or false>, "tier": "<economy, standard, full or extended>", "languages": ["<language>", "<language>"]},
  "vscode_extensions": ["anthropic.claude-code", "sinter.sinter", "<extension id>"],
  "settings": {"permissions": {"additionalDirectories": ["{claude}", "<a scratch folder>"]}}
}
```

With `--machine <kind>` or `--machine-file`, the file lies over the kind its `base` names. A file without `base` is a
whole list: it installs only the skills, rules and settings it names, deny entries included, and takes no `_add` or
`_remove` keys.

The profile describes how you work; a key left out gets the generic line.

- `reviews_code`: whether you read code. With `true`, Claude points you at the diff and the review when a job closes.
  With `false`, Claude proves work by the checks it ran and never asks you to review code. Either way, Claude asks you
  to review each spec and plan after its independent review, unless the project is switched to autonomous mode, or you
  allowed the coordinator there to decide while you are away. Left out, it counts as `false` until you say otherwise.
- `tier`: the usage level. It decides which models and effort Claude's agents get, how often work is reviewed, how
  large a conversation grows, and how much Fable is used. Pick it by your largest Claude plan:
  - `economy`, for Pro: sessions run Sonnet, each job gets one review at its end, and conversations compact earliest.
  - `standard`, for Max (5x) or a Team standard seat: sessions run Opus at medium effort, with one review per job.
  - `full`, for Ultra (Max 20x), a Team premium seat, Enterprise or the API: sessions run Opus at high effort, and each
    usable step and the finished job are reviewed.
  - `extended`, a choice for several large accounts, or on the API when you accept a higher cost: like `full`, with Opus
    for more of the agents' work and the largest conversations.

  The sizes and Fable shares are in `settings/shared.json` and `settings/levels/`; the "Levels" table above shows them.
  `python sinter.py profile --tier <level> --apply` changes the level for every project opened with this Claude config
  folder. Sinter never sets the model or effort of your own sessions: the command prints how to set them yourself.
  Without a `tier`, agents get the `standard` models, and the sizes and Fable share are those of `full`.
- `languages`: the languages Claude may pick for new code. Left out: those the project already uses.

`additionalDirectories` with `{claude}` lets sessions edit the Claude config folder, where handoff notes and Sinter's
state live. Add your own folders after it. The example names no `permissions.deny`: the kind's entries (the
`permissions.deny` row under "What the install writes") stop sessions reading Claude's login files, its history and the
Pi agent's private state, and a `deny` of yours adds to the kind's list.

## Claude chat

Claude chat (claude.ai in a browser, the Claude desktop app's Chat tab) and Claude Code on the web take Sinter as a
pack of its skills. Build the pack: `python sinter.py chat-pack` in a clone writes a `sinter-chat-<date>-<commit>`
folder next to the Sinter folder. Install it as the pack's `HOW-TO.md` says (`chat/HOW-TO.md` in this repository);
that file also lists the skills and what to turn on in chat first. A Claude Code cloud session can also take the skills
by install, as the next section says.

The desktop app's Code tab is Claude Code and takes the full install above. Its board opens in a browser; where the
coordinator mod does not write the board, step 5's `sessions.py board --publish --loop` does. Whether the mod loads in
the Code tab is not yet checked.

## Claude Code cloud sessions

A Claude Code cloud session (claude.ai/code) starts on a fresh Linux machine each time, without Sinter's skills. To
have them there, add Sinter as one of the cloud environment's repositories and put this line in its setup script:

```sh
if [ -d /home/user/sinter ]; then python3 /home/user/sinter/sinter.py install --machine cloud --apply; fi
```

`/home/user/sinter` is where sessions have cloned Sinter so far; run `ls /home/user` in a session to check yours.
Contributing back to Sinter stays off in those sessions; add `--contribute yes` to that line to opt them in.

The `cloud` list installs Sinter's skills, the third-party skills, the agents and CLAUDE.md (the rules) into
`~/.claude`. It leaves out hooks, settings.json, plugins, marketplaces and VS Code extensions, and needs no git,
terminal or answers. The setup script's result is cached, so a Sinter update reaches new sessions once the environment
is rebuilt.

Not yet tried in a real session: Claude Code's documentation says a CLAUDE.md the setup script writes is loaded, but
not whether skills in `~/.claude` are. In a new session, check that `/skills` lists Sinter's skills.

## Google Antigravity

Sinter can install into Google Antigravity (CLI and IDE) as a plugin. The Antigravity desktop app is not needed: `agy`
in a terminal or the VS Code extension is enough. From the Sinter folder, run the command once to see the plan, then
again with `--apply`. Add `--contribute yes` or `--contribute no` to the `--apply` command to answer the plan's question
about contributing back (step 3).

You need Git, Python 3 (the same minimum as step 1) and Antigravity. On Windows, take Python from python.org: the install
refuses the Microsoft Store's, and a Python in a folder with a space in its path. It also stops when your Windows user folder has a space in its name, which isn't supported yet. On macOS, open a new Terminal window after
installing Python, so `python3` finds the new version.

macOS and Linux, in Terminal:

```
cd "<sinter>"
python3 sinter.py install --harness antigravity
python3 sinter.py install --harness antigravity --apply
```

Windows, in PowerShell:

```
cd "<sinter>"
python sinter.py install --harness antigravity
python sinter.py install --harness antigravity --apply
```

The commands below are written with `python3`; on Windows type `python`.

Sinter picks its own list of rules and skills for your system, and an update brings changes to it. To use a list of your
own, copy the one for your system from `harness/antigravity` (`machine-windows.json`, `machine-macos.json` or
`machine-linux.json`), change it, and add `--machine-file "<your list>"`. The install keeps a copy in
`~/.gemini/sinter/machine.json`, so later runs don't need it. After you change your list, run the install with
`--machine-file` again. If you installed earlier with an unchanged copy of one of Sinter's lists, the next install switches
to Sinter's list by itself and says so.

Applying writes the plugin to `~/.gemini/config/plugins/sinter/` and Sinter's record to `~/.gemini/sinter/`. Keep
`--harness antigravity` on every command: on a machine that also has Sinter for Claude Code, a command without it works
on the Claude install.
With only the Antigravity install here, a plan without the flag says so and an apply without it refuses.

To check the install:

```
python3 sinter.py status --harness antigravity
```

`python3 sinter.py doctor --json` has an `antigravity` block.

What works: Sinter's skills; Sinter's rules in `rules/AGENTS.md`, with the full testing rule beside them in
`on-demand/testing.md`; `testing.py`; the guard. On every system the
guard stops a bare `python` and searches of a whole drive or your home folder, such as `find /` on macOS and Linux
or `Get-ChildItem -Recurse C:\` and `dir /s C:\` on Windows. It also stops any command naming Claude's login file,
history or `~/.claude.json`. In a project set up for Sinter it stops git commands that would
take or throw away another chat's work. It has been seen stopping commands in Antigravity's terminal version on Linux
(`agy` 1.6.4); Windows and macOS are not checked yet.

Antigravity can run `git push` like any other command. With Antigravity as your only tool, Sinter does not yet check a
push for passwords and keys, so look at what is in it first.

What is left out: Superpowers, frontend-design and code-simplifier, which Claude Code gets as plugins, and the skills
sessions, new-project, token-audit, design-systems, private-data, redesign-page and routine.

What does not work: mods (side bar, coordinator), the statusline, Claude Code's own hooks, the handover note after a
compaction, a project's `CLAUDE.md` and `.claude/rules` (Antigravity reads `AGENTS.md` and
`.agents/rules`), knowledge rule files, and the project-level installs of the toolbox skill (its `.claude/skills/` steps
are Claude's layout).

The sinter-inbox skill and a few lines of the rules belong to the session team. Where Sinter for Claude Code is installed
too, they are added: after installing that, run the Antigravity install again.

The rules share Antigravity's always-on budget with your other rule files. When they go over it, Antigravity
replaces the largest file with a pointer.

If you set this up in Antigravity by hand before, under either of Sinter's names, move the old plugin folder aside and
remove the `~/.claude/skills` link first. The install refuses to write through a link.

Set `PYTHON_BASIC_REPL=1` in your shell profile as a backstop to the guard: a bare `python` then exits at once instead
of printing an error without end.

Windows has been tried in a rehearsal, not yet with a live Antigravity. PowerShell does not always expand `~`, so the
install writes the skills and rules with your home folder's full path in place of `~/.gemini/`.

`agy plugin validate --strict` runs after `--apply` when `agy` is on PATH. Its result is shown and never blocks the
install.

To see what the guard receives from Antigravity, create the file `~/.gemini/sinter/guard-log`. The guard then records
each call in `~/.gemini/sinter/guard-stdin.jsonl`. That file grows without limit, so delete both files when you are
done.

Uninstall: delete `~/.gemini/config/plugins/sinter` and `~/.gemini/sinter`.

Problems: open an issue on this repository, and leave out private details.

## OpenAI Codex

You need Git, Python, Codex and a clone of Sinter (README, [Codex](README.md#codex)). The install gives Codex a short
set of Sinter's rules, the knowledge, testing, catch-up, sinter-check and sinter-roles skills, a command guard and
Sinter's tool.

The tool lets a chat exchange messages with the project's other chats, keep a list of its own jobs and work on those of a
role it holds. This needs a project that is set up ("Project setup" below) and a chat you let in: the chat joins the
messages and shows a line for you to run in your own terminal, unless your press on an offer started it. Codex starts the
tool outside its sandbox, so it also works in a linked worktree. The plan says what it does
without asking you, and what Codex asks you about first.

- The first install adds the tool, through Codex's own command `codex mcp add`. Later installs and updates never add it:
  they print the command, and you decide.
- No `codex` command on this machine, as with the editor extension alone: the plan prints three lines to put into
  `~/.codex/config.toml` yourself.
- To take it out: `codex mcp remove sinter`. It stays out. To switch it off and keep it, put `enabled = false` under
  `[mcp_servers.sinter]` in `~/.codex/config.toml`.
- `python "<sinter>/sinter.py" status --harness codex` says whether Codex has it.

If Sinter is also installed for Claude Code on this machine, both tools use the same Sinter folder, and their chats
share messages, jobs and roles.

Run every command from the project folder Codex will work in, not from the Sinter folder: the plan checks that
project's `AGENTS.md` files against Codex's size cap for them. In the commands, `<sinter>` is your Sinter folder and
`<project>` the project folder.

Windows, in PowerShell:

```
cd "<project>"
python "<sinter>\sinter.py" install --harness codex
```

macOS and Linux, in Terminal:

```
cd "<project>"
python3 "<sinter>/sinter.py" install --harness codex
```

Sinter picks its own list of rules and skills for your system, and an update brings changes to it. To use a list of your
own, copy `harness/codex/machine-example.json`, change it, and add `--machine-file "<your list>"` the first time. A copy of
the list stays with the install, so later runs don't need it.

Steps:

1. Run the command and read the plan. Near its end it says `Guard: not proven` and `Sandbox: not proven`.
2. Run the same command with `--apply` added.
3. Start `codex` in the project, in a new chat: open ones hold the old text. Codex asks you to trust Sinter's hook: trust it each time it asks. Until you do, the guard does not run.
4. In each Codex surface you use (terminal, VS Code extension, Codex app), ask Codex to run `$sinter-check`. It checks that Sinter's files are all there, tries one command the guard must refuse, tries to write one file outside the project, calls Sinter's tool, and reports what happened. A refusal proves the hook runs, and that Codex honours a hook's refusal. If Codex runs the command instead, the hook is not running on that surface: stop and report it.
5. Run step 1's command again and read the proof lines, two per surface: `Guard on <surface>: proven` with the time, and `Sandbox on <surface>: holds`. `does NOT hold` means a chat wrote outside its workspace: check that surface's sandbox setting. `probe did not run` means run `$sinter-check` there again. A surface you have not checked is not listed. The next `--apply` removes the two probe files.

If the plan says Codex runs without its sandbox, your Codex settings turn the sandbox off and the guard stops accidents only. A command-line flag or the app's full-access mode is not in the settings files; `$sinter-check` shows those.

Set `PYTHON_BASIC_REPL=1` in your shell profile as a backstop: a bare `python` then exits at once instead of waiting.

Each new chat gets a line from Sinter that says whether the guard is on; the chat's model reads it, and Codex may not
show it on your screen. If Codex tells you Sinter's hooks did not run, the guard is not running in that chat: run
`$sinter-check`, and install again if it fails.

If a guard script goes missing or breaks, Codex runs the command without the guard. The
model is then told `Sinter guard OFF` with the reason, so ask it if you want to know; Codex does not
print the warning in `codex exec`, and we have not checked its interactive screen. While the guard's loader,
`codex_guard.py`, still loads, commands naming the login file or history of Claude or Codex are
still refused. After the first command that runs this way, each new chat starts with `Sinter guard OFF since` and the
time, and the install plan shows `Codex guard off`. Install again to fix it.

Applying writes `~/.codex/AGENTS.md`, `~/.codex/hooks.json` (its only hook is Sinter's hook launcher, for PreToolUse,
SessionStart, UserPromptSubmit, Stop and SessionEnd; UserPromptSubmit and SessionEnd do nothing yet, and Stop undoes a
write to the project's Sinter database that was stopped half way), the guard scripts in
`~/.codex/sinter/guard/`, the skills in `~/.agents/skills/`, the testing rule in `~/.agents/sinter/rules/`, Sinter's
record and backups in `~/.codex/sinter/`, and in `~/.agents/sinter/` the launcher `run.py`, which runs Sinter's scripts,
and the record of the files Sinter's tools share.
In a project that is set up for Sinter, a chat you start in the project's top folder has a handoff file: a note to itself
about what comes next. After a compaction, SessionStart gives the chat its own note back, once, as unverified text. A
git submodule has no handoff file.
Where Sinter is not installed for Claude Code, it also writes `~/.sinter/`: the scripts the skills run, and the data
Sinter keeps for you.

The plan's `Main tool:` line says which tool Sinter takes as your main one on this machine. To change it, run
`python "<sinter>/sinter.py" install --main <tool>` with `claude`, `antigravity` or `codex`, then again with `--apply`; a plain
`install`, `status` or `uninstall` then means that tool, and `update` updates every tool Sinter is installed for, your main
tool first, but Claude Code before Codex, which uses its scripts. It does not change what a chat may do.

If you install Sinter for Claude Code later, Sinter's data moves from `~/.sinter/sinter/` to Claude Code's folder, and
Codex works from there too. Your main tool stays the same. The plan shows what moves and what is already there. The
original is kept as `~/.sinter-moved-<date>`; you can delete it once you see that all is well. When an uninstalled Claude
Code left data behind, the Codex install moves that to `~/.sinter/` in the same way.

If you already have a `~/.codex/AGENTS.md`, its text moves to `~/.codex/sinter/own.md` and the new file ends with it;
edit `own.md` and install again to change it. If you have a `~/.codex/AGENTS.override.md`, Codex reads it instead of
`AGENTS.md`, so the plan warns you: move its text into `own.md` and the file aside. Sinter never writes Codex's
`config.toml` or `auth.json` itself; its tool's entry in `config.toml` is written by `codex mcp add`. The install refuses
when you have a `hooks.json` of your own or hooks in `config.toml`: move them aside first. It also refuses when
`config.toml` has a tool called `sinter` that is not Sinter's.

What works: the rules, in one `AGENTS.md`; the skills named above; the guard on shell commands. The guard stops:

- a bare `python`;
- searches of a whole drive or your home folder;
- any command naming Claude's login file or history, or Codex's `auth.json` or history;
- changes to Codex's `hooks.json`, `config.toml`, `AGENTS.md` or Sinter's folder there;
- `claude` run without a model that is surely not Fable (`--model opus`, `sonnet` or `haiku`);
- commands that print the whole environment;
- git commands that would change a shared checkout;
- `git push` in the forms it reads, and Sinter's own commands that push or land work, `sessions.py push` included. One
  passes: `push-main`, for the chat that coordinates the project ("Pushing" below).

Project setup: in your own terminal, in the project's folder, run
`python "$HOME/.codex/sinter/run.py" sessions/sessions.py setup --dry-run`, then the same without `--dry-run`
(`python3` on macOS and Linux). It adds a short text between two marks to the project's `AGENTS.md`, makes
`.claude/session-roles/` for Sinter's own files and keeps that folder out of git. Your own text in `AGENTS.md` stays as it
is. The text holds no name and no path of your machine, so you can commit it. After an update, `setup --refresh` renews
that text. Where Sinter is installed for Claude Code too, the first setup needs `--user "<your name>"` and also writes
Claude Code's rule file. In a project that was set up before Sinter was installed for Codex, run the setup once more: it
adds what Codex needs.

Tests: Codex reads the testing rule from `~/.agents/sinter/rules/testing.md` when it needs it. A run in a Codex chat is
noted in the project's own folder and `testing.py status` shows it apart. It never counts as proof for a push.

Pushing: when a batch is committed, run `python "$HOME/.codex/sinter/run.py" sessions/sessions.py push` in your own
terminal, in the project's folder (`python3` on macOS and Linux; on Windows use PowerShell, since cmd.exe can't read this
line). The same command works for every tool: where Sinter sits in Claude Code's folder it is
`python "$HOME/.claude/skills/sessions/sessions.py" push`. It shows the commits, asks for a four-letter code, runs the
project's tests that this batch still needs and pushes when they pass. The tests run with your own rights. It pushes the
branch you are on, never by force, and `--dry-run` shows the plan without testing or pushing. A chat that tries it is
refused.

A Codex chat that holds a project's coordinator seat can push the `main` branch itself with `push-main`, once Codex has
asked you. Whether Codex asks depends on your Codex settings: with full access it doesn't. In Sinter's own project
`push-main` also moves `good`, the branch other machines install from. While Sinter's guard runs in Codex, the chat can't
push any other branch, delete or overwrite anything on the server, or skip the tests; a test run made in a Codex chat
doesn't count here, so you or a Claude chat do that run. A push that changes protected files, such as Sinter's guard or
your settings, is refused. You push it yourself, or a Claude chat does once it has the seat: tell the Codex chat to hand
it over (`role release coordinator --to claude`).

Where Codex runs without the guard, a plain `git push` that only adds commits to `main` or `good` isn't checked for
protected files, for passed tests or for the time a version waits before it goes to `good`. The scan for secrets still
runs.

Sinter does not need the Codex desktop app: a terminal or the VS Code extension is enough. A message wakes the chat it is
for, usually within a few minutes; when many arrive, some wait up to an hour. Without Sinter for Claude Code on this
machine, one that waits goes out when a chat next sends or reads a message, or when you run `sessions.py msg ring`. A busy
chat reads it after its current answer. A chat whose last answer you stopped reads it after you next write to it. A chat
that is not open reads it, and answers, when you next open it. The VS Code extension closes a chat in the background when
you have not looked at it for a few hours, or when many are open; that counts as not open. Codex may ask you before it
runs the command that reads the message.

Tried on Windows, in the terminal and with the program the VS Code extension runs. Not yet tried in the extension's own
panel, or on macOS.

What does not work: the mods (side bar, heartbeat, screen share, statusline), busy and idle state on the board,
spend caps, Codex workers and agent files, and Codex plugin packaging. `install`, `status`, `uninstall` and `profile`
take `--harness codex`, and `update` updates Codex too; every other command says it does not work for Codex yet.

A Codex chat can coordinate a project; this is not yet checked live with a signed-in Codex. Do step 1 below, then say in
the coordinator's chat: hand the seat to Codex. When no Codex chat has held the seat yet, VS Code asks once whether to
start a new one. Press **Start**: the chat opens in a terminal and takes the seat itself, with no code. Without VS Code, the
coordinator gives you one line to run in your own terminal. When a Codex chat did hold the seat before, that chat is
offered it, and VS Code asks about a new one if it has not taken the seat after two minutes. The old coordinator keeps the
seat until the other chat has it. A new Claude chat gets the seat back in the same way.

After four chats started like this within a day, VS Code stops asking; the line for your own terminal still works. This was
never tried on a Mac. If Sinter cannot tell there that your press started the chat, it refuses it the seat, and the seat
stays where it was. To give the seat to a Codex chat that is open already, do steps 1 to 3 below, then ask the coordinator
to hand the seat to that chat's id.

A Codex coordinator can plan the day, write a plan of jobs that open Claude chats work through by themselves, clear and queue work, give another Codex chat a task, offer you a new chat in Claude
Code, Codex or Pi, which starts only when you press Start, show the board, push `main` ("Pushing" above) and hand the seat
back. An open Claude chat starts by itself on work or a message from it, once that chat is idle. A chat you interrupted
waits until you type in it again. While Codex coordinates, any open Claude chat also opens the new day in an autonomous
project, writes the board page about every ten minutes, raises your desktop notifications, and tells the Codex chat once when
its plan is finished or stuck. A VS Code window with the project open does the same about every two minutes, with no Claude chat
open too. It also applies what you press in the side bar, and opens a closed Claude chat when the plan has a job for it. With
neither open, all of that waits. A Codex coordinator can't push changes to protected files, land other chats' work, publish
or record decisions made for you: those wait for you, or for a Claude chat once it has the seat. When another chat wants to land a change to protected files,
VS Code on Windows asks you; after your yes, tell that chat to land it again.

A Codex chat can also hold any other project role and work on that role's jobs. The project must be set up
("Project setup" above). A chat in a linked worktree cannot take a role over or hand it back itself: move the role with the
command in step 5. Run the commands in your own terminal, in the project's folder (`python3` on macOS and Linux):

1. Make an empty file `private-names.local.txt` in the project's main folder and add its name to `.gitignore`. Put any
   name in it that Codex must not see, one per line: of a job or note that holds one, the chat sees the number alone.
2. Ask the Codex chat to join the project's messages. It shows you a line with a code: run that line, or on Windows
   press **Let in** when VS Code asks. A Codex chat that the coordinator offered and you started usually needs no code
   when VS Code's question said so, or when you ran the line the coordinator gave you; an older Codex, or one without
   Sinter's tool, may still show one. Never tried on a Mac: the chat may show a code there.
3. Look up the chat's id: `python "$HOME/.codex/sinter/run.py" sessions/sessions.py msg members`.
4. Join the chat to the role, once:
   `python "$HOME/.codex/sinter/run.py" sessions/sessions.py role join <role> --harness codex --label "<chat name>" --chat <chat id>`.
   For a role that does not exist yet, add `--new`. It prints the chat's member id for that role.
5. Give the chat the role. A new role, or one that nobody holds:
   `python "$HOME/.codex/sinter/run.py" sessions/sessions.py role claim <role> --takeover --to <member id>`. When another
   chat holds the role, ask that chat to release it to the member id, then tell the Codex chat to take the role over.

The Codex chat hands the role back the same way, and the command in step 5 moves a role at any time, except the
coordinator's seat to a Codex chat. No role but the coordinator's lets a Codex chat push.

The guard is a useful guardrail, not a complete enforcement boundary. It does not protect against:

- hosted tools such as web search, which it never sees;
- `apply_patch` file edits, until a probe shows their shape (Codex's `workspace-write` sandbox is the write fence);
- changes to the project's `.claude/session-roles/` folder, `sessions.db` included, which sits inside Codex's writable workspace: a shell command, script or `apply_patch` edit there can change who holds or belongs to a role. The guard no longer checks that folder; only a sandbox that keeps it read-only stops such a write;
- reading a job or note that Sinter holds back from a Codex chat because of a private name: Sinter's commands do not show the text, but the chat can open `sessions.db`, or a copy of it, and read it there;
- a message sent or a join asked by a shell command in the project's main folder after you refused it in Sinter's tool: the chat is told not to, nothing stops it;
- MCP tool calls;
- commands built at run time (variables, a script's own actions), including `python -c` code that reads the environment;
- programs it does not model, which can still run `git push` or the other commands above: other shells and launchers
  (such as `fish -c`, `tmux` or `watch`), aliases, and git's own helper programs;
- subagent tool calls (not yet known whether the hook sees them);
- project-level hooks in a trusted project's `.codex/config.toml` or `.codex/hooks.json`;
- anything while the hook is untrusted, turned off or failing open (step 4 shows it runs);
- a hook that cannot start, for example because Python is missing: Codex runs the command and says nothing (measured with
  codex-cli 0.178.0). It does the same past the hook's `timeout` in `~/.codex/hooks.json`, so well before that the guard refuses a
  line it has not finished checking and asks for shorter commands. Over 100 KB of text built on purpose can still outlast it;
- sessions in `danger-full-access` or with `--dangerously-bypass-approvals-and-sandbox`, where the agent could edit `hooks.json`;
- a command you approve to run outside the sandbox: not yet probed whether the guard sees it first;
- a forged proof: an agent allowed escalated writes could write `~/.codex/sinter/guard-proven.json` itself.

When the guard refuses a command, the model gets the reason, so it can choose another way or tell you.

Trust: Codex asks you to trust each hook, so an install cannot add a hook or change its command without you seeing it.
The trust covers the command line only, not the scripts it runs: a later guard update applies without a new question.
The install never edits Codex's trust.

To see what the guard receives from Codex, create the file `~/.codex/sinter/guard-log`. The guard then records each
call in `~/.codex/sinter/guard-stdin.jsonl`. That file grows without limit and may hold command text, so delete both
files when you are done.

Uninstall, from the same project folder (plan first, then `--apply`):

```
python "<sinter>\sinter.py" uninstall --harness codex
python "<sinter>\sinter.py" uninstall --harness codex --apply
```

It removes `~/.codex/hooks.json`, the guard folder, `~/.codex/AGENTS.md` (or puts your `own.md` text back as
`AGENTS.md`, edits included), the skill folders it recorded, Sinter's scripts in `~/.sinter/`, and then `~/.codex/sinter/`.
Data Sinter kept for you in `~/.sinter/sinter/` stays, and the plan names it. It refuses, removing nothing, when a
file Sinter wrote has changed or a folder it would remove holds files of yours. It takes
Sinter's tool out of Codex's `config.toml` first, through `codex mcp remove sinter`, and leaves the rest of that file,
`auth.json`, history, sessions and worktrees alone. Where it finds no `codex` command it can start, the plan says so: take
the lines of `[mcp_servers.sinter]` out of `config.toml` by hand first, then uninstall. After uninstalling: a later reinstall of the same hook may
run without a new trust prompt (UNCONFIRMED: depends on what Codex's trust hash covers); remove the trust in Codex if
wanted.

The handoff notes stay in each project, in `.claude/session-roles/handoffs`. Delete them there if you do not want them.

Where Sinter is installed for Claude Code too, you can uninstall either one first. When you uninstall it for Claude Code,
Sinter's data moves to `~/.sinter/` and Codex is installed again to work from there. The original is kept in
`sinter-moved-<date>` in Claude Code's folder. If a move stops half way, nothing is lost: the last lines give the command
that finishes it.

Projects with privacy mode or autonomous mode have git hooks that run Sinter's scripts. They may refuse commits and
pushes after Sinter's folder moves, or after you uninstall Sinter for Codex. The install or uninstall then prints one
command that writes them again: run it in that project's folder.

## Pi

Sinter for Pi needs Sinter for Claude Code on the same machine: Pi's skills and its session extension run the scripts
that install put there. Do "Steps" first, start Pi once, then run the plan, and run it again with `--apply`
(`python3` on macOS and Linux):

```
python "<sinter>/sinter.py" install --harness pi
python "<sinter>/sinter.py" install --harness pi --apply
```

It writes only in Pi's own folder, `~/.pi/agent` or the one `PI_CODING_AGENT_DIR` names:

- `AGENTS.md`: Sinter's short rules. An `AGENTS.md` of yours moves to `sinter/own.md`, and its text stays at the end of
  the new file. Put your later changes in `sinter/own.md` and install again. Pi stops reading a `CLAUDE.md` there: the
  plan says so, and `sinter/own.md` is the place for its text too.
- `skills/`: one short file for each skill, which points at the skill in Claude Code's folder. The list is
  `harness/pi/machine-<system>.json`; for a list of your own, add `--machine-file <path>`.
- `extensions/sinter-session/`: the extension the Claude Code install put there. From now on this install keeps it.
- `sinter/`: the record of what was written, and the backups.

Pi's `settings.json`, login, models and sessions are never touched. Open Pi chats keep the old text until you start a
new one or type `/reload`. `sinter.py update` updates Pi too. `status`, `adopt`, `keep-local`, `profile` and `rollback`
do not work for Pi yet.

To take it out, before Sinter for Claude Code goes, close every running Pi, then run `python "<sinter>/sinter.py" uninstall --harness pi` and again with
`--apply`. Your own `AGENTS.md` text goes back, and the backups stay in `sinter/backup/`. It refuses, removing nothing, when a file Sinter wrote has changed or a
folder it would remove holds files of yours.

## Coder workspaces

Each time a Coder workspace starts, `scripts/coder-start.sh` fetches Sinter at one commit into `~/sinter` and runs
`sinter.py install --machine linux --apply`. Nobody needs to be at a terminal; the output goes to the script's log in
Coder. Neither the script nor the install code calls `sudo` (a search finds none; no test checks it yet), so managed
settings under `/etc/claude-code`, which need root to change, stay under the template's control.

For a template, an administrator copies `scripts/coder-start.sh`, taken at the commit being pinned, into the template
folder and adds:

```hcl
resource "coder_script" "sinter" {
  agent_id           = coder_agent.main.id
  display_name       = "Sinter"
  run_on_start       = true
  start_blocks_login = true
  script             = file("${path.module}/coder-start.sh")
}
```

Put the settings on the agent, so the script and every shell see the same values:

```hcl
resource "coder_agent" "main" {
  # ...
  env = {
    SINTER_URL = "<this repository's git URL>"
    SINTER_REF = "<the full 40-character commit id>"
    # SINTER_ORG_STACKS = "~/<org-stacks folder>"  only for your organisation's own stacks (below)
    # CLAUDE_CONFIG_DIR = "<absolute folder>"  only if the workspaces use one; no ~ (not expanded)
  }
}
```

To add Sinter to your own workspace without changing the template, run this once. After that, run the script yourself
whenever you want Sinter checked or updated.

```sh
git clone <url> ~/sinter && git -C ~/sinter checkout <commit> && SINTER_URL=<url> SINTER_REF=<commit> sh ~/sinter/scripts/coder-start.sh
```

`SINTER_REF` pins a commit, so a new Sinter reaches the workspaces only when that value changes. Take the commit from
this repository's main history, never from a pull request. The pin is your own choice, so the workspace installs it
even when the canary machine has not installed that commit yet.

`SINTER_FOLLOW=main` instead takes, on every start, the newest commit the canary machine installed cleanly and shared
after its soak (the `good` branch), or the newest main when the repository has no `good` branch. Whatever reaches that branch then runs in every
workspace at its next start, with that workspace's access. Following main needs an https or ssh `SINTER_URL`.

Two more settings: `SINTER_DIR`, an absolute path (default `~/sinter`), and `SINTER_MACHINE` (default `linux`).

For a private fork, sign-in comes from the workspace's git credential helper (Coder's external auth). The script
refuses a URL with a password in it, or with a user name on anything other than ssh, and a clone whose git config
holds a credential.

The script stops before installing when its settings are wrong or the checked-out commit is not the pinned one. The
install itself fails, and Coder shows the script as failed, when:

- a file Sinter installed was edited in the workspace (the output names the file and both ways to resolve it)
- the clone holds uncommitted files
- the install's own check after writing fails

If the fetch fails, a pinned workspace installs only the pinned commit, and only when the clone already has it. A
workspace following main installs the copy it already has. On the first start the editor may not be installed yet;
the extensions then arrive on the next start.

To give the workspaces your organisation's own stacks, clone the repository that holds them with a second
`coder_script`, and set `SINTER_ORG_STACKS` on the agent to the clone, written as `~/<folder>` so one value works
everywhere. Set `start_blocks_login = true` on that script too, since a session that starts before the clone finishes
sees only Sinter's stacks. A private repository clones through Coder's external auth, and its URL follows the same
rules as `SINTER_URL`. The admin kit's README.md ("Organisation stacks") has the folder layout and a starter folder.

Claude Code itself comes from the template's claude-code module. Give it a dedicated, empty projects folder as
`workdir`, never the home folder or the Sinter clone. The module marks that folder as trusted, and any repository cloned
under a trusted folder runs its hooks without asking.

```hcl
module "claude-code" {
  source   = "registry.coder.com/coder/claude-code/coder"
  version  = "<module version>"
  agent_id = coder_agent.main.id
  workdir  = "/home/coder/projects"
}
```

Give each project its own folder under `workdir` and start Claude there (`cd ~/projects/<name> && claude`). The
module's button opens `workdir` itself, and setting up a project there would make the whole projects folder one
project.

How Claude signs in is the administrator's choice. An API key helper (Claude Code's `apiKeyHelper` setting) keeps
keys out of Terraform state. Sinter assumes the administrator also owns the workspace pods' network: an enforced
NetworkPolicy, `automountServiceAccountToken: false` (without it, Claude can reach the Kubernetes API with the pod's
token), and the egress rules.

What does not work in a workspace, or has not been tried:

- Sinter's look (its colour theme and font) never installs on a headless host.
- The sandbox stays off unless you ask for it with `sinter.py install --sandbox`.
- Extensions for VS Code Server install only when its `code` command is on PATH, as it is in VS Code's own terminal;
  otherwise the install prints the commands to run there by hand.
- A code-server in `/tmp/code-server` is used only inside a Coder workspace.
- The mods' pane, board and notifications have not been tried in code-server.
- Sinter has not been tried on WSL or Alpine.

## Optional: a second Claude account on one PC

On Windows you can use two Claude accounts on one PC by running a second VS Code window for the second account. Each
account keeps its own login, settings, sessions database, board and coordinator.

1. Print the shortcut line: `python "<sinter>/sinter.py" account-window --name b --print`. `b` becomes the end of both
   folder names (`.claude-b`, `Code-b`); use lowercase letters or digits. The line looks like
   `cmd /c "set CLAUDE_CONFIG_DIR=C:\Users\you\.claude-b&& code --user-data-dir "C:\Users\you\AppData\Roaming\Code-b""`.
2. Make a Windows shortcut with that line as its target. In the shortcut's properties, set **Run** to **Minimized** so
   the Command Prompt window it starts stays out of sight. It starts a separate VS Code with its own settings and
   stored secrets. Extensions are shared, so Claude Code is already there.
3. Install Sinter for that account once. In a Command Prompt, run `set CLAUDE_CONFIG_DIR=%USERPROFILE%\.claude-b`, then
   `python "<sinter>/sinter.py" install --machine <name> --root "<folder>"` to see the plan, and the same command with
   `--apply`. Use the same `--root` as for the first account.
4. Open the shortcut and sign in to Claude Code with the second account. Then open your project in that window with
   **File > Open Folder**.

Claude Code's extension reads `CLAUDE_CONFIG_DIR` only from the environment VS Code started with. The
`claudeCode.environmentVariables` setting reaches the command-line process but not the extension's login, which is why
the second account needs its own VS Code instance.

A terminal opened in the second window has the variable set, so `sessions.py` there reads the second account's
database. Run from a terminal of the first window, it reads the first account's database, even on a project the second
account works on.

## Optional: the coordinator decides while you are away

In a project that is not autonomous, you can let the coordinator answer ordinary questions for you while you are away:
design, plans, the order of work, a chat's question with its options. What only you may decide still waits for you, and
its board shows you what it decided when you are back. In a terminal of your own (PowerShell, or a shell on macOS or
Linux), in the project's main folder, type `python "$HOME/.claude/skills/sessions/sessions.py" mode --while-away yes`
(`python3` on macOS and Linux). The same line with `no` at the end takes it back; from your phone, tell the coordinator.

## Optional: sessions back after a restart

In a project switched to autonomous (its `CLAUDE.md` or `AGENTS.md` has a `## Decisions: autonomous project` section), `sessions.py
restore` reopens the sessions that were running before the PC restarted, with the coordinator last. It reads the list
the coordinator keeps in `.claude/session-roles/live.json`, skips sessions that are already running, and leaves out any
not seen for 24 hours. Run it from your own terminal in the project folder; add `--dry-run` to see what it would open.
In a project that is not autonomous it only prints the list.

To have Windows do it at every logon, run
`python "%USERPROFILE%\.claude\skills\sessions\sessions.py" restore --task on` in the project folder. It prints a
`schtasks` command; run that command in Command Prompt (not PowerShell). `--task off` prints the command that removes
the task. The first time a session opens this way, VS Code asks whether the extension may open the link; allow it.

Sessions come back by themselves after a restart only once you are logged on to Windows. Windows auto-logon makes that
unattended, but anyone at the PC then gets your desktop. Turning it on is your security choice; Sinter never sets it.

## A machine with an older install

Sinter had an earlier name, and an install made under it keeps its state folders and settings under that name. Pull
first, then migrate and install in one sitting, from a terminal, with every Claude window, VS Code and Antigravity
closed.

1. `python "<sinter>/sinter.py" migrate` shows the plan and changes nothing.
2. `python "<sinter>/sinter.py" migrate --apply` takes saved copies first, then moves state and settings to the new
   names. `--stamp <id>` names the migration folder (default: the time now). `--moved-from <folder>` names the old
   checkout folder when the clone moved.
3. `python "<sinter>/sinter.py" install --apply` as usual.

A machine that pulled and did not migrate keeps running the old install.

Close every Claude window, VS Code and Antigravity yourself before `--apply`. Migrate checks for them and stops if one
runs, but on macOS and Linux that check, which reads `ps` (and `lsof` on macOS), has run only against sample output,
never on a real machine.

An old install you already removed with the old uninstall leaves nothing to migrate: the next install starts fresh.
The old `cide` folder in the Claude config folder (handoff notes, `tokens.db`) stays where it was, and nothing reads or
removes it. Copy what you need from it, then delete it by hand.

A link (a junction or symbolic link) inside an old state folder does not stay a link: the new folder gets a copy of its
files, or an empty folder. What the link points to is never changed. Move such a link out before you migrate, and make
it again in the new folder afterwards.

Undo: `migrate --rollback` (the last migration; `--rollback <id>` another). `--rollback --check` lists what it would
lose and changes nothing; `--rollback --accept-loss` skips the typed yes.

Rollback holds until a later install writes outside the saved set, or Claude Code prunes the orphaned `cide-mods`
plugin cache. After that, rollback is refused and the fix goes forward on the new install.

`migrate --end` takes the files as they are now as the end state, with `--check` and `--accept-loss` as for rollback.
The old `cide` folders stay until `migrate --clean`, which removes them once a set number of days have passed since the
end state was taken (`CLEAN_AFTER_DAYS` in `sinterlib/migrate_end.py`) and every install migrate listed has run. After
a clean, rollback is refused. `--rehearse <folder>` runs any of these against a copy.

Old machine list names: a list name Sinter has since renamed installs the list it became, and the plan says so, once
your local list ("Machine lists") holds that machine's projects folder and profile. Until then install refuses, writes
nothing and shows the file to write. It refuses the same way while the projects folder would move, unless `--root`
names the new one.

Step 4 removes the two old extensions `sinter.sinter` replaced, `cide.claude-board` and `cide.cide-look`.

Mods already registered from another folder stay there: install does not move them, since the settings path alone
changes nothing. Note `pluginConfigs` in settings.json first, because `claude plugin marketplace remove sinter-mods`
deletes the mods' options. Then add and install as in step 5, put `pluginConfigs` back, and run `/reload-plugins` in
open sessions.

The board's Set cap now types the `sessions.py pi models budget` command into a terminal named `Sinter: set cap`, and
you press Enter to apply it. Install `sessions.py` first, then reload each VS Code window: until the reload, an older
side bar's Set cap is refused with a note saying to reload.
