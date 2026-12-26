"""land's state layer (landing-gate spec G1-G3, j208): git started one way (run_git), the main tree, the batch record
`<git common dir>/sinter/open-batch.json` and the landing lock beside it, lane trees by branch, the printed lines. Every
function that writes takes the folder it writes in (the tests check it lies under their temp folder).
Part of sessions.py, one module per area (j203)."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import git_start
import sessions_land_hooks
from outside_hook_process import pid_view
from push_range import AS_SENT
from sessions_base import NO_WINDOW, State, process_creation_time, process_state
from sessions_batch import GIT_SECONDS, _relative, plan_word
from sessions_land_tests import tests_text
from sessions_lanes import WINDOWS, LaneRules, _fold, glob_match
from sessions_links import is_linked
from sessions_worktrees import AGENT_PREFIX, BRANCH_PREFIX, _blocks, has_own_config, owner_in_view

RECORD_VERSION = 1
STATE_FOLDER = 'sinter'  # under the git common dir: every worktree of the repo sees the one record and lock
OLD_STATE_FOLDER = 'cide'  # reader: an earlier product name's folder; its record is read when the new folder has none
RECORD_NAME = 'open-batch.json'
LOCK_NAME = 'land.lock'
REPLACE_TRIES = 3  # os.replace or remove on PermissionError (Windows: a reader holds the record)
REPLACE_PAUSE_SECONDS = 0.1
LOCK_EMPTY_SECONDS = 30  # an empty or unparsable lock older than this was left by a run that died writing it
LOCK_PENDING_SECONDS = 1.0  # Windows: the last holder's lock still being deleted, waited this long
LOCK_PAUSE_SECONDS = 0.05
AGENT_NAME_MOST = 64  # characters of the agent-<id> folder name
AGENT_NAME = re.compile(f'[A-Za-z0-9._-]{{1,{AGENT_NAME_MOST}}}')  # copy of hooks/worktree-create.py NAME
LANE_STATES = ('open', 'landed', 'given-up')
LANDING_KEYS = ('land_base', 'head', 'rebased_from', 'tests', 'time')
NL = chr(10)
NUL = bytes(1)  # git -z field separator
DIGEST_CHUNK = 1 << 20
WORKTREES_FOLDER = '.claude/worktrees/'  # lane trees: never main's state


class LandError(Exception):
    """A refusal or fault of land: str() is the text printed (one reason line, or a heading and one path a line),
    `code` the exit code."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code = code


@dataclass
class Landing:
    land_base: str
    head: str  # the landed tip
    rebased_from: str
    tests: str
    time: str  # now.isoformat(timespec='seconds')


@dataclass
class Lane:
    task: str
    agent: str | None
    owned: list[str]  # sorted distinct span paths, globs kept
    state: str  # one of LANE_STATES
    pending: Landing | None  # the whole landing about to happen: a rerun after a kill prints the same line
    landings: list[Landing]


@dataclass
class BatchRecord:
    plan: str  # plan_key
    number: int
    ref: str
    base: str
    head: str
    snapshot: str
    lanes: list[Lane]


@dataclass(frozen=True)
class _Holder:
    pid: int
    start: int | None
    command: str
    time: str
    view: str  # pid_view of the run that wrote the lock


# -- git --------------------------------------------------------------------------------------------


# Every git here: the landing tree lies deeper than main, past 260 characters Windows git stops; ignored elsewhere
LONG_PATHS = ('-c', 'core.longpaths=true')


NO_RECORD = ('Nothing was started in {folder}: {why}. Land reads a work tree by its record in {main} alone. Look at it '
             'by hand (`git worktree list` in {main} shows what git knows), then again.')
WORKTREE_CONFIG = ('Nothing was started in {folder}: {main} gives its work trees settings of their own '
                   '(extensions.worktreeConfig, set by git sparse-checkout), and one could then name programs for git '
                   'to start. Turn it off: `git sparse-checkout '
                   'disable` in each work tree that uses it, `git config --unset extensions.worktreeConfig` in {main}, '
                   'delete each {main}/.git/worktrees/<name>/config.worktree, then again.')
NO_STORE = ('Nothing was started in {folder}: {main}/.git is no plain folder (a submodule, a store kept elsewhere, a '
            'link), so main holds no record land could read the work tree by. Merge it by hand.')
LED_AWAY = ('{who}: {file} does not lead to its record in {main}, so nothing was started there. Look by hand: commits '
            'may lie where it leads. Once it is a file with the one line `gitdir: {record}`, again.')


def run_git(folder: Path, *args: str, mutating: bool = False, data: bytes | None = None,
            tree: git_start.Tree | None = None) -> subprocess.CompletedProcess[bytes]:
    """git in `folder`, output as bytes; the land modules start git only here. A read is killed after GIT_SECONDS; a
    mutating run (rebase, its abort, merge) has no timeout (killed mid-way it leaves the tree half done) and auto gc
    off. stdin closed unless `data`: Git for Windows asks y/n on a held file only when it can read an answer. Replace
    refs and grafts off: diff/log/merge-base would read a stand-in while merge and push carry real objects. A
    question goes by git_start: no hook, filter or fetch of the folder's runs for it. `tree`: `folder` is that worktree
    of main's, judged by main's record, whatever its own `.git` says; a status of main itself is asked so too. A merge,
    a rebase and a `worktree add` run no hook a commit could have brought (sessions_land_hooks)."""
    env = {**os.environ, **AS_SENT}
    hooks: tuple[str, ...] = ()
    if mutating and (_verb(args)[:1] in (('merge',), ('rebase',)) or _verb(args)[:2] == ('worktree', 'add')):
        made = [arg for arg in args if os.path.isabs(arg)] if _verb(args)[:1] == ('worktree',) else []
        chosen = sessions_land_hooks.choice(folder, *made, tree=tree, env=env)
        chosen.tell()
        hooks = chosen.options
    command = [*LONG_PATHS, *(('-c', 'gc.auto=0') if mutating else ()), *hooks, *args]
    own = False
    if tree is None and not mutating and _verb(args)[:1] == ('status',):
        tree = _itself(folder)
        own = tree is None
    try:
        if tree is not None or own or args[0] in git_start.QUESTIONS and not mutating:
            return git_start.git(folder, *command, data=data, seconds=None if mutating else GIT_SECONDS, env=env,
                                 tree=tree, own=own)
        return subprocess.run(['git', *command], cwd=folder, capture_output=True, input=data, env=env,
                              stdin=None if data is not None else subprocess.DEVNULL,
                              timeout=None if mutating else GIT_SECONDS,
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    except git_start.NoRecord as error:
        raise _no_record(tree or git_start.Tree(folder, folder), error) from None
    except (OSError, ValueError) as error:  # ValueError: a form git_start does not start
        raise LandError(2, f'Cannot run git in {folder}: {error}') from None
    except subprocess.TimeoutExpired:
        raise LandError(2, f'git {" ".join(args[:1])} ran past {GIT_SECONDS} s in {folder}.') from None


def ask_git(where: Path | git_start.Tree, *args: str, **more: Any) -> subprocess.CompletedProcess[bytes]:
    """run_git in main (a Path), or in a worktree of it (a Tree)."""
    if isinstance(where, git_start.Tree):
        return run_git(Path(where.folder), *args, tree=where, **more)
    return run_git(where, *args, **more)


def _verb(args: tuple[str, ...]) -> tuple[str, ...]:
    """`args` from git's verb on."""
    at = 0
    while at < len(args) and args[at].startswith('-'):
        at += 2 if args[at] == '-c' else 1
    return args[at:]


def _itself(folder: Path) -> git_start.Tree | None:
    """`folder` as the main tree it is; None: its `.git` is no plain folder (a submodule, a store kept elsewhere)."""
    tree = git_start.Tree(folder, folder)
    try:
        tree.place()
    except git_start.NoRecord:
        return None
    return tree


def _no_record(tree: git_start.Tree, error: git_start.NoRecord) -> LandError:
    if _itself(Path(tree.main)) is None:
        words = NO_STORE
    else:
        words = WORKTREE_CONFIG if 'extensions.worktreeConfig' in str(error) or has_own_config(tree) else NO_RECORD
    return LandError(1, words.format(folder=tree.folder, main=tree.main, why=error))


def own_tree(main: Path, folder: Path, who: str) -> git_start.Tree:
    """`folder` as main's record knows it; LandError 1 when it has none, or the folder's own `.git` file leads
    elsewhere: the test run and its counter, started in there, ask git by that file."""
    tree = git_start.Tree(main, folder)
    try:
        tree.place()
        record = tree.record()
    except git_start.NoRecord as error:
        raise _no_record(tree, error) from None
    if not _leads_to(folder, record):
        raise LandError(1, LED_AWAY.format(who=who, file=folder / '.git', main=main,
                                             record=Path(record).as_posix()))
    return tree


def _leads_to(folder: Path, record: str) -> bool:
    file = folder / '.git'
    try:
        if is_linked(file) or not file.is_file():
            return False
        pointer = file.read_text(encoding='utf-8', errors='surrogateescape')
    except OSError:
        return False
    if not pointer.startswith('gitdir: '):
        return False
    told = os.path.join(folder, pointer[len('gitdir: '):].rstrip('\r\n'))
    if os.path.normcase(os.path.normpath(told)) == os.path.normcase(os.path.normpath(record)):
        return True
    if told.replace('\\', '/').startswith('//'):  # looking there sends the user's login to that machine
        return False
    try:
        return os.path.normcase(os.path.realpath(told)) == os.path.normcase(os.path.realpath(record))
    except (OSError, ValueError):
        return False


def _text(raw: bytes) -> str:
    return raw.decode('utf-8', errors='replace').strip()


def main_tree(cwd: Path) -> Path:
    """The main tree, resolved: the first block of `git worktree list --porcelain`. cwd in a linked worktree ->
    LandError 2: land moves the main branch, checked out in the main tree only."""
    found = _place(cwd)
    listed = run_git(cwd, 'worktree', 'list', '--porcelain')
    blocks = _blocks(_text(listed.stdout)) if listed.returncode == 0 else []
    if not blocks or 'worktree' not in blocks[0]:
        raise LandError(2, f'Not a git repository: {cwd}')
    main = Path(blocks[0]['worktree']).resolve()
    if _fold(str(found.top)) != _fold(str(main)):
        raise LandError(2, f'Run land from the main tree {main}, not a linked worktree.')
    return main


def common_dir(main: Path) -> Path:
    """The repo's git common dir, resolved: one for every worktree, asked once per command."""
    return _place(main).common


def _place(folder: Path) -> git_start.Place:
    found = git_start.place(folder)
    if found is None:
        run_git(folder, 'rev-parse', '--show-toplevel')  # no git, or one that hangs: refused here, by its own cause
        raise LandError(2, f'Not a git repository: {folder}')
    return found


def plan_key(plan: Path) -> str:
    """The record's name for a plan (absolute: callers make it so): resolved posix path, case-folded on Windows."""
    return _fold(plan.resolve().as_posix())


def lane_branch(agent: str) -> str:
    return BRANCH_PREFIX + AGENT_PREFIX + agent


def lane_tree(main: Path, agent: str) -> Path | None:
    """The worktree on the agent's lane branch, resolved; None when no worktree has it checked out."""
    ran = run_git(main, 'worktree', 'list', '--porcelain')
    if ran.returncode != 0:
        raise LandError(2, f'Not a git repository: {main}')
    branch = 'refs/heads/' + lane_branch(agent)
    for block in _blocks(_text(ran.stdout)):
        if block.get('branch') == branch and 'worktree' in block:
            return Path(block['worktree']).resolve()
    return None


def on_batch_ref(main: Path, record: BatchRecord) -> None:
    """Main's tree is on the branch the batch opened on; another branch or a detached HEAD stops for the owner."""
    symbolic = run_git(main, 'symbolic-ref', '-q', 'HEAD')
    ref = symbolic.stdout.decode('utf-8', errors='replace').strip()
    if symbolic.returncode != 0 or ref != record.ref:
        raise LandError(1, f'Main is on {ref if symbolic.returncode == 0 and ref else "a detached HEAD"}, the batch '
                           f'opened on {record.ref}: stop for the owner.')


# -- the snapshot -----------------------------------------------------------------------------------


def snapshot(main: Path, plan: Path, number: int, rules: LaneRules) -> str:
    """First 16 hex of sha256 over the main tree's status entries (spec G4 rev 3), in git's order: each kept entry's
    bytes, a rename's or copy's source, the sha256 of its path's working-tree bytes. Left out: the plan, its ledger
    folder, this batch's temp files, lane trees, unwatched globs; a rename or copy only when both its paths are.
    Reads only: no record write, no lock. git failure ->
    LandError 2, never a hash."""
    ran = run_git(main, '--no-optional-locks', 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if ran.returncode != 0:
        raise LandError(2, f'git status failed in {main}: {_text(ran.stderr)}')
    fields = ran.stdout.split(NUL)
    if fields and fields[-1] == b'':
        fields.pop()
    excluded = _excluded(main, plan, number, rules)
    total = hashlib.sha256()
    index = 0
    while index < len(fields):
        entry = fields[index]
        index += 1
        source = None
        if (b'R' in entry[:2] or b'C' in entry[:2]) and index < len(fields):  # X or Y column: `XY new`, then source
            source = fields[index]
            index += 1
        path = entry[3:].decode('utf-8', errors='surrogateescape')
        if excluded(path) and (source is None or excluded(source.decode('utf-8', errors='surrogateescape'))):
            continue  # a rename or copy counts while either side is watched
        total.update(entry if source is None else entry + NUL + source)
        total.update(NUL + _digest(main / path).encode('ascii') + NUL)
    return total.hexdigest()[:16]


def _excluded(main: Path, plan: Path, number: int, rules: LaneRules) -> Callable[[str], bool]:
    """Whether a status path is the batch's own or unwatched; compared folded (case-blind on Windows)."""
    relative = _relative(plan, main)
    plan_path = None if relative is None else _fold(relative)
    prefixes = (_fold(f'.superpowers/sdd/{plan.stem}/'), _fold(WORKTREES_FOLDER))
    globs = (f'temp/batch{number}-task-*', *rules.unwatched)

    def excluded(path: str) -> bool:
        folded = _fold(path)
        return folded == plan_path or folded.startswith(prefixes) or any(glob_match(glob, path) for glob in globs)
    return excluded


def _digest(path: Path, is_link: Callable[[str], bool] = os.path.islink,
            readlink: Callable[[str], str] = os.readlink) -> str:
    """sha256 hex of a file's bytes, of a symlink's text (never followed: git tracks the text); `-` when absent, a
    folder or unreadable (no exception escapes)."""
    digest = hashlib.sha256()
    try:
        if is_link(str(path)):
            return hashlib.sha256(os.fsencode(readlink(str(path)))).hexdigest()
        if not path.is_file():
            return '-'
        with open(path, 'rb') as file:
            for chunk in iter(lambda: file.read(DIGEST_CHUNK), b''):
                digest.update(chunk)
    except (OSError, ValueError):
        return '-'
    return digest.hexdigest()


# -- the batch record -------------------------------------------------------------------------------


def _state_folder(common: Path) -> Path:
    folder = common / STATE_FOLDER
    if is_linked(folder):
        raise LandError(2, f'{folder} is a link: a landing keeps its record in a folder of its own there. Remove the '
                           'link, then again.')
    try:
        folder.mkdir(exist_ok=True)
    except OSError as error:
        raise LandError(2, f'Cannot create {folder}: {error}') from None
    return folder


def read_record(common: Path) -> BatchRecord | None:
    """The open batch; None when there is none. Unreadable, malformed or another version -> LandError 2."""
    for path in _record_paths(common):
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            continue
        except OSError as error:
            raise LandError(2, f'Cannot read {path}: {error}') from None
        return _parse_record(path, raw)
    return None


def _record_paths(common: Path) -> list[Path]:
    """Where a record may sit, best first: the state folder, then an earlier product name's (never both when equal;
    never through a link: a close deletes it there)."""
    return [common / folder / RECORD_NAME for folder in dict.fromkeys((STATE_FOLDER, OLD_STATE_FOLDER))
            if folder == STATE_FOLDER or not is_linked(common / folder)]


def _parse_record(path: Path, raw: bytes) -> BatchRecord:
    try:
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError('not a JSON object')
        version = _value(data, 'version', 'the record')
    except ValueError as error:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise LandError(2, f'{path} is not a batch record: {error}') from None
    if isinstance(version, bool) or not isinstance(version, int) or version != RECORD_VERSION:
        raise LandError(2, f'{path} has version {json.dumps(version)}; this sessions.py reads version '
                           f'{RECORD_VERSION}.')
    try:
        return _record(data)
    except ValueError as error:
        raise LandError(2, f'{path} is not a batch record: {error}') from None


def _value(data: object, key: str, where: str) -> Any:
    if not isinstance(data, dict):
        raise ValueError(f'{where} is not a JSON object')
    if key not in data:
        raise ValueError(f'{where} has no "{key}"')
    return data[key]


def _string(data: object, key: str, where: str) -> str:
    value = _value(data, key, where)
    if not isinstance(value, str):
        raise ValueError(f'{where} "{key}" is not a string')
    return value


def _list(data: object, key: str, where: str) -> list[Any]:
    value = _value(data, key, where)
    if not isinstance(value, list):
        raise ValueError(f'{where} "{key}" is not a list')
    return value


def _landing(data: object, where: str) -> Landing:
    return Landing(*(_string(data, key, where) for key in LANDING_KEYS))


def _lane(data: object, where: str) -> Lane:
    agent = _value(data, 'agent', where)
    if agent is not None and not isinstance(agent, str):
        raise ValueError(f'{where} "agent" is not a string or null')
    owned = _list(data, 'owned', where)
    if not all(isinstance(path, str) for path in owned):
        raise ValueError(f'{where} "owned" holds a non-string')
    state = _string(data, 'state', where)
    if state not in LANE_STATES:
        raise ValueError(f'{where} "state" is {json.dumps(state)}, not one of {", ".join(LANE_STATES)}')
    pending = _value(data, 'pending', where)
    landings = _list(data, 'landings', where)
    return Lane(_string(data, 'task', where), agent, owned, state,
                None if pending is None else _landing(pending, f'{where}.pending'),
                [_landing(item, f'{where}.landings[{index}]') for index, item in enumerate(landings)])


def _record(data: dict[str, Any]) -> BatchRecord:
    where = 'the record'
    number = _value(data, 'number', where)
    if isinstance(number, bool) or not isinstance(number, int):
        raise ValueError(f'{where} "number" is not an integer')
    lanes = _list(data, 'lanes', where)
    ref, base, head = (_string(data, key, where) for key in ('ref', 'base', 'head'))
    if any(word.startswith('-') for word in (ref, base, head)):  # git gets them as arguments
        raise ValueError(f'{where} "ref", "base" or "head" begins with a dash')
    return BatchRecord(_string(data, 'plan', where), number, ref, base, head, _string(data, 'snapshot', where),
                       [_lane(lane, f'lanes[{index}]') for index, lane in enumerate(lanes)])


def write_record(common: Path, record: BatchRecord | None) -> None:
    """Write the record, or delete it (None), so a reader sees the old file or the new, never half: a temp file in the
    same folder, then os.replace. A Windows reader holding it -> REPLACE_TRIES tries, then LandError 75; a folder or
    temp file this process may not write (sandbox) -> 2 naming it. An earlier product name's record (read when this
    one is absent): a write puts this one first, then removes it (a failed write leaves it, the open batch, readable);
    a close (None) removes it first, then this one (T3-N1: else, between the two, it comes back as the open batch)."""
    folder = _state_folder(common)
    path = folder / RECORD_NAME
    earlier = _record_paths(common)[1:]
    if record is None:
        _remove_each([*earlier, path])
    else:
        _write_new(path, record)
        _remove_each(earlier)


def _remove_each(paths: list[Path]) -> None:
    for path in paths:
        _retried(functools.partial(_remove, path), path, 'remove')


def _write_new(path: Path, record: BatchRecord) -> None:
    write_whole(path, json.dumps({'version': RECORD_VERSION, **asdict(record)}, indent=2) + NL)


def write_whole(path: Path, text: str) -> None:
    """`text` to `path`, a reader seeing the old file or the new, never half: temp `<name>.<pid>.tmp` beside it, fsync,
    os.replace; the temp gone after either way. Callers write under land_lock, whose holder removes killed runs'
    temps."""
    temp = path.parent / f'{path.name}.{os.getpid()}.tmp'
    try:
        temp.unlink(missing_ok=True)
        with open(temp, 'xb') as handle:  # its name can be guessed: a link waiting there is not followed
            handle.write(text.encode('utf-8'))
            handle.flush()
            os.fsync(handle.fileno())  # the bytes on disk before the name points at them
    except OSError as error:
        _discard(temp)
        raise LandError(2, f'Cannot write {temp}: {error}') from None
    try:
        _retried(lambda: os.replace(temp, path), path, 'replace')
    finally:
        _discard(temp)  # already gone after a replace


def _remove(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def _discard(path: Path) -> None:
    with contextlib.suppress(OSError):
        os.remove(path)


def _retried(step: Callable[[], None], path: Path, verb: str) -> None:
    for attempt in range(REPLACE_TRIES):
        try:
            step()
            return
        except PermissionError:
            if attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_SECONDS)
        except OSError as error:
            raise LandError(2, f'Cannot {verb} {path}: {error}') from None
    raise LandError(75, f'{path.name} held by another process: {path}; run again.')


def no_pending(main: Path, plan: Path, record: BatchRecord, but: str | None = None) -> None:
    """A lane's write-ahead landing not finished (lane `but` aside: its own run recovers it): its rerun completes it
    before anything else changes the record or main (final review I1)."""
    for lane in record.lanes:
        if lane.pending is not None and lane.task != but:
            raise LandError(1, f'Task {lane.task} has a pending landing: rerun sessions.py land '
                               f'{plan_word(plan, main)} {lane.task} first.')


def this_batch(common: Path, plan: Path, number: int | None = None) -> BatchRecord:
    """The open batch when it is the plan's (and Batch `number`, when given); else LandError 1."""
    record = read_record(common)
    if record is None:
        raise LandError(1, 'No open batch: sessions.py land --open <plan> <n> first.')
    if record.plan != plan_key(plan) or (number is not None and record.number != number):
        raise LandError(1, f'Open batch is Batch {record.number} of {record.plan}: sessions.py land --status.')
    return record


# -- the landing lock -------------------------------------------------------------------------------


@contextlib.contextmanager
def land_lock(common: Path, command: str, now: datetime) -> Iterator[None]:
    """<common>/sinter/land.lock held for the body (spec G2): created exclusive, holding pid, process start, command,
    time and pid view. Another holder -> LandError 75, unless it is of this pid view, in view (owner_in_view: never
    inside the Bash sandbox) and its process is gone (a reused pid has another start): then taken over, once, and said.
    Every record write runs under it, so a temp record found then is a killed run's leftover: removed. Released only
    while the file still holds this process."""
    folder = _state_folder(common)
    path = folder / LOCK_NAME
    mine = _Holder(os.getpid(), process_creation_time(os.getpid()), command, now.isoformat(timespec='seconds'),
                   pid_view())
    _take(path, mine)
    try:
        for stray in folder.glob(f'{RECORD_NAME}.*.tmp'):
            _discard(stray)
        yield
    finally:
        if _holds(path, mine):
            _release(path)


def _holds(path: Path, mine: _Holder) -> bool:
    try:
        seen = _seen(path)
    except OSError:  # unreadable: left as it is
        return False
    holder = _holder(seen[0]) if seen is not None else None
    return holder is not None and (holder.pid, holder.start, holder.view) == (mine.pid, mine.start, mine.view)


def _release(path: Path) -> None:
    """Remove this run's lock. Windows: a run reading it at that moment makes the remove fail (Python opens files
    without FILE_SHARE_DELETE): retried as a record write is; still refused -> left, and a later run takes it over
    once this process has ended."""
    for attempt in range(REPLACE_TRIES):
        try:
            os.remove(path)
            return
        except PermissionError:
            if attempt + 1 < REPLACE_TRIES:
                time.sleep(REPLACE_PAUSE_SECONDS)
        except OSError:  # gone already, or a fault a retry does not mend
            return


def _take(path: Path, mine: _Holder) -> None:
    retried = False
    taken: _Holder | None = None  # the ended holder this run removed: said once this run holds the lock
    pending_until: float | None = None
    was_there = False  # a holder's: the wait ends busy
    while True:
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if retried:  # another run took it between our two tries: it holds it
                raise _held(path, mine) from None
            taken = _free(path, mine)
            retried = True
        except PermissionError as error:
            # Windows: a holder's lock is being deleted. None there at the end of the wait: refused (sandbox).
            pending_until = time.monotonic() + LOCK_PENDING_SECONDS if pending_until is None else pending_until
            was_there = was_there or os.path.lexists(path)
            if not WINDOWS or time.monotonic() >= pending_until:
                if WINDOWS and was_there:
                    raise LandError(75, _broken(path)) from None
                raise LandError(2, f'Cannot create the landing lock {path}: {error}') from None
            time.sleep(LOCK_PAUSE_SECONDS)
        except OSError as error:
            raise LandError(2, f'Cannot create the landing lock {path}: {error}') from None
    try:
        os.write(handle, json.dumps({'pid': mine.pid, 'start': mine.start, 'command': mine.command,
                                     'time': mine.time, 'view': mine.view}).encode('utf-8'))
    except OSError as error:
        os.close(handle)
        _discard(path)
        raise LandError(2, f'Cannot write the landing lock {path}: {error}') from None
    os.close(handle)
    if taken is not None:
        print(f'Took over the landing lock from pid {taken.pid} ({taken.command}, {taken.time}): it had ended.')


def _free(path: Path, mine: _Holder) -> _Holder | None:
    """Remove a lock left by a run of this pid view that ended, or left empty or broken past LOCK_EMPTY_SECONDS: the
    ended holder removed, else None. LandError 75 while it is held. Returns too when it went or changed meanwhile:
    the caller's one retry then decides."""
    try:
        seen = _seen(path)
    except OSError:
        raise LandError(75, _broken(path)) from None
    if seen is None:
        return None
    raw, _, modified = seen
    holder = _holder(raw)
    if holder is None:
        if time.time() - modified <= LOCK_EMPTY_SECONDS:
            raise LandError(75, _broken(path))
        _remove_if_same(path, seen)
        return None
    if holder.view != mine.view or not _ended(holder):
        raise LandError(75, _held_text(path, holder, mine.view))
    return holder if _remove_if_same(path, seen) else None


def _seen(path: Path) -> tuple[bytes, tuple[int, int, int], float] | None:
    """The lock's bytes, identity (device, file id, mtime ns) and mtime; None when it is gone."""
    try:
        info = path.stat()
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    return raw, (info.st_dev, info.st_ino, info.st_mtime_ns), info.st_mtime


def _remove_if_same(path: Path, seen: tuple[bytes, tuple[int, int, int], float]) -> bool:
    """Remove the lock if it is still the file judged: another run that took it over first has written its own,
    which this one must not delete. The check and the remove are two calls: the gap between them is the only race."""
    try:
        now = _seen(path)
    except OSError:
        return False
    if now is None or now[:2] != seen[:2]:
        return False
    try:
        os.remove(path)
    except OSError:
        return False
    return True


def _holder(raw: bytes) -> _Holder | None:
    try:
        data = json.loads(raw.decode('utf-8'))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    pid, start, command, stamp = data.get('pid'), data.get('start'), data.get('command'), data.get('time')
    view = data.get('view', 'host')  # a lock written before views counts as the host's (ruling T2a review I1)
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if start is not None and (isinstance(start, bool) or not isinstance(start, int)):
        return None
    if not isinstance(command, str) or not isinstance(stamp, str) or not isinstance(view, str):
        return None
    return _Holder(pid, start, command, stamp, view)


def _ended(holder: _Holder) -> bool:
    try:
        return owner_in_view(holder.pid) and process_state(holder.pid, holder.start) is State.GONE
    except OSError:  # ctypes or the OS could not answer: held. Any other fault is a bug: raised
        return False


def _held(path: Path, mine: _Holder) -> LandError:
    try:
        seen = _seen(path)
    except OSError:
        seen = None
    holder = _holder(seen[0]) if seen is not None else None
    return LandError(75, _held_text(path, holder, mine.view) if holder is not None else _broken(path))


def _held_text(path: Path, holder: _Holder, view: str) -> str:
    if holder.view != view:
        return (f'Landing lock {path} is held from another pid view (pid {holder.pid}, {holder.command}): delete it '
                'only when no landing runs in the other view.')
    if not _seen_here(holder.pid):  # it may have ended: this run cannot tell (final review F5)
        return (f'Landing lock {path} is held by pid {holder.pid} ({holder.command}), which this run cannot see (the '
                'Bash sandbox): run land outside the sandbox, or delete the lock only when no landing runs.')
    return f'Landing in progress (pid {holder.pid}, {holder.command}): {path}. Run again when it ends.'


def _seen_here(pid: int) -> bool:
    """Whether owner_in_view can judge the pid here; an OS fault reads seen (the plain held line, as _ended holds)."""
    try:
        return owner_in_view(pid)
    except OSError:
        return True


def _broken(path: Path) -> str:
    return f'Landing lock {path} is being written or broken: run again; remove it once no land runs.'


# -- printed lines ----------------------------------------------------------------------------------


def batch_line(record: BatchRecord) -> str:
    return f'Batch {record.number}: BASE {record.base}; snapshot {record.snapshot}'


def landing_line(task: str, landing: Landing) -> str:
    return (f'Task {task}: landed {landing.land_base}..{landing.head}; rebased {landing.rebased_from} -> '
            f'{landing.head}; tests: {tests_text(landing.tests)}')
