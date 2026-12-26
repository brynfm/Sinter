"""A protected landing while a chat outside Claude coordinates, asked of the user and answered by their press in VS Code: the
ask `land` writes, what the windows read (`landings` of `offer --json`), `land --allow`. The press is proven (sessions_press)
before anything is read; only it writes a decided line as USER_PRESS, for one branch at one commit with the files the user was
shown. Part of sessions.py, one module per area."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

import sessions_land_worktree as worktree
import sessions_press as press
import sessions_relayed as relayed
import sessions_store as store
from sessions_ask_items import Ask
from sessions_base import _one_line, _parse_stamp, _stamp
from sessions_files import _reading, _writing, load_session_files, once_saved, SessionFile
from sessions_land_hooks import tree_folders
from sessions_land_state import _text, common_dir, LandError, run_git
from sessions_relayed import USER_PRESS
from sessions_seat import outside_seat
from sessions_store import Connection, sanitize

SETTING = 'landing_asks'
OPEN, YES, NO = 'open', 'yes', 'no'
OPEN_MOST = 5
COUNTED_HOURS = 24  # an older question holds no place: what nobody can answer would stop every other branch
SHOWN_MOST = 10  # each costs git calls at every look of every window; an older one still stands in Needs you
NO_HOURS = 24  # the same commit is not asked about again so soon
ASK_AGAIN_MINUTES = 15  # a question still open comes up anew no sooner: a chat that runs land in a loop must not nag
PLACE = 'VS Code'  # the decided line's `where`
PATH_MAX = 300  # characters: VS Code cuts a question at 1000, and a file it cannot name whole takes no yes
UNREADABLE = '\ufffd'  # stands in a path git gave in bytes that are no text

WHY = 'Let {branch} land on main? It changes {files} Sinter. VS Code asks you: answer there.'
DETAIL = 'Only a press in VS Code on this PC can say yes: an answer given anywhere else lands nothing.'
ASKED = ('On this PC VS Code asks the user, as a{ask}, whether {branch} may land: it changes {files} Sinter. Nothing landed. '
         'After the yes run this line again: {again}\n'
         'If no question shows there, this landing waits for a Claude coordinator.')
NOT_PLAIN = ('\nOne of these files has a name VS Code cannot show whole, or a short name of Windows (like CLAUDE~1), so it can take '
             'no yes: rename that file and land the new commit.')
SAID_NO = ('The user said no to {branch} at {commit} in VS Code, {when}. VS Code does not ask about the same commit again for '
           '{hours} hours: change what the user would not have, commit, and land the new commit. Nothing landed.')
TOO_MANY = ('{count} landings wait for the user\'s answer in VS Code already, and more are not asked at once: land again once '
            'one of them is answered. Nothing landed.')
NOT_NEWEST = ('VS Code asks the user about a branch\'s newest commit only, and {commit} is not the newest of {branch} ({tip} is): '
              'land that one. Nothing landed.')
RENAMED = ('Main moved or renamed files that {branch} changes, so the landing would change files the user is not asked about: '
           '{paths}. Rebase {branch} onto main in its own tree, then land the new commit. Nothing landed.')
NO_RECORD = ('VS Code could ask the user about this landing, but this chat has no record to put the question on: register it '
             'first (/sessions), then land again. Nothing landed.')
FORM = 'land --allow is VS Code\'s, after the user\'s press: --allow <branch> <full sha> <files hash> [--no] --pressed. Nothing changed.'
NO_PROJECT = 'git cannot say which project this folder belongs to. Nothing changed.'
LOOK_AGAIN = ('That landing no longer stands as you were asked: its branch or its files changed, it landed or was withdrawn, or '
              'a Claude chat coordinates again. Nothing changed. If it still waits, VS Code asks you again once its chat runs its '
              'land line again.')
ALLOWED = '{branch} may land at {commit}, by your press (d{number}). Its chat lands it.'
REFUSED = 'Not allowed: {branch} at {commit}. Nothing lands.'
NOT_A_LANDING = "the user's press allows a landing, never this"
NO_PRESS = 'no press of the user stands behind it, or it was for an earlier state of the branch'


@dataclass(frozen=True)
class LandingAsk:
    """One question about one branch at one commit, on the record of the chat that lands it."""
    branch: str
    sha: str
    job: int | None
    session: str
    ask: int
    at: str
    state: str = OPEN
    ended_at: str = ''
    decision: int | None = None  # a yes: its decided line
    files: tuple[str, ...] = ()  # a yes: what the user was shown


# -- the store: one settings row -----------------------------------------------------------------------------------------

def _entry(item: object) -> LandingAsk | None:
    """None: not one this module wrote (the store is same-user writable)."""
    try:
        entry = LandingAsk(**item)  # type: ignore[arg-type]
        files = tuple(entry.files)
    except TypeError:
        return None
    words = (entry.branch, entry.sha, entry.session, entry.at, entry.state, entry.ended_at, *files)
    if not all(isinstance(word, str) for word in words) or type(entry.ask) is not int or worktree.NAME.fullmatch(
            entry.branch) is None:
        return None
    return replace(entry, files=files)


def _entries(conn: Connection) -> list[LandingAsk]:
    held = store.get_setting(conn, SETTING)
    return [entry for entry in map(_entry, held if isinstance(held, list) else []) if entry is not None]


def names_ask(conn: Connection, ask_id: int) -> bool:
    """A landing asks the user by this ask, whatever its state; a record that cannot be read may name any."""
    held = store.get_setting(conn, SETTING)
    entries = [_entry(each) for each in held] if isinstance(held, list) else [None] if held is not None else []
    return any(entry is None or entry.ask == ask_id for entry in entries)


def _save(conn: Connection, entries: Iterable[LandingAsk]) -> None:
    store.set_setting(conn, SETTING, [asdict(entry) for entry in entries])


def _within(stamp: str, hours: float, now: datetime) -> bool:
    moment = _parse_stamp(stamp)
    return moment is not None and moment > now - timedelta(hours=hours)


def _record(files: Mapping[str, SessionFile], session_id: str) -> SessionFile | None:
    return next((file for file in files.values() if session_id and session_id in (file.session_id, *file.former_ids)), None)


def _put(files: Mapping[str, SessionFile], entry: LandingAsk) -> tuple[SessionFile, Ask] | None:
    """The ask on its chat's record; None once the chat withdrew it."""
    file = _record(files, entry.session)
    found = next((item for item in file.asks if item.id == entry.ask), None) if file is not None else None
    return (file, found) if file is not None and found is not None else None


# -- what the landing changes, from git ----------------------------------------------------------------------------------

def _tip(main: Path, branch: str) -> str | None:
    ran = run_git(main, 'rev-parse', '--verify', '--quiet', 'refs/heads/' + branch)
    return _text(ran.stdout) or None if ran.returncode == 0 else None


def guarded(main: Path, commit: str) -> list[str] | None:
    """Every path from the merge base to `commit` that land or push-main wants an OK for, sorted; None: main holds it, or
    nothing ties the two."""
    ran = run_git(main, 'merge-base', 'HEAD', commit)
    base = _text(ran.stdout)
    if ran.returncode != 0 or not base or base == commit:
        return None
    return guarded_between(main, base, commit)


def guarded_between(main: Path, base: str, commit: str) -> list[str]:
    from sessions_pi_land import _changed, _name, protected_paths, PROTECTED_BRANCH  # call time, both: git's readers are
    from sessions_push_main import guide_over, protected, REMOTE_REF  # needed only while such a question is open
    names = [_name(changed) for changed in _changed(main, base, commit)]
    guide, _ = guide_over(main, _judged_by(main, REMOTE_REF), commit)
    return sorted({*protected_paths(names, (*PROTECTED_BRANCH, *tree_folders(main))), *protected(names, guide)})


def _judged_by(main: Path, remote: str) -> str:
    """What a push is judged by, origin's main; a project without one: main as it stands here."""
    return remote if run_git(main, 'rev-parse', '--verify', '--quiet', remote + '^{commit}').returncode == 0 else 'HEAD'


def _files_now(main: Path, entry: LandingAsk) -> list[str] | None:
    """`guarded` while the question still stands: the branch at the commit asked about, and not landed."""
    from sessions_land_branch import read_branch_record  # call time: it sits above this module
    if _tip(main, entry.branch) != entry.sha or entry.sha in read_branch_record(common_dir(main), entry.branch, 'wt')[0].landed:
        return None
    return guarded(main, entry.sha)


def files_hash(commit: str, files: Iterable[str]) -> str:
    return hashlib.sha256(json.dumps([commit, *sorted(files)]).encode('utf-8')).hexdigest()


def is_plain(files: Iterable[str]) -> bool:
    """Each can be shown whole and as it is: the user's yes is to names they could read. A short name hides the long one."""
    from sessions_pi_land import SHORT_NAME  # call time, as in `guarded_between`
    return all(path.isprintable() and UNREADABLE not in path and len(path) <= PATH_MAX and SHORT_NAME.search(path) is None
               for path in files)


def _counted(files: list[str]) -> str:
    return '1 file that guards' if len(files) == 1 else f'{len(files)} files that guard'


# -- the ask ---------------------------------------------------------------------------------------------------------------

def asks_user(main: Path) -> bool:
    """A chat outside Claude coordinates, and a press can be proven here."""
    return press.PLATFORM == 'win32' and outside_seat(main) is not None


def asked(main: Path, caller_id: str, branch: str, commit: str, landing: Iterable[str], now: datetime) -> LandError:
    """The question put to the user, or why it is not: a refusal of the landing either way. `landing`: the guarded paths of
    the rebased branch."""
    tip = _tip(main, branch)
    if tip != commit:
        return LandError(1, NOT_NEWEST.format(commit=commit, branch=branch, tip=tip))
    files = guarded(main, commit) or []
    if (moved := moved_paths(branch, landing, files)) is not None:
        return moved
    with _writing(main) as conn:
        entries, records = _entries(conn), load_session_files(main)
        said_no = next((entry for entry in entries if (entry.branch, entry.sha, entry.state) == (branch, commit, NO)
                        and _within(entry.ended_at, NO_HOURS, now)), None)
        if said_no is not None:
            moment = _parse_stamp(said_no.ended_at)
            when = f'{moment.astimezone():%Y-%m-%d %H:%M}' if moment is not None else said_no.ended_at
            return LandError(1, SAID_NO.format(branch=branch, commit=commit, when=when, hours=NO_HOURS))
        file = _record(records, caller_id)
        if file is None:
            return LandError(1, NO_RECORD)
        waiting = [entry for entry in entries if entry.state == OPEN and _put(records, entry) is not None]
        same = next((entry for entry in waiting if (entry.branch, entry.sha, entry.session)
                     == (branch, commit, file.session_id)), None)
        if same is None:
            if sum(entry.branch != branch and _within(entry.at, COUNTED_HOURS, now) for entry in waiting) >= OPEN_MOST:
                return LandError(1, TOO_MANY.format(count=OPEN_MOST))
            for entry in entries:
                if entry.branch == branch and entry.state != NO:
                    _withdrawn(conn, entry)
            job = _job(conn, branch, file)
            number = store.add_ask(conn, file.session_id, {
                'why': WHY.format(branch=branch, files=_counted(files)), 'at': _stamp(now), 'job': job, 'detail': DETAIL})
            same = LandingAsk(branch, commit, job, file.session_id, number, _stamp(now))
            _save(conn, [*(entry for entry in entries if entry.branch != branch or entry.state == NO), same])
        elif not _within(same.at, ASK_AGAIN_MINUTES / 60, now):
            older, same = same, replace(same, at=_stamp(now))
            _save(conn, [same if entry == older else entry for entry in entries])
    _tell_windows(main, f'{same.at} {branch} {commit}')
    return LandError(1, ASKED.format(ask=same.ask, branch=branch, files=_counted(files), again=(
        f'sessions.py land --branch {branch} --commit {commit} --protected-ok')) + ('' if is_plain(files) else NOT_PLAIN))


def _job(conn: Connection, branch: str, file: SessionFile) -> int | None:
    """The branch's job where this project has it, else the chat's own."""
    named = branch.split('-')[0][1:]
    if not named.isdigit():
        return file.current_job
    with store.classified(conn.path):
        known = conn.execute('SELECT 1 FROM jobs WHERE id = ?', (int(named),)).fetchone()
    return int(named) if known is not None else file.current_job


def moved_paths(branch: str, landing: Iterable[str], files: Iterable[str]) -> LandError | None:
    """The rebase follows main's renames: a guarded path that is not among `files` is one the user never sees."""
    new = sorted(set(landing) - set(files))
    return LandError(1, RENAMED.format(branch=branch, paths=', '.join(map(sanitize, new)))) if new else None


def _withdrawn(conn: Connection, entry: LandingAsk) -> None:
    store.drop_asks(conn, entry.session, [entry.ask])
    store.drop_answer(conn, entry.session, entry.ask)


def _tell_windows(project: Path, text: str) -> None:
    from sessions_seat_handover import _tell_windows as tell  # call time: it loads the seat's parts
    tell(project, text)


def close_over(main: Path, now: datetime) -> None:
    """The questions nobody needs to answer any more leave Needs you, an open one too once no chat outside Claude coordinates:
    VS Code asks it no more. A yes stays. git runs outside the write."""
    with _reading(main) as conn:
        entries = _entries(conn) if conn is not None else []
    records = load_session_files(main) if entries else {}
    asks = any(entry.state == OPEN for entry in entries) and outside_seat(main) is not None

    def is_over(entry: LandingAsk) -> bool:
        try:
            return entry.state == OPEN and not asks or _is_over(main, records, entry, now)
        except (LandError, OSError, ValueError):  # one damaged landing record: its question stays, the others are judged
            return False
    over = [entry for entry in entries if is_over(entry)]
    if not over:
        return
    with _writing(main) as conn:
        kept = []
        for entry in _entries(conn):
            if entry not in over:
                kept.append(entry)
            elif entry.state != NO:  # its chat still reads a No
                _withdrawn(conn, entry)
        _save(conn, kept)
    _tell_windows(main, f'{_stamp(now)} {len(over)} over')


def _is_over(main: Path, records: Mapping[str, SessionFile], entry: LandingAsk, now: datetime) -> bool:
    if entry.state == NO:
        return not _within(entry.ended_at, NO_HOURS, now)
    if entry.state == OPEN and _put(records, entry) is None:
        return True
    files = _files_now(main, entry)
    return files is None or entry.state == OPEN and not files


# -- what VS Code reads ----------------------------------------------------------------------------------------------------

def landings(project: Path, now: datetime) -> list[dict[str, object]]:
    """What VS Code asks about, the newest few, oldest first; git runs only while a question is open.
    A fault never stops what stands beside it in the answer."""
    try:
        with _reading(project) as conn:
            entries = _entries(conn) if conn is not None else []
        waiting = sorted((entry for entry in entries if entry.state == OPEN), key=lambda entry: entry.at)[-SHOWN_MOST:]
        if not waiting or not asks_user(project):
            return []
        records = load_session_files(project)
        noes = {entry.branch: entry.ended_at for entry in sorted(entries, key=lambda entry: entry.ended_at)
                if entry.state == NO and _within(entry.ended_at, NO_HOURS, now)}
        return [shown for entry in waiting if (shown := _shown(project, records, entry, noes.get(entry.branch), now)) is not None]
    except Exception:  # noqa: BLE001 - as the docstring says
        return []


def _anew(at: str, now: datetime) -> str:
    """`at` moved on by the whole days since."""
    moment = _parse_stamp(at)
    return at if moment is None else _stamp(moment + timedelta(days=max((now - moment).days, 0)))


def _shown(main: Path, records: Mapping[str, SessionFile], entry: LandingAsk, no_at: str | None,
           now: datetime) -> dict[str, object] | None:
    """`at`: when it was asked, so an ask renewed is a new question; it moves on once a day, as VS Code shows each question
    once and forgets a closed one. `no_at`: the user's No to an earlier commit. `loaded`: what sessions load from this
    commit on, changed in it or not."""
    from sessions_push_main import guide_over, owner_only, REMOTE_REF  # call time, as in `guarded_between`
    try:
        put, files = _put(records, entry), _files_now(main, entry)
    except (LandError, OSError, ValueError):  # a damaged landing record hides its own question alone
        return None
    if put is None or not files:
        return None
    # Origin's main and the one here: a landing not pushed yet can have made AGENTS.md the guide. `loaded`: from this
    # landing on, whatever origin holds.
    judged = [guide_over(main, ref, entry.sha) for ref in (_judged_by(main, REMOTE_REF), 'HEAD')]
    loaded = judged[-1][1]
    return {'branch': entry.branch, 'sha': entry.sha, 'job': entry.job,
            'by': _one_line(sanitize(put[0].name or put[0].session_id[:8])), 'files': files,
            'own': [path for path in files if any(owner_only(path, guide) for guide, _ in judged)],
            'hash': files_hash(entry.sha, files), 'plain': is_plain([*files, *loaded]), 'loaded': loaded,
            'at': _anew(entry.at, now), 'noAt': no_at}


# -- the user's press ------------------------------------------------------------------------------------------------------

def run_pressed(folder: Path, args: argparse.Namespace, env: Mapping[str, str], now: datetime) -> int:
    """`land --allow <branch> <sha> <files hash> [--no] --pressed`. It lands nothing: the chat that asked does."""
    from sessions_seat_press import NOT_PROVEN, UNPROVEN_EXIT  # call time: it loads the seat's parts
    if not args.pressed:
        return _said(FORM)
    branch, commit, shown_hash = args.allow
    if (why := press.why_not_pressed(env, f"{'no-land' if args.no else 'land'} {branch} {commit} {shown_hash}")) is not None:
        _said(NOT_PROVEN.format(why=why))
        return UNPROVEN_EXIT
    import sessions_role  # call time: role code loads only here
    main = sessions_role.main_tree(folder)
    if main is None:
        return _said(NO_PROJECT)
    try:
        said = _answered(main, (branch, commit, shown_hash), args.no, now)
    except LandError as error:
        return _said(f'{error} Nothing changed.')
    if said is None:
        return _said(LOOK_AGAIN)
    print(said)
    _tell_windows(main, f"{_stamp(now)} {branch} {'refused' if args.no else 'allowed'}")
    return 0


def _said(line: str) -> int:
    print(_one_line(sanitize(line)))
    return 1


def _answered(main: Path, shown: tuple[str, str, str], is_no: bool, now: datetime) -> str | None:
    """The answer on the chat's ask, and with a yes the decided line, in one write; None: not what the user was shown."""
    branch, commit, shown_hash = shown
    stamp = _stamp(now)
    with _writing(main) as conn:
        entries, records = _entries(conn), load_session_files(main)
        entry = next((entry for entry in entries
                      if (entry.branch, entry.sha, entry.state) == (branch, commit, OPEN)), None)
        put = _put(records, entry) if entry is not None else None
        if entry is None or put is None:
            return None
        files = [] if is_no else _files_now(main, entry) or []
        if not is_no and (not files or files_hash(commit, files) != shown_hash or not is_plain(files)
                          or outside_seat(main, conn) is None):
            return None
        # first: it writes nothing where it cannot, and a refusal here would not undo an earlier write
        if relayed.record_relayed(conn, put[0].session_id, put[1], relayed.PRESS_NO if is_no else relayed.PRESS_YES, stamp,
                                  USER_PRESS) != ('', False):
            return None
        number = None if is_no else store.add_decision(
            conn, stamp, USER_PRESS, worktree.OK_TEXT.format(branch=branch, commit=commit), PLACE, False, entry.job)
        ended = replace(entry, state=NO if is_no else YES, ended_at=stamp, decision=number, files=tuple(files))
        _save(conn, [ended if each == entry else each for each in entries])
    return REFUSED.format(branch=branch, commit=commit) if is_no else ALLOWED.format(branch=branch, commit=commit, number=number)


# -- what a yes counts for -------------------------------------------------------------------------------------------------

def _allowed(main: Path, branch: str, commit: str) -> LandingAsk | None:
    """The user's yes to this commit, while it is the branch's newest."""
    with _reading(main) as conn:
        entries = _entries(conn) if conn is not None else []
    entry = next((entry for entry in entries if (entry.branch, entry.sha, entry.state) == (branch, commit, YES)), None)
    return entry if entry is not None and _tip(main, branch) == commit else None


def allowed_id(main: Path, branch: str, commit: str) -> str | None:
    entry = _allowed(main, branch, commit)
    return f'd{entry.decision}' if entry is not None else None


def press_refusal(main: Path, row: sqlite3.Row, wanted: str) -> str | None:
    """Why a decided line by USER_PRESS is no OK for `wanted`: land's text alone, and only with the press's own record."""
    if not wanted.startswith(worktree.OK_WORD):
        return NOT_A_LANDING
    if row['text'] != wanted:
        return f'its text is not "{wanted}"'
    entry = _allowed(main, *wanted.removeprefix(worktree.OK_WORD).split(' ', 1))
    return None if is_press_line(row) and entry is not None and entry.decision == row['id'] else NO_PRESS


def is_press_line(row: Mapping[str, object] | sqlite3.Row) -> bool:
    """What the press writes, whole: `decided` refuses the recorder, and gives a landing's OK to the coordinator alone."""
    return (row['session'] == USER_PRESS and row['where_'] == PLACE
            and str(row['text']).startswith(worktree.OK_WORD))


def covered(main: Path, ok: str, branch: str, commit: str, landing: list[str], rebased: tuple[str, str]) -> tuple[str, list[str]]:
    """The checked OK and the paths under it, as `land` prints them. A press's covers the files the user was shown, no others,
    and names what push-main guards too, as the question did."""
    entry = _allowed(main, branch, commit)
    if entry is None or ok != f'd{entry.decision}':
        return ok, landing
    every = sorted({*landing, *guarded_between(main, *rebased)})
    if (moved := moved_paths(branch, every, entry.files)) is not None:
        raise moved
    return f'{ok} ({relayed.USER_SHOWN})', every
