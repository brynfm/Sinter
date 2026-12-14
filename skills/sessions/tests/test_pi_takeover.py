"""Successor takeover (j353 spec D3 [I4, R2-I1, R2-m8], plan T4c, R5, ruling T4c-a): a joined Pi session that ended
with a successor mark (its old runtime's `session_shutdown`: /new, fork, resume) hands its name, open jobs, grant,
today's starts and current job to the session the mark names, which joins once; no mark (a CLI --fork with the
original still open) -> BOUND as before. The mark is modelled as the state entry the hook `end` writes (T7). Stage 2
spec D5: a role whose every listed Pi process is gone (a crash, a closed terminal) taken over too; process_state
scripted per pid, never a real check. Pi's tree is a fake path (no git): the git forms live in
test_pi_session_verbs.py."""
import json
import os
import sys
import threading
import types
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_high_water as high_water_reader
import outside_hook_process
import sessions
import sessions_high_water as high_water
import sessions_coordination
import sessions_day
import sessions_files
import sessions_fold
import sessions_outside_rows as outside_rows
import sessions_outside_takeover as takeover
import sessions_pi_session
from helpers import NOW, SID_A, SID_C, START, coordinated, coordinator_file, crew, project, read_coordinator, store, \
    use_home
from outside_cases import fake_tree, go_env, pi_env
from outside_hook_process import State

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
GONE_TEXT = 'or when its Pi process has ended (a crash or a closed terminal): join again then.'  # stage 2 D5
THIRD = '7e6d5c4b-3a29-4180-9f8e-7d6c5b4a3928'  # a third Pi session, racing NEW for the role
AG_ROW = 'ag-1c2d3e4f-5a6b-4c7d-8e9f-a0b1c2d3e4f5'
PID_OLD, PID_SECOND, PID_NEW, PID_THIRD = 4101, 4102, 4201, 4301  # scripted pids: never a real process check
HERE, THERE = 'pid:[4026531836]', 'pid:[4026532999]'  # this joiner's pid view (scripted), another one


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
    return sessions.main(['pi', 'session', *argv], go_env(env, NOW) if argv[0] == 'go' else env, NOW)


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


@pytest.fixture
def processes(monkeypatch):
    """outside_hook_process.process_state scripted per pid: `script` maps a pid to a State, or an exception it raises;
    `calls` records each (pid, start) asked. A pid left unscripted fails the test: never a real check (a real pid
    here may be any process)."""
    scripted = types.SimpleNamespace(script={}, calls=[])

    def process_state(pid, start):
        scripted.calls.append((pid, start))
        outcome = scripted.script[pid]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(outside_hook_process, 'process_state', process_state)
    yield scripted
    assert {pid for pid, _ in scripted.calls} <= set(scripted.script), scripted.calls


def listed(chat, *entries):
    """The row's `processes` as the hook writes them (stage 2 spec D4): (pid, start) each, no view (an earlier
    hook's), or (pid, start, view)."""
    data = {**state(chat), core.KEY_PROCESSES: [
        {core.PROCESS_PID: each[0], core.PROCESS_START: each[1], **({core.PROCESS_VIEW: each[2]} if each[2:] else {})}
        for each in entries]}
    state_path(chat).write_text(json.dumps(data), encoding='utf-8')


def shut_down(chat=OLD):
    """What hook `end` writes for a session_shutdown with no target (a quit, a reload): endedAt, no successor."""
    data = {key: value for key, value in state(chat).items() if key != core.KEY_SUCCESSOR}
    state_path(chat).write_text(json.dumps({**data, core.KEY_SEEN_AT: SEEN, core.KEY_ENDED_AT: ENDED}),
                                encoding='utf-8')


def freed(how, processes):
    """The old row made takeable: its shutdown's successor mark (spec D3), or every Pi process it listed gone (stage 2
    spec D5: a crash, a closed terminal; no shutdown ran)."""
    if how == 'successor mark':
        mark()
    else:
        listed(OLD, (PID_OLD, 11), (PID_SECOND, 12))
        processes.script.update({PID_OLD: State.GONE, PID_SECOND: State.GONE})


def join_refused(board, tmp_path, capsys):
    """NEW's join refused BOUND, its text naming the gone-process way out; OLD keeps the name and its `bound`."""
    held = state(OLD)['bound']
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    out = capsys.readouterr().out
    assert out.startswith(BOUND_TEXT) and GONE_TEXT in out, out
    assert named(board, OLD) == NAME and named(board, NEW) is None
    assert state(OLD)['bound'] == held and 'bound' not in state(NEW)


def test_new_session_takes_over_after_shutdown_mark(board, tmp_path, capsys):
    """/new: the old runtime's shutdown marked the new session; its one join takes the name over."""
    capsys.readouterr()
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert capsys.readouterr().out.startswith("You joined this project's board as pi:mapper")
    assert named(board, NEW) == NAME and named(board, OLD) is None
    assert payload(board, OLD) is not None  # the old row stays, for its jobs' history


def test_takeover_of_a_current_job_holding_folds_lists_them(board, tmp_path, capsys):
    """Ledger M-T9-4: the holder's current job current again under the new row: its pickup lines said at the join,
    as a Claude row's make-current says them."""
    with sessions._writing(board) as conn:
        key = store.key_of(conn, row(OLD))
        old = store.new_job(conn, key, 'Map the deck', 'intake', STAMP, 'command', False, text='Deck text.')
        new = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', True)
        sessions_fold.apply_replaces(conn, new, [old], key, False, STAMP)
        said = sessions_fold.pickup(conn, new)
    assert said == [f'folded: j{old} Map the deck -- Deck text.. Separate work? sessions.py job j{old} --unfold.']
    mark()
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-len(said):] == said


def test_takeover_with_no_holder_current_job_says_no_pickup(board, tmp_path, capsys):
    """Re-review C4: the holder had no current job: the new row's own current job is not from the takeover, no
    pickup said."""
    with sessions._writing(board) as conn:
        key = store.party(conn, row(NEW), None)
        old = store.new_job(conn, key, 'Map the deck', 'intake', STAMP, 'command', False, text='Deck text.')
        new = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', True)
        sessions_fold.apply_replaces(conn, new, [old], key, False, STAMP)
    mark()
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert 'folded: ' not in capsys.readouterr().out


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


@pytest.mark.parametrize('how', ['successor mark', 'processes gone'])
def test_takeover_moves_grant_starts_current_job(board, tmp_path, capsys, processes, how):
    """R2-m8, review I1: the grant, today's starts, every start under the grant's stamp whatever its day (a roll
    carries the grant unchanged), the current job and the other open jobs move with the name; an earlier day's start
    under another grant stays: clearance neither resets nor leaks (the started job's go again spends nothing). The
    same for a role whose Pi processes are all gone (stage 2 D5)."""
    with sessions._writing(board) as conn:
        key = store.key_of(conn, row(OLD))
        started = store.new_job(conn, key, 'Map the hull', 'intake', STAMP, 'command', False)
        waiting = store.new_job(conn, key, 'Map the deck', 'intake', STAMP, 'command', False)
    opened(tmp_path, grants={row(OLD): GRANT})
    processes.script[os.getpid()] = State.RUNNING  # go_env's synthetic extension is live until freed() below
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
    freed(how, processes)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    coordinator = sessions.load_coordinator(board)
    assert sessions_coordination.grant_for(coordinator, row(OLD), None) is None
    grant = sessions_coordination.grant_for(coordinator, row(NEW), None)
    assert grant is not None and (grant.count, grant.granted, grant.name) == (3, GRANTED, NAME)
    files = sessions_files.load_session_files(board)
    assert [(each.task, each.by, each.grant, each.day) for each in files[row(NEW)].starts] == [
        ('Map the keel', 'grant', GRANTED, '2026-10-05T09:00:00Z'), ('Map the hull', 'grant', GRANTED, DAY['id'])]
    assert payload(board, OLD)['starts'] == [yesterday]
    assert payload(board, NEW)['starts'][1]['piJob'] == started
    assert files[row(NEW)].starts[1].pi_job == started
    assert sessions_files._payload(files[row(NEW)], row(NEW))['starts'][1]['piJob'] == started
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


@pytest.mark.parametrize('handover', [False, True])
@pytest.mark.parametrize('same_job', [False, True])
def test_pi_carried_grant_keeps_both_charges(board, tmp_path, capsys, handover, same_job):
    with sessions._writing(board) as conn:
        owner = store.key_of(conn, row(OLD))
        first, second, third = [store.new_job(conn, owner, title, 'intake', STAMP, 'command', False)
                                for title in ('First', 'Second', 'Third')]
    previous = {**DAY, 'id': '2026-10-05T09:00:00Z'}
    grants = {row(OLD): {**GRANT, 'count': 2}}
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=previous, grants=grants)
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), **pi_env(OLD)}
    then = NOW - timedelta(days=1)
    assert sessions.main(['pi', 'session', 'go', '--entry', f'j{first}'], go_env(env, then), then) == 0
    opened(tmp_path, grants=sessions_day._carried_grants(board, grants))
    if handover:
        mark()
        assert pi(tmp_path, 'join', '--role', ROLE) == 0
    chat, current = (NEW if handover else OLD), (first if same_job else second)
    capsys.readouterr()
    assert pi(tmp_path, 'go', '--entry', f'j{current}', chat=chat) == 0
    assert 'last one cleared' in capsys.readouterr().out
    assert pi(tmp_path, 'go', '--entry', f'j{third}', chat=chat) == sessions.STOP
    starts = sessions_files.load_session_files(board)[row(chat)].starts
    assert [(s.day, s.pi_job) for s in starts] == [(previous['id'], first), (DAY['id'], current)]
    grant = sessions_coordination.grant_for(sessions.load_coordinator(board), row(chat), None)
    assert sessions_coordination.clearance(grant, starts) == 0
    assert pi(tmp_path, 'go', '--entry', f'j{current}', chat=chat) == 0
    assert 'already started' in capsys.readouterr().out and len(payload(board, chat)['starts']) == 2
    if handover:
        mark(NEW, OLD)
        assert pi(tmp_path, 'join', '--role', ROLE, chat=OLD) == 0
        restored = sessions_files.load_session_files(board)[row(OLD)].starts
        assert restored == starts and all(s.grant == GRANTED for s in restored)
        assert pi(tmp_path, 'go', '--entry', f'j{current}', chat=OLD) == 0
        assert pi(tmp_path, 'go', '--entry', f'j{third}', chat=OLD) == sessions.STOP
        assert sessions_files.load_session_files(board)[row(OLD)].starts == restored


@pytest.mark.parametrize('when, count', [('before', 2), ('after', 2), ('after', 1), ('rename', 1)])
def test_pi_handover_pins_legacy_start(board, tmp_path, capsys, when, count):
    def add(chat):
        with sessions._writing(board) as conn:
            if store.key_of(conn, row(chat)) is None:
                store.write_session(conn, {'sessionId': row(chat)}, STAMP)
            return store.new_job(conn, store.key_of(conn, row(chat)), 'Same', 'intake', STAMP, 'command', False)

    first = add(OLD)
    opened(tmp_path, grants={row(OLD): {**GRANT, 'count': count}})
    assert pi(tmp_path, 'go', '--entry', f'j{first}', chat=OLD) == 0
    old = payload(board, OLD)
    assert old['starts'][0].pop('piJob') == first
    with sessions._writing(board) as conn:
        store.write_session(conn, old, STAMP)
    sibling = add(NEW) if when == 'before' else None
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    if when == 'after':
        sibling = add(NEW)
    if when == 'rename':
        with sessions._writing(board) as conn:
            conn.execute("UPDATE jobs SET title = 'Renamed' WHERE id = ?", (first,))
    else:
        assert sibling is not None
        assert pi(tmp_path, 'done', f'j{sibling}') == 2
        with sessions._reading(board) as conn:
            binding = core.binding_in(conn, row(NEW), core.PI_HARNESS)
            assert (f'job:{sibling}', 'new') in core.pending_in(conn, binding, row(NEW), NOW)
    capsys.readouterr()
    assert pi(tmp_path, 'go', '--entry', f'j{first}') == 0
    starts = sessions_files.load_session_files(board)[row(NEW)].starts
    grant = sessions_coordination.grant_for(sessions.load_coordinator(board), row(NEW), None)
    assert sessions_coordination.clearance(grant, starts) == count - 1
    assert payload(board, NEW)['starts'] == [{**old['starts'][0], 'piJob': first}]
    title = 'Renamed' if when == 'rename' else 'Same'
    assert f'already started: {title}' in capsys.readouterr().out


@pytest.mark.parametrize('duplicate', [True, False])
def test_pi_legacy_start_before_transfer(board, tmp_path, capsys, duplicate):
    with sessions._writing(board) as conn:
        owner = store.key_of(conn, row(OLD))
        first = store.new_job(conn, owner, 'Same', 'intake', STAMP, 'command', False)
        sibling = store.new_job(conn, owner, 'Same' if duplicate else 'Other', 'intake', STAMP, 'command', False)
    opened(tmp_path, grants={row(OLD): GRANT})
    assert pi(tmp_path, 'go', '--entry', f'j{first}', chat=OLD) == 0
    old = payload(board, OLD)
    old['starts'][0].pop('piJob')
    with sessions._writing(board) as conn:
        store.write_session(conn, old, STAMP)
    if duplicate:
        assert pi(tmp_path, 'done', f'j{first}', chat=OLD) == 0
    assert pi(tmp_path, 'done', f'j{sibling}', chat=OLD) == 2
    mark()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert payload(board, NEW)['starts'][0]['piJob'] == (0 if duplicate else first)
    assert pi(tmp_path, 'done', f'j{sibling}') == 2
    with sessions._reading(board) as conn:
        binding = core.binding_in(conn, row(NEW), core.PI_HARNESS)
        assert (f'job:{sibling}', 'new') in core.pending_in(conn, binding, row(NEW), NOW)
    if not duplicate:
        capsys.readouterr()
        assert pi(tmp_path, 'go', '--entry', f'j{first}') == 0
        assert 'already started' in capsys.readouterr().out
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


def test_takeover_when_end_and_last_hook_share_a_second(board, tmp_path):
    """Review M2, D1: hook `end` may stamp seenAt and endedAt in one write: equal stamps still take over."""
    mark(seen=ENDED)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert named(board, NEW) == NAME and named(board, OLD) is None


def test_takeover_inherits_level(board, tmp_path, capsys):
    """j325 T14 (rev 2.5 N5): the successor takes the holder's high-water level with the role, inside join's write
    transaction; an inherit that cannot be written refuses the join and moves nothing."""
    high_water.raise_to(row(OLD), 'personal', 'test-raise', NOW)
    mark()
    known = high_water_reader.ROOT / high_water_reader.KNOWN
    for each in known.iterdir():
        each.unlink()
    known.rmdir()
    known.write_bytes(b'')  # no marker can be written: the inherit fails
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'could not be written' in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None and state(OLD)['bound']['name'] == NAME
    assert not (high_water_reader.ROOT / f'{row(NEW)}.json').exists()
    known.unlink()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert named(board, NEW) == NAME and high_water_reader.read_level(row(NEW)) == 'personal'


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

    def write_then_drop(conn, *args, **kwargs):  # a rebuild that loses j50 (spec W: the real one never closes)
        write(conn, *args, **kwargs)
        store.close_job(conn, 50, 'dropped', STAMP, 'command')
    monkeypatch.setattr(store, 'write_coordinator', write_then_drop)
    mark()
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert 'j50' in capsys.readouterr().out
    assert named(board, OLD) == NAME and named(board, NEW) is None
    with sessions._reading(board) as conn:
        assert store.job(conn, 50)['closed_at'] is None


# -- stage 2 spec D5: a role whose Pi processes are all gone ----------------------------------------------------------


def test_takeover_gone_predicates(processes):
    """D5 on a ChatState: gone needs a non-empty list read, each entry GONE; may_take = a mark naming the caller, or
    no live mark naming another row and gone."""
    processes.script.update({PID_OLD: State.GONE, PID_SECOND: State.GONE, PID_NEW: State.RUNNING})

    def chat(listed_processes, successor=None, ended=None):
        return outside_rows.ChatState('acme', SEEN, False, successor=successor, ended_at=ended,
                                      processes=listed_processes)

    here = outside_hook_process.pid_view()
    assert takeover.gone(chat(((PID_OLD, 1, here), (PID_SECOND, None, here))))
    assert (PID_OLD, 1) in processes.calls and (PID_SECOND, None) in processes.calls  # each with its start
    assert not takeover.gone(chat(((PID_OLD, 1, here), (PID_NEW, 2, here))))
    assert not takeover.gone(chat(())) and not takeover.gone(chat(None))
    ended = ((PID_OLD, 1, here),)
    assert takeover.may_take(chat(ended), row(NEW))
    assert takeover.may_take(chat(((PID_NEW, 2, here),), successor=row(NEW), ended=ENDED), row(NEW))  # its mark (D3)
    assert not takeover.may_take(chat(ended, successor=row(EARLIER), ended=ENDED), row(NEW))  # left for EARLIER
    assert takeover.may_take(chat(ended, successor=row(EARLIER), ended='2026-10-06T19:00:00Z'), row(NEW))  # resumed
    assert not takeover.may_take(chat(((PID_NEW, 2, here),)), row(NEW))


def test_takeover_gone_only_in_this_pid_view(processes, monkeypatch):
    """Final review I2: a pid from another pid view counts as running (a container, a sandbox, WSL beside Windows on
    one state folder): never read GONE from here, never checked. No view (an earlier hook's entry): unknown on Linux,
    where pid views exist; elsewhere (Windows, macOS) checked as before."""
    processes.script[PID_OLD] = State.GONE
    monkeypatch.setattr(outside_hook_process, 'pid_view', lambda: HERE)

    def gone(*entries):
        return takeover.gone(outside_rows.ChatState('acme', SEEN, False, processes=entries))

    assert not gone((PID_OLD, 1, THERE)) and processes.calls == []
    assert not gone((PID_OLD, 1, HERE), (PID_OLD, 1, THERE))
    assert gone((PID_OLD, 1, HERE))
    monkeypatch.setattr(sys, 'platform', 'win32')
    assert gone((PID_OLD, 1, None))
    monkeypatch.setattr(sys, 'platform', 'darwin')
    assert gone((PID_OLD, 1, None))
    monkeypatch.setattr(sys, 'platform', 'linux')
    processes.calls.clear()
    assert not gone((PID_OLD, 1, None)) and not gone((PID_OLD, 1, HERE), (PID_OLD, 1, None))
    assert gone((PID_OLD, 1, HERE))


def test_takeover_gone_refused_for_another_pid_view(board, tmp_path, capsys, processes, monkeypatch):
    """I2 through the join: the old row's process listed from another pid view, GONE as a check here would read it ->
    BOUND, its pid never checked; listed in this view -> taken over."""
    monkeypatch.setattr(outside_hook_process, 'pid_view', lambda: HERE)
    listed(OLD, (PID_OLD, 11, THERE))
    processes.script[PID_OLD] = State.GONE
    join_refused(board, tmp_path, capsys)
    assert processes.calls == []
    listed(OLD, (PID_OLD, 11, HERE))
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert named(board, NEW) == NAME and named(board, OLD) is None


def test_takeover_gone_rewrites_bound_and_deletes_wake(board, tmp_path, capsys, processes):
    """D5: every Pi process the old row listed gone, no shutdown mark: the next join takes the role over; the old
    row's `bound` removed, the new row's written, the old wake file deleted."""
    tree = str(fake_tree(board, ROLE))
    wake = core.wake_file(row(OLD), state_folder())
    wake.write_text('', encoding='utf-8')
    freed('processes gone', processes)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert capsys.readouterr().out.startswith("You joined this project's board as pi:mapper")
    assert named(board, NEW) == NAME and named(board, OLD) is None
    assert 'bound' not in state(OLD) and state(NEW)['bound'] == {'name': NAME, 'tree': tree}
    assert not wake.exists()
    assert {(PID_OLD, 11), (PID_SECOND, 12)} <= set(processes.calls)


@pytest.mark.parametrize('listed_as', [
    {PID_OLD: State.RUNNING},
    {PID_OLD: State.UNVERIFIED},
    {PID_OLD: OSError('access denied')},  # a check that fails: alive
    {PID_OLD: State.GONE, PID_SECOND: State.RUNNING},
    {PID_OLD: State.GONE, PID_SECOND: State.UNVERIFIED},
], ids=['running', 'unverified', 'check fails', 'one of two gone', 'gone and unverified'])
def test_takeover_gone_refused_while_a_process_may_live(board, tmp_path, capsys, processes, listed_as):
    """C1: the role moves only when every listed process reads GONE; RUNNING, UNVERIFIED or a failed check -> BOUND."""
    listed(OLD, *((pid, 20 + index) for index, pid in enumerate(listed_as)))
    processes.script.update(listed_as)
    join_refused(board, tmp_path, capsys)


@pytest.mark.parametrize('written', [
    None, [], [{core.PROCESS_PID: True, core.PROCESS_START: 1}], {core.PROCESS_PID: PID_OLD, core.PROCESS_START: 11},
    [{core.PROCESS_PID: PID_OLD, core.PROCESS_START: 11}, 'junk']],
    ids=['absent', 'empty', 'bool pid', 'no list', 'one entry malformed'])
def test_takeover_gone_refused_on_unreadable_processes(board, tmp_path, capsys, processes, written):
    """C1, M3: no `processes` (an old extension, a row from before this stage), an empty list, a malformed one ->
    BOUND, even beside an entry that would read GONE; no process checked."""
    if written is not None:
        state_path(OLD).write_text(json.dumps({**state(OLD), core.KEY_PROCESSES: written}), encoding='utf-8')
    processes.script[PID_OLD] = State.GONE
    join_refused(board, tmp_path, capsys)
    assert processes.calls == []


def test_takeover_gone_after_a_clean_end(board, tmp_path, processes):
    """D5: a shutdown naming no successor (a quit), then its process gone: the next join takes over. A clean end has
    no rule of its own (C1): the gone process frees the role."""
    shut_down()
    listed(OLD, (PID_OLD, 11))
    processes.script[PID_OLD] = State.GONE
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    assert named(board, NEW) == NAME and named(board, OLD) is None


def test_takeover_gone_refused_after_shutdown_without_target_running(board, tmp_path, capsys, processes):
    """C1, review focus 1: Pi emits session_shutdown with no target and lives on (a reload, a switch without one): an
    end mark alone never frees the role while its process runs."""
    shut_down()
    listed(OLD, (PID_OLD, 11))
    processes.script[PID_OLD] = State.RUNNING
    join_refused(board, tmp_path, capsys)


def test_takeover_gone_refused_when_marked_for_another_row(board, tmp_path, capsys, processes):
    """D5: the old runtime's shutdown named another successor, its process gone since: a third session's join BOUND;
    the named one still takes the role over."""
    mark(successor=EARLIER)
    listed(OLD, (PID_OLD, 11))
    processes.script[PID_OLD] = State.GONE
    join_refused(board, tmp_path, capsys)
    assert pi(tmp_path, 'join', '--role', ROLE, chat=EARLIER) == 0
    assert named(board, EARLIER) == NAME and named(board, OLD) is None


@pytest.mark.parametrize('how', ['process back', 'state rewritten'])
def test_takeover_gone_rechecked_under_the_lock(board, tmp_path, capsys, monkeypatch, processes, how):
    """D5: GONE at the join's checks, then by take_over's check under the core lock a listed process RUNNING, or the
    state rewritten (a new Pi process on the session listed) -> BOUND, the transaction rolled back: the name, jobs,
    grant and both `bound`s stay."""
    with sessions._writing(board) as conn:
        number = store.new_job(conn, store.key_of(conn, row(OLD)), 'Map the hull', 'intake', STAMP, 'command', True)
    opened(tmp_path, grants={row(OLD): GRANT})
    listed(OLD, (PID_OLD, 11))
    processes.script.update({PID_OLD: State.GONE, PID_THIRD: State.RUNNING})
    reown, reached = store.reown_open_jobs, []

    def alive_again(*args, **kwargs):
        reached.append(how)
        if how == 'process back':
            processes.script[PID_OLD] = State.RUNNING
        else:
            listed(OLD, (PID_OLD, 11), (PID_THIRD, 31))
        return reown(*args, **kwargs)

    monkeypatch.setattr(store, 'reown_open_jobs', alive_again)
    join_refused(board, tmp_path, capsys)
    assert reached == [how]  # refused by the check under the lock, inside take_over
    coordinator = sessions.load_coordinator(board)
    assert sessions_coordination.grant_for(coordinator, row(OLD), None) is not None
    assert sessions_coordination.grant_for(coordinator, row(NEW), None) is None
    with sessions._reading(board) as conn:
        assert store.current_job(conn, store.key_of(conn, row(OLD)))['id'] == number


def test_takeover_gone_two_joins_race(board, tmp_path, monkeypatch, processes):
    """D5 races: two sessions join one gone role at once; the role's join lock serialises them: never two in make_tree
    at once (T5-m1: without the lock the in-transaction re-check alone still leaves one winner), exactly one bound,
    the other refused (exit 2: JOIN_BUSY while waiting, or BOUND on the winner's live process). Its text unchecked:
    sessions.main redirects the process's stdout, so two threads in it mix theirs; both restored after."""
    listed(OLD, (PID_OLD, 11))
    for chat, pid in ((NEW, PID_NEW), (THIRD, PID_THIRD)):
        pi_env(chat)  # its state file, as its extension's first event writes it
        listed(chat, (pid, pid + 1))
    processes.script.update({PID_OLD: State.GONE, PID_NEW: State.RUNNING, PID_THIRD: State.RUNNING})
    guard, inside, most, second = threading.Lock(), [0], [0], threading.Event()

    def overlapping_tree(project, role, made=None):
        """A slow git: waits (1 s at most) for the other join to enter make_tree too, so an overlap is seen
        whatever the timing; the lock keeps it out, so the wait runs out."""
        with guard:
            inside[0] += 1
            most[0] = max(most[0], inside[0])
            if inside[0] > 1:
                second.set()
        second.wait(timeout=1.0)
        try:
            return fake_tree(project, role, made)
        finally:
            with guard:
                inside[0] -= 1

    monkeypatch.setattr(sessions_pi_session, 'make_tree', overlapping_tree)
    barrier, codes = threading.Barrier(2), {}

    def join(chat):
        barrier.wait(timeout=30)
        codes[chat] = pi(tmp_path, 'join', '--role', ROLE, chat=chat)

    threads = [threading.Thread(target=join, args=(chat,)) for chat in (NEW, THIRD)]
    monkeypatch.setattr(sys, 'stdout', sys.stdout)
    monkeypatch.setattr(sys, 'stderr', sys.stderr)
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert most[0] == 1, 'two joins in make_tree at once: the role join lock did not hold'
    assert sorted(codes.values()) == [0, 2], codes
    winner, loser = (NEW, THIRD) if codes[NEW] == 0 else (THIRD, NEW)
    assert (named(board, winner), named(board, loser), named(board, OLD)) == (NAME, None, None)
    assert state(winner)['bound']['name'] == NAME and 'bound' not in state(loser) and 'bound' not in state(OLD)


def test_takeover_gone_refused_for_an_antigravity_row(board, tmp_path, capsys, processes):
    """D5 is Pi's only (review M3): an Antigravity row holding the name, a state where row_state reads it listing a
    gone process -> BOUND, no process checked."""
    old = payload(board, OLD)
    with sessions._writing(board) as conn:
        store.write_session(conn, {**old, 'name': None, 'updatedAt': STAMP}, STAMP)
        store.write_session(conn, {**sessions_files._payload(None, AG_ROW), 'name': NAME, 'cwd': str(board),
                                   'updatedAt': STAMP}, STAMP)
    chats = state_folder() / 'chats'
    chats.mkdir(parents=True, exist_ok=True)
    (chats / f'{AG_ROW}.json').write_text(json.dumps({
        core.KEY_PROJECT: state(OLD)[core.KEY_PROJECT], core.KEY_SEEN_AT: SEEN,
        core.KEY_PROCESSES: [{core.PROCESS_PID: PID_OLD, core.PROCESS_START: 11}]}), encoding='utf-8')
    processes.script[PID_OLD] = State.GONE
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    out = capsys.readouterr().out
    assert out.startswith(BOUND_TEXT) and GONE_TEXT in out and named(board, NEW) is None, out
    assert processes.calls == []
