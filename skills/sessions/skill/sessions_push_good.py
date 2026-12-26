"""push-main's good step (j741 D2, design docs/2026-12-18-j741-push-flow-gaps-design.md D2; O8): origin/good, which
other machines install, gets the newest canary-proven commit whose proof has soaked SOAK_SECONDS (reflog time of the
proven entry, never commit time). A strict fast-forward of origin/good under a lease, never past the main origin holds,
only for the push role's holder (grants cover main only). `--good-now d<N>`: local good unsoaked on the coordinator's
recorded `push-ok <sha> good-now`. Soak twins of sinterlib/proven.py: the installed skill never imports sinterlib
(tests/test_proven.py pins them)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

import sessions_land_worktree as worktree
import sessions_push_main as push_main
from sessions_base import Refusal
from sessions_land_state import LandError, _text
from sessions_store import sanitize

SOAK_SECONDS = 24 * 3600  # = sinterlib/proven.SOAK_SECONDS (decision d500)
PROVEN_LINES = ('sinter install: proven on the canary', 'cide install: proven on the canary')  # = proven's two lines
GOOD_REF = 'refs/heads/good'
REFLOG_TIME = re.compile(r'@\{([0-9]+)\}\Z')  # %gd under --date=unix: good@{<unix seconds>}
FULL_SHA = re.compile(r'[0-9a-f]{40}')
OK_ID = re.compile(r'd[0-9]+')
GOOD_NOW_TEXT = worktree.PUSH_OK_WORD + '{sha} good-now'  # the coordinator's decided line for an unsoaked share
SHORT = push_main.SHORT

NO_GOOD = 'Good: not shared (--no-good).'
GRANT_ONLY = 'good not shared (grants cover main only).'
CHAT_FIRST_GOOD = f'good not shared: origin has no good yet; the user makes it, or {push_main.CLAUDE_ONCE_SEATED}.'
NOTHING_SOAKED = 'Good: nothing soaked yet{due}; origin/good unchanged.'
ALREADY = 'Good: origin/good is at {sha} already{due}.'
OLDER = 'Good: origin/good {remote} already holds {label} {sha}; unchanged{due}.'
DIVERGED = 'good not shared: {label} {sha} and origin/good {remote} have diverged (neither holds the other).'
NOT_IN_MAIN = 'good not shared: {label} {sha} is not in origin/main {main}.'
NO_LOCAL_GOOD = 'No good here: a clean install on the canary sets it. Nothing pushed.'
GOOD_NOW_REFUSED = '--good-now {ok}: {why}. Nothing pushed.'
GOOD_NOW_UNPROVEN = ('--good-now {ok}: good {sha} is not the canary\'s newest proof (good\'s newest reflog entry is '
                     'not "' + PROVEN_LINES[0] + '" at that hash). Nothing pushed.')
GOOD_NOW_OK = 'OK: {ok} is the coordinator\'s "{text}".'
CHECK_NEEDS = '--check-good needs --good-now d<N> and a full sha. Nothing checked.'
BOTH = '--good-now and --no-good: pick one. Nothing pushed.'


def proofs(main: Path) -> list[tuple[str, int]]:
    """As proven.proofs: good's proven reflog entries (commit, first proof's unix time), newest entry first, each
    commit once at its oldest proof. No reflog or a git error: []."""
    done = push_main._run(main, 'reflog', 'show', '--date=unix', '--format=%H%x00%gd%x00%gs', GOOD_REF, '--')
    if done.returncode != 0:
        return []
    order: list[str] = []
    first: dict[str, int] = {}
    for line in done.stdout.decode('utf-8', errors='replace').splitlines():
        parts = line.split('\0')
        found = REFLOG_TIME.search(parts[1]) if len(parts) == 3 else None
        if found is None or not FULL_SHA.fullmatch(parts[0]) or parts[2] not in PROVEN_LINES:
            continue
        if parts[0] not in first:
            order.append(parts[0])
        first[parts[0]] = min(first.get(parts[0], int(found.group(1))), int(found.group(1)))
    return [(commit, first[commit]) for commit in order]


def local_good(main: Path) -> str | None:
    ran = push_main._run(main, 'rev-parse', '--verify', '-q', f'{GOOD_REF}^{{commit}}')
    found = _text(ran.stdout)
    return found if ran.returncode == 0 and FULL_SHA.fullmatch(found) else None


def _ancestor(main: Path, older: str, newer: str) -> bool | None:
    ran = push_main._run(main, 'merge-base', '--is-ancestor', older, newer)
    return None if ran.returncode not in (0, 1) else ran.returncode == 0


def soaked(main: Path, now: datetime) -> tuple[str, int] | None:
    """As proven.soaked_good, with its proof time: the newest proven commit whose first proof is SOAK_SECONDS old,
    not dated after `now`, still an ancestor of local good."""
    good, moment = local_good(main), now.timestamp()
    for commit, proved in proofs(main):
        if (good is not None and proved <= moment and moment - proved >= SOAK_SECONDS
                and _ancestor(main, commit, good) is True):
            return commit, proved
    return None


def due_tail(main: Path, now: datetime) -> str:
    """As proven.next_due + due_text: '; next due <UTC time>' when a proof on good still soaks, else ''."""
    good, moment = local_good(main), now.timestamp()
    waiting = [proved + SOAK_SECONDS for commit, proved in proofs(main)
               if good is not None and proved + SOAK_SECONDS > moment and _ancestor(main, commit, good) is True]
    return f'; next due {datetime.fromtimestamp(min(waiting), timezone.utc):%Y-%m-%d %H:%M} UTC' if waiting else ''


def good_now_sha(main: Path, env: Mapping[str, str], ok: str) -> str:
    """Local good for `--good-now`, checked before anything is pushed: the coordinator's recorded `push-ok <sha>
    good-now` (the code cannot see that the owner said yes: its --where cites that), and C4 as publish has it: good's
    newest reflog entry is the canary's proof at that hash."""
    good = local_good(main)
    if good is None:
        raise LandError(1, NO_LOCAL_GOOD)
    why = worktree.ok_refusal(main, env, ok, GOOD_NOW_TEXT.format(sha=good), own_refused=False)
    if why is not None:
        raise LandError(1, GOOD_NOW_REFUSED.format(ok=sanitize(ok), why=why))
    newest = push_main._run(main, 'reflog', 'show', '-n', '1', '--format=%H%x00%gs', GOOD_REF, '--')
    entry, _, subject = _text(newest.stdout).partition('\0')
    if newest.returncode != 0 or entry != good or subject not in PROVEN_LINES:
        raise LandError(1, GOOD_NOW_UNPROVEN.format(ok=sanitize(ok), sha=good[:SHORT]))
    return good


def share_good(main: Path, env: Mapping[str, str], now: datetime, main_sha: str, *, dry_run: bool,
               good_now: tuple[str, str] | None, basis: str | None, required: bool) -> int:
    """The good step after main's. `main_sha`: the main origin holds (or will, in a dry run); `good_now`: (sha, OK id)
    from good_now_sha; `basis`: main's push basis (a grant -> skipped). A refusal is a Warning (exit 0: main stands),
    exit 1 only when `required` (--good-only)."""
    import role_fence
    try:
        if basis is not None and role_fence.GRANT_BASIS_ID.fullmatch(basis):
            print(GRANT_ONLY)
            return 0
        if good_now is not None:
            sha, how, label = good_now[0], f'unsoaked ({sanitize(good_now[1])})', 'good'
        else:
            found = soaked(main, now)
            if found is None:
                print(NOTHING_SOAKED.format(due=due_tail(main, now)))
                return 0
            sha, label = found[0], 'soaked good'
            how = f'soaked: proven {datetime.fromtimestamp(found[1], timezone.utc):%Y-%m-%d %H:%M} UTC'
        remote = _remote_good(main)
        if remote == sha:
            print(ALREADY.format(sha=sha[:SHORT], due=due_tail(main, now)))
            return 0
        if remote is not None and _compared(main, sha, remote):
            print(OLDER.format(remote=remote[:SHORT], label=label, sha=sha[:SHORT], due=due_tail(main, now)))
            return 0
        if remote is not None and not _compared(main, remote, sha):
            raise LandError(1, DIVERGED.format(label=label, sha=sha[:SHORT], remote=remote[:SHORT]))
        if not _compared(main, sha, main_sha):
            raise LandError(1, NOT_IN_MAIN.format(label=label, sha=sha[:SHORT], main=main_sha[:SHORT]))
        by_chat = _power(main, env, sha, remote)
        done = f'{sha[:SHORT]} to origin/good ({how})'
        if dry_run:
            print(f'Dry run: would push {done}.')
            return 0
        # Lease = origin/good as listed (empty: must not exist yet): a race refuses. No --no-verify: pre-push scan runs.
        pushed = push_main._run(main, 'push', '-q', *([push_main.NO_FOLLOWED_TAGS] if by_chat else []),
                                f'--force-with-lease={GOOD_REF}:{remote or ""}', push_main.REMOTE,
                                f'{sha}:{GOOD_REF}', mutating=True)
        if pushed.returncode != 0:
            said = push_main._reported(_text(pushed.stderr) or _text(pushed.stdout))
            raise LandError(1, f'good not shared: git push failed: {said}.')
        print(f'Pushed {done}.')
        push_main.say_names(pushed.stderr)
        return 0
    except LandError as error:
        if required:
            print(str(error))
            return 1
        print(f'Warning: {error}')
        return 0
    except Exception as error:  # noqa: BLE001 - main may be out already: never a traceback; class only (D20)
        said = f'good not shared: the good step failed ({type(error).__name__}).'
        print(said if required else f'Warning: {said}')
        return 1 if required else 0


def _remote_good(main: Path) -> str | None:
    """origin's good now (`git ls-remote`, as update.py reads it); None when origin has none."""
    listed = push_main._run(main, 'ls-remote', push_main.REMOTE, GOOD_REF)
    if listed.returncode != 0:
        said = push_main._reported(_text(listed.stderr)) or 'no answer'
        raise LandError(1, f'good not shared: git ls-remote origin failed: {said}.')
    for line in _text(listed.stdout).splitlines():
        sha, _, ref = line.partition('\t')
        if ref == GOOD_REF and FULL_SHA.fullmatch(sha):
            return sha
    return None


def _compared(main: Path, older: str, newer: str) -> bool:
    found = _ancestor(main, older, newer)
    if found is None:
        raise LandError(1, f'good not shared: git cannot compare {older[:SHORT]} and {newer[:SHORT]} '
                           '(fetch origin good, then push-main --good-only).')
    return found


def _power(main: Path, env: Mapping[str, str], sha: str, remote: str | None) -> bool:
    """The push power for the good update (role_fence.fence_rule), or refused; True: a Codex chat's, by its seat. A grant
    never covers it (GRANT_REF is main)."""
    import role_fence
    import sessions_role
    try:
        by_chat = push_main.chat_basis(main, env, sha, GOOD_REF)
    except Refusal as refused:
        raise LandError(1, f'good not shared: {refused}') from refused
    if by_chat is not None:
        if remote is None:  # a new branch is no fast-forward: the hook refuses it too
            raise LandError(1, CHAT_FIRST_GOOD)
        return True
    push = role_fence.Push(push_main.REMOTE, (role_fence.PushUpdate(sha, GOOD_REF, remote or role_fence.ZERO_SHA),),
                           lambda update: True)  # fast-forward proven above
    refusal = sessions_role.power_refusal(main, role_fence.PUSH, env, push=push, basis=[])
    if refusal is not None:
        raise LandError(1, f'good not shared: {refusal}')
    return False


def run_good_only(folder: Path, env: Mapping[str, str], now: datetime, good_now: str | None, dry_run: bool) -> int:
    """`push-main --good-only`: origin/main fetched, never pushed; exit 1 when good is refused."""
    try:
        main = push_main._main(folder)
        chosen = (good_now_sha(main, env, good_now), good_now) if good_now is not None else None
        fetched = push_main._run(main, 'fetch', '-q', push_main.REMOTE,
                                 f'+{push_main.LOCAL_REF}:{push_main.REMOTE_REF}', mutating=True)
        if fetched.returncode != 0:
            raise LandError(1, f'git fetch origin failed: {push_main._reported(_text(fetched.stderr)) or "no answer"}. '
                               'Nothing pushed.')
        origin_main = push_main._ref_sha(main, push_main.REMOTE_REF, 'origin/main')
    except LandError as error:
        print(str(error))
        return error.code
    return share_good(main, env, now, origin_main, dry_run=dry_run, good_now=chosen, basis=None, required=True)


def check_good_now(folder: Path, env: Mapping[str, str], ok: str | None, sha: str) -> int:
    """`push-main --good-now d<N> --check-good <sha>`: publish's check of its OK (run from the Sinter checkout, as its
    role check); one line, exit 0 when d<N> is the coordinator's `push-ok <sha> good-now`, else 1. Pushes nothing."""
    if ok is None or not OK_ID.fullmatch(ok) or not FULL_SHA.fullmatch(sha):
        print(CHECK_NEEDS)
        return 1
    try:
        main = push_main._main(folder)
    except LandError as error:
        print(str(error))
        return error.code
    wanted = GOOD_NOW_TEXT.format(sha=sha)
    why = worktree.ok_refusal(main, env, ok, wanted, own_refused=False)
    print(GOOD_NOW_OK.format(ok=ok, text=wanted) if why is None else f'--good-now {ok}: {why}.')
    return 0 if why is None else 1
