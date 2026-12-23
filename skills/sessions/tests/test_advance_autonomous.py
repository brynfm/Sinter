"""Per-job blocking (j68 T5): in autonomous mode an ask or stuck line tied to a job (`--job jN`) holds only that job's
plan items; untied asks, waits, the mod's turn asks and attended mode hold the whole session, as before."""
import json

import pytest

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project,
                     put_file, read_file)

AT = '2026-10-06T19:00:00Z'
QUESTION = 'Which recoil curve?'


def status(*next_lines):
    return {'doing': '', 'next': list(next_lines), 'stuck': '', 'at': AT}


def setting(root, mode='autonomous'):
    """guns (100) j1 recoil, j2 spread; ships (101) j3; terrain (102) the coordinator; a day open; the plan p1 = guns
    j1, p2 = guns j2."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    put_file(root, SID_A, 'Weapons.', status=status('recoil', 'spread'))
    put_file(root, SID_B, 'Craft.', status=status('hull'))
    if mode is not None:
        with sessions._writing(project(root)) as conn:
            store.set_setting(conn, 'mode', mode)
    coordinator = me(root, sid=SID_C, pid=102)
    sessions.run_day(root, coordinator, NOW, 'open', at_once=3, total=None, unlimited=True, state_of=alive)
    for job in ('j1', 'j2'):
        sessions.run_plan(root, coordinator, NOW, 'add', session='guns', count=1, tasks=job, state_of=alive)


def advance(root, capsys):
    capsys.readouterr()
    assert sessions.run_advance(root, me(root, sid=SID_C, pid=102), NOW, as_json=True, state_of=alive) == 0
    json.loads(capsys.readouterr().out)
    return [(item['id'], item['state']) for item in sessions.load_coordinator(project(root)).data.get('plan', [])]


def ask(root, why=QUESTION, job=None):
    return sessions.run_ask(root, me(root), NOW, None, why, None, state_of=alive, job=job)


def stuck(root, line, on, job=None):
    return sessions.run_status(root, me(root), NOW, None, None, line, on, job=job)


J2_FILLS = [('p1', 'pending'), ('p2', 'granted')]
BOTH_WAIT = [('p1', 'pending'), ('p2', 'pending')]


@pytest.mark.parametrize('handle', ['j1', '1'])
def test_an_ask_tied_to_a_job_holds_only_that_job(tmp_path, capsys, handle):
    setting(tmp_path)
    assert ask(tmp_path, job=handle) == 0
    assert read_file(tmp_path)['asks'][0]['blocks'] == 1
    assert advance(tmp_path, capsys) == J2_FILLS


def test_an_ask_filed_while_a_job_is_current_without_job_holds_the_whole_session(tmp_path, capsys):
    setting(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        store.make_current(conn, 1, AT)
    ask(tmp_path)
    [item] = read_file(tmp_path)['asks']
    assert item['job'] == 1 and 'blocks' not in item  # the job it was asked in is no tie
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_an_untied_ask_holds_the_whole_session(tmp_path, capsys):
    setting(tmp_path)
    ask(tmp_path)
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_a_wait_holds_the_whole_session_even_beside_a_tied_ask(tmp_path, capsys):
    setting(tmp_path)
    ask(tmp_path, job='j1')
    sessions.run_wait(tmp_path, me(tmp_path), NOW, 'ships', 'The hull size', 'Fit the gun', False, state_of=alive)
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_a_turn_ask_never_ties(tmp_path, capsys):
    setting(tmp_path)
    assert sessions.run_asked(tmp_path, me(tmp_path), NOW, QUESTION) == 0
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('UPDATE asks SET blocks = 1 WHERE turn = 1')  # a hand-edited record: a turn ask still never ties
    [item] = sessions.load_session_files(project(tmp_path))[SID_A].asks
    assert item.turn and item.blocks == 1
    assert advance(tmp_path, capsys) == BOTH_WAIT


@pytest.mark.parametrize('on', ['user', 'blocked'])
def test_a_stuck_line_tied_to_a_job_holds_only_that_job(tmp_path, capsys, on):
    setting(tmp_path)
    assert stuck(tmp_path, 'The recoil needs the user', on, job='j1') == 0
    record = read_file(tmp_path)
    assert record['status']['stuckJob'] == 1
    assert all(item['blocks'] == 1 for item in record['asks'])  # on the user: its ask is tied too
    assert advance(tmp_path, capsys) == J2_FILLS


def test_an_untied_stuck_line_holds_the_whole_session(tmp_path, capsys):
    setting(tmp_path)
    stuck(tmp_path, 'The shared tree is busy', 'blocked')
    assert 'stuckJob' not in read_file(tmp_path)['status']
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_a_status_write_keeps_the_stuck_job_and_clearing_the_line_drops_it(tmp_path):
    setting(tmp_path)
    stuck(tmp_path, 'The shared tree is busy', 'blocked', job='j1')
    sessions.run_status(tmp_path, me(tmp_path), NOW, 'Fitting', None, None)
    assert read_file(tmp_path)['status']['stuckJob'] == 1
    sessions.run_status(tmp_path, me(tmp_path), NOW, None, None, '')
    assert 'stuckJob' not in read_file(tmp_path)['status']


def test_attended_mode_holds_the_whole_session_for_a_tied_ask(tmp_path, capsys):
    setting(tmp_path, mode=None)
    ask(tmp_path, job='j1')
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_attended_mode_holds_the_whole_session_for_a_tied_stuck_line(tmp_path, capsys):
    setting(tmp_path, mode='attended')
    stuck(tmp_path, 'The shared tree is busy', 'blocked', job='j1')
    assert advance(tmp_path, capsys) == BOTH_WAIT


@pytest.mark.parametrize('handle, refusal', [('j99', 'j99 is no job'), ('jx', 'takes a job, j<id> or <id>'),
                                             ('j3x', 'takes a job, j<id> or <id>'), ('j2', 'j2 is closed')])
def test_job_must_name_an_open_job(tmp_path, handle, refusal):
    setting(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        store.close_job(conn, 2, 'done', AT, 'command')
    with pytest.raises(sessions.Refusal, match=refusal):
        ask(tmp_path, job=handle)
    with pytest.raises(sessions.Refusal, match=refusal):
        stuck(tmp_path, 'The shared tree is busy', 'blocked', job=handle)
    assert read_file(tmp_path)['asks'] == []


def test_status_job_needs_a_stuck_line_and_ask_job_needs_a_question_of_its_own(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match='--job goes with a --stuck line'):
        sessions.run_status(tmp_path, me(tmp_path), NOW, 'Fitting', None, None, job='j1')
    with pytest.raises(sessions.Refusal, match='--job goes with --why or --run'):
        sessions.run_ask(tmp_path, me(tmp_path), NOW, None, None, 'all', state_of=alive, job='j1')
    with pytest.raises(sessions.Refusal, match='--job goes with --why or --run'):
        sessions.run_ask(tmp_path, me(tmp_path), NOW, None, QUESTION, None, state_of=alive, for_session='ships',
                         job='j1')


def test_job_is_parsed_for_ask_and_status(tmp_path, monkeypatch):
    setting(tmp_path)
    seen = {}
    monkeypatch.setattr('sessions_ask.run_ask', lambda *args, **kwargs: seen.update(ask=kwargs['job']) or 0)
    monkeypatch.setattr('sessions_handover.run_status', lambda *args, **kwargs: seen.update(status=kwargs['job']) or 0)
    sessions.main(['ask', '--why', QUESTION, '--job', 'j1'], me(tmp_path), NOW)
    sessions.main(['status', '--stuck', 'The tree', '--on', 'blocked', '--job', '1'], me(tmp_path), NOW)
    assert seen == {'ask': 'j1', 'status': '1'}


def test_a_record_written_before_the_fields_reads_as_untied(tmp_path, capsys):
    setting(tmp_path)
    ask(tmp_path, job='j1')
    stuck(tmp_path, 'The shared tree is busy', 'blocked', job='j1')
    with sessions._writing(project(tmp_path)) as conn:
        conn.execute('ALTER TABLE asks DROP COLUMN blocks')
        conn.execute('ALTER TABLE statuses DROP COLUMN stuck_job')
        conn.execute('PRAGMA user_version = 12')
    file = sessions.load_session_files(project(tmp_path))[SID_A]  # the read upgrades first
    assert [item.blocks for item in file.asks] == [None] and file.status.stuck_job is None
    assert advance(tmp_path, capsys) == BOTH_WAIT


def needs_of(root, capsys):
    capsys.readouterr()
    assert sessions.run_advance(root, me(root, sid=SID_C, pid=102), NOW, as_json=True, state_of=alive) == 0
    return [item['text'] for item in json.loads(capsys.readouterr().out)['needs']]


def free_setting(root, mode='autonomous'):
    """setting's sessions and day, no plan: a free place offers whoever is ready."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    put_file(root, SID_A, 'Weapons.', status=status('recoil', 'spread'))
    if mode is not None:
        with sessions._writing(project(root)) as conn:
            store.set_setting(conn, 'mode', mode)
    sessions.run_day(root, me(root, sid=SID_C, pid=102), NOW, 'open', at_once=3, total=None, unlimited=True,
                     state_of=alive)


def test_a_session_whose_tied_ask_holds_one_job_is_ready_for_its_other(tmp_path, capsys):  # T5-M1
    free_setting(tmp_path)
    ask(tmp_path, job='j1')
    assert any('ready: guns' in text for text in needs_of(tmp_path, capsys))


def test_a_session_whose_tied_lines_hold_all_its_jobs_is_not_ready(tmp_path, capsys):  # T5-M1
    free_setting(tmp_path)
    ask(tmp_path, job='j1')
    stuck(tmp_path, 'The shared tree is busy', 'blocked', job='j2')
    assert not any('guns' in text for text in needs_of(tmp_path, capsys))


@pytest.mark.parametrize('mode', [None, 'attended'])
def test_attended_a_tied_ask_keeps_the_session_from_ready(tmp_path, capsys, mode):  # T5-M1
    free_setting(tmp_path, mode=mode)
    ask(tmp_path, job='j1')
    assert not any('guns' in text for text in needs_of(tmp_path, capsys))


def test_an_untied_ask_keeps_the_session_from_ready(tmp_path, capsys):  # T5-M1
    free_setting(tmp_path)
    ask(tmp_path)
    assert not any('guns' in text for text in needs_of(tmp_path, capsys))


def test_job_must_be_the_askers_own(tmp_path):  # T5-M3
    setting(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status=status('hull'))
    with sessions._reading(project(tmp_path)) as conn:
        theirs = store.open_jobs(conn, store.key_of(conn, SID_B))[0]['id']
    with pytest.raises(sessions.Refusal, match=f'j{theirs} is not a job of yours'):
        ask(tmp_path, job=f'j{theirs}')
    with pytest.raises(sessions.Refusal, match=f'j{theirs} is not a job of yours'):
        stuck(tmp_path, 'The shared tree is busy', 'blocked', job=f'j{theirs}')
    assert read_file(tmp_path)['asks'] == []


def test_a_tied_ask_beside_an_untied_one_still_holds_the_whole_session(tmp_path, capsys):  # T5-M5
    setting(tmp_path)
    ask(tmp_path, job='j1')
    ask(tmp_path, why='Which spread pattern?')
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_an_item_naming_two_jobs_waits_while_either_is_held(tmp_path, capsys):  # T5-M5
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    put_file(tmp_path, SID_A, 'Weapons.', status=status('recoil', 'spread'))
    with sessions._writing(project(tmp_path)) as conn:
        store.set_setting(conn, 'mode', 'autonomous')
    coordinator = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_day(tmp_path, coordinator, NOW, 'open', at_once=3, total=None, unlimited=True, state_of=alive)
    sessions.run_plan(tmp_path, coordinator, NOW, 'add', session='guns', count=2, tasks='j1 j2', state_of=alive)
    ask(tmp_path, job='j2')
    assert advance(tmp_path, capsys) == [('p1', 'pending')]


def test_a_tied_stuck_line_naming_an_untied_ask_holds_the_whole_session(tmp_path, capsys):  # T5-M5
    setting(tmp_path)
    ask(tmp_path)
    stuck(tmp_path, 'Waits on a1', 'user', job='j1')
    [item] = read_file(tmp_path)['asks']
    assert 'blocks' not in item  # the line names the ask: no second, tied one
    assert advance(tmp_path, capsys) == BOTH_WAIT


def test_board_json_names_the_job_a_tied_line_holds(tmp_path, capsys):  # T5-M1 mod side: decide.ts reads these
    free_setting(tmp_path)
    ask(tmp_path, job='j1')
    ask(tmp_path, why='Which barrel?')
    stuck(tmp_path, 'The shared tree is busy', 'blocked', job='j2')
    capsys.readouterr()
    assert sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive, as_json=True) == 0
    row = next(row for row in json.loads(capsys.readouterr().out)['sessions'] if row['id'] == SID_A)
    assert [ask_row.get('blocks') for ask_row in row['asks']] == [1, None]
    assert row['status']['stuckJob'] == 2
