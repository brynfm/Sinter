"""A job closed while it was a Codex chat's, open again: that chat has no `job` command, and the job stays on its row
when the role goes on. The holder of the role it was closed under opens it, or the coordinator for that holder; it goes
to the holder's row in the same write. A chat's own job goes to that chat's row. Part of sessions.py, one module per
area."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import role_note_text as note_text
import sessions_role_codex as codex
import sessions_role_own as own
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_store as store
from sessions_base import Refusal, Who

REOPENED_BY = 'reopened by {by}; {closed}'  # in the job's history: names never stand first
CLOSED_BY = 'closed by {chat}, {chat_id}, for {role}'
CLOSED_OWN = 'its own job, with {chat}, {chat_id}'
NOT_RECORDED = 'who closed it is not recorded, it was with {chat}, {chat_id}'
NO_RECORD = ('j{number} was closed while it was with {chat}, and nothing recorded says for which role: only the '
             'coordinator opens it again (sessions.py job j{number} reopen --for-owner --why "<line>").')
OUTSIDE_WORK = ('j{number} is outside work, closed while it was with {chat}, and nothing recorded says for which role: '
                'nobody here opens it again. Its sender may send it again.')
NO_ROLE = 'j{number} is with {chat}, which had no role here: nothing says which chat it goes to. Nothing changed.'
NO_HOLDER = ('j{number} goes to the holder of {role}, and no chat here holds {role} now: once one has claimed it, run '
             'this again. Nothing changed.')
SAID = 'Reopened j{number} at {stage}, {place}: {title} ({closed}).'


@dataclass(frozen=True)
class Closed:
    """The chat a closed job stayed with; the role its close was logged under, None: no such record; the last role
    that chat was given."""
    chat: str
    chat_id: str
    role: str | None
    last_role: str | None
    is_own: bool = False  # the chat's own job: no role's, it stays there

    def words(self) -> str:
        return (CLOSED_OWN if self.is_own else NOT_RECORDED if self.role is None else CLOSED_BY).format(chat=self.chat, chat_id=self.chat_id,
                                                                         role=self.role)


def _closed_there(conn: store.Connection, job: sqlite3.Row) -> Closed | None:
    """None: the job is open, or on no Codex chat's row. The record is of this very close, by its moment: a job closed
    once by `role work` may have been closed again another way."""
    row = job['owner']
    if job['closed_at'] is None or not work.is_codex_row(conn, row):
        return None
    if own.is_own(conn, job):
        return Closed(note_text.named_with_tool(work.name_of(conn, row), 'codex'), store.conversation_of(conn, row) or '',
                      None, None, is_own=True)
    with store.classified(conn.path):
        logged = conn.execute("SELECT role FROM role_log WHERE action = ? AND at = ? AND json_extract(detail, '$.closed') "
                              "= ? AND json_extract(detail, '$.row') = ? ORDER BY rowid DESC LIMIT 1",
                              (role_tasks.ROLE_WORK, job['closed_at'], job['id'], row)).fetchone()
        given = conn.execute("SELECT log.role FROM role_log AS log JOIN role_members AS m ON m.role = log.role AND "
                             "m.member_id = log.member_id WHERE m.session_row = ? AND log.action IN ('claim', 'takeover') "
                             'ORDER BY log.rowid DESC LIMIT 1', (row,)).fetchone()
    return Closed(note_text.named_with_tool(work.name_of(conn, row), 'codex'), store.conversation_of(conn, row) or '',
                  logged['role'] if logged is not None else None, given['role'] if given is not None else None)


def _holder_row(conn: store.Connection, role: str | None) -> int | None:
    """The row of the chat that holds building role `role` now; None: nobody, or a chat that has no row for work."""
    seat = roles.binding(conn, role) if role is not None and work.is_building(role) else None
    return work.row_of(roles.member(conn, role, seat.holder)) if role and seat is not None and seat.holder else None


def is_left_behind(conn: store.Connection, job: sqlite3.Row) -> bool:
    """Whether closed `job` stayed with a Codex chat whose role has moved on, or, its own, with an id of the chat before
    it was admitted again: opened there, no command would reach it."""
    closed = _closed_there(conn, job)
    if closed is not None and closed.is_own:
        return own.back_as(conn, closed.chat_id) is not None
    role = (closed.role or closed.last_role) if closed is not None else None
    return role is not None and _holder_row(conn, role) != job['owner']


def by_holder(conn: store.Connection, job: sqlite3.Row, row: int | None, stamp: str, keep_current: bool) -> list[str]:
    """`job jN reopen` by the Claude chat on `row`: the lines said. []: not its to open. Refusal: it holds the role,
    but no record says that the job was closed under it."""
    closed = _closed_there(conn, job)
    if (closed is None or row is None or work.is_codex_row(conn, row)
            or _holder_row(conn, closed.role or closed.last_role) != row):
        return []
    if closed.role is None:
        raise Refusal((OUTSIDE_WORK if job['origin'] == 'external' else NO_RECORD).format(number=job['id'],
                                                                                          chat=closed.chat))
    stage = _open_again(conn, job, row, closed, stamp, work.name_of(conn, row), '', not keep_current)
    return [SAID.format(number=job['id'], stage=stage, title=job['title'], closed=closed.words(),
                        place='not made current' if keep_current else 'your current job')]


def by_coordinator(conn: store.Connection, job: sqlite3.Row, stamp: str, name: str,
                   prefix: str) -> tuple[Who, str] | None:
    """`job jN reopen --for-owner` by the coordinator, called `name`: the chat that has the job now, and its stage. None:
    no Codex chat's closed job. Refusal: no chat to give it to."""
    closed = _closed_there(conn, job)
    if closed is None:
        return None
    role = closed.role or closed.last_role
    if role is None and not closed.is_own:
        raise Refusal(NO_ROLE.format(number=job['id'], chat=closed.chat))
    row = job['owner'] if closed.is_own else _holder_row(conn, role)
    if row is None:
        raise Refusal(NO_HOLDER.format(number=job['id'], role=role))
    stage = _open_again(conn, job, row, closed, stamp, name, prefix, False)
    if closed.is_own and (now := own.back_as(conn, closed.chat_id)) is not None:
        row = codex.chat_row(conn, now, stamp)  # open now, it follows the chat
    chat = note_text.named_with_tool(work.name_of(conn, row), 'codex' if work.is_codex_row(conn, row) else None)
    return Who(chat, store.conversation_of(conn, row) or ''), stage


def _open_again(conn: store.Connection, job: sqlite3.Row, row: int, closed: Closed, stamp: str, by: str, prefix: str,
                make_current: bool) -> str:
    from sessions_owner import move_job  # call time: it sits above this part
    if row != job['owner']:
        move_job(conn, job['id'], row, stamp, note_text.one_line(work.name_of(conn, row)), closed.chat, prefix)
    return store.reopen_job(conn, job['id'], stamp, 'session', make_current=make_current,
                            note=prefix + REOPENED_BY.format(by=note_text.one_line(by), closed=closed.words()))
