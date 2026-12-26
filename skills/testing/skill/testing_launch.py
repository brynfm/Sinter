"""Launching one unit's command and reading its outcome: the process tree, its log, its JUnit report."""
from __future__ import annotations

import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence
from xml.etree import ElementTree

import testing_budget
import testing_job
import testing_leftovers
from testing_argv import env_value, resolve_argv
from testing_argv import cannot_start_reason as _cannot_start_reason
from testing_peak import wait_with_peak
from testing_records import BEHIND_ENV, now_utc

WINDOWS = os.name == 'nt'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # a console child never opens a window (full-screen programs)

TAIL_LINES = 20        # a FAIL prints its log's last lines
FAIL_CONTEXT_LINES = 4  # and each failing test's name line (below) with the lines before it: its error block
FAIL_SHOWN_LINES = 40
FAIL_MARKS = re.compile(r'^\s*(\(fail\)|FAILED |FAIL |not ok |[✗×✘] )')  # bun, pytest, vitest/jest, TAP
PAUSED_EXIT = 75


def tree_popen_kwargs() -> dict[str, Any]:
    """Popen arguments kill_tree relies on: no console window on Windows; own process group on POSIX (killpg)."""
    return {'creationflags': NO_WINDOW} if WINDOWS else {'start_new_session': True}


# TESTS_NORMAL_PRIORITY=1 (a setting, read through env_value): test processes keep normal priority (a CI box that is all theirs)
POSIX_NICE = 10


def _lowered(env: Mapping[str, str]) -> bool:
    return env_value(env, 'TESTS_NORMAL_PRIORITY') != '1'


def test_popen_kwargs(env: Mapping[str, str], threaded: bool = False) -> dict[str, Any]:
    """tree_popen_kwargs for a test command, one step below normal priority (children inherit it): a run takes the
    CPU other sessions leave idle instead of competing with them equally. It runs longer, never fails. threaded:
    no preexec_fn (unsafe while other threads run); start_command lowers the POSIX child after start instead."""
    kwargs = tree_popen_kwargs()
    if not _lowered(env):
        return kwargs
    if WINDOWS:
        kwargs['creationflags'] |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
    elif not threaded:
        kwargs['preexec_fn'] = lambda: os.nice(POSIX_NICE)
    return kwargs


def _lower_after_start(proc: subprocess.Popen[Any]) -> None:
    """POSIX, threaded launch: the child's process group POSIX_NICE below this process; best effort."""
    try:
        niceness = min(os.getpriority(os.PRIO_PROCESS, 0) + POSIX_NICE, 19)
        os.setpriority(os.PRIO_PGRP, proc.pid, niceness)
    except (AttributeError, OSError):
        pass


def kill_tree(proc: subprocess.Popen[Any]) -> None:
    """Kills a process and everything it started (Popen made with tree_popen_kwargs), then reaps it."""
    if sys.platform == 'win32':
        try:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()  # taskkill or killpg failed; harmless when it is gone
    except OSError:
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass


@dataclass
class Outcome:
    name: str                    # a target, or 'full' (the full command)
    word: str                    # PASS, FAIL, CANNOT RUN, PAUSED
    exit: int | None             # None: killed at the timeout, or never started
    seconds: float
    started: datetime
    reason: str | None = None    # 'timeout' (recorded); CANNOT RUN: why (output only)
    test_seconds: float | None = None
    slowest: list[list[Any]] = field(default_factory=list)  # every JUnit testcase [[name, seconds]], slowest first
    log: Path | None = None
    timeout: float | None = None  # the limit it was killed at (output only)
    cpu_percent: float | None = None  # machine CPU as it started: a slow run under load explains itself
    peak_rss_bytes: int | None = None  # peak resident memory of the command (testing_peak): None when unknown
    processes: int | None = None  # processes it started, itself included (testing_job): None when not counted
    workers: dict[str, Any] | None = None  # fewer pytest workers than asked: {asked, used, why} (testing_budget)


def junit_times(path: Path) -> tuple[float | None, list[list[Any]]]:
    """A JUnit file's test seconds (the testcases' sum) and its testcases slowest first; (None, []) when missing,
    unreadable or empty."""
    try:
        tree = ElementTree.parse(path)
    except (OSError, ElementTree.ParseError):
        return None, []
    cases: list[list[Any]] = []
    for case in tree.getroot().iter('testcase'):
        try:
            seconds = float(case.get('time') or '')
        except ValueError:
            continue
        if math.isfinite(seconds) and seconds >= 0:
            name, group = case.get('name') or '?', case.get('classname')
            cases.append([f'{group}::{name}' if group else name, round(seconds, 3)])
    if not cases:
        return None, []
    cases.sort(key=lambda case: -case[1])  # stable: file order among equals
    return round(sum(case[1] for case in cases), 3), cases


def junit_ran_nothing(path: Path) -> bool:
    """A readable JUnit report holding no testcase at all: the runner collected nothing. A missing or unreadable
    report is not this (a target may fail before writing it)."""
    try:
        return next(ElementTree.parse(path).getroot().iter('testcase'), None) is None
    except (OSError, ElementTree.ParseError):
        return False


CANNOT_RUN_LINE = re.compile(r'^SINTER-TESTS CANNOT RUN: (.+?)\s*$', re.MULTILINE)


def cannot_run_reason(log: Path | None) -> str | None:
    """The reason a test wrote as `SINTER-TESTS CANNOT RUN: <why>` into its output: the machine cannot run it (a
    VS Code update pending), so a failing exit is unverified, not broken. None when the log has no such line."""
    try:
        text = log.read_text(encoding='utf-8', errors='replace')[-20000:] if log else ''
    except OSError:
        return None
    found = CANNOT_RUN_LINE.findall(text)
    return found[-1] if found else None


def junit_all_skipped(path: Path) -> bool:
    """A readable JUnit report whose every testcase (one at least) was skipped: an optional tool was missing."""
    try:
        cases = list(ElementTree.parse(path).getroot().iter('testcase'))
    except (OSError, ElementTree.ParseError):
        return False
    return bool(cases) and all(case.find('skipped') is not None for case in cases)


class Running:
    """A started unit. wait() (any one thread) gives its Outcome, killing the tree at the timeout counted from the
    start, or when it is interrupted; kill() ends the tree from any thread, once."""

    def __init__(self, name: str, proc: subprocess.Popen[Any], counter: Any, started: datetime, clock: float,
                 timeout: float, junit_path: Path | None, log_path: Path, leftovers: Sequence[Path] = ()) -> None:
        self.name, self.proc, self._counter = name, proc, counter
        self._leftovers = leftovers  # of its last run: deleted when this one has ended
        self._started, self._clock, self._timeout = started, clock, timeout
        self._junit_path, self._log_path = junit_path, log_path
        self._kill_lock = threading.Lock()
        self._killed = False

    def kill(self) -> None:
        with self._kill_lock:
            if self._killed:
                return
            self._killed = True
        kill_tree(self.proc)

    def wait(self) -> Outcome:
        peak: int | None = None
        processes: int | None = None
        try:
            code: int | None
            left = max(self._timeout - (time.monotonic() - self._clock), 0.0)
            code, peak = wait_with_peak(self.proc, left)
            processes = self._counter.total() if self._counter else None
        except subprocess.TimeoutExpired:
            self.kill()  # taskkill /T or killpg, then reaps it
            code = None
        except BaseException:  # Ctrl+C never reaches the tests: their own console or session
            self.kill()
            raise
        finally:
            if self._counter:
                self._counter.close()
            testing_leftovers.delete_behind(self._leftovers)
        seconds = round(time.monotonic() - self._clock, 3)
        junit_path = self._junit_path
        test_seconds, slowest = junit_times(junit_path) if junit_path is not None else (None, [])
        if code is None:
            word, reason = 'FAIL', 'timeout'
        else:
            word, reason = ('PASS' if code == 0 else 'PAUSED' if code == PAUSED_EXIT else 'FAIL'), None
            if word == 'FAIL' and (said := cannot_run_reason(self._log_path)):
                word, reason = 'CANNOT RUN', said
            if word == 'PASS' and junit_path is not None and junit_ran_nothing(junit_path):
                word, reason = 'FAIL', 'no tests'  # exit 0 with nothing run proves nothing, and is never reused
            elif word == 'PASS' and junit_path is not None and junit_all_skipped(junit_path):
                reason = 'all skipped'  # PASS: a machine without the tool still lands; never reused (testing_records)
        return Outcome(self.name, word, code, seconds, self._started, reason, test_seconds, slowest, self._log_path,
                       self._timeout if code is None else None, peak_rss_bytes=peak, processes=processes)


def run_command(name: str, argv: Sequence[str], root: Path, work: Path, timeout: float, junit: bool,
                env: Mapping[str, str] | None = None, workers: int | None = None) -> Outcome:
    """Runs one command from the root, output to work/logs/<name>-<pid>-<epoch ms>.log; past timeout it is killed
    with its children.
    PASS on exit 0, PAUSED on 75, else FAIL; CANNOT RUN when the program is missing or will not start."""
    found = start_command(name, argv, root, work, timeout, junit, env, workers)
    return found if isinstance(found, Outcome) else found.wait()


def start_command(name: str, argv: Sequence[str], root: Path, work: Path, timeout: float, junit: bool,
                  env: Mapping[str, str] | None = None, workers: int | None = None,
                  threaded: bool = False, copy: str | None = None) -> Running | Outcome:
    """run_command's start: the Running unit, or its CANNOT RUN Outcome. threaded: other threads run beside this
    launch (no preexec_fn). copy: the lock it holds (testing_copies), which names its temp folder."""
    started = now_utc()
    stem = f'{name}-{os.getpid()}-{int(time.time() * 1000)}'  # one file per run: parallel runs never share one
    junit_path = work / 'junit' / f'{stem}.xml' if junit else None
    # Per target, under the system temp folder: tests guarding real data accept only temp paths (sessions_files).
    # A behind pass keeps its own locks, so its own folder too.
    project = work.name + ('-behind' if os.environ.get(BEHIND_ENV) else '')
    basetemp = Path(tempfile.gettempdir()) / 'sinter-tests' / project / (copy or name)
    leftovers: Sequence[Path] = ()
    if any('{basetemp}' in element for element in argv):
        basetemp.parent.mkdir(parents=True, exist_ok=True)  # pytest makes --basetemp without parents
        leftovers = testing_leftovers.set_aside(basetemp)
    resolved = resolve_argv(argv, os.environ, junit_path, root, basetemp)
    if resolved is None:
        return Outcome(name, 'CANNOT RUN', None, 0.0, started, _cannot_start_reason(argv, os.environ))
    command, extra_env = testing_budget.with_workers(resolved[0], workers), resolved[1]  # -n: the launch only
    log_path = work / 'logs' / f'{stem}.log'
    try:
        log = open(log_path, 'wb')
    except OSError as err:
        return Outcome(name, 'CANNOT RUN', None, 0.0, started, f'cannot write its log: {err}')
    clock = time.monotonic()
    with log:  # the child holds its own handle: ours closes before the log is read back
        try:
            proc, counter = testing_job.start(command, cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                                              stderr=subprocess.STDOUT, env={**os.environ, **extra_env, **(env or {})},
                                              **test_popen_kwargs(os.environ, threaded))
        except OSError as err:
            return Outcome(name, 'CANNOT RUN', None, 0.0, started, f'cannot start {command[0]}: {err}')
    if threaded and not WINDOWS and _lowered(os.environ):
        _lower_after_start(proc)
    return Running(name, proc, counter, started, clock, timeout, junit_path, log_path, leftovers)


def _log_lines(path: Path | None) -> list[str]:
    try:
        return path.read_bytes().decode('utf-8', errors='replace').splitlines() if path else []
    except OSError:
        return []


def _log_tail(path: Path | None) -> list[str]:
    return _log_lines(path)[-TAIL_LINES:]


def _log_failures(path: Path | None) -> list[str]:
    """The failing tests' name lines above the tail, each with the lines before it (a runner prints the error
    first): a CI log shows the last lines only, and the failing name has often scrolled out of them."""
    lines = _log_lines(path)
    above = lines[:-TAIL_LINES] if len(lines) > TAIL_LINES else []
    shown: list[str] = []
    taken = -1  # last index already shown
    for index, line in enumerate(above):
        if FAIL_MARKS.match(line):
            start = max(taken + 1, index - FAIL_CONTEXT_LINES)
            shown.extend(above[start:index + 1])
            taken = index
        if len(shown) >= FAIL_SHOWN_LINES:
            shown.append('... more failing tests: see the log')
            break
    return shown
