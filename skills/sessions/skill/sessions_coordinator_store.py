"""The coordinator's record (j478 moved it out of sessions_store.py, its line budget): its data as one JSON value, its
queue as queued jobs, the triage stamps, and the role's deletion. sessions_store re-exports every name, callers keep
`store.<name>`; load sessions_store first, never this module."""
from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path

from sessions_base import CODEX_CHAT_ID, RETITLED
from sessions_store import (CONVERSATION_ID, Connection, NEW_NOTE, QUEUED_TO, _after_targets, _history, _promote,
                            _queue_ids, _sender_name, _VISIBLE_JOB, after_commit, classified, close_job, party, sanitize)


def write_coordinator(conn: Connection, data: Mapping, stamp: str, changed: Iterable[int] = (),
                      added: Iterable[int] = ()) -> None:
    """The coordinator's data (sessions.py's dict) in the open write transaction: one JSON value, its `queue` as
    queued jobs keeping their queue ids (ruling R1). A new item is a new queued job, written closed done when some
    session lists it in queueDone. A listed open queued job takes the item's owner, title and text only when its id
    is in `changed` (the command's own edit): the queue was read earlier, a peer's move or retitle since stands.
    Never closes (spec W): an open queued job the queue leaves out stays open (`queue --drop` closes its own; an
    orphan key _tidied_queue leaves out comes back at each read). A queue key or holder no session could have is
    skipped, as sessions.py's reader skips it. `added`: ids the command gives new items; one a job already has
    (another writer took it) -> ValueError before any write, never a silent skip of the command's item."""
    import sessions_role_store  # lazy: it imports sessions_store, which loads this module
    from sessions_sender_check import is_sender_title  # lazy, as read_coordinator
    fields = sessions_role_store.mirror_fields(conn)  # j508 D6: a coordinator binding sets the holder fields
    if fields is not None:
        data = {**{name: value for name, value in data.items() if name not in sessions_role_store.MIRROR_KEYS},
                **fields}
    stored = {name: value for name, value in data.items() if name != 'queue'}
    raw = data.get('queue')
    queue = raw if isinstance(raw, Mapping) else {}
    holder = data.get('holder')
    holder = holder if isinstance(holder, str) and CONVERSATION_ID.fullmatch(holder) else None
    edits = set(_queue_ids(changed))
    with classified(conn.path):
        for number in _queue_ids(added):
            if conn.execute('SELECT 1 FROM jobs WHERE id = ?', (number,)).fetchone() is not None:
                raise ValueError(f'queue id j{number} is already a job (another writer took it): nothing saved')
        conn.execute('INSERT OR REPLACE INTO coordinator (only, data) VALUES (1, ?)', (json.dumps(stored),))
        _mark(conn, stored)
        finished = {number for row in conn.execute('SELECT queue_done FROM sessions')
                    for number in json.loads(row['queue_done'])}
        sender = party(conn, holder, None) if holder else None
        for conversation_id, value in queue.items():
            if not CONVERSATION_ID.fullmatch(str(conversation_id)) or not isinstance(value, Mapping):
                continue
            name = value.get('name') or conversation_id[:8]
            owner = party(conn, conversation_id, name)
            for entry in value.get('items') or []:
                if not isinstance(entry, Mapping) or not _queue_ids([entry.get('id')]):
                    continue
                number = entry['id']
                found = conn.execute('SELECT origin, closed_at, owner, current, stage, title, text FROM jobs '
                                     'WHERE id = ?', (number,)).fetchone()
                if found is None:
                    closed = number in finished
                    stage = 'done' if closed else 'intake'
                    conn.execute("INSERT INTO jobs (id, owner, title, text, origin, origin_from, origin_id, "
                                 "owner_name, created_at, closed_at, closed_how, stage, stage_at) "
                                 "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?)",
                                 (number, owner, entry.get('job') or '', entry.get('text') or '', sender,
                                  queued_by(entry.get('by')) or holder, name,
                                  entry.get('queued') or '', stamp if closed else None, 'done' if closed else None,
                                  stage, stamp))
                    _history(conn, number, stage, stamp, 'command', NEW_NOTE)
                elif found['origin'] == 'external':
                    continue  # j58 R1: outside work is never written back through the queue: owner, title, text kept
                elif found['origin'] != 'queued':
                    raise ValueError(f'queue id {number} is job {number}, which is not queued work (write the '
                                     'coordinator before any backlog in a fixture)')
                elif found['closed_at'] is None and number in edits:
                    if found['owner'] != owner:  # re-queued to another session: never its current job (one a session)
                        conn.execute('UPDATE jobs SET current = 0, set_aside = NULL, next_rank = NULL WHERE id = ?',
                                     (number,))
                        if found['current']:
                            _promote(conn, found['owner'], stamp)
                        _history(conn, number, found['stage'], stamp, 'command', QUEUED_TO.format(name=name))
                    if (entry.get('job') or '') != (found['title'] or ''):  # ledger M-T13-3: as `job --title` writes
                        _history(conn, number, found['stage'], stamp, 'command',
                                 RETITLED.format(old=found['title'] or ''))
                    # j571 R-M3: read_coordinator gives a sender job its title as `text`: its stored body is kept
                    body = found['text'] if found['title'] and is_sender_title(found['title']) else entry.get('text')
                    conn.execute('UPDATE jobs SET owner = ?, owner_name = ?, title = ?, text = ?, created_at = ? '
                                 'WHERE id = ?', (owner, name, entry.get('job') or '', body or '',
                                                 entry.get('queued') or '', number))


RUNS_FROM = 'runsFrom'  # written by a coordinator outside Claude alone (sessions_plan_run.runs_from)
SEAT_FROM = 'seatFrom'  # the same facts, written where such a coordinator took the seat (sessions_seat_move.take)
MARKS: list[tuple[Path, str]] = []  # the stores whose plan may go on by what this process saved, each with the close that did it


def _mark(conn: Connection, data: Mapping, cause: str = '') -> None:
    """After the commit; a rollback drops it. Nothing where a Claude chat has the seat: its mod advances."""
    if data.get(RUNS_FROM) and not data.get('holder'):
        after_commit(conn, lambda: MARKS.append((conn.path, cause)))


def note_pacing(conn: Connection, data: Mapping) -> None:
    """In a write of the pacing record that does not pass write_coordinator."""
    _mark(conn, data)


def note_close(conn: Connection, number: int, owner: int) -> None:
    """In the write that closes job `number` of chat `owner`: what may go on by it does so after the commit. Never fails
    the close."""
    with contextlib.suppress(Exception):
        found = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
        if found is None:
            return
        if f'"{RUNS_FROM}"' in found['data']:  # as text, both: with neither, nothing more is read
            _mark(conn, json.loads(found['data']), f'close j{number}')
        if '"giver"' in found['data']:
            from sessions_claude_wake import job_closed  # call time: it loads most of the skill
            job_closed(conn, owner, json.loads(found['data']))


def queued_by(origin_id: object) -> str | None:
    """The Codex chat that queued a job as coordinator, by the job's `origin_id`; None: a Claude coordinator."""
    return origin_id if isinstance(origin_id, str) and CODEX_CHAT_ID.fullmatch(origin_id) else None


def queue_work(conn: Connection, owner_id: str, owner_name: str, sender: int | None, sender_id: str,
               sender_name: str, title: str, text: str, stamp: str) -> int:
    """Work a session files for another (`queue` from a session that is not the coordinator, spec 2026-10-17 D3), in
    the open write transaction: one queued job under the owner (keyed as the coordinator's queue keys it), its sender
    the filing session (`sender`: its row; its id and name as read back by read_coordinator). The job's id is the
    next the database gives, past every queue id (the coordinator's next passes it: sessions.py's _next_queue_id).
    Never through write_coordinator, which names the coordinator as every new item's sender."""
    with classified(conn.path):
        owner = party(conn, owner_id, owner_name)
        number = conn.execute("INSERT INTO jobs (owner, title, text, origin, origin_from, origin_id, origin_name, "
                              "owner_name, created_at, stage, stage_at) "
                              "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, 'intake', ?)",
                              (owner, title, text, sender, sender_id, _sender_name(sender_name, sender_id),
                               owner_name, stamp, stamp)).lastrowid
        assert number is not None  # the INSERT made a row
        _history(conn, number, 'intake', stamp, 'command', NEW_NOTE)
    return number


def _drop_queued(conn: Connection, rows: Iterable[sqlite3.Row], stamp: str) -> list[int]:
    """A deleted role's open queued jobs (delete_coordinator only), closed dropped; one an open job comes after kept
    open (P4)."""
    targets, kept = _after_targets(conn), []
    for found in rows:
        if found['id'] in targets:
            kept.append(found['id'])
        else:
            close_job(conn, found['id'], 'dropped', stamp, 'command')
    return kept


def read_coordinator(conn: Connection) -> dict | None:
    """The coordinator's data as last written, its `queue` from the open queued jobs (by id, under each owner's
    current conversation id), an item filed by a session carrying its `sender` {id, name}, one
    queued by a coordinator outside Claude its chat id (`by`), and the open cleared outside
    jobs carrying `external` (their outside name: j58 R1, the target's backlog reads them here; cleaned to one line as
    at filing: the database is same-user writable); None when no session took the role."""
    with classified(conn.path):
        row = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
        if row is None:
            return None
        jobs = conn.execute('SELECT jobs.*, sessions.conversation_id FROM jobs JOIN sessions ON sessions.id = '
                            "jobs.owner WHERE jobs.origin IN ('queued', 'external') AND "
                            f'{_VISIBLE_JOB} AND jobs.closed_at IS NULL ORDER BY jobs.id').fetchall()
    data = json.loads(row['data'])
    from sessions_sender_check import is_sender_title  # here: it imports the store module this one fronts
    queue: dict[str, dict] = {}
    for job in jobs:
        held = queue.setdefault(job['conversation_id'], {'name': job['owner_name'], 'items': []})
        held['name'] = job['owner_name'] or held['name']  # by id: the newest job's name, so a rename shows
        hidden = bool(job['title']) and is_sender_title(job['title'])  # j571 (j461 S-M3): its line, never its body
        by = queued_by(job['origin_id'])
        origin: dict[str, object] = (
            {'external': ' '.join(sanitize(job['origin_name'] or '').split())} if job['origin'] == 'external' else
            {'sender': {'id': job['origin_id'], 'name': job['origin_name']}} if job['origin_name'] and job['origin_id'] else
            {'by': by} if by else {})
        held['items'].append({'id': job['id'], 'job': job['title'], 'text': job['title'] if hidden else job['text'],
                              'queued': job['created_at'], **origin})
    if queue:
        data['queue'] = queue
    return data


def set_triage_stamp(conn: Connection, owner: str, count: int, today: str, at: str) -> bool:
    """j478 T: `triage[owner] = {date: today, at, count}` in the coordinator's data, in the open write transaction (the
    rest of the record, its holder and grants, untouched). Every other session's newest stamp is kept, whatever its
    day (the weekly rule reads it); the owner's is replaced. False when no session holds the role."""
    with classified(conn.path):
        row = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
        if row is None:
            return False
        data = json.loads(row['data'])
        old = data.get('triage')
        kept = {key: value for key, value in (old.items() if isinstance(old, dict) else ()) if isinstance(value, dict)}
        data['triage'] = {**kept, owner: {'date': today, 'at': at, 'count': count}}
        conn.execute('UPDATE coordinator SET data = ? WHERE only = 1', (json.dumps(data),))
        return True


def delete_coordinator(conn: Connection, stamp: str) -> list[int]:
    """No session holds the role: its record goes, and its queue with it (open queued jobs closed dropped, but an
    after-target kept open: P4). Returns the kept ids."""
    with classified(conn.path):
        conn.execute('DELETE FROM coordinator')
        return _drop_queued(conn, conn.execute("SELECT id FROM jobs WHERE origin = 'queued' AND closed_at IS NULL")
                            .fetchall(), stamp)
