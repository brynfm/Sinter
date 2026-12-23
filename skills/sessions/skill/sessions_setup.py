"""register, the agreement and its parts, spaces as written, settings, tidy, migrate, backup, setup.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    AGREEMENT, board_line, CLAUDE_DEFAULT_CLEANUP_DAYS, DATABASE, EXCLUDES, FILES_DIR, _home, KEEP_CONVERSATION_DAYS, NOT_SET_UP,
    NOTE_MAX, _one_line, _plural, process_state, PROJECT_PART, _queue_items, read_text_file, _real, RecordsUnavailable,
    Refusal, SESSION_ID, _stamp, State, SUBAGENT_FILE, WriteFailed)
from sessions_base import command_word
from sessions_files import (
    _json_records, load_session_files, _payload, _reading, write_atomic, write_session_file, _writing)
from sessions_background import is_working
from sessions_agreement import (
    _agreement_user, agreement_style, _coordinator_part, DECLINED_LINE, _in_order, PER_PROJECT, project_body,
    project_part_present, STAGED_PLAN, staged_roles,
    _project_part, project_spaces, render_agreement, style_problem, with_project_body, without_declined, WORKSPACE,
    render_coordinator_part, _script_path, space_of, _spaces_part, _template)
from sessions_coordination import agreement_lock, _holds_role, load_coordinator, write_coordinator
from sessions_directory import (
    build_directory, _coordinator_instructions, _coordinator_refusal, _derived_address_in, find_caller,
    _folder, _identity, _mine, _session_caller)
from sessions_level import working_notice
from sessions_listing import _columns, _running_cells
from sessions_ready import FIX_ROLE
from sessions_state_dir import (
    describe_state_dir, make_state_dir, plan_state_dir, refuse_windows, state_dir_excludes, StateDirPlan)


def run_register(root: Path, env: Mapping[str, str], now: datetime, note_text: str, coordinator: bool = False,
                 state_of: Callable[[int, int | None], State] = process_state, role: str | None = None,
                 join: str | None = None) -> int:
    """`register`: set this session's note, then print its row as the listing now shows it. `role`: its core role
    (j387 R12), kept until another --role; coordinator also takes the coordinator role, as --coordinator. Another
    core role is refused to the coordinator's own session and with --coordinator: the role is a session of its own
    (final review I1: a coordinator running ready's role fix retagged itself, and ready passed). `join`: then its own
    role join (j614 S6 P2)."""
    coordinator = coordinator or role == 'coordinator'
    if not SESSION_ID.fullmatch(env.get('CLAUDE_CODE_SESSION_ID', '')):
        print('register must run inside a Claude Code session: CLAUDE_CODE_SESSION_ID is missing or malformed.')
        return 2
    text = _one_line(note_text)
    if not 1 <= len(text) <= NOTE_MAX:
        print(f'The note must be 1-{NOTE_MAX} characters; this one is {len(text)}. Keep it to a line or two.')
        return 2
    try:
        caller = _session_caller(root, env, need_records=False)
    except Refusal as refusal:
        print(refusal)
        return 2
    address = _derived_address_in(text, {_folder(record.cwd) for record in caller.records} | {caller.folder.name})
    if address:
        print('A note names other sessions by name, as the listing does (guns, ships), never by address: '
              f'addresses change at every restart. This note mentions {address}.')
        return 2
    mine, previous = _mine(caller, load_session_files(caller.root))
    if role not in (None, 'coordinator') and (
            coordinator or _holds_role(caller.session_id, mine, load_coordinator(caller.root))):
        print(f"The {role} role is a session of its own, never this project's coordinator: "
              + FIX_ROLE.format(role=role) + '.')
        return 2
    if coordinator and _bound(caller.root):  # j508 D6: once bound the seat moves by role claim only
        print("This project's coordinator is a bound role now: use role claim coordinator.")
        return 1
    if coordinator:
        refusal = _coordinator_refusal(root, caller, state_of)
        if refusal:
            print(refusal)
            return 2
    payload = {**_payload(mine, caller.session_id), 'note': text, **_identity(root, env, caller, now),
               **({'role': role} if role else {})}
    try:
        write_session_file(caller.root, payload, previous)
    except OSError as error:
        print(f'Could not write the note ({error}). Nothing changed; try again in a moment.')
        return 1
    if coordinator:
        current = load_coordinator(caller.root)
        data = dict(current.data) if current is not None else {}
        data.update(holder=caller.session_id, holderPid=caller.own.pid,
                    holderProcStart=str(caller.own.proc_start), since=_stamp(now))
        write_coordinator(caller.root, data, _stamp(now))
    try:
        directory = build_directory(root, env, now, caller=caller)
    except RecordsUnavailable:
        directory = None
    mine_rows = [row for row in directory.running if row.session_id == caller.session_id] if directory else []
    if mine_rows:
        print('Registered. Your row now reads:')
        print('\n'.join(_columns([_running_cells(row, False, Counter(), Counter()) for row in mine_rows])))
    else:
        print(f'Registered: {text}')
    others = [row for row in directory.running if row.session_id != caller.session_id] if directory else []
    if notice := working_notice(env, sum(map(is_working, others))):
        print(notice)
    if coordinator:
        print(board_line(caller.root))
        print(f"You are this project's coordinator: read {_coordinator_instructions()} now.")
    spaces = project_spaces(caller.root)
    if spaces.spaces and not coordinator and not any(row.coordinator for row in mine_rows):
        name = (mine_rows[0].name if mine_rows else None) or _identity(root, env, caller, now)['name']
        where = space_of(spaces, name)
        # A space lists names, so the command takes one; any but a bare word stays out of it (spec G4).
        print(f'Space: {where}.' if where else
              f'No space lists "{" ".join(name.split())}".\nWith the user\'s OK: sessions.py space move '
              f'{command_word(name, "<its name>")} <space>' if name else
              'No space: this session has no name yet; ask the user to /rename it.')
    if join:
        import sessions_role  # lazy: identity and the role store; a refused join is one line, the registration stands
        sessions_role.join_self(root, env, now, join)
    return 0


def _bound(project: Path) -> bool:
    import sessions_role_store as roles  # lazy: it imports sessions_store
    with _reading(project) as conn:
        return conn is not None and roles.binding(conn, roles.COORDINATOR) is not None


def _git(folder: Path, *args: str, timeout: float = 30) -> str | None:
    """A git command's output in `folder`, or None when git is missing, the folder is not in a repository, or git
    takes over `timeout` seconds."""
    try:
        done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=timeout,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))  # the board's runs too (j161)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _repository_problem(folder: Path) -> str | None:
    """Why git could not say whether `folder` is in a repository, or None when it plainly is not one.

    A missing git, or a repository git refuses (another user's, without safe.directory), must not read as
    "not a repository": the agreement and the sessions' files would then sit in it unexcluded.
    """
    try:
        done = subprocess.run(['git', '-C', str(folder), 'rev-parse', '--show-toplevel'], capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        return f'git could not run: {error}'
    first = (done.stderr.strip().splitlines() or [f'git exited {done.returncode}'])[0]
    return None if done.returncode == 0 or 'not a git repository' in first.lower() else first


def _not_a_project(top: Path, config: Path) -> str | None:
    """Why `top` must not be set up as a project, or None when it may be. The home folder's .claude/ is Claude
    Code's own configuration folder, not a project's, and a folder holding the home folder would take in every
    loose folder under it."""
    here = _real(top)
    home = _home()
    if home is not None and here == _real(home):
        return 'it is your home folder, not a project'
    if _real(top / '.claude') == _real(config):
        return "its .claude folder is Claude Code's own configuration folder"
    if home is not None and _real(home).startswith(here.rstrip(os.sep) + os.sep):
        return 'it holds your home folder, so every folder under it would be one project'
    return None


def exclude_from_git(top: Path, extra: Sequence[str] = ()) -> list[str] | None:
    """Add the project's files (and `extra`: setup --state-dir's link and folder) to its repository's own exclude
    file, which is never committed. Returns the entries added ([] when they were there already), or None outside a
    repository.

    `--git-path` answers relative to the folder git ran in, so it is resolved against `top`. Linked worktrees
    share the main repository's exclude file, which suits the anchored entries.
    """
    answer = _git(top, 'rev-parse', '--git-path', 'info/exclude')
    if answer is None:
        return None
    exclude = Path(answer) if Path(answer).is_absolute() else top / answer
    existing = exclude.read_text(encoding='utf-8') if exclude.is_file() else ''
    missing = [line for line in (*EXCLUDES, *extra) if line not in existing.splitlines()]
    if missing:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with open(exclude, 'a', encoding='utf-8', newline='\n') as handle:
            if existing and not existing.endswith('\n'):
                handle.write('\n')
            handle.write('\n'.join(missing) + '\n')
    return missing


def read_settings(root: Path) -> tuple[Path, dict | None, str | None]:
    """The user's Claude Code settings: (path, settings, None), {} for no file; (path, None, problem) when unreadable."""
    path = root / 'settings.json'
    if not path.exists():
        return path, {}, None
    try:
        settings = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        return path, None, str(error)
    return (path, settings, None) if isinstance(settings, dict) else (path, None, 'not a JSON object')


def write_settings(path: Path, settings: Mapping[str, object]) -> None:
    """The user's settings rewritten whole, atomically. A settings file kept elsewhere behind a link (dotfiles) is
    written where the link points: replacing the link would quietly detach it."""
    target = path.resolve() if path.is_symlink() else path
    write_atomic(target, json.dumps(settings, indent=2, ensure_ascii=False) + '\n')


def kept_days(settings: Mapping[str, object]) -> int:
    """Days Claude Code keeps an unused conversation: cleanupPeriodDays, its default when absent or invalid."""
    value = settings.get('cleanupPeriodDays')
    valid = isinstance(value, int) and not isinstance(value, bool) and value > 0
    return value if valid else CLAUDE_DEFAULT_CLEANUP_DAYS  # type: ignore[return-value]


# Claude Code's managed settings files, by system. Twin of MANAGED_FOLDERS in sinterlib/config.py: this skill installs
# alone and cannot import sinterlib.
MANAGED_FOLDERS = {'linux': ('/etc/claude-code',), 'darwin': ('/Library/Application Support/ClaudeCode',),
                   'win32': ('C:/Program Files/ClaudeCode',)}
REMOTE_SETTINGS = 'remote-settings.json'  # server-managed settings Claude Code caches in its config folder


def managed_folders() -> list[Path]:
    """The folders holding managed-settings.json and managed-settings.d on this system (tests replace this)."""
    return [Path(folder) for folder in MANAGED_FOLDERS.get('linux' if sys.platform.startswith('linux') else sys.platform,
                                                           ())]


def managed_files(folder: Path) -> list[Path]:
    """A managed folder's managed-settings.json, then its managed-settings.d drop-ins in order. Claude Code ignores
    hidden files there, as it does any not ending in .json."""
    return [folder / 'managed-settings.json',
            *sorted(path for path in (folder / 'managed-settings.d').glob('*.json') if not path.name.startswith('.'))]


class Retention(NamedTuple):
    days: int
    source: str  # the file that sets it (posix path), or 'default'
    managed: bool  # a managed source: it beats the user's settings.json


def _valid_days(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _cleanup_in(path: Path) -> int | None:
    """cleanupPeriodDays in one managed file, None when unreadable, not an object, or absent or invalid (Claude Code
    never applies an invalid managed value, so the next source decides)."""
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    value = data.get('cleanupPeriodDays') if isinstance(data, dict) else None
    return value if _valid_days(value) else None


def effective_kept_days(root: Path, user_settings: Mapping[str, object]) -> Retention:
    """Days Claude Code really keeps an unused conversation. Precedence: managed over the user's settings.json. Managed
    sources, highest first (first-wins: the highest source that sets a valid cleanupPeriodDays decides, the rest are
    ignored; managedSourcesBehavior "merge" is not modelled): server-managed remote-settings.json in the config folder,
    then the managed-settings.json files (a later drop-in in managed-settings.d wins). MDM or registry policy is not
    read. Read-only: no managed file is ever written."""
    remote = root / REMOTE_SETTINGS
    days = _cleanup_in(remote)
    if days is not None:
        return Retention(days, remote.as_posix(), True)
    for folder in managed_folders():
        found: tuple[int, Path] | None = None
        for path in managed_files(folder):
            days = _cleanup_in(path)
            if days is not None:
                found = (days, path)  # later wins
        if found is not None:
            return Retention(found[0], found[1].as_posix(), True)
    value = user_settings.get('cleanupPeriodDays')
    if _valid_days(value):
        return Retention(value, (root / 'settings.json').as_posix(), False)  # type: ignore[arg-type]
    return Retention(CLAUDE_DEFAULT_CLEANUP_DAYS, 'default', False)


def managed_wins_note(found: Retention, settings: Mapping[str, object] | None) -> str:
    """Why the user's cleanupPeriodDays changes nothing: the managed value (found.managed) wins."""
    own = settings.get('cleanupPeriodDays') if settings else None
    ignored = f"; the user's cleanupPeriodDays {own} in settings.json does not apply" if own is not None else ''
    return f'the managed value wins: {found.days} days (managed: {found.source}){ignored}'


def keep_conversations(root: Path, dry_run: bool) -> str | None:
    """Raise cleanupPeriodDays to KEEP_CONVERSATION_DAYS in the user's settings, every other setting kept. The
    line to print, or None when conversations are kept that long already. Never fails setup: a problem is a
    warning naming the setting to change by hand."""
    path, settings, problem = read_settings(root)
    by_hand = (f'Claude Code deletes a conversation left unused {CLAUDE_DEFAULT_CLEANUP_DAYS} days: set '
               f'cleanupPeriodDays there to {KEEP_CONVERSATION_DAYS} by hand.')
    if settings is None:
        if not effective_kept_days(root, {}).managed:  # a managed value decides whatever the file holds
            return f'WARNING: could not read {path.as_posix()} ({problem}). {by_hand}'
        settings = {}
    found = effective_kept_days(root, settings)
    days = found.days
    if days > CLAUDE_DEFAULT_CLEANUP_DAYS:  # chosen, shorter or longer than ours (tidy, the coordinator mod)
        return None
    if found.managed:  # settings.json would change nothing: left alone (j151)
        return (f'Claude Code deletes a conversation left unused {days} days and setup cannot change it: '
                f'{managed_wins_note(found, settings)}. The policy owner raises it, or keep each session in use. '
                'Setup leaves cleanupPeriodDays alone.')
    what = (f"Claude Code's conversations {KEEP_CONVERSATION_DAYS} days, not {days}"
            f"{' (its default)' if settings.get('cleanupPeriodDays') != days else ''} "
            f'(cleanupPeriodDays in {path.as_posix()})')
    if dry_run:
        return f'It would also keep {what}.'
    try:
        write_settings(path, {**settings, 'cleanupPeriodDays': KEEP_CONVERSATION_DAYS})
    except OSError as error:
        return f'WARNING: could not write {path.as_posix()} ({error}). {by_hand}'
    return f'kept {what}'


def _linked(path: Path) -> bool:
    """A symbolic link or a Windows junction: tidy never follows one out of Claude Code's folder."""
    return path.is_symlink() or bool(getattr(path, 'is_junction', lambda: False)())


def _listing(folder: Path) -> list[Path]:
    """A folder's entries, sorted; none when it cannot be listed (permissions, deleted under us)."""
    try:
        return sorted(folder.iterdir())
    except OSError:
        return []


def _bytes(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def old_subagents(root: Path, days: int, now: datetime) -> list[tuple[Path, list[Path]]]:
    """Each subagent last written more than `days` before `now`: (its session's subagents folder, its files). A
    subagent is `agent-<id>.jsonl` and `agent-<id>.meta.json` anywhere under
    <config>/projects/<project>/<session>/subagents/, judged by the newer of the two (the meta file is written at
    its start). Nothing else is ever chosen; links are never followed."""
    cutoff = now.timestamp() - days * 86400
    projects = root / 'projects'
    found: list[tuple[Path, list[Path]]] = []
    if not projects.is_dir() or _linked(projects):
        return found
    for project in _listing(projects):
        if _linked(project) or not project.is_dir():
            continue
        for session in _listing(project):
            subagents = session / 'subagents'
            if _linked(session) or _linked(subagents) or not subagents.is_dir():
                continue
            for folder, dirs, files in os.walk(subagents):
                dirs[:] = sorted(d for d in dirs if not _linked(Path(folder) / d))
                groups: dict[str, list[Path]] = {}
                for name in sorted(files):
                    match = SUBAGENT_FILE.fullmatch(name)
                    if match and not _linked(Path(folder) / name):
                        groups.setdefault(match.group(1), []).append(Path(folder) / name)
                for paths in groups.values():
                    try:
                        newest = max(path.stat().st_mtime for path in paths)
                    except OSError:  # deleted under us: not ours to judge
                        continue
                    if newest < cutoff:
                        found.append((subagents, paths))
    return found


def _size(megabytes: float) -> str:
    return f'{megabytes / 1000:.2f} GB' if megabytes >= 1000 else f'{megabytes:.1f} MB'


def run_tidy(root: Path, now: datetime, subagent_days: int, conversation_days: int | None, dry_run: bool) -> int:
    """`tidy`: delete subagent transcripts older than `subagent_days`; with `conversation_days`, set Claude Code's
    conversation retention (cleanupPeriodDays) to exactly that. Exit 1 when something could not be done."""
    if subagent_days < 1 or (conversation_days is not None and conversation_days < 1):
        raise Refusal('tidy needs at least 1 day for --subagent-days and --conversation-days.')
    failed = False
    if conversation_days is not None:
        path, settings, problem = read_settings(root)
        if (managed := effective_kept_days(root, settings or {})).managed:  # j151: settings.json would change nothing
            print(f'Claude Code keeps conversations {managed.days} days whatever settings.json says, so '
                  f'--conversation-days {conversation_days} is not applied and settings.json is left alone: '
                  f'{managed_wins_note(managed, settings)}.')
            failed = managed.days != conversation_days
        elif settings is None:
            print(f"WARNING: could not read {path.as_posix()} ({problem}): Claude Code's conversation retention is "
                  'not changed.')
            failed = True
        elif settings.get('cleanupPeriodDays') != conversation_days:
            change = f'{conversation_days} days, not {kept_days(settings)} (cleanupPeriodDays in {path.as_posix()})'
            if dry_run:
                print(f"Would keep Claude Code's conversations {change}.")
            else:
                try:
                    write_settings(path, {**settings, 'cleanupPeriodDays': conversation_days})
                    print(f'Claude Code now keeps conversations {change}.')
                except OSError as error:
                    print(f"WARNING: could not write {path.as_posix()} ({error}): Claude Code's conversation "
                          'retention is not changed.')
                    failed = True
    projects = root / 'projects'
    if _linked(projects):  # moved to another drive behind a link: not followed, and said so
        print(f'{projects.as_posix()} is a link: tidy does not follow it, so no subagent transcript was examined.')
        return 1 if failed else 0
    agents = old_subagents(root, subagent_days, now)
    age = f'last written more than {subagent_days} days ago'
    if not agents:
        print(f'No subagent transcript was {age}.')
        return 1 if failed else 0
    if dry_run:
        megabytes = sum(_bytes(path) for _, paths in agents for path in paths) / 1e6
        print(f'Would delete {len(agents)} subagent transcript{"s" if len(agents) != 1 else ""} ({_size(megabytes)}) '
              f'{age}.')
        return 1 if failed else 0
    deleted, freed, problems = 0, 0, []
    emptied: set[tuple[Path, Path]] = set()
    for subagents, paths in agents:
        ok = True
        for path in paths:
            try:
                size = _bytes(path)
                path.unlink(missing_ok=True)
                freed += size
                emptied.add((subagents, path.parent))
            except OSError as error:
                problems.append(f'{path.as_posix()} ({error})')
                ok = False
        deleted += ok
    for subagents, folder in sorted(emptied, key=lambda pair: -len(pair[1].parts)):
        while folder == subagents or subagents in folder.parents:  # up to subagents/, never the session's folder
            try:
                folder.rmdir()
            except OSError:
                break
            if folder == subagents:
                break
            folder = folder.parent
    print(f'Deleted {deleted} subagent transcript{"s" if deleted != 1 else ""} ({_size(freed / 1e6)}) {age}.')
    if problems:
        print(f'Could not delete {len(problems)} file{"s" if len(problems) != 1 else ""}, for example '
              f'{problems[0]}; the next tidy tries again.')
        return 1
    return 1 if failed else 0


def run_migrate(root: Path, env: Mapping[str, str], now: datetime, dry_run: bool) -> int:
    """`migrate`: move this project's JSON records into its database now (its first write does it anyway); with
    --dry-run, say what it would write and write nothing."""
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    project = caller.root
    with _reading(project) as conn:
        if conn is not None:
            print(f'{(project / DATABASE).as_posix()} is in use already: nothing to import.')
            return 0
    _, data, files, skipped = _json_records(project)
    queued = sum(len(items) for _, items in _queue_items(data or {}).values())
    entries = sum(len(file.backlog) for _, file in files)
    parts = [_plural(len(files), 'session'), f'{entries} backlog entr{"y" if entries == 1 else "ies"}',
             _plural(queued, 'queued item'), _plural(sum(file.status is not None for _, file in files), 'status line'),
             _plural(sum(file.waiting is not None for _, file in files), 'wait'),
             _plural(sum(len(file.starts) for _, file in files), 'start'),
             _plural(sum(len(file.asks) for _, file in files), 'ask')]
    said = ', '.join(parts) + (", the coordinator's record" if data is not None else '')
    skip = f' Not a record (skipped): {", ".join(skipped)}.' if skipped else ''
    if dry_run:
        print(f'Would import: {said}.{skip}')
        return 0
    with _writing(project):
        pass  # opening it for writing imports
    print(f'Imported: {said}.{skip}')
    return 0


def run_backup(root: Path, env: Mapping[str, str], now: datetime) -> int:
    """`backup`: copy this project's database to session-roles/backup/sessions-<date>.db (the mod's daily step);
    the newest store.BACKUPS_KEPT kept."""
    caller = find_caller(root, env, need_records=False)
    if not caller.set_up:
        raise Refusal(NOT_SET_UP)
    path = caller.root / DATABASE
    if not path.is_file():
        print('No sessions database yet: nothing to back up.')
        return 0
    conn = store.connect(path)
    try:
        if store.version(conn) == 0:  # a first write that never committed: nothing kept (final review M5)
            print('No sessions database yet: nothing to back up.')
            return 0
        target = store.backup(conn, path.parent, now.astimezone().date().isoformat())
    finally:
        conn.close()
    print(f'Backed up to {target.as_posix()}.')
    return 0


STYLE_FLAGS = {'workspace': WORKSPACE, 'per-project': PER_PROJECT}  # setup --style's values -> agreement_style's


def _repositories(count: int) -> str:
    return f'{count} repositor{"y" if count == 1 else "ies"}'


def _first_style(top: Path, style: str | None) -> tuple[str, str]:
    """A first setup's style and the line saying why: --style when given, else per project, whatever the folder holds
    (j233: a per-project repo can hold reference clones; a workspace is its Style line alone). 2 or more repositories
    below it (survey's walk): the line names --style workspace."""
    if style is not None:
        return STYLE_FLAGS[style], f'style: {STYLE_FLAGS[style]} (--style {style})'
    from sessions_spaces import inner_repositories  # here, not at the top: sessions_spaces imports this module
    count = inner_repositories(top)
    line = f'style: {PER_PROJECT} ({_repositories(count)} under it)'
    return PER_PROJECT, line + ('; --style workspace for one board over them all' if count >= 2 else '')


def _empty_staged_state(top: Path) -> tuple[int, int] | None:
    """Only an ordinary, empty local state folder can resume an interrupted first setup."""
    state = top / FILES_DIR
    try:
        for folder in (state.parent, state):
            info = folder.lstat()
            if (not stat.S_ISDIR(info.st_mode) or not info.st_ino
                    or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                return None
        if state.resolve(strict=True) != state.absolute() or any(state.iterdir()):
            return None
        return info.st_dev, info.st_ino
    except (OSError, RuntimeError):
        return None


def run_setup(root: Path, env: Mapping[str, str], user: str | None, project_part_file: str | None,
              refresh: bool, dry_run: bool, coordinator: str | None = None, state_dir: str | None = None,
              style: str | None = None, own_board: bool = False, staged: bool = False,
              resume_staged: bool = False) -> int:
    """`setup`: write a project's agreement and make its sessions' folder; or rewrite the agreement from the
    installed templates (--refresh), adding or removing its coordinator section (--coordinator, --no-coordinator).
    A first setup writes the coordinator section unless --no-coordinator (j387 R1, R8): `coordinator` None or 'add'
    with it, 'remove' without. --project-part alone on an agreement whose project part is empty fills it (R10).
    --state-dir: the state in a folder outside .claude, linked (sessions_state_dir), alone or with the first setup.
    --style (STYLE_FLAGS): the agreement's work style; a first setup without it is per project (_first_style).
    A first setup in a repository under a board (sessions_style.board_above) is refused unless --own-board (j229)."""
    caller = find_caller(root, env, need_records=False)
    toplevel = _git(caller.folder, 'rev-parse', '--show-toplevel')
    top = Path(toplevel) if toplevel else caller.folder
    problem = _not_a_project(top, root)
    if problem:
        nearest = '' if _real(top) == _real(caller.folder) else f' (the repository {caller.folder.as_posix()} is in)'
        print(f'Will not set up {top.as_posix()}{nearest}: {problem}. Set up from a session working in the '
              "project's own folder; if that folder is not a git repository of its own, make it one first "
              '(git init).')
        return 2
    target = top / AGREEMENT
    script = _script_path(root)
    if resume_staged and not staged:
        print('Use --resume-staged only to retry --staged-roles on an empty state directory.')
        return 2
    if staged and (coordinator != 'add' or refresh or project_part_file is not None or state_dir is not None
                   or _real(top) != _real(caller.folder) or os.path.lexists(target)
                   or (not resume_staged and os.path.lexists(top / FILES_DIR))):
        print('Use setup --user NAME --coordinator --staged-roles only for first setup in the project root, '
              'without existing session state, --state-dir or --project-part. For an interrupted setup, '
              'inspect the empty state directory and retry with --resume-staged.')
        return 2
    prior = _empty_staged_state(top) if resume_staged else None
    if resume_staged and prior is None:
        print('Recovery needs an ordinary empty state directory. Inspect the project before continuing.')
        return 2
    if state_dir is not None:
        refuse_windows()
        if refresh or (coordinator and target.exists()):  # a first setup takes either (review 3b M4)
            print('setup --state-dir goes alone, or with the first setup: leave out --refresh, --coordinator and '
                  '--no-coordinator on a set-up project.')
            return 2
        if target.exists() and not (user or project_part_file):
            if style is not None:
                print('setup --state-dir on a set-up project goes alone: leave out --style (setup --refresh --style '
                      'changes the style).')
                return 2
            return _relocate(root, caller, top, state_dir, dry_run)
    first = not refresh and not target.exists()
    first_with_coordinator = first and coordinator in (None, 'add')  # j268: one call; j387: the default
    first_without = first and coordinator == 'remove' and bool(user)  # j387: --no-coordinator on a first setup
    if (refresh or coordinator) and not (first_with_coordinator or first_without):
        if user or project_part_file:
            print("setup --refresh, --coordinator and --no-coordinator keep the agreement's user and project part: "
                  'leave out --user and --project-part, or change those by hand with the user\'s OK.')
            return 2
        if not target.is_file():
            print(f'{top.as_posix()} is not set up for /sessions: nothing to {"refresh" if refresh else "change"}.')
            return 2
        with agreement_lock(top):
            return _rewrite_agreement(root, target, script, refresh, dry_run, coordinator,
                                      None if style is None else STYLE_FLAGS[style])
    if target.exists() and project_part_file and not user and state_dir is None:
        if style is not None or own_board:  # review 3b M5: the first fill would ignore them
            print('setup --project-part on a set-up project goes alone: leave out --style and --own-board '
                  '(setup --refresh --style changes the style).')
            return 2
        with agreement_lock(top):
            filled = _fill_project_part(target, project_part_file, dry_run)
        if filled is not None:
            return filled
    if target.exists():
        print(f'{target.as_posix()} exists already: change it by editing it, with the user\'s OK, or refresh its '
              'standard part (setup --refresh).')
        return 2
    from sessions_style import board_above  # here, not at the top: sessions_style imports this module
    parent = None if own_board else board_above(top)
    if parent is not None:
        print(f'Will not set up {top.as_posix()}: it is a repository inside {parent.as_posix()}, which is set up for '
              f'/sessions: sessions opened in {parent.as_posix()} share its board. Open the session there. A separate '
              "board for this repository only on the user's word: setup --own-board.")
        return 2
    name = _one_line(user or '')
    if not name or '-->' in name:
        print('setup needs the user\'s name, as sessions should call them: --user NAME.')
        return 2
    try:
        project_part = read_text_file(Path(project_part_file)) if project_part_file else ''
    except OSError as error:
        raise Refusal(f'Could not read the project part from {project_part_file} ({error}).') from error
    if STAGED_PLAN in project_part:
        raise Refusal('A role plan belongs to first setup with --staged-roles, not --project-part.')
    if staged:
        project_part = STAGED_PLAN
    chosen, style_line = _first_style(top, style)
    section = render_coordinator_part(name, script) if first_with_coordinator else ''
    text = render_agreement(_template(), name, script, project_part, section, style=chosen)
    plan = plan_state_dir(root, caller, top, state_dir) if state_dir is not None else None
    if dry_run:
        print(f'Would set up {top.as_posix()}: this agreement goes in {AGREEMENT.as_posix()} there, and '
              f"{FILES_DIR.as_posix()}/ is made for the sessions' own files.\n")
        print(text, end='')
        if plan is not None:
            print('\n' + '\n'.join(describe_state_dir(plan, dry_run=True)))
        note = keep_conversations(root, dry_run=True)
        if note:
            print(f'\n{note}')
        print(f'\n{style_line}')
        return 0
    try:  # the agreement last: a setup stopped part way leaves none, so running setup again finishes it
        if plan is not None and plan.action != 'already':
            make_state_dir(plan)  # the link before anything is written into the state (spec)
        if not resume_staged:
            (top / FILES_DIR).mkdir(parents=True, exist_ok=not staged)
        if staged and not resume_staged:
            prior = _empty_staged_state(top)
        if staged and (prior is None or _empty_staged_state(top) != prior or os.path.lexists(target)):
            raise Refusal('Setup changed. Inspect the project before continuing.')
        added = exclude_from_git(top) if plan is None else exclude_from_git(top, state_dir_excludes(plan))
        if staged and (_empty_staged_state(top) != prior or os.path.lexists(target)):
            raise Refusal('Setup changed. Inspect the project before continuing.')
        write_atomic(target, text)
    except OSError as error:
        if staged:
            raise WriteFailed('Staged setup interrupted. Inspect the folder. If the agreement is absent and '
                              'the new state directory is empty, retry the same setup with --resume-staged.') from error
        raise WriteFailed(f'Could not set up {top.as_posix()} ({error}). Run setup again once that is fixed: it '
                          'finishes what this one started.') from error
    print(f'Set up {top.as_posix()}:')
    print(f'  wrote {AGREEMENT.as_posix()} ({len(text.split())} words): every session started here loads it'
          + (', with the coordinator section' if section else ''))
    print(f'  made {FILES_DIR.as_posix()}/ for the sessions\' own files')
    print(f'  {style_line}')
    if plan is not None:
        print('\n'.join(f'  {line.strip()}' for line in describe_state_dir(plan, dry_run=False)))
    problem = _repository_problem(top) if added is None else None
    if problem:
        print(f'  WARNING: git could not check this folder ({problem}). If it is a repository, keep '
              f'{EXCLUDES[0]} and {EXCLUDES[1]} out of it by hand.')
    elif added is None:
        print('  not a git repository: nothing to keep out of git')
    else:
        print('  kept both out of git, in the repository\'s own exclude file (never committed)')
    note = keep_conversations(root, dry_run=False)
    if note:
        print(f'  {note}')
    print('Next: register this session as the coordinator (sessions.py register --note "<what it handles>" '
          '--coordinator).' if section else 'Next: register this session (/sessions register).')
    return 0


def _fill_project_part(target: Path, project_part_file: str, dry_run: bool) -> int | None:
    """R10: fill only an empty project part, preserving any staged plan and declines.
    None when the part holds text already: the caller's refusal stands."""
    existing = target.read_text(encoding='utf-8')
    if project_part_present(existing):
        return None
    body = project_body(existing)
    try:
        new = read_text_file(Path(project_part_file)).strip()
    except OSError as error:
        raise Refusal(f'Could not read the project part from {project_part_file} ({error}).') from error
    new = new[len(PROJECT_PART):].strip() if new.startswith(PROJECT_PART) else new
    staged = staged_roles(existing)
    if staged and not new:
        raise Refusal('The project part needs design content.')
    if STAGED_PLAN in new or (staged and DECLINED_LINE.search(new)):
        raise Refusal('Supply just the project content. Keep the role plan and declines separate.')
    if staged:
        new = STAGED_PLAN + '\n\n' + new
    kept = DECLINED_LINE.search(body)
    if kept is not None and DECLINED_LINE.search(new) is None:
        new = f'{new}\n\n{kept.group(0).strip()}'
    text = with_project_body(existing, new)
    if staged and not staged_roles(text):
        raise Refusal('Conflicting project or role plan headings. Keep the existing plan.')
    if dry_run:
        print(f'Would write the project part of {target.as_posix()}, which would then read:\n')
        print(text, end='')
        return 0
    try:
        write_atomic(target, text)
    except OSError as error:
        raise WriteFailed(f'Could not write {target.as_posix()} ({error}). Nothing changed; try again in a '
                          'moment.') from error
    print(f'Wrote the project part of {target.as_posix()} (first fill).')
    return 0


def _relocate(root: Path, caller, top: Path, state_dir: str, dry_run: bool) -> int:
    """setup --state-dir on a set-up project: the move alone."""
    plan: StateDirPlan = plan_state_dir(root, caller, top, state_dir)
    added = None
    if plan.action != 'already' and not dry_run:
        make_state_dir(plan)
        added = exclude_from_git(top, state_dir_excludes(plan))
    print('\n'.join(describe_state_dir(plan, dry_run, added)))
    return 0


def _rewrite_agreement(root: Path, target: Path, script: str, refresh: bool, dry_run: bool,
                       coordinator: str | None, style: str | None = None) -> int:
    """setup --refresh, --coordinator and --no-coordinator, under the agreement's lock: the standard part from the
    installed templates, the coordinator section as asked, the style line as asked (`style`) else as it stands, the
    spaces and project parts kept verbatim, the sections in render_agreement's order."""
    existing = target.read_text(encoding='utf-8')
    owner = _agreement_user(existing)
    if owner is None:
        print(f'{target.as_posix()} has no "/sessions agreement for" line, so whose it is is unknown: '
              'change it by hand, with the user\'s OK.')
        return 2
    current = agreement_style(existing)
    wanted = current if style is None else style
    unknown = style_problem(existing)  # agreement_style read it as per project: a rewrite drops the line
    if coordinator == 'remove' and not _coordinator_part(existing) and wanted == current:
        print(f'{target.as_posix()} has no coordinator section: nothing to remove.')
        return 0
    keep = coordinator == 'add' or (coordinator is None and bool(_coordinator_part(existing)))
    section = render_coordinator_part(owner, script) if keep else ''
    text = render_agreement(_template(), owner, script, _project_part(existing), section,
                            _spaces_part(existing), style=wanted)
    reordered = '' if _in_order(existing) else 'Sections put back in order.\n'
    if wanted != current:
        reordered += f'Style: {wanted} ({"line added" if wanted == WORKSPACE else "line removed"}).\n'
    elif unknown:
        reordered += f'{unknown}: that line goes (no line = {PER_PROJECT}).\n'
    what, done = {None: ('rewrite the standard part of', 'Refreshed the standard part of'),
                  'add': ('add the coordinator section to', 'Added the coordinator section to'),
                  'replace': ('replace the coordinator section of', 'Replaced the coordinator section of'),
                  'remove': ('remove the coordinator section from', 'Removed the coordinator section from')}[
        'replace' if coordinator == 'add' and _coordinator_part(existing) else coordinator]
    if dry_run:
        print(f'Would {what} {target.as_posix()}, which would then read:\n')
        print(text, end='')
        print(reordered, end='')
        note = keep_conversations(root, dry_run=True) if refresh else None
        if note:
            print(f'\n{note}')
        return 0
    try:
        write_atomic(target, text)
    except OSError as error:
        raise WriteFailed(f'Could not write {target.as_posix()} ({error}). Nothing changed; try again in a '
                          'moment.') from error
    print(f'{done} {target.as_posix()}; "{PROJECT_PART}" kept.')
    print(reordered, end='')
    note = keep_conversations(root, dry_run=False) if refresh else None
    if note:
        print(note)
    return 0
