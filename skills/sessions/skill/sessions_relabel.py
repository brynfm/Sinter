"""`relabel j<N>|n<N> --work|--note|--into j<M>` (j478 task 8; spec docs/2026-12-11-j478-job-queue-bloat-spec.md P1
Relabel): a message moved between job and note in one step, its title and text kept. Work -> note closes the job
`dropped` (history `relabelled as note n<id>`), never deletes it: `job jN reopen` undoes it and marks that note read
(relabelled_note). Who: the owner always; the sender and the coordinator only while the message is untouched (job:
intake, not current, not set aside, not on the owner's next list; note: unread); the owner gets a `notice` note when
another relabels. An outside row's job stays work (it reads work only, route.only_work).
Every check runs before the first write (a Refusal keeps what was written before it: sessions_files._in_scope)."""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import sessions_fold  # beside this script: a relabelled job's folded jobs unfold (j478 S)
import sessions_notes  # beside this script: every id a session has had (j478)
import sessions_notes_store as notes_store  # beside this script: schema 21's notes (j478)
import sessions_role_standby as standby  # beside this script: no work for a chat whose role moved on
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import process_state, Refusal, ROLE_UNREADABLE, _stamp, State
from sessions_coordination import own_process, say_unavailable
from sessions_directory import build_directory, _mine, _owner_name, _session_caller
from sessions_files import load_session_files, _own_key, _writing
from sessions_outside_rows import is_outside
from sessions_project_commands import _is_coordinator

_HANDLE = re.compile(r'([jJnN])(\d+)')
_INTO = re.compile(r'[jJ]?(\d+)')
_RELABELLED = re.compile(r'relabelled as note n(\d+)')  # the close note a work -> note relabel writes
_FILED_CUT = re.compile(r'\n\[cut at \d+ characters: (.+)\]\Z')  # sessions_base._cut_text's marker, at filing
RELABELLED = 'relabelled as note n{note}'
# A note's origin -> the job made from it; the job made from a notice has no sender. A job's origin -> its note's: the
# owner's own work (request, log, next) goes as `notice`, so relabelled back it is the owner's own again (M-T8-3)
_JOB_ORIGIN = {'queued': 'queued', 'handover': 'handover', 'notice': 'request'}
_NOTE_ORIGIN = {'queued': 'queued', 'handover': 'handover'}
SENDER_UNPROVEN = ('A message relabels as its sender from that session only: run relabel from the session that sent '
                   'it.')
BY = 'session'  # history's `by`: a session's own command


@dataclass(frozen=True)
class _Caller:
    keys: list[int]  # every row the calling session has had
    key: int | None  # its row now (None: it has none yet)
    name: str
    coordinator: Callable[[], bool]  # asked only when the caller neither holds nor sent the message
    proven: Callable[[], bool]  # the sender's process runs this command (as queue proves it; ledger M-T8-1)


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
    return found.group(1).lower(), int(found.group(2)), target


def _may(who: _Caller, owner: int, sender: int | None, touched: str | None, what: str) -> None:
    """The owner relabels anything it holds; the sender and the coordinator only an untouched message (`touched`:
    why it is not, or None)."""
    if owner in who.keys:
        return
    if sender is not None and sender in who.keys:
        if not (who.proven() or who.coordinator()):
            raise Refusal(SENDER_UNPROVEN)
    elif not who.coordinator():
        raise Refusal(f"{what} is another session's: only its owner, its sender or the coordinator relabels it (those "
                      'two only while it is untouched).')
    if touched is not None:
        raise Refusal(f'{what} {touched}: only its owner relabels it now.')


def _job_touched(row: sqlite3.Row) -> str | None:
    if row['current']:
        return 'is current'
    if row['set_aside']:
        return 'is set aside'
    if row['next_rank'] is not None:  # its owner ranked it (final review F4, decision d208)
        return 'is on its next list'
    return None if row['stage'] == 'intake' else f"is at {row['stage']}"


def _target(conn: store.Connection, into: int, owner: int, source: int | None = None) -> None:
    """--into's job: another open job of the message's owner."""
    found = store.job(conn, into)
    if found is None or found['closed_at'] is not None or found['owner'] != owner or found['id'] == source:
        raise Refusal(f'j{into} is not an open job of the same owner: --into takes another open job of the session '
                      'that holds the message.')


def _outside(conn: store.Connection, owner: int) -> bool:
    return is_outside(store.conversation_of(conn, owner) or '')


def _stays_work(conn: store.Connection, owner: int, what: str) -> None:
    """An outside row reads work only (route.only_work's test): a note there is never seen (final review F2)."""
    if _outside(conn, owner):
        raise Refusal(f'{what} is an outside session and reads work only (sessions.py inbox): it stays work.')


def _tell(conn: store.Connection, who: _Caller, owner: int, line: str, stamp: str, undo: str = '') -> None:
    """Not the owner's own relabel: the owner gets a `notice` note, `undo` its text. Never to an outside row: it
    reads work only (final review F2)."""
    if owner not in who.keys and not _outside(conn, owner):
        notes_store.add_note(conn, owner, f'{who.name} {line}.', undo, 'notice', 'notice', stamp, origin_from=who.key,
                             origin_name=who.name)


def _sender_name(row: sqlite3.Row) -> str:
    if row['origin'] not in ('queued', 'handover'):
        return ''
    return row['origin_name'] or store.queued_by(row['origin_id']) or (row['origin_id'] or '')[:8]


def _cut_rest(number: int, text: str) -> str:
    """Where a note's cut part is (ledger M-T8-9, re-review B1). Text cut at filing: that marker's own words, so the
    note holds the job's text as stored. Else the closed job keeps the whole text; export prints it."""
    filed = _FILED_CUT.search(text)
    if filed is not None:
        return filed.group(1)
    return f'the whole text stays on closed j{number}: sessions.py export --json --with-text'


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
    _stays_work(conn, found['owner'], f"j{number}'s owner")
    if into is not None:
        _target(conn, into, found['owner'], number)
    made = notes_store.add_note(conn, found['owner'], found['title'] or '', found['text'] or '', 'relabelled',
                                _NOTE_ORIGIN.get(found['origin'], 'notice'), stamp, origin_from=found['origin_from'],
                                origin_name=_sender_name(found), job=into, rest=_cut_rest(number, found['text'] or ''))
    store.close_job(conn, number, 'dropped', stamp, BY, RELABELLED.format(note=made))
    new = f'note n{made}' + (f' on j{into}' if into is not None else '')
    _tell(conn, who, found['owner'], f'relabelled j{number} as {new}', stamp,
          undo=f'Undo: sessions.py job j{number} reopen')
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
        by = store.queued_by(found['origin_name']) if sender is None and origin == 'queued' else None  # Queued.by
        conversation = store.conversation_of(conn, owner)
        with store.classified(conn.path):
            conn.execute('UPDATE jobs SET origin_from = ?, origin_id = ?, origin_name = ?, owner_name = ? WHERE id = ?',
                         (sender, store.conversation_of(conn, sender) if sender is not None else by,
                          found['origin_name'] if by is None else '', owner_name(conversation) if conversation else None, made))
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
        if found['owner'] not in who.keys:  # the owner's own relabel is its own work, as job new
            conversation = store.conversation_of(conn, found['owner']) or ''
            standby.refuse_standby(conn, conversation, owner_name(conversation), standby.OWN_BY_ITSELF)
        return _note_to_work(conn, who, found, stamp, owner_name)
    assert into is not None  # one of --work, --note, --into
    if found['job'] == into:
        raise Refusal(f'n{number} is on j{into} already.')
    _stays_work(conn, found['owner'], f"n{number}'s owner")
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
    def proven() -> bool:
        """As queue's sender proof (sessions_work PEER_UNPROVEN): CLAUDE_PID's process runs this command and holds
        this conversation, or held it before a /clear."""
        own, unavailable = own_process(caller, state_of)
        if own is None or not (own.session_id == caller.session_id
                               or (mine is not None and own.session_id in mine.former_ids)):
            return False
        if unavailable:
            say_unavailable()
        return True

    with _writing(caller.root) as conn:
        who = _Caller(sessions_notes._keys(conn, sessions_notes._own_ids(caller, mine)),
                      _own_key(conn, caller, mine, make=False), owner_name(caller.session_id),
                      lambda: _is_coordinator(caller, state_of), proven)
        line = (_job_to_note(conn, who, number, work, target, stamp) if kind == 'j'
                else _note(conn, who, number, work, note, target, stamp, owner_name))
    print(line)
    return 0


def relabelled_note(conn: store.Connection, number: int, keys: Sequence[int]) -> sqlite3.Row | None:
    """The note a closed job was relabelled as, when that relabel is its newest close (none reopened it since). The
    close note is text a `--why` can forge (final review F1): the note counts only when the caller (`keys`) owns it,
    a relabel made it, and at the close's own stamp."""
    for row in reversed(store.history(conn, number)):
        if row['note'] == 'reopened':
            return None
        found = _RELABELLED.fullmatch(row['note'] or '')
        if found is not None:
            made = notes_store.note(conn, int(found.group(1)))
            real = (made is not None and made['owner'] in keys and made['reason'] == 'relabelled'
                    and made['created_at'] == row['at'])
            return made if real else None
    return None
