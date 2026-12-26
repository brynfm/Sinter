"""A joined outside session's working verbs (spec D3, D9): `ag status`, `ag inbox`, `ag go`, `ag done`, each case
over outside_cases' harness fixture (AG and Pi; the hook test each harness's own hook). Go answers by Claude go's own
decision (sessions_go.go_decision) on database facts; nothing here reads Claude's records."""
import importlib.util
import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

import outside_hook_core as core
import outside_hook_process as process
import sessions
import sessions_coordination
import sessions_external as external
import sessions_files
import sessions_fold
import sessions_go
import sessions_outside
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me,
                     patch_all, project, request, store, triaged, use_home)
from sessions_base import LINE_MAX, TEXT_MAX
from sessions_mode import AUTONOMOUS
from outside_cases import AG_CASE, CASES, go_env, harness  # noqa: F401 -- the fixture

STAMP = '2026-10-06T20:00:00Z'
ROLE = 'orchestrator'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANTED = '2026-10-06T19:30:00Z'
ESC = chr(27)
EMPTY_TASKS = 'one job (jobs list empty)'


@pytest.fixture
def board(harness, tmp_path, monkeypatch):
    """Acme: guns, ships, terrain running (terrain the coordinator, its day open), the harness's name on the outside
    list; the install prefix file a temp one; home and the chat state folder temp ones."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    opened(tmp_path)
    with sessions._writing(folder) as conn:
        store.add_external(conn, harness.name(ROLE), STAMP)
    prefix = tmp_path / 'skill' / harness.harness.prefix_file.name
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    harness.use_prefix(monkeypatch, prefix)
    return folder


@pytest.fixture
def joined(harness, board, tmp_path, capsys):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    capsys.readouterr()
    return board


def opened(tmp_path, day=DAY, grants=None, **fields):
    """The coordinator's record; each Claude session triaged (j478 T: the Claude side of go parity is not triage)."""
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=day, grants=grants or {},
                     **{'triage': triaged(), **fields})


def ag_env(harness, tmp_path):
    return {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
            **harness.env(CHAT_A)}


def ag(harness, tmp_path, *argv):
    env = ag_env(harness, tmp_path)
    return sessions.main(harness.argv(*argv), go_env(env, NOW) if argv[0] == 'go' else env, NOW)


def coordinator_env(tmp_path):
    return {**me(tmp_path, sid=SID_C, pid=102), 'SINTER_AG_STATE': str(tmp_path / 'ag-state')}


def ag_job(harness, folder, title, text=''):
    with sessions._writing(folder) as conn:
        return store.new_job(conn, store.key_of(conn, harness.row(CHAT_A)), title, 'intake', STAMP, 'command', False,
                             text=text)


def ag_grant(harness, count, tasks=EMPTY_TASKS):
    return {'name': harness.name(ROLE), 'count': count, 'tasks': tasks, 'granted': GRANTED, 'pid': None,
            'procStart': None}


def claude_grant(count, tasks=EMPTY_TASKS):
    return {'name': 'guns', 'count': count, 'tasks': tasks, 'granted': GRANTED, 'pid': 100,
            'procStart': str(START + 100)}


def payload(harness, folder, sid=None):
    sid = sid or harness.row(CHAT_A)
    with sessions._reading(folder) as conn:
        return next(each for each in store.read_sessions(conn) if each['sessionId'] == sid)


def job_row(folder, number):
    with sessions._reading(folder) as conn:
        found = conn.execute('SELECT * FROM jobs WHERE id = ?', (number,)).fetchone()
    return dict(found)


def rewrite_row(harness, folder, **fields):
    with sessions._writing(folder) as conn:
        store.write_session(conn, {**payload(harness, folder), **fields}, STAMP)


def note_file(tmp_path, text):
    path = project(tmp_path) / 'note.txt'
    path.write_text(text, encoding='utf-8')
    return str(path)


# -- every verb needs a name ------------------------------------------------------------------------------------------

def test_verbs_refuse_unjoined(harness, board, tmp_path, capsys):
    for argv in (['status', '--doing', 'x'], ['inbox'], ['go', '--entry', 'j1'], ['done', 'j1']):
        assert ag(harness, tmp_path, *argv) == 2
        assert harness.texts.not_joined in capsys.readouterr().out


# -- status -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('harness', [AG_CASE], ids=['antigravity'], indirect=True)
def test_ag_status_framed_capped(harness, joined, tmp_path, capsys):
    loud = f'{ESC}[31m' + 'x' * 500
    assert ag(harness, tmp_path, 'status', '--doing', loud) == 0
    doing = payload(harness, joined)['status']['doing']
    assert ESC not in doing and len(doing) <= LINE_MAX and doing.startswith('[31m')
    assert ag(harness, tmp_path, 'status', '--stuck', f'{ESC}[2J' + 'q' * 500, '--on', 'user') == 0
    status = payload(harness, joined)['status']
    assert status['doing'] == doing and ESC not in status['stuck'] and len(status['stuck']) <= LINE_MAX
    assert status['stuckOn'] == 'user'
    capsys.readouterr()
    for argv in (['board'], ['board', '--json'], []):
        assert cli(tmp_path, *argv, **me(tmp_path)) == 0
        out = capsys.readouterr().out
        assert ESC not in out and 'x' * (LINE_MAX + 1) not in out
        assert '(outside, unverified)' in out
    shown = json.loads(_board_json(tmp_path, capsys))[harness.board_key][0]['status']
    assert shown.startswith('(outside, unverified) "[31m') and 'stuck on user' in shown
    assert sessions.run_here(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive) == 0
    assert '1 waiting on you' in capsys.readouterr().out
    assert ag(harness, tmp_path, 'status', '--on', 'user') == 2  # --on alone
    assert ag(harness, tmp_path, 'status') == 2
    assert ag(harness, tmp_path, 'status', '--stuck', 'x', '--on', 'nobody') == 2


def _board_json(tmp_path, capsys):
    capsys.readouterr()
    assert cli(tmp_path, 'board', '--json', **me(tmp_path)) == 0
    return capsys.readouterr().out


# -- inbox ------------------------------------------------------------------------------------------------------------

def test_inbox_messages_then_jobs(harness, joined, tmp_path, capsys):
    with sessions._writing(joined) as conn:
        store.post_outbox(conn, harness.name(ROLE), SID_A, 'guns', 'Use the blue palette.', STAMP)
    assert sessions.run_queue(tmp_path, coordinator_env(tmp_path), NOW, harness.name(ROLE), job='Paint the hull',
                              text='Two coats.', state_of=alive, work=True) == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'inbox', '--peek') == 0
    peeked = capsys.readouterr().out
    assert ag(harness, tmp_path, 'inbox') == 0
    out = capsys.readouterr().out
    assert out == peeked
    message, job = out.index('Use the blue palette.'), out.index('Paint the hull')
    assert message < job
    assert external.frame_outbox('guns', 'Use the blue palette.') in out
    assert '  | Two coats.' in out and sessions_outside.WAITS in out
    assert ag(harness, tmp_path, 'inbox') == 0
    again = capsys.readouterr().out
    assert 'Use the blue palette.' not in again and 'Paint the hull' in again  # read once, jobs stay
    [number] = [row['id'] for row in _open_jobs(harness, joined)]
    assert sessions.run_grant(tmp_path, coordinator_env(tmp_path), NOW, harness.name(ROLE), 1, f'j{number}',
                              state_of=alive) == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'inbox') == 0
    assert f'{PREFIX} {harness.verb} go --entry j{number}' in capsys.readouterr().out


def _open_jobs(harness, folder):
    with sessions._reading(folder) as conn:
        return store.open_jobs(conn, store.key_of(conn, harness.row(CHAT_A)))


# -- go ---------------------------------------------------------------------------------------------------------------

def _claude_job(tmp_path, title):
    assert sessions.run_job(tmp_path, me(tmp_path), NOW, ['new', title]) == 0
    with sessions._reading(project(tmp_path)) as conn:
        return max(row['id'] for row in store.open_jobs(conn, store.key_of(conn, SID_A)))


def _put(folder, key, value):
    with sessions._writing(folder) as conn:
        store.set_setting(conn, key, value)


def _grants(harness, tmp_path, count, claude_tasks=EMPTY_TASKS, ag_tasks=EMPTY_TASKS, **fields):
    opened(tmp_path, grants={SID_A: claude_grant(count, claude_tasks),
                             harness.row(CHAT_A): ag_grant(harness, count, ag_tasks)}, **fields)


def _setting(harness, tmp_path, folder, state):
    """Both rows in `state`: guns's jobs (c1, c2) and the chat's (a1, a2); which job each goes for last, and how
    many go calls come first for each."""
    c1, c2 = _claude_job(tmp_path, 'Fit the gun'), _claude_job(tmp_path, 'Paint the gun')
    a1, a2 = ag_job(harness, folder, 'Map the hull'), ag_job(harness, folder, 'Test the hull')
    first = []
    if state == 'clearance left':
        _grants(harness, tmp_path, 2)
    elif state == 'used up':
        _grants(harness, tmp_path, 1)
        first = [c1, a1]
        c1, a1 = c2, a2
    elif state == 'day paused':
        _grants(harness, tmp_path, 2, day={**DAY, 'pausedUntil': '2026-10-07T00:00:00Z', 'pauseReason': 'usage'})
    elif state == 'parked':
        park = {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'waits for review'}
        _grants(harness, tmp_path, 2, parks={SID_A: park, harness.row(CHAT_A): park})
    elif state == 'grant naming another job':
        _grants(harness, tmp_path, 1, f'j{c2}', f'j{a2}')
    elif state == 'already started':
        _grants(harness, tmp_path, 2)
        first = [c1, a1]
    elif state == 'day not open':
        _grants(harness, tmp_path, 2, day=None)
    elif state == 'dropped project':
        running = lambda pid, start: sessions.State.RUNNING  # noqa: E731
        assert sessions.run_project(tmp_path, me(tmp_path), NOW, ['new', 'Vault'], state_of=running) == 0
        with sessions._writing(folder) as conn:
            for number in (c1, a1):
                store.link_job(conn, number, 1, None)
        assert sessions.run_project(tmp_path, me(tmp_path), NOW, ['p1', 'drop'], state_of=running) == 0
    elif state == 'held job':
        assert sessions.run_job(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, ['new', 'VLAN']) == 0
        with sessions._reading(folder) as conn:
            target = max(row['id'] for row in store.open_jobs(conn, store.key_of(conn, SID_B)))
        with sessions._writing(folder) as conn:
            for number in (c1, a1):
                store.set_after(conn, number, [target])
    elif state == 'share spent':
        _grants(harness, tmp_path, 2)
        _put(folder, 'mode', AUTONOMOUS)
        _put(folder, 'share', 50)
        _put(folder, 'weekUsed', {'resetsAt': '2026-10-09T00:00:00Z', 'days': {'2026-10-06': 60.0}})
    return c1, a1, first


STATES = ['no grant', 'clearance left', 'used up', 'day paused', 'parked', 'grant naming another job',
          'already started', 'day not open', 'dropped project', 'held job', 'share spent']


@pytest.mark.parametrize('harness, state', [(CASES[at % 2], state) for at, state in enumerate(STATES)],
                         ids=[f'{CASES[at % 2].harness.key}-{state}' for at, state in enumerate(STATES)],
                         indirect=['harness'])
def test_go_matches_claude_go(harness, joined, tmp_path, capsys, monkeypatch, state):
    kinds = []
    real = sessions_go.go_decision

    def spied(*args, **kwargs):
        decision = real(*args, **kwargs)
        kinds.append(decision.kind)
        return decision

    monkeypatch.setattr(sessions_go, 'go_decision', spied)
    claude, chat, first = _setting(harness, tmp_path, joined, state)
    for number in first[:1]:
        assert sessions.run_go(tmp_path, me(tmp_path), NOW, None, f'j{number}', state_of=alive) == 0
    for number in first[1:]:
        assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    kinds.clear()
    claude_code = sessions.run_go(tmp_path, me(tmp_path), NOW, None, f'j{claude}', state_of=alive)
    patch_all(monkeypatch, 'build_directory', _no_records)
    capsys.readouterr()
    ag_code = ag(harness, tmp_path, 'go', '--entry', f'j{chat}')
    out = capsys.readouterr().out
    assert len(kinds) == 2 and kinds[0] == kinds[1], kinds
    assert (claude_code, ag_code) == ((0, 0) if kinds[0] in ('cleared', 'started') else (3, 3))
    assert 'coordinator is not running' not in out
    if state == 'no grant':
        assert out.strip() == harness.texts.not_cleared
    if state == 'held job':
        with sessions._reading(joined) as conn:
            owner = store.key_of(conn, SID_B)
            name = sessions_outside.owner_name(conn, joined, owner)
        assert name in ('ships', SID_B[:8]) and f'({name}, intake)' in out


def _no_records(*args, **kwargs):
    raise AssertionError('an ag verb read Claude records')


def _guard_claude_records(monkeypatch, env):
    """Leave only Pi's own PID probe available. No Claude reader, directory or other PID is permitted."""
    state = process.process_state
    for name in ('find_caller', 'load_records', 'process_state', 'build_directory'):
        patch_all(monkeypatch, name, _no_records)
    if env.get(core.PI_PID_ENV) == str(os.getpid()):
        def own_pid(pid, start):
            assert pid == os.getpid() and start is None
            return state(pid, start)

        monkeypatch.setattr(process, 'process_state', own_pid)


def test_go_records_start_and_current(harness, joined, tmp_path, capsys):
    number = ag_job(harness, joined, 'Map the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 3)})
    spent = {'day': '2026-10-05T09:00:00Z', 'task': 'Map the keel', 'at': '2026-10-05T10:00:00Z', 'by': 'grant',
             'grant': GRANTED, **({'piJob': 99} if harness.harness.key == 'pi' else {})}  # a grant a day roll carried
    with sessions._writing(joined) as conn:
        store.write_session(conn, {**payload(harness, joined), 'starts': [spent]}, '2026-10-05T10:00:00Z')
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    assert capsys.readouterr().out.startswith('Go: 1 more cleared after this one')
    [kept, start] = payload(harness, joined)['starts']
    assert kept['task'] == 'Map the keel'
    assert (start['task'], start['by'], start['grant'], start['day']) == ('Map the hull', 'grant', GRANTED, DAY['id'])
    assert start.get('piJob') == (number if harness.harness.key == 'pi' else None)
    assert payload(harness, joined)['status']['doing'] == 'Map the hull'
    coordinator = sessions.load_coordinator(joined)
    grant = sessions_coordination.grant_for(coordinator, harness.row(CHAT_A), None)
    starts = sessions_files.load_session_files(joined)[harness.row(CHAT_A)].starts
    assert sessions_coordination.clearance(grant, starts) == 1
    assert job_row(joined, number)['current'] == 1
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0  # again: spends nothing
    assert len(payload(harness, joined)['starts']) == 2


HALT = {'state': 'stop', 'at': STAMP, 'by': 'guns (aaaaaaaa)', 'session': SID_A, 'relayed': False, 'words': 'stop'}


@pytest.mark.parametrize('halt', [{**HALT, 'state': state} for state in ('stop', 'pause', 'wrap-up')]
                         + [{'state': 'unknown'}, 'no record'])
def test_the_users_halt_stops_go_whatever_is_cleared(harness, joined, tmp_path, capsys, halt):
    """j951: go, inbox, done's next line and the hook's work line, each with clearance left."""
    first, second = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Test the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 2, f'j{first}, j{second}')})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{first}') == 0
    before = payload(harness, joined)
    _put(joined, 'user_halt', halt)
    for number in (first, second):  # one under way stops too
        capsys.readouterr()
        assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == sessions.STOP
        assert capsys.readouterr().out.startswith('Stop: ')
    assert payload(harness, joined) == before
    assert ag(harness, tmp_path, 'inbox', '--peek') == 0
    out = capsys.readouterr().out
    assert out.startswith('Stop: ') and 'go --entry' not in out and 'carry on' not in out
    with sessions._reading(joined) as conn:
        bound = core.binding_in(conn, harness.row(CHAT_A), harness.harness.name_prefix)
        assert 'work' not in [kind for _, kind in core.pending_in(conn, bound, harness.row(CHAT_A), NOW)]
    assert ag(harness, tmp_path, 'done', f'j{first}') == 0
    out = capsys.readouterr().out
    assert 'Stop: ' in out and 'go --entry' not in out
    _put(joined, 'user_halt', {**HALT, 'state': None})  # resumed
    assert ag(harness, tmp_path, 'go', '--entry', f'j{second}') == 0


def test_a_halt_set_while_go_reads_stops_it(harness, joined, tmp_path, capsys, monkeypatch):
    number = ag_job(harness, joined, 'Map the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1)})
    before, decide = payload(harness, joined), sessions_go.go_decision

    def halted_meanwhile(*args):
        _put(joined, 'user_halt', HALT)
        return decide(*args)

    monkeypatch.setattr(sessions_go, 'go_decision', halted_meanwhile)
    capsys.readouterr()
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == sessions.STOP
    assert capsys.readouterr().out.startswith('Stop: stop since ')
    assert payload(harness, joined) == before and not job_row(joined, number)['current']


def test_go_refuses_another_rows_job(harness, joined, tmp_path, capsys):
    other = _claude_job(tmp_path, 'Fit the gun')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 2)})
    capsys.readouterr()
    assert ag(harness, tmp_path, 'go', '--entry', f'j{other}') == 2
    assert harness.texts.not_yours.format(id=other, name=harness.name(ROLE)) in capsys.readouterr().out
    assert ag(harness, tmp_path, 'go', '--entry', 'twelve') == 2


def test_go_line_names_next(harness, joined, tmp_path, capsys):
    first, second = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Test the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 2, f'j{first}, j{second}')})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{first}') == 0
    out = capsys.readouterr().out
    assert f'next: {PREFIX} {harness.verb} go --entry j{second}' in out and 'Think which' not in out


def test_go_needs_no_claude_records(harness, joined, tmp_path, capsys, monkeypatch):
    number = ag_job(harness, joined, 'Map the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1)})
    _guard_claude_records(monkeypatch, ag_env(harness, tmp_path))
    assert not (tmp_path / 'config' / 'sessions').exists()
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    assert capsys.readouterr().out.startswith('Go: this is the last one cleared.')


# -- done -------------------------------------------------------------------------------------------------------------

def test_done_own_started_job_only(harness, joined, tmp_path, capsys):
    other = _claude_job(tmp_path, 'Fit the gun')
    unstarted, started = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Test the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1, f'j{started}')})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{started}') == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'done', f'j{other}') == 2
    assert harness.texts.not_yours.format(id=other, name=harness.name(ROLE)) in capsys.readouterr().out
    assert ag(harness, tmp_path, 'done', f'j{unstarted}') == 2
    assert harness.texts.not_started.format(id=unstarted, prefix=PREFIX) in capsys.readouterr().out
    assert job_row(joined, other)['closed_at'] is None and job_row(joined, unstarted)['closed_at'] is None
    assert ag(harness, tmp_path, 'done', f'j{started}') == 0
    assert capsys.readouterr().out.startswith(f'Closed j{started}: Test the hull.')
    assert job_row(joined, started)['closed_how'] == 'done'
    assert ag(harness, tmp_path, 'done', f'j{started}') == 2  # closed: no open job of this row


def test_done_unfolds_what_folded_under_it(harness, joined, tmp_path, capsys):
    """j478 S: an outside done is no `job done`: the jobs folded under the closed one go back to the queue."""
    old, new = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Test the hull')
    with sessions._writing(joined) as conn:
        assert sessions_fold.apply_replaces(conn, new, [old], store.key_of(conn, harness.row(CHAT_A)), False,
                                            STAMP) == [f'j{old} folded under j{new}: Map the hull.']
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1, f'j{new}')})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{new}') == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'done', f'j{new}') == 0
    assert f'j{old} back in the queue (unfolded: j{new} closed by outside done).' in capsys.readouterr().out
    assert job_row(joined, old)['closed_at'] is None
    with sessions._reading(joined) as conn:
        assert sessions_fold.open_folds(conn) == {}
        assert store.history(conn, old)[-1]['note'] == f'unfolded: j{new} closed by outside done'


def test_go_on_a_job_holding_folds_lists_them(harness, joined, tmp_path, capsys):
    """Ledger M-T9-4: an outside go makes the job current and says its pickup lines, as a Claude row's go does."""
    old, new = ag_job(harness, joined, 'Map the hull', 'Hull text.'), ag_job(harness, joined, 'Test the hull')
    with sessions._writing(joined) as conn:
        sessions_fold.apply_replaces(conn, new, [old], store.key_of(conn, harness.row(CHAT_A)), False, STAMP)
        said = sessions_fold.pickup(conn, new)
    assert said == [f'folded: j{old} Map the hull -- Hull text.. Separate work? sessions.py job j{old} --unfold.']
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1, f'j{new}')})
    capsys.readouterr()
    assert ag(harness, tmp_path, 'go', '--entry', f'j{new}') == 0
    assert capsys.readouterr().out.splitlines()[1:] == said
    assert job_row(joined, new)['current'] == 1


def test_done_prints_next_cleared(harness, joined, tmp_path, capsys):
    first, second = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Test the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 2, f'j{first}, j{second}')})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{first}') == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'done', f'j{first}') == 0
    assert f'{PREFIX} {harness.verb} go --entry j{second}' in capsys.readouterr().out
    assert ag(harness, tmp_path, 'go', '--entry', f'j{second}') == 0
    capsys.readouterr()
    assert ag(harness, tmp_path, 'done', f'j{second}') == 0
    assert f'{harness.verb} go --entry' not in capsys.readouterr().out  # clearance spent


def _handover_started(harness, folder, tmp_path, capsys):
    """A handover from guns in the chat's backlog, granted and started."""
    rewrite_row(harness, folder, backlog=[request(SID_A, 'guns', job='Fit the gun')])
    [number] = [row['id'] for row in _open_jobs(harness, folder)]
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1)})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    capsys.readouterr()
    return number


def test_done_note_through_clear(harness, joined, tmp_path, capsys):
    number = _handover_started(harness, joined, tmp_path, capsys)
    assert ag(harness, tmp_path, 'done', f'j{number}', '--note-file', note_file(tmp_path, 'x' * (TEXT_MAX + 1))) == 2
    assert external.TOO_LONG.format(length=TEXT_MAX + 1, most=TEXT_MAX) in capsys.readouterr().out
    (project(tmp_path) / external.PRIVATE_NAMES).write_text('Zebedee = a person\n', encoding='utf-8')
    assert ag(harness, tmp_path, 'done', f'j{number}', '--note-file', note_file(tmp_path, 'Ask zebedee.')) == 2
    assert external.PRIVATE in capsys.readouterr().out
    assert job_row(joined, number)['closed_at'] is None  # a refused note closes nothing
    assert ag(harness, tmp_path, 'done', f'j{number}', '--note-file', note_file(tmp_path, f'Gun fitted.{ESC}[2J')) == 0
    out = capsys.readouterr().out
    with sessions._reading(joined) as conn:
        note = conn.execute("SELECT * FROM jobs WHERE origin = 'external'").fetchone()
        guns = store.key_of(conn, SID_A)
    assert note['owner'] == guns and note['origin_name'] == harness.name(ROLE) and note['cleared_at'] is None
    assert ESC not in note['text'] and f"j{note['id']}" in out
    assert job_row(joined, number)['closed_how'] == 'done'
    capsys.readouterr()
    assert sessions.run_board(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive) == 0
    shown = capsys.readouterr().out
    assert f'from outside {harness.name(ROLE)} -> ' in shown and '(unverified)' in shown


def test_done_note_to_coordinator(harness, joined, tmp_path, capsys):
    assert sessions.run_queue(tmp_path, coordinator_env(tmp_path), NOW, harness.name(ROLE), job='Paint the hull',
                              state_of=alive, work=True) == 0
    [number] = [row['id'] for row in _open_jobs(harness, joined)]
    assert sessions.run_grant(tmp_path, coordinator_env(tmp_path), NOW, harness.name(ROLE), 1, f'j{number}',
                              state_of=alive) == 0
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    assert ag(harness, tmp_path, 'done', f'j{number}', '--note-file', note_file(tmp_path, 'Hull painted.')) == 0
    with sessions._reading(joined) as conn:
        note = conn.execute("SELECT * FROM jobs WHERE origin = 'external'").fetchone()
        terrain = store.key_of(conn, SID_C)
    assert note['owner'] == terrain
    capsys.readouterr()
    for action in ('show', 'drop'):
        assert external.run_external(tmp_path, coordinator_env(tmp_path), NOW, action, f"j{note['id']}",
                                     state_of=alive, in_chain=lambda pid: pid == 102) == 0
        assert action == 'drop' or 'Hull painted.' in capsys.readouterr().out
    assert job_row(joined, note['id'])['closed_how'] == 'dropped'


# -- what the verbs touch (D9) ----------------------------------------------------------------------------------------

def snapshot(top):
    return {path: ('folder',) if path.is_dir() else (path.stat().st_size, path.stat().st_mtime_ns)
            for path in top.rglob('*')}


def test_status_to_done_touch_only_the_project(harness, joined, tmp_path, monkeypatch, capsys):
    for folder in (tmp_path / 'config', tmp_path / 'ag-state'):
        folder.mkdir(exist_ok=True)
    number = ag_job(harness, joined, 'Map the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1)})
    note = note_file(tmp_path, 'Hull mapped.')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'config'))
    monkeypatch.setenv('SINTER_AG_STATE', str(tmp_path / 'ag-state'))
    # The extension prepares a shell before the command. Count every subsequent write by the verbs themselves.
    env = go_env(ag_env(harness, tmp_path), NOW)
    _guard_claude_records(monkeypatch, env)
    before = snapshot(tmp_path)
    for argv in (['status', '--doing', 'mapping'], ['inbox'], ['go', '--entry', f'j{number}'],
                 ['done', f'j{number}', '--note-file', note]):
        assert sessions.main(harness.argv(*argv), env, NOW) == 0, capsys.readouterr().out
    after = snapshot(tmp_path)
    roles = joined / '.claude' / 'session-roles'
    changed = sorted(str(path) for path in before.keys() | after.keys()
                     if before.get(path) != after.get(path) and roles not in path.parents)
    assert changed == []
    assert not (tmp_path / 'config' / 'sessions').exists()


# -- review findings (fix round) --------------------------------------------------------------------------------------

DAY_TWO = {**DAY, 'id': '2026-10-07T09:00:00Z'}
DAY_TWO_NOW = NOW + timedelta(days=1)
OTHER_CHAT = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d'


def test_done_a_job_started_on_an_earlier_day(harness, joined, tmp_path, capsys):
    """Review I1: a cleared go keeps only its day's starts; the job it set aside still counts as started."""
    first, second = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Test the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 2)})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{first}') == 0
    opened(tmp_path, day=DAY_TWO,
           grants={harness.row(CHAT_A): {**ag_grant(harness, 1), 'granted': '2026-10-07T09:30:00Z'}})
    env = go_env(ag_env(harness, tmp_path), DAY_TWO_NOW)
    assert sessions.main(harness.argv('go', '--entry', f'j{second}'), env, DAY_TWO_NOW) == 0
    assert [start['task'] for start in payload(harness, joined)['starts']] == ['Test the hull']
    assert payload(harness, joined)['status']['doing'] == 'Test the hull'
    capsys.readouterr()
    assert sessions.main(harness.argv('done', f'j{first}'), ag_env(harness, tmp_path), DAY_TWO_NOW) == 0
    assert capsys.readouterr().out.startswith(f'Closed j{first}: Map the hull.')


def test_names_shown_to_the_chat_hide_private_ones(harness, joined, tmp_path, capsys):
    """Review I2: a session name the project keeps private reaches the chat as its id's start (R32): the inbox
    sender, a held STOP's owner, the note's owner; who recorded the user's halt (S122)."""
    number = _handover_started(harness, joined, tmp_path, capsys)  # from guns
    held = ag_job(harness, joined, 'Test the hull')
    assert sessions.run_job(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, ['new', 'VLAN']) == 0
    with sessions._reading(joined) as conn:
        [target] = [row['id'] for row in store.open_jobs(conn, store.key_of(conn, SID_B))]
    with sessions._writing(joined) as conn:
        store.set_after(conn, held, [target])
    (project(tmp_path) / external.PRIVATE_NAMES).write_text(''.join(f'{line}{chr(10)}' for line in
                                                                    ('guns = a part', 'ships = a boat')),
                                                            encoding='utf-8')
    capsys.readouterr()
    assert ag(harness, tmp_path, 'inbox') == 0
    out = capsys.readouterr().out
    assert f'From Claude session {SID_A[:8]} (this project)' in out and 'guns' not in out
    assert ag(harness, tmp_path, 'go', '--entry', f'j{held}') == 3
    out = capsys.readouterr().out
    assert f'j{target} ({SID_B[:8]}, intake)' in out and 'ships' not in out
    _put(joined, 'user_halt', HALT)  # by guns
    for verb, code in ((('inbox',), 0), (('go', '--entry', f'j{held}'), sessions.STOP)):
        assert ag(harness, tmp_path, *verb) == code
        out = capsys.readouterr().out
        assert '(typed in a chat)' in out and 'guns' not in out
    assert ag(harness, tmp_path, 'done', f'j{number}', '--note-file', note_file(tmp_path, 'Done.')) == 0
    out = capsys.readouterr().out
    assert f'for {SID_A[:8]}:' in out and '(typed in a chat)' in out and 'guns' not in out


def test_stuck_on_another_chat_names_it(harness, joined, tmp_path, capsys):
    """Review M1: stuck on another Antigravity row reads back as that row; here counts no wait on the user."""
    other = harness.name('second')
    with sessions._writing(joined) as conn:
        store.add_external(conn, other, STAMP)
    second = {**ag_env(harness, tmp_path), **harness.env(OTHER_CHAT)}
    assert sessions.main(harness.argv('join', '--role', 'second'), second, NOW) == 0
    assert ag(harness, tmp_path, 'status', '--stuck', 'needs its map', '--on', other) == 0
    assert payload(harness, joined)['status']['stuckOn'] == harness.row(OTHER_CHAT)
    shown = json.loads(_board_json(tmp_path, capsys))[harness.board_key]
    assert f'stuck on {other}: ' in next(row for row in shown if row['name'] == harness.name(ROLE))['status']
    assert sessions.run_here(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive) == 0
    assert 'waiting on you' not in capsys.readouterr().out


def test_stuck_on_a_session_named_user_is_no_user(harness, joined, tmp_path, capsys):
    """Review M1: a Claude session named `user` is a session: here never counts it as waiting on the user."""
    with sessions._writing(joined) as conn:
        store.write_session(conn, {**sessions_files._payload(None, SID_B), 'name': 'user'}, STAMP)
    rewrite_row(harness, joined,
                status={'doing': '', 'next': [], 'stuck': 'needs the map', 'stuckOn': SID_B, 'at': STAMP})
    capsys.readouterr()
    assert sessions.run_here(tmp_path, coordinator_env(tmp_path), NOW, state_of=alive) == 0
    assert 'waiting on you' not in capsys.readouterr().out


def test_done_clears_the_doing_line_naming_it(harness, joined, tmp_path, capsys):
    """Review M2: done clears a doing line that names the closed job."""
    number = ag_job(harness, joined, 'Map the hull')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1)})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    assert payload(harness, joined)['status']['doing'] == 'Map the hull'
    assert ag(harness, tmp_path, 'done', f'j{number}') == 0
    assert (payload(harness, joined)['status'] or {}).get('doing', '') == ''


def test_claude_held_stop_builds_the_directory_once(joined, tmp_path, capsys, monkeypatch):
    """Review M3: Claude go's held STOP names every hold's owner from one directory."""
    claude = _claude_job(tmp_path, 'Fit the gun')
    for title in ('VLAN', 'DNS'):
        assert sessions.run_job(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, ['new', title]) == 0
    with sessions._reading(joined) as conn:
        targets = [row['id'] for row in store.open_jobs(conn, store.key_of(conn, SID_B))]
    with sessions._writing(joined) as conn:
        store.set_after(conn, claude, targets)
    built = []
    real = sessions_go.build_directory

    def counted(*args, **kwargs):
        built.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(sessions_go, 'build_directory', counted)
    assert sessions.run_go(tmp_path, me(tmp_path), NOW, None, f'j{claude}', state_of=alive) == 3
    assert len(targets) == 2 and len(built) == 1


# -- j215 final fix pass ----------------------------------------------------------------------------------------------

def test_inbox_refusal_in_its_loop_leaves_messages_unread(harness, joined, tmp_path, capsys, monkeypatch):
    """B3b-N1: inbox marks messages read last: a refusal while it lists the jobs marks nothing read."""
    with sessions._writing(joined) as conn:
        store.post_outbox(conn, harness.name(ROLE), SID_A, 'guns', 'Use the blue palette.', STAMP)
    ag_job(harness, joined, 'Map the hull')
    real = sessions_go.go_decision

    def refused(*args, **kwargs):
        raise sessions_outside.Refusal('boom')

    monkeypatch.setattr(sessions_go, 'go_decision', refused)
    assert ag(harness, tmp_path, 'inbox') != 0
    monkeypatch.setattr(sessions_go, 'go_decision', real)
    capsys.readouterr()
    assert ag(harness, tmp_path, 'inbox') == 0
    assert 'Use the blue palette.' in capsys.readouterr().out


def test_done_clears_a_blank_title_jobs_doing_line(harness, joined, tmp_path, capsys):
    """B3b-N2: a job with no title: go's doing line is its handle, and done clears it."""
    number = ag_job(harness, joined, '')
    opened(tmp_path, grants={harness.row(CHAT_A): ag_grant(harness, 1)})
    assert ag(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    assert payload(harness, joined)['status']['doing'] == f'j{number}'
    assert ag(harness, tmp_path, 'done', f'j{number}') == 0
    assert (payload(harness, joined)['status'] or {}).get('doing', '') == ''


def _hook():
    """The board hook as the plugin ships it, loaded by path (it never imports sessions.py)."""
    source = Path(__file__).resolve().parents[3] / 'harness' / 'antigravity' / 'ag_hook.py'
    spec = importlib.util.spec_from_file_location('ag_hook_for_verbs', source)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def _pi_hook():
    """Pi's session hook (Pi plan T7) as the extension runs it, loaded by path (it never imports sessions.py)."""
    source = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'pi_session_hook.py'
    spec = importlib.util.spec_from_file_location('pi_session_hook_for_verbs', source)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def test_hook_reads_the_real_grant_and_go(harness, joined, tmp_path, capsys):
    """B5-M7, T7b review I4: the hook's work line from a grant the real grant verb wrote; none once the real go spends
    it. Pi: pi_session_hook's `turn`, its lines as one text; its `pending` (the wake's settle check, spec D5 R2-m6)
    true only while the cleared job waits."""
    pending: list[bool] = []
    if harness is AG_CASE:
        hook = _hook()

        def told():
            given = {'conversationId': CHAT_A, 'workspacePaths': [str(joined)], 'cwd': str(joined)}
            out = hook.reply('PreInvocation', given, ag_env(harness, tmp_path), tmp_path / 'home', NOW,
                             harness.prefix_file())
            return json.loads(out)['injectSteps'][0]['systemMessage']['systemMessage'] if out else ''
    else:
        pi_hook, session_file = _pi_hook(), harness.env(CHAT_A)['PI_SESSION_FILE']

        def told():
            answer = pi_hook.reply('turn', CHAT_A, str(joined), session_file, None,
                                   {'SINTER_PI_STATE': os.environ['SINTER_PI_STATE']}, NOW,
                                   prefix_files=(harness.prefix_file(),))
            pending.append(answer['pending'])
            return chr(10).join(answer['lines'])

    def forget_shown() -> None:
        """T7b-N2 (Pi): the state's notify keys emptied, as a fresh session's: a line the hook leaves out after the go
        is then gone from the database, not merely shown before."""
        if harness is AG_CASE:
            return
        path = core.state_file(Path(os.environ['SINTER_PI_STATE']), harness.row(CHAT_A))
        data = json.loads(path.read_text(encoding='utf-8'))
        path.write_text(json.dumps({**data, core.KEY_NOTIFIED: []}), encoding='utf-8')

    first, second = ag_job(harness, joined, 'Map the hull'), ag_job(harness, joined, 'Paint the hull')
    work = f'Sinter: work cleared: run `{PREFIX} {harness.verb} go --entry j{first}`'
    assert harness.name(ROLE) in told()
    assert sessions.run_grant(tmp_path, coordinator_env(tmp_path), NOW, harness.name(ROLE), 1, f'j{first} j{second}',
                              state_of=alive) == 0
    assert told() == work
    forget_shown()
    assert harness is AG_CASE or work in told().split(chr(10))  # shown again once forgotten: the check below bites
    assert ag(harness, tmp_path, 'go', '--entry', f'j{first}') == 0
    forget_shown()
    assert work not in told().split(chr(10))
    assert pending == ([] if harness is AG_CASE else [False, True, True, False])
