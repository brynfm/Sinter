"""merge --undo: what each chat is called in its lines and in the history it writes, and the commands by which a row that
stays still moves. The one place that names the chat a merge went into. Reads only. Part of sessions.py, one module per
area."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable
from dataclasses import dataclass

import role_note_text as note_text
import sessions_merge_back as back
import sessions_role_work as work
import sessions_store as store
from role_fence import ROLE_PREFIX
from sessions_base import command_word

BY_ROLE = 'in {holder}: sessions.py role release {role}, then in {chat}: sessions.py role claim {role}'
TO_ROLE = 'in {holder}: sessions.py job j{number} --owner {role_id}'
TO_CHAT = 'sessions.py job j{number} --owner {chat_key}'
LEAD_TO_CHAT = 'in {holder}: sessions.py project p{number} --lead {chat_key}'
UNFOLD = 'in {holder}: sessions.py job j{number} --unfold'
REOPEN = 'sessions.py job j{number} reopen'
LEAVE = 'sessions.py role leave {role}'
LEAVE_FIRST = 'in {chat}: {commands} (it takes no work while it waits for a role), then '
OUTSIDE_WORK = 'outside work: only the coordinator moves it'
ASK_AGAIN = 'ask it again in {chat}'
NOTE_OUT = ('in {holder}: sessions.py relabel n{number} --into j<M> puts it on an open job of its own, --work makes it a '
            'job, which can be given')
THEN_DONE = ', then in {holder}: sessions.py ask --done a{number}'
THE_TARGET = 'the chat it was merged into'  # in history notes, which exports print: never an id's start


def _own_name(conn: store.Connection, before: back.Before, target: int) -> str | None:
    """Its row's name, else the merge's. None: it has none, or one a merged chat goes by too: a line that told both by
    it would send a command to either."""
    found = conn.execute('SELECT name FROM sessions WHERE id = ?', (target,)).fetchone()
    name = (found['name'] if found is not None else None) or before.new_name
    return name if name and name.strip().casefold() not in before.names else None


def shown_as(conn: store.Connection, before: back.Before, target: int) -> str:
    """The target on screen."""
    return note_text.one_line(_own_name(conn, before, target) or (store.conversation_of(conn, target) or '')[:8] or THE_TARGET)


def noted_as(conn: store.Connection, before: back.Before, target: int) -> str:
    """The target in a history note."""
    return _own_name(conn, before, target) or THE_TARGET


@dataclass(frozen=True)
class Words:
    """Names as commands take them: a source's id where its name would reach another chat or a role."""
    conn: store.Connection
    before: back.Before
    target: int
    taken: Collection[str]

    @property
    def holder(self) -> str:
        return self.name(self.target)

    def name(self, row: int) -> str:
        return shown_as(self.conn, self.before, row) if row == self.target else note_text.one_line(
            work.name_of(self.conn, row))

    def holder_key(self) -> str:
        """The target as a command takes it once the merge is undone: the merge's name leads nowhere then."""
        found = self.conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (self.target,)).fetchone()
        return command_word(found['name'] if found['name'] == self.holder else None, found['conversation_id'])

    def shown(self, source: int) -> str:
        """A merged chat on screen: its name, its id's start when it has none or another chat goes by it now."""
        found = self._source(source)
        name = note_text.one_line(found.name or '')
        return name if name and not back._is_name_used(self.conn, name, self.taken) else found.conversation_id[:8]

    def chat(self, source: int) -> str:
        found = self._source(source)
        name = found.name
        if not name or back._is_name_used(self.conn, name, self.taken) or work.building_role(self.conn, name):
            name = None
        return command_word(name, found.conversation_id)

    def _source(self, row: int) -> back.SourceBefore:
        return next(each for each in self.before.sources if each.row == row)

    def standby(self, source: int) -> list[str]:
        """The roles it will wait for once back: `--owner` and `--lead` refuse a chat that waits for any."""
        return [member.role for member in self.before.members if member.member_id == str(source)
                and member.left_at is None and work.carries_work(self.conn, member.role)]

    def _to_chat(self, source: int, command: str) -> str:
        commands = ', then '.join(LEAVE.format(role=role) for role in self.standby(source))
        return (LEAVE_FIRST.format(chat=self.chat(source), commands=commands) if commands else '') + command

    def job(self, job: sqlite3.Row, source: int, role: str | None = None, folds: Iterable[tuple[int, int]] = ()) -> str:
        number, holder = job['id'], self.name(job['owner'])
        if job['origin'] == 'external':
            return OUTSIDE_WORK
        first = f'in {holder}: {REOPEN.format(number=number)}, then ' if job['closed_at'] is not None else ''
        if role is not None and role in work.building_seats(self.conn, self.target):
            return first + BY_ROLE.format(holder=holder, role=role, chat=self.chat(source))
        if role is not None and work.carries_work(self.conn, role):
            return first + TO_ROLE.format(holder=holder, number=number, role_id=ROLE_PREFIX + role)
        for old, new in folds:
            owner = self.conn.execute('SELECT owner FROM jobs WHERE id = ?', (new,)).fetchone()['owner']
            first += UNFOLD.format(holder=self.name(owner), number=old) + ', then '
        return self._to_chat(source, f'{first}in {holder}: '
                             + TO_CHAT.format(number=number, chat_key=self.chat(source)))

    def lead(self, project: int, source: int) -> str:
        return self._to_chat(source, LEAD_TO_CHAT.format(holder=self.holder, number=project,
                                                         chat_key=self.chat(source)))

    def note(self, number: int) -> str:
        """No command gives a note to another chat."""
        return NOTE_OUT.format(holder=self.holder, number=number)

    def question(self, number: int, source: int, is_the_chats: bool = True) -> str:
        """`is_the_chats`: False when a{number} may be another chat's question: nothing closes it."""
        return ASK_AGAIN.format(chat=self.chat(source)) + (
            THEN_DONE.format(holder=self.holder, number=number) if is_the_chats else '')
