"""merge's database fold (j219, spec 2026-11-30 M3): one source's rows into the target, by SQL, inside the write
transaction apply opened (task 9). Opens no transaction, writes no session record, leaves the coordinator's data to
apply (read once, after every fold). Returns its lines for apply's output. Part of sessions.py, one module per area
(j207)."""

from __future__ import annotations

import json
from collections.abc import Iterable

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import QUEUE_DONE_MAX
from sessions_coordination import _coordinator_from
from sessions_merge import DISSOLVED

MOVED = 'moved from {source} (merge)'  # job_history, by 'command'
LEAD_MOVED = 'lead moved from {source} (merge)'  # project_history, by 'command'


def fold_source(conn: store.Connection, gone: int, target: int, stamp: str, new_name: str, target_conversation: str,
                record: dict, carried_asks: dict[int, int]) -> list[str]:
    """Row `gone` (a source) folded into row `target`, every M3 row the database holds; `_merge` does its part.
    `record`: the source's merge record entry (store `sources[*]`), filled here: wait, doing, stuck, stuck_job, extra
    as the rows held them, `ask_map` (str old id -> new) for asks renumbered on a clash, and '' for a name that is only
    an id's start (T1-M5). `carried_asks`: filled with every carried ask, old id -> its id now. ValueError for a pair
    that is one row or names a missing one."""
    if gone == target:
        raise ValueError(f'fold_source: source and target are one row ({gone})')
    with store.classified(conn.path):
        for number in (gone, target):
            if store.conversation_of(conn, number) is None:
                raise ValueError(f'fold_source: no sessions row {number}')
        source_ids = _ids(conn, gone, record.get('ids') or ())
        target_ids = _ids(conn, target, (target_conversation,))
        source = _shown(conn, gone, record)
        _store_state(conn, gone, record)
        for key in ('name', 'registered'):
            if isinstance(record.get(key), str) and record[key] in {sid[:8] for sid in source_ids}:
                record[key] = ''  # an untitled session's shown name: an id's start, never a name (T1-M5)
        lines = _jobs(conn, gone, target, stamp, new_name, source)
        lines += _waits(conn, gone, target, (source_ids, target_ids), target_conversation, new_name, source)
        lines += _stuck(conn, gone, target, (source_ids, target_ids), target_conversation, new_name, source)
        lines += _asks(conn, gone, target, source, record, carried_asks)
        lines += _starts(conn, gone, target, source)
        lines += _flags_and_leads(conn, gone, target, stamp, new_name, source)
        conn.execute('DELETE FROM former_ids WHERE session = ?', (gone,))  # in the record; never the target's (T1-M2)
        store._merge(conn, gone, target, stamp, carried_asks, set_aside_all=True)
        conn.execute('UPDATE OR IGNORE ask_log SET session = ? WHERE session = ?', (target, gone))  # R19
    return lines


def _ids(conn: store.Connection, row: int, given: Iterable[str]) -> tuple[str, ...]:
    """Every conversation id a row answers to: `given`, its own, its former ids."""
    own = [store.conversation_of(conn, row), *(found['conversation_id'] for found in conn.execute(
        'SELECT conversation_id FROM former_ids WHERE session = ? ORDER BY position', (row,)))]
    return tuple(dict.fromkeys(sid for sid in (*given, *own) if isinstance(sid, str) and sid))


def _marks(ids: tuple[str, ...]) -> str:
    return ', '.join('?' * len(ids))


def _shown(conn: store.Connection, row: int, record: dict) -> str:
    """The source's name as the dry run showed it: the record's, else the row's, else its id's start."""
    if isinstance(record.get('name'), str) and record['name']:
        return record['name']
    found = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (row,)).fetchone()
    return found['name'] or found['conversation_id'][:8]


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


def _jobs(conn: store.Connection, gone: int, target: int, stamp: str, new_name: str, source: str) -> list[str]:
    """Open jobs: NEW as their queue name where they have one, a history row each; handovers between the two kept
    (R14). Owners, ranks and the set-aside current job: `_merge`."""
    jobs = conn.execute('SELECT id, stage, current, closed_at FROM jobs WHERE owner = ? ORDER BY id', (gone,)).fetchall()
    open_jobs = [job for job in jobs if job['closed_at'] is None]
    conn.execute('UPDATE jobs SET owner_name = ? WHERE owner = ? AND closed_at IS NULL AND owner_name IS NOT NULL',
                 (new_name, gone))
    for job in open_jobs:
        store._history(conn, job['id'], job['stage'], stamp, 'command', MOVED.format(source=source))
    moved = ', '.join(f"j{job['id']}" for job in open_jobs) or 'none'
    lines = [f'{source} -> {new_name}: open jobs {moved} moved; closed jobs left as history: '
             f'{len(jobs) - len(open_jobs)}']
    lines += [f"{source}: current job j{job['id']} set aside" for job in open_jobs if job['current']]
    for job in conn.execute('SELECT id, owner FROM jobs WHERE closed_at IS NULL AND ((owner = ? AND origin_from = ?) '
                            'OR (owner = ? AND origin_from = ?)) ORDER BY id', (gone, target, target, gone)):
        sender, owner = (new_name, source) if job['owner'] == gone else (source, new_name)
        lines.append(f"j{job['id']}: handover from {sender} to {owner} kept")
    return lines


def _waits(conn: store.Connection, gone: int, target: int, ids: tuple[tuple[str, ...], tuple[str, ...]],
           target_conversation: str, new_name: str, source: str) -> list[str]:
    """Waits between the two dissolved (R14); the source's own on another carried when the target had none, else
    stored (R15); another session's on the source -> the target (on_session, on_id, on_name)."""
    source_ids, target_ids = ids
    lines: list[str] = []
    had_one = conn.execute('SELECT 1 FROM waits WHERE session = ?', (target,)).fetchone() is not None
    if conn.execute(f'DELETE FROM waits WHERE session = ? AND (on_session = ? OR on_id IN ({_marks(source_ids)}))',
                    (target, gone, *source_ids)).rowcount:
        lines.append(DISSOLVED.format(name=source))
    own = conn.execute('SELECT on_session, on_id, on_name FROM waits WHERE session = ?', (gone,)).fetchone()
    if own is not None and (own['on_session'] == target or own['on_id'] in target_ids):
        lines.append(DISSOLVED.format(name=new_name))  # `_merge` deletes it
    elif own is not None and own['on_session'] != gone and own['on_id'] not in source_ids:
        if not had_one:
            conn.execute('UPDATE waits SET session = ? WHERE session = ?', (target, gone))
        lines.append(f"{source}'s wait on {own['on_name']}: {'stored in the record' if had_one else 'carried'}")
    on_source = (f'session NOT IN (?, ?) AND (on_session = ? OR on_id IN ({_marks(source_ids)}))',
                 (gone, target, gone, *source_ids))
    waiters = [found['session'] for found in conn.execute(f'SELECT session FROM waits WHERE {on_source[0]} '
                                                          'ORDER BY session', on_source[1])]
    conn.execute(f'UPDATE waits SET on_session = ?, on_id = ?, on_name = ? WHERE {on_source[0]}',
                 (target, target_conversation, new_name, *on_source[1]))
    return lines + [f"{_named(conn, waiter)}'s wait on {source} -> {new_name}" for waiter in waiters]


def _stuck(conn: store.Connection, gone: int, target: int, ids: tuple[tuple[str, ...], tuple[str, ...]],
           target_conversation: str, new_name: str, source: str) -> list[str]:
    """Stuck lines between the two dissolved (R14); the source's stuck hold carried when the target had no stuck
    line (R15, M2 allows one), else stored; another session's stuck_on a source id -> the target's id."""
    source_ids, target_ids = ids
    lines: list[str] = []
    mine = conn.execute('SELECT stuck FROM statuses WHERE session = ?', (target,)).fetchone()
    taken = mine is not None and bool(mine['stuck'])
    if conn.execute(f"UPDATE statuses SET stuck = '', stuck_on = NULL, stuck_job = NULL WHERE session = ? AND "
                    f'stuck_on IN ({_marks(source_ids)})', (target, *source_ids)).rowcount:
        lines.append(DISSOLVED.format(name=source))
    theirs = conn.execute('SELECT doing, stuck, stuck_on, stuck_job, at FROM statuses WHERE session = ?',
                          (gone,)).fetchone()
    if theirs is not None and (theirs['doing'] or theirs['stuck']):
        lines.append(f'{source}: doing and stuck lines stored in the record')
    if theirs is not None and theirs['stuck_on'] in target_ids:
        lines.append(DISSOLVED.format(name=new_name))
    elif theirs is not None and theirs['stuck'] and theirs['stuck_job'] is not None:
        hold = (theirs['stuck'], theirs['stuck_on'], theirs['stuck_job'])
        if not taken and mine is not None:
            conn.execute('UPDATE statuses SET stuck = ?, stuck_on = ?, stuck_job = ? WHERE session = ?', (*hold, target))
        elif not taken:
            conn.execute("INSERT INTO statuses (session, doing, next, stuck, stuck_on, stuck_job, at) "
                         "VALUES (?, '', '[]', ?, ?, ?, ?)", (target, *hold, theirs['at']))
        lines.append(f"{source}: its stuck hold on j{theirs['stuck_job']} "
                     f"{'stored in the record' if taken else 'carried'}")
    on_source = (f'session NOT IN (?, ?) AND stuck_on IN ({_marks(source_ids)})', (gone, target, *source_ids))
    holders = [found['session'] for found in conn.execute(f'SELECT session FROM statuses WHERE {on_source[0]} '
                                                          'ORDER BY session', on_source[1])]
    conn.execute(f'UPDATE statuses SET stuck_on = ? WHERE {on_source[0]}', (target_conversation, *on_source[1]))
    return lines + [f"{_named(conn, holder)}'s stuck line on {source} -> {new_name}" for holder in holders]


def _asks(conn: store.Connection, gone: int, target: int, source: str, record: dict,
          carried_asks: dict[int, int]) -> list[str]:
    """Asks carried with their ids (d111: ids count across the project); one whose id the target holds takes one past
    the project's last (R16). Their ask_log rows follow; the target's ask_last holds the source's (no id reused)."""
    theirs = [found['id'] for found in conn.execute('SELECT id FROM asks WHERE session = ? ORDER BY id', (gone,))]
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
        carried_asks[number] = new
    conn.execute('UPDATE sessions SET ask_last = MAX(ask_last, (SELECT ask_last FROM sessions WHERE id = ?), ?) '
                 'WHERE id = ?', (gone, max(renumbered.values(), default=0), target))
    record['ask_map'] = {**(record.get('ask_map') or {}), **{str(old): new for old, new in renumbered.items()}}
    kept = [number for number in theirs if number not in renumbered]
    lines = [f'{source}: asks {", ".join(map(str, kept))} carried, ids kept'] if kept else []
    return lines + [f'{source}: ask {old} renumbered {new} (the target holds an ask {old})'
                    for old, new in renumbered.items()]


def _queue_done(text: object) -> list[int]:
    try:
        found = json.loads(text) if isinstance(text, str) else []
    except ValueError:
        return []
    return store._queue_ids(found) if isinstance(found, list) else []


def _starts(conn: store.Connection, gone: int, target: int, source: str) -> list[str]:
    """As adopt: the source's starts of the coordinator's open day after the target's, by 'adopted'; the finished
    queue ids joined, the newest QUEUE_DONE_MAX kept."""
    lines: list[str] = []
    coordinator = _coordinator_from(store.read_coordinator(conn))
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
            lines.append(f"{source}: {len(starts)} start{'' if len(starts) == 1 else 's'} of the open day carried")
    rows = {found['id']: found['queue_done'] for found in conn.execute(
        'SELECT id, queue_done FROM sessions WHERE id IN (?, ?)', (gone, target))}
    theirs = _queue_done(rows[gone])
    if theirs:
        done = sorted({*_queue_done(rows[target]), *theirs})[-QUEUE_DONE_MAX:]
        conn.execute('UPDATE sessions SET queue_done = ? WHERE id = ?', (json.dumps(done), target))
    return lines


def _flags_and_leads(conn: store.Connection, gone: int, target: int, stamp: str, new_name: str,
                     source: str) -> list[str]:
    """The key flag carried when the target's is not on (R15: the dry run's rule); each project the source led gets
    a history row (the lead itself: `_merge`)."""
    lines: list[str] = []
    flags = {found['id']: found['key_flag'] for found in conn.execute(
        'SELECT id, key_flag FROM sessions WHERE id IN (?, ?)', (gone, target))}
    if flags[gone] == 1 and flags[target] != 1:
        conn.execute('UPDATE sessions SET key_flag = 1 WHERE id = ?', (target,))
        lines.append(f'{source}: key flag carried')
    for project in conn.execute('SELECT id, name FROM projects WHERE lead = ? ORDER BY id', (gone,)).fetchall():
        store._project_history(conn, project['id'], stamp, 'command', LEAD_MOVED.format(source=source))
        lines.append(f"project {project['name']}: lead {source} -> {new_name}")
    return lines
