"""`push-main` (j554, design docs/2026-12-15-j554-push-main-design.md): the coordinator pushes the main tree's `main`
to origin: a fast-forward only, exactly the sha checked onto exactly the base checked, protected paths only on its
recorded `push-ok <sha>`. Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path

import sessions_land_worktree as worktree
from sessions_land_state import NL, LandError, _text, main_tree, run_git
from sessions_pi_land import PROTECTED_BRANCH, _folded, protected_paths
from sessions_store import sanitize

REMOTE = 'origin'
LOCAL_REF = 'refs/heads/main'
REMOTE_REF = 'refs/remotes/origin/main'
SHORT = 12  # a sha shown cut so, as the job facts show it
# The coordinator's list (guard and harness code, machine files, files a harness reads) beyond land --branch's set;
# protected_paths adds any part starting .git, 8.3 alias parts and the test map; a name (no `/`) matches at any depth.
PROTECTED_PUSH = (*PROTECTED_BRANCH, 'mods/guard/', 'mods/coordinator/hooks/', 'harness/', 'machines/', '.mcp.json',
                  'CLAUDE.local.md', 'GEMINI.md')
# The code that enforces the list, the OK and the powers, and the installer: exact paths from the top (ruling d259).
PROTECTED_FILES = tuple(f'skills/sessions/skill/{name}' for name in (
    'sessions_push_main.py', 'sessions_pi_land.py', 'sessions_land_worktree.py', 'sessions_digest.py',
    'sessions_coordination.py', 'sessions_role.py', 'role_fence.py')) + ('sinter.py',)
# Owner-only (decision 2026-12-14): marked in the listing; the coordinator asks the owner before logging its OK.
OWNER_FOLDERS = ('settings', 'rules')
OWNER_NAMES = ('claude.md', 'agents.md')

NOT_FAST_FORWARD = 'REFUSED: not a fast-forward: origin/main holds commits main lacks. Nothing pushed.'
NEEDS_OK = ('REFUSED: protected paths; the coordinator logs sessions.py decided "{text}" --where <file>, then '
            'push-main --protected-ok d<N>.')
NO_OK = '--protected-ok {ok}: {why}. Nothing pushed.'
OWNER_ONLY = "owner-only (the owner's typed yes before the OK): {paths}"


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
        print(NL.join(_shown(line) for line in _text(_git(main, 'log', '--oneline', f'{base}..{sha}').stdout)
                      .split('\n')))
        covered = _covered(main, env, ok, base, sha)
        done = f'{sha[:SHORT]} to origin/main' + (f', covered by {covered}.' if covered is not None else '.')
        if dry_run:
            print(f'Dry run: would push {done}')
            return 0
        # Exactly the checked sha onto exactly the checked base: the lease refuses a push URL elsewhere or origin moved
        # since the fetch; a commit main gains meanwhile is not pushed; no --no-verify, the pre-push scan runs.
        pushed = _run(main, 'push', '-q', f'--force-with-lease={LOCAL_REF}:{base}', REMOTE, f'{sha}:{LOCAL_REF}',
                      mutating=True)
        if pushed.returncode != 0:
            raise LandError(1, f'git push failed: {_shown(_text(pushed.stderr) or _text(pushed.stdout))}. '
                               'Nothing pushed.')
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


def _run(main: Path, *args: str, mutating: bool = False) -> subprocess.CompletedProcess[bytes]:
    """Every git call here: refs/replace ignored, so a replace ref cannot show the check other objects than the push
    sends."""
    return run_git(main, '--no-replace-objects', *args, mutating=mutating)


def _git(main: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    ran = _run(main, *args)
    if ran.returncode != 0:
        raise LandError(1, f'git {args[0]} failed: {_shown(_text(ran.stderr))}. Nothing pushed.')
    return ran


def _shown(text: str) -> str:
    """One printed line: controls, escapes and bidi marks dropped, a line break shown as \\n."""
    return sanitize(text).replace('\n', '\\n')


def _checked_range(main: Path) -> tuple[str, str]:
    """(main's full sha now, origin/main's after a fetch); refused unless origin/main is an ancestor of main. The
    fetch names its refspec: origin/main is fresh whatever the remote's fetch config says."""
    fetched = _run(main, 'fetch', '-q', REMOTE, f'+{LOCAL_REF}:{REMOTE_REF}', mutating=True)
    if fetched.returncode != 0:
        raise LandError(1, f'git fetch origin failed: {_shown(_text(fetched.stderr)) or "no answer"}. Nothing pushed.')
    found = {}
    for ref, name in ((LOCAL_REF, 'main'), (REMOTE_REF, 'origin/main')):
        ran = _run(main, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}')
        if ran.returncode != 0 or not _text(ran.stdout):
            raise LandError(1, f'No {name} here. Nothing pushed.')
        found[name] = _text(ran.stdout)
    sha, base = found['main'], found['origin/main']
    ancestor = _run(main, 'merge-base', '--is-ancestor', base, sha)
    if ancestor.returncode == 1:
        raise LandError(1, NOT_FAST_FORWARD)
    if ancestor.returncode != 0:
        raise LandError(1, f'git merge-base failed: {_shown(_text(ancestor.stderr))}. Nothing pushed.')
    return sha, base


def _key(path: str) -> list[str]:
    return [_folded(part) for part in path.replace('\\', '/').split('/')]


def protected(paths: Iterable[str]) -> list[str]:
    """The paths push-main needs the OK for, in order: PROTECTED_PUSH by land's matcher, PROTECTED_FILES exactly."""
    exact = {'/'.join(_key(item)) for item in PROTECTED_FILES}
    return [path for path in paths if protected_paths([path], PROTECTED_PUSH) or '/'.join(_key(path)) in exact]


def owner_only(path: str) -> bool:
    parts = _key(path)
    return (parts[0] in OWNER_FOLDERS or parts[-1] in OWNER_NAMES or parts[:2] == ['.claude', 'rules']
            or len(parts) == 2 and parts[0] == '.claude' and parts[1].startswith('settings'))


def _covered(main: Path, env: Mapping[str, str], ok: str | None, base: str, sha: str) -> str | None:
    """None when no path from `base` to `sha` is protected (any --protected-ok unread); else the OK id that covers
    them, after the paths are printed, or refused. Plumbing diff-tree, so no diff config hides a path; gitlinks seen
    (--ignore-submodules=none); --no-renames: a move out of a protected folder shows both names."""
    changed = _git(main, 'diff-tree', '-r', '--name-only', '--no-renames', '--ignore-submodules=none', '-z', base, sha)
    paths = [name for name in changed.stdout.decode('utf-8', errors='replace').split('\0') if name]
    touched = protected(paths)
    if not touched:
        return None
    print(NL.join(['PROTECTED PATHS:', *(_shown(path) for path in touched)]))
    owners = [_shown(path) for path in touched if owner_only(path)]
    if owners:
        print(OWNER_ONLY.format(paths=', '.join(owners)))
    wanted = worktree.PUSH_OK_WORD + sha
    if ok is None:
        raise LandError(2, NEEDS_OK.format(text=wanted))
    why = worktree.ok_refusal(main, env, ok, wanted, own_refused=False)
    if why is not None:
        raise LandError(1, NO_OK.format(ok=sanitize(ok), why=why))
    return ok
