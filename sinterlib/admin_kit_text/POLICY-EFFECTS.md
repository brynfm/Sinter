# What each policy does to Sinter

Release {{release}}. Keys are as Claude Code documents them. "This kit" means the mods installed as your organization's.

## Mods

| Policy | Without this kit | With this kit |
|---|---|---|
| Built-in guard only (machine has managed settings, or Team or Enterprise login) | They run. None of them hooks an event the guard passes over | Same |
| `allowManagedModsOnly` (guard option under `pluginConfigs`) | Refused | Run |
| `allowManagedHooksOnly` | Do not load | Run |
| `strictKnownMarketplaces` | A marketplace the user adds is refused unless listed | Run, once the kit's entry is listed |
| `disableSideloadFlags` | No effect: Sinter does not use `--plugin-dir` | Same |
| `disableAllHooks` in managed settings | Stopped | Also stopped: it stops your organization's mods too |

If only the built-in guard applies, this kit is not needed.

## The rest of Sinter

These apply whether or not you install the kit.

| Policy | What Sinter loses |
|---|---|
| `allowManagedHooksOnly` | The hooks in the user's own settings stop: the note restored after a compaction or clear (compaction shortens a long conversation), the update notice at session start, the prompt to record what was learned, session clean-up after a clear, and the hook that redirects a question dialog while the user is away. The user does these by hand. |
| `allowManagedPermissionRulesOnly` | The allow rules in the user's own settings stop, so the rules the kit lists below have to come from your policy. Prompts increase and Sinter's deny rules stop; the section below has the detail. |
| `strictPluginOnlyCustomization` | Set to `true`, or a list naming `skills`, Sinter's skills stop loading, because they are not from a plugin. That is most of Sinter. Whether to narrow that list is your call. |
| `allowManagedMcpServersOnly` | Not tested with Sinter. The coordinator registers a `sessions` tool; if it is refused, sessions call the same script through the shell. |
| `strictKnownMarketplaces: []` | The user's other plugins are blocked, and the mods too until the kit's entry is listed. Skill copies shipped with Sinter stand in for most plugin skills. |

If you refuse `coordinator`, the session board stops updating by itself, and the user can publish it from a background command. Sinter's VS Code extension (`sinter.sinter`) is separate from these policies and follows your VS Code extension rules; if you keep an allow-list of extensions, name `sinter.sinter` in it (the old `cide.claude-board` and `cide.cide-look` are replaced by it). Without it the board side bar and the Sinter themes are gone.

## Permission rules under `allowManagedPermissionRulesOnly`

`settings/<system>/permissions.json` holds the smallest list. Nothing in it has been tried under this policy yet.

| Rule | Why | If refused |
|---|---|---|
| Allow `mcp__coordinator__sessions` | Sessions record their status and message each other through this tool many times a day. It runs only Sinter's sessions script | A prompt each time |
| Allow `Bash(python3 ~/.claude/skills/testing/testing.py *)` (`python` on Windows) | Sinter's test runner, run after each change | A prompt each time |
| Allow `Bash(python3 ~/.claude/skills/stacks/stacks.py *)` (`python` on Windows) | The stacks script lists and shows Sinter's stacks and, when your organisation has its own stacks folder, those too. It reads that folder and writes nothing except one machine-list file when someone registers a folder. The rule is written in the test runner's form, and it is unverified against what sessions type: `python "$HOME/.claude/skills/stacks/stacks.py" ...` or `python "${CLAUDE_SKILL_DIR}/stacks.py" ...`, which is an absolute path in quotes, with `python3` only as a fallback. The rule reads `python3 ~/...` (`python ~/...` on Windows), so it may match neither, and prompts may continue. The test runner's rule has the same open question | A prompt each time a session chooses a stack |
| Deny the `Read(...)` rules for the login file and prompt history | Sinter's machine list denies reading them; that rule is ignored under this policy | Claude can read those files unless your policy covers them |
| Deny `Read(...)` on Pi's private run folder, at that system's default place | A private Pi run works on private data in that folder, and sessions must not read it. Under this policy Sinter looks for the rule in your managed settings and refuses every private run until it is there | Private Pi runs are refused. A user who moves Pi's state folder (`SINTER_PI_STATE`), or whose local application data folder is redirected (Windows folder redirection or roaming profiles), is not covered by the default rule, so their private runs are refused until your rule names that folder |
| Deny reading Pi sessions and handoffs, and editing high-water records | The managed template uses default folders. Check relocated Claude configuration separately. Windows also denies high-water reads and changes to privacy metadata and the guard's path list. | A managed-only policy can otherwise leave these records exposed |

The three allow rules run code the user can edit, as the README says. If your managed rules do not cover `git add` and `git commit`, each commit prompts as well.

## Sandbox

The sandbox runs on macOS, Linux and WSL2. It covers Bash, PowerShell and Monitor commands and the processes they start. On native Windows, commands run unsandboxed. Mods, hooks and MCP servers run outside it wherever it is on.

Sinter asks you for no exception: no `excludedCommands`, `network.allowedDomains` or `filesystem.allowWrite` entry in your policy. The user's install adds one `filesystem.allowWrite` entry to the user's own settings: a folder for the caches of uv, pip, npm and similar tools, by default `.cache` in the projects folder. All the user's projects share it, so a file one project's command leaves there can be run later by another's, or by a hook or MCP server outside the sandbox. `"cache": false` in the user's machine list turns it off. The user handles the three places it matters, and `REQUESTER.md` has the steps:

- Where `.claude` folders are read-only to shell commands, the user moves Sinter's session state into the project, once. It holds the sessions database, board and page files, and nothing Claude Code loads as settings, hooks or code.
- `sinter.py install` writes under `~/.claude`, so the user runs it from a normal terminal.
- `sessions.py updates` reads two public pages. The user runs it from a normal terminal too.

Please keep `~/.claude` out of `filesystem.allowWrite`. A shell command that can write there could change the skills and settings later sessions load.
