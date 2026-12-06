"""Projects for the analysis and design skills (spec docs/2026-10-17-analysis-and-design-design.md, plan
docs/2026-10-17-analysis-and-design.md): a docs folder per project (schema 6), notes in its history."""
import json

import pytest

import sessions_store as store
from helpers import SID_A, crew
from test_delivery_projects import (LATER, STAMP, a_job, dump, made, new_project, refusal_setting, run, ships, stored,
                                    version_4)


# -- Task 1: schema 6 ---------------------------------------------------------------------------------------------------

def test_a_new_database_is_version_6_with_project_docs(tmp_path):
    conn = made(tmp_path)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert 'docs' in {column['name'] for column in conn.execute('PRAGMA table_info(projects)')}


def test_a_version_4_database_upgrades_to_6(tmp_path):
    conn = version_4(tmp_path)
    a_job(conn, store.party(conn, SID_A, 'guns'), 'open')
    before = [tuple(row) for row in conn.execute(f'SELECT {store._JOB_COLUMNS} FROM jobs')]
    store.upgrade(conn, 4)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert [tuple(row) for row in conn.execute(f'SELECT {store._JOB_COLUMNS} FROM jobs')] == before
    assert [row['docs'] for row in conn.execute('SELECT docs FROM projects')] == []


def test_a_project_keeps_its_docs_folder(tmp_path):
    conn = made(tmp_path)
    lead = store.party(conn, SID_A, 'guns')
    number = store.new_project(conn, 'Secrets', lead, '2026-10-17', None, '', STAMP, 'session',
                               docs='docs/projects/secrets')
    assert store.project(conn, number)['docs'] == 'docs/projects/secrets'
    store.change_project(conn, number, LATER, 'session', 'docs docs/projects/secrets -> none', docs=None)
    assert store.project(conn, number)['docs'] is None


# -- Task 2: --docs, --note, the Docs line ------------------------------------------------------------------------------

def test_docs_set_at_new_and_changed_with_history(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'project', 'new', 'Secrets management', '--docs', 'docs/projects/secrets')
    assert run(tmp_path, capsys, 'project', 'p1').splitlines()[1] == 'Docs: docs/projects/secrets'
    assert run(tmp_path, capsys, 'project', 'p1', '--docs', 'infra/docs/secrets') == (
        'p1: docs docs/projects/secrets -> infra/docs/secrets.')
    assert run(tmp_path, capsys, 'project', 'p1', '--docs', 'none') == 'p1: docs infra/docs/secrets -> none.'
    assert 'Docs:' not in run(tmp_path, capsys, 'project', 'p1')
    conn = stored(tmp_path)
    assert [row['change'] for row in store.project_history(conn, 1)] == [
        'new', 'docs docs/projects/secrets -> infra/docs/secrets', 'docs infra/docs/secrets -> none']
    conn.close()


def test_a_note_is_one_history_row_written_last(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    out = run(tmp_path, capsys, 'project', 'p1', '--name', 'Secrets', '--note',
              'analysis decided: Example Tool (Robin, 2026-01-15)')
    assert out.splitlines() == ['p1: name Secrets management -> Secrets.',
                                'p1: analysis decided: Example Tool (Robin, 2026-01-15).']
    assert run(tmp_path, capsys, 'project', 'p1', '--note', 'design closed') == 'p1: design closed.'  # alone (review 4)
    conn = stored(tmp_path)
    assert [row['change'] for row in store.project_history(conn, 1)][-2:] == [
        'analysis decided: Example Tool (Robin, 2026-01-15)', 'design closed']
    assert store.project(conn, 1)['name'] == 'Secrets'  # a note alone changes no field
    conn.close()


@pytest.mark.parametrize('text', ['done', 'Dropped', 'reopened', 'new', 'due 2026-12-01 -> 2027-01-01 (x)',
                                  'lead a -> b', 'docs a -> b', 'Name x -> y', 'start 2026-01-01 -> 2026-02-01'])
def test_a_note_that_reads_as_a_state_change_is_refused(tmp_path, capsys, text):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    before = dump(tmp_path)
    out = run(tmp_path, capsys, 'project', 'p1', '--note', text, code=2)
    assert '--note' in out and 'another word' in out
    assert dump(tmp_path) == before


@pytest.mark.parametrize('argv, env, words', [
    (('project', 'p1', 'done', '--note', 'x'), None, 'takes no other change'),
    (('project', 'p2', '--note', 'x' * 201), None, '200'),
    (('project', 'p2', '--docs', 'x' * 261), None, '260'),
    (('project', 'p1', '--docs', 'a'), None, 'reopen it first'),
    (('project', 'new', 'Other', '--note', 'x'), None, 'project takes'),
    (('project', 'p3', '--note', 'x'), 'ships', 'guns'),
])
def test_docs_and_note_refusals_come_before_any_write(tmp_path, capsys, argv, env, words):
    refusal_setting(tmp_path, capsys)
    before = dump(tmp_path)
    assert words in run(tmp_path, capsys, *argv, env=ships(tmp_path) if env == 'ships' else None, code=2)
    assert dump(tmp_path) == before


# -- Task 4: docs on the board ------------------------------------------------------------------------------------------

def test_board_json_projects_carry_docs(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'project', 'new', 'Secrets management', '--docs', 'docs/projects/secrets')
    run(tmp_path, capsys, 'project', 'new', 'Vault')
    projects = {found['handle']: found for found in json.loads(run(tmp_path, capsys, 'board', '--json'))['projects']}
    assert (projects['p1']['docs'], projects['p2']['docs']) == ('docs/projects/secrets', None)


def test_a_version_5_database_with_a_project_upgrades_to_6(tmp_path):
    # The path a live database takes (final review 3): the project row keeps every column; docs arrives empty.
    conn = version_4(tmp_path)
    for statement in store.UPGRADES[4]:
        conn.execute(statement)
    conn.execute('PRAGMA user_version = 5')
    conn.execute("INSERT INTO projects (name, lead, start, due, due_why, created_at) "
                 "VALUES ('Secrets', NULL, '2026-10-01', '2026-12-01', 'ISO audit', ?)", (STAMP,))
    before = tuple(conn.execute('SELECT id, name, lead, start, due, due_why, created_at, closed_at, closed_how '
                                'FROM projects').fetchone())
    store.upgrade(conn, 5)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert tuple(conn.execute('SELECT id, name, lead, start, due, due_why, created_at, closed_at, closed_how '
                              'FROM projects').fetchone()) == before
    assert store.project(conn, 1)['docs'] is None
