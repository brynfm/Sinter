---
name: design-systems
description: "Use when a project should take a shared look (colours, type, spacing tokens, component and tone guidance): list, show, adopt or check drift of a design system, register a private one, or start one from Sinter's. Read the adopted one before styling."
---

# design-systems: one look, shared across projects

`python "$HOME/.claude/skills/design-systems/design_system.py" <command>` (`python3` where `python` is absent).
Exit 0 ok, 1 `check` found drift, 2 refused or usage: stderr names the file or name at fault.

Commands:
- `list`: every system here, `<name> <version> <shipped|registered> <platforms> <ok|missing: path|changed: problem>`.
- `show NAME`: version, platforms, guidance files to read first, font licences.
- `adopt NAME [--platform P ...] [--to DIR | --to P=DIR ...] [--take-over] [--project ROOT] [--apply]`: plan only;
  `--apply` writes. Never overwrites a project file silently: a present, changed one refuses; `--take-over` keeps it as
  `<file>.pre-adopt`. Re-adopt keeps the earlier platforms and folders. Project root: nearest `.git`.
- `check [--project ROOT]`: per adopted file `same`, `edited here`, `missing` (exit 1); the source newer, older or
  missing here only warns.
- `register NAME FOLDER`: add a private system; its folder stays where it is. `forget NAME`: drop it (folder kept).
- `new NAME --to PATH [--from sinter]`: start a private system from a shipped one (version 0.1.0, registered here);
  PATH is a new or empty folder outside Sinter.
- `release NAME`: after editing its build files, raise `version` in `design-system.json`, then release: rehashes
  files and fonts, sets `released`. A file change with the same version, a lower version, or a dropped required token
  refuses; adding or removing a font needs a version bump too. Sinter's own is released by `mods/build/make_themes.py`.

Rules:
- Adopted (`.claude/design-system.json` in the project): `show` it, read its guidance before styling; its tokens win.
- Private systems: machine list only (`<config>/sinter/design-systems.json`); never copied into Sinter, never a template
  for `new`.
- Updates reach a project only by a deliberate re-adopt; `check` says when one is due.
- A project's adopted copies are never hand-edited: change the system (its build files; Sinter's: palette.json), release, re-adopt.
- claude.ai chat: no project folder to adopt into; not shipped there.
