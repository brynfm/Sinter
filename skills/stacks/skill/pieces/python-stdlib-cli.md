---
name: python-stdlib-cli
kind: piece
realm: tools
status: proven
proven_by: Sinter
description: CLI tools in Python standard library only, SQLite via sqlite3, pytest: run on any machine.
---

## Pick it when

- Tool must run on any machine: server, WSL, work PC. No installs beyond Python.

## Pros

- No dependencies: nothing to install or pin.
- `sqlite3` built in for state.
- pytest for tests (dev only).

## Cons

- More code than with libraries (no click, no requests).
- Windows text mode writes CRLF.

## Lessons

- Windows text writes turned LF into CRLF -> write binary with LF (Sinter, 2026-10).

## Proven by

- Sinter: every script and CLI of the tooling repo; several machines; since 2026-10.

## Instead

- Node tools: Node not on every machine.
- Rust: only where speed or a single binary matters: [rust](rust.md).
