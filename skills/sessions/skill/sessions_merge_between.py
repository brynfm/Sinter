"""merge --undo: the rows written between a merge's database copy and its own write, whose chat the copy does not tell.
By the row numbers the merge kept; by the rows' times where it kept none or they no longer hold. Reads only. Part of
sessions.py, one module per area."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta

import sessions_merge_back as back
import sessions_merge_marks as row_marks
import sessions_role_work as work
import sessions_store as store
from sessions_base import _parse_moment, _stamp, MOVED_ORIGIN
from sessions_merge_fold import LEAD_MOVED
from sessions_tagged import _pattern, bare_note

MERGE_RUN = timedelta(minutes=1)  # by time only: a merge stamps its start, how long until it wrote is on no record
# what each kind of row is judged by: any that counts lower now than the merge left it, and the numbers no longer hold
_JUDGED_BY = {'jobs': ('jobs', 'job_history'), 'notes': ('notes', 'job_history', 'role_log'),
              'projects': ('projects', 'project_history'), 'messages': ('messages',), 'asks': ('asks',)}
QUESTIONS: back.Column = ('asks', 'session')
_MERGE_LEAD = re.compile(_pattern(LEAD_MOVED))
_WAS_LISTED = re.compile(_pattern(MOVED_ORIGIN, origin=r'\w+') + r'\Z')


@dataclass(frozen=True)
class Unknown:
    """Rows that name the target now and may have been a merged chat's at the merge: nothing tells. They stay."""
    rows: Mapping[back.Column, tuple[int, ...]]  # QUESTIONS: a question's number now
    is_copy_older: bool  # by time only: one is dated after the copy's latest stamp and before the merge
    has_marks: bool = True  # the merge kept row numbers
    by_time: tuple[str, ...] = ()  # with marks: the tables that count lower now than the merge left them


@dataclass(frozen=True)
class _Move:
    """A job, a project's lead or a note given on."""
    history: str  # the table that tells it
    number: int  # its row there
    at: str
    is_merge: bool
    is_undone: bool  # by a merge undone since: it changed nothing
    is_to_target: bool  # from another chat


_Moves = Mapping[tuple[str, int], list[_Move]]


def find_unknown(conn: store.Connection, before: back.Before, target: int, told: Collection[int]) -> Unknown:
    """Never a reason to refuse. `told`: notes the copy lacks that are decided already."""
    moves = _moves(conn, before, target)
    if before.marks is None:
        return _by_time(conn, before, target, told, moves)
    now = row_marks.highest_numbers(conn)
    lower = tuple(table for table, needed in _JUDGED_BY.items()
                  if any(now[each] < before.marks.numbers[each][1] for each in needed))
    exact = _by_number(conn, before, before.marks, target, told, moves)
    dated = _by_time(conn, before, target, told, moves).rows if lower else {}
    columns = [*((held.table, column) for held in back.HELD for column in held.columns), QUESTIONS]
    chosen = {column: (dated if column[0] in lower else exact).get(column, ()) for column in columns}
    return Unknown({column: numbers for column, numbers in chosen.items() if numbers}, False, by_time=lower)


def _by_number(conn: store.Connection, before: back.Before, marks: row_marks.Marks, target: int, told: Collection[int],
               moves: _Moves) -> dict[back.Column, tuple[int, ...]]:
    found: dict[back.Column, tuple[int, ...]] = {}
    for held in back.HELD:
        sources = {back._stored(held, row) for row in before.rows}
        listed: set[int] = set()
        for column in held.columns:
            then, numbers = before.holders[(held.table, column)], []
            for row in conn.execute(f'SELECT id FROM {held.table} WHERE {column} = ? ORDER BY id',
                                    (back._stored(held, target),)):
                number = row['id']
                if number in listed or then.get(number) in sources or (
                        column == 'owner' and held.table == 'notes' and number in told):
                    continue  # one of a source's in the copy: judged with the rest of that chat's
                if column == row_marks.READERS.get(held.table):
                    is_open = number in marks.read[held.table]
                elif column in ('owner', 'lead'):
                    is_open = _came_between(marks, held.table, number, moves.get((held.table, number), ()), before.at)
                else:
                    is_open = marks.is_between(held.table, number)
                if is_open:
                    numbers.append(number)
            listed.update(numbers)
            found[(held.table, column)] = tuple(numbers)
    known = before.rows | {row for row in (before.target, target) if row is not None}
    found[QUESTIONS] = tuple(row['id'] for row in conn.execute(
        'SELECT id, at, run, why FROM asks WHERE session = ? ORDER BY id', (target,)) if marks.is_between('asks', row['id'])
        and not before.askers.get((row['at'], row['run'], row['why']), frozenset()) & known)
    return found


def _came_between(marks: row_marks.Marks, table: str, number: int, moved: Iterable[_Move], merged_at: str) -> bool:
    """Made or given on between the copy and the merge's write, and not another chat's at that write. A new note's own
    chat is on no record: its job's move since does not say it came along; nor does the merge's own move of that job,
    as the merge moves notes by their chat."""
    if number > marks.numbers[table][1]:
        return False
    is_new, is_moved = marks.is_between(table, number), False
    since: dict[str, _Move] = {}
    for move in moved:
        if table == 'notes' and move.is_merge and move.at == merged_at:
            continue
        is_moved = is_moved or marks.is_between(move.history, move.number)
        if move.number > marks.numbers[move.history][1] and not move.is_undone:
            since.setdefault(move.history, move)  # the first tells whose it was
    if is_new and table == 'notes':
        return True
    return (is_new or is_moved) and not (since and all(move.is_to_target for move in since.values()))


def _by_time(conn: store.Connection, before: back.Before, target: int, told: Collection[int], moves: _Moves) -> Unknown:
    """A good copy lacks what was written before the merge wrote, and a row carried in from elsewhere is dated before it
    came."""
    start = _parse_moment(before.at)
    end = before.at if start is None else _stamp(start + MERGE_RUN)
    chats = {row for row in (before.target, target) if row is not None}
    found: dict[back.Column, tuple[int, ...]] = {}
    dated: list[str] = []
    for held in back.HELD:
        mine, own, sources = back._stored(held, target), *(
            {back._stored(held, row) for row in rows} for rows in (chats, before.rows))
        listed: set[int] = set()
        for column in held.columns:
            then, numbers = before.holders[(held.table, column)], []
            when = {'read_by': 'read_at', 'collected_by': 'collected_at'}.get(column, 'created_at')
            for row in conn.execute(f'SELECT id, {when} AS at FROM {held.table} WHERE {column} = ? ORDER BY id', (mine,)):
                number, at = row['id'], row['at'] or ''
                moved = moves.get((held.table, number), ()) if column in ('owner', 'lead') else ()
                was_merged = any(move.is_merge and move.at == before.at for move in moved)
                if number in then and (then[number] in sources or (
                        any(move.at > end for move in moved) and not was_merged)):
                    continue  # judged with the rest of that chat's, or given to the target since
                # the target's own in the copy, unless it was given on between the copy and the merge
                if number in then and then[number] in own and not any(
                        before.newest < move.at < before.at for move in moved):
                    continue
                if at > end or number in listed or (column == 'owner' and held.table == 'notes' and number in told):
                    continue
                numbers.append(number)
                dated += [at, *(move.at for move in moved)]
            listed.update(numbers)
            found[(held.table, column)] = tuple(numbers)
    asked = [row for row in conn.execute('SELECT id, at, run, why FROM asks WHERE session = ? ORDER BY id', (target,))
             if row['at'] <= end and not before.askers.get((row['at'], row['run'], row['why']), frozenset()) & (
                 chats | before.rows)]
    found[QUESTIONS] = tuple(row['id'] for row in asked)
    dated += [row['at'] for row in asked]
    return Unknown({column: numbers for column, numbers in found.items() if numbers},
                   any(before.newest < at < before.at for at in dated), has_marks=False)


def _moves(conn: store.Connection, before: back.Before, target: int) -> _Moves:
    """By table and row, each history's oldest first. A note goes with its job."""
    undone = {record.at for record in store.merge_records(conn) if not record.sources}
    own = conn.execute('SELECT name FROM sessions WHERE id = ?', (target,)).fetchone()
    names = {name for name in (before.new_name, own['name'] if own is not None else None) if name}
    to_target = tuple(f' {word} {name}' for word in ('to', '->') for name in names)
    found: dict[tuple[str, int], list[_Move]] = {}

    def add(key: tuple[str, int], history: str, number: int, at: str, text: str, merge: re.Pattern[str]) -> None:
        is_merge = bool(merge.fullmatch(text))
        found.setdefault(key, []).append(_Move(history, number, at, is_merge, is_merge and at in undone,
                                               is_merge or _WAS_LISTED.sub('', text).endswith(to_target)))

    for row in conn.execute('SELECT rowid AS number, job, at, note FROM job_history ORDER BY rowid'):
        note = bare_note(row['note'] or '')
        if any(pattern.fullmatch(note) for pattern in back._MOVES):
            add(('jobs', row['job']), 'job_history', row['number'], row['at'], note, back._MERGE_MOVE)
    for row in conn.execute("SELECT rowid AS number, project, at, change FROM project_history WHERE change LIKE "
                            "'lead % -> %' OR change LIKE 'lead moved from %' ORDER BY rowid"):
        add(('projects', row['project']), 'project_history', row['number'], row['at'], row['change'], _MERGE_LEAD)
    for row in conn.execute('SELECT id, job FROM notes WHERE job IS NOT NULL'):
        found[('notes', row['id'])] = list(found.get(('jobs', row['job']), ()))
    for row in conn.execute('SELECT rowid AS number, at, detail FROM role_log WHERE action = ? ORDER BY rowid',
                            (work.WORK_MOVED,)):
        detail = json.loads(row['detail'])
        for note_number in detail.get('notes') or ():
            found.setdefault(('notes', note_number), []).append(_Move(
                'role_log', row['number'], row['at'], False, False, detail.get('target') == target))
    return found
