"""merge --undo N: a merge's chats back as chats of their own. The dry run carries the undo out on a copy of the
database in memory and prints it; --apply prints the same after its own database copy and one write transaction,
rolled back whole when the plan id differs or the proof fails. Writes no file but that copy. Part of sessions.py, one
module per area."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import sessions_merge_back as back
import sessions_merge_back_jobs as jobs_back
import sessions_notes_store as notes_store
import sessions_store as store
from sessions_base import _one_line, _stamp, config_root, DATABASE, process_state, Record, Refusal
from sessions_coordination import _plan_named, Coordinator, grant_for, project_coordinator
from sessions_seat import project_seat
from sessions_day import _is_coordinator
from sessions_directory import _mine, _session_caller, build_directory, Caller, Directory
from sessions_files import _reading, load_session_files
from sessions_merge_apply import _copy_store, _discard, _relative, _transaction, BACKUP, OLDER, PLAN_CHANGED
from sessions_merge_proof import live_names
from sessions_merge_text import NO_PLAN, READY, REFUSED, REFUSED_REASON, SNAPSHOT_STAMP, STAMP_SHOWN
from sessions_merge_undo_text import files_block, files_of, jobs_said, read_facts, read_files, undo_lines

NOT_YOURS = 'only the chat merge {number} went into, or the coordinator, undoes it: this chat is neither'
TARGET_GONE = 'the chat merge {number} went into was forgotten: it cannot be undone'
GRANT = '{holder} holds a grant for {jobs}, which would go back: let it finish or ask the coordinator to drop it'
NOT_PROVED = 'the undo would not come out right: {line}'
SNAPSHOT = 'snapshot: --apply first copies the database to {path}'
APPLY = "sessions.py merge --undo {number} --apply --plan {plan_id}: only on the user's own word typed in this window."
COPY_FAILED = 'snapshot failed, nothing written: {error}'
ROLLED_BACK = 'undo rolled back, nothing written:'
UNDONE_NOW = 'merge {number} undone:'
OWN_COPY = 'the database from before this undo: {path}'
OPEN_AGAIN = 'to open it again: sessions.py resume {chat_key}'
TOLD = '{holder} has a note about it'
NOTE_TITLE = 'merge {number} was undone by {by}: {chats} on their own again'
NOTE_TEXT = 'Went back: {jobs}. What stayed with you: sessions.py jobs, sessions.py notes --all.'


@dataclass(frozen=True)
class Carried:
    """The undo carried out on one connection, not committed."""
    plan_id: str
    lines: tuple[str, ...]
    refusals: tuple[str, ...]  # of the work that would go back
    failures: tuple[str, ...]
    jobs: str  # the open ones by number, the closed ones counted: what a note says
    chat_keys: tuple[str, ...]
    names: tuple[str, ...]
    holder: str


def caller_refusal(conn: store.Connection, caller: Caller, coordinator: Coordinator | None, record: store.MergeRecord
                   ) -> str | None:
    """Who may undo a merge, the one place: the chat it went into, found as `merge` finds its own caller, or the
    coordinator, proven by its process. A merged chat's own open tab is neither: its id is not followed to the target.
    `caller` is a proven Claude session already (_session_caller)."""
    if _own_row(conn, caller) == record.target:
        return None
    if coordinator is not None and _is_coordinator(caller, coordinator, process_state):
        return None
    return NOT_YOURS.format(number=record.id)


def _own_row(conn: store.Connection, caller: Caller) -> int | None:
    mine, _ = _mine(caller, load_session_files(caller.root))
    return back._row_with(conn, mine.session_id) if mine is not None else None


def run_undo(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """Exit 0; 1 when refused, the plan changed, the copy failed or the transaction rolled back."""
    number: int = args.undo
    caller = _session_caller(root, env, writes=False)
    directory = build_directory(config_root(env), env, now, state_of=process_state, caller=caller)
    path = _copy_path(caller.root, number, now)
    with _reading(caller.root) as conn:
        record = _record(conn, number)
        before, refusals = _judge(conn, caller, directory, record, number)
        carried = None
        if conn is not None and record is not None and before is not None:
            with _in_memory(conn) as copy:
                carried = _carry_out(copy, caller, directory, before, record, now, path)
            refusals += [*carried.refusals, *(NOT_PROVED.format(line=line) for line in carried.failures)]
    if refusals or carried is None or before is None:
        body = carried.lines if carried is not None and not args.apply else _files_left(caller.root, record, refusals)
        print('\n'.join([REFUSED, *(f'  {line}' for line in refusals), *body, NO_PLAN.format(reason=REFUSED_REASON)]))
        return 1
    if not args.apply:
        shown = path.with_name(f'pre-undo-{number}-{STAMP_SHOWN}.db').as_posix()
        print('\n'.join([READY, *carried.lines, SNAPSHOT.format(path=shown), f'plan {carried.plan_id}',
                         APPLY.format(number=number, plan_id=carried.plan_id)]))
        return 0
    if carried.plan_id != args.plan:
        print(PLAN_CHANGED)
        return 1
    return _apply(caller, env, now, number, args.plan, before, path)


def _files_left(root: Path, record: store.MergeRecord | None, refusals: list[str]) -> list[str]:
    """An undone merge's files again, whoever may undo it alone: the list was in one output, and they wait for hands."""
    if record is None or record.sources or refusals != [back._undone(record)]:
        return []
    try:
        return files_block(files_of(root, record))
    except Refusal as refused:
        return [f'  {refused}']


def _apply(caller: Caller, env: Mapping[str, str], now: datetime, number: int, plan_id: str, before: back.Before,
           path: Path) -> int:
    try:
        _copy_store(caller.root, path)
    except (OSError, Refusal, store.StoreError) as error:
        print(COPY_FAILED.format(error=error))
        return 1
    lines, failures = _transaction(caller.root, (path,), lambda conn: _undo(conn, env, now, number, plan_id, before, path))
    if failures:
        _discard((path,))
        print('\n'.join([ROLLED_BACK, *(f'  {line}' for line in failures)]))
        return 1
    print('\n'.join([UNDONE_NOW.format(number=number), *lines, OWN_COPY.format(path=path.as_posix()),
                     OLDER.format(state='state this undo changed')]))
    return 0


def _undo(conn: store.Connection, env: Mapping[str, str], now: datetime, number: int, plan_id: str, before: back.Before,
          path: Path) -> tuple[list[str], list[str]]:
    """Everything judged and planned again on this transaction's rows. The id is compared with what was done, not with
    a plan of it: any failure returned here rolls back all of it."""
    root = config_root(env)
    caller = _session_caller(root, env, writes=False)
    directory = build_directory(root, env, now, state_of=process_state, caller=caller)
    record = _record(conn, number)
    _, refusals = _judge(conn, caller, directory, record, number, before)
    if refusals or record is None:
        return [], refusals
    carried = _carry_out(conn, caller, directory, before, record, now, path)
    if carried.refusals or carried.plan_id != plan_id:
        return [], list(carried.refusals) or [PLAN_CHANGED]
    if carried.failures:
        return [], list(carried.failures)
    lines = [*carried.lines, *(OPEN_AGAIN.format(chat_key=chat_key) for chat_key in carried.chat_keys)]
    own = _own_row(conn, caller)
    if own != record.target:
        by = _name(caller, directory)
        notes_store.add_note(conn, record.target, NOTE_TITLE.format(number=number, by=by, chats=', '.join(carried.names)),
                             NOTE_TEXT.format(jobs=carried.jobs), 'notice', 'notice', _stamp(now), origin_from=own, origin_name=by)
        lines.append(TOLD.format(holder=carried.holder))
    return lines, []


# -- may it be undone ------------------------------------------------------------------------------------------------

def _record(conn: store.Connection | None, number: int) -> store.MergeRecord | None:
    return None if conn is None else next((each for each in store.merge_records(conn) if each.id == number), None)


def _judge(conn: store.Connection | None, caller: Caller, directory: Directory, record: store.MergeRecord | None,
           number: int, before: back.Before | None = None) -> tuple[back.Before | None, list[str]]:
    """The merge's copy when the undo can be worked out from it, and every refusal known before that. A chat that may not
    undo it hears that alone: the rest tells of other chats' work."""
    if conn is None or record is None:
        return None, [back.NO_RECORD.format(number=number)]
    if (who := caller_refusal(conn, caller, project_coordinator(caller.root), record)) is not None:
        return None, [who]
    if not record.sources:
        return None, [back._undone(record)]
    if store.conversation_of(conn, record.target, kept=True) is None:
        return None, [TARGET_GONE.format(number=number)]
    try:
        before = before or back.read_before(back.snapshot_path(caller.root, record), record)
    except Refusal as refused:
        return None, [str(refused)]
    against = back.refusals(conn, before, record, record.target)
    return (None if against else before), against


def _work_refusals(conn: store.Connection, caller: Caller, directory: Directory, record: store.MergeRecord,
                   decided: jobs_back.Decided, holder: str) -> list[str]:
    """A running target must not lose its current job, nor a grant its jobs, without knowing."""
    lines = []
    running = _running(conn, directory, record.target)
    if decided.run_it_there and running is not None and _own_row(conn, caller) != record.target:
        lines.append(decided.run_it_there)
    seated = project_seat(caller.root)
    if seated is None:
        return lines
    coordinator = seated.record
    grants = [grant for grant in coordinator.grants if back._row_with(conn, grant.session_id) == record.target]
    by_process = grant_for(coordinator, running.session_id, running) if running is not None else None
    named = {job for grant in (*grants, *([by_process] if by_process is not None else [])) for job in _plan_named(grant.tasks)}
    if held := sorted(named & decided.jobs.back.keys()):
        lines.append(GRANT.format(holder=holder, jobs=', '.join(f'j{job}' for job in held)))
    return lines


def _running(conn: store.Connection, directory: Directory, target: int) -> Record | None:
    return next((row.record for row in directory.running if back._row_with(conn, row.session_id) == target
                 or row.session_id == directory.aliases.get(store.conversation_of(conn, target) or '')), None)


# -- carried out -----------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _in_memory(conn: store.Connection) -> Iterator[store.Connection]:
    """A copy of the whole database that no other process sees and that ends here."""
    copy = sqlite3.connect(':memory:', isolation_level=None, factory=store.Connection)
    try:
        copy.path, copy.row_factory = conn.path, store._row
        with store.classified(conn.path):
            conn.backup(copy)
        store.begin_write(copy)
        yield copy
    finally:
        copy.close()


def _carry_out(conn: store.Connection, caller: Caller, directory: Directory, before: back.Before,
               record: store.MergeRecord, now: datetime, path: Path) -> Carried:
    taken = live_names(directory)
    board = (caller.root / DATABASE).parent
    called = _called(conn, directory, record.target)
    decided = jobs_back.decide(conn, before, record.target, taken, called)
    facts = read_facts(conn, before, decided, record, taken, called)
    refusals = _work_refusals(conn, caller, directory, record, decided, facts.holder)
    done = jobs_back.put_back(conn, before, decided, record, record.target, _stamp(now), _name(caller, directory),
                              _relative(board, path), taken)
    files = read_files(caller.root, Path(before.path).with_suffix(''))
    return Carried(_plan_id(before, decided, done, record), tuple(undo_lines(before, decided, done, facts, files)),
                   tuple(refusals), done.failures, jobs_said(decided, facts), tuple(facts.chat_keys.values()),
                   tuple(facts.names.values()), facts.holder)


def _called(conn: store.Connection, directory: Directory, target: int) -> str | None:
    """The target's name by its title. None: it has none, or is not listed."""
    own = store.conversation_of(conn, target) or ''
    current = directory.aliases.get(own, own)
    name = directory.display.get(current)
    return name if name and name not in (own[:8], current[:8]) else None


def _name(caller: Caller, directory: Directory) -> str:
    return _one_line(directory.display.get(caller.session_id) or caller.session_id[:8])


def _plan_id(before: back.Before, decided: jobs_back.Decided, done: jobs_back.PutBack, record: store.MergeRecord) -> str:
    """Each row's key with where it goes. Never a stage, a text or a reason: work that goes on moves nothing."""
    groups = {name: [sorted(group.back.items()), sorted((key, stay.kind) for key, stay in group.stays.items()),
                     sorted(group.elsewhere), sorted(group.gone)]
              for name, group in (('jobs', decided.jobs), ('notes', decided.notes), ('questions', decided.questions),
                                  ('leads', decided.leads))}
    left = [*done.rows.left, *done.turned.left, *done.records.left, *done.left]
    data = {'merge': before.merge, 'target': record.target, 'names': sorted(done.rows.names.items()), 'groups': groups,
            'numbers': sorted(decided.question_numbers.items()), 'later': sorted(decided.later_notes.items()),
            'later stays': sorted(decided.later_stays), 'own notes': sorted(decided.own_notes),
            'queue names': sorted(decided.queue_names.items()),
            'places': [[place.member.role, place.member.member_id, place.member.left_at is None, place.target]
                       for place in decided.places],
            'records': [done.records.freed, done.records.records, done.records.names],
            'left': sorted([each.table, each.column, [str(part) for part in each.key]] for each in left)}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:12]


def _copy_path(root: Path, number: int, now: datetime) -> Path:
    stamp = now.astimezone(timezone.utc).strftime(SNAPSHOT_STAMP)
    return (root / DATABASE).parent / BACKUP / f'pre-undo-{number}-{stamp}.db'
