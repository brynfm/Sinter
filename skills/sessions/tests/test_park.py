"""Tests for `park` (spec docs/2026-11-09-hold-and-coordinator-feedback-spec.md D1, D3; j55): a parked session is
never ready, nudged, placed or granted; parking takes its grant back and removes its granted plan items."""
import json
from datetime import timedelta

import pytest

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, jsonl,
                     me, project, put_file, refuse_database, title, triaged, write_record, write_transcript)

AT = '2026-10-06T19:00:00Z'
REASON = 'the user plays it'
OFF_TAIL = 'no ready wake, nudge, place or grant until `park guns --off`.'


def status(*next_lines):
    return {'doing': '', 'next': list(next_lines), 'stuck': '', 'at': AT}


def setting(root, open_day=True):
    """guns (100) j1 j2, ships (101) j3, terrain (102) the coordinator; files carry their process (/clear follows);
    each triaged (j478 T: go starts, not triage first)."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, triage=triaged())
    put_file(root, SID_A, 'Weapons.', status=status('recoil', 'spread'), pid=100, procStart=str(START + 100),
             name='guns')
    put_file(root, SID_B, 'Craft.', status=status('hull'), pid=101, procStart=str(START + 101), name='ships')
    if open_day:
        sessions.run_day(root, me(root, sid=SID_C, pid=102), NOW, 'open', unlimited=True, state_of=alive)


def park(root, session=None, reason=None, until=None, off=False, sid=SID_C, pid=102, now=NOW):
    return sessions.run_park(root, me(root, sid=sid, pid=pid), now, session, reason, until, off, state_of=alive)


def guns_park(root, *args, **kwargs):
    return park(root, *args, sid=SID_A, pid=100, **kwargs)


def role(root):
    return sessions.load_coordinator(project(root))


def parks_data(root):
    return role(root).data.get('parks', {})


def clock(moment):
    """A park stamp as printed (j478 F4): HH:MM on NOW's local day, else YYYY-MM-DD HH:MM."""
    local = moment.astimezone()
    return local.strftime('%H:%M' if local.date() == NOW.astimezone().date() else '%Y-%m-%d %H:%M')


def out_of(capsys):
    return capsys.readouterr().out.splitlines()


def clear_guns(root):
    """guns (process 100) ran /clear: it is now conversation D."""
    write_record(root, 100, SID_D)
    write_transcript(root, SID_D, jsonl(title(SID_D, 'guns')))


def test_coordinator_parks_another_and_lists_it(tmp_path, capsys):
    setting(tmp_path)
    assert park(tmp_path, 'guns', REASON) == 0
    assert parks_data(tmp_path) == {SID_A: {'by': 'coordinator', 'since': '2026-10-06T20:00:00Z', 'until': None,
                                            'reason': REASON, 'name': 'guns'}}
    assert sessions.park_of(role(tmp_path), SID_A, None, NOW) == sessions.Park(by='coordinator', since=NOW,
                                                                               until=None, reason=REASON)
    capsys.readouterr()
    assert park(tmp_path) == 0
    assert out_of(capsys) == [f'guns: by coordinator since {clock(NOW)}: {REASON}']


def test_coordinator_unparks_another(tmp_path, capsys):
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    capsys.readouterr()
    assert park(tmp_path, 'guns', off=True) == 0
    assert out_of(capsys) == ['Unparked guns.']
    assert parks_data(tmp_path) == {}


def test_self_park_and_self_off(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    assert guns_park(tmp_path, reason='waiting on a build') == 0
    assert out_of(capsys) == [f'Parked guns: no grant to take back; {OFF_TAIL}']
    assert parks_data(tmp_path)[SID_A]['by'] == 'self'
    assert guns_park(tmp_path, off=True) == 0
    assert out_of(capsys) == ['Unparked guns.']
    assert parks_data(tmp_path) == {}


def test_naming_yourself_is_a_self_park(tmp_path):
    setting(tmp_path)
    assert guns_park(tmp_path, 'guns', 'waiting on a build') == 0
    assert parks_data(tmp_path)[SID_A]['by'] == 'self'


def test_non_coordinator_cannot_park_another(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match='ships'):
        guns_park(tmp_path, 'ships', 'x')
    assert cli(tmp_path, 'park', 'ships', '--reason', 'x', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 2
    assert parks_data(tmp_path) == {}


def test_self_cannot_lift_or_overwrite_a_coordinator_park(tmp_path):
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    before = parks_data(tmp_path)
    with pytest.raises(sessions.Refusal, match='parked by the coordinator: ask it'):
        guns_park(tmp_path, off=True)
    with pytest.raises(sessions.Refusal, match='parked by the coordinator: ask it'):
        guns_park(tmp_path, reason='mine now')
    assert cli(tmp_path, 'park', '--off', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 2
    assert parks_data(tmp_path) == before


def test_coordinator_cannot_park_itself(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match='The coordinator is never parked'):
        park(tmp_path, reason='x')
    with pytest.raises(sessions.Refusal, match='The coordinator is never parked'):
        park(tmp_path, 'terrain', 'x')
    assert parks_data(tmp_path) == {}


def test_reason_required(tmp_path):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match='--reason'):
        park(tmp_path, 'guns')
    with pytest.raises(sessions.Refusal, match='--reason'):
        guns_park(tmp_path, until='tomorrow')
    assert parks_data(tmp_path) == {}


def test_until_lapses(tmp_path, capsys):
    setting(tmp_path)
    until = NOW + timedelta(hours=1)
    assert park(tmp_path, 'guns', REASON, until=sessions._stamp(until)) == 0
    assert out_of(capsys)[-1].endswith(f'`park guns --off` or {clock(until)}.')
    assert SID_A in sessions.parks(role(tmp_path), until - timedelta(minutes=1))
    assert sessions.parks(role(tmp_path), until + timedelta(minutes=1)) == {}
    park(tmp_path, 'ships', 'next', now=until + timedelta(minutes=1))
    assert set(parks_data(tmp_path)) == {SID_B}


def test_park_survives_clear(tmp_path, capsys):
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    clear_guns(tmp_path)
    directory = sessions.build_directory(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive)
    assert sessions.park_of(role(tmp_path), SID_D, directory.files.get(SID_D), NOW) is not None
    capsys.readouterr()
    park(tmp_path)
    assert out_of(capsys) == [f'guns: by coordinator since {clock(NOW)}: {REASON}']  # running: no closed mark


def test_park_off_after_clear(tmp_path, capsys):
    setting(tmp_path)
    guns_park(tmp_path, reason='waiting on a build')
    clear_guns(tmp_path)
    assert park(tmp_path, off=True, sid=SID_D, pid=100) == 0
    assert parks_data(tmp_path) == {}
    park(tmp_path, 'guns', REASON)
    with pytest.raises(sessions.Refusal, match='parked by the coordinator: ask it'):
        park(tmp_path, off=True, sid=SID_D, pid=100)
    assert set(parks_data(tmp_path)) == {SID_A}


def test_list_marks_a_closed_sessions_park(tmp_path, capsys):
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    (tmp_path / 'sessions' / '100.json').unlink()  # guns closes
    capsys.readouterr()
    assert park(tmp_path) == 0
    assert out_of(capsys) == [f'guns: by coordinator since {clock(NOW)}: {REASON} (closed)']


def test_bare_park_with_none_parked_says_so(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    assert park(tmp_path) == 0
    assert capsys.readouterr().out == 'No session is parked.' + chr(10)


def test_bare_park_writes_nothing(tmp_path, capsys, monkeypatch):
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    with sessions._writing(project(tmp_path)) as conn:
        before = store.read_coordinator(conn)
    refuse_database(monkeypatch)
    capsys.readouterr()
    assert park(tmp_path) == 0 and guns_park(tmp_path) == 0
    assert len(out_of(capsys)) == 2
    monkeypatch.undo()
    with sessions._writing(project(tmp_path)) as conn:
        assert store.read_coordinator(conn) == before


def test_park_takes_the_grant_back_and_removes_its_plan_items(tmp_path, capsys):
    setting(tmp_path)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_plan(tmp_path, terrain, NOW, 'add', session='guns', count=2, tasks='j1, j2', state_of=alive)
    sessions.run_plan(tmp_path, terrain, NOW, 'add', session='ships', count=1, tasks='j3', state_of=alive)
    sessions.run_advance(tmp_path, terrain, NOW, state_of=alive)
    sessions.run_go(tmp_path, me(tmp_path), NOW, entry='j1', state_of=alive)  # one of its two started
    capsys.readouterr()
    assert park(tmp_path, 'guns', REASON) == 0
    assert out_of(capsys) == [f'Parked guns: grant taken back (1 of 2 left), p1 removed from the plan; {OFF_TAIL}']
    assert [(item['id'], item['state']) for item in role(tmp_path).data['plan']] == [('p2', 'granted')]
    assert [grant.name for grant in role(tmp_path).grants] == ['ships']
    assert role(tmp_path).data['released'] == {SID_A: '2026-10-06T20:00:00Z'}


def test_park_with_no_grant_says_so(tmp_path, capsys):
    setting(tmp_path)
    capsys.readouterr()
    park(tmp_path, 'guns', REASON)
    assert out_of(capsys) == [f'Parked guns: no grant to take back; {OFF_TAIL}']


def test_queued_jobs_stay_queued_after_park(tmp_path):
    setting(tmp_path)
    sessions.run_queue(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', job='Sights', state_of=alive, work=True)
    before = role(tmp_path).data['queue']
    park(tmp_path, 'guns', REASON)
    assert role(tmp_path).data['queue'] == before


def test_grant_to_a_parked_session_is_refused(tmp_path):
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 1, 'j1', state_of=alive)
    assert str(refused.value) == f"guns is parked ({REASON}): `park guns --off` first, on the user's word."
    assert role(tmp_path).grants == ()


def name_ships(root, name):
    """ships renamed `name`: its title and its record's name."""
    write_transcript(root, SID_B, jsonl(title(SID_B, name)))
    put_file(root, SID_B, 'Craft.', status=status('hull'), pid=101, procStart=str(START + 101), name=name)


def test_park_texts_name_a_name_with_a_space_by_its_id(tmp_path, capsys):
    # j55 final F1: the command each text hands out must parse; spec G4: never a quoted name, the id's start instead.
    setting(tmp_path)
    name_ships(tmp_path, 'sinter tests')
    capsys.readouterr()
    assert park(tmp_path, 'sinter tests', REASON) == 0
    assert out_of(capsys)[-1].endswith(f'until `park {SID_B[:8]} --off`.')
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'sinter tests', 1, 'j3', state_of=alive)
    assert str(refused.value) == f"sinter tests is parked ({REASON}): `park {SID_B[:8]} --off` first, on the user's word."


def test_unpark_drops_the_release_so_the_session_is_ready_again(tmp_path, capsys):
    # j55 final F2: park's take-back stamps `released`; lifting the park drops it, else never ready again.
    setting(tmp_path)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'j1', state_of=alive)
    park(tmp_path, 'guns', REASON)
    assert SID_A in role(tmp_path).data['released']
    later = NOW + timedelta(minutes=30)
    assert park(tmp_path, 'guns', off=True, now=later) == 0
    assert SID_A not in role(tmp_path).data.get('released', {})
    capsys.readouterr()
    assert sessions.run_advance(tmp_path, terrain, later, as_json=True, state_of=alive) == 0
    [need] = json.loads(capsys.readouterr().out)['needs']
    assert need['text'].startswith('3 places free; ready: guns')


def test_the_coordinator_lifts_its_own_park_set_before_it_took_the_role(tmp_path, capsys):
    # j55 final T1-M4: guns parked itself, then took the role; it may lift that park, never set one.
    setting(tmp_path)
    guns_park(tmp_path, reason='waiting on a build')
    with sessions._writing(project(tmp_path)) as conn:
        data = store.read_coordinator(conn)
    coordinator_file(tmp_path, SID_A, 100, START + 100, **{key: value for key, value in data.items()
                                                           if key not in ('holder', 'holderPid', 'holderProcStart')})
    assert set(parks_data(tmp_path)) == {SID_A}
    capsys.readouterr()
    assert guns_park(tmp_path, off=True) == 0
    assert out_of(capsys) == ['Unparked guns.']
    assert parks_data(tmp_path) == {}
    with pytest.raises(sessions.Refusal, match='The coordinator is never parked'):
        guns_park(tmp_path, reason='x')


def test_board_reads_a_park_through_a_former_id(tmp_path):
    # j55 final T2-M3: parked before a /clear; the board's row under the new id still shows it.
    setting(tmp_path)
    park(tmp_path, 'guns', REASON)
    clear_guns(tmp_path)
    env = me(tmp_path, sid=SID_C, pid=102)
    caller = sessions.find_caller(tmp_path, env)
    directory = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    data = sessions.board_data(tmp_path, caller, directory, sessions.load_session_files(caller.root), NOW, alive)
    [row] = [row for row in data['sessions'] if row['id'] == SID_D]
    assert row['park'] is not None and row['park']['reason'] == REASON
