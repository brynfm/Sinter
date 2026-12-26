"""instructions: which file is the project's guide, CLAUDE.md or AGENTS.md; --link, the one-line CLAUDE.md that loads a
hidden AGENTS.md; --to-agents, the move of CLAUDE.md to AGENTS.md. The guide often holds uncommitted lines: the move is a
rename, so they are on the disk all the time, and nothing is ever written over a file that is there. Part of sessions.py,
one module per area."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Literal, NamedTuple, TypeVar

import git_start
import sessions_bridge
from instruction_files import LINK, NAMES, SHADOWING, _loaded, _same_file, instruction_files, only_links, shadowing_file
from sessions_base import AGREEMENT, FILES_DIR, LOCK_STALE_SECONDS, Refusal
from sessions_claude_md import CLAUDE_MD, CLAUDE_MD_LOCK, _imports_agents, _unread_text
from sessions_coordination import _project_lock
from sessions_links import is_linked
from sessions_main_back import UNDER_WAY
from sessions_push_main import AREA_LINE
from sessions_store import sanitize
from sessions_updates import _key, installed_version
from sessions_usage_probe import EXIT_WAIT_SECONDS, kill_tree

AGENTS_MD = NAMES[0]
OVERRIDE = 'AGENTS.override.md'  # Codex reads it in AGENTS.md's place
DOT_CLAUDE = '.claude/CLAUDE.md'
AREAS = '.claude/rules/areas'
MIN_CLAUDE = (2, 1, 277)  # the first Claude Code that reads a project's AGENTS.md
MIN_SINTER = '2026-12-26'  # the first day whose Sinter surely names AGENTS.md in its rules
MESSAGE = 'CLAUDE.md is now AGENTS.md, same text'
GIT_SECONDS = 60
COMMIT_SECONDS = 540  # the project's hooks run in it; under the ten minutes a tool call may last
COMMIT_POLL_SECONDS = 0.2  # on Windows Ctrl+C waits for the end of a wait
UNDO_TRIES, UNDO_PAUSE_SECONDS = 5, 1.0  # another git holds the index, or a program the file, for a moment
BRANCH_COMMITS = 200  # asked at once: a Windows command line ends at 32,000 characters
NAMES_SHOWN = 60

T = TypeVar('T')

TWO_GUIDES = ('two guides: {first} and {second}. Join them by hand: no program chooses between two texts, nor whose lines '
              'go')
CUT_SHORT = (f'a move stopped half way, or one is running now: then wait. The last commit holds {CLAUDE_MD}, the disk '
             f'{AGENTS_MD} in its place. To take it back: delete the one-line {CLAUDE_MD} if it is there, rename {AGENTS_MD} '
             f'to {CLAUDE_MD}, git reset -q -- {CLAUDE_MD} {AGENTS_MD}. Then move again')
INDEX_LEFT = (f'a move was taken back half way: git\'s index does not hold {CLAUDE_MD} as the last commit does. Put it right: '
              f'git reset -q -- {CLAUDE_MD} {AGENTS_MD}')
ONLY_BLOCK = (f"{AGENTS_MD} holds only Sinter's own block, which setup writes for Codex, no second guide. Delete {AGENTS_MD} "
              '(where git tracks it, commit that), move, then sessions.py setup writes the block into the moved file')
BY_HAND = (f'Where a hook wants another message, or git add refuses the line, by hand with nothing else staged: git mv '
           f'{CLAUDE_MD} {AGENTS_MD}{{link}}, then git commit -m "<message>" with no file named, or the uncommitted lines '
           'go along.')
BY_HAND_LINK = f', a new {CLAUDE_MD} of the one line {LINK.strip()}, git add -f {CLAUDE_MD}'
NEEDS = (f'Everyone who opens this project needs Sinter from {MIN_SINTER} on and Claude Code '
         f'{".".join(map(str, MIN_CLAUDE))} or later ({{checked}}).')
CHECKED = "checked here: the claude command, not VS Code's own copy, not other machines"
NOT_CHECKED = 'not checked: no claude command answers here'


class Guide(NamedTuple):
    path: Path
    why: str
    linked: bool  # CLAUDE.md brings AGENTS.md in and has no text of its own: the one line, or one file by both names


def run_instructions(root: Path, env: Mapping[str, str], action: Literal['show', 'move', 'link']) -> int:
    """`instructions [--link | --to-agents]` for the project at `root`. 0 done or shown, 1 the commit failed and all is
    as before; a refusal comes before any write."""
    if action == 'link':
        return _link(root)
    if action == 'move':
        return _move(root, env)
    guide = guide_file(root)
    print(f'Guide: {_relative(guide.path, root)} ({guide.why})')
    if left := _copies_left(root):
        print(left)
    try:
        problem = _move_problem(root, env)
        others = [] if problem else _branches(root)
    except Refusal as error:
        problem, others = str(error), []
    if problem:
        print(f'No move to {AGENTS_MD}: {problem}.')
        return 0
    hiding = _hiding(root)
    print(f'A move would rename {CLAUDE_MD} to {AGENTS_MD} in one commit, uncommitted lines kept and left uncommitted'
          + (f', and add the one-line {CLAUDE_MD} that loads it: {_relative(hiding, root)} hides it from Claude Code'
             if hiding else '') + '.')
    print("It is an edit of an owner-only file: on the typed yes of the project's owner, a session runs sessions.py "
          'instructions --to-agents.')
    _say_needs(env)
    _say_branches(others)
    return 0


# -- which file is the guide ------------------------------------------------------------------------------------------

def guide_file(root: Path) -> Guide:
    """The project's guide, there or to be made; what sessions_push_main.guide_at answers for a commit."""
    root = root.absolute()  # as shadowing_file names the files compared here
    agents, claude, dotted = root / AGENTS_MD, root / CLAUDE_MD, root / DOT_CLAUDE
    if _same_file(agents, claude):
        return Guide(instruction_files(root)[0], f'{CLAUDE_MD} and {AGENTS_MD} are one file', True)
    has_agents = agents.is_file()
    beside = f'{AGENTS_MD} is what other tools read' if has_agents else f'there is no {AGENTS_MD}'
    if _own_text(claude):
        if has_agents and _imports_agents(root):
            beside = (f'{AGENTS_MD} is loaded with it; permissions count in {CLAUDE_MD} only. To make {AGENTS_MD} the guide, '
                      f"move {CLAUDE_MD}'s own text there and leave the line")
        return Guide(claude, beside, False)
    if _own_text(dotted):
        return Guide(dotted, beside, False)
    hiding = shadowing_file(root)
    if hiding == claude and _text(claude).strip():  # not empty and no text of its own: the line
        return Guide(agents, f'{CLAUDE_MD} is the one line that loads it' + ('' if has_agents else '; to be made'), True)
    if hiding is None or _imports_agents(root):
        return Guide(agents, 'every tool reads it' if has_agents else 'to be made', False)
    if hiding in (claude, dotted):
        fix = 'delete that empty file'
    else:
        fix = f'sessions.py instructions --link adds the {CLAUDE_MD} line that loads it'
    said = f'Claude Code skips it because of {_relative(hiding, root)}: {fix}'
    return Guide(agents, said if has_agents else f'to be made. {said}', False)


def _text(path: Path) -> str:
    """As guide_at reads it; '' when there is none."""
    try:
        return path.read_bytes().decode('utf-8-sig', errors='replace')
    except FileNotFoundError:
        return ''
    except OSError as error:
        raise Refusal(_unread_text(error)) from None


def _own_text(path: Path) -> bool:
    return _is_own(_text(path))


def _is_own(text: str) -> bool:
    return bool(text.strip()) and not only_links(text)


def _hiding(root: Path) -> Path | None:
    """The file that makes Claude Code skip `root`'s AGENTS.md once the project's CLAUDE.md is gone."""
    return next((path for path in _loaded(root, SHADOWING) if path != root / CLAUDE_MD), None)


def _relative(path: Path, root: Path) -> str:
    return sanitize(os.path.relpath(path, root).replace(os.sep, '/'))


def _spelled(root: Path, name: str) -> list[str]:
    """`name` as the folder holds it, in any case: a file system that ignores case answers to every spelling."""
    return sorted(entry for entry in os.listdir(root) if entry.casefold() == name.casefold())


# -- the one-line CLAUDE.md -------------------------------------------------------------------------------------------

def _link(root: Path) -> int:
    with _guide_lock(root):
        there = _spelled(root, CLAUDE_MD) + ([DOT_CLAUDE] if os.path.lexists(root / DOT_CLAUDE) else [])
        if there:
            empty = not _text(root / there[0]).strip()
            raise Refusal(f'{there[0]} is there already' + (' and is empty: delete it, then again' if empty else '')
                          + '. Nothing written.')
        if not (root / AGENTS_MD).is_file():
            raise Refusal(f'There is no {AGENTS_MD} to load. Nothing written.')
        hiding = shadowing_file(root)
        if hiding is None or _imports_agents(root):
            print(f'Claude Code reads {AGENTS_MD} here without it. Nothing written.')
            return 0
        _write_link(root)
    print(f'{CLAUDE_MD} written, the one line that loads {AGENTS_MD}: {_relative(hiding, root)} hides it. Not staged, not '
          'committed.')
    return 0


def _write_link(root: Path) -> None:
    with open(root / CLAUDE_MD, 'xb') as handle:
        handle.write(LINK.encode('utf-8'))


# -- may the text move ------------------------------------------------------------------------------------------------

def _move_problem(root: Path, env: Mapping[str, str]) -> str | None:
    """Why CLAUDE.md cannot move to AGENTS.md, None: it can. Reads only."""
    place = git_start.place(root)
    under_way = _under_way(place) if place is not None else None
    # a merge that brings the move in looks the same half way; the lock alone is what a kill inside git mv leaves
    if place is not None and under_way in (None, INDEX_LOCK) and _is_cut_short(root):
        return CUT_SHORT + (f'. With no git running, delete {(place.own / INDEX_LOCK).as_posix()} first' if under_way else '')
    if problem := _file_problem(root):
        return problem
    if place is None:
        return 'the move is a commit, and the project is in no git repository'
    return _git_problem(root, place) or _version_problem(env)


def _file_problem(root: Path) -> str | None:
    agents, claude = _spelled(root, AGENTS_MD), _spelled(root, CLAUDE_MD)
    if agents and guide_file(root).path.name == AGENTS_MD:
        return f'{AGENTS_MD} is the guide already'
    if not claude:
        return f'there is no {CLAUDE_MD} here to move'
    if claude != [CLAUDE_MD]:
        return f'the file is named {" and ".join(claude)}: name it {CLAUDE_MD} first'
    if is_linked(root / CLAUDE_MD) or not (root / CLAUDE_MD).is_file():
        return f'{CLAUDE_MD} is a link, or no file: put the text itself there first'
    for other in (DOT_CLAUDE, *agents):
        if os.path.lexists(root / other):
            if other in agents and _is_only_block(root / other):
                return ONLY_BLOCK
            return TWO_GUIDES.format(first=CLAUDE_MD, second=other)
    if override := _spelled(root, OVERRIDE):
        return f'{override[0]} is there, which Codex reads in place of {AGENTS_MD}: join it by hand first'
    if not _own_text(root / CLAUDE_MD):
        return f'{CLAUDE_MD} has no text of its own'
    return None


def _is_only_block(agents: Path) -> bool:
    from sessions_check import _outside_block  # loads most of the sessions code: only here
    text = _text(agents) if agents.is_file() else ''
    return bool(text.strip()) and not _outside_block(text).strip()


def _under_way(place: git_start.Place) -> str | None:
    return next((name for name in UNDER_WAY if os.path.lexists(place.own / name)), None)


def _git_problem(root: Path, place: git_start.Place) -> str | None:
    if under_way := _under_way(place):
        return f'{under_way} is in the git folder: finish the merge, rebase or other git step under way first'
    held = _asked(root, 'ls-files', '-v', '-s', '-z', '--', *(f':(icase){name}' for name in (CLAUDE_MD, AGENTS_MD, OVERRIDE)))
    rows = {path: head.split(' ') for head, _, path in (row.partition('\t') for row in held.split('\0') if row)}
    before = _blob(root, CLAUDE_MD)
    # before "commit it first", which would commit the uncommitted lines
    if before is not None and _blob(root, AGENTS_MD) is None and (
            CLAUDE_MD not in rows or AGENTS_MD in rows and rows[AGENTS_MD][2] == before):
        return INDEX_LEFT
    if CLAUDE_MD not in rows:
        return f'git does not track {CLAUDE_MD}: commit it first'
    if len(rows) > 1:
        return f'git still tracks {", ".join(sorted(set(rows) - {CLAUDE_MD}))}: commit its removal first'
    flag, mode = rows[CLAUDE_MD][:2]
    if not mode.startswith('100'):
        return f'git holds {CLAUDE_MD} as a link: put the text itself there first'
    if flag != 'H':  # its uncommitted lines show in no status, and the undo would write over them
        return f'git is told to overlook changes in {CLAUDE_MD} (assume-unchanged or skip-worktree): take that back first'
    if staged := _staged(root):
        return (f'the commit would take along what is staged already ({", ".join(staged[:3])}'
                f'{", ..." if len(staged) > 3 else ""}): commit or unstage that first')
    if problem := _attributes_problem(root):
        return problem
    if place.own != place.common and place.common.name == '.git':
        main = place.common.parent
        if _is_dirty(main, main / os.path.relpath(os.path.realpath(root), place.top)):
            return (f'the main tree {main.as_posix()} has uncommitted lines in {CLAUDE_MD}, and git would refuse to land '
                    'the move over them: run it there')
    return None


def _attributes_problem(root: Path) -> str | None:
    """Attributes go by name: without the filter of the old one nobody else could read the committed text, and the next
    commit would hold it in clear."""
    words = _asked(root, 'check-attr', '-a', '-z', '--', CLAUDE_MD, AGENTS_MD).split('\0')
    held: dict[str, dict[str, str]] = {CLAUDE_MD: {}, AGENTS_MD: {}}
    for name, key, value in zip(words[::3], words[1::3], words[2::3]):
        held[name][key] = value
    now, then = held[CLAUDE_MD], held[AGENTS_MD]
    line = [{'set': key, 'unset': f'-{key}', 'unspecified': f'!{key}'}.get(value, f'{key}={value}')
            for key in sorted({*now, *then}) if (value := now.get(key, 'unspecified')) != then.get(key, 'unspecified')]
    if not line:
        return None
    return (f'git treats the two names differently (attributes). Add this line at the end of the .gitattributes beside '
            f'{CLAUDE_MD} and commit it first: /{AGENTS_MD} {sanitize(" ".join(line))}')


def _is_dirty(main: Path, folder: Path) -> bool:
    """The main tree's CLAUDE.md in `folder` differs from its last commit."""
    if not folder.is_dir():
        return False
    try:
        ran = git_start.git(folder, 'status', '--porcelain', '--', CLAUDE_MD, seconds=GIT_SECONDS,
                            tree=git_start.Tree(main, main))
    except (OSError, subprocess.SubprocessError) as error:
        raise Refusal(f'git cannot say whether {CLAUDE_MD} in {main.as_posix()} has uncommitted lines ({error})') from None
    return bool(ran.returncode or ran.stdout.strip())


def _version_problem(env: Mapping[str, str]) -> str | None:
    version = _claude_version(env)
    if version is None or _key(version) >= MIN_CLAUDE:
        return None
    return (f'Claude Code {version} is on the PATH, and it reads no {AGENTS_MD} before '
            f'{".".join(map(str, MIN_CLAUDE))}: update it first')


def _claude_version(env: Mapping[str, str]) -> str | None:
    program = git_start.find_program('claude', env.get('PATH', ''))
    if program is None:
        return None
    return installed_version(lambda command, **how: subprocess.run([program, *command[1:]], env=dict(env), **how))


def _is_cut_short(root: Path) -> bool:
    """Told by the last commit and the disk: a kill leaves the index at any step. An AGENTS.md staged with another text is
    somebody's new file."""
    before = _blob(root, CLAUDE_MD)
    if before is None or _blob(root, AGENTS_MD) is not None:
        return False
    if not (root / AGENTS_MD).is_file() or _own_text(root / CLAUDE_MD):
        return False
    committed = git_start.text(root, 'cat-file', 'blob', before, seconds=GIT_SECONDS) or ''
    return _is_own(committed.removeprefix('\ufeff')) and _blob(root, AGENTS_MD, at='') in (None, before)


def _copies_left(root: Path) -> str:
    place = git_start.place(root)
    copies = sorted(path.as_posix() for path in place.own.glob(COPY_PREFIX + '*')) if place else []
    return (f'The guide as it was before a move that did not end, or that runs now: {", ".join(copies)}. Once none runs, '
            'compare it with the guide, then delete it.' if copies else '')


# -- the move ---------------------------------------------------------------------------------------------------------

INDEX_LOCK = 'index.lock'
COPY_PREFIX = 'sinter-guide-before-move-'  # in the work tree's own git folder
INDEX_PREFIX = 'sinter-index-of-move-'  # there too


def _move(root: Path, env: Mapping[str, str]) -> int:
    with _guide_lock(root):
        if problem := _move_problem(root, env):
            raise Refusal(f'Not moved, nothing written: {problem}. {_copies_left(root)}'.rstrip())
        place = git_start.place(root)
        assert place is not None  # _move_problem asked
        others = _branches(root)
        committed = _blob(root, CLAUDE_MD)
        text = (root / CLAUDE_MD).read_bytes()
        copy = _copy(place.own, text)
        try:
            failed, began = _rename_and_commit(root, place)
        except BaseException:
            print(_let_go(copy, text, root))
            raise
        changed = _let_go(copy, text, root)
        if failed is not None:
            print(f'Not moved: {failed}' + changed)
            return 1
        changed += _level_index(root)
        sha = _asked(root, 'rev-parse', 'HEAD').strip()
        uncommitted = _run(root, 'diff', '--quiet', '--', AGENTS_MD).returncode == 1
        is_theirs = began is None and _asked(root, 'log', '-1', '--format=%s', sha).strip() != MESSAGE
        if is_theirs:
            print("The commit of this move failed: another session's commit took the staged rename along.")
        print(f'Moved: {CLAUDE_MD} is now {AGENTS_MD}, commit {sha}.'
              + (' Its uncommitted lines are in it, still uncommitted.' if uncommitted else '')
              + (f' {CLAUDE_MD} is the one line that loads it.' if os.path.lexists(root / CLAUDE_MD) else '') + changed)
        extra = [] if is_theirs else _go_on(lambda: _say_committed(root, place.top, sha, committed))
        if began is not None:
            _go_on(lambda: _level_others(root, place.top, sha, began))
        _go_on(lambda: _renew_bridge(place.top))
    for part in (lambda: _say_names(root, place.top), lambda: _say_areas(root), lambda: _say_needs(env),
                 lambda: _say_branches(others)):
        _go_on(part)
    if is_theirs:
        print(f'No undo to give: git revert {sha} would take the other session\'s work back too.')
    elif extra == []:
        print(f'Undo: git revert {sha}; with uncommitted lines in {AGENTS_MD}, put those aside first.')
    else:
        files = sanitize(', '.join(extra)) if extra else 'every file of the commit'
        print(f'Undo: first copy {files} outside the project: git revert takes off the disk what the commit added. Then git '
              f'revert {sha}.')
    return 0


def _rename_and_commit(root: Path, place: git_start.Place) -> tuple[str | None, str | None]:
    """(None, the commit it began from): committed. (None, None): HEAD holds the move, though git did not say so. Else what
    failed, in git's words, with files and index as they were. The rename is staged in the shared index too: a commit that
    lands after this program was killed leaves that one right."""
    try:
        _must(root, 'mv', '--', CLAUDE_MD, AGENTS_MD)
        if _hiding(root) is not None:
            _write_link(root)
            _must(root, 'add', '--', CLAUDE_MD)
        return None, _commit(root, place)
    except BaseException as error:  # Ctrl+C too: first everything back
        is_ordinary = isinstance(error, (Refusal, OSError))
        # past the time limit git may still have finished, or another session's commit took the rename: the move stands
        left = _put_back(root) if _blob(root, AGENTS_MD) is None else None
        if not is_ordinary:
            raise
        return (None if left is None else f'{error}\n{left}'), None


def _commit(root: Path, place: git_start.Place) -> str:
    """The commit HEAD named as it began. From a private copy of the index: git reads the index again after the hooks, and
    what another session staged meanwhile would go along. No file is named: that would take its uncommitted lines."""
    handle, index = tempfile.mkstemp(prefix=INDEX_PREFIX, dir=place.own)
    os.close(handle)
    is_in_use = False
    try:
        shutil.copy2(place.own / 'index', index)  # with its time, by which git tells the files to read again
        env = {key: value for key, value in os.environ.items() if key.upper() not in git_start.LEADING_AWAY}
        env['GIT_INDEX_FILE'] = index
        began = _asked(root, 'rev-parse', 'HEAD').strip()  # after the copy: a commit between the two shows as staged below
        ours = {sanitize(path) for path in _ours(root, place.top)}
        if other := ours.symmetric_difference(_staged(root, env=env)):
            raise Refusal(f'the index changed meanwhile, by another session: {", ".join(sorted(other))}')
        is_in_use = True  # past the limit too: to a git the kill missed, a missing index is an empty one, all files gone
        code, output = _run_commit(root, env)
        is_in_use = False
    finally:
        for left in () if is_in_use else (index, index + '.lock'):
            with contextlib.suppress(OSError):
                os.unlink(left)
    if code:
        raise _failure('commit', code, output)
    return began


def _run_commit(root: Path, env: Mapping[str, str]) -> tuple[int, bytes]:
    """Output to a file: a hook that hangs holds a pipe open, and the limit would wait for it. No `maintenance`: it goes
    by the index of this commit, and what others have staged would count as unused."""
    program = git_start._programs(os.environ.get('PATH'))[0]
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen([program, '-c', 'maintenance.auto=false', 'commit', '-m', MESSAGE], cwd=root, env=env,
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                   creationflags=git_start.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + COMMIT_SECONDS
            while process.poll() is None:
                if time.monotonic() > deadline:
                    raise Refusal(f'git commit ran past {COMMIT_SECONDS:g} s')
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(COMMIT_POLL_SECONDS)
        except BaseException:
            kill_tree(process)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(EXIT_WAIT_SECONDS)
            raise
        output.seek(0)
        return process.returncode, output.read()


def _level_index(root: Path) -> str:
    """The two names in the shared index as the commit has them: a hook may have changed the text it committed."""
    why = ''
    for attempt in range(UNDO_TRIES):
        if attempt:
            time.sleep(UNDO_PAUSE_SECONDS)
        try:
            if _staged(root, CLAUDE_MD, AGENTS_MD):
                _must(root, 'reset', '-q', '--', CLAUDE_MD, AGENTS_MD)
            return ''
        except Refusal as error:
            why = str(error)
    return f"\nGit's index does not hold the two names as the commit does ({why}): git reset -q -- {CLAUDE_MD} {AGENTS_MD}"


def _level_others(root: Path, top: Path, sha: str, began: str) -> None:
    """What a hook staged went into the private index alone: the shared one still holds it as it was, and the next commit
    of any session would take it back out. A path another session staged with a text of its own stays."""
    if _asked(root, 'rev-parse', f'{sha}^').strip() != began:
        print('Another session committed just as this commit began, and this one took those changes back out: undo as below, '
              'then move again.')
        return
    left = []
    for path in _taken_along(root, top, sha):
        name = f':(top,literal){path}'
        if _run(root, 'diff', '--cached', '--quiet', began, '--', name).returncode == 0:
            _must(root, 'reset', '-q', '--', name)
        elif _run(root, 'diff', '--cached', '--quiet', sha, '--', name).returncode:
            left.append(sanitize(path))
    if left:
        print(f'Staged by another session with a text of its own, and left so: {", ".join(left)}. It lacks what the hook '
              'changed there.')


def _put_back(root: Path) -> str:
    """The rename taken back, the file first: with it on the disk under its old name nothing hangs on the index. Then the
    two names in the index as HEAD has them, as they were: a hook may have staged the uncommitted lines."""
    agents, claude = root / AGENTS_MD, root / CLAUDE_MD
    why = ''
    for attempt in range(UNDO_TRIES):
        if attempt:
            time.sleep(UNDO_PAUSE_SECONDS)
        try:
            if agents.is_file():
                if claude.is_file():
                    held = _text(claude)
                    if LINK.startswith(held) or only_links(held):  # ours: cut off, or whole with git's line end
                        claude.unlink()
                if os.path.lexists(claude):
                    why = f'another {CLAUDE_MD} is there'
                    break
                os.rename(agents, claude)
            if _staged(root, CLAUDE_MD, AGENTS_MD):
                _must(root, 'reset', '-q', '--', CLAUDE_MD, AGENTS_MD)
            staged = _staged(root)
            back = 'File names, index and last commit are as they were.' if not staged else (
                f'{CLAUDE_MD} is back. Staged meanwhile, by a hook or another session, and left so: {", ".join(staged)}.')
            return f'{back}\n{BY_HAND.format(link=BY_HAND_LINK if _hiding(root) else "")}'
        except (Refusal, OSError) as error:
            why = str(error)
    return (f'Taking it back failed too: {why}. No line is lost: {AGENTS_MD if agents.is_file() else CLAUDE_MD} holds the '
            f'text. By hand: the file named {CLAUDE_MD} again, then git reset -q -- {CLAUDE_MD} {AGENTS_MD}')


def _copy(folder: Path, text: bytes) -> Path:
    """The text once more while hooks run: some put uncommitted lines away in a patch of their own and back later, and
    a kill between the two leaves the file without them."""
    handle, name = tempfile.mkstemp(prefix=COPY_PREFIX, dir=folder)
    with open(handle, 'wb') as file:
        file.write(text)
    return Path(name)


def _let_go(copy: Path, text: bytes, root: Path) -> str:
    """The copy deleted when the text is there byte for byte; else words that name it. Never written back: another session
    may have added a line meanwhile."""
    for name in (AGENTS_MD, CLAUDE_MD):
        with contextlib.suppress(OSError):
            if (root / name).read_bytes() == text:
                copy.unlink()
                return ''
    return (f'\nThe text changed on the disk meanwhile, by a hook or another writer. As it was before: {copy.as_posix()}. '
            'Compare the two, then delete that copy.')


@contextlib.contextmanager
def _guide_lock(root: Path) -> Iterator[None]:
    """The lock every writer of a guide takes, its time kept fresh: hooks may run longer than a lock counts as held."""
    path, done = root / FILES_DIR / CLAUDE_MD_LOCK, threading.Event()

    def keep() -> None:
        while not done.wait(LOCK_STALE_SECONDS / 3):
            with contextlib.suppress(OSError):
                os.utime(path)

    with _project_lock(root, CLAUDE_MD_LOCK, 'The guide is busy (another write holds it): try again in a moment.'):
        keeper = threading.Thread(target=keep, daemon=True)
        keeper.start()
        try:
            yield
        finally:
            done.set()
            keeper.join()


# -- git --------------------------------------------------------------------------------------------------------------

def _run(root: Path, *args: str, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    """`own`: the project the session works in, whose hooks the commit runs anyway."""
    try:
        return git_start.git(root, *args, seconds=GIT_SECONDS, env=env, own=True)
    except subprocess.TimeoutExpired:
        raise Refusal(f'git {args[0]} ran past {GIT_SECONDS} s') from None
    except OSError as error:
        raise Refusal(f'git cannot run in {root.as_posix()} ({error})') from None


def _must(root: Path, *args: str) -> None:
    ran = _run(root, *args)
    if ran.returncode:
        raise _failure(args[0], ran.returncode, ran.stderr + b'\n' + ran.stdout)


def _failure(verb: str, code: int, output: bytes) -> Refusal:
    said = sanitize(output.decode('utf-8', errors='replace').strip()) or 'no word from git or a hook'
    return Refusal(f'git {verb} failed (exit {code}):\n{said}')


def _asked(root: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    ran = _run(root, *args, env=env)
    if ran.returncode:
        raise Refusal(f'git {args[0]} failed: {sanitize(ran.stderr.decode("utf-8", errors="replace").strip())}')
    return ran.stdout.decode('utf-8', errors='replace')


def _blob(root: Path, name: str, at: str = 'HEAD') -> str | None:
    """The committed text of `name` as git names it, with `at` empty the staged one; None: there is none, or git cannot
    say."""
    return git_start.text(root, 'rev-parse', '--verify', '--quiet', f'{at}:./{name}', seconds=GIT_SECONDS)


def _staged(root: Path, *names: str, env: Mapping[str, str] | None = None) -> list[str]:
    """Paths from the repository's top, or `names` alone, whose index differs from HEAD."""
    listed = _asked(root, 'diff', '--cached', '--name-only', '--no-renames', '-z', *(('--relative',) if names else ()),
                    '--', *names, env=env)
    return [sanitize(path) for path in listed.split('\0') if path]


def _branches(root: Path) -> list[str]:
    """Local branches with a commit of their own on CLAUDE.md."""
    commits = _asked(root, 'rev-list', '--branches', '--not', 'HEAD', '--', CLAUDE_MD).split()
    found: set[str] = set()
    for start in range(0, len(commits), BRANCH_COMMITS):
        holding = [f'--contains={commit}' for commit in commits[start:start + BRANCH_COMMITS]]
        found.update(_asked(root, 'for-each-ref', '--format=%(refname:short)', *holding, 'refs/heads').splitlines())
    return sorted(found)


# -- what the session does next ---------------------------------------------------------------------------------------

def _go_on(part: Callable[[], T]) -> T | None:
    """The move is committed: a part that fails says so, and the rest still follows."""
    try:
        return part()
    except (Refusal, OSError, ValueError) as error:
        print(str(error))
        return None


def _ours(root: Path, top: Path) -> set[str]:
    return {(Path(_under(root, top)) / name).as_posix() for name in (CLAUDE_MD, AGENTS_MD)}


def _taken_along(root: Path, top: Path, sha: str) -> list[str]:
    ours = _ours(root, top)
    return [path for path in _asked(root, 'diff-tree', '--no-commit-id', '--name-only', '--no-renames', '-r', '-z',
                                    sha).split('\0') if path and path not in ours]


def _say_committed(root: Path, top: Path, sha: str, before: str | None) -> list[str]:
    """The files with more in them than the move, which a plain revert would take off the disk."""
    extra = []
    if _blob(root, AGENTS_MD) != before:
        print(f'A commit hook changed the text it committed, uncommitted lines perhaps among it. Read: git diff '
              f'{sha}^:./{CLAUDE_MD} {sha}:./{AGENTS_MD}')
        extra.append(AGENTS_MD)
    if others := _taken_along(root, top, sha):
        print(f'The commit took more along, staged by a hook: {sanitize(", ".join(others))}')
    return extra + others


def _renew_bridge(top: Path) -> None:
    """Antigravity's copy of the rules held CLAUDE.md's text; it reads AGENTS.md itself."""
    marked, _ = sessions_bridge._marked(top)
    if not marked:
        return
    if sessions_bridge.read_sources(top):
        sessions_bridge.run_bridge(top, True)
        return
    rules = top / sessions_bridge.RULES_DIR
    if not rules.resolve().is_relative_to(top.resolve()):
        raise Refusal(sessions_bridge.LINKED_OUT.format(folder=sessions_bridge.RULES_DIR.as_posix()))
    for name in marked:
        (rules / name).unlink()
        print(f'{sessions_bridge.RULES_DIR.as_posix()}/{name} removed: {CLAUDE_MD} was its only source, and Antigravity reads '
              f'{AGENTS_MD} itself.')


def _say_names(root: Path, top: Path) -> None:
    ran = _run(top, 'grep', '-l', '-F', '-z', '-e', CLAUDE_MD)
    if ran.returncode not in (0, 1):  # 1: none
        raise Refusal(f'The files that name {CLAUDE_MD} could not be listed: git grep -l -F {CLAUDE_MD}')
    named = [path for path in ran.stdout.decode('utf-8', errors='replace').split('\0') if path]
    if not named:
        return
    print(f'Tracked files that name {CLAUDE_MD}, to correct on the same yes:')
    for path in named[:NAMES_SHOWN]:
        print(f'  {sanitize(path)}'
              + (' (not by hand: /sessions setup --refresh)' if top / path == top / _under(root, top) / AGREEMENT else ''))
    if len(named) > NAMES_SHOWN:
        print(f'  and {len(named) - NAMES_SHOWN} more: git grep -l -F {CLAUDE_MD}')


def _under(root: Path, top: Path) -> str:
    return os.path.relpath(os.path.realpath(root), top)


def _say_areas(root: Path) -> None:
    """One line a topic folder, never one a file of it (the knowledge check's limit); a single file in the form push-main
    reads."""
    folder, guide = root / AREAS, _text(root / AGENTS_MD)
    if not folder.is_dir():
        return
    named = set(AREA_LINE.findall(guide))
    lines = []
    for entry in sorted(folder.iterdir()):
        path = f'{AREAS}/{entry.name}'
        if entry.is_dir():
            if re.search(re.escape(path) + r'(?![\w.-])', guide) or next(entry.rglob('*.md'), None) is None:
                continue
            lines.append(f'- Before editing {entry.name}: read the matching file in `{path}/`')
        elif entry.is_file() and entry.suffix == '.md' and path not in named:
            lines.append(f'- `{path}`: read it before editing {entry.stem}')
    if lines:
        print(f'Area rules {AGENTS_MD} does not name yet; only Claude Code finds them by itself. Lines to add, on the same '
              'yes:')
        for line in lines:
            print(f'  {sanitize(line)}')


def _say_needs(env: Mapping[str, str]) -> None:
    print(NEEDS.format(checked=CHECKED if _claude_version(env) else NOT_CHECKED))


def _say_branches(others: list[str]) -> None:
    if others:
        print(f'Branches with their own edit of {CLAUDE_MD}: {sanitize(", ".join(others))}. Land them first, or carry their edit '
              f'into {AGENTS_MD} and keep {CLAUDE_MD} as it is here.')
