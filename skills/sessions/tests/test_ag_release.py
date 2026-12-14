"""`external release antigravity:<role>` (spec D2): the coordinator's, in its own window, on the user's word. The name
unbound, the row kept; its open jobs to the coordinator's backlog, its grant taken back; refused while one of its jobs
has started, unless --force. Every run on a temp project and a temp chat state folder; never ~/.gemini."""
import pytest

import sessions_ag
import sessions_day
import sessions_external as external
import sessions_files
from helpers import (NOW, SID_A, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me, project, request,
                     sessions, store, use_home)
from sessions_directory import OUTSIDE_VERBS

STAMP = '2026-10-06T20:00:00Z'
NAME = 'antigravity:orchestrator'
OTHER = 'antigravity:builder'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
CHAT_B = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'
ROW_A = 'ag-' + CHAT_A
ROW_B = 'ag-' + CHAT_B
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator, its day open), NAME and OTHER on the outside list,
    NAME joined by chat A; the user's home and the chat state folder temp ones, no install prefix file."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    opened(tmp_path)
    with sessions._writing(folder) as conn:
        for name in (NAME, OTHER):
            store.add_external(conn, name, STAMP)
    monkeypatch.setattr(sessions_ag, 'PREFIX_FILE', tmp_path / 'missing' / 'ag-command.json')
    assert join(tmp_path) == 0
    return folder


def opened(tmp_path, grants=None):
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants=grants or {})


def join(tmp_path, chat=CHAT_A):
    given = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': chat}
    return sessions.main(['ag', 'join', '--role', 'orchestrator'], given, NOW)


def env_of(tmp_path, **more):
    return {**me(tmp_path), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'), **more}


def coordinator_env(tmp_path):
    return env_of(tmp_path, CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID='102')


def release(tmp_path, name=NAME, force=False, env=None, chain=True):
    """run_release as main runs it: one write transaction, which a refusal commits as far as it got."""
    return sessions_files._in_scope(lambda: external.run_release(
        tmp_path, env or coordinator_env(tmp_path), NOW, name, force, state_of=alive,
        in_chain=lambda pid: chain and pid == 102))


def payload(folder, sid=ROW_A):
    with sessions._reading(folder) as conn:
        return next(each for each in store.read_sessions(conn) if each['sessionId'] == sid)


def open_ids(folder, sid):
    with sessions._reading(folder) as conn:
        return [row['id'] for row in conn.execute('SELECT id FROM jobs WHERE owner = ? AND closed_at IS NULL '
                                                  'ORDER BY id', (store.key_of(conn, sid),))]


def snapshot(folder):
    with sessions._reading(folder) as conn:
        return (store.read_sessions(conn), store.read_coordinator(conn),
                [tuple(row) for row in conn.execute('SELECT * FROM jobs ORDER BY id')])


def ag_job(folder, title, current=False):
    with sessions._writing(folder) as conn:
        return store.new_job(conn, store.key_of(conn, ROW_A), title, 'intake', STAMP, 'command', current)


def rewrite_row(folder, **fields):
    """The AG row's payload with these fields, as its own write would leave it."""
    with sessions._writing(folder) as conn:
        store.write_session(conn, {**payload(folder), **fields}, STAMP)


def ag_grant(tasks='j1'):
    return {'name': NAME, 'count': 1, 'tasks': tasks, 'granted': '2026-10-06T19:30:00Z', 'pid': None,
            'procStart': None}


# -- who may -----------------------------------------------------------------------------------------------------------

def test_release_coordinator_only(board, tmp_path, capsys):
    before = snapshot(board)
    with pytest.raises(sessions.Refusal) as refused:  # guns, not the coordinator
        release(tmp_path, env=env_of(tmp_path))
    assert str(refused.value) == external.ADMIN_ONLY
    with pytest.raises(sessions.Refusal) as refused:  # the coordinator's id, outside its process chain
        release(tmp_path, chain=False)
    assert str(refused.value) == external.ADMIN_ONLY
    assert 'release' in external.ADMIN_ONLY
    capsys.readouterr()
    assert cli(tmp_path, 'external', 'release', NAME, ANTIGRAVITY_CONVERSATION_ID=CHAT_A) == 2  # the D3 gate
    assert OUTSIDE_VERBS in capsys.readouterr().out
    assert snapshot(board) == before


def test_release_parses_force(board, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(external, 'run_release', lambda root, env, now, name, force, **given: seen.append(
        (name, force)) or 0)
    assert cli(tmp_path, 'external', 'release', NAME, '--force', **coordinator_env(tmp_path)) == 0
    assert cli(tmp_path, 'external', 'release', NAME, **coordinator_env(tmp_path)) == 0
    assert seen == [(NAME, True), (NAME, False)]
    assert cli(tmp_path, 'external', 'add', OTHER, '--force', **coordinator_env(tmp_path)) == 2  # release's only


# -- what it does ------------------------------------------------------------------------------------------------------

def test_release_unbinds_keeps_row(board, tmp_path, capsys):
    capsys.readouterr()
    assert release(tmp_path) == 0
    out = capsys.readouterr().out
    assert out.startswith(f'Released {NAME}') and '\n' not in out.strip()
    assert external.RELEASE_NO_JOBS in out and external.RELEASE_NO_GRANT in out
    row = payload(board)
    assert row['name'] is None and row['sessionId'] == ROW_A
    with sessions._reading(board) as conn:
        assert NAME in store.externals(conn)
    found = sessions.build_directory(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive)
    assert found.antigravity == []
    assert join(tmp_path, chat=CHAT_B) == 0  # a new chat takes the role
    assert payload(board, ROW_B)['name'] == NAME and payload(board)['name'] is None


def test_release_moves_jobs_and_grant(board, tmp_path, capsys):
    """Handover, queued and own jobs move, ranked after the coordinator's; the AG row's current job set aside, the
    coordinator's stays current. Order guard: the name clear (it rewrites the backlog) before the move, else the
    handover job comes back under the AG row."""
    opened(tmp_path, grants={ROW_A: ag_grant()})  # first: a record written with no queue drops the queued jobs
    with sessions._writing(board) as conn:
        own = store.new_job(conn, store.key_of(conn, SID_C), 'Pace the day', 'intake', STAMP, 'command', True)
    rewrite_row(board, backlog=[request(SID_A, 'guns', job='Fit the gun')])
    assert sessions.run_queue(tmp_path, coordinator_env(tmp_path), NOW, NAME, job='Paint the hull',
                              state_of=alive, work=True) == 0
    current = ag_job(board, 'Test the gun', current=True)
    moved = open_ids(board, ROW_A)
    assert len(moved) == 3 and current in moved
    capsys.readouterr()
    assert release(tmp_path, force=True) == 0  # its current job counts as started (3a review M1)
    out = capsys.readouterr().out
    assert all(f'j{number}' in out for number in moved) and external.RELEASE_GRANT in out
    assert open_ids(board, ROW_A) == []
    assert open_ids(board, SID_C) == sorted([own, *moved])
    with sessions._reading(board) as conn:
        jobs = {row['id']: row for row in store.open_jobs(conn, store.key_of(conn, SID_C))}
    assert jobs[own]['current'] == 1 and jobs[current]['current'] == 0 and jobs[current]['set_aside'] == STAMP
    coordinator = sessions.load_coordinator(board)
    assert ROW_A not in coordinator.data['grants']
    assert [item['job'] for item in coordinator.data['queue'][SID_C]['items']] == ['Paint the hull']
    found = sessions.build_directory(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive)
    assert [row for row in sessions_day._working(coordinator, found, None, NOW) if row.session_id == ROW_A] == []


def test_release_removes_the_rows_pending_plan_items(board, tmp_path, capsys):
    """Ledger M-T14-1 (ruling: remove): a pending plan item of the released row names jobs it no longer owns: removed,
    said as a taken-back grant's items are; another session's item stays."""
    number = ag_job(board, 'Test the gun')
    item = {'id': 'p1', 'sessionId': ROW_A, 'name': NAME, 'count': 1, 'tasks': f'j{number}', 'state': 'pending',
            'at': STAMP, 'pid': None, 'procStart': None}
    kept = {**item, 'id': 'p2', 'sessionId': SID_A, 'name': 'guns', 'tasks': 'Fit the gun'}
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, plan=[item, kept], planLast=2)
    capsys.readouterr()
    assert release(tmp_path) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1:] == [f'p1 (j{number}) removed from the plan: `plan add` to resume.']
    assert [each['id'] for each in sessions.load_coordinator(board).data['plan']] == ['p2']


def test_release_marks_a_pending_item_of_closed_jobs_done(board, tmp_path, capsys):
    """Re-review C3: no grant, nothing removed: a pending item whose jobs are all closed is still written done."""
    number = ag_job(board, 'Test the gun')
    with sessions._writing(board) as conn:
        store.close_job(conn, number, 'done', STAMP, 'command')
    item = {'id': 'p1', 'sessionId': ROW_A, 'name': NAME, 'count': 1, 'tasks': f'j{number}', 'state': 'pending',
            'at': STAMP, 'pid': None, 'procStart': None}
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, plan=[item], planLast=1)
    assert release(tmp_path) == 0
    assert [(each['id'], each['state']) for each in sessions.load_coordinator(board).data['plan']] == [('p1', 'done')]


@pytest.mark.parametrize('task', ['Fit the gun', 'j{id}'])
def test_release_refuses_running_job(board, tmp_path, capsys, task):
    number = ag_job(board, 'Fit the gun')
    waiting = ag_job(board, 'Paint the hull')
    start = {'day': DAY['id'], 'task': task.format(id=number), 'at': '2026-10-06T19:00:00Z', 'by': 'command',
             'grant': None}
    rewrite_row(board, starts=[start])
    before = snapshot(board)
    with pytest.raises(sessions.Refusal) as refused:
        release(tmp_path)
    assert str(refused.value) == external.RELEASE_RUNNING.format(name=NAME, id=number)
    assert '--force' in str(refused.value) and '\n' not in str(refused.value)
    assert snapshot(board) == before
    capsys.readouterr()
    assert release(tmp_path, force=True) == 0
    assert f'j{number}' in capsys.readouterr().out
    assert open_ids(board, ROW_A) == [] and {number, waiting} <= set(open_ids(board, SID_C))
    kept = payload(board)
    assert kept['name'] is None and [each['task'] for each in kept['starts']] == [start['task']]


def test_release_after_ag_go_refuses_without_force(board, tmp_path, capsys):
    """3a review M1: the start `ag go` writes, and the current job it makes, count as started."""
    number = ag_job(board, 'Fit the gun')
    opened(tmp_path, grants={ROW_A: ag_grant(f'j{number}')})
    given = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'ANTIGRAVITY_CONVERSATION_ID': CHAT_A}
    assert sessions.main(['ag', 'go', '--entry', f'j{number}'], given, NOW) == 0
    before = snapshot(board)
    with pytest.raises(sessions.Refusal) as refused:
        release(tmp_path)
    assert str(refused.value) == external.RELEASE_RUNNING.format(name=NAME, id=number)
    assert snapshot(board) == before
    rewrite_row(board, starts=[])  # no start row: the current job alone still counts
    with pytest.raises(sessions.Refusal) as refused:
        release(tmp_path)
    assert str(refused.value) == external.RELEASE_RUNNING.format(name=NAME, id=number)
    capsys.readouterr()
    assert release(tmp_path, force=True) == 0
    assert f'j{number}' in capsys.readouterr().out


@pytest.mark.parametrize('name', ['guns', OTHER, 'antigravity:nobody', ''])
def test_release_not_bound(board, tmp_path, name):
    """A Claude session's name, an outside name no chat joined, an unknown one, none: one line, nothing written."""
    before = snapshot(board)
    with pytest.raises(sessions.Refusal) as refused:
        release(tmp_path, name=name)
    text = str(refused.value)
    assert text == external.NOT_BOUND.format(name=name or 'Nothing') and '\n' not in text
    assert snapshot(board) == before


def remove(tmp_path, name=NAME):
    return sessions_files._in_scope(lambda: external.run_external(
        tmp_path, coordinator_env(tmp_path), NOW, 'remove', name, state_of=alive, in_chain=lambda pid: pid == 102))


def test_remove_refuses_a_bound_name(board, tmp_path, capsys):
    """N2 (final review): removing a bound name left a working row that files nothing; refused until released."""
    before = snapshot(board)
    with pytest.raises(sessions.Refusal) as refused:
        remove(tmp_path)
    assert str(refused.value) == external.REMOVE_BOUND.format(name=NAME)
    assert snapshot(board) == before
    with sessions._reading(board) as conn:
        assert NAME in store.externals(conn)
    assert release(tmp_path) == 0
    capsys.readouterr()
    assert remove(tmp_path) == 0 and capsys.readouterr().out.startswith(f'Removed {NAME}')
    assert remove(tmp_path, OTHER) == 0  # a name no chat holds: removed as before
