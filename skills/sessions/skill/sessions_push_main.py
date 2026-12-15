"""`push-main` (j554, design docs/2026-12-15-j554-push-main-design.md): the coordinator pushes the main tree's `main`
to origin: a fast-forward only, exactly the sha checked, protected paths only on its recorded `push-ok <sha>`.
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

import sessions_land_worktree as worktree
from sessions_land_state import NL, LandError, _text, main_tree, run_git
from sessions_pi_land import PROTECTED_BRANCH, protected_paths
from sessions_store import sanitize

REMOTE = 'origin'
LOCAL_REF = 'refs/heads/main'
REMOTE_REF = 'refs/remotes/origin/main'
SHORT = 12  # a sha shown cut so, as the job facts show it
# The coordinator's list (guard and harness code, machine files) beyond land --branch's set; protected_paths adds any
# part starting .git, 8.3 alias parts and the test map, and matches CLAUDE.md, AGENTS.md at any depth.
PROTECTED_PUSH = (*PROTECTED_BRANCH, 'mods/guard/', 'mods/coordinator/hooks/', 'harness/', 'machines/')

NOT_FAST_FORWARD = 'REFUSED: not a fast-forward: origin/main holds commits main lacks. Nothing pushed.'
NEEDS_OK = ('REFUSED: protected paths; the coordinator logs sessions.py decided "{text}" --where <file>, then '
            'push-main --protected-ok d<N>.')
NO_OK = '--protected-ok {ok}: {why}. Nothing pushed.'


def run_push_main(folder: Path, env: Mapping[str, str], ok: str | None, dry_run: bool) -> int:
    """`push-main`: prints each step's result and one refusal at most; exit 0 pushed or nothing to push, 1 refused,
    2 protected paths with no OK or not the main tree."""
    try:
        main = _main(folder)
        _power(main, env)
        sha, base = _checked_range(main)
        if sha == base:
            print('Nothing to push.')
            return 0
        print(_text(_git(main, 'log', '--oneline', f'{base}..{sha}').stdout))
        covered = _covered(main, env, ok, base, sha)
        done = f'{sha[:SHORT]} to origin/main' + (f', covered by {covered}.' if covered is not None else '.')
        if dry_run:
            print(f'Dry run: would push {done}')
            return 0
        # Exactly the checked sha: a commit main gains meanwhile is not pushed; no --no-verify, the pre-push scan runs.
        pushed = run_git(main, 'push', '-q', REMOTE, f'{sha}:{LOCAL_REF}', mutating=True)
        if pushed.returncode != 0:
            raise LandError(1, f'git push failed: {_text(pushed.stderr) or _text(pushed.stdout)}')
        print(f'Pushed {done}')
        return 0
    except LandError as error:
        print(str(error))
        return error.code


def _main(folder: Path) -> Path:
    """land's main tree check (a linked worktree refused, exit 2), its words naming this command."""
    try:
        return main_tree(folder)
    except LandError as error:
        raise LandError(error.code, str(error).replace('Run land from', 'Run push-main from', 1)) from None


def _power(main: Path, env: Mapping[str, str]) -> None:
    """The push power for this caller (ROLE_POWERS['coordinator']). Call-time import: role code loads only here."""
    import sessions_role
    refusal = sessions_role.power_refusal(main, 'push', env)
    if refusal is not None:
        raise LandError(1, refusal)


def _git(main: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    ran = run_git(main, *args)
    if ran.returncode != 0:
        raise LandError(1, f'git {args[0]} failed: {_text(ran.stderr)}. Nothing pushed.')
    return ran


def _checked_range(main: Path) -> tuple[str, str]:
    """(main's full sha now, origin/main's after a fetch); refused unless origin/main is an ancestor of main. The
    fetch names its refspec: origin/main is fresh whatever the remote's fetch config says."""
    fetched = run_git(main, 'fetch', '-q', REMOTE, f'+{LOCAL_REF}:{REMOTE_REF}', mutating=True)
    if fetched.returncode != 0:
        raise LandError(1, f'git fetch origin failed: {_text(fetched.stderr) or "no answer"}. Nothing pushed.')
    found = {}
    for ref, name in ((LOCAL_REF, 'main'), (REMOTE_REF, 'origin/main')):
        ran = run_git(main, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}')
        if ran.returncode != 0 or not _text(ran.stdout):
            raise LandError(1, f'No {name} here. Nothing pushed.')
        found[name] = _text(ran.stdout)
    sha, base = found['main'], found['origin/main']
    ancestor = run_git(main, 'merge-base', '--is-ancestor', base, sha)
    if ancestor.returncode == 1:
        raise LandError(1, NOT_FAST_FORWARD)
    if ancestor.returncode != 0:
        raise LandError(1, f'git merge-base failed: {_text(ancestor.stderr)}. Nothing pushed.')
    return sha, base


def _covered(main: Path, env: Mapping[str, str], ok: str | None, base: str, sha: str) -> str | None:
    """None when no path from `base` to `sha` is protected (any --protected-ok unread); else the OK id that covers
    them, after the paths are printed, or refused. --no-renames: a move out of a protected folder shows both names."""
    changed = _git(main, 'diff', '--name-only', '--no-renames', '-z', base, sha)
    paths = [name for name in changed.stdout.decode('utf-8', errors='replace').split('\0') if name]
    touched = protected_paths(paths, PROTECTED_PUSH)
    if not touched:
        return None
    print(NL.join(['PROTECTED PATHS:', *touched]))
    wanted = worktree.PUSH_OK_WORD + sha
    if ok is None:
        raise LandError(2, NEEDS_OK.format(text=wanted))
    why = worktree.ok_refusal(main, env, ok, wanted, own_refused=False)
    if why is not None:
        raise LandError(1, NO_OK.format(ok=sanitize(ok), why=why))
    return ok
