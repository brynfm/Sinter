"""Claude Code WorktreeRemove hook (j185): removes a worktree worktree-create.py made, only when nothing is lost.

Input (stdin JSON): `cwd` (required), `worktree_path`. Removes the tree with `git worktree remove` (never --force), then
its branch `worktree-<name>` with `git branch -d` (never -D). Kept whole, first: a locked tree; one off its own branch
(a detached HEAD's commits would go with it); one with uncommitted changes, edits to
files git is told not to look at, or ignored files that are not build output (`git worktree remove` deletes ignored
files unasked; the rule is `sessions.py worktrees --clean`'s, `loose_entries`);
one whose branch or HEAD ever held a commit no other branch reaches (a detached main-tree HEAD does not count: it
moves on). Claude Code removes only unchanged worktrees of its own, and an agent resumed later works on in its tree.
A kept or partly deleted tree: one line on stderr, exit 0, so the session goes on; `sessions.py worktrees --clean`
removes it once its work is merged.
Only a registered worktree at `<T>/.claude/worktrees/<name>`, T the top level of a worktree of the same repository;
anything else is refused: stderr, exit 1, nothing touched. Git calls only.
Git is asked by the main tree's record of the worktree, never by what the folder's own `.git` says: its chat can write
that, and this hook runs outside the sandbox. No plain record, or a git call that fails: kept, and the line says why."""
import importlib
import json
import os
import re
import sys
from pathlib import Path

NAME = re.compile(r'[A-Za-z0-9._-]{1,64}')  # as worktree-create.py makes them
FOLDER = ('.claude', 'worktrees')
BRANCH_PREFIX = 'worktree-'
SHOWN = 3  # entries a kept line names before "..."
HONEST_STATUS = ('-c', 'status.showUntrackedFiles=normal')  # no setting hides what a removal deletes
NO_SKILL = "the sessions skill beside this hook, which looks into git's record of it first, did not load"
LOOK = 'look by hand'


class Refused(Exception):
    """A path this hook never removes: the message for stderr."""


class Kept(Exception):
    """Why the tree stays whole."""


def one_line(text: str) -> str:
    return '; '.join(line.strip() for line in text.splitlines() if line.strip())[:300]


def same_path(first: str, second: str) -> bool:
    """One folder, by the file system's own rules (Windows: any case, either slash)."""
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def from_the_skill(module: str, name: str):
    """`name` of the sessions skill's `module`: the skill installed beside this hook's folder
    (<config>/skills/sessions), or in a Sinter checkout (skills/sessions/skill). Kept when neither loads."""
    base = Path(__file__).resolve().parent.parent / 'skills' / 'sessions'
    for folder in (base, base / 'skill'):
        if (folder / f'{module}.py').is_file():
            sys.path.insert(0, str(folder))
            try:
                return getattr(importlib.import_module(module), name)
            except Exception as error:
                raise Kept(NO_SKILL) from error
    raise Kept(NO_SKILL)


def git(where, *args: str, **more):
    """Text out; `where`: a folder, or a git_start.Tree. returncode -1: not started, a Tree with no plain record too."""
    return from_the_skill('sessions_worktrees', '_git')(where, *args, **more)


def fetches_nothing() -> dict:
    """For a repository whose config a chat may have written: it also names where git fetches a missing commit."""
    led = from_the_skill('git_start', 'LEADING_AWAY')
    return {'env': {**{key: value for key, value in os.environ.items() if key.upper() not in led},
                    **from_the_skill('git_start', 'QUIET')}}


def worktree_blocks(top: str) -> list:
    listed = git(top, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        raise Refused(f'{top} is not in a git repository: {listed.stderr.strip()}')
    return [dict(line.partition(' ')[::2] for line in block.splitlines() if line)
            for block in listed.stdout.split('\n\n') if block.strip()]


def target(path: str) -> tuple:
    """(T, the worktree's porcelain block) for a path this hook may remove; Refused otherwise."""
    if not path or not os.path.isabs(path):
        raise Refused(f'worktree_path {path!r} is not an absolute path')
    path = os.path.abspath(path)
    name = os.path.basename(path)
    folder = os.path.dirname(path)
    top = os.path.dirname(os.path.dirname(folder))
    if (not NAME.fullmatch(name) or name == '.' or '..' in name
            or not same_path(folder, os.path.join(top, *FOLDER))):
        raise Refused(f'{path} is not under <top level>/.claude/worktrees/: never removed here (a worktree name with '
                      f'"/" is not supported by the Sinter worktree hook)')
    if not os.path.isdir(top):
        raise Refused(f'{top} is gone: {path} left alone')
    blocks = worktree_blocks(top)
    if not any(same_path(block.get('worktree', ''), top) for block in blocks):
        raise Refused(f'{top} is not the top level of a worktree of its repository: {path} left alone')
    found = [block for block in blocks[1:] if same_path(block.get('worktree', ''), path)]
    if not found:
        raise Refused(f'{path} is not a linked worktree of the repository at {top}: left alone')
    return top, found[0]


def logged(tree, ref: str) -> list:
    """Every commit a reflog holds; [] when there is none."""
    ran = git(tree, 'log', '-g', '--format=%H', ref)
    if ran.returncode != 0:  # not "none": the commits it names would go unseen
        raise Kept(f'git reflog failed: {LOOK} ({one_line(ran.stderr)[:120]})')
    return ran.stdout.split()


def status(tree) -> tuple:
    """(uncommitted entries, ignored entries) of the tree; None when git failed. No optional locks: no index write."""
    ran = git(tree, *HONEST_STATUS, '--no-optional-locks', 'status', '--porcelain', '--ignored',
              '--untracked-files=normal')
    if ran.returncode != 0:
        return None
    lines = ran.stdout.splitlines()
    return [line for line in lines if not line.startswith('!! ')], [line[3:] for line in lines if line.startswith('!! ')]


def unseen(tree) -> list:
    """The tree's files marked skip-worktree or assume-unchanged: git status shows no edit of theirs. One not on disk
    (a sparse checkout) has nothing to lose. None when git failed."""
    ran = git(tree, 'ls-files', '-v', '-z')
    if ran.returncode != 0:
        return None
    marked = [entry[2:] for entry in ran.stdout.split('\0') if entry[:1] == 'S' or entry[:1].islower()]
    return [name for name in marked if not is_absent(tree.folder, name)]


def is_absent(path: str, name: str) -> bool:
    """A name the decoding may have changed, or any other error, is no proof that the file is not there."""
    if '\ufffd' in name or '\n' in name:
        return False
    try:
        os.lstat(os.path.join(path, name))
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        pass
    return False


def named(entries: list) -> str:
    return ', '.join(entries[:SHOWN]) + (', ...' if len(entries) > SHOWN else '')


def keep_reason(around, tree, block: dict) -> str:
    """Why the tree stays whole, or '' when removing it and its branch loses nothing. `around`: the work tree it was
    made from, the main one or another, as a git_start.Tree like `tree`."""
    path, main = tree.folder, Path(tree.main)
    if 'locked' in block:
        return f'locked ({block["locked"] or "no reason"})'
    own = f'refs/heads/{BRANCH_PREFIX}{os.path.basename(path)}'
    if block.get('branch') != own:
        return f'not on its own branch {own[len("refs/heads/"):]}'
    state = status(tree)
    if state is None:
        return f"{from_the_skill('sessions_worktrees', 'cannot_tell')(main, Path(path))}: {LOOK}"
    changed, ignored = state
    if changed:
        return f'{len(changed)} uncommitted change(s)'
    if from_the_skill('git_start', 'holds_another')(tree):  # status is silent about work in there
        return f'a submodule in it holds files: {LOOK}'
    skipped = unseen(tree)
    if skipped is None:
        return f'git ls-files failed: {LOOK}'
    if skipped:
        return (f'files git is told not to look at (skip-worktree or assume-unchanged): {named(skipped)}; git '
                'update-index --no-skip-worktree or --no-assume-unchanged FILE shows their edits')
    if ignored:
        # the one rule for ignored files no removal takes unasked
        loose = from_the_skill('sessions_worktrees_holds', 'loose_entries')(
            Path(path), [entry.strip('"') for entry in ignored])
        if loose:
            return f'ignored files that are not build output (removing deletes them): {named(loose)}'
    held = [own, *dict.fromkeys(logged(around, own) + logged(tree, 'HEAD'))]
    other = f'--exclude={own[len("refs/heads/"):]}'  # every branch but its own; a detached HEAD never counts
    ahead = git(around, 'rev-list', '--count', *held, '--not', other, '--branches')
    if ahead.returncode != 0 or not ahead.stdout.strip().isdigit():
        return f'git rev-list failed ({one_line(ahead.stderr)[:120]})'
    if count := int(ahead.stdout):
        return f'{count} commit(s) not reachable from any other branch'
    return '; '.join(from_the_skill('sessions_worktrees_record', 'own_work')(main, Path(path)))


def remove(path: str) -> str:
    """What happened, one line for stderr."""
    try:
        top, block = target(path)
        path = block['worktree']
        repository = from_the_skill('sessions_tree_repo', 'look')(top)
        if repository.main is None:
            raise Kept(f'its repository has no main work tree to judge it by: {LOOK}')
        if reason := repository.refusal('Nothing is removed there'):
            raise Kept(reason)
        by_record = from_the_skill('git_start', 'Tree')
        around, tree = by_record(repository.main, top), by_record(repository.main, os.path.abspath(path))
        if reason := keep_reason(around, tree, block):
            raise Kept(reason)
        taken = from_the_skill('sessions_worktrees', '_taken')
    except Kept as reason:
        return f'kept {path}: {reason}'
    branch = block['branch'][len('refs/heads/'):]
    removed = taken(repository.main, Path(tree.folder))  # looks once more, takes the links in it away, then git
    if removed.returncode != 0:
        error = one_line(removed.stderr)
        after = status(tree) if os.path.isfile(os.path.join(path, '.git')) else None
        if after is None or after[0]:  # its .git file or tracked files gone: the delete ran part way
            return (f'partly deleted {path}: git worktree remove failed ({error}); a program may hold a file there: '
                    f'close it, delete the folder, then git branch -d {branch}')
        return f'kept {path}: git worktree remove failed ({error})'
    options, left_out = repository.hooks(tree.folder, from_the_skill('sessions_land_hooks', 'AT_A_BRANCH'))
    deleted = git(around, *options, 'branch', '-d', branch, **(fetches_nothing() if repository.strange else {}))
    said = [f'removed {path}', *([f'branch {branch} kept: {one_line(deleted.stderr)}'] if deleted.returncode else ()),
            *([left_out] if left_out else ())]
    return '; '.join(said)


def main() -> int:
    os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')  # a bare `git` never runs one from the cwd
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8-sig') or '{}')
        if not isinstance(payload, dict):
            raise Refused('hook input is not a JSON object')
        cwd = payload.get('cwd')
        if not isinstance(cwd, str) or not cwd:
            raise Refused('hook input has no cwd: nothing removed')
        sys.stderr.write(f"Sinter worktree-remove: {remove(str(payload.get('worktree_path') or ''))}\n")
    except Refused as refusal:
        sys.stderr.write(f'Sinter worktree-remove: refused: {one_line(str(refusal))}\n')
        return 1
    except Exception as error:  # nothing removed past the failing step; the rest is left for --clean
        sys.stderr.write(f'Sinter worktree-remove: {type(error).__name__}: {one_line(str(error))}\n')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
