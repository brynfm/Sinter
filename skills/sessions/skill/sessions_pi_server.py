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
from sessions_gpu import (STAMP_FORMAT, GpuUnreachable, Holder, Waiter, blocked_text, holder_process, job_open,
                          root_key, server_gone, take)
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
NOT_OURS = ('Not stopped: pid {pid} in {path} is not the server Sinter started for {provider} (its command line or '
            'start differs, or cannot be read). Its record was cleared; end that program by hand if it is yours.')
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


def _read(path: Path) -> dict[str, Any] | None:
    """None when there is no file; {} when it cannot be read (then nothing in it counts as live)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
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


def _pidfile_process(env: Mapping[str, str], name: str) -> tuple[int | None, int | None, object]:
    data = _read(_pidfile(env, name)) or {}
    return _int(data.get('pid')), _int(data.get('start')), data.get('view')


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
        view = read_run(state, run)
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


def _ours(pid: int, p: LocalProvider | None) -> bool:
    found = PROCESS_ARGUMENTS(pid) if p is not None else None
    if p is None or not found or len(found) != len(p.start):
        return False
    same_program = os.path.normcase(os.path.abspath(found[0])) == os.path.normcase(os.path.abspath(p.start[0]))
    return same_program and list(found[1:]) == list(p.start[1:])


def _clear(env: Mapping[str, str], name: str, record: dict[str, Any], now: datetime) -> list[Waiter]:
    """server.json and the pidfile go, then the GPU hold; every waiter is freed (D2b), the hold recorded or not."""
    _remove(server_json(env, name))
    _remove(_pidfile(env, name))
    held = _holder_of(record)
    try:
        return server_gone(env, str(held.get('root', '')), str(held.get('session', '')), str(held.get('job', '')),
                           str(held.get('what', SERVER_WHAT + name)), now)
    except GpuUnreachable:
        return []


def _stop_locked(env: Mapping[str, str], name: str, record: dict[str, Any], p: LocalProvider | None,
                 now: datetime) -> tuple[list[Waiter], str | None]:
    """Under server.lock: the process ends (a start that never finished: the pidfile's), after its exit the record
    goes and waiters are freed. Not ours -> never killed, the record goes, the note says so. Outlives the bounded
    wait -> Refusal(STOP_FAILED), the record stays."""
    pid, start, view = _int(record.get('pid')), _int(record.get('start')), record.get('view')
    if pid is None:
        pid, start, view = _pidfile_process(env, name)
    note = None
    if pid is not None and _alive(pid, start, view):
        if p is None or not _ours(pid, p):
            note = NOT_OURS.format(pid=pid, path=server_json(env, name), provider=name)
        else:
            KILL_TREE(pid, start, p.stop_grace_seconds)
            if _alive(pid, start, view):
                raise Refusal(STOP_FAILED.format(provider=name, pid=pid))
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
    return None if p.start and os.path.isabs(p.start[0]) else START_NOT_ABSOLUTE.format(provider=p.name)


def _other_up(env: Mapping[str, str], name: str) -> str | None:
    for path in sorted(_servers(env).glob('*.json')):
        record = _read(path)
        if path.stem != name and record and _record_up(env, path.stem, record):
            return path.stem
    return None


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
    root, session, job = (lease.root, lease.session, lease.job) if lease is not None else ('', '', '')
    what = SERVER_WHAT + p.name
    record: dict[str, Any] = {
        'provider': p.name, 'entry': p.name, 'alias': p.alias, 'baseUrl': p.base_url, 'checksum': p.checksum,
        'startedBy': started_by, 'since': _stamp(now), 'view': pid_view(), 'starting': True,
        'launcherPid': os.getpid(), 'launcherStart': process_creation_time(os.getpid()),
        'holder': {'root': root_key(root), 'session': session, 'job': job, 'what': what},
        'leases': [_lease_data(lease, env)] if lease is not None else []}
    _write(path, record)  # the intent: a crash from here on leaves an own orphan (rev 2)
    waiter = Waiter(root_key(root), session, job, 'local') if lease is not None else None
    try:  # a local take never reads probes (_blocker counts them for engine only): none are made
        taken, holder = take(env, 'local', root, session, job, what, now, servers, [], job_open_of, waiter)
    except GpuUnreachable as error:
        _remove(path)
        raise Refusal(str(error)) from None
    if not taken:
        _remove(path)
        raise MachineBusy(blocked_text(holder))
    other = _other_up(env, p.name)  # another provider's start at this moment: its intent was on disk before its take
    if other is not None:
        _clear(env, p.name, record, now)
        raise MachineBusy(OTHER_SERVER_UP.format(other=other))
    log.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        if log.stat().st_size >= LOG_ROTATE_BYTES:
            os.replace(log, log.with_name(log.name + '.1'))
    try:
        pid, start = SPAWN(list(p.start), log, pidfile)
    except OSError as error:
        _clear(env, p.name, record, now)
        raise Refusal(SPAWN_FAILED.format(provider=p.name, detail=error)) from None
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
    verify, add the lease. Else: the port answering -> Refusal(PORT_FOREIGN); another server up, busy, memory short,
    an engine holder -> MachineBusy (the run's waiter recorded by take); then spawn, record, verify; any failure after
    spawn stops it (resource sign or busy now -> MachineBusy, else Refusal with the log tail)."""
    refusal = _start_refusal(p)
    if refusal is not None:
        raise Refusal(refusal)
    key = read_key(p, env)
    servers = live_servers(env)  # before any lock (D2d)
    own = _read(server_json(env, p.name))
    answering = not (own and _record_up(env, p.name, own)) and _get(p.base_url.rstrip('/') + MODELS_ROUTE, None)[0] \
        is not None
    with server_lock(env, p.name, now, _lock_wait(p)):
        record = _read(server_json(env, p.name))
        if record is not None and (_starting(record) or not _server_live(record)):
            _noted(_stop_locked(env, p.name, record, p, now))  # a start that never finished, or a server that ended
            record = None
        if record is not None:
            _join(env, p, record, lease, started_by, key)
            return
        if answering:
            raise Refusal(PORT_FOREIGN.format(port=urlsplit(p.base_url).port, url=p.base_url, provider=p.name))
        other = _other_up(env, p.name)
        if other is not None:
            raise MachineBusy(OTHER_SERVER_UP.format(other=other))
        _check_room(env, p)
        _start(env, p, lease, started_by, key, now, servers, job_open_of)


# -- leases, reconcile, stop ----------------------------------------------------------------------------------------


def update_lease(env: Mapping[str, str], provider: str, lease_key: tuple[str, str], run: str, pid: int,
                 start: int | None, now: datetime | None = None) -> None:
    """The lease moves from the dispatching pi run to its runner: run id, runner pid + start."""
    wanted = (root_key(lease_key[0]), lease_key[1])
    with server_lock(env, provider, now or datetime.now(timezone.utc), _lock_wait(_provider(env, provider))):
        record = _read(server_json(env, provider)) or {}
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
    reconcile_local (its run record has ended) and [] returns."""
    p, wanted = _provider(env, provider), (root_key(lease_key[0]), lease_key[1])
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(server_lock(env, provider, now, _lock_wait(p)))
        except Refusal:
            return []
        record = _read(server_json(env, provider))
        if not record or _starting(record):
            return []
        leases = [{**lease, 'run': '', 'pid': None, 'start': None} if lease.get('keepUp') is True else None
                  if _key_of(lease) == wanted else lease for lease in _leases(record)]
        kept = [lease for lease in leases if lease is not None]
        record = {**record, 'leases': kept}
        _write(server_json(env, provider), record)
        state = state_dir(env)
        if _server_live(record) and (record.get('startedBy') != 'run'
                                     or any(_lease_live(state, lease, job_open_of) for lease in kept)):
            return []
        try:
            return _noted(_stop_locked(env, provider, record, p, now))
        except Refusal as failure:
            print(failure, file=sys.stderr)
            return []


def _settle(env: Mapping[str, str], name: str, now: datetime,
            job_open_of: Callable[[str, str], bool]) -> list[Waiter]:
    record, p = _read(server_json(env, name)), _provider(env, name)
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
    return _noted(_stop_locked(env, name, record, p, now))  # orphan, leftover start, or a server that ended


def reconcile_local(env: Mapping[str, str], now: datetime, job_open_of: Callable[[str, str], bool]) -> list[Waiter]:
    """Pi verbs only (D2c): dead leases dropped (a keep-up one when its session ended or its job closed), orphans,
    leftover starts and ended servers stopped and cleared. A server.lock held by a live process is skipped."""
    folder, woken = _servers(env), []
    for name in sorted({path.stem for pattern in ('*.json', '*.pid') for path in folder.glob(pattern)}):
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(server_lock(env, name, now, 0.0))
            except Refusal:
                continue
            try:
                woken += _settle(env, name, now, job_open_of)
            except Refusal as failure:
                print(failure, file=sys.stderr)
    return woken


def stop_server(env: Mapping[str, str], provider: str, now: datetime,
                end_run: Callable[[str], None]) -> list[Waiter]:
    """`pi local stop`: live runs on it end first through `end_run` (the existing stop path, outside server.lock),
    then the server stops. Refusal(NOT_UP) with none; Refusal(NOT_OURS) when the recorded pid is another program."""
    record = _read(server_json(env, provider))
    if record is None and not _pidfile(env, provider).exists():
        raise Refusal(NOT_UP.format(provider=provider))
    state = state_dir(env)
    for lease in _leases(record or {}):
        if isinstance(lease.get('run'), str) and lease['run'] and _run_live(state, lease):
            end_run(lease['run'])
    p = _provider(env, provider)
    with server_lock(env, provider, now, _lock_wait(p)):
        record = _read(server_json(env, provider))
        if record is None and not _pidfile(env, provider).exists():
            return []  # its last run's end stopped it meanwhile
        waiters, note = _stop_locked(env, provider, record or {}, p, now)
    if note is not None:
        raise Refusal(note)
    return waiters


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
