"""A building role's work moves with its seat: planned, moved and proved inside the seat's own write transaction. Work
stays on `sessions` rows: the holder's, or the role's shelf (a row that is no chat) while nobody holds it. What a chat
keeps for itself is its own list (sessions_role_store.OWN_JOBS_KEY). Opens no transaction, prints nothing: the seat
verbs do both. Imports sessions_role_store, never the reverse."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

import role_fence  # beside this script: the roles with powers, whose seat moves alone
import harness_table
import role_note_text as note_text
import sessions_fold
import sessions_msg_store as msg_store
import sessions_notes_store as notes_store
import sessions_role_store as roles
import sessions_store as store
from sessions_coordinator_store import note_pacing
from sessions_ask_items import ASK_NAME
from sessions_base import (_same_start, CURRENT_NOTE, grant_job_ids, MOVE_NOTE, MOVED_ORIGIN, parse_filetime, Refusal,
                           SHELF_PREFIX, _stamp, STUCK_ON_WORDS)
from sessions_command_words import SHORT_ID
from sessions_coordination import plan_items
from sessions_tagged import LIVE_PLAN

NO_SHELF_YET = 0  # a WorkMove's target before the role's first move made its shelf: move_work fills it in
LEAD_MOVED = 'lead moved from {source} to {target}'  # project_history, by 'command'
WAIT_ENDED = "{target}'s wait on {source} ended: {target} takes {role} itself"
OWN_WAIT_ENDED = "{source}'s wait on {target} ended: {target} takes {role} itself"
SPLIT_FIRST = ('Plan item {item} names {own}, which {source} keeps, and {moved}, which goes with {role}: ask '
               'the coordinator to split it first (plan drop {item}, then one plan add for each part).')
CLAIMED = 'A Codex chat claimed {role}'  # titles of the coordinator's notes of who holds a role (sessions_role_tasks)
SEATED = '{role} has a new holder'
WORK_MOVED = 'work moved'  # role_log: at the revision of the seat move that took the work along
TWO_ROLES = '{held}: one chat holds one role of this kind. '
RELEASE_ONE = 'First, in {name}: sessions.py role release {role}, and let another chat claim it.'
CLAIM_ONE = ('{name} is closed and cannot release {role}: first let another Claude chat of that role take it, with '
             'sessions.py role claim {role} --because "<why>", or open {name} again and release it there.')
WORK_LATER = ('{role} carries work, and moving work to {harness} comes later: only a Claude or Codex chat of {role} '
              'takes it for now.')
HAS_A_ROW = (msg_store.SESSION, msg_store.OWNER_JOIN)  # how a tool joins whose chats carry a role's work
FORGET_LATER = ('{name} has the work of {role}, {count} open job{s}: first let another chat take it (sessions.py role claim '
                '{role} --because "<why>").')
# What a move never changes in a job
KEPT_FIELDS = ('title', 'text', 'stage', 'created_at', 'project', 'closed_at', 'closed_how')


class WorkNotMoved(Exception):
    """The proof after a move found a difference, named here: the caller lets the transaction roll back."""


@dataclass(frozen=True)
class WorkMove:
    role: str
    source: int
    target: int  # NO_SHELF_YET: the shelf move_work makes
    jobs: tuple[int, ...]
    own: tuple[int, ...]  # the source's open jobs that stay
    notes: tuple[int, ...]
    leads: tuple[int, ...]  # projects
    questions: tuple[int, ...]  # unanswered: withdrawn
    answered: tuple[int, ...]  # answered, not read yet: they stay, the release refuses on them
    plan_items: tuple[str, ...]
    wait: bool  # the source's own wait leaves it: goes along, or is dropped when the target holds one
    make_current: int | None
    digest: str


def is_building(role: str) -> bool:
    """A role whose work moves with its seat: any without powers."""
    return role not in role_fence.ROLE_POWERS


# -- the shelf and own jobs ------------------------------------------------------------------------------------------

def shelf_row(conn: store.Connection, role: str) -> int | None:
    with store.classified(conn.path):
        found = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SHELF_PREFIX + role,)).fetchone()
    return found['id'] if found is not None else None


def make_shelf(conn: store.Connection, role: str) -> int:
    """The role's shelf row, made when missing: from then on the role carries work."""
    if not is_building(role):
        raise ValueError(f'{role} has no shelf: its seat moves alone')
    return store.party(conn, SHELF_PREFIX + role, role)


def carries_work(conn: store.Connection, role: str) -> bool:
    return is_building(role) and shelf_row(conn, role) is not None


def building_role(conn: store.Connection, name: str) -> str | None:
    """The building role called `name`, case apart: one with a seat, a member or a shelf."""
    folded = name.casefold()
    with store.classified(conn.path):
        found = conn.execute(
            'SELECT role FROM role_bindings WHERE lower(role) = :name UNION SELECT role FROM role_members WHERE '
            'lower(role) = :name', {'name': folded}).fetchone()
    role = found['role'] if found is not None else folded if folded and shelf_row(conn, folded) is not None else None
    return role if role is not None and is_building(role) else None


def building_names(conn: store.Connection, names: Iterable[str]) -> frozenset[str]:
    """Those of `names`, casefold, that are also a building role's: in a shared file such a name means the role."""
    return frozenset(name.casefold() for name in names if building_role(conn, name) is not None)


def command_name(conn: store.Connection, name: str, conversation_id: str) -> str | None:
    """What stands for a job's owner in a printed command where no directory is at hand (else session_word): its
    name; `role:<name>` for a shelf; None, so its id, when the name is a role's that another chat may hold."""
    if conversation_id.startswith(SHELF_PREFIX):
        return role_fence.ROLE_PREFIX + conversation_id.removeprefix(SHELF_PREFIX)
    role, row = building_role(conn, name), store.key_of(conn, conversation_id)
    return name if role is None or row is not None and role in building_seats(conn, row) else None


def own_jobs(conn: store.Connection, row: int) -> frozenset[int]:
    """The jobs row `row` keeps for itself whatever role it holds, closed ones too."""
    return frozenset(roles.own_job_lists(conn).get(str(row), ()))


def set_own_jobs(conn: store.Connection, row: int, jobs: Iterable[int]) -> None:
    """Row `row`'s own jobs, replacing its list. A closed one stays listed: its notes, questions and project lead
    are the chat's own still."""
    lists = roles.own_job_lists(conn)
    lists.pop(str(row), None)
    listed = sorted(set(jobs))
    store.set_setting(conn, roles.OWN_JOBS_KEY, {**lists, **({str(row): listed} if listed else {})})


def building_seats(conn: store.Connection, row: int) -> list[str]:
    """The building roles row `row` holds."""
    with store.classified(conn.path):
        return [found['role'] for found in conn.execute(
            'SELECT b.role FROM role_bindings AS b JOIN role_members AS m ON m.role = b.role AND m.member_id = b.holder '
            'WHERE m.session_row = ? ORDER BY b.role', (row,)) if is_building(found['role'])]


def row_of(found: roles.Member | None) -> int | None:
    """The row a member's role work is on; None: it has none, so what it holds is on the shelf. Refusal: the harness
    table cannot be read, and a guess here would leave jobs behind."""
    if found is None or found.session_row is None:
        return None
    try:
        return found.session_row if msg_store.membership(found.harness) in HAS_A_ROW else None
    except harness_table.HarnessTableError as damaged:
        from sessions_harness import table_refusal  # on this path alone: it sits above this part
        raise table_refusal(damaged) from None


def work_row(conn: store.Connection, role: str) -> int | None:
    """Whose list has the role's work: its holder's row; vacant, the chat's that released it with an older
    copy of this program, which moved the seat alone; else its shelf. None: none, the work never moved."""
    seat, shelf = roles.binding(conn, role), shelf_row(conn, role)
    if seat is None:
        return shelf
    if seat.holder is not None:
        held = row_of(roles.member(conn, role, seat.holder))
        return held if held is not None else shelf
    if shelf is None:
        return None
    with store.classified(conn.path):
        logged = {found['action']: found['member_id'] for found in conn.execute(
            "SELECT action, member_id FROM role_log WHERE role = ? AND revision = ? AND action IN ('release', ?)",
            (role, seat.revision, WORK_MOVED))}
    left_with = None if WORK_MOVED in logged else row_of(roles.member(conn, role, logged.get('release') or ''))
    return left_with if left_with is not None else shelf


def left_on_shelf(conn: store.Connection, role: str) -> list[int]:
    """The open jobs still on the shelf of a held role: an older copy of this program claimed the seat alone."""
    seat, shelf = roles.binding(conn, role), shelf_row(conn, role)
    return [] if seat is None or seat.holder is None or shelf is None else open_ids(conn, shelf)


def forget_refusal(conn: store.Connection, row: int, name: str) -> str | None:
    """Why chat `row`, called `name`, is not forgotten: that would close a role's jobs with its own."""
    with store.classified(conn.path):
        joined = [found['role'] for found in conn.execute(
            'SELECT role FROM role_members WHERE session_row = ? ORDER BY role', (row,))]  # one that left too
    kept = [role for role in joined if carries_work(conn, role) and work_row(conn, role) == row]
    if not kept:
        return None
    count = len(set(open_ids(conn, row)) - own_jobs(conn, row))
    return FORGET_LATER.format(name=name, role=kept[0], count=count, s='' if count == 1 else 's')


def join_refusal(conn: store.Connection, rows: Iterable[int], closed: Collection[int] = ()) -> str | None:
    """Why these chats may not become one: two of them hold a building role each. `closed`: those that run nothing."""
    held = [(row, name_of(conn, row), seats) for row in rows if (seats := building_seats(conn, row))]
    if len(held) < 2:
        return None
    # One that runs releases its role in one step: named before a closed one
    last, name, seats = next((found for found in reversed(held) if found[0] not in closed), held[-1])
    said = TWO_ROLES.format(held=' and '.join(f"{chat} holds {' and '.join(roles_held)}"
                                             for _, chat, roles_held in held))
    return said + (CLAIM_ONE if last in closed else RELEASE_ONE).format(role=seats[0], name=name)


def keep_apart(conn: store.Connection, rows: Collection[int]) -> list[str]:
    """Before these chats become one and one of them holds a building role: the others' open jobs go on their own
    lists, which the join carries over, so they never leave with the role. The lines to say."""
    holding = {row for row in rows if building_seats(conn, row)}
    said = []
    for row in rows if holding else ():
        if row not in holding and (jobs := open_ids(conn, row)):
            set_own_jobs(conn, row, own_jobs(conn, row) | set(jobs))
            said.append(f"{name_of(conn, row)}: {handles(jobs)} stay the chat's own, not the role's")
    return said


# -- reads -----------------------------------------------------------------------------------------------------------

def name_of(conn: store.Connection, row: int) -> str:
    found = conn.execute('SELECT name, conversation_id FROM sessions WHERE id = ?', (row,)).fetchone()
    return '?' if found is None else found['name'] or found['conversation_id'][:8]


def name_beside(conn: store.Connection, row: int, role: str) -> str:
    """name_of in a line about `role`. A chat called like its role is said to be a chat, and which one: the role's next
    holder may be called so too."""
    name = name_of(conn, row)
    if name.casefold() != role.casefold():
        return name
    chat = store.conversation_of(conn, row) or ''
    return f'the chat {name} ({chat if is_codex_row(conn, row) else chat[:SHORT_ID]})'


def chat_name(conn: store.Connection, role: str, member_id: str) -> str:
    """A member as a building role's lines name it: a chat with a row by its name, any other by its id."""
    try:
        row = row_of(roles.member(conn, role, member_id)) if is_building(role) else None
    except Refusal:  # a damaged harness table: every listing names chats, none may fail for it
        row = None
    return member_id if row is None else note_text.one_line(name_of(conn, row))


def chat_shown(conn: store.Connection, role: str, member_id: str) -> str:
    """chat_name, a chat of another tool with the tool's: no listing shows it, and its chat has other commands."""
    return note_text.note_writer(conn, role, member_id, chat_name(conn, role, member_id))


def ids_of(conn: store.Connection, row: int) -> tuple[str, ...]:
    """Every conversation id the row answers to, its former ones too."""
    return tuple(found['conversation_id'] for found in conn.execute(
        'SELECT conversation_id FROM sessions WHERE id = ? UNION ALL '
        'SELECT conversation_id FROM former_ids WHERE session = ?', (row, row)))


def _marks(values: Collection[object]) -> str:
    return ', '.join('?' * len(values))


def handles(jobs: Iterable[int]) -> str:
    return ', '.join(f'j{number}' for number in sorted(jobs))


def open_ids(conn: store.Connection, row: int) -> list[int]:
    """The row's open jobs by direct SQL: outside work not cleared yet too, which the store's reads hide."""
    return [found['id'] for found in conn.execute(
        'SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL ORDER BY id', (row,))]


def _own_open(conn: store.Connection, row: int, open_jobs: Collection[int],
              keep: Collection[int] = ()) -> frozenset[int]:
    """The row's own jobs still open, `keep` among them; a fold with one side own is own whole, so it never ends
    under two owners."""
    own = {*own_jobs(conn, row), *keep} & set(open_jobs)
    folds = [pair for pair in sessions_fold.open_folds(conn).items() if set(pair) <= set(open_jobs)]
    while own and (joined := {number for pair in folds if own & set(pair) for number in pair} - own):
        own |= joined
    return frozenset(own)


def _kept(conn: store.Connection, row: int, own: Collection[int]) -> frozenset[int]:
    """The jobs whose notes, questions, leads and lines stay with row `row`: its open own ones and every listed one,
    closed too. Listed and handed to another chat since: no longer its own, no list is pruned by a hand-over."""
    owned = {found['id'] for found in conn.execute('SELECT id FROM jobs WHERE owner = ?', (row,))}
    return own_jobs(conn, row) & owned | frozenset(own)


def _only_own(text: object, kept: Collection[int], moving: Collection[int]) -> bool:
    """Whether a line's job handles, of the source's own and moving jobs, are all own: what it says hangs on own
    work. A line naming none of them is the role's."""
    named = grant_job_ids(str(text or '')) & {*kept, *moving}
    return bool(named) and named <= set(kept)


def is_chat(conn: store.Connection, row: int) -> bool:
    conversation = store.conversation_of(conn, row)
    return conversation is not None and not conversation.startswith(SHELF_PREFIX)


def is_codex_row(conn: store.Connection, row: int) -> bool:
    conversation = store.conversation_of(conn, row)
    return conversation is not None and msg_store.chat_member(conn, conversation) is not None


def _coordinator_data(conn: store.Connection) -> dict | None:
    """The coordinator's record as stored, its queue left out: that is the jobs themselves."""
    found = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
    return json.loads(found['data']) if found is not None else None


def _of_source(conn: store.Connection, source: int) -> Callable[[str, Mapping], bool]:
    """Whether a grant or plan item, by its conversation id and entry, is the source's: under any id it has had, or
    given to its process, which keeps it when a /clear changes the id. An id that is another chat's decides first: two
    chats share a process after a resume inside it."""
    ids = set(ids_of(conn, source))
    processes = [(found['pid'], parse_filetime(found['proc_start'])) for found in conn.execute(
        'SELECT pid, proc_start FROM sessions WHERE id = ? UNION '
        'SELECT pid, proc_start FROM role_members WHERE session_row = ?', (source, source))]

    def matches(conversation: str, entry: Mapping) -> bool:
        started = parse_filetime(entry.get('procStart'))
        return conversation in ids or (started is not None and any(
            pid is not None and pid == entry.get('pid') and start is not None and _same_start(start, started)
            for pid, start in processes) and store.key_of(conn, conversation) in (None, source))
    return matches


# -- the plan --------------------------------------------------------------------------------------------------------

def planned_move(conn: store.Connection, role: str, source: int, target: int,
                 keep: Collection[int] = ()) -> WorkMove:
    """What moving `role` from row `source` to row `target` (NO_SHELF_YET: a shelf not made yet) takes along and
    leaves; `keep`: jobs that stay this time beside the source's own. Reads only. Refusal: a plan item naming own and role jobs."""
    if not is_building(role):
        raise ValueError(f"{role}'s seat moves alone: no work goes with it")
    if source == target:
        raise ValueError(f'planned_move: source and target are one row ({source})')
    with store.classified(conn.path):
        open_jobs = open_ids(conn, source)
        own = _own_open(conn, source, open_jobs, keep)
        kept = _kept(conn, source, own)
        jobs, stay = tuple(number for number in open_jobs if number not in own), _coordinators(conn, source)
        notes = tuple(found['id'] for found in conn.execute(
            'SELECT id, owner, job, read_at FROM notes WHERE owner = ? OR job IN '
            '(SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL) ORDER BY id', (source, source))
            if found['job'] in jobs or (found['owner'] == source and found['read_at'] is None
                                        and found['job'] not in kept and found['id'] not in stay))
        questions, answered = _questions(conn, source, kept)
        return WorkMove(
            role, source, target, jobs, tuple(sorted(own)), notes, _leads(conn, source, kept), questions, answered,
            _plan_items(conn, role, source, own, jobs), _wait_goes(conn, source, kept, jobs),
            next_current(conn, source, target, jobs), _digest(conn, role, source, jobs, notes, questions, answered))


def _questions(conn: store.Connection, source: int, kept: Collection[int]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """The source's questions but those on own jobs: (unanswered, answered). A question's job is the one it holds,
    else the one it was asked in."""
    found = [row for row in conn.execute(
        'SELECT asks.id, COALESCE(asks.blocks, asks.job) AS job, ask_answers.id IS NOT NULL AS answered FROM asks '
        'LEFT JOIN ask_answers ON ask_answers.session = asks.session AND ask_answers.id = asks.id '
        'WHERE asks.session = ? ORDER BY asks.id', (source,)) if row['job'] not in kept]
    return (tuple(row['id'] for row in found if not row['answered']),
            tuple(row['id'] for row in found if row['answered']))


def _leads(conn: store.Connection, source: int, kept: Collection[int]) -> tuple[int, ...]:
    """The open projects the source leads for the role: not one whose jobs on the source, closed ones too, are all
    own. A closed project keeps its lead, as a closed job its owner: who did it stays true."""
    leads = []
    for project in conn.execute('SELECT id FROM projects WHERE lead = ? AND closed_at IS NULL ORDER BY id',
                                (source,)).fetchall():
        linked = {found['id'] for found in conn.execute(
            'SELECT id FROM jobs WHERE project = ? AND owner = ?', (project['id'], source))}
        if not linked or not linked <= set(kept):
            leads.append(project['id'])
    return tuple(leads)


def _coordinators(conn: store.Connection, row: int) -> frozenset[int]:
    """The notes of who holds a role on row `row` while its chat coordinates: that seat's, whatever role it hands on."""
    holder = (_coordinator_data(conn) or {}).get('holder')
    if not holder or store.key_of(conn, holder) != row:
        return frozenset()
    return frozenset(found['id'] for found in conn.execute(
        "SELECT id FROM notes WHERE owner = ? AND job IS NULL AND origin = 'notice' AND (title LIKE ? OR title LIKE ?)",
        (row, CLAIMED.format(role='%'), SEATED.format(role='%'))))


def _plan_items(conn: store.Connection, role: str, source: int, own: Collection[int],
                jobs: Collection[int]) -> tuple[str, ...]:
    data = _coordinator_data(conn)
    if data is None:
        return ()
    is_source, kept = _of_source(conn, source), _kept(conn, source, own)
    going = []
    for item in plan_items(data):
        if item['state'] not in LIVE_PLAN or not is_source(item['sessionId'], item):
            continue
        named = grant_job_ids(item['tasks'])
        if named & set(own) and named & set(jobs):
            raise Refusal(SPLIT_FIRST.format(item=item['id'], own=handles(named & set(own)), role=role,
                                             moved=handles(named & set(jobs)), source=name_of(conn, source)))
        if not _only_own(item['tasks'], kept, jobs):
            going.append(item['id'])
    return tuple(going)


def _wait_goes(conn: store.Connection, source: int, kept: Collection[int], jobs: Collection[int]) -> bool:
    ours = conn.execute('SELECT job FROM waits WHERE session = ?', (source,)).fetchone()
    return ours is not None and not _only_own(ours['job'], kept, jobs)


def is_on(conn: store.Connection, wait: sqlite3.Row, row: int) -> bool:
    return wait['on_session'] == row or wait['on_id'] in ids_of(conn, row)


def next_current(conn: store.Connection, source: int, target: int, jobs: Collection[int]) -> int | None:
    """The moved job that becomes current on a chat with none: the source's current job (set aside by the move, so
    the newest), else its newest set-aside one, as the store promotes."""
    if not is_chat(conn, target) or conn.execute('SELECT 1 FROM jobs WHERE owner = ? AND current = 1',
                                                  (target,)).fetchone() is not None:
        return None
    started = conn.execute(
        'SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL AND (current = 1 OR set_aside IS NOT NULL) '
        f'AND {store._VISIBLE_JOB} ORDER BY current DESC, set_aside DESC, id DESC', (source,))
    return next((found['id'] for found in started if found['id'] in jobs), None)


def _digest(conn: store.Connection, role: str, source: int, jobs: Iterable[int], notes: Iterable[int],
            questions: Iterable[int], answered: Iterable[int]) -> str:
    """8 hex over what a confirmed list promised. The target is left out: the first move plans before its shelf is
    there."""
    seat = roles.binding(conn, role)
    asked = sorted([*((number, False) for number in questions), *((number, True) for number in answered)])
    listed = json.dumps([role, source, seat.revision if seat is not None else 0, sorted(jobs), sorted(notes), asked])
    return hashlib.sha256(listed.encode()).hexdigest()[:8]


# -- the move --------------------------------------------------------------------------------------------------------

def stored_stamp(stamp: str) -> str:
    """A seat verb's stamp as jobs, notes, projects and messages keep theirs: their readers take no other form."""
    return _stamp(datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S%z'))


def move_work(conn: store.Connection, move: WorkMove, stamp: str) -> dict:
    """`move` carried out in the open write transaction, on a plan made in that same transaction, and proved: the
    role log's detail, every id, with `said` the lines to print. Makes the role's shelf when missing, whichever way
    the work goes. WorkNotMoved: the caller rolls back, seat included. `answered` questions stay, never refused here.
    `dropped_wait` and `cleared_stuck` (None: none) are the lines taken off the source and put nowhere: the caller's
    note keeps them."""
    stamp = stored_stamp(stamp)
    with store.classified(conn.path):
        shelf = make_shelf(conn, move.role)
        if move.target == NO_SHELF_YET:
            move = dataclasses.replace(move, target=shelf)
        for row in (move.source, move.target):
            if store.conversation_of(conn, row) is None:
                raise ValueError(f'move_work: no sessions row {row}')
        before = _state(conn, move)
        _move_jobs(conn, move, stamp)
        conn.executemany('UPDATE notes SET owner = ? WHERE id = ?', [(move.target, number) for number in move.notes])
        source, target = name_of(conn, move.source), name_of(conn, move.target)
        for project in move.leads:
            store.change_project(conn, project, stamp, 'command', LEAD_MOVED.format(source=source, target=target),
                                 lead=move.target)
        cleared = _clear_tied_stuck(conn, move)  # before the questions: a line on one of them is returned too
        _withdraw_questions(conn, move)
        lines = _move_waits(conn, move)
        ended = _move_plan(conn, move)
        noted = _copy_scope_note(conn, move, shelf)
        _prove(conn, move, before)
    return {**{name: list(value) if isinstance(value, tuple) else value
               for name, value in dataclasses.asdict(move).items()},
            **lines, 'cleared_stuck': cleared, **ended, 'scope_note': noted}


def _copy_scope_note(conn: store.Connection, move: WorkMove, shelf: int) -> bool:
    """Copied, never taken: the old chat stays listed under its own note. The shelf takes the newest holder's. A Codex
    chat has none of its own: it takes the source's, empty too, and keeps none, or an old one would come back."""
    noted = conn.execute("UPDATE sessions SET note = (SELECT note FROM sessions WHERE id = ?) WHERE id = ? AND "
                         "(? OR (COALESCE(note, '') = '' OR id = ?) AND EXISTS (SELECT 1 FROM sessions WHERE id = ? AND "
                         "note != ''))", (move.source, move.target, is_codex_row(conn, move.target), shelf,
                                          move.source)).rowcount
    if is_codex_row(conn, move.source):
        conn.execute('UPDATE sessions SET note = NULL WHERE id = ?', (move.source,))
    return bool(noted)


def _move_jobs(conn: store.Connection, move: WorkMove, stamp: str) -> None:
    """One UPDATE a job. Origin next or handover becomes queued: the new holder's first next list closes a `next` job
    it leaves out as dropped, and no backlog of its own holds the handover. set_aside stays, so the work in progress
    is found again; a shelf never has a current job."""
    note = MOVE_NOTE.format(source=name_of(conn, move.source), target=name_of(conn, move.target))
    after = conn.execute('SELECT COALESCE(MAX(next_rank) + 1, 0) FROM jobs WHERE owner = ?',
                         (move.target,)).fetchone()[0]
    found = {row['id']: row for row in conn.execute('SELECT id, stage, origin, current FROM jobs WHERE owner = ? '
                                                    'AND closed_at IS NULL', (move.source,)).fetchall()}
    moving = [found[number] for number in move.jobs if number in found]  # one gone since: the proof names it
    current = next((job for job in moving if job['current']), None)
    if current is not None:
        store.add_history(conn, current['id'], current['stage'], stamp, 'command', CURRENT_NOTE)
        store._set_current_aside(conn, move.source, stamp)
    for job in moving:
        listed = job['origin'] in ('next', 'handover')
        conn.execute('UPDATE jobs SET owner = ?, owner_name = ?, next_rank = next_rank + ?, origin = ? WHERE id = ?',
                     (move.target, name_of(conn, move.target), after, 'queued' if listed else job['origin'], job['id']))
        store.add_history(conn, job['id'], job['stage'], stamp, 'command',
                          note + (MOVED_ORIGIN.format(origin=job['origin']) if listed else ''))
    if current is not None and is_chat(conn, move.source):
        store._promote(conn, move.source, stamp)  # only own jobs are left there
    if move.make_current is not None:
        store._make_current_row(conn, move.make_current, stamp)
    listed_own = own_jobs(conn, move.target)
    if listed_own & set(move.jobs):  # once its own, the role's since: left on the list it would stay at the release
        set_own_jobs(conn, move.target, listed_own - set(move.jobs))


def _clear_tied_stuck(conn: store.Connection, move: WorkMove) -> dict | None:
    """The source's stuck line taken off when it holds a moved job, else None: {job, line, on whom}."""
    found = conn.execute("SELECT stuck, stuck_on, stuck_job FROM statuses WHERE session = ? AND stuck != ''",
                         (move.source,)).fetchone()
    if found is None or found['stuck_job'] not in move.jobs:
        return None
    _unstick(conn, move.source)
    on = found['stuck_on'] or 'user'  # as the reader takes a missing one
    row = None if on in STUCK_ON_WORDS else store.key_of(conn, on)
    return {'job': found['stuck_job'], 'line': found['stuck'], 'on': on if row is None else name_of(conn, row)}


def _withdraw_questions(conn: store.Connection, move: WorkMove) -> None:
    """The questions taken back, and the source's stuck line on the user when it repeats one or names it `(ask a3)`."""
    conversation = store.conversation_of(conn, move.source)
    assert conversation is not None  # move_work checked the row
    asked = {found['id']: found['why'] for found in conn.execute('SELECT id, why FROM asks WHERE session = ?',
                                                                 (move.source,))}
    store.drop_asks(conn, conversation, move.questions)
    for number in move.questions:
        store.unstick_answered(conn, conversation, asked.get(number, ''))
    line = conn.execute("SELECT stuck FROM statuses WHERE session = ? AND COALESCE(NULLIF(stuck_on, ''), 'user') = "
                        "'user'", (move.source,)).fetchone()  # as _clear_tied_stuck reads a missing one
    if line is not None and set(map(int, ASK_NAME.findall(line['stuck']))) & set(move.questions):
        _unstick(conn, move.source)


def _move_waits(conn: store.Connection, move: WorkMove) -> dict:
    """The source's wait to the target; other chats' waits and stuck lines on the source name the target, but those
    about own jobs. One that would wait on its own row ends. The detail's part: `waits` and `stuck` (the rows),
    `dropped_wait`, `said`."""
    kept = _kept(conn, move.source, move.own)
    # First the lines on the source: the target's own wait makes room for the source's
    waits, stuck, is_ended = move_lines_on(conn, move.source, move.target,
                                           lambda text: not _only_own(text, kept, move.jobs))
    said = [WAIT_ENDED.format(target=name_of(conn, move.target), source=name_of(conn, move.source),
                              role=move.role)] if is_ended else []
    dropped = None
    if move.wait:
        own_ended, dropped = _move_own_wait(conn, move)
        said += own_ended
    return {'waits': waits, 'stuck': stuck, 'dropped_wait': dropped, 'said': said}


def move_lines_on(conn: store.Connection, source: int, target: int,
                  goes: Callable[[str], bool]) -> tuple[list[int], list[int], bool]:
    """Other chats' waits and stuck lines on row `source` whose text `goes` name `target`: the rows of each, and whether
    one of the target's own ended, as it would wait on itself."""
    source_ids, conversation = ids_of(conn, source), store.conversation_of(conn, target)
    waits: list[int] = []
    stuck: list[int] = []
    is_ended = False
    for wait in conn.execute('SELECT session, job FROM waits WHERE session != ? AND (on_session = ? OR on_id IN '
                             f'({_marks(source_ids)})) ORDER BY session', (source, source, *source_ids)).fetchall():
        if not goes(wait['job']):
            continue
        if wait['session'] == target:
            conn.execute('DELETE FROM waits WHERE session = ?', (target,))
            is_ended = True
        else:
            conn.execute('UPDATE waits SET on_session = ?, on_id = ?, on_name = ? WHERE session = ?',
                         (target, conversation, name_of(conn, target), wait['session']))
            waits.append(wait['session'])
    for line in conn.execute(f"SELECT session, stuck FROM statuses WHERE session != ? AND stuck != '' AND stuck_on IN "
                             f'({_marks(source_ids)}) ORDER BY session', (source, *source_ids)).fetchall():
        if not goes(line['stuck']):
            continue
        if line['session'] == target:
            _unstick(conn, target)
            is_ended = True
        else:
            conn.execute('UPDATE statuses SET stuck_on = ? WHERE session = ?', (conversation, line['session']))
            stuck.append(line['session'])
    return waits, stuck, is_ended


def _move_own_wait(conn: store.Connection, move: WorkMove) -> tuple[list[str], dict | None]:
    """The source's wait to the target; ended when it is on the target (said); dropped when the target holds one of
    its own, a chat having one ({on, job, then}). The stuck line `wait` wrote beside it goes in every case: nothing
    would clear it there any more."""
    ours = conn.execute('SELECT * FROM waits WHERE session = ?', (move.source,)).fetchone()
    if conn.execute('SELECT 1 FROM statuses WHERE session = ? AND stuck = ? AND stuck_on = ?',
                    (move.source, ours['job'], ours['on_id'])).fetchone() is not None:
        _unstick(conn, move.source)
    if is_on(conn, ours, move.target):
        conn.execute('DELETE FROM waits WHERE session = ?', (move.source,))
        return [OWN_WAIT_ENDED.format(source=name_of(conn, move.source), target=name_of(conn, move.target),
                                      role=move.role)], None
    if conn.execute('SELECT 1 FROM waits WHERE session = ?', (move.target,)).fetchone() is not None:
        conn.execute('DELETE FROM waits WHERE session = ?', (move.source,))
        return [], {'on': ours['on_name'], 'job': ours['job'], 'then': ours['then_text']}
    conn.execute('UPDATE waits SET session = ? WHERE session = ?', (move.target, move.source))
    return [], None


def _unstick(conn: store.Connection, row: int) -> None:
    conn.execute("UPDATE statuses SET stuck = '', stuck_on = NULL, stuck_job = NULL WHERE session = ?", (row,))


def tasks_left(conn: store.Connection, row: int, grant: Mapping) -> int:
    """What is left of a grant of row `row`: its count less the starts made under it; a damaged one: nothing,
    never an error, as the seat's own write asks this."""
    count, stamp = grant.get('count'), grant.get('granted')
    if type(count) is not int or not isinstance(stamp, str):
        return 0
    used = conn.execute("SELECT COUNT(*) FROM starts WHERE session = ? AND started_by = 'grant' AND grant_stamp = ?",
                        (row, stamp)).fetchone()[0]
    return max(0, count - used)


def is_granted(conn: store.Connection, row: int) -> bool:
    """Whether row `row` has a grant with tasks left."""
    grants, is_its = (_coordinator_data(conn) or {}).get('grants'), _of_source(conn, row)
    return isinstance(grants, dict) and any(isinstance(grant, dict) and is_its(key, grant) and tasks_left(conn, row, grant)
                                            for key, grant in grants.items())


def ending_grants(conn: store.Connection, move: WorkMove) -> dict[str, list]:
    """The source's grants the move ends, all but one naming only own jobs, as the role's log keeps them: their keys,
    and how many tasks were left of each. Reads only."""
    data = _coordinator_data(conn) or {}
    is_source, kept = _of_source(conn, move.source), _kept(conn, move.source, move.own)
    grants = data['grants'] if isinstance(data.get('grants'), dict) else {}
    ended = {key: tasks_left(conn, move.source, grant) for key, grant in grants.items() if isinstance(grant, dict)
             and is_source(key, grant) and not _only_own(grant.get('tasks'), kept, move.jobs)}
    return {'grants': list(ended), 'grantCounts': list(ended.values())}


def _move_plan(conn: store.Connection, move: WorkMove) -> dict[str, list]:
    """Plan items to the target, pending: the next advance grants them afresh. The source's grants go. Written in
    place, never through write_coordinator: nothing else in the record changes. Returns what ended (ending_grants)."""
    dropped, data = ending_grants(conn, move), _coordinator_data(conn)
    ended = dropped['grants']
    if data is None or not ended and not move.plan_items:
        return dropped
    if ended:
        data['grants'] = {key: grant for key, grant in data['grants'].items() if key not in ended}
    if move.plan_items:
        chat = conn.execute('SELECT conversation_id, pid, proc_start FROM sessions WHERE id = ?',
                            (move.target,)).fetchone()
        placed = {'sessionId': chat['conversation_id'], 'name': name_of(conn, move.target), 'state': 'pending',
                  'pid': chat['pid'], 'procStart': chat['proc_start']}
        data['plan'] = [{**item, **placed} if isinstance(item, dict) and item.get('id') in move.plan_items else item
                        for item in data['plan']]
    conn.execute('UPDATE coordinator SET data = ? WHERE only = 1', (json.dumps(data),))
    note_pacing(conn, data)
    return dropped


# -- the proof -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _State:
    """What the proof compares, read before the first write."""
    jobs: dict[int, tuple]  # a moving job's KEPT_FIELDS
    note_count: int
    asks: frozenset[int]  # the source's questions
    answers: frozenset[int]  # its answers waiting to be read


def _state(conn: store.Connection, move: WorkMove) -> _State:
    fields = ', '.join(KEPT_FIELDS)
    jobs = {}
    for number in move.jobs:
        found = conn.execute(f'SELECT {fields} FROM jobs WHERE id = ?', (number,)).fetchone()
        jobs[number] = tuple(found) if found is not None else ()
    return _State(jobs, conn.execute('SELECT COUNT(*) FROM notes').fetchone()[0],
                  frozenset(found['id'] for found in conn.execute('SELECT id FROM asks WHERE session = ?',
                                                                  (move.source,))),
                  frozenset(found['id'] for found in conn.execute('SELECT id FROM ask_answers WHERE session = ?',
                                                                  (move.source,))))


def _prove(conn: store.Connection, move: WorkMove, before: _State) -> None:
    """Read back from the tables, never from what the move believes it wrote. WorkNotMoved names the first
    difference."""
    source, target = name_of(conn, move.source), name_of(conn, move.target)
    left = set(open_ids(conn, move.source))
    for number in sorted(left ^ set(move.own)):
        raise WorkNotMoved(f'j{number} is still with {source}' if number in left else
                           f'j{number}, which {source} keeps, is no longer open there')
    arrived = set(open_ids(conn, move.target))
    after = _state(conn, move)
    for number in move.jobs:
        if number not in arrived:
            raise WorkNotMoved(f'j{number} is not with {target}')
        for field, old, new in zip(KEPT_FIELDS, before.jobs[number], after.jobs[number]):
            if old != new:
                raise WorkNotMoved(f'the {field} of j{number} changed')
    if after.note_count != before.note_count:
        raise WorkNotMoved(f'{before.note_count} notes before, {after.note_count} after')
    kept, stay = _kept(conn, move.source, move.own), _coordinators(conn, move.source)
    for note in notes_store.unread_notes(conn, (move.source,)):
        if note['job'] not in kept and note['id'] not in stay:
            raise WorkNotMoved(f"unread note n{note['id']} is still with {source}")
    for number in move.notes:
        found = notes_store.note(conn, number)
        if found is None or found['owner'] != move.target:
            raise WorkNotMoved(f'note n{number} is not with {target}')
    for number in sorted(before.answers & set(move.questions)):
        raise WorkNotMoved(f'a{number} was answered since')  # withdrawn, its answer would go unread
    for number in sorted(after.asks ^ (before.asks - set(move.questions))):
        raise WorkNotMoved(f'question a{number} was not withdrawn' if number in after.asks else
                           f'question a{number} is gone')
    for number in sorted((before.answers | set(move.answered)) - after.answers):
        raise WorkNotMoved(f'the answer to a{number} is gone')
    for number in move.leads:
        project = store.project(conn, number)
        if project is None or project['lead'] != move.target:
            raise WorkNotMoved(f'the lead of p{number} is not with {target}')
    if move.wait and conn.execute('SELECT 1 FROM waits WHERE session = ?', (move.source,)).fetchone() is not None:
        raise WorkNotMoved(f"{source}'s own wait is still there")
    conversation = store.conversation_of(conn, move.target)
    placed = {item['id'] for item in plan_items(_coordinator_data(conn) or {}) if item['sessionId'] == conversation}
    for item in move.plan_items:
        if item not in placed:
            raise WorkNotMoved(f'plan item {item} is not with {target}')
