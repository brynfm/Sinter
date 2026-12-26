"""One bounded call of a program: a timeout that holds, no window, no stdin prompt (j786 T1b review I1, M5).

subprocess.run(capture_output=True, timeout=) kills only the direct child, then on Windows waits with no limit for
the pipe: a grandchild that keeps it (git-remote-https behind a blocked proxy) held doctor 15 s past a 2 s timeout.
Here output goes to temp files, the wait is on the process alone, and a timeout kills the whole tree. Same pattern as
skills/testing/skill/testing.py `kill_tree` (sinterlib cannot import a skill)."""
import errno
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, NamedTuple

from sinterlib import git_start

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # a console child never opens a window
# No credential prompt can open: Git Credential Manager would show a browser or dialog for a private remote.
NO_PROMPT_ENV = {'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'never'}
KILL_WAIT_S = 30
# git_start's settings, for a git bounded here: with its QUIET, nothing the folder's config names starts
GIT_OFF = tuple(part for setting in git_start.OFF for part in ('-c', setting))


class Ran(NamedTuple):
    code: int
    out: str
    err: str


def keep_printing(*streams) -> None:
    """A print whose reader is gone (the window that showed this run closed) is dropped, and so is all later output: a
    run part way through its writes finishes them instead of stopping at a message."""
    def guarded(stream, call):
        def attempt(*args):
            try:
                return call(*args)
            except OSError as error:
                if error.errno not in (errno.EPIPE, errno.EINVAL):  # EINVAL: Windows' word for it; a full disk is told
                    raise
                sink = os.open(os.devnull, os.O_WRONLY)
                os.dup2(sink, stream.fileno())  # what the stream still holds, and a child's output, go there too
                os.close(sink)
                return len(args[0]) if args else None
        return attempt
    for stream in streams:
        if stream is not None:
            stream.write, stream.flush = guarded(stream, stream.write), guarded(stream, stream.flush)


def pass_through_kwargs() -> dict[str, Any]:
    """subprocess arguments for a child that prints where this run prints. No console here (a run VS Code started):
    Windows would open one for the child, and without it hands on no output unless told."""
    if sys.platform != 'win32' or sys.stdout.isatty() or sys.stderr.isatty():
        return {}
    return {'creationflags': NO_WINDOW, 'stdout': 1, 'stderr': 2}


def tree_popen_kwargs() -> dict[str, Any]:
    """Popen arguments kill_tree relies on: no console window on Windows; own process group on POSIX (killpg)."""
    return {'creationflags': NO_WINDOW} if sys.platform == 'win32' else {'start_new_session': True}


def kill_tree(proc: subprocess.Popen) -> None:
    """Kills a process and everything it started (Popen made with tree_popen_kwargs), then reaps it."""
    if sys.platform == 'win32':
        try:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=KILL_WAIT_S,
                           creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, getattr(signal, 'SIGKILL', signal.SIGTERM))
        except OSError:
            pass
    try:
        proc.kill()  # taskkill or killpg failed; harmless when it is gone
    except OSError:
        pass
    try:
        proc.wait(timeout=KILL_WAIT_S)
    except subprocess.TimeoutExpired:
        pass


def which_outside_start(name: str, which=shutil.which) -> str | None:
    """`which`, refusing a hit in the starting folder unless PATH lists it: Python 3.10, 3.11 on Windows search that
    folder first, whatever the environment says."""
    found = which(name)
    if found is None or Path(found).resolve().parent != Path.cwd().resolve():
        return found
    listed = [Path(entry) for entry in os.environ.get('PATH', '').split(os.pathsep) if entry]
    return found if any(entry.is_absolute() and entry.resolve() == Path.cwd().resolve() for entry in listed) else None


def run_bounded(args: list[str], *, timeout: float, env: Mapping[str, str] | None = None, cwd: Path | None = None,
                stdin_text: str | None = None) -> Ran | None:
    """The program's exit code and its UTF-8 output; None when it is missing or did not finish within `timeout`."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as given:
        if stdin_text is not None:
            given.write(stdin_text.encode('utf-8'))
            given.seek(0)
        try:
            proc = subprocess.Popen(args, stdin=given if stdin_text is not None else subprocess.DEVNULL,
                                    stdout=out, stderr=err, cwd=cwd, env=dict(env) if env is not None else None,
                                    **tree_popen_kwargs())
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            return None
        out.seek(0)
        err.seek(0)
        return Ran(code, out.read().decode('utf-8', 'replace'), err.read().decode('utf-8', 'replace'))


def run_git(folder: Path, *args: str, timeout: float, env: Mapping[str, str], stdin_text: str | None = None) -> Ran | None:
    """git in `folder`, answered as run_bounded answers. A question starts no other program: git_start's way, where an
    object a partial clone lacks is missing, never fetched. Any other verb may start a filter, which outlives git_start's
    limit: run_bounded ends the whole tree. No network verb comes here."""
    verb = next((word for word in args if not word.startswith('-')), '')
    if verb not in git_start.QUESTIONS:
        return run_bounded(['git', '-C', str(folder), *GIT_OFF, *args], timeout=timeout,
                           env={**env, **git_start.QUIET}, stdin_text=stdin_text)
    try:
        done = git_start.git(folder, *args, seconds=timeout, env=env,
                             data=None if stdin_text is None else stdin_text.encode('utf-8'))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return Ran(done.returncode, done.stdout.decode('utf-8', 'replace'), done.stderr.decode('utf-8', 'replace'))
