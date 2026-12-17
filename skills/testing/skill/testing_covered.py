"""Landings a passed job run already tested (owner 2026-12-17: test each change once). A commit counts as tested when
its subject names a job (`jN:`, `jN ` or `(jN)`) and that job has a passed `job-run` line whose head holds the commit:
the same sha, or the same patch id among the head's last HEAD_COMMITS commits (a landing rebases, so shas change and
patch ids do not). Anything else, an unreadable record or a head git no longer has included, is not covered: behind
then runs the range as before."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Mapping, Sequence

from testing_launch import NO_WINDOW
from testing_once import JOB_KIND

GIT_SECONDS = 60
HEAD_COMMITS = 80  # a job's branch is never longer than this many commits in practice
SUBJECT_JOB = re.compile(r'^(j\d+)(?::|\s)|\((j\d+)\)\s*$')


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, stdin=subprocess.DEVNULL,
                          creationflags=NO_WINDOW, timeout=GIT_SECONDS)


def passed_heads(records: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """job id -> heads of its job-run lines that ran clean (every unit PASS; older lines without `clean` never count)."""
    heads: dict[str, list[str]] = {}
    for line in records:
        job, head = line.get('job'), line.get('head')
        if (line.get('kind') == JOB_KIND and line.get('clean') is True and not line.get('failed')
                and isinstance(job, str) and isinstance(head, str)):
            heads.setdefault(job, []).append(head)
    return heads


def _job_of(subject: str) -> str | None:
    found = {a or b for a, b in SUBJECT_JOB.findall(subject)}
    return found.pop() if len(found) == 1 else None


def _patch_ids(main: Path, *log_args: str) -> dict[str, str]:
    """commit -> stable patch id for `git log` arguments (merges and empty diffs have none)."""
    log = _git(main, 'log', '-p', '--format=%H', *log_args)
    if log.returncode != 0:
        return {}
    done = subprocess.run(['git', '-C', str(main), 'patch-id', '--stable'], input=log.stdout, capture_output=True,
                          creationflags=NO_WINDOW, timeout=GIT_SECONDS)
    pairs = (row.split() for row in done.stdout.decode('utf-8', 'replace').splitlines())
    return {row[1]: row[0] for row in pairs if len(row) == 2}


def untested(main: Path, start: str, to: str, records: Sequence[Mapping[str, Any]]) -> list[str]:
    """Commits in start..to (oldest first) that no passed job run covers; [] means the whole range is covered.
    A git failure lists every commit it could not judge, so the caller runs the range."""
    try:
        listing = _git(main, 'log', '--reverse', '--format=%H%x09%s', f'{start}..{to}')
        if listing.returncode != 0:
            return [to]
        landed = _patch_ids(main, f'{start}..{to}')
        heads = passed_heads(records)
        seen: dict[str, tuple[set[str], set[str]]] = {}  # head -> (shas, patch ids) of its last commits

        def branch(head: str) -> tuple[set[str], set[str]]:
            if head not in seen:
                ids = _patch_ids(main, '-n', str(HEAD_COMMITS), head)
                seen[head] = (set(ids), set(ids.values()))
            return seen[head]

        missing = []
        for row in listing.stdout.decode('utf-8', 'replace').splitlines():
            commit, _, subject = row.partition('\t')
            job = _job_of(subject)
            covered = job is not None and any(
                commit in (known := branch(head))[0] or landed.get(commit) in known[1]
                for head in heads.get(job, []))
            if not commit or not covered:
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
    for word in (args.start, args.to):
        if _git(main, 'rev-parse', '--verify', '--quiet', f'{word}^{{commit}}').returncode != 0:
            print(f'covered: {word} is not a commit here')
            return 2
    missing = untested(main, args.start, args.to, read_records(folder))
    print('covered: every commit had a passed job run' if not missing
          else f'covered: {len(missing)} commit(s) with no passed job run, first {missing[0][:10]}')
    return 1 if missing else 0
