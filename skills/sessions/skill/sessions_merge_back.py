"""merge --undo, its first half: what a merge's own database copy says about the chats it took in, read into plain
values; then each chat's row and former ids, the merge records and names, and the plain references put back. A row goes
back only when the copy names the source, the live store the target, and nothing shows it was moved since; any other
stays and is returned with the reason. Every writer runs in the caller's write transaction: none opens or commits.
Part of sessions.py, one module per area."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import sessions_role_store as roles
import sessions_store as store
from sessions_base import (_one_line, MERGE_MOVED, MOVE_NOTE, MOVED_NOTE, MOVED_TO, QUEUED_TO, Refusal,
                           SHELF_PREFIX)
from sessions_foreign_store import foreign_reading
from sessions_merge_fold import _queue_done
from sessions_merge_marks import highest_numbers, Marks, marks_of, read_digest, read_rows
from sessions_merge_names import same_name_lines
from sessions_merge_proof import _open_counts
from sessions_own_folder import own_folder
from sessions_tagged import _pattern, bare_note

Key = tuple[object, ...]  # a row's key: the values of Reference.key, in its order
Column = tuple[str, str]  # table, column
Question = tuple[str, str, str]  # what tells one question from another: at, run, why

ROW, TEXT, CONVERSATION, UNREAD = 'row', 'text', 'conversation', 'unread'  # what a column holds: the sessions row's
# number, that number as text, a conversation id; UNREAD: a name or JSON, found by its row's other columns


@dataclass(frozen=True)
class Reference:
    """Columns of one table that name a chat."""
    table: str
    key: tuple[str, ...]
    columns: tuple[str, ...]
    holds: str = ROW
    same: tuple[str, ...] = ()  # must read as in the copy: else the number is another row's now, or it was set anew


REFERENCES = (
    Reference('jobs', ('id',), ('origin_from',)),
    Reference('notes', ('id',), ('origin_from', 'read_by')),
    Reference('refused', ('id',), ('target', 'sender')),
    Reference('sessions', ('id',), ('parent',), same=('opened_at',)),  # a start made again names its new opener
    # the newest row pruned frees its number for the next answer
    Reference('relayed_answers', ('id',), ('session', 'recorder'), same=('at', 'question', 'words')),
    Reference('messages', ('id',), ('from_member', 'to_member', 'collected_by'), TEXT),
    Reference('role_notes', ('role', 'revision'), ('written_by',), TEXT, same=('at',)),
    Reference('role_log', ('rowid',), ('member_id',), TEXT, same=('at', 'role', 'action')),
)

# Turned to the target by a merge and left there: a seat is never restored, the plan is the coordinator's, the rest is
# the running day's state or an audit line.
NOT_TURNED_BACK = (
    Reference('role_bindings', ('role',), ('holder', 'reserved_for'), TEXT),
    Reference('waits', ('session',), ('session', 'on_session')),
    Reference('waits', ('session',), ('on_id',), CONVERSATION),
    Reference('waits', ('session',), ('on_name',), UNREAD),
    Reference('statuses', ('session',), ('session',)),
    Reference('statuses', ('session',), ('stuck_on',), CONVERSATION),
    Reference('usage', ('session',), ('session',)),
    Reference('starts', ('session', 'position'), ('session',)),
    Reference('agents', ('session',), ('session',)),
    Reference('coordinator', ('only',), ('data',), UNREAD),
    Reference('msg_log', ('rowid',), ('member_id',), TEXT),
    Reference('job_links', ('rowid',), ('by',)),
    Reference('chat_members', ('member_id',), ('admitted_by', 'ended_by'), TEXT),
)

# Read for every chat: a row the target has now may be known in the copy with another chat, or not at all
HELD = (
    Reference('jobs', ('id',), ('owner', 'origin_from')),
    Reference('notes', ('id',), ('owner', 'origin_from', 'read_by')),
    Reference('projects', ('id',), ('lead',)),
    Reference('messages', ('id',), ('from_member', 'to_member', 'collected_by'), TEXT),
)
_STAMPS: tuple[Column, ...] = (
    ('sessions', 'updated_at'), ('jobs', 'created_at'), ('job_history', 'at'), ('notes', 'created_at'),
    ('messages', 'created_at'), ('asks', 'at'), ('project_history', 'at'))

# Put back by a function of their own, here or in the jobs' half
OWN_FUNCTIONS: tuple[Column, ...] = (
    ('sessions', 'id'), ('former_ids', 'session'), ('merges', 'target'), ('merges', 'sources'),
    ('merged_sessions', 'target'), ('jobs', 'owner'), ('notes', 'owner'), ('projects', 'lead'), ('asks', 'session'),
    ('ask_answers', 'session'), ('ask_log', 'session'), ('role_members', 'member_id'), ('role_members', 'session_row'),
    ('settings', 'value'))  # the setting role_own_jobs

# The target's own row as a merge leaves it: what was written since cannot be told from what the merge wrote
TARGET_KEEPS = ('note', 'key_flag', 'parent', 'opened_state', 'ask_last')

NO_SNAPSHOT = 'merge {number} has no database copy on record: it cannot be undone'
NOT_ITS_OWN = ('merge {number} names a database copy that is no file of the backup folder ({name}): it is not opened, and the '
               'merge cannot be undone')
MISSING = 'the database copy of merge {number} is missing or empty: {path}'
UNREADABLE = 'the database copy of merge {number} cannot be read: {path} ({error})'
NOT_THIS_MERGE = 'the database copy is not the one merge {number} made: {path} ({why})'
NO_CHAT_THERE = 'no row {row} with the id of a chat it merged'
NO_TARGET_THERE = 'no row {row}, the chat it merged into'
OTHER_COUNTS = 'the open jobs or questions of row {row} in it are not those the merge counted'
OTHER_NUMBERS = 'its last row numbers are not those the merge took down: {tables}'
OTHER_READ = 'which of its rows were read is not what the merge took down: {tables}'
HOLDS_IT = 'it holds merge {found} already'
OTHER_RECORDS = 'its earlier merges are not those of this project'
RECORD_DAMAGED = 'the record of merge {number} does not say which row each chat had: it cannot be undone'
NO_RECORD = 'there is no merge {number}, or its record cannot be read'
UNDONE = 'merge {number} was undone {at}'
_COPY_NAME = re.compile(r'backup/\w[\w.-]*\.db', re.ASCII)  # no folder, drive, share or stream of another file
RECORD_CHANGED = 'the record of merge {number} changed since it was read: run the dry run again'
LATER_MERGE = 'merge {later_number} put more chats into the same chat since: undo merge {later_number} first'
ROW_TAKEN = 'row {row_number} is in use again: merge {number} cannot be undone'
CHAT_BACK = 'the chat {short_id} has a record again: merge {number} cannot be undone'

GONE = 'no longer there'
CHANGED = 'written anew since the merge'
ELSEWHERE = 'names another chat since'
NOBODY = 'names nobody now'
JOB_MOVED = 'its job was moved since the merge'
STAYS_AS_LEFT = "the target's own, as the merge or work since left it"
NAME_IN_USE = 'the name {name} is in use'
OPEN_AGAIN = 'the job is open: listed as finished it would close again'
ID_IN_USE = 'another chat has this id'
NO_PARENT = 'the chat it was listed under is gone'
RECORD_CLOSED = 'merge {number}, which had the name, was undone since or its chat forgotten'
NAME_TAKEN_ON = 'merge {number} has the name now'


class UndoRefused(Refusal):
    """The merge cannot be undone; the message is the printed line. Nothing written."""


# -- plain values ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SourceBefore:
    """A merged chat's row in the copy."""
    row: int
    conversation_id: str
    name: str | None
    note: str | None
    cwd: str
    extra: str | None  # JSON text as stored
    ask_last: int
    queue_done: tuple[int, ...]
    parent: int | None
    key_flag: int | None
    former_ids: tuple[str, ...]  # in order; then any id only the merge record holds


@dataclass(frozen=True)
class JobBefore:
    id: int
    owner: int  # a source's row
    title: str
    origin: str
    owner_name: str | None
    stage: str
    next_rank: int | None
    current: bool
    set_aside: str | None
    closed_at: str | None
    closed_how: str | None
    history: frozenset[int]  # job_history rowids in the copy


@dataclass(frozen=True)
class NoteBefore:
    id: int
    owner: int
    job: int | None


@dataclass(frozen=True)
class QuestionBefore:
    owner: int
    number: int
    at: str
    run: str
    why: str
    job: int | None
    blocks: int | None

    @property
    def text(self) -> Question:
        return self.at, self.run, self.why


@dataclass(frozen=True)
class LogBefore:
    """An ask_log row: a question once asked, open or closed."""
    owner: int
    number: int
    text: Question


@dataclass(frozen=True)
class LeadBefore:
    project: int
    lead: int
    is_closed: bool
    history: frozenset[int]  # project_history rowids in the copy


@dataclass(frozen=True)
class SeatBefore:
    role: str
    holder: str | None  # a member id: str(row) for a Claude chat
    reserved_for: str | None
    revision: int


@dataclass(frozen=True)
class RetiredName:
    name: str
    name_key: str
    target: int
    merge: int


@dataclass(frozen=True)
class Was:
    """A column's value in the copy: the source it named, and Reference.same's values."""
    source: int
    same: tuple[object, ...]


Named = Mapping[Column, Mapping[Key, Was]]


@dataclass(frozen=True)
class Before:
    """What the merge's copy holds about its sources. `target`: the row they were merged into THEN (an adoption gives
    the chat another); None when the record does not tell."""
    merge: int
    at: str  # the merge's stamp
    path: str
    schema: int
    new_name: str  # the target's name by the merge
    names: frozenset[str]  # every name the merge knew a source by, casefold
    sources: tuple[SourceBefore, ...]
    target: int | None
    target_values: Mapping[str, object]  # that row's TARGET_KEEPS and queue_done; empty: unknown
    jobs: Mapping[int, JobBefore]  # every job of a source, closed ones too
    notes: Mapping[int, NoteBefore]
    queue_names: Mapping[int, str | None]  # the target's own jobs: their `owner_name`
    holders: Mapping[Column, Mapping[int, object]]  # HELD, by the row's number: whom it named, as stored
    newest: str  # its latest stamp
    marks: Marks | None  # the record's row numbers; None: it kept none
    highest: Mapping[str, int]  # the copy's own; empty without marks
    read: Mapping[str, str]  # its rows somebody had read, by digest; empty without marks
    open_counts: Mapping[int, Mapping[str, int]]  # per party, as the merge record counts them
    questions: tuple[QuestionBefore, ...]
    ask_maps: Mapping[int, Mapping[int, int]]  # per source row: a question's number then -> the one the merge gave it
    askers: Mapping[Question, frozenset[int]]  # every chat's questions
    target_asks: frozenset[tuple[int, Question]]  # the target's own, by number
    asked: tuple[LogBefore, ...]  # the sources' ask_log
    leads: Mapping[int, LeadBefore]
    members: tuple[roles.Member, ...]  # the sources' and the target's rows, left ones too
    seats: Mapping[str, SeatBefore]  # every role's
    role_log_end: int  # its last rowid in the copy
    own_jobs: Mapping[int, frozenset[int]]  # every row's list
    references: Named  # REFERENCES
    not_turned: Named  # NOT_TURNED_BACK, less its UNREAD columns
    records: Mapping[int, int]  # every merge in the copy: its target then
    retired: tuple[RetiredName, ...]
    absent: tuple[str, ...]  # tables and `table.column`s the copy's schema does not have

    @property
    def rows(self) -> frozenset[int]:
        return frozenset(source.row for source in self.sources)

    @property
    def twins(self) -> frozenset[Question]:
        """Texts another chat had a question of."""
        return frozenset(text for text, chats in self.askers.items() if chats - self.rows)


@dataclass(frozen=True)
class Left:
    """A value that stays as it is. `source`: the chat the copy says it was; None: the target's own."""
    table: str
    column: str
    key: Key
    source: int | None
    reason: str
    now: object = None


@dataclass(frozen=True)
class TurnedBack:
    counts: Mapping[Column, int]
    left: tuple[Left, ...]


@dataclass(frozen=True)
class RowsBack:
    names: Mapping[int, str | None]  # per source row: the name it has again; None: comes back without one
    left: tuple[Left, ...]


@dataclass(frozen=True)
class RecordsBack:
    freed: tuple[str, ...]  # names this merge had retired
    records: tuple[int, ...]  # earlier merges whose target is a source again
    names: tuple[str, ...]  # names an earlier merge has again
    left: tuple[Left, ...]


# -- reading the copy ------------------------------------------------------------------------------------------------

@dataclass
class _Copy:
    """The open copy, any schema: a table or column it lacks reads as nothing and is noted once."""
    conn: store.Connection
    columns: dict[str, frozenset[str]] = field(default_factory=dict)
    absent: dict[str, None] = field(default_factory=dict)

    def has(self, table: str, column: str | None = None) -> bool:
        if table not in self.columns:
            self.columns[table] = frozenset(row[1] for row in self.conn.execute(f'PRAGMA table_info({table})'))
        found = self.columns[table]
        missing = table if not found else (
            f'{table}.{column}' if column not in (None, 'rowid') and column not in found else None)
        if missing is not None:
            self.absent[missing] = None
        return missing is None

    def rows(self, table: str, columns: Iterable[str], where: str = '1', values: Iterable[object] = (),
             order: str = 'rowid') -> list[dict[str, Any]]:
        """`where` names only columns the caller knows are there."""
        if not self.has(table):
            return []
        columns = tuple(columns)
        chosen = ', '.join(f'{column} AS "{column}"' if self.has(table, column) else f'NULL AS "{column}"'
                           for column in columns)
        found = self.conn.execute(f'SELECT {chosen} FROM {table} WHERE {where} ORDER BY {order}', tuple(values))
        return [dict(zip(columns, row)) for row in found]


def own_copy(root: Path, name: object) -> Path | None:
    """The database copy a merge record names; its files' images lie beside it, under that name less `.db`. None: it
    names a file elsewhere. A database that came with a project's files must have none opened or written, so the text is
    judged before the disk is touched. Refusal: a link there."""
    if not _COPY_NAME.fullmatch(str(name)):
        return None
    folder, file = str(name).split('/')
    own_folder(root, folder, file.removesuffix('.db'))
    return own_folder(root, folder, file)


def snapshot_path(root: Path, record: store.MergeRecord) -> Path:
    """The copy merge `record` made, by its record. UndoRefused: the record names none, or no file of its own."""
    if not record.snapshot:
        raise UndoRefused(NO_SNAPSHOT.format(number=record.id))
    path = own_copy(root, record.snapshot)
    if path is None:
        raise UndoRefused(NOT_ITS_OWN.format(number=record.id, name=_one_line(str(record.snapshot))))
    return path


def read_before(path: Path, record: store.MergeRecord) -> Before:
    """The copy at `path` as plain values, its connection closed again: call it before the write transaction.
    UndoRefused: undone already, or a copy that is missing, unreadable or not this merge's."""
    if not record.sources:
        raise UndoRefused(_undone(record))
    ids = {source['old_id']: tuple(source['ids']) for source in record.sources if type(source.get('old_id')) is int}
    if len(ids) != len(record.sources):
        raise UndoRefused(RECORD_DAMAGED.format(number=record.id))
    try:
        with foreign_reading(path) as conn:
            found = None if conn is None else _read_copy(conn, path, record, ids)
    except store.StoreError as error:
        raise UndoRefused(UNREADABLE.format(number=record.id, path=path.as_posix(), error=error)) from error
    # judged after the block: foreign_reading turns every error raised inside it into its own
    if found is None:
        raise UndoRefused(MISSING.format(number=record.id, path=path.as_posix()))
    if why := _another_copy(found, record, ids):
        raise UndoRefused(NOT_THIS_MERGE.format(number=record.id, path=path.as_posix(), why=why))
    # only now: with the record's own ids among them the check above could never fail
    return replace(found, sources=tuple(replace(source, former_ids=tuple(
        sid for sid in dict.fromkeys((*source.former_ids, *ids[source.row])) if sid != source.conversation_id))
        for source in found.sources))


def _undone(record: store.MergeRecord) -> str:
    said = record.counts.get('undone')
    return UNDONE.format(number=record.id, at=said.get('at') if isinstance(said, dict) else 'before')


def _another_copy(before: Before, record: store.MergeRecord, ids: Mapping[int, tuple[str, ...]]) -> str | None:
    """Why the copy is not the one this merge made: read right before it wrote, it holds each source under its own row
    and id, the open jobs and questions the merge counted (its plan id lets neither change in between), no merge
    from this one on (a merge's number is never used again), and the row numbers the merge took down. Never compared
    with the live store: a good copy cannot fail. `before`: with the copy's ids alone."""
    later = [number for number in before.records if number >= record.id]
    if later:
        return HOLDS_IT.format(found=min(later))
    own = {source.row: {source.conversation_id, *source.former_ids} for source in before.sources}
    for row, known in ids.items():
        if row not in own or not own[row] & set(known):
            return NO_CHAT_THERE.format(row=row)
    if before.target is not None and not before.target_values:
        return NO_TARGET_THERE.format(row=before.target)
    for row, found in before.open_counts.items():
        counted = record.counts.get(str(row))
        if isinstance(counted, Mapping) and {what: count for what, count in counted.items() if count} != {
                what: count for what, count in found.items() if count}:
            return OTHER_COUNTS.format(row=row)
    if before.marks is not None:
        other = [table for table, (copied, _) in before.marks.numbers.items() if before.highest[table] != copied]
        if other:
            return OTHER_NUMBERS.format(tables=', '.join(other))
        unlike = [table for table, digest in before.marks.read_before.items() if before.read.get(table) != digest]
        return OTHER_READ.format(tables=', '.join(unlike)) if unlike else None
    return None


def _target_then(record: store.MergeRecord, sources: Collection[int]) -> int | None:
    """The target's row at the merge, from the parties the record counted: `merges.target` follows an adoption."""
    parties = {int(key) for key in record.counts if key.isascii() and key.isdigit()} - set(sources)
    return parties.pop() if len(parties) == 1 else None


def _marks(values: Collection[object]) -> str:
    return ', '.join('?' * len(values))


def _read_copy(conn: store.Connection, path: Path, record: store.MergeRecord, ids: Mapping[int, tuple[str, ...]]) -> Before:
    verdict = conn.execute('PRAGMA quick_check(1)').fetchone()[0]
    if verdict != 'ok':
        raise store.StoreDamaged(path, str(verdict))
    copy, rows, target, marks = _Copy(conn), tuple(ids), _target_then(record, ids), marks_of(record)
    own = f'({_marks(rows)})'
    parties = rows if target is None else (*rows, target)
    target_row = copy.rows('sessions', (*TARGET_KEEPS, 'queue_done'), 'id = ?', (target,)) if target is not None else []
    seats = copy.rows('role_bindings', ('role', 'holder', 'reserved_for', 'revision'), order='role')
    members = copy.rows('role_members', roles.Member.__dataclass_fields__,
                        f'member_id IN ({_marks(parties)})', map(str, parties), 'role, member_id')
    has_settings, sources = copy.has('settings'), _sources(copy, own, rows)
    return Before(
        merge=record.id, at=record.at, path=path.as_posix(), schema=conn.execute('PRAGMA user_version').fetchone()[0],
        new_name=record.new_name, names=_names(record, sources),
        sources=sources, target=target, target_values=target_row[0] if target_row else {},
        jobs=_jobs(copy, own, rows),
        notes={row['id']: NoteBefore(**row)
               for row in copy.rows('notes', ('id', 'owner', 'job'), f'owner IN {own}', rows)},
        queue_names={row['id']: row['owner_name'] for row in copy.rows('jobs', ('id', 'owner_name'), 'owner = ?', (target,))},
        holders={(held.table, column): {row['id']: row[column] for row in copy.rows(held.table, ('id', column))}
                 for held in HELD for column in held.columns},
        newest=max((str(row[column]) for table, column in _STAMPS for row in copy.rows(table, (column,)) if row[column]),
                   default=''),
        marks=marks, highest=highest_numbers(conn) if marks is not None else {},
        read=read_digest(read_rows(conn)) if marks is not None else {},
        open_counts={row: _open_counts(conn, row) for row in parties},
        questions=tuple(QuestionBefore(row.pop('session'), row.pop('id'), **row) for row in copy.rows(
            'asks', ('session', 'id', 'at', 'run', 'why', 'job', 'blocks'), f'session IN {own}', rows, 'session, id')),
        ask_maps={source['old_id']: {int(old): new for old, new in (source.get('ask_map') or {}).items()}
                  for source in record.sources},
        askers=_askers(copy), target_asks=frozenset((row['id'], (row['at'], row['run'], row['why'])) for row in copy.rows(
            'asks', ('id', 'at', 'run', 'why'), 'session = ?', (target,))),
        asked=tuple(LogBefore(row['session'], row['id'], (row['at'], row['run'], row['why']))
                                          for row in copy.rows('ask_log', ('session', 'id', 'at', 'run', 'why'),
                                                               f'session IN {own}', rows)),
        leads=_leads(copy, own, rows), members=tuple(roles.Member(**row) for row in members),
        seats={row['role']: SeatBefore(**row) for row in seats},
        role_log_end=max((row['rowid'] for row in copy.rows('role_log', ('rowid',))), default=0),
        own_jobs={int(row): frozenset(jobs) for row, jobs in (roles.own_job_lists(conn) if has_settings else {}).items()
                  if row.isascii() and row.isdigit()},
        references=_named(copy, REFERENCES, ids), not_turned=_named(copy, NOT_TURNED_BACK, ids),
        records={row['id']: row['target'] for row in copy.rows('merges', ('id', 'target'), order='id')},
        retired=tuple(RetiredName(row['name'], row['name_key'], row['target'], row['merge_id']) for row in copy.rows(
            'merged_sessions', ('name', 'name_key', 'target', 'merge_id'))),
        absent=tuple(copy.absent))


def _names(record: store.MergeRecord, sources: Iterable[SourceBefore]) -> frozenset[str]:
    found = [source.name for source in sources]
    found += [source.get(key) for source in record.sources for key in ('name', 'registered', 'noted')]
    return frozenset(name.strip().casefold() for name in found if isinstance(name, str) and name.strip())


def _sources(copy: _Copy, own: str, rows: tuple[int, ...]) -> tuple[SourceBefore, ...]:
    former: dict[int, list[str]] = {}
    for row in copy.rows('former_ids', ('session', 'conversation_id'), f'session IN {own}', rows, 'session, position'):
        former.setdefault(row['session'], []).append(row['conversation_id'])
    found = {row['id']: row for row in copy.rows('sessions', (
        'id', 'conversation_id', 'name', 'note', 'cwd', 'extra', 'ask_last', 'queue_done', 'parent', 'key_flag'),
        f'id IN {own}', rows)}
    return tuple(SourceBefore(
        row=row, conversation_id=mine['conversation_id'], name=mine['name'], note=mine['note'], cwd=mine['cwd'] or '',
        extra=mine['extra'], ask_last=mine['ask_last'] or 0, queue_done=tuple(_queue_done(mine['queue_done'])),
        parent=mine['parent'], key_flag=mine['key_flag'],
        former_ids=tuple(former.get(row, ())))
        for row in rows if (mine := found.get(row)) is not None)


def _askers(copy: _Copy) -> dict[Question, frozenset[int]]:
    found: dict[Question, set[int]] = {}
    for row in copy.rows('asks', ('session', 'at', 'run', 'why')):
        found.setdefault((row['at'], row['run'], row['why']), set()).add(row['session'])
    return {text: frozenset(chats) for text, chats in found.items()}


def _rowids(copy: _Copy, table: str, column: str, within: str, values: tuple[int, ...]) -> dict[int, frozenset[int]]:
    found: dict[int, set[int]] = {}
    for row in copy.rows(table, ('rowid', column), f'{column} IN ({within})', values):
        found.setdefault(row[column], set()).add(row['rowid'])
    return {number: frozenset(rowids) for number, rowids in found.items()}


def _jobs(copy: _Copy, own: str, rows: tuple[int, ...]) -> dict[int, JobBefore]:
    history = _rowids(copy, 'job_history', 'job', f'SELECT id FROM jobs WHERE owner IN {own}', rows)
    found = copy.rows('jobs', ('id', 'owner', 'title', 'origin', 'owner_name', 'stage', 'next_rank', 'current',
                               'set_aside', 'closed_at', 'closed_how'), f'owner IN {own}', rows, 'id')
    return {row['id']: JobBefore(**{**row, 'current': bool(row['current'])},
                                 history=history.get(row['id'], frozenset())) for row in found}


def _leads(copy: _Copy, own: str, rows: tuple[int, ...]) -> dict[int, LeadBefore]:
    history = _rowids(copy, 'project_history', 'project', f'SELECT id FROM projects WHERE lead IN {own}', rows)
    return {row['id']: LeadBefore(row['id'], row['lead'], row['closed_at'] is not None,
                                  history.get(row['id'], frozenset()))
            for row in copy.rows('projects', ('id', 'lead', 'closed_at'), f'lead IN {own}', rows, 'id')}


def _named(copy: _Copy, references: Iterable[Reference], ids: Mapping[int, tuple[str, ...]]) -> Named:
    """Per column, each row of the copy that names a source there."""
    found: dict[Column, dict[Key, Was]] = {}
    for reference in references:
        if reference.holds == UNREAD:
            continue
        sources: dict[object, int] = {sid: row for row, known in ids.items() for sid in known} \
            if reference.holds == CONVERSATION else {_stored(reference, row): row for row in ids}
        for column in reference.columns:
            keys = found.setdefault((reference.table, column), {})
            if not copy.has(reference.table) or not copy.has(reference.table, column):
                continue
            for row in copy.rows(reference.table, dict.fromkeys((*reference.key, *reference.same, column)),
                                 f'{column} IN ({_marks(sources)})', sources, ', '.join(reference.key)):
                keys[tuple(row[part] for part in reference.key)] = Was(
                    sources[row[column]], tuple(row[part] for part in reference.same))
    return found


def _stored(reference: Reference, row: int) -> object:
    return str(row) if reference.holds == TEXT else row


# -- may it be undone ------------------------------------------------------------------------------------------------

def open_records(conn: store.Connection) -> list[store.MergeRecord]:
    """The merges that still stand, oldest first: an undone one keeps its row, its sources empty."""
    return [record for record in store.merge_records(conn) if record.sources]


def refusals(conn: store.Connection, before: Before, record: store.MergeRecord, target: int) -> list[str]:
    """Why the live store does not take the chats back; the writers below refuse on the same lines."""
    return _record_refusals(conn, before, record, target) or _row_refusals(conn, before)


def _record_refusals(conn: store.Connection, before: Before, record: store.MergeRecord, target: int) -> list[str]:
    records = {record.id: record for record in store.merge_records(conn)}
    live = records.get(before.merge)
    if live is None:
        return [NO_RECORD.format(number=before.merge)]
    if not live.sources:
        return [_undone(live)]
    if live.target != target or live.sources != record.sources:
        return [RECORD_CHANGED.format(number=before.merge)]
    later = [number for number, other in records.items()
             if number > before.merge and other.sources and other.target == target]
    if later:
        return [LATER_MERGE.format(later_number=max(later))]
    with store.classified(conn.path):
        earlier = {row['id'] for row in conn.execute('SELECT id FROM merges WHERE id < ?', (before.merge,))}
    if earlier != set(before.records):  # the copy of another merge of the same chats, under this one's file name
        return [NOT_THIS_MERGE.format(number=before.merge, path=before.path, why=OTHER_RECORDS)]
    return []


def _row_refusals(conn: store.Connection, before: Before) -> list[str]:
    lines = []
    with store.classified(conn.path):
        for source in before.sources:
            if conn.execute('SELECT 1 FROM sessions WHERE id = ?', (source.row,)).fetchone() is not None:
                lines.append(ROW_TAKEN.format(row_number=source.row, number=before.merge))
            elif _row_with(conn, source.conversation_id) is not None:
                lines.append(CHAT_BACK.format(short_id=source.conversation_id[:8], number=before.merge))
    return lines


def _row_with(conn: store.Connection, conversation_id: str) -> int | None:
    """The row that has this id now or had it before a /clear; a merge's target is not followed."""
    return store._key_of(conn, conversation_id, follow_merged=False)


# -- the chat's row --------------------------------------------------------------------------------------------------

def put_row_back(conn: store.Connection, before: Before, record: store.MergeRecord, target: int, stamp: str,
                 taken: Collection[str] = ()) -> RowsBack:
    """Each source's row under its old number, with its former ids. `taken`: names of running chats the store does not
    know (Claude Code's own records). Not restored: its process, key flag, opened state, status line, usage, starts and
    agents. `ask_last` is the copy's: whoever gives it questions back raises it. UndoRefused: refusals()."""
    if lines := refusals(conn, before, record, target):
        raise UndoRefused(lines[0])
    names: dict[int, str | None] = {}
    left: list[Left] = []
    with store.classified(conn.path):
        for source in before.sources:
            name = source.name or None
            if name is not None and _is_name_used(conn, name, taken):
                left.append(Left('sessions', 'name', (source.row,), source.row, NAME_IN_USE.format(name=name)))
                name = None
            parent = source.parent
            if parent is not None and parent not in before.rows and store.conversation_of(conn, parent) is None:
                if parent == before.target:
                    parent = target  # the same chat: an adoption gave it another row
                else:
                    left.append(Left('sessions', 'parent', (source.row,), source.row, NO_PARENT))
                    parent = None
            reopened = [number for number in source.queue_done if conn.execute(
                'SELECT 1 FROM jobs WHERE id = ? AND closed_at IS NULL', (number,)).fetchone() is not None]
            left += [Left('sessions', 'queue_done', (source.row,), source.row, OPEN_AGAIN, number)
                     for number in reopened]
            finished = [number for number in source.queue_done if number not in reopened]
            conn.execute('INSERT INTO sessions (id, conversation_id, has_file, note, name, cwd, updated_at, ask_last, '
                         'queue_done, extra, parent) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)',
                         (source.row, source.conversation_id, source.note, name, source.cwd, stamp, source.ask_last,
                          json.dumps(finished), source.extra, parent))
            names[source.row] = name
            left += _put_former_back(conn, source)
        left += _target_keeps(conn, before, target)
    return RowsBack(names, tuple(left))


def _is_name_used(conn: store.Connection, name: str, taken: Collection[str]) -> bool:
    """Case apart: a chat with a record or being opened, a chat of another tool, or one of `taken`. A role's shelf row
    is no chat."""
    wanted = name.strip().casefold()
    held = (row['name'] for row in conn.execute(
        'SELECT name, conversation_id FROM sessions WHERE name IS NOT NULL AND (has_file = 1 '
        'OR opened_state IS NOT NULL)')
        if not row['conversation_id'].startswith(SHELF_PREFIX))
    return any(wanted == other.strip().casefold() for other in (*held, *taken)) or bool(same_name_lines(conn, [name]))


def _put_former_back(conn: store.Connection, source: SourceBefore) -> list[Left]:
    left, position = [], 0
    for sid in source.former_ids:
        holder = _row_with(conn, sid)
        if holder is not None:
            left.append(Left('former_ids', 'session', (sid,), source.row, ID_IN_USE, holder))
            continue
        conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, ?)',
                     (sid, source.row, position))
        position += 1
    return left


def _target_keeps(conn: store.Connection, before: Before, target: int) -> list[Left]:
    """What differs in the target's row since the copy; nothing to compare once another row adopted it."""
    if target != before.target:
        return []
    now = conn.execute(f'SELECT {", ".join(TARGET_KEEPS)} FROM sessions WHERE id = ?', (target,)).fetchone()
    return [Left('sessions', column, (target,), None, STAYS_AS_LEFT, now[column]) for column in TARGET_KEEPS
            if f'sessions.{column}' not in before.absent and now[column] != before.target_values[column]]


# -- the plain references --------------------------------------------------------------------------------------------

_MOVES = tuple(re.compile(_pattern(template)) for template in (MOVED_TO, MOVED_NOTE, MOVE_NOTE, QUEUED_TO, MERGE_MOVED))
_MERGE_MOVE = re.compile(_pattern(MERGE_MOVED))


def moved_since(conn: store.Connection, before: Before) -> dict[int, str]:
    """The sources' jobs given on since the merge, each with its newest history note that says so. Not such a move: this
    merge's own row, and that of a merge undone since."""
    with store.classified(conn.path):
        undone = {record.at for record in store.merge_records(conn) if not record.sources}
        rows = conn.execute('SELECT rowid AS number, job, at, note FROM job_history ORDER BY rowid').fetchall()
    found: dict[int, str] = {}
    for row in rows:
        job, note = before.jobs.get(row['job']), bare_note(row['note'] or '')
        if job is None or row['number'] in job.history or not any(pattern.fullmatch(note) for pattern in _MOVES):
            continue
        if not (_MERGE_MOVE.fullmatch(note) and row['at'] in {before.at, *undone}):
            found[job.id] = note
    return found


def turn_back(conn: store.Connection, before: Before, target: int,
              held: Mapping[Column, Mapping[Key, str]] | None = None) -> TurnedBack:
    """Each REFERENCES column that named a source in the copy and names `target` now: the source again. `held`: keys
    that stay whatever they say, with the reason (an answer whose question stays). Call it after put_row_back."""
    kept = {column: dict(keys) for column, keys in (held or {}).items()}
    kept.setdefault(('jobs', 'origin_from'), {}).update({(number,): JOB_MOVED for number in moved_since(conn, before)})
    counts: dict[Column, int] = {}
    left: list[Left] = []
    with store.classified(conn.path):
        for reference in REFERENCES:
            where = ' AND '.join(f'{part} = ?' for part in reference.key)
            for column in reference.columns:
                place = (reference.table, column)
                counts[place] = 0
                for key, was in before.references[place].items():
                    row = conn.execute(f'SELECT {", ".join((column, *reference.same))} FROM {reference.table} '
                                       f'WHERE {where}', key).fetchone()
                    now = None if row is None else row[0]
                    if row is not None and now == _stored(reference, was.source):
                        continue  # a source's own row, put back whole
                    reason = kept.get(place, {}).get(key) or (
                        GONE if row is None else CHANGED if tuple(row)[1:] != was.same else
                        None if now == _stored(reference, target) else NOBODY if now is None else ELSEWHERE)
                    if reason is not None:
                        left.append(Left(*place, key, was.source, reason, now))
                        continue
                    conn.execute(f'UPDATE {reference.table} SET {column} = ? WHERE {where}',
                                 (_stored(reference, was.source), *key))
                    counts[place] += 1
    return TurnedBack(counts, tuple(left))


# -- the merge records -----------------------------------------------------------------------------------------------

def put_records_back(conn: store.Connection, before: Before, record: store.MergeRecord, target: int, stamp: str,
                     by: str, snapshot: str) -> RecordsBack:
    """The merge closed: its row stays (a deleted one frees its number) with no source in it, its retired names free.
    Earlier merges into a source point to it again, and a name this merge took from an open one is that one's again.
    `by`: who undid it; `snapshot`: the undo's own database copy. UndoRefused: undone meanwhile, or a
    later merge stands."""
    if lines := _record_refusals(conn, before, record, target):
        raise UndoRefused(lines[0])
    left: list[Left] = []
    with store.classified(conn.path):
        freed = {row['name_key']: row['name'] for row in conn.execute(
            'SELECT name, name_key FROM merged_sessions WHERE merge_id = ? ORDER BY rowid', (before.merge,))}
        undone = {'at': stamp, 'by': by, 'names': list(freed.values()), 'snapshot': snapshot}
        conn.execute('DELETE FROM merged_sessions WHERE merge_id = ?', (before.merge,))
        conn.execute("UPDATE merges SET sources = '[]', counts = ? WHERE id = ?",
                     (json.dumps({**record.counts, 'undone': undone}), before.merge))
        returned = []
        for number, then in before.records.items():
            if then not in before.rows:
                continue
            now = conn.execute('SELECT target FROM merges WHERE id = ?', (number,)).fetchone()['target']
            if now == target:
                conn.execute('UPDATE merges SET target = ? WHERE id = ?', (then, number))
                returned.append(number)
            else:
                left.append(Left('merges', 'target', (number,), then, ELSEWHERE, now))
        names = _put_names_back(conn, before, record, target, freed, left)
    return RecordsBack(tuple(freed.values()), tuple(returned), tuple(names), tuple(left))


def _put_names_back(conn: store.Connection, before: Before, record: store.MergeRecord, target: int,
                    freed: Mapping[str, str], left: list[Left]) -> list[str]:
    """The names earlier merges had retired: turned back with their merge's target, or given back when this merge had
    taken them. One a later merge took stays there."""
    standing = {other.id: other.target for other in open_records(conn)}
    ours = {name.casefold() for source in record.sources for name in (source.get('name'), source.get('registered'))
            if isinstance(name, str)}
    names = []
    for then in before.retired:
        source = then.target if then.target in before.rows else None
        now = conn.execute('SELECT target, merge_id FROM merged_sessions WHERE name_key = ?',
                           (then.name_key,)).fetchone()
        reason = None
        if now is None and then.name_key in freed:
            into = standing.get(then.merge)
            if into is None or store.conversation_of(conn, into, kept=True) is None:  # `forget` frees its names
                reason = RECORD_CLOSED.format(number=then.merge)
            else:
                conn.execute('INSERT INTO merged_sessions (name, name_key, target, merge_id) VALUES (?, ?, ?, ?)',
                             (then.name, then.name_key, into, then.merge))
                names.append(then.name)
        elif now is not None and now['merge_id'] == then.merge:
            if source is not None and now['target'] == target:
                conn.execute('UPDATE merged_sessions SET target = ? WHERE name_key = ?', (source, then.name_key))
                names.append(then.name)
            elif source is not None:
                reason = ELSEWHERE
        elif now is not None and (source is not None or then.name_key in ours):
            reason = NAME_TAKEN_ON.format(number=now['merge_id'])
        elif source is not None:
            reason = GONE
        if reason is not None:
            left.append(Left('merged_sessions', 'target', (then.name,), source, reason,
                             None if now is None else now['target']))
    return names
