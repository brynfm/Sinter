# setup-sinter: a config folder with items of its own

Read at step 5 when the plan shows an `edited ... (no record)` line: theirs differs from Sinter's. Ask per item, then
re-plan:
- A setting (`settings:<key>`): take Sinter's (`--discard <id>`); or keep theirs by writing their value into the local
  list's `settings`; or leave Sinter's key out with `settings_remove`. A list (such as
  `permissions.additionalDirectories`): offer their entries plus Sinter's, written into the local list's `settings`.
- A file Sinter manages (CLAUDE.md, a Sinter skill they edited): `--discard <id>` (the old file goes to the backup folder
  the apply prints), or drop that skill from the local list's `skills`. CLAUDE.md is written from rules, then
  `<.claude_dir.path>/sinter/own.md` when present (theirs; install never writes it): to keep their text, move it to
  own.md, then `--discard CLAUDE.md`; say the old file's backup is `<.claude_dir.path>/sinter/backup/<time>/CLAUDE.md`.
- Their own items Sinter does not ship (a skill, hook, agent: not in the plan) are never touched; after the apply they
  become `keep-local "<path>"` (step 6).
