"""The machine-wide GPU record (j272, spec D2b-D2d, D5b): gpu.json beside {pi_state} (R3) holds the card's holders
(an engine step from `gpu take`, a local model run or server), the waiters they stopped, the waiters a release freed
(R2), each job's GPU need (R1) and settings (R5). Same kind beside same kind shares the card; engine and local
exclude each other. Liveness is lazy (D2c): a holder whose session process ended, an engine step or a hold with no
process past engineStepMaxMinutes, an on-demand server's hold once that server is not up, or a job no longer open counts
as released when next read under the lock. No timer, no polling. Lock order (D2d): server.lock, then gpu.lock, never
the reverse; servers and probes are read by the caller before any lock, server.json lock-free. Never imports
sessions_pi_server at module level (it imports this module): reads it lazily.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, cast

from sessions_base import (DATABASE, REPLACE_PAUSE_SECONDS, REPLACE_TRIES, Refusal, State, process_creation_time,
                           process_state)
from sessions_land_state import pid_view
from sessions_pi_state import JOB, _alive, _write_atomic, pi_file_lock, state_dir

Kind = Literal['engine', 'local']
KINDS: tuple[Kind, ...] = ('engine', 'local')
GPU_FILE = 'gpu.json'
LOCK_FILE = 'gpu.lock'
LOCK_WAIT_SECONDS = 10.0  # probes run before the lock; job-state reads run inside, up to JOB_READ_SECONDS a holder
MAX_MINUTES_KEY = 'engineStepMaxMinutes'
DEFAULT_MAX_MINUTES = 120  # R5: written into settings on first use
KEEP_HOURS = 24  # R2: a freed waiter stays until its next go / gpu take, or this long; a stale note too
JOB_READ_SECONDS = 1.0  # a project database busy longer: its job reads as unknown, so the hold stays
SHORT_ID = 8  # a session id's first characters name it in texts; sessions.py resolves them
STAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
PID = re.compile(r'[1-9][0-9]*')

GPU_BUSY = 'Another command is changing the GPU record ({holder}): run again in a moment. Its lock: {path}.'
UNREACHABLE = 'GPU record unreachable: {path} ({detail})'
NOT_CHECKED = '{error}: not checked.'
STALE_NOTE = 'GPU: {kind} step of {holder} ran past its time and was released as stale (held since {since}).'
BOARD_UNREACHABLE = 'GPU: record unreachable: sessions.py gpu says why.'
HELD_BY = 'GPU held by {kind}: {holder}. Wait: you will be told when it is free.'
OWN_HOLD = 'GPU held by your own engine step{job}: run sessions.py gpu release{flag}, then run again.'
FOREIGN_MODEL = ('GPU used by a local model loaded outside Sinter at {url}: unload it, then run again. No wake will '
                 'come.')  # no release event exists for it (D2b): no waiter recorded
PROBED_WHAT = 'local model at '
SERVER_WHAT = 'server '  # + provider: an on-demand server's hold (sessions_pi_server writes it)
SERVER_KEPT = 'Kept: the GPU hold of local model server {provider}, still up: pi local stop {provider} ends it.'
TAKEN = 'GPU taken: {kind} for {holder}. Run sessions.py gpu release right after the step.'
RELEASED = 'GPU holds released: {count}.'
FREED = 'GPU hold of {job} ({project}) freed.'
NO_HOLD = 'No GPU hold for {job} ({project}): sessions.py gpu shows the holds.'
NEED_SET = '{job} needs gpu:{kind}: go checks the GPU for it.'
NEED_CLEARED = '{job} has no GPU need now.'
BAD_JOB = '{job} is not a job handle: j<id>.'
BLOCKED_FOLDER = 'a file stands where its folder should be'


class GpuBusy(Refusal):
    """gpu.lock held by another command past LOCK_WAIT_SECONDS: a wait (go and gpu take exit 75), not a broken
    command."""


class GpuUnreachable(Exception):
    """gpu.json or its lock cannot be read or written (a sandbox, a file where its folder should be). Callers decide:
    go answers unchecked, an on-demand pi run refuses."""

    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(UNREACHABLE.format(path=path, detail=detail))
        self.path = path


@dataclass(frozen=True)
class Holder:
    kind: Kind
    root: str  # root_key of its project; '' for an endpoint a probe found
    session: str  # Claude Code session id; '' from a terminal
    pid: int | None  # the session's process; None: held until gpu release, engineStepMaxMinutes or gpu free
    start: int | None
    view: str
    job: str
    since: str
    what: str  # "engine step", "pi run j7-1", "server sinter-local", "local model at <url>"


@dataclass(frozen=True)
class Waiter:
    root: str
    session: str
    job: str
    kind: str


@dataclass
class _Record:
    """gpu.json read; entries it cannot read are dropped at the next write."""
    settings: dict[str, Any]
    needs: dict[str, str]
    holders: list[Holder]
    waiters: list[Waiter]
    freed: list[tuple[Waiter, str]]  # with the moment its release freed it
    stale: list[dict[str, Any]]  # holds read as stale: every board shows each distinct note for KEEP_HOURS


# -- keys, paths, the lock ------------------------------------------------------------------------------------------


def root_key(path: str | os.PathLike[str]) -> str:
    """The one spelling of a project root in gpu.json: real path, the OS's case."""
    text = os.fspath(path)
    return os.path.normcase(os.path.realpath(text)) if text else ''


def job_key(root: str | os.PathLike[str], job: str) -> str:
    """R1: a need's key, `<root_key>|j<id>`; also what `gpu free` names."""
    return f'{root_key(root)}|{job}'


def gpu_path(env: Mapping[str, str]) -> Path:
    """R3: gpu.json beside {pi_state}, on every OS."""
    return state_dir(env).parent / GPU_FILE


@contextlib.contextmanager
def gpu_lock(env: Mapping[str, str], now: datetime) -> Iterator[None]:
    """gpu.lock beside gpu.json (pi_file_lock): re-entrant in one thread; a lock that cannot be made ->
    GpuUnreachable."""
    path = gpu_path(env).with_name(LOCK_FILE)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(pi_file_lock(path, now, GPU_BUSY, LOCK_WAIT_SECONDS))
        except OSError as error:
            raise GpuUnreachable(path, _detail(error)) from error
        except Refusal as busy:  # pi_file_lock's only refusal: held past the wait
            raise GpuBusy(str(busy)) from busy
        yield


def _detail(error: OSError) -> str:
    return error.strerror or str(error)


# -- the record -----------------------------------------------------------------------------------------------------


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(STAMP_FORMAT)


def _moment(text: object) -> datetime | None:
    try:
        return datetime.strptime(text, STAMP_FORMAT).replace(tzinfo=timezone.utc) if isinstance(text, str) else None
    except ValueError:
        return None


def _blocked(path: Path) -> bool:
    """A regular file stands where one of the path's folders should be (Windows reads that as plain not-found)."""
    for folder in path.parents:
        if folder.exists():
            return not folder.is_dir()
    return False


def _read(path: Path) -> str | None:
    """gpu.json's text; None when there is none yet. Windows: a writer replacing it this moment -> retried."""
    for attempt in range(REPLACE_TRIES):
        try:
            return path.read_text(encoding='utf-8')
        except FileNotFoundError:
            if _blocked(path):
                raise GpuUnreachable(path, BLOCKED_FOLDER) from None
            return None
        except PermissionError as error:
            if attempt + 1 == REPLACE_TRIES:
                raise GpuUnreachable(path, _detail(error)) from error
            time.sleep(REPLACE_PAUSE_SECONDS)
        except OSError as error:  # POSIX: NotADirectoryError under a file
            raise GpuUnreachable(path, _detail(error)) from error
    return None


def _items(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _optional_int(value: object) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool))


def _holder_from(item: Mapping[str, Any]) -> Holder | None:
    texts = ('root', 'session', 'view', 'job', 'since', 'what')
    if (item.get('kind') not in KINDS or not all(isinstance(item.get(key), str) for key in texts)
            or not _optional_int(item.get('pid')) or not _optional_int(item.get('start'))):
        return None
    return Holder(cast(Kind, item['kind']), item['root'], item['session'], item.get('pid'), item.get('start'),
                  item['view'], item['job'], item['since'], item['what'])


def _waiter_from(item: Mapping[str, Any]) -> Waiter | None:
    if item.get('kind') not in KINDS or not all(isinstance(item.get(key), str) for key in ('root', 'session', 'job')):
        return None
    return Waiter(item['root'], item['session'], item['job'], item['kind'])


def _load(path: Path) -> _Record:
    text = _read(path)
    data: object = {}
    if text is not None:
        try:
            data = json.loads(text)
        except ValueError as error:
            raise GpuUnreachable(path, f'not JSON: {error}; move it aside to start an empty record') from error
    if not isinstance(data, dict):
        raise GpuUnreachable(path, 'not a JSON object; move it aside to start an empty record')
    settings, needs = data.get('settings'), data.get('needs')
    freed = [(waiter, item['at']) for item in _items(data.get('freed'))
             if (waiter := _waiter_from(item)) is not None and isinstance(item.get('at'), str)]
    return _Record(settings=dict(settings) if isinstance(settings, dict) else {},
                   needs={key: value for key, value in needs.items() if isinstance(key, str) and value in KINDS}
                   if isinstance(needs, dict) else {},
                   holders=[holder for holder in map(_holder_from, _items(data.get('holders'))) if holder is not None],
                   waiters=[waiter for waiter in map(_waiter_from, _items(data.get('waiters'))) if waiter is not None],
                   freed=freed, stale=[item for item in _items(data.get('stale')) if isinstance(item.get('at'), str)])


def _closed_needs(path: Path) -> set[str]:
    """Needs of closed jobs (rev 2: pruned on every write); read before the lock, as database reads can wait."""
    return {key for key in _load(path).needs if job_state(*key.rsplit('|', 1)) == 'closed'}


def _save(path: Path, record: _Record, now: datetime, closed: set[str]) -> None:
    """gpu.json written whole (temp + replace). Needs in `closed` (_closed_needs), freed waiters and stale notes older
    than KEEP_HOURS are dropped; the default engineStepMaxMinutes is written on first use (R5)."""
    record.needs = {key: need for key, need in record.needs.items() if key not in closed}
    cutoff = now - timedelta(hours=KEEP_HOURS)
    record.freed = [(waiter, at) for waiter, at in record.freed if (_moment(at) or cutoff) > cutoff]
    record.stale = [note for note in record.stale if (_moment(note['at']) or cutoff) > cutoff]
    record.settings.setdefault(MAX_MINUTES_KEY, DEFAULT_MAX_MINUTES)
    data = {'settings': record.settings, 'needs': record.needs,
            'holders': [asdict(holder) for holder in record.holders],
            'waiters': [asdict(waiter) for waiter in record.waiters],
            'freed': [{**asdict(waiter), 'at': at} for waiter, at in record.freed], 'stale': record.stale}
    try:
        _write_atomic(path, json.dumps(data, indent=2) + '\n')
    except OSError as error:
        raise GpuUnreachable(path, _detail(error)) from error


def _max_minutes(record: _Record) -> int:
    value = record.settings.get(MAX_MINUTES_KEY)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else DEFAULT_MAX_MINUTES


# -- liveness and releases ------------------------------------------------------------------------------------------


def holder_process(env: Mapping[str, str]) -> tuple[int | None, int | None]:
    """Whose life a hold follows (pid, start): the Claude session's process (CLAUDE_PID). Without one (a gate script
    in a terminal) none: the parent may be a launcher that ends with this command (py, a venv shim, cmd /c), which
    would release the hold mid-step; a hold with no process lives until gpu release, engineStepMaxMinutes or gpu
    free. Never this process: it ends at once."""
    own = env.get('CLAUDE_PID', '')
    if PID.fullmatch(own):
        return int(own), process_creation_time(int(own))
    return None, None


ServerUp = Callable[[str], bool]  # a provider's server up now, read lock-free (sessions_pi_server.server_up)


def server_of(holder: Holder) -> str | None:
    """The provider of an on-demand server's hold, or of a live_servers entry (`server <name>[, ...| (...)]`)."""
    if holder.kind != 'local' or not holder.what.startswith(SERVER_WHAT):
        return None
    return holder.what.removeprefix(SERVER_WHAT).split(' ')[0].rstrip(',')


def _server_up(env: Mapping[str, str]) -> ServerUp:
    import sessions_pi_server  # lazy: it imports this module
    return lambda provider: sessions_pi_server.server_up(env, provider)


def _ended(holder: Holder, now: datetime, max_minutes: int, job_open_of: Callable[[str, str], bool] | None,
           server_up: ServerUp | None) -> str | None:
    """Why a stored holder counts as released (D2c, D5b), None while it holds: its session process ended; a server's
    hold once that server is not up (final review M2: never stale, a hand start's holds with no process); an engine
    step, or another hold with no process, older than max_minutes (stale); its job no longer open (done, dropped, set
    aside, waiting)."""
    if holder.pid is not None and not _alive(holder.pid, holder.start, holder.view):
        return 'session ended'
    provider = server_of(holder)
    if provider is not None:
        if server_up is not None and not server_up(provider):
            return 'server gone'
    elif holder.kind == 'engine' or holder.pid is None:
        since = _moment(holder.since)
        if since is None or now - since > timedelta(minutes=max_minutes):
            return 'stale'
    if job_open_of is not None and holder.root and holder.job and not job_open_of(holder.root, holder.job):
        return 'job not open'
    return None


def _wake(record: _Record, now: datetime) -> list[Waiter]:
    """A release (D2b, R2): every waiter moves to freed, once; they re-check at their next go or gpu take."""
    woken, record.waiters = record.waiters, []
    known = {waiter for waiter, _ in record.freed}
    record.freed += [(waiter, _stamp(now)) for waiter in woken if waiter not in known]
    return woken


def _prune(record: _Record, now: datetime, job_open_of: Callable[[str, str], bool] | None,
           server_up: ServerUp) -> tuple[list[Waiter], bool]:
    """Releases the holders _ended names; a stale engine step leaves a note. Returns (waiters freed, changed)."""
    kept: list[Holder] = []
    for holder in record.holders:
        reason = _ended(holder, now, _max_minutes(record), job_open_of, server_up)
        if reason is None:
            kept.append(holder)
        elif reason == 'stale':
            record.stale.append({'kind': holder.kind, 'root': holder.root, 'session': holder.session,
                                 'job': holder.job, 'what': holder.what, 'since': holder.since, 'at': _stamp(now)})
    if len(kept) == len(record.holders):
        return [], False
    record.holders = kept
    return _wake(record, now), True


def _probed(url: str) -> Holder:
    return Holder('local', '', '', None, None, '', '', '', f'{PROBED_WHAT}{url}')


def _releasable(holder: Holder) -> bool:
    """False for a model a probe found loaded outside Sinter: no release event will ever come for it (D2b)."""
    return bool(holder.root or holder.session) or not holder.what.startswith(PROBED_WHAT)


SameKind = Callable[[], 'Holder | None']  # a same-kind blocker only the caller can see, read under gpu.lock


def _blocker(record: _Record, kind: str, servers: list[Holder], probed: list[str],
             same_kind: SameKind | None) -> Holder | None:
    """The first holder of the other kind: stored holders, then live servers and answering loopback endpoints (both
    local); else `same_kind`'s (another on-demand server: j272 Task 4 I4)."""
    other = 'local' if _kind(kind) == 'engine' else 'engine'
    found = [holder for holder in record.holders if holder.kind == other]
    if other == 'local':
        found += [*servers, *map(_probed, probed)]
    if found:
        return found[0]
    return same_kind() if same_kind is not None else None


def _kind(kind: str) -> Kind:
    if kind not in KINDS:
        raise ValueError(f'GPU kind {kind!r}: engine or local')
    return cast(Kind, kind)


def own_hold(holder: Holder, root: str | os.PathLike[str], session: str) -> bool:
    """The caller's own engine step (gpu take, same session and project): only its gpu release frees it, so no
    waiter. A local hold of its own (its pi run) is waited on as any other: the run's end wakes it."""
    return holder.kind == 'engine' and bool(session) and holder.session == session and \
        holder.root == root_key(root)


def _add_waiter(record: _Record, waiter: Waiter) -> bool:
    """Internal (rev 2): recorded only inside the check that refused it, so no release falls between."""
    waiter = Waiter(root_key(waiter.root), waiter.session, waiter.job, waiter.kind)
    if waiter in record.waiters:
        return False
    record.waiters.append(waiter)
    return True


# -- the checks and their writes ------------------------------------------------------------------------------------


def blocking_holder(env: Mapping[str, str], kind: str, now: datetime, servers: list[Holder], probed: list[str],
                    job_open_of: Callable[[str, str], bool]) -> tuple[Holder | None, list[Waiter]]:
    """The first live holder of the other kind, and the waiters freed by the releases this read found (dead
    session, stale step, job not open). `servers` and `probed` (loopback URLs answering) gathered before the lock."""
    path = gpu_path(env)
    closed = _closed_needs(path)
    with gpu_lock(env, now):
        record = _load(path)
        freed, changed = _prune(record, now, job_open_of, _server_up(env))
        if changed or closed:
            _save(path, record, now, closed)
        return _blocker(record, kind, servers, probed, None), freed


def take(env: Mapping[str, str], kind: str, root: str | os.PathLike[str], session: str, job: str, what: str,
         now: datetime, servers: list[Holder], probed: list[str], job_open_of: Callable[[str, str], bool],
         waiter: Waiter | None, same_kind: SameKind | None = None, force: bool = False) -> tuple[bool, Holder]:
    """One check-and-set under gpu.lock (D2d): no live holder of the other kind (nor `same_kind`'s) -> (True, the
    holder written; one of the same kind, root, session and job is replaced); else (False, the blocker), `waiter`
    recorded in the same critical section unless the blocker can never be released (a probe's find). Taken: the
    taker's own waiter and freed entries go. The hold follows holder_process(env). `force` (a hand start's --force):
    stored holders of the other kind do not block; `same_kind`'s still does."""
    path = gpu_path(env)
    closed = _closed_needs(path)
    with gpu_lock(env, now):
        record = _load(path)
        _, changed = _prune(record, now, job_open_of, _server_up(env))
        if force:
            blocker = same_kind() if same_kind is not None else None
        else:
            blocker = _blocker(record, kind, servers, probed, same_kind)
        if blocker is not None:
            if waiter is not None and _releasable(blocker) and not own_hold(blocker, root, session) \
                    and _add_waiter(record, waiter):
                changed = True
            if changed or closed:
                _save(path, record, now, closed)
            return False, blocker
        pid, start = holder_process(env)
        holder = Holder(_kind(kind), root_key(root), session, pid, start, pid_view(), job, _stamp(now), what)
        record.holders = [held for held in record.holders
                          if (held.kind, held.root, held.session, held.job) != (kind, holder.root, session, job)]
        record.holders.append(holder)
        mine = (holder.root, session, job, kind)  # T3-N2: its waiter for the other kind still waits
        record.waiters = [waiter for waiter in record.waiters
                          if (waiter.root, waiter.session, waiter.job, waiter.kind) != mine]
        record.freed = [(waiter, at) for waiter, at in record.freed
                        if (waiter.root, waiter.session, waiter.job, waiter.kind) != mine]
        _save(path, record, now, closed)
        return True, holder


def gpu_wait(env: Mapping[str, str], kind: str, now: datetime, servers: list[Holder], probed: list[str],
             job_open_of: Callable[[str, str], bool], waiter: Waiter,
             same_kind: SameKind | None = None) -> Holder | None:
    """go's check (rev 2): the blocker, with `waiter` recorded in the same critical section; None when free. Writes
    no holder, and nothing at all when free and nothing was released, pruned or left of the waiter's own. A probe's
    find, or the waiter's own engine step (own_hold), records no waiter. Free: the waiter's own waiting and freed
    entries go (a blocker gone unseen, or released by this very read)."""
    path = gpu_path(env)
    closed = _closed_needs(path)
    with gpu_lock(env, now):
        record = _load(path)
        _, changed = _prune(record, now, job_open_of, _server_up(env))
        blocker = _blocker(record, kind, servers, probed, same_kind)
        if blocker is None:
            mine = (root_key(waiter.root), waiter.session, waiter.job)
            waiting = [entry for entry in record.waiters if (entry.root, entry.session, entry.job) != mine]
            freed = [(entry, at) for entry, at in record.freed if (entry.root, entry.session, entry.job) != mine]
            if len(waiting) != len(record.waiters) or len(freed) != len(record.freed):
                record.waiters, record.freed, changed = waiting, freed, True
        elif _releasable(blocker) and not own_hold(blocker, waiter.root, waiter.session) \
                and _add_waiter(record, waiter):
            changed = True
        if changed or closed:
            _save(path, record, now, closed)
        return blocker


def _ending(holders: list[Holder], hit: Callable[[Holder], bool],
            server_up: ServerUp) -> tuple[list[Holder], list[str]]:
    """The holders `hit` names that a release or free ends, and the providers of those it keeps (final review M1:
    an up server's hold ends with pi local stop only; its server down, it goes as any other)."""
    ending, kept = [], []
    for holder in filter(hit, holders):
        provider = server_of(holder)
        if provider is not None and server_up(provider):
            kept.append(provider)
        else:
            ending.append(holder)
    return ending, kept


def _release(env: Mapping[str, str], root: str | os.PathLike[str], session: str, job: str | None,
             now: datetime) -> tuple[int, list[Waiter], list[str]]:
    key, path, server_up = root_key(root), gpu_path(env), _server_up(env)
    closed = _closed_needs(path)
    with gpu_lock(env, now):
        record = _load(path)
        ending, kept = _ending(record.holders, lambda holder: holder.root == key and holder.session == session
                               and job in (None, holder.job), server_up)
        record.holders = [holder for holder in record.holders if holder not in ending]
        woken = _wake(record, now) if ending else []  # a release that removed nothing wakes nobody
        if ending or closed:
            _save(path, record, now, closed)
        return len(ending), woken, kept


def release(env: Mapping[str, str], root: str | os.PathLike[str], session: str, job: str | None,
            now: datetime) -> list[Waiter]:
    """`gpu release`: this session's holds in this project (one job's when `job`) end, but an up server's; when one
    did, every waiter moves to freed (R2) and is returned, once."""
    return _release(env, root, session, job, now)[1]


def server_gone(env: Mapping[str, str], root: str | os.PathLike[str], session: str, job: str, what: str,
                now: datetime, keep: Waiter | None = None) -> list[Waiter]:
    """An on-demand server's process ended (j272 Task 4, D2b): its local hold goes if still recorded, and every
    waiter is freed either way (a server holds through server.json alone once its starter's hold was pruned), but
    `keep`: a refused start's own waiter, still blocked by what refused it."""
    key, path = root_key(root), gpu_path(env)
    kept = [Waiter(root_key(keep.root), keep.session, keep.job, keep.kind)] if keep is not None else []
    closed = _closed_needs(path)
    with gpu_lock(env, now):
        record = _load(path)
        record.holders = [holder for holder in record.holders if (holder.kind, holder.root, holder.session,
                                                                  holder.job, holder.what) != ('local', key, session,
                                                                                               job, what)]
        staying = [waiter for waiter in record.waiters if waiter in kept]
        record.waiters = [waiter for waiter in record.waiters if waiter not in kept]
        woken = _wake(record, now)
        record.waiters = staying
        _save(path, record, now, closed)
        return woken


def free(env: Mapping[str, str], job_key_text: str, now: datetime) -> tuple[list[Waiter], list[str]]:
    """The coordinator's override (D5b): every hold of `<root_key>|j<id>` ends but an up server's, its waiters freed;
    returns them and the providers of the servers kept. Refusal when that job holds nothing, or only an up server
    (SERVER_KEPT, final review M1). The caller checks it is the coordinator."""
    path, server_up = gpu_path(env), _server_up(env)
    closed = _closed_needs(path)
    with gpu_lock(env, now):
        record = _load(path)
        ending, kept = _ending(record.holders, lambda holder: f'{holder.root}|{holder.job}' == job_key_text,
                               server_up)
        if not ending:
            root, _, job = job_key_text.rpartition('|')
            raise Refusal(SERVER_KEPT.format(provider=kept[0]) if kept else
                          NO_HOLD.format(job=job, project=_project(root)))
        record.holders = [holder for holder in record.holders if holder not in ending]
        woken = _wake(record, now)
        _save(path, record, now, closed)
        return woken, kept


def consume_freed(env: Mapping[str, str], root: str | os.PathLike[str], session: str,
                  now: datetime | None = None) -> list[Waiter]:
    """The freed entries of this session in this project, taken off (go and gpu take call it first). None there ->
    no lock, no write."""
    key, path = root_key(root), gpu_path(env)
    if not any(waiter.root == key and waiter.session == session for waiter, _ in _load(path).freed):
        return []
    moment, closed = now or datetime.now(timezone.utc), _closed_needs(path)
    with gpu_lock(env, moment):
        record = _load(path)
        mine = [waiter for waiter, _ in record.freed if waiter.root == key and waiter.session == session]
        record.freed = [(waiter, at) for waiter, at in record.freed if waiter not in mine]
        _save(path, record, moment, closed)
        return mine


def freed_waiters(env: Mapping[str, str], now: datetime | None = None) -> list[Waiter]:
    """Waiters a release freed that have not run go or gpu take since; with `now`, only those within KEEP_HOURS
    (M6: the one reader settle, boards and `sessions.py gpu` use). One read, no lock, nothing written."""
    freed = _load(gpu_path(env)).freed
    if now is None:
        return [waiter for waiter, _ in freed]
    cutoff = now - timedelta(hours=KEEP_HOURS)
    return [waiter for waiter, at in freed if (_moment(at) or cutoff) > cutoff]


def freed_lines(env: Mapping[str, str], root: str | os.PathLike[str], now: datetime) -> list[str]:
    """R2: wake_lines of the freed waiters still within KEEP_HOURS. One read of the record; no lock, nothing written
    (`gpu` and every project's board show them)."""
    return wake_lines(freed_waiters(env, now), root)


# -- needs ----------------------------------------------------------------------------------------------------------


def job_state(root: str, job: str) -> str:
    """A job's state in its project's database, read-only: 'closed' (done, dropped, merged), 'aside' (set aside),
    'waiting' (its owner recorded a wait), 'open'; 'unknown' when the database cannot say (none, busy, older, no such
    job): only a sure answer releases a hold."""
    if not root or not JOB.fullmatch(job):
        return 'unknown'
    path = Path(root) / DATABASE
    if not path.is_file():
        return 'unknown'
    try:
        from outside_hook_core import read_only_uri  # a share's empty authority (j570)
        from sqlite_journal import places_of, refuse_linked
        refuse_linked(places_of(path))
        conn = sqlite3.connect(read_only_uri(path.resolve()), uri=True, timeout=JOB_READ_SECONDS)
    except (sqlite3.Error, OSError, ValueError):
        return 'unknown'
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute('SELECT owner, closed_at, set_aside FROM jobs WHERE id = ?', (int(job[1:]),)).fetchone()
        if row is None:
            return 'unknown'
        if row['closed_at'] is not None:
            return 'closed'
        if row['set_aside'] is not None:
            return 'aside'
        waits = conn.execute('SELECT 1 FROM waits WHERE session = ?', (row['owner'],)).fetchone()
        return 'waiting' if waits is not None else 'open'
    except sqlite3.Error:
        return 'unknown'
    finally:
        conn.close()


def job_open(root: str, job: str) -> bool:
    """`job_open` for the checks: False only for a job surely done, dropped, set aside or waiting."""
    return job_state(root, job) not in ('closed', 'aside', 'waiting')


def job_not_closed(root: str, job: str) -> bool:  # keep-up lease liveness (D2c): aside, waiting, unknown stay live
    return job_state(root, job) != 'closed'


def set_need(env: Mapping[str, str], root: str | os.PathLike[str], job: str, kind: str | None,
             now: datetime | None = None) -> None:
    """R1: a job's GPU need, which go checks (`gpu need`); None clears it. Needs of closed jobs are pruned in this
    write, as in every write."""
    moment, path, key = now or datetime.now(timezone.utc), gpu_path(env), job_key(root, job)
    closed = _closed_needs(path) - {key}
    with gpu_lock(env, moment):
        record = _load(path)
        record.needs.pop(key, None)
        if kind is not None:
            record.needs[key] = _kind(kind)
        _save(path, record, moment, closed)


def need_of(env: Mapping[str, str], root: str | os.PathLike[str], job: str) -> str | None:
    return _load(gpu_path(env)).needs.get(job_key(root, job))


# -- texts ----------------------------------------------------------------------------------------------------------


def _project(root: str) -> str:
    return Path(root).name or root


def _who(session: str, job: str, root: str) -> str:
    named = ' '.join([session[:SHORT_ID] if session else 'a terminal', *([job] if job else [])])
    return f'{named} ({_project(root)})' if root else named


def holder_text(holder: Holder) -> str:
    """How texts name a holder: `<session> <job> (<project>)`; one with neither session nor job by what it is."""
    if holder.session or holder.job:
        return _who(holder.session, holder.job, holder.root)
    return f'{holder.what} ({_project(holder.root)})' if holder.root else holder.what


def blocked_text(holder: Holder) -> str:
    """A refusal naming the blocker: HELD_BY (a wake will come), or FOREIGN_MODEL for a probe's find (none will)."""
    if not _releasable(holder):
        return FOREIGN_MODEL.format(url=holder.what.removeprefix(PROBED_WHAT))
    return HELD_BY.format(kind=holder.kind, holder=holder_text(holder))


def held_line(holder: Holder) -> str:
    """The blocker in one clause, for a stuck line: `GPU held by <kind>: <holder>`, or the foreign model's."""
    if not _releasable(holder):
        return f'GPU used by a local model loaded outside Sinter at {holder.what.removeprefix(PROBED_WHAT)}'
    return f'GPU held by {holder.kind}: {holder_text(holder)}'


def refused_text(holder: Holder, root: str | os.PathLike[str], session: str) -> str:
    """go's and gpu take's refusal: OWN_HOLD for the caller's own engine step, else blocked_text."""
    if own_hold(holder, root, session):
        return OWN_HOLD.format(job=f' ({holder.job})' if holder.job else '',
                               flag=f' --job {holder.job}' if holder.job else '')
    return blocked_text(holder)


def gpu_line(env: Mapping[str, str], now: datetime) -> str:
    """The board's line (D5b): `GPU: free` | `GPU: <kind>, <session> <job> (<project>)`, then `; waiting: ...`.
    Read only: a holder a lock-holding read would release is left out, never removed here."""
    return _line(env, _load(gpu_path(env)), now)


def _line(env: Mapping[str, str], record: _Record, now: datetime) -> str:
    """Stored holders still holding, then each live server with no hold of its own (final review M2: a server holds
    through server.json alone once its starter's hold went)."""
    import sessions_pi_server  # lazy: it imports this module
    server_up = _server_up(env)
    live = [holder for holder in record.holders if _ended(holder, now, _max_minutes(record), None, server_up) is None]
    with_hold = {server_of(holder) for holder in live}
    live += [server for server in sessions_pi_server.live_servers(env) if server_of(server) not in with_hold]
    held = '; '.join(f'{kind}, ' + ', '.join(holder_text(holder) for holder in live if holder.kind == kind)
                     for kind in KINDS if any(holder.kind == kind for holder in live))
    line = f'GPU: {held or "free"}'
    if record.waiters:
        line += '; waiting: ' + ', '.join(f'{_who(waiter.session, waiter.job, waiter.root)} for {waiter.kind}'
                                          for waiter in record.waiters)
    return line


def _stale_text(note: Mapping[str, Any]) -> str:
    def field(key: str) -> str:
        value = note.get(key)
        return value if isinstance(value, str) else ''
    return STALE_NOTE.format(kind=field('kind'), holder=_who(field('session'), field('job'), field('root')),
                             since=field('since') or 'unknown')


def gpu_lines(env: Mapping[str, str], now: datetime) -> list[str]:
    """`gpu` and the board: gpu_line, then one line per stale note (an engine step released as too old) within
    KEEP_HOURS (T8-M1: cut on read too). One read of the record; nothing written."""
    record, cutoff = _load(gpu_path(env)), now - timedelta(hours=KEEP_HOURS)
    notes = [note for note in record.stale if (_moment(note['at']) or cutoff) > cutoff]
    return [_line(env, record, now), *dict.fromkeys(_stale_text(note) for note in notes)]  # a repeat shows once


def wake_lines(waiters: list[Waiter], root: str | os.PathLike[str]) -> list[str]:
    """R2: one line per freed waiter; a same-project one asks the reader to send it one line."""
    here = root_key(root)
    return [f'GPU free: {_who(waiter.session, waiter.job, waiter.root)} waits'
            + (' - send it one line' if root_key(waiter.root) == here else '') for waiter in waiters]


# -- the command ----------------------------------------------------------------------------------------------------


def add_gpu_parser(commands: argparse._SubParsersAction) -> None:
    """`gpu` and its verbs, on sessions.py's command parser."""
    gpu = commands.add_parser('gpu', help="the machine-wide GPU record: holds, waits, needs; bare: the board's line")
    verbs = gpu.add_subparsers(dest='gpu_verb')
    taking = verbs.add_parser('take', help='hold the GPU for one step; exit 75 while the other kind holds it')
    taking.add_argument('--kind', required=True, choices=KINDS)
    taking.add_argument('--job', help='j<id>: the job the step serves')
    releasing = verbs.add_parser('release', help="end this session's GPU holds here (one job's with --job)")
    releasing.add_argument('--job', help='j<id>')
    freeing = verbs.add_parser('free', help="the coordinator's override: end a job's GPU hold")
    freeing.add_argument('job', help='j<id>')
    freeing.add_argument('--project', help='the holding project root (default: this one)')
    needing = verbs.add_parser('need', help="record a job's GPU need, which go checks")
    needing.add_argument('job', help='j<id>')
    needing.add_argument('kind', choices=(*KINDS, 'none'))


def _gathered(env: Mapping[str, str]) -> tuple[list[Holder], list[str]]:
    """Live server.json servers and the loopback endpoints answering, read before any lock (D2d)."""
    import sessions_pi_server  # lazy: it imports this module
    return sessions_pi_server.live_servers(env), sessions_pi_server.probe_endpoints(env)


def run_gpu(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace,
            state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`gpu [take | release | free | need]`. Record unreachable: the line, take and release say so and exit 0 (the
    step goes ahead unchecked, as go answers); free and need refuse."""
    from sessions_busy import MACHINE_BUSY  # the command's own imports: the runner imports this module
    from sessions_directory import find_caller
    verb, job = getattr(args, 'gpu_verb', None), getattr(args, 'job', None)
    if job is not None and not JOB.fullmatch(job):
        raise Refusal(BAD_JOB.format(job=job))
    caller = find_caller(root, env, need_records=False)
    project, session = caller.root, caller.session_id
    if verb == 'free':
        from sessions_day import _as_coordinator
        _as_coordinator(root, env, state_of, writes=False, what='gpu free')
    try:
        if verb == 'take':
            consume_freed(env, project, session, now)
            servers, probed = _gathered(env)
            taken, holder = take(env, args.kind, project, session, job or '', f'{args.kind} step', now, servers,
                                 probed, job_open, Waiter(root_key(project), session, job or '', args.kind))
            if taken:
                print(TAKEN.format(kind=holder.kind, holder=holder_text(holder)))
                return 0
            print(refused_text(holder, project, session))
            from sessions_go import take_stuck  # imports this module
            take_stuck(root, env, now, holder, args.kind, job or '')
            return MACHINE_BUSY
        if verb == 'release':
            count, woken, kept = _release(env, project, session, job, now)
            print('\n'.join([RELEASED.format(count=count), *(SERVER_KEPT.format(provider=name) for name in kept),
                              *wake_lines(woken, project)]))
            return 0
        if verb == 'free':
            where = root_key(args.project or project)
            woken, kept = free(env, f'{where}|{job}', now)
            print('\n'.join([FREED.format(job=job, project=_project(where)),
                              *(SERVER_KEPT.format(provider=name) for name in kept), *wake_lines(woken, project)]))
            return 0
        if verb == 'need':
            kind = None if args.kind == 'none' else args.kind
            set_need(env, project, job or '', kind, now)
            print(NEED_SET.format(job=job, kind=kind) if kind else NEED_CLEARED.format(job=job))
            return 0
        print('\n'.join([*gpu_lines(env, now), *freed_lines(env, project, now)]))
        return 0
    except GpuBusy as busy:  # T7-R1: a wait for every verb (plan: 75)
        print(busy)
        return MACHINE_BUSY
    except GpuUnreachable as error:
        if verb in ('free', 'need'):
            raise Refusal(str(error)) from error
        print(NOT_CHECKED.format(error=error))
        return 0
