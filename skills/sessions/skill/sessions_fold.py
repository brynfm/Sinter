"""Replaced jobs fold under the new one (j478 task 9; spec docs/2026-12-11-j478-job-queue-bloat-spec.md S, owner
decision Q4): `--replaces j<A>[,j<B>]` on queue, backlog add and job new. A folded job stays open with its text and
history; it leaves ready, work, top and open-me counts, is listed at pickup with its unfold command, closes with the
new job only on `job j<new> done|drop` (triage close: task 12), and every other close of the new job unfolds it.
Nothing closes on the link alone; every close reopens (`job j<new> reopen`).

Links are job_links rows (sessions_notes_store), append-only: a pair's state is its newest row. Called by the commands
only, never by store functions; low on purpose (store and notes store only), so sessions_jobs and sessions_workload
reach it. A Refusal keeps what was written before it: every check here runs before its writes."""
from __future__ import annotations

import argparse
import sqlite3
from collections.abc import Callable, Mapping, Sequence

import sessions_notes_store as notes_store
import sessions_store as store
from sessions_base import command_word, JOB_HANDLE, LINE_MAX, Refusal

BY = 'session'  # history's `by`: a session's own command
REPLACES_WORK_ONLY = ('--replaces folds old jobs under new work: a note (--note, --into, Note:, Into jN:) folds '
                      'nothing. File it as work, or leave --replaces off.')
JOB_PART_FOLDS_NOTHING = '--job j<id> takes part of an existing job: leave --replaces off.'
CURRENT_NEVER_FOLDS = 'it is current: set it aside or finish it first'  # spec S: folding never moves current
# a folded job made current or listed: said, never refused (the owner works from the new job)
FOLDED_NOTE = ('j{job} is folded under j{new} "{title}": work from j{new}, or sessions.py job j{job} --unfold '
               'if separate.')
# history notes on the folded job
FOLDED_UNDER = 'folded under j{new} ({caller})'
CLOSED_WITH = 'closed with j{new} (folded)'
UNFOLDED_BY = 'unfolded: j{new} closed by {path}'
UNFOLDED_FROM = 'unfolded from j{new}'
CARRIED = 'folded under j{target} (carried from j{new})'
REOPENED_WITH = 'reopened with j{new}'
UNFOLDED_APART = 'unfolded: j{new} was closed apart from it'  # open while the new job was closed
UNFOLDED_LEFT = 'unfolded: j{new} reopened without it'  # closed on its own, not with the new job


# -- the command line -----------------------------------------------------------------------------------------------

def replaces_list(text: str) -> list[int]:
    """`--replaces j<A>[,j<B>...]` as job numbers, in the order given."""
    numbers = []
    for word in text.split(','):
        found = JOB_HANDLE.fullmatch(word.strip())
        if found is None:
            raise argparse.ArgumentTypeError(f'--replaces takes jobs, j<A>[,j<B>]; not {word.strip() or text}.')
        numbers.append(int(found.group(1)))
    return numbers


def add_replaces_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--replaces', type=replaces_list, metavar='j<A>[,j<B>]',
                        help='new work that replaces these jobs of the same session: each folds under it (spec S)')


# -- reads ----------------------------------------------------------------------------------------------------------

def open_folds(conn: store.Connection) -> dict[int, int]:
    """Each open folded job -> the open job it folds under (notes_store.folds, closed folded jobs left out)."""
    found = notes_store.folds(conn)
    if not found:
        return {}
    marks = ', '.join('?' * len(found))
    with store.classified(conn.path):
        still = {entry['id'] for entry in conn.execute(
            f'SELECT id FROM jobs WHERE closed_at IS NULL AND id IN ({marks})', list(found))}
    return {job: new for job, new in found.items() if job in still}


def _under(conn: store.Connection, new: int, open_only: bool = True) -> list[sqlite3.Row]:
    """The jobs whose pair with `new` has `folds` as its newest row, by id (`new` open or not); `open_only`: open."""
    return [found for number in notes_store.folded_under(conn, new, open_only)
            if (found := store.job(conn, number)) is not None]


def fold_tags(held: Mapping[int, int], job: int) -> list[str]:
    """A job line's tags (`jobs`, `job jN`): `folded under j<new>` on a folded job, `+N folded` on the new one."""
    tags = [f'folded under j{held[job]}'] if job in held else []
    count = sum(1 for new in held.values() if new == job)
    return tags + ([f'+{count} folded'] if count else [])


def folded_lines(conn: store.Connection, new: int) -> list[str]:
    """Pickup (the new job made current, or shown): each open job folded under it, its text's start, and how to
    take it back out."""
    from sessions_sender_check import is_sender_title  # here: it imports the store (no cycle at load)
    lines = []
    for found in _under(conn, new):
        hidden = bool(found['title']) and is_sender_title(found['title'])  # j571 (j461 S-M3): its line, never its body
        text = '' if hidden else ' '.join((found['text'] or '').split())[:LINE_MAX]
        lines.append(f"folded: j{found['id']} {found['title']}{f' -- {text}' if text else ''}. Separate work? "
                     f"sessions.py job j{found['id']} --unfold.")
    return lines


def _note(conn: store.Connection, job: int, new: int) -> str:
    made = store.job(conn, new)
    return FOLDED_NOTE.format(job=job, new=new, title=' '.join(((made['title'] if made else '') or '').split()))


def folded_note(conn: store.Connection, job: int) -> list[str]:
    """A folded job made current (job jA current, go, a stage event, title reuse, merge target, reopen, promotion):
    the job it folds under and how to take it out, one line; [] when not folded. Said only: no refusal, no change."""
    new = open_folds(conn).get(job)
    return [] if new is None else [_note(conn, job, new)]


def pickup(conn: store.Connection, number: int) -> list[str]:
    """Job `number` made current: the jobs folded under it (folded_lines), or the job it folds under (folded_note)."""
    return folded_lines(conn, number) + folded_note(conn, number)


def folded_notes(conn: store.Connection) -> dict[int, str]:
    """folded_note's line for every open folded job, in one read (`backlog` tags each folded entry)."""
    return {job: _note(conn, job, new) for job, new in open_folds(conn).items()}


# -- fold -----------------------------------------------------------------------------------------------------------

def _conversation(conn: store.Connection, row: int) -> str:
    with store.classified(conn.path):
        found = conn.execute('SELECT conversation_id FROM sessions WHERE id = ?', (row,)).fetchone()
    return found['conversation_id'] if found is not None else ''


def _stored_names(conn: store.Connection) -> Callable[[str], str]:
    """A conversation's name as its sessions row keeps it, else its id's start (no directory at hand)."""
    def name(conversation: str) -> str:
        with store.classified(conn.path):
            found = conn.execute('SELECT name FROM sessions WHERE conversation_id = ?', (conversation,)).fetchone()
        return (found['name'] if found is not None else None) or conversation[:8]
    return name


def _touched(found: sqlite3.Row) -> str | None:
    """Why a job is past its filer's reach (spec S: intake, not set aside, not on its owner's next list; current:
    refused for every caller), or None."""
    if found['set_aside']:
        return 'is set aside'
    if found['next_rank'] is not None:  # its owner ranked it (final review F4, decision d208)
        return 'is on its next list'
    return None if found['stage'] == 'intake' else f"is at {found['stage']}"


def _why_not(conn: store.Connection, found: sqlite3.Row | None, number: int, made: sqlite3.Row,
             held: Mapping[int, int], caller: int, is_coordinator: bool, names: Callable[[str], str]) -> str | None:
    """Spec S's allowances, in order; the refusal's reason, or None when job `number` may fold under `made`."""
    if found is None or found['closed_at'] is not None:
        return 'it is not an open job'
    if number == made['id']:
        return 'it is the new job itself'
    if found['origin'] == 'external':
        return 'it is outside work'
    if number in held:
        return f'it is folded under j{held[number]} already'
    holds = sorted(job for job, new in held.items() if new == number)
    if holds:
        return f"it holds folded jobs ({', '.join(f'j{job}' for job in holds)}): a job holding folds never folds"
    if made['id'] in held:
        return f"j{made['id']} is folded under j{held[made['id']]}: a folded job holds no folds"
    if found['owner'] != made['owner']:  # spec G4: `--owner` takes a bare name, else the full id (no pool here)
        from sessions_role_work import command_name  # call time: it reads folds from this module
        word = command_name(conn, names(made['owner_id']), made['owner_id'])
        return (f"j{number} belongs to {names(found['owner_id'])}: move it first "
                f"(job j{number} --owner {command_word(word, made['owner_id'])})")
    if found['current']:  # every caller, the owner too: job new's flow sets the old current aside before it folds
        return CURRENT_NEVER_FOLDS
    if found['owner'] == caller:
        return None
    if found['origin_from'] == caller or is_coordinator:
        touched = _touched(found)
        return None if touched is None else f'it {touched}: only its owner folds it now'
    return "it is another session's: only its owner, its filer or the coordinator folds it"


def apply_replaces(conn: store.Connection, new_job: int, listed: Sequence[int], caller: int, is_coordinator: bool,
                   stamp: str, name_of: Callable[[str], str] | None = None) -> list[str]:
    """Once job `new_job` exists: each listed job spec S allows folds under it (a `folds` row old -> new, history
    `folded under j<new> (<caller>)`); one refused stays as it was, said with why. The lines said. `caller`: the
    calling session's row; `name_of`: a conversation id's name (the board's, when the command has a directory)."""
    made = store.job(conn, new_job)
    if made is None or not listed:
        return []
    names = name_of or _stored_names(conn)
    held = open_folds(conn)
    caller_name = names(_conversation(conn, caller))
    said = []
    for number in dict.fromkeys(listed):
        found = store.job(conn, number)
        why = _why_not(conn, found, number, made, held, caller, is_coordinator, names)
        if why is not None or found is None:
            said.append(f'j{number} not folded: {why}.')
            continue
        notes_store.add_link(conn, number, new_job, 'folds', stamp, caller)
        store.add_history(conn, number, found['stage'], stamp, BY, FOLDED_UNDER.format(new=new_job, caller=caller_name))
        held[number] = new_job
        said.append(f"j{number} folded under j{new_job}: {found['title']}.")
    return said


def folded_ids(conn: store.Connection, new: int) -> list[int]:
    """The open jobs folded under `new` now."""
    return [found['id'] for found in _under(conn, new)]


# -- unfold, close, carry, reopen -------------------------------------------------------------------------------------

def unfold(conn: store.Connection, job: int, stamp: str, by: int) -> int:
    """`job j<A> --unfold`: job `job` back in its queue (an `unfolds` row, history `unfolded from j<new>`); the new
    job. Only the new job's owner (row `by`); the coordinator's F1 unfold is task 14's."""
    new = open_folds(conn).get(job)
    if new is None:
        raise Refusal(f'j{job} is not folded: nothing to unfold (sessions.py jobs tags folded jobs).')
    made = store.job(conn, new)
    if made is None or made['owner'] != by:
        raise Refusal(f'j{job} is folded under j{new}, a job of another session: only its owner unfolds it.')
    found = store.job(conn, job)
    notes_store.add_link(conn, job, new, 'unfolds', stamp, by)
    store.add_history(conn, job, found['stage'] if found is not None else 'intake', stamp, BY,
                   UNFOLDED_FROM.format(new=new))
    return new


def close_folded(conn: store.Connection, new: int, how: str, stamp: str, by: str) -> list[int]:
    """`job j<new> done|drop` (and triage close, task 12), the folded list printed first: each open job folded under
    `new` closed the same way, history `closed with j<new> (folded)`. Before `new` closes: its place as current then
    goes to a job still open."""
    closed = []
    for found in _under(conn, new):
        store.close_job(conn, found['id'], how, stamp, by, CLOSED_WITH.format(new=new))
        closed.append(found['id'])
    return closed


def closed_lines(conn: store.Connection, new: int, closed: Sequence[int]) -> list[str]:
    return [f"Closed j{number} with j{new} (folded): {found['title'] if found is not None else ''}."
            for number in closed for found in [store.job(conn, number)]]


def unfold_all(conn: store.Connection, new: int, path: str, stamp: str, by: int | None) -> list[int]:
    """Any close of `new` but done|drop (`path`: backlog done, status --job-done, queue --drop, relabel; task 14's F1
    close): each open job folded under it back in the queue, an `unfolds` row and history `unfolded: j<new> closed by
    <path>`. Nothing closes on the link alone (owner rule)."""
    unfolded = []
    for found in _under(conn, new):
        notes_store.add_link(conn, found['id'], new, 'unfolds', stamp, by)
        store.add_history(conn, found['id'], found['stage'], stamp, BY, UNFOLDED_BY.format(new=new, path=path))
        unfolded.append(found['id'])
    return unfolded


def unfold_said(conn: store.Connection, new: int, path: str, stamp: str, by: int | None) -> list[str]:
    """unfold_all once job `new` is closed (a close that did not happen unfolds nothing); a line each."""
    made = store.job(conn, new)
    if made is None or made['closed_at'] is None:
        return []
    return [f'j{number} back in the queue (unfolded: j{new} closed by {path}).'
            for number in unfold_all(conn, new, path, stamp, by)]


def check_merge(conn: store.Connection, new: int, target: int) -> None:
    """`job j<new> --merge j<M>` while `new` holds folds: refused when jM is folded under another job (its carried
    jobs would fold under a folded job). Before any write."""
    under = open_folds(conn).get(target)
    if under is not None and under != new and folded_ids(conn, new):
        raise Refusal(f'j{target} is folded under j{under}: unfold it first (job j{target} --unfold), then merge.')


def carry_folds(conn: store.Connection, new: int, target: int, stamp: str, by: int) -> list[int]:
    """`job j<new> --merge j<M>`: each job folded under `new` gets an `unfolds` row on that pair and a `folds` row
    to jM (history `folded under j<M> (carried from j<new>)`); jM itself, when folded under `new`, only unfolds. The
    jobs carried."""
    carried = []
    for found in _under(conn, new):
        notes_store.add_link(conn, found['id'], new, 'unfolds', stamp, by)
        if found['id'] == target:
            store.add_history(conn, target, found['stage'], stamp, BY, UNFOLDED_FROM.format(new=new))
            continue
        notes_store.add_link(conn, found['id'], target, 'folds', stamp, by)
        store.add_history(conn, found['id'], found['stage'], stamp, BY, CARRIED.format(target=target, new=new))
        carried.append(found['id'])
    return carried


def reopen_closed_with(conn: store.Connection, new: int, stamp: str, by: str, key: int | None) -> list[str]:
    """`job j<new> reopen` (the one place every reopen of a new job goes through): the jobs closed with it (still
    folded, closed, their last history row its close) open again, folded under it again; never current (`new` stays
    current). Every other job still paired `folds` with it unfolds (an `unfolds` row by `key`, a history row): one
    open apart from it (taken back alone, maybe folded since under another job) or closed on its own stays where it
    is, so a reopen never folds back a job that did not close with it. The lines said."""
    reopened, said = [], []
    note = CLOSED_WITH.format(new=new)
    for found in _under(conn, new, open_only=False):
        rows = store.history(conn, found['id'])
        if found['closed_at'] is not None and rows and rows[-1]['note'] == note:
            store.reopen_job(conn, found['id'], stamp, by, make_current=False, note=REOPENED_WITH.format(new=new))
            reopened.append(found['id'])
            continue
        why = (UNFOLDED_APART if found['closed_at'] is None else UNFOLDED_LEFT).format(new=new)
        notes_store.add_link(conn, found['id'], new, 'unfolds', stamp, key)
        store.add_history(conn, found['id'], found['stage'], stamp, BY, why)
        said.append(f"j{found['id']} {'back in the queue' if found['closed_at'] is None else 'stays closed'} ({why}).")
    again = [f"Reopened with it: {', '.join(f'j{each}' for each in reopened)} (folded under j{new} again)."]
    return (again if reopened else []) + said
