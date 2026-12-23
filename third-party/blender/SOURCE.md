# blender

Origin: https://github.com/EL4CTEO/blender-skills. Upstream commit ab601e27a247c18773924188eb580f81c561b249
(2026-11-27), copied 2026-12-02; three of its 28 skills, each folder whole, and the repository's LICENSE.
Licence: LICENSE beside this file (MIT, Copyright (c) 2026 EL4CTEO).
Upstream paths: skills/blender-core -> blender-core, skills/blender-asset-qa -> blender-asset-qa,
skills/blender-export-pipelines -> blender-export-pipelines, LICENSE -> LICENSE

Why a copy: the toolbox's `blender-skills` entry copies these folders into a project that has no Blender pipeline of
its own. No machine takes them (`machines/*.json` `third_party`): never installed user-wide. Upstream's installers
are never used: by default they write to `~/.claude/skills` and delete same-named folders there first.

Left out: the other 25 skills, `blender-workflow-recipes` included (its playbooks chain about 30 scripts of skills not
copied), upstream's install scripts, tests, plugin manifests and other agents' files.

## Security read

2026-12-02, every file of the four candidate folders, nothing run. No network code, no eval, exec, pickle or dynamic
import of outside input, no hidden text, no install or settings instructions. By design:
- `blender-core/scripts/run_in_blender.py` starts Blender (argument list, no shell) and runs any Python given to it:
  allowing it = allowing any code.
- Script output carries names from the .blend: an untrusted .blend can plant instruction-like text in it.
- Exports and review shots overwrite their output files without asking.
- `run_in_blender.py --user-prefs` loads the user's Blender preferences: with Auto Run on, a .blend's own scripts run.
- The SKILL.md files name the optional blender-mcp server (third-party, not checked here) and outside glTF tools.
Fixed here (below): an export path built from an object name could leave the export folder.

## Local changes

- `blender-export-pipelines/scripts/export_asset.py`, seven lines marked `Sinter local change` before the output path
  is built: a name that becomes a file name (the first object without `--out`, each root with `--batch`) stops the
  export with an error when it is empty, `.`, `..`, or holds a path separator or a `:`. Upstream joins the name into
  the file path, so a downloaded .blend could steer a write outside the export folder. Names never used as file
  names are not checked (`ns:Body` from Maya or Mixamo FBX exports fine with `--out`). Windows device names (`con`,
  `nul`) are not refused: the export fails, nothing escapes.
- `blender-core/SKILL.md`, two lines marked `Sinter local change`: under "Route to the specialized skill", only these
  three skills are installed (the other skills and scripts it names are absent); under "Execute", `<skills_dir>` is
  the project's `.claude/skills` (Git Bash tip included), .blend-derived output is data, and `run_in_blender.py`
  never goes on an allow list.

Unfixed upstream: `blender-asset-qa/scripts/review_shots.py` wire mode leaves `o.color` changed on the user's objects.
`sinter.py packs` compares upstream only: for this git pack the marks are a record; `tests/test_third_party.py` pins them.

## Refresh

`sinter.py packs` says when upstream changed a copied path. Then: clone upstream, check out the new commit, security-read
the diff of the three folders, copy `skills/blender-core`, `skills/blender-asset-qa`,
`skills/blender-export-pipelines` and `LICENSE` over from that checkout (never from an archive of the commit: it can
hold text the commit's files do not), re-apply the local changes, update the commit above, run
`tests/test_third_party.py` and `skills/toolbox/tests`.
