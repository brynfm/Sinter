# Sinter mods: request for approval

Release {{release}}. Written against Claude Code 2.1.314 and its documentation on 2026-11-02. The steps follow that documentation; the requester has not yet run them under managed settings, so "Check it worked" below is the proof.

Sinter is a set of skills and settings for Claude Code, written and used by the requester. It adds three mods. A mod is a plugin whose code runs inside the Claude Code process, outside any sandbox. Your managed settings may refuse mods a user installs, so this kit asks you to approve them as your organization's own. It only takes effect if you add the settings below.

## What you are asked to set

The requester or your IT places the mods in an admin-only folder on the machine. You set the policy, wherever you already manage it. Claude Code uses only the highest-ranked source that delivers a policy key (admin console, then MDM or registry, then files) and ignores the rest without a warning, so a settings file is ignored on a machine that gets console settings.

| Setting | File in this kit | Why | If you refuse |
|---|---|---|---|
| `extraKnownMarketplaces`, `enabledPlugins` | `settings/<system>/10-sinter-mods.json` | Makes the mods your organization's | Mods may be refused, see below |
| An entry in `strictKnownMarketplaces`, only if you already set that key | `settings/<system>/allowlist-entry.json` | Your allowlist must admit the folder | Mods do not load |
| Permission rules, only if you set `allowManagedPermissionRulesOnly` | `settings/<system>/permissions.json` | See [POLICY-EFFECTS.md](POLICY-EFFECTS.md) | More prompts; two login files lose a Sinter protection |

Do not create `strictKnownMarketplaces` for this: a new allowlist blocks every other marketplace, including the official one. Leave `prependPlugins` unset. That key replaces the built-in guard `cc-plugin-sec-default`, which should stay on.

Sinter asks for no sandbox exception: no excluded command, no domain, no write path. Please keep `~/.claude` out of `filesystem.allowWrite`.

Console settings reach every member of the organization, and they hold one `path`, so they suit one system only. The documentation does not say what a member sees on a machine without the folder. To limit this to some machines, or to serve several systems, set `managedSourcesBehavior` to `merge` in the console and let each machine's managed settings file add the two keys. Merging lets lower sources add policy, so use it only where those files are admin-only.

## What you are approving

| Mod | What it does | If you refuse it |
|---|---|---|
| `guard` | Refuses a few dangerous shell commands; limits how much a helper agent (subagent) can read before it must report | Sinter's own limits stop; your controls are unaffected |
| `coordinator` | Keeps several of the user's Claude sessions in step; desktop notifications; a local status page | The user coordinates sessions by hand; no notifications |
| `screen-share` | Hides personal text on screen while the user shares it. Off until switched on | Nothing else changes |

Each can be approved alone: leave the others out of `enabledPlugins`. [MODS.md](MODS.md) says what each one runs, reads and writes, and `CALLS.txt` lists every engine call in the source.

Please weigh these:

- `guard` and `coordinator` start `sessions.py` from `~/.claude/skills/sessions/`. It is not in this kit, and the user can edit it. Approving these two means Python code the user controls runs when they call it, as the user, outside the sandbox.
- `coordinator` can submit a prompt to the user's own coordinator session without the user typing it, and sends messages between that user's sessions. It deletes that user's old subagent transcripts and can change their conversation retention setting.
- Mods are not sandboxed, and on native Windows Claude Code has no sandbox at all.

The mods' own code makes no network calls, and the coordinator's status page loads nothing from the internet. The page uses the installed JetBrains Mono, else the copy bundled with the roadmap page where it can read it, else a system monospace font. `sessions.py` does make network calls: it reads Sinter's issue list with `gh` when `gh` is installed and signed in, and fetches Anthropic's changelog and model table when someone runs its `updates` command.

The mods are the requester's own code, shipped as TypeScript source with no licence file. `claude plugin validate` may report `LICENSE_MISSING` or `ICON_MISSING`: those concern the public plugin directory and do not stop the mods loading.

## Check it worked

The requester starts a new session on the machine, in a trusted folder (no mod loads before the trust prompt is answered).

- `/status`: "Setting sources" names the source you used.
- `/plugin`: the three mods are listed and enabled, and the `sinter-mods` marketplace points at the admin-only folder.
- `claude --debug-file sinter-debug.log`, then search that log for `refused by`: no line names `guard`, `coordinator` or `screen-share`.

`VALIDATE.txt` holds the output of `claude plugin validate` on these files. The validator cuts long lists short, which is why `CALLS.txt` exists. To repeat it: `claude plugin validate marketplace`.

## Update and remove

To update, replace the folder from a newer kit; sessions pick it up when they restart. The mods and the user's Sinter should come from the same release, so a new kit follows when the requester updates.

To remove, take the keys out of your policy and delete the folder. The mods then fall back to whatever your policy allows a user.

## Documentation

- Organization mods and the guard: https://code.claude.com/docs/en/plugins/mods/admin
- Plugin controls: https://code.claude.com/docs/en/plugins/org
- Managed settings locations and ranking: https://code.claude.com/docs/en/managed-settings
- Sandbox: https://code.claude.com/docs/en/sandboxing
