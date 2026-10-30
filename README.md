# CIDE

Claude Integrated Development Environment: the skills, mods, rules, settings, hooks and agent types a user carries
between machines.

## A new machine

The guided way:

1. Install Git and Claude Code. The setup tells you if Python 3.10 or later is missing, and how to get it.
2. Get CIDE. Either clone it (the owner first adds you as a collaborator on the private repository):
   `git clone <the URL the owner gives you>`, or unpack a zip the owner made with `cide.py pack`. Any folder
   works, a path with a space too. Keep the folder: Claude Code reads the mods from it every time.
3. Open Claude Code in the folder that holds `cide.py`: in a terminal, `cd` into that folder and run `claude`; or
   open the folder in VS Code and open the Claude panel. Unpacking can nest it one level down: a `cide.py pack` zip
   unpacks to `CIDE-2026-10-30-abc1234/CIDE/`, so open the inner `CIDE` folder. GitHub's Download ZIP, unpacked
   with Windows' Extract All, gives `CIDE-main/CIDE-main/`: open the inner one there too.
4. Say "set up CIDE on this machine". The session checks the machine first and changes nothing until you answer.
   It asks one thing at a time: where your projects live, VS Code, the mods, which of the owner's working
   preferences to keep. Then it shows the install plan and runs it on your yes. If your Bash is sandboxed, it gives
   you one command to run in your own terminal instead.

The rest of this section is the same install by hand, kept as reference. `"<cide>"` is the folder holding
`cide.py`, wherever it is; keep the quotes.

1. Install Git, Python 3.10+, Claude Code (VS Code for the side bar). Ubuntu: also tmux (`sudo apt install tmux`),
   so the side bar's `[term]` keeps each session's shell alive between visits. macOS: Git comes with Apple's
   developer tools (`xcode-select --install`); install Python from python.org (the tools' `python3` is 3.9, too old).
2. Clone or unpack CIDE as above. macOS without a GitHub sign-in on that machine: docs/macbook-clone.md. The first
   clone of the private repository opens a GitHub sign-in window.

`python` below is `python3` on Ubuntu and macOS (neither has `python`; Ubuntu gets one from `python-is-python3`).
The machine list's `"python"` is what the hooks run. A machine whose policy sandboxes Bash (a Team plan on Linux):
docs/linux-team-sandbox.md says which steps run from your own terminal. Its CLAUDE.md takes `rules/sandbox.md`. A
policy kept on the server leaves nothing to find, so pass `--sandbox` to `install` once there.

A machine list says what a machine gets: `--machine <name>` takes one of the owner's (`machines/*.json`);
`--machine-file "<file>"` takes your own (default `"<cide>/machine.local.json"`, which the guided setup writes).
`--root "<folder>"` names your projects folder; it must exist, and the install records it.

3. `python "<cide>/cide.py" install --machine <name> --root "<folder>"` (or `--machine-file`). Read the plan.
4. `python "<cide>/cide.py" install --machine <name> --root "<folder>" --apply` (the plan's last line prints it).
   A file edited on this machine blocks it, and the plan lists each one with two ways out: `--discard <id>` takes
   CIDE's, and `adopt <id>` keeps this machine's (only after the first install). With your own list, keep a setting
   of yours by putting your value in the list's `settings`, or leave CIDE's out with `settings_remove`. To keep a
   CIDE skill you edited, leave it out of `skills`. Your own skills, hooks and agents are never touched; after the
   apply, run `keep-local "<path>"` for each. The apply also installs the VS Code extensions the machine needs
   (`vscode_extensions`) and lists the others as `extra`. `--remove-extension <id>` uninstalls one; check first that
   no other project uses it.
5. `claude plugin marketplace add "<cide>/mods"`; `claude plugin install guard@cide-mods`;
   `claude plugin install coordinator@cide-mods`; `claude plugin install <each third-party plugin>` the machine
   enables (`settings/shared.json` `enabledPlugins`). Coordinator with no heavy programs: leave out `--config`.
   Then VS Code's "Developer: Reload Window" (or restart open sessions): `/reload-plugins` can miss a new mod.
   No `claude` command (Claude Code only from the VS Code extension, as on a Mac or a Remote-SSH host): use the
   extension's own, the newest under `~/.vscode/extensions` (a remote host: `~/.vscode-server/extensions`),
   `C=$(ls -dt ~/.vscode*/extensions/anthropic.claude-code-*/resources/native-binary/claude | head -n 1)`, then
   `"$C" plugin ...`; its folder changes with each extension update (`ls -dt`: macOS `sort` may lack `-V`).
   On Windows the binary is
   `%USERPROFILE%\.vscode\extensions\anthropic.claude-code-*\resources\native-binary\claude.exe`; in PowerShell,
   `$C = (Get-ChildItem "$env:USERPROFILE\.vscode\extensions\anthropic.claude-code-*\resources\native-binary\claude.exe" |
   Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName`, then `& $C plugin ...`.
   An account whose managed policy limits marketplaces (`strictKnownMarketplaces`) must allow both, a `directory`
   entry for `"<cide>/mods"` and `anthropics/claude-plugins-official`: else `marketplace add` and the installs
   fail ("No external marketplaces are allowed"), and the mods do not run there though install enables them.
   Such a machine takes the plugins' skills as copies instead: its list names the packs in `third_party` and turns
   the plugins off (`machines/work-ubuntu.json`); only the packs of plugins `shared.json` turns on, the others (off
   by default, such as claude-code-setup) the `toolbox` skill sets up per project. Refresh the copies where the plugins are installed:
   `cide.py copy-plugins`, then commit `third-party/`. `cide.py packs` says whether every copy in `third-party/`
   (plugin copies and the GitHub ones: mattpocock, cloudflare, humanizer) is still its source's current text; install
   reminds when that check is a week old or found one behind. With no coordinator mod the VS Code session board stays
   empty: in the coordinator's session run `sessions.py board --publish --loop` as a background command (the board
   page and its data every two minutes; display only, no wakes, notices or side-bar controls; it ends with the
   session).
   Mods already registered from another folder: install does not move them (the settings path alone changes
   nothing). Note `pluginConfigs` in settings.json first: `claude plugin marketplace remove cide-mods` deletes the
   mods' options. Then add and install as above, put `pluginConfigs` back, and `/reload-plugins` in open sessions.
6. VS Code: step 4 installs CIDE's two parts with the other extensions, the look (CIDE Dark + JetBrains Mono)
   and the side bar; reload each VS Code window. The look sets itself once, the theme and the Claude chat's font
   (`mods/README.md`, "The look"). VS Code on one machine, Claude Code on another (Remote-SSH, any OS either side):
   on the VS Code machine `python "<cide>/mods/vscode-board/install.py" --part look`; on the remote host, steps
   1-5 and 7 there, then `--part board` from a VS Code terminal connected to it. A remote host's machine list says
   `"remote": true` and leaves the look out (`machines/work-ubuntu.json`); install there says where the look goes.
   An install on the remote host alone never shows the look: it is drawn, and its fonts installed, where the window
   is.
7. `python "<cide>/cide.py" status` reads clean: done. `recorded but missing here: settings:...` after step 5:
   that Claude Code rewrote settings.json without a key it does not know (2.1.146 dropped `attribution.sessionUrl`,
   CIDE #18; 2.1.296 keeps it). Run step 4 again; a later `claude plugin` command can do it again, so check status
   after one.

## Every day

- `cide.py status`: how this machine differs from CIDE. A session start says so in one line when it does.
- `cide.py adopt <id>`: keep this machine's edit (copies it into CIDE). `cide.py keep-local <path>`: this machine's
  only.
- Update a clone: `git -C "<cide>" pull`, then `cide.py install` then `--apply`: bring this machine up to CIDE.
  `--apply` refuses while a shipped file has uncommitted changes, since install copies the folder as it is: commit
  it, or pass `--uncommitted` to send it anyway.
- Update from a zip: rename the old CIDE folder away, unpack the new zip at the same path, then `cide.py install`
  then `--apply`. Unpacking over the old folder leaves deleted files behind, and the install would copy them. The
  path matters because the install records it and the mods are read from it.
- An update first backs up everything it replaces, to `<claude>/cide/backup/`. A changed mod needs `/reload-plugins` in each
  open session; a newly installed one, VS Code's "Developer: Reload Window" (or a restart of the session).

## Problems

A CIDE step fails (install, a skill, a mod, a hook), or a session in any project notices work for CIDE: write it up,
one problem each. Where the sessions skill is installed, `sessions.py raise --title "<line>" --text-file <file>` writes
the file below and prints the command that posts it. CIDE's own board shows these files and open issues under Needs
you, and `sessions.py raised` lists them. They are reports: work starts on the owner's word in CIDE's window.

By hand:

- This machine can post (`gh auth status` signed in, Bash not sandboxed): `gh issue create`, in the CIDE folder (it reads the repository from the clone; a zip has none, so a zip takes the next route).
- Otherwise (no GitHub sign-in, or a sandbox that refuses the post): write `"<cide>/issues/<YYYY-MM-DD>-<short
  name>.md"`. The folder is gitignored, so nothing reaches a commit. First line `# <title>`, then: the machine (its
  `--machine` name, OS and version, Claude Code version), what was run, the full error text, what was expected, and
  any workaround in use. Tell the user the file's path. They send the folder to the repository's owner, or post each
  file from a signed-in terminal in a clone of CIDE, `gh issue create --title "<title>" --body-file <file>`, then delete it.
