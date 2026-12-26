"""`testing.py hold -- COMMAND ...`: any heavy job (an engine build, an editor test, a render) takes the machine's test
turn for as long as COMMAND runs, from any worktree, harness or project: the same queue and slot locks the test
runs use (testing_turn), so a heavy job and a test run of the normal slots never overlap (a short run in a small lane may)
and two heavy jobs never overlap. No daemon, no new lock, no test run. COMMAND's exit code is the command's; 75 = the turn
stayed held for --wait-seconds (nothing ran; the place is kept RESERVE_S: run the same line again to adopt it; a command
that exits 75 or 2 itself reads the same: the `hold:` line on stderr tells); 2 = no command or it cannot start. The
command's environment carries the holder's token: a `testing.py run` it starts takes no second turn. The slot locks live
in this process: Windows puts COMMAND in a kill-on-close job, so killing hold ends COMMAND; POSIX does not (killing hold
alone leaves COMMAND running without the turn). COMMAND and what it starts run on the held slots' threads only (width_mask:
Windows by the job's affinity, Linux by sched_setaffinity; macOS: no cap). Windows runs an .exe by name; a .bat or .cmd is
found on PATH here. PowerShell: `python <skill>/testing.py hold -- <exe> <args>`."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Sequence

import testing_turn
from testing_argv import find_program
from testing_slots import ALL, Need, workers_per_slot
from testing_turn import Turn
from testing_waits import record_hold

PAUSED_EXIT = 75
INTERRUPT_WAIT_SECONDS = 30     # after Ctrl-C: the command's own cancel, before it is killed
JOB_KILL_ON_CLOSE = 0x2000      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
JOB_LIMIT_AFFINITY = 0x10       # JOB_OBJECT_LIMIT_AFFINITY
JOB_EXTENDED_INFO = 9           # JobObjectExtendedLimitInformation


def _system() -> str:
    """sys.platform; a seam: tests run each system's branch on any machine."""
    return sys.platform


def width_mask(allowed: int, held: Sequence[int], workers: int) -> int:
    """The held slots' logical processors: slot n owns `workers` bits from bit n x `workers` (gaps between held slots
    stay out), within `allowed` (this process's current affinity). Logical processors, so on SMT 8 threads may be 4
    cores: slots are sized by thread count. Nothing left inside `allowed` -> `allowed`: never an empty mask."""
    run = (1 << max(workers, 0)) - 1
    bits = 0
    for slot in held:
        if slot >= 0:
            bits |= run << slot * workers
    return (bits & allowed) or allowed


def _cap(held: Sequence[int], workers: int, say) -> int:
    """COMMAND's mask; 0 = no cap, said on stderr when slots are held (nested or unqueued holds none: no line).
    Decided by system first: a system with no way to pin says so whatever its affinity reads."""
    if not held:
        return 0
    if _system() != 'win32' and not hasattr(os, 'sched_setaffinity'):
        say('hold: no width cap on this system')
        return 0
    allowed = _current_affinity()
    if not allowed:
        say('hold: no width cap here')
        return 0
    return width_mask(allowed, held, workers)


def _kernel():
    """kernel32 with the signatures used here (Windows only)."""
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t),
                                              ctypes.POINTER(ctypes.c_size_t)]
    return kernel


def _current_affinity() -> int:
    """This process's affinity mask (the command inherits it); 0 = unknown here: no width cap."""
    try:
        if _system() == 'win32':
            import ctypes  # noqa: PLC0415
            kernel = _kernel()
            process, system = ctypes.c_size_t(), ctypes.c_size_t()
            if not kernel.GetProcessAffinityMask(kernel.GetCurrentProcess(), ctypes.byref(process), ctypes.byref(system)):
                return 0
            return process.value
        if hasattr(os, 'sched_getaffinity'):
            return sum(1 << cpu for cpu in os.sched_getaffinity(0))
    except OSError:
        pass
    return 0


def _pinned(mask: int):
    """Linux preexec_fn: the child pins itself to `mask` before exec. Refused: it raises, Popen raises SubprocessError
    in this process before COMMAND ever ran (_start says so and starts it uncapped)."""
    cpus = {cpu for cpu in range(mask.bit_length()) if mask >> cpu & 1}

    def pin() -> None:
        os.sched_setaffinity(0, cpus)
    return pin


def _job_that_dies_with_us(process: subprocess.Popen, mask: int = 0, say=print) -> object | None:
    """Windows: the command (and what it starts) is killed when this process ends, however it ends; with a `mask`, the
    job also holds it to those logical processors (refused: `hold: no width cap here`, the kill-on-close job kept). The
    job handle stays open in this process. None: not Windows, or the job could not be made (the command runs
    unguarded)."""
    if _system() != 'win32':
        return None
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class Basic(ctypes.Structure):
        _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                    ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                    ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                    ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]

    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ('ReadOps', 'WriteOps', 'OtherOps', 'ReadBytes', 'WriteBytes',
                                                          'OtherBytes')]

    class Extended(ctypes.Structure):
        _fields_ = [('Basic', Basic), ('Io', Counters), ('ProcessMemoryLimit', ctypes.c_size_t),
                    ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t),
                    ('PeakJobMemoryUsed', ctypes.c_size_t)]

    kernel = _kernel()
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extended()
    info.Basic.LimitFlags = JOB_KILL_ON_CLOSE
    if not kernel.SetInformationJobObject(job, JOB_EXTENDED_INFO, ctypes.byref(info), ctypes.sizeof(info)) \
            or not kernel.AssignProcessToJobObject(job, int(process._handle)):  # noqa: SLF001  Popen's own handle
        kernel.CloseHandle(job)
        return None
    if mask:
        # Set after assignment: Popen starts the command running (no suspended start: it closes the thread handle, so
        # no resume), so its first instants run uncapped, as they run outside the kill-on-close job today.
        info.Basic.LimitFlags = JOB_KILL_ON_CLOSE | JOB_LIMIT_AFFINITY
        info.Basic.Affinity = mask
        if not kernel.SetInformationJobObject(job, JOB_EXTENDED_INFO, ctypes.byref(info), ctypes.sizeof(info)):
            say('hold: no width cap here')  # the failed call changed nothing: kill-on-close stands
    return job


def _resolved(argv: list[str]) -> list[str]:
    """Windows runs only an .exe by name: a .bat or .cmd (npm, RunUAT) is found on PATH here."""
    found = find_program(argv[0]) if _system() == 'win32' else None
    return [found, *argv[1:]] if found else argv


def _start(argv: list[str], env: dict[str, str], say, mask: int) -> subprocess.Popen:
    """Popen; POSIX with a mask: pinned in the child first. A refused pin leaves no started COMMAND (preexec runs before
    exec): said, then started uncapped. OSError: cannot start."""
    if mask and _system() != 'win32':
        try:
            return subprocess.Popen(_resolved(argv), env=env, preexec_fn=_pinned(mask))
        except subprocess.SubprocessError as err:  # the preexec failure raises this; a missing program is OSError
            say(f'hold: no width cap here: {err}')  # the cause kept, should another Popen internal raise it
    return subprocess.Popen(_resolved(argv), env=env)


def _run(argv: list[str], env: dict[str, str], say, mask: int = 0) -> int | None:
    """COMMAND's exit code; None: it cannot start. `mask`: the logical processors it may use; 0 = no cap."""
    try:
        process = _start(argv, env, say, mask)
    except OSError as err:
        say(f'hold: cannot start {argv[0]}: {err}')
        return None
    job = _job_that_dies_with_us(process, mask, say)  # kept open until this function ends
    try:
        return process.wait()
    except KeyboardInterrupt:  # Ctrl-C reached the command too: let it cancel before the turn goes
        try:
            return process.wait(INTERRUPT_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            return 130
    finally:
        del job


def hold(argv: list[str], env: dict[str, str], key: str, project: Path | str, slots: int | None, wait_seconds: float,
         say=print, records: Path | None = None, own_check: Callable[[], str | None] | None = None) -> int:
    """The command's exit code with the turn held for its whole run; 75 when the turn stayed held or `own_check`
    (testing.own_hold: the session's own processes over their limit) holds it once the turn is taken (a turn another
    run holds queues first; review F2); 2: no command or it cannot start."""
    if not argv:
        say('hold: no command (testing.py hold -- COMMAND ...)')
        return 2
    turn = Turn()
    turn.records = records  # the wait counts as test time, as a run's does
    need = ALL if slots is None else Need(slots)
    try:
        holder = turn.take(env, project, wait_seconds, say, key=key, need=need)
        if holder is not None:
            say(f'hold: PAUSED: {holder}; nothing ran. Run the same line again to keep the place.')
            return PAUSED_EXIT
        if own_check is not None and not testing_turn.nested(env) and (own_line := own_check()) is not None:
            say(f'hold: PAUSED: {own_line} Nothing ran.')
            return PAUSED_EXIT  # the turn goes in finally
        # Own slots only: a default hold also locks other configs' slot files past its slot count (testing_turn
        # slot_indices); none held = nested (the outer hold's cap stands) or unqueued.
        held = sorted(slot for slot, _ in turn.descriptors if slot < turn.slot_count)
        started_ns, started = time.time_ns(), time.monotonic()
        code = _run(argv, {**env, **turn.child_env()}, say, _cap(held, workers_per_slot(env), say))
        if code is None:
            return 2
        record_hold(records, started_ns, time.monotonic() - started, held, argv[0], code)
        return code
    finally:
        turn.release()


def _slots(text: str) -> int:
    count = int(text)
    if count < 1:
        raise argparse.ArgumentTypeError('--slots needs 1 or more')
    return count


def add_parser(commands) -> None:
    parser = commands.add_parser('hold', help="run a heavy command while holding the machine's test turn (any project)")
    parser.add_argument('--slots', type=_slots, metavar='N', help='take N of the slots (default: every slot, alone)')
    parser.add_argument('--wait-seconds', type=float, metavar='S',
                        help="wait this long for the turn, then exit 75 (default: a test run's wait); 1800 "
                             "or more: longer while the queue moves")
    parser.add_argument('words', nargs=argparse.REMAINDER, metavar='-- COMMAND ...')


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    words = args.words[1:] if args.words[:1] == ['--'] else args.words
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    wait = args.wait_seconds if args.wait_seconds is not None else testing_turn.wait_limit(0.0)
    return hold(words, dict(os.environ), testing_turn.worktree_key(root) + '-hold', testing.main_root(root),
                args.slots, wait, lambda text: print(text, file=sys.stderr),
                records=testing.record_dir(root, os.environ), own_check=lambda: testing.own_hold(os.environ))
