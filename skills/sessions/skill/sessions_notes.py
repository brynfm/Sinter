"""Reading notes (j478, spec docs/2026-12-11-j478-job-queue-bloat-spec.md P1 "Reading notes", "Unlabelled messages"
record): `notes`, `note n<id>`, notes on a job, the unread line backlog, jobs and status print, unread counts for the
board and advance, the board's refused rows. A session's notes are read under every id it has had (a /clear changes
it); `forget` leaves them. Every check runs before the first write; `notes` marks read only what it printed."""
from __future__ import annotations

import re
import sqlite3
import textwrap
from collections.abc import Callable, Iterable, Mapping
from typing import TypedDict
from datetime import datetime, timedelta
from pathlib import Path

import sessions_msg_store as msg_store  # beside this script: schema 23's rows (S2)
import sessions_msg_unread as msg_unread  # beside this script: messages waiting for a session (S2, j684)
import sessions_notes_store as notes_store  # beside this script: schema 21's rows (j478)
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_harness import _pool_ids, short_id
from sessions_base import (_clock, command_word, NOTE_PREVIEW, NOTES_CLOSED_DAYS, NOTES_READ_SHOWN, _one_line,
                           process_state, Refusal, REFUSED_SHOWN_HOURS, _stamp, State)
from sessions_files import load_session_files, _own_key, _reading, SessionFile, _writing
from sessions_directory import build_directory, Caller, Directory, _mine, _owner_name, _session_caller
from sessions_resolve import resolve_session
from sessions_day import _as_coordinator
from sessions_workload import _ids_of

NOTE_HANDLE = re.compile(r'n(\d+)')
UNREAD_LINE = '{count} unread notes (sessions.py notes)'  # spec P1, verbatim: the mod adds the same line


def note_number(text: str) -> int:
    """`n<id>` -> id; anything else refused."""
    match = NOTE_HANDLE.fullmatch(text.strip())
    if match is None:
        raise Refusal(f'note takes a note by its handle, n<id>: {text.strip()} is not one.')
    return int(match.group(1))


def _keys(conn: store.Connection, ids: Iterable[str]) -> list[int]:
    """The rows of these conversation ids, distinct, in order."""
    keys: list[int] = []
    for conversation in ids:
        key = store.key_of(conn, conversation) if conversation else None
        if key is not None and key not in keys:
            keys.append(key)
    return keys


def _own_ids(caller: Caller, mine: SessionFile | None) -> list[str]:
    """Every id the caller's session has had: this conversation's, its record's and the record's former ones."""
    return [caller.session_id, *((mine.session_id, *mine.former_ids) if mine is not None else ())]


def _session_ids(directory: Directory, files: Mapping[str, SessionFile], session_id: str) -> list[str]:
    """Every id a listed session has had: the directory's aliases (running) and its record's former ids (closed)."""
    file = directory.files.get(session_id) or files.get(session_id)
    known = {file.session_id, *file.former_ids} if file is not None else set()
    return [session_id, *sorted((_ids_of(directory, session_id) | known) - {session_id})]


def _head(row: sqlite3.Row) -> str:
    return f"n{row['id']} {row['reason']} from {row['origin_name'] or 'unknown'}: {row['title']}"


def _text(text: str) -> str:
    """A sender's text, every line indented past the framing lines: it cannot print one."""
    return textwrap.indent(text.rstrip(), '   ', lambda line: True)


def _relabel(row: sqlite3.Row) -> str:
    return f"  relabel: sessions.py relabel n{row['id']} --work, or --into j<N>"


def _block(row: sqlite3.Row, whole: bool = False) -> list[str]:
    """One note: its head line, its text (the first NOTE_PREVIEW characters unless `whole`), the relabel command."""
    text = row['text'] if whole or len(row['text']) <= NOTE_PREVIEW else row['text'][:NOTE_PREVIEW] + '…'
    read = f" (read {row['read_at'][:10]})" if row['read_at'] is not None and not whole else ''
    from sessions_seat import PACES_ONLY  # call time: it sits above this part
    by = store.queued_by(row['origin_name']) if row['origin'] == 'queued' and row['origin_from'] is None else None
    worth = [_text(PACES_ONLY.format(name=by))] if by is not None else []
    return [_head(row) + read, *worth, *([_text(text)] if text.strip() else []), _relabel(row)]


def run_notes(root: Path, env: Mapping[str, str], now: datetime, all_: bool, for_session: str | None,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`notes`: the caller's unread notes, each with its reason, sender, title, text's start and relabel command,
    marked read (only those printed); `--all` adds the last NOTES_READ_SHOWN read. `--for S`: the coordinator reads
    S's (a closed session's), marked read by the coordinator's row."""
    files: Mapping[str, SessionFile]
    if for_session is not None:  # every check before the first write
        caller, _ = _as_coordinator(root, env, state_of, what='notes --for')
        files = load_session_files(caller.root)
        directory = build_directory(root, env, now, state_of, caller=caller)
        who = resolve_session(directory, for_session, include_closed=True, follow_merged=True)
        ids = _session_ids(directory, files, who.session_id)
        mine, _ = _mine(caller, files)
    else:
        caller = _session_caller(root, env)
        files = load_session_files(caller.root)
        mine, _ = _mine(caller, files)  # once (ledger M-T7-4)
        ids = _own_ids(caller, mine)
    lines: list[str] = []
    with _writing(caller.root) as conn:
        keys = _keys(conn, ids)
        unread = notes_store.unread_notes(conn, keys)
        read = [row for row in notes_store.notes_of(conn, keys, NOTES_READ_SHOWN + len(unread))
                if row['read_at'] is not None][:NOTES_READ_SHOWN] if all_ else []
        for row in unread:
            lines += _block(row)
        if unread:
            notes_store.mark_notes_read(conn, [row['id'] for row in unread], _stamp(now), _own_key(conn, caller, mine))
    if not unread:
        lines.append('No unread notes.' if all_ else 'No unread notes (notes --all lists read ones).')
    if read:
        lines.append(f'Read (last {NOTES_READ_SHOWN}):')
        for row in read:
            lines += _block(row)
    print('\n'.join(lines))
    return 0


def run_note(root: Path, env: Mapping[str, str], now: datetime, number: int) -> int:
    """`note n<id>`: one note whole. Its owner reading it marks it read; another session's look leaves it unread."""
    caller = _session_caller(root, env)
    mine, _ = _mine(caller, load_session_files(caller.root))
    with _writing(caller.root) as conn:
        found = notes_store.note(conn, number)
        if found is None:
            raise Refusal(f'There is no n{number} (sessions.py notes --all lists yours).')
        if found['read_at'] is None and found['owner'] in _keys(conn, _own_ids(caller, mine)):
            notes_store.mark_notes_read(conn, [number], _stamp(now), _own_key(conn, caller, mine))
            found = notes_store.note(conn, number)  # the facts say the state this call left (ledger M-T7-3)
            assert found is not None  # read in this transaction a moment ago
        facts = (([f"on j{found['job']}"] if found['job'] is not None else [])
                 + [f"filed {found['created_at'][:10]}"]
                 + ([f"read {found['read_at'][:10]}"] if found['read_at'] is not None else ['unread'])
                 + ([f"made j{found['promoted']}"] if found['promoted'] is not None else []))
    block = _block(found, whole=True)
    print('\n'.join([block[0], f"  {'; '.join(facts)}", *block[1:]]))
    return 0


def job_note_lines(conn: store.Connection, job: int) -> list[str]:
    """`job jN`'s list of the notes on jN (into jN, copies): one line each."""
    found = notes_store.notes_on_job(conn, job)
    return [f'Notes on j{job}:', *(f"  {_head(row)}" + (' (unread)' if row['read_at'] is None else '')
                                   for row in found)] if found else []


def print_unread(caller: Caller, mine: SessionFile | None) -> None:
    """The unread lines backlog, jobs and status print: notes (no-mod path; the mod adds the same at start), and
    messages from other chats (S2, j684)."""
    with _reading(caller.root) as conn:
        count = notes_store.unread_count(conn, _keys(conn, _own_ids(caller, mine))) if conn is not None else 0
    messages = _waiting_messages(caller, mine)
    if count:
        print(UNREAD_LINE.format(count=count))
    if messages:
        print(msg_unread.unread_line(messages))


def _board_sessions(directory: Directory) -> list[str]:
    """The sessions the board and advance count notes for: the running ones and the closed ones no running session
    had as a former id (as session_work)."""
    closed = [entry.session_id for entry in (*directory.dormant, *directory.old)
              if entry.session_id not in directory.aliases]
    return [row.session_id for row in directory.running] + closed


def unread_by_session(project: Path, directory: Directory,
                      files: Mapping[str, SessionFile]) -> dict[str, list[sqlite3.Row]]:
    """Each running or closed session's unread notes, oldest first; one read."""
    out: dict[str, list[sqlite3.Row]] = {}
    with _reading(project) as conn:
        if conn is None:
            return out
        for session_id in _board_sessions(directory):
            out[session_id] = notes_store.unread_notes(conn, _keys(conn, _session_ids(directory, files, session_id)))
    return out


def unread_counts(project: Path, directory: Directory, files: Mapping[str, SessionFile]) -> dict[str, int]:
    """The board's notesUnread, by session id."""
    return {session_id: len(found) for session_id, found in unread_by_session(project, directory, files).items()}


def board_lines(count: int) -> list[str]:
    """Under a session's board row: its unread notes (never work, never ready)."""
    return [f'  {count} unread notes'] if count else []


def closed_block(name: str, block: list[str], count: int) -> list[str]:
    """A closed session's board lines with its unread notes; one with notes alone gets its `closed` line."""
    if not count:
        return block
    return (block or [f'{name}: closed']) + board_lines(count)


def closed_note_needs(project: Path, directory: Directory, files: Mapping[str, SessionFile],
                      now: datetime) -> list[dict[str, str]]:
    """advance's needs: a closed session holding a note unread over NOTES_CLOSED_DAYS -> the coordinator reads them
    (`notes --for`). Its key changes with its unread notes, so the mod wakes once per change. The closed coordinator's
    own row is skipped: no session reads notes for it (ledger M-T7-1)."""
    before = _stamp(now - timedelta(days=NOTES_CLOSED_DAYS))
    closed = {entry.session_id: entry for entry in (*directory.dormant, *directory.old)}
    pool = _pool_ids(directory, files)
    needs: list[dict[str, str]] = []
    for session_id, found in unread_by_session(project, directory, files).items():
        entry = closed.get(session_id)
        if entry is None or entry.coordinator or session_id in directory.aliases or not any(row['created_at'] <= before for row in found):
            continue
        name = _one_line(entry.name or '') or entry.short_id  # prose: one line above its command
        word = command_word(entry.name, short_id(session_id, pool), pool)  # spec G4: bare name, else id key
        handles = ','.join(f"n{row['id']}" for row in found)
        needs.append({'sig': f'notes:{session_id}:{handles}',  # the name prose; the command on its own line
                      'text': f'notes: {name} (closed) {len(found)} unread; the coordinator reads them:\n'
                              f'  sessions.py notes --for {word}'})
    return needs


def _waiting_messages(caller: Caller, mine: SessionFile | None) -> list[int]:
    """The messages waiting for the caller's session, in the store the msg verbs open: a worktree's session is a row of
    the main tree's. That store unknown or not readable: none, the command asked for still runs."""
    project = msg_store.readable_root(caller.root)
    if project is None:
        return []
    try:
        with _reading(project) as conn:
            return msg_unread.unread_ids(conn, _keys(conn, _own_ids(caller, mine))) if conn is not None else []
    except (Refusal, store.StoreError):
        return []


def message_needs(caller: Caller, mine: SessionFile | None) -> list[dict[str, str]]:
    """advance's need: messages from other chats wait for the coordinator asking (S2, j684)."""
    return msg_unread.message_needs(_waiting_messages(caller, mine))


class RefusedRow(TypedDict):
    """One row of the board's `refused` (JSON as is; the text board's line from it)."""
    sender: str
    target: str
    title: str
    at: str
    resent: bool


def refused_rows(root: Path, project: Path, directory: Directory, now: datetime) -> list[RefusedRow]:
    """The board's `refused`: unlabelled messages turned away in the last REFUSED_SHOWN_HOURS, oldest first;
    `resent` when a labelled resend matched one."""
    with _reading(project) as conn:
        if conn is None:
            return []
        found = notes_store.refused_since(conn, _stamp(now - timedelta(hours=REFUSED_SHOWN_HOURS)))
        conversations = {row['target']: store.conversation_of(conn, row['target']) for row in found}
    names = {target: _owner_name(root, directory, conversation) if conversation is not None else 'unknown'
             for target, conversation in conversations.items()}
    return [{'sender': row['sender_name'] or 'unknown', 'target': names[row['target']], 'title': row['title'],
             'at': row['at'], 'resent': row['resent'] is not None} for row in found]


def refused_lines(rows: Iterable[RefusedRow]) -> list[str]:
    """The text board's refused lines, one per row of refused_rows."""
    return [f"refused: {_clock(row['at'])}{' resent' if row['resent'] else ''} | "
            f"{row['sender']} -> {row['target']}: {row['title']}" for row in rows]
