"""Claude Code WorktreeCreate hook (j185): makes an isolation worktree itself, spelled the way git spells its path.

Why: Claude Code 2.1.332 builds the worktree path from the session folder as given (VS Code: lowercase drive, `c:\\`),
then refuses the worktree when that path differs, case-sensitively, from `git rev-parse --show-toplevel` run in it
(Git for Windows prints `C:/`). It also locks the worktree before that check and never unlocks on refusal
(`sessions.py worktrees --clean` frees such leftovers). With this hook it runs no `git worktree add` of its own: it
takes the absolute path printed on stdout as is and runs the same check, which passes, the path being git's spelling.

Input (stdin JSON): `cwd`, `name`. Output: the worktree's absolute path, alone on stdout, at
`<git top level of cwd>/.claude/worktrees/<name>` on branch `worktree-<name>` from HEAD, as Claude Code makes it. The
same name again (resume by name): that registered worktree on that branch is printed again, nothing made.
Cannot fail open: without a printed path Claude Code has no worktree, so any error is a message on stderr, exit 1.
Git calls only, no network: well inside its timeout (a checkout of a large tree is the long part). Not unlocked or
locked: Claude Code leaves a hook's worktree to the WorktreeRemove hook (worktree-remove.py)."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

NAME = re.compile(r'[A-Za-z0-9._-]{1,64}')  # one folder name: no separator, no drive, nothing git would read as an option
FOLDER = ('.claude', 'worktrees')  # where Claude Code puts them under the top level
BRANCH_PREFIX = 'worktree-'  # Claude Code's branch for worktree NAME: worktree-NAME
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: no console flashes up for git under VS Code


class Refused(Exception):
    """A reason this hook makes no worktree: the message for stderr."""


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


def registered(root: str, path: str) -> dict | None:
    """The `git worktree list --porcelain` block of the worktree at path, or None."""
    listed = git(root, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        raise Refused(f'git worktree list failed in {root}: {listed.stderr.strip()}')
    for block in listed.stdout.split('\n\n'):
        fields = dict(line.partition(' ')[::2] for line in block.splitlines() if line)
        if fields.get('worktree') and same_path(fields['worktree'], path):
            return fields
    return None


def create(cwd: str, name: str) -> str:
    """The worktree's absolute path, made or found; Refused when neither."""
    if not NAME.fullmatch(name) or name == '.' or '..' in name:
        raise Refused(f'worktree name {name!r} refused: letters, digits, ".", "_", "-" only, 1-64, no ".."')
    top = git(cwd, 'rev-parse', '--show-toplevel')
    if top.returncode != 0 or not top.stdout.strip():
        raise Refused(f'{cwd} is not in a git repository: {top.stderr.strip()}')
    root = str(Path(top.stdout.strip()))  # git's spelling (`C:`), native separators
    path = str(Path(root).joinpath(*FOLDER, name))
    branch = BRANCH_PREFIX + name
    found = registered(root, path)
    if found is not None:
        if found.get('branch') == f'refs/heads/{branch}' and Path(path).is_dir():
            return path  # resume by name
        raise Refused(f'{path} is already a worktree, not on branch {branch} or its folder gone: look by hand')
    made =git(root, 'worktree', 'add', '-b', branch, path, 'HEAD')
    if made.returncode != 0:
        raise Refused(f'git worktree add {path} failed: {made.stderr.strip()}')
    return path


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8-sig') or '{}')
        if not isinstance(payload, dict):
            raise Refused('hook input is not a JSON object')
        cwd = payload.get('cwd') or os.getcwd()
        path = create(str(cwd), str(payload.get('name') or ''))
    except Refused as refusal:
        sys.stderr.write(f'CIDE worktree-create: {refusal}\n')
        return 1
    except Exception as error:  # anything else: still no path, so still a failure Claude Code reports
        sys.stderr.write(f'CIDE worktree-create: {type(error).__name__}: {error}\n')
        return 1
    sys.stdout.buffer.write(path.encode('utf-8'))  # the path alone: Claude Code reads stdout whole
    sys.stdout.buffer.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
