"""Guard git half (Codex and Antigravity guards): the checkout reader and path questions (W1, d348). Split from
guard_git.py (fix round 2, size). Stdlib only, Python 3.10+, no subprocess, no sibling imports; loaded by path
before guard_git.

- git_tree(cwd): the checkout a folder sits in, read from disk as `git rev-parse --show-toplevel --git-common-dir`.
- own_codex_worktree (d348 ruling 2, C10's narrower exception): a path question, links refused.
- in_scratch_repo: a throwaway repo below the temp folder, where G2-G4 stay off.
- is_autonomous: its pushes run unattended (G7).
"""
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GitTree:
    root: Path  # the working tree's top folder
    common: Path  # git common dir (`git rev-parse --git-common-dir`)
    linked: bool  # a linked worktree (`git worktree add`); False = a main checkout
    main_root: Path | None  # common.parent when common is named .git


# ---- reading the checkout from disk

READ_LIMIT = 4096  # a .git, commondir or gitdir file holds one path


def is_link(path) -> bool:
    """sinterlib/config.py is_link, copied: a symbolic link or (Windows) a junction."""
    path = Path(path)
    try:
        if path.is_symlink():
            return True
        return getattr(os.lstat(path), 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1)
    except OSError:
        return False


def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))


def _under(child, parent) -> bool:
    child, parent = _norm(child), _norm(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def _link_on_way(path) -> bool:
    """A link in the path or any folder above it (only parts that exist can be links)."""
    folder = os.path.abspath(str(path))
    while True:
        if os.path.lexists(folder) and is_link(folder):
            return True
        parent = os.path.dirname(folder)
        if parent == folder:
            return False
        folder = parent


def _read_line(path) -> str | None:
    with open(path, 'rb') as handle:
        data = handle.read(READ_LIMIT + 1)
    if len(data) > READ_LIMIT:
        return None
    text = data.decode('utf-8').strip()
    return text if text and '\n' not in text and '\0' not in text else None


def _against(base, text) -> str:
    return os.path.normpath(text if os.path.isabs(text) else os.path.join(base, text))


def _main_root(common: Path) -> Path | None:
    return common.parent if common.name.lower() == '.git' else None


def _linked(folder: str, dot: str) -> GitTree | None:
    """A `.git` file: `gitdir: X`. Linked only when X sits in <common>/worktrees, names this folder back (X/gitdir) and
    the common dir holds HEAD. No X/commondir: a separate git dir (a submodule), a main checkout of its own repo."""
    line = _read_line(dot)
    if line is None or not line.startswith('gitdir:'):
        return None
    gitdir = _against(folder, line[len('gitdir:'):].strip())
    if not os.path.isdir(gitdir) or is_link(gitdir):
        return None
    commondir = os.path.join(gitdir, 'commondir')
    if not os.path.lexists(commondir):
        common = Path(gitdir)
        return GitTree(Path(folder), common, False, _main_root(common)) if os.path.isfile(
            os.path.join(gitdir, 'HEAD')) else None
    pointed = _read_line(commondir)
    back = _read_line(os.path.join(gitdir, 'gitdir'))
    if pointed is None or back is None:
        return None
    common = _against(gitdir, pointed)
    if (not os.path.isfile(os.path.join(common, 'HEAD')) or _norm(_against(gitdir, back)) != _norm(dot)
            or _norm(os.path.dirname(gitdir)) != _norm(os.path.join(common, 'worktrees'))):
        return None
    return GitTree(Path(folder), Path(common), True, _main_root(Path(common)))


def git_tree(cwd: str) -> GitTree | None:
    """The checkout cwd sits in: walk up to the first `.git` (folder -> main checkout, file -> _linked). A link on the
    way, an odd shape, any read error -> None (callers: outside any checkout)."""
    try:
        folder = os.path.normpath(os.path.abspath(str(cwd)))
        if folder.startswith('\\\\'):
            return None  # UNC or device path: not read
        while True:
            if is_link(folder):
                return None
            dot = os.path.join(folder, '.git')
            if os.path.lexists(dot):
                if is_link(dot):
                    return None
                if os.path.isdir(dot):
                    return GitTree(Path(folder), Path(dot), False, Path(folder))
                return _linked(folder, dot) if os.path.isfile(dot) else None
            parent = os.path.dirname(folder)
            if parent == folder:
                return None
            folder = parent
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return None



def _below(path, folder) -> bool:
    """path strictly below folder, both already resolved."""
    return _norm(path).startswith(_norm(folder).rstrip(os.sep) + os.sep)


def _holds_projects(temp: str, home) -> bool:
    """A temp folder (resolved) that may hold projects: a drive or file system root, or a home (the one given, the
    environment's) at or below it. No home known: True."""
    if os.path.dirname(temp) == temp:
        return True
    homes = [str(found) for found in (home, os.path.expanduser('~')) if found and os.path.isabs(str(found))]
    resolved = [os.path.realpath(found) for found in homes]
    return not resolved or any(_norm(found) == _norm(temp).rstrip(os.sep) or _below(found, temp) for found in resolved)


def in_scratch_repo(folder, home=None) -> bool:
    """A throwaway repo, where G2-G4 stay off: folder, links resolved, strictly below the temp folder
    (tempfile.gettempdir(); case-insensitive on Windows), and the checkout it sits in (when one is found) has its
    root and git common dir there too (a temp worktree of a project repo shares that repo's stash and refs). A temp
    folder that may hold projects (_holds_projects) exempts nothing."""
    if not folder:
        return False
    try:
        temp = os.path.realpath(tempfile.gettempdir())
        path = os.path.realpath(str(folder))
        if path.startswith('\\\\') or _holds_projects(temp, home) or not _below(path, temp):
            return False
        tree = git_tree(path)
        return tree is None or (_below(os.path.realpath(tree.root), temp)
                                and _below(os.path.realpath(tree.common), temp))
    except (OSError, ValueError):
        return False


# ---- W1: path questions for C10

def _absolute(path: str, cwd: str, home: str | None, folded: bool = True) -> str | None:
    """path as an absolute local path (`..` folded unless told not to), or None: a variable, a UNC or device path, a
    drive-relative or rooted path."""
    text = str(path)
    if re.search(r'[$%`]', text) or text.startswith(('\\\\', '//')):
        return None
    if text == '~' or text.startswith(('~/', '~\\')):
        if not home:
            return None
        text = str(home) + text[1:]
    if os.name == 'nt':
        text = re.sub(r'^/(?:cygdrive/)?([a-zA-Z])(?=/|$)', r'\1:', text)
        if re.match(r'^[a-zA-Z]:(?![\\/])', text) or re.match(r'^[\\/]', text):
            return None
    if not os.path.isabs(text):
        if not os.path.isabs(str(cwd)):
            return None
        text = os.path.join(str(cwd), text)
    return os.path.normpath(text) if folded else text


AGREEMENT = os.path.join('.claude', 'rules', 'sessions.md')  # what `sessions.py setup` writes (mod command.ts)


def in_sessions_tree(folder) -> bool:
    """The mod's sessionsProject (command.ts) for the AG rules: the checkout folder sits in, taken as its shared tree
    (a linked worktree's main tree, where the mod's sharedHead looks), holds AGREEMENT at its root or in a folder
    above. No checkout, no main tree -> False."""
    tree = git_tree(folder)
    root = None if tree is None else (tree.main_root if tree.linked else tree.root)
    return root is not None and any(os.path.lexists(os.path.join(place, AGREEMENT)) for place in (root, *root.parents))


AUTONOMOUS_HEADING = '## Decisions: autonomous project'  # `sessions.py mode autonomous` writes it (mod command.ts)
INSTRUCTION_FILES = ('AGENTS.md', 'CLAUDE.md')
INSTRUCTIONS_LIMIT = 1 << 20  # bytes read of each
FENCE = re.compile(r' {0,3}(```|~~~)')


def _holds_heading(path) -> bool:
    """command.ts holdsAutonomousHeading: the heading on a line of its own, outside a fence; no such file -> False."""
    try:
        with open(path, 'rb') as handle:
            lines = handle.read(INSTRUCTIONS_LIMIT).decode('utf-8', 'replace').split('\n')
    except OSError:
        return False
    fence = ''
    for line in map(str.rstrip, lines):
        marker = FENCE.match(line)
        if fence or marker:
            fence = (marker[1] if marker else '') if not fence else '' if marker and marker[1] == fence else fence
        elif line == AUTONOMOUS_HEADING:
            return True
    return False


def is_autonomous(folder) -> bool:
    """command.ts autonomousProject: AGENTS.md or CLAUDE.md beside the first `.git` upwards holds the heading (a linked
    worktree's own copy too). No repository, a network path -> False."""
    place = os.path.normpath(os.path.abspath(str(folder)))
    if place.startswith('\\\\'):
        return False
    while not os.path.lexists(os.path.join(place, '.git')):
        above = os.path.dirname(place)
        if above == place:
            return False
        place = above
    return any(_holds_heading(os.path.join(place, name)) for name in INSTRUCTION_FILES)


def in_linked_worktree(folder) -> bool:
    """folder is an existing folder of a linked worktree (any agent's: the mod leaves every one alone)."""
    tree = git_tree(folder) if folder is not None and os.path.isdir(folder) else None
    return tree is not None and tree.linked


PAYLOAD_CWD = object()  # anchor default: the cwd given is also the session's own-tree anchor (direct callers, AG)


def _anchor(cwd, anchor):
    """The session's own-tree anchor: the session cwd (Codex's top-level payload cwd); None = no own tree."""
    return cwd if anchor is PAYLOAD_CWD else anchor


def own_codex_worktree(path: str, cwd: str, home: str, anchor=PAYLOAD_CWD) -> bool:
    """d348 ruling 2: path inside this chat's own Codex worktree. anchor = the session's cwd (never a workdir the
    model picks, never one a cd sets); cwd = where the command runs (path resolves against it). True only when the
    anchor's tree is a linked worktree whose root lies under <home>/.codex/worktrees/, cwd and the path both resolve
    under that root (never main_root), and the repo (common dir, main root) lies outside <home>/.codex. No anchor, a
    home that is a checkout, a link, an unreadable path -> False."""
    anchor = _anchor(cwd, anchor)
    tree = git_tree(anchor) if anchor else None
    if tree is None or not tree.linked or not home or not cwd:
        return False
    codex = os.path.join(os.path.abspath(str(home)), '.codex')
    worktrees = os.path.join(codex, 'worktrees')
    if os.path.lexists(os.path.join(str(home), '.git')) or _link_on_way(worktrees):
        return False
    if not _under(tree.root, worktrees) or _norm(tree.root) == _norm(worktrees):
        return False
    if _under(tree.common, codex) or _under(codex, tree.common.parent) or (
            tree.main_root is not None and _under(codex, tree.main_root)):
        return False
    here = _absolute(str(cwd), str(anchor), home)  # G-3: a cwd outside the anchor's tree gets no exception
    if here is None or not _under(here, tree.root):
        return False
    target = _absolute(path, cwd, home)
    return target is not None and not _link_on_way(target) and _under(target, tree.root)
