"""Claude Code WorktreeRemove hook (j185): removes a worktree worktree-create.py made, only when nothing is lost.

Input (stdin JSON): `cwd` (required), `worktree_path`. Removes the tree with `git worktree remove` (never --force), then
its branch `worktree-<name>` with `git branch -d` (never -D). Kept whole, first: a locked tree; one off its own branch
(a detached HEAD's commits would go with it); one with uncommitted changes, or ignored files that are not build output
(`git worktree remove` deletes ignored files unasked; the rule is `sessions.py worktrees --clean`'s, `_is_build`);
one whose branch or HEAD ever held a commit no other branch reaches (a detached main-tree HEAD does not count: it
moves on). Claude Code removes only unchanged worktrees of its own, and an agent resumed later works on in its tree.
A kept or partly deleted tree: one line on stderr, exit 0, so the session goes on; `sessions.py worktrees --clean`
removes it once its work is merged.
Only a registered worktree at `<T>/.claude/worktrees/<name>`, T the top level of a worktree of the same repository;
anything else is refused: stderr, exit 1, nothing touched. Git calls only."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

NAME = re.compile(r'[A-Za-z0-9._-]{1,64}')  # as worktree-create.py makes them
FOLDER = ('.claude', 'worktrees')
BRANCH_PREFIX = 'worktree-'
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
SHOWN = 3  # ignored entries a kept line names before "..."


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


def one_line(text: str) -> str:
    return '; '.join(line.strip() for line in text.splitlines() if line.strip())[:300]


def same_path(first: str, second: str) -> bool:
    """One folder, by the file system's own rules (Windows: any case, either slash)."""
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def build_rule():
    """sessions_worktrees._is_build, the one rule for ignored build output: the sessions skill installed beside this
    hook's folder (<config>/skills/sessions), or in a Sinter checkout (skills/sessions/skill). None when neither loads:
    then every ignored file keeps the tree."""
    base = Path(__file__).resolve().parent.parent / 'skills' / 'sessions'
    for folder in (base, base / 'skill'):
        if (folder / 'sessions_worktrees.py').is_file():
            sys.path.insert(0, str(folder))
            try:
                from sessions_worktrees import _is_build
                return _is_build
            except Exception:
                return None
    return None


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


def status(path: str) -> tuple:
    """(uncommitted entries, ignored entries) of the tree; None when git failed. No optional locks: no index write."""
    ran = git(path, '--no-optional-locks', 'status', '--porcelain', '--ignored')
    if ran.returncode != 0:
        return None
    lines = ran.stdout.splitlines()
    return [line for line in lines if not line.startswith('!! ')], [line[3:] for line in lines if line.startswith('!! ')]


def keep_reason(top: str, path: str, block: dict) -> str:
    """Why the tree stays whole, or '' when removing it and its branch loses nothing."""
    if 'locked' in block:
        return f'locked ({block["locked"] or "no reason"})'
    own = f'refs/heads/{BRANCH_PREFIX}{os.path.basename(path)}'
    if block.get('branch') != own:
        return f'not on its own branch {own[len("refs/heads/"):]}'
    state = status(path)
    if state is None:
        return 'git status failed: look by hand'
    changed, ignored = state
    if changed:
        return f'{len(changed)} uncommitted change(s)'
    if ignored:
        is_build = build_rule()
        loose = [entry for entry in ignored if is_build is None or not is_build(entry.strip('"'))]
        if loose:
            shown = ', '.join(loose[:SHOWN]) + (', ...' if len(loose) > SHOWN else '')
            return f'ignored files that are not build output (removing deletes them): {shown}'
    held = [own, *dict.fromkeys(logged(top, own) + logged(path, 'HEAD'))]
    other = f'--exclude={own[len("refs/heads/"):]}'  # every branch but its own; a detached HEAD never counts
    ahead = git(top, 'rev-list', '--count', *held, '--not', other, '--branches')
    if ahead.returncode != 0 or not ahead.stdout.strip().isdigit():
        return f'git rev-list failed ({one_line(ahead.stderr)[:120]})'
    count = int(ahead.stdout)
    return f'{count} commit(s) not reachable from any other branch' if count else ''


def remove(path: str) -> str:
    """What happened, one line for stderr."""
    top, block = target(path)
    path = block['worktree']
    reason = keep_reason(top, os.path.abspath(path), block)
    if reason:
        return f'kept {path}: {reason}'
    branch = block['branch'][len('refs/heads/'):]
    removed = git(top, 'worktree', 'remove', path)
    if removed.returncode != 0:
        error = one_line(removed.stderr)
        after = status(path) if os.path.isfile(os.path.join(path, '.git')) else None
        if after is None or after[0]:  # its .git file or tracked files gone: the delete ran part way
            return (f'partly deleted {path}: git worktree remove failed ({error}); a program may hold a file there: '
                    f'close it, delete the folder, then git worktree remove "{path}" and git branch -d {branch}')
        return f'kept {path}: git worktree remove failed ({error})'
    deleted = git(top, 'branch', '-d', branch)
    return f'removed {path}' + ('' if deleted.returncode == 0 else f'; branch {branch} kept: {one_line(deleted.stderr)}')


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
