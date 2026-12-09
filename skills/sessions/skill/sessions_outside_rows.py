"""Outside rows, the board's third class beside running and closed Claude sessions (AG spec D2, Pi sessions spec D1):
a bound row of a harness outside Claude Code (Antigravity `ag-`, Pi `pi-`), the state its hook writes, busy or quiet
by its age, a project's bound rows, the listing's cells, Pi sessions' month cost. Per-harness constants (busy stale,
state folder) live here. Part of sessions.py, one module per area. Imports only base, files, store, state,
outside_hook_core and outside_hook_process: sessions_directory imports this at top; sessions_ag_rows (the old name)
re-exports it, and sessions_ag (which imports sessions_directory) re-exports AG_PREFIX from there."""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

import outside_hook_core as core
import sessions_store as store
from outside_hook_core import PI_PREFIX
from outside_hook_process import PID_MOST
from sessions_base import _age, AG_PREFIX, _one_line, _parse_moment, _real, Refusal, _stamp, STUCK_ON_WORDS
from sessions_files import load_session_files, _reading, SessionFile
from sessions_state import env_value, state_dir

AG = 'antigravity'  # harness names, by row id prefix
PI = 'pi'
HARNESS_PREFIX = {AG_PREFIX: AG, PI_PREFIX: PI}
PI_HARNESS = 'pi:'  # a Pi row's name: pi:<role>
AG_BUSY_STALE_S = 1800  # spec D2 proposal: busy only while seenAt is newer; a long run_command sends no hook event
PI_BUSY_STALE_S = AG_BUSY_STALE_S  # Pi spec D1 proposal: AG's
BUSY_STALE_S = {AG: AG_BUSY_STALE_S, PI: PI_BUSY_STALE_S}
STATE_ENV = 'SINTER_AG_STATE'  # the chat state folder, for tests and a moved install; else under ~/.gemini
OUTSIDE = '(outside, unverified)'  # before a status an Antigravity chat wrote itself
MODEL_MAX = 80  # a Pi state's `model` shown so far (B-M1: outside text; Pi's provider/id is far shorter)
NEVER_SEEN = 'never seen'
NO_EXTENSION_SHOWN = '(no extension: restart Pi)'  # a Pi row's state cell while no_extension_shown (spec D5)
AG_TARGET = ('{name} is an Antigravity chat: this verb acts on Claude Code sessions only. Reach it with grant, queue, '
             'send --to external:{name}, or external release.')
PI_TARGET = ('{name} is a Pi session: this verb acts on Claude Code sessions only. Reach it with grant, queue, '
             'send --to external:{name}, or external release.')
TARGET = {AG: AG_TARGET, PI: PI_TARGET}  # a Claude-only verb naming an outside row: refused so (Pi spec D1)
AG_KIND = 'antigravity'  # a stand-in Row's kind (sessions_directory.outside_stand_ins): no record, beside running
PI_KIND = 'pi'
KIND = {AG: AG_KIND, PI: PI_KIND}
OUTSIDE_KINDS = (AG_KIND, PI_KIND)
AG_HEADING = 'Antigravity ({count}, outside Claude Code: grant, queue, send --to external:<name>):'
PI_HEADING = 'Pi sessions ({count}, outside Claude Code: grant, queue, send --to external:<name>):'
PI_SESSIONS_MONTH = 'Pi sessions this month, by provider (shown only: never in worker spend or caps):'  # D8, Q2
# spec D4: no message to send it; its next model call (the user's next message, or later in a turn) reads its backlog
GRANT_AG_LINE = '{name} is cleared for {what}: {line}. An Antigravity chat: it sees it at its next turn.'
GRANT_PI_LINE = '{name} is cleared for {what}: {line}. Its Pi session is not running: it sees it when it next runs.'
GRANT_PI_AWAKE = ('{name} is cleared for {what}: {line}. A Pi session: it starts at once if idle, else at its next '
                  'turn.')  # Pi spec D4 [m5]: busy or seen lately, its wake written (sessions_wake_file)
GRANT_LINE = {AG: GRANT_AG_LINE, PI: GRANT_PI_LINE}
_SPAN_BASE = datetime(2000, 1, 1, tzinfo=timezone.utc)  # any moment: _age's units for a span
SEEN_GRACE = timedelta(minutes=1)  # a seenAt this far ahead of now is a clock a little ahead; further: never seen
STATE_LOCK_WAIT_S = 2.0  # sessions.py's wait for a Pi state file's lock (T1b-M1): a verb may wait longer than a hook
STATE_LOCKED = ('The Pi state file {path} stays locked (its hook is writing, or a lock was left behind): nothing '
                'changed; run the command again.')
STATE_UNWRITTEN = ("The Pi state file {path} could not be written (missing, damaged, or another project's): nothing "
                   'changed; start Pi in this project again, then run the command again.')


@dataclasses.dataclass(frozen=True)
class Bound:
    """A Pi row's state `bound` (plan R5): the name it holds, its own worktree."""
    name: str
    tree: str | None


@dataclasses.dataclass(frozen=True)
class ChatState:
    """What the hook last wrote for one row in this project: None, None, False when nothing readable is there. Pi's
    hook writes the rest (spec D1, D8); an AG chat's state leaves them None."""
    project: str | None
    seen_at: str | None
    busy: bool
    model: str | None = None  # Pi's provider/id, as written: outside text
    cost_today: float | None = None  # USD on the day row_state was asked for; None: no cost kept, or no day asked
    extension_seen: str | None = None  # extensionSeenAt: the Pi extension has run (join needs it, plan R4)
    bound: Bound | None = None
    successor: str | None = None  # the row id the old runtime's shutdown named (spec D3): its takeover's mark
    ended_at: str | None = None  # endedAt: that shutdown
    extension_mark: str | None = None  # extensionMark: sha256 of the extension's env mark its hook last saw (D5)
    no_extension_at: str | None = None  # noExtensionAt: sessions.py refused a caller without that mark (D5)
    processes: tuple[tuple[int, int | None, str | None], ...] | None = None  # (pid, start, view) (D4); None: unread


UNSEEN = ChatState(None, None, False)


@dataclasses.dataclass(frozen=True)
class AgRow:
    """A bound Antigravity row (named: running until j218 brings unreachable)."""
    name: str
    session_id: str
    status: str | None  # its own doing line, one line, sanitised; None when it set none
    seen_at: str | None
    busy: bool  # busy_now
    quiet: timedelta | None  # quiet_for
    open: int  # its open jobs
    stuck: str | None = None  # its own stuck line, one line, sanitised; None when it set none
    stuck_on: str = ''  # with stuck, as kept: user, blocked, or the conversation id it waits on
    stuck_on_name: str = ''  # stuck_on as shown: user, blocked, or that row's name


@dataclasses.dataclass(frozen=True)
class OutsideRow(AgRow):
    """A bound outside row, any harness: AgRow + what a Pi row's state adds (None for an AG chat)."""
    model: str | None = None  # one line, sanitised
    cost_today: float | None = None
    ended_at: str | None = None  # the state's endedAt: the runtime's clean end (ended_since_seen)
    no_extension: bool = False  # no_extension_shown: a caller without the extension's mark was refused since its start


def ended_since_seen(ended_at: str | None, seen_at: str | None) -> bool:
    """A runtime ended cleanly and not seen since: `endedAt` a moment not before the last `seenAt` (the hook's `end`
    may stamp both in one write, the same second). A stamp present but not a moment: False."""
    ended, seen = _parse_moment(ended_at), _parse_moment(seen_at)
    return ended is not None and (seen_at is None or (seen is not None and ended >= seen))


def harness_of(row_id: str) -> str | None:
    """The harness an outside row's id names by its prefix (HARNESS_PREFIX); None: a Claude conversation id (a UUID:
    never such a prefix) or a bare `pi-`. A bare `ag-` stays AG's, as is_ag always read it (AG byte-equal)."""
    return next((harness for prefix, harness in HARNESS_PREFIX.items()
                 if row_id.startswith(prefix) and (len(row_id) > len(prefix) or harness == AG)), None)


def is_outside(row_id: str) -> bool:
    return harness_of(row_id) is not None


def is_ag(session_id: str) -> bool:
    """An Antigravity row's id (a Claude conversation id is a UUID: never this prefix)."""
    return session_id.startswith(AG_PREFIX)


def outside_target(row_id: str, name: str | None) -> str | None:
    """The refusal a Claude-only verb gives naming this outside row (TARGET); None: not an outside row."""
    harness = harness_of(row_id)
    return TARGET[harness].format(name=name) if harness is not None else None


def outside_grant_line(row_id: str, name: str | None, what: str, line: str) -> str | None:
    """grant's line for an outside row (GRANT_LINE): no handover to send; None: not an outside row."""
    harness = harness_of(row_id)
    return GRANT_LINE[harness].format(name=name, what=what, line=line) if harness is not None else None


def ag_state_dir(env: Mapping[str, str]) -> Path:
    given = env_value(env, 'AG_STATE')  # STATE_ENV names it in full
    return Path(given) if given else state_dir(Path.home() / '.gemini') / 'antigravity'


def state_folder(harness: str, env: Mapping[str, str]) -> Path:
    """The harness's state folder: AG's chat state, else {pi_state} (outside_hook_core.pi_state_dir, kept equal to
    sessions_pi_state.state_dir)."""
    return ag_state_dir(env) if harness == AG else core.pi_state_dir(env)


def _state_path(folder: Path, row_id: str) -> Path | None:
    """A Pi row's `sessions/<row id>.json` (None: no row id); any other id AG's `chats/<row_id>.json`."""
    if harness_of(row_id) != PI:
        return folder / 'chats' / f'{row_id}.json'
    try:
        return core.state_file(folder, row_id)
    except ValueError:
        return None


def row_state(folder: Path, row_id: str, project: Path, today: str | None = None) -> ChatState:
    """The row's state file: its `project`, `seenAt`, `busy`; Pi's model, cost on `today` (a COST_DAY_FORMAT day),
    extensionSeenAt, bound, successor, endedAt, extensionMark, noExtensionAt, processes (_processes_from). Missing,
    damaged, or another project's (spec m1): UNSEEN. A value of the wrong kind: as absent."""
    path = _state_path(folder, row_id)
    try:
        data = json.loads(path.read_text(encoding='utf-8')) if path is not None else None
    except (OSError, ValueError):
        return UNSEEN
    return _state_from(data, project, today)


def ours(data: dict, project: Path) -> bool:
    """Whether a state's `project` names `project`: both as real paths (A-M8: the hook writes its realpath; a caller
    may reach the folder through a junction, subst drive or 8.3 name). Not a path: False."""
    written = data.get(core.KEY_PROJECT)
    if not isinstance(written, str):
        return False
    try:
        return written == str(project) or _real(Path(written)) == _real(project)
    except (OSError, ValueError):
        return False


def _state_from(data: object, project: Path, today: str | None) -> ChatState:
    """row_state's reading of a state file's parsed text."""
    if not isinstance(data, dict) or not ours(data, project):
        return UNSEEN
    seen, model, extension, successor, ended, mark, refused = (
        value if isinstance(value, str) else None for value in (data.get(key) for key in (
            core.KEY_SEEN_AT, core.KEY_MODEL, core.KEY_EXTENSION_SEEN_AT, core.KEY_SUCCESSOR, core.KEY_ENDED_AT,
            core.KEY_EXTENSION_MARK, core.KEY_NO_EXTENSION_AT)))
    bound = data.get(core.KEY_BOUND)
    tree = bound.get(core.BOUND_TREE) if isinstance(bound, dict) else None
    return ChatState(data[core.KEY_PROJECT], seen, data.get(core.KEY_BUSY) is True, model=model,
                     cost_today=_cost_on(data, today), extension_seen=extension,
                     bound=Bound(bound[core.BOUND_NAME], tree if isinstance(tree, str) else None)
                     if isinstance(bound, dict) and isinstance(bound.get(core.BOUND_NAME), str) else None,
                     successor=successor, ended_at=ended, extension_mark=mark, no_extension_at=refused,
                     processes=_processes_from(data.get(core.KEY_PROCESSES)))


def _processes_from(value: object) -> tuple[tuple[int, int | None, str | None], ...] | None:
    """A state's `processes` (stage 2 spec D4, D5 M3) as (pid, start, view). No list, or any entry not the hook's
    shape (a dict; pid an int 1..PID_MOST, never a bool; start an int or null, present; view text, absent = None:
    unknown): None, as absent, so a takeover reads the row live."""
    if not isinstance(value, list):
        return None
    found = []
    for entry in value:
        if not isinstance(entry, dict):
            return None
        pid, start = entry.get(core.PROCESS_PID), entry.get(core.PROCESS_START, False)
        view = entry.get(core.PROCESS_VIEW)
        if type(pid) is not int or not 0 < pid <= PID_MOST or not (start is None or type(start) is int):
            return None
        if not (view is None or isinstance(view, str)):
            return None
        found.append((pid, start, view))
    return tuple(found)


def mark_state(folder: Path, row_id: str) -> tuple[bool, str | None]:
    """A Pi row's state as the D5 mark check reads it, whatever project it names (bare `external` runs before any
    project is told): (bound, extensionMark). Bound = a `bound` key of any shape; a file there but unreadable or
    damaged reads bound too (fails closed, as the hook's binding_unknown). Missing, not a row id: (False, None)."""
    try:
        path = core.state_file(folder, row_id)
    except ValueError:
        return False, None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return False, None
    except (OSError, ValueError, RecursionError):
        return True, None
    if not isinstance(data, dict):
        return True, None
    mark = data.get(core.KEY_EXTENSION_MARK)
    return core.KEY_BOUND in data, mark if isinstance(mark, str) else None


def record_no_extension(folder: Path, row_id: str, stamp: str) -> None:
    """noExtensionAt = `stamp` in the row's state file, under the core lock (STATE_LOCK_WAIT_S). Best effort: the
    refusal stands whether or not it is written (no file, lock held, write failed: nothing)."""
    try:
        path = core.state_file(folder, row_id)
        with core.locked(core.lock_file(path), STATE_LOCK_WAIT_S):
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                core.write_atomic(path, {**data, core.KEY_NO_EXTENSION_AT: stamp})
    except (core.LockBusy, OSError, ValueError):
        return


def no_extension_shown(state: ChatState) -> bool:
    """D5: the board marks the row while its last refusal for a missing mark is newer than the extension's last
    start (a start with the extension writes a newer extensionSeenAt)."""
    try:
        refused, seen = _parse_moment(state.no_extension_at), _parse_moment(state.extension_seen)
    except OverflowError:
        return False
    return refused is not None and (seen is None or refused > seen)


def write_bound(folder: Path, row_id: str, project: Path, bound: Bound | None,
                check: Callable[[ChatState], bool] | None = None) -> bool:
    """Plan R5: a Pi row's state `bound` set (join) or removed (leave, release), under the core lock with
    STATE_LOCK_WAIT_S. The lock refused, or a set that cannot be written -> Refusal: never a silent skip (T1b-M1).
    Removing from no file, another project's file or one without `bound`: nothing to do. `check` (a takeover's mark,
    review M5): the state as read under the lock fails it -> False, nothing written; else True."""
    path = core.state_file(folder, row_id)
    try:
        with core.locked(core.lock_file(path), STATE_LOCK_WAIT_S):
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                data = None
            if check is not None and not check(_state_from(data, project, None)):
                return False
            mine = isinstance(data, dict) and ours(data, project)
            if bound is None:
                if not mine or core.KEY_BOUND not in data:
                    return True
                data = {key: value for key, value in data.items() if key != core.KEY_BOUND}
            elif mine:
                data = {**data, core.KEY_BOUND: {core.BOUND_NAME: bound.name, core.BOUND_TREE: bound.tree}}
            else:
                raise Refusal(STATE_UNWRITTEN.format(path=path.as_posix()))
            if not core.write_atomic(path, data):
                raise Refusal(STATE_UNWRITTEN.format(path=path.as_posix()))
    except core.LockBusy:
        raise Refusal(STATE_LOCKED.format(path=path.as_posix())) from None
    return True


def chat_state(state_dir: Path, row_id: str, project: Path) -> ChatState:
    """An AG chat's `chats/<row_id>.json` (row_state)."""
    return row_state(state_dir, row_id, project)


def _kept_usd(value: object) -> float | None:
    """A cost as kept: a finite number, not below zero; else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _cost_on(data: dict, day: str | None) -> float | None:
    """USD the state's `cost.byDay` keeps for `day` (0.0: none that day); None: no day, no cost kept, or damaged."""
    cost = data.get(core.KEY_COST)
    by_day = cost.get(core.COST_BY_DAY) if isinstance(cost, dict) else None
    if day is None or not isinstance(by_day, dict):
        return None
    return _kept_usd(by_day.get(day, 0.0))


def _bounded(state: ChatState, now: datetime) -> ChatState:
    """B3a-M2: a seenAt out of datetime's range (OverflowError) or past now + SEEN_GRACE reads as never seen: else the
    listing crashes or the chat reads busy for good."""
    try:
        moment = _parse_moment(state.seen_at)
    except OverflowError:
        moment = None
    if state.seen_at is not None and (moment is None or moment > now + SEEN_GRACE):
        return dataclasses.replace(state, seen_at=None, busy=False)
    return state


def _seen_age(state: ChatState, now: datetime) -> timedelta | None:
    moment = _parse_moment(state.seen_at)
    return None if moment is None else max(now - moment, timedelta(0))


def busy_now(state: ChatState, now: datetime, stale_s: int = AG_BUSY_STALE_S) -> bool:
    """Busy, and seen within stale_s (the harness's BUSY_STALE_S)."""
    age = _seen_age(state, now)
    return state.busy and age is not None and age < timedelta(seconds=stale_s)


def quiet_for(state: ChatState, now: datetime, stale_s: int = AG_BUSY_STALE_S) -> timedelta | None:
    """How long since it was seen, once that is stale_s or more; None before, or never seen."""
    age = _seen_age(state, now)
    return age if age is not None and age >= timedelta(seconds=stale_s) else None


def seen_minutes(row: AgRow, now: datetime) -> int | None:
    """Whole minutes since the chat's hook last saw it (idle or quiet: the board's j78 line); None: never seen."""
    moment = _parse_moment(row.seen_at)
    return None if moment is None else int(max(now - moment, timedelta(0)).total_seconds() // 60)


def ag_rows(project: Path, env: Mapping[str, str], now: datetime,
            files: Mapping[str, SessionFile] | None = None) -> list[OutsideRow]:
    """The project's bound Antigravity rows, by name; `files`: its session files, read already."""
    return outside_rows(project, env, now, files, AG)


def outside_rows(project: Path, env: Mapping[str, str], now: datetime, files: Mapping[str, SessionFile] | None,
                 harness: str) -> list[OutsideRow]:
    """The project's bound rows of one harness, by name; `files`: its session files, read already."""
    files = load_session_files(project) if files is None else files
    bound = sorted((file for sid, file in files.items() if harness_of(sid) == harness and file.name),
                   key=lambda file: (file.name or '').casefold())
    if not bound:
        return []
    with _reading(project) as conn:
        keys = {file.session_id: store.key_of(conn, file.session_id) if conn is not None else None for file in bound}
        counts = {sid: len(store.open_jobs(conn, key)) if conn is not None and key is not None else 0
                  for sid, key in keys.items()}
    folder, stale = state_folder(harness, env), BUSY_STALE_S[harness]
    today = now.astimezone().strftime(core.COST_DAY_FORMAT)  # the hook's byDay keys: local calendar day
    rows = []
    for file in bound:
        state = _bounded(row_state(folder, file.session_id, project, today), now)
        doing = _one_line(store.sanitize(file.status.doing)) if file.status is not None else ''
        stuck = _one_line(store.sanitize(file.status.stuck)) if file.status is not None else ''
        model = _capped(_one_line(store.sanitize(state.model))) if state.model else ''
        rows.append(OutsideRow(name=file.name or '', session_id=file.session_id, status=doing or None,
                               seen_at=state.seen_at, busy=busy_now(state, now, stale),
                               quiet=quiet_for(state, now, stale), open=counts[file.session_id], stuck=stuck or None,
                               stuck_on=file.status.stuck_on if file.status is not None and stuck else '',
                               stuck_on_name=_stuck_on_shown(file, files) if stuck else '', model=model or None,
                               cost_today=state.cost_today, ended_at=state.ended_at,
                               no_extension=no_extension_shown(state)))
    return rows


def _capped(text: str) -> str:
    return text if len(text) <= MODEL_MAX else text[:MODEL_MAX - 3] + '...'


def model_quoted(row: OutsideRow) -> str | None:
    """A Pi row's model as shown (B-M1): marked as outside text, as its status is; None: the state keeps none."""
    return f'{OUTSIDE} "{row.model}"' if row.model else None


def _stuck_on_shown(file: SessionFile, files: Mapping[str, SessionFile]) -> str:
    """user or blocked, else the waited-on session's name (its id start when it has none)."""
    on = file.status.stuck_on if file.status is not None else ''
    if on in STUCK_ON_WORDS:
        return on
    other = files.get(on)
    return _one_line(store.sanitize(other.name or '')) if other is not None and other.name else on[:8]


def _quoted(row: AgRow) -> str | None:
    """Its own lines, each marked as outside text: doing, then what it is stuck on."""
    parts = ([f'{OUTSIDE} "{row.status}"'] if row.status else []) + (
        [f'stuck on {row.stuck_on_name}: {OUTSIDE} "{row.stuck}"'] if row.stuck else [])
    return '; '.join(parts) or None


def ag_cells(row: AgRow, place: str | None = None) -> tuple[str, ...]:
    """The listing's columns for one row: name, state, id start, its own status (quoted: an outside chat wrote it);
    the board's adds why it holds a place (`_place`)."""
    seen = _parse_moment(row.seen_at)
    if row.quiet is not None:
        state = 'quiet ' + _age(_stamp(_SPAN_BASE), _SPAN_BASE + row.quiet)
    elif seen is None:
        state = NEVER_SEEN
    else:
        state = ('busy' if row.busy else 'idle') + f', seen {_stamp(seen)}'
    return (_one_line(store.sanitize(row.name)), state, row.session_id[:11],
            ' '.join(([f'({row.open} open)'] if row.open else []) + ([f'holds a place: {place};'] if place else [])
                     + [_quoted(row) or 'No status.']))


def ag_item(row: AgRow, place: str | None) -> dict:
    """board --json `antigravity[]` (spec D2 [I1]): one row, keys cased as `sessions[]` items'; seenAt as the
    board's stamps, place None or why it holds one."""
    seen = _parse_moment(row.seen_at)
    return {'name': row.name, 'id': row.session_id, 'status': _quoted(row),
            'seenAt': _stamp(seen) if seen is not None else None, 'busy': row.busy,
            'quietSeconds': int(row.quiet.total_seconds()) if row.quiet is not None else None, 'open': row.open,
            'place': place}


def pi_cells(row: OutsideRow, place: str | None = None) -> tuple[str, ...]:
    """ag_cells, its last column led by the model and today's cost when the state keeps them; its state cell marked
    NO_EXTENSION_SHOWN while no_extension (D5)."""
    name, state, short, rest = ag_cells(row, place)
    state += f' {NO_EXTENSION_SHOWN}' if row.no_extension else ''
    extra = ([f'model {model_quoted(row)}'] if row.model else []) + (
        [f'{row.cost_today:.2f} USD today'] if row.cost_today is not None else [])
    return name, state, short, (', '.join(extra) + '; ' if extra else '') + rest


def pi_sessions_month(state: Path, now: datetime) -> dict[str, float]:
    """USD by provider this local calendar month over every Pi session's state file (`cost.byMonthProvider`), for
    `pi models`' display line (spec D8): never provider_spend, never a worker cap. A damaged file or value: skipped."""
    month = now.astimezone().strftime(core.COST_MONTH_FORMAT)
    folder = state / core.SESSIONS_FOLDER
    totals: dict[str, float] = {}
    for path in sorted(folder.glob(f'{PI_PREFIX}*.json')) if folder.is_dir() else ():
        try:
            data = json.loads(path.read_text(encoding='utf-8')) if core.ROW_ID.fullmatch(path.stem) else None
        except (OSError, ValueError):
            continue
        cost = data.get(core.KEY_COST) if isinstance(data, dict) else None
        by_month = cost.get(core.COST_BY_MONTH_PROVIDER) if isinstance(cost, dict) else None
        spent = by_month.get(month) if isinstance(by_month, dict) else None
        for provider, value in spent.items() if isinstance(spent, dict) else ():
            usd, shown = _kept_usd(value), _one_line(store.sanitize(str(provider)))
            if usd is not None and shown:
                totals[shown] = totals.get(shown, 0.0) + usd
    return dict(sorted(totals.items()))
