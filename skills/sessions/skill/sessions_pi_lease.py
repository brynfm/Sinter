"""`pi session lease --provider P` (j350 stage 2 spec D6, lease side): Sinter's Pi extension keeps the on-demand local
model server its Pi process uses up while that process runs. The Pi process = SINTER_PI_PID, taken only when it is this
command or a process above it (fail closed: a walk that fails, or a start that cannot be read, refuses before any
write); the session = PI_SESSION_ID stripped. One lease per Pi process (job `pi-session:<pid>:<start>`), in
server.json's leases: this process's leases on other servers go first (a run-started server left with no live lease
stops: sessions_pi_server.drop_lease), then P's added or replaced under its server.lock. Live while that process runs
(sessions_pi_server._session_held), so every lease reader follows. Pi caller as the other `pi session` verbs (the D2
gate in sessions.py); no join, no coordinator: the project = where Pi started, mapped to the main tree. Output: one JSON
line `{local, leased, pending, line, key}`; `pending` = a lease of this process left on another server (its lock busy,
its file unreadable): the extension asks again. The project is only the lease's `root` key: no session file yet, or
none (--no-session) -> this command's cwd, the hook's rule (T7-d), so a fresh session leases at session_start. Stop
side (D6): a bare `pi local stop` keeps a server a live Pi session leases (KEPT, a session's stop KEPT_FOR_SESSION;
checked lock-free, decided under server.lock: SessionLeaseKept); named, it stops (CUT_OFF names them).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import outside_hook_core as core
import sessions_directory
import sessions_outside as outside
import sessions_pi_identity as identity
import sessions_pi_server as server
import sessions_process_chain
from outside_hook_process import pid_from_text
from sessions_base import Refusal, process_creation_time
from sessions_gpu import GpuUnreachable, root_key
from sessions_land_state import pid_view
from sessions_pi_caller import PI_SESSION_FILE_ENV, _pi_main_project, _pi_started_in, _pi_value, pi_context
from sessions_pi_local import LocalProvider, is_local_name
from sessions_pi_server_stop import _read_file, _write, server_json, server_names
from sessions_pi_state import load_models, state_dir

LEASE_JOB = 'pi-session:{pid}:{start}'
STARTING_FOR_SESSION = 'Local model {provider} is starting: the lease is taken at the next turn.'
NOT_UP_FOR_SESSION = 'Local model {provider} is not up: the person starts it with `pi local start {provider}`.'
NO_PI_PID = ("SINTER_PI_PID names no process (Sinter's extension sets it to Pi's own): quit and start Pi again "
             'without -ne; no lease taken.')
NOT_ABOVE = ('SINTER_PI_PID {pid} is not a process above this command: a lease follows only the Pi process that runs '
             'it; none taken.')
WALK_FAILED = 'Cannot read the processes above this command ({error}): no lease taken.'
NO_START = 'Cannot read when Pi process {pid} started: no lease taken.'
KEPT = 'Local model {name} kept: Pi session {row} uses it (name it to stop anyway).'
KEPT_FOR_SESSION = "Local model {name} kept: Pi session {row} uses it (only the user's terminal stops it)."
CUT_OFF = 'Cut off: Pi session {row} used local model {name} (start it again: pi local start {name}).'


class SessionLeaseKept(Exception):
    """A bare `pi local stop` found a live Pi session's lease under server.lock: nothing stopped. `rows` = row[:8]."""

    def __init__(self, rows: tuple[str, ...]) -> None:
        super().__init__(', '.join(rows))
        self.rows = rows


def run_lease(env: Mapping[str, str], now: datetime, provider: str,
              ancestors: Callable[[], list[int]] | None = None) -> int:
    """The lease for this Pi process on `provider`'s server; prints `{local, leased, pending, line, key}`, key
    `lease:<provider>:<local-false|starting|not-up|leased>`. `ancestors`: this process and those above it (default:
    _process_chain). Refusal before any write: not a Pi session, no session id, a session file with no readable
    header, SINTER_PI_PID not a pid or not above, the walk failing, its start unreadable, models.json damaged."""
    session = _session(env)
    project = _project(env)
    pid, start = _pi_process(env, ancestors or _process_chain)
    job = LEASE_JOB.format(pid=pid, start=start)
    local = _on_demand(env, provider)
    pending = _drop_elsewhere(env, now, local.name if local is not None else None, job)
    if local is None:
        found, line = 'local-false', None
    else:
        found = _lease(env, now, local, {
            'root': root_key(project), 'job': job, 'run': '', 'pid': None, 'start': None, 'keepUp': False,
            'session': session, 'piSession': True, 'sessionPid': pid, 'sessionStart': start, 'view': pid_view()})
        line = {'starting': STARTING_FOR_SESSION, 'not-up': NOT_UP_FOR_SESSION}.get(found)
    print(json.dumps({'local': local is not None, 'leased': found == 'leased', 'pending': pending,
                      'line': line.format(provider=provider) if line else None, 'key': f'lease:{provider}:{found}'}))
    return 0


def _session(env: Mapping[str, str]) -> str:
    """PI_SESSION_ID stripped (spec D2's env side: sessions._dispatch ran the gate with its ancestor walk); blank, or
    no valid id, refused. No Pi keys: the refusal the other `pi session` verbs give (sessions_outside.outside_caller:
    Claude Code by its env key or a claude above, else the harness's no-id text)."""
    context = pi_context(env, lambda: ())
    texts = outside.PI.texts
    if context.kind == 'none':
        claude = 'CLAUDE_CODE_SESSION_ID' in env or 'claude' in sessions_directory._markers_above()
        raise Refusal(texts.only if claude else texts.no_id)
    session = context.session_id
    if context.kind != 'caller' or session is None or not outside.valid_conversation(session):
        raise Refusal(context.reason if context.kind == 'refused' else texts.no_id)
    return session


def _project(env: Mapping[str, str]) -> Path:
    """Where Pi started, mapped to the main tree: the session file's header `cwd`. Path empty (--no-session) or not on
    disk yet (Pi writes it at the first persisted message, after session_start): this command's cwd, Pi's ctx.cwd
    (the extension spawns there; final review I1)."""
    session_file = _pi_value(env, PI_SESSION_FILE_ENV).strip()
    if not session_file or not os.path.exists(session_file):
        return _pi_main_project(Path.cwd())
    return _pi_main_project(_pi_started_in(session_file))


def _pi_process(env: Mapping[str, str], ancestors: Callable[[], list[int]]) -> tuple[int, int]:
    """SINTER_PI_PID and its start, when it is this process or one above it."""
    pid = pid_from_text(_pi_value(env, core.PI_PID_ENV))
    if pid is None:
        raise Refusal(NO_PI_PID)
    try:
        chain = list(ancestors())
    except Exception as error:  # noqa: BLE001 - fail closed, as sessions_pi_identity.worker_refusal
        raise Refusal(WALK_FAILED.format(error=f'{type(error).__name__}: {error}')) from None
    if pid not in chain:
        raise Refusal(NOT_ABOVE.format(pid=pid))
    start = process_creation_time(pid)
    if start is None:  # a lease on the pid alone would outlive Pi in a reused pid
        raise Refusal(NO_START.format(pid=pid))
    return pid, start


def _process_chain(platform: str = sys.platform) -> list[int]:
    """This process and the processes above it. Windows: one snapshot, creation times checked
    (sessions_pi_identity._ancestor_pids); Linux /proc stat, macOS `ps` (sessions_process_chain._posix_parent: an
    orphan is re-parented, its parent pid always live). Another platform: OSError, so a refusal."""
    if platform == 'win32':
        return identity._ancestor_pids()
    if platform.startswith('linux') or platform == 'darwin':
        return identity.chain_pids(os.getpid(), sessions_process_chain._posix_parent, None)
    raise OSError(f'no process walk on {platform}')


def _on_demand(env: Mapping[str, str], provider: str) -> LocalProvider | None:
    """`provider` when it names a saved on-demand local provider (its name checked before any path is built).
    models.json damaged: MODELS_DAMAGED raised, before any write (I1: read as cloud, it would drop the lease and leave
    a run-started server to stop under a live Pi)."""
    if not is_local_name(provider):
        return None
    local = load_models(state_dir(env)).local.get(provider)
    return local if local is not None and local.mode == 'on-demand' else None


def _own(lease: dict[str, Any], job: str) -> bool:
    return lease.get('piSession') is True and lease.get('job') == job


def _own_keys(env: Mapping[str, str], name: str, job: str) -> list[tuple[str, str]] | None:
    """The keys of this process's leases in `name`'s server.json, read lock-free; None when it cannot be read now
    (locked=True only makes that raise, so it is told from a file with no record)."""
    try:
        record = _read_file(server_json(env, name), locked=True) or {}
    except Refusal:
        return None
    return list(dict.fromkeys(server._key_of(lease) for lease in server._leases(record) if _own(lease, job)))


def _drop_elsewhere(env: Mapping[str, str], now: datetime, keep: str | None, job: str) -> bool:
    """This process's leases on every server but `keep`'s dropped (read lock-free first: most hold none). True
    (pending) when one may be left: its server.lock busy (drop_lease answers [] for busy and done alike, so the file is
    read again), or its server.json unreadable. The waiters a stop frees stay in gpu.json's freed list (go, the board
    and pi status show them): stdout is the JSON line."""
    pending = False
    for name in server_names(env):
        keys = [] if name == keep else _own_keys(env, name, job)
        for key in keys or []:
            try:
                server.drop_lease(env, name, key, now, whole=True)
            except GpuUnreachable as error:
                print(error, file=sys.stderr)
        if keys is None or (keys and _own_keys(env, name, job) != []):
            pending = True
    return pending


def _lease(env: Mapping[str, str], now: datetime, local: LocalProvider, wanted: dict[str, Any]) -> str:
    """`starting`, `not-up` (nothing written either way) or `leased`: `wanted` added under server.lock, replacing this
    process's own. A start holds server.lock through its verify: read lock-free first, so a turn never waits on it."""
    path = server_json(env, local.name)
    seen = _read_file(path)
    if seen is None:
        return 'not-up'
    if seen and server._starting(seen) and server._record_up(env, local.name, seen):
        return 'starting'
    with server.server_lock(env, local.name, now, server._lock_wait(local)):
        record = _read_file(path, locked=True)
        if not record or server.port_held(record) or not server._record_up(env, local.name, record):
            return 'not-up'  # a hold marker (j681): no server of Sinter's to lease
        if server._starting(record):
            return 'starting'
        leases = [lease for lease in server._leases(record) if not _own(lease, wanted['job'])]
        _write(path, {**record, 'leases': [*leases, wanted]})
    return 'leased'


# -- the stop side ---------------------------------------------------------------------------------------------------


def session_rows(record: dict[str, Any]) -> tuple[str, ...]:
    """The Pi sessions (row id[:8], once each) holding a live lease in a server record: pid and start both
    (server._session_held), so a dead or reused pid keeps nothing up."""
    return tuple(dict.fromkeys(str(lease.get('session', ''))[:8] for lease in server._leases(record)
                               if server._session_held(lease)))


def leased_rows(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    """session_rows read lock-free: advice only (a lease may land before server.lock; spare_session_leases decides)."""
    return session_rows(_read_file(server_json(env, name)) or {})


def spare_session_leases(record: dict[str, Any]) -> None:
    """Under server.lock, a bare stop: SessionLeaseKept while a live Pi session leases this server."""
    rows = session_rows(record)
    if rows:
        raise SessionLeaseKept(rows)
