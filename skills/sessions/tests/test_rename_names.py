"""Session names across the rename (j285 T4): an old-name alias in the resolver, the `rename-names` verb that rewrites
name columns in each project's sessions.db, and the title read that must leave the db name alone. Prefixes are neutral
(`oldp `, `newp `), monkeypatched into the module's pair: no test names a product."""
import json
import sqlite3

import pytest

import sessions
import sessions_resolve
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, directory, jsonl, project, put_file, request, title, wait_on,
                     write_record, write_transcript)

OLD, NEW = 'oldp ', 'newp '
QUERIES = ('sessions.name', 'jobs.owner_name', 'jobs.origin_name', 'waits.on_name', 'outbox.from_name',
           'merges.new_name', 'merged_sessions.name', 'merged_sessions.name_key', 'coordinator.data')


@pytest.fixture(autouse=True)
def neutral_prefixes(monkeypatch):
    monkeypatch.setattr(sessions_resolve, 'NAME_PREFIX', NEW)
    monkeypatch.setattr(sessions_resolve, 'OLD_NAME_PREFIX', OLD)


def db_path(folder):
    return folder / sessions.DATABASE


def values(folder):
    """Every name column's values, sorted, as the database holds them."""
    conn = sqlite3.connect(db_path(folder))
    try:
        found = {}
        for query in QUERIES:
            table, column = query.split('.')
            found[query] = sorted(row[0] for row in conn.execute(f'SELECT {column} FROM {table}'))
        return found
    finally:
        conn.close()


def fill(folder, name=OLD + 'dev'):
    """A project whose database holds `name` in every column the verb rewrites, and text it must leave alone."""
    put_file(folder.parent.parent, SID_A, 'Dev.', folder=folder, name=name, cwd=str(folder),
             backlog=[request(SID_B, OLD + 'ships', text=f'ask {name} about it')],
             waiting=wait_on(SID_C, OLD + 'sound'))
    put_file(folder.parent.parent, SID_B, 'Ships.', folder=folder, name='oldpx dev')
    conn = store.connect(db_path(folder))
    try:
        conn.execute('INSERT INTO outbox (to_name, from_session, from_name, text, created_at) VALUES (?,?,?,?,?)',
                     ('ext', SID_A, name, 'free text naming ' + name + ' mid-sentence', '2026-12-01T00:00:00Z'))
        conn.execute('INSERT INTO merges (id, new_name, at) VALUES (1, ?, ?)', (name, '2026-12-01T00:00:00Z'))
        conn.execute('INSERT INTO merged_sessions (name, name_key, merge_id) VALUES (?, ?, 1)',
                     (OLD + 'Gone', (OLD + 'Gone').casefold()))
        conn.execute('INSERT OR REPLACE INTO coordinator (only, data) VALUES (1, ?)',
                     (json.dumps({'holder': SID_A, 'last': name, 'nested': {'who': [name, OLD + 'ships'],
                                                                           'said': f'tell {name} now'},
                                  'other': OLD + 'nobody'}),))
        conn.execute('INSERT INTO decisions (at, session, text, where_) VALUES (?, ?, ?, ?)',
                     ('2026-12-01T00:00:00Z', SID_A, 'chose', name))
    finally:
        conn.close()


def run(tmp_path, *argv):
    return sessions.main(['rename-names', '--from-prefix', OLD, '--to-prefix', NEW, *argv],
                         {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW)


def test_send_to_old_and_new_name_both_arrive(tmp_path):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, NEW + 'dev')))
    listing = directory(tmp_path)
    assert sessions.resolve_session(listing, NEW + 'dev') == sessions.Who(NEW + 'dev', SID_A)
    assert sessions.resolve_session(listing, OLD + 'dev') == sessions.Who(NEW + 'dev', SID_A)
    assert sessions.resolve_session(listing, OLD.upper() + 'DEV') == sessions.Who(NEW + 'dev', SID_A)
    with pytest.raises(sessions.Refusal, match='No session in this project is called oldp other'):
        sessions.resolve_session(listing, OLD + 'other')


def test_a_session_still_called_by_the_old_name_is_found_by_the_new(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, OLD + 'dev')))
    assert sessions.resolve_session(directory(tmp_path), NEW + 'dev') == sessions.Who(OLD + 'dev', SID_A)
    assert capsys.readouterr().err == ''


def test_alias_line_names_new(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, NEW + 'dev')))
    sessions.resolve_session(directory(tmp_path), OLD + 'dev')
    assert capsys.readouterr().err == 'oldp dev is now newp dev\n'
    sessions.resolve_session(directory(tmp_path), NEW + 'dev')
    assert capsys.readouterr().err == ''


def test_name_alias_swaps_either_way_and_never_loops():
    assert sessions_resolve.name_alias('oldp dev', NEW, OLD) == 'newp dev'
    assert sessions_resolve.name_alias('NEWP Dev', NEW, OLD) == 'oldp Dev'
    assert sessions_resolve.name_alias('other dev', NEW, OLD) is None
    assert sessions_resolve.name_alias('oldp ', NEW, OLD) is None
    assert sessions_resolve.name_alias('same dev', 'same ', 'same ') is None


def test_rename_names_whole_value_only(tmp_path, capsys):
    folder = project(tmp_path)
    fill(folder)
    before = values(folder)
    assert run(tmp_path, '--apply') == 0
    after = values(folder)
    assert before['sessions.name'] == sorted([OLD + 'dev', 'oldpx dev', OLD + 'sound'])
    assert after['sessions.name'] == sorted([NEW + 'dev', 'oldpx dev', NEW + 'sound'])
    assert after['jobs.origin_name'] == [NEW + 'ships']
    assert after['waits.on_name'] == [NEW + 'sound']
    assert after['outbox.from_name'] == [NEW + 'dev']
    assert after['merges.new_name'] == [NEW + 'dev']
    assert after['merged_sessions.name'] == [NEW + 'Gone']
    assert after['merged_sessions.name_key'] == [(NEW + 'Gone').casefold()]
    conn = sqlite3.connect(db_path(folder))
    try:
        text = conn.execute('SELECT text FROM outbox').fetchone()[0]
        job = conn.execute('SELECT text FROM jobs WHERE origin_name IS NOT NULL').fetchone()[0]
        where = conn.execute('SELECT where_ FROM decisions').fetchone()[0]
    finally:
        conn.close()
    assert text == 'free text naming oldp dev mid-sentence'
    assert 'oldp dev' in job and where == 'oldp dev'


def test_rename_names_coordinator_json_exact_strings(tmp_path):
    folder = project(tmp_path)
    fill(folder)
    assert run(tmp_path, '--apply') == 0
    conn = sqlite3.connect(db_path(folder))
    try:
        data = json.loads(conn.execute('SELECT data FROM coordinator').fetchone()[0])
    finally:
        conn.close()
    assert data == {'holder': SID_A, 'last': NEW + 'dev', 'nested': {'who': [NEW + 'dev', NEW + 'ships'],
                                                                      'said': f'tell {OLD}dev now'},
                    'other': OLD + 'nobody'}


def test_rename_names_dry_run_writes_nothing(tmp_path, capsys):
    folder = project(tmp_path)
    fill(folder)
    path = db_path(folder)
    before = path.read_bytes()
    assert run(tmp_path) == 0
    assert path.read_bytes() == before
    out = capsys.readouterr().out
    assert 'would be renamed' in out and f'{OLD}dev -> {NEW}dev' in out and 'Dry run' in out
    assert run(tmp_path, '--json') == 0
    assert path.read_bytes() == before
    assert json.loads(capsys.readouterr().out)[0]['counts']['sessions.name'] == 2


def test_rename_names_json_lists_each_db(tmp_path, capsys):
    first, second = project(tmp_path, 'Acme'), project(tmp_path, 'Beta')
    fill(first)
    fill(second, name=OLD + 'ui')
    quiet = project(tmp_path, 'Quiet')
    put_file(tmp_path, SID_D, 'Quiet.', folder=quiet, name='plain')
    assert run(tmp_path, '--apply', '--json', '--projects-folder', str(tmp_path / 'work')) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [item['db'] for item in listed] == [db_path(folder).as_posix() for folder in (first, second, quiet)]
    by_db = {item['db']: item for item in listed}
    one = by_db[db_path(first).as_posix()]
    assert set(one) == {'db', 'counts', 'renamed', 'skipped'}
    assert set(one['counts']) == {'sessions.name', 'jobs.owner_name', 'jobs.origin_name', 'waits.on_name',
                                  'outbox.from_name', 'merges.new_name', 'merged_sessions.name', 'coordinator.data'}
    assert one['counts']['sessions.name'] == 2 and one['counts']['coordinator.data'] == 3
    assert [OLD + 'dev', NEW + 'dev'] in one['renamed']
    assert by_db[db_path(second).as_posix()]['renamed'] == [[OLD + word, NEW + word] for word in ('Gone', 'ships', 'sound', 'ui')]
    assert sum(by_db[db_path(quiet).as_posix()]['counts'].values()) == 0
    assert values(second)['sessions.name'] == sorted([NEW + 'ui', 'oldpx dev', NEW + 'sound'])
    assert run(tmp_path, '--apply', '--json', '--projects-folder', str(tmp_path / 'work')) == 0  # idempotent
    again = json.loads(capsys.readouterr().out)
    assert all(sum(item['counts'].values()) == 0 for item in again)


def test_rename_names_refuses_newer_schema(tmp_path, capsys):
    first, second = project(tmp_path, 'Acme'), project(tmp_path, 'Beta')
    fill(first)
    fill(second)
    conn = sqlite3.connect(db_path(second))
    conn.execute(f'PRAGMA user_version = {store.SCHEMA_VERSION + 1}')
    conn.close()
    before = {path: path.read_bytes() for path in (db_path(first), db_path(second))}
    assert run(tmp_path, '--apply', '--projects-folder', str(tmp_path / 'work')) == 2
    out = capsys.readouterr()
    assert 'Refused, nothing written' in out.out + out.err and db_path(second).as_posix() in out.out + out.err
    assert {path: path.read_bytes() for path in before} == before


def test_rename_names_without_projects_folder_is_this_project_only(tmp_path):
    here, other = project(tmp_path, 'Acme'), project(tmp_path, 'Beta')
    fill(here)
    fill(other)
    assert run(tmp_path, '--apply') == 0
    assert NEW + 'dev' in values(here)['sessions.name'] and OLD + 'dev' in values(other)['sessions.name']


def test_rename_names_refuses_equal_or_empty_prefixes(tmp_path):
    assert sessions.main(['rename-names', '--from-prefix', OLD, '--to-prefix', OLD], {}, NOW) == 2
    assert sessions.main(['rename-names', '--from-prefix', '', '--to-prefix', NEW], {}, NOW) == 2


def test_rename_names_keeps_a_merged_name_whose_new_key_is_taken(tmp_path, capsys):
    folder = project(tmp_path)
    fill(folder)
    conn = store.connect(db_path(folder))
    conn.execute('INSERT INTO merged_sessions (name, name_key, merge_id) VALUES (?, ?, 1)',
                 (NEW + 'gone', (NEW + 'gone').casefold()))
    conn.close()
    assert run(tmp_path, '--apply', '--json') == 0
    assert json.loads(capsys.readouterr().out)[0]['skipped'] == [OLD + 'Gone']
    assert values(folder)['merged_sessions.name'] == sorted([OLD + 'Gone', NEW + 'gone'])


def test_title_read_does_not_overwrite_db_name(tmp_path):
    """Claude Code's title says the new name until /rename; reading it (listing, resolving) leaves the db name."""
    folder = project(tmp_path)
    write_record(tmp_path, 100, SID_A)
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, NEW + 'dev')))
    put_file(tmp_path, SID_A, 'Dev.', folder=folder, name=OLD + 'dev')
    before = db_path(folder).read_bytes()
    listing = directory(tmp_path)
    assert sessions.resolve_session(listing, OLD + 'dev').session_id == SID_A
    assert sessions.format_directory(listing)
    assert db_path(folder).read_bytes() == before
    assert values(folder)['sessions.name'] == [OLD + 'dev']
