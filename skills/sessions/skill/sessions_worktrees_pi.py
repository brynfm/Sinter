"""worktrees' Pi part (T4b-M8): a joined Pi role's tree `.claude/worktrees/pi-<role>` on branch `pi/<role>`
(sessions_pi_session.make_tree) stays after its role leaves the externals list. `worktrees` lists such trees `left`;
`worktrees --clean pi-<role>` removes one and its branch only when the tree has no uncommitted change and the branch
tip is landed: on the main branch, or recorded landed by land --branch (its rebase lands a copy, the record names the
branch-side sha). Else kept, with why: never unlanded work. A role still listed: refused. Bare --clean never touches
them. One --force, after a clean status. Ignored files as agent trees': named in each verdict; ones not
build output keep a tree in a listing; a named clean lists them, then they go with it. Part of sessions.py, one module
per area."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import sessions_store as store
from sessions_base import Refusal
from sessions_files import _reading
from sessions_land_branch import read_branch_record
from sessions_land_state import LandError, common_dir
from sessions_outside import PI_BRANCH, PI_TREE
from sessions_outside_rows import PI_HARNESS
from sessions_worktrees import (AGENT_FOLDER, FILES_SHOWN, NO_HOOKS, _blocks, _git, _measure, _plural, _short,
                                _status, _taken, _top, cannot_tell)
from sessions_worktrees import _listed as _names
from sessions_worktrees_holds import loose_entries, unseen_work

TREE_PREFIX = PI_TREE.format(role='')  # pi-
STILL_LISTED = ('{name} is still on the externals list: its tree is its Pi session\'s. Once it leaves (external remove '
                '{name}), --clean {folder} removes the tree if it is clean and landed.')
NO_TREE = 'No Pi role tree {folder} here: `worktrees` lists the left ones.'
NO_BOARD = 'No board database here: cannot tell whether a Pi role left; {folder} kept.'


@dataclass
class PiTree:
    path: Path
    branch: str | None
    locked: bool
    reasons: list[str] = field(default_factory=list)
    outcome: str = ''
    ignored_paths: list[str] = field(default_factory=list)  # every ignored status entry when judged (removal compares)
    ignored: list[str] = field(default_factory=list)  # their top-level names: removal deletes them
    loose: list[str] = field(default_factory=list)  # ignored entries that are not build output (sessions_worktrees)
    loose_size: tuple[int, int] | None = None  # (files, bytes) of `loose`, measured for a named tree only

    @property
    def role(self) -> str:
        return self.path.name[len(TREE_PREFIX):]

    def verdict(self, named: bool) -> str:
        """Agent trees' wording (sessions_worktrees._open_verdict): a listing keeps a tree with loose ignored files."""
        folder = self.path.name
        if self.outcome or self.reasons:
            return self.outcome or 'kept: ' + '; '.join(self.reasons)
        if self.loose and not named:
            return (f'kept: ignored files that are not build output: {_names(self.loose)}: --clean {folder} removes it '
                    f'with them, or move or delete them')
        if self.loose_size is not None:
            files, size = self.loose_size
            return (f"removable (ignored content goes with it: {_plural(files, 'file')}, {_plural(size, 'byte')}: "
                    f'{_names(self.loose)}): --clean {folder}')
        goes = f' (ignored content goes with it: {_names(self.ignored)})' if self.ignored else ''
        return f'removable{goes}: --clean {folder}'


def is_pi_name(name: str) -> bool:
    return Path(name).name.startswith(TREE_PREFIX)


def _listed(places: Sequence[Path]) -> set[str] | None:
    """The externals list of each place with a database, together; None: no database at any."""
    found: set[str] | None = None
    for place in places:
        with _reading(place) as conn:
            if conn is not None:
                found = (found or set()) | set(store.externals(conn))
    return found


def _trees(main: Path) -> list[PiTree]:
    listed = _git(main, 'worktree', 'list', '--porcelain')
    folder = main.joinpath(*AGENT_FOLDER).resolve()
    return [PiTree(path, _short(block.get('branch')), 'locked' in block) for block in _blocks(listed.stdout)[1:]
            if (path := Path(block['worktree'])).resolve().parent == folder and path.name.startswith(TREE_PREFIX)]


def _landed(main: Path, into: str, branch: str) -> str:
    """'' when the branch tip is on `into` or land --branch recorded it landed; else why not."""
    tip = _git(main, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}^{{commit}}').stdout.strip()
    if not tip:
        return f'no branch {branch}'
    if _git(main, 'merge-base', '--is-ancestor', tip, f'refs/heads/{into}').returncode == 0:
        return ''
    try:
        record, _ = read_branch_record(common_dir(main), branch[len(PI_BRANCH.format(role='')):])
    except LandError as error:
        return f'its landing record cannot be read ({error})'
    if record.pending is None and any(tip == done or _git(main, 'merge-base', '--is-ancestor', tip, done).returncode
                                      == 0 for done in record.landed):
        return ''
    return f'branch tip {tip[:8]} not landed on {into}: land it, or look by hand'


def _judge(main: Path, into: str, tree: PiTree, named: bool = False) -> PiTree:
    own = PI_BRANCH.format(role=tree.role)
    if tree.locked:
        tree.reasons.append('locked: look by hand')
    if tree.branch != own:
        tree.reasons.append(f'on {tree.branch or "a detached HEAD"}, not its own {own}: look by hand')
    elif why := _landed(main, into, own):
        tree.reasons.append(why)
    dirty, tree.ignored_paths = _status(main, tree.path) if tree.path.is_dir() else (-1, [])
    if dirty:
        tree.reasons.append(f'{cannot_tell(main, tree.path)}: look by hand' if dirty < 0 else _plural(dirty, 'uncommitted change'))
    tree.ignored = list(dict.fromkeys(_top(path) for path in tree.ignored_paths))
    if tree.path.is_dir() and not tree.reasons:
        tree.reasons += unseen_work(main, tree.path)
    tree.loose = loose_entries(tree.path, tree.ignored_paths)
    if tree.loose and named:
        tree.loose_size = _measure(tree.path, tree.loose)
    return tree


def _remove(main: Path, into: str, tree: PiTree) -> None:
    """The tree once its status is as judged and its ignored files that are not build output are listed (one --force,
    after _last_look: git still refuses a locked one), then its branch when its tip is still landed."""
    dirty, ignored = _status(main, tree.path)
    if dirty or set(ignored) != set(tree.ignored_paths):  # as agent trees' _changed_since_scan
        changed = (cannot_tell(main, tree.path) if dirty < 0 else 'uncommitted changes') if dirty else \
            f'ignored files: {_names(sorted(set(ignored) ^ set(tree.ignored_paths)))}'
        tree.reasons.append(f'changed since the scan: {changed}')
        return
    if unseen := unseen_work(main, tree.path):
        tree.reasons += unseen
        return
    if tree.loose:  # say what goes, before it goes
        files, size = _measure(tree.path, tree.loose)
        print(f"  ignored files deleted with {tree.path.name}: {_plural(files, 'file')}, {_plural(size, 'byte')}")
        for path in tree.loose[:FILES_SHOWN]:
            print(f'    {path}')
        if len(tree.loose) > FILES_SHOWN:
            print(f'    ... {len(tree.loose) - FILES_SHOWN} more')
    removed = _taken(main, tree.path)
    if removed.returncode != 0:
        tree.reasons.append(f'git worktree remove failed ({removed.stderr.strip()[:160]}): look by hand')
        return
    removed_text = f'removed (ignored content deleted: {_names(tree.ignored)})' if tree.ignored else 'removed'
    own = PI_BRANCH.format(role=tree.role)
    why = _landed(main, into, own)  # read again: a commit since the judging keeps the branch
    if why:
        tree.outcome = f'{removed_text}; branch {own} kept: {why}'
        return
    deleted = _git(main, *NO_HOOKS, 'branch', '-D', own)
    tree.outcome = removed_text if deleted.returncode == 0 else \
        f'{removed_text}; branch delete failed: {deleted.stderr.strip()[:120]}'


def left_lines(main: Path, into: str, places: Sequence[Path]) -> list[str]:
    """The listing's block: each tree of a role off the externals list, `left`, with its verdict."""
    listed = _listed(places)
    if listed is None:
        return []
    left = [_judge(main, into, tree) for tree in _trees(main) if PI_HARNESS + tree.role not in listed]
    return ([f'Pi role trees left (role off the externals list) in {main.as_posix()}:'] if left else []) + [
        f"  {tree.path.name}  {tree.branch or '-'}  left: {tree.verdict(named=False)}" for tree in left]


def carrying_lines(main: Path, into: str, places: Sequence[Path], carries: Callable[[str], bool]) -> list[str]:
    """catch-up's lines (j703): each Pi role tree whose branch `carries` the job, `pi-<role> <branch>: <verdict>`;
    a left role's tree judged as left_lines does, a still-joined role's never judged for cleaning."""
    listed = _listed(places)
    lines = []
    for tree in _trees(main):
        if not tree.branch or not carries(tree.branch):
            continue
        if listed is None:
            verdict = 'no board database: cannot tell whether its role left: not for cleaning'
        elif PI_HARNESS + tree.role in listed:
            verdict = 'role still joined: not for cleaning'
        else:
            verdict = 'left: ' + _judge(main, into, tree).verdict(named=False)
        lines.append(f'{tree.path.name} {tree.branch}: {verdict}')
    return lines


def run_named(main: Path, into: str, names: Sequence[str], clean: bool, places: Sequence[Path]) -> None:
    """Named pi-<role> trees: each judged, and with `clean` removed when nothing keeps it. Refusal (nothing changed)
    for a name with no such tree, a role still listed, or no database to tell."""
    trees = {tree.path.name: tree for tree in _trees(main)}
    folders = list(dict.fromkeys(Path(name).name for name in names))
    listed = _listed(places)
    for folder in folders:
        if folder not in trees:
            raise Refusal(NO_TREE.format(folder=folder))
        if listed is None:
            raise Refusal(NO_BOARD.format(folder=folder))
        if PI_HARNESS + trees[folder].role in listed:
            raise Refusal(STILL_LISTED.format(name=PI_HARNESS + trees[folder].role, folder=folder))
    for folder in folders:
        tree = _judge(main, into, trees[folder], named=True)
        if clean and not tree.reasons:
            _remove(main, into, tree)
        print(f"  {folder}  {tree.branch or '-'}  left: {tree.verdict(named=True)}")
