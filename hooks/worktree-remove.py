"""Claude Code WorktreeRemove hook (j185): removes a worktree worktree-create.py made, only when nothing is lost.

Input (stdin JSON): `worktree_path`. Removes the tree with `git worktree remove` (never --force: git keeps one with
uncommitted changes or untracked files), then its branch `worktree-<name>` with `git branch -d` (never -D). Kept whole,
first: a tree off its own branch (a detached HEAD's commits would go with it), or one whose branch or HEAD ever held a
commit not on the top level's HEAD: Claude Code removes only unchanged worktrees of its own, and an agent resumed
later works on in its tree. A kept tree: one line on stderr, exit 0, so nothing is lost and the session goes on;
`sessions.py worktrees --clean` removes it once its work is merged.
Only a registered worktree at `<T>/.claude/worktrees/<name>`, T the top level of a worktree of the same repository;
anything else is refused: stderr, exit 1, nothing touched. Git calls only."""
import json
import os
import re
import subprocess
import sys

NAME = re.compile(r'[A-Za-z0-9._-]{1,64}')  # as worktree-create.py makes them
FOLDER = ('.claude', 'worktrees')
BRANCH_PREFIX = 'worktree-'
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


class Refused(Exception):
    """A path this hook never removes: the message for stderr."""


def git(cwd: str, *args: str) -> subprocess.CompletedProcess:
    # stdin closed: Git for Windows asks "Should I try again? (y/n)" on a held file only when it can read an answer
    try:
        return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except OSError as error:  # no git on PATH, or cwd gone
        raise Refused(f'git could not run in {cwd}: {error}') from error


def same_path(first: str, second: str) -> bool:
    """One folder, by the file system's own rules (Windows: any case, either slash)."""
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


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
        raise Refused(f'{path} is not under <top level>/.claude/worktrees/: never removed here')
    if not os.path.isdir(top):
        raise Refused(f'{top} is gone: {path} left for git worktree prune by hand')
    blocks = worktree_blocks(top)
    if not any(same_path(block.get('worktree', ''), top) for block in blocks):
        raise Refused(f'{top} is not the top level of a worktree of its repository: {path} left alone')
    found = [block for block in blocks[1:] if same_path(block.get('worktree', ''), path)]
    if not found:
        raise Refused(f'{path} is not a linked worktree of the repository at {top}: left alone')
    return top, found[0]


def logged(cwd: str, ref: str) -> list:
    """Every commit a reflog holds; [] when there is none."""
    ran = git(cwd, 'reflog', 'show', '--format=%H', ref)
    return ran.stdout.split() if ran.returncode == 0 else []


def keep_reason(top: str, path: str, block: dict) -> str:
    """Why the tree stays whole, or '' when removing it and its branch loses nothing."""
    own = f'refs/heads/{BRANCH_PREFIX}{os.path.basename(path)}'
    if block.get('branch') != own:
        return f'not on its own branch {own[len("refs/heads/"):]}'
    held = [own, *dict.fromkeys(logged(top, own) + (logged(path, 'HEAD') if os.path.isdir(path) else []))]
    ahead = git(top, 'rev-list', '--count', *held, '--not', 'HEAD')
    if ahead.returncode != 0 or not ahead.stdout.strip().isdigit():
        return f'git rev-list failed ({ahead.stderr.strip()[:120]})'
    count = int(ahead.stdout)
    return f'{count} commit(s) not on HEAD of {top}' if count else ''


def remove(path: str) -> str:
    """What happened, for stderr."""
    top, block = target(path)
    path = block['worktree']
    reason = keep_reason(top, os.path.abspath(path), block)
    if reason:
        return f'kept {path}: {reason}'
    removed = git(top, 'worktree', 'remove', path)
    if removed.returncode != 0:
        return f'kept {path}: {removed.stderr.strip()}'
    branch = block['branch'][len('refs/heads/'):]
    deleted = git(top, 'branch', '-d', branch)
    return f'removed {path}' + ('' if deleted.returncode == 0 else f'; branch {branch} kept: {deleted.stderr.strip()}')


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8-sig') or '{}')
        if not isinstance(payload, dict):
            raise Refused('hook input is not a JSON object')
        sys.stderr.write(f"CIDE worktree-remove: {remove(str(payload.get('worktree_path') or ''))}\n")
    except Refused as refusal:
        sys.stderr.write(f'CIDE worktree-remove: refused: {refusal}\n')
        return 1
    except Exception as error:  # nothing removed past the failing step; the rest is left for --clean
        sys.stderr.write(f'CIDE worktree-remove: {type(error).__name__}: {error}\n')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
