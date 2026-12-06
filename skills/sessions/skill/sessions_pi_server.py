"""On-demand local model server (j272 Task 4, spec D2, D2b-D2d, D5b): one per machine, started by the pi verb that
needs it, stopped when its last lease ends. No background process, timer or polling loop: bounded in-command waits
only (healthSeconds, stopGraceSeconds, lock waits).

<localRoot>/servers/: <provider>.json (server.json: pid + start, startedBy run | hand, leases, the GPU hold it took;
before spawn an intent record `starting` + launcherPid, so a crash leaves an own orphan, never a "foreign port"),
<provider>.pid (the launcher's pid + start of the server, copied into server.json), <provider>.lock (server.lock).
Log <localRoot>/logs/<provider>.log, rotated at LOG_ROTATE_BYTES at each start.
Leases keyed (root_key(project), job): live while the run record has not ended (run id set) or the dispatcher's pid +
start runs (no run id yet); a keep-up lease also while its session runs and its job is open.
Lock order: start.lock never held here; server.lock, then gpu.lock. Probes run before server.lock; the only HTTP
under it is verify, bounded by healthSeconds. A stop kills only a process whose command line is the provider's start
argv and whose start matches (j299 R2-I4: server.json and the pidfile are writable by any local program).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import sessions_busy
import sessions_pi_server_os
from sessions_base import REPLACE_PAUSE_SECONDS, REPLACE_TRIES, Refusal, process_creation_time
from sessions_gpu import (STAMP_FORMAT, GpuUnreachable, Holder, Waiter, blocked_text, gpu_wait, holder_process,
                          job_open, root_key, server_gone, take)
from sessions_land_state import pid_view
from sessions_pi_local import (PROVIDER_CHANGED, LocalProvider, is_loopback, local_root, provider_checksum, read_key,
                               url_refusal)
from sessions_pi_state import ENDED_STATES, _alive, _write_atomic, load_models, pi_file_lock, read_run, state_dir

LOG_ROTATE_BYTES = 5 * 1024 * 1024
LOCK_SLACK_SECONDS = 10.0  # server.lock wait = healthSeconds + stopGraceSeconds + this (rev 2)
UNKNOWN_LOCK_WAIT = 60.0  # a provider no longer in models.json
VRAM_SPARE_GB, RAM_SPARE_GB = 1.0, 2.0
PROBE_SECONDS = sessions_pi_server_os.PROBE_SECONDS
HEALTH_PAUSE_SECONDS = 0.5
TAIL_LINES, TAIL_BYTES = 20, 16384
MODELS_ROUTE = '/models'  # under baseUrl (.../v1)
KEYED_ROUTE = '/props'  # llama-server: needs the key while its /v1/models stays public (j299 review I4)
SERVER_WHAT = 'server '
ORPHAN = ' (orphan: run pi local stop)'
INTENT_KEYS = ('starting', 'launcherPid', 'launcherStart')
RESOURCE_SIGN = re.compile(r'out of memory|failed to allocate|cudaMalloc failed|unable to allocate|not enough memory'
                           r'|ErrorOutOfDeviceMemory', re.IGNORECASE)

SPAWN = sessions_pi_server_os.spawn
HTTP_GET = sessions_pi_server_os.http_get
KILL_TREE = sessions_pi_server_os.kill_tree
PROCESS_ARGUMENTS = sessions_pi_server_os.command_argv
MONOTONIC = time.monotonic
SLEEP = time.sleep

SERVER_BUSY = 'Another pi command is starting or stopping this local model server ({holder}). Its lock: {path}.'
PORT_FOREIGN = ('Port {port} ({url}) answers, but no server Sinter started for {provider} is up: another program holds '
                'it. Stop that program, or set {provider} up on another port.')
OTHER_SERVER_UP = ('Another local model server is up ({other}): one on-demand server per machine. Wait for its runs '
                   'to end, or pi local stop {other}.')
NOT_ON_DEMAND = '{provider} is not an on-demand provider: Sinter never starts its server.'
START_NOT_ABSOLUTE = ('The start command of {provider} does not begin with a full path to its program (never looked '
                      'up on PATH): rerun pi local setup {provider}.')
BUSY_NOW = 'Machine busy: {reasons}.'
VRAM_SHORT = 'Free video memory {free:.1f} GB is under the {need:.1f} GB {provider} needs (vramGb + 1).'
RAM_SHORT = 'Available memory {free:.1f} GB is under the {need:.1f} GB {provider} needs (ramGb + 2).'
SPAWN_FAILED = 'The local model server of {provider} did not start: {detail}'
OUT_OF_MEMORY = 'The local model server of {provider} ran out of memory loading: {line}'
UNVERIFIED = 'The local model server of {provider} failed its check: {why}. Its log ends:\n{tail}'
EXITED = 'it exited'
NOT_READY = 'not ready within {seconds} s'
OTHER_MODEL = 'it serves {served}, not {alias}'
KEY_NOT_ENFORCED = '{route} answers {without} without the key and {with_key} with it (401 and 200 needed)'
NOT_OURS = ('Not stopped: pid {pid} in {path} is not the server Sinter started for {provider} (its command line '
            'differs). Its record was cleared; end that program by hand if it is yours.')
UNCHECKABLE = ('Not stopped: Sinter cannot check from here that pid {pid} in {path} is the server it started for '
               '{provider} (provider changed or removed, command line unreadable, or started in another sandbox), and '
               'its port still answers. End it by hand, or run this where it started.')
NOT_LOCAL = '{provider} is on-demand, so its server runs on this machine: its baseUrl {url} is not a loopback address.'
LOG_FAILED = 'The server log {path} cannot be rotated ({detail}): close what holds it open, then run again.'
UNREADABLE = '{path} cannot be read ({detail}): run again in a moment.'
OURS, OTHER, UNKNOWN = 'ours', 'other', 'unknown'  # _ownership's answers
HOST_VIEWS = ('host', 'pid:[4026531836]')  # pid_view() outside a nested pid namespace (Linux PROC_PID_INIT_INO)
STOP_FAILED = 'The local model server of {provider} (pid {pid}) did not end: end it by hand, then run again.'
NOT_UP = 'No local model server of {provider} is up.'
LEASE_GONE = 'The local model server of {provider} holds no lease for {job} now (stopped meanwhile): run again.'


class MachineBusy(Exception):
    """The machine cannot take the server now (busy, memory short, another server up, a GPU holder): exit 75
    (sessions_busy.MACHINE_BUSY); the message names why."""


class _Unverified(Exception):
    def __init__(self, why: str, resource: bool) -> None:
        super().__init__(why)
        self.resource = resource  # not ready or exited: a resource sign or busy now makes it MachineBusy


@dataclass(frozen=True)
class Lease:
    run: str  # '' until update_lease
    pid: int  # the dispatching pi run, then the runner
    start: int | None
    view: str
    keep_up: bool
    session: str
    root: str
    job: str


# -- files ----------------------------------------------------------------------------------------------------------


def _servers(env: Mapping[str, str]) -> Path:
    return local_root(env) / 'servers'


def server_json(env: Mapping[str, str], provider: str) -> Path:
    return _servers(env) / f'{provider}.json'


def _pidfile(env: Mapping[str, str], provider: str) -> Path:
    return _servers(env) / f'{provider}.pid'


def _log(env: Mapping[str, str], provider: str) -> Path:
    return local_root(env) / 'logs' / f'{provider}.log'


@contextlib.contextmanager
def server_lock(env: Mapping[str, str], provider: str, now: datetime, wait_seconds: float) -> Iterator[None]:
    with pi_file_lock(_servers(env) / f'{provider}.lock', now, SERVER_BUSY, wait_seconds):
        yield


def _read(path: Path, locked: bool = False) -> dict[str, Any] | None:
    """None when there is no file; {} when it holds no record (nothing in it counts as live). Unreadable (a scanner,
    a replace this moment): retried, then {} lock-free; under server.lock Refusal (M3: never taken as dead there)."""
    for attempt in range(REPLACE_TRIES):
        try:
            text = path.read_text(encoding='utf-8')
            break
        except FileNotFoundError:
            return None
        except OSError as error:
            if isinstance(error, PermissionError) and attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_SECONDS)
                continue
            if locked:
                raise Refusal(UNREADABLE.format(path=path, detail=error)) from None
            return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, record: dict[str, Any]) -> None:
    _write_atomic(path, json.dumps(record, indent=2) + '\n')


def _remove(path: Path) -> None:
    for attempt in range(REPLACE_TRIES):
        try:
            path.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:  # Windows: a lock-free reader has it open this moment
            if attempt + 1 == REPLACE_TRIES:
                raise
            time.sleep(REPLACE_PAUSE_SECONDS)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime(STAMP_FORMAT)


def _provider(env: Mapping[str, str], name: str) -> LocalProvider | None:
    try:
        return load_models(state_dir(env)).local.get(name)
    except Refusal:
        return None


def _lock_wait(p: LocalProvider | None) -> float:
    return p.health_seconds + p.stop_grace_seconds + LOCK_SLACK_SECONDS if p is not None else UNKNOWN_LOCK_WAIT


# -- liveness -------------------------------------------------------------------------------------------------------


def _server_live(record: dict[str, Any]) -> bool:
    pid = _int(record.get('pid'))
    return pid is not None and _alive(pid, record.get('start'), record.get('view'))


def _starting(record: dict[str, Any]) -> bool:
    return record.get('starting') is True


def _pidfile_process(env: Mapping[str, str], name: str, locked: bool = False) -> tuple[int | None, int | None, object]:
    data = _read(_pidfile(env, name), locked) or {}
    return _int(data.get('pid')), _int(data.get('start')), data.get('view')


def _process_of(env: Mapping[str, str], name: str, record: dict[str, Any],
                locked: bool = False) -> tuple[int | None, int | None, object]:
    """The recorded server process; a start that never finished: its pidfile's."""
    pid = _int(record.get('pid'))
    return (pid, _int(record.get('start')), record.get('view')) if pid is not None else \
        _pidfile_process(env, name, locked)


def _record_up(env: Mapping[str, str], name: str, record: dict[str, Any]) -> bool:
    """Up for other readers: a live server, or a start whose launcher runs or whose spawned process does."""
    if not _starting(record):
        return _server_live(record)
    if _alive(record.get('launcherPid'), record.get('launcherStart'), record.get('view')):
        return True
    pid, start, view = _pidfile_process(env, name)
    return pid is not None and _alive(pid, start, view)


def _leases(record: dict[str, Any]) -> list[dict[str, Any]]:
    leases = record.get('leases')
    return [lease for lease in leases if isinstance(lease, dict)] if isinstance(leases, list) else []


def _holder_of(record: dict[str, Any]) -> dict[str, Any]:
    held = record.get('holder')
    return held if isinstance(held, dict) else {}


def _key_of(lease: dict[str, Any]) -> tuple[str, str]:
    return str(lease.get('root', '')), str(lease.get('job', ''))


def _run_live(state: Path, lease: dict[str, Any]) -> bool:
    run = lease.get('run')
    if isinstance(run, str) and run:
        try:
            view = read_run(state, run)  # a run id that is none: None
        except OSError:  # unreadable now (M4): live; a later reconcile reads it again
            return True
        return view is not None and view.record.get('state') not in ENDED_STATES
    pid = _int(lease.get('pid'))
    return pid is not None and _alive(pid, lease.get('start'), lease.get('view'))


def _kept_up(lease: dict[str, Any], job_open_of: Callable[[str, str], bool] | None) -> bool:
    if lease.get('keepUp') is not True:
        return False
    pid = _int(lease.get('sessionPid'))
    if pid is not None and not _alive(pid, lease.get('sessionStart'), lease.get('view')):
        return False
    return job_open_of is None or job_open_of(*_key_of(lease))


def _lease_live(state: Path, lease: dict[str, Any], job_open_of: Callable[[str, str], bool] | None) -> bool:
    return _run_live(state, lease) or _kept_up(lease, job_open_of)


def _lease_data(lease: Lease, env: Mapping[str, str]) -> dict[str, Any]:
    session_pid, session_start = holder_process(env) if lease.keep_up else (None, None)
    return {'root': root_key(lease.root), 'job': lease.job, 'run': lease.run, 'pid': lease.pid, 'start': lease.start,
            'view': lease.view, 'keepUp': lease.keep_up, 'session': lease.session, 'sessionPid': session_pid,
            'sessionStart': session_start}


# -- stop -----------------------------------------------------------------------------------------------------------


def _ownership(record: dict[str, Any], pid: int, view: object, p: LocalProvider | None) -> str:
    """OURS: its argv is the provider's start. OTHER: read and different (a reused or forged pid). UNKNOWN (I3): the
    provider removed or changed since the start, argv unreadable, a pid of another pid view (a sandbox), or a macOS
    ps split that matches once rejoined (an argument holding a space)."""
    if p is None or view != pid_view() or record.get('checksum', p.checksum) != p.checksum:
        return UNKNOWN
    found = PROCESS_ARGUMENTS(pid)
    if not found:
        return UNKNOWN
    same_program = os.path.normcase(os.path.abspath(found[0])) == os.path.normcase(os.path.abspath(p.start[0]))
    if len(found) == len(p.start) and same_program and list(found[1:]) == list(p.start[1:]):
        return OURS
    return UNKNOWN if ' '.join(found) == ' '.join(p.start) else OTHER


def _unverified_answers(env: Mapping[str, str], name: str, p: LocalProvider | None) -> bool | None:
    """Lock-free, before server.lock (probes outside every lock): for a live recorded process whose ownership is
    UNKNOWN, whether its base URL answers; taken as answering, never probed: a URL off this machine, or another
    view's record seen from a nested one (the Bash sandbox may not reach the host's server). Else None."""
    record = _read(server_json(env, name)) or {}
    pid, start, view = _process_of(env, name, record)
    if pid is None or not _alive(pid, start, view) or _ownership(record, pid, view, p) != UNKNOWN:
        return None
    if view != pid_view() and pid_view() not in HOST_VIEWS:
        return True
    url = p.base_url if p is not None else str(record.get('baseUrl', ''))
    return not is_loopback(url) or _get(url.rstrip('/') + MODELS_ROUTE, None)[0] is not None


def _clear(env: Mapping[str, str], name: str, record: dict[str, Any], now: datetime,
           keep: Waiter | None = None) -> list[Waiter]:
    """server.json and the pidfile go, then the GPU hold; every waiter but `keep` is freed (D2b), held or not."""
    _remove(server_json(env, name))
    _remove(_pidfile(env, name))
    held = _holder_of(record)
    try:
        return server_gone(env, str(held.get('root', '')), str(held.get('session', '')), str(held.get('job', '')),
                           str(held.get('what', SERVER_WHAT + name)), now, keep)
    except GpuUnreachable:
        return []


def _stop_locked(env: Mapping[str, str], name: str, record: dict[str, Any], p: LocalProvider | None,
                 now: datetime, answering: bool | None = None) -> tuple[list[Waiter], str | None]:
    """Under server.lock: the process ends (a start that never finished: the pidfile's), after its exit the record
    goes and waiters are freed. OTHER -> never killed, the record goes, the note says so. UNKNOWN -> never killed;
    while `answering` (the lock-free probe; None: not asked) Refusal(UNCHECKABLE), record and waiters stay (D2b: wake
    only after exit); nothing answers -> cleared. Outlives the bounded wait -> Refusal(STOP_FAILED), the record stays."""
    pid, start, view = _process_of(env, name, record, locked=True)
    note = None
    if pid is not None and _alive(pid, start, view):
        owned = _ownership(record, pid, view, p)
        if owned == OURS and p is not None:
            KILL_TREE(pid, start, p.stop_grace_seconds)
            if _alive(pid, start, view):
                raise Refusal(STOP_FAILED.format(provider=name, pid=pid))
        elif owned == OTHER:
            note = NOT_OURS.format(pid=pid, path=server_json(env, name), provider=name)
        elif answering is not False:
            raise Refusal(UNCHECKABLE.format(pid=pid, path=server_json(env, name), provider=name))
    return _clear(env, name, record, now), note


def _noted(result: tuple[list[Waiter], str | None]) -> list[Waiter]:
    waiters, note = result
    if note is not None:
        print(note, file=sys.stderr)
    return waiters


# -- probes and verify ----------------------------------------------------------------------------------------------


def _get(url: str, key: str | None) -> tuple[int | None, bytes]:
    try:
        return HTTP_GET(url, key, PROBE_SECONDS)
    except OSError:
        return None, b''


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def _listed(body: bytes, field: str) -> list[Any] | None:
    try:
        data = json.loads(body.decode('utf-8'))
    except ValueError:
        return None
    value = data.get(field) if isinstance(data, dict) else None
    return value if isinstance(value, list) else None


def _ids(body: bytes) -> list[str]:
    return [item['id'] for item in _listed(body, 'data') or [] if isinstance(item, dict)
            and isinstance(item.get('id'), str)]


def _model_loaded(base_url: str) -> bool:
    """j299 R13: Ollama's /api/ps first (its list), else /v1/models (its data list); an answer that cannot tell (key
    needed, loading) counts as loaded; 404 or nothing answering does not."""
    status, body = _get(_origin(base_url) + '/api/ps', None)
    if status is None:
        return False
    models = _listed(body, 'models') if status == 200 else None
    if models is not None:
        return bool(models)
    status, body = _get(base_url.rstrip('/') + MODELS_ROUTE, None)
    if status is None or status == 404:
        return False
    data = _listed(body, 'data') if status == 200 else None
    return bool(data) if data is not None else True


def probe_endpoints(env: Mapping[str, str]) -> list[str]:
    """D5b: base URLs of loopback providers with a model loaded outside a live server.json server (those count
    through live_servers). Probes, no lock: callers run it before any."""
    try:
        providers = load_models(state_dir(env)).local
    except Refusal:
        return []
    found = []
    for name, p in sorted(providers.items()):
        if not is_loopback(p.base_url) or url_refusal(p.base_url, p.private_ok) is not None:
            continue
        record = _read(server_json(env, name))
        if record and _record_up(env, name, record):
            continue
        if _model_loaded(p.base_url):
            found.append(p.base_url)
    return found


def _verify(p: LocalProvider, key: str, process: tuple[int, int | None, object], deadline: float) -> None:
    """Ready (/v1/models 200 with the key), serving the alias, the key enforced (a route 401 without, 200 with)."""
    models = p.base_url.rstrip('/') + MODELS_ROUTE
    while True:
        status, body = _get(models, key)
        if status == 200:
            break
        if not _alive(*process):
            raise _Unverified(EXITED, resource=True)
        if MONOTONIC() >= deadline:
            raise _Unverified(NOT_READY.format(seconds=p.health_seconds), resource=True)
        SLEEP(HEALTH_PAUSE_SECONDS)
    served = _ids(body)
    if p.alias not in served:
        raise _Unverified(OTHER_MODEL.format(served=', '.join(served) or 'no model', alias=p.alias), resource=False)
    route = models if _get(models, None)[0] == 401 else _origin(p.base_url) + KEYED_ROUTE
    without, with_key = _get(route, None)[0], _get(route, key)[0]
    if without != 401 or with_key != 200:
        raise _Unverified(KEY_NOT_ENFORCED.format(route=route, without=without, with_key=with_key), resource=False)


def _tail(log: Path) -> str:
    try:
        with open(log, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - TAIL_BYTES))
            raw = handle.read()
    except OSError:
        return '(no log)'
    return '\n'.join(raw.decode('utf-8', 'replace').splitlines()[-TAIL_LINES:]) or '(empty)'


def _failure(env: Mapping[str, str], p: LocalProvider, failure: _Unverified) -> Exception:
    tail = _tail(_log(env, p.name))
    if failure.resource:
        sign = next((line.strip() for line in tail.splitlines() if RESOURCE_SIGN.search(line)), None)
        if sign is not None:
            return MachineBusy(OUT_OF_MEMORY.format(provider=p.name, line=sign))
        reasons = sessions_busy.busy_reasons(env)
        if reasons:
            return MachineBusy(BUSY_NOW.format(reasons='; '.join(reasons)))
    return Refusal(UNVERIFIED.format(provider=p.name, why=failure, tail=tail))


# -- acquire --------------------------------------------------------------------------------------------------------


def _start_refusal(p: LocalProvider) -> str | None:
    if p.mode != 'on-demand':
        return NOT_ON_DEMAND.format(provider=p.name)
    if provider_checksum(p) != p.checksum:
        return PROVIDER_CHANGED.format(name=p.name)
    refusal = url_refusal(p.base_url, p.private_ok)
    if refusal is not None:
        return refusal
    if not is_loopback(p.base_url):  # M2 (D1): on-demand = on this machine; never probed, keyed or started elsewhere
        return NOT_LOCAL.format(provider=p.name, url=p.base_url)
    return None if p.start and os.path.isabs(p.start[0]) else START_NOT_ABSOLUTE.format(provider=p.name)


def _other_holder(env: Mapping[str, str], name: str) -> Holder | None:
    """Another on-demand server up or starting (one per machine): a local take's same-kind blocker, read under
    gpu.lock (I4). Its _clear removes its server.json before server_gone takes gpu.lock: a waiter recorded on what
    this read saw is woken."""
    for path in sorted(_servers(env).glob('*.json')):
        record = _read(path)
        if path.stem != name and record and _record_up(env, path.stem, record):
            return Holder('local', '', '', None, None, '', '', '', SERVER_WHAT + path.stem)
    return None


def _busy(holder: Holder) -> MachineBusy:
    if holder.kind == 'local':  # a local take's only local blocker: another on-demand server
        return MachineBusy(OTHER_SERVER_UP.format(other=holder.what.removeprefix(SERVER_WHAT)))
    return MachineBusy(blocked_text(holder))


def _wait_or_free(env: Mapping[str, str], p: LocalProvider, lease: Lease | None, now: datetime,
                  job_open_of: Callable[[str, str], bool]) -> None:
    """Before the memory check (another server or an engine step holds that memory): blocked -> MachineBusy, the
    run's waiter recorded in gpu.lock's check (D2b); a hand start records none. Free: _start's take checks again."""
    if lease is None:
        other = _other_holder(env, p.name)
        if other is not None:
            raise _busy(other)
        return
    waiter = Waiter(root_key(lease.root), lease.session, lease.job, 'local')
    try:
        blocker = gpu_wait(env, 'local', now, [], [], job_open_of, waiter, lambda: _other_holder(env, p.name))
    except GpuUnreachable as error:
        raise Refusal(str(error)) from None
    if blocker is not None:
        raise _busy(blocker)


def _rotate(log: Path) -> None:
    """Before the start's intent (I2): a log another program holds open fails it with nothing held yet."""
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            if log.stat().st_size >= LOG_ROTATE_BYTES:
                os.replace(log, log.with_name(log.name + '.1'))
    except OSError as error:
        raise Refusal(LOG_FAILED.format(path=log, detail=error)) from None


def _check_room(env: Mapping[str, str], p: LocalProvider) -> None:
    reasons = sessions_busy.busy_reasons(env)
    if reasons:
        raise MachineBusy(BUSY_NOW.format(reasons='; '.join(reasons)))
    if p.vram_gb is not None and p.vram_measurable:
        free = sessions_busy.free_vram_gb()
        if free is not None and free < p.vram_gb + VRAM_SPARE_GB:
            raise MachineBusy(VRAM_SHORT.format(free=free, need=p.vram_gb + VRAM_SPARE_GB, provider=p.name))
    if p.ram_gb is not None:
        available = sessions_busy.available_ram_gb()
        if available is not None and available < p.ram_gb + RAM_SPARE_GB:
            raise MachineBusy(RAM_SHORT.format(free=available, need=p.ram_gb + RAM_SPARE_GB, provider=p.name))


def _join(env: Mapping[str, str], p: LocalProvider, record: dict[str, Any], lease: Lease | None,
          started_by: str, key: str) -> None:
    process = (int(record['pid']), _int(record.get('start')), record.get('view'))
    try:
        _verify(p, key, process, MONOTONIC() + p.health_seconds)
    except _Unverified as failure:
        raise Refusal(UNVERIFIED.format(provider=p.name, why=failure, tail=_tail(_log(env, p.name)))) from None
    leases = [item for item in _leases(record) if lease is None or _key_of(item) != (root_key(lease.root), lease.job)]
    if lease is not None:
        leases.append(_lease_data(lease, env))
    _write(server_json(env, p.name), {**record, 'leases': leases,
                                      'startedBy': 'hand' if started_by == 'hand' else record.get('startedBy')})


def _start(env: Mapping[str, str], p: LocalProvider, lease: Lease | None, started_by: str, key: str,
           now: datetime, servers: list[Holder], job_open_of: Callable[[str, str], bool]) -> None:
    path, pidfile, log = server_json(env, p.name), _pidfile(env, p.name), _log(env, p.name)
    _rotate(log)
    root, session, job = (lease.root, lease.session, lease.job) if lease is not None else ('', '', '')
    what = SERVER_WHAT + p.name
    record: dict[str, Any] = {
        'provider': p.name, 'entry': p.name, 'alias': p.alias, 'baseUrl': p.base_url, 'checksum': p.checksum,
        'startedBy': started_by, 'since': _stamp(now), 'view': pid_view(), 'starting': True,
        'launcherPid': os.getpid(), 'launcherStart': process_creation_time(os.getpid()),
        'holder': {'root': root_key(root), 'session': session, 'job': job, 'what': what},
        'leases': [_lease_data(lease, env)] if lease is not None else []}
    waiter = Waiter(root_key(root), session, job, 'local') if lease is not None else None
    # From the intent on, a failure before the spawn returns clears record and hold and wakes waiters a lock-free
    # reader counted on the starting record; this run's own waiter stays (D2d, I2). A crash leaves an own orphan.
    try:
        _write(path, record)  # the intent (rev 2)
        # gpu.lock check-and-set: an engine holder, or another server's intent (I4); a local take reads no probes
        taken, holder = take(env, 'local', root, session, job, what, now, servers, [], job_open_of, waiter,
                             lambda: _other_holder(env, p.name))
        if not taken:
            raise _busy(holder)
        try:
            pid, start = SPAWN(list(p.start), log, pidfile)
        except OSError as error:
            raise Refusal(SPAWN_FAILED.format(provider=p.name, detail=error)) from None
    except GpuUnreachable as error:
        _clear(env, p.name, record, now, waiter)
        raise Refusal(str(error)) from None
    except Exception:
        _clear(env, p.name, record, now, waiter)
        raise
    record = {**{name: value for name, value in record.items() if name not in INTENT_KEYS}, 'pid': pid,
              'start': start}
    try:
        _write(path, record)
        _remove(pidfile)
        _verify(p, key, (pid, start, record['view']), MONOTONIC() + p.health_seconds)
    except Exception as failure:  # any failure after spawn: stop what this process started
        _noted(_stop_locked(env, p.name, record, p, now))
        if isinstance(failure, _Unverified):
            raise _failure(env, p, failure) from None
        raise


def acquire(env: Mapping[str, str], p: LocalProvider, lease: Lease | None, started_by: Literal['run', 'hand'],
            now: datetime, job_open_of: Callable[[str, str], bool]) -> None:
    """The provider's server up and verified, `lease` held on it (none for a hand start or --measure). A live one:
    verify, add the lease. Else: the port answering -> Refusal(PORT_FOREIGN); another server up or an engine holder
    -> MachineBusy, the run's waiter recorded under gpu.lock; busy, memory short, server.lock busy past its wait (M6)
    -> MachineBusy; then spawn, record, verify; any failure after spawn stops it (resource sign or busy now ->
    MachineBusy, else Refusal with the log tail)."""
    refusal = _start_refusal(p)
    if refusal is not None:
        raise Refusal(refusal)
    key = read_key(p, env)
    servers = live_servers(env)  # before any lock (D2d), probes too
    own = _read(server_json(env, p.name))
    answering = not (own and _record_up(env, p.name, own)) and _get(p.base_url.rstrip('/') + MODELS_ROUTE, None)[0] \
        is not None
    unverified = _unverified_answers(env, p.name, p)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(server_lock(env, p.name, now, _lock_wait(p)))
        except Refusal as busy:  # another start or stop outlasts the bounded wait: a wait, exit 75 (M6)
            raise MachineBusy(str(busy)) from None
        record = _read(server_json(env, p.name), locked=True)
        if record is not None and (_starting(record) or not _server_live(record)):
            _noted(_stop_locked(env, p.name, record, p, now, unverified))  # a start that never finished, or ended
            record = None
        if record is not None:
            _join(env, p, record, lease, started_by, key)
            return
        if answering:
            raise Refusal(PORT_FOREIGN.format(port=urlsplit(p.base_url).port, url=p.base_url, provider=p.name))
        _wait_or_free(env, p, lease, now, job_open_of)
        _check_room(env, p)
        _start(env, p, lease, started_by, key, now, servers, job_open_of)


# -- leases, reconcile, stop ----------------------------------------------------------------------------------------


def update_lease(env: Mapping[str, str], provider: str, lease_key: tuple[str, str], run: str, pid: int,
                 start: int | None, now: datetime | None = None) -> None:
    """The lease moves from the dispatching pi run to its runner: run id, runner pid + start."""
    wanted = (root_key(lease_key[0]), lease_key[1])
    with server_lock(env, provider, now or datetime.now(timezone.utc), _lock_wait(_provider(env, provider))):
        record = _read(server_json(env, provider), locked=True) or {}
        leases = _leases(record)
        if not any(_key_of(lease) == wanted for lease in leases):
            raise Refusal(LEASE_GONE.format(provider=provider, job=lease_key[1]))
        _write(server_json(env, provider), {**record, 'leases': [
            {**lease, 'run': run, 'pid': pid, 'start': start, 'view': pid_view()} if _key_of(lease) == wanted
            else lease for lease in leases]})


def drop_lease(env: Mapping[str, str], provider: str, lease_key: tuple[str, str], now: datetime,
               job_open_of: Callable[[str, str], bool] = job_open) -> list[Waiter]:
    """A run ended: its lease goes (a keep-up one keeps its keep-up part); a run-started server with no live lease
    left stops, after its exit the waiters are freed and returned. server.lock busy past its wait: the lease stays for
    reconcile_local (its run record has ended) and [] returns; a Refusal under it is printed, [] returns."""
    p, wanted = _provider(env, provider), (root_key(lease_key[0]), lease_key[1])
    answering = _unverified_answers(env, provider, p)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(server_lock(env, provider, now, _lock_wait(p)))
        except Refusal:
            return []
        try:
            return _drop_locked(env, provider, p, wanted, now, job_open_of, answering)
        except Refusal as failure:  # record unreadable, or a stop that cannot end or check the process
            print(failure, file=sys.stderr)
            return []


def _released(lease: dict[str, Any]) -> dict[str, Any] | None:
    """The dropped lease (I1: no other changes): gone, or a keep-up one without its run part."""
    return {**lease, 'run': '', 'pid': None, 'start': None} if lease.get('keepUp') is True else None


def _drop_locked(env: Mapping[str, str], provider: str, p: LocalProvider | None, wanted: tuple[str, str],
                 now: datetime, job_open_of: Callable[[str, str], bool], answering: bool | None) -> list[Waiter]:
    record = _read(server_json(env, provider), locked=True)
    if not record or _starting(record):
        return []
    leases = [_released(lease) if _key_of(lease) == wanted else lease for lease in _leases(record)]
    kept = [lease for lease in leases if lease is not None]
    record = {**record, 'leases': kept}
    _write(server_json(env, provider), record)
    state = state_dir(env)
    if _server_live(record) and (record.get('startedBy') != 'run'
                                 or any(_lease_live(state, lease, job_open_of) for lease in kept)):
        return []
    return _noted(_stop_locked(env, provider, record, p, now, answering))


def _settle(env: Mapping[str, str], name: str, now: datetime, job_open_of: Callable[[str, str], bool],
            answering: bool | None) -> list[Waiter]:
    record, p = _read(server_json(env, name), locked=True), _provider(env, name)
    if record is None:
        record = {}
        if not _pidfile(env, name).exists():
            return []
    elif not _starting(record) and _server_live(record):
        state = state_dir(env)
        live = [lease for lease in _leases(record) if _lease_live(state, lease, job_open_of)]
        if len(live) != len(_leases(record)):
            record = {**record, 'leases': live}
            _write(server_json(env, name), record)
        if record.get('startedBy') != 'run' or live:
            return []
    return _noted(_stop_locked(env, name, record, p, now, answering))  # orphan, leftover start, or one that ended


def reconcile_local(env: Mapping[str, str], now: datetime, job_open_of: Callable[[str, str], bool]) -> list[Waiter]:
    """Pi verbs only (D2c): dead leases dropped (a keep-up one when its session ended or its job closed), orphans,
    leftover starts and ended servers stopped and cleared. A server.lock held by a live process is skipped."""
    folder, woken = _servers(env), []
    for name in sorted({path.stem for pattern in ('*.json', '*.pid') for path in folder.glob(pattern)}):
        answering = _unverified_answers(env, name, _provider(env, name))
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(server_lock(env, name, now, 0.0))
            except Refusal:
                continue
            try:
                woken += _settle(env, name, now, job_open_of, answering)
            except Refusal as failure:
                print(failure, file=sys.stderr)
    return woken


def stop_server(env: Mapping[str, str], provider: str, now: datetime,
                end_run: Callable[[str], None]) -> tuple[list[Waiter], str | None]:
    """`pi local stop`: live runs on it end first through `end_run` (the existing stop path, outside server.lock),
    then the server stops. Refusal(NOT_UP) with none. Returns the waiters freed and a NOT_OURS note when the recorded
    pid is another program (its record went, never killed): the caller prints both, the note exits non-zero (M5)."""
    record = _read(server_json(env, provider))
    if record is None and not _pidfile(env, provider).exists():
        raise Refusal(NOT_UP.format(provider=provider))
    state = state_dir(env)
    for lease in _leases(record or {}):
        if isinstance(lease.get('run'), str) and lease['run'] and _run_live(state, lease):
            end_run(lease['run'])
    p = _provider(env, provider)
    answering = _unverified_answers(env, provider, p)
    with server_lock(env, provider, now, _lock_wait(p)):
        record = _read(server_json(env, provider), locked=True)
        if record is None and not _pidfile(env, provider).exists():
            return [], None  # its last run's end stopped it meanwhile
        return _stop_locked(env, provider, record or {}, p, now, answering)


# -- readers without the lock ---------------------------------------------------------------------------------------


def live_servers(env: Mapping[str, str]) -> list[Holder]:
    """Every server server.json names as a gpu:local holder (D5b), read without its lock: a start while its launcher
    or its process runs; a run-started one with no live lease named as an orphan (D2c)."""
    found, state = [], state_dir(env)
    for path in sorted(_servers(env).glob('*.json')):
        record, name = _read(path), path.stem
        if not record or not _record_up(env, name, record):
            continue
        held = _holder_of(record)
        since, view = str(record.get('since', '')), str(record.get('view', ''))
        pid, start = _int(record.get('pid')), _int(record.get('start'))
        live = [lease for lease in _leases(record) if _lease_live(state, lease, None)]
        if _starting(record):
            found.append(Holder('local', str(held.get('root', '')), str(held.get('session', '')), None, None, view,
                                str(held.get('job', '')), since, f'{SERVER_WHAT}{name} (starting)'))
        elif record.get('startedBy') == 'hand':
            found.append(Holder('local', '', '', pid, start, view, '', since, f'{SERVER_WHAT}{name}, started by hand'))
        elif not live:
            found.append(Holder('local', '', '', pid, start, view, '', since, f'{SERVER_WHAT}{name}{ORPHAN}'))
        else:
            first = live[0]
            found.append(Holder('local', str(first.get('root', '')), str(first.get('session', '')), pid, start, view,
                                str(first.get('job', '')), since, SERVER_WHAT + name))
    return found


def status_lines(env: Mapping[str, str], now: datetime) -> list[str]:
    """`pi local status` and the board: `Local model: <provider> up, started by <run|hand>[, kept up by <session>
    j<id>][, runs: ...][, orphan: ...]`, or `starting`."""
    lines, state = [], state_dir(env)
    for path in sorted(_servers(env).glob('*.json')):
        record, name = _read(path), path.stem
        if not record or not _record_up(env, name, record):
            continue
        if _starting(record):
            lines.append(f'Local model: {name} starting')
            continue
        parts = [f'Local model: {name} up, started by {record.get("startedBy")}']
        leases = _leases(record)
        parts += [f'kept up by {str(lease.get("session", ""))[:8]} {lease.get("job")}' for lease in leases
                  if _kept_up(lease, None)]
        runs = [str(lease['run']) for lease in leases if lease.get('run') and _run_live(state, lease)]
        if runs:
            parts.append('runs: ' + ', '.join(runs))
        if record.get('startedBy') == 'run' and not any(_lease_live(state, lease, None) for lease in leases):
            parts.append(ORPHAN.strip(' ()'))
        lines.append(', '.join(parts))
    return lines
