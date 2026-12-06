# claude-code-setup: recommends Claude Code automations for a codebase

Anthropic's plugin `claude-code-setup@claude-plugins-official`, Apache-2.0: one skill, `claude-automation-recommender`.
Reads a codebase and recommends the top one or two of each kind: hooks, subagents, skills, plugins, MCP servers.
Read-only: it changes nothing. Sinter keeps a copy for machines without the marketplace, `third-party/claude-code-setup`
(`sinter.py copy-plugins` refreshes it, `sinter.py packs` says when it is behind). Off by default everywhere since
2026-10-29 (the user).

## Use when

The user asks how to set Claude Code up for a codebase Sinter did not start (someone else's repo, a work project), or
which automations an existing project would gain from.

## Not for

A new project: Sinter's `new-project` and `stacks` set it up. Sinter's own setup (machine lists, rules, mods). Building
a hook, skill or mod: `plugin-authoring`, `writing-for-agents`.

## Needs

Nothing beyond Claude Code. The plugin route needs the marketplace; without it, Sinter's copy.

## Cost and trust

- Anthropic's own, read-only. While on: its skill's description in each session of the project.
- Its picks suggest installs and may come from a web search: each is the user's call, and Sinter's rules (agents
  table, usage budget) stand over them.

## Setup

One run, nothing installed: read Sinter's copy, `<sinter>/third-party/claude-code-setup/claude-automation-recommender/SKILL.md`,
and follow it (its `references/` beside it). A sandbox that refuses a read outside the project: the user copies that
folder into the project's `.claude/skills/` from their own terminal, listed in `.git/info/exclude`.

Kept on for a project, a machine that may use the marketplace, from the project root:
`claude plugin install claude-code-setup@claude-plugins-official --scope local`; already installed here, switched
off: `claude plugin enable claude-code-setup@claude-plugins-official --scope local`.

## Check

New session: `claude plugin list` shows it enabled for the project; the skill `claude-automation-recommender` is
listed.

## Update

`claude plugin marketplace update claude-plugins-official`, then `claude plugin update
claude-code-setup@claude-plugins-official`. Sinter's copy: `sinter.py packs`, then `sinter.py copy-plugins` where it says
behind.

## Remove

`claude plugin disable claude-code-setup@claude-plugins-official --scope local` (or `uninstall` where it was installed
with `--scope local`); a copied folder: delete it from `.claude/skills/` and its line in `.git/info/exclude`.
