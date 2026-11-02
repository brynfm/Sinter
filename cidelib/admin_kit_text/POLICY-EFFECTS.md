# What each policy does to CIDE

Release {{release}}. Keys are as Claude Code documents them. "This kit" means the mods installed as your organization's, as the README describes.

## Mods

| Policy | Effect on the mods without this kit | With this kit |
|---|---|---|
| Built-in guard only (machine has managed settings, or Team or Enterprise login) | They run. None of them hooks an event the guard passes over | Same |
| `allowManagedModsOnly` (guard option under `pluginConfigs`) | Refused | Run |
| `allowManagedHooksOnly` | Do not load | Run |
| `strictKnownMarketplaces` | User-added marketplace refused unless listed | Run, once the kit's entry is in the list |
| `disableSideloadFlags` | No effect: CIDE does not use `--plugin-dir` | Same |
| `disableAllHooks` in managed settings | Stopped | Also stopped: it stops your organization's mods too |

If only the built-in guard applies, this kit is not needed.

## The rest of CIDE

These apply whether or not you install the kit.

| Policy | What CIDE loses |
|---|---|
| `allowManagedHooksOnly` | The hooks in the user's own settings stop: the note restored after a compaction or clear, the update notice at session start, the prompt to record what was learned, session clean-up after a clear, and the hook that redirects a question dialog while the user is away. CIDE still runs; the user does these by hand. |
| `strictPluginOnlyCustomization` | Set to `true`, or a list naming `skills`, CIDE's skills stop loading, because they are not from a plugin. That is most of CIDE. A list that leaves out `skills` avoids this. |
| `allowManagedPermissionRulesOnly` | The user's allow rules stop, so more prompts. The deny rules CIDE adds to protect login files stop too, so your policy should hold its own. |
| `allowManagedMcpServersOnly` | Not tested with CIDE. The coordinator registers a `sessions` tool; if it is refused, sessions use the same script through the shell. |
| `strictKnownMarketplaces: []` | The user's other plugins are blocked. Add the kit's entry so that the mods can load. |

If you refuse `coordinator`, the session board stops updating by itself. The user can run `sessions.py board --publish --loop` in a terminal instead. CIDE's VS Code extensions (`cide.claude-board`, `cide.cide-look`) are separate from these policies and follow your VS Code extension rules. Without them the board side bar and the CIDE themes are gone.

## Sandbox

The sandbox runs on macOS, Linux and WSL2. It covers Bash, PowerShell and Monitor commands and the processes they start. On native Windows, commands run unsandboxed. Mods, hooks and MCP servers run outside it wherever it is on.

CIDE asks for no sandbox exception, and needs no `excludedCommands`, `network.allowedDomains` or `filesystem.allowWrite` entry to run.

Three things work differently inside the sandbox, and the user can handle each without a change from you:

- `.claude` folders are read-only to shell commands. The user moves CIDE's session state with `sessions.py setup --state-dir .cide/session-roles`, once, from a normal terminal.
- `cide.py install` writes under `~/.claude`, so the user runs it from a normal terminal.
- `git pull` of the CIDE clone needs its host. The user runs it from a normal terminal as well.

Please leave `~/.claude` out of `filesystem.allowWrite`. A shell command that can write there could change the skills and settings that later sessions load.
