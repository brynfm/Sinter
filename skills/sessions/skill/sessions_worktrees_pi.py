"""worktrees' Pi part (T4b-M8): a joined Pi role's tree `.claude/worktrees/pi-<role>` on branch `pi/<role>`
(sessions_pi_session.make_tree) stays after its role leaves the externals list. `worktrees` lists such trees `left`;
`worktrees --clean pi-<role>` removes one and its branch only when the tree has no uncommitted change and the branch
tip is landed: on the main branch, or recorded landed by land --branch (its rebase lands a copy, the record names the
branch-side sha). Else kept, with why: never unlanded work. A role still listed: refused. Bare --clean never touches
them. Never --force. Part of sessions.py, one module per area."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import sessions_store as store
from sessions_base import Refusal
from sessions_files import _reading
from sessions_land_branch import read_branch_record
from sessions_land_state import LandError, common_dir
from sessions_outside import PI_BRANCH, PI_TREE
from sessions_outside_rows import PI_HARNESS
from sessions_worktrees import AGENT_FOLDER, _blocks, _git, _plural, _short, _status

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

    @property
    def role(self) -> str:
        return self.path.name[len(TREE_PREFIX):]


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


def _judge(main: Path, into: str, tree: PiTree) -> PiTree:
    own = PI_BRANCH.format(role=tree.role)
    if tree.locked:
        tree.reasons.append('locked: look by hand')
    if tree.branch != own:
        tree.reasons.append(f'on {tree.branch or "a detached HEAD"}, not its own {own}: look by hand')
    elif why := _landed(main, into, own):
        tree.reasons.append(why)
    dirty, _ = _status(tree.path) if tree.path.is_dir() else (-1, [])
    if dirty:
        tree.reasons.append('git status failed: look by hand' if dirty < 0 else _plural(dirty, 'uncommitted change'))
    return tree


def _remove(main: Path, into: str, tree: PiTree) -> None:
    """The tree (no --force: git refuses a dirty or locked one), then its branch when its tip is still landed."""
    removed = _git(main, 'worktree', 'remove', str(tree.path))
    if removed.returncode != 0:
        tree.reasons.append(f'git worktree remove failed ({removed.stderr.strip()[:160]}): look by hand')
        return
    own = PI_BRANCH.format(role=tree.role)
    why = _landed(main, into, own)  # read again: a commit since the judging keeps the branch
    if why:
        tree.outcome = f'removed; branch {own} kept: {why}'
        return
    deleted = _git(main, 'branch', '-D', own)
    tree.outcome = 'removed' if deleted.returncode == 0 else \
        f'removed; branch delete failed: {deleted.stderr.strip()[:120]}'


def left_lines(main: Path, into: str, places: Sequence[Path]) -> list[str]:
    """The listing's block: each tree of a role off the externals list, `left`, with its verdict."""
    listed = _listed(places)
    if listed is None:
        return []
    left = [_judge(main, into, tree) for tree in _trees(main) if PI_HARNESS + tree.role not in listed]
    return ([f'Pi role trees left (role off the externals list) in {main.as_posix()}:'] if left else []) + [
        f"  {tree.path.name}  {tree.branch or '-'}  left: " + (
            'kept: ' + '; '.join(tree.reasons) if tree.reasons else f'removable: --clean {tree.path.name}')
        for tree in left]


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
        tree = _judge(main, into, trees[folder])
        if clean and not tree.reasons:
            _remove(main, into, tree)
        verdict = tree.outcome or ('kept: ' + '; '.join(tree.reasons) if tree.reasons else
                                   f'removable: --clean {folder}')
        print(f"  {folder}  {tree.branch or '-'}  left: {verdict}")
