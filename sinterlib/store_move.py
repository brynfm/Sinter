"""Moves Sinter's data between its own root `~/.sinter` and Claude Code's config folder, when Claude Code's install
comes (arrival) or goes (departure). Copy, check by hash, then the original is renamed, never deleted.
One rule for every write: a target file is written when it is absent, or still holds bytes the journal says came
from the other side; else it stays and the other version is named (a clash), kept with the original. No journal line
counts for an entry whose original is already renamed: what is in its old place now began anew. So a first move, a
stopped one and the opposite move after it are one case. The journal is there only while a move is unfinished."""
import contextlib
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import config, main_tool, own_root, roots
from sinterlib import plan as planning
from sinterlib.config import CLAUDE, CODEX, Refusal, posix
from sinterlib.old_names import NEW_STATE, OLD_STATE
from sinterlib.own_command import sinter_command

JOURNAL = 'moving.jsonl'  # in ~/.sinter, then with the original until its last check: {"file": rel, "sha": hex}
TEMP_SUFFIX = '.sntr-mv'  # short, and so is the whole name: a path near Windows' limit still has room for it
ARRIVAL_ASIDE, DEPARTURE_ASIDE = f'{roots.OWN}-moved-', f'{NEW_STATE}-moved-'  # in home; in Claude's config folder
SQLITE_HEADER = b'SQLite format 3\x00'
PLACE_TRIES = 3  # a target that changes under each try is another program's: a clash
OTHER = 'not a plain file'  # what _there says of a link or a folder where a file belongs
WRITE, SAME, KEEP, CLASH = 'write', 'same', 'keep', 'clash'  # _verdict's answers
SHA = re.compile(r'[0-9a-f]{64}')

NOTHING_WRITTEN = ' Nothing was written.'
LINK = ('{path} is a link. Sinter moves plain files and folders only: put the real one there, or move the link aside, '
        'then run this again.')
ODD = '{path} is no plain file, so Sinter does not move it. Move it aside, then run this again.'
DATABASE = ('{path} is a database, and this version of Sinter does not move those. Move it aside, then run this again.')
SEVERAL = ("Sinter's data is in more than one folder: {places}. Sinter cannot tell which one you want to keep. Leave "
           'that one where it is and move the others aside, then run this again.')
TOO_OLD = ("Sinter's data in {places} is from an old version, and this version cannot move it. Move that folder aside "
           'to go on without it: your copy stays where you put it. Then run this again.')
ALSO_ELSEWHERE = ("Codex works from {here}, but Sinter's data is also in {places}. Move that aside first, so that "
                  'Codex gets the right data, then run this again.')
OTHER_ACCOUNTS = ('Sinter is also installed for Claude Code in {folders}. Codex would work from there next, and not '
                  'find the data in {here}. Uninstall it there first (set CLAUDE_CONFIG_DIR to that folder), then run '
                  'this again.')
STOPPED = ("Moving Sinter's data stopped: {error}. Nothing is lost: the original is in {original}, and what was "
           'already copied is in {target}.')
IN_USE = ('{folder} is in use, so Sinter could not rename it. Nothing is lost: your data is already copied to '
          '{target}, and the original is in {original}. Close what uses that folder (a Codex chat, a '
          'terminal, an editor).')
FINISH = '{cause} To finish: {command}'
SET_FIRST, UNSET_FIRST = 'set CLAUDE_CONFIG_DIR to {folder}, then run ', 'unset CLAUDE_CONFIG_DIR, then run '
UNFINISHED = 'Codex is not finished: it has no Sinter folder to work from.{data}'
STILL_IN = ' Your data is still in {places}.'
UNSEEN = ('This terminal does not show which folder Codex works from. If Claude Code keeps its settings outside the '
          'usual place, set CLAUDE_CONFIG_DIR to that folder first and run this again: all may be well. If it does '
          'not, this sets Codex up again: {command}')

MOVES, MOVED = "Sinter's data moves to {target}.", "Sinter's data moved to {target}."
NO_DATA = 'There is no data of yours to move to {target}.'
MAIN_STAYS = ' Main tool stays {name}.'
FROM = '  From {source}: {count}.'
OTHER_HOLDS = '  {folder} holds no data of yours, so the data in the other Claude folder moves.'
CLASHES = '  Already there, so it stays as it is: {names}. The other version is kept in {folder}.'
STAYS = '  Not moved, stays in {folder}: {names}.'
ORIGINAL = '  The original is kept in {aside}. You can delete it once you see that all is well.'
ORIGINAL_CLASH = ('  The original is kept in {aside}. Before you delete it, look at {name} there first{more}: Sinter '
                  'works with another version of it now.')
UNSET = ('  CLAUDE_CONFIG_DIR still names {folder}: unset it, or Codex keeps looking for Sinter there.')
TWO_HOMES = ('Two Sinter homes: Sinter works from {claude}, and {own} holds data too. Run install to bring them '
             'together: {command}, then add --apply.')
LEFT = "Sinter's data is also in {places}. Codex works from {root} and does not see it. "
LEFT_MOVES = 'To move it there: {command}, then add --apply.'
LEFT_COPY = 'If Codex needs it, copy it to {target} yourself; else leave it where it is.'


@dataclass(frozen=True)
class Move:
    source: Path  # the state folder the data is in
    target: Path  # the state folder it goes to
    files: tuple[str, ...]  # relative to both
    clashes: tuple[tuple[str, Path], ...]  # (file, the state folder that keeps the other version)
    stays: tuple[str, ...]
    aside: Path  # where the original is kept
    arrives: bool = True
    unchecked: tuple[Path, ...] = ()  # originals of a stopped move: renamed, not compared again yet
    takes_main: bool = False  # the source's main tool replaces the target's; else it only fills a missing one
    main: str = ''  # the main tool both before and after, where one is saved
    named: Path | None = None  # the folder CLAUDE_CONFIG_DIR names while a departure plans
    worked_from: Path | None = None  # the folder Codex worked from where another has the data: its main tool counts

    @property
    def main_root(self) -> Path:
        return self.worked_from or self.source.parent


def _step(name: str, path: Path) -> None:
    """Called before and after each change: tests stop or interfere here."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line(rel: str, digest: str) -> bytes:
    """A journal line. ASCII: a file name need not be valid text."""
    return json.dumps({'file': rel, 'sha': digest}).encode('ascii') + b'\n'


def _shown(text: str) -> str:
    """One printed line: what no screen can print (half a character, a line break in a name) escaped."""
    return ''.join(each if each.isprintable() else each.encode('unicode_escape').decode('ascii') for each in text)


def _plain_rel(rel: object) -> bool:
    """A journal's path is data: only a relative one that stays inside the folder counts."""
    return isinstance(rel, str) and '\\' not in rel and ':' not in rel and \
        all(part not in ('', '.', '..') for part in rel.split('/'))


class _Journal:
    """What both sides held, in order. A line that cannot be read is skipped: that file then moves only where the
    target lacks it. `originals`: the state folders of originals renamed by a stopped move."""

    def __init__(self, path: Path, originals: Iterable[Path] = ()):
        self.path, self.originals = path, tuple(originals)
        self.held: dict[str, list[str]] = {}
        if config.is_link(path):
            raise Refusal(LINK.format(path=posix(path)))
        data = path.read_bytes() if path.is_file() else b''
        self.cut = bool(data) and not data.endswith(b'\n')  # a line a stop left half written
        for line in data.splitlines():
            try:
                entry = json.loads(line.decode('utf-8'))
                rel, digest = entry['file'], entry['sha']
            except (ValueError, KeyError, TypeError, RecursionError):
                continue
            if _plain_rel(rel) and isinstance(digest, str) and SHA.fullmatch(digest):
                self.held.setdefault(rel, []).append(digest)

    def is_renamed(self, rel: str) -> bool:
        """Whether an original already holds this file's top entry: its history is there and in the target."""
        return any(os.path.lexists(state / rel.split('/')[0]) for state in self.originals)

    def allows(self, rel: str, mine: str, there: str) -> bool:
        """The target's bytes came from the other side and are no newer than the source's."""
        if self.is_renamed(rel):
            return False
        known = self.held.get(rel, [])[::-1]
        return there in known and not (mine in known and known.index(mine) > known.index(there))

    def note(self, rel: str, digest: str) -> None:
        """Written before the file itself: a stop between the two leaves a line too many, never one too few."""
        if self.held.get(rel, [None])[-1] == digest:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, 'ab') as out:
            out.write((b'\n' if self.cut else b'') + _line(rel, digest))
            out.flush()
            os.fsync(out.fileno())
        self.cut = False
        self.held.setdefault(rel, []).append(digest)


# --- what is there ---------------------------------------------------------------------------------------------------

def _is_temp(path: Path) -> bool:
    return path.name.endswith(TEMP_SUFFIX)


def left_temp_files(state: Path) -> list[Path]:
    """Half copies a stopped move left in a state folder."""
    if not state.is_dir() or config.is_link(state):
        return []
    return [path for path in own_root.walk(state) if _is_temp(path) and path.is_file() and not config.is_link(path)]


def _not_data(state: Path) -> set[Path]:
    """Sinter's own files at the top of a state folder."""
    return {state / 'installed.json', *own_root.own_logs(state)}


def own_state(home: Path) -> bool:
    """Whether Sinter's own root holds data: any file in its state folder but the record and Sinter's own logs."""
    state = home / roots.OWN / NEW_STATE
    if not state.is_dir():
        return False
    skip = _not_data(state)
    return any(path not in skip and not _is_temp(path) and (config.is_link(path) or not path.is_dir())
               for path in own_root.walk(state))


def _read(path: Path) -> tuple[bytes, os.stat_result]:
    """A plain file's bytes; what lstat saw is what was opened."""
    before = os.lstat(path)
    if config.is_link(path):
        raise Refusal(LINK.format(path=posix(path)))
    if not stat.S_ISREG(before.st_mode):
        raise Refusal(ODD.format(path=posix(path)))
    with open(path, 'rb') as handle:
        info = os.fstat(handle.fileno())
        if not os.path.samestat(before, info):
            raise OSError(f'{posix(path)} changed while it was read')
        return handle.read(), info


def _scan(state: Path, names: Sequence[str] | None = None, skip: Iterable[Path] = ()) -> list[str]:
    """The data files under `state`, relative: all, or those under the top `names`. Refuses what cannot be
    moved whole."""
    if config.is_link(state):
        raise Refusal(LINK.format(path=posix(state)))
    if not state.is_dir():
        return []
    skipped = {*_not_data(state), *skip}
    tops = sorted(state.iterdir()) if names is None else [state / name for name in names]
    found = []
    for top in tops:
        if top in skipped or not os.path.lexists(top):
            continue
        inside = own_root.walk(top) if top.is_dir() and not config.is_link(top) else ()
        for path in (top, *inside):
            if config.is_link(path):
                raise Refusal(LINK.format(path=posix(path)))
            mode = os.lstat(path).st_mode
            if stat.S_ISDIR(mode) or _is_temp(path):
                continue
            if not stat.S_ISREG(mode):
                raise Refusal(ODD.format(path=posix(path)))
            with open(path, 'rb') as handle:
                if handle.read(len(SQLITE_HEADER)) == SQLITE_HEADER:
                    raise Refusal(DATABASE.format(path=posix(path)))
            rel = path.relative_to(state).as_posix()
            _line(rel, '')  # a name the journal could not hold stops the plan, not the move
            found.append(rel)
    return found


def _there(target: Path, rel: str) -> str | None:
    """The target's file by hash, None where there is none (by the file system: it knows whether case counts), OTHER."""
    if config.is_link(target):
        raise Refusal(LINK.format(path=posix(target)))
    path = target
    for part in rel.split('/')[:-1]:
        path /= part
        if not os.path.lexists(path):
            return None
        if config.is_link(path) or not path.is_dir():
            return OTHER
    path = target / rel
    if not os.path.lexists(path):
        return None
    return OTHER if config.is_link(path) or not path.is_file() else _sha(path.read_bytes())


def _verdict(rel: str, mine: str, there: str | None, journal: _Journal, takes_main: bool = False) -> str:
    """The rule for one file, the plan's and the apply's."""
    if there is None:
        return WRITE
    if there == mine:
        return SAME
    if rel == main_tool.MAIN_FILE:  # one word the install settles, never a clash
        return WRITE if takes_main and there != OTHER else KEEP
    return WRITE if journal.allows(rel, mine, there) else CLASH


def _clashes(move: Move) -> tuple[tuple[str, Path], ...]:
    """What the plan can already tell: nothing is written."""
    originals = [_state_in(aside) for aside in move.unchecked]
    sources = [(move.source, move.files, _Journal(_own_root(move) / JOURNAL, originals), _state_in(move.aside))]
    sources += [(state, _scan(state, skip=[state / JOURNAL]), _Journal(aside / JOURNAL), state)
                for aside, state in zip(move.unchecked, originals)]
    found, written = [], {}  # written: what the target holds by the time the next source is compared
    for state, files, journal, keeper in sources:
        for rel in files:
            mine = _sha(_read(state / rel)[0])
            verdict = _verdict(rel, mine, written.get(rel) or _there(move.target, rel), journal)
            if verdict == WRITE:
                written[rel] = mine
            elif verdict == CLASH:
                found.append((rel, keeper))
    return tuple(dict.fromkeys(found))


def _own_root(move: Move) -> Path:
    return (move.source if move.arrives else move.target).parent


def _state_in(aside: Path) -> Path:
    """An arrival keeps the whole `~/.sinter`; a departure only the entries it moved."""
    return aside / NEW_STATE if aside.name.startswith(ARRIVAL_ASIDE) else aside


def _unchecked(folder: Path, prefix: str) -> tuple[Path, ...]:
    """Originals in `folder` that still hold the journal: their move stopped before its last check."""
    try:
        names = sorted(name for name in os.listdir(folder) if name.startswith(prefix))
    except (FileNotFoundError, NotADirectoryError):
        return ()
    return tuple(folder / name for name in names
                 if not config.is_link(folder / name) and (folder / name / JOURNAL).is_file())


def _free(first: Path) -> Path:
    path, count = first, 1
    while os.path.lexists(path):
        count += 1
        path = first.with_name(f'{first.name}-{count}')
    return path


def moved_names() -> tuple[str, ...]:
    """What a departure takes along: the entries of the state folder that are the user's."""
    from sinterlib.moved_state import MOVED_STATE  # here: it loads the privacy scanner
    return MOVED_STATE


# --- plans ------------------------------------------------------------------------------------------------------------

def _claude_folders(env) -> list[Path]:
    """Every folder that can hold Claude Code's Sinter, recorded or left behind."""
    home = config.home_dir(env)
    try:
        names = sorted(name for name in os.listdir(home) if os.path.normcase(name).startswith('.claude-'))
    except FileNotFoundError:
        names = []
    found = {}
    for folder in (home / '.claude', config.config_dir(env), *(home / name for name in names)):
        found.setdefault(os.path.normcase(os.path.abspath(folder)), folder)
    return [folder for key, folder in found.items() if key != os.path.normcase(os.path.abspath(home / roots.OWN))]


def recorded_beside(env, claude: Path) -> list[Path]:
    """The other Claude folders with a record."""
    return [folder for folder in _claude_folders(env) if not roots._same(folder, claude) and roots.has_record(folder)]


def unset(env) -> dict:
    return {name: value for name, value in env.items() if name.upper() != 'CLAUDE_CONFIG_DIR'}


def naming(env, folder: Path) -> dict:
    return {**unset(env), 'CLAUDE_CONFIG_DIR': str(folder)}


def finish_command(env, tool: str, flags: str, folder: Path | None, arrives: bool = False,
                   named: Path | None = None) -> str:
    """What finishes a stopped move, from any terminal. `folder`: the Claude folder that command has to find, None: it
    must find none; `named`: what CLAUDE_CONFIG_DIR named (default: names) here."""
    command, bare = sinter_command(f'install {flags} --apply'), unset(env)
    named = named or (config.config_dir(env) if env.get('CLAUDE_CONFIG_DIR') else None)
    if named is None:
        return command
    if folder is None:
        return UNSET_FIRST + command
    if tool == CLAUDE:
        found = [config.config_dir(bare)]
    else:
        found = [roots.work_root(bare)] if arrives else _claude_folders(bare)
    is_found = any(roots._same(folder, each) for each in found)
    return ('' if is_found else SET_FIRST.format(folder=posix(folder))) + command


def codex_recorded(env) -> bool:
    return planning.record_path(config.harness_dirs(env, CODEX)[1]).is_file()


@contextlib.contextmanager
def _planning():
    """A plan's refusals: nothing was written, and an unreadable folder is one."""
    try:
        yield
    except Refusal as refusal:
        raise Refusal(_shown(f'{refusal}{NOTHING_WRITTEN}')) from None
    except (OSError, ValueError) as error:  # ValueError: a name the system cannot encode
        raise Refusal(_shown(f"Cannot read where Sinter's data is: {error}.{NOTHING_WRITTEN}")) from error


def plan_arrival(env, now: datetime, root: Path | None = None) -> Move | None:
    """`~/.sinter` into Claude Code's folder; None: nothing there. `root`: the Claude folder Sinter works from (default:
    the one this install writes; None too where another one keeps winning over it)."""
    home = config.home_dir(env)
    own = home / roots.OWN
    with _planning():
        unchecked = _unchecked(home, ARRIVAL_ASIDE)
        live = own_state(home) or (os.path.exists(own) and roots.has_record(own))
        if not live and not unchecked:
            return None
        claude = config.config_dir(env) if root is None else root
        others = recorded_beside(env, claude)
        if root is None and others and not roots._same(claude, home / '.claude'):
            return None
        if config.is_link(own):
            raise Refusal(LINK.format(path=posix(own)))
        source, target = own / NEW_STATE, claude / NEW_STATE
        files = tuple(_scan(source)) if live else ()
        prefix = f'{roots.OWN}/'
        stays = tuple(name.removeprefix(prefix) for name in own_root.kept(home)
                      if not name.startswith(f'{prefix}{NEW_STATE}/')) if live else ()
        aside = _free(home / f'{ARRIVAL_ASIDE}{now:%Y%m%d}') if live else unchecked[-1]
        main = (main_tool.read(claude) if roots.has_record(claude) else None) or main_tool.read(own) or ''
        move = Move(source, target, files, (), stays, aside, True,
                    (*unchecked, *_unchecked(claude, DEPARTURE_ASIDE)), main=main)
        return replace(move, clashes=_clashes(move))


def _data_in(state: Path) -> list[str]:
    """The user's data in a state folder, by name; the main tool's value alone is none."""
    if not state.is_dir():
        return []
    return [name for name in moved_names() if name != main_tool.MAIN_FILE and os.path.lexists(state / name)
            and ((state / name).is_file() or config.is_link(state / name)
                 or any(names for _, _, names in os.walk(state / name)))]


def _places(folder: Path) -> dict[Path, list[str]]:
    """Where a Claude folder has data of the user's, by name: its state folder, and each original of a stopped
    departure."""
    live = {folder / NEW_STATE: names} if (names := _data_in(folder / NEW_STATE)) else {}
    return live | {aside: _data_in(aside) or [main_tool.MAIN_FILE] for aside in _unchecked(folder, DEPARTURE_ASIDE)}


def _holding(env) -> dict[Path, dict[Path, list[str]]]:
    return {folder: places for folder in _claude_folders(env) if (places := _places(folder))}


def _shown_places(places: dict[Path, list[str]]) -> str:
    return ' and '.join(f'{posix(state)} ({", ".join(names)})' for state, names in places.items())


def _left_folder(env, installing: bool) -> tuple[Path, Path | None] | None:
    """(the Claude folder whose data goes to `~/.sinter`, the one Codex worked from where that is another, without
    data). The first: the recorded one being uninstalled, else the only one that holds data. None: nothing left, or
    Codex goes on in a recorded Claude folder."""
    home, here = config.home_dir(env), config.config_dir(env)
    folders = _claude_folders(env)
    recorded = [folder for folder in folders if roots.has_record(folder)]
    leaving = next((folder for folder in recorded if roots._same(folder, here)), None)
    if recorded and (installing or leaving is None):
        return None
    rest = [folder for folder in recorded if folder is not leaving]
    if rest and not (roots._same(here, home / '.claude')):
        return None
    if rest:
        raise Refusal(OTHER_ACCOUNTS.format(folders=', '.join(map(posix, rest)), here=posix(here / NEW_STATE)))
    holding = _holding(env)
    is_full = leaving is not None and any(roots._same(folder, leaving) for folder in holding)
    others = {folder: places for folder, places in holding.items()
              if leaving is None or not roots._same(folder, leaving)}
    old = {folder / OLD_STATE: names for folder in folders if (names := _data_in(folder / OLD_STATE))}
    places = _shown_places({state: names for each in (*others.values(), old) for state, names in each.items()})
    if is_full and places:
        raise Refusal(ALSO_ELSEWHERE.format(here=posix(here / NEW_STATE), places=places))
    if len(others) + len(old) > 1:
        raise Refusal(SEVERAL.format(places=places))
    if old:
        raise Refusal(TOO_OLD.format(places=places))
    if not others:
        return (leaving, None) if leaving is not None else None
    claude, worked_from = next(iter(others)), leaving or home / '.claude'
    # no uninstall under way: only one that stopped leaves the word there without a record
    if leaving is None and (roots._same(claude, worked_from) or main_tool.read(worked_from) is None):
        worked_from = None
    return claude, worked_from


def plan_departure(env, now: datetime, installing: bool = False) -> Move | None:
    """MOVED_STATE into `~/.sinter`; None: no Codex record, or Codex goes on in another Claude folder. `installing`:
    Codex's own install, which writes that record: the data an uninstalled Claude Code left behind."""
    if not installing and not codex_recorded(env):
        return None
    own = config.home_dir(env) / roots.OWN
    with _planning():
        left = _left_folder(env, installing)
        if left is None:
            return None
        claude, worked_from = left
        if worked_from is not None and os.path.lexists(main_tool.file(worked_from)):
            _read(main_tool.file(worked_from))
        for folder in (own, own / NEW_STATE):
            if config.is_link(folder):
                raise Refusal(LINK.format(path=posix(folder)))
        source, target = claude / NEW_STATE, own / NEW_STATE
        names = moved_names()
        files = tuple(rel for rel in _scan(source, names) if worked_from is None or rel != main_tool.MAIN_FILE)
        skip = _not_data(source)
        stays = tuple(path.name for path in sorted(source.iterdir()) if path not in skip
                      and path.name not in names) if source.is_dir() else ()
        unchecked = _unchecked(claude, DEPARTURE_ASIDE)
        going = [name for name in names if os.path.lexists(source / name)]
        reused = next((aside for aside in unchecked
                       if not files or not any(os.path.lexists(aside / name) for name in going)), None)
        takes_main = not installing or not roots.has_record(own)  # the root in use has the word
        main = (main_tool.read(worked_from or claude) if takes_main else None) or main_tool.read(own) or ''
        move = Move(source, target, files, (), stays, reused or _free(claude / f'{DEPARTURE_ASIDE}{now:%Y%m%d}'), False,
                    (*unchecked, *_unchecked(own.parent, ARRIVAL_ASIDE)), takes_main,
                    '' if main == CLAUDE else main,
                    config.config_dir(env) if env.get('CLAUDE_CONFIG_DIR') else None, worked_from)
        return replace(move, clashes=_clashes(move))


# --- the move -------------------------------------------------------------------------------------------------------

def _place_new(temp: str, path: Path) -> bool:
    """`temp` as `path` unless something is there by now: the file system decides, in one step."""
    place = os.rename if os.name == 'nt' else os.link  # either fails where a file is
    for left in range(applying.REPLACE_TRIES, 0, -1):
        try:
            place(temp, path)
            return True
        except FileExistsError:
            return False
        except PermissionError:  # Windows: a virus scanner holds the new file a moment
            if os.name == 'nt' and left == 1:
                raise
            if os.name != 'nt':
                break
            time.sleep(applying.REPLACE_PAUSE_SECONDS)
        except OSError:
            if os.name == 'nt':
                raise
            break
    if os.path.lexists(path):
        return False
    os.replace(temp, path)  # a file system without hard links
    return True


def _write(target: Path, rel: str, data: bytes, info: os.stat_result, there: str | None) -> bool:
    """`data` as the target's `rel`, with the source's time, through a checked file beside it; False: the target is no
    longer what `there` says, so nothing was written."""
    path = target / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix='', suffix=TEMP_SUFFIX, dir=path.parent)
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.utime(temp, ns=(info.st_atime_ns, info.st_mtime_ns))
        os.chmod(temp, stat.S_IMODE(info.st_mode) | stat.S_IWUSR)
        if Path(temp).read_bytes() != data:
            raise OSError(f'the copy of {rel} differs from the original')
        _step('place', path)
        if there is None:
            return _place_new(temp, path)
        if _there(target, rel) != there:
            return False
        applying._replace(temp, path)
        return True
    finally:
        with contextlib.suppress(OSError):
            os.unlink(temp)


def _settle(state: Path, target: Path, rel: str, journal: _Journal, takes_main: bool) -> bool:
    """One file by the rule; True: a clash, the target's stays."""
    data, info = _read(state / rel)
    mine = _sha(data)
    for _ in range(PLACE_TRIES):
        there = _there(target, rel)
        verdict = _verdict(rel, mine, there, journal, takes_main)
        if verdict == CLASH:
            return True
        if verdict != KEEP:
            journal.note(rel, mine)
        if verdict != WRITE:
            return False
        if _write(target, rel, data, info, there):
            _step('placed', target / rel)
            return False
    return True


def _set_aside(move: Move, journal: _Journal) -> Path:
    """The original renamed, the journal with it; the folder that holds it now."""
    if move.arrives:
        aside = _free(move.aside)
        _rename(move.source.parent, aside, move)
        return aside
    entries = [name for name in moved_names() if os.path.lexists(move.source / name)]
    aside = move.aside
    if aside not in move.unchecked or any(os.path.lexists(aside / name) for name in entries):
        aside = _free(aside)
        aside.mkdir()
    # a reused original's own lines, then this run's; none for an entry renamed before: its next check stays strict
    known = {**_Journal(aside / JOURNAL).held,
             **{rel: digests for rel, digests in journal.held.items() if not journal.is_renamed(rel)}}
    applying.write_bytes(aside / JOURNAL, b''.join(_line(rel, digest) for rel, digests in known.items()
                                                   for digest in digests))
    for name in entries:  # the main tool's file first: alone, it would not call for the rest of the move
        _rename(move.source / name, aside / name, move)
    return aside


def _rename(source: Path, target: Path, move: Move) -> None:
    _step('rename', source)
    try:
        applying._replace(str(source), target)
    except PermissionError as error:
        raise Refusal(IN_USE.format(folder=posix(source), target=posix(move.target),
                                    original=_originals(move, target if move.arrives else target.parent))) from error
    _step('renamed', target)


def _check_again(aside: Path, target: Path) -> list[str]:
    """What reached the original after its files were copied, by the rule. Its clashes."""
    state, journal = _state_in(aside), _Journal(aside / JOURNAL)
    return [rel for rel in _scan(state, skip=[state / JOURNAL]) if _settle(state, target, rel, journal, False)]


def _originals(move: Move, aside: Path) -> str:
    """Where the original is while a move is half done."""
    tops = [move.source] if move.arrives else [move.source / name for name in moved_names()]
    found = [move.source] if any(map(os.path.lexists, tops)) else []
    for each in dict.fromkeys((aside, *move.unchecked)):
        with contextlib.suppress(OSError):  # not made yet
            found += [each] if set(os.listdir(each)) - {JOURNAL} else []
    return ' and '.join(map(posix, found or [move.source]))


def _to_settle(move: Move) -> list[tuple[Path, str]]:
    """(state folder, file) of each file the move copies."""
    found = [(move.source, rel) for rel in _scan(move.source, None if move.arrives else moved_names())
             if move.worked_from is None or rel != main_tool.MAIN_FILE]
    word = main_tool.file(move.main_root)
    return found + ([(word.parent, word.name)] if move.worked_from is not None and word.is_file() else [])


def _run(move: Move, held: list[Path]) -> list[tuple[str, Path]]:
    """The move; its clashes. `held`: ends with the folder that keeps the original, for whoever catches a stop."""
    originals = [_state_in(aside) for aside in move.unchecked]
    own_journal, clashes = _own_root(move) / JOURNAL, []
    for folder in (_own_root(move), move.source, move.target):
        if config.is_link(folder):
            raise Refusal(LINK.format(path=posix(folder)))
    with contextlib.suppress(OSError):  # a stopped run's half copies
        for left in left_temp_files(move.target):
            left.unlink()
    if move.files or move.worked_from is not None or (move.arrives and move.aside not in move.unchecked):
        journal, stayed = _Journal(own_journal, originals), []
        for turn in ('copy', 'compare'):  # the second finds what the source got meanwhile
            _step(turn, move.source)
            stayed += [rel for state, rel in _to_settle(move)
                       if _settle(state, move.target, rel, journal, move.takes_main)]
        held.append(_set_aside(move, journal))
        clashes += [(rel, _state_in(held[-1])) for rel in stayed]
    asides = [aside for aside in dict.fromkeys((held[-1], *move.unchecked)) if (aside / JOURNAL).is_file()]
    for aside in asides:
        _step('check', aside)
        clashes += [(rel, _state_in(aside)) for rel in _check_again(aside, move.target)]
    for journal_file in (own_journal, *(aside / JOURNAL for aside in asides)):
        _step('close', journal_file)
        journal_file.unlink(missing_ok=True)
    if move.worked_from is not None and not config.is_link(main_tool.file(move.worked_from)):
        main_tool.file(move.worked_from).unlink(missing_ok=True)  # as an uninstall does: no record, no word
    return clashes


def apply(move: Move) -> list[str]:
    """The move, and its lines. A refusal: both sides whole, and the same command goes on from there."""
    held = [move.aside]
    try:
        clashes = _run(move, held)
    except Refusal as refusal:
        raise Refusal(_shown(str(refusal))) from None
    except (OSError, ValueError) as error:
        raise Refusal(_shown(STOPPED.format(error=str(error).rstrip('.'), original=_originals(move, held[-1]),
                                            target=posix(move.target)))) from error
    return lines(replace(move, aside=held[-1], clashes=tuple(dict.fromkeys(clashes))), True)


# --- what a person reads ----------------------------------------------------------------------------------------------

def _original_line(aside: Path, clashes: Sequence[tuple[str, Path]]) -> str:
    here = [folder / rel for rel, folder in clashes if folder == _state_in(aside)]
    if not here:
        return ORIGINAL.format(aside=posix(aside))
    return ORIGINAL_CLASH.format(aside=posix(aside), name=here[0].relative_to(aside).as_posix(),
                                 more=', then at the others named above' if here[1:] else '')


def lines(move: Move, applied: bool) -> list[str]:
    """The move as the plan or the apply tells it."""
    moving = bool(move.files or move.unchecked)
    first = (MOVED if applied else MOVES) if moving else NO_DATA
    out = [first.format(target=posix(move.target))
           + (MAIN_STAYS.format(name=main_tool.NAMES[move.main]) if move.main else '')]
    if move.worked_from is not None:
        out.append(OTHER_HOLDS.format(folder=posix(move.worked_from)))
    if move.files:
        count = len(move.files)
        out.append(FROM.format(source=posix(move.source), count='1 file' if count == 1 else f'{count} files'))
    for keeper in dict.fromkeys(folder for _, folder in move.clashes):
        out.append(CLASHES.format(names=', '.join(rel for rel, folder in move.clashes if folder == keeper),
                                  folder=posix(keeper)))
    if move.stays:
        out.append(STAYS.format(folder=posix(move.aside if move.arrives else move.source), names=', '.join(move.stays)))
    if moving or move.arrives:
        out += [_original_line(aside, move.clashes) for aside in dict.fromkeys((move.aside, *move.unchecked))]
    if move.named is not None:
        out.append(UNSET.format(folder=posix(move.named)))
    return [_shown(line) for line in out]


def unfinished(env) -> str:
    """Codex's install is recorded and no folder it can work from is (a departure stopped before Codex's part): what is
    left and the command that finishes it, else ''. A Claude folder only another terminal names looks the same."""
    try:
        places = (*_claude_folders(env), config.home_dir(env) / roots.OWN)
        if not codex_recorded(env) or any(map(roots.has_record, places)):
            return ''
        left = _holding(env)
        was_own = own_root.works_there(config.home_dir(env), CODEX)
    except (OSError, Refusal):  # unreadable is not "no record"
        return ''
    command = finish_command(env, CODEX, '--harness codex', next(iter(left), None))
    if not left and not was_own:
        return _shown(UNSEEN.format(command=command))
    places = _shown_places({state: names for each in left.values() for state, names in each.items()})
    data = STILL_IN.format(places=places) if left else ''
    return _shown(FINISH.format(cause=UNFINISHED.format(data=data), command=command))


def left_lines(env, root: Path, moving: Move | None = None) -> list[str]:
    """One line for each Claude folder whose data Codex, working from `root`, does not see. `moving`: a planned move."""
    is_own = roots._same(root, config.home_dir(env) / roots.OWN)
    going = moving.source.parent if moving is not None else root
    out = []
    try:
        for folder, places in _holding(env).items():
            if roots._same(folder, root) or roots._same(folder, going):
                continue
            how = LEFT_MOVES.format(command=sinter_command('install --harness codex')) \
                if is_own and not roots.has_record(folder) else LEFT_COPY.format(target=posix(root / NEW_STATE))
            out.append(_shown(LEFT.format(places=_shown_places(places), root=posix(root)) + how))
    except (OSError, ValueError):  # it only informs
        return []
    return out


def works_from(env) -> Path | None:
    """The folder Codex works from; None: its scripts could not tell either."""
    for each in (env, unset(env)):
        with contextlib.suppress(Refusal):
            return roots.install_root(each)[0]
    return None


def status_lines(env) -> list[str]:
    homes, root = two_homes(env), works_from(env)
    left = left_lines(env, root) if root is not None and codex_recorded(env) and not unfinished(env) else []
    return ([homes] if homes else []) + left


def two_homes(env) -> str | None:
    """One line while Sinter works from Claude Code's folder and `~/.sinter` holds data too."""
    home = config.home_dir(env)
    try:
        if not own_state(home):
            return None
        claude = next((folder for folder in _claude_folders(env) if roots.has_record(folder)), None)
    except OSError:
        return None
    if claude is None:
        return None
    tool = CODEX if codex_recorded(env) else CLAUDE
    return TWO_HOMES.format(claude=posix(claude), own=posix(home / roots.OWN),
                            command=sinter_command(f'install --harness {tool}'))
