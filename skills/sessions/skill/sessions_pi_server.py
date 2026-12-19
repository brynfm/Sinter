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
Record files, ownership and the stop under server.lock: sessions_pi_server_stop (N7).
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
from sessions_base import Refusal, process_creation_time
from sessions_gpu import (STAMP_FORMAT, GpuBusy, GpuUnreachable, Holder, Waiter, gpu_wait, holder_process, holder_text,
                          job_not_closed, refused_text, root_key, take)
from sessions_land_state import pid_view
from sessions_pi_local import (PROVIDER_CHANGED, LocalProvider, is_local_name, is_loopback, local_root,
                               provider_checksum, required_key, url_refusal)
from sessions_pi_server_stop import (HOST_VIEWS, OURS, SERVER_WHAT, NotOurs, _clear, _holder_of, _ownership,
                                     _pidfile, _process_of, _read_file, _record_up,
                                     _remove_server_file, _server_int, _server_live, _servers, _starting, _stop_locked,
                                     _write, carrying, port_held, proven_ours, server_file, server_json, server_names,
                                     woken_of)
from sessions_pi_state import ENDED_STATES, _alive, load_models, pi_file_lock, read_run, state_dir

LOG_ROTATE_BYTES = 5 * 1024 * 1024
LOCK_SLACK_SECONDS = 10.0  # server.lock wait = healthSeconds + stopGraceSeconds + this (rev 2)
UNKNOWN_LOCK_WAIT = 60.0  # a provider no longer in models.json
# Run-time start check: free video memory beyond the recorded vramGb. Differs on purpose from local-limits.json
# vramReserveGb (setup --fit: card memory the server may not take; budget = card total - reserve).
VRAM_SPARE_GB, RAM_SPARE_GB = 1.0, 2.0
PROBE_SECONDS = sessions_pi_server_os.PROBE_SECONDS
HEALTH_PAUSE_SECONDS = 0.5
TAIL_LINES, TAIL_BYTES = 20, 16384
MODELS_ROUTE = '/models'  # under baseUrl (.../v1)
KEYED_ROUTE = '/props'  # llama-server: needs the key while its /v1/models stays public (j299 review I4)
ORPHAN = ' (orphan: run pi local stop)'
PORT_HELD_NOTE = ' (port held by a program Sinter did not start)'
INTENT_KEYS = ('starting', 'launcherPid', 'launcherStart')
RESOURCE_SIGN = re.compile(r'out of memory|failed to allocate|cudaMalloc failed|unable to allocate|not enough memory'
                           r'|ErrorOutOfDeviceMemory', re.IGNORECASE)

SPAWN = sessions_pi_server_os.spawn
HTTP_GET = sessions_pi_server_os.http_get
MONOTONIC = time.monotonic
SLEEP = time.sleep

SERVER_BUSY = 'Another pi command is starting or stopping this local model server ({holder}). Its lock: {path}.'
PORT_FOREIGN = ('Port {port} ({url}) answers, but no server Sinter started for {provider} is up: another program holds '
                'it. Stop that program, or set {provider} up on another port.')
OTHER_SERVER_UP = ('Another local model server is up ({other}): one on-demand server per machine. Wait for its runs '
                   'to end, or pi local stop {other}.')
HAND_HELD = ('GPU held by engine: {holder}. A hand start waits on no wake: run it again once that step ends '
             "(sessions.py gpu shows the holds), or pi local start {provider} --force from the user's terminal.")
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
NOT_LOCAL = '{provider} is on-demand, so its server runs on this machine: its baseUrl {url} is not a loopback address.'
LOG_FAILED = 'The server log {path} cannot be rotated ({detail}): close what holds it open, then run again.'
NOT_UP = 'No local model server of {provider} is up.'
LEASE_GONE = 'The local model server of {provider} holds no lease for {job} now (stopped meanwhile): run again.'
JOB_HELD = ('{job} already holds the local model server of {provider}: another pi run of {job} is starting. Run '
            'again once it ends (pi status shows it).')
NOT_YOURS = "Not stopped: other sessions use {provider} ({uses}): only the user's terminal stops it."


class MachineBusy(Exception):
    """The machine cannot take the server now (busy, memory short, another server up, a GPU holder): exit 75
    (sessions_busy.MACHINE_BUSY); the message names why."""


class OutOfMemory(MachineBusy):
    """A start whose log tail shows the load ran out of memory: a wait for a run (75); a fit's trial load did not
    load (j374 D1)."""


class NotLoaded(Refusal):
    """A start that exited or was not ready within healthSeconds, no resource sign in its log, the machine not busy
    once it stopped: a fit's trial load did not load (j374 D1); for every other caller a Refusal as before."""


class NotReady(NotLoaded):
    """NotLoaded by the healthSeconds timeout: a cold first load may need longer, so a fit tries that size once more
    (j374 spec 2.2 D1)."""


class _Unverified(Exception):
    def __init__(self, why: str, resource: bool, timed_out: bool = False) -> None:
        super().__init__(why)
        self.resource = resource  # not ready or exited: a resource sign or busy now makes it MachineBusy
        self.timed_out = timed_out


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


def _log(env: Mapping[str, str], provider: str) -> Path:
    return local_root(env) / 'logs' / server_file(env, provider, '.log').name


@contextlib.contextmanager
def server_lock(env: Mapping[str, str], provider: str, now: datetime, wait_seconds: float) -> Iterator[None]:
    with pi_file_lock(server_file(env, provider, '.lock'), now, SERVER_BUSY, wait_seconds):
        yield


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime(STAMP_FORMAT)


def _provider(env: Mapping[str, str], name: str) -> LocalProvider | None:
    try:
        return load_models(state_dir(env)).local.get(name)
    except Refusal:
        return None


def _lock_wait(p: LocalProvider | None) -> float:
    return p.health_seconds + p.stop_grace_seconds + LOCK_SLACK_SECONDS if p is not None else UNKNOWN_LOCK_WAIT


# -- leases ---------------------------------------------------------------------------------------------------------


def _leases(record: dict[str, Any]) -> list[dict[str, Any]]:
    leases = record.get('leases')
    return [lease for lease in leases if isinstance(lease, dict)] if isinstance(leases, list) else []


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
    pid = _server_int(lease.get('pid'))
    return pid is not None and _alive(pid, lease.get('start'), lease.get('view'))


def _kept_up(lease: dict[str, Any], job_live_of: Callable[[str, str], bool] | None) -> bool:
    if lease.get('keepUp') is not True:
        return False
    pid = _server_int(lease.get('sessionPid'))
    if pid is not None and not _alive(pid, lease.get('sessionStart'), lease.get('view')):
        return False
    return job_live_of is None or job_live_of(*_key_of(lease))


def _session_held(lease: dict[str, Any]) -> bool:
    """A Pi session's lease (stage 2 D6, sessions_pi_lease): live while its Pi process runs."""
    return lease.get('piSession') is True and _alive(lease.get('sessionPid'), lease.get('sessionStart'),
                                                     lease.get('view'))


def _lease_live(state: Path, lease: dict[str, Any], job_live_of: Callable[[str, str], bool] | None) -> bool:
    return _run_live(state, lease) or _kept_up(lease, job_live_of) or _session_held(lease)


def _lease_data(lease: Lease, env: Mapping[str, str]) -> dict[str, Any]:
    session_pid, session_start = holder_process(env) if lease.keep_up else (None, None)
    return {'root': root_key(lease.root), 'job': lease.job, 'run': lease.run, 'pid': lease.pid, 'start': lease.start,
            'view': lease.view, 'keepUp': lease.keep_up, 'session': lease.session, 'sessionPid': session_pid,
            'sessionStart': session_start}


# -- the probe before a stop ----------------------------------------------------------------------------------------


def _unverified_answers(env: Mapping[str, str], name: str, p: LocalProvider | None) -> bool | None:
    """Lock-free, before server.lock (probes outside every lock): unless the recorded process is proven ours (its
    stop kills it), whether the provider's own base URL answers (F2, j681: dead, absent or garbage pids and other
    programs too). None: never probed (a stop takes it as answering): a process proven ours, the provider removed
    (F4: never the record's baseUrl), a URL off this machine, or from a nested view any record not of that view, a
    hold marker or pid-less record too (the Bash sandbox may not reach the host's server: silent proves nothing)."""
    record = _read_file(server_json(env, name)) or {}
    pid, start, view = _process_of(env, name, record)
    if pid is not None and _alive(pid, start, view) and _ownership(record, pid, start, view, p) == OURS:
        return None
    if pid_view() not in HOST_VIEWS and (view if pid is not None else record.get('view')) != pid_view():
        return None
    if p is None or not is_loopback(p.base_url):
        return None
    return _get(p.base_url.rstrip('/') + MODELS_ROUTE, None)[0] is not None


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


def served_ids(body: bytes) -> list[str]:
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
        record = _read_file(server_json(env, name))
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
            raise _Unverified(NOT_READY.format(seconds=p.health_seconds), resource=True, timed_out=True)
        SLEEP(HEALTH_PAUSE_SECONDS)
    served = served_ids(body)
    if p.alias not in served:
        raise _Unverified(OTHER_MODEL.format(served=', '.join(served) or 'no model', alias=p.alias), resource=False)
    route = models if _get(models, None)[0] == 401 else _origin(p.base_url) + KEYED_ROUTE
    without, with_key = _get(route, None)[0], _get(route, key)[0]
    if without != 401 or with_key != 200:
        raise _Unverified(KEY_NOT_ENFORCED.format(route=route, without=without, with_key=with_key), resource=False)


def _tail(log: Path, since: int = 0) -> str:
    """The log's last lines from byte `since` on: a start passes the size noted before its spawn (the log is appended
    across starts), so an earlier start's lines never count for this one (T1 re-review A-1)."""
    try:
        with open(log, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(since, handle.tell() - TAIL_BYTES))
            raw = handle.read()
    except OSError:
        return '(no log)'
    return '\n'.join(raw.decode('utf-8', 'replace').splitlines()[-TAIL_LINES:]) or '(empty)'


def _log_size(log: Path) -> int:
    try:
        return log.stat().st_size
    except OSError:
        return 0


def _failure(env: Mapping[str, str], p: LocalProvider, failure: _Unverified, tail: str | None = None) -> Exception:
    """`tail` read before the failed server's stop; the caller stops it first, so busy now never counts that server's
    own load (j374 T1 review M-2)."""
    tail = _tail(_log(env, p.name)) if tail is None else tail
    if failure.resource:
        sign = next((line.strip() for line in tail.splitlines() if RESOURCE_SIGN.search(line)), None)
        if sign is not None:
            return OutOfMemory(OUT_OF_MEMORY.format(provider=p.name, line=sign))
        reasons = sessions_busy.busy_reasons(env)
        if reasons:
            return MachineBusy(BUSY_NOW.format(reasons='; '.join(reasons)))
        did_not_load = NotReady if failure.timed_out else NotLoaded
        return did_not_load(UNVERIFIED.format(provider=p.name, why=failure, tail=tail))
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
        record = _read_file(path) if is_local_name(path.stem) else None
        if path.stem != name and record and _record_up(env, path.stem, record):
            return Holder('local', '', '', None, None, '', '', '', SERVER_WHAT + path.stem)
    return None


def _busy(holder: Holder, lease: Lease | None, provider: str) -> MachineBusy:
    """Why a start waits (final review I2): another server; for a hand start (no waiter) an engine holder and
    --force; for a run refused_text (its own engine step: only its release frees it, so no wake is promised)."""
    if holder.kind == 'local':  # a local take's only local blocker: another on-demand server
        return MachineBusy(OTHER_SERVER_UP.format(other=holder.what.removeprefix(SERVER_WHAT)))
    if lease is None:
        return MachineBusy(HAND_HELD.format(holder=holder_text(holder), provider=provider))
    return MachineBusy(refused_text(holder, lease.root, lease.session))


def _wait_or_free(env: Mapping[str, str], p: LocalProvider, lease: Lease | None, now: datetime,
                  job_open_of: Callable[[str, str], bool]) -> None:
    """Before the memory check (another server or an engine step holds that memory): blocked -> MachineBusy, the
    run's waiter recorded in gpu.lock's check (D2b); a hand start records none. Free: _start's take checks again."""
    if lease is None:
        other = _other_holder(env, p.name)
        if other is not None:
            raise _busy(other, lease, p.name)
        return
    waiter = Waiter(root_key(lease.root), lease.session, lease.job, 'local')
    try:
        blocker = gpu_wait(env, 'local', now, [], [], job_open_of, waiter, lambda: _other_holder(env, p.name))
    except GpuUnreachable as error:
        raise Refusal(str(error)) from None
    except GpuBusy as busy:  # final review M3: gpu.lock busy past its wait is a wait (75)
        raise MachineBusy(str(busy)) from None
    if blocker is not None:
        raise _busy(blocker, lease, p.name)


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
    """A live server proven ours only (F5, j681: acquire checks proven_ours first): verify, add the lease."""
    mine = (root_key(lease.root), lease.job) if lease is not None else None
    state = state_dir(env)
    if lease is not None and any(_key_of(item) == mine and _server_int(item.get('pid')) != lease.pid
                                 and _run_live(state, item) for item in _leases(record)):
        raise Refusal(JOB_HELD.format(job=lease.job, provider=p.name))  # M1: never another run's lease of the job
    process = (int(record['pid']), _server_int(record.get('start')), record.get('view'))
    try:
        _verify(p, key, process, MONOTONIC() + p.health_seconds)
    except _Unverified as failure:
        raise Refusal(UNVERIFIED.format(provider=p.name, why=failure, tail=_tail(_log(env, p.name)))) from None
    leases = [item for item in _leases(record) if _key_of(item) != mine]
    if lease is not None:
        leases.append(_lease_data(lease, env))
    _write(server_json(env, p.name), {**record, 'leases': leases,
                                      'startedBy': 'hand' if started_by == 'hand' else record.get('startedBy')})


def _start(env: Mapping[str, str], p: LocalProvider, lease: Lease | None, started_by: str, key: str,
           now: datetime, servers: list[Holder], job_open_of: Callable[[str, str], bool], force: bool) -> None:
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
                             lambda: _other_holder(env, p.name), force=force)
        if not taken:
            raise _busy(holder, lease, p.name)
    except GpuUnreachable as error:  # the waiters its record's removal freed ride on the refusal (N1)
        raise carrying(Refusal(str(error)), _clear(env, p.name, record, now, waiter)) from None
    except GpuBusy as busy:  # M3: a wait (75), as at the check
        raise carrying(MachineBusy(str(busy)), _clear(env, p.name, record, now, waiter)) from None
    except Exception as error:
        raise carrying(error, _clear(env, p.name, record, now, waiter))
    logged = _log_size(log)
    try:
        pid, start = SPAWN(list(p.start), log, pidfile)
        if _server_int(start) is None:  # F1: a record without its start is never proof, so never killable
            raise OSError('no start time read for its process')
    except OSError as error:  # ledger T4-OS1: a launcher failing after the server started: stop its pidfile's
        failed = Refusal(SPAWN_FAILED.format(provider=p.name, detail=error))
        try:  # acquire found the port silent before this start
            woken = _stop_locked(env, p.name, record, p, now, keep=waiter, port_was_silent=True)
        except Refusal as unstopped:
            raise carrying(Refusal(f'{failed}\n{unstopped}'), woken_of(unstopped)) from None
        raise carrying(failed, woken) from None
    except Exception as error:
        raise carrying(error, _clear(env, p.name, record, now, waiter))
    record = {**{name: value for name, value in record.items() if name not in INTENT_KEYS}, 'pid': pid,
              'start': start}
    try:
        _write(path, record)
        _remove_server_file(pidfile)
        _verify(p, key, (pid, start, record['view']), MONOTONIC() + p.health_seconds)
    except Exception as failure:  # any failure after spawn: stop what this process started
        tail = _tail(log, logged) if isinstance(failure, _Unverified) else ''  # what this start logged
        try:
            woken = _stop_locked(env, p.name, record, p, now, port_was_silent=True)
        except Refusal as unstopped:  # N5: why the start failed first, then why its process was left
            reported = _failure(env, p, failure, tail) if isinstance(failure, _Unverified) else failure
            raise carrying(Refusal(f'{reported}\n{unstopped}'), woken_of(unstopped)) from None
        if not isinstance(failure, _Unverified):
            raise carrying(failure, woken)
        raise carrying(_failure(env, p, failure, tail), woken) from None  # busy read with it stopped (M-2)


def acquire(env: Mapping[str, str], p: LocalProvider, lease: Lease | None, started_by: Literal['run', 'hand'],
            now: datetime, job_open_of: Callable[[str, str], bool], force: bool = False) -> None:
    """The provider's server up and verified, `lease` held on it (none for a hand start or --measure). A live one:
    verify, add the lease. Else: the port answering -> Refusal(PORT_FOREIGN); another server up or an engine holder
    -> MachineBusy, the run's waiter recorded under gpu.lock; busy, memory short, server.lock busy past its wait (M6)
    -> MachineBusy; then spawn, record, verify; any failure after spawn stops it (resource sign or busy now ->
    MachineBusy, else Refusal with the log tail). `force` (pi local start --force, M9): a live engine holder does not
    refuse the start; another server still does."""
    refusal = _start_refusal(p)
    if refusal is not None:
        raise Refusal(refusal)
    key = required_key(p, env)  # M3: a server Sinter starts always takes its key; a keyless record refused here
    servers = live_servers(env)  # before any lock (D2d), probes too
    own = _read_file(server_json(env, p.name))
    answering = not (own and _record_up(env, p.name, own)) and _get(p.base_url.rstrip('/') + MODELS_ROUTE, None)[0] \
        is not None
    unverified = _unverified_answers(env, p.name, p)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(server_lock(env, p.name, now, _lock_wait(p)))
        except Refusal as busy:  # another start or stop outlasts the bounded wait: a wait, exit 75 (M6)
            raise MachineBusy(str(busy)) from None
        record = _read_file(server_json(env, p.name), locked=True)
        if record is not None and (_starting(record) or not _server_live(record) or not proven_ours(record, p)):
            try:  # F5: a live record not proven ours is never joined; PortHeld and UNCHECKABLE refuse this start
                _stop_locked(env, p.name, record, p, now, unverified)  # a start that never finished, or ended
            except NotOurs as note:  # its record went; this start goes on
                print(note, file=sys.stderr)
            record = None
        if record is not None:
            _join(env, p, record, lease, started_by, key)
            return
        if answering:
            raise Refusal(PORT_FOREIGN.format(port=urlsplit(p.base_url).port, url=p.base_url, provider=p.name))
        _wait_or_free(env, p, lease, now, job_open_of)
        _check_room(env, p)
        _start(env, p, lease, started_by, key, now, servers, job_open_of, force)


# -- leases, reconcile, stop ----------------------------------------------------------------------------------------


def update_lease(env: Mapping[str, str], provider: str, lease_key: tuple[str, str], run: str, pid: int,
                 start: int | None, now: datetime | None = None) -> None:
    """The lease moves from the dispatching pi run to its runner: run id, runner pid + start."""
    wanted = (root_key(lease_key[0]), lease_key[1])
    with server_lock(env, provider, now or datetime.now(timezone.utc), _lock_wait(_provider(env, provider))):
        record = _read_file(server_json(env, provider), locked=True) or {}
        leases = _leases(record)
        if not any(_key_of(lease) == wanted for lease in leases):
            raise Refusal(LEASE_GONE.format(provider=provider, job=lease_key[1]))
        _write(server_json(env, provider), {**record, 'leases': [
            {**lease, 'run': run, 'pid': pid, 'start': start, 'view': pid_view()} if _key_of(lease) == wanted
            else lease for lease in leases]})


def drop_lease(env: Mapping[str, str], provider: str, lease_key: tuple[str, str], now: datetime,
               job_live_of: Callable[[str, str], bool] = job_not_closed, whole: bool = False) -> list[Waiter]:
    """A run ended: its lease goes (a keep-up one keeps its keep-up part; `whole`, a run that never started, M2: not
    even that); a run-started server with no live lease left stops, after its exit the waiters are freed and returned.
    server.lock busy past its wait: the lease stays for reconcile_local (its run record has ended) and [] returns; a
    Refusal under it is printed, the waiters it carries return (NotOurs: the record went)."""
    p, wanted = _provider(env, provider), (root_key(lease_key[0]), lease_key[1])
    answering = _unverified_answers(env, provider, p)
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(server_lock(env, provider, now, _lock_wait(p)))
        except Refusal:
            return []
        try:
            return _drop_locked(env, provider, p, wanted, now, job_live_of, answering, whole)
        except Refusal as failure:  # record unreadable, a stop that cannot end or check the process, or NotOurs
            print(failure, file=sys.stderr)
            return woken_of(failure)


def _released(lease: dict[str, Any]) -> dict[str, Any] | None:
    """The dropped lease (I1: no other changes): gone, or a keep-up one without its run part."""
    return {**lease, 'run': '', 'pid': None, 'start': None} if lease.get('keepUp') is True else None


def _drop_locked(env: Mapping[str, str], provider: str, p: LocalProvider | None, wanted: tuple[str, str],
                 now: datetime, job_live_of: Callable[[str, str], bool], answering: bool | None,
                 whole: bool = False) -> list[Waiter]:
    record = _read_file(server_json(env, provider), locked=True)
    if not record or _starting(record):
        return []
    leases = [(None if whole else _released(lease)) if _key_of(lease) == wanted else lease for lease in _leases(record)]
    kept = [lease for lease in leases if lease is not None]
    record = {**record, 'leases': kept}
    _write(server_json(env, provider), record)
    state = state_dir(env)
    if _server_live(record) and (record.get('startedBy') != 'run'
                                 or any(_lease_live(state, lease, job_live_of) for lease in kept)):
        return []
    return _stop_locked(env, provider, record, p, now, answering)


def _settle(env: Mapping[str, str], name: str, now: datetime, job_live_of: Callable[[str, str], bool],
            answering: bool | None) -> list[Waiter]:
    record, p = _read_file(server_json(env, name), locked=True), _provider(env, name)
    if record is None:
        record = {}
        if not _pidfile(env, name).exists():
            return []
    elif not _starting(record) and _server_live(record):
        state = state_dir(env)
        live = [lease for lease in _leases(record) if _lease_live(state, lease, job_live_of)]
        if len(live) != len(_leases(record)):
            record = {**record, 'leases': live}
            _write(server_json(env, name), record)
        if record.get('startedBy') != 'run' or live:
            return []
    return _stop_locked(env, name, record, p, now, answering)  # orphan, leftover start, or one that ended


def reconcile_local(env: Mapping[str, str], now: datetime, job_live_of: Callable[[str, str], bool]) -> list[Waiter]:
    """Pi verbs only (D2c): dead leases dropped (a keep-up one when its session ended or its job closed), orphans,
    leftover starts and ended servers stopped and cleared. A server.lock held by a live process is skipped."""
    woken: list[Waiter] = []
    for name in server_names(env):
        answering = _unverified_answers(env, name, _provider(env, name))
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(server_lock(env, name, now, 0.0))
            except Refusal:
                continue
            try:
                woken += _settle(env, name, now, job_live_of, answering)
            except Refusal as failure:
                print(failure, file=sys.stderr)
                woken += woken_of(failure)
    return woken


def _dispatcher(state: Path, lease: dict[str, Any]) -> object:
    """Who dispatched the run a lease holds the server for: its run record's `dispatcher`; before update_lease the
    lease's own session (the dispatching pi run holds it); None when the record cannot be read now."""
    run = lease.get('run')
    if not (isinstance(run, str) and run):
        return lease.get('session')
    try:
        view = read_run(state, run)
    except OSError:
        return None
    return view.record.get('dispatcher') if view is not None else None


def _refuse_others(state: Path, provider: str, record: dict[str, Any], caller: frozenset[str] | None,
                   job_live_of: Callable[[str, str], bool]) -> None:
    """I1, ruling T5-d: a session (`caller` = its ids; None = the user's terminal, never refused) stops a server only
    when every live lease on it is its own: its runs, its keep-up (a Pi session's never is, D6). Else
    Refusal(NOT_YOURS) naming the others' uses."""
    if caller is None:
        return
    uses = []
    for lease in _leases(record):
        dispatcher, session = _dispatcher(state, lease), lease.get('session')
        if _run_live(state, lease) and not (isinstance(dispatcher, str) and dispatcher in caller):
            uses.append(f'run {lease.get("run") or "starting for " + str(lease.get("job"))}')
        if _kept_up(lease, job_live_of) and not (isinstance(session, str) and session in caller):
            uses.append(f'kept up by {str(session)[:8]} {lease.get("job")}')
        if _session_held(lease):
            uses.append(f'Pi session {str(session)[:8]}')
    if uses:
        raise Refusal(NOT_YOURS.format(provider=provider, uses=', '.join(dict.fromkeys(uses))))  # a row once


def stop_server(env: Mapping[str, str], provider: str, now: datetime, end_run: Callable[[str], None],
                caller: frozenset[str] | None = None, job_live_of: Callable[[str, str], bool] = job_not_closed,
                unsaved: LocalProvider | None = None, spare_session_leases: bool = False) -> list[Waiter]:
    """`pi local stop`: live runs on it end first through `end_run` (the existing stop path, outside server.lock),
    then the server stops; returns the waiters freed. Refusal(NOT_UP) with none. NotOurs when the recorded pid is
    another program (its record went, never killed): it carries the waiters freed (woken_of); the caller prints
    their wake lines and the refusal, and exits non-zero (M5, N3). `caller`: a session's ids is refused before any
    kill, and again under server.lock, while another session's live lease is on it (_refuse_others); None (default)
    = the user's terminal, never refused: a session-facing caller passes its ids (ledger T5-N5). `unsaved`: the
    provider object the server was started with when it is not the saved record (a fit's trial load, j374 D2): its
    probe and ownership check use it; with the saved record its checksum differs (UNCHECKABLE, the server stays).
    `spare_session_leases` (a bare stop, D6): a live Pi session's lease under server.lock -> SessionLeaseKept
    (sessions_pi_lease), nothing stopped; the caller's lock-free check before it is advice only."""
    record = _read_file(server_json(env, provider))
    if record is None and not _pidfile(env, provider).exists():
        raise Refusal(NOT_UP.format(provider=provider))
    state = state_dir(env)
    _refuse_others(state, provider, record or {}, caller, job_live_of)
    for lease in _leases(record or {}):
        if isinstance(lease.get('run'), str) and lease['run'] and _run_live(state, lease):
            end_run(lease['run'])
    p = unsaved if unsaved is not None else _provider(env, provider)
    answering = _unverified_answers(env, provider, p)
    with server_lock(env, provider, now, _lock_wait(p)):
        record = _read_file(server_json(env, provider), locked=True)
        if record is None and not _pidfile(env, provider).exists():
            return []  # its last run's end stopped it meanwhile
        _refuse_others(state, provider, record or {}, caller, job_live_of)  # another session's run joined meanwhile
        if spare_session_leases:
            import sessions_pi_lease  # call time: it imports this module
            sessions_pi_lease.spare_session_leases(record or {})  # a Pi session's lease landed meanwhile: kept
        return _stop_locked(env, provider, record or {}, p, now, answering)


# -- readers without the lock ---------------------------------------------------------------------------------------


def live_servers(env: Mapping[str, str]) -> list[Holder]:
    """Every server server.json names as a gpu:local holder (D5b), read without its lock: a start while its launcher
    or its process runs; a run-started one with no live lease named as an orphan (D2c)."""
    found, state = [], state_dir(env)
    for path in sorted(_servers(env).glob('*.json')):
        record, name = (_read_file(path), path.stem) if is_local_name(path.stem) else (None, '')
        if not record or not _record_up(env, name, record):
            continue
        held = _holder_of(record)
        since, view = str(record.get('since', '')), str(record.get('view', ''))
        pid, start = _server_int(record.get('pid')), _server_int(record.get('start'))
        live = [lease for lease in _leases(record) if _lease_live(state, lease, None)]
        if port_held(record):
            found.append(Holder('local', '', '', None, None, view, '', since, f'{SERVER_WHAT}{name}{PORT_HELD_NOTE}'))
        elif _starting(record):
            found.append(Holder('local', str(held.get('root', '')), str(held.get('session', '')), None, None, view,
                                str(held.get('job', '')), since, f'{SERVER_WHAT}{name} (starting)'))
        elif record.get('startedBy') == 'hand':
            found.append(Holder('local', '', '', pid, start, view, '', since, f'{SERVER_WHAT}{name}, started by hand'))
        elif not live:
            found.append(Holder('local', '', '', pid, start, view, '', since, f'{SERVER_WHAT}{name}{ORPHAN}'))
        else:  # a Pi session's row is no Claude Code session: named in `what` (D6)
            first = live[0]
            row = str(first.get('session', ''))[:8] if _session_held(first) else ''
            session, job = ('', '') if row else (str(first.get('session', '')), str(first.get('job', '')))
            found.append(Holder('local', str(first.get('root', '')), session, pid, start, view, job, since,
                                SERVER_WHAT + name + (f', Pi session {row}' if row else '')))
    return found


def server_up(env: Mapping[str, str], provider: str) -> bool:
    """Whether `provider`'s server holds the GPU now (final review M2: its hold ends once not), read without
    server.lock by gpu.lock holders: up or starting (_record_up); a record that cannot be read now counts as up. No
    record, or a name no provider can have: not up."""
    record = _read_file(server_json(env, provider)) if is_local_name(provider) else None
    return record is not None and (record == {} or _record_up(env, provider, record))


def status_lines(env: Mapping[str, str], now: datetime) -> list[str]:
    """`pi local status` and the board: `Local model: <provider> up, started by <run|hand>[, kept up by <session>
    j<id>][, Pi session <row[:8]>][, runs: ...][, orphan: ...]`, or `starting`."""
    lines, state = [], state_dir(env)
    for path in sorted(_servers(env).glob('*.json')):
        record, name = (_read_file(path), path.stem) if is_local_name(path.stem) else (None, '')
        if not record or not _record_up(env, name, record):
            continue
        if port_held(record) or _starting(record):
            lines.append(f'Local model: {name} ' + ('held' + PORT_HELD_NOTE if port_held(record) else 'starting'))
            continue
        parts = [f'Local model: {name} up, started by {record.get("startedBy")}']
        leases = _leases(record)
        parts += [f'kept up by {str(lease.get("session", ""))[:8]} {lease.get("job")}' for lease in leases
                  if _kept_up(lease, None)]
        parts += dict.fromkeys(f'Pi session {str(lease.get("session", ""))[:8]}' for lease in leases
                               if _session_held(lease))  # two Pi processes on one row: named once
        runs = [str(lease['run']) for lease in leases if lease.get('run') and _run_live(state, lease)]
        if runs:
            parts.append('runs: ' + ', '.join(runs))
        if record.get('startedBy') == 'run' and not any(_lease_live(state, lease, None) for lease in leases):
            parts.append(ORPHAN.strip(' ()'))
        lines.append(', '.join(parts))
    return lines
