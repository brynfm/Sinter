---
name: claude-tooling
kind: stack
realm: tools
status: proven
proven_by: CIDE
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

## Sessions

A map to propose from; each opens when its first real work arrives. Backup, tests, security: every project (`/sessions suggest`).

- dev (tried): skills, mods, rules, settings, install; pushes and installs. Not test budgets or audits. Opens: at the start.
- project manager (tried): open tasks grouped into projects, their order, the roadmap. Not code, not the day's pacing. Opens: tasks pass what one list holds.

## Proven by

- CIDE: Claude tooling repo, skills + plugins installed on several machines; since 2026-10.

## Gaps

- Rust tools: [rust](../pieces/rust.md) is `tried` in an app; no tool yet.
