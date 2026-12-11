# For the requester

Release {{release}}. Your part: find out what the policy sets, place the folder, then hand `README.md` to whoever manages Claude Code. They need nothing else from you except the `settings/` file for your system.

## 1. What the policy sets

`/status` does not show every key, so also start a session with a debug log:

    claude --debug-file ~/sinter-debug.log
    /status
    /plugin
    /sandbox
    /permissions

Quit, then:

    grep -iE "refused by|allowManaged" ~/sinter-debug.log

Then pick the route. Your admin can also simply tell you which keys are set.

| What you find | What it takes |
|---|---|
| Only the built-in guard: mods load, no `refused by` | Nothing. None of Sinter's mods hooks an event that guard passes over |
| `strictKnownMarketplaces`, nothing below | The folder route works. A single allowlist entry for a source you add yourself also works, and gives the mods no standing as the organization's |
| `refused by ... allowManagedModsOnly`, or `allowManagedHooksOnly` | The folder route only. A mod from Git, GitHub, a URL or npm counts as yours and is refused, whatever the allowlist says |

There is no way to approve by hash. The allowlist matches a source. The nearest thing is a GitHub or Git source pinned to a commit with `ref`, and that counts as yours too.

## 2. The folder

For the mods to count as the organization's, all three must hold:

1. Managed `enabledPlugins` sets each mod to `true`.
2. Managed settings name the marketplace as a directory on the machine, by absolute path. `path` is the folder that directly holds `.claude-plugin/`.
3. The marketplace lists each mod by a relative path. This kit's does.

The documentation also says to make the folder and every folder above it writable only by an administrator, because anyone who can write there can rewrite the mods. It does not say Claude Code checks this. Follow it anyway: under your home directory you could rewrite what the admin approved. The settings use these paths, and another path works if you change `path` to match:

| System | Folder |
|---|---|
| Windows | `C:\Program Files\ClaudeCode\sinter-mods` |
| macOS | `/Library/Application Support/ClaudeCode/sinter-mods` |
| Linux, WSL | `/etc/claude-code/sinter-mods` |

From the unpacked kit, on Linux (a plain `cp marketplace/*` would miss the `.claude-plugin` folder):

    sha256sum -c SHA256SUMS
    sudo mkdir -p /etc/claude-code/sinter-mods
    sudo cp -R marketplace/. /etc/claude-code/sinter-mods/
    sudo chown -R root:root /etc/claude-code/sinter-mods
    sudo chmod -R go-w /etc/claude-code/sinter-mods
    ls -a /etc/claude-code/sinter-mods

The last line must show `.claude-plugin`. On macOS use `shasum -a 256 -c SHA256SUMS` and the macOS folder. On Windows, as administrator:

    Get-Content SHA256SUMS | % { $h,$f = $_ -split '  ',2; if ((Get-FileHash $f).Hash -ne $h.ToUpper()) { "FAIL $f" } }
    Copy-Item -Recurse marketplace\* 'C:\Program Files\ClaudeCode\sinter-mods\'

## 3. Your own copy of the marketplace

Sinter's install registers `sinter-mods` at your clone, the same name the kit uses. The documentation says a managed entry replaces a same-named one, but a marketplace you added by hand may differ. Once the managed settings are in place:

    claude plugin marketplace remove sinter-mods

Start a new session. `/plugin` must show `sinter-mods` at the admin-only folder, because a list of three enabled mods alone proves nothing. Option values you set before (`agentContextCap`, `heavyPrograms`) should keep working from your own settings; that is not yet tried either. If `/plugin` still shows your clone, tell whoever runs Sinter; that case is not yet tried.

## 4. What runs in a plain terminal

The sandbox makes `~/.claude` read-only to shell commands where it is on. Run these outside Claude:

- `python3 sinter.py install --machine <name> --apply`, after a plan without `--apply`
- `python3 mods/sinter-extension/install.py --part board`
- `python3 ~/.claude/skills/sessions/sessions.py setup --state-dir .sinter/session-roles`, once per project. It moves the sessions database, board and page files out of `.claude`; no settings, hooks or code that Claude Code loads move.
- `python3 ~/.claude/skills/sessions/sessions.py updates`, since it needs hosts the sandbox may not allow
- `git pull` of Sinter, if your policy does not exclude it from the sandbox

Inside the sandbox, test runs need `SINTER_TESTS_DIR` set to a folder in the project such as `.sinter/tests`, because their records otherwise go under `~/.claude`.

If `coordinator` is refused, run `sessions.py board --publish --loop` as a background command in the coordinator's session.

## 5. Clearing old allow rules

If your policy uses managed permission rules only, your own allow rules do nothing today, but they take effect if the admin ever lifts that. To clear the ones left from accepting prompts, in a plain terminal:

    python3 sinter.py clear-allow
    python3 sinter.py clear-allow --apply

The first shows what would go and writes nothing. The second saves `settings.json` beside itself as `settings.json.allow-backup-<time>`, then removes every `permissions.allow` entry your machine list does not name. Nothing else in the file changes. To undo it, copy the backup back.

## 6. Hosting Sinter on your own Git server

A Git source helps only on the `strictKnownMarketplaces` row above, through a `hostPattern` or `git` allowlist entry. Under the keys in the last row it still counts as yours, so the folder stays. There it can only be where you fetch the folder from.

If you host a copy, never push your clone: that sends its whole history. Publish a snapshot instead:

    python3 sinter.py pack --out <folder>

Unpack the zip into a separate folder with its own `git init` and a neutral `user.name`, commit, and push. For each update, replace the contents with a newer zip and commit again. `pack` leaves out the owner's docs and the tests and refuses a tracked file holding a private name, so that repository's history holds only releases.

## 7. Working without plugins

A machine that cannot use other marketplaces takes skill copies from `third-party/` through `third_party` in its machine list. You keep the skills of `superpowers`, `frontend-design`, `claude-code-setup` and the others copied there. You lose what a plugin brings beyond skills:

- `claude-security`: no copy. The `security-audit` skill remains, with less reach.
- `code-simplifier`: no copy of its agent. The built-in `/simplify` remains.
- `superpowers`: its start-of-session hook, so its skills are no longer announced to each session.
- `playwright`: off by default anyway; the `toolbox` skill sets it up per project, and that needs the plugin.

The admin's ask then shrinks to the mods' settings.

## 8. Organisation stacks

Only if your organisation wants stacks of its own; `README.md` explains what that is. You get the folder to the machines, and the admin sets `SINTER_ORG_STACKS` in managed `env`.

- Start from `org-stacks-template/`: copy it into a Git repository, replace the two `example-` entries, then run `python3 ~/.claude/skills/stacks/stacks.py check <folder>` (`python` on Windows). It exits 1 and names the file or entry for each problem, and it reports an `example-` entry left in a real folder. Lines starting `warning:`, such as a Sinter stack that links an entry you hide, do not fail it. The same command runs in the repository's CI when the job has a clone of Sinter (`python3 <clone>/skills/stacks/skill/stacks.py check .`).
- Desktop and laptop: clone the repository to a path under each user's home folder and set `SINTER_ORG_STACKS` to `~/<folder>`. That one value works on every system. Pull it as you pull Sinter.
- Coder workspaces: add a `coder_script` that clones the repository, and set `SINTER_ORG_STACKS` in the `coder_agent` `env` (see Coder workspaces in `INSTALL.md`). A private repository clones through Coder's external auth, and the URL follows the same rules as `SINTER_URL`: no password in it, and a user name only on ssh. A session that starts before the clone finishes sees only Sinter's stacks, so let that script block login.
- Claude Code on the web: add the repository as a second repository on the session and set the variable to its folder. This is not yet tried.
- A plain terminal does not see the managed settings `env`, so `stacks.py index` there reports no folder. Check from inside a session, or with `!` in the prompt, which runs the command with the session's environment (not yet tried).
- If you would rather not set `env`, `stacks.py register <folder>` in a plain terminal records the folder for that user. Both paths are refused when they point into `~/.claude` or a Sinter clone.
- Your repository decides what to hide. `hide` is a deny list, so every Sinter update that ships a new entry shows it to your users until you add the name. Run `check` after each update.
