---
name: backup
description: "Use when setting up a project, when asked to back up or protect work, or as a project's backup role: find this machine's backup resources and what the project could lose, then plan, prove and check its backup."
---

# backup: never lose the project's work

Two layers: the machine (once per machine, every project there reuses it) and the project. Script:
`python "${CLAUDE_SKILL_DIR}/backup.py"` (`python3` where `python` is absent), from the project folder.

**Safety, always:**
- Discovery only reads. Never open a credential, login, account or sync client's config file: a folder's presence
  and a client's own listing command are enough.
- Never write to a resource until the machine record says the user confirmed it and that it leaves the machine.
  A resource someone else signed into (another person's iCloud) is never a destination.
- Passwords and keys: the user types them in their own terminal, never a session. A project's backup command refuses
  to prompt inside a session (`CLAUDECODE` set, or no terminal).
- A password on a command line is readable by every process of the user while it runs: never put it there. 7-Zip
  prompts and reads stdin when it is not a console: `a` with a bare `-p` (enter, verify), `t`/`l`/`x` with no `-p`
  (a bare `-p` there = empty password, no prompt); feed the bytes from the script. ASCII only. Proven on 7-Zip 26.01;
  `project_backup.seven_zip(password=)` is the pattern.
- A copy on the project's disk, or the same machine, is not a backup. A backup counts once proven by a restore.
- Employer details (work shares, backup systems) stay in the machine record, never in a repository.

**Commands:**
- `backup.py discover`: candidate resources (cloud folders, drives, shares, Time Machine, git remotes), the git
  state, and what to ask the user. UNREADABLE = could not look: never read it as nothing found.
- `backup.py check`: the project's `docs/backup.md` record block against what exists. A report, never a gate.
- `backup.py where`: the machine record's path (`SINTER_BACKUP_MACHINE`, else `~/.claude/sinter/backup-machine.md`).

**Modes**, in this order the first time; read only the mode file for the job:
1. `${CLAUDE_SKILL_DIR}/machine.md`: no machine record yet (`backup.py where`), or the user says the machine
   changed.
2. `${CLAUDE_SKILL_DIR}/project.md`: what the project could lose.
3. `${CLAUDE_SKILL_DIR}/plan.md`: where each part goes; `docs/backup.md`; the backup command, proven by a restore.
4. `${CLAUDE_SKILL_DIR}/check.md`: the routine, as often as the record's `Interval`.

The project's backup role (a `backup` session, or the only session) owns `docs/backup.md`, the backup command and
the machine record. It never edits `.gitignore` or another session's files: it hands findings to their owners.
