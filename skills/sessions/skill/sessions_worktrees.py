"""worktrees (CIDE #22): the agent worktrees the Agent tool's `isolation: "worktree"` leaves in a repository
(`.claude/worktrees/agent-<id>`, branch `worktree-agent-<id>`), each with a verdict; `--clean` removes the ones whose
agent is done and whose work is on the main branch. The harness removes an agent's worktree only when it is unchanged,
so one holding commits stays, with its build folder, until someone removes it (a Rust project 2026-10-28: 22, 114 GiB).

Removable = not locked (Claude Code's own agent lock aside, j185: its process ended, or the tree named, clean and with
no commits of its own; --clean unlocks it first), on its own branch, no uncommitted change, every commit its branch or its HEAD ever held (the
reflogs: commits reset away or made on a detached HEAD too; an amend's replaced commit excepted) on the main branch
(`git cherry`: merged or cherry-picked; a squash of several commits does not match them, and a merge commit not on the
main branch cannot be judged: kept), and its agent done: named by the controller (`--clean agent-<id>`, its task
closed) or idle a day. A builder resumed for review fixes works on in the same worktree after its first commits merge,
so recent activity keeps an unnamed one, except one holding BIG_BUILD or more of build output: its commits merged and
nothing there written for QUIET_HOURS, it goes without the day's wait (owner 2026-12-17: ~200 GB of leftovers filled a disk in a day). Everything else is kept and reported, never deleted. Agent branches whose
worktree is gone are listed, never deleted. The full listing gives each tree's size on disk and their total (j188: an
asset-heavy repo's two trees held 28.6 GB unseen), then every other worktree of the repository with its size and state
(Codex's, a person's: never removed here); --brief walks no folder. Run from a workspace board root (j232,
design D3), it covers every repository below holding `.claude/worktrees`, each under its relative path. Part of
sessions.py, one module per area (j207)."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from pathlib import Path

import git_start
from sessions_agreement import WORKSPACE, agreement_style
from sessions_base import (AGREEMENT, Refusal, State, _out_of_view, _record_data, config_root, process_state,
                           this_machine_stamp)
from sessions_worktrees_remove import remove_worktree

STALE_HOURS = 24  # idle this long, an agent worktree's agent is done (issue #22: "older than a day")
MAX_AGENT_WORKTREES = 5  # more at once than parallel work needs: piling up
AGENT_FOLDER = ('.claude', 'worktrees')  # where the Agent tool puts them, under the main tree
AGENT_PREFIX = 'agent-'
BRANCH_PREFIX = 'worktree-'  # the Agent tool's branch for folder NAME: worktree-NAME
NAMES_SHOWN = 3  # names a brief line lists before "..."
# Keeps a user's status.showUntrackedFiles=no from hiding untracked files from the check before a removal (review
# B-1), and a core.fsmonitor script from answering that nothing changed.
HONEST_STATUS = ('-c', 'status.showUntrackedFiles=normal', '-c', 'core.fsmonitor=false', '-c', 'core.quotepath=false')
# Verbs no worktree is asked by path: they run in the project's main tree, whose config and hooks are the user's own.
IN_MAIN = frozenset(('branch', 'cherry', 'merge-tree', 'worktree'))
NO_HOOKS = ('-c', f'core.hooksPath={git_start.NOWHERE}')  # a clean may run with no person asking for it
FILES_SHOWN = 20  # ignored paths a named clean lists before "..."
MB = 1024 * 1024
# Build output at which a merged tree waits no day: a build tree holds 5 GiB on average (2026-10-28: 22, 114 GiB), a
# script project's caches a few MB, so 1 GiB tells them apart.
BIG_BUILD = 1024 * MB
QUIET_HOURS = 1  # such a tree written to since (git or build output) may hold a resumed builder: no lock says so
SETTINGS_OF_ITS_OWN = ('cannot look inside: this repository gives its worktrees settings of their own '
                       '(extensions.worktreeConfig, left on by git sparse-checkout). `git sparse-checkout disable` in '
                       'each that uses it, `git config --unset extensions.worktreeConfig`, delete each '
                       '.git/worktrees/<name>/config.worktree, then `sessions.py worktrees --clean`')
REFLOG_STAMP = re.compile(r'@\{(\d+)\}')
COMMIT_ID = re.compile('[0-9a-f]{40}|[0-9a-f]{64}')
# Ignored content a removal deletes unlisted: an ignored folder with one of these names, or a file with one of these
# suffixes, is build output or a cache (regenerated). Any other ignored file (a report or evidence under Sinter's ignored
# docs/, temp/) keeps the tree from a bulk clean; a clean naming the tree lists it and removes it.
BUILD_FOLDERS = frozenset({'target', 'build', 'dist', 'out', 'bin', 'obj', 'node_modules', '__pycache__',
                           '.pytest_cache', '.mypy_cache', '.ruff_cache', '.venv', 'venv', '.tox', '.gradle', '.cache',
                           'binaries', 'intermediate', 'deriveddatacache'})
BUILD_SUFFIXES = ('.pyc', '.pyo', '.o', '.obj', '.pdb')
# Claude Code's own lock (2.1.332): `claude agent agent-<id> (pid N[ start T])`. It locks before its isolation check and
# never unlocks when the check refuses (j185), so a refused agent leaves a locked, untouched tree behind.
CLAUDE_LOCK = re.compile(r'claude agent\b.*?\(pid (\d{1,10})\b')


def owner_in_view(pid: int, env: Mapping[str, str] | None = None, stamp: str | None = None) -> bool:
    """Whether this process sees the PID namespace of the Claude Code process that took a lock (sessions_base's
    out-of-view rule, CIDE #5). Not inside the Bash sandbox (SANDBOX_RUNTIME=1: its own namespace, every host pid reads
    ended); not when a session record of this machine is from another namespace (this process is elsewhere); not when
    the owner's own record carries another stamp. Tests replace it."""
    env = os.environ if env is None else env
    if env.get('SANDBOX_RUNTIME') == '1':
        return False
    root = config_root(env)
    stamp = this_machine_stamp(root, env)[0] if stamp is None else stamp
    for path in (root / 'sessions').glob('*.json'):
        data = _record_data(path)
        domain = data.get('pidDomain') if data is not None else None
        if data is None or not isinstance(domain, str) or domain.casefold() == stamp.casefold():
            continue
        if _out_of_view(domain, stamp) or int(data['pid']) == pid:
            return False
    return True


def owner_running(pid: int) -> bool:
    """Whether the process that took a Claude agent lock still runs. Anything short of a sure 'gone' counts as running:
    a reused pid keeps a lock, never frees one; a pid this process cannot see (owner_in_view) too. Tests replace it."""
    try:
        return not owner_in_view(pid) or process_state(pid, None) is not State.GONE
    except Exception:  # ctypes or the OS could not answer: keep the lock
        return True


@dataclass
class AgentWorktree:
    path: Path
    branch: str | None
    locked: bool
    gone: bool  # git lists it as prunable: its folder no longer exists
    named: bool = False  # the controller named it: its agent is done, recent activity no reason to keep it
    active: float | None = None  # unix time of its last git activity: branch reflog, its own index and HEAD
    unmerged: int = 0  # commits on its branch not on the main branch (`git cherry` +)
    rewound: int = 0  # commits reset away from its branch and not on the main branch either
    dirty: int = 0  # `git status --porcelain` lines: uncommitted changes, untracked files
    ignored: list[str] = field(default_factory=list)  # ignored top-level names (`target/`): removal deletes them
    ignored_paths: list[str] = field(default_factory=list)  # every ignored status entry at the scan (the re-read compares)
    loose: list[str] = field(default_factory=list)  # ignored entries that are not build output: a bulk clean keeps it
    loose_size: tuple[int, int] | None = None  # (files, bytes) of `loose`, measured for a named tree only
    big_build: int = 0  # bytes of build output when that is BIG_BUILD or more and its own commits are merged; else 0
    reasons: list[str] = field(default_factory=list)  # why it is kept whoever asks; empty = merged and clean
    outcome: str = ''  # what --clean did
    lock_reason: str = ''  # git's lock reason, when locked
    lock_note: str = ''  # why --clean may unlock it first (a Claude agent lock it frees); '' = it never unlocks it
    owner_live: bool = False  # that lock's process still runs: freed only because named, clean, no commits of its own

    @property
    def name(self) -> str:
        return self.path.name

    def idle_hours(self, now: float) -> float | None:
        return None if self.active is None else max(0.0, (now - self.active) / 3600)

    def waiting(self, now: float) -> bool:
        """Merged and clean, but active in the last day and not named: its agent may be resumed. Big build output ends
        the wait."""
        idle = self.idle_hours(now)
        return not self.reasons and not self.named and not self.big_build and (idle is None or idle < STALE_HOURS)

    def removable(self, now: float) -> bool:
        return not self.reasons and not self.waiting(now) and (self.named or not self.loose)

    def held_by_files(self, now: float) -> bool:
        """Merged, clean, its agent done by the clock, but ignored files that are not build output keep it from a bulk
        clean: `--clean NAME` removes it with them."""
        return not self.reasons and not self.waiting(now) and not self.named and bool(self.loose)


def _git(cwd: Path | git_start.Tree, *args: str,
         env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """returncode -1 with the reason: git was not started, a Tree with no plain record included (cannot tell, never
    clean). A worktree comes as a Tree wherever git could run what its folder names (status, reflog). `worktree remove
    --force` in the main tree is judged by the record of the folder it names. No time limit: a removal is never killed
    half done."""
    tree, folder = (cwd, cwd.folder) if isinstance(cwd, git_start.Tree) else (None, cwd)
    if args[:3] == ('worktree', 'remove', '--force'):
        tree = git_start.Tree(folder, args[3])
    try:
        ran = git_start.git(folder, *args, seconds=None, env=env, tree=tree,
                            own=tree is None and _verb(args) in IN_MAIN)
    except OSError as error:  # no git, or a command line too long (Windows: a reflog of ~800 shas): that tree's reason
        return subprocess.CompletedProcess(['git', *args], -1, '', str(error))
    return subprocess.CompletedProcess(ran.args, ran.returncode, _text(ran.stdout), _text(ran.stderr))


def _verb(args: Sequence[str]) -> str:
    at = 0
    while args[at].startswith('-'):
        at += 2 if args[at] == '-c' else 1
    return args[at]


def _text(raw: bytes) -> str:
    return raw.decode('utf-8', 'replace').replace('\r\n', '\n').replace('\r', '\n')


def _blocks(porcelain: str) -> list[dict[str, str]]:
    """`git worktree list --porcelain`: one dict per worktree, the main tree first."""
    blocks: list[dict[str, str]] = []
    block: dict[str, str] = {}
    for line in porcelain.splitlines() + ['']:
        if not line:
            if block:
                blocks.append(block)
            block = {}
            continue
        key, _, value = line.partition(' ')
        block[key] = value
    return blocks


def _short(ref: str | None) -> str | None:
    return ref[len('refs/heads/'):] if ref and ref.startswith('refs/heads/') else ref


def _plural(count: int, word: str) -> str:
    return f'{count} {word}' if count == 1 else f'{count} {word}s'


def _hours(hours: float) -> str:
    return f'{hours:.0f} h' if hours < 48 else f'{hours / 24:.0f} days'


def _folder_name(name: str) -> str:
    """A name the controller gives: the folder name, the agent id, or the worktree's path."""
    base = Path(name).name
    return base if base.startswith(AGENT_PREFIX) else AGENT_PREFIX + base


def _failed(ran: subprocess.CompletedProcess, what: str) -> str:
    return f'{what} failed ({ran.stderr.strip()[:120]}): look by hand'


def _unquote(path: str) -> str:
    """A porcelain path: git quotes one with unusual characters."""
    return path[1:-1] if len(path) > 1 and path.startswith('"') and path.endswith('"') else path


def _top(path: str) -> str:
    head, slash, _ = path.partition('/')
    return head + slash


def _is_build(path: str) -> bool:
    """A status entry is judged by its own name: a folder git shows collapsed (`target/`, `pkg/__pycache__/`) by its
    last component, a file by its suffix. A file under a folder that merely sounds like build output (`tools/out/x.log`)
    is not."""
    name = path.rstrip('/').rsplit('/', 1)[-1].lower()
    return (path.endswith('/') and name in BUILD_FOLDERS) or name.endswith(BUILD_SUFFIXES)


def _entry_is_link(entry: os.DirEntry[str]) -> bool:
    """A symlink or a junction (os.path.islink says False for a junction, so os.walk went through it: j188 review)."""
    if entry.is_symlink():
        return True
    if sys.version_info >= (3, 12):
        return entry.is_junction()
    attributes = getattr(entry.stat(follow_symlinks=False), 'st_file_attributes', 0)
    return entry.is_dir(follow_symlinks=False) and bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _path_is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    if sys.version_info >= (3, 12):
        return os.path.isjunction(path)
    try:
        attributes = getattr(path.lstat(), 'st_file_attributes', 0)
    except OSError:
        return False
    return path.is_dir() and bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _walk(top: Path) -> tuple[int, int]:
    return _walk_newest(top)[:2]


def _walk_newest(top: Path) -> tuple[int, int, float]:
    """(files, bytes, newest file time) under folder `top`, from the folder reads' own data (Windows: no call per file). A symlink
    or junction is neither followed nor counted (pnpm's junctions: files twice; one to an outside store: all of it)."""
    files = size = 0
    newest = 0.0
    folders = [str(top)]
    while folders:
        try:
            with os.scandir(folders.pop()) as entries:
                for entry in entries:
                    try:
                        if _entry_is_link(entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            folders.append(entry.path)
                        else:
                            found = entry.stat(follow_symlinks=False)
                            size += found.st_size
                            newest = max(newest, found.st_mtime)
                            files += 1
                    except OSError:
                        pass
        except OSError:
            pass
    return files, size, newest


def _measure(root: Path, paths: Sequence[str]) -> tuple[int, int]:
    """(files, bytes) under the ignored entries `paths`; what cannot be read counts for nothing. An entry that is itself
    a link counts as one file of the link's own size, never followed."""
    files = size = 0
    for path in paths:
        target = root / path
        if target.is_dir() and not _path_is_link(target):
            walked_files, walked_size = _walk(target)
            files += walked_files
            size += walked_size
        else:
            try:
                size += target.lstat().st_size
                files += 1
            except OSError:
                pass
    return files, size


def _megabytes(size: int) -> str:
    return f'{size / MB:,.1f} MB' if size < 10 * MB else f'{size / MB:,.0f} MB'


def _size_on_disk(tree: AgentWorktree) -> int:
    """Bytes of the whole tree folder (its `.git` is a small file; links not followed); 0 once it is gone."""
    return _measure(tree.path, ['.'])[1]


def _status(main: Path, path: Path) -> tuple[int, list[str]]:
    """(uncommitted, ignored entries) of a worktree; (-1, []) when git failed or cannot tell: a clean status says
    nothing of edits inside a submodule."""
    dirty, ignored = _plain_status(main, path)
    return (-1, []) if dirty == 0 and _holds_another(main, path) else (dirty, ignored)


def _holds_another(main: Path, path: Path) -> bool:
    try:
        return git_start.holds_another(git_start.Tree(main, path))
    except (OSError, subprocess.TimeoutExpired):  # cannot tell
        return True


def _plain_status(main: Path, path: Path) -> tuple[int, list[str]]:
    """_status, submodules unseen; by the main tree's record of the worktree. No index rewrite (resets the idle clock);
    modes explicit, so no user config (status.showUntrackedFiles=no) hides what a removal deletes (j548 review B-1)."""
    if not _leads_to_record(main, path):
        return -1, []
    status = _git(git_start.Tree(main, path), *HONEST_STATUS, '--no-optional-locks', 'status', '--porcelain',
                  '--ignored', '-unormal')
    if status.returncode != 0:
        return -1, []
    ignored = [_unquote(line[3:]) for line in status.stdout.splitlines() if line.startswith('!! ')]
    return len(status.stdout.splitlines()) - len(ignored), ignored


def has_own_config(tree: git_start.Tree) -> bool:
    """Its record still holds the file git sparse-checkout wrote: git_start reads no such tree, the setting off or on."""
    try:
        return os.path.lexists(os.path.join(tree.record(), 'config.worktree'))
    except OSError:
        return False


def cannot_tell(main: Path, path: Path) -> str:
    """The words for a status of -1, its lasting cause named: one `git sparse-checkout` leaves the setting on."""
    try:
        git_start.Tree(main, path).place()
    except git_start.NoRecord as error:
        is_set_apart = 'worktreeConfig' in str(error) or has_own_config(git_start.Tree(main, path))
        return SETTINGS_OF_ITS_OWN if is_set_apart else f'cannot look inside: {error}'
    except OSError:
        return 'git status failed'
    if not _leads_to_record(main, path):
        return 'cannot look inside: its .git leads elsewhere than the main tree says'
    return 'cannot look inside the submodule it holds' if _holds_another(main, path) else 'git status failed'


def _last_look(main: Path, path: Path) -> subprocess.CompletedProcess[str] | None:
    """None: clean. Else a removal that did not start, and why. Asked directly before each `worktree remove --force`:
    without --force git would look itself, but by the folder's own word, and run what that names. A submodule: the
    forced removal itself refuses it (git_start)."""
    dirty, _ = _plain_status(main, path)
    if dirty == 0:
        return None
    said = cannot_tell(main, path) if dirty < 0 else 'it contains modified or untracked files'
    return subprocess.CompletedProcess([], -1, '', said)


def _taken(main: Path, path: Path) -> subprocess.CompletedProcess[str]:
    """The removal of a tree judged clean: looked at once more, its links taken away, then git."""
    return _last_look(main, path) or remove_worktree(partial(_git, main), path, '--force')


def _listed(names: Sequence[str]) -> str:
    return ', '.join(names[:NAMES_SHOWN]) + (', ...' if len(names) > NAMES_SHOWN else '')


def _cherry(main: Path, into: str, head: str) -> set[str] | None:
    """Commits of `head` whose change is not on branch `into` (`git cherry` +), or None when git failed. Full ref
    names: a tag called like the branch must not stand in for it."""
    ran = _git(main, 'cherry', f'refs/heads/{into}', head)
    if ran.returncode != 0:
        return None
    return {line[2:].strip() for line in ran.stdout.splitlines() if line.startswith('+')}


Entry = tuple[str, float | None, str]  # a reflog line: sha, unix time, what moved it ("commit (amend): ...")


def _reflog(cwd: Path | git_start.Tree, ref: str) -> list[Entry] | None:
    """A reflog, newest first; None when git cannot read one, it is empty, or a line of it does not begin with a commit:
    callers hand these to git as arguments, and whoever writes in `.git` writes the lines."""
    ran = _git(cwd, 'reflog', 'show', '--format=%H %gd %gs', '--date=unix', ref)
    if ran.returncode != 0:
        return None
    entries = []
    for line in ran.stdout.removesuffix('\n').split('\n'):  # splitlines also cuts at U+2028 and the like in a subject
        sha, _, rest = line.partition(' ')
        if not COMMIT_ID.fullmatch(sha):
            return None
        label, _, subject = rest.partition(' ')
        found = REFLOG_STAMP.search(label)
        entries.append((sha, float(found.group(1)) if found else None, subject))
    return entries or None


def _head_log(main: Path, path: Path) -> list[Entry] | None:
    """A worktree's own HEAD reflog, by the main tree's record."""
    return _reflog(git_start.Tree(main, path), 'HEAD')


def _amended(entries: list[Entry]) -> set[str]:
    """Commits an amend replaced, by intent: the entry just older than each `commit (amend)` one."""
    return {entries[index + 1][0] for index, (_, _, subject) in enumerate(entries[:-1])
            if subject.startswith('commit (amend)')}


def _history(main: Path, into: str, branch: str,
             head_log: list[Entry] | None) -> tuple[int, int, list[float], list[str]]:
    """Commits on `branch` not on `into`; commits its reflog or its worktree's HEAD log held that are on neither (reset
    away, made on a detached HEAD; an amend's replaced commit excepted); the logs' times; and reasons to keep it the
    counts do not give (a merge commit not on `into`, which git cherry cannot judge; git could not tell).
    `head_log`: None = it could not be read, and the removal would delete commits no branch holds."""
    tip = f'refs/heads/{branch}'
    log = _reflog(main, tip)
    if log is None:
        return 0, 0, [], ['no branch history (reflog): look by hand']
    if head_log is None:
        return 0, 0, [], ['no HEAD history (reflog) in it: look by hand']
    logs = log + head_log
    stamps = [stamp for _, stamp, _ in logs if stamp is not None]
    amended = _amended(log) | _amended(head_log)
    shas = [sha for sha in dict.fromkeys(sha for sha, _, _ in logs) if sha not in amended]
    revs = [tip, *shas, '--not', f'refs/heads/{into}']
    left = _git(main, 'rev-list', '--count', *revs)
    if left.returncode != 0:
        return 0, 0, stamps, [_failed(left, 'git rev-list')]
    if left.stdout.strip() == '0':
        return 0, 0, stamps, []  # every commit it ever held is on `into` itself: merged or fast-forwarded
    merges = _git(main, 'rev-list', '--count', '--merges', *revs)
    if merges.returncode != 0:
        return 0, 0, stamps, [_failed(merges, 'git rev-list')]
    reasons = [f"{_plural(int(merges.stdout), 'merge commit')} not on {into}: look by hand"] \
        if merges.stdout.strip() != '0' else []
    resolved = _git(main, 'rev-parse', '--verify', '--quiet', tip)
    heads = _git(main, 'merge-base', '--independent', tip, *shas)
    if resolved.returncode != 0 or heads.returncode != 0:
        return 0, 0, stamps, [_failed(heads if resolved.returncode == 0 else resolved, 'git merge-base')]
    unmerged = _cherry(main, into, tip)
    if unmerged is None:
        return 0, 0, stamps, reasons + ['git cherry failed: look by hand']
    rewound: set[str] = set()
    for head in heads.stdout.split():
        if head == resolved.stdout.strip():
            continue
        lost = _cherry(main, into, head)  # a logged commit the tip no longer reaches: reset away or made detached
        if lost is None:
            return len(unmerged), 0, stamps, reasons + ['git cherry failed: look by hand']
        rewound |= lost - unmerged
    return len(unmerged), len(rewound), stamps, reasons


def _admin_folder(path: Path) -> Path | None:
    """Where the worktree's own `.git` file leads."""
    try:
        pointer = (path / '.git').read_text(encoding='utf-8', errors='surrogateescape').strip()
    except OSError:
        return None
    return path / pointer[len('gitdir:'):].strip() if pointer.startswith('gitdir:') else None


def _leads_to_record(main: Path, path: Path) -> bool:
    """The status is asked by the main tree's record: a repository made in the folder since, or a `.git` file leading to
    another, would go unseen in it."""
    admin = _admin_folder(path)
    try:
        return admin is not None and _real(admin) == _real(git_start.Tree(main, path).record())
    except git_start.NoRecord:
        return False


def _real(path: Path | str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _admin_stamps(path: Path) -> list[float]:
    """When git last touched the worktree's own files (index, HEAD, logs/HEAD): add, commit, reset, checkout."""
    admin = _admin_folder(path)
    if admin is None:
        return []
    stamps = []
    for part in ('index', 'HEAD', 'logs/HEAD'):
        try:
            stamps.append((admin / part).stat().st_mtime)
        except OSError:
            pass
    return stamps


def scan(cwd: Path, now: float, into: str | None = None,
         names: Sequence[str] = (), sizes: bool = False) -> tuple[Path, str, list[AgentWorktree], set[str]]:
    """The main tree, the branch agents' work goes to (`into`, default the main tree's), its agent worktrees (only the
    `names` given, if any), each with the reasons it is kept, and every branch checked out anywhere. `sizes`: measure build output too
    (walks folders: never for --brief)."""
    listed = _git(cwd, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        raise Refusal(f'{cwd.as_posix()} is not in a git repository: run worktrees from the project.')
    blocks = _blocks(listed.stdout)
    main = Path(blocks[0]['worktree'])
    into = into or _short(blocks[0].get('branch'))
    if not into:
        raise Refusal("The main tree is not on a branch: pass --into BRANCH, the branch agents' work goes to.")
    if _git(main, 'rev-parse', '--verify', '--quiet', f'refs/heads/{into}').returncode != 0:
        raise Refusal(f'No branch {into} here: pass --into BRANCH.')
    folder = main.joinpath(*AGENT_FOLDER).resolve()
    wanted = {_folder_name(name) for name in names}
    candidates = []
    for block in blocks[1:]:
        path = Path(block['worktree'])
        if path.resolve().parent != folder or not path.name.startswith(AGENT_PREFIX):
            continue  # a worktree of someone's own: never this command's
        if wanted and path.name not in wanted:
            continue
        candidates.append(AgentWorktree(path, _short(block.get('branch')), 'locked' in block, 'prunable' in block,
                                        named=path.name in wanted, lock_reason=block.get('locked', '')))
    missing = wanted - {tree.name for tree in candidates}
    if missing:
        raise Refusal(f"No agent worktree {', '.join(sorted(missing))} here: `worktrees` lists them.")
    checked_out = {branch for block in blocks if (branch := _short(block.get('branch')))}
    trees = [_judge(main, into, tree) for tree in candidates]
    for tree in trees if sizes else []:
        tree.big_build = _merged_build(main, tree, now)
    return main, into, trees, checked_out


def _merged_build(main: Path, tree: AgentWorktree, now: float) -> int:
    """`big_build` of a judged tree. 0 unless the agent made a commit there (a fast-forward to the main branch is none:
    it may be building its first) and neither git nor a build wrote there in the last QUIET_HOURS."""
    if tree.reasons or tree.named:
        return 0
    log = (_reflog(main, f'refs/heads/{tree.branch}') or []) + (_head_log(main, tree.path) or [])
    if not any(subject.startswith('commit') for _, _, subject in log):
        return 0
    size, newest = 0, max([stamp for _, stamp, _ in log if stamp is not None] + _admin_stamps(tree.path), default=now)
    for entry in tree.ignored_paths:
        if _is_build(entry):
            _, entry_size, entry_newest = _walk_newest(tree.path / entry)
            size, newest = size + entry_size, max(newest, entry_newest)
    return size if size >= BIG_BUILD and now - newest >= QUIET_HOURS * 3600 else 0


def _judge(main: Path, into: str, tree: AgentWorktree) -> AgentWorktree:
    own = BRANCH_PREFIX + tree.name
    stamps: list[float] = []
    if tree.gone:
        tree.reasons.append("folder gone (--clean removes git's entry for it; the branch stays)")
    live_owner = _judge_lock(tree) if tree.locked else None
    if tree.branch is None:
        tree.reasons.append('no branch (detached HEAD)')
    elif tree.branch != own:
        tree.reasons.append(f'on branch {tree.branch}, not its own ({own}): look by hand')
    elif own == into:
        tree.reasons.append(f'its branch {own} is the one work goes to (--into): look by hand')
    else:
        head_log = [] if tree.gone else _head_log(main, tree.path)  # its own HEAD: detached commits live there
        tree.unmerged, tree.rewound, stamps, kept = _history(main, into, own, head_log)
        tree.reasons += kept
    if not tree.gone:
        stamps += _admin_stamps(tree.path)
        tree.dirty, tree.ignored_paths = _status(main, tree.path)  # after the idle clock above is read
        tree.ignored = list(dict.fromkeys(_top(path) for path in tree.ignored_paths))
        tree.loose = [path for path in tree.ignored_paths if not _is_build(path)]
    tree.active = max(stamps, default=None)
    if tree.dirty < 0:
        tree.reasons.append(f'{cannot_tell(main, tree.path)}: look by hand')
    elif tree.dirty:
        tree.reasons.append(_plural(tree.dirty, 'uncommitted change'))
    if tree.unmerged:
        tree.reasons.append(f"{_plural(tree.unmerged, 'commit')} not on {into}")
    if tree.rewound:
        tree.reasons.append(f"{_plural(tree.rewound, 'commit')} no longer on its branch (reset away or made on a "
                            f'detached HEAD), not on {into}: look by hand')
    if not tree.gone and not tree.reasons:  # only a tree that may go: this reads all of it
        from sessions_worktrees_holds import loose_entries, unseen_work  # call time: it imports this file
        tree.reasons += unseen_work(main, tree.path)
        tree.loose = loose_entries(tree.path, tree.ignored_paths)
    if tree.loose and tree.named:
        tree.loose_size = _measure(tree.path, tree.loose)
    if live_owner is not None:  # named, its lock's process running: freed only when the agent left nothing there
        if tree.reasons or tree.loose or _own_commits(main, tree) != 0:
            tree.reasons.insert(0, f'locked by live pid {live_owner} (a named one is unlocked only when clean, with '
                                   'no commits of its own)')
        else:
            tree.owner_live = True
            tree.lock_note = f'locked by live pid {live_owner}, but named, clean, no commits of its own'
    return tree


def _lock_owner(reason: str) -> int | None:
    """The pid in Claude Code's own lock reason (CLAUDE_LOCK), else None: any other lock is someone's on purpose."""
    found = CLAUDE_LOCK.match(reason)
    pid = int(found.group(1)) if found else 0
    return pid if 0 < pid < 2 ** 31 else None


def _judge_lock(tree: AgentWorktree) -> int | None:
    """A lock keeps the tree, except Claude Code's own whose process has ended: --clean unlocks that one first. A live
    one's pid comes back for a named tree, judged once the rest is known; unnamed, it keeps the tree."""
    owner = _lock_owner(tree.lock_reason)
    if owner is None:
        tree.reasons.append('locked')
    elif not owner_running(owner):
        tree.lock_note = f'locked by pid {owner}, which has ended'
    elif tree.named:
        return owner
    else:
        tree.reasons.append(f'locked by live pid {owner}')
    return None


def _own_commits(main: Path, tree: AgentWorktree) -> int | None:
    """Commits its branch or its HEAD ever held beyond the commit the branch was made from (the branch reflog's oldest
    entry): 0 = the agent never committed, merged or not. None when git cannot tell."""
    tip = f'refs/heads/{tree.branch}'
    log = _reflog(main, tip)
    head_log = _head_log(main, tree.path)
    if log is None or head_log is None:
        return None
    logs = log + head_log
    shas = list(dict.fromkeys(sha for sha, _, _ in logs))
    ran = _git(main, 'rev-list', '--count', tip, *shas, '--not', log[-1][0])
    return int(ran.stdout) if ran.returncode == 0 and ran.stdout.strip().isdigit() else None


def _changed_since_scan(main: Path, into: str, tree: AgentWorktree) -> str:
    """What differs from the scan's verdict, read again just before git removes the tree (removal deletes its HEAD log
    and its ignored files): a commit now unmerged or reset away (a detached HEAD's included), an uncommitted change, an
    ignored entry that was not there. '' = nothing."""
    unmerged, rewound, _, kept = _history(main, into, BRANCH_PREFIX + tree.name, _head_log(main, tree.path))
    dirty, ignored = _status(main, tree.path)
    found = kept + ([f"{_plural(unmerged, 'commit')} not on {into}"] if unmerged else []) +         ([f"{_plural(rewound, 'commit')} no longer on its branch, not on {into}"] if rewound else [])
    if dirty != tree.dirty:
        found.append(cannot_tell(main, tree.path) if dirty < 0 else 'uncommitted changes')
    elif set(ignored) != set(tree.ignored_paths):
        found.append(f'ignored files: {_listed(sorted(set(ignored) ^ set(tree.ignored_paths)))}')
    return '; '.join(found)


def clean_judged(main: Path, into: str, trees: list[AgentWorktree], now: float) -> None:
    """Removes each removable tree, then its own branch, and git's entry alone for an agent tree whose folder is gone
    (never `git worktree prune`: it drops the entries of the user's own worktrees on a drive not mounted now). A
    refusal from git keeps both and says why. A tree is judged again just before git removes it (a change since the
    scan keeps it), and its branch after: unmerged now -> kept, the outcome says so. A bulk clean keeps a tree holding
    ignored files that are not build output; a named one removes it after listing them. One --force, after _last_look:
    git still refuses a locked tree. Not atomic: on Windows a file a program holds stops it partway."""
    from sessions_worktrees_holds import loose_entries, unseen_work  # call time: it imports this file
    from sessions_worktrees_record import entry_holds
    for tree in trees:
        if tree.gone and not tree.locked and not tree.path.exists():
            if held := entry_holds(main, tree.path):
                tree.outcome = f"folder gone, git's entry kept: {'; '.join(held)}"
                continue
            dropped = remove_worktree(partial(_git, main), tree.path)  # folder missing: removes the entry only
            tree.outcome = "folder gone: git's entry removed, branch kept" if dropped.returncode == 0 else \
                f"folder gone; removing git's entry failed: {dropped.stderr.strip()[:120]}"
            continue
        if not tree.removable(now) or tree.branch != BRANCH_PREFIX + tree.name:
            continue  # its own branch only, whatever the verdict said
        changed = _changed_since_scan(main, into, tree)
        if tree.owner_live and not changed and _own_commits(main, tree) != 0:
            changed = 'commits of its own'
        if tree.big_build and not changed and not _merged_build(main, tree, now):
            changed = 'in use again'
        if changed:
            tree.reasons.append(f'changed since the scan: {changed}')
            continue
        if unseen := unseen_work(main, tree.path):
            tree.reasons += unseen
            continue
        if tree.loose != (loose := loose_entries(tree.path, tree.ignored_paths)):
            tree.reasons.append(f'changed since the scan: a repository in {_listed(loose)}')
            continue
        if tree.locked:  # only a Claude agent lock --clean frees gets here (lock_note; removable() keeps the rest)
            if not tree.lock_note:
                continue
            unlocked = _git(main, 'worktree', 'unlock', str(tree.path))
            if unlocked.returncode != 0:
                tree.reasons.append(_failed(unlocked, 'git worktree unlock'))
                continue
        if tree.loose:  # only a named tree gets here with these (removable()): say what goes, before it goes
            files, size = _measure(tree.path, tree.loose)
            print(f"  ignored files deleted with {tree.name}: {_plural(files, 'file')}, {_plural(size, 'byte')}")
            for path in tree.loose[:FILES_SHOWN]:
                print(f'    {path}')
            if len(tree.loose) > FILES_SHOWN:
                print(f'    ... {len(tree.loose) - FILES_SHOWN} more')
        removed = _taken(main, tree.path)
        if removed.returncode != 0:
            if tree.locked:  # the lock back as it was: a kept tree is left as found
                relocked = _git(main, 'worktree', 'lock', '--reason', tree.lock_reason, str(tree.path))
                if relocked.returncode != 0:
                    tree.reasons.append(f'its lock is gone: git worktree lock failed ({relocked.stderr.strip()[:120]}); '
                                        f'lock it again by hand (reason: {tree.lock_reason})')
            why = f'git worktree remove failed ({removed.stderr.strip()[:160]})'
            if removed.returncode == -1 or (tree.path / '.git').is_file() and _status(main, tree.path)[0] == 0:
                tree.reasons.append(f'{why}: look by hand')  # not started, or git refused before it deleted anything
                continue
            tree.reasons.append(
                f'{why}; if a program holds a file there, the folder may be partly deleted: close it, delete the '
                f'folder {tree.path.as_posix()}, then git branch -D {tree.branch} (its work is on {into})')
            continue
        removed_text = f'removed (ignored content deleted: {_listed(tree.ignored)})' if tree.ignored else 'removed'
        removed_text += f'; {tree.lock_note}: unlocked first' if tree.locked else ''
        # read again: a commit made after the scan (an agent still finishing) is on the branch alone now
        unmerged, rewound, _, kept = _history(main, into, tree.branch, [])
        if unmerged or rewound or kept:
            state = kept + ([f"{_plural(unmerged, 'commit')} not on {into}"] if unmerged else []) + \
                ([f"{_plural(rewound, 'commit')} no longer on it, not on {into}"] if rewound else [])
            tree.outcome = f"{removed_text}; branch kept: {'; '.join(state)}"
            continue
        deleted = _git(main, *NO_HOOKS, 'branch', '-D', tree.branch)  # -D: a cherry-picked branch is not an ancestor
        tree.outcome = removed_text if deleted.returncode == 0 else \
            f'{removed_text}; branch delete failed: {deleted.stderr.strip()[:120]}'


def _orphans(main: Path, into: str, checked_out: set[str]) -> list[str]:
    """Agent branches no worktree holds, each with its state; never deleted here."""
    refs = _git(main, 'for-each-ref', '--format=%(refname)', f'refs/heads/{BRANCH_PREFIX}{AGENT_PREFIX}*')
    found = []
    for ref in refs.stdout.split():
        branch = _short(ref) or ref
        if branch in checked_out:
            continue
        unmerged, rewound, _, kept = _history(main, into, branch, [])
        state = kept + ([f"{_plural(unmerged, 'commit')} not on {into}"] if unmerged else []) + \
            ([f"{_plural(rewound, 'commit')} no longer on it, not on {into}"] if rewound else [])
        found.append(f"{branch} {'; '.join(state) or 'merged'}")
    return found


def _command() -> str:
    python = 'python' if sys.platform == 'win32' else 'python3'
    return f'{python} {Path(__file__).with_name("sessions.py").as_posix()}'


def _names(trees: list[AgentWorktree]) -> str:
    shown = ', '.join(tree.name for tree in trees[:NAMES_SHOWN])
    return shown + (', ...' if len(trees) > NAMES_SHOWN else '')


def brief_line(trees: list[AgentWorktree], now: float) -> str:
    """One line when agent worktrees need attention (removable, nothing unmerged but recent, kept a day, or too many),
    else ''."""
    removable = [tree for tree in trees if tree.removable(now)]
    waiting = [tree for tree in trees if tree.waiting(now)]
    stale = [tree for tree in trees if (tree.reasons or tree.held_by_files(now)) and
             (tree.idle_hours(now) or 0) >= STALE_HOURS]
    parts = ([f'{len(removable)} removable now'] if removable else []) + \
        ([f'{len(waiting)} with nothing unmerged, active in the last day: {_names(waiting)}'] if waiting else []) + \
        ([f'{len(stale)} kept, idle over {STALE_HOURS} h'] if stale else []) + \
        ([f'more than {MAX_AGENT_WORKTREES}'] if len(trees) > MAX_AGENT_WORKTREES else [])
    if not parts:
        return ''
    return (f"Agent worktrees here: {len(trees)} ({'; '.join(parts)}). {_command()} worktrees --clean NAME removes "
            f"one once its agent is done and its work is on the main branch; bare --clean, those idle a day, or "
            f"an hour with {BIG_BUILD // (1024 * MB)} GB or more of build output; it "
            f"reports the rest (CIDE #22).")


def _verdict(tree: AgentWorktree, now: float) -> str:
    if tree.outcome:
        return tree.outcome
    if tree.reasons:
        return 'kept: ' + '; '.join(tree.reasons)
    text = _open_verdict(tree, now)
    return f'{text}; {tree.lock_note}: --clean unlocks it first' if tree.lock_note else text


def _open_verdict(tree: AgentWorktree, now: float) -> str:
    """The verdict of a tree no reason keeps."""
    if tree.waiting(now):
        return f'nothing unmerged, active in the last day: once its agent is done, --clean {tree.name}'
    if tree.held_by_files(now):
        return (f'kept: ignored files that are not build output: {_listed(tree.loose)}: a bulk clean keeps it; '
                f'--clean {tree.name} removes it with them, or move or delete them')
    if tree.loose_size is not None:
        files, size = tree.loose_size
        return (f"removable (ignored content goes with it: {_plural(files, 'file')}, {_plural(size, 'byte')}: "
                f'{_listed(tree.loose)})')
    return f'removable (ignored content goes with it: {_listed(tree.ignored)})' if tree.ignored else 'removable'


def _report(main: Path, into: str, trees: list[AgentWorktree], checked_out: set[str], stamp: float, clean: bool,
            names: Sequence[str], boards: Sequence[Path] = ()) -> None:
    """One repository's block: --clean's work, each tree with its verdict, agent branches with no worktree, then left
    Pi role trees (sessions_worktrees_pi; never cleaned here). `boards`: databases beside main's to read roles from."""
    if clean:
        clean_judged(main, into, trees, stamp)
    if trees:
        print(f'Agent worktrees in {main.as_posix()} (work goes to {into}):')
        total = 0
        for tree in trees:
            idle = tree.idle_hours(stamp)
            size = _size_on_disk(tree)
            total += size
            print(f"  {tree.name}  {tree.branch or '-'}  idle {'?' if idle is None else _hours(idle)}  "
                  f'{_megabytes(size)}  {_verdict(tree, stamp)}')
        print(f"  On disk: {_megabytes(total)} in all ({_plural(len(trees), 'agent worktree')}).")
        if not clean and any(not tree.reasons for tree in trees):
            print(f'{_command()} worktrees --clean removes the removable ones; --clean NAME also one whose agent is '
                  'done.')
    elif not names:
        print(f'No agent worktrees in {main.as_posix()}.')
    if not names:
        orphans = _orphans(main, into, checked_out)
        if orphans:
            print(f"Agent branches with no worktree: {'; '.join(orphans)}. A merged one can go: git branch -D NAME.")
        from sessions_worktrees_pi import left_lines  # function level: it imports the land modules
        for line in left_lines(main, into, [main, *boards]):
            print(line)
        from sessions_worktrees_landed import clean_lines  # j548: --clean, every landed j<N> tree (None)
        sys.stdout.writelines(f'{line}\n' for line in (clean_lines(main, into, None, True) if clean else ()))
        for line in [] if clean else _other_lines(main, into):
            print(line)


def _other_lines(main: Path, into: str) -> list[str]:
    """Every worktree that is not an agent's or a Pi role's (Codex's, a person's), with its size and state: reported so
    a full disk has no unseen holder, never removed here. A listed Pi role's tree is its session's; left_lines has the
    left ones."""
    from sessions_worktrees_pi import is_pi_name
    folder = main.joinpath(*AGENT_FOLDER).resolve()
    rows, total = [], 0
    for block in _blocks(_git(main, 'worktree', 'list', '--porcelain').stdout)[1:]:
        path = Path(block['worktree'])
        if path.resolve().parent == folder and (path.name.startswith(AGENT_PREFIX) or is_pi_name(path.name)):
            continue
        if 'prunable' in block or not path.is_dir():
            rows.append(f"  {path.as_posix()}  folder not found (gone, or its drive is not mounted)"
                        f"{'; locked' if 'locked' in block else ''}")
            continue
        size = _measure(path, ['.'])[1]
        total += size
        dirty, ignored = _status(main, path)
        head = block.get('HEAD', '')
        unmerged = _cherry(main, into, head)
        merges = _git(main, 'rev-list', '--count', '--merges', head, '--not', f'refs/heads/{into}')  # cherry skips them
        build = _measure(path, [entry for entry in ignored if _is_build(entry)])[1]
        loose = [entry for entry in ignored if not _is_build(entry)]
        state = (['locked'] if 'locked' in block else []) + \
            ([cannot_tell(main, path)] if dirty < 0 else [_plural(dirty, 'uncommitted change')] if dirty else []) + \
            (['git cherry failed'] if unmerged is None or merges.returncode != 0 else
             ([f"{_plural(len(unmerged), 'commit')} not on {into}"] if unmerged else []) +
             ([f"{_plural(int(merges.stdout), 'merge commit')} not on {into}"] if merges.stdout.strip() != '0' else []))
        state = (state or ['nothing unmerged']) + ([f'ignored files not build output: {_listed(loose)}'] if loose else [])
        rows.append(f"  {path.as_posix()}  {_short(block.get('branch')) or 'no branch'}  {_megabytes(size)} "
                    f"({_megabytes(build)} build output)  {'; '.join(state)}")
    if not rows:
        return []
    return ['Other worktrees (never removed here; each goes when its owner is done with it):', *rows,
            f'  On disk: {_megabytes(total)} in all.']


def workspace_root(cwd: Path) -> Path | None:
    """cwd's top level when it is a workspace board root (its agreement holds `Style: workspace`, j231 ruling), else
    None: a per-project board or no agreement keeps the one-repository run (design D5)."""
    where = git_start.place(cwd)
    if where is None:
        return None
    root = where.top
    try:
        text = (root / AGREEMENT).read_text(encoding='utf-8', errors='replace')  # as the sessions code reads it
    except OSError:
        return None
    return root if agreement_style(text) == WORKSPACE else None


def _agent_names(repo: Path) -> set[str]:
    """The agent worktree folder names git lists for `repo`, its gone ones too."""
    listed = _git(repo, 'worktree', 'list', '--porcelain')
    if listed.returncode != 0:
        return set()
    folder = repo.joinpath(*AGENT_FOLDER).resolve()
    return {path.name for block in _blocks(listed.stdout)[1:]
            if (path := Path(block['worktree'])).resolve().parent == folder and path.name.startswith(AGENT_PREFIX)}


def _label(root: Path, repo: Path) -> str:
    """A repository's label in the workspace listing: its path from the root; the root's own repository named so."""
    relative = repo.relative_to(root).as_posix()
    return '(workspace root)' if relative == '.' else relative


def _holders(root: Path, repos: list[Path], held: dict[Path, set[str]], name: str) -> list[Path]:
    """The repositories a --clean name means: a path, only the one whose agent folder holds it (j232 review M1); a bare
    name, every one listing it, refused when that is 2 or more."""
    folder = _folder_name(name)
    if Path(name).name != name:
        parent = Path(os.path.abspath(name)).parent.resolve()
        return [repo for repo in repos if folder in held[repo] and repo.joinpath(*AGENT_FOLDER).resolve() == parent]
    holders = [repo for repo in repos if folder in held[repo]]
    if len(holders) > 1:
        raise Refusal(f"{folder} is in {len(holders)} repositories of {root.as_posix()}: "
                      f"{', '.join(sorted(_label(root, repo) for repo in holders))}. Name it by its path.")
    return holders


def _run_workspace(root: Path, stamp: float, clean: bool, brief: bool, into: str | None, names: Sequence[str]) -> int:
    """Design D3: every repository at or below the workspace root holding `.claude/worktrees`, each judged against its
    own main-tree branch; a name goes to the repository holding it (_holders), and one none holds refuses before any
    work. Exit 2 when a named tree's repository could not be scanned, as per project."""
    from sessions_spaces import find_repositories  # function level: sessions_spaces pulls in setup and more
    from sessions_worktrees_landed import route_named, special_name  # pi-<role> (T4b-M8), j<N> (j548): root's repo
    if any(special_name(name) for name in names):
        main, branch, _, _ = scan(root, stamp, into, ())
        names = route_named(main, branch, names, clean, [main, root])
        if not names:
            return 0
    repos = [repo for repo in find_repositories(root)[0] if repo.joinpath(*AGENT_FOLDER).is_dir()]
    wanted: dict[Path, list[str]] = {}
    if names:
        held = {repo: _agent_names(repo) for repo in repos}
        missing, paths = [], []
        for name in names:
            holders = _holders(root, repos, held, name)
            for repo in holders:
                wanted.setdefault(repo, []).append(name)
            if not holders and Path(name).name != name:
                paths.append(name)
            elif not holders:
                missing.append(_folder_name(name))
        if paths:  # j233 review M2: a path is named as given
            raise Refusal(f"{', '.join(paths)} {'is' if len(paths) == 1 else 'are'} not an agent worktree of any "
                          f'repository of {root.as_posix()}: `worktrees` lists them.')
        if missing:
            raise Refusal(f"No agent worktree {', '.join(sorted(missing))} in any repository of {root.as_posix()}: "
                          '`worktrees` lists them.')
        repos = [repo for repo in repos if repo in wanted]
    if not repos and not brief:
        print(f'No agent worktrees in any repository of {root.as_posix()}.')
    skipped = False
    for repo in repos:
        relative = _label(root, repo)
        try:
            main, branch, trees, checked_out = scan(repo, stamp, into, wanted.get(repo, ()), not brief)
        except Refusal as refused:
            if not brief or into:
                print(f'{relative}: skipped: {refused}')
            skipped = True
            continue
        if brief:
            line = brief_line(trees, stamp)
            if line:
                print(f'{relative}: {line}')
            continue
        print(f'{relative}:')
        _report(main, branch, trees, checked_out, stamp, clean, wanted.get(repo, ()), [root])
    return 2 if names and skipped else 0


def run_worktrees(cwd: Path, now: datetime, clean: bool = False, brief: bool = False, into: str | None = None,
                  names: Sequence[str] = ()) -> int:
    stamp = now.timestamp()
    root = workspace_root(cwd)
    if root is not None:
        return _run_workspace(root, stamp, clean, brief, into, names)
    from sessions_worktrees_landed import route_named, special_name  # pi-<role> (T4b-M8), j<N> (j548): named only
    agents = [name for name in names if not special_name(name)]
    main, into, trees, checked_out = scan(cwd, stamp, into, agents, not brief)
    if len(agents) < len(names):  # refusals before any removal; agent trees untouched unless named too
        names = route_named(main, into, names, clean, [main])
        if not names:
            return 0
    if brief:
        line = brief_line(trees, stamp)
        if line:
            print(line)
        return 0
    _report(main, into, trees, checked_out, stamp, clean, names)
    return 0
