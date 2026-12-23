"""One targeted run per job (owner 2026-12-16): a completed targeted run is written down as a `job-run` line; a second
one for the same job is refused, and `run --failed` (testing_rerun) reruns what failed. A job's id comes from --job, SINTER_JOB,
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
NESTED = ('git cannot read the content: a submodule with changes or untracked files (`git -C PATH status`), a nested '
          'repository (ignore it or move it away), or a file another program holds')
NOT_HEAD = ('what ran is not what HEAD holds: an uncommitted or untracked file (git status: commit, remove or ignore '
            'it), a commit that landed meanwhile, or a path the tests read that is not checked out '
            '(`git submodule update --init`, `git sparse-checkout disable`)')
OTHER_MAP = "the test map changed since the job's run read it"
OUTSIDE = ("BASE is not in HEAD's history (name the commit the branch starts from; in a shallow clone "
           '`git fetch --unshallow`)')
FIRST_RUN = 'the first run did not prove the commits'
NOT_STARTED = 'a target of the first run could not start'
FIX_UNKNOWN = 'git cannot tell what changed since the failed run'
FRESH = '--fresh would rerun what passed on this head: leave it out'
NO_LIMIT = 'none'  # --job / SINTER_JOB value: not a job's run (the landing gate's run on the landing tree)
ARGV_ROOM = 24_000
JOB_ID = re.compile(r'j\d+')
SUBJECT_JOB = re.compile(r'^(j\d+):|\((j\d+)\)\s*$')
COVERED_SUBJECT_JOB = re.compile(r'^(j\d+)(?::|\s)|\((j\d+)\)\s*$')
SUBJECT_NOTE_JOB = re.compile(r'\((j\d+)[\s,][^()]*\)\s*$')
PYTEST_FAILED = re.compile(r'^(?:FAILED|ERROR) (\S+?::.+?)(?: - .*)?$')
PYTEST_OTHER = re.compile(r'^(?:FAILED|ERROR) \S')
PYTEST_NOT_FOUND = re.compile(r'^ERROR: not found: (.+::.*)$')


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


def covered_jobs(subject: str) -> set[str]:
    """The jobs `covered` reads a subject by: `jN: ...`, `jN ...`, `... (jN)`; with none of those, `... (jN note)`."""
    return ({a or b for a, b in COVERED_SUBJECT_JOB.findall(subject)}
            or set(SUBJECT_NOTE_JOB.findall(subject)))


def subject_warning(root: Path, job: str, since: str | None) -> str | None:
    """One line when `covered` would not match this job's commits by subject: some name another job, or none names it."""
    if not since:
        return None
    subjects = _git(root, 'log', '--format=%s', f'{since}..HEAD').split('\n')
    named = [covered_jobs(subject) for subject in subjects if subject]
    others = sorted({jobs.copy().pop() for jobs in named if len(jobs) == 1 and job not in jobs})
    if not named:  # an empty range or a failed git log: no commits to match
        return None
    mine = any(jobs == {job} for jobs in named)
    if not others and mine:
        return None
    count = sum(1 for jobs in named if len(jobs) == 1 and job not in jobs)
    return (f'covered will not match: {count or "no"} commit(s) name {", ".join(others) or "no job"}, not {job}; '
            f'reword subjects to "{job}: ..." or pass --job {others[0] if others else "<the job they name>"}')


def last_run(records: Sequence[Mapping[str, Any]], job: str) -> Mapping[str, Any] | None:
    return next((r for r in reversed(records) if r.get('kind') == JOB_KIND and r.get('job') == job), None)


def fix_allowed(done: Mapping[str, Any] | None, head: str, base: str | None) -> bool:
    """`run --fix`: one more run per changed head after a job's passed run (a review fix, a final-review fix pass); its
    line covers the new head. Targets unchanged since reuse, so each run costs only what changed. Not after a failed
    run (`--failed` is that path), not on the same head unless its run did not prove base..head."""
    return done is not None and not done.get('failed') and (
        done.get('head') != head or fix_start(done, base) is None and not done.get('gone'))


def fix_start(last: Mapping[str, Any] | None, base: str | None) -> str | None:
    """The head a --fix run selects from: the last run's when that proved base..head whole; None = the whole range."""
    proved = last is not None and last.get('clean') is True and last.get('committed_tree') is True \
        and base is not None and last.get('base') == base
    return last['head'] if proved and isinstance(last.get('head'), str) else None


def no_target(paths: Sequence[str]) -> str | None:
    return f'no target reads {", ".join(paths[:3])}{", ..." if len(paths) > 3 else ""} (map it)' if paths else None


def unproven_note(why: str, failed: bool = False) -> str:
    return (f"not the job's proof: {why}. Then {'fix, run --failed, then ' if failed else ''}"
            'run --since BASE --fix (reuses passes)')


def gone_text(gone: Mapping[str, Sequence[str]]) -> str:
    names = ', '.join(test for tests in gone.values() for test in tests)
    return f'{names}: failed, then renamed or removed, so never seen to pass. After the next commit: run --since BASE --fix'


def refusal(job: str, record: Mapping[str, Any], base: str | None = None) -> str:
    head = str(record.get('head') or '?')[:8]
    failed = record.get('failed') or {}
    then = (f'it failed in {", ".join(failed)}: fix, then `testing.py run --failed` (what failed, plus what the fix newly touches)' if failed
            else gone_text(record['gone']) if record.get('gone')
            else "it passed, but did not prove BASE..HEAD: `testing.py run --since BASE --fix` (reuses passes)"
            if base is not None and fix_start(record, base) is None
            else 'it passed: no more targeted runs for this job (one named test: `testing.py run --one TARGET TEST`)')
    return f'REFUSED: {job} already had its one targeted run (head {head}); {then}'


def fix_refusal(job: str, record: Mapping[str, Any], head: str, blocked: str | None = None) -> str:
    why = blocked or ('its last run failed: use `testing.py run --failed`' if record.get('failed') else
           gone_text(record['gone']) if record.get('gone') and record.get('head') == head else
           'the code has not changed since its run or the tree is dirty (commit first)')
    return f'REFUSED: {job} --fix: {why} (head {str(record.get("head") or "?")[:8]})'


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
        if not match and PYTEST_OTHER.match(line):  # a collection error names a file, not a test: rerun the whole unit
            return []
        if match:
            name = match[1]
            if name.count('[') != name.count(']'):  # a parameter holding " - " was cut: run every case of the test
                name = name.split('[', 1)[0]
            found.append(name)
    return list(dict.fromkeys(found))


def missing_tests(log: Path | None, tests: Sequence[str], root: Path) -> list[str]:
    """The `tests` pytest reports `ERROR: not found` in a unit's log (a parameter the fix removed): one such id aborts
    the whole call, so the others never ran. [] when the log names none."""
    if log is None:
        return []
    try:
        lines = Path(log).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []
    absent = {m[1].replace('\\', '/').casefold() for m in map(PYTEST_NOT_FOUND.match, lines) if m}
    base = root.resolve().as_posix().casefold()
    return [t for t in tests if f'{base}/{t}'.replace('\\', '/').casefold() in absent]


def job_line(job: str, head: str | None, outcomes: Mapping[str, Any], time: str,
             who: Mapping[str, Any], base: str | None = None, committed_tree: bool = False,
             fix: bool = False) -> dict[str, Any] | None:
    """The completed run's line; None when no test ran (CANNOT RUN only: the job still has its run). No outcomes =
    every target reused: those passes are its proof. `committed_tree`: it ran what `head` holds, no changed path
    without a target."""
    if outcomes and not any(o.word in ('PASS', 'FAIL') for o in outcomes.values()):
        return None
    # A target that ran and said it cannot run (exit set) is rerun whole by `--failed`, like a failure; a start failure
    # (no exit) is not: the run never began.
    reruns = {name for name, o in outcomes.items() if o.word == 'FAIL' or (o.word == 'CANNOT RUN' and o.exit is not None)}
    failed = {name: failed_tests(o.log) if o.reason != 'timeout' and o.word == 'FAIL' else []
              for name, o in outcomes.items() if name in reruns}
    clean = all(o.word == 'PASS' for o in outcomes.values())  # no FAIL, no CANNOT RUN: `covered` trusts only these
    only_failed = all(o.word == 'PASS' or name in reruns for name, o in outcomes.items())  # a fixed rerun may make it clean
    line = {'kind': JOB_KIND, 'job': job, 'head': head, 'time': time, 'failed': failed, 'clean': clean,
            'only_failed': only_failed, 'base': base, 'committed_tree': committed_tree, 'who': dict(who)}
    return {**line, 'fix': True} if fix else line


def still_there(root: Path, test: str) -> bool:
    """False for a failed pytest test since renamed or deleted: asking for it would fail for ever. A test file on its
    own (a file the rerun added) stands while it exists."""
    path, _, rest = test.partition('::')
    if not rest:
        return (root / path).is_file()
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
