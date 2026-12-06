---
name: typescript-committed-js
kind: piece
realm: tools
status: proven
proven_by: Sinter
description: VS Code extensions and Claude Code plugins in TypeScript, JS output committed so install needs no build.
---

## Pick it when

- Host runs only JavaScript: VS Code extension, Claude Code plugin.

## Pros

- Types catch errors before run.
- Committed JS: installing needs no Node or build tools.

## Cons

- Built JS in the repo: must rebuild + commit with every source change.

## Lessons

None recorded.

## Proven by

- Sinter: extensions and plugins; since 2026-10.

## Instead

- Plain JS: no typecheck.
- Build on install: needs build tools on every machine.
