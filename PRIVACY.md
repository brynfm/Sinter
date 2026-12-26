# Keeping a project private

Privacy mode checks a git repo's commits and pushes so that private names and secrets stay out of them. It is off
unless you turn it on: with it off, Sinter installs no hooks, lists or rules for it, and commits work as they always
have. The new-project skill asks once, right after `git init`, whether a project needs it. In a repo that already
has history, `sessions.py privacy history` first reports what earlier commits hold, changing nothing.

- `sessions.py privacy on` shows a plan, and `--apply` turns it on. It installs git hooks that check every commit and
  push for the names on your lists, your home path, user and machine name, your global git name and email, keys and
  secret files such as `.env`. It also sets a public name for the repo's commits, adds `temp/`, `.env` and similar
  machine-only paths to `.gitignore`, and adds a privacy block to the project's guide.
- The names lists live in your Claude folder, outside the repo: one for you (your own names, family, employer,
  accounts, machine names) and one per project (clients, code names, colleagues). You fill them; Claude never
  writes them. The plan shows where each one is.
- `sessions.py check` prints a `privacy:` line saying whether the hooks are active and the lists are loaded.
  `sessions.py privacy scan` is the project's gate: it checks the tracked files, the new commits and the hooks.
- `sessions.py privacy off` removes the hooks and the block and keeps your lists.
- `sessions.py privacy mark <path>` (a plan first, then `--apply`) marks a file or folder private. It is gitignored,
  Claude's file tools are refused it, and a rule in the project's guide tells Claude never to open it. Without a sandbox, which
  is the default and the only choice on native Windows, a shell command Claude runs can still read it. On Linux and
  macOS, Claude Code's sandbox applies the same refusal to shell commands, but Sinter has not tested that for
  marked files yet, so do not count on it. The private-data skill covers working with such a file.

To share the project, keep this repo private and publish a copy. `sessions.py privacy share` prepares it, then
`python sinter.py publish --repo <project>`, run from the Sinter folder, puts a checked snapshot into a new shared
repo. Invite colleagues to the shared repo. Never make the private repo public or invite anyone to it.

The checks find the names on your lists and common key formats. They cannot recognise every secret, and they run
only where these hooks are installed: a colleague's clone without them commits as before.
