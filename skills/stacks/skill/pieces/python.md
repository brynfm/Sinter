---
name: python
kind: piece
realm: any
status: proven
proven_by: data web app, trainer web app, CIDE
description: Python: proven language for local apps, data work, tools that run anywhere, editor scripts.
---

## Pick it when

- Data, backend, local GUI (Dash), tests, scripts.
- Tool must run on any machine (server, WSL, work PC): Python is there, Node is not.
- Unreal or Blender scripting: those hosts run only Python.
- Language by host: Languages rule (CIDE `rules/languages.md`).

## Pros

- One language across core, GUI, tests, scripts.
- Rich data/ML libraries.
- Ruff for lint (both apps); a data web app: line 120, lint gate E9 + F only; mypy gradual, strict on listed
  modules only.
- `uv` for environments and installs: suggested, no project yet; maker claims 10-100x pip.

## Cons

- Slow in hot loops; GIL limits CPU threads.
- Environments drift: global interpreter vs venv differ per project.
- No installer packaging proven.

## Lessons

- Windows pip installs CPU-only torch -> install torch separately from the CUDA index (a data web app, by 2026-10).

## Proven by

- A data web app: 3.13 on Windows, global interpreter, no venv, `pip install -r requirements.txt`; CI matrix
  3.10-3.12 Linux + Windows; ~448 test files (2026-10-21).
- A trainer web app: pyproject with a dev extra, a venv (unconfirmed: inferred from its .gitignore); 2026-08.
- CIDE: standard-library tools; since 2026-10.

## Instead

- Browser-only host -> typescript-web, typescript-committed-js. Unreal game code -> unreal-cpp-plugins (C++).
- Speed or single binary -> [rust](rust.md).
