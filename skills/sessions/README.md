# ClaudeSessions: the /sessions skill

Lets the Claude Code sessions working on one project find each other by name and hand each other work.
A session's message address changes at every restart; its name does not. `/sessions` lists who is
running, what each handles, and the address to send to today. It also keeps each session's open
requests and waits, so busy sessions queue work instead of dropping it, and a session that needs an
answer waits without burning usage.

- **Installed once per machine**, in `~/.claude/skills/sessions/`, so every project has it.
- **Set up per project**, on first use and with the user's yes. Setup writes two things, both kept out of
  git: `.claude/rules/sessions.md`, the project's working agreement, which every session there loads;
  and `.claude/session-roles/`, the project's sessions database (sessions.db) beside it.
- **Works on Windows and Linux.**
- **A coordinator, if the project wants one:** one session that keeps track of the others from the status lines
  they write, on one page (`sessions.py board`), and paces their work through a day the user opens: it clears
  each session for its next few tasks (`sessions.py grant`), and a session runs `sessions.py go` before any work
  the user did not give it in its own window. It also winds the sessions down on the user's word, places bugs the
  user cannot place, and suggests sessions for parts nobody owns. Design: `docs/2026-10-08-coordinator-design.md`.
  To start one, in a project already set up: `sessions.py setup --coordinator --dry-run`, shown to the user, then
  without `--dry-run` on their yes; the chosen session then runs
  `sessions.py register --note "<...>" --coordinator`.

Design and plan: `docs/`.

## Install or update on this machine

CIDE installs it (this folder is `skills/sessions/` in CIDE; see CIDE's README):

    python "<cide>/cide.py" install
    python "<cide>/cide.py" install --apply

On Linux use `python3`. Then, from inside a Claude session, check it:

    python ~/.claude/skills/sessions/sessions.py check

## Take it to another machine

Copy the whole CIDE folder across and follow "A new machine" in CIDE's README.

## Change it

Edit only in this folder, never in the installed copy: a personal skill beats a project's skill of the
same name, so anything in `~/.claude/skills/sessions/` is live in every session at once. Run the tests,
then install:

    python -m pytest tests -q -p no:cacheprovider
    python "<cide>/cide.py" install --apply

## Files

- `skill/SKILL.md`: the instructions a session loads when it uses `/sessions`.
- `skill/sessions.py`: the listing and the commands (setup, register, backlog, wait, status, board, day, grant, go,
  check).
- `skill/coordinator.md`: the coordinator's instructions; a session asked to suggest sessions reads its §8.
- `skill/coordinator-rules.md`: the agreement's "With a coordinator" section.
- `skill/agreement.md`: the standard part of every project's agreement.
- `tests/`: pytest tests for the script.
