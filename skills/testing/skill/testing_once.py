"""One targeted run per job (owner 2026-12-16): a completed targeted run is written down as a `job-run` line; a second
one for the same job is refused, and `run --failed` reruns only what failed. A job's id comes from --job, SINTER_JOB,
a branch named after the job, or the one job the commits since BASE name; none found -> not limited. --full and --one are not
limited. `job-run` lines sit in runs.jsonl beside the run lines."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any, Mapping, Sequence

from testing_launch import NO_WINDOW

JOB_KIND = 'job-run'
NO_LIMIT = 'none'  # --job / SINTER_JOB value: not a job's run (the landing gate's run on the landing tree)
ARGV_ROOM = 24_000
JOB_ID = re.compile(r'j\d+')
SUBJECT_JOB = re.compile(r'^(j\d+):|\((j\d+)\)\s*$')
PYTEST_FAILED = re.compile(r'^(?:FAILED|ERROR) (\S+?::.+?)(?: - .*)?$')


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(['git', '-C', str(root), *args], capture_output=True, stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.decode('utf-8', 'replace') if done.returncode == 0 else ''


def job_id(root: Path, asked: str | None, since: str | None, env: Mapping[str, str] = os.environ) -> str | None:
    named = (asked or env.get('SINTER_JOB') or '').strip().lower()
    if named:
        return None if named == NO_LIMIT else named
    branch = _git(root, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
    if JOB_ID.fullmatch(branch):
        return branch
    if not since:
        return None
    subjects = _git(root, 'log', '--format=%s', f'{since}..HEAD').split('\n')
    found = {a or b for subject in subjects for a, b in SUBJECT_JOB.findall(subject)}
    return found.pop() if len(found) == 1 else None


def last_run(records: Sequence[Mapping[str, Any]], job: str) -> Mapping[str, Any] | None:
    return next((r for r in reversed(records) if r.get('kind') == JOB_KIND and r.get('job') == job), None)


def refusal(job: str, record: Mapping[str, Any]) -> str:
    head = str(record.get('head') or '?')[:8]
    failed = record.get('failed') or {}
    then = (f'it failed in {", ".join(failed)}: fix, then `testing.py run --failed` (only the failed tests)' if failed
            else 'it passed: no more targeted runs for this job (one named test: `testing.py run --one TARGET TEST`)')
    return f'REFUSED: {job} already had its one targeted run (head {head}); {then}'


def failed_tests(log: Path | None) -> list[str]:
    """pytest's summary node ids in a unit's log; [] when the log names none (rerun the whole target)."""
    if log is None:
        return []
    try:
        lines = Path(log).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        match = PYTEST_FAILED.match(line)
        if match:
            name = match[1]
            if name.count('[') != name.count(']'):  # a parameter holding " - " was cut: run every case of the test
                name = name.split('[', 1)[0]
            found.append(name)
    return list(dict.fromkeys(found))


def job_line(job: str, head: str | None, outcomes: Mapping[str, Any], time: str,
             who: Mapping[str, Any], base: str | None = None, committed_tree: bool = False) -> dict[str, Any] | None:
    """The completed run's line; None when no test ran (CANNOT RUN only: the job still has its run)."""
    if not any(o.word in ('PASS', 'FAIL') for o in outcomes.values()):
        return None
    failed = {name: failed_tests(o.log) if o.reason != 'timeout' else []
              for name, o in outcomes.items() if o.word == 'FAIL'}
    clean = all(o.word == 'PASS' for o in outcomes.values())  # no FAIL, no CANNOT RUN: `covered` trusts only these
    return {'kind': JOB_KIND, 'job': job, 'head': head, 'time': time, 'failed': failed, 'clean': clean,
            'base': base, 'committed_tree': committed_tree, 'who': dict(who)}


def still_there(root: Path, test: str) -> bool:
    """False for a failed pytest test since renamed or deleted: asking for it would fail for ever."""
    path, _, rest = test.partition('::')
    name = rest.split('[', 1)[0].rsplit('::', 1)[-1]
    try:
        text = (root / path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return f'def {name}(' in text


def rerun_argv(command: Sequence[str], one: Sequence[str] | None, tests: Sequence[str]) -> list[str]:
    """The target's `one` command with every failed test in place of {test}; the whole command when it has no `one`,
    takes {test} inside a longer word, or no test names are known."""
    if not tests or not one or '{test}' not in one:
        return list(command)
    if sum(len(test) + 3 for test in tests) > ARGV_ROOM:  # Windows' command line ends near 32k
        return list(command)
    return [word for element in one for word in (tests if element == '{test}' else [element])]
