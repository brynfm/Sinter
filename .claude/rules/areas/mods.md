---
paths:
  - "mods/**"
---
# Mods

- Mod first, never mod only: CLAUDE.md, Principles.
- Build: mods/README.md (build section); `mods/build/build.mts` header holds the command per OS. Type-checks,
  updates built.json. Node may be absent: VS Code's Electron runs it.
- Validate: `claude plugin validate`, `claude plugin test .` in the mod's folder.
- sinter-extension or dashboard changed: also `python mods/sinter-extension/install.py --part board`; side bar needs Reload
  Window.
- Mod kit cannot mount AskUserQuestion, nor stack a second `clock.now`/`clock.every` hook.
