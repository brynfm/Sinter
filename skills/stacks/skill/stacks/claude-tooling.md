---
name: claude-tooling
kind: stack
realm: tools
status: proven
proven_by: Sinter
description: Tools for Claude sessions: stdlib Python CLIs, TypeScript plugins with committed JS, Electron-run tests.
---

## Pick it when

- Skills, hooks, scripts, VS Code extensions or Claude Code plugins for Claude sessions.
- Must install on any machine (home, work PC, server, WSL) with no build tools.

## Not for

- User-facing app -> local-data-web-app or public-web-site.
- Hot path where speed or single binary matters (hook on every tool call): [rust](../pieces/rust.md); no stack yet.

## Pieces

- [python-stdlib-cli](../pieces/python-stdlib-cli.md): scripts and CLIs, standard library only
- [typescript-committed-js](../pieces/typescript-committed-js.md): VS Code extensions, Claude Code plugins
- [electron-node-tests](../pieces/electron-node-tests.md): JS/TS tests without a Node install
- [decision-records](../pieces/decision-records.md): dated design docs

## Roles

These roles build on the project’s core team. Reuse a role that already covers the work. Open a session for an additional role when its first work arrives.

- dev (tried): builds the skills, mods, rules, settings and installer. The coordinator handles Git integration under the project's policy. Opens: at the start.
- project manager (tried): groups open tasks into projects, orders them and maintains the roadmap. The coordinator paces the day. Keep one project manager across stacks. Opens: when tasks outgrow one list.

## Tools

Skills, plugins and mods that suit this kind of app; status as entries, `declined` = considered, not to be proposed (why given). Outside tools: the toolbox skill sets them up, per project, on the user's yes.

- superpowers plugin (proven): design, plans, test-first builds and reviews of Sinter's own skills and mods.
- plugin-authoring skill (proven): mods (panes, hooks, slash commands) for Claude Code.
- writing-for-agents skill (suggested): skills and agent instructions.
- humanizer skill (proven): text people read (README, guides, PR descriptions); never text for Claude.
- claude-code-setup, toolbox (suggested): which Claude Code automations suit a codebase Sinter did not start.

## Proven by

- Sinter: Claude tooling repo, skills + plugins installed on several machines; since 2026-10.

## Gaps

- Rust tools: [rust](../pieces/rust.md) is `tried` in an app; no tool yet.
