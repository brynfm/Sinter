"""rename-project (j187): after the user renames a project folder, Sinter's stores keyed by its path follow it: the
testing record, Claude Code's history folder (--history), tokens.db's transcript paths, git's linked worktrees. The
coordinator mod's store and docs/backup.md: printed, never changed. Dry run by default; each step idempotent."""
from __future__ import annotations

import importlib.util
import io
import os
import sqlite3
import sys
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

import git_start
import snapshot_folders
import sessions_store as store
import sessions_tokens
from sessions_base import (
    DATABASE, RecordsUnavailable, Refusal, State, config_root, load_records, record_state, this_machine_stamp)
from sessions_tokens_jobs import project_key_of

ORDER = ('Order: 1 rename the folder (yours, done)  2 this command  3 restart every Claude session in the project.')
DOUBLE = ('A tokens scan after the history folder moved and before this command reads its transcripts again under '
          'the new name: this command keeps those rows and drops the old copies.')


class Step(NamedTuple):
    line: str
    ok: bool
    acted: bool = False  # history: moved or would; tokens: rewrote or would


def testing_module(env: Mapping[str, str]) -> ModuleType:
    """testing.py, for its record key and folder (no copy of its rules): installed beside this skill, the Sinter repo's,
    else the config folder's."""
    here = Path(os.path.abspath(__file__)).parent  # `..` folded: a parent is lexical; never resolved (linked skills)
    for path in (here.parent / 'testing' / 'testing.py', here.parent.parent / 'testing' / 'skill' / 'testing.py',
                 config_root(env) / 'skills' / 'testing' / 'testing.py'):
        if path.is_file():
            spec = importlib.util.spec_from_file_location('sinter_testing_for_rename', path)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module  # its dataclasses look their module up
            spec.loader.exec_module(module)
            return module
    raise Refusal('testing.py not found beside the sessions skill: install Sinter, then run this again.')


def _same(first: str, second: str) -> bool:
    return os.path.normcase(first) == os.path.normcase(second)


def _under(path: str, folder: Path) -> bool:
    path, top = os.path.normcase(os.path.normpath(path)), os.path.normcase(str(folder))
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def _moved_name(name: str, new_slug: str) -> str:
    """The new history folder name, the old one's drive-letter case kept (VS Code writes c--, the CLI C--)."""
    return name[0] + new_slug[1:] if name[:1].lower() == new_slug[:1].lower() else new_slug


def _find(projects: Path, slug: str) -> Path | None:
    if not projects.is_dir():
        return None
    return next((entry for entry in projects.iterdir() if entry.is_dir() and _same(entry.name, slug)), None)


def _move_line(source: Path, target: Path) -> str:
    return (f'Move-Item -LiteralPath "{source}" "{target}"' if sys.platform == 'win32'
            else f'mv "{source}" "{target}"')


def _testing_step(env: Mapping[str, str], old: Path, new: Path, apply: bool) -> Step:
    testing = testing_module(env)
    source = testing.record_base(env) / testing.record_key(old)
    target = testing.record_dir(new, env)
    if not source.is_dir():
        return Step(f'Testing record: none kept for the old folder ({source}): nothing to move.', True)
    if target.is_dir() and any(target.iterdir()):
        return Step(f'Testing record: refused: {target} already holds runs (a test run since the rename). Merge or '
                    f'delete one of the two by hand, then run this again.', False)
    if not apply:
        return Step(f'Testing record: would move {source} to {target}.', True)
    if target.is_dir():
        target.rmdir()
    os.replace(source, target)
    return Step(f'Testing record: moved {source} to {target}.', True)


def _live_in(root: Path, env: Mapping[str, str], old: Path) -> int | None:
    """A running session's pid whose record names the old folder; None when none does."""
    try:
        records, _ = load_records(root, this_machine_stamp(root, env)[0])
    except RecordsUnavailable:
        if (root / 'sessions').is_dir():
            return 0  # records there, none readable: cannot tell
        return None
    return next((r.pid for r in records if r.cwd and _under(r.cwd, old) and record_state(r) != State.GONE), None)


def _history_step(root: Path, env: Mapping[str, str], old: Path, new: Path, apply: bool,
                  history: bool) -> Step:
    """Moved, or merged into a new folder a session there already made (transcripts are uuid-named): refused on a
    name both hold."""
    projects = root / 'projects'
    source = _find(projects, project_key_of(old))
    if source is None:
        return Step(f'History: none under {projects / project_key_of(old)}: nothing to move.', True)
    existing = _find(projects, project_key_of(new))
    target = existing or projects / _moved_name(source.name, project_key_of(new))
    by_hand = (f'with every Claude session closed: move the contents of {source} into {target}, delete {source}, then '
               f'run this again' if existing else
               f'with every Claude session closed: {_move_line(source, target)}, then run this again')
    if not history:
        return Step(f'History: not moved (--history moves it). By hand, {by_hand}.', True)
    if existing is not None:
        held = {entry.name.casefold() for entry in existing.iterdir()}
        clash = sorted(entry.name for entry in source.iterdir() if entry.name.casefold() in held)
        if clash:
            return Step(f'History: refused: {target} already holds {", ".join(clash[:5])}. By hand, {by_hand}.', False)
    pid = _live_in(root, env, old)
    if pid is not None:
        who = f'pid {pid}' if pid else 'unreadable records'
        return Step(f'History: refused: a running Claude session works in the old folder ({who}). By hand, {by_hand}.',
                    False)
    verb = 'merge' if existing else 'move'
    if not apply:
        return Step(f'History: would {verb} {source} {"into" if existing else "to"} {target}.', True, True)
    try:
        if existing is None:
            os.replace(source, target)
        else:
            for entry in sorted(source.iterdir()):
                os.replace(entry, target / entry.name)
            source.rmdir()
    except OSError as error:
        return Step(f'History: refused: {error}. By hand, {by_hand}.', False)
    return Step(f'History: {verb}d {source} {"into" if existing else "to"} {target}.', True, True)


def _old_paths(connection: sqlite3.Connection, slug: str) -> tuple[dict[str, set[str]], set[str]]:
    """Every stored path by table, filtered to those under the old slug; and every stored path (collision check)."""
    found: dict[str, set[str]] = {}
    every: set[str] = set()
    for table in ('transcripts', *sessions_tokens._PATH_TABLES):
        stored = {row[0] for row in connection.execute(f'SELECT DISTINCT path FROM {table}')}
        every |= stored
        found[table] = {path for path in stored if _same(path.split('/', 1)[0], slug)}
    return found, every


def _rewrite(connection: sqlite3.Connection, moves: dict[str, str], dropped: set[str], segment: str) -> None:
    connection.execute('BEGIN IMMEDIATE')
    try:
        for table in ('transcripts', *sessions_tokens._PATH_TABLES):
            keyed = 'project_key' in [row[1] for row in connection.execute(f'PRAGMA table_info({table})')]
            for path, moved in moves.items():
                if path in dropped:
                    connection.execute(f'DELETE FROM {table} WHERE path = ?', (path,))
                elif keyed:
                    connection.execute(f'UPDATE {table} SET path = ?, project_key = ? WHERE path = ?',
                                       (moved, segment, path))
                else:
                    connection.execute(f'UPDATE {table} SET path = ? WHERE path = ?', (moved, path))
        for path, moved in moves.items():
            connection.execute('UPDATE agent_links SET parent_path = ? WHERE parent_path = ?', (moved, path))
        connection.execute('COMMIT')
    except BaseException:
        connection.execute('ROLLBACK')
        raise


class _Plan(NamedTuple):
    moves: dict[str, str]  # old path -> new path
    dropped: set[str]  # old paths deleted: the new path already kept, or another spelling of the same file moves
    segment: str
    counts: str
    again: str


def _plan(connection: sqlite3.Connection, projects: Path, old_slug: str, new: Path) -> _Plan | None:
    found, every = _old_paths(connection, old_slug)
    parents = {row[0] for row in connection.execute('SELECT DISTINCT parent_path FROM agent_links')
               if _same(row[0].split('/', 1)[0], old_slug)}
    olds = set().union(*found.values()) | parents
    if not olds:
        return None
    there = _find(projects, project_key_of(new))
    segment = there.name if there is not None else _moved_name(next(iter(olds)).split('/', 1)[0], project_key_of(new))
    moves = {path: segment + '/' + path.split('/', 1)[1] for path in olds}
    dropped = {path for path, moved in moves.items() if moved in every}
    # one file under two spellings of the old segment (a case-only folder change): keep the one whose spelling the
    # new segment carries, drop the rest: both already count the same file
    by_target: dict[str, list[str]] = {}
    for path in sorted(set(moves) - dropped):
        by_target.setdefault(moves[path], []).append(path)
    spellings = 0
    for paths in by_target.values():
        if len(paths) > 1:
            keep = next((p for p in paths if _moved_name(p.split('/', 1)[0], project_key_of(new)) == segment), paths[0])
            extra = [p for p in paths if p != keep]
            dropped.update(extra)
            spellings += len(extra)
    counts = f'{len(olds)} transcripts from {old_slug}/ to {segment}/'
    again = f'; {len(dropped)} read again under the new name since: the old rows dropped' if dropped else ''
    if spellings:
        again += f' ({spellings} the same file under another spelling of the old name)'
    return _Plan(moves, dropped, segment, counts, again)


def _tokens_step(root: Path, old: Path, new: Path, apply: bool, now: datetime, history_moves: bool) -> Step:
    """Rewritten only once the history folder left the old name: else the next scan reads it again at the old paths
    (rows kept, new keys) and counts it twice. --apply reads its plan under the scan lock: a scan just before it
    may have read the moved transcripts already."""
    projects, old_slug = root / 'projects', project_key_of(old)
    still = _find(projects, old_slug)
    if still is not None and (apply or not history_moves):
        return Step(f'Tokens: not rewritten: the transcripts are still in {still}, where the next scan reads them; '
                    'the store follows the history folder.', True)
    if not apply:
        reader = sessions_tokens.read_store(root)
        if reader is None:
            return Step('Tokens: no store yet: nothing to rewrite.', True)
        try:
            plan = _plan(reader, projects, old_slug, new)
        finally:
            reader.close()
        if plan is None:
            return Step(f'Tokens: no rows under {old_slug}/: nothing to rewrite.', True)
        return Step(f'Tokens: would rewrite {plan.counts}, after a copy of tokens.db{plan.again}.', True, True)
    path = sessions_tokens.db_path(root)
    if not path.is_file():
        return Step('Tokens: no store yet: nothing to rewrite.', True)
    holder = sessions_tokens._take_lock(root)
    if holder is not None:
        return Step(f'Tokens: refused: a tokens scan is running (pid {holder or "unknown"}): run this again when it '
                    'ends.', False)
    try:
        connection = sessions_tokens.open_store(root)
        try:
            plan = _plan(connection, projects, old_slug, new)
            if plan is None:
                return Step(f'Tokens: no rows under {old_slug}/: nothing to rewrite.', True)
            backup = path.with_name(f'tokens.db.bak-{now.strftime("%Y%m%d-%H%M%S")}')
            copy = sqlite3.connect(backup)
            try:
                connection.backup(copy)
            finally:
                copy.close()
            _rewrite(connection, plan.moves, plan.dropped, plan.segment)
        finally:
            connection.close()
    finally:
        sessions_tokens._release_lock(root)
    return Step(f'Tokens: rewrote {plan.counts} (copy first: {backup}){plan.again}.', True, True)


def _folder_key(text: str) -> str:
    """A folder path as a comparison key: both slashes one, no trailing one, case-folded (Windows)."""
    return text.replace('\\', '/').rstrip('/').casefold()


def _cwd_step(new: Path, old: Path, apply: bool) -> Step:
    """sessions.cwd rows equal to the old folder take the new one, in the project's own database (it moved with the
    folder), each row's slash style kept. Sessions started below the folder keep their row: a restart registers them."""
    path = new / DATABASE
    if not path.is_file():
        return Step('Session rows: no sessions database yet: nothing to rewrite.', True)
    conn = store.connect(path, read_only=not apply)
    try:
        if store.version(conn) == 0:
            return Step('Session rows: no sessions database yet: nothing to rewrite.', True)
        if not apply:
            rows = conn.execute('SELECT id, cwd FROM sessions').fetchall()
        else:
            store.begin_write(conn)
            rows = conn.execute('SELECT id, cwd FROM sessions').fetchall()
        moved = [(row[0], row[1]) for row in rows if _folder_key(row[1] or '') == _folder_key(str(old))]
        if not moved:
            if apply:
                store.rollback(conn)
            return Step(f'Session rows: none with cwd {old}: nothing to rewrite.', True)
        if not apply:
            return Step(f'Session rows: would move cwd of {len(moved)} row(s) to {new}.', True, True)
        for key, cwd in moved:
            conn.execute('UPDATE sessions SET cwd = ? WHERE id = ?',
                         (str(new).replace('/', '\\') if '\\' in cwd else new.as_posix(), key))
        store.commit(conn)
    except BaseException:
        if apply:
            store.rollback(conn)
        raise
    finally:
        conn.close()
    return Step(f'Session rows: moved cwd of {len(moved)} row(s) to {new}.', True, True)


def _worktrees_step(old: Path, new: Path, apply: bool) -> Step:
    admin = new / '.git' / 'worktrees'
    if not admin.is_dir() or not any(admin.iterdir()):
        return Step('Worktrees: none linked: nothing to repair.', True)
    moved: list[str] = []
    for entry in sorted(admin.iterdir()):
        try:
            tree = Path(os.path.normpath((entry / 'gitdir').read_text(encoding='utf-8').strip())).parent
        except OSError:
            continue
        if _under(str(tree), old):
            target = new / os.path.relpath(tree, old)
            if target.is_dir():
                moved.append(str(target))
    shown = f'git -C "{new}" worktree repair' + ''.join(f' "{path}"' for path in moved)
    if not apply:
        return Step(f'Worktrees: would run {shown}', True)
    # own: the project's main tree, named by the user
    ran = git_start.git(new, 'worktree', 'repair', *moved, seconds=120, own=True)
    said = ''.join(io.TextIOWrapper(io.BytesIO(part)).read() for part in (ran.stdout, ran.stderr)).strip().replace('\n', '; ')[:300]
    return Step(f'Worktrees: ran {shown}: exit {ran.returncode}{": " + said if said else ""}', ran.returncode == 0)


def _snapshot_step(env: Mapping[str, str], old: Path, new: Path, apply: bool) -> Step:
    if not snapshot_folders.renamed(env, old, new, apply):
        return Step('Snapshot: no folder outside the project: nothing to do.', True)
    return Step('Snapshot: the folder you chose outside the project ' + ('stays chosen.' if apply else 'would stay chosen.'),
                True)


def _left_lines(old: Path, new: Path) -> list[str]:
    key = old.as_posix()
    root_key = key[0].upper() + key[1:] if key[1:2] == ':' else key  # the mod's byProject: drive letter upper-cased
    lines = [f'Coordinator mod (its own store, not changed): backup:{key} (the next backup runs at once), '
             f'heldDones:{key} (Dones held there are never delivered), memory:{root_key} and notices:{root_key} '
             '(start fresh: a notice already shown may show once more).']
    try:
        text = (new / 'docs' / 'backup.md').read_text(encoding='utf-8')
    except OSError:
        return lines
    names = (key.casefold(), str(old).casefold())  # path forms only: a bare folder name hits unrelated lines
    named = [f'  line {number}: {line.strip()}' for number, line in enumerate(text.splitlines(), 1)
             if any(name in line.casefold() for name in names)]
    return lines + (['docs/backup.md names the old folder (not changed):', *named] if named else [])


def run_rename_project(root: Path, env: Mapping[str, str], now: datetime, old_text: str, new_text: str, apply: bool,
                       history: bool) -> int:
    old, new = Path(os.path.normpath(old_text)), Path(os.path.normpath(new_text))
    if not old.is_absolute() or not new.is_absolute():
        raise Refusal('--from and --to take absolute folder paths.')
    if _same(str(old), str(new)):
        raise Refusal('--from and --to name the same folder.')
    if not new.is_dir():
        raise Refusal(f'{new} does not exist: rename the folder first, then run this.')
    if old.exists():
        raise Refusal(f'{old} still exists: rename the folder first (close its sessions), then run this.')
    print(f'rename-project: {old} -> {new}.' + ('' if apply else ' Dry run: nothing changed; --apply does it.'))
    print(ORDER)
    def done(name: str, step: Callable[[], Step]) -> Step:
        """Each step's line printed as it ends; an error is its own line, so the moves before it still show."""
        try:
            result = step()
        except Exception as error:  # noqa: BLE001 - any failure: reported, the next steps still run
            result = Step(f'{name}: failed: {error}', False)
        print(result.line, flush=True)
        return result

    testing = done('Testing record', lambda: _testing_step(env, old, new, apply))
    moved = done('History', lambda: _history_step(root, env, old, new, apply, history))
    tokens = done('Tokens', lambda: _tokens_step(root, old, new, apply, now, moved.acted))
    rows = done('Session rows', lambda: _cwd_step(new, old, apply))
    worktrees = done('Worktrees', lambda: _worktrees_step(old, new, apply))
    snapshot = done('Snapshot', lambda: _snapshot_step(env, old, new, apply))
    for line in _left_lines(old, new):
        print(line)
    if tokens.acted:
        print(DOUBLE)
    return 0 if all(step.ok for step in (testing, moved, tokens, rows, worktrees, snapshot)) else 2
