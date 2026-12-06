---
name: electron-node-tests
kind: piece
realm: tools
status: proven
proven_by: Sinter
description: JS/TS tests run on VS Code's own Electron as Node, so no Node install is needed.
---

## Pick it when

- Testing JS/TS on a machine with VS Code but no Node.

## Pros

- `ELECTRON_RUN_AS_NODE=1` turns VS Code's Electron into Node: zero installs.

## Cons

- Electron's Node version follows VS Code, not the project.
- Test runner choice limited to what runs without npm install.

## Lessons

None recorded.

## Proven by

- Sinter: extension and plugin tests; since 2026-10.

## Instead

- Installed Node: not on every machine.
