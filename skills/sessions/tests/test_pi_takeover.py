"""Successor takeover (j353 spec D3 [I4, R2-I1, R2-m8], plan T4c, R5, ruling T4c-a): a joined Pi session that ended
with a successor mark (its old runtime's `session_shutdown`: /new, fork, resume) hands its name, open jobs, grant,
today's starts and current job to the session the mark names, which joins once; no mark (a CLI --fork with the
original still open) -> BOUND as before. The mark is modelled as the state entry the hook `end` writes (T7). Pi's
tree is a fake path (no git): the git forms live in test_pi_session_verbs.py."""
import json
import os
from pathlib import Path

import pytest

import outside_hook_core as core
import sessions
import sessions_coordination
import sessions_files
import sessions_outside_rows as outside_rows
import sessions_pi_session
from helpers import NOW, SID_A, SID_C, START, coordinated, coordinator_file, crew, project, read_coordinator, store, \
    use_home
from outside_cases import fake_tree, pi_env

ROLE = 'mapper'
NAME = 'pi:mapper'
OLD = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
NEW = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'
FORK = 'fork-' + 'f' * 70  # past 61 characters: its row id is the hashed form, as the hook's mark names it
EARLIER = '5d6e7f80-1a2b-4c3d-8e9f-0a1b2c3d4e5f'
CLAUDE = '0b1c2d3e-4f50-4617-8293-a4b5c6d7e8f9'  # a Claude conversation id
STAMP = '2026-10-06T19:10:00Z'
SEEN = '2026-10-06T19:30:00Z'  # the old session's last hook call
ENDED = '2026-10-06T19:40:00Z'  # its shutdown, after it
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANTED = '2026-10-05T15:00:00Z'  # given the day before: a day roll carried it, its stamp kept
GRANT = {'name': NAME, 'count': 3, 'tasks': 'three jobs', 'granted': GRANTED, 'pid': None, 'procStart': None}
BOUND_TEXT = 'pi:mapper is bound to another Pi session.'


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Acme coordinated (its day open), `pi:mapper` on its outside list, session OLD joined as it; every state folder
    a temp one (conftest: SINTER_PI_STATE); make_tree without git."""
    monkeypatch.setenv('SINTER_AG_STATE', str(tmp_path / 'ag-state'))
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(tmp_path / 'pi-agent'))
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    opened(tmp_path)
    with sessions._writing(folder) as conn:
        store.add_external(conn, NAME, STAMP)
    prefix = tmp_path / 'skill' / 'pi-command.json'
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    monkeypatch.setattr(sessions_pi_session, 'PREFIX_FILE', prefix)
    monkeypatch.setattr(sessions_pi_session, 'make_tree', fake_tree)
    assert pi(tmp_path, 'join', '--role', ROLE, chat=OLD) == 0
    return folder


def opened(tmp_path, grants=None):
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants=grants or {})


def pi(tmp_path, *argv, chat=NEW):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
           'PI_CODING_AGENT_DIR': str(tmp_path / 'pi-agent'), **pi_env(chat)}
    return sessions.main(['pi', 'session', *argv], env, NOW)


def row(chat):
    return core.row_id(chat, core.PI_PREFIX)  # the hook's rule: the mark names the successor's row so


def state_folder():
    return Path(os.environ['SINTER_PI_STATE'])


def state_path(chat):
    return core.state_file(state_folder(), row(chat))


def state(chat):
    return json.loads(state_path(chat).read_text(encoding='utf-8'))


def mark(chat=OLD, successor=NEW, seen=SEEN, ended=ENDED):
    """What the old runtime's hook `end` writes at its shutdown (spec D3): the successor's row id and endedAt, after
    its last seenAt."""
    data = {**state(chat), core.KEY_SEEN_AT: seen, core.KEY_SUCCESSOR: row(successor), core.KEY_ENDED_AT: ended}
    state_path(chat).write_text(json.dumps(data), encoding='utf-8')


def named(folder, chat):
    with sessions._reading(folder) as conn:
        found = conn.execute('SELECT name FROM sessions WHERE conversation_id = ?', (row(chat),)).fetchone()
    return found['name'] if found is not None else None


def payload(folder, chat):
    with sessions._reading(folder) as conn:
        return next((each for each in store.read_sessions(conn) if each['sessionId'] == row(chat)), None)


def test_new_session_takes_over_after_shutdown_mark(board, tmp_path, capsys):
    """/new: the old runtime's shutdown marked the new session; its one join takes the name over."""
    capsys.readouterr()
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert capsys.readouterr().out.startswith("You joined this project's board as pi:mapper")
    assert named(board, NEW) == NAME and named(board, OLD) is None
    assert payload(board, OLD) is not None  # the old row stays, for its jobs' history


def test_takeover_moves_the_status_line(board, tmp_path):
    """B-M5: the role's status line (what it does, its question on the user) moves with the name; the old row, now
    unlisted, keeps none."""
    assert pi(tmp_path, 'status', '--doing', 'Mapping the coast', chat=OLD) == 0
    assert pi(tmp_path, 'status', '--stuck', 'which API?', '--on', 'user', chat=OLD) == 0
    before = payload(board, OLD)['status']
    assert before['stuck'] == 'which API?' and before['doing'] == 'Mapping the coast'
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert payload(board, NEW)['status'] == before and payload(board, OLD)['status'] is None


def test_takeover_repoints_a_session_stuck_on_the_old_row(board, tmp_path):
    """Re-review Outside scope 1: a Claude session's status --on the old Pi row (and its wait, which the line pairs
    with: wait --done clears a line on the wait's row) names the new row after the takeover; others untouched."""
    waiting = {'on': NAME, 'onId': row(OLD), 'job': 'needs the map', 'then': 'draw it', 'since': STAMP}
    status = {'doing': 'Routes', 'next': [], 'stuck': 'needs the map', 'stuckOn': row(OLD), 'at': STAMP}
    with sessions._writing(board) as conn:
        store.write_session(conn, {**sessions_files._payload(None, CLAUDE), 'name': 'guns', 'cwd': str(board),
                                   'status': status, 'waiting': waiting, 'updatedAt': STAMP}, STAMP)
        store.write_session(conn, {**sessions_files._payload(None, EARLIER), 'name': 'ships', 'cwd': str(board),
                                   'status': {**status, 'stuckOn': 'user'}, 'updatedAt': STAMP}, STAMP)
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions._reading(board) as conn:
        found = {each['sessionId']: each for each in store.read_sessions(conn)}
        on_session = conn.execute('SELECT conversation_id FROM sessions WHERE id = (SELECT on_session FROM waits '
                                  'JOIN sessions ON sessions.id = waits.session WHERE conversation_id = ?)',
                                  (CLAUDE,)).fetchone()['conversation_id']
    assert found[CLAUDE]['status']['stuckOn'] == row(NEW) and found[CLAUDE]['waiting']['onId'] == row(NEW)
    assert on_session == row(NEW) and found[EARLIER]['status']['stuckOn'] == 'user'


def test_fork_takes_over_after_mark(board, tmp_path):
    """Pi's own /fork (the old runtime ends): the mark names the fork's row id, the hashed form past 61 characters."""
    assert row(FORK) != 'pi-' + FORK and len(row(FORK)) == 64
    mark(successor=FORK)
    assert pi(tmp_path, 'join', '--role', ROLE, chat=FORK) == 0
    assert named(board, FORK) == NAME and named(board, OLD) is None


def test_resume_takes_over_after_mark(board, tmp_path):
    """/resume into a session with a row already (it ran here before, unnamed now): the mark names it; that row takes
    the name, no second row made."""
    with sessions._writing(board) as conn:
        store.write_session(conn, {**sessions_files._payload(None, row(EARLIER)), 'cwd': str(board),
                                   'updatedAt': STAMP}, STAMP)
        before = store.key_of(conn, row(EARLIER))
    mark(successor=EARLIER)
    assert pi(tmp_path, 'join', '--role', ROLE, chat=EARLIER) == 0
    assert named(board, EARLIER) == NAME and named(board, OLD) is None
    with sessions._reading(board) as conn:
        assert store.key_of(conn, row(EARLIER)) == before
        assert conn.execute("SELECT COUNT(*) FROM sessions WHERE conversation_id LIKE 'pi-%'").fetchone()[0] == 2


def test_cli_fork_with_original_open_bound(board, tmp_path, capsys):
    """`pi --fork` from the CLI while the original runs on: no shutdown, no mark -> BOUND, as before. A mark naming
    another session, or the old session seen after its end (resumed since), is no takeover either."""
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE, chat=FORK) == 2
    assert BOUND_TEXT in capsys.readouterr().out
    mark(successor=NEW)
    assert pi(tmp_path, 'join', '--role', ROLE, chat=FORK) == 2
    assert BOUND_TEXT in capsys.readouterr().out
    mark(successor=FORK, seen='2026-10-06T19:50:00Z')
    assert pi(tmp_path, 'join', '--role', ROLE, chat=FORK) == 2
    assert BOUND_TEXT in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, FORK) is None
    assert state(OLD)['bound']['name'] == NAME and 'bound' not in state(FORK)


def test_takeover_moves_grant_starts_current_job(board, tmp_path, capsys):
    """R2-m8, review I1: the grant, today's starts, every start under the grant's stamp whatever its day (a roll
    carries the grant unchanged), the current job and the other open jobs move with the name; an earlier day's start
    under another grant stays: clearance neither resets nor leaks (the started job's go again spends nothing)."""
    with sessions._writing(board) as conn:
        key = store.key_of(conn, row(OLD))
        started = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', False)
        waiting = store.new_job(conn, key, 'Map the deck', 'intake', STAMP, 'command', False)
    opened(tmp_path, grants={row(OLD): GRANT})
    assert pi(tmp_path, 'go', '--entry', f'j{started}', chat=OLD) == 0
    yesterday = {'day': '2026-10-05T09:00:00Z', 'task': 'Old work', 'at': '2026-10-05T10:00:00Z', 'by': 'grant',
                 'grant': '2026-10-05T09:30:00Z'}  # another grant's, gone at the roll
    carried = {'day': '2026-10-05T09:00:00Z', 'task': 'Map the keel', 'at': '2026-10-05T16:00:00Z', 'by': 'grant',
               'grant': GRANTED}  # the carried grant's, made the day before
    old = payload(board, OLD)
    with sessions._writing(board) as conn:
        store.write_session(conn, {**old, 'starts': [yesterday, carried, *old['starts']]}, STAMP)
    before = sessions_coordination.clearance(
        sessions_coordination.grant_for(sessions.load_coordinator(board), row(OLD), None),
        sessions_files.load_session_files(board)[row(OLD)].starts)
    assert before == 1
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    coordinator = sessions.load_coordinator(board)
    assert sessions_coordination.grant_for(coordinator, row(OLD), None) is None
    grant = sessions_coordination.grant_for(coordinator, row(NEW), None)
    assert grant is not None and (grant.count, grant.granted, grant.name) == (3, GRANTED, NAME)
    files = sessions_files.load_session_files(board)
    assert [(each.task, each.by, each.grant, each.day) for each in files[row(NEW)].starts] == [
        ('Map the keel', 'grant', GRANTED, '2026-10-05T09:00:00Z'), ('Map the hull', 'grant', GRANTED, DAY['id'])]
    assert payload(board, OLD)['starts'] == [yesterday]
    assert sessions_coordination.clearance(grant, files[row(NEW)].starts) == before
    with sessions._reading(board) as conn:
        new_key, old_key = store.key_of(conn, row(NEW)), store.key_of(conn, row(OLD))
        assert store.current_job(conn, new_key)['id'] == started
        assert sorted(job['id'] for job in store.open_jobs(conn, new_key)) == [started, waiting]
        assert store.open_jobs(conn, old_key) == []
    capsys.readouterr()
    assert pi(tmp_path, 'go', '--entry', f'j{started}') == 0  # the new session goes on: no second start
    assert capsys.readouterr().out == 'Go (already started: Map the hull).\n'
    assert len(payload(board, NEW)['starts']) == 2


def test_takeover_rewrites_bound_and_deletes_wake(board, tmp_path):
    """R5, ruling T4c-a: the old row's `bound` removed and the new row's written, each under the core lock; the old
    row's wake file (outside_hook_core.wake_file, spec D4's path) deleted."""
    tree = str(fake_tree(board, ROLE))
    assert state(OLD)['bound'] == {'name': NAME, 'tree': tree}
    wake = core.wake_file(row(OLD), state_folder())
    assert wake == state_folder() / 'sessions' / f'pi-{OLD}.wake'
    wake.write_text('', encoding='utf-8')
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert 'bound' not in state(OLD) and state(OLD)['successor'] == f'pi-{NEW}'
    assert state(NEW)['bound'] == {'name': NAME, 'tree': tree}
    assert not wake.exists()


def test_takeover_refused_on_a_locked_old_state_changes_nothing(board, tmp_path, capsys, monkeypatch):
    """T1b-M1, fail closed: the old row's state lock held -> refused; the name, jobs, `bound`s and wake file stay."""
    with sessions._writing(board) as conn:
        number = store.new_job(conn, store.key_of(conn, row(OLD)), 'Map the hull', 'intake', STAMP, 'command', True)
    wake = core.wake_file(row(OLD), state_folder())
    wake.write_text('', encoding='utf-8')
    mark()
    core.lock_file(state_path(OLD)).write_text('', encoding='utf-8')
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'stays locked' in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None
    assert state(OLD)['bound']['name'] == NAME and 'bound' not in state(NEW) and wake.exists()
    with sessions._reading(board) as conn:
        assert store.current_job(conn, store.key_of(conn, row(OLD)))['id'] == number


def test_takeover_when_end_and_last_hook_share_a_second(board, tmp_path):
    """Review M2, D1: hook `end` may stamp seenAt and endedAt in one write: equal stamps still take over."""
    mark(seen=ENDED)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert named(board, NEW) == NAME and named(board, OLD) is None


def test_takeover_refused_on_a_locked_new_state_restores_holder_bound(board, tmp_path, capsys, monkeypatch):
    """Review M2: the caller's own `bound` refused (its state lock held) after the holder's was removed -> the holder's
    `bound` put back; the name, the jobs and the wake file stay."""
    held = state(OLD)['bound']
    wake = core.wake_file(row(OLD), state_folder())
    wake.write_text('', encoding='utf-8')
    mark()
    core.lock_file(state_path(NEW)).write_text('', encoding='utf-8')
    monkeypatch.setattr(outside_rows, 'STATE_LOCK_WAIT_S', 0.05)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'stays locked' in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None
    assert state(OLD)['bound'] == held and 'bound' not in state(NEW) and wake.exists()


def test_mark_in_another_projects_state_bound(board, tmp_path, capsys):
    """Review M2: the old row's state, mark and all, written for another project -> no takeover, BOUND."""
    mark()
    state_path(OLD).write_text(json.dumps({**state(OLD), core.KEY_PROJECT: str(tmp_path / 'elsewhere')}),
                               encoding='utf-8')
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert BOUND_TEXT in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None


def test_claude_row_holding_a_role_name_is_never_taken_over(board, tmp_path, capsys):
    """Review M3: only a Pi row is taken over. A Claude row named `pi:mapper`, a mark-shaped file where row_state reads
    a non-Pi id: refused, one line, no traceback."""
    old = payload(board, OLD)
    with sessions._writing(board) as conn:
        store.write_session(conn, {**old, 'name': None, 'updatedAt': STAMP}, STAMP)
        store.write_session(conn, {**sessions_files._payload(None, CLAUDE), 'name': NAME, 'cwd': str(board),
                                   'updatedAt': STAMP}, STAMP)
    chats = state_folder() / 'chats'
    chats.mkdir(parents=True, exist_ok=True)
    (chats / f'{CLAUDE}.json').write_text(json.dumps({
        core.KEY_PROJECT: state(OLD)[core.KEY_PROJECT], core.KEY_SEEN_AT: SEEN, core.KEY_SUCCESSOR: row(NEW),
        core.KEY_ENDED_AT: ENDED}), encoding='utf-8')
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    out = capsys.readouterr().out
    assert out.startswith(BOUND_TEXT) and out.count('\n') == 1 and 'Traceback' not in out
    assert named(board, NEW) is None
    with sessions._reading(board) as conn:
        assert conn.execute('SELECT name FROM sessions WHERE conversation_id = ?', (CLAUDE,)).fetchone()['name'] == NAME


@pytest.mark.parametrize('seen, ended', [('2026-10-06T19:30:00', ENDED), (SEEN, 'at shutdown')])
def test_damaged_stamp_refuses_takeover(board, tmp_path, capsys, seen, ended):
    """Review M4, fail closed: a seenAt or endedAt that does not read as a moment (no offset, not a stamp) -> BOUND."""
    mark(seen=seen, ended=ended)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert BOUND_TEXT in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None


def test_old_session_seen_before_unbind_keeps_role(board, tmp_path, capsys, monkeypatch):
    """Review M5: the old session resumed between the join's check and the holder's `bound` removal (its hook stamps
    seenAt past endedAt): the mark checked again under the state lock -> BOUND, the transaction rolled back."""
    with sessions._writing(board) as conn:
        number = store.new_job(conn, store.key_of(conn, row(OLD)), 'Map the hull', 'intake', STAMP, 'command', True)
    mark()
    reown = store.reown_open_jobs

    def resumed(*args, **kwargs):
        state_path(OLD).write_text(json.dumps({**state(OLD), core.KEY_SEEN_AT: '2026-10-06T19:50:00Z'}),
                                   encoding='utf-8')
        return reown(*args, **kwargs)

    monkeypatch.setattr(store, 'reown_open_jobs', resumed)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert BOUND_TEXT in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None
    assert state(OLD)['bound']['name'] == NAME and 'bound' not in state(NEW)
    with sessions._reading(board) as conn:
        assert store.current_job(conn, store.key_of(conn, row(OLD)))['id'] == number


def test_takeover_rekeys_coordinator_plan_items(board, tmp_path):
    """Review M6, as merge: the coordinator's plan items for the old row name the new one (advance finds its row);
    another row's items stay."""
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, plan=[
        {'id': 'p1', 'name': NAME, 'sessionId': row(OLD), 'state': 'pending', 'tasks': 'Map the hull'},
        {'id': 'p2', 'name': 'guns', 'sessionId': SID_A, 'state': 'pending', 'tasks': 'Load the guns'}])
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert [(item['id'], item['sessionId'], item['name']) for item in read_coordinator(tmp_path)['plan']] == [
        ('p1', row(NEW), NAME), ('p2', SID_A, 'guns')]


def test_takeover_refused_when_queue_rebuild_drops_a_job(board, tmp_path, capsys, monkeypatch):
    """Review M7 (carried decision 6, as merge): writing the coordinator back keeps every open queued job; one lost ->
    refused, the transaction rolled back."""
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={row(OLD): GRANT}, queue={
        SID_A: {'name': 'guns', 'items': [{'id': 50, 'job': 'Load the guns', 'text': '', 'queued': STAMP}]}})
    write = store.write_coordinator
    monkeypatch.setattr(store, 'write_coordinator', lambda conn, data, stamp: write(conn, {**data, 'queue': {}}, stamp))
    mark()
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'j50' in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None
    with sessions._reading(board) as conn:
        assert store.job(conn, 50)['closed_at'] is None
