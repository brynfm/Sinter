"""The day's plan while a chat outside Claude coordinates: it goes on with nobody at it, after a commit that closed a job
or changed the pacing record, and at the tick of an open Claude chat. It is `advance`'s own work (advance_plan), given to
nobody's command: who causes a run names nothing, neither chat nor job. Also `plan add`. Part of sessions.py."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import socket
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import role_identity as identity
import sessions_claude_wake as claude_wake
import sessions_coordinator_store as marks
import sessions_directory
import sessions_files
import sessions_halt
import sessions_msg_store as msg_store
import sessions_role_standby as standby
import sessions_role_store as roles
import sessions_store as store
from sessions_advance import _handles, advance_plan, Machine, NOT_RUNNING
from sessions_base import (
    _line, _parse_stamp, _real, _stamp, ACTIVE_MINUTES, DATABASE, GRANT_MAX, is_this_machine, Refusal, State,
    this_machine_stamp, Who)
from sessions_codex_gate import codex_caller, COORDINATOR_VERBS
from sessions_background import TESTING_IN_BACKGROUND
from sessions_coordination import (_plan_named, _save_coordinator, clearance, CoordinatorRecord, grant_for, plan_items,
                                   record_from, regranted)
from sessions_coordinator_out import DONE, outcome
from sessions_coordinator_gate import CoordinatorCaller, machine_view, RECORDS_UNREADABLE, seat_proof, tell_granted
from sessions_day import _grant_words, _ids_of, _item_row, _jobs, machine_over_line
from sessions_decisions import print_decision_count
from sessions_directory import antigravity_caller, build_directory, Caller, Directory, Row
from sessions_files import _claim, _key, _reading, _writing, once_saved, project_root, SessionFile
from sessions_role_shelf import named_chat
from sessions_seat import CLAUDE, is_running, project_seat, Seat, Seated
from sessions_when import when_text

StateOf = Callable[[int, 'int | None'], State]
RAN, FAILED, STEP_FAILED = 'plan ran', 'plan did not run', 'beat step failed'  # role_log's actions
SAME_FAILURE = timedelta(hours=1)
THROWN_OUT = 'planned by a chat that was thrown out'
OPENS = ': `sessions.py day open --at-once N --unlimited` starts it (`--total T` for the most tasks the day may start)'
NOT_LOOKED = 'it could not be looked at now; an open Claude chat looks again within ten minutes'
NEVER_HERE = 'this machine has no machine id, so the plan does not go on by itself here: `sessions.py advance` does each step'
CLAUDE_CHATS_ALONE = (' The plan takes Claude chats alone. A Pi chat: `sessions.py grant pi:ROLE --count 1 --tasks "<its job>"`; '
                      'a Codex chat: `sessions.py msg send --kind task --to CHAT --text "<the task>"`.')
WAITS = {  # advance's reasons, where they are short for the board
    NOT_RUNNING: ('its chat is closed: an open VS Code window on the project opens it within a few minutes; if it stays closed, '
                  'ask the user to open it'),
    'no place free': 'every place is taken: it goes on when one is free',
    'holds a grant': 'its chat has a grant it has not used up',
    'stuck': 'its chat is stuck: `sessions.py board` shows on what',
    'asks the user': 'its chat asks the user something',
    'parked': 'its chat is parked',
    'waits on another session': 'its chat waits on another chat',
    'released by hand': f'its grant was taken back by hand less than {ACTIVE_MINUTES} minutes ago',
    'the user is talking to it': 'the user is talking to its chat',
    TESTING_IN_BACKGROUND: 'its chat runs a test in the background',
    'job unavailable': 'its job is closed or not to be seen from here',
    'past the share': "this project's share of the week's usage is used up",
    'past the total': "it would pass the day's total"}
RUNS_FROM = marks.RUNS_FROM


@dataclass(frozen=True)
class Given:
    """A grant a run wrote."""
    item: str
    who: Who
    count: int
    line: str
    file: SessionFile | None


@dataclass
class Outside:
    """What advance_plan asks and tells where the seat is held outside Claude. `conn`: the write that is open."""
    chat: str  # the seat's, at this moment
    conn: store.Connection
    granted: list[Given] = field(default_factory=list)
    signed: list[str] = field(default_factory=list)  # the grants that got a giver, by their chats
    blocked: dict[str, str] = field(default_factory=dict)  # why an item waits, by its id
    chats: dict[str, str] = field(default_factory=dict)  # the conversation its chat is in now, after a /clear too

    def why_not(self, entry: Mapping, row: Row | None, open_jobs: Sequence[int], current: CoordinatorRecord,
                directory: Directory, jobs: Mapping) -> str | None:
        """What no coordinator is there to see: beside `_blocker`'s reasons, never in their place."""
        planner = entry.get('by')
        if planner is not None and msg_store.is_shut_out(self.conn, str(planner), str(entry.get('at') or '')):
            return THROWN_OUT
        if row is None:
            return None
        ids = _ids_of(directory, row.session_id)
        moved = [number for number in open_jobs if jobs[number]['owner_id'] not in ids]
        if moved:
            return f'{_handles(moved)} {"is" if len(moved) == 1 else "are"} no longer its job{"s" if len(moved) > 1 else ""}'
        file, grant = directory.files.get(row.session_id), grant_for(current, row.session_id, row.record)
        if file is None or grant is None:
            return None
        # a start that names no job holds nothing: nothing would ever end that
        begun = claude_wake.begun_jobs(self.conn, grant, file.starts)
        return next((f'its job j{number} is still open' for number in begun.is_open if number not in open_jobs), None)

    def keeps_places(self, now: datetime) -> bool:
        """Whether a given item keeps its place while its chat is closed: a VS Code window that opens it is there."""
        from sessions_beat import is_window_near  # call time: it stands on this module
        return is_window_near(self.conn, now)

    def sign(self, items: Sequence[Mapping], grants: dict, current: CoordinatorRecord, directory: Directory) -> bool:
        """A grant of the plan from a Claude coordinator, the seat moved since, gets this seat's chat as its giver, so its
        chat goes on by itself. Nothing else of it changes: a new stamp would give the used clearance again."""
        for entry in items:
            if entry['state'] != 'granted':
                continue
            row = _item_row(entry, directory)
            grant = grant_for(current, row.session_id if row else entry['sessionId'], row.record if row else None)
            named = set(_plan_named(grant.tasks)) if grant is not None else set()
            if grant is None or grant.giver or not named or not named <= set(_plan_named(entry['tasks'])):
                continue
            grants[grant.session_id] = {**grants[grant.session_id], 'giver': self.chat}
            self.signed.append(row.session_id if row else grant.session_id)
        return bool(self.signed)

    def given(self, entry: Mapping, row: Row, count: int, line: str, file: SessionFile | None) -> None:
        self.granted.append(Given(entry['id'], Who(row.name or row.short_id, row.session_id), count, line, file))


@dataclass(frozen=True)
class Ran:
    """What a run came to."""
    record: CoordinatorRecord  # as the run read it
    granted: tuple[Given, ...]
    blocked: Mapping[str, str]
    lines: tuple[str, ...]  # advance's own: what was released, what the coordinator should see
    machine: Machine | None
    is_written: bool
    chats: Mapping[str, str] = field(default_factory=dict)  # of the blocked items, as Outside's


# -- where the plan may go on ------------------------------------------------------------------------------------------

def runs_from(root: Path, seat: Seat) -> dict[str, object]:
    """Where the holder's own commands ran: its chat, in this one time that it has the seat, this machine, the Claude config
    folder whose chats it saw. The folder as a hash: its path holds the user's name, and the record is read, exported and
    shown. The host name beside the stamp: containers of one image share a machine id, and every Mac the bare platform; a
    sandbox keeps its host's name."""
    folder = hashlib.sha256(_real(root).encode('utf-8', 'surrogatepass')).hexdigest()[:32]
    return {'chat': seat.chat, 'revision': seat.revision, 'stamp': this_machine_stamp(root, {})[0],
            'host': socket.gethostname().lower(), 'folder': folder}


def _is_from(kept: object, here: Mapping[str, object]) -> bool:
    """Whether `kept`, the record's runsFrom, names this place. Codex runs its commands in a PID namespace of their own, so
    the stamp is judged as each chat's record is."""
    return (isinstance(kept, dict) and all(kept.get(name) == here[name] for name in ('chat', 'revision', 'host', 'folder'))
            and is_this_machine(str(kept.get('stamp')), str(here['stamp'])))


def _standing(conn: store.Connection, root: Path, project: Path) -> Seated | None:
    """The seat, where its plan may go on from here: held outside Claude by a chat that is joined and not thrown out, whose
    own commands ran on this machine from this config folder, with an item or a grant left."""
    seated = project_seat(project, conn)
    if seated is None or seated.seat.harness == CLAUDE or seated.seat.chat is None:
        return None
    seat, data = seated.seat, seated.record.data
    if not _is_from(data.get(RUNS_FROM), runs_from(root, seat)):
        return None
    if not seated.record.grants and all(item['state'] == 'done' for item in plan_items(data)):
        return None
    if is_running(seated, conn, ()) is False or msg_store.is_shut_out(conn, str(seat.chat), seat.since):
        return None
    return seated


def _may_cause(conn: store.Connection, project: Path, env: Mapping[str, str]) -> bool:
    """A Claude chat, the user's own terminal, the seat's own Codex chat. A chat of any other tool waits for the tick."""
    from sessions_pi_caller import pi_context, pi_env_marked  # call time: a run alone asks
    above = sessions_directory._markers_above()
    if codex_caller(env, lambda: above):
        return seat_proof(env, project, conn, identity.read_walk()) in COORDINATOR_VERBS['advance']
    return not (antigravity_caller(env, lambda: above) or pi_env_marked(env)
                or pi_context(env, lambda: above).kind != 'none')


# -- the run -----------------------------------------------------------------------------------------------------------

def run_plan_on(root: Path, project: Path, env: Mapping[str, str], now: datetime, cause: str,
                tell: Callable[[Ran], None] | None = None, causer: str | None = '', failed: list[str] | None = None) -> Ran | None:
    """The plan goes on, in a write of its own; None: not from here, not by this caller, or it failed. Prints nothing and
    raises nothing. `cause`: for the log alone. `tell`: says what was granted, once it is saved; else each chat is told
    without a word. `causer`: a beat's, whose start asked the gates and who caused it: a member id, None where not known.
    `failed`: gets why it failed. The command's own scope has ended by now, and whether it was saved stands as it was."""
    from sessions_tick import _own_scope  # call time: it sits above this part
    kept, saved, found = list(marks.MARKS), sessions_files._saved, []
    try:
        with _reading(project) as conn:
            if conn is None or _standing(conn, root, project) is None or (causer == '' and not _may_cause(conn, project, env)):
                return None

        def run() -> int:
            _claim(project)
            with _writing(project) as conn:
                seated = _standing(conn, root, project)
                if seated is None:
                    return 0
                caller, state_of = machine_view(root, project)
                ran = _go_on(conn, root, env, now, caller, seated.record, state_of, str(seated.seat.chat))
                if ran.is_written:
                    # under its causer: a row under the holder's id reads as something the holder did
                    roles.log(conn, _stamp(now), roles.COORDINATOR, seated.seat.revision,
                              _member(conn, root, env, project, seated) if causer == '' else causer, RAN,
                              {'cause': cause, 'for': seated.seat.member, 'granted': [given.item for given in ran.granted]})
            found.append(ran)
            once_saved(lambda: (tell or _tell(root, env, now, project))(ran))
            once_saved(lambda: _keep_places(env, now, ran))
            return 0

        with contextlib.redirect_stdout(io.StringIO()):
            _own_scope(run)
        return found[0] if found else None
    except Exception as error:  # noqa: BLE001 - whoever caused it has its answer: nothing of it changes
        if failed is not None:
            failed.append(_reason(error))
        with contextlib.suppress(Exception):
            _log_failure(project, now, cause, error)
        return None
    finally:
        marks.MARKS[:] = kept  # its own writes cause no run
        sessions_files._saved = saved


def paced_from(root: Path, now: datetime, pacer: CoordinatorCaller) -> CoordinatorCaller:
    """The holder outside Claude, its record with where it runs: what it saves then lets the plan go on. A new holder's first
    command, each time it gets the seat, says what it takes over."""
    seat, data, project = pacer.seat, pacer.record.data, pacer.caller.root
    if seat is None:
        return pacer
    here = runs_from(root, seat)
    if _is_from(data.get(RUNS_FROM), here):
        return pacer
    before = [item['id'] for item in plan_items(data) if item['state'] != 'done' and item.get('by') != seat.chat]
    if before and _is_from(here, here):  # else nothing goes on by itself here, now or later
        once_saved(lambda: _say_taken_over(project, now, here, before))
    return replace(pacer, record=regranted(pacer.record, {**data, RUNS_FROM: here}))


def _say_taken_over(project: Path, now: datetime, here: Mapping[str, object], before: Collection[str]) -> None:
    with _reading(project) as conn:
        data = store.read_coordinator(conn) if conn is not None else None
    left = [item['id'] for item in plan_items(data or {}) if item['id'] in before and item['state'] != 'done']
    if data is None or data.get(RUNS_FROM) != here or not left:  # nothing was saved: nothing goes on
        return
    why, is_one = plan_waits(project, now), len(left) == 1
    print(f'The plan holds {len(left)} item{"" if is_one else "s"} from before ({", ".join(left)}): '
          + (f'{"it goes" if is_one else "they go"} on now.' if why is None else
             f'{"it goes" if is_one else "they go"} on by {"itself" if is_one else "themselves"} once nothing holds the plan. Now {why}.'))


def plan_waits(project: Path, now: datetime) -> str | None:
    """Why nothing of the plan starts now; None: its items are looked at."""
    if sessions_halt.current(project) is not None:
        return "the user's stop, pause or wrap-up stands: the user ends it"
    with _reading(project) as conn:
        record = record_from(store.read_coordinator(conn)) if conn is not None else None
    day = record.day if record is not None else None
    if day is None or not day.open:
        return ('no day is open' if day is None else 'the day is closed') + OPENS
    return f'the day is paused until {when_text(day.paused_until, now)}: `sessions.py day resume` ends that' if day.paused_at(now) else None


def _item_waits(why: str) -> str:
    """A reason of advance's as a coordinator outside Claude reads it."""
    return why.replace('held by ', 'it comes after ') if why.startswith('held by ') else WAITS.get(why, why)


def _granted_line(root: Path, env: Mapping[str, str], now: datetime, project: Path, given: Given) -> str:
    """grant's own words for it, its chat told."""
    said, what = io.StringIO(), 'its next task' if given.count == 1 else f'its next {given.count} tasks'
    with contextlib.redirect_stdout(said):
        tell_granted(root, env, now, project, given.who, given.file, what, given.line)
    return f'{given.item}: {said.getvalue().strip()}'


def say_went_on(root: Path, env: Mapping[str, str], now: datetime, project: Path, cause: str) -> Ran | None:
    """After a pacing command of the coordinator outside Claude: the run it causes, here and not at the command's end, so its
    answer names what started and the same job is not given by hand too. Nothing where it saved nothing."""
    if not marks.MARKS:
        return None
    lines: list[str] = []

    def tell(ran: Ran) -> None:
        lines.extend(_granted_line(root, env, now, project, given) for given in ran.granted)
    ran = run_plan_on(root, project, env, now, cause, tell)
    marks.MARKS.clear()
    for line in lines:
        print(line)
    return ran


def _say_after_add(root: Path, env: Mapping[str, str], now: datetime, project: Path, item: str, count: int, jobs: int) -> None:
    ran = say_went_on(root, env, now, project, 'plan add')
    if ran is None or item not in {given.item for given in ran.granted}:
        found, stamp = ran.blocked.get(item) if ran is not None else None, this_machine_stamp(root, {})[0]
        why = NEVER_HERE if not is_this_machine(stamp, stamp) else plan_waits(project, now)
        print(f'{item} waits: {why or (_item_waits(found) if found is not None else NOT_LOOKED)}.')
    if count < jobs:
        print(f'{item} clears {count} of its {jobs} jobs.')


def run_advance_outside(root: Path, env: Mapping[str, str], now: datetime, pacer: CoordinatorCaller) -> int:
    """`advance` typed by the coordinator outside Claude, proven: what the plan does by itself, now and in words."""
    project = pacer.caller.root
    with _writing(project) as conn:
        stored = (store.read_coordinator(conn) or {}).get(RUNS_FROM)
        ran = _go_on(conn, root, env, now, pacer.caller, pacer.record, pacer.state_of, str(pacer.chat))
        if not ran.is_written and stored != pacer.record.data.get(RUNS_FROM):
            _save_coordinator(pacer.caller, pacer.record.data, 'advance the plan', now)
    outcome(DONE, *(given.item for given in ran.granted))
    why = plan_waits(project, now)
    lines = [*ran.lines, *([f'The plan waits: {why}.'] if why is not None else []),
             *(f'{item} waits: {_item_waits(reason)}.' for item, reason in ran.blocked.items())]
    if lines or not ran.granted:
        print('\n'.join(lines) or 'Nothing to advance.')

    def tell() -> None:
        marks.MARKS.clear()  # it has gone on
        for given in ran.granted:
            print(_granted_line(root, env, now, project, given))
        over = machine_over_line(env, *ran.machine, now, with_names=False) if ran.machine is not None else None
        if over is not None:
            print(over)
        from sessions_beat_ring import idle_board, note_read  # call time: it sits above this part
        note_read(project, now, pacer, print, idle_board(root, env, now, pacer), ran)
    once_saved(tell)
    return 0


def _go_on(conn: store.Connection, root: Path, env: Mapping[str, str], now: datetime, caller: Caller,
           record: CoordinatorRecord, state_of: StateOf, chat: str) -> Ran:
    """advance's work for the coordinator outside Claude, in the write that is open, and its chats told after it."""
    outside, before = Outside(chat, conn), _raw(conn)
    _answer, lines, machine = advance_plan(root, env, now, state_of, caller, record, outside)
    ran = Ran(record, tuple(outside.granted), outside.blocked, tuple(line for line in lines if not line.startswith('Send ')),
              machine, _raw(conn) != before, outside.chats)
    once_saved(lambda: _touch_untold(root, caller.root, outside.signed, state_of))
    return ran


def _raw(conn: store.Connection) -> str | None:
    found = conn.execute('SELECT data FROM coordinator WHERE only = 1').fetchone()
    return found['data'] if found is not None else None


def _tell(root: Path, env: Mapping[str, str], now: datetime, project: Path) -> Callable[[Ran], None]:
    def tell(ran: Ran) -> None:
        for given in ran.granted:
            claude_wake.grant_told(root, env, project, given.who.session_id, given.file, now)
    return tell


def _keep_places(env: Mapping[str, str], now: datetime, ran: Ran) -> None:
    """The places held after the run, for this machine's other projects."""
    if ran.machine is not None:
        machine_over_line(env, *ran.machine, now, with_names=False)


def _touch_untold(root: Path, project: Path, signed: Collection[str], state_of: StateOf) -> None:
    """The chats whose grant got its giver now, and those a process that ended between its commit and its touch left untold:
    clearance left, and a wake file older than the grant."""
    records = claude_wake._machine(root, project)[0]
    names: set[str] = set()
    with _reading(project) as conn:
        seated = project_seat(project, conn) if conn is not None else None
        if conn is None or seated is None:
            return
        files = sessions_files.load_session_files(project)
        for grant in seated.record.grants:
            row = store.key_of(conn, grant.session_id)
            granted = _parse_stamp(grant.granted)
            if not grant.giver or row is None or granted is None:
                continue
            file = files.get(store.conversation_of(conn, row) or '')
            if not clearance(grant, file.starts if file is not None else ()):
                continue
            ids = claude_wake.conversations_of(conn, row, records, state_of)[0] | {grant.session_id}
            if grant.session_id in signed or ids & set(signed) or _told_at(project, ids) < granted.timestamp():
                names |= ids
    if names:
        claude_wake.touch(project, names)


def _told_at(project: Path, names: Collection[str]) -> float:
    """The oldest of those chats' wake files; one that is not there: never told."""
    folder = (project / DATABASE).with_name(claude_wake.FOLDER)
    try:
        return min(os.lstat(folder / name).st_mtime for name in names)
    except OSError:
        return 0.0


def _member(conn: store.Connection, root: Path, env: Mapping[str, str], project: Path, seated: Seated) -> str | None:
    """Who caused it, by member id; None: the user's terminal, or not known."""
    if codex_caller(env, lambda: sessions_directory._markers_above()):
        return seated.seat.member
    with contextlib.suppress(Exception):
        caller = sessions_directory.find_caller(root, env)
        row = store.key_of(conn, caller.session_id) if caller.session_id and _key(caller.root) == _key(project) else None
        return str(row) if row is not None else None
    return None


def _reason(error: Exception) -> str:
    """The error's kind alone: its words may hold a path."""
    return ('store busy' if isinstance(error, store.StoreBusy) else
            'records unreadable' if str(error) == RECORDS_UNREADABLE else type(error).__name__)


def last_failure(conn: store.Connection, now: datetime) -> dict[str, str] | None:
    """The step of the coordinator's regular work that failed last, within the hour in which it is logged once."""
    row = conn.execute('SELECT action, at, detail FROM role_log WHERE action IN (?, ?) AND at > ? ORDER BY rowid DESC LIMIT 1',
                       (FAILED, STEP_FAILED, _stamp(now - SAME_FAILURE))).fetchone()
    detail = json.loads(row['detail']) if row is not None else {}
    return {'step': 'plan' if row['action'] == FAILED else str(detail.get('cause')), 'reason': str(detail.get('reason')),
            'at': row['at']} if row is not None else None


def _log_failure(project: Path, now: datetime, cause: str, error: Exception, action: str = FAILED) -> None:
    """One line, the same reason once an hour. None where the store was busy: a second wait of the same length would follow."""
    if isinstance(error, store.StoreBusy):
        return
    detail = {'reason': _reason(error)}
    with _writing(project) as conn:
        last = conn.execute("SELECT 1 FROM role_log WHERE action = ? AND at > ? AND json_extract(detail, '$.reason') = ?"
                            + (" AND json_extract(detail, '$.cause') = ?" if action != FAILED else ''),
                            (action, _stamp(now - SAME_FAILURE), detail['reason'], *([cause] if action != FAILED else []))).fetchone()
        if last is None:
            roles.log(conn, _stamp(now), roles.COORDINATOR, 0, None, action, {**detail, 'cause': cause})


def after_command(root: Path, env: Mapping[str, str], now: datetime | None, words: str) -> None:
    """sessions.py's last act, its answer out: what its writes marked. Only the project the command ran in: it may have
    written another's store, a copy too. `now` None: this moment, as the command may have run long since its start."""
    found, marks.MARKS[:] = list(marks.MARKS), []
    if not found:
        return
    with contextlib.suppress(Exception):
        sys.stdout.flush()
        project = sessions_files.scope_ran_in() or msg_store.msg_root(project_root(Path.cwd()))
        mine = [cause for path, cause in found if _key(path) == _key(project / DATABASE)]
        if mine:
            closed = [cause for cause in dict.fromkeys(mine) if cause]
            run_plan_on(root, project, env, now or datetime.now(timezone.utc), ', '.join(closed) or words)


def left_of_plan(project: Path, items: Sequence[dict], carried: Mapping[str, Mapping]) -> list[dict]:
    """What a day that ends leaves of the plan: outside Claude nobody plans it anew. A granted item with a job left waits
    again, in its place, so a chat goes on with the job it began before it gets another; `carried`, the grants that stay,
    keep theirs as it is."""
    jobs, _ = _jobs(project, [number for item in items for number in _plan_named(item['tasks'])])
    kept = {number for grant in carried.values() for number in _plan_named(str(grant.get('tasks', '')))}
    left = []
    for item in items:
        named = _plan_named(item['tasks'])
        if item['state'] == 'granted' and not kept & set(named):
            if all(number in jobs and jobs[number]['closed_at'] is not None for number in named):
                continue
            item = {**item, 'state': 'pending'}
        if item['state'] != 'done':
            left.append(item)
    return left


# -- plan add ----------------------------------------------------------------------------------------------------------

def run_add(root: Path, env: Mapping[str, str], now: datetime, caller: Caller, coordinator: CoordinatorRecord,
            state_of: StateOf, session: str | None, count: int | None, tasks: str | None, before: str | None,
            chat: str | None = None) -> int:
    """`plan add`, its caller proven. `chat`: the coordinator's own, outside Claude."""
    data, items = dict(coordinator.data), plan_items(coordinator.data)
    if count is None or not 1 <= count <= GRANT_MAX:
        raise Refusal(f'--count must be 1 to {GRANT_MAX}: the tasks the item clears.')
    at = next((index for index, entry in enumerate(items) if entry['id'] == before), None)
    if before is not None and at is None:
        raise Refusal(f'No plan item is called {before}: `sessions.py plan` lists them.')
    line = _line('--tasks', store.sanitize(tasks) if chat is not None and tasks else tasks)
    numbers = _plan_named(line)
    if not numbers:
        raise Refusal('--tasks names no job: name its jobs by handle, in order ("j7, j9").')
    directory = build_directory(root, env, now, state_of, caller=caller)
    try:
        who = named_chat(directory, session or '', shelf=True, include_closed=True, follow_merged=True)
    except Refusal as refused:
        if chat is not None:
            refused.args = (f'{refused}{CLAUDE_CHATS_ALONE}',)
        raise
    with _reading(caller.root) as conn:  # the command's own write transaction
        if conn is not None:
            standby.refuse_grant(conn, directory, who, line)
    rows, _ = _jobs(caller.root, numbers)
    ids = _ids_of(directory, who.session_id)
    for number in numbers:
        row = rows.get(number)
        if row is None or row['closed_at'] is not None or row['owner_id'] not in ids:
            raise Refusal(f'j{number} is not an open job of {who.shown}: `sessions.py jobs --all` lists them.')
    record = next((row.record for row in directory.running if row.session_id == who.session_id), None)
    stored = data.get('planLast')
    last: int = stored if isinstance(stored, int) else 0
    number = 1 + max([last, *(int(entry['id'][1:]) for entry in items if entry['id'][1:].isdigit())])
    items.insert(len(items) if at is None else at, {
        'id': f'p{number}', 'sessionId': who.session_id, 'name': who.name, 'count': count, 'tasks': line,
        'state': 'pending', 'at': _stamp(now), 'pid': record.pid if record is not None else None,
        'procStart': str(record.proc_start) if record is not None and record.proc_start else None,
        **({'by': chat} if chat is not None else {})})
    _save_coordinator(caller, {**data, 'plan': items, 'planLast': number}, f'add p{number}', now)
    place = '' if at is None else f' before {before}'
    print(f'Added p{number}{place}: {who.shown}, {count} task{"s" if count > 1 else ""}: {line}.')
    if chat is not None:
        outcome(DONE, f'p{number}')
        once_saved(lambda: _say_after_add(root, env, now, caller.root, f'p{number}', count, len(numbers)))
    once_saved(lambda: print_decision_count(caller.root, env, _grant_words(caller.root, line)))  # final review I1
    return 0
