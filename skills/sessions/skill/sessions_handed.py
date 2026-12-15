"""`--handed-to j<M>` (j567): a design-only job closes done when its build moved to another job. Checks run before any
write; the close note and the build job's history row say where the design went."""
from __future__ import annotations

import sqlite3

import sessions_fold
import sessions_store as store
from sessions_base import JOB_HANDLE, _one_line, Refusal

HANDED_NOTE = 'handed to j{target}'
DESIGN_NOTE = 'design from j{source}'
BUILD_SAID = ' Build: j{target}.'
FLAG_WITH_DONE = '--handed-to goes with done: job j<id> done --handed-to j<M>, status --job-done --handed-to j<M>, ' \
                 'backlog done j<id> --handed-to j<M>.'


def check_handed_to(conn: store.Connection | None, handed_to: str | None, number: int) -> sqlite3.Row | None:
    """The open job `handed_to` names (None: no flag), for the done close of job `number`; else a Refusal."""
    if handed_to is None:
        return None
    match = JOB_HANDLE.fullmatch(handed_to.strip())
    if match is None:
        raise Refusal(f'--handed-to takes a job, j<id>; not {_one_line(handed_to)}. Nothing closed.')
    target = int(match.group(1))
    if target == number:
        raise Refusal(f'--handed-to j{target}: is this job. Name the job that builds it. Nothing closed.')
    found = store.job(conn, target) if conn is not None else None
    if conn is None or found is None:
        raise Refusal(f'--handed-to j{target}: no such job (sessions.py jobs --all lists them). Nothing closed.')
    if found['closed_at'] is not None:
        raise Refusal(f"--handed-to j{target}: is closed ({found['closed_how']}). Nothing closed.")
    if target in sessions_fold.folded_ids(conn, number):  # it would close with this job (close_folded)
        raise Refusal(f'--handed-to j{target}: is folded under this job: it closes with it. Unfold it first '
                      f'(job j{target} --unfold). Nothing closed.')
    return found


def close_done(conn: store.Connection, source: int, target: sqlite3.Row, stamp: str) -> None:
    """Job `source` closed done, its close note `handed to j<M>`; then the build job's history row, `design from
    j<source>`."""
    store.close_job(conn, source, 'done', stamp, 'session', HANDED_NOTE.format(target=target['id']))
    store.add_history(conn, target['id'], target['stage'], stamp, 'session', DESIGN_NOTE.format(source=source))
