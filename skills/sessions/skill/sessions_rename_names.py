"""rename-names: session names in each project's sessions.db carry a new prefix (rename spec M4.7; the migration calls
it, and its rollback calls it with the prefixes swapped). Dry run unless --apply; whole value `<from><rest>` only,
never free text, `decisions.where_` or a value merely containing a name. One transaction per database, written only
when its dry run found matches; any listed database with a newer schema refuses the whole run before a write; a
database that fails (or would collide) is reported in its result and never hides another's committed names.
Part of sessions.py."""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import sessions_store as store
from sessions_base import DATABASE, Refusal

# table.column holding a session's name, exactly as the name was registered (whole value). `merged_sessions.name_key`
# follows its name (casefold). Columns a database lacks (an older schema) are skipped, never created.
NAME_COLUMNS = ('sessions.name', 'jobs.owner_name', 'jobs.origin_name', 'waits.on_name', 'outbox.from_name',
                'merges.new_name', 'merged_sessions.name')
COORDINATOR_COLUMN = 'coordinator.data'
COUNT_KEYS = (*NAME_COLUMNS, COORDINATOR_COLUMN)


EXIT_FAILED = 3  # a database failed or was refused as a collision (its result has `error`); others may be written


class NamesResult(NamedTuple):
    """One database's names. JSON (the migration parses it): {"db": path, "counts": {"table.column": n, ...} (every
    key of COUNT_KEYS), "renamed": [[old, new], ...] (each distinct name once), "skipped": [old, ...], "error": text
    or null}. `error` set: nothing of this database was written, counts zero, renamed empty."""
    db: Path
    counts: dict[str, int]
    renamed: list[tuple[str, str]]
    skipped: list[str]
    error: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {'db': self.db.as_posix(), 'counts': self.counts, 'renamed': [list(pair) for pair in self.renamed],
                'skipped': self.skipped, 'error': self.error}


def _refused(db: Path, error: str) -> NamesResult:
    return NamesResult(db, dict.fromkeys(COUNT_KEYS, 0), [], [], error)


def project_folders(folder: Path) -> list[Path]:
    """Every project holding a database: `folder` itself or one level below it, by path."""
    found = [folder, *(child for child in sorted(folder.iterdir()) if child.is_dir())]
    return [project for project in found if (project / DATABASE).is_file()]


def _columns(conn: store.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}


def _swap(value: object, from_prefix: str, to_prefix: str) -> str | None:
    if isinstance(value, str) and value.startswith(from_prefix) and len(value) > len(from_prefix):
        return to_prefix + value[len(from_prefix):]
    return None


def _json_strings(value: Any, names: dict[str, str]) -> tuple[Any, int]:
    """`value` with every string equal to a key of `names` replaced; the count of replacements. Keys never change."""
    if isinstance(value, str):
        return (names[value], 1) if value in names else (value, 0)
    if isinstance(value, list):
        pairs = [_json_strings(item, names) for item in value]
        return [item for item, _ in pairs], sum(count for _, count in pairs)
    if isinstance(value, dict):
        fields = {key: _json_strings(item, names) for key, item in value.items()}
        return {key: item for key, (item, _) in fields.items()}, sum(count for _, count in fields.values())
    return value, 0


def _existing_names(conn: store.Connection) -> set[str]:
    found: set[str] = set()
    for spec in NAME_COLUMNS:
        table, column = spec.split('.')
        if column in _columns(conn, table):
            found.update(row[0] for row in conn.execute(f'SELECT {column} FROM {table}') if isinstance(row[0], str))
    return found


def _plan(conn: store.Connection, from_prefix: str, to_prefix: str) -> tuple[NamesResult, list[tuple[str, tuple]]]:
    """What changes in one database: its result, and the UPDATE statements that do it (run in one transaction). A new
    name already present in a name column (it would merge with the old one, and a reverse could not split them):
    result.error `collision: <names>`, no statements."""
    counts = dict.fromkeys(COUNT_KEYS, 0)
    renamed: dict[str, str] = {}
    skipped: list[str] = []
    taken: set[str] = set()  # name_keys this plan gives
    statements: list[tuple[str, tuple]] = []
    for spec in NAME_COLUMNS:
        table, column = spec.split('.')
        if column not in _columns(conn, table):
            continue
        for row in conn.execute(f'SELECT rowid, {column} FROM {table}').fetchall():
            new = _swap(row[1], from_prefix, to_prefix)
            if new is None:
                continue
            if table == 'merged_sessions':
                clash = conn.execute('SELECT 1 FROM merged_sessions WHERE name_key = ? AND rowid != ?',
                                     (new.casefold(), row[0])).fetchone()
                if clash is not None or new.casefold() in taken:  # name_key is UNIQUE: the first holder stays
                    skipped.append(row[1])
                    continue
                taken.add(new.casefold())
                statements.append(('UPDATE merged_sessions SET name = ?, name_key = ? WHERE rowid = ?',
                                   (new, new.casefold(), row[0])))
            else:
                statements.append((f'UPDATE {table} SET {column} = ? WHERE rowid = ?', (new, row[0])))
            counts[spec] += 1
            renamed[row[1]] = new
    if 'data' in _columns(conn, 'coordinator'):
        for row in conn.execute('SELECT rowid, data FROM coordinator').fetchall():
            try:
                data = json.loads(row[1])
            except (TypeError, ValueError):
                continue
            changed, count = _json_strings(data, renamed)
            if count:
                counts[COORDINATOR_COLUMN] += count
                statements.append(('UPDATE coordinator SET data = ? WHERE rowid = ?', (json.dumps(changed), row[0])))
    clashes = sorted(set(renamed.values()) & _existing_names(conn))
    if clashes:
        return _refused(Path(conn.path), 'collision: ' + ', '.join(clashes)), []
    return NamesResult(Path(conn.path), counts, sorted(renamed.items()), skipped), statements


def rename_names(project: Path, from_prefix: str, to_prefix: str, apply: bool) -> NamesResult:
    """`project`'s database: every name column's whole value starting with `from_prefix` takes `to_prefix` instead;
    `coordinator.data` string values exactly equal to a name so renamed too. `apply` False: read-only, nothing written.
    `apply` True: written only when the dry run found matches and no collision; a failure while writing (busy,
    SQLite error) rolls the database back and comes back as `error`, never raised; so does a failing read-only look
    under `apply` (review T4-N2: an earlier database may have committed). Dry run: a newer schema raises StoreNewer,
    an unreadable database StoreError or sqlite3.Error. No database in `project`: counts all zero."""
    path = project / DATABASE
    if not path.is_file():
        return NamesResult(path, dict.fromkeys(COUNT_KEYS, 0), [], [])
    try:
        conn = store.connect(path, read_only=True)
        try:
            store.version(conn)
            planned = _plan(conn, from_prefix, to_prefix)[0]
        finally:
            conn.close()
    except (store.StoreError, sqlite3.Error) as error:
        if not apply:
            raise
        return _refused(path, str(error))
    if not apply or planned.error is not None or not any(planned.counts.values()):
        return planned
    try:
        conn = store.connect(path)
        try:
            store.begin_write(conn)
            try:
                result, statements = _plan(conn, from_prefix, to_prefix)
                if result.error is not None:
                    store.rollback(conn)
                    return result
                for sql, values in statements:
                    conn.execute(sql, values)
                store.commit(conn)
            except BaseException:
                store.rollback(conn)
                raise
            return result
        finally:
            conn.close()
    except (store.StoreError, sqlite3.Error) as error:
        return _refused(path, str(error))


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The `rename-names` subcommand (sessions.py's parser calls this)."""
    names = commands.add_parser('rename-names', help="session names in each project's sessions.db: prefix P becomes Q "
                                                     '(whole values only; dry run unless --apply; j285)',
                                description='Rewrites the session name columns (sessions.name, jobs.owner_name, '
                                            'jobs.origin_name, waits.on_name, outbox.from_name, merges.new_name, '
                                            'merged_sessions.name and name_key) whose whole value starts with P '
                                            '(case-sensitive; P and Q end in a space), and coordinator.data strings '
                                            'exactly equal to a name so renamed. One transaction per database, only '
                                            'for a database with matches; a newer or unreadable database refuses '
                                            'the run, nothing written (exit 2). A new name already present beside '
                                            'its old one: that '
                                            'database is refused ("collision: <name>"), nothing written to it. '
                                            '--json prints a list, one object per database, always the whole list: '
                                            '{"db": path, "counts": {"table.column": n}, "renamed": [[old, new]], '
                                            '"skipped": [old], "error": text or null}. Exit 0 ok (a dry run also '
                                            'when it reports an error); 2 refusal before any write (with --json: '
                                            '{"error": text}, an object, not the list); 3 a database failed or '
                                            'collided during --apply (the others are written and reported). The '
                                            'migration calls: rename-names --from-prefix P --to-prefix Q --apply '
                                            '--json --projects-folder DIR; its rollback with P and Q swapped, '
                                            'per database with --project DIR.')
    names.add_argument('--from-prefix', required=True, metavar='P', help='the prefix names carry now, with its space')
    names.add_argument('--to-prefix', required=True, metavar='Q', help='the prefix they take, with its space')
    names.add_argument('--apply', action='store_true', help='write (default: read only, print what would change)')
    names.add_argument('--json', action='store_true', help='one JSON list, an object per database')
    where = names.add_mutually_exclusive_group()
    where.add_argument('--projects-folder', metavar='DIR', help='every project database in DIR and one level below '
                                                                '(default: this project)')
    where.add_argument('--project', metavar='DIR', help='exactly this project folder, no scan; it must hold a database')


def run_rename_names(project: Path, projects_folder: str | None, from_prefix: str, to_prefix: str, apply: bool,
                     as_json: bool, say: Callable[[str], None] = print, only: str | None = None) -> int:
    """The verb: the database of `only` (exactly that project), else every project database in `projects_folder`
    (else this project's), the plan first. Exit 0; EXIT_FAILED when a database failed or collided during --apply
    (a dry run reports it and exits 0); Refusal (2) before any write: a newer database, bad prefixes, bad folders.
    A failure in one database never undoes or hides another's committed names: every result is reported."""
    if not from_prefix or not to_prefix:
        raise Refusal('--from-prefix and --to-prefix take a prefix each, not empty.')
    if not from_prefix.endswith(' ') or not to_prefix.endswith(' '):
        raise Refusal('--from-prefix and --to-prefix end in a space (a name is the prefix plus a word): '
                      "'oldp ' not 'oldp'.")
    if from_prefix == to_prefix:
        raise Refusal('--from-prefix and --to-prefix are the same: nothing to change.')
    chosen = only or projects_folder
    folder = Path(chosen) if chosen else project
    if not folder.is_dir():
        raise Refusal(f'{folder} is not a folder: name the {"project" if only else "projects folder"}.')
    if only:
        if not (folder / DATABASE).is_file():
            raise Refusal(f'{folder.as_posix()} has no {DATABASE.name}: --project takes one project folder, no scan.')
        projects = [folder]
    else:
        projects = project_folders(folder) if projects_folder else [project] if (project / DATABASE).is_file() else []
    newer: list[str] = []
    unreadable: list[str] = []
    for each in projects:  # read-only first: no write unless every database can be read
        try:
            rename_names(each, from_prefix, to_prefix, apply=False)
        except store.StoreNewer as error:
            newer.append(f'{(each / DATABASE).as_posix()} ({error.detail})')
        except (store.StoreError, sqlite3.Error) as error:  # review T4-N1: busy, damaged, not a database
            unreadable.append(f'{(each / DATABASE).as_posix()} ({error})')
    if newer:
        raise Refusal('Refused, nothing written: a database is newer than this sessions.py: ' + '; '.join(newer))
    if unreadable:
        raise Refusal('Refused, nothing written: a database cannot be read: ' + '; '.join(unreadable))
    results = [rename_names(each, from_prefix, to_prefix, apply) for each in projects]
    code = EXIT_FAILED if apply and any(result.error is not None for result in results) else 0
    if as_json:
        say(json.dumps([result.as_json() for result in results]))
        return code
    for result in results:
        if result.error is not None:
            say(f'{result.db.as_posix()}: refused, nothing written: {result.error}')
            continue
        total = sum(result.counts.values())
        say(f'{result.db.as_posix()}: {total} value(s) ' + ('renamed' if apply else 'would be renamed'))
        for old, new in result.renamed:
            say(f'  {old} -> {new}')
        for old in result.skipped:
            say(f'  {old}: kept (its new name is taken in merged_sessions)')
    if not apply:
        say('Dry run: nothing changed; --apply does it.')
    return code
