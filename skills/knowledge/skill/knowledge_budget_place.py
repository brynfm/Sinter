"""Where a budget run stands (spec C1): the marked git top above a folder, the repo's key and the tree's HEAD, by stat
and small file reads only (never git: the session-start child runs no subprocess), and Sinter's data folder.

Reads outside the project: `<top>/.git` (file form), the git dir's `commondir` and `HEAD`, the HEAD ref file,
`packed-refs`; each a regular file of at most READ_BYTES_CAP bytes, UTF-8. `locate` reads `.git` and `commondir`
once for both key and HEAD (one cache operation, one `.git` state); `project_key` and `tree_head` read them once each.
A path that leads to another host is never opened. Any read failing or text malformed -> None (no key, no HEAD: no cache entry matches). Part of knowledge.py.

Copies (a script runs alone, without the testing skill or the hooks): testing's `record_key`, `state_dir` and its
names, `antigravity_data_dir`; sinterlib/roots.py's block (`config_root`); sinter-notice's `markers()`, its marker names
and WALK_LEVELS. tests/test_sinter_data_dir.py keeps every copy equal to its source.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import knowledge_budget as budget
from knowledge_links import leads_to_network

HEX_ID = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')  # sha-1 or sha-256 object id
# Text a cached or read value may never hold (it can reach Claude's context in the session-start line): C0 and C1
# controls and DEL, line and paragraph separators, bidi controls (marks, embeddings, overrides, isolates), zero-width
# characters (space, joiners, word joiner, invisible operators, BOM) and tag characters (hidden text).
UNSAFE = re.compile(r'[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u2069\ufeff'
                    r'\U000e0000-\U000e007f]')

# --- copies of sinter-notice's (hooks/sinter-notice.py) ------------------------------------------------------------
PROJECT_MARKER = '.sinter'  # a project folder this product set up (new-project skill)
OLD_PROJECT_MARKER = '.cide'  # reader: a project set up under the old product name still counts
WALK_LEVELS = 32  # cwd and this many parents


def markers() -> tuple[str, ...]:
    """What marks a project at the git top; built at each call so a test can set the two marker names."""
    return tuple(dict.fromkeys(('.claude/rules/sessions.md', '.claude/session-roles', PROJECT_MARKER,
                                OLD_PROJECT_MARKER)))


# --- copies of testing's (skills/testing/skill/testing.py) and of sinterlib/roots.py's block ----------------------
def record_key(main: Path) -> str:
    return re.sub(r'[^A-Za-z0-9]', '-', os.path.normcase(os.path.realpath(main)))


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def antigravity_data_dir(here: Path | None = None) -> Path | None:
    """Sinter's data folder when this script runs inside an Antigravity plugin
    (<home>/.gemini/config/plugins/sinter/skills/<skill>/<script>): <home>/.gemini/sinter; else None (a Claude install).
    Absolute, never resolved: a linked skills folder must not hide the layout. Copied into every script that needs
    it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    here = Path(__file__).absolute() if here is None else here
    if len(here.parents) < 6:
        return None
    if tuple(here.parents[index].name for index in range(1, 6)) == ('skills', 'sinter', 'plugins', 'config', '.gemini'):
        return state_dir(here.parents[5])
    return None


def has_record(folder: Path) -> bool:
    """Whether config folder `folder` holds an install record: `sinter`'s, or an old install's in `cide` until the state
    move marked it left. Unreadable, or a link whose target is away -> OSError: never read as "no record", which would
    move the root."""
    def there(*parts: str) -> bool:
        try:
            os.stat(folder.joinpath(*parts))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    if there('sinter', 'installed.json') or (there('cide', 'installed.json') and not there('sinter', '.migrated')):
        return True
    if os.path.lexists(folder) and not os.path.exists(folder):
        raise OSError(f'{folder} is a link whose target cannot be reached')
    return False


def account_folders(home: Path) -> list[Path]:
    """Each account's `.claude-<name>` in the home folder with a record, by name. Lists it; unreadable -> OSError."""
    names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    return [home / name for name in names if has_record(home / name)]


def own_root(home: Path) -> Path | None:
    """Home's `.sinter` when Sinter is recorded there and in no Claude folder, else None."""
    own = home / '.sinter'
    return own if config_root({}, home) == own else None


def config_root(env: Mapping[str, str], home: Path | None = None) -> Path:
    """The folder Sinter works from: CLAUDE_CONFIG_DIR; home's `.sinter` when only it has a record; else home's
    `.claude`, also when an account's `.claude-<name>` has a record (it may be a hand copy: never picked here) or a
    folder is unreadable. Copied into every script that runs alone (source: sinterlib/roots.py);
    tests/test_sinter_data_dir.py keeps the copies equal."""
    value = env.get('CLAUDE_CONFIG_DIR')
    if value is None and os.name == 'nt' and env is not os.environ:  # a plain dict may hold the name in another case
        value = next((found for name, found in env.items() if name.upper() == 'CLAUDE_CONFIG_DIR'), None)
    if value:
        return Path(value)
    home = Path.home() if home is None else home
    claude, own = home / '.claude', home / '.sinter'
    try:  # the home folder is listed last: only a machine with an own record pays for it
        alone = not has_record(claude) and has_record(own) and not account_folders(home)
    except OSError:
        return claude
    return own if alone else claude


# --- small reads -----------------------------------------------------------------------------------------------------
def read_small(path: Path, cap: int | None = None, *, partial: bool = False) -> str | None:
    """Text of a regular file of at most `cap` bytes (default READ_BYTES_CAP): UTF-8, BOM stripped, CRLF -> LF.
    Larger: None, or with `partial` its first `cap` bytes up to the last whole line. Missing, not a regular file,
    unreadable or not UTF-8: None. Never raises."""
    cap = budget.READ_BYTES_CAP if cap is None else cap
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        # O_NONBLOCK: a FIFO swapped in after the stat cannot block the open.
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0))
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                return None
            chunks: list[bytes] = []
            left = cap + 1
            while left > 0:
                chunk = os.read(descriptor, min(left, 1 << 16))
                if not chunk:
                    break
                chunks.append(chunk)
                left -= len(chunk)
        finally:
            os.close(descriptor)
        data = b''.join(chunks)
        if len(data) > cap:
            if not partial:
                return None
            data = data[:cap]
            data = data[:data.rfind(b'\n') + 1]
        text = data.decode('utf-8')
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return None
    return text.removeprefix('\ufeff').replace('\r\n', '\n')


def _read_near(path: Path, opened: Path, *, partial: bool = False) -> str | None:
    """read_small, None for a path that leads to another host than `opened`, a folder already in use."""
    return None if leads_to_network(path, opened) else read_small(path, partial=partial)


def has_control(text: str) -> bool:
    """True when `text` holds a character UNSAFE names: the one check for every cached or read value."""
    return UNSAFE.search(text) is not None


def _one_line(text: str | None) -> str | None:
    """The text's one line, trailing whitespace cut (git trims a `.git` file the same way); None when several lines,
    empty or holding control characters."""
    if text is None:
        return None
    value = text.rstrip()
    return value if value and not has_control(value) else None


def _against(base: Path, value: str) -> Path:
    return Path(value) if os.path.isabs(value) else base / value


def _git_dirs(top: Path) -> tuple[Path, Path, bool] | None:
    """(git dir, common dir, `.git` is a folder), both real paths and folders; None on any failure."""
    dot_git = top / '.git'
    if leads_to_network(dot_git, top):
        return None
    try:
        mode = os.stat(dot_git).st_mode
    except (OSError, ValueError):
        return None
    if stat.S_ISDIR(mode):
        git_dir, folder = dot_git, True
    elif stat.S_ISREG(mode):
        line = _one_line(read_small(dot_git))
        if line is None or not line.startswith('gitdir: ') or not line[len('gitdir: '):].strip():
            return None
        git_dir, folder = _against(top, line[len('gitdir: '):].strip()), False
    else:
        return None
    try:
        commondir = git_dir / 'commondir'
        if leads_to_network(commondir, top) or not git_dir.is_dir():
            return None
        if os.path.lexists(commondir):
            value = _one_line(read_small(commondir))
            if value is None:
                return None
            common = _against(git_dir, value)
        else:
            common = git_dir
        if leads_to_network(common, top):
            return None
        common = Path(os.path.realpath(common))
        if not common.is_dir():
            return None
        return Path(os.path.realpath(git_dir)), common, folder
    except (OSError, ValueError):
        return None


def _key(top: Path, dirs: tuple[Path, Path, bool]) -> str:
    _git_dir, common, folder = dirs
    if folder:
        return record_key(top)
    return record_key(common.parent if common.name == '.git' else common)


def project_key(top: Path) -> str | None:
    """record_key of the main repository's root (spec C1 "Project key"): `.git` a folder -> top; a file -> its
    `gitdir:` git dir's common dir, whose parent when it is named `.git`, else the common dir itself (submodule,
    bare), as testing's `main_root`. None when any read fails or a text is malformed."""
    dirs = _git_dirs(top)
    return None if dirs is None else _key(top, dirs)


def _safe_ref(name: str) -> bool:
    """A ref name read from HEAD that stays below the git dir: `refs/...`, no empty, `.` or `..` part."""
    parts = name.split('/')
    return (name.startswith('refs/') and not has_control(name) and '\\' not in name and ':' not in name
            and all(part and part not in ('.', '..') for part in parts))


def tree_head(top: Path) -> str | None:
    """The tree's HEAD commit id by file reads (spec C1 "Tree HEAD"): HEAD's id when detached; `ref: <name>` ->
    `<git dir>/<name>`, then `<common dir>/<name>`, then its `packed-refs` line. Anything else (reftable, a symbolic
    ref file, unreadable, malformed) -> None."""
    dirs = _git_dirs(top)
    return None if dirs is None else _head(dirs)


@dataclass(frozen=True)
class Location:
    """One read of a tree's `.git` state: the repo's key and the tree's HEAD (None: unknown)."""
    key: str | None
    head: str | None


def locate(top: Path) -> Location:
    """project_key and tree_head from one read of `.git` and `commondir`. Never raises."""
    try:
        dirs = _git_dirs(top)
        return Location(None, None) if dirs is None else Location(_key(top, dirs), _head(dirs))
    except Exception:  # a convenience for the cache: any surprise reads as unknown
        return Location(None, None)


def _head(dirs: tuple[Path, Path, bool]) -> str | None:
    git_dir, common, _folder = dirs
    head = _one_line(_read_near(git_dir / 'HEAD', git_dir))
    if head is None:
        return None
    if HEX_ID.fullmatch(head):
        return head
    if not head.startswith('ref: '):
        return None
    name = head[len('ref: '):].strip()
    if not _safe_ref(name):
        return None
    for folder in (git_dir, common):
        ref = folder.joinpath(*name.split('/'))
        if leads_to_network(ref, folder):
            return None
        try:
            os.stat(ref)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, ValueError):
            return None
        value = _one_line(read_small(ref))
        return value if value is not None and HEX_ID.fullmatch(value) else None
    packed = _read_near(common / 'packed-refs', common, partial=True)
    if packed is None:
        return None
    for line in packed.split('\n'):
        if not line or line[0] in '#^':
            continue
        object_id, _space, ref_name = line.partition(' ')
        if ref_name == name and HEX_ID.fullmatch(object_id):
            return object_id
    return None


def find_top(cwd: Path, home: Path) -> Path | None:
    """The git top at or above `cwd` (nearest `.git`, a folder or a file) when it holds a Sinter marker; else None.
    As sinter-notice's walk: stops at home (home's own .git never counts) or after WALK_LEVELS parents; stat only,
    real paths computed once, the walk lexical."""
    try:
        real_home = os.path.normcase(os.path.realpath(home))
        start = Path(os.path.realpath(cwd))
        for level, folder in enumerate((start, *start.parents)):
            if level > WALK_LEVELS or os.path.normcase(str(folder)) == real_home:
                return None
            if os.path.lexists(folder / '.git'):
                return folder if any(not leads_to_network(folder / marker, start) and (folder / marker).exists()
                                     for marker in markers()) else None
    except (OSError, ValueError):
        return None
    return None
