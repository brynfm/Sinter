"""Pi workers' clones (spec D2, j240): the room check and LFS probe copied from hooks/worktree-create.py (parity test
in tests/test_pi_run.py; the hook is not installed beside the skill), the workspace-root refusal (j231), the Pi
context-file check above {pi_state}, and make_clone: a shared, no-checkout clone of the project on branch pi/<run>,
its push URL dead, .git/ and .pi/ hidden from rg and fd (Pi's grep and find). Part of sessions.py (j207)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sessions_agreement import WORKSPACE, agreement_style
from sessions_base import AGREEMENT, NO_WINDOW, Refusal

MAX_TREE_MB = 2048  # = hooks/worktree-create.py MAX_TREE_MB (parity test)
MIN_FREE_GB = 20  # = hooks/worktree-create.py MIN_FREE_GB (parity test)
MB = 1024 * 1024
GB = 1024 * MB
SKIP_LFS = {'GIT_LFS_SKIP_SMUDGE': '1'}  # LFS files stay pointers: nothing downloaded
NO_LAZY_FETCH = {'GIT_NO_LAZY_FETCH': '1'}  # the estimate never fetches a missing blob
DEAD_PUSH_URL = 'disabled://pi-worker'
HIDDEN = ('.git/', '.pi/')  # appended to the clone's .git/info/exclude
CONTEXT_FILES = ('AGENTS.override.md', 'AGENTS.md', 'AGENTS.MD', 'CLAUDE.md', 'CLAUDE.MD')  # Pi's context walk
GIT_SECONDS = 600
FIX = 'free disk space, or give the task to a Claude agent'

NOT_A_REPO = '{folder} is not in a git repository: run pi run from the repository the task works in.'
WORKSPACE_ROOT = ("{root} is a workspace folder: a copy of it holds none of its repositories' code. cd into the "
                  'repository the task works in, then run pi run again.')
CONTEXT_ABOVE = '{path} sits above the Pi state folder: Pi would load it into every worker. Move it, or set SINTER_PI_STATE elsewhere.'
CLONE_FAILED = 'git {verb} failed for the Pi clone {clone}: {detail}'


def _git(cwd: str, *args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL, timeout=GIT_SECONDS,
                              env=None if env is None else dict(env),
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (OSError, subprocess.SubprocessError) as error:
        raise Refusal(f'git could not run in {cwd}: {error}') from error


def _megabytes(size: float) -> str:
    return f'{size / MB:,.1f} MB' if size < 10 * MB else f'{size / MB:,.0f} MB'


def checkout_bytes(root: str, rev: str) -> int:
    """Copy of the hook's checkout_bytes: the blob bytes of `rev`'s tree; a partial clone's missing blob refuses."""
    listed = _git(root, 'ls-tree', '-r', '-l', '-z', rev, env={**os.environ, **NO_LAZY_FETCH})
    if listed.returncode != 0:
        raise Refusal(f'git ls-tree {rev} failed in {root}: {listed.stderr.strip()}')
    total = unknown = 0
    for entry in listed.stdout.split('\0'):
        fields = entry.partition('\t')[0].split()
        if len(fields) != 4 or fields[1] != 'blob':
            continue
        if fields[3].isdigit():
            total += int(fields[3])
        else:
            unknown += 1
    if unknown:
        raise Refusal(f'refused: partial clone: sizes unknown for {unknown} files of {rev}; {FIX}')
    return total


def check_room(root: str, rev: str, max_tree_mb: float, min_free_gb: float, disk_usage: Callable[[str], Any]) -> None:
    """Copy of the hook's check_room: Refusal when `rev`'s checkout is over the cap or would leave its disk (as
    `disk_usage` reads it: pi run passes {pi_state}'s) under the free floor."""
    estimate = checkout_bytes(root, rev)
    if estimate > max_tree_mb * MB:
        raise Refusal(f'refused: the checkout of {rev} is estimated at {_megabytes(estimate)}, over the cap of '
                      f'{max_tree_mb} MB (MAX_TREE_MB, sessions_pi_clone.py): {FIX}')
    free = disk_usage(root).free
    if free - estimate < min_free_gb * GB:
        raise Refusal(f'refused: {free / GB:,.1f} GiB free on the Pi state disk, {(free - estimate) / GB:,.1f} GiB '
                      f'after this clone, under the floor of {min_free_gb} GiB (MIN_FREE_GB, sessions_pi_clone.py): {FIX}')


def has_lfs_paths(root: str) -> bool:
    """Copy of the hook's has_lfs_paths: any tracked path with the filter=lfs attribute."""
    listed = _git(root, 'ls-files', '-z', ':(attr:filter=lfs)')
    return listed.returncode == 0 and bool(listed.stdout.strip('\0'))


def is_workspace_root(root: str) -> bool:
    """The hook's is_workspace_root, read by the sessions code itself: the agreement says `Style: workspace`."""
    try:
        text = Path(root).joinpath(AGREEMENT).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return agreement_style(text) == WORKSPACE


def repo_head(folder: Path) -> tuple[Path, str]:
    """(git top level of `folder`, its HEAD commit); Refusal outside a repository or before its first commit."""
    top = _git(str(folder), 'rev-parse', '--show-toplevel')
    head = _git(str(folder), 'rev-parse', '--verify', 'HEAD^{commit}')
    if top.returncode != 0 or head.returncode != 0 or not top.stdout.strip():
        raise Refusal(NOT_A_REPO.format(folder=folder))
    return Path(top.stdout.strip()), head.stdout.strip()


def project_identity(repo: Path) -> tuple[str | None, str | None]:
    """The project's effective user.name and user.email (local over global, as a commit made there would use); None
    for one unset. A clone does not inherit the project's .git/config, so the run records these."""
    values = []
    for key in ('user.name', 'user.email'):
        read = _git(str(repo), 'config', key)
        values.append(read.stdout.strip() or None if read.returncode == 0 else None)
    return values[0], values[1]


def _disk(state: Path) -> Callable[[str], Any]:
    state.mkdir(parents=True, exist_ok=True)
    return lambda _root: shutil.disk_usage(state)


def preflight(repo: Path, rev: str, state: Path, resume: bool = False) -> None:
    """Refusals before a run is claimed: a Pi context file above the clones; for a new clone also a workspace root
    and no room (a resume reuses its clone: neither applies)."""
    work = Path(os.path.abspath(state)) / 'work'
    for folder in (work, *work.parents):
        for name in CONTEXT_FILES:
            if (folder / name).is_file():
                raise Refusal(CONTEXT_ABOVE.format(path=folder / name))
    if resume:
        return
    if is_workspace_root(str(repo)):
        raise Refusal(WORKSPACE_ROOT.format(root=repo))
    check_room(str(repo), rev, MAX_TREE_MB, MIN_FREE_GB, _disk(state))


def make_clone(project: Path, clone: Path, rev: str, env: dict[str, str], room: bool = True) -> None:
    """{pi_state}/work/<run> (spec D2): room checked on {pi_state}'s disk (room=False: the caller's preflight did,
    under the same start lock), `git clone --shared --no-checkout`, branch pi/<run> at `rev` with LFS files as
    pointers, origin's push URL dead, .git/ and .pi/ excluded from search."""
    if room:
        check_room(str(project), rev, MAX_TREE_MB, MIN_FREE_GB, _disk(clone.parent.parent))
    clone.parent.mkdir(parents=True, exist_ok=True)
    quiet = {**env, **SKIP_LFS, 'GIT_TERMINAL_PROMPT': '0'}
    steps = ((str(clone.parent), ('clone', '-q', '--shared', '--no-checkout', '--', str(project), str(clone))),
             (str(clone), ('checkout', '-q', '-b', f'pi/{clone.name}', rev)),
             (str(clone), ('config', 'remote.origin.pushurl', DEAD_PUSH_URL)))
    for cwd, args in steps:
        done = _git(cwd, *args, env=quiet)
        if done.returncode != 0:
            raise OSError(CLONE_FAILED.format(verb=args[0], clone=clone, detail=(done.stderr or done.stdout).strip()))
    exclude = clone / '.git' / 'info' / 'exclude'
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with open(exclude, 'a', encoding='utf-8') as lines:
        lines.write('\n' + '\n'.join(HIDDEN) + '\n')
