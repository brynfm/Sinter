"""Peak memory of one test command, as a run-record field. Best effort: None when the platform gives it only at cost.
POSIX: RUSAGE_CHILDREN ru_maxrss after the wait (the largest child reaped so far in this runner process, so a later
target in one run can show an earlier one's peak). Windows: psutil, when importable, sampled over the process tree
while it runs; no psutil -> None."""
from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Mapping
from typing import Any

SAMPLE_SECONDS = 0.5
# What a recorded peak measures: 'tree' = the whole process tree (Windows, sampled); 'largest' = the largest single
# child (POSIX ru_maxrss). Records are machine-local: a line without peak_scope was measured this way.
PEAK_SCOPE = 'tree' if sys.platform == 'win32' else 'largest'

try:
    import psutil  # type: ignore
except ImportError:  # not installed: Windows records no peak
    psutil = None


def _tree_rss(pid: int, started_by: float | None = None, own: bool = True) -> int:
    """Resident bytes of the process and its descendants now; 0 when they are gone, or when the process started after
    `started_by` (epoch s): another one that was given a dead process's id. `own` False: the descendants only."""
    try:
        root = psutil.Process(pid)
        if started_by is not None and root.create_time() > started_by:
            return 0
        total = root.memory_info().rss if own else 0
        for child in root.children(recursive=True):
            try:
                total += child.memory_info().rss
            except (psutil.Error, OSError):  # Windows short of resources: psutil lets the OSError through
                continue
        return total
    except (psutil.Error, OSError):
        return 0


def rss_now(proc: subprocess.Popen[Any]) -> int:
    """Resident bytes of the process tree now; 0 when unknown (no psutil) or gone."""
    return 0 if psutil is None else _tree_rss(proc.pid)


def holder_rss(info: Mapping[str, Any]) -> int:
    """Resident bytes now of what a slot info's run has started, the runner left out as in a recorded peak (its `pid`,
    running when it took its slots at `taken_s`); 0 when unknown: no such fields (an older runner), no psutil, the
    process gone or not the one that wrote it."""
    pid, taken = info.get('pid'), info.get('taken_s')
    if psutil is None or type(pid) is not int or pid <= 0 or type(taken) is not float:
        return 0
    return _tree_rss(pid, taken, own=False)


def wait_with_peak(proc: subprocess.Popen[Any], timeout: float) -> tuple[int, int | None]:
    """(exit code, peak resident bytes or None). Raises subprocess.TimeoutExpired like proc.wait(timeout)."""
    if sys.platform == 'win32':  # short waits, without psutil too: a long one hides Ctrl+C
        deadline = time.monotonic() + timeout
        peak = 0
        while True:
            peak = max(peak, rss_now(proc))
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(proc.args, timeout)
            try:
                return proc.wait(timeout=min(SAMPLE_SECONDS, left)), peak or None
            except subprocess.TimeoutExpired:
                continue
    code = proc.wait(timeout=timeout)
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    except (ImportError, OSError, ValueError):
        return code, None
    return code, (peak if sys.platform == 'darwin' else peak * 1024) or None  # macOS bytes, Linux KiB
