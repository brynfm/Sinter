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
j188, disk: an asset-heavy repo's trees took ~14 GB each (LFS files smudged), a Rust project's 22 trees 114 GiB.
- `worktree add` runs with GIT_LFS_SKIP_SMUDGE=1: LFS files stay pointers; a note when the repo has any filter=lfs path.
- Before adding (never on resume): refused when the checkout estimate (blob bytes of the tree checked out, `git ls-tree
  -r -l`; an LFS file counts as its pointer) is over MAX_TREE_MB, or would leave the disk under MIN_FREE_GB free; also
  when a partial clone lacks blobs of that tree (sizes unknown; the estimate fetches none).
j231: a workspace root (agreement's `Style: workspace` line) refused, resume too: its copy holds no repo's code; the
hint names the cd.
Git calls only; a post-checkout hook may still run. Not unlocked or locked: Claude Code leaves a hook's worktree to the
WorktreeRemove hook (worktree-remove.py)."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NAME = re.compile(r'[A-Za-z0-9._-]{1,64}')  # one folder name: no separator, no drive, nothing git would read as an option
FOLDER = ('.claude', 'worktrees')  # where Claude Code puts them under the top level
BRANCH_PREFIX = 'worktree-'  # Claude Code's branch for worktree NAME: worktree-NAME
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: no console flashes up for git under VS Code
MAX_TREE_MB = 2048  # a tree whose checkout is estimated over this (MiB) is refused: the one source of the cap
MIN_FREE_GB = 20  # a tree that would leave less than this free (GiB) on its disk is refused: the floor's one source
MB = 1024 * 1024
GB = 1024 * MB
SKIP_LFS = {'GIT_LFS_SKIP_SMUDGE': '1'}  # env for `worktree add`: git-lfs writes pointers, downloads nothing
NO_LAZY_FETCH = {'GIT_NO_LAZY_FETCH': '1'}  # env for the estimate (git 2.44+): a missing blob is never fetched
LFS_NOTE = 'LFS files left as pointers: run `git lfs pull --include <path>` in the worktree for ones the task needs'
FIX = 'run this agent in the main folder, one at a time (rules/agents.md Worktrees)'
AGREEMENT = ('.claude', 'rules', 'sessions.md')  # a board or project's sessions agreement
AGREEMENT_MARK = re.compile(r'<!-- /sessions agreement for: (.+?) -->')  # line 1: sessions_base AGREEMENT_MARK
STYLE_PREFIX = 'Style:'  # line 2, then the style: sessions_agreement STYLE_PREFIX, WORKSPACE
WORKSPACE = 'workspace'
WORKSPACE_REFUSAL = ('{root} is a workspace folder: a copy of it holds none of its repositories\' code. cd into the '
                     'repository the agent works in (go names it), then start the agent again.')


class Refused(Exception):
    """A reason this hook makes no worktree: the message for stderr."""


def git(cwd: str, *args: str, extra_env: 'dict | None' = None) -> subprocess.CompletedProcess:
    # stdin closed: Git for Windows asks "Should I try again? (y/n)" on a held file only when it can read an answer
    try:
        return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', stdin=subprocess.DEVNULL,
                              env=None if extra_env is None else {**os.environ, **extra_env},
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


def megabytes(size: float) -> str:
    return f'{size / MB:,.1f} MB' if size < 10 * MB else f'{size / MB:,.0f} MB'


def checkout_bytes(root: str, rev: str) -> int:
    """Estimated checkout size of `rev`: the sum of its tree's blob sizes (an LFS file: its pointer; a submodule: 0).
    Partial clone: a blob not local is never fetched to size it (git fetched them one by one: past the hook's timeout on
    a big tree); any such blob refuses, its size unknown."""
    listed = git(root, 'ls-tree', '-r', '-l', '-z', rev, extra_env=NO_LAZY_FETCH)
    if listed.returncode != 0:
        raise Refused(f'git ls-tree {rev} failed in {root}: {listed.stderr.strip()}')
    total = unknown = 0
    for entry in listed.stdout.split('\0'):
        fields = entry.partition('\t')[0].split()  # mode, type, object, size (not local: BAD)
        if len(fields) != 4 or fields[1] != 'blob':
            continue  # a submodule (commit), or the empty tail
        if fields[3].isdigit():
            total += int(fields[3])
        else:
            unknown += 1
    if unknown:
        raise Refused(f'refused: partial clone: sizes unknown for {unknown} files of {rev} (not local; none fetched to '
                      f'measure them); {FIX}')
    return total


def check_room(root: str, rev: str, max_tree_mb: float, min_free_gb: float, disk_usage) -> None:
    """Refused when `rev`'s checkout is estimated over the cap, or would leave its disk under the free floor."""
    estimate = checkout_bytes(root, rev)
    if estimate > max_tree_mb * MB:
        raise Refused(f'refused: the checkout of {rev} is estimated at {megabytes(estimate)} (tracked file bytes), over '
                      f'the cap of {max_tree_mb} MB (MAX_TREE_MB in hooks/worktree-create.py): {FIX}')
    free = disk_usage(root).free
    if free - estimate < min_free_gb * GB:
        raise Refused(f'refused: {free / GB:,.1f} GiB free on the disk of {root}, {(free - estimate) / GB:,.1f} GiB '
                      f'after this tree (estimated {megabytes(estimate)}), under the floor of {min_free_gb} GiB '
                      f'(MIN_FREE_GB in hooks/worktree-create.py): {FIX}')


def has_lfs_paths(root: str) -> bool:
    """Any tracked path with the filter=lfs attribute (git-lfs need not be installed)."""
    listed = git(root, 'ls-files', '-z', ':(attr:filter=lfs)')
    return listed.returncode == 0 and bool(listed.stdout.strip('\0'))


def style_is_workspace(text: str) -> bool:
    """Local mirror of sessions_agreement `agreement_style(text) == WORKSPACE` (`_style_value`): line 2, right after
    the agreement's mark line, is `Style:` then `workspace` (spaces and a CR around them ignored). A BOM fails the mark
    there too. Parity test: tests/test_worktree_hooks.py."""
    lines = text.split('\n', 2)
    if len(lines) < 2 or not AGREEMENT_MARK.fullmatch(lines[0].rstrip('\r')):
        return False
    second = lines[1].strip()
    return second.startswith(STYLE_PREFIX) and second[len(STYLE_PREFIX):].strip() == WORKSPACE


def workspace_reader():
    """The sessions code's own style read (design D2, as worktree-remove.py's build_rule loads _is_build): the skill
    installed beside this hook's folder (<config>/skills/sessions), or a Sinter checkout's (skills/sessions/skill);
    style_is_workspace when neither loads."""
    base = Path(__file__).resolve().parent.parent / 'skills' / 'sessions'
    for folder in (base, base / 'skill'):
        if (folder / 'sessions_agreement.py').is_file():
            sys.path.insert(0, str(folder))
            try:
                from sessions_agreement import WORKSPACE as style, agreement_style
            except Exception:
                return style_is_workspace

            def read(text: str) -> bool:  # j232 review M2: an installed reader that raises -> the local mirror
                try:
                    return agreement_style(text) == style
                except Exception:
                    return style_is_workspace(text)
            return read
    return style_is_workspace


def is_workspace_root(root: str) -> bool:
    """Its sessions agreement says `Style: workspace` (j223), read as the sessions code reads it (W20). No repo count:
    a wrong refusal blocks a real project's agents (a per-project repo can hold clones), a miss only leaves today's
    copy."""
    try:
        text = Path(root).joinpath(*AGREEMENT).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return workspace_reader()(text)


def create(cwd: str, name: str, max_tree_mb: float = MAX_TREE_MB, min_free_gb: float = MIN_FREE_GB,
           disk_usage=shutil.disk_usage) -> tuple:
    """(the worktree's absolute path, made or found; notes for stderr); Refused when neither. The cap, the floor and
    the disk reader are parameters for tests; the hook runs with the module's constants."""
    if '/' in name or '\\' in name:
        raise Refused(f'worktree name {name!r} refused: a name with "/" is not supported by the Sinter worktree hook')
    if not NAME.fullmatch(name) or name == '.' or '..' in name:
        raise Refused(f'worktree name {name!r} refused: letters, digits, ".", "_", "-" only, 1-64, no ".."')
    top = git(cwd, 'rev-parse', '--show-toplevel')
    if top.returncode != 0 or not top.stdout.strip():
        raise Refused(f'{cwd} is not in a git repository: {top.stderr.strip()}')
    root = str(Path(top.stdout.strip()))  # git's spelling (`C:`), native separators
    if is_workspace_root(root):  # before resume or add: no tree belongs at a workspace root
        raise Refused(WORKSPACE_REFUSAL.format(root=root))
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
    attach = git(root, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}').returncode == 0
    if attach:
        holder = [block['worktree'] for block in blocks if block.get('branch') == f'refs/heads/{branch}']
        if holder:
            raise Refused(f'branch {branch} is checked out in {holder[0]}: look by hand')
    check_room(root, f'refs/heads/{branch}' if attach else 'HEAD', max_tree_mb, min_free_gb, disk_usage)
    if attach:  # no -b/-B: git refuses a branch checked out elsewhere
        made = git(root, 'worktree', 'add', path, branch, extra_env=SKIP_LFS)
        notes.append(f'attached existing branch {branch} (left with no worktree)')
    else:
        made = git(root, 'worktree', 'add', '-b', branch, path, 'HEAD', extra_env=SKIP_LFS)
    if made.returncode != 0:
        raise Refused(f'git worktree add {path} failed: {made.stderr.strip()}')
    if has_lfs_paths(root):
        notes.append(LFS_NOTE)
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
        sys.stderr.write(f'Sinter worktree-create: {refusal}\n')
        return 1
    except Exception as error:  # anything else: still no path, so still a failure Claude Code reports
        sys.stderr.write(f'Sinter worktree-create: {type(error).__name__}: {error}\n')
        return 1
    for note in notes:
        sys.stderr.write(f'Sinter worktree-create: warning: {note}\n')
    sys.stdout.buffer.write(path.encode('utf-8'))  # the path alone: Claude Code reads stdout whole
    sys.stdout.buffer.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
