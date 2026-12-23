"""`push-main` (j554, design docs/2026-12-15-j554-push-main-design.md): the coordinator pushes the main tree's `main`
to origin: a fast-forward only, exactly the sha checked onto exactly the base checked, protected paths only on its
recorded `push-ok <sha>`. Then the good step (j741 D2, sessions_push_good): origin/good moves to the canary's newest
proof once it soaked proven.SOAK_SECONDS; other machines install origin/good. `--no-good` shares nothing (a version
caught in soak stays local), `--good-only` skips main. Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import sessions_land_worktree as worktree
from sessions_base import NO_WINDOW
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
    'sessions_push_main.py', 'sessions_push_good.py', 'sessions_pi_land.py', 'sessions_land_worktree.py',
    'sessions_digest.py', 'sessions_coordination.py', 'sessions_role.py', 'role_fence.py', 'sessions_push_rights.py'
)) + ('sinter.py',)
# Owner-only (decision 2026-12-14): marked in the listing; the coordinator asks the owner before logging its OK.
# Shipped rules/ and AGENTS.md: the coordinator approves them (decision 2026-12-18 coordinator-approves-shipped-rules).
OWNER_FOLDERS = ('settings',)
OWNER_NAMES = ('claude.md',)

NOT_FAST_FORWARD = 'REFUSED: not a fast-forward: origin/main holds commits main lacks. Nothing pushed.'
NEEDS_OK = ('REFUSED: protected paths; the coordinator logs sessions.py decided "{text}" --where <file>, then '
            'push-main --protected-ok d<N>.')
NO_OK = '--protected-ok {ok}: {why}. Nothing pushed.'
OWNER_ONLY = "owner-only (the owner's typed yes before the OK): {paths}"
# The full pass (decision 2026-12-15 testing overhaul): the testing record's full run on the exact sha pushed.
NO_FULL_PASS = ('REFUSED: no passed full run on {sha}: run testing.py run --full on main, or push-main '
                "--unproven-tests d<N> on the owner's recorded yes. A run with uncommitted changes proves nothing: "
                'commit or stash them (line endings alone: git add --renormalize . and commit), then run testing.py '
                'run --full again. Nothing pushed.')
NO_PROOF = 'REFUSED: cannot check the full pass on {sha}: {why}. Nothing pushed.'
NO_UNPROVEN_OK = '--unproven-tests {ok}: {why}. Nothing pushed.'
UNPROVEN_TEXT = worktree.PUSH_OK_WORD + '{sha} unproven-tests'  # a push-ok line: only the coordinator logs it
UNPROVEN = "tests: unproven (owner's yes)"
STATUS_TIMEOUT_SECONDS = 60  # status --json reads the record only: seconds
ASK_GRANT = 'Main is at {tip}: ask the coordinator for a grant on it (push-rights --grant). Nothing pushed.'
AFTER_LANDING = 'push-main runs from the main tree after landing.'  # a worktree's grantee lands first (j719 D2)
BASIS = 'Push right: {basis}.'
GRANT_NOT_MARKED = 'Warning: pushed, but grant {id} could not be marked used ({kind}); it expires by itself.'
PASSED_EXITS = (0, 2)  # P5's rule; a passed full line records exit 0 today (the runner's exit is never recorded)


def run_push_main(folder: Path, env: Mapping[str, str], ok: str | None, dry_run: bool,
                  unproven: str | None = None, now: datetime | None = None, no_good: bool = False,
                  good_only: bool = False, good_now: str | None = None, check_good: str | None = None) -> int:
    """`push-main`: prints each step's result and one refusal at most; exit 0 pushed or nothing to push, 1 refused,
    2 protected paths with no OK or not the main tree. The good step follows main's (sessions_push_good): its refusal
    after main is a Warning, exit 0."""
    import sessions_push_good as push_good
    moment = now or datetime.now(timezone.utc)
    if check_good is not None:
        return push_good.check_good_now(folder, env, good_now, check_good)
    if no_good and good_now is not None:
        print(push_good.BOTH)
        return 1
    if good_only:
        return push_good.run_good_only(folder, env, moment, good_now, dry_run)
    try:
        main = _main(folder)
        chosen = (push_good.good_now_sha(main, env, good_now), good_now) if good_now is not None else None
        sha, base = _checked_range(main)  # its fetch writes only refs/remotes/origin/main
        basis = _power(main, env, sha, base)  # the sha checked is the one pushed and the one a grant must name
    except LandError as error:
        print(str(error))
        return error.code

    def good_step() -> int:
        if no_good:
            print(push_good.NO_GOOD)
            return 0
        return push_good.share_good(main, env, moment, sha, dry_run=dry_run, good_now=chosen, basis=basis,
                                    required=False)
    try:
        if sha == base:
            print('Nothing to push.')
            return good_step()
        print(BASIS.format(basis=basis))
        print(NL.join(_shown(line) for line in _text(_git(main, 'log', '--oneline', f'{base}..{sha}').stdout)
                      .split('\n')))
        covered = _covered(main, env, ok, base, sha)
        unproven_ok = _tests_checked(main, env, unproven, sha, base)
        done = (f'{sha[:SHORT]} to origin/main' + (f', covered by {covered}' if covered is not None else '')
                + (f'; {UNPROVEN}' if unproven_ok else '') + '.')
        if dry_run:
            print(f'Dry run: would push {done}')
            return good_step()
        # Exactly the checked sha onto exactly the checked base: the lease refuses a push URL elsewhere or origin moved
        # since the fetch; a commit main gains meanwhile is not pushed; no --no-verify, the pre-push scan runs.
        pushed = _run(main, 'push', '-q', f'--force-with-lease={LOCAL_REF}:{base}', REMOTE, f'{sha}:{LOCAL_REF}',
                      mutating=True)
        if pushed.returncode != 0:
            raise LandError(1, f'git push failed: {_shown(_text(pushed.stderr) or _text(pushed.stdout))}. '
                               'Nothing pushed.')
        print(f'Pushed {done}')
        _mark_grant(main, basis)
    except LandError as error:
        print(str(error))
        return error.code
    return good_step()  # main is out: a good refusal from here is a Warning


def _main(folder: Path) -> Path:
    """land's main tree check (a linked worktree refused, exit 2), its words naming this command."""
    try:
        return main_tree(folder)
    except LandError as error:
        raise LandError(error.code, str(error).replace('Run land from', 'Run push-main from', 1) + ' '
                        + AFTER_LANDING) from None


def _power(main: Path, env: Mapping[str, str], sha: str, base: str) -> str:
    """The push power for this caller pushing `sha` onto origin's main at `base` (role_fence.fence_rule: the
    coordinator seat, a push role's seat, a grant on `sha`; `base` an ancestor, _checked_range proved it), its basis as
    push-main prints it. Call-time import: role code loads only here."""
    import role_fence
    import sessions_role
    basis: list[str] = []
    push = role_fence.Push(REMOTE, (role_fence.PushUpdate(sha, LOCAL_REF, base),), lambda update: True)  # range proven
    refusal = sessions_role.power_refusal(main, role_fence.PUSH, env, push=push, basis=basis)
    if refusal is not None:
        held = role_fence.POWER_REFUSED.split('{member}')[0].format(role=role_fence.role_of(role_fence.PUSH))
        hint = f'\n{ASK_GRANT.format(tip=sha[:SHORT])}' if refusal.startswith(held) else ''  # a grant could help
        raise LandError(1, refusal + hint)
    return basis[-1] if basis else role_fence.unbound_basis(role_fence.role_of(role_fence.PUSH))


def _mark_grant(main: Path, basis: str) -> None:
    """A push on a grant marks it used (j719 D2); a failure is a warning: the push stands."""
    import role_fence
    import sessions_push_rights
    found = role_fence.GRANT_BASIS_ID.fullmatch(basis)
    if found is None:
        return
    try:
        sessions_push_rights.mark_used(main, found.group(1), datetime.now(timezone.utc))
    except Exception as error:  # noqa: BLE001 - pushed already: never turned into a failure
        print(GRANT_NOT_MARKED.format(id=found.group(1), kind=type(error).__name__))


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
    sha, base = _ref_sha(main, LOCAL_REF, 'main'), _ref_sha(main, REMOTE_REF, 'origin/main')
    ancestor = _run(main, 'merge-base', '--is-ancestor', base, sha)
    if ancestor.returncode == 1:
        raise LandError(1, NOT_FAST_FORWARD)
    if ancestor.returncode != 0:
        raise LandError(1, f'git merge-base failed: {_shown(_text(ancestor.stderr))}. Nothing pushed.')
    return sha, base


def _ref_sha(main: Path, ref: str, name: str) -> str:
    ran = _run(main, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}')
    if ran.returncode != 0 or not _text(ran.stdout):
        raise LandError(1, f'No {name} here. Nothing pushed.')
    return _text(ran.stdout)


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


def _tests_checked(main: Path, env: Mapping[str, str], unproven: str | None, sha: str, base: str) -> bool:
    """True: the owner's recorded yes stands in for the full pass (`--unproven-tests d<N>`, the coordinator's
    `push-ok <sha> unproven-tests`, checked as _covered checks its OK). False: no full run on `sha` failed, and
    either every commit in base..sha is covered (_range_covered), or a full run passed on `sha`, or the main run and
    the run since base did, at HEAD on a clean tree (_main_passed). Else refused. The record is asked only without the flag."""
    if unproven is not None:
        why = worktree.ok_refusal(main, env, unproven, UNPROVEN_TEXT.format(sha=sha), own_refused=False)
        if why is not None:
            raise LandError(1, NO_UNPROVEN_OK.format(ok=sanitize(unproven), why=why))
        return True
    if _range_covered(main, env, base, sha):  # test each change once: every commit had its job's passed run
        if _full_failed(main, env, sha):  # ... unless a full run recorded on exactly this sha failed
            raise LandError(1, NO_FULL_PASS.format(sha=sha[:SHORT]))
        return False
    if _full_failed(main, env, sha):
        raise LandError(1, NO_FULL_PASS.format(sha=sha[:SHORT]))
    if not full_passed(_full_runs(main, env, sha).get(sha)) and not _main_passed(main, env, base, sha):
        raise LandError(1, NO_FULL_PASS.format(sha=sha[:SHORT]))
    return False


def _main_passed(main: Path, env: Mapping[str, str], base: str, sha: str) -> bool:
    """True: HEAD is `sha` on a clean tree, and two planned runs show every target already passed on its current
    content: `run --main` (the main tier) and `run --since base` (what the uncovered commits touch, so each changed
    file is read by a target that passed; a path no target reads, or a forced full tier, is not). Any doubt (no
    runner, an older one without --main, empty tier, bad json, a hang) is False: the full pass is asked for.
    A `--since` pass may cover only the test files that run picks."""
    import sessions_land_run

    runner = sessions_land_run.runner_path(env)
    if runner is None:
        return False
    try:
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=main, capture_output=True, text=True,
                              timeout=STATUS_TIMEOUT_SECONDS).stdout.strip()
        dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=main,
                               capture_output=True, text=True, timeout=STATUS_TIMEOUT_SECONDS).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return False
    if head != sha or dirty:  # a pass on uncommitted or newer content proves nothing about `sha`
        return False
    return (_plan_all_reused(main, env, runner, ['--main']) and
            _plan_all_reused(main, env, runner, ['--since', base]))


def _plan_all_reused(main: Path, env: Mapping[str, str], runner: Path, picks: list[str]) -> bool:
    """`testing.py run <picks> --plan --json` exits 0, runs the full tier for nothing, selects at least one target and
    shows every selected target reused (passed on this exact content)."""
    import json

    try:
        ran = subprocess.run([sys.executable, str(runner), 'run', *picks, '--plan', '--json'], cwd=main,
                             env=dict(env), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=STATUS_TIMEOUT_SECONDS, creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
        plan = json.loads(ran.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return False
    if ran.returncode != 0 or not isinstance(plan, dict) or plan.get('full') is True:
        return False
    selected, reused = plan.get('selected'), plan.get('reused')
    if not isinstance(selected, list) or not selected or not isinstance(reused, list):
        return False
    return {item.get('name') for item in reused if isinstance(item, dict)} == set(selected)


def _full_failed(main: Path, env: Mapping[str, str], sha: str) -> bool:
    """True: the record holds a full run on `sha` that did not pass. A record that cannot be read says nothing."""
    try:
        run = _full_runs(main, env, sha).get(sha)
    except LandError:
        return False
    return isinstance(run, dict) and run.get('passed') is False


def _range_covered(main: Path, env: Mapping[str, str], base: str, sha: str) -> bool:
    """`testing.py covered base sha` exits 0: every commit pushed had a passed job run. Any doubt (no runner, an older
    one without the command, a failure, a hang) is not covered: the full pass is asked for as before."""
    import sessions_land_run

    runner = sessions_land_run.runner_path(env)
    if runner is None:
        return False
    try:
        ran = subprocess.run([sys.executable, str(runner), 'covered', base, sha], cwd=main, env=dict(env),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=STATUS_TIMEOUT_SECONDS,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return ran.returncode == 0


def full_passed(run: object) -> bool:
    """A head's full line from status --json's full_by_head is a pass: passed, exit 0 or 2, a full_id (None: content
    changed mid-run), committed_tree true (it tested the sha's committed tree), at least one covered target, not `all
    skipped`. Anything else, a bool count included, is not.
    sinterlib/full_pass.passed holds the same rule (tests/test_full_pass.py pins both)."""
    if not isinstance(run, dict):
        return False
    code, covered = run.get('exit'), run.get('covered')
    return (run.get('passed') is True and type(code) is int and code in PASSED_EXITS
            and isinstance(run.get('full_id'), str) and run.get('committed_tree') is True
            and type(covered) is int and covered > 0 and run.get('reason') != 'all skipped')


def _full_runs(main: Path, env: Mapping[str, str], sha: str) -> Mapping[str, Any]:
    """`testing.py status --json`'s full_by_head (each head's last full line), run in the main tree; refused when the
    runner is missing, fails, hangs or prints no such object: the check could not prove the pass. Call-time import:
    the runner lookup (never the repo's copy) loads only here."""
    import sessions_land_run

    def refused(why: str) -> LandError:
        return LandError(1, NO_PROOF.format(sha=sha[:SHORT], why=why))
    runner = sessions_land_run.runner_path(env)
    if runner is None:
        tried = ', '.join(map(str, sessions_land_run.runner_candidates(env)))
        raise refused(f'testing.py not found (tried {_shown(tried)})')
    command = 'testing.py status --json'
    try:
        ran = subprocess.run([sys.executable, str(runner), 'status', '--json'], cwd=main, env=dict(env),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=STATUS_TIMEOUT_SECONDS,
                             creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except subprocess.TimeoutExpired:
        raise refused(f'{command} did not answer in {STATUS_TIMEOUT_SECONDS} s') from None
    except OSError as error:
        raise refused(f'{command} could not start: {_shown(str(error))}') from None
    if ran.returncode != 0:
        said = [line for line in _text(ran.stderr).splitlines() if line.strip()]
        raise refused(f'{command} exited {ran.returncode}' + (f': {_shown(said[-1])}' if said else ''))
    try:
        status = json.loads(ran.stdout.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):  # RecursionError: nesting too deep to parse
        status = None
    if not isinstance(status, dict):
        raise refused(f'{command} printed no JSON object')
    runs = status.get('full_by_head')
    if not isinstance(runs, dict):
        raise refused(f'{command} holds no full_by_head (an older testing.py: install Sinter again)')
    return runs
