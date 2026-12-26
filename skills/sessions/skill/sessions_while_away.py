"""`mode --while-away yes|no`: the user's permission, per project, that the coordinator decides ordinary questions while
they are away. Two halves, both needed: the setting `whileAway` in the project's database, and the section from
while-away.md in the instruction file, which the project's chats read. Given only at the user's own terminal; taken
back there, or by the coordinator's own process with the user's words. `why_not` is the one question others ask.
Part of sessions.py, one module per area."""
from __future__ import annotations

import dataclasses
import subprocess
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

import git_start
import sessions_store as store  # beside this script: the project's sessions database
from instruction_files import BothHold, locate, normal, section_file, section_text, split
from sessions_base import _line, _parse_stamp, process_state, Refusal, _stamp, State
from sessions_claude_md import (both_text, file_label, project_file, project_state, _put_back, _read_or_none,
                                remove_section, section_hash, section_state, skipped_text, template_text, _unread_text,
                                write_section, _written_hash)
from sessions_coordination import Coordinator, coordinator_process
from sessions_directory import _session_caller, _terminal_caller
from sessions_files import _reading, _writing
from sessions_mode import AUTONOMOUS, read_mode
from sessions_seat import closed_to_seat, project_seat

# What a yes covers. Raised when a later version lets the coordinator decide more: a yes given for less then counts as
# no until the user gives a new one. Never raised for wording.
PERMISSION = 1
SETTING = 'whileAway'  # {'on': True, 'at', 'permission'}; taken back by the coordinator: {'on': False, 'at', 'by', 'words'}
HEADING = '## Decisions: while the user is away'
WRITTEN_KEY = 'whileAwayWritten'  # settings key: hash of the section as written
TEMPLATE_PATH = Path(__file__).with_name('while-away.md')
NAMED = 'the while-away section'
SAID = 'while the user is away: '
GIVE = 'in the user\'s own terminal: sessions.py mode --while-away yes'
COVERED = ('the coordinator already decides in an autonomous project: --while-away yes changes nothing here. It can '
           'be given once the project is attended.')
GONE_WHEN_ATTENDED = 'taken back: the project is autonomous, and attended again its questions wait for the user.'
EDITED = '{named} in {file} is edited by hand, nothing changed: take it out yourself, then run this again.'
KEPT = '{named} in {file} is edited by hand: it stays, remove it yourself.'
WORDS_WITH_NO = "--words goes with --while-away no: the user's words, relayed by the coordinator."
NOT_COORDINATOR = ("--while-away no --words is the coordinator's, from its proven own process. The user takes it back in "
                   'their own terminal: sessions.py mode --while-away no.')
NOTHING_STANDS = 'No permission stands here: nothing to take back.'


@dataclasses.dataclass(frozen=True)
class Change:
    """One write of an instruction file, to take back when a later step of the switch fails."""
    path: Path
    before: bytes | None
    after: bytes | None

    def undo(self) -> None:
        if self.after != self.before:
            _put_back(self.path, self.after, self.before)


def why_not(conn: store.Connection | None, project: Path) -> str | None:
    """Why the coordinator may not decide for the user in this project, by the permission alone; None = allowed. `conn`:
    the caller's open connection (None: no database yet). Never raises: what cannot be read is a no."""
    try:
        return _setting_problem(conn) or _section_problem(conn, project)
    except Exception as error:  # fail closed: any other answer than a proven yes is a reason
        return f'the permission cannot be read ({type(error).__name__})'


def _setting_problem(conn: store.Connection | None) -> str | None:
    try:
        kept = store.get_setting(conn, SETTING) if conn is not None else None
    except ValueError:  # not JSON
        return f'the stored permission cannot be read: a new yes is needed ({GIVE})'
    if kept is None:
        return f'the user has not allowed it for this project ({GIVE})'
    record = kept if isinstance(kept, dict) else {}
    if record.get('on') is False:
        return f'the user took it back ({_when(record.get("at"))})'
    given, at = record.get('permission') if record.get('on') is True else None, record.get('at')
    if type(given) is not int or not isinstance(at, str) or _parse_stamp(at) is None:  # a bool is an int: not here
        return f'the stored permission cannot be read: a new yes is needed ({GIVE})'
    if given < PERMISSION:
        return f'the yes was given when the coordinator could decide less: a new yes is needed ({GIVE})'
    return None


def _section_problem(conn: store.Connection | None, project: Path) -> str | None:
    written = store.get_setting(conn, WRITTEN_KEY) if conn is not None else None
    try:
        path = section_file(project, HEADING)
        state = section_state(path, template_text(TEMPLATE_PATH), written if isinstance(written, str) else None, HEADING)
    except BothHold as both:
        return both_text(both)
    except OSError as error:
        return _unread_text(error)
    if state == 'missing':
        return f'{NAMED} is not in {path.name}'
    if state not in ('same', 'older template'):
        return f'{NAMED} in {path.name} is edited by hand'  # the user may have narrowed it, which code cannot read
    return skipped_text(project, HEADING, NAMED)


def _when(at: object) -> str:
    moment = _parse_stamp(at) if isinstance(at, str) else None
    return moment.astimezone().strftime('%Y-%m-%d %H:%M') if moment is not None else 'time unknown'


def put_in(project: Path) -> Change:
    """The section written, with its hash; an edited one, or both files holding it: Refusal, nothing changed."""
    path, template = project_file(project, HEADING), template_text(TEMPLATE_PATH)
    before = _read_or_none(path)
    if write_section(path, template, written=_written_hash(project, WRITTEN_KEY), heading=HEADING) == 'refused-edited':
        raise Refusal(EDITED.format(named=NAMED, file=path.name))
    change = Change(path, before, _read_or_none(path))
    try:
        with _writing(project) as conn:
            store.set_setting(conn, WRITTEN_KEY, section_hash(template))
    except BaseException:
        change.undo()
        raise
    return change


def take_out(project: Path) -> Change | None:
    """The section taken out; one edited by hand, or in both files, stays and is named. None: nothing was written."""
    try:
        path = project_file(project, HEADING)
    except Refusal as refusal:
        print(refusal)
        return None
    template, written = template_text(TEMPLATE_PATH), _written_hash(project, WRITTEN_KEY)
    if section_state(path, template, written, HEADING) == 'missing':  # most projects: no lock, no write
        return None
    before = _read_or_none(path)
    if remove_section(path, template, written=written, heading=HEADING) == 'edited-kept':
        print(KEPT.format(named=NAMED, file=path.name))
        return None
    return Change(path, before, _read_or_none(path))


def settle(project: Path) -> None:
    """`mode attended`: the section back where the user's yes stands, else out. The switch itself is made: what goes
    wrong here is said, and without its section the permission counts as no."""
    with _reading(project) as conn:
        stands = _setting_problem(conn) is None
    try:
        if stands:
            put_in(project)
        else:
            take_out(project)
    except (Refusal, OSError) as error:
        print(error)


def run_while_away(root: Path, env: Mapping[str, str], now: datetime, value: str, words: str | None,
                   state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`mode --while-away yes|no`. A session's `no` with words is the coordinator's; everything else the terminal's."""
    if value == 'no' and words is not None and 'CLAUDE_CODE_SESSION_ID' in env:
        return _take_back(root, env, now, words, state_of)
    project = _terminal_caller(root, env)
    if value == 'yes' and words is not None:
        raise Refusal(WORDS_WITH_NO)
    is_autonomous = read_mode(project) == AUTONOMOUS  # the no only tightens: it goes through all the same
    if value == 'yes':
        if is_autonomous:
            raise Refusal(COVERED)
        change = put_in(project)
        try:
            with _writing(project) as conn:
                store.set_setting(conn, SETTING, {'on': True, 'at': _stamp(now), 'permission': PERMISSION})
        except BaseException:
            change.undo()
            raise
    else:
        with _writing(project) as conn:
            store.set_setting(conn, SETTING, None)
        try:
            take_out(project)
        except (Refusal, OSError) as error:  # the setting is what opens: it goes whatever the file does
            print(error)
    if not show(project):
        print(SAID + (GONE_WHEN_ATTENDED if is_autonomous else 'not allowed; questions wait for the user.'))
    return 0


def _take_back(root: Path, env: Mapping[str, str], now: datetime, words: str,
               state_of: Callable[[int, int | None], State]) -> int:
    """The user's no, relayed. The setting alone: an instruction file is written from the user's terminal only."""
    said = _line('--words', words)
    caller = _session_caller(root, env)
    seated = project_seat(caller.root)
    holder = seated.record if seated is not None else None
    if not isinstance(holder, Coordinator) or coordinator_process(caller, holder, state_of) is not True:
        closed = closed_to_seat(caller.root, 'mode --while-away no --words')
        raise Refusal(f'{closed} {NOT_COORDINATOR}' if closed is not None else NOT_COORDINATOR)
    with _writing(caller.root) as conn:
        if not _is_set(conn):
            print(NOTHING_STANDS)
            return 0
        store.set_setting(conn, SETTING, {'on': False, 'at': _stamp(now), 'by': caller.session_id, 'words': said})
    print(SAID + (GONE_WHEN_ATTENDED if read_mode(caller.root) == AUTONOMOUS else
                  'taken back; questions wait for the user from now on.'))
    if project_state(caller.root, '', heading=HEADING) != 'missing':
        print(f"{NAMED} in {file_label(caller.root, HEADING)} goes with the next switch at the user's terminal.")
    return 0


def _is_set(conn: store.Connection | None) -> bool:
    """A setting that is there and not taken back; a damaged one too."""
    try:
        kept = store.get_setting(conn, SETTING) if conn is not None else None
    except ValueError:
        return True
    return kept is not None and not (isinstance(kept, dict) and kept.get('on') is False)


def show(project: Path) -> bool:
    """What `mode` prints of the permission; False: nothing, in a project that has neither the setting nor the section."""
    is_there = project_state(project, '', heading=HEADING) != 'missing'
    with _reading(project) as conn:
        if not is_there and not _is_set(conn):
            return False
        if read_mode(project) == AUTONOMOUS:
            problem = _setting_problem(conn)
            print(f'{SAID}the coordinator decides anyway, the project is autonomous. Attended again: '
                  + ("the user's yes still stands." if problem is None else f'not allowed: {problem}.'))
        else:
            problem = why_not(conn, project)
            kept = store.get_setting(conn, SETTING) if conn is not None and problem is None else None
            print(f'{SAID}not allowed: {problem}.' if problem is not None or not isinstance(kept, dict) else
                  f'{SAID}the coordinator may decide ordinary questions here (allowed since {_when(kept.get("at"))}).')
    if is_there and _is_uncommitted(project):
        print(f'{NAMED} in {file_label(project, HEADING)} is not committed: chats in a worktree see it once it is.')
    return True


def _is_uncommitted(project: Path) -> bool:
    """The section differs from the last commit's; False where git does not answer."""
    try:
        path = section_file(project, HEADING)
        here = section_text(path, HEADING)
        if here is None or path.is_symlink():  # a link's blob holds a path, no section
            return False
        listed = git_start.text(project, 'ls-tree', 'HEAD', '--', path.name)
        if not listed:
            return listed is not None  # git answers: the file is in no commit
        blob = git_start.git(project, 'cat-file', 'blob', listed.split()[2])
    except (BothHold, OSError, IndexError, subprocess.SubprocessError):
        return False
    if blob.returncode != 0:
        return False
    body = split(blob.stdout)[1]
    found, _ = locate(body, HEADING)
    return found is None or normal(body[found[0]:found[1]].decode('utf-8', 'replace')) != normal(here)
