"""rename-project (j187): after the user renames a project folder, CIDE's stores keyed by its path follow it: the
testing record, Claude Code's history folder (--history), tokens.db's transcript paths, git's linked worktrees. The
coordinator mod's store and docs/backup.md: printed, never changed. Dry run by default; each step idempotent."""
from __future__ import annotations

import importlib.util
import os
import sqlite3
import subprocess
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from types import ModuleType

import sessions_tokens
from sessions_base import RecordsUnavailable, Refusal, State, load_records, record_state, this_machine_stamp
from sessions_tokens_jobs import project_key_of

ORDER = ('Order: 1 rename the folder (yours, done)  2 this command  3 restart every Claude session in the project.')
DOUBLE = ('A tokens scan after the history folder moved and before this command reads its transcripts again under '
          'the new name: this command keeps those rows and drops the old copies.')


def testing_module(env: Mapping[str, str]) -> ModuleType:
    """testing.py, for its record key and folder (no copy of its rules): installed beside this skill, the CIDE repo's,
    else the config folder's."""
    here = Path(os.path.abspath(__file__)).parent  # `..` folded: a parent is lexical; never resolved (linked skills)
    config = Path(env.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    for path in (here.parent / 'testing' / 'testing.py', here.parent.parent / 'testing' / 'skill' / 'testing.py',
                 config / 'skills' / 'testing' / 'testing.py'):
        if path.is_file():
            spec = importlib.util.spec_from_file_location('cide_testing_for_rename', path)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module  # its dataclasses look their module up
            spec.loader.exec_module(module)
            return module
    raise Refusal('testing.py not found beside the sessions skill: install CIDE, then run this again.')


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


def _testing_step(env: Mapping[str, str], old: Path, new: Path, apply: bool) -> tuple[str, bool]:
    testing = testing_module(env)
    source = testing.record_base(env) / testing.record_key(old)
    target = testing.record_dir(new, env)
    if not source.is_dir():
        return f'Testing record: none kept for the old folder ({source}): nothing to move.', True
    if target.is_dir() and any(target.iterdir()):
        return (f'Testing record: refused: {target} already holds runs (a test run since the rename). Merge or delete '
                f'one of the two by hand, then run this again.'), False
    if not apply:
        return f'Testing record: would move {source} to {target}.', True
    if target.is_dir():
        target.rmdir()
    os.replace(source, target)
    return f'Testing record: moved {source} to {target}.', True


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
                  history: bool) -> tuple[str, bool]:
    projects = root / 'projects'
    source = _find(projects, project_key_of(old))
    if source is None:
        return f'History: none under {projects / project_key_of(old)}: nothing to move.', True
    target = projects / _moved_name(source.name, project_key_of(new))
    by_hand = f'with every Claude session closed: {_move_line(source, target)}, then run this again'
    if _find(projects, project_key_of(new)) is not None:
        return (f'History: refused: {target} exists (a session ran in the new folder). By hand, with every Claude '
                f'session closed: move the contents of {source} into it, delete {source}, then run this again.'), \
            not history  # a refusal only when asked to move
    if not history:
        return f'History: not moved (--history moves it). By hand, {by_hand}.', True
    pid = _live_in(root, env, old)
    if pid is not None:
        who = f'pid {pid}' if pid else 'unreadable records'
        return f'History: refused: a running Claude session works in the old folder ({who}). By hand, {by_hand}.', False
    if not apply:
        return f'History: would move {source} to {target}.', True
    try:
        os.replace(source, target)
    except OSError as error:
        return f'History: refused: {error}. By hand, {by_hand}.', False
    return f'History: moved {source} to {target}.', True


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


def _tokens_step(root: Path, old: Path, new: Path, apply: bool, now: datetime, history_moves: bool) -> tuple[str, bool]:
    """Rewritten only once the history folder left the old name: else the next scan reads it again at the old paths
    (rows kept, new keys) and counts it twice."""
    projects, old_slug = root / 'projects', project_key_of(old)
    still = _find(projects, old_slug)
    if still is not None and (apply or not history_moves):
        return (f'Tokens: not rewritten: the transcripts are still in {still}, where the next scan reads them; the '
                'store follows the history folder.'), True
    reader = sessions_tokens.read_store(root)
    if reader is None:
        return 'Tokens: no store yet: nothing to rewrite.', True
    try:
        found, every = _old_paths(reader, old_slug)
        parents = {row[0] for row in reader.execute('SELECT DISTINCT parent_path FROM agent_links')
                   if _same(row[0].split('/', 1)[0], old_slug)}
    finally:
        reader.close()
    olds = set().union(*found.values()) | parents
    if not olds:
        return f'Tokens: no rows under {old_slug}/: nothing to rewrite.', True
    there = _find(projects, project_key_of(new))
    segment = there.name if there is not None else _moved_name(next(iter(olds)).split('/', 1)[0], project_key_of(new))
    moves = {path: segment + '/' + path.split('/', 1)[1] for path in olds}
    dropped = {path for path, moved in moves.items() if moved in every}
    counts = f'{len(olds)} transcripts from {old_slug}/ to {segment}/'
    again = f'; {len(dropped)} read again under the new name since: the old rows dropped' if dropped else ''
    if not apply:
        return f'Tokens: would rewrite {counts}, after a copy of tokens.db{again}.', True
    holder = sessions_tokens._take_lock(root)
    if holder is not None:
        return f'Tokens: refused: a tokens scan is running (pid {holder or "unknown"}): run this again when it ends.', False
    try:
        path = sessions_tokens.db_path(root)
        backup = path.with_name(f'tokens.db.bak-{now.strftime("%Y%m%d-%H%M%S")}')
        source, copy = sqlite3.connect(path), sqlite3.connect(backup)
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        connection = sessions_tokens.open_store(root)
        try:
            _rewrite(connection, moves, dropped, segment)
        finally:
            connection.close()
    finally:
        sessions_tokens._release_lock(root)
    return f'Tokens: rewrote {counts} (copy first: {backup}){again}.', True


def _worktrees_step(old: Path, new: Path, apply: bool) -> tuple[str, bool]:
    admin = new / '.git' / 'worktrees'
    if not admin.is_dir() or not any(admin.iterdir()):
        return 'Worktrees: none linked: nothing to repair.', True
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
    command = ['git', '-C', str(new), 'worktree', 'repair', *moved]
    shown = f'git -C "{new}" worktree repair' + ''.join(f' "{path}"' for path in moved)
    if not apply:
        return f'Worktrees: would run {shown}', True
    ran = subprocess.run(command, capture_output=True, text=True, timeout=120)
    said = (ran.stdout + ran.stderr).strip().replace('\n', '; ')[:300]
    return f'Worktrees: ran {shown}: exit {ran.returncode}{": " + said if said else ""}', ran.returncode == 0


def _left_lines(old: Path, new: Path) -> list[str]:
    key = old.as_posix()
    lines = [f'Coordinator mod (its own store, not changed): backup:{key} (the next backup runs at once), '
             f'heldDones:{key} (Dones held there are never delivered), memory:{key} and notices:{key} (start fresh: '
             'a notice already shown may show once more).']
    try:
        text = (new / 'docs' / 'backup.md').read_text(encoding='utf-8')
    except OSError:
        return lines
    names = (key.casefold(), str(old).casefold(), old.name.casefold())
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
    steps = [_testing_step(env, old, new, apply)]
    steps.append(_history_step(root, env, old, new, apply, history))
    steps.append(_tokens_step(root, old, new, apply, now, steps[-1][0].startswith('History: would move')))
    steps.append(_worktrees_step(old, new, apply))
    for line, _ in steps:
        print(line)
    for line in _left_lines(old, new):
        print(line)
    print(DOUBLE)
    return 0 if all(ok for _, ok in steps) or not apply else 2
