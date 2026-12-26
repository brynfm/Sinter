"""land: a file git could not give back is never replaced or deleted by a merge or a rebase. Git refuses for an
untracked file; an ignored one, one in a nested repository or a submodule's folder, and an edit it is told not to look
for (assume-unchanged) go without a word; so does a file only staged, whose name the merge needs for a folder or the
other way round. What HEAD and the index do not account for stops the landing.
Part of sessions.py, one module per area."""
from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from git_start import Tree
from sessions_land_state import LandError, ask_git
from sessions_own_folder import is_link
from sessions_store import sanitize

# Git's own refusal, for a file made after the look: only a fast-forward has it, `-s ort` takes the option and replaces.
FAST_FORWARD = ('merge', '--ff-only', '--no-overwrite-ignore')
IN_THE_WAY = ('{subject} refused: these in {folder} would be replaced or deleted, and git does not hold them (not '
              'tracked, ignored, only staged, or marked assume-unchanged). Move them away (a staged one: commit it; a '
              'marked one: git update-index --no-assume-unchanged FILE), then again. {folder} is as it was:\n{names}')
NAMES_SHOWN = 10
SPECS_AT_ONCE = 20_000  # characters: a Windows command line holds 32,767
SUBMODULE, GONE = '160000', '000000'  # git's modes


def nothing_in_the_way(where: Path | Tree, after: str, subject: str, passed: Iterable[str] = ()) -> None:
    """LandError 1, naming them, when moving `where` from its HEAD to `after` (a commit or a tree) costs a file.
    `passed`: paths written on the way there."""
    folder = Path(where.folder) if isinstance(where, Tree) else where
    rows = [*_changed(where, after), *((GONE, GONE, path) for path in passed)]
    held = {each for each in (_held(folder, *row) for row in rows) if each is not None}
    staged = _staged(where)
    tracked, marked = _index(where, sorted(name for name, _ in held))
    tracked -= staged  # git deletes it with its folder
    key = _ascii_lower if _is_case_blind(where, folder) else str
    known, hidden = {key(name) for name in tracked}, {key(name) for name in marked}
    found = _clashing(staged, [path for _, now, path in rows if now != GONE], key)
    for held_name, is_folder in held:
        inside = _files(folder / held_name, held_name) if is_folder else iter((held_name,))
        lost = next((name for name in inside if key(name) not in known or key(name) in hidden), None)
        if lost is not None:  # one stands for its folder: an ignored one may hold a hundred thousand
            found.add(lost)
    if found:
        names = [f'  {" ".join(sanitize(name).split())}' for name in sorted(found)]
        more = [f'  and {len(names) - NAMES_SHOWN} more'] if len(names) > NAMES_SHOWN else []
        raise LandError(1, IN_THE_WAY.format(subject=subject, folder=folder,
                                             names='\n'.join([*names[:NAMES_SHOWN], *more])))


def _clashing(staged: set[str], landing: Iterable[str], key: Callable[[str], str]) -> set[str]:
    """The staged files a landing path needs as a folder, or that lie below one. The disk may hold none of them, and a
    fast-forward then drops the staged file or leaves the landed one out. Of the same path git refuses by itself."""
    files = {key(name): name for name in staged}
    below: dict[str, str] = {}
    for name in staged:
        below.update((folder, name) for folder in _folders(key(name)))
    found: set[str] = set()
    for path in map(key, landing if staged else ()):
        found.update(files[folder] for folder in _folders(path) if folder in files)
        if path in below:
            found.add(below[path])
    return found


def _folders(path: str) -> Iterator[str]:
    """Each folder above `path`."""
    end = path.find('/')
    while end > 0:
        yield path[:end]
        end = path.find('/', end + 1)


def nothing_in_the_rebases_way(tree: Path | Tree, onto: str, subject: str) -> None:
    """The same for `tree`'s branch rebased onto `onto`: its commits are replayed, so a file one of them made and a
    later one took out of git is written over too. Already on `onto`, no merge among them: git moves nothing."""
    own = f'{onto}..HEAD'
    if _git(tree, 'rev-list', '--count', f'HEAD..{onto}').strip() == b'0' and not _git(tree, 'rev-list', '--merges',
                                                                                      '-n', '1', own).strip():
        return
    replayed = _git(tree, 'log', '--format=', '--name-only', '-z', '--no-renames', '-m', own).split(b'\0')
    nothing_in_the_way(tree, onto, subject, {_text(path) for path in replayed if path.strip()})


def _is_case_blind(where: Path | Tree, folder: Path) -> bool:
    """Both the disk and git: `core.ignorecase` can be wrong either way."""
    told = _git(where, 'config', '--type=bool', '--default=false', 'core.ignorecase').strip() == b'true'
    return told and os.path.lexists(folder / '.GIT')


def _ascii_lower(name: str) -> str:
    """Git's own fold. A wider one joins names the disk keeps apart (a sharp s and ss)."""
    return ''.join(chr(ord(each) + 32) if 'A' <= each <= 'Z' else each for each in name)


def _text(path: bytes) -> str:
    return path.decode('utf-8', errors='surrogateescape')


def _changed(folder: Path | Tree, after: str) -> Iterator[tuple[str, str, str]]:
    """(mode before, mode after, path) of each path that differs between HEAD and `after`."""
    fields = _git(folder, 'diff', '--raw', '-z', '--no-renames', '--no-ext-diff', '--ignore-submodules=none', 'HEAD',
                  after, '--').split(b'\0')
    for modes, path in zip(fields[::2], fields[1::2]):
        before, now = modes.decode('ascii').lstrip(':').split(' ')[:2]
        yield before, now, _text(path)


def _held(folder: Path, before: str, now: str, path: str) -> tuple[str, bool] | None:
    """What the disk holds where `path` lands: (that path, or a file where it needs a folder; whether a folder)."""
    parts = path.split('/')
    for count in range(1, len(parts) + 1):
        name = '/'.join(parts[:count])
        try:
            info = os.lstat(folder / name)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except (OSError, ValueError) as error:
            raise LandError(2, f'Cannot look at {name!a} in {folder}: {error}') from None
        is_folder = stat.S_ISDIR(info.st_mode)
        if count == len(parts) or not is_folder:
            if is_folder and (now == SUBMODULE or (before, now) == (SUBMODULE, GONE)):
                return None  # git leaves the folder as it is
            return name, is_folder and not is_link(info)
    return None


def _files(folder: Path, name: str) -> Iterator[str]:
    """Every file and link below, as `name/...`; an empty folder holds nothing."""
    waiting = [(str(folder), name)]
    try:
        while waiting:
            path, name = waiting.pop()
            with os.scandir(path) as entries:
                for entry in entries:
                    inner = f'{name}/{entry.name}'
                    if entry.is_dir(follow_symlinks=False) and not is_link(entry.stat(follow_symlinks=False)):
                        waiting.append((entry.path, inner))
                    else:
                        yield inner
    except OSError as error:
        raise LandError(2, f'Cannot look into {name!a}: {error}') from None


def _index(folder: Path | Tree, names: Iterable[str]) -> tuple[set[str], set[str]]:
    """(tracked files at or below `names`, those of them marked assume-unchanged). icase: ASCII letters only, so an
    accented name in another case comes back as not tracked."""
    tracked, marked = set(), set()
    for specs in _batches([f':(top,literal,icase){name}' for name in names]):
        for entry in _git(folder, 'ls-files', '--cached', '-v', '-z', '--', *specs).split(b'\0'):
            if entry:
                name = _text(entry[2:])
                tracked.add(name)
                if entry[:1].islower():
                    marked.add(name)
    return tracked, marked


def _staged(folder: Path | Tree) -> set[str]:
    """The files in the index that HEAD does not have."""
    listed = _git(folder, 'diff', '--cached', '--name-only', '-z', '--no-renames', '--no-ext-diff',
                  '--ignore-submodules=none', '--diff-filter=A', 'HEAD', '--')
    return {_text(path) for path in listed.split(b'\0') if path}


def _batches(specs: list[str]) -> Iterator[list[str]]:
    batch: list[str] = []
    size = 0
    for spec in specs:
        if batch and size + len(spec) > SPECS_AT_ONCE:
            yield batch
            batch, size = [], 0
        batch.append(spec)
        size += len(spec) + 3  # its quotes and space
    if batch:
        yield batch


def _git(where: Path | Tree, *args: str) -> bytes:
    ran = ask_git(where, *args)
    if ran.returncode != 0:
        why = ' '.join(sanitize(bytes(ran.stderr or b'').decode('utf-8', errors='replace')).split())
        raise LandError(2, f'git {args[0]} failed in {where.folder if isinstance(where, Tree) else where}: {why}')
    return bytes(ran.stdout or b'')
