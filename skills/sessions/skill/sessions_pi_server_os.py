"""On-demand local model server, OS side (j272 Task 4): the launcher that starts a server detached and outside the
caller's job (sessions_pi_runner's launcher pattern: job_stance, runner_flags, a refusal inside a job that keeps its
children), the HTTP probe (no proxy, no redirect), the tree kill that re-checks the process start on its own handle,
a process's command line. sessions_pi_server binds these as its seams; tests replace them.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import functools
import http.client
import io
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sessions_base import (FILETIME_PER_SECOND, NO_WINDOW, PS, PS_ENV, State, _creation_filetime, _kernel32,
                           process_creation_time, process_state)
from sessions_process_arguments import process_arguments

LAUNCH_SECONDS = 60
PROBE_SECONDS = 2.0  # most one HTTP call to a local server takes (Global Constraints)
BODY_MOST = 1 << 20
CLOCK = time.monotonic  # seam: tests move a fake clock, no real waiting
KILL_WAIT_SECONDS = 10  # after the forced kill
POLL_SECONDS = 0.1
PS_SECONDS = 5
LAUNCH_REFUSED = 3
GPU_ENV = ('CUDA_VISIBLE_DEVICES', 'CUDA_DEVICE_ORDER', 'HIP_VISIBLE_DEVICES', 'ROCR_VISIBLE_DEVICES')
GPU_ENV_PREFIX = 'GGML_'
LOADER_ENV = ('LD_LIBRARY_PATH',)  # N6: a CUDA build outside the loader's default paths; not a secret
SYNCHRONIZE, PROCESS_TERMINATE, QUERY_LIMITED = 0x00100000, 0x0001, 0x1000
WAIT_OBJECT_0 = 0
LAUNCH_FAILED = 'the server launcher failed (exit {code}): {detail}'
NO_BREAKAWAY = ('this shell sits in a Job Object that keeps its children ({why}): a server started inside it would end '
                'with this shell. Run pi from a shell outside that job.')


def spawn(argv: list[str], log: Path, pidfile: Path) -> tuple[int, int | None]:
    """Starts `argv` (argv[0] a full path: no PATH lookup) through a launcher that exits at once, output to `log`; the
    launcher writes the server's pid + start to `pidfile`, read back here. OSError when it fails or refuses."""
    with contextlib.suppress(FileNotFoundError):
        pidfile.unlink()
    pidfile.parent.mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--launch', str(pidfile), str(log), *argv],
                              cwd=pidfile.parent, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=LAUNCH_SECONDS,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except subprocess.TimeoutExpired as error:
        raise OSError(LAUNCH_FAILED.format(code='timeout', detail=error)) from None
    if done.returncode != 0:
        raise OSError(LAUNCH_FAILED.format(code=done.returncode, detail=(done.stderr or done.stdout).strip()[-300:]))
    try:
        data = json.loads(pidfile.read_text(encoding='utf-8'))
        return int(data['pid']), data.get('start')
    except (ValueError, KeyError, TypeError) as error:
        raise OSError(LAUNCH_FAILED.format(code=0, detail=f'pidfile unreadable: {error}')) from None


def server_env(source: Mapping[str, str]) -> dict[str, str]:
    """The server's env (M1): the runner's base set (ENV_KEEP), GPU selection and the loader path (N6), names
    case-insensitive on Windows. Never CLAUDE_*, SINTER_*, provider keys, nor LLAMA_* (an extra accepted key, a wider
    bind: outside the start checksum)."""
    from sessions_pi_identity import ENV_KEEP
    windows = sys.platform == 'win32'
    wanted = {name.upper() if windows else name for name in (*ENV_KEEP, *GPU_ENV, *LOADER_ENV)}
    return {name: value for name, value in source.items()
            if (name.upper() if windows else name) in wanted or name.startswith(GPU_ENV_PREFIX)}


def _launch(pidfile: Path, log: Path, argv: list[str]) -> int:
    from sessions_land_state import pid_view
    from sessions_pi_job import BREAKAWAY, TRAPPED, job_stance
    from sessions_pi_runner import runner_flags
    from sessions_pi_state import _write_atomic
    log.parent.mkdir(parents=True, exist_ok=True)
    env = server_env(os.environ)
    with open(log, 'ab') as output:
        if sys.platform != 'win32':
            process = subprocess.Popen(argv, executable=argv[0], cwd=pidfile.parent, stdin=subprocess.DEVNULL,
                                       stdout=output, stderr=subprocess.STDOUT, start_new_session=True, env=env)
        else:
            stance = job_stance()
            if stance == TRAPPED:
                print(NO_BREAKAWAY.format(why='no breakaway allowed, or its limits cannot be read'), file=sys.stderr)
                return LAUNCH_REFUSED
            try:
                process = subprocess.Popen(argv, executable=argv[0], cwd=pidfile.parent,  # no PATH lookup
                                           stdin=subprocess.DEVNULL, stdout=output,
                                           stderr=subprocess.STDOUT, creationflags=runner_flags(stance == BREAKAWAY),
                                           env=env)
            except OSError as error:
                if stance != BREAKAWAY:
                    raise
                print(NO_BREAKAWAY.format(why=f'breakaway refused: {error}'), file=sys.stderr)
                return LAUNCH_REFUSED
    _write_atomic(pidfile, json.dumps({'pid': process.pid, 'start': process_creation_time(process.pid),
                                       'view': pid_view()}) + '\n')
    return 0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None  # a 3xx comes back as its status: never followed


def _left(deadline: float) -> float:
    """Seconds left before the call's one total deadline; TimeoutError (an OSError) once it has passed."""
    left = deadline - CLOCK()
    if left <= 0:
        raise TimeoutError('the HTTP call ran past its total deadline')
    return left


def deadline_connect(address: tuple[str, int], deadline: float,
                     source_address: tuple[str, int] | None = None) -> socket.socket:
    """socket.create_connection's address loop, each attempt bounded by the time left (N2: several dead addresses
    share one deadline, not one each). The name lookup itself is unbounded (getaddrinfo takes no timeout); checked
    after it."""
    host, port = address
    failure: OSError = OSError(f'no address for {host}')
    for family, kind, protocol, _name, where in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
        left = _left(deadline)  # passed: TimeoutError, no further address tried
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(left)
            if source_address:
                sock.bind(source_address)
            sock.connect(where)
            return sock
        except OSError as error:
            sock.close()
            failure = error
    raise failure


CONNECT = deadline_connect  # seam (address, deadline, source): tests hand back a fake socket


class _DeadlineSocket:
    """Wraps a connected socket: before every send and receive its timeout is reset to the time left, so the status
    line, headers and body together never outlast the deadline (a peer trickling one byte at a time included)."""

    def __init__(self, sock: Any, deadline: float) -> None:
        self._sock, self._deadline, self._io_refs, self._closed = sock, deadline, 0, False

    def _wait(self) -> None:
        self._sock.settimeout(_left(self._deadline))

    def sendall(self, data: Any) -> None:
        self._wait()
        self._sock.sendall(data)

    def send(self, data: Any) -> int:
        self._wait()
        return int(self._sock.send(data))

    def recv_into(self, buffer: Any, nbytes: int = 0) -> int:
        self._wait()
        return int(self._sock.recv_into(buffer, nbytes))

    def recv(self, size: int) -> bytes:
        self._wait()
        return bytes(self._sock.recv(size))

    def makefile(self, mode: str = 'rb', *args: Any, **kwargs: Any) -> io.BufferedReader:
        """http.client reads the response through this: every read comes back to recv_into above."""
        self._io_refs += 1
        return io.BufferedReader(socket.SocketIO(self, 'rb'))  # type: ignore[arg-type]

    def _decref_socketios(self) -> None:  # SocketIO.close calls it
        self._io_refs -= 1
        if self._closed and self._io_refs <= 0:
            self._sock.close()

    def setsockopt(self, *args: Any) -> None:
        self._sock.setsockopt(*args)

    def settimeout(self, seconds: float | None) -> None:
        pass  # the deadline sets it

    def fileno(self) -> int:
        return int(self._sock.fileno())

    def close(self) -> None:
        """Closes the socket once the response reading it is closed too (as socket.socket does)."""
        self._closed = True
        if self._io_refs <= 0:
            self._sock.close()


class _DeadlineHTTP(http.client.HTTPConnection):
    def __init__(self, *args: Any, deadline: float, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.deadline = deadline

    def connect(self) -> None:
        sock = CONNECT((self.host, self.port), self.deadline, getattr(self, 'source_address', None))
        self.sock = _DeadlineSocket(sock, self.deadline)  # type: ignore[assignment]


class _DeadlineHTTPS(http.client.HTTPSConnection):
    def __init__(self, *args: Any, deadline: float, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.deadline = deadline

    def connect(self) -> None:
        """The TLS handshake runs on the raw socket, each step at most the time left; then the deadline wrapper."""
        sock = CONNECT((self.host, self.port), self.deadline, getattr(self, 'source_address', None))
        sock.settimeout(_left(self.deadline))
        context = getattr(self, '_context', None) or ssl.create_default_context()
        self.sock = _DeadlineSocket(context.wrap_socket(sock, server_hostname=self.host),  # type: ignore[assignment]
                                    self.deadline)


class _DeadlineHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, deadline: float) -> None:
        super().__init__()
        self.deadline = deadline

    def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(functools.partial(_DeadlineHTTP, deadline=self.deadline), req)  # type: ignore[arg-type]


class _DeadlineHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, deadline: float) -> None:
        super().__init__()
        self.deadline = deadline

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(functools.partial(_DeadlineHTTPS, deadline=self.deadline), req)  # type: ignore[arg-type]


def _opener(deadline: float | None = None) -> urllib.request.OpenerDirector:
    """The one opener: no proxy (env HTTP_PROXY ignored), no redirect, and with a deadline its own transport, which
    holds every socket step (connect, send, status line, headers, body) inside it."""
    transport: tuple[urllib.request.BaseHandler, ...] = ()
    if deadline is not None:
        transport = (_DeadlineHTTPHandler(deadline), _DeadlineHTTPSHandler(deadline))
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(), *transport)


def _exchange(request: urllib.request.Request, timeout: float, most: float = PROBE_SECONDS) -> tuple[int, bytes]:
    """One total deadline (min(timeout, most)) covers connect, headers and every body read; body capped. `most` is
    PROBE_SECONDS for every probe; only http_post's loopback-only caller raises it."""
    deadline = CLOCK() + min(timeout, most)
    try:
        with _opener(deadline).open(request, timeout=_left(deadline)) as response:
            return int(response.status), response.read(BODY_MOST)
    except urllib.error.HTTPError as error:
        with contextlib.closing(error):
            try:
                return int(error.code), error.read(BODY_MOST)
            except OSError:
                return int(error.code), b''
    except http.client.HTTPException as error:
        raise OSError(f'not an HTTP answer: {error!r}') from None


def _auth(key: str | None) -> dict[str, str]:
    return {'Authorization': f'Bearer {key}'} if key else {}


def http_get(url: str, key: str | None, timeout: float) -> tuple[int, bytes]:
    """(status, body) of a GET; OSError when nothing answers (refused, timeout, not HTTP)."""
    return _exchange(urllib.request.Request(url, headers=_auth(key), method='GET'), timeout)


def http_post(url: str, key: str | None, body: bytes, timeout: float,
              most: float = PROBE_SECONDS) -> tuple[int, bytes]:
    """(status, body) of a JSON POST; OSError as http_get. Clamped to PROBE_SECONDS; `most` above that (a chat
    generation, j299 T10 smokeSeconds) only for a loopback URL, else ValueError."""
    if most != PROBE_SECONDS:
        from sessions_pi_local import is_loopback  # lazy: that module imports nothing from here at load
        if not is_loopback(url):
            raise ValueError('a longer deadline is for a loopback server only')
    headers = {**_auth(key), 'Content-Type': 'application/json'}
    return _exchange(urllib.request.Request(url, data=body, headers=headers, method='POST'), timeout, most)


HTTP_POST = http_post  # seam: tests refuse it (conftest); sessions_pi_server.HTTP_GET is the GET one


def command_argv(pid: int) -> list[str] | None:
    """A process's argv as started; macOS: `ps -ww -o args=` split at spaces (an argument holding a space then never
    matches: the stop refuses, fail closed). None when it cannot be read."""
    found = process_arguments(pid)
    if found is not None or sys.platform != 'darwin':
        return found
    try:
        done = subprocess.run([PS, '-ww', '-o', 'args=', '-p', str(pid)], capture_output=True, text=True,
                              timeout=PS_SECONDS, env=PS_ENV)  # identity before a kill: never a PATH ps
    except (OSError, subprocess.SubprocessError):
        return None
    return (done.stdout.split() or None) if done.returncode == 0 else None


def kill_tree(pid: int, start: int | None, grace_seconds: float) -> None:
    """Ends a server and its children, only while `pid` still has start `start`. Windows: an open handle pins the pid
    and its creation time is re-checked on it; taskkill /T asked, /F after grace_seconds (at once when the ask could
    not be delivered). POSIX: SIGTERM to its process group, SIGKILL after grace_seconds. Returns once it exited or
    KILL_WAIT_SECONDS after the forced kill (the caller re-checks). No start: nothing killed (F1, j681: existence
    alone never proves the pid is the server)."""
    if pid <= 0:
        raise ValueError(f'not a pid: {pid}')
    if start is None:
        return
    if sys.platform == 'win32':
        _windows_kill(pid, start, grace_seconds)
    else:
        _posix_kill(pid, start, grace_seconds)


def _taskkill(pid: int, force: bool) -> bool:
    """Whether taskkill delivered; a timeout or a launch failure is not delivered (M7: never an exception)."""
    try:
        done = subprocess.run(['taskkill', '/T', *(['/F'] if force else []), '/PID', str(pid)],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=KILL_WAIT_SECONDS * 3,
                              creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _windows_kill(pid: int, start: int | None, grace_seconds: float) -> None:
    from ctypes import wintypes
    kernel32 = _kernel32()
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_TERMINATE | QUERY_LIMITED, False, pid)
    if not handle:
        return  # gone, or not ours to end
    try:
        created = _creation_filetime(kernel32, handle)
        if start is not None and (created is None or abs(created - start) > FILETIME_PER_SECOND):
            return  # the pid names another process now
        if kernel32.WaitForSingleObject(handle, 0) == WAIT_OBJECT_0:
            return
        if _taskkill(pid, force=False) and kernel32.WaitForSingleObject(handle, int(grace_seconds * 1000)) == 0:
            return
        _taskkill(pid, force=True)
        if kernel32.WaitForSingleObject(handle, KILL_WAIT_SECONDS * 1000) != WAIT_OBJECT_0:
            kernel32.TerminateProcess(handle, 1)
            kernel32.WaitForSingleObject(handle, KILL_WAIT_SECONDS * 1000)
    finally:
        kernel32.CloseHandle(handle)


def _gone_within(pid: int, start: int | None, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while process_state(pid, start) is not State.GONE:
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)
    return True


def _signal(pid: int, number: int) -> None:
    try:
        getattr(os, 'killpg')(pid, number)  # the launcher made it a session (and group) leader; POSIX only
    except (ProcessLookupError, PermissionError):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, number)


def _posix_kill(pid: int, start: int | None, grace_seconds: float) -> None:
    assert sys.platform != 'win32'
    if process_state(pid, start) is State.GONE:
        return
    _signal(pid, signal.SIGTERM)
    if _gone_within(pid, start, grace_seconds) or process_state(pid, start) is State.GONE:
        return
    _signal(pid, getattr(signal, 'SIGKILL'))
    _gone_within(pid, start, KILL_WAIT_SECONDS)


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[0] == '--launch':
        return _launch(Path(argv[1]), Path(argv[2]), argv[3:])
    print('usage: sessions_pi_server_os.py --launch PIDFILE LOG ARGV...', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
