"""A Codex chat's own jobs: open or closed, they stay with the chat whatever role it holds (the setting role_own_jobs).
Which they are, who closed one, whose chat is gone, and how they follow a chat that is admitted again. Part of
sessions.py, one module per area."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection

import sessions_msg_store as msg_store
import sessions_notes_store as notes_store
import sessions_role_work as work
import sessions_store as store
from sessions_base import grant_job_ids

OWN_OPEN_MAX = 50  # open own jobs of one chat
FROM_CHAT = 'from the Codex chat {chat}: '  # a history line is judged by how it starts: given text never stands first
MADE, CLOSED, OPENED = 'made it', 'closed it', 'opened it again'  # after FROM_CHAT
ENDED = ('left', 'revoked')  # never 'pending': that chat waits for the user's code
FOLLOWED = 'own jobs followed'  # msg_log


def open_own(conn: store.Connection, row: int) -> list[int]:
    own = work.own_jobs(conn, row)
    return [number for number in work.open_ids(conn, row) if number in own]


def is_own(conn: store.Connection, job: sqlite3.Row) -> bool:
    """Whether `job` is on a Codex chat's row and that chat's own."""
    return job['id'] in work.own_jobs(conn, job['owner']) and work.is_codex_row(conn, job['owner'])


def is_ended_chats(conn: store.Connection, job: sqlite3.Row) -> bool:
    """Whether `job` is the own job of a chat that left or was revoked: nobody there can act on it."""
    chat = msg_store.chat_member(conn, store.conversation_of(conn, job['owner']) or '')
    return chat is not None and chat.state in ENDED and is_own(conn, job)


def thread_ids(conn: store.Connection, chat_id: str) -> frozenset[str]:
    """Every id the chat has had here: it gets a new one each time it is admitted."""
    chat = msg_store.chat_member(conn, chat_id)
    if chat is None:
        return frozenset((chat_id,))
    with store.classified(conn.path):
        return frozenset(found[0] for found in conn.execute(
            'SELECT member_id FROM chat_members WHERE thread_hash = ?', (chat.thread_hash,)))


def closed_itself(conn: store.Connection, job: sqlite3.Row, chat_id: str) -> bool:
    """Whether the close that stands is the chat's own, by the job's last history line."""
    past = store.history(conn, job['id'])
    return bool(past) and (past[-1]['by'], past[-1]['stage'], past[-1]['at']) == ('session', 'done', job['closed_at']) and (
        past[-1]['note'] or '').startswith(FROM_CHAT.format(chat=chat_id))


def made_there(conn: store.Connection, row: int, chats: Collection[str]) -> list[int]:
    """The open jobs on `row`, not its own ones, that the chat with these ids made: by the line right after the store's
    first, which no later line can stand in for."""
    leads, own = {FROM_CHAT.format(chat=chat) + MADE for chat in chats}, work.own_jobs(conn, row)
    return [number for number in work.open_ids(conn, row) if number not in own
            and any(line['by'] == 'session' and line['note'] in leads for line in store.history(conn, number)[1:2])]


def back_as(conn: store.Connection, chat_id: str) -> str | None:
    """The id under which the ended chat `chat_id` is admitted again; None: it did not end, or is not back."""
    if (chat := msg_store.chat_member(conn, chat_id)) is None or chat.state not in ENDED:
        return None
    return next((each for each in sorted(thread_ids(conn, chat_id))
                 if (found := msg_store.chat_member(conn, each)) is not None and found.state == 'member'), None)


def _left_by_thread(conn: store.Connection, chat_id: str) -> dict[int, list[int]]:
    """Row -> open own jobs, for the ended ids of the chat's thread."""
    found = {}
    for old in sorted(thread_ids(conn, chat_id) - {chat_id}):
        chat, row = msg_store.chat_member(conn, old), store.key_of(conn, old)
        if chat is not None and chat.state in ENDED and row is not None and (jobs := open_own(conn, row)):
            found[row] = jobs
    return found


def has_left_own(conn: store.Connection, chat_id: str) -> bool:
    return bool(_left_by_thread(conn, chat_id))


def _is_about(text: str | None, jobs: Collection[int], others: Collection[int]) -> bool:
    named = grant_job_ids(text or '')
    return not named.isdisjoint(jobs) and named.isdisjoint(others)


def follow(conn: store.Connection, chat_id: str, row: int, stamp: str) -> None:
    """The open own jobs of the same thread's ended ids come to `row`, the chat's row now, with their notes and the waits
    and stuck lines that name them and no other open job there."""
    stamp = work.stored_stamp(stamp)
    for source, jobs in _left_by_thread(conn, chat_id).items():
        if source == row:
            continue
        if conn.execute('SELECT id FROM jobs WHERE owner = ? AND current = 1 AND id IN (SELECT value FROM json_each(?))',
                        (source, json.dumps(jobs))).fetchone() is not None:
            store._set_current_aside(conn, source, stamp)
        for number in jobs:
            conn.execute('UPDATE jobs SET owner = ?, owner_name = ? WHERE id = ?', (row, work.name_of(conn, row), number))
            stage = conn.execute('SELECT stage FROM jobs WHERE id = ?', (number,)).fetchone()['stage']
            store.add_history(conn, number, stage, stamp, 'command', store.MOVED_NOTE)
            notes_store.move_job_notes(conn, number, row)
        others = set(work.open_ids(conn, source))
        work.move_lines_on(conn, source, row, lambda text: _is_about(text, jobs, others))
        work.set_own_jobs(conn, row, work.own_jobs(conn, row) | set(jobs))
        work.set_own_jobs(conn, source, work.own_jobs(conn, source) - set(jobs))
        msg_store.log(conn, stamp, chat_id, FOLLOWED, {'from': store.conversation_of(conn, source), 'jobs': jobs})
    if conn.execute('SELECT 1 FROM jobs WHERE owner = ? AND current = 1', (row,)).fetchone() is None:
        store._promote(conn, row, stamp)
