"""An open, idle Claude chat starts by itself on what a coordinator outside Claude gave it: the file whose time its own mod
watches, and `wake --json`, that mod's question. What waits is judged by `go`'s own answer, and a start is `go`'s to write:
here a claim alone. Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import json
import math
import os
import stat
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import sessions_coordination as coordination
import sessions_halt as halts
import sessions_msg_store as msg_store
import sessions_msg_unread as msg_unread
import sessions_role_store as roles
import sessions_store as store
from sessions_ask_items import asks_holding, asks_on_user, stuck_on_user
from sessions_base import _parse_moment, _parse_stamp, _stamp, ACTIVE_MINUTES, DATABASE, process_state, Record, Refusal, State
from sessions_coordination import clearance, CoordinatorRecord, Grant, record_from
from sessions_day import _spoken
from sessions_directory import _mine, _session_caller, Caller, MergedTab
from sessions_files import (
    _own_key, _reading, _whole_id, _writing, limits_in, load_session_files, once_saved, SessionFile, Start)
from sessions_go import _granted_jobs, cleared_work, GoFacts
from sessions_mode import AUTONOMOUS, read_mode
from sessions_outside_rows import harness_of
from sessions_park import park_of
from sessions_role_store import COORDINATOR
from sessions_seat_silent import is_held_by_limit
from sessions_store import classified, Connection

StateOf = Callable[[int, 'int | None'], State]
Answer = tuple['dict[str, object] | None', 'int | None']  # what waits, and the seconds to the next look
FOLDER = 'wakes'  # beside the store, a file for each conversation: its time alone says "ask". It decides nothing
STAMP_KEPT_SECONDS = 24 * 60 * 60
JOBS_MOST = 9
# What ends without the coordinator: the work waits on. Any other answer of `go` leaves nothing for a wake to start
PASSING = ('held', 'parked', 'paused', 'share_spent', 'day_not_open')
TO_START = ('cleared', 'triage_first')  # triage stands where a start would: the chat's own `go` tells it so, nothing else does

WOKEN = 'woken'  # the claim: a msg_log action, under the chat's row
WORK, MESSAGE = 'work', 'message'
CLAIMS_PER_HOUR = 6  # mods/coordinator/hooks/wakelook.ts has the same bound for its own submits
CLAIMS_PER_KEY = 2
MESSAGES_IN_A_ROW = 3  # two chats that thank each other end there
AGAIN_SECONDS = 600  # a prompt that never became a turn is given once more; and no look waits longer
KEPT_SECONDS = 1800  # how long a claim whose prompt the chat was not free for can still be judged again; wakelook.ts has it too
AHEAD_SECONDS = 60
BUSY_SECONDS = 60  # a turn runs in the chat, or a dialog of it is open
BUSY_STATUSES = ('busy', 'waiting')  # of Claude Code's record: its mod, reloaded in the middle of a turn, knows of none
LATER_SECONDS = 300  # where the end of what holds is not known


@dataclass(frozen=True)
class Work:
    """A grant that waits. `jobs`: those to start now, in its order; none: a task with no job, or all of it is `held`."""
    granted: str
    named: tuple[int, ...]  # every job the grant names
    jobs: tuple[int, ...] = ()
    is_held: bool = False
    closed: str = ''  # when the last of `named` was closed: a step taken


def work_waiting(conn: Connection, root: Path, env: Mapping[str, str], now: datetime, caller: Caller,
                 mine: SessionFile | None, state_of: StateOf) -> tuple[GoFacts, Work | None]:
    """What a grant from outside Claude lets the caller start. Judged by who gave it, not by who holds the seat now. Nothing
    while a job it started under this grant is open: a turn that ended half-way through it would be told to start the next."""
    facts, answers = cleared_work(root, env, now, caller, mine, state_of)
    grant = facts.grant
    if grant is None or not _is_giver_known(conn, grant) or not clearance(grant, facts.starts):
        return facts, None
    begun = begun_jobs(conn, grant, facts.starts)
    if begun.is_open or not begun.is_known:
        return facts, None
    named, _, closed = _named_jobs(conn, grant)
    kinds = {job: answer.kind for job, answer in answers.items()}
    if any(kind in TO_START for kind in kinds.values()):
        jobs = tuple(job for job, kind in kinds.items() if kind in TO_START and job is not None)
        return facts, Work(grant.granted, named, jobs[:JOBS_MOST], closed=closed)
    is_held = any(kind in PASSING for kind in kinds.values())
    return facts, Work(grant.granted, named, is_held=True, closed=closed) if is_held else None


def _named_jobs(conn: Connection, grant: Grant) -> tuple[tuple[int, ...], tuple[int, ...], str]:
    """The jobs a grant names, those of them still open, and when the last of the others was closed: a step taken."""
    named = tuple(_granted_jobs(grant))
    rows = [job for number in named if (job := store.job(conn, number)) is not None]
    return (named, tuple(job['id'] for job in rows if job['closed_at'] is None),
            max((job['closed_at'] for job in rows if job['closed_at'] is not None), default=''))


@dataclass(frozen=True)
class Begun:
    """What a chat started of a grant. `is_open`: the jobs not closed yet. `is_known`: every start of it names a job that is
    there; else the rest cannot be told."""
    is_open: tuple[int, ...]
    is_known: bool


def begun_jobs(conn: Connection, grant: Grant, starts: Iterable[Start]) -> Begun:
    """By the starts under that grant, and since it those of its jobs that another chat waited for: these spend no clearance,
    but their job is under way. An older start has its job's title alone."""
    named = {number: job for number in _granted_jobs(grant) if (job := store.job(conn, number)) is not None}
    left, is_known = list[int](), True
    for start in starts:
        is_under = start.by == 'grant' and start.grant == grant.granted
        if not is_under and not (start.by == 'wait' and start.at >= grant.granted):
            continue
        jobs = [store.job(conn, start.job)] if start.job is not None else [
            job for job in named.values() if job['title'] == start.task]
        if is_under and not all(jobs or [None]):
            is_known = False
        left += [job['id'] for job in jobs if job is not None and job['closed_at'] is None and (is_under or job['id'] in named)]
    return Begun(tuple(dict.fromkeys(left)), is_known)


def _is_giver_known(conn: Connection, grant: Grant) -> bool:
    return (bool(grant.giver) and _parse_stamp(grant.granted) is not None
            and not msg_store.is_shut_out(conn, grant.giver, grant.granted))


def messages_waiting(conn: Connection, row: int) -> list[msg_store.Message]:
    """The uncollected messages of a coordinator outside Claude to that chat or a role it holds, oldest first."""
    member = str(row)
    held = msg_unread.held_roles(conn, member, row)
    return [message for message in msg_store.uncollected(conn, [member], held, -1)  # SQLite: a negative LIMIT is none
            if message.from_member != member and _wakes(conn, message)]


def _wakes(conn: Connection, message: msg_store.Message) -> bool:
    return (msg_unread.is_from_seat(conn, message.from_member, message.id) and not msg_unread.is_quiet(conn, message)
            and not msg_store.is_shut_out(conn, message.from_member, message.created_at))


# -- what holds a wake: seconds until the next look; None: nothing does ------------------------------------------------

@dataclass(frozen=True)
class Hold:
    seconds: int
    end: str = ''  # what ends it, in fixed words for the coordinator; '': not said


ANSWERED = Hold(LATER_SECONDS, 'the user has answered there')


def _seconds(until: datetime | None, now: datetime) -> int:
    left = math.ceil((until - now).total_seconds()) if until is not None else LATER_SECONDS
    return min(max(left, 1), AGAIN_SECONDS)


def _hold(conn: Connection, root: Path, env: Mapping[str, str], coordinator: CoordinatorRecord | None,
          file: SessionFile | None, conversation: str, now: datetime, record: Record | None = None) -> Hold | None:
    """For work and messages alike: the user's stop, a pause, a chat that waits on the user, a park, a limit; with its own
    record, a turn that runs."""
    if halts.standing_in(conn) is not None:
        return Hold(LATER_SECONDS)
    day = coordinator.day if coordinator is not None else None
    if day is not None and day.paused_at(now):
        return Hold(_seconds(_parse_stamp(day.paused_until), now), 'the pause ends')
    if file is not None and (any(item.turn for item in asks_on_user(file.asks)) or stuck_on_user(file.status, file.asks)):
        return ANSWERED
    park = park_of(coordinator, conversation, file, now)
    if park is not None:
        return Hold(_seconds(park.until, now))
    limits = limits_in(conn)
    for own in dict.fromkeys((conversation, file.session_id if file is not None else conversation)):
        until = _parse_moment(limits.get(own))
        if until is not None and until > now and is_held_by_limit(conn, root, own, env, now):
            return Hold(_seconds(until, now), 'its limit ends')
    return Hold(BUSY_SECONDS) if record is not None and record.status in BUSY_STATUSES else None


def _work_hold(project: Path, work: Work, file: SessionFile | None, now: datetime) -> int | None:
    if work.is_held:
        return LATER_SECONDS
    if file is not None and asks_holding(file.asks, work.named, read_mode(project) == AUTONOMOUS):
        return LATER_SECONDS
    spoken = _spoken(file, now)
    return _seconds(spoken + timedelta(minutes=ACTIVE_MINUTES), now) if spoken is not None else None


# -- the claims --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Claim:
    at: datetime
    keys: tuple[str, ...]
    kind: str


@dataclass(frozen=True)
class Acts:
    """What a chat did through Sinter, newest each."""
    last: datetime | None  # a start, a status line, a message sent or collected
    freed: datetime | None  # a start, or a prompt the user typed: messages in a row are counted from it


def _claims(conn: Connection, row: int, now: datetime) -> list[Claim]:
    """The chat's own, by its row, so a /clear frees nothing; oldest first. One stamped in the future counts for nothing, up
    to a minute ahead as made now: a second window's command that started later may have had the store first. One that
    cannot be read still counts for the hour."""
    with classified(conn.path):
        rows = conn.execute('SELECT at, detail FROM msg_log WHERE member_id = ? AND action = ? ORDER BY at, rowid',
                            (str(row), WOKEN)).fetchall()
    claims = []
    for at, detail in rows:
        moment = _parse_stamp(str(at))
        if moment is None or moment > now + timedelta(seconds=AHEAD_SECONDS):
            continue
        try:
            said = json.loads(detail)
        except (TypeError, ValueError):
            said = None
        keys = said.get('keys') if isinstance(said, dict) else None
        claims.append(Claim(min(moment, now), tuple(map(str, keys)) if isinstance(keys, list) else (),
                            str(said.get('kind')) if isinstance(said, dict) else MESSAGE))
    return claims


def _work_key(work: Work) -> str:
    """One wake for each step of a grant."""
    return f'granted {work.granted}' + (f' {work.closed}' if work.closed else '')  # a job closed anew: a new step


def _message_key(message_id: int) -> str:
    return f'm{message_id}'


def _kept_keys(claims: list[Claim], now: datetime) -> tuple[str, ...]:
    """What the newest claim stands for, while it can be given late."""
    return claims[-1].keys if claims and now - claims[-1].at < timedelta(seconds=KEPT_SECONDS) else ()


def _acts(conn: Connection, row: int, file: SessionFile | None) -> Acts:
    start = max((at for each in (file.starts if file is not None else ()) if (at := _parse_stamp(each.at)) is not None),
                default=None)
    status = _parse_stamp(file.status.at) if file is not None and file.status is not None else None
    typed = _parse_stamp(file.spoken_at) if file is not None and file.spoken_at else None
    return Acts(max(filter(None, (start, status, _parse_moment(msg_store.last_use(conn, str(row))))), default=None),
                max(filter(None, (start, typed)), default=None))


def _wait_for(claims: Iterable[Claim], key: str, acts: Acts, now: datetime) -> int | None:
    """0: this may be claimed now; None: it never may again; else the seconds until it may be."""
    earlier = [claim.at for claim in claims if key in claim.keys]
    if not earlier:
        return 0
    if len(earlier) >= CLAIMS_PER_KEY or acts.last is not None and acts.last > earlier[-1]:
        return None
    due = earlier[-1] + timedelta(seconds=AGAIN_SECONDS)
    return 0 if due <= now else _seconds(due, now)


@dataclass(frozen=True)
class Spent:
    jobs: tuple[int, ...]  # the grant's open ones, in its order; none: a task with no job


def wake_spent(conn: Connection, row: int, grant: Grant, file: SessionFile, now: datetime) -> Spent | None:
    """A chat that was woken for this step of its grant, began nothing, and is not woken for it again."""
    begun = begun_jobs(conn, grant, file.starts)
    if not _is_giver_known(conn, grant) or not clearance(grant, file.starts) or begun.is_open or not begun.is_known:
        return None
    named, left, closed = _named_jobs(conn, grant)
    key = _work_key(Work(grant.granted, named, closed=closed))
    claims = [claim for claim in _claims(conn, row, now) if key in claim.keys]
    age = (now - claims[-1].at).total_seconds() if claims else 0
    # past KEPT_SECONDS its window's mod never asked again, though it may
    if age < AGAIN_SECONDS or named and not left or (
            age <= KEPT_SECONDS and _wait_for(claims, key, _acts(conn, row, file), now) is not None):
        return None
    return Spent(left)


def _is_answered_enough(claims: Iterable[Claim], acts: Acts) -> bool:
    return sum(claim.kind != WORK and (acts.freed is None or claim.at > acts.freed) for claim in claims) >= MESSAGES_IN_A_ROW


def _hour_full(claims: list[Claim], now: datetime) -> int | None:
    hour = timedelta(hours=1)
    recent = [claim.at for claim in claims if now - claim.at < hour]
    return _seconds(recent[-CLAIMS_PER_HOUR] + hour, now) if len(recent) >= CLAIMS_PER_HOUR else None


# -- the mod's question ------------------------------------------------------------------------------------------------

def run_wake(root: Path, env: Mapping[str, str], now: datetime, is_kept: bool = False, state_of: StateOf = process_state) -> int:
    """`wake --json`, by the chat's own mod while the chat is idle: what waits for this chat, claimed in the same write, or
    null; and in how many seconds to ask again. It names job numbers alone: no text of anybody goes into the prompt.
    `is_kept`: the chat went on while the last claim was made and saw no prompt: that claim judged anew, nothing written."""
    wake, again = _own_look(root, env, now, is_kept, state_of)
    print(json.dumps({'wake': wake, 'again': again}))
    return 0


def _own_look(root: Path, env: Mapping[str, str], now: datetime, is_kept: bool, state_of: StateOf) -> Answer:
    if coordination.NESTED():  # a Claude another tool started. An answer, or its mod would ask again without end
        return None, None
    try:
        caller = _session_caller(root, env)  # every read and the claim are one write from here
    except MergedTab:  # as above
        return None, None
    mine, _ = _mine(caller, load_session_files(caller.root))
    with _writing(caller.root) as conn:
        return _look(conn, root, env, now, caller, mine, state_of, is_kept)


def _look(conn: Connection, root: Path, env: Mapping[str, str], now: datetime, caller: Caller, mine: SessionFile | None,
          state_of: StateOf, is_kept: bool) -> Answer:
    row = _own_key(conn, caller, mine, make=False)
    facts, work = work_waiting(conn, root, env, now, caller, mine, state_of)
    messages = messages_waiting(conn, row) if row is not None else []
    claims, acts = (_claims(conn, row, now), _acts(conn, row, mine)) if row is not None else ([], Acts(None, None))
    if is_kept:  # by the claim alone: what the chat did since is no sign that it saw the prompt
        keys = _kept_keys(claims, now)
        work = work if work is not None and _work_key(work) in keys else None
        messages = messages if messages and _message_key(messages[-1].id) in keys else []
    if (work is None and not messages or facts.is_coordinator
            or row is not None and COORDINATOR in msg_unread.held_roles(conn, str(row), row)):
        return None, None
    hold = _hold(conn, root, env, facts.coordinator, mine, caller.session_id, now, caller.own)
    if hold is not None:
        return None, hold.seconds
    asked: list[tuple[str, str, int | None]] = []  # kind, key, _wait_for's answer
    if work is not None:
        key, held = _work_key(work), _work_hold(caller.root, work, mine, now)
        if is_kept and held is not None:
            return None, held  # one claim, one prompt: given the message alone, the chat would act, and never be woken for the work
        asked.append((WORK, key, held if held is not None else 0 if is_kept else _wait_for(claims, key, acts, now)))
    if messages:
        key = _message_key(messages[-1].id)
        wait = 0 if is_kept else _wait_for(claims, key, acts, now)
        if not is_kept and wait is not None and _is_answered_enough(claims, acts):
            wait = AGAIN_SECONDS  # the user may type there, which frees it, and it still waits
        asked.append((MESSAGE, key, wait))
    due = [(kind, key) for kind, key, wait in asked if wait == 0]
    if not due:
        return None, min((wait for *_, wait in asked if wait is not None), default=None)
    full = _hour_full(claims, now) if not is_kept else None
    if full is not None:
        return None, full
    kind = due[0][0]  # both wait: work, and the message counts as told: its text says to read the inbox
    if not is_kept:
        row = _own_key(conn, caller, mine) if row is None else row
        msg_store.log(conn, _stamp(now), str(row), WOKEN, {'keys': [key for _, key in due], 'kind': kind})
    return {'kind': kind, 'jobs': list(work.jobs) if work is not None and kind == WORK else []}, min(
        [AGAIN_SECONDS, *(wait for *_, wait in asked if wait)])  # work that is held beside a message may start sooner


# -- the file whose time the mod watches -------------------------------------------------------------------------------

def touch(project: Path, conversations: Collection[str]) -> bool:
    """After the commit: makes those chats ask. False: at least one could not be told. Nothing through a link: the folder
    lies where a repository may have put one."""
    folder = (project / DATABASE).with_name(FOLDER)
    try:
        folder.mkdir(exist_ok=True)
        if not conversations or not _is_plain(folder, stat.S_ISDIR):
            return False
        is_told = True
        for name in conversations:
            path = folder / name
            if not _whole_id(name) or os.path.lexists(path) and not _is_plain(path, stat.S_ISREG):
                is_told = False
            else:
                path.touch()
        with contextlib.suppress(OSError):  # the chats are told by now; another command may clean the same file
            _clean(folder, set(conversations))
        return is_told
    except OSError:
        return False


def job_closed(conn: Connection, owner: int, pacing: Mapping[str, object]) -> None:
    """In the write that closes a job of chat `owner`: after it, that chat looks for the next job of its grant from outside
    Claude, where one is left. `pacing`: the coordinator's record."""
    from sessions_role_work import _of_source, tasks_left  # call time: it sits above this part
    grants, is_its = pacing.get('grants'), _of_source(conn, owner)
    given = {key for key, grant in (grants.items() if isinstance(grants, dict) else ()) if isinstance(grant, dict)
             and grant.get('giver') and harness_of(key) is None and is_its(key, grant) and tasks_left(conn, owner, grant)}
    if given:
        names, project = given | {store.conversation_of(conn, owner) or ''} - {''}, project_of(conn)

        def tell() -> None:
            touch(project, names)
        store.after_commit(conn, tell)


def project_of(conn: Connection) -> Path:
    """The project whose store that is."""
    return conn.path.parents[len(Path(DATABASE).parts) - 1]


def _is_plain(path: Path, is_kind: Callable[[int], bool]) -> bool:
    """That kind, and on Windows no reparse point (a junction too)."""
    info = os.lstat(path)
    return is_kind(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400


def _clean(folder: Path, kept: Collection[str]) -> None:
    """Files of chats told long ago, theirs by name and still empty: a chat asks once by itself when it opens."""
    for name in os.listdir(folder):
        path = folder / name
        if (name not in kept and _whole_id(name) and _is_plain(path, stat.S_ISREG)
                and (info := os.lstat(path)).st_size == 0 and time.time() - info.st_mtime > STAMP_KEPT_SECONDS):
            path.unlink(missing_ok=True)


def conversations_of(conn: Connection, row: int, records: list[Record] | None, state_of: StateOf) -> tuple[set[str], bool]:
    """The ids that chat's mod may look under, and whether the chat runs. After a /clear its row has the old one until the
    chat writes again."""
    from sessions_role_seat import claude_record  # call time: it sits above this part
    record = claude_record(conn, str(row), records, state_of) if records is not None else None
    return {found for found in (store.conversation_of(conn, row), record.session_id if record is not None else None)
            if found}, record is not None


def _reader(conn: Connection, to_member: str | None, to_role: str | None) -> int | None:
    """The row of the Claude chat that reads such a message now; None: none does."""
    seat = roles.binding(conn, to_role) if to_role is not None else None
    member = to_member or (seat.holder if seat is not None else None) or ''
    conversation = store.conversation_of(conn, int(member)) if member.isdecimal() else None
    return int(member) if conversation and harness_of(conversation) is None else None  # a Claude chat's names no harness


def _machine(root: Path, project: Path) -> tuple[list[Record] | None, StateOf]:
    from sessions_coordinator_gate import machine_view  # call time: it sits above this part
    try:
        caller, state_of = machine_view(root, project)
    except Refusal:  # which chats run cannot be told
        return None, process_state
    return caller.every_record, state_of


@dataclass(frozen=True)
class Told:
    """What a grant came to, for the words of its answer."""
    is_told: bool
    row: int | None
    started: tuple[int, ...]  # the open jobs it names, where that chat started each of them already: nothing to wake it for
    end: str  # Hold's; '': nothing holds the wake, or not said


def grant_told(root: Path, env: Mapping[str, str], project: Path, conversation: str, file: SessionFile | None,
               now: datetime) -> Told:
    """After the commit of a grant: its chat, `file` its record, is told to look."""
    records, state_of = _machine(root, project)
    with _reading(project) as conn:
        if conn is None:
            return Told(False, None, (), '')
        row = next((key for each in (file.session_id if file is not None else '', conversation)
                    if each and (key := store.key_of(conn, each)) is not None), None)
        names = conversations_of(conn, row, records, state_of)[0] if row is not None else set()
        is_told = touch(project, names | {conversation})  # before the rest, which only chooses the words
        pacing = record_from(store.read_coordinator(conn))
        hold = _hold(conn, root, env, pacing, file, conversation, now)
        started = _started(conn, pacing, conversation, file)
    return Told(is_told, row, started, hold.end if hold is not None else '')


def _started(conn: Connection, pacing: CoordinatorRecord | None, conversation: str, file: SessionFile | None) -> tuple[int, ...]:
    """The open jobs of that chat's grant, where it started every one of them today: `go` answers each with `started`."""
    grant = next((each for each in pacing.grants if each.session_id == conversation), None) if pacing is not None else None
    if grant is None or pacing is None or pacing.day is None or file is None:
        return ()
    found = [store.job(conn, number) for number in _granted_jobs(grant)]
    jobs = {job['id']: job['title'] for job in found if job is not None and job['closed_at'] is None}
    begun = {start.task for start in file.starts if start.day == pacing.day.id}
    return tuple(jobs) if begun.issuperset(jobs.values()) else ()


def message_sent(root: Path, env: Mapping[str, str], project: Path, message_id: int, now: datetime) -> bool:
    """After the commit of a message with the mark: its reader is told to look. True: that chat runs, and nothing the store
    knows of keeps its own window from waking it once it is idle."""
    records, state_of = _machine(root, project)
    with _reading(project) as conn:
        message = msg_store.message(conn, message_id) if conn is not None else None
        row = _reader(conn, message.to_member, message.to_role) if conn is not None and message is not None else None
        if conn is None or row is None:
            return False
        names, is_open = conversations_of(conn, row, records, state_of)
        conversation = store.conversation_of(conn, row) or ''
        file = load_session_files(project).get(conversation)
        claims, acts = _claims(conn, row, now), _acts(conn, row, file)
        may_wake = (is_open and _hold(conn, root, env, record_from(store.read_coordinator(conn)), file, conversation, now) is None
                    and _wait_for(claims, _message_key(message.id), acts, now) is not None
                    and _hour_full(claims, now) is None and not _is_answered_enough(claims, acts))
    return touch(project, names) and may_wake


def halt_ended(root: Path, project: Path) -> None:
    """After the commit that ends the user's stop: the chats something waits for look at once."""
    def tell() -> None:
        records, state_of = _machine(root, project)
        with _reading(project) as conn:
            if conn is None:
                return
            pacing = record_from(store.read_coordinator(conn))
            given = {grant.session_id for grant in (pacing.grants if pacing is not None else ()) if grant.giver}
            rows = {store.key_of(conn, conversation) for conversation in given} | {
                _reader(conn, *to) for to in msg_unread.from_seat_unread(conn)}
            names = given.union(*(conversations_of(conn, row, records, state_of)[0] for row in rows if row is not None))
        if names:
            touch(project, names)

    once_saved(tell)
