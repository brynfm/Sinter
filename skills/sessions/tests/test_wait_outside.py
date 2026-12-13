"""j397 (gap G7, decision N8): a Claude session waits on an outside row (Pi, Antigravity) with `wait --on`; the row's
`done` ends every wait on it and files each waiter a notice in its backlog. Both harnesses (outside_cases); temp
state, home and project only."""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import pytest

import outside_hook_core as core

import sessions
import sessions_handover
import sessions_outside
import sessions_outside_rows as outside_rows
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project, store,
                     use_home)
from outside_cases import go_env, harness  # noqa: F401 -- the fixture
from sessions_base import Refusal

STAMP = '2026-10-06T19:10:00Z'
ROLE, OTHER_ROLE = 'orchestrator', 'painter'
CHAT_A = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
CHAT_B = '6f5e4d3c-2b1a-4f9e-8d7c-6b5a4f3e2d1c'
PREFIX = 'python "C:/cfg/skills/sessions/sessions.py"'
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
GRANTED = '2026-10-06T19:30:00Z'


@pytest.fixture
def joined(harness, tmp_path, monkeypatch, capsys):
    """Acme: guns, ships, terrain running (terrain the coordinator, its day open); the harness's ROLE (CHAT_A) and
    OTHER_ROLE (CHAT_B) joined; home and state folders temp ones."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    opened(tmp_path)
    with sessions._writing(folder) as conn:
        for role in (ROLE, OTHER_ROLE):
            store.add_external(conn, harness.name(role), STAMP)
    prefix = tmp_path / 'skill' / harness.harness.prefix_file.name
    prefix.parent.mkdir()
    prefix.write_text(json.dumps({'prefix': PREFIX}), encoding='utf-8')
    harness.use_prefix(monkeypatch, prefix)
    assert outside(harness, tmp_path, 'join', '--role', ROLE) == 0
    assert outside(harness, tmp_path, 'join', '--role', OTHER_ROLE, chat=CHAT_B) == 0
    capsys.readouterr()
    return folder


def opened(tmp_path, grants=None):
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants=grants or {})


def outside(harness, tmp_path, *argv, chat=CHAT_A):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'), 'SINTER_AG_STATE': str(tmp_path / 'ag-state'),
           **harness.env(chat)}
    return sessions.main(harness.argv(*argv), go_env(env, NOW) if argv[0] == 'go' else env, NOW)


def claude_env(tmp_path, sid, pid):
    return {**me(tmp_path, sid=sid, pid=pid), 'SINTER_AG_STATE': str(tmp_path / 'ag-state')}


def wait(tmp_path, on, sid=SID_A, pid=100, job='Fit the gun', then='Test the mount'):
    return sessions.run_wait(tmp_path, claude_env(tmp_path, sid, pid), NOW, on, job, then, False, state_of=alive)


def files(folder):
    return sessions.load_session_files(folder)


def started_job(harness, tmp_path, folder, title='Map the hull'):
    """A job of ROLE's row, cleared and started with go."""
    with sessions._writing(folder) as conn:
        number = store.new_job(conn, store.key_of(conn, harness.row(CHAT_A)), title, 'intake', STAMP, 'command',
                               False)
    opened(tmp_path, grants={harness.row(CHAT_A): {'name': harness.name(ROLE), 'count': 1, 'tasks': f'j{number}',
                                                   'granted': GRANTED, 'pid': None, 'procStart': None}})
    assert outside(harness, tmp_path, 'go', '--entry', f'j{number}') == 0
    return number


def notices(folder, sid):
    with sessions._reading(folder) as conn:
        key = store.key_of(conn, sid)
        return [dict(row) for row in conn.execute("SELECT * FROM jobs WHERE owner = ? AND origin = 'queued' "
                                                  'AND closed_at IS NULL ORDER BY id', (key,))]


# -- wait --on an outside row -----------------------------------------------------------------------------------------

def test_wait_on_outside_row_recorded(harness, joined, tmp_path, capsys):
    """By name: kept under the row id with the row's name, the stuck line on the row; the listing names the row and
    never calls it not running."""
    assert wait(tmp_path, harness.name(ROLE)) == 0
    assert capsys.readouterr().out.startswith(f'Waiting on {harness.name(ROLE)}: Fit the gun.')
    mine = files(joined)[SID_A]
    assert (mine.waiting.on_name, mine.waiting.on_id) == (harness.name(ROLE), harness.row(CHAT_A))
    assert mine.status.stuck_on == harness.row(CHAT_A)
    env = claude_env(tmp_path, SID_A, 100)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=sessions.find_caller(tmp_path, env))
    guns = next(row for row in directory.running if row.session_id == SID_A)
    assert guns.waiting_on == harness.name(ROLE)
    assert not [line for line in directory.warnings if 'not running' in line]


def test_wait_on_unknown_outside_role_refused(harness, joined, tmp_path):
    with pytest.raises(Refusal) as refused:
        wait(tmp_path, harness.name('nobody'))
    assert '\n' not in str(refused.value) and harness.name('nobody') in str(refused.value)
    mine = files(joined).get(SID_A)
    assert mine is None or mine.waiting is None


# -- the row's done ends the waits on it ------------------------------------------------------------------------------

def test_done_ends_waits_and_files_notices(harness, joined, tmp_path, capsys):
    """Two waiters on ROLE: both waits and stuck lines end, each gets one queued notice from the row naming the job
    and its --then; terrain's wait on OTHER_ROLE stays."""
    number = started_job(harness, tmp_path, joined)
    assert wait(tmp_path, harness.name(ROLE)) == 0
    assert wait(tmp_path, harness.name(ROLE), sid=SID_B, pid=101, job='Size the hull', then='Paint it') == 0
    assert wait(tmp_path, harness.name(OTHER_ROLE), sid=SID_C, pid=102, job='Colour it', then='Ship it') == 0
    capsys.readouterr()
    assert outside(harness, tmp_path, 'done', f'j{number}') == 0
    out = capsys.readouterr().out
    with sessions._reading(joined) as conn:  # the row sees names as owner_name gives them (R32)
        names = ', '.join(sessions_outside.owner_name(conn, joined, store.key_of(conn, sid)) for sid in (SID_A, SID_B))
    assert sessions_handover.WAITS_ENDED.format(names=names) in out
    after = files(joined)
    for sid, job, then in ((SID_A, 'Fit the gun', 'Test the mount'), (SID_B, 'Size the hull', 'Paint it')):
        assert after[sid].waiting is None
        status = after[sid].status  # an emptied line reads back as none
        assert status is None or (not status.stuck and status.stuck_on is None)
        [notice] = notices(joined, sid)
        assert notice['title'] == f'follow up: {job}'
        assert (notice['origin_id'], notice['origin_name']) == (harness.row(CHAT_A), harness.name(ROLE))
        assert f'j{number}' in notice['text'] and then in notice['text']
    assert after[SID_C].waiting.on_id == harness.row(CHAT_B)
    assert after[SID_C].status.stuck_on == harness.row(CHAT_B)
    assert notices(joined, SID_C) == []


def test_done_keeps_a_stuck_line_on_someone_else(harness, joined, tmp_path, capsys):
    """wait --done's rule: a user line stands; only the wait ends."""
    number = started_job(harness, tmp_path, joined)
    assert sessions.run_status(tmp_path, claude_env(tmp_path, SID_A, 100), NOW, None, None, 'Needs a yes', on='user',
                               state_of=alive) == 0
    assert wait(tmp_path, harness.name(ROLE)) == 0
    assert outside(harness, tmp_path, 'done', f'j{number}') == 0
    mine = files(joined)[SID_A]
    assert mine.waiting is None
    assert (mine.status.stuck, mine.status.stuck_on) == ('Needs a yes', 'user')


def test_done_without_waits_as_before(harness, joined, tmp_path, capsys):
    number = started_job(harness, tmp_path, joined)
    capsys.readouterr()
    assert outside(harness, tmp_path, 'done', f'j{number}') == 0
    out = capsys.readouterr().out
    assert out.startswith(f'Closed j{number}: Map the hull.')
    assert sessions_handover.WAITS_ENDED.split('{', 1)[0] not in out
    assert all(notices(joined, sid) == [] for sid in (SID_A, SID_B, SID_C))


# -- j397 review fixes ------------------------------------------------------------------------------------------------

def _state(harness, tmp_path, **data):
    """ROLE's row state, `data` merged in (seenAt, endedAt as the hook writes them)."""
    env = claude_env(tmp_path, SID_A, 100)
    path = outside_rows._state_path(outside_rows.state_folder(harness.harness.key, env), harness.row(CHAT_A))
    old = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({core.KEY_PROJECT: str(project(tmp_path)), **old, **data}), encoding='utf-8')


def _warned(harness, tmp_path):
    env = claude_env(tmp_path, SID_A, 100)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=sessions.find_caller(tmp_path, env))
    return [line for line in directory.warnings if f'waits on {harness.name(ROLE)}, which is not running' in line]


SEEN = (NOW - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')
STALE = (NOW - timedelta(seconds=outside_rows.AG_BUSY_STALE_S + 60)).strftime('%Y-%m-%dT%H:%M:%SZ')


@pytest.mark.parametrize('state, warns', [({core.KEY_SEEN_AT: SEEN}, False),
                                          ({core.KEY_SEEN_AT: STALE}, True),
                                          ({core.KEY_SEEN_AT: SEEN, core.KEY_ENDED_AT: SEEN}, True)],
                         ids=['live', 'stale', 'ended'])
def test_wait_on_dead_bound_row_still_warns(harness, joined, tmp_path, state, warns):
    """I1: the board's liveness rule (busy or seen within its stale time, not ended since): only a live row's wait is
    no cause for a warning."""
    assert wait(tmp_path, harness.name(ROLE)) == 0
    _state(harness, tmp_path, **state)
    assert bool(_warned(harness, tmp_path)) is warns


def test_wait_on_left_row_warns(harness, joined, tmp_path):
    """M4a: a wait on a row that left (unbound) still says not running."""
    assert wait(tmp_path, harness.name(ROLE)) == 0
    assert outside(harness, tmp_path, 'leave') == 0
    assert _warned(harness, tmp_path)


def test_notice_says_to_wait_again_for_other_work(harness, joined, tmp_path):
    """M2: any done of the row ends the wait; the notice says to check the job and wait again if it is not the one."""
    number = started_job(harness, tmp_path, joined)
    assert wait(tmp_path, harness.name(ROLE)) == 0
    assert outside(harness, tmp_path, 'done', f'j{number}') == 0
    [notice] = notices(joined, SID_A)
    assert notice['text'] == sessions_handover.WAIT_NOTICE.format(name=harness.name(ROLE), id=number,
                                                                    then='Test the mount')
    assert 'wait on it again' in notice['text']


def test_waiter_private_name_shown_as_id_start(harness, joined, tmp_path, capsys):
    """M4c: a waiter whose name is on the project's private list reaches the row as its id start."""
    number = started_job(harness, tmp_path, joined)
    assert wait(tmp_path, harness.name(ROLE)) == 0
    assert wait(tmp_path, harness.name(ROLE), sid=SID_B, pid=101) == 0
    with sessions._writing(joined) as conn:
        for sid, name in ((SID_A, 'Zebedee'), (SID_B, 'ships')):
            conn.execute('UPDATE sessions SET name = ? WHERE conversation_id = ?', (name, sid))
    (joined / 'private-names.local.txt').write_text('Zebedee = a person\n', encoding='utf-8')  # the temp project's
    capsys.readouterr()
    assert outside(harness, tmp_path, 'done', f'j{number}') == 0
    out = capsys.readouterr().out
    assert sessions_handover.WAITS_ENDED.format(names=f'{SID_A[:8]}, ships') in out
    assert 'Zebedee' not in out


def test_end_waits_busy_database_is_the_stores_refusal():
    """M1: a sqlite error inside end_waits_on comes out as the store's own (StoreBusy), not raw."""
    class Locked:
        path = None

        def execute(self, *args):
            raise sqlite3.OperationalError('database is locked')

    with pytest.raises(store.StoreBusy):
        sessions_handover.end_waits_on(Locked(), 'pi-x', 'pi:x', 1, STAMP)
