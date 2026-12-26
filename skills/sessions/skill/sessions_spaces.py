"""space and survey.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import functools
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path

import git_start
from sessions_base import (
    AGREEMENT, BOARD_LINE_MAX, _cut, FALLBACK, NOT_SET_UP, _one_line, PLAN_DAYS, _plural, process_state, Refusal,
    RESERVED_SPACES, SPACE_MEMBER_MAX, SPACE_NAME_MAX, SPACE_PURPOSE_MAX, State, SURVEY_BUSY, SURVEY_DEPTH,
    SURVEY_GIT_SECONDS, SURVEY_REPO_LINES, SURVEY_SKIP, SURVEY_SUBFOLDERS, WriteFailed, _real)
from sessions_files import write_atomic
from sessions_hosting import repo_file_reader, signs, write_survey_cache
from sessions_agreement import (
    _assemble, _in_order, parse_spaces, project_spaces, render_spaces, Space, space_of, Spaces, _spaces_part)
from sessions_command_words import printed_word
from sessions_coordination import agreement_lock
from sessions_directory import build_directory, Caller, find_caller
from sessions_role_standby import chat_roles, role_states
from sessions_setup import _linked, _listing


def _space_name(text: str) -> str:
    name = text.strip()
    if not 1 <= len(name) <= SPACE_NAME_MAX or not name.isprintable() or any(mark in name for mark in '*;:'):
        raise Refusal(f'A space name is 1-{SPACE_NAME_MAX} printable characters without *, ; or :; "{text}" is not.')
    if name.casefold() in RESERVED_SPACES:
        raise Refusal(f'"{name}" is kept for the commands themselves (none, No space): choose another name.')
    return name


def _space_purpose(text: str) -> str:
    purpose = _one_line(text)
    if not 1 <= len(purpose) <= SPACE_PURPOSE_MAX:
        raise Refusal(f'A purpose is one line of 1-{SPACE_PURPOSE_MAX} characters.')
    return purpose


def _space_member(text: str) -> str:
    member = text.strip()
    if not 1 <= len(member) <= SPACE_MEMBER_MAX or any(mark in member for mark in ';\r\n'):
        raise Refusal(f'A session name is 1-{SPACE_MEMBER_MAX} characters on one line, without ;: rename that '
                      f'session first ("{text}").')
    return member


def _space_folder(project: Path, text: str) -> str:
    """A folder as a space lists it: relative to the project, with `/` (spec review I3: on Windows `/Dev` is not
    absolute to Path, yet joins onto the project's drive root)."""
    folder = text.replace('\\', '/').strip()
    while folder.startswith('./'):
        folder = folder[2:]
    folder = folder.rstrip('/')
    if (not folder or folder.startswith('/') or re.match(r'^[A-Za-z]:', folder) or Path(folder).is_absolute()
            or '..' in folder.split('/')):
        raise Refusal(f'{text} reaches outside the project: name folders relative to it, with /.')
    if not (project / folder).is_dir():
        raise Refusal(f'{text} is not a folder in {project.as_posix()}: name folders relative to it, with /.')
    return folder


def _space_list(values: list[str] | None, flag: str, check: Callable[[str], str]) -> tuple[str, ...] | None:
    """A --session or --folder list as given: None when not given, () for `none` alone, else each checked, a
    repeat (casefold) dropped."""
    if values is None:
        return None
    if any(value.strip().casefold() == 'none' for value in values):
        if len(values) > 1:
            raise Refusal(f'none empties the list on its own: give --{flag} none by itself.')
        return ()
    kept: dict[str, str] = {}
    for value in values:
        item = check(value)
        kept.setdefault(item.casefold(), item)
    return tuple(kept.values())


def _find_space(spaces: list[Space], name: str) -> int:
    key = name.strip().casefold()
    for index, space in enumerate(spaces):
        if space.name.casefold() == key:
            return index
    if not spaces:
        raise Refusal(f'There is no space called {name.strip()}: this project has no spaces yet.')
    raise Refusal(f'There is no space called {name.strip()}: the spaces are '
                  f'{", ".join(space.name for space in spaces)}.')


def _refuse_taken(spaces: list[Space], name: str, own: int | None) -> None:
    for index, space in enumerate(spaces):
        if index != own and space.name.casefold() == name.casefold():
            raise Refusal(f'There is a space called {space.name} already.')


def _without(space: Space, key: str) -> Space:
    return dataclasses.replace(space, sessions=tuple(member for member in space.sessions if member.casefold() != key))


def _take_out(spaces: list[Space], members: Iterable[str], keep: int) -> list[str]:
    """Take these session names out of every space but spaces[keep]: a session is in one space. A note for each
    one moved."""
    notes = []
    for member in members:
        key = member.casefold()
        for index, space in enumerate(spaces):
            if index != keep and key in {held.casefold() for held in space.sessions}:
                spaces[index] = _without(space, key)
                notes.append(f'{member} moved from {space.name}.')
    return notes


def _change_spaces(spaces: list[Space], project: Path, action: str, name: str, purpose: str | None,
                   rename: str | None, members: list[str] | None, folders: list[str] | None,
                   to: str | None) -> tuple[list[str], bool]:
    """Apply one `space` change to `spaces` in place: the notes to print, and whether there is anything to write."""
    folder = functools.partial(_space_folder, project)
    if action == 'add':
        added = _space_name(name)
        _refuse_taken(spaces, added, None)
        spaces.append(Space(name=added, purpose=_space_purpose(purpose or ''),
                            sessions=_space_list(members, 'session', _space_member) or (),
                            folders=_space_list(folders, 'folder', folder) or ()))
        return _take_out(spaces, spaces[-1].sessions, len(spaces) - 1), True
    if action == 'change':
        index = _find_space(spaces, name)
        if rename is None and purpose is None and members is None and folders is None:
            raise Refusal('Nothing to change: give --name, --purpose, --session or --folder.')
        current = spaces[index]
        renamed = current.name if rename is None else _space_name(rename)
        _refuse_taken(spaces, renamed, index)  # the same name in another case is a rename, not a clash
        listed = _space_list(members, 'session', _space_member)
        spaces[index] = dataclasses.replace(  # replace keeps what this change leaves alone: former names (j219)
            current, name=renamed, purpose=current.purpose if purpose is None else _space_purpose(purpose),
            sessions=current.sessions if listed is None else listed,
            folders=current.folders if folders is None else _space_list(folders, 'folder', folder))
        return (_take_out(spaces, listed, index) if listed is not None else []), True
    if action == 'move':
        member = _space_member(name)
        key = member.casefold()
        where = next((space for space in spaces if key in {held.casefold() for held in space.sessions}), None)
        if (to or '').strip().casefold() == 'none':
            if where is None:
                return [f'{member} is in no space already.'], False
            spaces[:] = [_without(space, key) for space in spaces]
            return [f'{member} is in no space now.'], True
        index = _find_space(spaces, to or '')
        target = spaces[index]
        if where is not None and where.name == target.name:
            return [f'{member} is in {target.name} already.'], False
        spaces[:] = [_without(space, key) for space in spaces]
        spaces[index] = dataclasses.replace(spaces[index], sessions=spaces[index].sessions + (member,))
        return [f'{member} moved from {where.name} to {target.name}.' if where is not None
                else f'{member} joins {target.name}.'], True
    gone = spaces.pop(_find_space(spaces, name))  # remove
    notes = [f'Its sessions are in no space now: {", ".join(gone.sessions)}.'] if gone.sessions else []
    if gone.former:  # said aloud: grep no longer finds them in the agreement (db merges rows keep them)
        notes.append(f'Its former names are dropped: {"; ".join(gone.former)}.')
    return notes, True


def _list_spaces(root: Path, env: Mapping[str, str], now: datetime, caller: Caller,
                 state_of: Callable[[int, int | None], State]) -> int:
    """`space` alone: each space, its sessions with their states, its folders; then the running sessions in none."""
    parsed = project_spaces(caller.root)
    if not parsed.spaces:
        print('No spaces yet: suggest them with /sessions suggest, or add one with sessions.py space add.')
        return 0
    # find_caller(need_records=False) went on without the records (review R-I2): names alone, then the fallback.
    directory = build_directory(root, env, now, state_of, caller=caller) if caller.records_read else None
    running = {row.name.casefold() for row in directory.running if row.name} if directory else set()
    closed = ({entry.name.casefold() for entry in (*directory.dormant, *directory.old) if entry.name}
              if directory else set())
    listed = {member for space in parsed.spaces for member in space.sessions}
    roles = role_states(caller.root, listed) if directory else {}

    def state(member: str) -> str:
        key = member.casefold()
        return 'running' if key in running else 'not running' if key in closed else roles.get(key, 'not started')

    for space in parsed.spaces:
        print(f'{space.name}: {space.purpose}')
        if space.sessions:
            print('  sessions: ' + ', '.join(member if directory is None else f'{member} ({state(member)})'
                                             for member in space.sessions))
        if space.folders:
            print('  folders: ' + ', '.join(space.folders))
    if directory is None:
        print(FALLBACK)
        return 0
    roles_of = chat_roles(caller.root, directory.files)
    loose = [row.name or row.short_id for row in directory.running
             if not row.coordinator and space_of(parsed, row.name, roles_of(row.session_id)) is None]
    if loose:
        print('No space: ' + ', '.join(loose))
    return 0


def run_space(root: Path, env: Mapping[str, str], now: datetime, action: str | None, name: str | None = None,
              purpose: str | None = None, rename: str | None = None, sessions: list[str] | None = None,
              folders: list[str] | None = None, to: str | None = None, dry_run: bool = False,
              state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`space`: list the project's spaces, or change them (add, change, move, remove) on the user's word. Needs
    the project's agreement, not a session: the user's own shell may run it."""
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    if action is None:
        return _list_spaces(root, env, now, caller, state_of)
    path = caller.root / AGREEMENT
    with agreement_lock(caller.root):
        text = path.read_text(encoding='utf-8')
        parsed = parse_spaces(_spaces_part(text))
        if parsed.lost:
            raise Refusal('Lines in its ## Spaces section a write would drop: '
                          + '; '.join(f'"{line}"' for line in parsed.lost)
                          + f'. Fix these lines in {path.as_posix()} by hand, or remove them, then run it again.')
        spaces = list(parsed.spaces)
        notes, changed = _change_spaces(spaces, caller.root, action, name or '', purpose, rename, sessions, folders,
                                        to)
        if not changed:
            print('\n'.join(notes))
            return 0
        section = render_spaces(spaces)
        if dry_run:
            print(f'Would write this ## Spaces section in {path.as_posix()}:\n')
            print(section or '(none: the section goes)')
            print()
            for note in notes:
                print(note)
            print("Run it again without --dry-run on the user's yes.")
            return 0
        try:
            write_atomic(path, _assemble(text, section))
        except OSError as error:
            raise WriteFailed(f'Could not write {path.as_posix()} ({error}). Nothing changed; try again in a '
                              'moment.') from error
    print(f'Spaces written to {path.as_posix()}. If the project keeps it in git, commit it by pathspec.')
    for note in notes:
        print(note)
    if not _in_order(text):
        print('Sections put back in order.')
    return 0


def find_repositories(project: Path) -> tuple[list[Path], int]:
    """Every git repository at or under `project` to SURVEY_DEPTH folders down (the project is depth 0), clones
    inside other repositories included, and how many folders could not be read. Links and junctions are never
    followed (a loop, or a folder outside the project)."""
    found: list[Path] = []
    unreadable = 0

    def walk(folder: Path, depth: int) -> None:
        nonlocal unreadable
        try:
            if (folder / '.git').exists():
                found.append(folder)
        except OSError:  # an older Python raises where 3.13 answers False
            unreadable += 1
        if depth == SURVEY_DEPTH:
            return
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            unreadable += 1
            return
        for entry in entries:
            if entry.name.startswith('.') or entry.name in SURVEY_SKIP:
                continue
            try:
                if _linked(entry) or not entry.is_dir():
                    continue
            except OSError:
                unreadable += 1
                continue
            walk(entry, depth + 1)

    walk(project, 0)
    return found, unreadable


def inner_repositories(folder: Path) -> int:
    """How many git repositories sit below `folder`, itself not counted: 2 or more = a workspace (j223)."""
    here = _real(folder)
    return sum(1 for repo in find_repositories(folder)[0] if _real(repo) != here)


def public_remote(url: str) -> str:
    """A remote's address without credentials (spec review I3): http(s) loses its whole user part, since a token can
    be the user alone; ssh and scp forms keep the user (git@, which cloning needs) and lose any password."""
    url = url.strip()
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:  # e.g. an unclosed IPv6 bracket (final review M2): one odd remote must not stop the survey
        return 'an address survey cannot read'
    if parts.scheme in ('http', 'https') and '@' in parts.netloc:
        host = parts.netloc.rsplit('@', 1)[1]
        return urllib.parse.urlunsplit(parts._replace(netloc=host)) + ' (credentials removed)'
    if parts.scheme == 'ssh' and '@' in parts.netloc:
        user, host = parts.netloc.rsplit('@', 1)
        if ':' in user:
            netloc = f"{user.split(':', 1)[0]}@{host}"
            return urllib.parse.urlunsplit(parts._replace(netloc=netloc)) + ' (credentials removed)'
        return url
    scp = None if '://' in url else re.fullmatch(r'(?P<user>[^@/]+)@(?P<rest>[^:/]+:.*)', url)
    if scp and ':' in scp['user']:
        return f"{scp['user'].split(':', 1)[0]}@{scp['rest']} (credentials removed)"
    return url


LOOSE_OBJECTS_FLAG = 2000  # loose git objects past which a repository is named slow (git packs itself at 6700)


# git_start asks whose folder it is for these. A repository found under the project may be anyone's, and has no record in
# the project's main tree: no true answer, so they keep a start of their own. Neither runs what a config names.
UNJUDGED = frozenset(('remote', 'count-objects'))


def _survey_start(repo: Path, args: tuple[str, ...], timeout: int,
                  stdin_text: str | None) -> subprocess.CompletedProcess[str]:
    before = ('--no-pager', '-c', 'core.quotepath=off')
    if args[0] in UNJUDGED:
        return subprocess.run(['git', *before, '-C', str(repo), *args], input=stdin_text, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=timeout,
                              env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'},
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    data = None if stdin_text is None else stdin_text.encode('utf-8')
    done = git_start.git(repo, *before, *args, data=data, seconds=timeout)
    return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode('utf-8', 'replace'),
                                       done.stderr.decode('utf-8', 'replace'))


def _survey_git(repo: Path, *args: str, timeout: int = SURVEY_GIT_SECONDS,
                stdin_text: str | None = None) -> tuple[str | None, str]:
    """A read-only git command in `repo` (`stdin_text` on its stdin): (its output, '') or (None, why): git's first
    complaint, or the time it took. Optional locks off, so a survey never blocks a session's own git; no window."""
    try:
        done = _survey_start(repo, args, timeout, stdin_text)
    except subprocess.TimeoutExpired:
        return None, f'git did not answer in {timeout} s'
    except OSError as error:
        return None, f'git could not run ({error})'
    if done.returncode != 0:
        return None, ((done.stderr or '').strip().splitlines() or [f'git exit {done.returncode}'])[0]
    return done.stdout, ''


@dataclasses.dataclass(frozen=True)
class RepoSurvey:
    """One repository, as the survey reads it."""
    path: str  # from the project root, with /; '.' for the project itself
    remote: str = ''
    last: str = ''  # the last commit's date, YYYY-MM-DD; '' when it has none
    problem: str = ''  # git's complaint, when it would not answer
    files: dict = dataclasses.field(default_factory=dict)  # tracked files per top folder ('.' = the top level)
    commits: dict = dataclasses.field(default_factory=dict)  # commits in the window touching each top folder
    sub_commits: dict = dataclasses.field(default_factory=dict)  # likewise per 'top/second' folder
    readme: str = ''
    plans: tuple[str, ...] = ()
    location: str = ''  # the repository's full path, with /
    loose_objects: int | None = None  # git count-objects -v `count`; None = git could not say
    loose_kib: int | None = None  # its `size`, KiB
    loose_problem: str = ''  # why the count is None
    hosting: tuple[str, ...] = ()  # hosting sign labels (sessions_hosting.signs), from its own ls-files


def _relative(project: Path, folder: Path) -> str:
    try:
        return folder.relative_to(project).as_posix() or '.'
    except ValueError:
        return folder.as_posix()


def ignored_repositories(project: Path, repositories: list[Path], timeout: int) -> set[str]:
    """Repository paths (from the project) the project's own repository ignores, as a clone under a gitignored
    temp folder: no hosting signs there. One batched `check-ignore`; git fails or ignores none -> nothing excluded."""
    keys = [key for key in (_relative(project, repo) for repo in repositories)
            if key != '.' and not Path(key).is_absolute()]
    if not keys:
        return set()
    # -z: NUL-separated both ways (text-mode stdin on Windows would end each line with \r)
    listed, _ = _survey_git(project, 'check-ignore', '--stdin', '-z', timeout=timeout,
                            stdin_text='\0'.join(keys) + '\0')
    return set((listed or '').split('\0')) & set(keys)


def _top(name: str) -> str:
    return name.split('/', 1)[0] if '/' in name else '.'


def _readme_line(repo: Path) -> str:
    """The first line of prose in the repository's README: no heading, badge, HTML or underline."""
    try:
        names = {entry.name.casefold(): entry for entry in repo.iterdir() if entry.is_file()}
    except OSError:
        return ''
    for wanted in ('readme.md', 'readme.rst', 'readme.txt', 'readme'):
        if wanted in names:
            try:
                text = names[wanted].read_text(encoding='utf-8', errors='replace')
            except OSError:
                return ''
            for line in text.splitlines():
                line = line.strip()
                if line and not line.startswith(('#', '<', '!', '[')) and not set(line) <= set('=-'):
                    return line[:BOARD_LINE_MAX]
            return ''
    return ''


def _loose_objects(repo: Path) -> tuple[int | None, int | None, str]:
    """(loose objects, their KiB, '') from `git count-objects -v`, else (None, None, why): unknown is never 0."""
    out, problem = _survey_git(repo, 'count-objects', '-v')
    if out is None:
        return None, None, problem
    found = dict(line.split(': ', 1) for line in out.splitlines() if ': ' in line)
    try:
        return int(found['count']), int(found['size']), ''
    except (KeyError, ValueError):
        return None, None, 'git count-objects gave no count'


def survey_repository(project: Path, repo: Path, days: int) -> RepoSurvey:
    """What a repository holds and where it has been busy, from git alone (read-only)."""
    surveyed = _survey_history(project, repo, days)
    if surveyed.problem:
        return surveyed
    count, kib, why = _loose_objects(repo)
    return dataclasses.replace(surveyed, location=repo.as_posix(), loose_objects=count, loose_kib=kib,
                               loose_problem=why)


def _survey_history(project: Path, repo: Path, days: int) -> RepoSurvey:
    path = _relative(project, repo)
    remotes, problem = _survey_git(repo, 'remote')
    if remotes is None:
        return RepoSurvey(path, problem=problem)
    remote = 'no remote'
    if 'origin' in remotes.split():
        url, problem = _survey_git(repo, 'remote', 'get-url', 'origin')
        if url is None:
            return RepoSurvey(path, problem=problem)
        remote = public_remote(url)
    last, _ = _survey_git(repo, 'log', '-1', '--format=%cs')  # fails in a repository with no commits yet
    last = (last or '').strip()
    listed, problem = _survey_git(repo, 'ls-files')
    if listed is None:
        return RepoSurvey(path, remote=remote, last=last, problem=problem)
    files = Counter(_top(name) for name in listed.splitlines() if name)
    hosting = tuple(signs([name for name in listed.splitlines() if name], repo_file_reader(repo)))
    commits: Counter = Counter()
    sub_commits: Counter = Counter()
    if last:
        log, problem = _survey_git(repo, 'log', f'--since={days}.days', '--name-only', '--format=%x00')
        if log is None:
            return RepoSurvey(path, remote=remote, last=last, problem=problem)
        for chunk in log.split('\x00'):
            names = [name.strip() for name in chunk.splitlines() if name.strip()]
            commits.update({_top(name) for name in names})
            sub_commits.update({'/'.join(name.split('/')[:2]) for name in names if name.count('/') >= 2})
    plans: list[tuple[float, str]] = []
    every, _ = _survey_git(repo, 'ls-files', '--cached', '--others', '--exclude-standard')
    cutoff = time.time() - PLAN_DAYS * 86400
    for name in (every or '').splitlines():
        parts = name.split('/')
        if name.endswith('.md') and 'plans' in parts[:-1]:
            try:
                modified = (repo / name).stat().st_mtime
            except OSError:
                continue
            if modified >= cutoff:
                plans.append((modified, parts[-1]))
    return RepoSurvey(path, remote=remote, last=last, files=dict(files), commits=dict(commits),
                      sub_commits=dict(sub_commits), readme=_readme_line(repo),
                      plans=tuple(name for _, name in sorted(plans, reverse=True)), hosting=hosting)


def _segments(path: str) -> list[str]:
    return [part for part in os.path.normcase(path.replace('/', os.sep)).split(os.sep) if part]


def _repo_block(survey: RepoSurvey, display: str) -> list[str]:
    """A repository's lines: what it is, then its folders by recent commits, then its recent plans."""
    if survey.problem:
        return [f'{display}: {survey.problem}']
    lines = [f'{display} ({survey.remote}, last commit {survey.last or "none"})']
    if survey.loose_objects is not None and survey.loose_objects > LOOSE_OBJECTS_FLAG:
        place = printed_word(survey.location, '<the repository>')
        lines.append(f'  slow git: {survey.loose_objects} loose objects ({(survey.loose_kib or 0) / 1024:.1f} MB); '
                     f'pack them: git -C {place} gc --prune=never')
    elif survey.loose_problem:
        lines.append(f'  loose objects: unknown ({survey.loose_problem})')
    if survey.hosting:
        lines.append(_cut(f'  hosting: {", ".join(survey.hosting)}'))
    if survey.readme:
        lines.append(f'  {survey.readme}')
    plans = ([_cut(f'  plans: {len(survey.plans)} ({", ".join(survey.plans[:SURVEY_SUBFOLDERS])})')]
             if survey.plans else [])
    tops = sorted((top for top in set(survey.files) | set(survey.commits) if top != '.'),
                  key=lambda top: (-survey.commits.get(top, 0), -survey.files.get(top, 0), top))
    room = SURVEY_REPO_LINES - len(lines) - len(plans)
    if len(tops) > room:
        room -= 1  # for the line that says how many more
    for top in tops[:max(room, 0)]:
        busiest = sorted(((sub.split('/', 1)[1], count) for sub, count in survey.sub_commits.items()
                          if sub.startswith(top + '/')), key=lambda item: (-item[1], item[0]))[:SURVEY_SUBFOLDERS]
        line = f'  {top}: ' + ', '.join(([_plural(survey.files[top], 'file')] if survey.files.get(top) else [])
                                        + ([_plural(survey.commits[top], 'commit')] if survey.commits.get(top)
                                           else []))
        lines.append(line + (f' ({", ".join(f"{name} {count}" for name, count in busiest)})' if busiest else ''))
    if len(tops) > max(room, 0):
        lines.append(f'  and {_plural(len(tops) - max(room, 0), "more folder")}')
    return lines + plans


def _uncovered(surveys: list[RepoSurvey], spaces: Spaces) -> list[str]:
    """Busy top folders no space's folders hold (paths from the project root, compared by segment, case as the
    system compares it: review I4), each with its busy subfolders no space holds."""
    covers = [_segments(folder) for space in spaces.spaces for folder in space.folders]

    def covered(path: str) -> bool:
        parts = _segments(path)
        return any(cover and parts[:len(cover)] == cover for cover in covers)

    lines = []
    for survey in surveys:
        prefix = '' if survey.path == '.' else survey.path + '/'
        for top, count in sorted(survey.commits.items(), key=lambda item: (-item[1], item[0])):
            if top == '.' or count < SURVEY_BUSY or covered(prefix + top):
                continue
            busy = [(sub, n) for sub, n in survey.sub_commits.items() if sub.startswith(top + '/') and n >= SURVEY_BUSY]
            open_subs = sorted(((sub, n) for sub, n in busy if not covered(prefix + sub)), key=lambda item: -item[1])
            if busy and not open_subs:
                continue
            subs = '; ' + ', '.join(f'{sub.split("/", 1)[1]} {n}' for sub, n in open_subs) if open_subs else ''
            lines.append(f'  {prefix}{top} ({_plural(count, "commit")}{subs})')
    return lines


def _count_files(folder: Path) -> int:
    count = 0
    for where, folders, files in os.walk(folder):  # os.walk follows a junction: prune links (review R-M10d)
        folders[:] = [name for name in folders if not name.startswith('.') and name not in SURVEY_SKIP
                      and not _linked(Path(where, name))]
        count += len(files)
    return count


def format_survey(project: Path, surveys: list[RepoSurvey], unreadable: int, spaces: Spaces, days: int) -> str:
    """The survey's page: each repository under its group folders, then the busy folders no space covers."""
    count = len(surveys)
    lines = [f'Survey of {project.as_posix()}: {count} {"repository" if count == 1 else "repositories"}; '
             f'commits in the last {days} days.']
    if not surveys:
        lines.append('No git repositories here: top folders by file count.')
        tops = []
        for entry in _listing(project):
            if entry.name.startswith('.') or entry.name in SURVEY_SKIP or _linked(entry) or not entry.is_dir():
                continue
            tops.append((_count_files(entry), entry.name))
        lines += [f'  {name}: {_plural(files, "file")}' for files, name in sorted(tops, key=lambda item: (-item[0],
                                                                                                      item[1]))]
    paths = {survey.path for survey in surveys}

    def in_a_repo(folder: str) -> bool:
        return '.' in paths or any(folder == path or folder.startswith(path + '/') for path in paths)

    headed: set[str] = set()
    for survey in sorted(surveys, key=lambda item: item.path):
        parts = survey.path.split('/')
        for depth in range(1, len(parts)):
            folder = '/'.join(parts[:depth])
            if folder not in headed and not in_a_repo(folder):
                held = sum(1 for path in paths if path.startswith(folder + '/'))
                lines.append(f'Group {folder}/ ({held} {"repository" if held == 1 else "repositories"})')
                headed.add(folder)
        lines += _repo_block(survey, project.name if survey.path == '.' else survey.path)
    if surveys:
        if not spaces.spaces:
            lines.append('No spaces yet.')
        else:
            open_lines = _uncovered(surveys, spaces)
            lines += ['Not covered by any space:', *open_lines] if open_lines else ['Every busy folder is in a space.']
    if unreadable:
        lines.append(f'{_plural(unreadable, "folder")} could not be read.')
    return '\n'.join(lines)


def run_survey(root: Path, env: Mapping[str, str], days: int) -> int:
    """`survey`: read-only but for one cache: every repository in the project, for suggesting spaces and sessions
    (suggest.md); writes their hosting signs to hosting.json in the state folder, when that folder exists."""
    if not 1 <= days <= 3650:
        raise Refusal('--days must be 1-3650.')
    if shutil.which('git') is None:
        print('git is not installed: survey cannot read history.')
        return 1
    project = find_caller(root, env, need_records=False).root
    repositories, unreadable = find_repositories(project)
    surveys = [survey_repository(project, repo, days) for repo in repositories]
    ignored = ignored_repositories(project, repositories, SURVEY_GIT_SECONDS)
    surveys = [dataclasses.replace(survey, hosting=()) if survey.path in ignored else survey for survey in surveys]
    found = {survey.path: [] if survey.path in ignored else None if survey.problem else list(survey.hosting)
             for survey in surveys}
    write_survey_cache(project, datetime.now(timezone.utc), found)
    print(format_survey(project, surveys, unreadable, project_spaces(project), days))
    return 0
