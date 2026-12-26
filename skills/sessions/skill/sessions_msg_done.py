"""Done: a message is sent, read, done. `msg done`, the
receipt `msg sent` shows, and what holds a chat's next ring while it works on what it read. Done is a msg_log line of the
reader, or a reply by another than the sender: never a message of its own. Part of sessions.py, one module per area."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
import sessions_msg_unread as msg_unread
import sessions_role_store as roles
from sessions_base import _one_line, _stamp, Refusal
from sessions_store import classified, Connection, sanitize

DONE = 'done'  # msg_log action, {'id': N}: counts only from the member that collected the message
WORK_KINDS = ('question', 'finding')  # a note or a reply is done when read; a task is stored as a question
WORK_WAIT = timedelta(minutes=15)  # a question or finding holds the next ring this long from its read at most
TASK_WAIT = timedelta(minutes=45)  # read to reply, 90 of 100 tasks end within 31 min
HELD_AT_MOST = timedelta(minutes=45)  # from the ring's own due, whatever is still open
SETTLE = timedelta(seconds=60)  # after a done: time to read the rest in the same turn, without a ring
BARE_LOOKS_BACK = timedelta(hours=msg_task.TASK_HOLD_HOURS)  # `msg done` without an id

MARKED = 'Done: {ids}.'
WAS_DONE = 'm{id} is done already.'
NOT_READ = 'm{id} is not read yet: msg read m{id}, then msg done m{id}'
READ_BY_ANOTHER = 'm{id} was read by another chat before you: answer it with --reply-to m{id}'
TASK_STAYS = 'm{id} is a task: its place stays taken until you answer with --reply-to m{id}.'
TASKS_LEFT = 'Left open, a task: {ids}. Answer with --reply-to, or name it: msg done m<N>.'
NOTHING_OPEN = 'Nothing open to mark done.'
UNREAD_LEFT = '{count} unread: msg inbox'
FINISHED_ONE = 'Finished with m{id}: msg done m{id}, or answer with --reply-to m{id}.'
FINISHED_MORE = 'Finished with one of {ids}: msg done and its id, or answer with --reply-to and its id.'


@dataclass(frozen=True)
class Closing:
    """How a message came to be done: the first reply by another than its sender, the reader's own done line."""
    answer: int | None = None
    answered_at: str | None = None
    done_at: str | None = None

    @property
    def receipt(self) -> str:
        """What `msg sent` adds; an answer says more than a done."""
        if self.answer is not None:
            return f', answered by m{self.answer} {_one_line(sanitize(str(self.answered_at)))}'
        return f', done {_one_line(sanitize(self.done_at))}' if self.done_at is not None else ''


@dataclass(frozen=True)
class Hold:
    """Why a chat's ring waits: the newest message it works on, or None = just done, it may still be reading."""
    message: int | None


def closings(conn: Connection, messages: Sequence[msg_store.Message]) -> dict[int, Closing]:
    """The messages of `messages` that are done, by id: one read of the replies, one of the log."""
    if not messages:
        return {}
    by_id = {message.id: message for message in messages}
    with classified(conn.path):
        replies = conn.execute('SELECT reply_to, id, from_member, created_at FROM messages WHERE reply_to IN '
                               '(SELECT value FROM json_each(?)) ORDER BY id', (json.dumps(list(by_id)),)).fetchall()
        lines = conn.execute("SELECT json_extract(detail, '$.id'), member_id, at FROM msg_log WHERE at >= ? AND action = ? "
                             'ORDER BY rowid', (min(message.created_at for message in messages), DONE)).fetchall()
    answers: dict[int, tuple[int, str]] = {}
    for number, reply, sender, at in replies:
        if sender != by_id[number].from_member:
            answers.setdefault(number, (reply, at))
    done: dict[int, str] = {}
    for number, member, at in lines:
        if number in by_id and member == by_id[number].collected_by and by_id[number].kind in WORK_KINDS:
            done.setdefault(number, at)
    found: dict[int, Closing] = {}
    for number in {*answers, *done}:
        answer, answered_at = answers.get(number, (None, None))
        found[number] = Closing(answer, answered_at, done.get(number))
    return found


def open_work(conn: Connection, reader: str, since: datetime) -> list[msg_store.Message]:
    """The questions, findings and tasks `reader` collected after `since` and has not done, oldest first; one its sender
    released is none."""
    with classified(conn.path):
        ids = [row[0] for row in conn.execute(
            f'SELECT m.id FROM messages m WHERE m.collected_by = ? AND m.collected_at > ? AND m.kind IN {WORK_KINDS} '
            "AND NOT EXISTS (SELECT 1 FROM msg_log l WHERE l.action = ? AND json_extract(l.detail, '$.id') = m.id) "
            'ORDER BY m.id', (reader, _stamp(since), msg_task.RELEASED))]
    found = [message for message in (msg_store.message(conn, number) for number in ids) if message is not None]
    closed = closings(conn, found)
    return [message for message in found if message.id not in closed]


def hold(conn: Connection, chat: str, now: datetime) -> Hold | None:
    """Why the next ring of the Codex chat `chat` waits now; None: it need not. The seat's holder is never held: who asks
    it is often blocked. Nor a chat that may be waiting for what is unread."""
    held_roles = msg_store.roles_held_by(conn, chat)
    if roles.COORDINATOR in held_roles or _is_awaited(conn, chat, held_roles):
        return None
    working = [message.id for message in open_work(conn, chat, now - TASK_WAIT)
               if msg_task.is_task(conn, message) or str(message.collected_at) > _stamp(now - WORK_WAIT)]
    if working:
        return Hold(working[-1])
    return Hold(None) if _just_done(conn, chat, now) else None


def _is_awaited(conn: Connection, chat: str, held_roles: Sequence[str]) -> bool:
    """An unread message, not a quiet one, that answers a question, finding or note of the chat's own."""
    for message in msg_store.uncollected(conn, [chat], held_roles, -1):  # SQLite: a negative LIMIT is none
        asked = msg_store.message(conn, message.reply_to) if message.reply_to is not None else None
        if (asked is not None and asked.from_member == chat and asked.kind != 'reply'
                and not msg_unread.is_quiet(conn, message)):
            return True
    return False


def _just_done(conn: Connection, chat: str, now: datetime) -> bool:
    since = _stamp(now - SETTLE)
    with classified(conn.path):
        return conn.execute(
            'SELECT 1 FROM msg_log WHERE at > ? AND action = ? AND member_id = ? UNION ALL '
            'SELECT 1 FROM messages r JOIN messages m ON m.id = r.reply_to WHERE r.from_member = ? AND r.created_at > ? '
            f'AND m.collected_by = ? AND m.kind IN {WORK_KINDS} LIMIT 1',
            (since, DONE, chat, chat, since, chat)).fetchone() is not None


def finished_line(conn: Connection, collected: Sequence[msg_store.Message]) -> str | None:
    """To a Codex chat, after what it just read: how to say it is finished. A task says so itself."""
    ids = [message.id for message in collected if message.kind in WORK_KINDS and not msg_task.is_task(conn, message)
           and not msg_task.is_called_back(conn, message.id)]
    if not ids:
        return None
    return FINISHED_ONE.format(id=ids[0]) if len(ids) == 1 else FINISHED_MORE.format(ids=_named(ids))


def _named(ids: Sequence[int]) -> str:
    return ', '.join(f'm{number}' for number in ids)


# -- the verb ----------------------------------------------------------------------------------------------------------

def run_done(root: Path, env: Mapping[str, str], now: datetime, ids: Sequence[str], *, given=None) -> int:
    """`msg done [m<id> ...]`, the reader's word that it is finished; no id: its open questions and findings, tasks left
    out. Nobody is told: the sender sees it in `msg sent`. A task's place is not freed by it (msg_task)."""
    import sessions_msg_ring_due as ring_due  # call time: both sit above this part
    import sessions_msg_send as verbs
    numbers = list(dict.fromkeys(verbs._number(text) for text in ids))
    walk = verbs.user_view.process_walk() if given is None else None
    folder, project = verbs._places(root, env, given)
    lines: list[str] = []
    with verbs._writing(project) as conn:
        who = verbs._speaker(env, project, conn, walk, now, given)
        held = verbs.held_roles(conn, who)
        if numbers:
            messages = [_mine(conn, verbs, who, held, number) for number in numbers]
        else:
            messages = open_work(conn, who.member_id, now - BARE_LOOKS_BACK)
            tasks = [message.id for message in messages if msg_task.is_task(conn, message)]
            messages = [message for message in messages if message.id not in tasks]
            if tasks:
                lines.append(TASKS_LEFT.format(ids=_named(tasks)))
        closed = closings(conn, messages)
        finished = [message for message in messages if message.id not in closed and message.kind in WORK_KINDS]
        for message in finished:
            msg_store.log(conn, _stamp(now), who.member_id, DONE, {'id': message.id})
        lines[:0] = [WAS_DONE.format(id=message.id) for message in messages if message not in finished]
        if finished:
            lines.insert(0, MARKED.format(ids=_named([message.id for message in finished])))
        chat = msg_task.open_tasks(conn, now).get(who.member_id)
        placed = {number for number, _ in chat.tasks} if chat is not None else set()
        lines += [TASK_STAYS.format(id=message.id) for message in messages if message.id in placed]
        unread = msg_store.count_uncollected(conn, to_member=who.member_id) + sum(
            msg_store.count_uncollected(conn, to_role=role) for role in held)
    if given is None:  # Sinter's server starts nothing that outlives its call
        ring_due.kick(folder, project, env, now)
    print('\n'.join([*(lines or [NOTHING_OPEN]), *([UNREAD_LEFT.format(count=unread)] if unread else [])]))
    return 0


def _mine(conn: Connection, verbs, who, held: Sequence[str], number: int) -> msg_store.Message:
    """The message, for its reader alone; another's reads as a missing one."""
    message = msg_store.message(conn, number)
    if message is None or not (message.collected_by == who.member_id or verbs._receives(who, held, message)):
        raise Refusal(verbs.NO_MESSAGE.format(id=number))
    if message.collected_at is None:
        raise Refusal(NOT_READ.format(id=number))
    if message.collected_by != who.member_id and message.kind in WORK_KINDS:  # any other is done when read
        raise Refusal(READ_BY_ANOTHER.format(id=number))
    return message
