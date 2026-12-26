"""pi diff, verdict, land, clean (spec D6, j240). diff: an ended run's commit fetched into the project, diffed there
(git never runs in the clone but as the fetch's upload-pack). verdict: the dispatcher's word on an ended run, a ledger
line pinning the tip it judged. land: an accepted run's branch merged into its project under the landing lock, the land
power checked at entry and before the merge; every refusal before any merge, a conflict aborted: main never left
changed. clean: a run's clone, branch, diff refs, transcript, tests folder; the record stays. Worker-chosen text
(paths, diffs) = data: sanitised, after OUTSIDE. Part of sessions.py, one module per area."""

from __future__ import annotations

import contextlib
import glob
import os
import re
import stat
import tempfile
from collections.abc import Collection, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sessions_ag_rows import OUTSIDE
from sessions_base import TEXT_MAX, Refusal
from sessions_directory import _mine, _session_caller, _terminal_only
from sessions_files import load_session_files
from sessions_land_hooks import tree_folders
from sessions_land_ignored import FAST_FORWARD, nothing_in_the_way
from sessions_land_run import land_power
from sessions_land_state import LandError, common_dir, land_lock, run_git
from sessions_pi_state import (ENDED_STATES, RUN, RUNS_FOLDER, RunView, append_ledger, commit_identity, read_ledger,
                               read_run, reconcile, runs, start_lock, write_record)
from sessions_pi_private import clean_private
from sessions_store import sanitize

VERDICTS = ('accepted', 'rejected')
# pi land RUN and land --branch alike, each with tree_folders added; a folder (/) from the top, `*` one part; a file
# name anywhere. Each needs the owner's yes; autonomous project: the coordinator's recorded OK where its decision allows
# (Sinter: guard-tightening code paths only). From .mcp.json on: files that name programs Claude Code, an editor, git or
# a hook in main's .git/hooks (pre-commit, lefthook) starts.
PROTECTED_BRANCH = ('.claude/', 'CLAUDE.md', 'hooks/', 'settings/', 'rules/', 'mods/*/hooks/', '.agents/', '.gemini/',
                    '.pi/', 'AGENTS.md', 'AGENTS.override.md', 'CLAUDE.local.md', '.codex/', '.mcp.json',
                    '.vscode/', '.husky/', '.githooks/', 'GEMINI.md', '.pre-commit-config.yaml', 'prek.toml',
                    '.overcommit.yml', 'captainhook.json', '.huskyrc', '.huskyrc.json', '.huskyrc.js', '.simple-git-hooks.json',
                    '.simple-git-hooks.js', '.simple-git-hooks.cjs', '.lefthook/', '.lefthook-local/',
                    *(f'{dot}lefthook{local}.{kind}' for dot in ('', '.') for local in ('', '-local')
                      for kind in ('yml', 'yaml', 'json', 'jsonc', 'toml')))
GIT_PREFIX = '.git'  # any path part starting so: .gitattributes, .gitignore, .gitmodules, .github/
SHORT_NAME = re.compile('~[0-9]')  # a Windows 8.3 alias part (CLAUDE~1, PIC454~1): protected, its long name unknown
TEST_MAP = '.claude/tests.json'  # the project's test map (testing skill)
BRANCH = re.compile(r'pi/' + RUN.pattern)
SESSION = re.compile(r'sinter-' + RUN.pattern)
LAND_COMMAND = 'pi land'  # the landing lock's holder text
NO_AUTOSTASH = ('-c', 'merge.autoStash=false')  # a user's autoStash would stash, reset and re-apply main's tree
MERGE_IDENTITY = ('-c', 'user.name=Sinter pi land', '-c', 'user.email=pi-land@sinter.invalid')  # only a repo with none
IN_PROGRESS = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply')  # in the git dir
DIRTY_SHOWN = 5  # main's changed paths named in DIRTY
FETCH = ('fetch', '--quiet', '--no-tags', '--no-recurse-submodules')
HEX_COMMIT = re.compile('[0-9a-f]{40}([0-9a-f]{24})?')  # a full sha-1 or sha-256: never an option or a rev expression
DIFF_REF = 'refs/pi/{run}'  # pi diff's copy of the run's commit in the project
# The project's own config: no diff driver runs, no submodule is left out
DIFF_FLAGS = ('--no-ext-diff', '--no-textconv', '--no-color', '--ignore-submodules=none')
NEWLINE = chr(10)
REFUSED = 1
USAGE = 129  # git's exit on a usage error: an option this git lacks

NO_SUCH_RUN = 'No Pi run {run} on this machine (pi status lists them).'
NOT_DISPATCHER = '{run} was started by another session: only its dispatcher gives its verdict and lands it.'
STILL_RUNNING = '{run} is still running: pi status {run} shows it; wait for its end, or pi stop {run}.'
ACCEPT_NEEDS_DONE = '{run} ended {state}: only a done run can be accepted (rejected is recorded on any ended run).'
VERDICT_SAVED = 'Verdict on {run}: {verdict} ({model}, {tier}){pinned}; pi models shows the track record.'
CLONE_GONE = "{run}'s clone {clone} is gone or is not under {work}: nothing to {what}."
REPO_GONE = "{run}'s project {repo} is not a folder: nothing to {what}."
DIFF_HEAD = ("Pi run {run}: {ref} = {commit} ({pinned}), no checkout. git diff {base} {commit} in {repo}, the worker's "
             'code ' + OUTSIDE + ':')
PIN_GONE = '{run}: {commit} ({pinned}) is not on {branch} in its clone any more: nothing to show.'
NO_VERDICT = 'NO_VERDICT {run}: no verdict yet. Review it, then pi verdict {run} accepted.'
REJECTED = 'REJECTED {run}: its latest verdict is rejected: nothing to land.'
DIRTY = 'DIRTY {repo}: {why}. Commit or stash it, then land again.'
BRANCH_MOVED = ('BRANCH_MOVED {branch} is at {tip}, not at {reviewed}, the commit the verdict judged: review it again '
                'and give a new verdict.')
PROTECTED_TOUCHED = ('PROTECTED_TOUCHED {branch} changes protected paths: review each, then pi land {run} '
                     '--protected-ok (paths ' + OUTSIDE + '):')
LFS_PATHS = ('LFS_PATHS {branch} changes paths Git LFS stores, which the clone holds as pointers: land them by hand '
             '(paths ' + OUTSIDE + '):')
LAND_CONFLICT = ('LAND_CONFLICT {branch} does not merge cleanly into {target}: not merged, {target} unchanged. '
                 'Merge by hand, or take the work back to a Claude agent (paths ' + OUTSIDE + '):')
LAND_FAILED = 'LAND_FAILED {branch} into {target}: {detail}; {target} unchanged.'
OLD_GIT = 'git 2.38 or newer needed to land a run that needs a merge commit'  # merge-tree --write-tree: LAND_FAILED
UNCHECKED_MERGE = ('UNCHECKED_MERGE {target} now holds merge commit {after}, whose tree is not the one checked: stop '
                   'for the user; git reset --keep {before} undoes it; do not run pi land again (it would record it '
                   'landed).')
LEFT_CHANGED = 'Main tree {repo} left changed by a failed merge of {branch}: stop for the user. git status:'
LANDED = 'LANDED {run}: {branch} merged into {target} ({how}) at {commit}.'
HOOK_REFUSED = ("HOOK_REFUSED {branch}: the project's commit-msg hook or privacy scan refused commit {commit} "
                '({detail}); {target} unchanged. Its message comes from the job title: fix it or the work, run again.')
UNLANDED = ('UNLANDED {runs}: accepted and not landed. pi land first; only the user\'s terminal drops accepted work '
            '(pi clean {run} --force).')
UNJUDGED = ('UNJUDGED {runs}: ended, no verdict yet. Its dispatcher reviews it (pi verdict) or cleans it; only the '
            "user's terminal drops it otherwise (pi clean {run} --force).")
IDENTITY = 'IDENTITY {run}: commit {sha} is by {who}, not the run identity {expected}. Rejected.'
CLEANED = 'Cleaned {run}: {removed}.'
BRANCH_KEPT = 'kept branch {branch} in {repo}: {detail}'
CLONE_KEPT = 'kept {clone}: not under {work}, so not a Pi clone'


# -- shared ---------------------------------------------------------------------------------------------------------

def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec='seconds')


def _one_line(value: object) -> str:
    return ' '.join(sanitize(str(value)).split())[:TEXT_MAX]


def _out(ran: Any) -> str:
    return bytes(ran.stdout or b'').decode('utf-8', errors='replace').strip()


def _err(ran: Any) -> str:
    return _one_line(bytes(ran.stderr or ran.stdout or b'').decode('utf-8', errors='replace'))


def _inside(path: Path, folder: Path) -> bool:
    """`path` strictly below `folder`, by absolute path (links not resolved: a link is judged where it sits)."""
    inner, outer = (os.path.normcase(os.path.abspath(item)) for item in (path, folder))
    return inner.startswith(outer.rstrip(os.sep) + os.sep)


def _cost(record: Mapping[str, Any]) -> float:
    value = record.get('costUsd')
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def caller_ids(root: Path, env: Mapping[str, str]) -> frozenset[str]:
    """The calling session's ids: its own and those its session file carried over (/clear). Refusal outside a session:
    verdict and land are the dispatcher's."""
    caller = _session_caller(root, env, writes=False)
    mine, _ = _mine(caller, load_session_files(caller.root))
    ids = {caller.session_id, *((mine.session_id, *mine.former_ids) if mine is not None else ())}
    return frozenset(ids - {''})


def stopper_ids(root: Path, env: Mapping[str, str], force: bool = False) -> frozenset[str] | None:
    """Who stops (`pi stop`, `pi local stop`): None = the user's terminal (`_terminal_only` passed; a forced kill
    needs it), else the calling session's ids (caller_ids): a session stops only what it dispatched."""
    if force or 'CLAUDE_CODE_SESSION_ID' not in env:
        _terminal_only(env)
        return None
    return caller_ids(root, env)


def _dispatched(state: Path, caller: Collection[str], run: str) -> RunView:
    view = read_run(state, run)
    if view is None:
        raise Refusal(NO_SUCH_RUN.format(run=run))
    if view.record.get('dispatcher') not in caller:
        raise Refusal(NOT_DISPATCHER.format(run=run))
    return view


def _settled(state: Path, view: RunView, now: datetime) -> RunView:
    """The run once ended: a runner gone without saying how it ended is reconciled first. Refusal while it runs."""
    if not view.live and view.record.get('state') not in ENDED_STATES:
        with contextlib.suppress(Refusal):  # the start lock busy: judged as it stands
            reconcile(state, now)
        view = read_run(state, view.run) or view
    if view.live or view.record.get('state') not in ENDED_STATES:
        raise Refusal(STILL_RUNNING.format(run=view.run))
    return view


def _sharing(state: Path, view: RunView) -> list[RunView]:
    """The run and every run on its clone (a resume shares its clone, branch and Pi session)."""
    clone = view.record.get('clone')
    if not isinstance(clone, str):
        return [view]
    return [other for other in runs(state) if other.run == view.run or other.record.get('clone') == clone]


def _verdicts(state: Path) -> dict[str, dict[str, Any]]:
    """Each run's latest verdict line: a later verdict replaces an earlier one (as the track record counts)."""
    latest: dict[str, dict[str, Any]] = {}
    for line in read_ledger(state):
        if line.get('kind') == 'verdict' and isinstance(line.get('run'), str) and line.get('verdict') in VERDICTS:
            latest[line['run']] = line
    return latest


def _where(state: Path, run: str, record: Mapping[str, Any]) -> tuple[Path, str] | None:
    """The run's clone and branch as pi run made them: a folder under {pi_state}/work, a pi/<run> name. None else."""
    clone, branch = record.get('clone'), record.get('branch')
    if not isinstance(clone, str) or not isinstance(branch, str) or not BRANCH.fullmatch(branch):
        return None
    path = Path(clone)
    return (path, branch) if path.is_absolute() and _inside(path, state / 'work') and path.is_dir() else None


def _tip(folder: Path, ref: str) -> str | None:
    ran = run_git(folder, 'rev-parse', '--verify', '--quiet', ref + '^{commit}')
    tip = _out(ran)
    return tip if ran.returncode == 0 and tip else None


def _places(state: Path, run: str, record: Mapping[str, Any], what: str) -> tuple[Path, tuple[Path, str]]:
    """(the project, (the clone, the branch)) of a run; Refusal when either is gone."""
    where = _where(state, run, record)
    if where is None:
        raise Refusal(CLONE_GONE.format(run=run, clone=record.get('clone'), work=state / 'work', what=what))
    main = Path(str(record.get('repo') or ''))
    if not main.is_absolute() or not main.is_dir():
        raise Refusal(REPO_GONE.format(run=run, repo=main, what=what))
    return main, where


# -- pi diff --------------------------------------------------------------------------------------------------------


def run_diff(state: Path, run: str, now: datetime) -> int:
    """`pi diff RUN` (N7): the commit a review judges (the latest verdict's pin, else the run's own commit, else its
    branch tip) fetched from the clone into the project as refs/pi/<run>, no checkout; then `git diff --stat` and the
    diff base..commit in the project, no external diff or textconv. Git runs in the clone only as the fetch's
    upload-pack: the clone's config is the worker's to write, and diff, log or status there would run its commands."""
    view = read_run(state, run)
    if view is None:
        raise Refusal(NO_SUCH_RUN.format(run=run))
    view = _settled(state, view, now)
    main, (clone, branch) = _places(state, run, view.record, 'show')
    try:
        return _diff(state, run, view.record, main, clone, branch)
    except LandError as error:
        print(error)
        return error.code


def _diff(state: Path, run: str, record: Mapping[str, Any], main: Path, clone: Path, branch: str) -> int:
    ref = DIFF_REF.format(run=run)
    fetched = run_git(main, *FETCH, '--no-write-fetch-head', str(clone), f'+refs/heads/{branch}:{ref}')
    tip = _tip(main, ref) if fetched.returncode == 0 else None
    if tip is None:
        raise LandError(2, f'git fetch of {branch} from {clone} failed: {_err(fetched) or "no commit fetched"}')
    commit, pinned = _pinned(state, run, record, tip)
    if _tip(main, commit) != commit:  # not fetched: the branch no longer holds it
        print(PIN_GONE.format(run=run, commit=commit, pinned=pinned, branch=branch))
        return REFUSED
    if commit != tip and run_git(main, 'update-ref', ref, commit).returncode != 0:
        raise LandError(2, f'git update-ref {ref} in {main} failed')
    base = _diff_base(main, record, commit)
    shown = [run_git(main, 'diff', *DIFF_FLAGS, *extra, base, commit, '--') for extra in (('--stat',), ())]
    for ran in shown:
        if ran.returncode != 0:
            raise LandError(2, f'git diff {base} {commit} in {main} failed: {_err(ran)}')
    print(DIFF_HEAD.format(run=run, ref=ref, commit=commit, pinned=pinned, base=base, repo=main))
    text = NEWLINE.join(bytes(ran.stdout or b'').decode('utf-8', errors='replace').rstrip(NEWLINE) for ran in shown)
    for line in sanitize(text).split(NEWLINE):
        print('> ' + line)
    return 0


def _pinned(state: Path, run: str, record: Mapping[str, Any], tip: str) -> tuple[str, str]:
    """(the commit to show, where it comes from). A value that is no full hex id is passed over: never git's."""
    verdict = _verdicts(state).get(run) or {}
    for value, pinned in ((verdict.get('commit'), 'the verdict pin'), (record.get('commit'), "the run's commit")):
        if isinstance(value, str) and HEX_COMMIT.fullmatch(value):
            return value, pinned
    return tip, 'the branch tip'


def _diff_base(main: Path, record: Mapping[str, Any], commit: str) -> str:
    """The run's base (the project's HEAD it was cloned at), else the merge base with the project's HEAD."""
    base = record.get('base')
    if isinstance(base, str) and HEX_COMMIT.fullmatch(base) and _tip(main, base) == base:
        return base
    found = run_git(main, 'merge-base', 'HEAD', commit)
    if found.returncode != 0 or not _out(found):
        raise LandError(2, f'{commit} has no history in common with {main}: nothing to diff against')
    return _out(found)


# -- pi verdict -----------------------------------------------------------------------------------------------------


def run_verdict(state: Path, caller: Collection[str], run: str, verdict: str, note: str | None, now: datetime) -> int:
    """`pi verdict RUN accepted|rejected` (spec D6): the dispatcher only (`caller` = its session ids, caller_ids), on
    an ended run; accepted on a done run only. A ledger line {kind verdict, run, model (the list entry's name), tier,
    verdict, costUsd, rounds} plus the commit judged (`commit`: land refuses a branch moved since): the run's own
    commit (the runner's), never a later resume's on the shared branch; the branch tip only for a run that made none."""
    view = _settled(state, _dispatched(state, caller, run), now)
    record = view.record
    if verdict not in VERDICTS:
        raise Refusal(f'A verdict is one of {", ".join(VERDICTS)}, not {_one_line(verdict)}.')
    if verdict == 'accepted' and record.get('state') != 'done':
        raise Refusal(ACCEPT_NEEDS_DONE.format(run=run, state=record.get('state')))
    commit = record.get('commit') if isinstance(record.get('commit'), str) and record.get('commit') else None
    where = _where(state, run, record)
    if commit is None and where is not None:
        try:
            commit = _tip(where[0], 'refs/heads/' + where[1])
        except LandError:
            commit = None
    rounds = record.get('rounds')
    line: dict[str, Any] = {'kind': 'verdict', 'run': run, 'job': record.get('job'), 'model': record.get('model'),
                            'provider': record.get('provider'), 'tier': record.get('tier'), 'verdict': verdict,
                            'costUsd': _cost(record), 'rounds': rounds if isinstance(rounds, int) else 0,
                            'commit': commit, 'at': _stamp(now)}
    if note:
        line['note'] = _one_line(note)
    append_ledger(state, line)
    print(VERDICT_SAVED.format(run=run, verdict=verdict, model=record.get('model'), tier=record.get('tier'),
                               pinned=f' at {commit}' if commit else ''))
    return 0


# -- pi land --------------------------------------------------------------------------------------------------------


def _folded(part: str) -> str:
    """A path part as a Windows checkout writes it: case folded, trailing dots and spaces dropped."""
    return part.rstrip(' .').casefold()


def protected_paths(paths: Iterable[str], protected: Collection[str] = PROTECTED_BRANCH) -> list[str]:
    """The paths land refuses without --protected-ok (spec D6), in order: under a `protected` folder (`/` at the end)
    from the top, `*` matching any one part; a one-part dot folder (.claude/, .pi/) at any depth, as the fence (B2-M2);
    a path that IS such a folder (a symlink entry, mode 120000, is one path named so: N-M4); a `protected` file name
    anywhere; any part starting .git; any 8.3 alias part (`~` + digit: CLAUDE~1 is .claude on a volume with short
    names, B2-I1); the test map. Both landings pass PROTECTED_BRANCH (ruling j380-7)."""
    folders = [tuple(_folded(part) for part in item.rstrip('/').split('/')) for item in protected if item.endswith('/')]
    anywhere = {'.claude'} | {folder[0] for folder in folders if len(folder) == 1 and folder[0].startswith('.')}
    names = {_folded(item) for item in protected if not item.endswith('/')}
    found = []
    for path in paths:
        parts = [_folded(part) for part in path.replace('\\', '/').split('/')]
        if (any(len(parts) >= len(folder) and all(want in ('*', part) for want, part in zip(folder, parts))
                for folder in folders) or not anywhere.isdisjoint(parts) or parts[-1] in names
                or any(part.startswith(GIT_PREFIX) or SHORT_NAME.search(part) for part in parts)
                or '/'.join(parts) == '/'.join(_folded(part) for part in TEST_MAP.split('/'))):
            found.append(path)
    return found


def _main_state(main: Path) -> tuple[str | None, str]:
    """(why main cannot take a merge, or None; its branch): a branch checked out, nothing of IN_PROGRESS, no
    uncommitted change to tracked files."""
    branch = run_git(main, 'symbolic-ref', '-q', '--short', 'HEAD')
    target = _out(branch)
    if branch.returncode != 0 or not target:
        return 'no branch is checked out', ''
    git_dir = run_git(main, 'rev-parse', '--absolute-git-dir')
    if git_dir.returncode != 0 or not _out(git_dir):
        raise LandError(2, f'git rev-parse failed in {main}: {_err(git_dir)}')
    for name in IN_PROGRESS:
        if (Path(_out(git_dir)) / name).exists():
            return f'{name} is there: an operation is under way', target
    changed = _status(main)
    if changed:
        return _uncommitted(changed), target
    return None, target


def _uncommitted(changed: list[str]) -> str:
    more = f' and {len(changed) - DIRTY_SHOWN} more' if len(changed) > DIRTY_SHOWN else ''
    return 'uncommitted changes: ' + ', '.join(changed[:DIRTY_SHOWN]) + more


def _status(main: Path) -> list[str]:
    """Main's uncommitted changes to tracked files, as git status lists them; none when git diff sees no content
    change: status also lists a path whose stat differs but whose content after git's filters (eol) equals HEAD."""
    ran = run_git(main, '--no-optional-locks', 'status', '--porcelain=v1', '--untracked-files=no')
    if ran.returncode != 0:
        raise LandError(2, f'git status failed in {main}: {_err(ran)}')
    changed = [_one_line(line) for line in _out(ran).splitlines() if line.strip()]
    if changed and _tip(main, 'HEAD') is not None and not _content_changed(main):
        return []
    return changed


def _status_paths(main: Path) -> set[bytes]:
    """Every tracked path git status lists, raw (a rename or copy as both its paths). Past _main_state these are the
    stat-only ones."""
    ran = run_git(main, '--no-optional-locks', 'status', '--porcelain=v1', '-z', '--untracked-files=no')
    if ran.returncode != 0:
        raise LandError(2, f'git status failed in {main}: {_err(ran)}')
    found: set[bytes] = set()
    entries = iter(bytes(ran.stdout).split(b'\0'))
    for entry in entries:
        if len(entry) < 4:
            continue
        found.add(entry[3:])
        if b'R' in entry[:2] or b'C' in entry[:2]:  # -z: the source path follows as its own entry
            found.add(next(entries, b''))
    found.discard(b'')
    return found


def _content_changed(main: Path) -> bool:
    """Working copy or index differs from HEAD in content: git diff, both views (a staged change the working copy
    undoes shows only in --cached). A staged submodule counts even when ignored, as in git status."""
    for view in (('HEAD',), ('--cached', '--ignore-submodules=none', 'HEAD')):
        ran = run_git(main, '--no-optional-locks', 'diff', '--quiet', '--no-ext-diff', '--no-textconv', *view, '--')
        if ran.returncode not in (0, 1):
            raise LandError(2, f'git diff failed in {main}: {_err(ran)}')
        if ran.returncode == 1:
            return True
    return False


def _changed(main: Path, base: str, tip: str) -> list[bytes]:
    """The paths the branch changes since the merge base, raw; a rename as its two, a submodule even when ignored."""
    ran = run_git(main, 'diff', '--name-only', '-z', '--no-renames', '--ignore-submodules=none', base, tip, '--')
    if ran.returncode != 0:
        raise LandError(2, f'git diff failed in {main}: {_err(ran)}')
    return [path for path in bytes(ran.stdout).split(b'\0') if path]


def _landing(main: Path, branch: str, target: str, before: str, tip: str) -> tuple[str | None, list[bytes]]:
    """(merged tree, None for a fast-forward; the paths landing `tip` changes in main, raw). A fast-forward lands
    before..tip; a merge commit the tree git merge-tree --write-tree gives, which follows main's renames (main moved
    x/foo.py to hooks/foo.py: the branch's edit of x/foo.py lands in hooks/foo.py). Nothing merged: a conflict ->
    LAND_CONFLICT; a git without --write-tree (before 2.38) -> LAND_FAILED, never a merge unchecked."""
    if run_git(main, 'merge-base', '--is-ancestor', before, tip).returncode == 0:
        return None, _changed(main, before, tip)
    ran = run_git(main, 'merge-tree', '--write-tree', '-z', '--name-only', '--no-messages', before, tip)
    fields = [field for field in bytes(ran.stdout or b'').split(b'\0') if field]  # the tree, then conflicted paths
    if ran.returncode == 1:
        raise LandError(REFUSED, NEWLINE.join([LAND_CONFLICT.format(branch=branch, target=target),
                                               *('  ' + sanitize(_name(path)) for path in fields[1:])]))
    if ran.returncode == USAGE:
        raise LandError(REFUSED, LAND_FAILED.format(branch=branch, target=target, detail=OLD_GIT))
    tree = _name(fields[0]) if ran.returncode == 0 and fields else ''
    if not HEX_COMMIT.fullmatch(tree):
        raise LandError(2, f'git merge-tree failed in {main}: {_err(ran) or "no tree"}')
    return tree, _changed(main, before, tree)


def _paths_refused(main: Path, branch: str, run: str, tip: str, paths: list[bytes], protected_ok: bool) -> int | None:
    """REFUSED, printed, when one of `paths` is stat-only changed in main (DIRTY), protected without --protected-ok
    (PROTECTED_TOUCHED) or stored by LFS (LFS_PATHS); else None. Each path judged alone: a second call with only
    the paths the first did not see refuses as one call with both would."""
    if not paths:
        return None
    stat_only = sorted(set(paths) & _status_paths(main))
    if stat_only:  # git's failed merge can rewrite such a file through its filters: refuse before trying
        print(DIRTY.format(repo=main, why=_uncommitted([_name(path) for path in stat_only])))
        return REFUSED
    touched = protected_paths(map(_name, paths), (*PROTECTED_BRANCH, *tree_folders(main)))  # as land --branch
    if touched and not protected_ok:
        return _listed(PROTECTED_TOUCHED.format(branch=branch, run=run), touched)
    lfs = _lfs_paths(main, tip, paths)
    return _listed(LFS_PATHS.format(branch=branch), map(_name, lfs)) if lfs else None


def _name(path: bytes) -> str:
    return path.decode('utf-8', errors='replace')


def _lfs_paths(main: Path, tip: str, paths: list[bytes]) -> list[bytes]:
    """The paths with the filter=lfs attribute, by main's attributes and by the branch tip's (`--source`, git 2.40+;
    an older git: main's only, and a changed .gitattributes is protected anyway)."""
    if not paths:
        return []
    data = b''.join(path + b'\0' for path in paths)
    found: set[bytes] = set()
    for source in ((), ('--source', tip)):
        ran = run_git(main, 'check-attr', '--stdin', '-z', *source, 'filter', data=data)
        if ran.returncode != 0:
            if source:
                continue
            raise LandError(2, f'git check-attr failed in {main}: {_err(ran)}')
        fields = bytes(ran.stdout).split(b'\0')
        found.update(fields[index] for index in range(0, len(fields) - 2, 3) if fields[index + 2] == b'lfs')
    return [path for path in paths if path in found]


def _listed(heading: str, paths: Iterable[str]) -> int:
    print('\n'.join([heading, *('  ' + sanitize(path) for path in paths)]))
    return REFUSED


def _identity(main: Path) -> tuple[str, ...]:
    """MERGE_IDENTITY when git has no committer or author identity for this repo (a merge commit needs one)."""
    for name in ('GIT_COMMITTER_IDENT', 'GIT_AUTHOR_IDENT'):
        if run_git(main, 'var', name).returncode != 0:
            return MERGE_IDENTITY
    return ()


def run_land(state: Path, caller: Collection[str], run: str, protected_ok: bool, now: datetime) -> int:
    """`pi land RUN` (spec D6, plan I6), in order: the dispatcher; no run on its clone running; its latest verdict
    accepted (else NO_VERDICT, REJECTED); the landing lock on the project (held: exit 75); main on a branch and clean
    (DIRTY); the branch fetched from the clone, at the commit the verdict judged (BRANCH_MOVED); protected paths
    (PROTECTED_TOUCHED unless `protected_ok`); LFS paths (LFS_PATHS): on the branch's side, then on what landing
    changes in main (a merge commit's tree from git merge-tree: its conflicts LAND_CONFLICT); then the merge:
    fast-forward when main's HEAD is an ancestor, else a merge commit whose tree must be the one checked; a conflict
    the merge still meets is aborted (LAND_CONFLICT). The record gets `landed`."""
    view = _settled(state, _dispatched(state, caller, run), now)
    for other in _sharing(state, view):
        if other.live:
            raise Refusal(STILL_RUNNING.format(run=other.run))
    verdict = _verdicts(state).get(run)
    if verdict is None:
        print(NO_VERDICT.format(run=run))
        return REFUSED
    if verdict.get('verdict') != 'accepted':
        print(REJECTED.format(run=run))
        return REFUSED
    main, where = _places(state, run, view.record, 'land into')
    try:
        land_power(main, os.environ)  # spec D7: at entry, before the lock; again before the merge
        with land_lock(common_dir(main), LAND_COMMAND, now):
            return _land(state, run, view.record, main, where, verdict, protected_ok, now)
    except LandError as error:
        print(error)
        return error.code


def _land(state: Path, run: str, record: Mapping[str, Any], main: Path, where: tuple[Path, str],
          verdict: Mapping[str, Any], protected_ok: bool, now: datetime) -> int:
    """run_land's steps under the landing lock."""
    clone, branch = where
    why, target = _main_state(main)
    if why is not None:
        print(DIRTY.format(repo=main, why=why))
        return REFUSED
    before = _tip(main, 'HEAD')
    if before is None:  # an unborn branch: nothing to merge into
        print(LAND_FAILED.format(branch=branch, target=target, detail=f'{target} has no commit yet'))
        return REFUSED
    fetched = run_git(main, *FETCH, str(clone), 'refs/heads/' + branch)
    tip = _tip(main, 'FETCH_HEAD') if fetched.returncode == 0 else None
    if tip is None:
        raise LandError(2, f'git fetch of {branch} from {clone} failed: {_err(fetched) or "no commit fetched"}')
    if tip != verdict.get('commit'):
        print(BRANCH_MOVED.format(branch=branch, tip=tip, reviewed=verdict.get('commit') or 'none'))
        return REFUSED
    found = run_git(main, 'merge-base', before, tip)
    if found.returncode != 0 or not _out(found):
        print(LAND_FAILED.format(branch=branch, target=target, detail='no history in common'))
        return REFUSED
    paths = _changed(main, _out(found), tip)  # the branch's side: cheap, before git merge-tree
    stopped = _paths_refused(main, branch, run, tip, paths, protected_ok)
    if stopped is not None:
        return stopped
    if run_git(main, 'merge-base', '--is-ancestor', tip, before).returncode == 0:
        return _landed(state, run, record, branch, target, 'already in', before, tip, now)
    tree, landed = _landing(main, branch, target, before, tip)  # what lands: main's renames carry the branch's edits
    stopped = _paths_refused(main, branch, run, tip, sorted(set(landed) - set(paths)), protected_ok)
    if stopped is not None:
        return stopped
    stranger = _identity_refusal(main, before, tip, commit_identity(record))
    if stranger is not None:
        print(IDENTITY.format(run=run, sha=stranger[0], who=stranger[1], expected=_who(*commit_identity(record))))
        return REFUSED
    refused = _hook_refusal(main, before, tip)
    if refused is None:  # D8(3): privacy mode scans each incoming commit; lazy: mode-off never loads privacy modules
        from privacy_landing import incoming_refusal
        refused = incoming_refusal(main, before, tip)
    if refused is not None:
        print(HOOK_REFUSED.format(branch=branch, commit=refused[0], detail=refused[1], target=target))
        return REFUSED
    nothing_in_the_way(main, tree or tip, f'LAND_FAILED {branch} into {target}: merge')
    land_power(main, os.environ)  # a seat moved since entry: refused (LandError 1), nothing merged
    settings = (*NO_AUTOSTASH, '-c', f'branch.{target}.mergeOptions=')  # its -s, --no-commit, --squash: unchecked
    if tree is None:
        how, merged = 'fast-forward', run_git(main, *settings, *FAST_FORWARD, '--quiet', tip, mutating=True)
    else:  # -s ort: merge-tree's strategy, never pull.twohead's
        message = f'Merge {branch} (pi land)'
        how, merged = 'merge commit', run_git(main, *_identity(main), *settings, 'merge', '-s', 'ort', '--no-ff',
                                              '--no-edit', '--quiet', '-m', message, tip, mutating=True)
    if merged.returncode != 0:
        return _failed(main, branch, target, before, merged)
    after = _tip(main, 'HEAD')
    parents = _out(run_git(main, 'rev-list', '--parents', '-n', '1', 'HEAD')).split()[1:]
    if after is None or (after != tip if tree is None else parents != [before, tip]):
        raise LandError(2, f'Main moved during the merge of {branch} (HEAD {after}): stop for the user.')
    if tree is not None and _out(run_git(main, 'rev-parse', '--verify', '--quiet', 'HEAD^{tree}')) != tree:
        raise LandError(2, UNCHECKED_MERGE.format(target=target, after=after, before=before))
    return _landed(state, run, record, branch, target, how, after, tip, now)


def _who(name: str, email: str) -> str:
    return _one_line(f'{name} <{email}>')


def _identity_refusal(main: Path, before: str, tip: str, expected: tuple[str, str]) -> tuple[str, str] | None:
    """(commit, its identity) for the first incoming commit whose author or committer is not the run's identity (the
    runner forces it, so any other came from elsewhere); None when all match."""
    listed = run_git(main, 'log', '--format=%H%x00%an%x00%ae%x00%cn%x00%ce', f'{before}..{tip}')
    if listed.returncode != 0:
        raise LandError(2, f'git log failed in {main}: {_err(listed)}')
    for line in bytes(listed.stdout or b'').decode('utf-8', errors='replace').splitlines():
        fields = line.split(chr(0))
        if len(fields) != 5:
            raise LandError(2, f'git log in {main} gave an unexpected line for {before}..{tip}')
        for name, email in ((fields[1], fields[2]), (fields[3], fields[4])):
            if (name, email) != expected:
                return fields[0], _who(name, email)
    return None


def _hook_refusal(main: Path, before: str, tip: str) -> tuple[str, str] | None:
    """I3: the clone runs none of the project's hooks, so main's commit-msg (`git hook run`: core.hooksPath and the
    platform's way of running it, as git commit does) checks each incoming commit's message, oldest first. (commit,
    its output) for the first it refuses; None when it takes all, or there is no such hook."""
    listed = run_git(main, 'rev-list', '--reverse', f'{before}..{tip}')
    if listed.returncode != 0:
        return tip, _err(listed) or 'git rev-list failed'
    for commit in _out(listed).split():
        message = run_git(main, 'log', '-1', '--format=%B', commit)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'COMMIT_EDITMSG'
            path.write_bytes(bytes(message.stdout or b''))
            ran = run_git(main, 'hook', 'run', '--ignore-missing', 'commit-msg', '--', str(path))
        if message.returncode != 0 or ran.returncode != 0:
            return commit, _err(ran if message.returncode == 0 else message) or f'exit {ran.returncode}'
    return None


def _failed(main: Path, branch: str, target: str, before: str, merged: Any) -> int:
    """A merge git refused or stopped: conflicts listed, the merge aborted, main checked back at `before`, clean."""
    listed = run_git(main, 'diff', '--name-only', '-z', '--diff-filter=U')
    conflicted = [_name(path) for path in bytes(listed.stdout or b'').split(b'\0') if path]
    if _tip(main, 'MERGE_HEAD') is not None:
        run_git(main, 'merge', '--abort', mutating=True)
    left = _status(main)
    if _tip(main, 'HEAD') != before or left or _tip(main, 'MERGE_HEAD') is not None:
        raise LandError(2, '\n'.join([LEFT_CHANGED.format(repo=main, branch=branch), *left]))
    if conflicted:
        return _listed(LAND_CONFLICT.format(branch=branch, target=target), conflicted)
    print(LAND_FAILED.format(branch=branch, target=target, detail=_err(merged) or 'git merge failed'))
    return REFUSED


def _landed(state: Path, run: str, record: Mapping[str, Any], branch: str, target: str, how: str, commit: str,
            tip: str, now: datetime) -> int:
    """The landed commit on the run's record (an ended run: no runner or reconcile writes it now)."""
    current = read_run(state, run)
    write_record(state, run, {**(current.record if current is not None else record), 'landed': commit,
                              'landedTip': tip, 'landedInto': target, 'landedAt': _stamp(now)})
    print(LANDED.format(run=run, branch=branch, target=target, how=how, commit=commit))
    return 0


# -- pi clean -------------------------------------------------------------------------------------------------------


def _link(path: str) -> bool:
    """A symlink, or on Windows any reparse point (a junction too) by its own attributes: every Python 3.10+
    (os.path.isjunction is 3.12+; without it a junction looks like a plain folder and would be entered)."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0)
                                              & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _remove_link(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:  # Windows: a directory link or junction is removed as a folder, never entered
        os.rmdir(path)


def _remove_file(path: str) -> None:
    try:
        os.unlink(path)
    except PermissionError:  # git's read-only object files
        os.chmod(path, stat.S_IWRITE)
        os.unlink(path)


def remove_tree(path: str) -> None:
    """`path` and all below it. A link or junction is removed as a link, never followed: one in a clone could point at
    the main tree."""
    if _link(path):
        _remove_link(path)
        return
    if not os.path.isdir(path):
        _remove_file(path)
        return
    with os.scandir(path) as listing:
        entries = list(listing)
    for entry in entries:
        if _link(entry.path):
            _remove_link(entry.path)
        elif entry.is_dir(follow_symlinks=False):
            remove_tree(entry.path)
        else:
            _remove_file(entry.path)
    os.rmdir(path)


def _drop_branch(record: Mapping[str, Any], branch: str, force: bool) -> str | None:
    """The run's branch in its project, when one was made there: `git branch -d` (merged only), -D under --force.
    Returns what was done, or None when there is none."""
    repo = Path(str(record.get('repo') or ''))
    if not repo.is_absolute() or not repo.is_dir():
        return None
    try:
        if _tip(repo, 'refs/heads/' + branch) is None:
            return None
        ran = run_git(repo, 'branch', '-D' if force else '-d', branch)
    except LandError as error:
        return BRANCH_KEPT.format(branch=branch, repo=repo, detail=_one_line(error))
    if ran.returncode != 0:
        return BRANCH_KEPT.format(branch=branch, repo=repo, detail=_err(ran))
    return f'branch {branch} in {repo}'


def _drop_diff_ref(record: Mapping[str, Any], run: str) -> str | None:
    """pi diff's refs/pi/<run> in the project, when there. Returns what was done, or None when there is none."""
    repo, ref = Path(str(record.get('repo') or '')), DIFF_REF.format(run=run)
    if not repo.is_absolute() or not repo.is_dir():
        return None
    try:
        if _tip(repo, ref) is None:
            return None
        ran = run_git(repo, 'update-ref', '-d', ref)
    except LandError as error:
        return f'kept {ref} in {repo}: {_one_line(error)}'
    return f'{ref} in {repo}' if ran.returncode == 0 else f'kept {ref} in {repo}: {_err(ran)}'


def _transcripts(state: Path, record: Mapping[str, Any], run: str) -> list[Path]:
    """The run's Pi session files: `*_<session>.jsonl` in its session folder, when that lies under {pi_state}."""
    folder, session = record.get('sessionDir'), record.get('session') or f'sinter-{run}'
    if not isinstance(folder, str) or not isinstance(session, str) or not SESSION.fullmatch(session):
        return []
    if not _inside(Path(folder), state):
        return []
    return [path for path in Path(folder).glob(f'*_{glob.escape(session)}.jsonl') if path.is_file()]


def run_clean(state: Path, env: Mapping[str, str], run: str, force: bool, caller: Collection[str] = frozenset()) -> int:
    """`pi clean RUN`: the clone (shared by its resumes: so theirs too), its branch in the project, the Pi transcript and
    each run's `runs/<run>.tests`. Refused while a run on the clone runs. Unless `force` (the user's terminal only):
    refused for accepted work not landed, and for a done run with no verdict yet unless `caller` (the calling
    session's ids, caller_ids) is its dispatcher: paid work is dropped by its reviewer or the user only. Records stay,
    marked `cleaned`. Under the start lock: no resume starts on the clone while it goes."""
    if read_run(state, run) is None:
        raise Refusal(NO_SUCH_RUN.format(run=run))
    if force:
        _terminal_only(env)
    now = datetime.now(timezone.utc)
    with start_lock(state, now):
        return _clean(state, run, force, caller, now)


def _clean(state: Path, run: str, force: bool, caller: Collection[str], now: datetime) -> int:
    view = read_run(state, run)
    if view is None:
        raise Refusal(NO_SUCH_RUN.format(run=run))
    group = _sharing(state, view)
    for other in group:
        if other.live:
            raise Refusal(STILL_RUNNING.format(run=other.run))
    verdicts = _verdicts(state)
    unlanded = [other.run for other in group if verdicts.get(other.run, {}).get('verdict') == 'accepted'
                and not other.record.get('landed')]
    if unlanded and not force:
        print(UNLANDED.format(runs=', '.join(unlanded), run=run))
        return REFUSED
    unjudged = [other.run for other in group if other.record.get('state') in ENDED_STATES  # paid work: N2
                and other.run not in verdicts and not other.record.get('cleaned')  # cleaned: nothing to lose (M7a.1)
                and other.record.get('dispatcher') not in caller]
    if unjudged and not force:
        print(UNJUDGED.format(runs=', '.join(unjudged), run=run))
        return REFUSED
    removed: list[str] = []
    clone, branch = view.record.get('clone'), view.record.get('branch')
    if isinstance(clone, str) and os.path.lexists(clone):
        if Path(clone).is_absolute() and _inside(Path(clone), state / 'work'):
            remove_tree(clone)
            removed.append(f'clone {clone}')
        else:
            removed.append(CLONE_KEPT.format(clone=clone, work=state / 'work'))
    if isinstance(branch, str) and BRANCH.fullmatch(branch):
        dropped = _drop_branch(view.record, branch, force)
        if dropped is not None:
            removed.append(dropped)
    for other in group:
        dropped = _drop_diff_ref(view.record, other.run)
        if dropped is not None:
            removed.append(dropped)
    for path in _transcripts(state, view.record, run):
        path.unlink()
        removed.append(f'transcript {path.name}')
    removed += clean_private(state, run)  # D23: a private run's run folder, agent dir and private config
    for other in group:
        tests = state / RUNS_FOLDER / f'{other.run}.tests'
        if os.path.lexists(tests):
            remove_tree(str(tests))
            removed.append(f'tests folder {tests.name}')
        guard = state / RUNS_FOLDER / f'{other.run}.guard.json'  # else read as a run record by globs (j342)
        if guard.is_file():
            guard.unlink()
            removed.append(f'guard config {guard.name}')
    stamp = _stamp(now)
    for other in group:
        current = read_run(state, other.run)
        if current is not None:
            write_record(state, other.run, {**current.record, 'cleaned': stamp})
    print(CLEANED.format(run=run, removed='; '.join(removed) or 'nothing left to remove'))
    return 0
