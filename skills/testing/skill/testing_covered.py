"""Landings a passed job run already tested: each change is tested once. A commit counts as tested when a passed
`job-run` line holds it in its own range base..head: the same sha, or the same patch id (a landing rebases, so shas
change and patch ids do not). The line is that of a job its subject names (testing_once.covered_jobs), or another
job's when that run asked every commit of its range (`any_job`), the asked range or what lies below it holds that run's
other commits too (it never saw this one without them), and no job's last run failed on it. Anything else, an unreadable record or a head git
no longer has included, is not covered: behind then runs the range as before. A passed `behind` run does not count: it
proves less than a job run (no full command, paths no target covers, older failures still open)."""
from __future__ import annotations

import argparse
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import git_start
from testing_once import JOB_KIND, covered_jobs, seconds_of

GIT_SECONDS = 60
RANGE_COMMITS = 2000  # of a run's range, newest first: a bound against a runaway range; `covered` says when it cuts one


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return git_start.git(root, *args, seconds=GIT_SECONDS)


@dataclass(frozen=True)
class Passed:
    """A job-run line that ran clean on base..head; `any_job`: it asked every commit there, whatever job each names."""
    job: str
    base: str
    head: str
    any_job: bool
    time: float  # seconds since the epoch; 0: unknown


def passed_runs(records: Sequence[Mapping[str, Any]]) -> list[Passed]:
    """The job-run lines that ran clean, newest first: every unit PASS, a clean committed tree and a known base. Older
    lines without `clean`, `committed_tree` or `base` never count: a run on uncommitted edits, or one whose base is
    unknown, proves nothing about the commits it names."""
    found = []
    for line in reversed(records):
        job, head, base = line.get('job'), line.get('head'), line.get('base')
        if (line.get('kind') == JOB_KIND and line.get('clean') is True and line.get('committed_tree') is True
                and not line.get('failed') and isinstance(job, str) and isinstance(head, str)
                and isinstance(base, str) and base):
            found.append(Passed(job, base, head, line.get('any_job') is True, seconds_of(line) or 0.0))
    return found


def _open_failures(records: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Each job's last line, where that run left something failed, vanished or never run."""
    last = {line.get('job'): line for line in records if line.get('kind') == JOB_KIND}
    return [line for line in last.values() if line.get('failed') or line.get('gone') or line.get('not_run')]


def _patch_ids(main: Path, *log_args: str) -> dict[str, str]:
    """commit -> patch id for `git log` arguments (merges and empty diffs have none). Whitespace counts: an indent is
    behaviour in Python. A git without --verbatim (before 2.39) gives none: only the same sha is covered. The machine's
    diff settings never change what a patch shows; a NUL cuts a line short for patch-id: then none."""
    log = _git(main, 'log', '-p', '-U3', '--no-color', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
               '--format=%H', *log_args)
    if log.returncode != 0 or b'\0' in log.stdout:
        return {}
    done = git_start.git(main, 'patch-id', '--verbatim', data=log.stdout, seconds=GIT_SECONDS)
    pairs = (row.split() for row in done.stdout.decode('utf-8', 'replace').splitlines())
    return {row[1]: row[0] for row in pairs if len(row) == 2}


def counter(main: Path) -> Callable[[str], bool] | None:
    """The map's own test of "this path can need a test" (False: a no_tests path no target reads, an `always` one
    included); None when the map cannot be read."""
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    try:
        return counted_by(testing.load_config(main))
    except Exception:  # noqa: BLE001  a missing or broken map: every commit needs a run, as before
        return None


def counted_by(config: Any) -> Callable[[str], bool]:
    """counter's test for a map already read."""
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    counted, always = testing._counted(config), tuple(p for t in config.targets if t.always for p in t.inputs)
    return lambda path: counted(path) or testing.matches(always, path)


def _nothing_to_test(main: Path, commit: str, counted: Callable[[str], bool] | None) -> bool:
    """True: every path the commit touches is one the map says needs no test (docs, markdown)."""
    if counted is None:
        return False
    try:
        done = _git(main, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z', '--root', '--ignore-submodules=none', commit)
    except (OSError, subprocess.TimeoutExpired):
        return False
    paths = [path for path in done.stdout.decode('utf-8', 'replace').split('\0') if path]
    return done.returncode == 0 and bool(paths) and not any(counted(path) for path in paths)


class _Ranges:
    """The commits of each run's base..head, read once."""

    def __init__(self, main: Path, cut: set[str] | None) -> None:
        self.main, self.cut = main, cut
        self.read: dict[tuple[str, str], tuple[list[str], dict[str, str]] | None] = {}

    def of(self, base: str, head: str) -> tuple[list[str], dict[str, str]] | None:
        """(shas newest first, sha -> patch id); None: git cannot tell."""
        if (base, head) not in self.read:
            held = ('--topo-order', '--no-merges', '-n', str(RANGE_COMMITS), f'{base}..{head}')
            shas = _git(self.main, 'rev-list', *held)  # not from the ids: an old git gives none
            listed = shas.stdout.decode('ascii', 'replace').split()
            if self.cut is not None and len(listed) == RANGE_COMMITS:
                self.cut.add(head)
            self.read[base, head] = (listed, _patch_ids(self.main, *held)) if shas.returncode == 0 else None
        return self.read[base, head]


def untested(main: Path, start: str, to: str, records: Sequence[Mapping[str, Any]],
             counted: Callable[[str], bool] | None = None, cut: set[str] | None = None) -> list[str]:
    """Commits in start..to (oldest first) that no passed job run covers and that are not known to touch nothing
    testable (an empty or merge commit is not); [] means the whole range is covered. Git failing on the range lists `to`
    alone, on one commit that commit: never [] on doubt, so the caller runs the range. `cut` takes the head of each
    range read only in part (RANGE_COMMITS)."""
    try:
        listing = _git(main, 'log', '--reverse', '--format=%H%x09%at%x09%s', f'{start}..{to}')
        if listing.returncode != 0:
            return [to]
        landed = _patch_ids(main, f'{start}..{to}')
        rows = [(row.split('\t', 2) + ['', ''])[:3] for row in listing.stdout.decode('utf-8', 'replace').splitlines()]
        asked, asked_ids = {row[0] for row in rows}, set(landed.values())
        passed, ranges, failures = passed_runs(records), _Ranges(main, cut), _open_failures(records)

        def holds(span: tuple[list[str], dict[str, str]], commit: str) -> str | None:
            """The span's commit with this sha or patch."""
            if commit in span[0]:
                return commit
            return next((sha for sha, patch in span[1].items() if patch == landed.get(commit)), None)

        def failed_on(commit: str, written: float) -> bool:
            """Whether a job's last run failed with this commit in its range, or that cannot be told."""
            for line in failures:
                if (seconds_of(line) or written) < written:  # before the commit was written
                    continue
                base, head = line.get('base'), line.get('head')
                if not base:  # its range is unknown: every commit below its head
                    if not head or _git(main, 'merge-base', '--is-ancestor', commit, str(head)).returncode != 1:
                        return True
                elif (span := ranges.of(str(base), str(head))) is None or holds(span, commit) is not None \
                        or span[0] and not (span[1] and commit in landed):  # no patch ids: another sha may hold it
                    return True
            return False

        def tested_by(run: Passed, commit: str, own: bool) -> bool:
            span = ranges.of(run.base, run.head)
            found = None if span is None else holds(span, commit)
            if found is None or own:
                return found is not None
            below = ranges.of(run.base, start) or ([], {})
            there, ids = asked | set(below[0]), asked_ids | set(below[1].values())
            return all(other in there or span[1].get(other) in ids or _nothing_to_test(main, other, counted)
                       for other in span[0] if other != found)

        def tested(commit: str, jobs: set[str], written: float) -> bool:
            if any(tested_by(run, commit, True) for run in passed if run.job in jobs):
                return len(jobs) == 1 or not failed_on(commit, written)  # one of them passed, another may have failed
            others = (run for run in passed if run.any_job and run.job not in jobs and run.time >= written)
            return any(tested_by(run, commit, False) for run in others) and not failed_on(commit, written)

        return [commit for commit, written, subject in rows
                if not commit or not tested(commit, covered_jobs(subject), float(written or 0))
                and not _nothing_to_test(main, commit, counted)]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return [to]


def add_parser(commands: Any) -> None:
    parser = commands.add_parser(
        'covered', help='is every commit in START..TO covered by a passed job run (head holds the commit)? exit 0 '
        'yes, 1 no or git could not tell (the push batch then needs a full pass), 2 a ref git does not know')
    parser.add_argument('start')
    parser.add_argument('to')


def command(args: argparse.Namespace) -> int:
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    from testing_records import read_records  # noqa: PLC0415
    root = testing.repo_root(Path.cwd()) or Path.cwd()
    main, folder = testing.main_root(root), testing.record_dir(root, os.environ)
    shas = []
    for word in (args.start, args.to):
        found = _git(root, 'rev-parse', '--verify', '--quiet', f'{word}^{{commit}}')  # HEAD: this worktree's
        if found.returncode != 0:
            print(f'covered: {word} is not a commit here')
            return 2
        shas.append(found.stdout.decode('ascii', 'replace').strip())
    cut: set[str] = set()
    missing = untested(main, *shas, read_records(folder), counter(main), cut)
    if missing and cut:
        print(f'covered: cannot tell for {len(missing)} commit(s), first {missing[0][:10]}: only the newest '
              f'{RANGE_COMMITS} commits of the run at {", ".join(sorted(head[:10] for head in cut))} were read')
    else:
        print('covered: every commit had a passed job run' if not missing
              else f'covered: {len(missing)} commit(s) with no passed job run, first {missing[0][:10]}')
    return 1 if missing else 0
