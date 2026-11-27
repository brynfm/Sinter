"""One-off tool, j205 D1 (spec docs/2026-11-27-two-repos-spec.md): join local main and origin/main, which hold the
same tree in different commits, with one plumbing merge commit. No rewrite, no force, no `git merge`: the work tree and
index are never touched; the ref moves by compare-and-swap. Reruns when a route push makes the lines diverge again."""
import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from cidelib import process
from cidelib.config import Refusal

MESSAGE = 'Join the two main lines (j205 D1): local main and origin/main hold the same tree'
MAIN, ORIGIN_MAIN, GOOD = 'refs/heads/main', 'refs/remotes/origin/main', 'refs/heads/good'
FETCH_TIMEOUT = 120.0
CITED_SUFFIXES = {'.md', '.txt', '.json'}
HASH_TOKEN = re.compile(rb'(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])')
FULL_HASH = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')


@dataclass(frozen=True)
class Join:
    ours: str
    theirs: str
    tree: str


def run_git(repo: Path, *args: str, stdin: bytes | None = None, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    """A local git read or write; exit code outside `ok` -> Refusal with git's first stderr line."""
    try:
        done = subprocess.run(['git', *args], cwd=repo, input=stdin, capture_output=True)
    except OSError as error:
        raise Refusal(f'git did not run: {error}')
    if done.returncode not in ok:
        first = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[0]
        raise Refusal(f'git {args[0]} failed: {first}')
    return done


def text(repo: Path, *args: str) -> str:
    return run_git(repo, *args).stdout.decode('utf-8', 'replace').strip()


def is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    return run_git(repo, 'merge-base', '--is-ancestor', ancestor, descendant, ok=(0, 1)).returncode == 0


def bundle(repo: Path, out: Path) -> list[str]:
    """Backup of every ref before the join: created, verified, its heads listed (`main`, `origin/main`, `good`)."""
    out = out.resolve()
    if out.exists():
        raise Refusal(f'{out} exists; refusing to overwrite a bundle')
    run_git(repo, 'bundle', 'create', str(out), '--all')
    run_git(repo, 'bundle', 'verify', str(out))
    heads = {}
    for row in text(repo, 'bundle', 'list-heads', str(out)).splitlines():
        parts = row.split()
        if len(parts) == 2:
            heads[parts[1]] = parts[0]
    return [f'{label} {heads.get(ref, "missing")}'
            for label, ref in (('main', MAIN), ('origin/main', ORIGIN_MAIN), ('good', GOOD))]


def fetch_origin(repo: Path) -> None:
    ran = process.run_bounded(['git', 'fetch', 'origin'], timeout=FETCH_TIMEOUT,
                              env={**os.environ, **process.NO_PROMPT_ENV}, cwd=repo)
    if ran is None:
        raise Refusal('git fetch origin did not finish')
    if ran.code != 0:
        first = (ran.err.strip().splitlines() or [f'exit {ran.code}'])[0]
        raise Refusal(f'git fetch origin failed: {first}')


def plan_join(repo: Path, *, fetch: bool = True) -> Join:
    if fetch:
        fetch_origin(repo)
    ours = text(repo, 'rev-parse', '--verify', f'{MAIN}^{{commit}}')
    theirs = text(repo, 'rev-parse', '--verify', f'{ORIGIN_MAIN}^{{commit}}')
    tree = text(repo, 'rev-parse', '--verify', f'{ours}^{{tree}}')
    other_tree = text(repo, 'rev-parse', '--verify', f'{theirs}^{{tree}}')
    if tree != other_tree:
        raise Refusal(f'The trees differ (main {tree}, origin/main {other_tree}); a join would change files.')
    if is_ancestor(repo, theirs, ours):
        raise Refusal('Lines already joined.')
    return Join(ours, theirs, tree)


def cited_unreachable(repo: Path, roots: list[Path], tip: str) -> set[str]:
    """Commits that notes under `roots` cite (7-40 hex tokens) and that `tip` does not reach."""
    tokens: set[bytes] = set()
    for root in roots:
        for folder, subfolders, names in os.walk(root):
            subfolders[:] = [name for name in subfolders if name != '.git']
            for name in names:
                if Path(name).suffix.lower() in CITED_SUFFIXES:
                    try:
                        tokens.update(HASH_TOKEN.findall((Path(folder) / name).read_bytes().lower()))
                    except OSError:
                        continue
    if not tokens:
        return set()
    checked = run_git(repo, 'cat-file', '--batch-check', stdin=b'\n'.join(sorted(tokens)) + b'\n').stdout
    commits = set()
    for row in checked.decode('utf-8', 'replace').splitlines():
        parts = row.split()
        if len(parts) == 3 and parts[1] == 'commit' and FULL_HASH.fullmatch(parts[0]):
            commits.add(parts[0])
    if not commits:
        return set()
    reachable = set(text(repo, 'rev-list', tip).splitlines())
    return commits - reachable


def commit_header(repo: Path, commit: str) -> tuple[str, list[str]]:
    """(tree, parents) read from the commit object itself."""
    tree, parents = '', []
    for row in run_git(repo, 'cat-file', 'commit', commit).stdout.decode('utf-8', 'replace').splitlines():
        if not row:
            break
        key, _, value = row.partition(' ')
        if key == 'tree':
            tree = value
        elif key == 'parent':
            parents.append(value)
    return tree, parents


def join(repo: Path, *, apply: bool, fetch: bool = True, cited_roots: list[Path]) -> tuple[int, list[str]]:
    """(exit code, lines): 0 for a plan or a finished join, 1 for a refusal or a failed post-check."""
    try:
        planned = plan_join(repo, fetch=fetch)
        cited_before = cited_unreachable(repo, cited_roots, planned.ours)
        report = [f'ours   {planned.ours}', f'theirs {planned.theirs}', f'tree   {planned.tree}',
                  f'cited unreachable: {len(cited_before)}']
        if not apply:
            return 0, report + ['Plan only; --apply makes the merge commit.']
        status_before = run_git(repo, 'status', '--porcelain=v1', '-z').stdout
        merged = text(repo, 'commit-tree', planned.tree, '-p', planned.ours, '-p', planned.theirs, '-m', MESSAGE)
        if commit_header(repo, merged) != (planned.tree, [planned.ours, planned.theirs]):
            raise Refusal(f'The new commit {merged} has the wrong tree or parents; main not moved.')
        moved = run_git(repo, 'update-ref', '-m', 'j205 D1', MAIN, merged, planned.ours, ok=(0, 1, 128))
        if moved.returncode != 0:
            reason = (moved.stderr.decode('utf-8', 'replace').strip().splitlines() or ['no reason given'])[0]
            return 1, report + [f'main moved since the plan or could not be updated ({reason}); main unchanged. '
                                f'Expected {planned.ours}; the merge {merged} (parents {planned.ours}, '
                                f'{planned.theirs}) is unreferenced.']
    except Refusal as refusal:
        return 1, [str(refusal)]
    report.append(f'main {planned.ours} -> {merged}')
    problems = []
    try:
        if run_git(repo, 'status', '--porcelain=v1', '-z').stdout != status_before:
            problems.append('git status changed')
        if not is_ancestor(repo, planned.theirs, MAIN):
            problems.append('origin/main is not an ancestor of main')
        if not cited_unreachable(repo, cited_roots, merged) <= cited_before:
            problems.append('a cited commit became unreachable')
    except Refusal as refusal:
        problems.append(str(refusal))
    if problems:
        return 1, report + [f'Post-check failed: {"; ".join(problems)}.', f'Before {planned.ours}, after {merged}.',
                            f'Undo: git update-ref refs/heads/main {planned.ours} {merged}']
    return 0, report + ['Post-check passed: status unchanged, origin/main is an ancestor, cited commits reachable.']


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m cidelib.join_lines', description=__doc__)
    parser.add_argument('--repo', type=Path)
    parser.add_argument('--no-fetch', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--bundle', type=Path)
    args = parser.parse_args(argv)
    try:
        repo = args.repo or Path(text(Path.cwd(), 'rev-parse', '--show-toplevel'))
        if args.bundle:
            print('\n'.join(bundle(repo, args.bundle)))
            return 0
    except Refusal as refusal:
        print(refusal)
        return 1
    code, report = join(repo, apply=args.apply, fetch=not args.no_fetch, cited_roots=[repo / 'docs', repo / 'temp'])
    print('\n'.join(report))
    return code


if __name__ == '__main__':
    sys.exit(main())
