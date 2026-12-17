"""Peak memory of one test command, as a run-record field. Best effort: None when the platform gives it only at cost.
POSIX: RUSAGE_CHILDREN ru_maxrss after the wait (the largest child reaped so far in this runner process, so a later
target in one run can show an earlier one's peak). Windows: psutil, when importable, sampled over the process tree
while it runs; no psutil -> None."""
from __future__ import annotations

import subprocess
import sys
import time
from typing import Any

SAMPLE_SECONDS = 0.5
# What a recorded peak measures: 'tree' = the whole process tree (Windows, sampled); 'largest' = the largest single
# child (POSIX ru_maxrss). Records are machine-local: a line without peak_scope was measured this way.
PEAK_SCOPE = 'tree' if sys.platform == 'win32' else 'largest'

try:
    import psutil  # type: ignore
except ImportError:  # not installed: Windows records no peak
    psutil = None


def _tree_rss(proc: subprocess.Popen[Any]) -> int:
    """Resident bytes of the process and its descendants now; 0 when they are gone."""
    try:
        root = psutil.Process(proc.pid)
        total = root.memory_info().rss
        for child in root.children(recursive=True):
            try:
                total += child.memory_info().rss
            except psutil.Error:
                continue
        return total
    except psutil.Error:
        return 0


def rss_now(proc: subprocess.Popen[Any]) -> int:
    """Resident bytes of the process tree now; 0 when unknown (no psutil) or gone."""
    return 0 if psutil is None else _tree_rss(proc)


def wait_with_peak(proc: subprocess.Popen[Any], timeout: float) -> tuple[int, int | None]:
    """(exit code, peak resident bytes or None). Raises subprocess.TimeoutExpired like proc.wait(timeout)."""
    if sys.platform == 'win32':
        if psutil is None:
            return proc.wait(timeout=timeout), None
        deadline = time.monotonic() + timeout
        peak = 0
        while True:
            peak = max(peak, _tree_rss(proc))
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
