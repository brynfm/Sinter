---
name: mcp-thin-adapter
kind: piece
realm: any
status: proven
proven_by: data web app
description: Local MCP server as a thin adapter over the project's core: typed access for sessions; what it exposes is the safety boundary.
---

## Pick it when

- A project has data sessions keep asking about; typed access beats parsing command-line output.

## Pros

- Third thin adapter over the same core as command line and GUI (FastMCP, Python MCP SDK 1.27).
- Tools are plain functions: unit-test directly, plus one test through real protocol dispatch.
- Safety boundary = what the server exposes: read, sandboxed compute, one narrow note-writing class. No tool for a dangerous action = cannot be called; stronger than a hook blocking commands.

## Cons

- Dangerous actions need a separate server.
- Client loads the server's config from the workspace root only.

## Lessons

- Config in a subfolder not picked up -> open the project itself as the workspace root (a data web app, by 2026-10).

## Proven by

- A data web app: one user, a few dozen tools; since 2026-06.

## Instead

- Separate agent application on an SDK: rejected; every Claude surface can share one server.
