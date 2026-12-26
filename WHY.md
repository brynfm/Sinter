# Is it worth installing?

For a person, or an agent asked to judge this repository. The checks in the table name the file that does each one,
so you can read it before installing anything.

Sinter works with several AI tools, and Claude Code has the most of it today. This page's checks and measurements are
from Claude Code unless a line names another tool. [Where it runs](README.md#where-it-runs) lists what each tool gets.

## What code enforces

These act whatever the model decides. The first three exist because of a recorded failure.

| Check | What it does | Why it exists | Where |
| --- | --- | --- | --- |
| Python with no program | Refused | One such tool call wrote 266 GB of error output until the disk was full (2026-09-30) | `mods/guard/hooks/rules.ts` |
| Search over a whole drive or home folder | Refused | Three such searches ran 3 to 4 hours after their agents had ended and made every test on the machine about six times slower (2026-10-30) | `mods/guard/hooks/drivesearch.ts` |
| Helper agent past its context cap | Warned near the cap, then its tool calls are refused | Agents ran to 313k to 335k tokens against a 250k limit that was only written in their instructions | `mods/guard/hooks/cap.ts` |
| Shell command naming Claude's login file, history or `~/.claude.json` | Refused | Each machine denies the Read tool these files; a shell command such as `cat` would still read them | `mods/guard/hooks/claudefiles.ts` |
| Shell command naming the login or chat records of Codex, Pi, Gemini CLI or Antigravity, or searching a folder that holds them | Refused | No Sinter work needs another tool's sign-in or conversations; their settings and other files stay readable | `mods/guard/hooks/toolfiles.ts` |
| Conversation compacted | The handover note the model wrote beforehand is fed back in, to that conversation only | Compaction drops detail the next step needs | `hooks/compact-handoff.py` |
| Install | Shows a plan and changes nothing until `--apply`; backs up what it replaces; ends with `Check: pass` or `Check: FAIL`; `uninstall` puts your own files back | | `sinter.py` |
| Releases | This repository receives only versions that one test machine installed with `Check: pass` first | | `sinterlib/proven.py` |

In Claude Code the first four need the guard mod, which loads as a plugin. A sandboxed session that cannot load plugins
runs without them. Antigravity, Codex and Pi have a guard of their own for the first two and the login-file check, on
shell commands. In Antigravity nobody has checked it live yet, in Codex it runs once you trust its hook, and in
Pi once the session has joined a project's board. The guard reads the command's text: what it cannot read, such as a path held in a variable, passes.
The context cap lets a call through when the cap's own check fails. The handover is only as good as the note the
model wrote.

Sinter's own suite holds more than 8,000 automated tests (counted 2026-12-09), in `tests/`, `skills/*/tests/` and
`mods/*/tests/`.

## What is advice

The rules in `rules/` are instructions the model is asked to follow. Nothing refuses a breach unless the table above
lists it. Some describe a way of working that you may not share. Setup lists eight and asks which to drop: which model
and effort each agent gets, how much process work gets by its risk, writing style, programming language choice, usage
pacing, AI credit in commits, where changeable values live, and when conversations compact. The rest are kept:
testing, heavy work, Python use and your profile.

The test runner (`skills/testing/skill/testing.py`) sits between the two. Given a path map the project keeps in
`.claude/tests.json`, it runs only the tests a change can affect, runs the whole suite when asked with `--full`, and
reuses a pass on unchanged code. The rules ask the model to use it and to keep the whole suite for milestones;
nothing forces a session to call it.

## What install changes

For Claude Code, install writes into your Claude config folder: a global `CLAUDE.md` built from the rules, the skills, the hooks, an
agent definition and settings values. It adds Sinter's plugins, where VS Code is present its extensions, and where
the Pi coding agent is present its session extension. A Windows logon task that reopens sessions exists only if you
ask for it. The plan lists every file and setting before anything changes, and your own `CLAUDE.md` and replaced
settings are backed up. `uninstall` puts those back and lists what is left for you to remove: the plugins,
marketplaces, VS Code extensions and the logon task.

For Antigravity, install writes one plugin folder and Sinter's record under `~/.gemini`. For Codex it writes an
`AGENTS.md`, a hook file, the guard, a few skills and, where Claude Code has no Sinter, the scripts they run;
[INSTALL.md](INSTALL.md#openai-codex) lists them.

Every install needs Git and Python 3 (the minimum version is the check at the top of `sinter.py`), and the tool it
installs into. Pi's part comes with the Claude Code install for now. The licence is Apache 2.0.

## What it costs

Preliminary measurements, taken on the author's machine. Their methods are not in this repository yet.

- Always-loaded instructions: about 9,000 tokens in a fresh session of about 63,000, of which Claude Code's own
  tool definitions are about 35,000 (7 days of sessions to 2026-12-09, every optional rule kept, 15 fresh sessions).
- Helper agents: each starts with the same rules, about 8,000 tokens of its 26,000 (same window).
- Reviews: independent reviews of specs, plans and finished work took about 30% of helper-agent use, about 17% of
  all use (7 days to 2026-12-08, six projects). The rules scale them with risk; you can run fewer.
- Coordinator sessions: about 8% of all use (same window).

No controlled comparison with the same tool without Sinter has been run yet. `benchmark/` (in a clone, not a zip) holds a kit
that runs the same tasks with and without Sinter; it has no results so far.

## What the session team costs and buys

Sinter runs a project as a team of Claude sessions with a coordinator pacing them. A new project starts with two: the
coordinator, and one building session that carries each result from start to finish. It does not promise lower token use: each session carries its own instructions, so total use can be higher than one long chat.

Each role can keep its own working context. The Coordinator brings in a specialist when there's a job for it.
A new project plans Security and Backup on day one. Tests joins for the first checkable result, and a Project
Manager can help when the scope grows. Jobs, decisions and handovers survive restarts and changes of chat.

Preliminary measurements suggest it holds up at size: in the 28 days to 2026-12-07 another project's 20 working
sessions finished 789 recorded jobs, and Sinter's own 5 finished 248. That is throughput with nothing to compare it
against, and it says nothing about quality. You can decline any session at setup.
Existing projects keep their team when you install an update.

## What works in a single chat

In Claude Code, the guard, the handover across compaction, the test runner, the knowledge skill and the install's plan,
backup and uninstall need no coordinator and no second session. The board, the coordinator and work passing between
sessions need the team.

## Limits

- Plugins do not load in a sandboxed session or in Claude Code on the web, so the guard is missing there, and the
  web has no session team at all ([Where it runs](README.md#where-it-runs) in the README).
- The session team and its board need Claude Code today. Codex, Pi and Antigravity chats can join
  a team there; for Antigravity that is not yet checked live.
- The session team needs you to open each session, and it uses more tokens in total than one chat.
- The numbers above come from one machine and a few projects.
