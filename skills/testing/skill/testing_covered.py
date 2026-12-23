"""Landings a passed job run already tested (owner 2026-12-17: test each change once). A commit counts as tested when
its subject names a job (`jN:`, `jN `, `(jN)` or `(jN note)`) and that job has a passed `job-run` line whose head holds
the commit: the same sha, or the same patch id among the head's last HEAD_COMMITS commits (a landing rebases, so shas
change and patch ids do not). Anything else, an unreadable record or a head git no longer has included, is not covered:
behind then runs the range as before."""
from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from testing_launch import NO_WINDOW
from testing_once import JOB_KIND, covered_jobs

GIT_SECONDS = 60
HEAD_COMMITS = 80  # a job's branch is never longer than this many commits in practice


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, stdin=subprocess.DEVNULL,
                          creationflags=NO_WINDOW, timeout=GIT_SECONDS)


def passed_heads(records: Sequence[Mapping[str, Any]]) -> dict[str, list[tuple[str, str]]]:
    """job id -> (base, head) of its job-run lines that ran clean: every unit PASS, a clean committed tree and a known
    base. Older lines without `clean`, `committed_tree` or `base` never count: a run on uncommitted edits, or one
    whose base is unknown, proves nothing about the commits it names."""
    heads: dict[str, list[tuple[str, str]]] = {}
    for line in records:
        job, head, base = line.get('job'), line.get('head'), line.get('base')
        if (line.get('kind') == JOB_KIND and line.get('clean') is True and line.get('committed_tree') is True
                and not line.get('failed') and isinstance(job, str) and isinstance(head, str)
                and isinstance(base, str) and base):
            heads.setdefault(job, []).append((base, head))
    return heads


def _job_of(subject: str) -> str | None:
    found = covered_jobs(subject)
    return found.pop() if len(found) == 1 else None


def _patch_ids(main: Path, *log_args: str) -> dict[str, str]:
    """commit -> patch id for `git log` arguments (merges and empty diffs have none). Whitespace counts: an indent is
    behaviour in Python. A git without --verbatim (before 2.39) gives none: only the same sha is covered."""
    log = _git(main, 'log', '-p', '--format=%H', *log_args)
    if log.returncode != 0:
        return {}
    done = subprocess.run(['git', '-C', str(main), 'patch-id', '--verbatim'], input=log.stdout, capture_output=True,
                          creationflags=NO_WINDOW, timeout=GIT_SECONDS)
    pairs = (row.split() for row in done.stdout.decode('utf-8', 'replace').splitlines())
    return {row[1]: row[0] for row in pairs if len(row) == 2}


def counter(main: Path) -> Callable[[str], bool] | None:
    """The map's own test of "this path can need a test" (False: a no_tests path no target reads, an `always` one
    included); None when the map cannot be read."""
    import testing  # noqa: PLC0415  testing.py imports this module: imported when called, never at load
    try:
        config = testing.load_config(main)
        counted, always = testing._counted(config), tuple(p for t in config.targets if t.always for p in t.inputs)
        return lambda path: counted(path) or testing.matches(always, path)
    except Exception:  # noqa: BLE001  a missing or broken map: every commit needs a run, as before
        return None


def _nothing_to_test(main: Path, commit: str, counted: Callable[[str], bool] | None) -> bool:
    """True: every path the commit touches is one the map says needs no test (docs, markdown)."""
    if counted is None:
        return False
    try:
        done = _git(main, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z', '--root', commit)
    except (OSError, subprocess.TimeoutExpired):
        return False
    paths = [path for path in done.stdout.decode('utf-8', 'replace').split('\0') if path]
    return done.returncode == 0 and bool(paths) and not any(counted(path) for path in paths)


def untested(main: Path, start: str, to: str, records: Sequence[Mapping[str, Any]],
             counted: Callable[[str], bool] | None = None) -> list[str]:
    """Commits in start..to (oldest first) that no passed job run covers and that are not known to touch nothing
    testable (an empty or merge commit is not); [] means the whole range is covered. Git failing on the range lists `to`
    alone, on one commit that commit: never [] on doubt, so the caller runs the range."""
    try:
        listing = _git(main, 'log', '--reverse', '--format=%H%x09%s', f'{start}..{to}')
        if listing.returncode != 0:
            return [to]
        landed = _patch_ids(main, f'{start}..{to}')
        heads = passed_heads(records)
        seen: dict[tuple[str, str], tuple[set[str], set[str]]] = {}  # (base, head) -> shas, patch ids in base..head

        def branch(span: tuple[str, str]) -> tuple[set[str], set[str]]:
            if span not in seen:
                held = ('-n', str(HEAD_COMMITS), f'{span[0]}..{span[1]}')
                shas = _git(main, 'rev-list', '--no-merges', *held)  # not from the ids: an old git gives none
                seen[span] = (set(shas.stdout.decode('ascii', 'replace').split()) if shas.returncode == 0 else set(),
                              set(_patch_ids(main, *held).values()))
            return seen[span]

        missing = []
        for row in listing.stdout.decode('utf-8', 'replace').splitlines():
            commit, _, subject = row.partition('\t')
            job = _job_of(subject)
            covered = job is not None and any(
                commit in (known := branch(span))[0] or landed.get(commit) in known[1]
                for span in heads.get(job, []))
            if not commit or not (covered or _nothing_to_test(main, commit, counted)):
                missing.append(commit)
        return missing
    except (OSError, subprocess.TimeoutExpired):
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
    missing = untested(main, *shas, read_records(folder), counter(main))
    print('covered: every commit had a passed job run' if not missing
          else f'covered: {len(missing)} commit(s) with no passed job run, first {missing[0][:10]}')
    return 1 if missing else 0
