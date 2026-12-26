"""merge's database fold (j219, spec 2026-11-30 M3): one source's rows into the target, by SQL, inside the write
transaction apply opened (task 9). Opens no transaction, writes no session record, leaves the coordinator's data to
apply (read once, after every fold). Returns its lines for apply's output. Part of sessions.py, one module per area
(j207)."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable

import sessions_role_standby as standby
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import MERGE_MOVED, QUEUE_DONE_MAX
from sessions_seat import record_in
from sessions_merge import ASKS_KEPT, DISSOLVED, RENUMBERED
from sessions_merge_files import UNNAMED  # a history note's name for a source with none (T8 review m8)

MOVED = MERGE_MOVED  # job_history, by 'command': an admin note (j478 B)
LEAD_MOVED = 'lead moved from {source} (merge)'  # project_history, by 'command'


@dataclasses.dataclass(frozen=True)
class _Fold:
    """One source's fold: the pair, every party, the names its lines and notes use."""
    conn: store.Connection
    gone: int
    target: int
    stamp: str
    new_name: str
    target_conversation: str
    parties: frozenset[int]  # every party's row, folded ones too: a wait or stuck line on any is dissolved (R14)
    source_ids: tuple[str, ...]
    target_ids: tuple[str, ...]
    source: str  # as the dry run showed it, an id's start for an untitled one: the lines
    noted: str  # never an id's start: the history notes

    def party_of(self, sid: object) -> int | None:
        """The party row a conversation id names now, else None (a non-party, or a party folded already: its ids
        went with its row)."""
        if sid in self.target_ids:
            return self.target
        if sid in self.source_ids:
            return self.gone
        found = store._key_of(self.conn, sid) if isinstance(sid, str) and sid else None
        return found if found in self.parties else None

    def name_of(self, sid: object, fallback: str) -> str:
        """A party's name in a dissolved line, by the id waited on; `fallback` for a party folded already."""
        found = self.party_of(sid)
        if found == self.target:
            return self.new_name
        if found == self.gone:
            return self.source
        return fallback if found is None else _named(self.conn, found)

    def others(self) -> tuple[list[int], str]:
        """The other sources' rows and their SQL marks."""
        rows = sorted(self.parties - {self.gone, self.target})
        return rows, _marks(tuple(rows))


def fold_source(conn: store.Connection, gone: int, target: int, stamp: str, new_name: str, target_conversation: str,
                record: dict, carried_asks: dict[int, int], *, party_ids: set[int], carry_wait: bool) -> list[str]:
    """Row `gone` (a source) folded into row `target`, every M3 row the database holds; `_merge` does its part.
    `record`: the source's merge record entry (store `sources[*]`), filled here: every id its rows held, wait, doing,
    stuck, stuck_job, extra as the rows held them, `noted` (its history-note name), `ask_map` (str old id -> new)
    for asks renumbered on a clash, and '' for a name that is only an id's start (T1-M5). `carried_asks`: gains this
    fold's carried asks, old id -> its id now. `party_ids`: every party's sessions row, the target's included;
    `carry_wait`: the planner carries this source's wait onto the target (`SourcePlan.carry_wait`, T8 review I1).
    Fold the sources in the planner's order (`MergePlan.sources`): its ask renumbering counts in that order.
    ValueError for a pair that is one row, names a missing one or is not among `party_ids`, and for a carry the
    rows cannot take."""
    if gone == target:
        raise ValueError(f'fold_source: source and target are one row ({gone})')
    if not {gone, target} <= party_ids:
        raise ValueError(f'fold_source: party_ids {sorted(party_ids)} lack row {gone} or {target}')
    with store.classified(conn.path):
        for number in (gone, target):
            if store.conversation_of(conn, number) is None:
                raise ValueError(f'fold_source: no sessions row {number}')
        source_ids = _ids(conn, gone, record.get('ids') or ())
        record['ids'] = list(source_ids)  # before the former_ids rows go: the record routes them (T8 review m3)
        fold = _Fold(conn, gone, target, stamp, new_name, target_conversation, frozenset(party_ids), source_ids,
                     _ids(conn, target, (target_conversation,)), _shown(conn, gone, record),
                     _noted(conn, gone, record, source_ids))
        _store_state(conn, gone, record)
        record['noted'] = fold.noted  # merge --check finds the set-aside jobs by it (its row gone, T10 review I1)
        for key in ('name', 'registered'):
            if isinstance(record.get(key), str) and record[key] in {sid[:8] for sid in source_ids}:
                record[key] = ''  # an untitled session's shown name: an id's start, never a name (T1-M5)
        asks: dict[int, int] = {}  # this fold's pairs alone reach `_merge` (T8 review m6)
        lines = _jobs(fold) + _waits(fold, carry_wait) + _stuck(fold) + _asks(fold, record, asks) + _starts(fold)
        lines += _flags_and_leads(fold)
        lines += standby.end_memberships(conn, gone, party_ids, target, stamp, fold.source, new_name)  # else they move
        conn.execute('DELETE FROM former_ids WHERE session = ?', (gone,))  # in the record; never the target's (T1-M2)
        store._merge(conn, gone, target, stamp, asks, set_aside_all=True)
        conn.execute('UPDATE OR IGNORE ask_log SET session = ? WHERE session = ?', (target, gone))  # R19
        carried_asks.update(asks)
    return lines


def _ids(conn: store.Connection, row: int, given: Iterable[str]) -> tuple[str, ...]:
    """Every conversation id a row answers to: `given`, its own, its former ids."""
    own = [store.conversation_of(conn, row), *(found['conversation_id'] for found in conn.execute(
        'SELECT conversation_id FROM former_ids WHERE session = ? ORDER BY position', (row,)))]
    return tuple(dict.fromkeys(sid for sid in (*given, *own) if isinstance(sid, str) and sid))


def _marks(ids: tuple[object, ...]) -> str:
    return ', '.join('?' * len(ids))


def _shown(conn: store.Connection, row: int, record: dict) -> str:
    """The source's name as the dry run showed it: the record's, else the row's, else its id's start."""
    if isinstance(record.get('name'), str) and record['name']:
        return record['name']
    found = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (row,)).fetchone()
    return found['name'] or found['conversation_id'][:8]


def noted_name(names: Iterable[object], ids: Iterable[str]) -> str:
    """A source's name in history notes (MOVED; the export prints them, D6), the one rule the fold and merge --check
    share: the first of `names` that is a name and no start of `ids`, else UNNAMED; an id's start never."""
    starts = {sid[:8] for sid in ids}
    return next((name for name in names if isinstance(name, str) and name and name not in starts), UNNAMED)


def _noted(conn: store.Connection, row: int, record: dict, ids: tuple[str, ...]) -> str:
    """The fold's history-note name: its shown name, else its registered one, else the row's (noted_name)."""
    found = conn.execute('SELECT name FROM sessions WHERE id = ?', (row,)).fetchone()
    return noted_name((record.get('name'), record.get('registered'), found['name'] if found is not None else None), ids)


def _named(conn: store.Connection, row: int) -> str:
    found = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (row,)).fetchone()
    return '?' if found is None else found['name'] or found['conversation_id'][:8]


def _store_state(conn: store.Connection, gone: int, record: dict) -> None:
    """The source's lines the target does not take, as its rows hold them (spec M3: stored in the record)."""
    found = conn.execute('SELECT extra FROM sessions WHERE id = ?', (gone,)).fetchone()
    try:
        extra = json.loads(found['extra']) if found['extra'] else None
    except ValueError:
        extra = None
    status = conn.execute('SELECT doing, stuck, stuck_job FROM statuses WHERE session = ?', (gone,)).fetchone()
    wait = conn.execute('SELECT on_name, on_id, job, then_text, since FROM waits WHERE session = ?', (gone,)).fetchone()
    record.update(extra=extra if isinstance(extra, dict) else None,
                  doing=status['doing'] if status else '', stuck=status['stuck'] if status else '',
                  stuck_job=status['stuck_job'] if status else None,
                  wait=None if wait is None else {'on': wait['on_name'], 'onId': wait['on_id'], 'job': wait['job'],
                                                  'then': wait['then_text'], 'since': wait['since']})


def _jobs(fold: _Fold) -> list[str]:
    """Open jobs: NEW as their queue name where they have one, a history row each; handovers between the two kept
    (R14). Owners, ranks and the set-aside current job: `_merge`."""
    conn, gone, target, source, new_name = fold.conn, fold.gone, fold.target, fold.source, fold.new_name
    jobs = conn.execute('SELECT id, stage, current, closed_at FROM jobs WHERE owner = ? ORDER BY id', (gone,)).fetchall()
    open_jobs = [job for job in jobs if job['closed_at'] is None]
    conn.execute('UPDATE jobs SET owner_name = ? WHERE owner = ? AND closed_at IS NULL AND owner_name IS NOT NULL',
                 (new_name, gone))
    for job in open_jobs:
        store._history(conn, job['id'], job['stage'], fold.stamp, 'command', MOVED.format(source=fold.noted))
    moved = ', '.join(f"j{job['id']}" for job in open_jobs) or 'none'
    lines = [f'{source} -> {new_name}: open jobs {moved} moved; closed jobs left as history: '
             f'{len(jobs) - len(open_jobs)}']
    lines += [f"{source}: current job j{job['id']} set aside" for job in open_jobs if job['current']]
    for job in conn.execute('SELECT id, owner FROM jobs WHERE closed_at IS NULL AND ((owner = ? AND origin_from = ?) '
                            'OR (owner = ? AND origin_from = ?)) ORDER BY id', (gone, target, target, gone)):
        sender, owner = (new_name, source) if job['owner'] == gone else (source, new_name)
        lines.append(f"j{job['id']}: handover from {sender} to {owner} kept")
    return lines


def _waits(fold: _Fold, carry_wait: bool) -> list[str]:
    """Waits on a party dissolved (R14): the target's on this source here; another source's at its own fold, marked
    on the target meanwhile (this source's ids go with its row). This source's own on a non-party carried when the
    planner carries it, else stored (R15); a non-party's on this source -> the target (on_session, on_id, on_name)."""
    conn, gone, target, ids = fold.conn, fold.gone, fold.target, fold.source_ids
    own = conn.execute('SELECT on_session, on_id, on_name FROM waits WHERE session = ?', (gone,)).fetchone()
    on = None if own is None else fold.party_of(own['on_id']) or (
        own['on_session'] if own['on_session'] in fold.parties else None)
    if carry_wait and (own is None or on is not None):
        raise ValueError(f'fold_source: the plan carries a wait {fold.source} does not hold on a non-party')
    if carry_wait and conn.execute('SELECT 1 FROM waits WHERE session = ?', (target,)).fetchone() is not None:
        raise ValueError(f"fold_source: the plan carries {fold.source}'s wait, but the target holds one")
    lines: list[str] = []
    on_source = f'(on_session = ? OR on_id IN ({_marks(ids)}))'
    if conn.execute(f'DELETE FROM waits WHERE session = ? AND {on_source}', (target, gone, *ids)).rowcount:
        lines.append(DISSOLVED.format(name=fold.source))
    others, marks = fold.others()
    if others:
        conn.execute(f'UPDATE waits SET on_session = ? WHERE session IN ({marks}) AND {on_source}',
                     (target, *others, gone, *ids))
    if own is not None and on is not None and on != gone:
        lines.append(DISSOLVED.format(name=fold.name_of(own['on_id'], own['on_name'])))  # `_merge` deletes it
    elif own is not None and on is None:
        if carry_wait:
            conn.execute('UPDATE waits SET session = ? WHERE session = ?', (target, gone))
        lines.append(f"{fold.source}'s wait on {own['on_name']}: {'carried' if carry_wait else 'stored in the record'}")
    every = sorted(fold.parties)
    waiting = (f'session NOT IN ({_marks(tuple(every))}) AND {on_source}', (*every, gone, *ids))
    waiters = [found['session'] for found in conn.execute(f'SELECT session FROM waits WHERE {waiting[0]} '
                                                          'ORDER BY session', waiting[1])]
    conn.execute(f'UPDATE waits SET on_session = ?, on_id = ?, on_name = ? WHERE {waiting[0]}',
                 (target, fold.target_conversation, fold.new_name, *waiting[1]))
    return lines + [f"{_named(conn, waiter)}'s wait on {fold.source} -> {fold.new_name}" for waiter in waiters]


def _stuck(fold: _Fold) -> list[str]:
    """Stuck lines on a party dissolved (R14): the target's on this source here; another source's at its own fold,
    its stuck_on -> the target's id meanwhile. This source's hold on a non-party carried when the target had no stuck
    line (R15, M2 allows one), else stored; a non-party's stuck_on this source -> the target's id."""
    conn, gone, target, ids = fold.conn, fold.gone, fold.target, fold.source_ids
    lines: list[str] = []
    mine = conn.execute('SELECT stuck FROM statuses WHERE session = ?', (target,)).fetchone()
    taken = mine is not None and bool(mine['stuck'])
    if conn.execute(f"UPDATE statuses SET stuck = '', stuck_on = NULL, stuck_job = NULL WHERE session = ? AND "
                    f'stuck_on IN ({_marks(ids)})', (target, *ids)).rowcount:
        lines.append(DISSOLVED.format(name=fold.source))
    theirs = conn.execute('SELECT doing, stuck, stuck_on, stuck_job, at FROM statuses WHERE session = ?',
                          (gone,)).fetchone()
    if theirs is not None and (theirs['doing'] or theirs['stuck']):
        lines.append(f'{fold.source}: doing and stuck lines stored in the record')
    on = fold.party_of(theirs['stuck_on']) if theirs is not None else None
    if theirs is not None and theirs['stuck'] and on is not None:
        if on != gone:  # a hold on a party too: dissolved, never carried (T8 review I2)
            lines.append(DISSOLVED.format(name=fold.name_of(theirs['stuck_on'], fold.new_name)))
    elif theirs is not None and theirs['stuck'] and theirs['stuck_job'] is not None:
        hold = (theirs['stuck'], theirs['stuck_on'], theirs['stuck_job'])
        if not taken and mine is not None:
            conn.execute('UPDATE statuses SET stuck = ?, stuck_on = ?, stuck_job = ? WHERE session = ?', (*hold, target))
        elif not taken:
            conn.execute("INSERT INTO statuses (session, doing, next, stuck, stuck_on, stuck_job, at) "
                         "VALUES (?, '', '[]', ?, ?, ?, ?)", (target, *hold, theirs['at']))
        lines.append(f"{fold.source}: its stuck hold on j{theirs['stuck_job']} "
                     f"{'stored in the record' if taken else 'carried'}")
    others, marks = fold.others()
    if others:
        conn.execute(f'UPDATE statuses SET stuck_on = ? WHERE session IN ({marks}) AND stuck_on IN ({_marks(ids)})',
                     (fold.target_conversation, *others, *ids))
    every = sorted(fold.parties)
    holding = (f'session NOT IN ({_marks(tuple(every))}) AND stuck_on IN ({_marks(ids)})', (*every, *ids))
    holders = [found['session'] for found in conn.execute(f'SELECT session FROM statuses WHERE {holding[0]} '
                                                          'ORDER BY session', holding[1])]
    conn.execute(f'UPDATE statuses SET stuck_on = ? WHERE {holding[0]}', (fold.target_conversation, *holding[1]))
    return lines + [f"{_named(conn, holder)}'s stuck line on {fold.source} -> {fold.new_name}" for holder in holders]


def _asks(fold: _Fold, record: dict, carried: dict[int, int]) -> list[str]:
    """Asks carried with their ids (d111: ids count across the project); one whose id the target holds takes one past
    the project's last (R16). Their ask_log rows follow; the target's ask_last holds the source's (no id reused)."""
    conn, gone, target = fold.conn, fold.gone, fold.target
    theirs = [found['id'] for found in conn.execute('SELECT id FROM asks WHERE session = ? ORDER BY id', (gone,))]
    answered = {found['id'] for found in conn.execute('SELECT id FROM ask_answers WHERE session = ?', (gone,))}
    taken = {found['id'] for found in conn.execute('SELECT id FROM asks WHERE session = ?', (target,))}
    last = store.last_ask_id(conn)
    renumbered: dict[int, int] = {}
    for number in theirs:
        if number in taken:
            last += 1
            renumbered[number] = last
        new = renumbered.get(number, number)
        conn.execute('UPDATE asks SET session = ?, id = ? WHERE session = ? AND id = ?', (target, new, gone, number))
        conn.execute('UPDATE OR IGNORE ask_log SET session = ?, id = ? WHERE session = ? AND id = ?',
                     (target, new, gone, number))
        carried[number] = new
    conn.execute('UPDATE sessions SET ask_last = MAX(ask_last, (SELECT ask_last FROM sessions WHERE id = ?), ?) '
                 'WHERE id = ?', (gone, max(renumbered.values(), default=0), target))
    record['ask_map'] = {**(record.get('ask_map') or {}), **{str(old): new for old, new in renumbered.items()}}
    kept = [number for number in theirs if number not in renumbered]
    lines = [ASKS_KEPT.format(source=fold.source, count=len(kept), open=sum(number not in answered for number in kept),
                              ids=', '.join(map(str, kept)))] if kept else []  # open: no answer (store.open_asks)
    return lines + [RENUMBERED.format(source=fold.source, old=old, new=new) for old, new in renumbered.items()]


def _queue_done(text: object) -> list[int]:
    try:
        found = json.loads(text) if isinstance(text, str) else []
    except ValueError:
        return []
    return store._queue_ids(found) if isinstance(found, list) else []


def _starts(fold: _Fold) -> list[str]:
    """As adopt: the source's starts of the coordinator's open day after the target's, by 'adopted'; the finished
    queue ids joined, the newest QUEUE_DONE_MAX kept."""
    conn, gone, target = fold.conn, fold.gone, fold.target
    lines: list[str] = []
    coordinator = record_in(conn, store.read_coordinator(conn))
    day = coordinator.day if coordinator is not None else None
    if day is not None and day.open:
        starts = conn.execute('SELECT day, task, at FROM starts WHERE session = ? AND day = ? ORDER BY position',
                              (gone, day.id)).fetchall()
        first = conn.execute('SELECT COALESCE(MAX(position) + 1, 0) FROM starts WHERE session = ?',
                             (target,)).fetchone()[0]
        conn.executemany("INSERT INTO starts (session, position, day, task, at, started_by, grant_stamp) "
                         "VALUES (?, ?, ?, ?, ?, 'adopted', NULL)",
                         [(target, first + place, start['day'], start['task'], start['at'])
                          for place, start in enumerate(starts)])
        if starts:
            lines.append(f"{fold.source}: {len(starts)} start{'' if len(starts) == 1 else 's'} of the open day carried")
    rows = {found['id']: found['queue_done'] for found in conn.execute(
        'SELECT id, queue_done FROM sessions WHERE id IN (?, ?)', (gone, target))}
    theirs = _queue_done(rows[gone])
    if theirs:
        done = sorted({*_queue_done(rows[target]), *theirs})[-QUEUE_DONE_MAX:]
        conn.execute('UPDATE sessions SET queue_done = ? WHERE id = ?', (json.dumps(done), target))
    return lines


def _flags_and_leads(fold: _Fold) -> list[str]:
    """The key flag carried when the target's is not on (R15: the dry run's rule); each project the source led gets
    a history row (the lead itself: `_merge`)."""
    conn, gone, target = fold.conn, fold.gone, fold.target
    lines: list[str] = []
    flags = {found['id']: found['key_flag'] for found in conn.execute(
        'SELECT id, key_flag FROM sessions WHERE id IN (?, ?)', (gone, target))}
    if flags[gone] == 1 and flags[target] != 1:
        conn.execute('UPDATE sessions SET key_flag = 1 WHERE id = ?', (target,))
        lines.append(f'{fold.source}: key flag carried')
    for project in conn.execute('SELECT id, name FROM projects WHERE lead = ? ORDER BY id', (gone,)).fetchall():
        store._project_history(conn, project['id'], fold.stamp, 'command', LEAD_MOVED.format(source=fold.noted))
        lines.append(f"project {project['name']}: lead {fold.source} -> {fold.new_name}")
    return lines
