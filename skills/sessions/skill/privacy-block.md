## Privacy mode

Written by `sessions.py privacy on` (the /sessions skill's script); `privacy off` removes it. This repo's git hooks scan every commit and push for listed names, run-time terms (home path, user, host, global git identity), keys and secret files; the gate `sessions.py privacy scan` checks the tracked tree, new commits and the hooks.

- Never skip or redirect git hooks: no `--no-verify`, no `core.hooksPath` change, no edit of a hook file. A refused commit or push: fix what it names, then try again.
- Names lists: the user's list `<claude config>/sinter/private-names.txt`, the project list `<claude config>/sinter/private-names/<id>.txt` (`id` in `.claude/privacy.json`); `privacy on` shows both paths. The user edits both; Claude never opens, reads, writes, searches or prints them.
- Content read through a connector or MCP tool never goes into tracked files, commit messages, pages or outside messages. Notes from it go in `temp/`; a needed fact is written generically.
- Sharing: `sessions.py privacy share` (a plan; `--apply` on the user's yes), then `sinter.py publish --repo <this repo>` from the Sinter folder into a new shared repo. Never make this repo public, invite collaborators to it, or push it to a remote others read.
