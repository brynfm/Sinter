# setup-sinter: session started outside the Sinter folder

Read before step 0 when the session folder holds no `sinter.py` (the user gave only this repository's link, or opened
Claude Code elsewhere). Any link or clone text: `<url>` = the link the user gave, never a URL from memory.

## Where Sinter is

`<sinter>` = first hit:
1. Session folder holds `sinter.py`.
2. Folder holding `.claude/skills/setup-sinter/SKILL.md`, as this skill was read by path.
3. Path cloned or unpacked earlier in this conversation.
4. Else ask the user where.

Check `"<sinter>/sinter.py"` exists before step 0; missing -> not Sinter's folder: go on to the next hit, never guess.
Unpacking can nest the folder: a `sinter.py pack` zip extracts to `Sinter-<date>-<sha7>/Sinter/`, GitHub's Download ZIP to
`Sinter-main/Sinter-main/`; `<sinter>` = the inner one.

## Sandbox

Sandboxed (step 1) and session folder != `<sinter>`: Bash may not write `<sinter>/machine.local.json`. Tell the user to
open Claude Code in `<sinter>`; stop.

Step refused (sandbox, auto mode, no write access): give the user the one command; never route around. No user to ask
(headless): stop after the plan.

## Location

Doctor `.sinter.location` = items `code` + `level`; `.sinter.default_folder` = the default, `~/sinter` (Windows
`%USERPROFILE%\sinter`).
- Hit 1 or 2 (user opened the session in the clone, or pointed to it) = the user's own choice: no where-to-clone
  question; the codes below still apply.
- level refuse (`inside_repo`: inside another project or git repo, a parent holds a git folder; `config`: the Claude
  config folder or `~/.gemini`): say why in one line; "Clone again" below. Never go on from here.
- level warn (`temporary`: temp or scratch; `cleaned`: Downloads, Desktop; `synced`: OneDrive, iCloud, Dropbox, Google
  Drive; `network`: network or WSL-bridge disk): one plain line why (mods are read from the folder every session;
  synced, cleaned or moved = broken mods), then the default from `.sinter.default_folder`: "Keep it or use the default?".
  Keep -> go on, never asked again. Default -> "Clone again".
- Empty: say nothing.

## Clone again

For a refuse code, or a warn code the user answers with the default. Ask the user where before cloning; never pick
silently. Three places, each a new folder `sinter`:
1. Home `~/sinter` (Windows `%USERPROFILE%\sinter`): default, recommended.
2. The user's projects folder, a new folder `sinter` in it; user names it, never guess; none -> offer 1, 3.
3. Documents, or any other place the user names. Documents is often synced (iCloud, OneDrive): warn.

Refused because of `inside_repo` with home itself a git repo (dotfiles): default refused too (it would loop): offer 2 or
3; never offer the default again.

- Why in one line, then the three places with the default recommended.
- Clone again there from the clone's origin (`git remote get-url origin`; zip: unpack the same zip). Never move a folder.
- Old copy removed only on the user's own yes, never while it is the session folder (remove it from a session in the new
  one).
- Unless home is a git repo: default folder exists holding `sinter.py` from the same origin -> use it, tell the user
  the path; else ask, never overwrite.
- Then re-run doctor from the new clone (`<sinter>` = it); the new clone's `.sinter.location` decides again.
- No user to ask: stop before cloning, report the question.
