"""Outside sessions' hook core (Pi sessions spec D1, D5; plan R1, R2, R5): what sessions.py code and the Pi hook share
about a bound outside row's state file. Part 1 (j362 T1b): row id, the {pi_state} and Pi agent folders, the state
file's path and keys, its lock and atomic write, the notify keys it keeps. Part 2 (T7): DB-read layer, path resolver,
cost parser.

Stdlib only, never imports a sessions module: the Pi hook loads this file alone from Pi's agent folder
(`python -I`); not a sessions.py part (`sessions._PARTS`), sessions modules import it like any module beside them.
Copied rules, each kept equal by a test: state_dir, env_value and their constants (sessions_state;
tests/test_sinter_data_dir.py); pi_state_dir (sessions_pi_state.state_dir), row_id (sessions_ag.row_id), the lock,
write and notify-key code and constants (harness/antigravity/ag_hook.py keeps its own copy until j361):
tests/test_outside_hook_core.py."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

# -- the state file: <pi state>/sessions/<row id>.json, one per bound row (spec D1) -----------------------------------
KEY_PROJECT = 'project'  # project root the row is on the board of; a file naming another project reads as fresh
KEY_SEEN_AT = 'seenAt'  # STAMP_FORMAT: the hook's last call
KEY_BUSY = 'busy'
KEY_MODEL = 'model'  # Pi's provider/id
KEY_COST = 'cost'  # {COST_OFFSET, COST_BY_DAY, COST_BY_MONTH_PROVIDER} (D8)
KEY_NOTIFIED = 'notified'  # notify keys already shown: kept_keys trims them
KEY_SUCCESSOR = 'successor'  # row id of the session file that took this one over (D3)
KEY_ENDED_AT = 'endedAt'  # STAMP_FORMAT: the session shut down (D3)
KEY_BOUND = 'bound'  # {BOUND_NAME, BOUND_TREE}: sessions.py writes it under the lock (R5)
KEY_WAKES = 'wakes'  # {WAKES_DATE, WAKES_COUNT}: wake files made that day (D4)
KEY_EXTENSION_SEEN_AT = 'extensionSeenAt'  # STAMP_FORMAT: the hook only; join refuses without it (R4)
STATE_KEYS = (KEY_PROJECT, KEY_SEEN_AT, KEY_BUSY, KEY_MODEL, KEY_COST, KEY_NOTIFIED, KEY_SUCCESSOR, KEY_ENDED_AT,
              KEY_BOUND, KEY_WAKES, KEY_EXTENSION_SEEN_AT)
BOUND_NAME = 'name'  # pi:<role>
BOUND_TREE = 'tree'  # the row's own worktree
WAKES_DATE = 'date'  # local calendar day
WAKES_COUNT = 'count'
COST_OFFSET = 'offset'  # bytes of the session file already parsed
COST_BY_DAY = 'byDay'  # {date: usd}
COST_BY_MONTH_PROVIDER = 'byMonthProvider'  # {month: {provider: usd}}
COST_DAY_FORMAT = '%Y-%m-%d'  # COST_BY_DAY keys: local calendar day
COST_MONTH_FORMAT = '%Y-%m'  # COST_BY_MONTH_PROVIDER keys: local calendar month
STAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'  # sessions_base.STAMP_FORMAT
SESSIONS_FOLDER = 'sessions'
WAKE_SUFFIX = '.wake'  # <pi state>/sessions/<row id>.wake, empty: the row's wake (spec D4; ruling T4c-a)
SCRATCH_FOLDER = 'sinter-pi'  # under the OS temp folder: a bound Pi row's second write root (Pi spec D6)

# -- lock and write: ag_hook's values (spec D5 proposals), copied; ag_hook keeps its own until j361 -------------------
LOCK_WAIT_S = 0.2
LOCK_STALE_S = 10.0  # > either hook's timeout: a killed hook's lock clears soon
REPLACE_TRIES = 3  # a reader holding the state file open fails a replace on Windows
LOCK_POLL_S = 0.02
REPLACE_PAUSE_S = 0.05
NOTIFIED_MAX = 200  # keys a state file keeps: every still-pending one, then the newest others

# -- row ids: an outside row's conversation_id is its harness prefix + the harness's id (spec D1) ---------------------
AG_PREFIX = 'ag-'  # sessions_base.AG_PREFIX
PI_PREFIX = 'pi-'
ROW_PREFIXES = (AG_PREFIX, PI_PREFIX)
ROW_ID_MAX = 61  # a 3-character prefix + 61 = 64, the longest id sessions_base.SESSION_ID takes
_ROW_ID_PART = re.compile(rf'[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')  # sessions_ag.row_id
ROW_ID = re.compile('(?:' + '|'.join(map(re.escape, ROW_PREFIXES)) + rf')[0-9A-Za-z-]{{1,{ROW_ID_MAX}}}')

AGENT_DIR_ENV = 'PI_CODING_AGENT_DIR'  # Pi's own setting: moves all of Pi's state (Pi's getAgentDir)
_SHELL_DRIVE_PATH = re.compile(r'/(?:mnt/|cygdrive/)?([a-z])(?:/(.*))?', re.IGNORECASE)  # Pi's normalizeWindowsShellPath


def row_id(conversation: str, prefix: str) -> str:
    """The row's conversation_id: `prefix` + the harness's id when it is 1-61 of [0-9A-Za-z-], else `prefix` + the
    first 61 hex digits of its sha256 (a path-like or long id never reaches a file name or the board as given).
    sessions_ag.row_id for AG_PREFIX."""
    if prefix not in ROW_PREFIXES:
        raise ValueError(f'row id prefix {prefix!r}: one of {ROW_PREFIXES}')
    if _ROW_ID_PART.fullmatch(conversation):
        return prefix + conversation
    return prefix + hashlib.sha256(conversation.encode('utf-8', 'surrogatepass')).hexdigest()[:ROW_ID_MAX]


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read
ENV_PREFIX = 'SINTER_'
OLD_ENV_PREFIX = 'CIDE_'  # reader: a setting an old install's user set by hand keeps working
_NOTED_OLD_ENV: set[str] = set()  # old names already reported on stderr in this process


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def env_value(env: Mapping[str, str], suffix: str, prefix: str = ENV_PREFIX, old: str = OLD_ENV_PREFIX) -> str | None:
    """A setting a person sets by hand: `prefix`+`suffix`, else an old install's `old`+`suffix` (one stderr line per
    process per name). Runner-internal and test-only names are read directly, never through here."""
    def find(name: str) -> str | None:
        if name in env:
            return env[name]
        if os.name == 'nt':  # Windows names are case-insensitive; a plain dict may hold `Path` for `PATH`
            for key, found in env.items():
                if key.upper() == name.upper():
                    return found
        return None

    value = find(prefix + suffix)
    if value is not None or old == prefix:
        return value
    value = find(old + suffix)
    if value is not None and old + suffix not in _NOTED_OLD_ENV:
        _NOTED_OLD_ENV.add(old + suffix)
        print(f'{old}{suffix} is the old name of {prefix}{suffix}: set {prefix}{suffix} instead.', file=sys.stderr)
    return value


def pi_state_dir(env: Mapping[str, str], platform: str = sys.platform) -> Path:
    """{pi_state} (sessions_pi_state.state_dir, copied): env's SINTER_PI_STATE, else this process's, else
    %LOCALAPPDATA%/sinter/pi on Windows, else ~/.local/state/sinter/pi. An empty value counts as unset."""
    for source in (env, os.environ):
        value = env_value(source, 'PI_STATE')  # sessions_pi_state.STATE_ENV names it in full
        if value:
            return Path(value)
    local = env.get('LOCALAPPDATA') or os.environ.get('LOCALAPPDATA')
    if platform == 'win32' and local:
        return state_dir(Path(local)) / 'pi'
    return state_dir(Path.home() / '.local' / 'state') / 'pi'


def pi_agent_dir(env: Mapping[str, str], platform: str = sys.platform) -> Path:
    """Pi's agent folder, as Pi's getAgentDir finds it (plan R2): PI_CODING_AGENT_DIR (a shell drive path such as
    /c/x made a Windows path on Windows, then a leading `~` expanded), else <home>/.pi/agent. An empty value counts as
    unset. Not copied from Pi: its file:// URL form."""
    home = _home(env, platform)
    given = env.get(AGENT_DIR_ENV)
    if not given:
        return home / '.pi' / 'agent'
    if platform == 'win32':
        given = _windows_shell_path(given)
    if given == '~':
        return home
    if given.startswith('~/') or (platform == 'win32' and given.startswith('~\\')):
        return home / given[2:]
    return Path(given)


def _home(env: Mapping[str, str], platform: str) -> Path:
    """The home Node's os.homedir reads first (USERPROFILE on Windows, HOME elsewhere), then the other, then
    Path.home()."""
    names = ('USERPROFILE', 'HOME') if platform == 'win32' else ('HOME', 'USERPROFILE')
    value = next((env[name] for name in names if env.get(name)), None)
    return Path(value) if value else Path.home()


def _windows_shell_path(path: str) -> str:
    """/c/x, /mnt/c/x, /cygdrive/c/x -> C:\\x; anything else as given (UNC //, a backslash: never)."""
    if not path.startswith('/') or path.startswith('//') or '\\' in path:
        return path
    match = _SHELL_DRIVE_PATH.fullmatch(path)
    if match is None:
        return path
    return match[1].upper() + ':\\' + (match[2] or '').replace('/', '\\')


def state_file(state_folder: Path, row: str) -> Path:
    """A bound row's state file: <pi state>/sessions/<row id>.json (spec D1). A name that is not a row id -> ValueError:
    a value read from elsewhere never becomes a path."""
    if not ROW_ID.fullmatch(row):
        raise ValueError(f'not a row id: {row!r}')
    return state_folder / SESSIONS_FOLDER / f'{row}.json'


def wake_file(row: str, state_folder: Path | None = None) -> Path:
    """A bound Pi row's wake file, beside its state file: <pi state>/sessions/<row id>.wake (spec D4; ruling T4c-a: the
    one source of its path). `state_folder` None: this process's {pi_state} (pi_state_dir). A name that is not a row
    id -> ValueError, as state_file."""
    if not ROW_ID.fullmatch(row):
        raise ValueError(f'not a row id: {row!r}')
    folder = pi_state_dir(os.environ) if state_folder is None else state_folder
    return folder / SESSIONS_FOLDER / f'{row}{WAKE_SUFFIX}'


def scratch_dir(row: str) -> Path:
    """A bound Pi row's scratch folder, <OS temp>/sinter-pi/<row id> (spec D6: write and edit allowed there besides
    its tree). A name that is not a row id -> ValueError, as state_file."""
    if not ROW_ID.fullmatch(row):
        raise ValueError(f'not a row id: {row!r}')
    return Path(tempfile.gettempdir()) / SCRATCH_FOLDER / row


def lock_file(state: Path) -> Path:
    """The state file's lock, beside it (ag_hook's naming)."""
    return state.with_name(state.name + '.lock')


def lock(path: Path, wait: float | None = None) -> bool:
    """Create `path` (O_EXCL) within `wait` seconds (None: LOCK_WAIT_S, the hooks'; sessions.py's writers wait longer);
    a lock older than LOCK_STALE_S was a killed hook's: removed."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    deadline = time.monotonic() + (LOCK_WAIT_S if wait is None else wait)
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except (FileExistsError, PermissionError):  # Windows: PermissionError while a delete is pending
            if _stale(path) and _removed(path):
                continue
        except OSError:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(LOCK_POLL_S)


def unlock(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()


@contextlib.contextmanager
def locked(path: Path, wait: float | None = None) -> Iterator[bool]:
    """lock(path, wait) around a with block: yields whether it was taken; removed after only when taken."""
    taken = lock(path, wait)
    try:
        yield taken
    finally:
        if taken:
            unlock(path)


def _stale(path: Path) -> bool:
    try:
        return time.time() - path.stat().st_mtime > LOCK_STALE_S
    except OSError:
        return False


def _removed(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except OSError:
        return False


def write_atomic(path: Path, data: Mapping[str, object]) -> bool:
    """Temp file + os.replace, REPLACE_TRIES tries; False when every one failed (the caller's next call writes
    again). The folder must exist (lock made it)."""
    temp = path.with_name(path.name + '.tmp')
    try:
        temp.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    except OSError:
        return False
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(temp, path)
            return True
        except OSError:
            if attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_S)
    with contextlib.suppress(OSError):
        temp.unlink()
    return False


def kept_keys(keys: list[str], pending_keys: set[str]) -> list[str]:
    """At most NOTIFIED_MAX notify keys: every pending one, then the newest of the rest (a key gone stays a while: a
    job started on an earlier day must not come back as new)."""
    keys = list(dict.fromkeys(keys))
    others = [key for key in keys if key not in pending_keys]
    dropped = set(others[:max(0, len(keys) - NOTIFIED_MAX)])
    return [key for key in keys if key not in dropped]
