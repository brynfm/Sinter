"""`role work`: a Codex chat's own jobs, and those of the building role it holds, read and changed by that chat alone. Its
caller is proven as for a claim, again inside the write; what it reads passes the private-name check, and a job held back is a
number it neither reads nor changes. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import re
import sqlite3
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import role_identity as identity
import role_note_text as note_text
import sessions_fold
import sessions_handover
import sessions_msg_members as members
import sessions_next
import sessions_notes_store as notes_store
import sessions_role_codex as codex
import sessions_role_own as own_jobs
import sessions_role_private as private
import sessions_role_shelf as shelf
import sessions_role_standby as standby
import sessions_role_store as roles
import sessions_role_tasks as role_tasks
import sessions_role_work as work
import sessions_store as store
from sessions_base import _plural, JOB_HANDLE, LINE_MAX, _stamp, UNBUILT
from sessions_files import _reading, _writing
from sessions_role_codex import SeatCaller
from sessions_role_outside import HELD_BACK
from sessions_role_own import FROM_CHAT, OWN_OPEN_MAX
from sessions_role_private import Numbered, Shown
from sessions_sender_check import is_sender_title
from sessions_tagged import COORDINATOR_PREFIX

HISTORY_SHOWN = 12  # the last rows of a job's history
TITLE_SHOWN = 110
CLOSED_BY = 'role work'  # in the history of a job unfolded by the close
ONLY_CODEX = ('role work is for a Codex chat: its own jobs, and those of the role it holds. A Claude chat uses sessions.py jobs and sessions.py job '
              'jN; the user\'s terminal shows a role with role show.')
NO_LIST = 'No job is shown or changed here now. {why}'
BAD_JOB = 'That is no job: name one as j and its number, as role work lists them. Nothing changed.'
NEEDS_JOB = 'Name the job: role work jN --stage S, --current or --done. Nothing changed.'
NEW_ALONE = '--new makes a job: give its title and, if you like, --note, no job number. Nothing changed.'
ONE_CHANGE = 'One change at a time: --new, --stage, --current or --done. Nothing changed.'
NOTE_ALONE = '--note goes with --new, --stage, --current or --done. Nothing changed.'
NO_ROLE = 'You hold no role with a job list. Your own jobs: {count}'
LEFT_HERE = '{jobs} of {role} {were} left here. Not yours: the user, or the chat that holds {again}, moves {them}.'
LEFT_KEPT = '{jobs} of {role} {were} left here, and {again} is kept for this chat: claiming that role takes {them} along.'
# Where this chat's own claim is not possible: through Sinter's tool, in a linked worktree
LEFT_GIVEN = '{jobs} of {role} {were} left here, and {again} is kept for this chat: the user gives it to this chat, in their own terminal'
SOME_ROLE, THAT_ROLE = 'a role', 'that role'  # its name is not said where nobody can check it
LOOSE_NOTES = 'Unread, not shown: {ids}, on no job, maybe for the role that left jobs here. The user can look.'
OWN_HEADER = 'Your own, they stay with you:'
ADMIT_ONCE = ('. The user settles this once: hand over the code that {command} msg join --label "<a few words>" prints here, '
              'or run {command} msg trust on in their own terminal, in the project\'s folder; then join.')
CODE_SHOWN = '. Show the user the code msg join gave you; once that time is past, call msg join again.'
CHANGED = 'The role this chat holds changed meanwhile. Nothing changed: run role work again.'
TITLE_BLANK = 'The title is blank. Nothing changed.'
TITLE_LONG = 'Keep the title to one line of {most} characters; this one is {size}. Nothing changed.'
TITLE_PRIVATE = 'The title holds a name this project keeps private: say it without the name. Nothing changed.'
TITLE_SENDER = 'That title is one Sinter gives to outside work: use other words. Nothing changed.'
FULL = 'You have {count} open jobs of your own, the most there may be: close one first. Nothing changed.'
FULL_ROLE = 'You made {count} jobs of {role} that are still open, the most there may be: close some first. Nothing changed.'
MADE = 'Made j{id}, {whose}, at intake: {title}'
THERE = 'j{id} has that name already, no second one is made: {title}'
IS_CURRENT = 'It is your current job.'
OPENED = 'j{id} is open again, at {stage}.'
NOT_ITS_CLOSE = 'j{id} is closed by {who}: only they open it again. Nothing changed.'
LEFT_CURRENT = ('A job that a role left here is the current one: none of yours becomes current until that role has its jobs '
                'back. Nothing changed.')
NOT_YOURS = 'j{id} is not open here, or not yours: role work lists what is. Nothing changed.'
OWN_HELD = 'j{id} is held back, for a private name: ' + private.OWN_WAY + 'Nothing changed.'
OWN_UNLISTED = 'j{id} is held back: another chat wrote there too. ' + private.LIST_MISSING + ' Nothing changed.'
OWN_NOT_BUILT = 'j{id} is at {stage}, not built. Done all the same: say why with --note. Nothing changed.'
NOTE_BLANK = 'The note is blank. Nothing changed.'
NOTE_LONG = 'Keep the note to one line of {most} characters; this one is {size}. Nothing changed.'
NOTE_PRIVATE = 'The note holds a name this project keeps private: say it without the name. Nothing changed.'
NOT_ITS = 'j{id} is not open here, or not with {role}: role work lists what is. Nothing changed.'
HELD_JOB = 'j{id} is held back, for a private name: ' + private.NOBODY_ELSE + 'Nothing changed.'
NOT_BUILT = ('j{id} is at {stage}: designed, not built, so not done. Built after all: role work j{id} --stage build, then '
             '--done. Nothing changed.')
WAITS_COUNTED = 'Ended {count} on you: each chat that waited has a notice in its backlog.'
SENDER_COUNTED = 'Who sent it has a note with your line.'
SENDER_TOLD = 'j{id} is done'  # the title of the note to who sent the job
ONE_JOB = 'One job: role work jN'
WAITS_ON = 'waits on {on} for: {job}; then: {then}'
OWN_OPTIONS = re.compile(r'--(?=(?:new|stage|current|done|note)\b)')  # a user's command in the same text keeps its own
MOVES_LEFT_OUT = '  ({count} of the role left out of the history)'


class NotDone(Exception):
    """Why nothing is changed, for the one place that logs and says it."""


@dataclass(frozen=True)
class Turn:
    """One command's caller on one connection: the role it holds ('': none), its own jobs, closed ones too."""
    conn: store.Connection
    role: str
    asker: SeatCaller
    own: frozenset[int]
    reads: Shown  # the check of the role's jobs
    own_reads: Shown  # of its own: the same one, but where the main tree has no list
    chats: frozenset[str]  # every id this chat has had
    user_command: str | None  # how the user runs sessions.py, where this chat cannot claim a role itself

    @property
    def is_unlisted(self) -> bool:
        """No list says which names are private: no chat or role is named."""
        return self.own_reads is not self.reads

    @property
    def row(self) -> int:
        assert self.asker.row is not None  # only a job found, or one just made, leads here
        return self.asker.row

    def reader(self, number: int | None) -> Shown:
        return self.own_reads if number in self.own or not self.role else self.reads

    def refusal(self, number: int | None, is_list: bool) -> str | None:
        """Why the command goes no further; for the list, only where nothing at all may be shown."""
        if (said := self.asker.refusal) is not None:
            return said.numbers if self.role and self.is_unlisted and isinstance(said, Numbered) else said
        if self.own_reads.unchecked is not None:
            return _no_list(self.own_reads)
        if not self.role or number in self.own or is_list and self.open_own():
            return None
        return _no_list(self.reads)

    def open_own(self) -> list[int]:
        return own_jobs.open_own(self.conn, self.asker.row) if self.asker.row is not None else []


def _turn(speech: codex.Speech, root: Path, project: Path, conn: store.Connection, env: Mapping[str, str],
          walk: list[identity.Proc] | None, is_linked: bool, given: members.ChatHash | None) -> Turn:
    role, asker = codex.codex_worker(env, project, conn, walk, given)
    if asker.refusal is not None and given is not None:
        asker = replace(asker, refusal=_for_tool(asker.refusal, root))
    elif asker.refusal is not None and members.is_unadmitted(asker.refusal.partition(':')[0]):
        asker = replace(asker, refusal=Numbered(
            asker.refusal + ADMIT_ONCE.format(command=members.script_command(root)),
            asker.refusal.partition(': ')[0] + ADMIT_ONCE.format(command='sessions.py')))
    reads = speech.private(conn, for_codex=True)
    kept = work.own_jobs(conn, asker.row) if asker.row is not None else frozenset()
    chats = own_jobs.thread_ids(conn, asker.chat) if asker.chat is not None else frozenset()
    return Turn(conn, role, asker, kept, reads, private.of_own(reads, chats), chats,
                members.script_command(root) if is_linked or given is not None else None)


def _for_tool(refusal: str, root: Path) -> Numbered:
    """A refusal as Sinter's tool says it: the chat's next step is a verb of that tool, the user's a whole command."""
    if members.is_unadmitted(refusal):
        return Numbered(refusal if refusal == members.NOT_MEMBER_TOOL else refusal + CODE_SHOWN)
    unnamed = refusal.numbers if isinstance(refusal, Numbered) else codex.REFUSED_UNSHOWN
    return Numbered(refusal.replace('sessions.py ', f'{members.script_command(root)} '), unnamed)


def _refuse(speech: codex.Speech, text: str, given: members.ChatHash | None, by: Shown | None = None) -> int:
    """Every refusal of this verb. Sinter's tool takes its options by name, without dashes; none holds a title or note."""
    if given is not None:
        text = Numbered(*(OWN_OPTIONS.sub('', said) for said in (text, text.numbers))) if isinstance(
            text, Numbered) else OWN_OPTIONS.sub('', text)
    return speech.refuse(text, by=by)


def run_work(root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime, *,
             is_linked: bool = False, given: members.ChatHash | None = None) -> int:
    """`is_linked`: asked in a linked worktree. `given`: the chat Sinter's server for Codex names; `env` and the programs above are not asked who calls."""
    with codex.speaking(root, project, env, '', given) as speech:  # no role is named: only a building one is ever reached
        walk = identity.read_walk() if given is None else None
        with _reading(project) as conn:
            if given is None:
                caller = identity.resolve(env, project, walk, conn)
                speech.meets(caller)
                if not codex.asks(env, caller):
                    return speech.refuse(ONLY_CODEX)
            if conn is None:
                why = ONLY_CODEX if given is None else Numbered(members.no_store(root, env, given))
                return _refuse(speech, why, given)
            turn = _turn(speech, root, project, conn, env, walk, is_linked, given)
            by, role = turn.own_reads, turn.role
            is_read = not (args.stage or args.current or args.done or args.note is not None or args.new is not None)
            is_bare, seen = is_read and not args.job, list[str]()
            if is_bare and (refusal := turn.refusal(None, is_list=True)) is not None:
                return _refuse(speech, refusal, given, by)
            if is_read:
                seen, to_mark = _seen(turn, args)
                if seen and not to_mark:  # nothing to write, no write lock
                    speech.say(*seen, by=by)
                    return 0
        try:
            number = None if is_bare else _job_number(args)
        except NotDone as refused:
            return _refuse(speech, refused.args[0], given, by)
        try:
            return _written(speech, root, project, args, env, walk, number, role, _stamp(now), is_linked, given)
        except (store.StoreReadOnly, PermissionError):  # a sandbox that only reads: what it asked for, its notes unread
            if seen:
                speech.say(*seen, by=by)
            raise


def _written(speech: codex.Speech, root: Path, project: Path, args: argparse.Namespace, env: Mapping[str, str],
             walk: list[identity.Proc] | None, number: int | None, role: str, stamp: str,
             is_linked: bool, given: members.ChatHash | None) -> int:
    """The command in one write, what it says after it. `number` None: the list, or a new job. `role`: as the read had
    it; another one now decides whose the jobs are, so nothing is done."""
    with _writing(project) as conn:
        turn = _turn(speech, root, project, conn, env, walk, is_linked, given)
        asker, by = turn.asker, turn.own_reads
        try:
            if (refusal := turn.refusal(number, is_list=number is None and args.new is None)) is not None:
                raise NotDone(refusal)
            if turn.role != role:
                raise NotDone(CHANGED)
            if args.new is not None:
                said = _new(turn, args, stamp)
            elif number is None:
                said = _list_read(turn, stamp)
            else:
                said = _on_job(turn, number, args, stamp)
        except NotDone as refused:
            if turn.role and number not in turn.own:
                roles.log(conn, stamp, turn.role, _revision(conn, turn.role), asker.member, 'role work refused',
                          {'refusal': str(refused), 'job': number, **asker.log_proof()})
            return _refuse(speech, refused.args[0], given, by)
    speech.say(*said, by=by)
    return 0


def _no_list(reads: Shown) -> Numbered | None:
    return None if reads.unchecked is None else Numbered(NO_LIST.format(why=reads.unchecked))


def _revision(conn: store.Connection, role: str) -> int:
    seat = roles.binding(conn, role)
    return seat.revision if seat is not None else 0


def _job_number(args: argparse.Namespace) -> int | None:
    """The job named, None with --new, once the words fit together; nothing stored is read."""
    if sum(map(bool, (args.new is not None, args.stage, args.current, args.done))) > 1:  # a shell's parser saw to it
        raise NotDone(ONE_CHANGE)
    if args.new is not None:
        if args.job is not None:
            raise NotDone(NEW_ALONE)
        return None
    is_change = bool(args.stage or args.current or args.done)
    if args.note is not None and not is_change:
        raise NotDone(NOTE_ALONE)
    if args.job is None:
        raise NotDone(NEEDS_JOB)
    found = JOB_HANDLE.fullmatch(args.job.strip())
    if found is None:
        raise NotDone(BAD_JOB)
    return int(found.group(1))


# -- what it reads ---------------------------------------------------------------------------------------------------

def _seen(turn: Turn, args: argparse.Namespace) -> tuple[list[str], list[int]]:
    """The list or the one job as the first read has it, and the notes to mark read. Nothing: refused, which the write
    says and logs."""
    if not args.job:
        return _listed(turn)
    try:
        number = _job_number(args)
        if number is None or turn.refusal(number, is_list=False) is not None:
            return [], []
        return _shown_whole(turn, _its_job(turn, number))
    except NotDone:
        return [], []


def _its_job(turn: Turn, number: int, closed_too: bool = False) -> sqlite3.Row:
    """An open job of the caller's; `closed_too`: a closed one of its own as well."""
    found, is_own = store.job(turn.conn, number), number in turn.own  # outside work not cleared reads as missing
    if (found is None or found['owner'] != turn.asker.row or not (is_own or turn.role)
            or found['closed_at'] is not None and not (closed_too and is_own)):
        raise NotDone((NOT_ITS if turn.role else NOT_YOURS).format(id=number, role=turn.role))
    if turn.reader(number).held_jobs((number,)):
        raise NotDone(Numbered((HELD_JOB if not is_own else OWN_UNLISTED if turn.is_unlisted else
                                OWN_HELD).format(id=number, role=turn.role)))
    return found


def _job_lines(jobs: list[sqlite3.Row], held: frozenset[int], tells_stage: bool = False) -> list[str]:
    return [f"  j{job['id']} {HELD_BACK}" + (f" ({job['stage']})" if tells_stage else '') if job['id'] in held else
            f"  j{job['id']} {_short(job['title'])} ({_where(job)})" for job in jobs]


def _listed(turn: Turn) -> tuple[list[str], list[int]]:
    """Open jobs and unread notes; and the notes shown whole here, to be marked read: those on no job, or on one closed
    or moved since, which no other form shows. An open job's own notes wait for the job shown whole."""
    conn, role, reads, own_reads, row = turn.conn, turn.role, turn.reads, turn.own_reads, turn.asker.row
    if row is None:
        return [NO_ROLE.format(count=shelf.count_text([]))], []
    is_unlisted = turn.is_unlisted
    on_row = store.open_jobs(conn, row)
    mine = [job for job in on_row if job['id'] in turn.own]
    others = [job for job in on_row if job['id'] not in turn.own]
    jobs = others if role and not is_unlisted else []
    held, held_mine = reads.held_jobs(job['id'] for job in jobs), own_reads.held_jobs(job['id'] for job in mine)
    if not role:
        lines = [NO_ROLE.format(count=shelf.count_text([job['id'] for job in mine]))]
        lines += [*_job_lines(mine, held_mine, is_unlisted), *_left_lines(turn, row, bool(others))]
    else:
        lines = ([str(_no_list(reads))] if is_unlisted else
                 [f"{role}: {shelf.count_text([job['id'] for job in jobs])}", *_job_lines(jobs, held),
                  *_wait_lines(conn, row)])
        lines += [OWN_HEADER, *_job_lines(mine, held_mine, is_unlisted)] if mine else []
    # A note on no job is the role's; without one it is the chat's, unless a role's jobs were left here
    loose = not is_unlisted if role else not others
    notes = [found for found in notes_store.unread_notes(conn, (row,))
             if found['job'] in turn.own or (loose and (role or found['job'] is None))]
    held_notes = {found['id'] for found in notes if turn.reader(found['job']).held_notes((found['id'],))}
    lines += ['unread notes:'] if notes else []
    places, open_here = {}, {job['id'] for job in [*jobs, *mine]}
    for found in notes:
        on_job = f" on j{found['job']}" if found['job'] is not None else ''
        if found['id'] in held_notes:
            lines.append(f"  n{found['id']}{on_job} {HELD_BACK}")
            continue
        if found['job'] in open_here:
            lines.append(f"  n{found['id']}{on_job} {_short(found['title'])}")
            continue
        block = [f"  n{found['id']}{on_job} {note_text.one_line(found['title'])}", *_block(found['text'])]
        places[found['id']] = (len(lines), len(lines) + len(block))
        lines += block
    of_own = {found['id'] for found in notes if found['job'] in turn.own or not role}
    for said_of, numbers, note_ids in ((private.HIDDEN_HERE, held, held_notes - of_own),
                                       (private.OWN_UNLISTED if is_unlisted else private.OWN_HIDDEN, held_mine,
                                        held_notes & of_own)):
        ids = [*(f'j{number}' for number in sorted(numbers)), *(f'n{number}' for number in sorted(note_ids))]
        if ids:
            lines.append(Numbered(said_of.format(ids=', '.join(ids), role=role).strip()))
    lines += [ONE_JOB] if jobs or mine else []
    said = own_reads.lines(lines)
    return said, _whole(places, lines, said)


def _left_lines(turn: Turn, row: int, has_others: bool) -> list[str]:
    """What an older copy left on the chat's row, for a chat that can move none of it."""
    lines = []
    if (left := codex.left_here(turn.conn, row)) is not None:
        role, jobs, member_id = left
        is_one = len(jobs) == 1
        line = (LEFT_HERE if member_id is None else LEFT_KEPT if turn.user_command is None else LEFT_GIVEN).format
        said, unnamed = (line(jobs=shelf.count_text(jobs), role=first, again=again, were='was' if is_one else 'were',
                              them='it' if is_one else 'them')
                         for first, again in ((role, role), (SOME_ROLE, THAT_ROLE)))
        if member_id is not None and turn.user_command is not None:
            said += f': {turn.user_command} role claim {role} --takeover --to {member_id}'
        lines.append(unnamed if turn.is_unlisted else Numbered(said, unnamed))
    loose = [f"n{found['id']}" for found in notes_store.unread_notes(turn.conn, (row,)) if found['job'] is None]
    if has_others and loose:
        lines.append(LOOSE_NOTES.format(ids=', '.join(loose)))
    return lines


def _wait_lines(conn: store.Connection, row: int) -> list[str]:
    """What the chat itself waits for: a wait comes along with the role, and no listing shows this chat its own."""
    found = conn.execute('SELECT on_name, job, then_text FROM waits WHERE session = ?', (row,)).fetchone()
    return [] if found is None else ['  ' + note_text.one_line(WAITS_ON.format(
        on=found['on_name'], job=found['job'], then=found['then_text']))]


def _whole(places: Mapping[int, tuple[int, int]], lines: list[str], said: list[str]) -> list[int]:
    """The notes whose lines, from and to by `places`, are all said: one next to a held-back line may go with it."""
    return [note for note, (start, end) in places.items() if said[start:end] == lines[start:end]]


def _short(title: object) -> str:
    return textwrap.shorten(note_text.one_line(title), TITLE_SHOWN, placeholder=' ...')


def _where(job: sqlite3.Row) -> str:
    return ('current, ' if job['current'] else 'set aside, ' if job['set_aside'] else '') + job['stage']


def _block(text: object) -> list[str]:
    """A stored text, its lines kept, each clean."""
    return [f'    {note_text.one_line(line)}' for line in str(text or '').splitlines()]


def _shown_whole(turn: Turn, found: sqlite3.Row) -> tuple[list[str], list[int]]:
    """The job, its last history lines, its notes; and the row's own notes to be marked read, those shown whole alone."""
    conn, row, number = turn.conn, turn.row, found['id']
    reads = turn.reader(number)
    lines = [f"j{number} {note_text.one_line(found['title'])}", f'  {_where(found)}']
    lines += [f"  from {note_text.one_line(found['origin_name'])}"] if found['origin_name'] else []
    lines += [f"  plan: {note_text.one_line(found['plan_file'])}"] if found['plan_file'] else []
    if under := sessions_fold.folded_ids(conn, number):
        lines.append(f'  folded under it, still open: {work.handles(under)}')
    if (into := sessions_fold.open_folds(conn).get(number)) is not None:
        lines.append(f'  folded under j{into}')
    lines += ['text:', *_block(found['text'])] if found['text'] else []
    past = store.history(conn, number)
    own = [line for line in past if not private.is_move_line(line)]
    lines += _history_lines(own[-HISTORY_SHOWN:], reads)
    if moves := len(past) - len(own):  # each move of the role writes one: they would push the job's own out
        lines.append(MOVES_LEFT_OUT.format(count=f"{moves} move{'' if moves == 1 else 's'}"))
    places = {}
    for note in notes_store.notes_on_job(conn, number):
        if reads.held_notes((note['id'],)):  # only a job of its own is shown beside one
            lines.append(f"n{note['id']} {HELD_BACK}")
            continue
        block = [f"n{note['id']} {note_text.one_line(note['title'])}", *_block(note['text'])]
        if note['owner'] == row and note['read_at'] is None:
            places[note['id']] = (len(lines), len(lines) + len(block))
        lines += block
    said = reads.lines(lines)
    return said, _whole(places, lines, said)


def _history_lines(rows: list[sqlite3.Row], reads: Shown) -> list[str]:
    """The notes are checked together, before a date stands between two parts of a name."""
    parts = [(row, note_text.one_line(line)) for row in rows for line in (row['note'] or '').splitlines() or ['']]
    said = reads.lines([part for _, part in parts])
    if len(said) != len(parts):  # held back whole
        return ['history:', *(f'  {line}' for line in said)] if parts else []
    lines, last = ['history:'] if parts else [], None
    for (row, _), part in zip(parts, said):
        lead = f"{note_text.short_moment(row['at'])} {row['stage']}: " if row is not last else '  '
        lines.append(f'  {lead}{part}'.rstrip())
        last = row
    return lines


# -- what it changes -------------------------------------------------------------------------------------------------

def _list_read(turn: Turn, stamp: str) -> list[str]:
    """The list as it stands in the open write, its notes marked read, and the row in the role's log: none for a note of
    the chat's own."""
    said, read = _listed(turn)
    if read:
        roles_own = [number for number in read if (note := notes_store.note(turn.conn, number)) is not None
                     and note['job'] not in turn.own]
        notes_store.mark_notes_read(turn.conn, read, stamp, by=turn.row)
        if turn.role and roles_own:
            _log_work(turn, {'notes': roles_own}, stamp)
    return said


def _log_work(turn: Turn, detail: Mapping[str, object], stamp: str) -> None:
    roles.log(turn.conn, stamp, turn.role, _revision(turn.conn, turn.role), turn.asker.member, role_tasks.ROLE_WORK,
              {**detail, 'row': turn.asker.row, **turn.asker.log_proof()})


def _new(turn: Turn, args: argparse.Namespace, stamp: str) -> list[str]:
    """A job made at intake, or the open one of that name on the same side made current. NotDone comes before any
    write."""
    conn, role, row, chat = turn.conn, turn.role, turn.asker.row, turn.asker.chat
    assert chat is not None  # codex_worker proved it
    reads, title = turn.reader(None), ' '.join(note_text.one_line(args.new).split())
    if not title:
        raise NotDone(TITLE_BLANK)
    if reads.holds(args.new) or reads.holds(title):
        raise NotDone(Numbered(TITLE_PRIVATE))
    if len(title) > LINE_MAX:
        raise NotDone(TITLE_LONG.format(most=LINE_MAX, size=len(title)))
    if is_sender_title(title):
        raise NotDone(TITLE_SENDER)
    line = _note_line(args.note, chat, reads) if args.note is not None else ''
    side = [job for job in (store.open_jobs(conn, row) if row is not None else []) if (job['id'] in turn.own) != bool(role)]
    held = reads.held_jobs(job['id'] for job in side)
    there = sessions_next.job_named(title, [dict(job) for job in side if job['id'] not in held])
    if there is None and not role and len(side) >= OWN_OPEN_MAX:
        raise NotDone(FULL.format(count=len(side)))
    if there is None and role and row is not None and (
            count := len(own_jobs.made_there(conn, row, turn.chats))) >= OWN_OPEN_MAX:
        raise NotDone(FULL_ROLE.format(count=count, role=role))
    if row is None or not role:
        row = codex.chat_row(conn, chat, stamp)
    if there is not None:
        found = store.job(conn, there)
        assert found is not None
        said = [THERE.format(id=there, title=_short(found['title']))]
        if not _is_left_current(turn):
            store.make_current(conn, there, stamp)
            said.append(IS_CURRENT)
        _add_line(conn, there, line, stamp)
        if role:
            _log_work(turn, {'job': there, 'current': there}, stamp)
        return said
    number = store.new_job(conn, row, title, 'intake', stamp, 'session', current=False)
    store.add_history(conn, number, 'intake', stamp, 'session', FROM_CHAT.format(chat=chat) + own_jobs.MADE)
    _add_line(conn, number, line, stamp)
    if not role:
        work.set_own_jobs(conn, row, work.own_jobs(conn, row) | {number})
    said = [MADE.format(id=number, whose=f"{role}'s" if role else 'your own', title=_short(title))]
    if conn.execute('SELECT 1 FROM jobs WHERE owner = ? AND current = 1', (row,)).fetchone() is None:
        store.make_current(conn, number, stamp)
        said.append(IS_CURRENT)
    if role:
        _log_work(turn, {'job': number, 'made': number}, stamp)
    return said


def _is_left_current(turn: Turn) -> bool:
    """Whether the current job is one an older copy left here: not the chat's to set aside."""
    current = turn.conn.execute('SELECT id FROM jobs WHERE owner = ? AND current = 1', (turn.asker.row,)).fetchone()
    return not turn.role and current is not None and current['id'] not in turn.own


def _on_job(turn: Turn, number: int, args: argparse.Namespace, stamp: str) -> list[str]:
    """One job shown or changed in the open write, and its row in the role's log: none for one of the chat's own, whose
    history is the record. NotDone comes before any write."""
    conn, is_own = turn.conn, number in turn.own
    found = _its_job(turn, number, closed_too=bool(args.stage))
    chat = store.conversation_of(conn, turn.row) or ''
    line = _note_line(args.note, chat, turn.reader(number)) if args.note is not None else ''
    detail: dict[str, object] = {'job': number}
    if args.done:
        said = _close(turn, found, line, stamp)
        detail['closed'] = number
    elif args.stage and found['closed_at'] is not None:
        said = _open_again(turn, found, chat, args.stage, line, stamp)
    elif args.stage:
        if store.set_stage(conn, number, args.stage, stamp, 'session', line):
            said = [f'j{number} is at {args.stage}.']
            detail['stage'] = args.stage
        else:
            said = [f'j{number} was at {args.stage} already.']
            _add_line(conn, number, line, stamp)
    elif args.current:
        if _is_left_current(turn):
            raise NotDone(LEFT_CURRENT)
        store.make_current(conn, number, stamp)
        _add_line(conn, number, line, stamp)
        said = [f"j{number} is your current job: {_short(found['title'])}"]
        detail['current'] = number
    else:
        said, read = _shown_whole(turn, found)
        if not read:
            return said
        notes_store.mark_notes_read(conn, read, stamp, by=turn.row)
        detail['notes'] = read
    if not is_own:
        _log_work(turn, detail, stamp)
    return said


def _open_again(turn: Turn, found: sqlite3.Row, chat: str, stage: str, line: str, stamp: str) -> list[str]:
    """Only what the chat closed itself: another's close is a decision about its work."""
    conn, number = turn.conn, found['id']
    if not own_jobs.closed_itself(conn, found, chat):
        past = store.history(conn, number)
        by = past[-1]['note'] or '' if past else ''
        raise NotDone(NOT_ITS_CLOSE.format(id=number, who='the coordinator' if by.startswith(COORDINATOR_PREFIX) else
                                           'the user or the coordinator'))
    if (count := len(turn.open_own())) >= OWN_OPEN_MAX:
        raise NotDone(FULL.format(count=count))
    store.reopen_job(conn, number, stamp, 'session', make_current=False,
                     note=FROM_CHAT.format(chat=chat) + own_jobs.OPENED)
    if not store.set_stage(conn, number, stage, stamp, 'session', line):
        _add_line(conn, number, line, stamp)
    return [OPENED.format(id=number, stage=stage)]


def _note_line(given: str, chat: str, reads: Shown) -> str:
    text, lead = ' '.join(note_text.one_line(given).split()), FROM_CHAT.format(chat=chat)
    if not text:
        raise NotDone(NOTE_BLANK)
    if reads.holds(given) or reads.holds(text):
        raise NotDone(Numbered(NOTE_PRIVATE))
    if len(lead) + len(text) > LINE_MAX:
        raise NotDone(NOTE_LONG.format(most=LINE_MAX - len(lead), size=len(text)))
    return lead + text


def _add_line(conn: store.Connection, number: int, line: str, stamp: str) -> None:
    if line:
        stage = conn.execute('SELECT stage FROM jobs WHERE id = ?', (number,)).fetchone()['stage']
        store.add_history(conn, number, stage, stamp, 'session', line)


def _close(turn: Turn, found: sqlite3.Row, line: str, stamp: str) -> list[str]:
    """As another tool's `done`: what is folded under the job comes free, waits on the chat end, but for those that
    name other jobs of its alone."""
    conn, row, number, is_own = turn.conn, turn.row, found['id'], found['id'] in turn.own
    chat = store.conversation_of(conn, row) or ''
    if found['stage'] in UNBUILT and not (is_own and line):
        raise NotDone((OWN_NOT_BUILT if is_own else NOT_BUILT).format(id=number, stage=found['stage']))
    if found['current']:  # first, so that the store promotes none: it would take one held back
        store._set_current_aside(conn, row, stamp)
    if is_own:  # the record that the chat closed it itself
        line = line or FROM_CHAT.format(chat=chat) + own_jobs.CLOSED
    store.close_job(conn, number, 'done', stamp, 'session', line)
    said = [f"Closed j{number}: {_short(found['title'])}"]
    said += [Numbered(freed) for freed in sessions_fold.unfold_said(conn, number, CLOSED_BY, stamp, row)]
    if found['current']:
        jobs = work.open_ids(conn, row) if turn.role else turn.open_own()
        held = {each for each in jobs if turn.reader(each).held_jobs((each,))}
        after = work.next_current(conn, row, row, set(jobs) - held)
        if after is not None:
            store._make_current_row(conn, after, stamp)
        said.append(Numbered(f'Current: j{after}.' if after is not None else 'No current job.'))
    name = note_text.named_with_tool(work.name_of(conn, row), 'codex')
    if ended := sessions_handover.end_waits_on(conn, chat, name, number, stamp, still_open=work.open_ids(conn, row),
                                                      only_named=is_own):
        names = ', '.join(note_text.one_line(work.name_of(conn, waiter)) for waiter in ended)
        said.append(WAITS_COUNTED.format(count=_plural(len(ended), 'wait')) if turn.is_unlisted else
                    sessions_handover.WAITS_ENDED.format(names=names))
    if line and found['origin_from'] is not None and (to := standby.receiver(conn, found['origin_from'])) != row:
        notes_store.add_note(conn, to, SENDER_TOLD.format(id=number), line, 'notice', 'notice', stamp, origin_from=row,
                             origin_name=name)
        said.append(SENDER_COUNTED if turn.is_unlisted else
                    f'{note_text.one_line(work.name_of(conn, to))}, who sent it, has a note with your line.')
    return said
