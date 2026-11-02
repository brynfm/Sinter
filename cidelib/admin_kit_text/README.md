# CIDE mods: request for approval

Release {{release}}. Checked against Claude Code 2.1.314 and its documentation on 2026-11-02.

A user in your organization runs CIDE, a set of skills and settings for Claude Code, and asks you to approve its three mods. A mod is a plugin whose code runs inside the Claude Code process, outside any sandbox. Your managed settings may already refuse mods the user installs. This kit lets you approve them as your organization's own, or decide against it. Nothing here bypasses a policy: it only takes effect if an administrator installs it.

## What you decide

| Mod | What it does | If you refuse it |
|---|---|---|
| `guard` | Refuses a few dangerous shell commands; caps how much context a subagent uses | Those limits are no longer enforced |
| `coordinator` | Keeps several Claude sessions in step; notifications; status page | Sessions are coordinated by hand; no notifications |
| `screen-share` | Hides personal text on screen while the user shares it. Off until switched on | Nothing else changes |

You can approve any of them on its own. Remove the others from `enabledPlugins` in the settings file. [MODS.md](MODS.md) lists what each one runs, reads and writes. [POLICY-EFFECTS.md](POLICY-EFFECTS.md) lists what each policy key does to CIDE.

Three points to weigh:

- `guard` and `coordinator` start `sessions.py` from `~/.claude/skills/sessions/`, which is not in this kit and which the user can edit. Approving these two means Python code the user controls runs when the mods call it. It runs as the user, with the user's rights, outside the sandbox.
- `coordinator` can submit a prompt to the user's own coordinator session without the user typing it. It deletes that user's old subagent transcripts and can change their conversation retention setting.
- Mods are not sandboxed, and on native Windows Claude Code has no sandbox at all.

The mods' own code makes no network calls. Two things around it can. The coordinator's dashboard page loads fonts from Google when opened in a browser. And `sessions.py` reads CIDE's issue list with `gh` when `gh` is installed and signed in, and fetches Anthropic's changelog and model table when someone runs its `updates` command. In a sandbox or behind a proxy these fail without stopping anything else.

## Install

1. Check the files. In this folder, on Linux or macOS: `sha256sum -c SHA256SUMS` (macOS: `shasum -a 256 -c SHA256SUMS`). On Windows, compare `Get-FileHash <file>` with the line in `SHA256SUMS`. Ask the requester for the SHA-256 of the zip, which the build printed.
2. Copy the contents of `marketplace/` to the folder for the system. Only an administrator should be able to write to it or to any folder above it, because anyone who can write there can rewrite the mods.

   | System | Folder |
   |---|---|
   | Windows | `C:\Program Files\ClaudeCode\cide-mods` |
   | macOS | `/Library/Application Support/ClaudeCode/cide-mods` |
   | Linux, WSL | `/etc/claude-code/cide-mods` |

   Another folder works if you change `path` in the settings to match. It must be a local absolute path.
3. Add the settings from `settings/<system>/10-cide-mods.json` to the policy source you already use. Claude Code reads only the highest-ranked source that delivers a policy key (admin console, then MDM or registry, then files) and silently ignores the rest, so a file is ignored on a machine that receives console settings.
   - Files: copy it to `managed-settings.d/` beside `managed-settings.json`.
   - Admin console (Organization settings > Claude Code > Managed settings) or MDM: add the same keys. The console cannot place the folder, so step 2 still applies, and it holds one `path` for all machines.
4. If your policy sets `strictKnownMarketplaces`, add the entry from `settings/<system>/allowlist-entry.json` to it. If it does not, skip this: creating an allowlist would block every other marketplace, including the official one.

Do not set `prependPlugins` for this. The built-in guard `cc-plugin-sec-default` should stay on.

## Check it worked

Start a new session on the machine.

- `/status`: "Setting sources" names the source you used.
- `/plugin`: the three mods are listed and enabled.
- `claude --debug-file cide-debug.log`, then search the log for `refused by`. There should be no line about `guard`, `coordinator` or `screen-share`.

A directory trust prompt comes first in a folder the user has not trusted yet, and no mod loads until it is answered.

`VALIDATE.txt` holds the output of `claude plugin validate` on these files, including every hook and call it found. To repeat it: `claude plugin validate marketplace`. Its `LICENSE_MISSING` and `ICON_MISSING` lines concern submission to the public plugin directory and do not stop the mods loading. Those checks only apply to a public listing, and this kit is not one.

## Update and remove

To update, replace the folder's contents from a newer kit, after the same checks. Sessions pick it up when they restart. The mods and the user's CIDE should come from the same release, so install a new kit when the requester asks.

To remove, take the keys out of your policy and delete the folder. Users then fall back to whatever your policy allows.

## Documentation

- Organization mods and the guard: https://code.claude.com/docs/en/plugins/mods/admin
- Plugin controls: https://code.claude.com/docs/en/plugins/org
- Managed settings locations and ranking: https://code.claude.com/docs/en/managed-settings
- Sandbox: https://code.claude.com/docs/en/sandboxing
