"""Claude Code WorktreeCreate hook (j185): makes an isolation worktree itself, spelled the way git spells its path.

Why: Claude Code 2.1.332 builds the worktree path from the session folder as given (VS Code: lowercase drive, `c:\\`),
then refuses the worktree when that path differs, case-sensitively, from `git rev-parse --show-toplevel` run in it
(Git for Windows prints `C:/`). It also locks the worktree before that check and never unlocks on refusal
(`sessions.py worktrees --clean` frees such leftovers). With this hook it runs no `git worktree add` of its own: it
takes the absolute path printed on stdout as is and runs the same check, which passes, the path being git's spelling.

Input (stdin JSON): `cwd` (required: never the process's own folder), `name`. Output: the worktree's absolute path,
alone on stdout, at `<git top level of cwd>/.claude/worktrees/<name>` on branch `worktree-<name>` from HEAD, as Claude
Code makes it. The same name again (resume by name): that registered, unlocked worktree on that branch is printed
again, nothing made; a locked one (git's `initializing`: an add stopped part way) is refused. A branch `worktree-<name>`
left with no worktree is attached as is (never -b/-B). `.worktreeinclude` and sparse checkout are not applied: a
warning on stderr. Names with `/` are not supported (Claude Code's own mapping of them unread).
Cannot fail open: without a printed path Claude Code has no worktree, so any error is a message on stderr, exit 1.
Git calls only; `worktree add` may run LFS smudge or a post-checkout hook, which may reach the network. Not unlocked or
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


def worktree_blocks(root: str) -> list:
    """`git worktree list --porcelain`: one dict per worktree (`locked` present when locked, its value the reason)."""
    listed = git(root, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        raise Refused(f'git worktree list failed in {root}: {listed.stderr.strip()}')
    return [dict(line.partition(' ')[::2] for line in block.splitlines() if line)
            for block in listed.stdout.split('\n\n') if block.strip()]


def warnings(root: str) -> list:
    """What Claude Code's own creation would apply and this hook does not."""
    found = []
    if os.path.isfile(os.path.join(root, '.worktreeinclude')):
        found.append(f'{root}/.worktreeinclude is not applied: its files are not copied into the worktree')
    if git(root, 'config', '--bool', '--get', 'core.sparseCheckout').stdout.strip() == 'true':
        found.append('sparse checkout (core.sparseCheckout) is not applied: the worktree has every file')
    return found


def create(cwd: str, name: str) -> tuple:
    """(the worktree's absolute path, made or found; notes for stderr); Refused when neither."""
    if '/' in name or '\\' in name:
        raise Refused(f'worktree name {name!r} refused: a name with "/" is not supported by the CIDE worktree hook')
    if not NAME.fullmatch(name) or name == '.' or '..' in name:
        raise Refused(f'worktree name {name!r} refused: letters, digits, ".", "_", "-" only, 1-64, no ".."')
    top = git(cwd, 'rev-parse', '--show-toplevel')
    if top.returncode != 0 or not top.stdout.strip():
        raise Refused(f'{cwd} is not in a git repository: {top.stderr.strip()}')
    root = str(Path(top.stdout.strip()))  # git's spelling (`C:`), native separators
    path = str(Path(root).joinpath(*FOLDER, name))
    branch = BRANCH_PREFIX + name
    blocks = worktree_blocks(root)
    found = [block for block in blocks if same_path(block.get('worktree', ''), path)]
    if found:
        if 'locked' in found[0]:  # git locks `initializing` during add and leaves it when the add is killed
            raise Refused(f'{path} is locked ({found[0]["locked"] or "no reason"}), maybe an add stopped part way: look '
                          f'in it; if nothing there is wanted, git worktree unlock "{path}", then git worktree remove '
                          f'"{path}", then try again')
        if found[0].get('branch') == f'refs/heads/{branch}' and Path(path).is_dir():
            return path, []  # resume by name
        raise Refused(f'{path} is already a worktree, not on branch {branch} or its folder gone: look by hand')
    notes = warnings(root)
    if git(root, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}').returncode == 0:
        holder = [block['worktree'] for block in blocks if block.get('branch') == f'refs/heads/{branch}']
        if holder:
            raise Refused(f'branch {branch} is checked out in {holder[0]}: look by hand')
        made = git(root, 'worktree', 'add', path, branch)  # no -b/-B: git refuses a branch checked out elsewhere
        notes.append(f'attached existing branch {branch} (left with no worktree)')
    else:
        made = git(root, 'worktree', 'add', '-b', branch, path, 'HEAD')
    if made.returncode != 0:
        raise Refused(f'git worktree add {path} failed: {made.stderr.strip()}')
    return path, notes


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8-sig') or '{}')
        if not isinstance(payload, dict):
            raise Refused('hook input is not a JSON object')
        cwd = payload.get('cwd')
        if not isinstance(cwd, str) or not cwd:
            raise Refused('hook input has no cwd: nothing made (never the process folder)')
        path, notes = create(cwd, str(payload.get('name') or ''))
    except Refused as refusal:
        sys.stderr.write(f'CIDE worktree-create: {refusal}\n')
        return 1
    except Exception as error:  # anything else: still no path, so still a failure Claude Code reports
        sys.stderr.write(f'CIDE worktree-create: {type(error).__name__}: {error}\n')
        return 1
    for note in notes:
        sys.stderr.write(f'CIDE worktree-create: warning: {note}\n')
    sys.stdout.buffer.write(path.encode('utf-8'))  # the path alone: Claude Code reads stdout whole
    sys.stdout.buffer.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
