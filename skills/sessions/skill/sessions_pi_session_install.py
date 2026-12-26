"""`sessions.py pi install-session [--plan] [--uninstall]` (Pi sessions spec D5 install; plan R2, R6; rulings T9-a,
T9-b): Sinter's Pi session extension into <Pi agent dir>/extensions/sinter-session/: index.ts, pi_session_hook.py,
outside_hook_core.py, outside_hook_paths.py, outside_hook_cost.py, outside_hook_plan.py, outside_hook_process.py, all
in one folder (the hook finds the five outside_hook files beside itself), the guard mod's command check copies in
guard/, joins.ts, config.ts, board.ts, woken.ts, filetools.ts (index.ts imports them), and a generated session-command.json {python,
prefix, sessions}. No package.json: Pi then loads index.ts as it is. Pi absent (no agent folder) -> skipped, one line.
sinterlib/pi_session.py calls the same functions for sinter.py install and uninstall (python and prefix: the machine
list's interpreter and the Claude tree's sessions.py); the verb takes the Python that runs it and pi-command.json
beside sessions.py. Refused for Pi callers (sessions_pi_caller.pi_allowed).

Stdlib plus outside_hook_core only, never a sessions module: sinterlib loads this file from its checkout."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path

import outside_hook_core as core

EXTENSION = 'sinter-session'
COMMAND_FILE = 'session-command.json'  # pi/sinter-session/config.ts CONFIG; pi_session_hook.PREFIX_FILES[0]
PREFIX_COPY = 'pi-command.json'  # beside sessions.py: sinter.py install writes it (plan R6); sessions_outside reads it
GUARD_FOLDER = 'guard'  # index.ts GUARD: the copies pi_guard_copies.copy_list() names (a sessions test checks they agree)
GUARD = ('ansic.ts', 'brackets.ts', 'broadpytest.ts', 'claudefiles.ts', 'command.ts', 'crash.ts', 'drivesearch.ts',
         'folders.ts', 'heredocs.ts', 'names.ts', 'refs.ts', 'rules.ts', 'shell.ts', 'toolfiles.ts',
         'typed.ts')
JOINS = 'joins.ts'  # index.ts imports it with the guard copies: what joins a shell line's commands
# index.ts imports each: config, board events, woken check, file tools' paths
EXTENSION_PARTS = ('config.ts', 'board.ts', 'woken.ts', 'filetools.ts')
SOURCES = {'outside_hook_core.py': 'outside_hook_core.py', 'outside_hook_paths.py': 'outside_hook_paths.py',
           'outside_hook_cost.py': 'outside_hook_cost.py', 'outside_hook_plan.py': 'outside_hook_plan.py',
           'outside_hook_process.py': 'outside_hook_process.py', 'outside_hook_privacy.py': 'outside_hook_privacy.py',
           'pi_session_snapshot.py': 'pi/pi_session_snapshot.py', 'pi_budget_start.py': 'pi/pi_budget_start.py',
           'pi_session_hook.py': 'pi/pi_session_hook.py', 'index.ts': 'pi/sinter-session/index.ts',
           JOINS: f'pi/sinter-session/{JOINS}',
           **{name: f'pi/sinter-session/{name}' for name in EXTENSION_PARTS},
           **{f'{GUARD_FOLDER}/{name}': f'pi/sinter-session/{GUARD_FOLDER}/{name}' for name in GUARD}}  # below the skill
# write order: what index.ts runs before index.ts itself (Pi loads it: it goes live last); uninstall takes it first
INSTALLED = ('outside_hook_core.py', 'outside_hook_paths.py', 'outside_hook_cost.py', 'outside_hook_plan.py',
             'outside_hook_process.py', 'outside_hook_privacy.py', 'pi_session_snapshot.py', 'pi_budget_start.py',
             'pi_session_hook.py',
             *(f'{GUARD_FOLDER}/{name}' for name in GUARD), JOINS, *EXTENSION_PARTS, COMMAND_FILE, 'index.ts')
# guard copies the guard cut retired: an older install's, removed by install and uninstall (index.ts imports none)
RETIRED = tuple(f'{GUARD_FOLDER}/{name}' for name in ('dbwrite.ts', 'envforge.ts', 'requests.ts', 'sessionsmode.ts'))
STORE_ALIAS_PARTS = ('appdata', 'local', 'microsoft', 'windowsapps')  # sinterlib/antigravity.STORE_STUB_PARTS
TEMP_SUFFIX = '.tmp'
# ruling T9-d: the prefix is pasted unquoted into shell lines; each path keeps to characters a shell takes as they are
PATH_CHARACTER = re.compile(r'[\w.:/~-]')  # = sinterlib/antigravity.PATH_CHARACTER (a root test checks they agree)

PI_ABSENT = 'Pi session extension: skipped, Pi is not set up here (no agent folder {agent}).'
CURRENT = 'Pi session extension ({folder}): current.'
WOULD_WRITE = 'Pi session extension ({folder}): would write {names}.'
WROTE = 'Pi session extension ({folder}): wrote {names}.'
WOULD_REMOVE = 'Pi session extension ({folder}): would remove {names}.'
REMOVED = 'Pi session extension ({folder}): removed {names}.'
NOT_REMOVED = 'Pi session extension ({folder}): could not remove {names} (in use?): delete by hand.'
INDEX_STAYS = ('Pi session extension ({folder}): could not remove index.ts ({error}): removed nothing, so Pi keeps a '
               'whole extension. A running Pi may hold it: close every running Pi, then run this again.')
PYTHON_RELATIVE = ('Pi session extension not installed: the Python path "{python}" is not absolute, and the extension '
                   "would run whatever that name finds from the session's folder. Give the full path of a real "
                   'interpreter.')
PYTHON_STORE = ('Pi session extension not installed: "{python}" is the Microsoft Store alias (WindowsApps). Give the '
                'full path of a real interpreter, or install Python from python.org.')
SESSIONS_RELATIVE = ('Pi session extension not installed: the sessions.py path "{sessions}" is not absolute, and the '
                     "extension would run whatever that name finds from the session's folder. Give the full path of "
                     'sessions.py.')
SOURCE_MISSING = 'Pi session extension not installed: this Sinter has no {path}.'
PREFIX_UNSAFE = ('Pi session extension not installed: the command prefix {prefix} holds {character}: Pi sessions '
                 'paste it unquoted into shell lines, so each of its two paths may hold only letters, digits, _ . / : - '
                 'and ~ past its first character. Use an interpreter and a Claude config path made of those (an 8.3 '
                 'short name avoids a space).')
WRITE_FAILED = 'Pi session extension: could not write {path} ({error}). Files written before it: {names}.'
PI_RECORD = 'sinter/installed.json'  # under the agent folder: Pi's own install (= sinterlib/pi_harness.RECORD_ID)
PI_OWNS = ("Pi session extension: Pi's own Sinter install ({record}) keeps it, so this command leaves it alone: run "
           '`python sinter.py {verb} --harness pi` in the Sinter checkout instead. Nothing was written.')


class InstallRefused(Exception):
    """The extension cannot be installed as asked; the message says why and what to do."""


class WriteFailed(InstallRefused):
    """A write of the extension failed partway (WRITE_FAILED): sinter.py install's Check fails on it (T9-M2)."""


class RemoveFailed(InstallRefused):
    """index.ts could not be removed: nothing else was (INDEX_STAYS, N-M1); the caller fails, as for WriteFailed."""


def extension_dir(agent: Path) -> Path:
    return agent / 'extensions' / EXTENSION


def checked_python(python: str) -> str:
    """`python` when absolute and not the Store alias (index.ts runs it with spawnSync: a bare name would resolve
    against PATH or the session's folder, which the model writes); else InstallRefused."""
    if not python or not os.path.isabs(python):
        raise InstallRefused(PYTHON_RELATIVE.format(python=python))
    parts = [part.casefold().strip('/\\') for part in Path(python).parts]
    if any(tuple(parts[at:at + len(STORE_ALIAS_PARTS)]) == STORE_ALIAS_PARTS for at in range(len(parts))):
        raise InstallRefused(PYTHON_STORE.format(python=python))
    return python


def command_json(python: str, prefix: str, sessions: str) -> bytes:
    """session-command.json: the keys index.ts reads, {python, prefix, sessions}, and a newline; `sessions` = the
    absolute sessions.py index.ts spawns (a relative one would resolve against the session's folder)."""
    if not sessions or not os.path.isabs(sessions):
        raise InstallRefused(SESSIONS_RELATIVE.format(sessions=sessions))
    return (json.dumps({'python': checked_python(python), 'prefix': prefix, 'sessions': sessions}) + '\n').encode(
        'utf-8')


def verb_prefix(skill: Path, python: str) -> str:
    """The verb's prefix: pi-command.json's beside sessions.py (sinter.py install wrote it), else this Python and
    this sessions.py (checked_prefix)."""
    try:
        data = json.loads((skill / PREFIX_COPY).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    prefix = data.get('prefix') if isinstance(data, dict) else None
    if isinstance(prefix, str) and prefix.strip() and prefix.isprintable():
        return prefix.strip()
    return checked_prefix(Path(python).as_posix(), (skill / 'sessions.py').as_posix())


def unsafe_character(path: str) -> str | None:
    """The first character of `path` a shell line breaks on with the path pasted unquoted; a leading `~` too (a
    native program never sees it expanded). None when clean. Same rule as sinterlib/antigravity.unsafe_character."""
    if path.startswith('~'):
        return '~'
    return next((character for character in path if not PATH_CHARACTER.fullmatch(character)), None)


def checked_prefix(python: str, script: str) -> str:
    """`python script`, both paths clean (unsafe_character), else InstallRefused: never quoted (ruling T9-d)."""
    prefix = f'{python} {script}'
    for path in (python, script):
        character = unsafe_character(path)
        if character is not None:
            shown = 'a space' if character == ' ' else f'`{character}`' if character.isprintable() else repr(character)
            raise InstallRefused(PREFIX_UNSAFE.format(prefix=prefix, character=shown))
    return prefix


def wanted(skill: Path, python: str, prefix: str, sessions: str) -> dict[str, bytes]:
    """Installed name -> bytes, in INSTALLED order: the copies from `skill` (the sessions skill folder, repo or
    Claude install: the same layout) and session-command.json. InstallRefused: a bad python or a missing source."""
    command = command_json(python, prefix, sessions)
    files = {}
    for name in INSTALLED:
        if name == COMMAND_FILE:
            files[name] = command
            continue
        try:
            files[name] = (skill / SOURCES[name]).read_bytes()
        except OSError:
            raise InstallRefused(SOURCE_MISSING.format(path=(skill / SOURCES[name]).as_posix())) from None
    return files


def pi_record(agent: Path) -> Path | None:
    """Pi's own install record in `agent` when there (a broken link counts): that install owns the extension."""
    path = agent / PI_RECORD
    return path if path.exists() or path.is_symlink() else None


def absent_line(agent: Path) -> str | None:
    """PI_ABSENT when Pi's agent folder is not there; else None."""
    return None if agent.is_dir() else PI_ABSENT.format(agent=agent.as_posix())


def install(agent: Path, skill: Path, python: str, prefix: str, *, apply: bool, sessions: str) -> list[str]:
    """The extension's plan (apply False: writes nothing) or install; one line. Only files that differ are written, each
    whole (temp file, then replace); then RETIRED copies there are removed (one that stays: a NOT_REMOVED line).
    InstallRefused: a bad python, a missing source; WriteFailed: a failed write."""
    absent = absent_line(agent)
    if absent is not None:
        return [absent]
    files = wanted(skill, python, prefix, sessions)
    folder = extension_dir(agent)
    due = [name for name, data in files.items() if _read(folder / name) != data]
    retired = [name for name in RETIRED if (folder / name).is_file()]
    if not due and not retired:
        return [CURRENT.format(folder=folder.as_posix())]
    if not apply:
        return ([WOULD_WRITE.format(folder=folder.as_posix(), names=', '.join(due))] if due else []) + (
            [WOULD_REMOVE.format(folder=folder.as_posix(), names=', '.join(retired))] if retired else [])
    written: list[str] = []
    for name in due:
        try:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            _write(folder / name, files[name])
        except OSError as error:
            raise WriteFailed(WRITE_FAILED.format(path=(folder / name).as_posix(), error=error.strerror or error,
                                                     names=', '.join(written) or 'none')) from None
        written.append(name)
    left = [name for name in retired if not _removed(folder / name)]
    gone = [name for name in retired if name not in left]
    return ([WROTE.format(folder=folder.as_posix(), names=', '.join(written))] if written else []) + (
        [REMOVED.format(folder=folder.as_posix(), names=', '.join(gone))] if gone else []) + (
        [NOT_REMOVED.format(folder=folder.as_posix(), names=', '.join(left))] if left else [])


def uninstall(agent: Path, *, apply: bool) -> list[str]:
    """The extension's files out (index.ts first, so Pi stops loading it before its hook goes), then guard/ and its
    folder when empty; another file there keeps the folder. Nothing installed -> no line. index.ts stays ->
    RemoveFailed, nothing else removed: a config or hook gone under a loaded index.ts blocks every Pi write (N-M1); a
    later file that stays -> a NOT_REMOVED line, never a raise (A-M7, T9-M1)."""
    folder = extension_dir(agent)
    present = [name for name in (*reversed(INSTALLED), *RETIRED) if (folder / name).is_file()]
    if not present:
        return []
    if not apply:
        return [WOULD_REMOVE.format(folder=folder.as_posix(), names=', '.join(present))]
    left = []
    for name in present:
        try:
            _remove(folder / name)
        except OSError as error:  # A-M7, T9-M1: a later file -> a line; index.ts -> stop, all kept (N-M1)
            if name == 'index.ts':
                why = error.strerror or error
                raise RemoveFailed(INDEX_STAYS.format(folder=folder.as_posix(), error=why)) from None
            left.append(name)
    for emptied in (folder / GUARD_FOLDER, folder):
        try:
            emptied.rmdir()
        except OSError:
            pass
    removed = [name for name in present if name not in left]
    return ([REMOVED.format(folder=folder.as_posix(), names=', '.join(removed))] if removed else []) + (
        [NOT_REMOVED.format(folder=folder.as_posix(), names=', '.join(left))] if left else [])


def run_verb(env: Mapping[str, str], skill: Path, python: str, *, plan: bool, remove: bool) -> list[str]:
    """`pi install-session`: Pi's agent folder from env (core.pi_agent_dir); ValueError for an unusable
    PI_CODING_AGENT_DIR, InstallRefused as install, and PI_OWNS (plan or not) while Pi's own install records it."""
    agent = core.pi_agent_dir(env)
    record = pi_record(agent)
    if record is not None:
        raise InstallRefused(PI_OWNS.format(record=record.as_posix(), verb='uninstall' if remove else 'install'))
    if remove:
        return uninstall(agent, apply=not plan)
    return install(agent, skill, python, verb_prefix(skill, python), apply=not plan,
                   sessions=(skill / 'sessions.py').as_posix())


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _remove(path: Path) -> None:
    path.unlink(missing_ok=True)


def _removed(path: Path) -> bool:
    """path removed (or already gone); False when it stays."""
    try:
        _remove(path)
    except OSError:
        return False
    return True


def _write(path: Path, data: bytes) -> None:
    temp = path.with_name(path.name + TEMP_SUFFIX)
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink(missing_ok=True)
