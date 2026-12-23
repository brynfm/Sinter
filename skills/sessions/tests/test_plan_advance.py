"""Tests for `plan` and `advance` (spec docs/2026-10-23-routine-done-design.md D1, D2, D5; j549)."""
import json
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_place_full as place_full
import sessions_store as store
from helpers import (DECISION_HEADER, NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file,
                     crew, decision_note, jsonl, me, project, put_file, title, triaged, wait_on, write_record,
                     write_transcript)

AT = '2026-10-06T19:00:00Z'


def status(*next_lines, stuck='', on=''):
    return {'doing': '', 'next': list(next_lines), 'stuck': stuck, 'at': AT, **({'stuckOn': on} if on else {})}


def setting(root, at_once=3, total=None, ui=False):
    """guns (100) j1 j2, ships (101) j3, terrain (102) the coordinator; UI (103) j4 with `ui`; a day open; each
    triaged (j478 T: go after a plan, not triage first)."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, triage=triaged())
    put_file(root, SID_A, 'Weapons.', status=status('recoil', 'spread'))
    put_file(root, SID_B, 'Craft.', status=status('hull'))
    if ui:
        write_record(root, 103, SID_D)
        write_transcript(root, SID_D, jsonl(title(SID_D, 'UI')))
        put_file(root, SID_D, 'UI.', status=status('panel'))
    sessions.run_day(root, me(root, sid=SID_C, pid=102), NOW, 'open', at_once=at_once, total=total,
                     unlimited=total is None, state_of=alive)


def plan(root, action='list', session=None, count=None, tasks=None, item=None, sid=SID_C, pid=102, before=None):
    return sessions.run_plan(root, me(root, sid=sid, pid=pid), NOW, action, session=session, count=count,
                             tasks=tasks, item=item, before=before, state_of=alive)


def advance(root, capsys, as_json=False, now=NOW):
    capsys.readouterr()
    assert sessions.run_advance(root, me(root, sid=SID_C, pid=102), now, as_json=as_json, state_of=alive) == 0
    out = capsys.readouterr().out
    return json.loads(out) if as_json else out.splitlines()


def role(root):
    return sessions.load_coordinator(project(root))


def close(root, number, how='done'):
    with sessions._writing(project(root)) as conn:
        store.close_job(conn, number, how, '2026-10-06T19:30:00Z', 'command')


def states(root):
    return [(item['id'], item['state']) for item in role(root).data.get('plan', [])]


def send(name, jobs):
    return (f'Send {name} (acme-{dict(guns=100, ships=101, UI=103)[name] % 256:02x}): Cleared from terrain '
            f"({SID_C}): {jobs}; sessions.py jobs lists them; backlog has queued ones' text.")


# -- plan --------------------------------------------------------------------------------------------------------

def test_plan_adds_lists_and_drops_items_and_never_reuses_an_id(tmp_path, capsys):
    setting(tmp_path)
    assert plan(tmp_path, 'add', 'guns', 2, 'j1, j2') == 0
    plan(tmp_path, 'add', 'ships', 1, 'j3 the hull')
    assert plan(tmp_path, 'drop', item='p2') == 0
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    capsys.readouterr()
    assert plan(tmp_path) == 0
    assert capsys.readouterr().out == 'p1 pending guns 2: j1, j2\np3 pending ships 1: j3\n'


def test_plan_add_prints_the_decisions_for_its_tasks_and_list_and_drop_none(tmp_path, capsys):
    # j194 final review I1: plan add + advance is the coordinator's main grant path
    setting(tmp_path)
    path = decision_note(project(tmp_path))
    capsys.readouterr()
    assert plan(tmp_path, 'add', 'guns', 1, 'j1 redraw the logo') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ['Added p1: guns, 1 task: j1 redraw the logo.', DECISION_HEADER]
    assert len(out) == 3 and out[2].startswith(f'{path} -- ')
    assert plan(tmp_path) == 0 and plan(tmp_path, 'drop', item='p1') == 0
    assert DECISION_HEADER not in capsys.readouterr().out


def test_plan_add_before_an_item_goes_ahead_of_it_and_an_unknown_one_is_refused(tmp_path, capsys):
    # j573: overnight 2026-10-23 every reorder was a drop and re-add of each later item (~40 calls for 5 edits).
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'guns', 1, 'j2')
    assert plan(tmp_path, 'add', 'ships', 1, 'j3', before='p2') == 0
    assert capsys.readouterr().out.splitlines()[-1] == 'Added p3 before p2: ships, 1 task: j3.'
    assert states(tmp_path) == [('p1', 'pending'), ('p3', 'pending'), ('p2', 'pending')]
    with pytest.raises(sessions.Refusal, match='No plan item is called p9'):
        plan(tmp_path, 'add', 'ships', 1, 'j3', before='p9')
    assert [item['id'] for item in role(tmp_path).data['plan']] == ['p1', 'p3', 'p2']


def test_plan_add_before_is_parsed(tmp_path, monkeypatch):
    setting(tmp_path)
    seen = {}
    monkeypatch.setattr('sessions_advance.run_plan', lambda *args, **kwargs: seen.update(kwargs) or 0)
    sessions.main(['plan', 'add', 'ships', '--count', '1', '--tasks', 'j3', '--before', 'p2'],
                  me(tmp_path, sid=SID_C, pid=102), NOW)
    assert seen['before'] == 'p2'


@pytest.mark.parametrize('session, count, tasks, refusal', [
    ('guns', 0, 'j1', '--count must be 1 to 10'), ('guns', 11, 'j1', '--count must be 1 to 10'),
    ('guns', 1, 'the recoil', 'names no job'), ('guns', 1, 'j3', 'j3 is not an open job of guns'),
    ('guns', 1, 'j99', 'j99 is not an open job of guns')])
def test_plan_add_refuses_a_bad_count_no_job_or_a_job_not_open_or_not_that_sessions(tmp_path, session, count, tasks,
                                                                                      refusal):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match=refusal):
        plan(tmp_path, 'add', session, count, tasks)
    close(tmp_path, 1)
    with pytest.raises(sessions.Refusal, match='j1 is not an open job of guns'):
        plan(tmp_path, 'add', 'guns', 1, 'j1')
    assert role(tmp_path).data.get('plan', []) == []


def test_plan_is_the_coordinators_and_a_take_back_removes_its_granted_item(tmp_path, capsys):
    setting(tmp_path)
    with pytest.raises(sessions.Refusal, match='terrain is the coordinator, not this session'):
        plan(tmp_path, 'add', 'ships', 1, 'j3', sid=SID_A, pid=100)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 0, state_of=alive)
    assert states(tmp_path) == []  # j55 D3: gone with its grant, no advance between


def test_take_back_removes_its_granted_plan_items(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    close(tmp_path, 1)  # guns's job closed while its grant stands: its item is done, not removed
    terrain = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 0, state_of=alive)
    capsys.readouterr()
    sessions.run_grant(tmp_path, terrain, NOW, 'ships', 0, state_of=alive)
    assert capsys.readouterr().out.splitlines()[-1] == 'p2 (j3) removed from the plan: `plan add` to resume.'
    assert states(tmp_path) == [('p1', 'done')]


def test_eleven_minutes_after_take_back_nothing_is_regranted(tmp_path, capsys):
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    assert advance(tmp_path, capsys) == [send('guns', 'j1')]  # ships: no place free
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 0, state_of=alive)
    later = NOW + timedelta(minutes=11)  # the hand release has lapsed
    assert advance(tmp_path, capsys, now=later) == [send('ships', 'j3')]
    assert [grant.name for grant in role(tmp_path).grants] == ['ships']


def test_plan_drop_of_a_granted_item_takes_the_grant_back(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    assert plan(tmp_path, 'drop', item='p1') == 0
    assert capsys.readouterr().out.splitlines() == [
        'guns is no longer cleared; it holds a place only while busy or while the user talks to it.',
        'Dropped p1: guns j1.']
    assert states(tmp_path) == [] and role(tmp_path).grants == ()


def test_day_close_drops_the_plan_and_prints_the_pending_items(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    capsys.readouterr()
    sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'close', state_of=alive)
    assert capsys.readouterr().out.splitlines()[1] == 'Plan dropped, pending: p1 guns j1; p2 ships j3.'
    assert 'plan' not in role(tmp_path).data


# -- advance -----------------------------------------------------------------------------------------------------

def test_advance_grants_pending_items_in_order_up_to_the_places_and_a_second_run_writes_nothing(tmp_path, capsys):
    setting(tmp_path, at_once=1, ui=True)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    assert advance(tmp_path, capsys) == [send('guns', 'j1, j2')]
    assert [(g.name, g.count, g.tasks) for g in role(tmp_path).grants] == [('guns', 2, 'j1, j2')]
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'pending')]
    with sessions._writing(project(tmp_path)) as conn:
        before = store.read_coordinator(conn)
    assert advance(tmp_path, capsys) == ['Nothing to advance.']
    with sessions._writing(project(tmp_path)) as conn:
        assert store.read_coordinator(conn) == before


def test_a_finished_grant_is_released_its_item_done_and_the_freed_place_taken_by_the_next(tmp_path, capsys):
    setting(tmp_path, at_once=1)
    write_record(tmp_path, 100, SID_A, status='busy')  # guns: its Done turn is still running
    plan(tmp_path, 'add', 'guns', 3, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    close(tmp_path, 1)  # clearance left (3 of 3): released all the same
    assert advance(tmp_path, capsys) == ['Released guns: j1 done.', send('ships', 'j3')]
    assert states(tmp_path) == [('p1', 'done'), ('p2', 'granted')]
    assert 'released' not in role(tmp_path).data or SID_A not in role(tmp_path).data['released']
    assert 'advanced' not in role(tmp_path).data  # advance's own release blocks nothing, so nothing records it


def test_a_session_released_this_run_takes_its_next_item_with_the_open_jobs_only(tmp_path, capsys):
    setting(tmp_path, at_once=1)
    write_record(tmp_path, 100, SID_A, status='busy')
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    advance(tmp_path, capsys)
    close(tmp_path, 1)
    assert advance(tmp_path, capsys) == ['Released guns: j1 done.', send('guns', 'j2')]
    assert [(g.count, g.tasks) for g in role(tmp_path).grants] == [(2, 'j2')]


def test_all_dropped_needs_you_and_keeps_the_grant_and_another_sessions_job_or_none_is_left_alone(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'j1', state_of=alive)
    close(tmp_path, 1, 'dropped')
    out = advance(tmp_path, capsys, as_json=True)
    assert out['needs'] == [{'sig': f'dropped:{SID_A}:j1', 'text': "guns's j1 was dropped, nothing done."}]
    assert {g.name for g in role(tmp_path).grants} == {'guns', 'ships'}
    assert advance(tmp_path, capsys, as_json=True)['needs'] == out['needs']  # the same sig: one wake


@pytest.mark.parametrize('how', ['done', 'merged'])
@pytest.mark.parametrize('as_json', [False, True])
def test_a_grant_whose_jobs_all_closed_one_done_lapses_when_they_are_another_sessions(tmp_path, capsys, how, as_json):
    # j78: a grant naming another session's job held a place 11 h after it closed: done (or merged) -> it lapses,
    # in the mod's --json run too. All dropped stands (above): its need keeps telling the coordinator until it acts.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 1, 'j1', state_of=alive)
    close(tmp_path, 1, how)
    out = advance(tmp_path, capsys, as_json=as_json)
    if as_json:
        assert [r['name'] for r in out['released']] == ['guns']
        assert out['lapsed'] == [{'sessionId': SID_B, 'name': 'ships'}]
    else:
        assert out[0] == 'Released guns: j1 done.'
        assert 'grant lapsed: ships: its jobs are closed' in out
    assert role(tmp_path).grants == ()


def test_a_grant_naming_no_job_an_open_job_or_an_unknown_one_stands(tmp_path, capsys):
    setting(tmp_path, ui=True)
    granting = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_grant(tmp_path, granting, NOW, 'guns', 2, 'the recoil', state_of=alive)
    sessions.run_grant(tmp_path, granting, NOW, 'ships', 2, 'j1, j3', state_of=alive)
    sessions.run_grant(tmp_path, granting, NOW, 'UI', 1, 'j99', state_of=alive)
    close(tmp_path, 1)
    assert not any(line.startswith('grant lapsed') for line in advance(tmp_path, capsys))
    assert {g.name for g in role(tmp_path).grants} == {'guns', 'ships', 'UI'}


def test_each_skip_keeps_the_items_order(tmp_path, capsys):
    setting(tmp_path, ui=True)
    put_file(tmp_path, SID_B, 'Craft.', status=status('hull', stuck='the user decides', on='user'))
    put_file(tmp_path, SID_D, 'UI.', status=status('panel'), waiting=wait_on(SID_A, 'guns'))
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    assert advance(tmp_path, capsys) == [send('guns', 'j1'),  # j191: ships's stuck line waits on the user
                                         'Needs you: 2 places free, no session ready; p1 ships: stuck']
    assert states(tmp_path) == [('p1', 'pending'), ('p2', 'pending'), ('p3', 'granted')]


@pytest.mark.parametrize('how', ['closed', 'hand release', 'spoken', 'held', 'ask'])
def test_a_session_that_cannot_take_its_item_is_skipped(tmp_path, capsys, how):
    setting(tmp_path)
    if how == 'closed':
        (tmp_path / 'sessions' / '100.json').unlink()
    elif how == 'hand release':
        sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 1, 'j1', state_of=alive)
        sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 0, None, state_of=alive)
    elif how == 'spoken':
        sessions.run_spoke(tmp_path, me(tmp_path), NOW - timedelta(minutes=5))
    elif how == 'held':
        with sessions._writing(project(tmp_path)) as conn:
            store.set_after(conn, 1, [3])  # j1 comes after ships's j3
    else:
        sessions.run_ask(tmp_path, me(tmp_path), NOW, None, 'Which colour?', None)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    assert advance(tmp_path, capsys)[0] == send('ships', 'j3')
    assert states(tmp_path)[0] == ('p1', 'pending')


def test_the_total_is_respected_and_a_refused_grant_needs_you(tmp_path, capsys):
    setting(tmp_path, total=2)
    plan(tmp_path, 'add', 'guns', 3, 'j1, j2')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    out = advance(tmp_path, capsys, as_json=True)
    assert [s['name'] for s in out['sends']] == ['ships']
    assert out['needs'][0] == {'sig': f'refused:{SID_A}:j1,j2', 'text': "p1 guns: That would pass today's total of 2: "
                               '0 started, 0 cleared for other sessions, and 3 more. Grant fewer, or ask the user.'}


def test_every_place_held_and_an_item_blocked_by_that_alone_writes_a_place_full_interval(tmp_path, capsys):
    # j791 T1: advance notes the full places; a run with a free place adds none
    setting(tmp_path, at_once=1)
    write_record(tmp_path, 101, SID_B, status='busy')  # ships's turn holds the one place
    plan(tmp_path, 'add', 'guns', 1, 'j1')  # guns: no place free
    advance(tmp_path, capsys)
    advance(tmp_path, capsys, now=NOW + timedelta(minutes=5))
    assert place_full.minutes(project(tmp_path), NOW - timedelta(hours=1), NOW + timedelta(hours=1)) == 5
    write_record(tmp_path, 101, SID_B)  # the place frees
    advance(tmp_path, capsys, now=NOW + timedelta(minutes=8))
    assert place_full.minutes(project(tmp_path), NOW - timedelta(hours=1), NOW + timedelta(hours=1)) == 5


def test_plan_sync_both_ways(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 0, None, state_of=alive)  # by hand
    close(tmp_path, 3)  # ships's job closed while its grant stands
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 0, None, state_of=alive)
    advance(tmp_path, capsys)
    assert states(tmp_path) == [('p2', 'done')]  # guns: taken back by hand, its item removed (j55 D3)


def test_a_paused_day_grants_nothing_and_says_so(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'pause', until='tomorrow', reason='usage',
                     state_of=alive)
    lines = advance(tmp_path, capsys)
    assert len(lines) == 1 and lines[0].startswith('Paused until') and role(tmp_path).grants == ()
    assert advance(tmp_path, capsys, as_json=True)['needs'] == []


def test_a_free_place_no_item_can_take_needs_you_naming_the_ready_and_each_blocker(tmp_path, capsys):
    setting(tmp_path)
    (tmp_path / 'sessions' / '101.json').unlink()  # ships closes
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    out = advance(tmp_path, capsys, as_json=True)
    assert out['needs'] == [{'sig': f'free:{SID_A}:j3', 'text': '3 places free; ready: guns; p1 ships: not running'},
                            {'sig': f'closed:{SID_B}:j3', 'text': 'open me: ships, 1 ready (top: j3 hull)'}]  # j161 R9


def park(root, session):
    assert sessions.run_park(root, me(root, sid=SID_C, pid=102), NOW, session, 'waits for review', None, False,
                             state_of=alive) == 0


def test_advance_never_grants_a_parked_session(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    park(tmp_path, 'guns')
    # the user talks to guns: it holds a place (2 free), and its blocker is parked, named before spoken
    sessions.run_spoke(tmp_path, me(tmp_path), NOW - timedelta(minutes=5))
    out = advance(tmp_path, capsys, as_json=True)
    assert out['sends'] == [] and role(tmp_path).grants == ()
    assert out['needs'] == [{'sig': f'free:{SID_B}:j1', 'text': '2 places free; ready: ships; p1 guns: parked'}]


def test_advance_ready_excludes_parked(tmp_path, capsys):
    setting(tmp_path)
    park(tmp_path, 'ships')
    out = advance(tmp_path, capsys, as_json=True)
    assert out['needs'] == [{'sig': f'free:{SID_A}:', 'text': '3 places free; ready: guns'}]


def test_a_hand_release_keeps_a_session_out_of_the_free_need_for_active_minutes_only(tmp_path, capsys):
    # j191: a take-back's stamp, never pruned without a later grant, kept every session from ready for 22 h
    setting(tmp_path)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'j1', state_of=alive)
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 0, None, state_of=alive)
    soon = advance(tmp_path, capsys, as_json=True, now=NOW + timedelta(minutes=5))
    assert soon['needs'] == [{'sig': f'free:{SID_B}:', 'text': '3 places free; ready: ships'}]
    later = advance(tmp_path, capsys, as_json=True, now=NOW + timedelta(minutes=11))
    assert later['needs'] == [{'sig': f'free:{",".join(sorted([SID_A, SID_B]))}:',
                               'text': '3 places free; ready: guns, ships'}]


def _no_one_ready_but_guns_item(root, how, at_once=3):
    """A free place, ships with no next job, guns's item p1 (j1) held as `how` says."""
    setting(root, at_once=at_once)
    close(root, 3)  # ships's only next job: not ready
    terrain = me(root, sid=SID_C, pid=102)
    if how == 'ask':
        sessions.run_ask(root, me(root), NOW, None, 'Which colour?', None)
    elif how == 'stuck':
        put_file(root, SID_A, 'Weapons.', status=status('recoil', 'spread', stuck='the user decides', on='user'))
    elif how == 'not running':
        (root / 'sessions' / '100.json').unlink()
    elif how == 'parked':
        park(root, 'guns')
    elif how == 'hand release':
        sessions.run_grant(root, terrain, NOW, 'guns', 1, 'j1', state_of=alive)
        sessions.run_grant(root, terrain, NOW, 'guns', 0, None, state_of=alive)
    elif how == 'spoken':
        sessions.run_spoke(root, me(root), NOW - timedelta(minutes=5))
    plan(root, 'add', 'guns', 1, 'j1')


@pytest.mark.parametrize('how, why', [('ask', 'asks the user'), ('stuck', 'stuck')])
def test_a_free_place_with_no_one_ready_and_an_item_waiting_on_the_user_needs_you(tmp_path, capsys, how, why):
    # j191: p63 waited on an unanswered ask, no session was ready, and nothing woke the coordinator for hours
    _no_one_ready_but_guns_item(tmp_path, how)
    out = advance(tmp_path, capsys, as_json=True)
    assert out['sends'] == []
    assert out['needs'] == [{'sig': f'blocked:{SID_A}:j1', 'text': f'3 places free, no session ready; p1 guns: {why}'}]
    assert advance(tmp_path, capsys) == [f'Needs you: 3 places free, no session ready; p1 guns: {why}']


@pytest.mark.parametrize('how', ['not running', 'parked', 'hand release', 'spoken'])
def test_no_blocked_need_for_an_item_not_running_parked_or_released_by_hand(tmp_path, capsys, how):
    # not running: the open-me need; parked: the user's; a hand release or the user's prompt lapses alone
    _no_one_ready_but_guns_item(tmp_path, how)
    needs = advance(tmp_path, capsys, as_json=True)['needs']
    assert not [need for need in needs if need['sig'].startswith('blocked')], needs


def test_no_blocked_need_with_every_place_held_or_the_day_paused(tmp_path, capsys):
    # j191 review M5: the blocked need asks for a free place, and a paused day raises nothing
    _no_one_ready_but_guns_item(tmp_path, 'ask', at_once=1)
    write_record(tmp_path, 101, SID_B, status='busy')  # ships's turn holds the one place
    assert advance(tmp_path, capsys, as_json=True)['needs'] == []
    write_record(tmp_path, 101, SID_B)
    sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'pause', until='tomorrow', reason='usage',
                     state_of=alive)
    assert advance(tmp_path, capsys, as_json=True)['needs'] == []


def test_a_ready_session_keeps_the_blockers_in_the_free_need_only(tmp_path, capsys):
    setting(tmp_path)
    sessions.run_ask(tmp_path, me(tmp_path), NOW, None, 'Which colour?', None)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    assert advance(tmp_path, capsys, as_json=True)['needs'] == [
        {'sig': f'free:{SID_B}:j1', 'text': '3 places free; ready: ships; p1 guns: asks the user'}]


def test_an_item_follows_its_session_across_a_clear(tmp_path, capsys):
    setting(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status=status('recoil', 'spread'), pid=100, procStart=str(START + 100),
             name='guns')
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    write_record(tmp_path, 100, SID_D)  # guns ran /clear: conversation D, process 100
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'guns')))
    out = advance(tmp_path, capsys, as_json=True)
    assert [(s['sessionId'], s['name']) for s in out['sends']] == [(SID_D, 'guns')]


def test_the_json_shape(tmp_path, capsys):
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    out = advance(tmp_path, capsys, as_json=True)
    assert out == {'released': [], 'needs': [], 'sends': [{
        'sessionId': SID_A, 'name': 'guns', 'address': 'acme-64',
        'text': f"Cleared from terrain ({SID_C}): j1, j2; sessions.py jobs lists them; backlog has queued ones' text."}],
        'cleared': [{'sessionId': SID_A, 'name': 'guns', 'address': 'acme-64', 'left': 2,
                     'open': ['j1', 'j2']}]}
    close(tmp_path, 1)
    close(tmp_path, 2)
    # The mod reads a Done's sender from the message's from-name, which is this address, not the name.
    assert advance(tmp_path, capsys, as_json=True)['released'] == [
        {'sessionId': SID_A, 'name': 'guns', 'address': 'acme-64'}]


def test_only_the_free_place_need_has_a_sig_starting_free(tmp_path, capsys):
    # The mod sends `free*` needs to its deduped free wake and every other need to a once-per-sig wake.
    setting(tmp_path, total=2)
    plan(tmp_path, 'add', 'guns', 3, 'j1, j2')
    kinds = {need['sig'].split(':')[0]: need['text'] for need in advance(tmp_path, capsys, as_json=True)['needs']}
    assert sorted(kinds) == ['free', 'refused']
    assert kinds['free'].startswith('3 places free') and "today's total of 2" in kinds['refused']


def test_the_command_line_takes_plan_and_advance(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr('sessions_advance.run_plan', lambda *args, **kwargs: seen.update(kwargs) or 0)
    monkeypatch.setattr('sessions_advance.run_advance', lambda *args, **kwargs: seen.update(kwargs) or 0)
    assert cli(tmp_path, 'plan', 'add', 'guns', '--count', '2', '--tasks', 'j1, j2') == 0
    assert (seen['session'], seen['count'], seen['tasks']) == ('guns', 2, 'j1, j2')
    assert cli(tmp_path, 'plan', 'drop', 'p3') == 0 and seen['item'] == 'p3'
    assert cli(tmp_path, 'advance', '--json') == 0 and seen['as_json'] is True


def test_the_board_shows_the_plan_line(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive)
    assert 'Plan: p1 guns j1, j2 granted; p2 ships j3 granted.' in capsys.readouterr().out.splitlines()


def test_the_coordinators_instructions_run_advance_on_a_done():
    text = ' '.join((Path(sessions.__file__).parent / 'coordinator.md').read_text(encoding='utf-8').split())
    during = text.split('## 4.')[1].split('## 5.')[0]
    assert '`sessions.py advance`' in during
    # A refused item and a change of plan each have an instruction (final review 9).
    assert 'A refused item: wait for a place or ask the user' in during
    assert '`plan drop p<n>`' in during


def test_advance_names_parked_before_holds_a_grant(tmp_path, capsys):
    # j55 final T2-M2: a grant written before the park (park takes it back; this record keeps both) reads parked.
    setting(tmp_path)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 1, 'j2', state_of=alive)
    data = role(tmp_path).data
    coordinator_file(tmp_path, SID_C, 102, START + 102, **{
        **{key: value for key, value in data.items() if key not in ('holder', 'holderPid', 'holderProcStart')},
        'parks': {SID_A: {'by': 'coordinator', 'since': AT, 'until': None, 'reason': 'waits for review'}}})
    assert role(tmp_path).grants and sessions.park_of(role(tmp_path), SID_A, None, NOW) is not None
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    out = advance(tmp_path, capsys, as_json=True)
    assert out['needs'][-1]['text'].endswith('p1 guns: parked')


# -- j293 (2026-12-04): advance never grants past the day's at-once ---------------------------------------------------

def granted(root):
    return [grant.name for grant in role(root).grants]


def test_a_busy_session_is_not_granted_while_another_busy_one_fills_the_only_place(tmp_path, capsys):
    # 19:29: ships busy with no grant; guns busy on its own job: one place, guns holds it, so ships waits.
    setting(tmp_path, at_once=1)
    write_record(tmp_path, 100, SID_A, status='busy')
    write_record(tmp_path, 101, SID_B, status='busy')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    out = advance(tmp_path, capsys, as_json=True)
    assert out['sends'] == [] and granted(tmp_path) == []


def test_a_still_busy_session_is_not_granted_again_past_the_place_once_its_take_back_lapses(tmp_path, capsys):
    # 19:51: ships granted while guns idle, then both busy; ships taken back; ships still busy 11 minutes on.
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    assert [each['name'] for each in advance(tmp_path, capsys, as_json=True)['sends']] == ['ships']
    write_record(tmp_path, 100, SID_A, status='busy')
    write_record(tmp_path, 101, SID_B, status='busy')
    assert sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'ships', 0, state_of=alive) == 0
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    out = advance(tmp_path, capsys, as_json=True, now=NOW + timedelta(minutes=11))  # the hand release has lapsed
    assert out['sends'] == [] and granted(tmp_path) == []


def limited_guns(root, capsys):
    """21:58: guns granted j1, started it (clearance spent), then stopped at its usage limit (reset 22:00), idle."""
    setting(root, at_once=1)
    plan(root, 'add', 'guns', 1, 'j1')
    assert [each['name'] for each in advance(root, capsys, as_json=True)['sends']] == ['guns']
    assert sessions.run_go(root, me(root, sid=SID_A, pid=100), NOW, entry='j1', state_of=alive) == 0
    assert sessions.run_usage(root, me(root, sid=SID_A, pid=100), NOW, five_hour=100.0,
                              five_hour_resets='2026-10-06T22:00:00Z') == 0
    plan(root, 'add', 'ships', 1, 'j3')


def test_a_granted_session_idle_at_its_usage_limit_keeps_its_place_until_the_reset(tmp_path, capsys):
    limited_guns(tmp_path, capsys)
    out = advance(tmp_path, capsys, as_json=True, now=NOW + timedelta(minutes=1))
    assert out['sends'] == [] and granted(tmp_path) == ['guns']


def _guns_place_name(root, now):
    import sessions_day
    directory = sessions.build_directory(root, me(root, sid=SID_C, pid=102), now, alive)
    guns = next(row for row in directory.running if row.session_id == SID_A)
    return sessions_day._place_name(sessions.load_coordinator(project(root)), guns, directory, now)


def _limited_until(reset, now):
    """The expected text in this machine's zone: the clock alone on the same local day, else the date first."""
    moment, today = sessions._parse_stamp(reset).astimezone(), now.astimezone().date()
    return f'guns: limited until {moment.strftime("%H:%M" if moment.date() == today else "%a %d %b %H:%M")}'


def test_a_limited_place_names_its_reset(tmp_path, capsys):
    # j300 m2: the coordinator tells a reset in minutes from one days off.
    limited_guns(tmp_path, capsys)
    soon = '2026-10-06T20:10:00Z'  # the same local day from UTC-12 to UTC+3:49
    assert sessions.run_usage(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, five_hour=100.0,
                              five_hour_resets=soon) == 0
    now = NOW + timedelta(minutes=1)
    assert _guns_place_name(tmp_path, now) == _limited_until(soon, now)


def test_a_limited_place_on_another_day_names_the_date(tmp_path, capsys):
    limited_guns(tmp_path, capsys)
    week = '2026-10-09T22:00:00Z'
    assert sessions.run_usage(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, seven_day=100.0,
                              seven_day_resets=week) == 0
    now = NOW + timedelta(hours=3)
    assert _guns_place_name(tmp_path, now) == _limited_until(week, now)
    assert ' Oct ' in _limited_until(week, now)


def test_the_limit_hold_lapses_at_the_reset(tmp_path, capsys):
    limited_guns(tmp_path, capsys)
    out = advance(tmp_path, capsys, as_json=True, now=NOW + timedelta(hours=2, minutes=1))  # 22:01
    assert [each['name'] for each in out['sends']] == ['ships']


# -- j161 ruling R9: a closed session with ready work raises its own Needs-you line ----------------------------------

def _closed_ui_setting(root, open_day=True, held=False):
    """guns, ships running with nothing to do, terrain the coordinator; UI (SID_D) closed with one next job."""
    from test_board_json import closed_session, own_job
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    if held:
        put_file(root, SID_A, 'Weapons.')
        first = own_job(root, SID_A, 'the recoil', stage='spec')  # UNBUILT: guns is not ready either
        closed_session(root)
        own_job(root, SID_D, 'the panel', after=[first])
    else:
        closed_session(root, status=status('panel'))
    if open_day:
        sessions.run_day(root, me(root, sid=SID_C, pid=102), NOW, 'open', at_once=3, total=None, unlimited=True,
                         state_of=alive)


def test_closed_ready_needs_you_without_free_ready(tmp_path, capsys):
    _closed_ui_setting(tmp_path)
    out = advance(tmp_path, capsys, as_json=True)
    assert out['needs'] == [{'sig': f'closed:{SID_D}:j1', 'text': 'open me: UI, 1 ready (top: j1 panel)'}]


def test_closed_ready_raises_nothing_while_the_day_is_closed(tmp_path, capsys):
    _closed_ui_setting(tmp_path, open_day=False)
    assert advance(tmp_path, capsys, as_json=True)['needs'] == []


def test_held_only_closed_session_raises_no_need(tmp_path, capsys):
    _closed_ui_setting(tmp_path, held=True)
    assert advance(tmp_path, capsys, as_json=True)['needs'] == []



def test_a_closed_coordinator_raises_no_open_me_need(tmp_path, capsys):
    # M4: the holder's record names a closed conversation while its process runs another (a /clear)
    from test_board_json import closed_session
    crew(tmp_path)
    coordinated(tmp_path)
    closed_session(tmp_path, status=status('the day'))
    coordinator_file(tmp_path, SID_D, 102, START + 102)
    sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'open', at_once=3, total=None, unlimited=True,
                     state_of=alive)
    assert not [need for need in advance(tmp_path, capsys, as_json=True)['needs'] if need['sig'].startswith('closed:')]


def test_past_the_share_raises_no_open_me_need(tmp_path, capsys, monkeypatch):
    # M4: R9 the share spent: the share need alone
    import sessions_advance
    _closed_ui_setting(tmp_path)
    monkeypatch.setattr(sessions_advance, 'past_share', lambda root, now: 50)
    assert [need['sig'] for need in advance(tmp_path, capsys, as_json=True)['needs']] == ['share:50']


def test_a_session_released_this_run_while_its_agents_work_keeps_its_place(tmp_path, capsys):
    # j395 review M1: its main loop idle, its agents at work: the release ends no Done turn, so the place stays held
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 3, 'j1')
    plan(tmp_path, 'add', 'ships', 1, 'j3')
    advance(tmp_path, capsys)
    assert sessions.run_agents(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, 2) == 0
    close(tmp_path, 1)
    assert advance(tmp_path, capsys)[0] == 'Released guns: j1 done.'
    assert states(tmp_path) == [('p1', 'done'), ('p2', 'pending')]


# -- j500: a used-up grant and a take-back keep the session's other plan items ----------------------------------------

def test_a_used_up_grant_does_not_hold_back_the_sessions_next_plan_item(tmp_path, capsys):
    # j500 C2: guns spent its one go on j1 (0 of 1 left, j1 still open); p2 continues j1 and is granted, not skipped.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    assert [each['name'] for each in advance(tmp_path, capsys, as_json=True)['sends']] == ['guns']
    assert sessions.run_go(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, entry='j1', state_of=alive) == 0
    plan(tmp_path, 'add', 'guns', 2, 'j1')
    assert [each['name'] for each in advance(tmp_path, capsys, as_json=True)['sends']] == ['guns']
    assert states(tmp_path) == [('p1', 'done'), ('p2', 'granted')]  # T1: p1's clearance was spent on it
    assert [(grant.name, grant.count) for grant in role(tmp_path).grants] == [('guns', 2)]


def test_a_grant_with_clearance_left_still_holds_back_the_next_item(tmp_path, capsys):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'guns', 1, 'j2')
    assert advance(tmp_path, capsys)[-1].endswith('p2 guns: holds a grant')
    assert states(tmp_path) == [('p1', 'granted'), ('p2', 'pending')]


def test_a_replaced_spent_grant_leaves_one_granted_item_and_never_re_sends_the_old_one(tmp_path, capsys):
    # j500 T1: p1 (j1) spent, p2 (j2) replaces its grant. p1 goes done, so a closed guns would reserve one place
    # (_waiting counts granted items), and closing j2 never sends j1 again.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    assert sessions.run_go(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, entry='j1', state_of=alive) == 0
    plan(tmp_path, 'add', 'guns', 1, 'j2')
    assert [each['name'] for each in advance(tmp_path, capsys, as_json=True)['sends']] == ['guns']
    assert states(tmp_path) == [('p1', 'done'), ('p2', 'granted')]
    close(tmp_path, 2)
    out = advance(tmp_path, capsys, as_json=True)
    assert [each['name'] for each in out['released']] == ['guns'] and out['sends'] == []
    assert states(tmp_path) == [('p1', 'done'), ('p2', 'done')]


@pytest.mark.parametrize('tasks, spent_on', [('menu work', 'j1'), ('j1 j2', 'j2'), ('j2', 'j2')])
def test_a_spent_hand_grant_not_only_on_the_items_jobs_returns_it_to_pending(tmp_path, capsys, tasks, spent_on):
    # j589 (j500 re-review R1, R2): a hand grant replaced p1's unused grant and was spent. A no-job grant clears any
    # job, one naming another job too may have gone to it, one naming only j2 never covered p1: none proves p1 was
    # worked, so p1 waits again (pending) when p2 replaces the spent grant.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 1, tasks, state_of=alive)
    assert sessions.run_go(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, entry=spent_on, state_of=alive) == 0
    plan(tmp_path, 'add', 'guns', 1, 'j2')
    assert [each['name'] for each in advance(tmp_path, capsys, as_json=True)['sends']] == ['guns']
    assert states(tmp_path) == [('p1', 'pending'), ('p2', 'granted')]


def test_take_back_keeps_the_sessions_pending_items(tmp_path, capsys):
    # j500 C3: only the granted item goes; p2, pending for the same session, stays.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    plan(tmp_path, 'add', 'guns', 1, 'j2')
    advance(tmp_path, capsys)
    sessions.run_grant(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'guns', 0, state_of=alive)
    assert states(tmp_path) == [('p2', 'pending')]


def test_take_back_after_a_hand_grant_returns_the_older_item_to_pending(tmp_path, capsys):
    # j500 C3: p1 was granted, then the coordinator cleared guns by hand for j2; taking that grant back removes
    # nothing of p1's (its job j1 never came under the grant taken back): p1 waits again.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'j2', state_of=alive)
    capsys.readouterr()
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 0, state_of=alive)
    assert 'removed from the plan' not in capsys.readouterr().out
    assert states(tmp_path) == [('p1', 'pending')]


def test_take_back_of_a_hand_grant_naming_no_job_removes_the_granted_items(tmp_path, capsys):
    # j500 T2: a grant whose --tasks names no job clears any job (j199), so it covers every item: j55 D3 removal.
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    advance(tmp_path, capsys)
    terrain = me(tmp_path, sid=SID_C, pid=102)
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 1, 'menu work', state_of=alive)
    capsys.readouterr()
    sessions.run_grant(tmp_path, terrain, NOW, 'guns', 0, state_of=alive)
    assert 'p1 (j1) removed from the plan' in capsys.readouterr().out
    assert states(tmp_path) == []
