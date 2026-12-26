"""What else a building role's move does: a Codex chat's unfinished tasks become the role's as it leaves, and the
coordinator hears who holds the role, in one note. Called inside the seat verbs' own write, after the work has moved.
Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

import role_note_text as note_text
import sessions_msg_members as members
import sessions_msg_store as msg_store
import sessions_msg_task as msg_task
import sessions_notes_store as notes_store
import sessions_role_private as private
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from sessions_base import _parse_moment, _plural, grant_job_ids
from sessions_command_words import command_word
from sessions_coordination import plan_items
from sessions_role_codex import SeatCaller
from sessions_role_private import Shown
from sessions_seat import CLAUDE, outside_seat, Seated
from sessions_seat_tell import tell_coordinator, why_untold, WITHHELD
from sessions_sender_check import is_sender_title, title_for
from sessions_tagged import LIVE_PLAN

ROLE_WORK = 'role work'  # role_log: one change by the Codex chat that holds the role, ids alone
DONE_THERE = note_text.DONE_THERE  # the line in the list before a move too
INTO_HISTORY, NOTHING, NEW_JOB = 'history', 'nothing', 'new'  # what becomes of a task
SAID = {INTO_HISTORY: 'Task m{id}, unfinished: its text goes into the history of {jobs}',
        NOTHING: 'Task m{id}, unfinished: it names only {jobs}, closed since it was sent, so nothing is made of it',
        NEW_JOB: 'Task m{id}, unfinished: becomes {made}'}
A_NEW_JOB = 'a new job'
# No chat's name in these: one the project keeps private would hide the job for good. A job's origin_name has it
FROM_TASK = 'Task m{id} from the coordinator{sender}, given to the Codex chat {chat} at {at} and not finished there'
NO_TEXT_TITLE = 'Task m{id} from the coordinator, its text already deleted'
NO_TEXT = 'a message is deleted {days} days after its chat read it. Ask the coordinator what it was, or drop this.'
ITS_JOB = 'the job of m{id}'
CLAIMED_BY = '{chat} claimed {role} by itself. Its proof: {proof}.'
PROOFS = {members.WALK: 'its own process',
          members.ENV_ONLY: 'weaker proof, its chat id alone, no process of it was seen'}
NOT_SHOWN = 'Not shown to it, for a private name: {ids}: ' + private.NOBODY_ELSE
PLAN_WAITS = 'Plan items that wait: {items}. A Codex chat gets no grant: give them by task message.'
HOLDS = '{chat} holds {role} now.'
ENDED, ENDED_BEFORE = ' ended at the switch', 'An earlier switch ended '
ITS_GRANT = r'its grant(?: \(\d+ tasks?\))?'  # as grant_text words it
GRANT_ENDED = re.compile(rf'(?i:({ITS_GRANT})){ENDED}|{ENDED_BEFORE}({ITS_GRANT})')  # in a note nobody has read yet
TOLD = 'The coordinator has a note about it.'
NOBODY_TOLD = 'No other chat coordinates here: nobody was told.'


# -- unfinished tasks, as the role leaves the chat -------------------------------------------------------------------

@dataclass(frozen=True)
class Outcome:
    """What the move makes of one unfinished task."""
    task: msg_task.Task
    way: str  # INTO_HISTORY, NOTHING or NEW_JOB
    jobs: tuple[int, ...]  # the jobs its text names
    title: str  # a new job's
    text: str  # what is written: the task whole, with its number

    def line(self, made: str = A_NEW_JOB) -> str:
        """Ids alone, unless `made` says more."""
        return SAID[self.way].format(id=self.task.id, jobs=work.handles(self.jobs), made=made)


def leaving_chat(conn: store.Connection, role: str, source: int) -> str | None:
    """The Codex chat, a gone one too, that the work leaves; with the work on the shelf, the one the seat leaves."""
    seat = roles.binding(conn, role)
    chat = (msg_store.chat_member(conn, store.conversation_of(conn, source) or '') if work.is_codex_row(conn, source)
            else msg_store.holder_chat(conn, role, seat.holder) if seat is not None else None)
    return chat.member_id if chat is not None else None


def outcomes(conn: store.Connection, chat: str | None, role: str, moving: Collection[int]) -> tuple[Outcome, ...]:
    """What tasks_to_role would do now. Reads only."""
    if chat is None or msg_store.chat_member(conn, chat) is None:
        return ()
    row = store.key_of(conn, chat)
    rows, own, made = {row, work.shelf_row(conn, role)}, work.own_jobs(conn, row) if row is not None else frozenset(), []
    for task in msg_task.unfinished_tasks(conn, chat):
        body = task.body or ''
        jobs = tuple(sorted(grant_job_ids(body)))
        if jobs and own.issuperset(jobs):  # about the chat's own work: it stays with the chat
            continue
        way = (INTO_HISTORY if len(jobs) == 1 and jobs[0] in moving
               else NOTHING if jobs and all(_closed_since(conn, number, rows, task.created_at) for number in jobs)
               else NEW_JOB)
        sender = _sender_chat(conn, task)
        named = FROM_TASK.format(id=task.id, sender=f' {sender}' if sender is not None else '', chat=chat, at=task.created_at)
        text = f'{named}:\n{body}' if body else f'{named}: {NO_TEXT.format(days=msg_store.MSG_BODY_DAYS)}'
        title = title_for(body) if body else NO_TEXT_TITLE.format(id=task.id)
        made.append(Outcome(task, way, jobs, title, text))
    return tuple(made)


def _sender_row(conn: store.Connection, task: msg_task.Task) -> int | None:
    row = int(task.from_member) if task.from_member.isdecimal() else None
    return row if row is not None and store.conversation_of(conn, row) is not None else None


def _sender_chat(conn: store.Connection, task: msg_task.Task) -> str | None:
    """The chat of a coordinator outside Claude; None: a Claude one, whose row may be gone."""
    chat = msg_store.chat_member(conn, task.from_member)
    return chat.member_id if chat is not None else None


def _sender_name(conn: store.Connection, task: msg_task.Task) -> str:
    row = _sender_row(conn, task)
    return task.from_member if row is None else work.name_of(conn, row)


def _closed_since(conn: store.Connection, number: int, rows: Collection[int | None], sent: str) -> bool:
    """Whether the job was the role's, on its chat's row or the shelf, and closed after `sent`: the task was done."""
    found = conn.execute('SELECT owner, closed_at FROM jobs WHERE id = ?', (number,)).fetchone()
    if found is None or found['owner'] not in rows:
        return False
    closed, asked = _parse_moment(found['closed_at']), _parse_moment(sent)
    return closed is not None and asked is not None and closed >= asked


def planned(conn: store.Connection, move: work.WorkMove, chat: str | None,
            there: Shown | None) -> tuple[work.WorkMove, tuple[Outcome, ...]]:
    """`move` with the tasks it brings along: they count in the list a confirmation names, and a job that takes in a
    text the Codex chat of `there` may not read does not become its current one."""
    going = outcomes(conn, chat, move.role, move.jobs)
    if going:
        listed = json.dumps([move.digest, [(each.task.id, each.way, each.jobs) for each in going]])
        move = dataclasses.replace(move, digest=hashlib.sha256(listed.encode()).hexdigest()[:8])
    return private.without_held(conn, move, there, _held(going, there)[0]), going


def _held(going: Collection[Outcome], there: Shown | None) -> tuple[frozenset[int], tuple[str, ...]]:
    """What the tasks make that `there` may not read: the jobs that take one in, and jobs not made yet."""
    held = [each for each in going if there is not None and each.way != NOTHING
            and (is_sender_title(each.title) or there.holds(each.title) or there.holds(each.text))]
    return (frozenset(each.jobs[0] for each in held if each.way == INTO_HISTORY),
            tuple(ITS_JOB.format(id=each.task.id) for each in held if each.way == NEW_JOB))


def hidden_lines(move: work.WorkMove, going: Collection[Outcome], there: Shown | None,
                 is_reader: bool) -> tuple[str, ...]:
    return private.hidden_lines(move, there, is_reader, *_held(going, there)) if there is not None else ()


def listed(going: Collection[Outcome], is_told_titles: bool) -> list[str]:
    """For the list before the move. `is_told_titles`: its reader is no outside chat."""
    return [each.line(f'{A_NEW_JOB}: {each.title}' if is_told_titles else A_NEW_JOB) for each in going]


def tasks_to_role(conn: store.Connection, chat: str, role: str, target: int, moving: Collection[int],
                  stamp: str) -> list[str]:
    """Each unfinished task of `chat` becomes the role's, on row `target`, in the open write: the lines to print. It is
    released, so a second move finds none."""
    lines, stamp = list[str](), work.stored_stamp(stamp)
    for each in outcomes(conn, chat, role, moving):  # read whole first: a log line written may drop old marks
        job = None
        if each.way == INTO_HISTORY:
            job = each.jobs[0]
            stage = conn.execute('SELECT stage FROM jobs WHERE id = ?', (job,)).fetchone()['stage']
            store.add_history(conn, job, stage, stamp, 'command', each.text)
        elif each.way == NEW_JOB:
            job = _new_job(conn, each, target, stamp)
        msg_store.collect(conn, [each.task.id], stamp, f'role:{role}')  # the chat's inbox never shows it again
        msg_store.log(conn, stamp, None, msg_task.RELEASED, {'id': each.task.id, 'role': role, 'job': job})
        lines.append(each.line(f'j{job}'))
    return lines


def _new_job(conn: store.Connection, each: Outcome, target: int, stamp: str) -> int:
    number = store.new_job(conn, target, each.title, 'intake', stamp, 'command', current=False, origin='queued',
                           text=each.text)
    row, chat = _sender_row(conn, each.task), _sender_chat(conn, each.task)
    conn.execute('UPDATE jobs SET origin_from = ?, origin_id = ?, origin_name = ?, owner_name = ? WHERE id = ?',
                 (row, store.conversation_of(conn, row) if row is not None else chat,
                  '' if chat is not None else _sender_name(conn, each.task),  # a name would make it a request (queued_by)
                  work.name_of(conn, target), number))
    return number


# -- what the chat did with the role's jobs ---------------------------------------------------------------------------

def done_there(conn: store.Connection, role: str, row: int) -> str:
    """What the chat on `row` closed, read and staged since another member last had the seat, by ids alone: a job closed
    by mistake is in no open list, so the next holder hears of it here, after a release taken back too. '': nothing."""
    with store.classified(conn.path):
        details = [json.loads(found['detail']) for found in conn.execute(
            "SELECT detail FROM role_log WHERE role = ? AND action = ? AND json_extract(detail, '$.row') = ? AND rowid > "
            "(SELECT COALESCE(MAX(rowid), 0) FROM role_log WHERE role = ? AND action IN ('claim', 'release', 'takeover') "
            'AND member_id NOT IN (SELECT member_id FROM role_members WHERE role = ? AND session_row = ?)) ORDER BY rowid',
            (role, ROLE_WORK, row, role, role, row))]
    closed = {detail['closed'] for detail in details if 'closed' in detail}
    with store.classified(conn.path):  # opened again since: the next holder finds it in the open list
        closed -= {number for number in closed if conn.execute(
            'SELECT 1 FROM jobs WHERE id = ? AND closed_at IS NULL', (number,)).fetchone() is not None}
    read = sorted({number for detail in details for number in detail.get('notes', ())})
    stages = {detail['job']: detail['stage'] for detail in details if 'stage' in detail}
    parts = [*([f'closed {work.handles(closed)}'] if closed else []),
             *([f"notes read {', '.join(f'n{number}' for number in read)}"] if read else []),
             *([f"stages set {', '.join(f'j{job} {stage}' for job, stage in sorted(stages.items()))}"] if stages else [])]
    return '; '.join(parts)


# -- the coordinator's note ------------------------------------------------------------------------------------------

def coordinator_row(conn: store.Connection, but_not: int | None) -> int | None:
    """The row of the chat that coordinates here; None: nobody, or `but_not` itself."""
    data = store.read_coordinator(conn) or {}
    row = store.key_of(conn, data['holder']) if data.get('holder') else None
    return None if row == but_not else row


def _as_sender(conn: store.Connection, row: int) -> tuple[str, str]:
    """The chat on `row` as a message names its sender, and its tool."""
    chat = msg_store.chat_member(conn, store.conversation_of(conn, row) or '')
    return (str(row), CLAUDE) if chat is None else (chat.member_id, chat.harness)


def _about_role(conn: store.Connection, row: int, role: str) -> list[sqlite3.Row]:
    """The coordinator's unread notes of who holds the role, whichever chat they are from: a newer one replaces them."""
    titles = {title.format(role=role) for title in (work.CLAIMED, work.SEATED)}
    return [found for found in notes_store.unread_notes(conn, (row,))
            if found['origin'] == 'notice' and found['title'] in titles]


def grant_text(detail: Mapping) -> str | None:
    """'its grant (2 tasks)' where the detail of a move names a grant that ends with so many tasks left; no number in
    an older row. None: no grant, or one used up."""
    if not detail.get('grants'):
        return None
    if 'grantCounts' not in detail:
        return 'its grant'
    left = sum(detail['grantCounts'])
    return f"its grant ({_plural(left, 'task')})" if left else None


def _grant_ended(conn: store.Connection, role: str, chat: int, older: Collection[sqlite3.Row]) -> str | None:
    """The note's sentence on the role's grant: one ended since the seat was last taken before this time. Else a note in
    `older` that says it goes unread now, so its word is passed on, unless the role is seen to have had a grant since.
    `chat`: the new holder's row; a Codex one is never granted."""
    again = '' if work.is_codex_row(conn, chat) else f": grant {command_word(role, f'role:{role}')}"
    seat = roles.binding(conn, role)
    with store.classified(conn.path):
        details = [json.loads(found['detail']) for found in conn.execute(
            'SELECT detail FROM role_log WHERE role = ? AND action = ? AND revision > (SELECT COALESCE(MAX(revision), '
            "-1) FROM role_log WHERE role = ? AND action IN ('claim', 'takeover') AND revision < ?) ORDER BY rowid DESC",
            (role, work.WORK_MOVED, role, seat.revision if seat is not None else 0))]
    if (grant := next(filter(None, map(grant_text, details)), None)) is not None:
        return grant.capitalize() + ENDED + (f'{again} when it should go on.' if again else '.')
    note, said = next(((found, said) for found in reversed(list(older)) if (said := GRANT_ENDED.search(found['text']))),
                      (None, None))
    if (note is None or said is None or any(detail.get('grants') for detail in details)
            or work.is_granted(conn, chat) or _started_since(conn, note)):
        return None
    return ENDED_BEFORE + (said[1] or said[2]).lower() + (f'{again} if it was not granted since.' if again else '.')


def _started_since(conn: store.Connection, note: sqlite3.Row) -> bool:
    """Whether the chat `note` names began a task under a grant after it. A finished grant leaves no other trace."""
    return conn.execute("SELECT 1 FROM starts WHERE session = ? AND started_by = 'grant' AND at > ?",
                        (note['origin_from'], note['created_at'])).fetchone() is not None


def _waiting(conn: store.Connection, chat: int, states: Collection[str]) -> list[str]:
    """The plan items in `states` on row `chat`, but one naming only jobs that are its own whatever role it holds."""
    own = work.own_jobs(conn, chat)
    return [item['id'] for item in plan_items(store.read_coordinator(conn) or {})
            if item['state'] in states and store.key_of(conn, item['sessionId']) == chat
            and not (grant_job_ids(item['tasks']) and grant_job_ids(item['tasks']) <= own)]


def _told_outside(conn: store.Connection, project: Path, seated: Seated, sender: str, tool: str, text: str,
                  plain: str, stamp: str) -> str:
    """The coordinator outside Claude told, and the line saying so, or who could not be told and why."""
    if tell_coordinator(conn, project, seated, sender, tool, text, plain, stamp) is not None:
        return TOLD
    return why_untold(conn, project, seated, sender) or NOBODY_TOLD


def tell_of_seat(conn: store.Connection, project: Path, role: str, holder: roles.Member, stamp: str,
                 before: str = '') -> str | None:
    """Who holds a building role after a claim or takeover, told to the coordinator in one note, and the line saying so.
    None: nothing it must know or do, or nobody to tell; an unread note naming another holder goes all the same.
    `before`: more to say, of a holder that never let go; with it the caller hears that nobody was told, too.
    A coordinator outside Claude has no notes: it gets the same words as a message."""
    seated = outside_seat(project, conn) if work.is_building(role) else None
    row = coordinator_row(conn, None) if seated is None and work.is_building(role) else None
    if row is None and seated is None:
        return NOBODY_TOLD if before else None
    chat, stamp = work.row_of(holder), work.stored_stamp(stamp)
    older = _about_role(conn, row, role) if row is not None else []
    overtaken = [found['id'] for found in older if found['origin_from'] != chat]
    if chat is None or chat == row:
        notes_store.mark_notes_read(conn, overtaken, stamp)
        return NOBODY_TOLD if before else None
    is_codex, ended = work.is_codex_row(conn, chat), _grant_ended(conn, role, chat, older)
    waiting = _waiting(conn, chat, LIVE_PLAN if is_codex else ('pending',))
    if not (before or ended or waiting or set(work.open_ids(conn, chat)) - work.own_jobs(conn, chat)):
        notes_store.mark_notes_read(conn, overtaken, stamp)
        return None
    name, shown, items = work.name_of(conn, chat), work.name_beside(conn, chat, role), ', '.join(waiting)
    said = [HOLDS.format(chat=name if shown == name else shown[0].upper() + shown[1:], role=role)]
    said += [ended] if ended else []
    if waiting and is_codex:
        said.append(PLAN_WAITS.format(items=items))
    elif waiting:
        said.append(f'{items} waits for it: the next advance grants it.' if len(waiting) == 1 else
                    f'{items} wait for it: the next advance grants them.')
    text = ' '.join(said) + (f'\n{before}' if before else '')
    if row is None:
        assert seated is not None  # one of the two is there, or nobody was to be told
        sender, tool = _as_sender(conn, chat)
        plain = HOLDS.format(chat=f'Chat {sender}', role='a role') + WITHHELD
        return _told_outside(conn, project, seated, sender, tool, text, plain, stamp)
    notes_store.mark_notes_read(conn, [found['id'] for found in older], stamp)
    notes_store.add_note(conn, row, work.SEATED.format(role=role), text, 'notice', 'notice', stamp, origin_from=chat,
                         origin_name=name)
    return TOLD


def tell_of_claim(conn: store.Connection, project: Path, role: str, asker: SeatCaller, reads: Shown, stamp: str) -> str:
    """A Codex chat's claim told to the coordinator in one note, and the line saying so. The newer note takes the place
    of the unread ones: claims and releases in a row leave one, and the role's log has them all. A coordinator outside
    Claude gets a message each time."""
    seated, chat = outside_seat(project, conn), asker.row
    row = coordinator_row(conn, chat) if seated is None else None
    if chat is None or row is None and seated is None:
        return NOBODY_TOLD
    name, stamp = work.name_of(conn, chat), work.stored_stamp(stamp)
    older = _about_role(conn, row, role) if row is not None else []
    own = work.own_jobs(conn, chat)  # not the role's: no word of them
    ids = [*(f'j{number}' for number in sorted(reads.held_jobs(set(work.open_ids(conn, chat)) - own))),
           *(f'n{number}' for number in sorted(reads.held_notes(
               found['id'] for found in notes_store.unread_notes(conn, (chat,)) if found['job'] not in own)))]
    said = [CLAIMED_BY.format(chat=name, role=role, proof=PROOFS.get(asker.proof or '', asker.proof))]
    said += [NOT_SHOWN.format(ids=', '.join(ids), role=role).rstrip()] if ids else []
    said += [ended] if (ended := _grant_ended(conn, role, chat, older)) else []
    waiting = _waiting(conn, chat, LIVE_PLAN)
    said += [PLAN_WAITS.format(items=', '.join(waiting))] if waiting else []
    if row is None:
        assert seated is not None  # one of the two is there, or nobody was to be told
        sender, tool = _as_sender(conn, chat)
        plain = CLAIMED_BY.format(chat=sender, role='a role', proof=PROOFS.get(asker.proof or '', '?')) + WITHHELD
        return _told_outside(conn, project, seated, sender, tool, '\n'.join(said), plain, stamp)
    notes_store.mark_notes_read(conn, [found['id'] for found in older], stamp)
    notes_store.add_note(conn, row, work.CLAIMED.format(role=role), '\n'.join(said), 'notice', 'notice', stamp,
                         origin_from=chat, origin_name=name)
    return TOLD
