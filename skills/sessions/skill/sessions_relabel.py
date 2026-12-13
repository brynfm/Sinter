"""`relabel j<N>|n<N> --work|--note|--into j<M>` (j478 task 8; spec docs/2026-12-11-j478-job-queue-bloat-spec.md P1
Relabel): a message moved between job and note in one step, its title and text kept. Work -> note closes the job
`dropped` (history `relabelled as note n<id>`), never deletes it: `job jN reopen` undoes it and marks that note read
(relabelled_note). Who: the owner always; the sender and the coordinator only while the message is untouched (job:
intake, not current, not set aside; note: unread); the owner gets a `notice` note when another relabels.
Every check runs before the first write (a Refusal keeps what was written before it: sessions_files._in_scope)."""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import sessions_fold  # beside this script: a relabelled job's folded jobs unfold (j478 S)
import sessions_notes  # beside this script: every id a session has had (j478)
import sessions_notes_store as notes_store  # beside this script: schema 21's notes (j478)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import process_state, Refusal, ROLE_UNREADABLE, _stamp, State
from sessions_directory import build_directory, _mine, _owner_name, _session_caller
from sessions_files import load_session_files, _own_key, _writing
from sessions_project_commands import _is_coordinator

_HANDLE = re.compile(r'([jn])(\d+)')
_INTO = re.compile(r'[jJ]?(\d+)')
_RELABELLED = re.compile(r'relabelled as note n(\d+)')  # the close note a work -> note relabel writes
RELABELLED = 'relabelled as note n{note}'
# A note's origin -> the job made from it; the job made from a notice has no sender
_JOB_ORIGIN = {'queued': 'queued', 'handover': 'handover', 'notice': 'request'}
BY = 'session'  # history's `by`: a session's own command


@dataclass(frozen=True)
class _Caller:
    keys: list[int]  # every row the calling session has had
    key: int | None  # its row now (None: it has none yet)
    name: str
    coordinator: Callable[[], bool]  # asked only when the caller neither holds nor sent the message


def _parse(handle: str, into: str | None) -> tuple[str, int, int | None]:
    found = _HANDLE.fullmatch(handle.strip())
    if found is None:
        raise Refusal(f'relabel takes a job or a note by its handle, j<N> or n<N>: {handle.strip()} is not one.')
    target = None
    if into is not None:
        match = _INTO.fullmatch(into.strip())
        if match is None:
            raise Refusal(f'--into takes a job, j<M>; not {into.strip()}.')
        target = int(match.group(1))
    return found.group(1), int(found.group(2)), target


def _may(who: _Caller, owner: int, sender: int | None, touched: str | None, what: str) -> None:
    """The owner relabels anything it holds; the sender and the coordinator only an untouched message (`touched`:
    why it is not, or None)."""
    if owner in who.keys:
        return
    if (sender is not None and sender in who.keys) or who.coordinator():
        if touched is None:
            return
        raise Refusal(f'{what} {touched}: only its owner relabels it now.')
    raise Refusal(f"{what} is another session's: only its owner, its sender or the coordinator relabels it (those "
                  'two only while it is untouched).')


def _job_touched(row: sqlite3.Row) -> str | None:
    if row['current']:
        return 'is current'
    if row['set_aside']:
        return 'is set aside'
    return None if row['stage'] == 'intake' else f"is at {row['stage']}"


def _target(conn: store.Connection, into: int, owner: int, source: int | None = None) -> None:
    """--into's job: another open job of the message's owner."""
    found = store.job(conn, into)
    if found is None or found['closed_at'] is not None or found['owner'] != owner or found['id'] == source:
        raise Refusal(f'j{into} is not an open job of the same owner: --into takes another open job of the session '
                      'that holds the message.')


def _tell(conn: store.Connection, who: _Caller, owner: int, line: str, stamp: str) -> None:
    """Not the owner's own relabel: the owner gets a `notice` note."""
    if owner not in who.keys:
        notes_store.add_note(conn, owner, f'{who.name} {line}.', '', 'notice', 'notice', stamp, origin_from=who.key,
                             origin_name=who.name)


def _sender_name(row: sqlite3.Row) -> str:
    if row['origin'] not in ('queued', 'handover'):
        return ''
    return row['origin_name'] or (row['origin_id'] or '')[:8]


def _job_to_note(conn: store.Connection, who: _Caller, number: int, work: bool, into: int | None,
                 stamp: str) -> str:
    found = store.job(conn, number)
    if found is None:
        raise Refusal(f'There is no j{number} (sessions.py jobs --all lists them).')
    if work:
        raise Refusal(f'j{number} is work already.')
    if found['closed_at'] is not None:
        raise Refusal(f"j{number} is closed ({found['closed_how']}): nothing to relabel.")
    if found['origin'] == 'external':  # a dropped outside job never reopens (j58 R27): relabelling would lose it
        raise Refusal(f'j{number} is outside work: it stays work (sessions.py external drop j{number} drops it).')
    _may(who, found['owner'], found['origin_from'], _job_touched(found), f'j{number}')
    if into is not None:
        _target(conn, into, found['owner'], number)
    origin = 'handover' if found['origin'] == 'handover' else 'queued'
    made = notes_store.add_note(conn, found['owner'], found['title'] or '', found['text'] or '', 'relabelled', origin,
                                stamp, origin_from=found['origin_from'], origin_name=_sender_name(found), job=into)
    store.close_job(conn, number, 'dropped', stamp, BY, RELABELLED.format(note=made))
    new = f'note n{made}' + (f' on j{into}' if into is not None else '')
    _tell(conn, who, found['owner'], f'relabelled j{number} as {new}', stamp)
    unfolded = sessions_fold.unfold_said(conn, number, 'relabel', stamp, who.key)
    return '\n'.join([f'Relabelled j{number} as {new}.', *unfolded])


def _note_to_work(conn: store.Connection, who: _Caller, found: sqlite3.Row, stamp: str,
                  owner_name: Callable[[str], str]) -> str:
    number, owner = found['id'], found['owner']
    origin = _JOB_ORIGIN[found['origin']]
    made = store.new_job(conn, owner, found['title'], 'intake', stamp, BY, current=False, origin=origin,
                         text=found['text'])
    if origin != 'request':  # the note's sender stays the job's (its sender may relabel it while untouched)
        sender = found['origin_from']
        conversation = store.conversation_of(conn, owner)
        with store.classified(conn.path):
            conn.execute('UPDATE jobs SET origin_from = ?, origin_id = ?, origin_name = ?, owner_name = ? WHERE id = ?',
                         (sender, store.conversation_of(conn, sender) if sender is not None else None,
                          found['origin_name'], owner_name(conversation) if conversation else None, made))
    store._history(conn, made, 'intake', stamp, BY, f'from note n{number}')
    notes_store.set_promoted(conn, number, made)
    notes_store.mark_notes_read(conn, [number], stamp, who.key)  # it is the job now: never unread beside it
    _tell(conn, who, owner, f'relabelled n{number} as work j{made}', stamp)
    return f'Relabelled n{number} as work j{made}.'


def _note(conn: store.Connection, who: _Caller, number: int, work: bool, note: bool, into: int | None, stamp: str,
          owner_name: Callable[[str], str]) -> str:
    found = notes_store.note(conn, number)
    if found is None:
        raise Refusal(f'There is no n{number} (sessions.py notes --all lists yours).')
    if note:
        raise Refusal(f'n{number} is a note already.')
    if found['promoted'] is not None:
        raise Refusal(f"n{number} was made j{found['promoted']} already: that job is its work.")
    _may(who, found['owner'], found['origin_from'], None if found['read_at'] is None else 'was read', f'n{number}')
    if work:
        return _note_to_work(conn, who, found, stamp, owner_name)
    assert into is not None  # one of --work, --note, --into
    if found['job'] == into:
        raise Refusal(f'n{number} is on j{into} already.')
    _target(conn, into, found['owner'])
    notes_store.set_note_job(conn, number, into)
    _tell(conn, who, found['owner'], f'relabelled n{number} as a note on j{into}', stamp)
    return f'Relabelled n{number} as a note on j{into}.'


def run_relabel(root: Path, env: Mapping[str, str], now: datetime, handle: str, work: bool, note: bool,
                into: str | None, state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`relabel`: a job made a note (or a note on another job), or a note made a job or put on a job."""
    if [work, note, into is not None].count(True) != 1:
        raise Refusal('relabel takes one of --work, --note or --into j<M>.')
    kind, number, target = _parse(handle, into)
    caller = _session_caller(root, env, unreadable=ROLE_UNREADABLE)
    mine, _ = _mine(caller, load_session_files(caller.root))
    directory = build_directory(root, env, now, state_of, caller=caller)

    def owner_name(conversation: str) -> str:
        return _owner_name(root, directory, conversation)

    stamp = _stamp(now)
    with _writing(caller.root) as conn:
        who = _Caller(sessions_notes._keys(conn, sessions_notes._own_ids(caller, mine)),
                      _own_key(conn, caller, mine, make=False), owner_name(caller.session_id),
                      lambda: _is_coordinator(caller, state_of))
        line = (_job_to_note(conn, who, number, work, target, stamp) if kind == 'j'
                else _note(conn, who, number, work, note, target, stamp, owner_name))
    print(line)
    return 0


def relabelled_note(conn: store.Connection, number: int) -> int | None:
    """The note a closed job was relabelled as, when that relabel is its newest close (none reopened it since)."""
    for row in reversed(store.history(conn, number)):
        if row['note'] == 'reopened':
            return None
        found = _RELABELLED.fullmatch(row['note'] or '')
        if found is not None:
            return int(found.group(1))
    return None
