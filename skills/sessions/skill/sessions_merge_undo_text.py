"""What merge --undo prints, the same for the dry run and the apply: what goes back, what stays and by which command it
still moves, what is only told. read_facts() reads the names and rows before the undo writes: afterwards a way out
would be worded for another state. Reads only. Part of sessions.py, one module per area."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import sessions_merge_back as back
import sessions_merge_back_jobs as jobs_back
import sessions_merge_between as between
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
from role_fence import ROLE_PREFIX
from sessions_base import _one_line, command_word, Refusal
from sessions_coordination import _plan_named, plan_items
from sessions_merge_apply import _manifest, _relative, _sha, BACKUP, RENAMES_KEPT
from sessions_merge_words import BY_ROLE, REOPEN, TO_CHAT, Words
from sessions_own_folder import own_folder

Line = tuple[str, str]  # what it says, the command that changes it ('' for none)

IN_CHAT = 'in {chat}: {command}'
NO_NAME = '{chat} comes back without a name ({reason}): reached by its id; its next command names it again'
OPEN_JOBS = '{chat}: open jobs {jobs}'
NO_CURRENT = '{chat}: it comes back with no current job; before the merge it was j{number}'
NAME_HELD = ('{chat} comes back without its name {name}: {holder}, which it was merged into, goes by it now, so a wait or a grant on '
             '{name} can reach that one. To give it the name: first, in {holder}, /rename <another name>, then this undo from '
             'its dry run')
MAKE_CURRENT = 'sessions.py job j{number} current'
CURRENT_GOES = '{holder}: its current job j{number} goes back; it has none then'
CLOSED_SINCE = '{chat}: {jobs} back closed, {how} since the merge ({said})'
NOT_LISTED = '{chat}: {jobs} not listed as finished: {reason}'
NEVER_OPENED = 'outside work that was dropped is never opened again'
AFTER = 'after the undo, in {chat}: {command}'
MADE_INTO = 'n{note} goes back to {chat}; j{number}, the job it was made into since, is with {holder}'
ROLE_JOBS = ('{holder} took the role {role} since the merge: {count} of the open jobs that go back count as its work. To '
             'leave one with the role')
TO_ROLE_KEY = 'sessions.py job j<N> --owner {role_key}'
NO_COMMAND = 'no command moves it'
READ_ALREADY = 'read already, stays: no command moves it'
PLACE_ENDS = "{holder}'s place in role {role} ends: the merge gave it"
PLACE_KEPT = '{holder} keeps its place in role {role}: {reason}'
QUEUE_NAMES = ("{count} had the merge's new name as queue name: the chat's own from before the merge get theirs back, any other "
               "the chat's name now, or its id's start")
LEAVE_ROLE = 'sessions.py role leave {role}'
SEAT_STAYS = '{holder} keeps the seat of role {role}, which {chat} held'
SEAT_KEPT_FOR = 'role {role}, kept for {chat} at the merge, is kept for {holder} now'
SEAT_ELSEWHERE = 'role {role}, which {chat} held or was kept for, moved since: no seat is given back'
# in one step: a chat claims a role only as its member and with no other role of this kind
TAKE_OVER = 'the user, in their own terminal: sessions.py role claim {role} --takeover --to {chat_key}'
STUCK_ON_IT = "{holder}'s stuck line holds j{number}, which goes back"
CLEAR_STUCK = 'sessions.py status --stuck ""'
NOTE_KEPT = "{holder} keeps its note as it reads now; before the merge: {note}"
SET_NOTE = 'sessions.py register --note "<what it handles>"'
FLAG_KEPT = '{holder} keeps its key flag as it is now'
FLAG_OFF = 'the user or the coordinator changes it with sessions.py key'
ROW_KEPT = '{holder} keeps, as the merge or work since left them: {what}'
ROW_WORDS = {'parent': 'the chat it is listed under', 'opened_state': 'how it was opened',
             'ask_last': 'its last question number'}
STILL_NAMES = '{what} {keys}: {reason}'
WAIT_TURNED = "{chat}'s wait on {source} names {holder} now"
WAIT_AGAIN = 'sessions.py wait --done, then sessions.py wait --on {chat_key} --job "<what>" --then "<next step>"'
WAIT_ENDED = "{holder}'s wait on {source} ended with the merge"
WAIT_LOST = "{source}'s wait on {on} is not brought back"
WAIT_ON = 'sessions.py wait --on {chat_key} --job "<what>" --then "<next step>"'
CARRIED = '{holder} carries it'
STUCK_TURNED = "{chat}'s stuck line on {source} names {holder} now"
STUCK_ON = 'sessions.py status --stuck "<what>" --on {chat_key}'
STUCK_LOST = "{source}'s stuck line is not brought back: {text}"
STUCK_AGAIN = 'sessions.py status --stuck "<what>" --on <user, blocked or a chat>'
PLAN_ITEM = 'plan item {item_id} of {holder} names jobs that go back: {jobs}'
PLAN_STAYS = 'plan item {item_id} stays with {holder}, as its jobs do: {jobs}'
PLAN_MOVE = "in the coordinator's chat: sessions.py plan drop {item_id}"
PLAN_ADD = ', then sessions.py plan add {chat_key} --count {count} --tasks "{handles}"'
NOT_RESTORED = ("not brought back: each chat's status line, usage, starts, running agents and triage stamp. With open jobs its next "
                'go may ask for a triage first: in that chat: sessions.py triage, then sessions.py triage done')
KEY_FLAG_LOST = "{chat}'s key flag is not brought back"
STILL_LOGGED = '{counted}: named a chat that goes back, name {holder} since the merge'
# NOT_TURNED_BACK's columns that no line of their own tells of
LOGGED_WORDS = {('msg_log', 'member_id'): 'message log line', ('job_links', 'by'): 'job link',
                ('chat_members', 'admitted_by'): 'admitted chat', ('chat_members', 'ended_by'): 'ended chat'}
ABSENT = 'the copy is from an older database (schema {schema}): of {names} it says nothing, so nothing of them goes back'
UNKNOWN_ROWS = ('{count} of the merge\'s first {seconds} s ({at}) or before that its copy lacks, or has with nobody or '
                'another chat: they stay with {holder}, though some may have been a merged chat\'s')
BETWEEN_ROWS = ('{count} written or given on while the merge ran ({at}), after its copy was made: they stay with {holder}, '
                'though some may have been a merged chat\'s')
UNKNOWN_KIND = '{what} {numbers} ({count})'
COPY_OLDER = 'the copy may be older than the merge: some of these are dated between its latest entry ({newest}) and the merge'
NO_NUMBERS = ('this merge kept no row numbers: whether its copy was exchanged, and which rows were written while it ran, role '
              'places included, cannot be told for sure')
COUNTS_LOWER = ('the database counts fewer rows now than this merge left (an earlier copy put in its place?): which {kinds} were '
                'written while the merge ran cannot be told for sure, they are listed by their times')
UNKNOWN_JOB = 'a job of these for a merged chat, its notes with it: after the undo, in {holder}: {command} (reopen a closed one first)'
UNKNOWN_LEAD = 'a lead of these for a merged chat: after the undo, in {holder}: {command}'
TO_A_CHAT, LEAD_TO_A_CHAT = 'sessions.py job j<N> --owner <chat>', 'sessions.py project p<N> --lead <chat>'
FILE_CHANGED = '{path}: changed since the merge, left to you; its text before the merge: {image}'
FILE_GONE = '{path}: not there now; its text before the merge: {image}'
FILE_AS_BEFORE = '{path}: reads as before the merge'
FILE_NOT_OPENED = '{path}: the record names no path of this project so: not opened, nor an earlier text of it'
FILES_NONE = 'none changed by the merge on record'
NO_FILE = 'the undo changes no file'
FILES_BY_HAND = '{no_file}: {count} the merge changed {are} listed at the end, to be put back by hand'
FILES_SINCE = ' ({count} of them changed again since)'

REFERENCE_WORDS = {
    ('jobs', 'origin_from'): ('who gave job', 'j'), ('notes', 'origin_from'): ('the sender of note', 'n'),
    ('notes', 'read_by'): ('the reader of note', 'n'), ('refused', 'target'): ('the receiver of refused message', ''),
    ('refused', 'sender'): ('the sender of refused message', ''), ('sessions', 'parent'): ('the opener of chat', ''),
    ('relayed_answers', 'session'): ('the chat of relayed answer', ''),
    ('relayed_answers', 'recorder'): ('the recorder of relayed answer', ''),
    ('messages', 'from_member'): ('the sender of message', 'm'), ('messages', 'to_member'): ('the receiver of message', 'm'),
    ('messages', 'collected_by'): ('the reader of message', 'm'), ('role_notes', 'written_by'): ('the writer of role note', ''),
    ('role_log', 'member_id'): ('the chat of role log line', ''), ('merges', 'target'): ('the chat of merge', ''),
    ('merged_sessions', 'target'): ('the chat of old name', ''), ('ask_log', 'session'): ('the log line of question', 'a'),
    ('role_members', 'member_id'): ('the place in role', '')}
HELD_WORDS = {('jobs', 'owner'): ('job', 'j'), ('notes', 'owner'): ('note', 'n'), ('projects', 'lead'): ('lead of', 'p'),
              ('asks', 'session'): ('question', 'a')}
KIND_WORDS = {'jobs': 'jobs', 'notes': 'notes', 'projects': 'project leads', 'messages': 'messages', 'asks': 'questions'}


@dataclass(frozen=True)
class Facts:
    """Names and rows as they are before the undo."""
    holder: str  # the target
    names: Mapping[int, str]  # a source's, by row
    chat_keys: Mapping[int, str]  # a source as a command takes it
    stages: Mapping[int, str]  # the open jobs that go back
    projects: Mapping[int, str]
    fixed_notes: Mapping[int, str]  # stay, and no command moves them: why
    made_ways: Mapping[int, str]  # by note: the command for the job it was made into
    seats: tuple[Line, ...]
    by_hand: tuple[Line, ...]
    still_logged: str  # LOGGED_WORDS' rows that go on naming the target, counted
    called: str  # what the target goes by, casefold: its title, else its row's name


@dataclass(frozen=True)
class Files:
    """The merge's file changes, for hands: the undo writes none."""
    lines: tuple[str, ...]
    as_left: int  # read as the merge left them
    since: int  # changed or gone since


# -- before the undo -------------------------------------------------------------------------------------------------

def read_facts(conn: store.Connection, before: back.Before, decided: jobs_back.Decided, record: store.MergeRecord,
               taken: Collection[str], called: str | None) -> Facts:
    """`called`: the target's title."""
    target = record.target
    words = Words(conn, before, target, taken)
    names = {source.row: words.shown(source.row) for source in before.sources}
    keys = {source.row: words.chat(source.row) for source in before.sources}
    with store.classified(conn.path):
        stages = {row['id']: row['stage'] for row in conn.execute('SELECT id, stage FROM jobs WHERE closed_at IS NULL')
                  if row['id'] in decided.jobs.back}
        projects = {row['id']: _one_line(row['name']) for row in conn.execute('SELECT id, name FROM projects')}
        by_hand = [*_waits(conn, before, record, names, keys, words), *_plan_lines(conn, before, decided, words, keys),
                   *((KEY_FLAG_LOST.format(chat=names[source.row]), FLAG_OFF) for source in before.sources
                     if source.key_flag is not None),
                   *([(STUCK_ON_IT.format(holder=words.holder, number=decided.stuck_job),
                       IN_CHAT.format(chat=words.holder, command=CLEAR_STUCK))] if decided.stuck_job is not None else [])]
        return Facts(words.holder, names, keys, stages, projects, _fixed_notes(conn, before, decided, target),
                     {note: _made_way(conn, decided, words, note, made) for note, made in decided.made_jobs.items()},
                     tuple(_seats(conn, before, target, names, keys, words.holder)), tuple(by_hand),
                     _still_logged(conn, before, target), (called or _row_name(conn, target)).strip().casefold())


def _row_name(conn: store.Connection, row: int) -> str:
    return conn.execute('SELECT name FROM sessions WHERE id = ?', (row,)).fetchone()['name'] or ''


def _still_logged(conn: store.Connection, before: back.Before, target: int) -> str:
    counted = []
    for reference in back.NOT_TURNED_BACK:
        for column in reference.columns:
            if (word := LOGGED_WORDS.get((reference.table, column))) is None:
                continue
            where = ' AND '.join(f'{part} = ?' for part in reference.key)
            counted.append((sum(conn.execute(
                f'SELECT 1 FROM {reference.table} WHERE {where} AND {column} = ?', (*key, back._stored(reference, target))
                ).fetchone() is not None for key in before.not_turned[(reference.table, column)]), word))
    return _counts(*counted, none='')


def _fixed_notes(conn: store.Connection, before: back.Before, decided: jobs_back.Decided, target: int) -> dict[int, str]:
    """A role's release takes the notes on its open jobs and the unread ones; its way out does nothing for the rest."""
    stays = {number: stay for group in (decided.notes.stays, decided.later_stays) for number, stay in group.items()
             if stay.kind == jobs_back.ROLE_WORK}
    held, with_role = work.building_seats(conn, target), jobs_back._role_moves(conn, before)
    own = work.own_jobs(conn, target)
    role_jobs = {number for number in work.open_ids(conn, target) if number not in own}
    fixed = {}
    for row in conn.execute('SELECT id, job, read_at FROM notes'):
        if row['id'] not in stays:
            continue
        if row['read_at'] is not None and row['job'] not in role_jobs:
            fixed[row['id']] = READ_ALREADY
        elif with_role[row['id']] not in held:
            fixed[row['id']] = NO_COMMAND
    return fixed


def _made_way(conn: store.Connection, decided: jobs_back.Decided, words: Words, note: int,
              made: jobs_back.MadeJob) -> str:
    source = decided.notes.back.get(note, decided.later_notes.get(note))
    assert source is not None
    row = conn.execute('SELECT id, owner, origin, closed_at FROM jobs WHERE id = ?', (made.job,)).fetchone()
    if made.job not in decided.jobs.back:
        return words.job(row, source)
    first = f'{REOPEN.format(number=made.job)}, then ' if row['closed_at'] is not None else ''
    return words._to_chat(source, IN_CHAT.format(
        chat=made.holder, command=first + TO_CHAT.format(number=made.job, chat_key=words.chat(source))))


def _seats(conn: store.Connection, before: back.Before, target: int, names: Mapping[int, str], keys: Mapping[int, str],
           holder: str) -> list[Line]:
    """A seat is never given back: who has it now, and the way to move it."""
    lines = []
    for role, then in before.seats.items():
        source = next((row for row in names if str(row) in (then.holder, then.reserved_for)), None)
        if source is None:
            continue
        now = roles.binding(conn, role)
        move = BY_ROLE.format(holder=holder, role=role, chat=keys[source])
        if now is not None and now.holder == str(target):
            lines.append((SEAT_STAYS.format(holder=holder, role=role, chat=names[source]), move))
        elif now is not None and now.reserved_for == str(target):
            lines.append((SEAT_KEPT_FOR.format(role=role, chat=names[source], holder=holder),
                          TAKE_OVER.format(role=role, chat_key=keys[source])))
        else:
            lines.append((SEAT_ELSEWHERE.format(role=role, chat=names[source]), ''))
    return lines


def _waits(conn: store.Connection, before: back.Before, record: store.MergeRecord, names: Mapping[int, str],
           keys: Mapping[int, str], words: Words) -> list[Line]:
    """Waits and stuck lines the merge turned, ended or carried: none is turned back. A wait writes a stuck line of its
    own, which goes with it."""
    target, holder, lines, said = record.target, words.holder, [], set()
    waits = {row['session']: row for row in conn.execute('SELECT * FROM waits')}
    stuck = {row['session']: row for row in conn.execute("SELECT * FROM statuses WHERE stuck != ''")}
    on_source = {cast(int, key[0]): was.source for column in ('on_session', 'on_id')
                 for key, was in before.not_turned[('waits', column)].items()}
    for waiter, source in on_source.items():
        now = waits.get(waiter)
        if waiter in names:
            continue
        if waiter == target and now is None:
            lines.append((WAIT_ENDED.format(holder=holder, source=names[source]),
                          words._to_chat(source, IN_CHAT.format(
                              chat=holder, command=WAIT_ON.format(chat_key=keys[source])))))
        elif waiter != target and now is not None and now['on_session'] == target:
            said.add(waiter)
            chat = _one_line(work.name_of(conn, waiter))
            lines.append((WAIT_TURNED.format(chat=chat, source=names[source], holder=holder),
                          words._to_chat(source, IN_CHAT.format(
                              chat=chat, command=WAIT_AGAIN.format(chat_key=keys[source])))))
    for key, was in before.not_turned[('statuses', 'stuck_on')].items():
        waiter = cast(int, key[0])
        now = stuck.get(waiter)
        if (waiter in names or waiter in said or waiter == target or now is None or now['stuck_on'] is None
                or back._row_with(conn, now['stuck_on']) != target):
            continue
        chat = _one_line(work.name_of(conn, waiter))
        lines.append((STUCK_TURNED.format(chat=chat, source=names[was.source], holder=holder),
                      IN_CHAT.format(chat=chat, command=STUCK_ON.format(chat_key=keys[was.source]))))
    ids = {sid: source.row for source in before.sources for sid in (source.conversation_id, *source.former_ids)}

    def wait_on(conversation_id: str, name: str, waiter: str) -> Line:
        """The chat a wait was on as it is called after the undo, and the command for that wait."""
        row = ids.get(conversation_id, back._row_with(conn, conversation_id))
        if row is not None and row in keys:
            return names[row], words._to_chat(row, IN_CHAT.format(chat=waiter, command=WAIT_ON.format(chat_key=keys[row])))
        if row == target:
            return holder, IN_CHAT.format(chat=waiter, command=WAIT_ON.format(chat_key=words.holder_key()))
        name = _one_line(work.name_of(conn, row) if row is not None else name)
        return name or conversation_id[:8], IN_CHAT.format(
            chat=waiter, command=WAIT_ON.format(chat_key=command_word(name, conversation_id)))

    for merged in record.sources:
        lines += _own_wait(merged, wait_on, names[merged['old_id']], holder, waits.get(target), stuck.get(target))
    return lines


def _own_wait(source: Mapping, wait_on: Callable[[str, str, str], Line], name: str, holder: str, now: Mapping | None,
              stuck: Mapping | None) -> list[Line]:
    """A merged chat's own wait and stuck line, which only the merge record holds; the target may carry one of them."""
    lines, wait = [], source.get('wait')
    if isinstance(wait, Mapping) and wait.get('onId'):
        on, command = wait_on(str(wait['onId']), str(wait.get('on') or ''), name)
        carried = now is not None and (now['on_id'], now['since'], now['job']) == (
            wait['onId'], wait.get('since'), wait.get('job'))
        lines.append((WAIT_LOST.format(source=name, on=on) + (f'; {CARRIED.format(holder=holder)}' if carried else ''),
                      command + (f', then {IN_CHAT.format(chat=holder, command="sessions.py wait --done")}' if carried else '')))
    text = source.get('stuck')
    if text and not (isinstance(wait, Mapping) and wait.get('job') == text):
        carried = stuck is not None and (stuck['stuck'], stuck['stuck_job']) == (text, source.get('stuck_job'))
        lines.append((STUCK_LOST.format(source=name, text=_one_line(str(text)))
                      + (f'; {CARRIED.format(holder=holder)}' if carried else ''),
                      IN_CHAT.format(chat=name, command=STUCK_AGAIN)
                      + (f', then {IN_CHAT.format(chat=holder, command=CLEAR_STUCK)}' if carried else '')))
    return lines


def _plan_lines(conn: store.Connection, before: back.Before, decided: jobs_back.Decided, words: Words,
                keys: Mapping[int, str]) -> list[Line]:
    """The day's items of the target that name a merged chat's job: which items were that chat's is on no record. An
    item's jobs must be open and of one chat."""
    data, lines = store.read_coordinator(conn), []
    live = {row['id'] for row in conn.execute('SELECT id FROM jobs WHERE closed_at IS NULL')}
    for item in plan_items(data) if data is not None else ():
        named = _plan_named(item['tasks'])
        if (item['state'] == 'done' or not before.jobs.keys() & set(named)
                or back._row_with(conn, item['sessionId']) != words.target):
            continue
        returned = [number for number in named if number in decided.jobs.back]
        if not returned:
            lines.append((PLAN_STAYS.format(item_id=item['id'], holder=words.holder, jobs=_handles('j', named)), ''))
            continue
        command = PLAN_MOVE.format(item_id=item['id'])
        for source in dict.fromkeys(decided.jobs.back[number] for number in returned):
            jobs = [number for number in returned if decided.jobs.back[number] == source and number in live]
            command += PLAN_ADD.format(chat_key=keys[source], count=len(jobs), handles=_handles('j', jobs)) if jobs else ''
        rest = [number for number in named if number not in returned and number in live]
        command += PLAN_ADD.format(chat_key=words.holder_key(), count=len(rest), handles=_handles('j', rest)) if rest else ''
        first = {source for number in returned for source in [decided.jobs.back[number]] if words.standby(source)}
        for source in sorted(first):
            command = words._to_chat(source, command)
        lines.append((PLAN_ITEM.format(item_id=item['id'], holder=words.holder, jobs=_handles('j', returned)), command))
    return lines


# -- the lines -------------------------------------------------------------------------------------------------------

def undo_lines(before: back.Before, decided: jobs_back.Decided, done: jobs_back.PutBack, facts: Facts,
               files: Files) -> list[str]:
    """The report, a head per kind of fate: counts, then each row or group of rows and its way out."""
    stays = [line for prefix, stays in _stays(decided) for line in _grouped(prefix, stays, facts.fixed_notes)]
    counted = _counts((len(decided.jobs.stays), 'job'), (len(decided.notes.stays) + len(decided.later_stays) + len(
                          decided.own_notes), 'note'),
                      (len(decided.questions.stays), 'question'), (len(decided.leads.stays), 'project lead'),
                      (_unknown_count(decided.unknown), 'unknown row'), none='')
    current = [] if decided.current is None else [(
        CURRENT_GOES.format(holder=facts.holder, number=decided.current),
        AFTER.format(chat=facts.holder, command='sessions.py job j<N> current'))]
    renamed = [(QUEUE_NAMES.format(count=_counts((len(decided.queue_names), 'open job'))), '')] if decided.queue_names else []
    kept = [*current, *facts.seats, *_places(decided, facts), *_target_row(before, done, facts), *renamed]
    logged = [STILL_LOGGED.format(counted=facts.still_logged, holder=facts.holder)] if facts.still_logged else []
    return [_files_first(files), *_block('back:', _back(before, decided, done, facts)),
            *_block(f'stays with {facts.holder}:' + (f' {counted}' if counted else ''), [*stays, *_unknown(before, decided.unknown, facts), *map(_said, kept)]),
            *_block('neither:', _elsewhere(decided, facts)),
            *_block('records that go on naming another chat (history, no command changes them):', [*_left(before, done, facts), *logged]),
            *_block('only told, to be done by hand:', [*map(_said, facts.by_hand), NOT_RESTORED,
              *_not_sure(decided.unknown), *_absent(before)]),
            *files_block(files)]


def files_block(files: Files) -> list[str]:
    return _block('files (the undo writes none; each change to make by hand):', files.lines)


def _files_first(files: Files) -> str:
    """Said before all else: a reader stops before the end of a long list."""
    count = files.as_left + files.since
    if not count:
        return NO_FILE
    said = FILES_BY_HAND.format(no_file=NO_FILE, count=_counts((count, 'file')), are='is' if count == 1 else 'are')
    return said + (FILES_SINCE.format(count=files.since) if files.since else '')


def jobs_said(decided: jobs_back.Decided, facts: Facts) -> str:
    said = [f'open {_handles("j", sorted(facts.stages))}'] if facts.stages else []
    closed = _counts((len(decided.jobs.back) - len(facts.stages), 'closed job'), none='')
    return '; '.join(filter(None, [*said, closed])) or 'no job'


def _block(head: str, lines: Iterable[str]) -> list[str]:
    lines = [f'  {line}' for line in lines]
    return [head, *(lines or ['  none'])]


def _said(line: Line) -> str:
    return f'{line[0]}: {line[1]}' if line[1] else line[0]


def _counts(*counted: tuple[int, str], none: str = 'nothing') -> str:
    return ', '.join(f"{count} {word}{'' if count == 1 else 's'}" for count, word in counted if count) or none


def _handles(prefix: str, numbers: Iterable[object]) -> str:
    return ', '.join(f'{prefix}{number}' for number in numbers)


def _back(before: back.Before, decided: jobs_back.Decided, done: jobs_back.PutBack, facts: Facts) -> list[str]:
    kept = {(left.table, left.column, left.key) for left in done.turned.left}
    messages = {(was.source, key[0]) for column in jobs_back._MEMBERS
                for key, was in before.references[('messages', column)].items() if ('messages', column, key) not in kept}
    lines = []
    for source in before.sources:
        row, chat = source.row, facts.names[source.row]

        def of(moved: Mapping, row: int = row) -> list:
            return [key for key, owner in moved.items() if owner == row]

        jobs, notes, later = of(decided.jobs.back), of(decided.notes.back), of(decided.later_notes)
        asks, leads = of(decided.questions.back), of(decided.leads.back)
        places = [place.member for place in decided.places if place.member.member_id == str(row)]
        opened = sorted(number for number in jobs if number in facts.stages)
        lines.append(f'{chat}: ' + _counts(
            (len(opened), 'open job'), (len(jobs) - len(opened), 'closed job'), (len(notes) + len(later), 'note'),
            (len(asks), 'question'), (sum(owner == row for owner, _ in messages), 'message'), (len(leads), 'project lead'),
            (len(places), 'role place')))
        if done.rows.names[row] is None:
            reason = next((left.reason for left in done.rows.left if left.column == 'name' and left.source == row), 'it had none')
            had = source.name or ''
            is_held = bool(had) and had.strip().casefold() == facts.called
            lines.append(NAME_HELD.format(chat=source.conversation_id, name=_one_line(had), holder=facts.holder) if is_held
                         else NO_NAME.format(chat=source.conversation_id, reason=_one_line(reason)))
        if opened:
            lines.append(OPEN_JOBS.format(chat=chat, jobs=', '.join(f'j{number} ({facts.stages[number]})' for number in opened)))
        lines += [_said((NO_CURRENT.format(chat=chat, number=number), AFTER.format(
            chat=chat, command=MAKE_CURRENT.format(number=number)))) for number in opened if before.jobs[number].current]
        for (how, said, way), numbers in _alike({
                number: (closed.how, _one_line(closed.said) or closed.how, closed.way_out or '')
                for number, closed in sorted(decided.closed_since.items()) if number in jobs}):
            lines.append(_said((CLOSED_SINCE.format(chat=chat, jobs=_handles('j', numbers), how=how, said=said),
                                AFTER.format(chat=chat, command=way) if way else NEVER_OPENED)))
        lines += [f'{chat}: notes {_handles("n", sorted(notes))}'] if notes else []
        lines += [f'{chat}: notes written since the merge on its jobs {_handles("n", sorted(later))}'] if later else []
        lines += [_said((MADE_INTO.format(note=note, chat=chat, number=decided.made_jobs[note].job,
                                          holder=decided.made_jobs[note].holder), facts.made_ways[note]))
                  for note in sorted({*notes, *later} & decided.made_jobs.keys())]
        lines += [f'{chat}: questions ' + ', '.join(
            f'a{decided.question_numbers[key]}' + (f' (a{key[1]} before the merge)' if decided.question_numbers[key] != key[1]
                                                   else '') for key in sorted(asks))] if asks else []
        lines += [f'{chat}: leads ' + ', '.join(f'p{number} {facts.projects.get(number, "")}'.rstrip()
                                                for number in sorted(leads))] if leads else []
        lines += [f'{chat}: its place in role {member.role}'
                  + (', left as before the merge' if member.left_at is not None else '') for member in places]
        left_open = [cast(int, left.now) for left in done.rows.left if left.source == row and left.column == 'queue_done']
        lines += [NOT_LISTED.format(chat=chat, jobs=_handles('j', left_open), reason=back.OPEN_AGAIN)] if left_open else []
        lines += [f'{chat}: its earlier id {left.key[0]}: {left.reason}' if left.table == 'former_ids' else left.reason
                  for left in done.rows.left if left.source == row and left.column not in ('name', 'queue_done')]
    records = done.records
    lines += [_said((ROLE_JOBS.format(holder=facts.holder, role=role, count=len(jobs)),
                     f'after the undo, in its chat: {TO_ROLE_KEY.format(role_key=ROLE_PREFIX + role)}'))
              for role, jobs in decided.role_jobs.items()]
    lines += [f'old names free again: {", ".join(map(_one_line, records.freed))}'] if records.freed else []
    lines += [f'earlier merges that lead to a chat that comes back: {_handles("", records.records)}'] if records.records else []
    lines += [f'old names of earlier merges back: {", ".join(map(_one_line, records.names))}'] if records.names else []
    others = sum(count for (table, _), count in done.turned.counts.items() if table != 'messages')
    return lines + ([f'records that name the chats again (sender, reader, opener): {others}'] if others else [])


def _stays(decided: jobs_back.Decided) -> list[tuple[str, Mapping[jobs_back.Key, jobs_back.Stay]]]:
    return [('j', decided.jobs.stays), ('n', decided.notes.stays), ('n', cast(Mapping[jobs_back.Key, jobs_back.Stay], decided.later_stays)),
            ('n', cast(Mapping[jobs_back.Key, jobs_back.Stay], decided.own_notes)),
            ('question a', decided.questions.stays), ('lead of p', decided.leads.stays)]


def _grouped(prefix: str, stays: Mapping[jobs_back.Key, jobs_back.Stay], fixed: Mapping[int, str]) -> list[str]:
    """One line for the rows of one reason and one way out, every number in it."""
    ways = {key: (stay.reason, (fixed.get(key) if prefix == 'n' and isinstance(key, int) else None) or stay.way_out or NO_COMMAND)
            for key, stay in stays.items()}
    return [f'{", ".join(_number(prefix, key) for key in keys)}: {reason}: {way}' for (reason, way), keys in _alike(ways)]


def _alike(ways: Mapping[jobs_back.Key, tuple[str, ...]]) -> list[tuple[tuple[str, ...], list[jobs_back.Key]]]:
    """The rows whose words, and command but for the row's own number, are the same, in one: `j<N>` stands for each. A
    question's command names it by another number than its line does: never one form."""
    groups: dict[tuple[str, ...], list[jobs_back.Key]] = {}
    for key, words in ways.items():
        form = re.sub(rf'(sessions\.py (?:job|project|relabel) [jpn]){key}\b', r'\1<N>', words[-1]) if isinstance(key, int) else words[-1]
        groups.setdefault((*words[:-1], form), []).append(key)
    return [(ways[keys[0]] if len(keys) == 1 else words, keys) for words, keys in groups.items()]


def _unknown_count(unknown: between.Unknown) -> int:
    return sum(map(len, unknown.rows.values()))


def _unknown(before: back.Before, unknown: between.Unknown, facts: Facts) -> list[str]:
    if not unknown.rows:
        return []
    head = BETWEEN_ROWS if unknown.has_marks and not unknown.by_time else UNKNOWN_ROWS
    lines = [head.format(count=_counts((_unknown_count(unknown), 'row')), at=before.at, holder=facts.holder,
                         seconds=int(between.MERGE_RUN.total_seconds()))]
    for column, numbers in unknown.rows.items():
        what, prefix = HELD_WORDS.get(column) or REFERENCE_WORDS[column]
        lines.append(UNKNOWN_KIND.format(what=what, numbers=_handles(prefix, numbers), count=len(numbers)))
    lines += [said.format(holder=facts.holder, command=command) for column, said, command in (
        (('jobs', 'owner'), UNKNOWN_JOB, TO_A_CHAT), (('projects', 'lead'), UNKNOWN_LEAD, LEAD_TO_A_CHAT))
        if column in unknown.rows]
    return lines + ([COPY_OLDER.format(newest=before.newest)] if unknown.is_copy_older else [])


def _not_sure(unknown: between.Unknown) -> list[str]:
    """What the row numbers cannot tell of this merge."""
    if not unknown.has_marks:
        return [NO_NUMBERS]
    return [COUNTS_LOWER.format(kinds=', '.join(KIND_WORDS[table] for table in unknown.by_time))] if unknown.by_time else []


def _places(decided: jobs_back.Decided, facts: Facts) -> list[Line]:
    lines: dict[Line, None] = {}
    for place in decided.places:
        role = place.member.role
        if place.target == jobs_back.ENDS:
            lines[(PLACE_ENDS.format(holder=facts.holder, role=role), '')] = None
        elif place.target == jobs_back.KEPT:
            seated = place.reason in (jobs_back.HOLDS_IT, jobs_back.KEPT_FOR_IT)  # the seat's own line has the way out
            lines[(PLACE_KEPT.format(holder=facts.holder, role=role, reason=place.reason), '' if seated else IN_CHAT.format(
                chat=facts.holder, command=LEAVE_ROLE.format(role=role)))] = None
    return list(lines)


def _target_row(before: back.Before, done: jobs_back.PutBack, facts: Facts) -> list[Line]:
    changed = {left.column: left for left in done.rows.left if left.source is None}
    lines = []
    if 'note' in changed:
        note = _one_line(str(before.target_values.get('note') or '')) or 'none'
        lines.append((NOTE_KEPT.format(holder=facts.holder, note=note), IN_CHAT.format(chat=facts.holder, command=SET_NOTE)))
    if 'key_flag' in changed:
        lines.append((FLAG_KEPT.format(holder=facts.holder), FLAG_OFF))
    rest = [ROW_WORDS[column] for column in changed if column in ROW_WORDS]
    return lines + ([(ROW_KEPT.format(holder=facts.holder, what=', '.join(rest)), '')] if rest else [])


def _elsewhere(decided: jobs_back.Decided, facts: Facts) -> list[str]:
    lines = []
    for prefix, group in (('j', decided.jobs), ('n', decided.notes), ('a', decided.questions), ('p', decided.leads)):
        holders: dict[str, list[str]] = {}
        for key, chat in group.elsewhere.items():
            holders.setdefault(_one_line(chat), []).append(_number(prefix, key))
        lines += [f'{", ".join(handles)}: with {chat} now' for chat, handles in holders.items()]
        lines += [f'{", ".join(_number(prefix, key) for key in group.gone)}: no longer in the database'] if group.gone else []
    return lines


def _number(prefix: str, key: jobs_back.Key) -> str:
    return f'{prefix}{key[1]} before the merge' if isinstance(key, tuple) else f'{prefix}{key}'


def _left(before: back.Before, done: jobs_back.PutBack, facts: Facts) -> list[str]:
    """A line per kind and reason, every key in it."""
    groups: dict[tuple[str, str, str], list[str]] = {}
    for left in (*done.turned.left, *done.records.left, *done.left):
        what, prefix = REFERENCE_WORDS.get((left.table, left.column), (f'{left.table} {left.column}', ''))
        key = left.key[-1] if left.table in ('ask_log', 'role_notes') else left.key[0]
        groups.setdefault((what, prefix, _one_line(left.reason)), []).append(_one_line(f'{prefix}{key}'))
    return [STILL_NAMES.format(what=what, keys=', '.join(keys), reason=reason) for (what, _, reason), keys in groups.items()]


def _absent(before: back.Before) -> list[str]:
    return [ABSENT.format(schema=before.schema, names=', '.join(before.absent))] if before.absent else []


def files_of(root: Path, record: store.MergeRecord) -> Files:
    """Those of an undone merge too: its copies stay. Refusal: its record names no copy of its own, or a link is there."""
    return read_files(root, back.snapshot_path(root, record).with_suffix(''))


def read_files(root: Path, folder: Path) -> Files:
    """The merge's file changes in reverse, from the images it saved in `folder`: a file as the merge left it as a diff,
    any other named with its image."""
    lines: list[str] = []
    as_left = since = 0
    for shown, entry in sorted(_manifest(folder).items()):
        if not _is_a_path_below(shown) or not _is_its_own(root, folder, shown):
            lines.append(FILE_NOT_OPENED.format(path=_one_line(shown)))
            continue
        image, path = folder / shown, _placed(root, shown)
        try:
            data = path.read_bytes()
        except OSError:
            since += 1
            lines.append(FILE_GONE.format(path=shown, image=image.as_posix()))
            continue
        try:
            then = image.read_bytes()
        except OSError:
            then = None
        if _sha(data) == entry.get('pre'):
            lines.append(FILE_AS_BEFORE.format(path=shown))
        elif then is None or _sha(data) not in {entry.get('post'), entry.get('planned')}:
            since += 1
            lines.append(FILE_CHANGED.format(path=shown, image=image.as_posix()))
        else:
            as_left += 1
            read, saved = (text.decode('utf-8', 'replace').splitlines() for text in (data, then))
            lines += difflib.unified_diff(read, saved, shown, shown, lineterm='')
            lines += [RENAMES_KEPT.format(path=shown).strip()] if entry.get('renames_kept') else []
    return Files(tuple(lines or [FILES_NONE]), as_left, since)


def _is_a_path_below(shown: str) -> bool:
    """Whether a manifest's path stays under the folder it is joined to, on any system; the file may have come from
    elsewhere. A colon: a drive or a stream."""
    return bool(shown) and not shown.startswith('/') and not {':', '\\', '\0'} & set(shown) and '..' not in shown.split('/')


def _is_its_own(root: Path, folder: Path, shown: str) -> bool:
    """No link between the backup folder and this file's image."""
    try:
        own_folder(root, BACKUP, folder.name, *Path(shown).parts)
    except Refusal:
        return False
    return True


def _placed(root: Path, shown: str) -> Path:
    """_relative's reverse: a file outside the board's folder is on its drive."""
    outside = Path(root.anchor, *Path(shown).parts[1:])
    return outside if Path(shown).parts[:1] == ('_outside',) and _relative(root, outside) == shown else root / shown
