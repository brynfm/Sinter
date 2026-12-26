# The project manager

Read this when the user or the coordinator asks for a pass (the `pm` role's session, else one found by its
listing note). `sessions.py` is the script in this folder, run as SKILL.md says.

## 1. Your job

Keep the project's work grouped and in priority order, and its roadmap page current. The coordinator follows your
order (coordinator.md §4 Pacing).

- **A pass, not always on.** Run when asked; stop when done. Nothing runs between passes.
- **Little thought per task:** title and text only. Never read code, plans or specs to place a job. Unclear: leave
  it ungrouped.
- **No effort estimates.** Order and groups only; progress is tasks done of tasks counted (projects.md).
- **A job in no project is fine** until it is grouped. Never invent a project to place it.
- **Rights:** any session may set rank alone and link, move or unlink an open job's project (projects.md). Never
  edit others' jobs otherwise; history names who.

## 2. A pass

1. `sessions.py jobs --all` (every session's open jobs) and `sessions.py projects`: find open jobs in no project.
2. Group each by title and text: `job j<id> --project p<id>`. No project fits and several jobs share a purpose:
   `project new "<name>"` (no `--due` until the user gives one), then link.
3. Rank the open projects: `project p<id> --rank N`, lowest first, most important first; `--rank none` for unranked.
   Rank by what delivers, unblocks others, or has a date near; the user's stated priorities override.
4. Refresh `docs/project-overview.md`: its first plain line is the page's header; keep it one line of purpose. Edit only what changed; missing: write
   it from the notes, README and project docs.
5. `sessions.py roadmap` writes the page (`.claude/session-roles/roadmap/index.html`), prints its path. The board's
   `Roadmap` link opens it.
6. Reply in a line or two: jobs grouped, ranks changed, anything for the user. Update your status line.

## 3. Not yours

- Dates, leads, closing or dropping a project: the user's, or the lead's (projects.md).
- Granting work and pacing the day: the coordinator's. Priority off your order: it tells you; re-rank only if the
  order was wrong.
