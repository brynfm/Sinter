"""Projects (spec 2026-10-16-projects-design.md, plan 2026-10-16-projects.md): a delivery date with its reason, tasks
linked from any session, task-after-task holds, progress by count. Named apart from test_projects.py (the workspace)."""
import json
import sqlite3
from datetime import date, timedelta

import pytest

import sessions
import sessions_projects as rules
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START as PROCESS_START, alive, cli, coordinated,
                     coordinator_file, crew, me, message_file, project)

STAMP = '2026-10-16T10:00:00Z'
LATER = '2026-10-16T11:00:00Z'
TODAY = '2026-10-16T00:00:00Z'


def made(tmp_path):
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    store.create(conn)
    return conn


def version_4(tmp_path):
    """A database as stage 4 made it: the version-3 statements, then the jobs rebuild."""
    conn = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(conn)
    for statement in store.SCHEMA:
        conn.execute(statement)
    store._rebuild_jobs(conn)
    conn.execute('PRAGMA user_version = 4')
    return conn


def a_job(conn, owner, title='task', closed=None):
    number = store.new_job(conn, owner, title, 'intake', STAMP, 'command', current=False)
    if closed:
        store.close_job(conn, number, closed, STAMP, 'command')
    return number


def tables(conn):
    return {row['name'] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


# -- Task 1: the store at schema 5 -------------------------------------------------------------------------------------

def test_a_new_database_is_version_6_with_project_tables(tmp_path):
    conn = made(tmp_path)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert {'projects', 'project_history', 'job_after'} <= tables(conn)
    assert {'project', 'phase'} <= {c['name'] for c in conn.execute('PRAGMA table_info(jobs)')}


def test_a_version_4_database_upgrades_with_rows_unchanged(tmp_path):
    conn = version_4(tmp_path)
    owner = store.party(conn, SID_A, 'guns')
    a_job(conn, owner, 'open')
    a_job(conn, owner, 'finished', 'done')
    columns = store._JOB_COLUMNS
    before = [tuple(row) for row in conn.execute(f'SELECT {columns} FROM jobs ORDER BY id')]
    store.upgrade(conn, 4)
    assert store.version(conn) == store.SCHEMA_VERSION
    assert [tuple(row) for row in conn.execute(f'SELECT {columns} FROM jobs ORDER BY id')] == before
    assert [(row['project'], row['phase']) for row in conn.execute('SELECT project, phase FROM jobs')] == [(None, None)] * 2


def test_phase_and_self_after_are_checked(tmp_path):
    conn = made(tmp_path)
    number = a_job(conn, store.party(conn, SID_A, 'guns'))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE jobs SET phase = 'testing' WHERE id = ?", (number,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('INSERT INTO job_after (job, after) VALUES (?, ?)', (number, number))


def test_project_history_keeps_every_change(tmp_path):
    conn = made(tmp_path)
    lead = store.party(conn, SID_A, 'guns')
    number = store.new_project(conn, 'Secrets management', lead, '2026-10-16', '2027-03-01', 'ISO audit', STAMP,
                               'session')
    store.change_project(conn, number, LATER, 'session', 'due 2027-03-01 -> 2027-04-15 (hardware late)',
                         due='2027-04-15', due_why='hardware late')
    found = store.project(conn, number)
    assert (found['name'], found['due'], found['due_why'], found['lead_id']) == (
        'Secrets management', '2027-04-15', 'hardware late', SID_A)
    assert [(row['change'], row['by']) for row in store.project_history(conn, number)] == [
        ('new', 'session'), ('due 2027-03-01 -> 2027-04-15 (hardware late)', 'session')]
    assert [row['change'] for row in store.project_history(conn, number, limit=1)] == [
        'due 2027-03-01 -> 2027-04-15 (hardware late)']


def test_projects_lists_open_closed_today_and_closed_with_open_links(tmp_path):
    conn = made(tmp_path)
    lead = store.party(conn, SID_A, 'guns')
    numbers = {}
    for name in ('open', 'closed today', 'closed linked', 'closed long ago'):
        numbers[name] = store.new_project(conn, name, lead, '2026-10-01', None, '', STAMP, 'session')
    old = '2026-10-10T09:00:00Z'
    store.change_project(conn, numbers['closed today'], STAMP, 'session', 'done', closed_at=STAMP, closed_how='done')
    store.change_project(conn, numbers['closed linked'], old, 'session', 'dropped', closed_at=old, closed_how='dropped')
    store.change_project(conn, numbers['closed long ago'], old, 'session', 'done', closed_at=old, closed_how='done')
    store.link_job(conn, a_job(conn, lead), numbers['closed linked'], 'build')
    assert [row['name'] for row in store.projects(conn, False, TODAY)] == ['open', 'closed today', 'closed linked']
    assert len(store.projects(conn, True, TODAY)) == 4


def test_adopting_the_lead_keeps_the_project_led(tmp_path):
    conn = made(tmp_path)
    gone = store.party(conn, SID_A, 'guns')
    into = store.party(conn, SID_B, 'guns again')
    number = store.new_project(conn, 'Secrets', gone, '2026-10-16', None, '', STAMP, 'session')
    store._merge(conn, gone, into, STAMP)
    assert store.project(conn, number)['lead'] == into


def test_forgetting_the_lead_leaves_the_project_without_one(tmp_path):
    conn = made(tmp_path)
    lead = store.party(conn, SID_A, 'guns')
    number = store.new_project(conn, 'Secrets', lead, '2026-10-16', None, '', STAMP, 'session')
    store.forget_session(conn, SID_A, STAMP)
    assert store.project(conn, number)['lead'] is None


def test_after_edges_carry_each_targets_state_and_owner(tmp_path):
    conn = made(tmp_path)
    guns = store.party(conn, SID_A, 'guns')
    ships = store.party(conn, SID_B, 'ships')
    early = a_job(conn, ships, 'VLAN', 'done')
    target = a_job(conn, ships, 'Firewall')
    held = a_job(conn, guns, 'Vault VM')
    store.set_after(conn, held, [early, target])
    rows = store.after_edges(conn)
    assert [(r['job'], r['job_closed_at'], r['after'], r['after_closed_at'] is not None, r['after_owner_id'],
             r['after_stage']) for r in rows] == [
        (held, None, early, True, SID_B, 'done'), (held, None, target, False, SID_B, 'intake')]
    store.set_after(conn, held, [target])  # replaces the job's rows
    assert [r['after'] for r in store.after_edges(conn)] == [target]


def test_project_counts_group_every_linked_job(tmp_path):
    conn = made(tmp_path)
    guns = store.party(conn, SID_A, 'guns')
    ships = store.party(conn, SID_C, 'terrain')
    number = store.new_project(conn, 'Secrets', guns, '2026-10-16', None, '', STAMP, 'session')
    for owner, phase, closed in ((guns, 'design', 'done'), (ships, 'design', 'done'), (guns, 'design', None),
                                 (ships, 'build', 'dropped'), (guns, None, None)):
        store.link_job(conn, a_job(conn, owner, closed=closed), number, phase)
    a_job(conn, guns, 'unlinked')
    counted = sorted((r['project'], r['phase'] or '', r['closed_how'] or '', r['n']) for r in store.project_counts(conn))
    assert counted == [(number, '', '', 1), (number, 'build', 'dropped', 1), (number, 'design', '', 1),
                       (number, 'design', 'done', 2)]


# -- Task 2: the pure rules ---------------------------------------------------------------------------------------------

def count_row(project, phase, closed_how, n):
    return {'project': project, 'phase': phase, 'closed_how': closed_how, 'n': n}


def test_progress_counts_done_over_counted_dropped_and_merged_left_out():
    found = rules.progress([count_row(1, 'design', 'done', 2), count_row(1, 'design', None, 1),
                            count_row(1, 'build', 'dropped', 4), count_row(1, None, 'merged', 1)])
    whole, phases = found[1]
    assert whole == rules.Count(2, 3)
    assert phases == {'design': rules.Count(2, 3)}


def test_progress_of_a_project_whose_tasks_were_all_dropped_counts_nothing():
    assert rules.progress([count_row(4, 'build', 'dropped', 2)]) == {4: (rules.Count(0, 0), {})}


def test_percent_floors_and_is_none_with_nothing_counted():
    assert rules.percent(rules.Count(1, 3)) == 33
    assert rules.percent(rules.Count(2, 3)) == 66
    assert rules.percent(rules.Count(3, 3)) == 100
    assert rules.percent(rules.Count(0, 0)) is None


START, DUE = date(2027, 1, 1), date(2027, 3, 1)


@pytest.mark.parametrize('today, due, count, closed_how, state, elapsed, days_left', [
    (date(2027, 1, 31), DUE, (5, 10), None, 'on track', 50, 29),
    (date(2027, 2, 15), DUE, (2, 10), None, 'at risk', 76, 14),
    (date(2027, 3, 2), DUE, (9, 10), None, 'late', 100, -1),
    (date(2027, 1, 31), None, (5, 10), None, 'no date', None, None),
    (date(2027, 1, 31), DUE, (0, 0), None, 'no tasks yet', 50, 29),
    (date(2027, 3, 2), DUE, (3, 3), 'done', 'done', 100, -1),
    (date(2027, 3, 2), DUE, (1, 3), 'dropped', 'dropped', 100, -1),
    (date(2026, 12, 1), DUE, (0, 4), None, 'on track', 0, 90),  # before the start: no time gone
    (date(2026, 12, 31), START, (0, 1), None, 'on track', 0, 1),  # D1: start == due, the day before
    (date(2027, 1, 1), START, (0, 1), None, 'at risk', 100, 0),  # D1: from that day, all the time is gone
])
def test_date_check(today, due, count, closed_how, state, elapsed, days_left):
    found = rules.date_check(START, due, today, rules.Count(*count), closed_how)
    assert (found.state, found.elapsed, found.days_left) == (state, elapsed, days_left)


def test_at_risk_needs_more_than_the_gap():
    """Exactly 20 points behind is on track; the comparison is exact, not floating."""
    due = START + timedelta(days=10)
    assert rules.date_check(START, due, START + timedelta(days=5), rules.Count(3, 10), None).state == 'on track'
    assert rules.date_check(START, due, START + timedelta(days=5), rules.Count(2, 10), None).state == 'at risk'


def test_a_dropped_project_reads_dropped_not_late():
    assert rules.date_check(START, DUE, date(2027, 6, 1), rules.Count(0, 3), 'dropped').state == 'dropped'


def test_cycle_names_the_loop():
    edges = {2: [1], 3: [2]}
    assert rules.cycle(edges, 1, [3]) == [1, 3, 2, 1]
    assert rules.cycle(edges, 4, [3]) is None
    assert rules.cycle(edges, 5, [5]) == [5, 5]
    assert rules.cycle({1: [3]}, 1, [2]) is None  # the job's old list is replaced, not added to (D7)


def edge(job, after, job_closed=None, after_closed=None):
    return {'job': job, 'job_closed_at': job_closed, 'after': after, 'after_closed_at': after_closed,
            'after_owner_id': SID_B, 'after_stage': 'build'}


def test_held_only_while_a_target_is_open():
    rows = [edge(2, 1, after_closed=STAMP), edge(3, 2), edge(4, 2, job_closed=STAMP)]
    assert rules.held(rows) == {3: [rows[1]]}
    assert rules.edge_map(rows) == {3: [2]}  # a job never reopens: a closed end closes no loop (final review 1)


def test_names_fold_as_next_lines_do():
    assert rules.fold_name('  Secrets   MANAGEMENT. ') == rules.fold_name('secrets management')


# -- Task 3: project and job commands -----------------------------------------------------------------------------------

def ships(root):
    return me(root, sid=SID_B, pid=101)


def terrain(root):
    return me(root, sid=SID_C, pid=102)


def said(capsys):
    return capsys.readouterr().out.strip()


def run(root, capsys, *argv, env=None, code=0):
    found = cli(root, *argv, **(env or me(root)))
    out = said(capsys)
    assert found == code, out
    return out


def new_project(root, capsys, name='Secrets management', start='2026-01-01', due='2026-12-01', why='ISO audit',
                env=None):
    flags = ['--start', start] + (['--due', due, '--why', why] if due else [])
    return run(root, capsys, 'project', 'new', name, *flags, env=env)


def new_task(root, capsys, title, env=None):
    return run(root, capsys, 'job', 'new', title, env=env)


def stored(root):
    conn = store.connect(project(root) / sessions.DATABASE)
    store.begin_read(conn)
    return conn


def dump(root):
    conn = stored(root)
    try:
        return {table: [tuple(row) for row in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]
                for table in ('projects', 'project_history', 'job_after', 'jobs')}
    finally:
        conn.close()


def as_coordinator(root):
    coordinated(root)
    coordinator_file(root, SID_C, 102, PROCESS_START + 102)


def test_project_new_makes_the_caller_lead_and_says_its_handle(tmp_path, capsys):
    crew(tmp_path)
    assert run(tmp_path, capsys, 'project', 'new', 'Secrets management', '--due', '2026-12-01', '--why',
               'ISO audit') == 'p1 Secrets management: lead guns, due 2026-12-01 (ISO audit).'
    assert run(tmp_path, capsys, 'project', 'new', 'Vault') == 'p2 Vault: lead guns, no due date yet.'  # D2
    conn = stored(tmp_path)
    assert store.project(conn, 1)['start'] == NOW.astimezone().date().isoformat()  # D2: today, local
    assert store.project(conn, 1)['lead_id'] == SID_A
    conn.close()


def test_a_name_taken_by_an_open_project_is_refused_folded(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    assert 'p1' in run(tmp_path, capsys, 'project', 'new', 'secrets  MANAGEMENT', code=2)
    assert 'characters' in run(tmp_path, capsys, 'project', 'new', 'x' * 81, code=2)
    run(tmp_path, capsys, 'project', 'p1', 'drop')
    assert new_project(tmp_path, capsys).startswith('p2 Secrets management')  # a closed project's name is free


def test_due_before_start_is_refused(tmp_path, capsys):
    crew(tmp_path)
    out = run(tmp_path, capsys, 'project', 'new', 'X', '--start', '2026-12-01', '--due', '2026-11-01', '--why', 'w',
              code=2)
    assert 'before' in out
    assert run(tmp_path, capsys, 'projects') == 'No projects.'


def test_a_due_change_needs_why_and_is_kept(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    assert '--why' in run(tmp_path, capsys, 'project', 'p1', '--due', '2027-01-15', code=2)
    assert run(tmp_path, capsys, 'project', 'p1', '--due', '2027-01-15', '--why', 'hardware late') == (
        'p1: due 2026-12-01 -> 2027-01-15 (hardware late).')
    assert run(tmp_path, capsys, 'project', 'p1', '--due', 'none', '--why', 'on hold') == (
        'p1: due 2027-01-15 -> none (on hold).')
    conn = stored(tmp_path)
    assert [row['change'] for row in store.project_history(conn, 1)] == [
        'new', 'due 2026-12-01 -> 2027-01-15 (hardware late)', 'due 2027-01-15 -> none (on hold)']
    conn.close()
    assert run(tmp_path, capsys, 'projects') == 'p1  Secrets management  no tasks yet  lead guns'


def test_the_coordinator_must_name_a_lead(tmp_path, capsys):
    crew(tmp_path)
    as_coordinator(tmp_path)
    with pytest.raises(sessions.Refusal, match='--lead'):
        sessions.run_project(tmp_path, terrain(tmp_path), NOW, ['new', 'Secrets management'], state_of=alive)
    with pytest.raises(sessions.Refusal, match='no project work'):
        sessions.run_project(tmp_path, terrain(tmp_path), NOW, ['new', 'Secrets management'], lead='terrain',
                             state_of=alive)
    assert sessions.run_project(tmp_path, terrain(tmp_path), NOW, ['new', 'Secrets management'], lead='ships',
                                state_of=alive) == 0
    assert said(capsys) == 'p1 Secrets management: lead ships, no due date yet.'


def test_only_the_lead_or_coordinator_changes_a_project(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    assert 'guns' in run(tmp_path, capsys, 'project', 'p1', '--name', 'Secrets', env=ships(tmp_path), code=2)
    as_coordinator(tmp_path)
    assert sessions.run_project(tmp_path, terrain(tmp_path), NOW, ['p1'], lead='ships', state_of=alive) == 0
    assert said(capsys) == 'p1: lead guns -> ships.'
    assert run(tmp_path, capsys, 'project', 'p1', '--name', 'Secrets', env=ships(tmp_path)) == (
        'p1: name Secrets management -> Secrets.')
    run(tmp_path, capsys, 'project', 'p1', 'done', code=2)  # guns leads it no more


def test_job_links_to_a_project_with_a_phase_in_one_change(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Write the spec')
    assert run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'design') == (
        'j1 is in p1 Secrets management, phase design.')
    assert run(tmp_path, capsys, 'job', '--phase', 'build') == 'j1 is in p1 Secrets management, phase build.'
    assert 'analysis, design, build, rollout' in run(tmp_path, capsys, 'job', 'j1', '--phase', 'testing', code=2)
    assert 'One change at a time' in run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--title', 'X', code=2)
    assert 'One change at a time' in run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--after', 'none', code=2)
    assert run(tmp_path, capsys, 'job', 'j1', '--project', 'none') == 'j1 is in no project.'
    conn = stored(tmp_path)
    assert (store.job(conn, 1)['project'], store.job(conn, 1)['phase']) == (None, None)
    conn.close()


def test_any_session_links_an_open_job_but_only_its_owner_or_lead_sets_its_phase(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Firewall rule', env=ships(tmp_path))
    assert run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'build').startswith('j1 is in p1')
    out = run(tmp_path, capsys, 'job', 'j1', '--phase', 'design', env=terrain(tmp_path), code=2)
    assert 'ships' in out and 'guns' in out
    assert run(tmp_path, capsys, 'job', 'j1', '--project', 'none', env=terrain(tmp_path)) == 'j1 is in no project.'


def test_a_closed_job_can_be_linked_and_counts_when_done(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Old VLAN work')
    run(tmp_path, capsys, 'job', 'j1', 'done')
    new_task(tmp_path, capsys, 'Given up')
    run(tmp_path, capsys, 'job', 'j2', 'drop')
    run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'build')
    run(tmp_path, capsys, 'job', 'j2', '--project', 'p1', '--phase', 'build')
    assert '100% (1/1)' in run(tmp_path, capsys, 'projects')


def test_after_refuses_a_cycle_itself_and_a_closed_target(tmp_path, capsys):
    crew(tmp_path)
    for title in ('One', 'Two', 'Three', 'Four'):
        new_task(tmp_path, capsys, title)
    run(tmp_path, capsys, 'job', 'j4', 'drop')
    run(tmp_path, capsys, 'job', 'j2', '--after', 'j1')
    run(tmp_path, capsys, 'job', 'j3', '--after', 'j2')
    assert 'j1 -> j3 -> j2 -> j1' in run(tmp_path, capsys, 'job', 'j1', '--after', 'j3', code=2)
    assert 'itself' in run(tmp_path, capsys, 'job', 'j1', '--after', 'j1', code=2)
    assert 'closed' in run(tmp_path, capsys, 'job', 'j1', '--after', 'j4', code=2)
    assert 'closed' in run(tmp_path, capsys, 'job', 'j4', '--after', 'j1', code=2)
    assert 'none goes alone' in run(tmp_path, capsys, 'job', 'j1', '--after', 'none,j2', code=2)


def test_project_done_with_open_tasks_needs_anyway(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Write the spec')
    run(tmp_path, capsys, 'job', 'j1', '--project', 'p1')
    out = run(tmp_path, capsys, 'project', 'p1', 'done', code=2)
    assert 'j1' in out and '--anyway' in out
    assert '--anyway goes with done' in run(tmp_path, capsys, 'project', 'p1', 'drop', '--anyway', code=2)
    assert run(tmp_path, capsys, 'project', 'p1', 'done', '--anyway') == 'p1 Secrets management is done.'
    conn = stored(tmp_path)
    assert store.project(conn, 1)['closed_how'] == 'done'
    assert store.job(conn, 1)['project'] == 1 and store.job(conn, 1)['closed_at'] is None
    conn.close()
    assert 'already done' in run(tmp_path, capsys, 'project', 'p1', 'drop', code=2)


def test_project_drop_keeps_links(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Write the spec')
    run(tmp_path, capsys, 'job', 'j1', '--project', 'p1', '--phase', 'design')
    assert run(tmp_path, capsys, 'project', 'p1', 'drop') == 'p1 Secrets management is dropped.'
    assert '  dropped  ' in run(tmp_path, capsys, 'projects')  # an open task still links it (P5)
    assert 'reopen it first' in run(tmp_path, capsys, 'job', 'j1', '--phase', 'build', code=2)
    assert 'reopen it first' in run(tmp_path, capsys, 'project', 'p1', '--name', 'Secrets', code=2)
    assert run(tmp_path, capsys, 'project', 'p1', 'reopen') == 'p1 Secrets management is open again.'
    conn = stored(tmp_path)
    assert store.job(conn, 1)['project'] == 1
    assert [row['change'] for row in store.project_history(conn, 1)] == ['new', 'dropped', 'reopened']
    conn.close()


def refusal_setting(root, capsys):
    """p1 Secrets management done, p2 Secrets management open (due 2026-12-01), p3 Vault open; guns's j1, unlinked."""
    crew(root)
    new_project(root, capsys)
    run(root, capsys, 'project', 'p1', 'done')
    new_project(root, capsys)
    new_project(root, capsys, name='Vault')
    new_task(root, capsys, 'Write the spec')


@pytest.mark.parametrize('argv, words', [
    (('job', 'j1', '--project', 'p9'), 'no p9'),
    (('job', 'j1', '--project', 'p1'), 'p1 is done: reopen it first'),
    (('job', 'j1', '--after', 'j999'), 'no j999'),
    (('job', 'j1', '--after', 'x7'), 'j<id>'),
    (('job', 'j1', '--phase', 'build'), 'j1 is in no project'),
    (('job', 'j1', '--project', 'none', '--phase', 'build'), 'goes with a project'),
    (('project', 'new', 'Other', '--lead', 'nobody'), 'nobody'),
    (('project', 'p2', '--start', '2026-12-05'), 'before'),
    (('project', 'new', 'Other', '--due', '2027-3-1', '--why', 'w'), 'YYYY-MM-DD'),
    (('project', 'new', 'Other', '--due', 'tomorrow', '--why', 'w'), 'YYYY-MM-DD'),
    (('project', 'new', 'Other', '--due', '2027-02-30', '--why', 'w'), 'YYYY-MM-DD'),
    (('project', 'p3', '--name', 'secrets  MANAGEMENT'), 'p2'),
    (('project', 'p1', 'reopen'), 'p2'),
    (('project', 'p1', 'reopen', '--name', 'secrets  MANAGEMENT'), 'p2'),
    (('project', 'p1', 'reopen', '--due', '2027-01-01', '--why', 'w'), 'takes no other change'),
    (('job', 'j1', '--after', ''), 'empty'),
    (('job', 'j1', '--after', ' , '), 'empty'),
    (('job', 'new', 'Other', '--project', 'p3'), 'second command'),
    (('job', 'new', 'Other', '--after', 'j1'), 'second command'),
    (('project', 'p1', '--why', 'w'), '--why goes with --due'),
    (('project', 'p9'), 'no p9'),
    (('project', 'p2', 'finish'), 'project takes'),
    (('project', 'new'), 'project takes'),
])
def test_refusals_come_before_any_write(tmp_path, capsys, argv, words):
    refusal_setting(tmp_path, capsys)
    before = dump(tmp_path)
    assert words in run(tmp_path, capsys, *argv, code=2)
    assert dump(tmp_path) == before


def test_after_ownership(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'VLAN')  # j1, guns's
    new_task(tmp_path, capsys, 'Firewall rule', env=ships(tmp_path))  # j2, ships's
    assert run(tmp_path, capsys, 'job', 'j2', '--after', 'j1', env=ships(tmp_path)) == 'j2 comes after j1.'
    assert 'ships' in run(tmp_path, capsys, 'job', 'j2', '--after', 'none', code=2)  # guns leads nothing of it yet
    run(tmp_path, capsys, 'job', 'j2', '--project', 'p1')  # guns leads p1
    assert run(tmp_path, capsys, 'job', 'j2', '--after', 'none') == 'j2 comes after nothing.'
    run(tmp_path, capsys, 'job', 'j2', '--after', 'j1', env=terrain(tmp_path), code=2)
    as_coordinator(tmp_path)
    assert sessions.run_job(tmp_path, terrain(tmp_path), NOW, ['j2'], after=['j1'], state_of=alive) == 0
    assert said(capsys) == 'j2 comes after j1.'


def test_after_replaces_and_prints_the_list(tmp_path, capsys):
    crew(tmp_path)
    for title in ('One', 'Two', 'Three'):
        new_task(tmp_path, capsys, title)
    assert run(tmp_path, capsys, 'job', 'j3', '--after', 'j1', '--after', 'j2') == 'j3 comes after j1, j2.'
    assert run(tmp_path, capsys, 'job', 'j3', '--after', 'j2') == 'j3 comes after j2.'
    assert run(tmp_path, capsys, 'job', 'j3', '--after', 'j1, j2,j1') == 'j3 comes after j1, j2.'
    assert run(tmp_path, capsys, 'job', 'j3', '--after', 'none') == 'j3 comes after nothing.'


def test_projects_lists_one_line_each_due_first(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_project(tmp_path, capsys, name='Vault', start='2026-10-01', due='2026-11-01', why='hardware')
    run(tmp_path, capsys, 'project', 'new', 'Alpha', '--start', '2026-10-01')
    for title in ('One', 'Two', 'Three'):
        new_task(tmp_path, capsys, title)
        run(tmp_path, capsys, 'job', '--project', 'p1')
    run(tmp_path, capsys, 'job', 'j1', 'done')
    assert run(tmp_path, capsys, 'projects').splitlines() == [
        'p2  Vault  no tasks yet  due 2026-11-01 (hardware)  lead guns',
        'p1  Secrets management  33% (1/3)  at risk  due 2026-12-01 (ISO audit)  lead guns',
        'p3  Alpha  no tasks yet  lead guns']
    run(tmp_path, capsys, 'project', 'p3', 'drop')
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    conn.execute("UPDATE projects SET closed_at = '2026-09-01T00:00:00Z' WHERE id = 3")  # closed long ago
    conn.close()
    assert len(run(tmp_path, capsys, 'projects').splitlines()) == 2
    assert run(tmp_path, capsys, 'projects', '--all').splitlines()[-1] == 'p3  Alpha  dropped  lead guns'


def test_project_shows_progress_phases_tasks_and_history(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Pick the product')
    run(tmp_path, capsys, 'job', '--project', 'p1', '--phase', 'design')
    run(tmp_path, capsys, 'job', 'j1', 'done')
    new_task(tmp_path, capsys, 'Write the design')
    run(tmp_path, capsys, 'job', '--project', 'p1', '--phase', 'design')
    new_task(tmp_path, capsys, 'Firewall rule', env=ships(tmp_path))
    run(tmp_path, capsys, 'job', 'j3', '--project', 'p1', '--phase', 'build')
    run(tmp_path, capsys, 'job', 'j3', '--after', 'j2')
    lines = run(tmp_path, capsys, 'project', 'p1').splitlines()
    assert lines[0] == 'p1 Secrets management: lead guns, started 2026-01-01, at risk.'
    assert lines[1].startswith('33% done (1 of 3) · ') and '% of time gone · due 2026-12-01 (ISO audit) · ' in lines[1]
    assert lines[2] == 'Phases: design 1/2 · build 0/1'
    assert 'guns:' in lines and 'ships:' in lines
    assert any(line.startswith('  j3  build  intake  Firewall rule') and 'held: after j2 (guns, intake)' in line
               for line in lines)
    assert lines[lines.index('History:') + 1].endswith('new (session)')


# -- Task 4: handovers and the queue carry the project; automatic drops keep after-targets ----------------------------

def hand_over(root, env, job, project_handle=None, phase=None, sender='guns'):
    return sessions.run_backlog(root, env, NOW, 'add', sender=sender, job=job,
                                text_file=str(message_file(root, 'The whole message.')), state_of=alive,
                                project=project_handle, phase=phase,
                                work=not job.startswith('j'))  # a part of jN takes no label (ledger M-T5-4)


def linked(root, number):
    conn = stored(root)
    try:
        found = store.job(conn, number)
        return found['project'], found['phase']
    finally:
        conn.close()


def test_backlog_add_links_the_new_job_in_its_insert(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    assert hand_over(tmp_path, ships(tmp_path), 'VLAN 40', 'p1', 'design') == 0
    assert said(capsys).startswith('Recorded as j1: VLAN 40 (from guns).')
    assert linked(tmp_path, 1) == (1, 'design')
    before = dump(tmp_path)
    with pytest.raises(sessions.Refusal, match='no p9'):
        hand_over(tmp_path, ships(tmp_path), 'VLAN 41', 'p9')
    with pytest.raises(sessions.Refusal, match='analysis, design, build, rollout'):
        hand_over(tmp_path, ships(tmp_path), 'VLAN 41', 'p1', 'testing')
    with pytest.raises(sessions.Refusal, match='goes with a project'):
        hand_over(tmp_path, ships(tmp_path), 'VLAN 41', None, 'design')
    assert dump(tmp_path) == before


def test_backlog_add_job_with_project_links_the_new_part_job_and_leaves_the_senders_unlinked(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    new_task(tmp_path, capsys, 'Firewall rule', env=ships(tmp_path))  # j1, ships's
    assert hand_over(tmp_path, me(tmp_path), 'j1', 'p1', 'build', sender='ships') == 0
    conn = stored(tmp_path)
    assert store.job(conn, 1)['owner_id'] == SID_B
    assert (store.job(conn, 2)['owner_id'], store.job(conn, 2)['title']) == (SID_A, 'Firewall rule (part of j1)')
    conn.close()
    assert linked(tmp_path, 2) == (1, 'build')
    assert linked(tmp_path, 1) == (None, None)


def test_queue_links_the_queued_job(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    as_coordinator(tmp_path)
    before = dump(tmp_path)
    with pytest.raises(sessions.Refusal, match='no p9'):
        sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'ships', job='Sub-CA', project='p9',
                           state_of=alive, work=True)
    assert dump(tmp_path) == before
    assert sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'ships', job='Sub-CA', project='p1', phase='design',
                              state_of=alive, work=True) == 0
    out = said(capsys)
    assert out.startswith('Queued for ships as j1: Sub-CA.') and 'j1 is in p1 Secrets management, phase design.' in out
    assert linked(tmp_path, 1) == (1, 'design')


def test_a_coordinator_save_after_a_link_keeps_it(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    as_coordinator(tmp_path)
    sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'ships', job='Sub-CA', project='p1', phase='design',
                       state_of=alive, work=True)
    assert sessions.run_day(tmp_path, terrain(tmp_path), NOW, 'open', unlimited=True, state_of=alive) == 0
    assert sessions.run_grant(tmp_path, terrain(tmp_path), NOW, 'ships', 1, 'Sub-CA', state_of=alive) == 0
    assert sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'guns', job='Sights', state_of=alive, work=True) == 0
    assert linked(tmp_path, 1) == (1, 'design')


def test_queue_drop_closes_the_job_itself(tmp_path, capsys):
    crew(tmp_path)
    as_coordinator(tmp_path)
    sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'ships', job='Sub-CA', state_of=alive, work=True)
    assert sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'ships', drop='j1', state_of=alive) == 0
    conn = stored(tmp_path)
    assert store.job(conn, 1)['closed_how'] == 'dropped'
    assert store.history(conn, 1)[-1]['note'] == 'dropped from the queue'
    conn.close()


def test_a_next_job_another_task_comes_after_is_kept_off_the_list(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'status', '--next', 'VLAN')  # j1, guns's next list
    new_task(tmp_path, capsys, 'Firewall rule', env=ships(tmp_path))  # j2
    run(tmp_path, capsys, 'job', 'j2', '--after', 'j1', env=ships(tmp_path))
    out = run(tmp_path, capsys, 'status', '--next', 'Other')
    assert 'j1 kept: j2 comes after it.' in out
    conn = stored(tmp_path)
    assert store.job(conn, 1)['closed_at'] is None and store.job(conn, 1)['next_rank'] is None
    conn.close()


def queued_after(tmp_path):
    """A database with queued j5 (for guns) and guns's j6, which comes after it."""
    conn = made(tmp_path)
    store.write_coordinator(conn, {'holder': SID_C, 'queue': {SID_A: {'name': 'guns', 'items': [
        {'id': 5, 'job': 'Sub-CA', 'text': '', 'queued': STAMP}]}}}, STAMP)
    held = store.new_job(conn, store.key_of(conn, SID_A), 'Vault VM', 'intake', STAMP, 'command', current=False)
    store.set_after(conn, held, [5])
    return conn


def test_write_coordinator_leaves_an_unlisted_queued_job_open(tmp_path):
    conn = queued_after(tmp_path)
    assert store.write_coordinator(conn, {'holder': SID_C}, LATER) is None
    assert store.job(conn, 5)['closed_at'] is None
    store.set_after(conn, 6, [])  # nothing comes after j5 now: a save still never closes by absence (spec W)
    store.write_coordinator(conn, {'holder': SID_C}, LATER)
    assert store.job(conn, 5)['closed_at'] is None


def test_delete_coordinator_keeps_after_targets(tmp_path):
    conn = queued_after(tmp_path)
    assert store.delete_coordinator(conn, LATER) == [5]
    assert store.job(conn, 5)['closed_at'] is None
    store.close_job(conn, 6, 'done', LATER, 'command')  # the job that waited is closed: the hold is gone
    assert store.delete_coordinator(conn, LATER) == []
    assert store.job(conn, 5)['closed_how'] == 'dropped'


def test_a_queue_save_leaves_an_unlisted_job_open_and_prints_no_kept_line(tmp_path, capsys):
    crew(tmp_path)
    coordinated(tmp_path)
    orphan = {SID_D: {'name': 'gone', 'items': [{'id': 7, 'job': 'Old', 'text': '', 'queued': '2026-09-01T00:00:00Z'}]}}
    coordinator_file(tmp_path, SID_C, 102, PROCESS_START + 102, queue=orphan)
    new_task(tmp_path, capsys, 'Vault VM')  # j8, guns's
    run(tmp_path, capsys, 'job', 'j8', '--after', 'j7')
    assert sessions.run_queue(tmp_path, terrain(tmp_path), NOW, 'ships', job='Sub-CA', state_of=alive, work=True) == 0
    assert 'kept' not in said(capsys)  # the save closes nothing, so it keeps nothing to say (spec W)
    conn = stored(tmp_path)
    assert store.job(conn, 7)['closed_at'] is None
    conn.close()


# -- Task 6: the board, the text board, jobs and here -------------------------------------------------------------------

def linked_setting(root, capsys):
    """p1 (guns leads, 2026-01-01 to 2026-12-01, ISO audit): guns's j1 design done, j2 design; ships's j3 build, after
    j2; guns's j4 in no project."""
    crew(root)
    new_project(root, capsys)
    new_task(root, capsys, 'Pick the product')
    run(root, capsys, 'job', '--project', 'p1', '--phase', 'design')
    run(root, capsys, 'job', 'j1', 'done')
    new_task(root, capsys, 'Write the design')
    run(root, capsys, 'job', '--project', 'p1', '--phase', 'design')
    new_task(root, capsys, 'Firewall rule', env=ships(root))
    run(root, capsys, 'job', 'j3', '--project', 'p1', '--phase', 'build')
    run(root, capsys, 'job', 'j3', '--after', 'j2')
    new_task(root, capsys, 'Unlinked')


def test_board_json_carries_projects_and_job_links(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    board = json.loads(run(tmp_path, capsys, 'board', '--json'))
    check = rules.date_check(date(2026, 1, 1), date(2026, 12, 1), NOW.astimezone().date(), rules.Count(1, 3), None)
    [found] = board['projects']
    history = found.pop('history')
    assert found == {
        'id': 1, 'handle': 'p1', 'name': 'Secrets management', 'lead': {'id': SID_A, 'name': 'guns'},
        'start': '2026-01-01', 'due': '2026-12-01', 'dueWhy': 'ISO audit', 'state': 'at risk', 'percent': 33,
        'done': 1, 'counted': 3, 'elapsed': check.elapsed, 'daysLeft': check.days_left,
        'phases': [{'phase': 'design', 'done': 1, 'counted': 2}, {'phase': 'build', 'done': 0, 'counted': 1}],
        'closedAt': None, 'closedHow': None, 'docs': None, 'rank': None}
    assert history == [{'at': '2026-10-06T20:00:00Z', 'by': 'session', 'change': 'new'}]
    jobs = {job['handle']: job for job in board['jobs']}
    assert jobs['j3']['project'] == {'handle': 'p1', 'name': 'Secrets management', 'phase': 'build', 'closedHow': None}
    assert jobs['j3']['after'] == [{'handle': 'j2', 'open': True, 'owner': 'guns'}]
    assert (jobs['j3']['held'], jobs['j2']['held'], jobs['j1']['held']) == (True, False, False)
    assert (jobs['j4']['project'], jobs['j4']['after'], jobs['j4']['held']) == (None, [], False)
    run(tmp_path, capsys, 'job', 'j2', 'done')
    jobs = {job['handle']: job for job in json.loads(run(tmp_path, capsys, 'board', '--json'))['jobs']}
    assert (jobs['j3']['after'], jobs['j3']['held']) == ([{'handle': 'j2', 'open': False, 'owner': 'guns'}], False)


def test_board_json_with_no_projects_carries_an_empty_list(tmp_path, capsys):
    crew(tmp_path)
    assert json.loads(run(tmp_path, capsys, 'board', '--json'))['projects'] == []


def test_text_board_has_a_line_per_open_project(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    run(tmp_path, capsys, 'project', 'new', 'Vault', '--start', '2026-10-01')
    run(tmp_path, capsys, 'project', 'p2', 'drop')
    lines = run(tmp_path, capsys, 'board').splitlines()
    block = lines[lines.index('Projects:'):]
    assert block[1] == '  p1 Secrets management 33% (1/3) at risk, due 2026-12-01 (ISO audit), lead guns'
    assert not any('Vault' in line for line in lines)  # closed: the text board keeps open projects alone


def test_jobs_tags_project_and_held(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    lines = {line.split()[0]: line for line in run(tmp_path, capsys, 'jobs', '--all').splitlines()}
    assert lines['j3'].endswith('; p1 build; held: after j2)')
    assert lines['j2'].endswith('; p1 design)')
    assert 'p1' not in lines['j4']
    run(tmp_path, capsys, 'project', 'p1', 'drop')
    lines = {line.split()[0]: line for line in run(tmp_path, capsys, 'jobs', '--all').splitlines()}
    assert lines['j2'].endswith('; p1 (dropped) design)')


def test_here_json_jobs_carry_project_and_held(tmp_path, capsys):
    linked_setting(tmp_path, capsys)
    assert sessions.run_here(tmp_path, ships(tmp_path), NOW, state_of=alive, as_json=True) == 0
    [job] = json.loads(said(capsys))['jobs']
    assert (job['handle'], job['project']['handle'], job['held']) == ('j3', 'p1', True)


# -- Final review ------------------------------------------------------------------------------------------------------

def test_a_loop_through_a_closed_job_is_no_loop(tmp_path, capsys):
    crew(tmp_path)
    for title in ('One', 'Two', 'Three'):
        new_task(tmp_path, capsys, title)
    run(tmp_path, capsys, 'job', 'j2', '--after', 'j1')
    run(tmp_path, capsys, 'job', 'j3', '--after', 'j2')
    run(tmp_path, capsys, 'job', 'j2', 'done')
    assert run(tmp_path, capsys, 'job', 'j1', '--after', 'j3') == 'j1 comes after j3.'


def test_a_project_reopens_under_a_new_name_when_its_own_is_taken(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys, name='Vault')
    run(tmp_path, capsys, 'project', 'p1', 'done')
    new_project(tmp_path, capsys, name='Vault')
    out = run(tmp_path, capsys, 'project', 'p1', 'reopen', code=2)
    assert 'p2' in out and 'project p1 reopen --name' in out
    assert run(tmp_path, capsys, 'project', 'p1', 'reopen', '--name', 'Vault phase 1') == (
        'p1 Vault phase 1 is open again.')
    assert 'p1 is open' in run(tmp_path, capsys, 'project', 'p1', 'reopen', '--name', 'Other', code=2)
    assert 'takes no other change' in run(tmp_path, capsys, 'project', 'p2', 'done', '--name', 'X', code=2)
    conn = stored(tmp_path)
    assert [row['change'] for row in store.project_history(conn, 1)] == [
        'new', 'done', 'reopened', 'name Vault -> Vault phase 1']
    conn.close()


def test_a_kept_next_job_drops_at_the_first_write_after_its_hold_ends(tmp_path, capsys):
    crew(tmp_path)
    run(tmp_path, capsys, 'status', '--next', 'VLAN')  # j1, guns's next list
    new_task(tmp_path, capsys, 'Firewall rule', env=ships(tmp_path))  # j2
    run(tmp_path, capsys, 'job', 'j2', '--after', 'j1', env=ships(tmp_path))
    assert 'j1 kept: j2 comes after it.' in run(tmp_path, capsys, 'status', '--next', 'Other')
    assert 'j1 kept: j2 comes after it.' in run(tmp_path, capsys, 'status', '--next', 'Other')  # still held
    run(tmp_path, capsys, 'job', 'j2', 'done', env=ships(tmp_path))
    assert 'kept' not in run(tmp_path, capsys, 'status', '--next', 'Other')
    conn = stored(tmp_path)
    assert (store.job(conn, 1)['closed_how'], store.history(conn, 1)[-1]['note']) == ('dropped', 'off the next list')
    conn.close()


def test_naming_the_same_lead_under_another_of_its_ids_changes_nothing(tmp_path, capsys):
    crew(tmp_path)
    new_project(tmp_path, capsys)
    conn = store.connect(project(tmp_path) / sessions.DATABASE)
    store.begin_write(conn)
    key = store.key_of(conn, SID_A)
    conn.execute('UPDATE sessions SET conversation_id = ? WHERE id = ?', (SID_D, key))  # guns's row, under its
    conn.execute('INSERT INTO former_ids (conversation_id, session, position) VALUES (?, ?, 0)', (SID_A, key))  # ids
    conn.execute('COMMIT')
    conn.close()
    as_coordinator(tmp_path)
    assert sessions.run_project(tmp_path, terrain(tmp_path), NOW, ['p1'], lead='guns', state_of=alive) == 0
    assert said(capsys) == 'p1: no change.'
    conn = stored(tmp_path)
    assert [row['change'] for row in store.project_history(conn, 1)] == ['new']
    conn.close()
