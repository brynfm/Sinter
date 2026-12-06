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
from helpers import NOW, SID_C, START, coordinated, coordinator_file, crew, project, store, use_home
from outside_cases import fake_tree, pi_env

ROLE = 'mapper'
NAME = 'pi:mapper'
OLD = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
NEW = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'
FORK = 'fork-' + 'f' * 70  # past 61 characters: its row id is the hashed form, as the hook's mark names it
EARLIER = '5d6e7f80-1a2b-4c3d-8e9f-0a1b2c3d4e5f'
STAMP = '2026-10-06T19:10:00Z'
SEEN = '2026-10-06T19:30:00Z'  # the old session's last hook call
ENDED = '2026-10-06T19:40:00Z'  # its shutdown, after it
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANTED = '2026-10-06T19:20:00Z'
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
    """R2-m8: the grant, today's starts, the current job and the other open jobs move with the name; an earlier day's
    start stays: clearance neither resets nor leaks (the started job's go again spends nothing)."""
    with sessions._writing(board) as conn:
        key = store.key_of(conn, row(OLD))
        started = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', False)
        waiting = store.new_job(conn, key, 'Map the deck', 'intake', STAMP, 'command', False)
    opened(tmp_path, grants={row(OLD): {'name': NAME, 'count': 3, 'tasks': 'three jobs', 'granted': GRANTED,
                                        'pid': None, 'procStart': None}})
    assert pi(tmp_path, 'go', '--entry', f'j{started}', chat=OLD) == 0
    yesterday = {'day': '2026-10-05T09:00:00Z', 'task': 'Old work', 'at': '2026-10-05T10:00:00Z', 'by': 'grant',
                 'grant': '2026-10-05T09:30:00Z'}
    old = payload(board, OLD)
    with sessions._writing(board) as conn:
        store.write_session(conn, {**old, 'starts': [yesterday, *old['starts']]}, STAMP)
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    coordinator = sessions.load_coordinator(board)
    assert sessions_coordination.grant_for(coordinator, row(OLD), None) is None
    grant = sessions_coordination.grant_for(coordinator, row(NEW), None)
    assert grant is not None and (grant.count, grant.granted, grant.name) == (3, GRANTED, NAME)
    files = sessions_files.load_session_files(board)
    assert [(each.task, each.by, each.grant, each.day) for each in files[row(NEW)].starts] == [
        ('Map the hull', 'grant', GRANTED, DAY['id'])]
    assert payload(board, OLD)['starts'] == [yesterday]
    assert sessions_coordination.clearance(grant, files[row(NEW)].starts) == 2
    with sessions._reading(board) as conn:
        new_key, old_key = store.key_of(conn, row(NEW)), store.key_of(conn, row(OLD))
        assert store.current_job(conn, new_key)['id'] == started
        assert sorted(job['id'] for job in store.open_jobs(conn, new_key)) == [started, waiting]
        assert store.open_jobs(conn, old_key) == []
    capsys.readouterr()
    assert pi(tmp_path, 'go', '--entry', f'j{started}') == 0  # the new session goes on: no second start
    assert capsys.readouterr().out == 'Go (already started: Map the hull).\n'
    assert len(payload(board, NEW)['starts']) == 1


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
