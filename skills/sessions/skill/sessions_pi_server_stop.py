"""On-demand local model server, lower half (j272 Task 4; split from sessions_pi_server, N7): its record files
(server.json, the pidfile), the process a record names, whether that is the server Sinter started (ownership), and
the stop under server.lock with the clear that frees the GPU hold and its waiters (D2b). A failed start or stop that
freed waiters first carries them on its exception, read by `woken_of` (N1). Seams KILL_TREE, PROCESS_ARGUMENTS.
j681: a record is a claim, never proof (server.json is writable by any local program): only a process proven ours is
killed, and a hold ends only once its provider's own port is silent. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import sessions_pi_server_os
from sessions_base import REPLACE_PAUSE_SECONDS, REPLACE_TRIES, Refusal
from sessions_gpu import SERVER_WHAT, STAMP_FORMAT, GpuBusy, GpuUnreachable, Waiter, server_gone
from sessions_land_state import pid_view
from sessions_pi_local import LocalProvider, is_local_name, local_root
from sessions_pi_state import _alive, _write_atomic

KILL_TREE = sessions_pi_server_os.kill_tree
PROCESS_ARGUMENTS = sessions_pi_server_os.command_argv

SERVER_FILE_UNREADABLE = '{path} cannot be read ({detail}): run again in a moment.'
SERVER_FILE_STUCK = '{path} cannot be removed ({detail}): run again in a moment.'
NOT_OURS = ('Not stopped: pid {pid} in {path} is not the server Sinter started for {provider} (its command line '
            'differs). Its record was cleared; end that program by hand if it is yours.')
UNCHECKABLE = ('Not stopped: Sinter cannot check from here that pid {pid} in {path} is the server it started for '
               '{provider} (provider changed or removed, its record lacking its start time or checksum, command line '
               'unreadable, or started in another sandbox), and {state}. End it by hand, or run this where it started; '
               'once nothing serves its port, deleting {path} clears the record.')
STILL_ANSWERS, MAY_RUN = 'its port still answers', 'it may still run'  # a probe answered; no probe ran (N5)
GONE_SANDBOX = (' Started in a sandbox that is gone: run this on the host (outside any sandbox), which clears the '
                'record once its port is silent, or delete {path} and {pidfile}.')
STOP_FAILED = 'The local model server of {provider} (pid {pid}) did not end: end it by hand, then run again.'
PORT_HELD = ('Hold kept for {provider}: {why}. Its GPU hold and waiters stay until a pi command finds that port '
             'silent; its server record became a hold marker ({path}). End that program if it is yours; delete the '
             'marker only once nothing serves that port.')
PORT_ANSWERS = 'a program Sinter did not start, or cannot prove it started, answers on its port ({url})'
PORT_GONE = 'its provider is removed, so Sinter cannot probe its last port ({url})'
PORT_NOT_PROBED = ('its port ({url}) was not probed this time (from a sandbox, a URL off this machine, or its server '
                   'ended meanwhile)')
PORT_HELD_KEY = 'portHeld'  # a hold marker's flag (F2): no process, the hold stays while the port may answer
OURS, OTHER, UNKNOWN = 'ours', 'other', 'unknown'  # _ownership's answers
HOST_VIEWS = ('host', 'pid:[4026531836]')  # pid_view() outside a nested pid namespace (Linux PROC_PID_INIT_INO)

ErrorType = TypeVar('ErrorType', bound=BaseException)


class NotOurs(Refusal):
    """Refusal(NOT_OURS): the recorded pid is another program, never killed; its record went (M5, N3)."""


class PortHeld(Refusal):
    """Refusal(PORT_HELD): no process proven ours, but the provider's port answers or was never probed: the record
    became a hold marker, the GPU hold and every waiter stay (F2)."""


def woken_of(error: BaseException) -> list[Waiter]:
    """The waiters a failed start or stop freed before raising `error` (N1): its caller prints wake_lines of them."""
    woken = getattr(error, 'woken', None)
    return list(woken) if isinstance(woken, list) else []


def carrying(error: ErrorType, woken: list[Waiter]) -> ErrorType:
    """`error`, its attribute `woken` extended by `woken`."""
    setattr(error, 'woken', woken_of(error) + woken)
    return error


# -- files ----------------------------------------------------------------------------------------------------------


def _servers(env: Mapping[str, str]) -> Path:
    return local_root(env) / 'servers'


def server_file(env: Mapping[str, str], provider: str, suffix: str) -> Path:
    """<servers>/<provider><suffix>, built from a provider name only (C1): anything else, a path above all, is a
    ValueError, never a path outside the servers folder."""
    if not is_local_name(provider):
        raise ValueError(f'not a local provider name: {provider!r}')
    return _servers(env) / f'{provider}{suffix}'


def server_names(env: Mapping[str, str]) -> list[str]:
    """The providers the servers folder holds a server.json or pidfile of; a stem no provider can have is skipped."""
    return sorted({path.stem for pattern in ('*.json', '*.pid') for path in _servers(env).glob(pattern)
                   if is_local_name(path.stem)})


def server_json(env: Mapping[str, str], provider: str) -> Path:
    return server_file(env, provider, '.json')


def _pidfile(env: Mapping[str, str], provider: str) -> Path:
    return server_file(env, provider, '.pid')


def _read_file(path: Path, locked: bool = False) -> dict[str, Any] | None:
    """None when there is no file; {} when it holds no record (nothing in it counts as live; not UTF-8 either, N2).
    Unreadable (a scanner, a replace this moment): retried, then {} lock-free; under server.lock Refusal (M3: never
    taken as dead there)."""
    for attempt in range(REPLACE_TRIES):
        try:
            text = path.read_text(encoding='utf-8')
            break
        except FileNotFoundError:
            return None
        except UnicodeDecodeError:
            return {}
        except OSError as error:
            if isinstance(error, PermissionError) and attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_SECONDS)
                continue
            if locked:
                raise Refusal(SERVER_FILE_UNREADABLE.format(path=path, detail=error)) from None
            return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, record: dict[str, Any]) -> None:
    _write_atomic(path, json.dumps(record, indent=2) + '\n')


def _remove_server_file(path: Path) -> None:
    """Gone, or Refusal(SERVER_FILE_STUCK) (final review M9: the lazy cleanups print a Refusal, never a traceback;
    the record stays for the next pi verb)."""
    for attempt in range(REPLACE_TRIES):
        try:
            path.unlink()
            return
        except FileNotFoundError:
            return
        except OSError as error:  # PermissionError on Windows: a lock-free reader has it open this moment
            if not isinstance(error, PermissionError) or attempt + 1 == REPLACE_TRIES:
                raise Refusal(SERVER_FILE_STUCK.format(path=path, detail=error)) from None
            time.sleep(REPLACE_PAUSE_SECONDS)


def _server_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _pidfile_process(env: Mapping[str, str], name: str, locked: bool = False) -> tuple[int | None, int | None, object]:
    data = _read_file(_pidfile(env, name), locked) or {}
    return _server_int(data.get('pid')), _server_int(data.get('start')), data.get('view')


def _process_of(env: Mapping[str, str], name: str, record: dict[str, Any],
                locked: bool = False) -> tuple[int | None, int | None, object]:
    """The recorded server process; a start that never finished: its pidfile's."""
    pid = _server_int(record.get('pid'))
    return (pid, _server_int(record.get('start')), record.get('view')) if pid is not None else \
        _pidfile_process(env, name, locked)


def _holder_of(record: dict[str, Any]) -> dict[str, Any]:
    held = record.get('holder')
    return held if isinstance(held, dict) else {}


def port_held(record: dict[str, Any]) -> bool:
    """A hold marker (F2): up for every reader (server_up, live_servers) until a stop finds its port silent."""
    return record.get(PORT_HELD_KEY) is True


def _server_live(record: dict[str, Any]) -> bool:
    pid = _server_int(record.get('pid'))
    return pid is not None and _alive(pid, record.get('start'), record.get('view'))


def _starting(record: dict[str, Any]) -> bool:
    return record.get('starting') is True


def _record_up(env: Mapping[str, str], name: str, record: dict[str, Any]) -> bool:
    """Up for other readers: a live server, a hold marker, or a start whose launcher runs or whose spawned process
    does."""
    if port_held(record):
        return True
    if not _starting(record):
        return _server_live(record)
    if _alive(record.get('launcherPid'), record.get('launcherStart'), record.get('view')):
        return True
    pid, start, view = _pidfile_process(env, name)
    return pid is not None and _alive(pid, start, view)


# -- ownership and stop ---------------------------------------------------------------------------------------------


def _ownership(record: dict[str, Any], pid: int, start: int | None, view: object, p: LocalProvider | None) -> str:
    """OURS, proven (F1, j681): the record's integer start is the live process's (_alive's check), its checksum is
    present and the provider's, its pid view this one, and the argv is the provider's start. OTHER: argv read and
    different (a reused or forged pid). UNKNOWN (I3): no start or checksum in the record (never proof), the provider
    removed or changed since the start, the start not the process's, argv unreadable, a pid of another pid view (a
    sandbox), or a macOS ps split that matches once rejoined (an argument holding a space)."""
    checksum = record.get('checksum')
    if p is None or view != pid_view() or not isinstance(checksum, str) or not checksum or checksum != p.checksum:
        return UNKNOWN
    if _server_int(start) is None or not _alive(pid, start, view):
        return UNKNOWN
    found = PROCESS_ARGUMENTS(pid)
    if not found:
        return UNKNOWN
    same_program = os.path.normcase(os.path.abspath(found[0])) == os.path.normcase(os.path.abspath(p.start[0]))
    if len(found) == len(p.start) and same_program and list(found[1:]) == list(p.start[1:]):
        return OURS
    return UNKNOWN if ' '.join(found) == ' '.join(p.start) else OTHER


def proven_ours(record: dict[str, Any], p: LocalProvider | None) -> bool:
    """The record's own pid is the server Sinter started for `p` (F5: only such a server is joined)."""
    pid = _server_int(record.get('pid'))
    return pid is not None and _ownership(record, pid, _server_int(record.get('start')), record.get('view'), p) == OURS


def _clear(env: Mapping[str, str], name: str, record: dict[str, Any], now: datetime,
           keep: Waiter | None = None) -> list[Waiter]:
    """server.json and the pidfile go, then the GPU hold; every waiter but `keep` is freed (D2b), held or not. The
    GPU record unreachable or gpu.lock busy (final review M4): nothing freed now; the hold ends at the next locked read
    of gpu.json, its server being gone (sessions_gpu._ended), and that read frees the waiters. Only this provider's
    hold (F3): its `what` is SERVER_WHAT + name, never the record's; root, session, job only pick which of them."""
    _remove_server_file(server_json(env, name))
    _remove_server_file(_pidfile(env, name))
    held = _holder_of(record)
    try:
        return server_gone(env, str(held.get('root', '')), str(held.get('session', '')), str(held.get('job', '')),
                           SERVER_WHAT + name, now, keep)
    except (GpuUnreachable, GpuBusy):
        return []


def _uncheckable(env: Mapping[str, str], name: str, pid: int, view: object, answering: bool | None) -> str:
    text = UNCHECKABLE.format(pid=pid, path=server_json(env, name), provider=name,
                              state=STILL_ANSWERS if answering else MAY_RUN)
    if view != pid_view() and pid_view() not in HOST_VIEWS:  # N4: no nested view can clear it; the host can
        text += GONE_SANDBOX.format(path=server_json(env, name), pidfile=_pidfile(env, name))
    return text


URL_SHOWN_MAX = 200  # a record's baseUrl, shown in a message only: printable, capped


def _hold_port(env: Mapping[str, str], name: str, record: dict[str, Any], now: datetime, p: LocalProvider | None,
               answering: bool | None) -> PortHeld:
    """F2: server.json becomes a hold marker (no pid: nothing left to kill), the pidfile goes; the GPU hold and the
    waiters stay. Returns the refusal to raise. Its baseUrl names the port in messages only, never probed (F4); its
    view stays the record's (a sandbox never claims a host marker as its own)."""
    held, since, view = _holder_of(record), record.get('since'), record.get('view')
    url = p.base_url if p is not None else str(record.get('baseUrl', ''))
    url = ''.join(char for char in url if char.isprintable())[:URL_SHOWN_MAX] or 'unknown'  # a forged record's text
    _write(server_json(env, name), {
        'provider': name, PORT_HELD_KEY: True, 'view': view if isinstance(view, str) else pid_view(), 'baseUrl': url,
        'since': since if isinstance(since, str) else now.astimezone(timezone.utc).strftime(STAMP_FORMAT),
        'holder': {'root': str(held.get('root', '')), 'session': str(held.get('session', '')),
                   'job': str(held.get('job', '')), 'what': SERVER_WHAT + name}})
    _remove_server_file(_pidfile(env, name))
    why = (PORT_GONE if p is None else PORT_ANSWERS if answering else PORT_NOT_PROBED).format(url=url)
    return PortHeld(PORT_HELD.format(provider=name, why=why, path=server_json(env, name)))


def _stop_locked(env: Mapping[str, str], name: str, record: dict[str, Any], p: LocalProvider | None,
                 now: datetime, answering: bool | None = None, keep: Waiter | None = None,
                 port_was_silent: bool = False) -> list[Waiter]:
    """Under server.lock: a process proven ours ends (a start that never finished: the pidfile's), after its exit the
    record goes and the waiters freed return, but `keep` (_clear). UNKNOWN -> never killed; unless the lock-free probe
    found the provider's port silent (`answering` False; None: no probe ran) Refusal(UNCHECKABLE), record and waiters
    stay (D2b: wake only after exit). None proven ours otherwise (dead, absent, garbage, OTHER, a hold marker): the
    port silent (or `port_was_silent`: this start's acquire found it so) -> the record goes and the waiters are freed,
    OTHER raising NotOurs that carries them (M5, N3); else PortHeld, hold and waiters stay (F2). Outlives the bounded
    wait -> Refusal(STOP_FAILED), the record stays."""
    pid, start, view = _process_of(env, name, record, locked=True)
    owned = None
    if pid is not None and _alive(pid, start, view):
        owned = _ownership(record, pid, start, view, p)
        if owned == OURS and p is not None:
            KILL_TREE(pid, start, p.stop_grace_seconds)
            if _alive(pid, start, view):
                raise Refusal(STOP_FAILED.format(provider=name, pid=pid))
            return _clear(env, name, record, now, keep)
        if owned == UNKNOWN and answering is not False:
            raise Refusal(_uncheckable(env, name, pid, view, answering))
    if owned != UNKNOWN and answering is not False and not port_was_silent:
        raise _hold_port(env, name, record, now, p, answering)
    woken = _clear(env, name, record, now, keep)
    if owned == OTHER:
        raise carrying(NotOurs(NOT_OURS.format(pid=pid, path=server_json(env, name), provider=name)), woken)
    return woken
