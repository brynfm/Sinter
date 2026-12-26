"""j478 task 14 (spec F1, F2): the coordinator acts on another session's job only when that session is long closed
(`--for-owner`: owner not running, last active over CLOSED_LONG_DAYS ago, job intake and never started), every action
undoable and the owner told by a notice; it flags any open job of another session for triage (`--to-triage`), which
closes and moves nothing; `job jN --owner S` moves a job with its history and notes. Temp project only, injected now."""
import os
from datetime import timedelta

import pytest

import sessions
import sessions_fold as fold
import sessions_notes_store as notes_store
import sessions_store as store
import sessions_tagged as tagged
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, alive, cli, jsonl, me, project, put_file, title,
                     write_transcript)
from sessions_base import CLOSED_LONG_DAYS, CURRENT_NOTE, _stamp
from test_plan_advance import advance, plan, role, send, setting
from job_helpers import database, due, history, setup_project, stamped, tags

GUNS, SHIPS, TERRAIN = (SID_A, 100), (SID_B, 101), (SID_C, 102)  # terrain is the coordinator
OLD = NOW - timedelta(days=40)
NAMESAKE = 'b7c1f0de-3a52-4c1b-9d0e-6f2a8c4e1d35'
LONG = CLOSED_LONG_DAYS + 5  # days since the closed owner's last activity: past the window


def refusal(name, number):
    return (f'{name} is open or was active within {CLOSED_LONG_DAYS} days. Tell the owner instead, or flag it:\n'
            f'  sessions.py queue {name} --note "<what and why>"\n  sessions.py job j{number} --to-triage --why "<line>"')


def closed_owner(root, days=LONG, sid=SID_D, name='UI'):
    """A closed session, its transcript last written `days` before NOW."""
    path = write_transcript(root, sid, jsonl(title(sid, name)))
    moment = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (moment, moment))
    put_file(root, sid, f'{name}.')


def scene(root, days=LONG):
    setup_project(root, jobs=0)
    closed_owner(root, days)


def made(root, sid, text, stage='intake', when=OLD, current=False):
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), text, stage, _stamp(when), 'command', current)


def write(root, action):
    with sessions._writing(project(root)) as conn:
        return action(conn)


def job(root, words, by=TERRAIN, now=NOW, **options):
    sid, pid = by
    return sessions.run_job(root, me(root, sid=sid, pid=pid), now, words, state_of=alive, **options)


def row(root, number):
    with sessions._reading(project(root)) as conn:
        return store.job(conn, number)


def notices(root, sid=SID_D):
    with sessions._reading(project(root)) as conn:
        return [(found['origin'], found['title']) for found in notes_store.notes_of(conn, [store.key_of(conn, sid)])]


def folded(root, job_id, new):
    def fold_it(conn):
        notes_store.add_link(conn, job_id, new, 'folds', _stamp(OLD), None)
    write(root, fold_it)


def drop(root, number, by=TERRAIN, now=NOW):
    return job(root, [f'j{number}', 'drop'], by=by, now=now, for_owner=True, because='cancelled',
               why='the owner cancelled it in n3')


# -- who may: the coordinator, for a long-closed owner, on a never-started intake job ---------------------------------

def test_for_owner_refused_for_non_coordinator(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=r"--for-owner is the coordinator's"):
        drop(tmp_path, number, by=GUNS)
    assert database(tmp_path) == before


def test_for_owner_refused_for_running_owner(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_B, 'Dock lights')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        drop(tmp_path, number)
    assert str(refused.value) == refusal('ships', number)
    assert database(tmp_path) == before


def test_for_owner_refused_within_closed_long_days(tmp_path):
    scene(tmp_path, days=CLOSED_LONG_DAYS - 1)
    number = made(tmp_path, SID_D, 'Dock lights')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        drop(tmp_path, number)
    assert str(refused.value) == refusal('UI', number)
    with pytest.raises(sessions.Refusal):  # CLOSED_LONG_DAYS to the day: still within
        drop(tmp_path, number, now=NOW + timedelta(days=1))
    assert database(tmp_path) == before
    assert drop(tmp_path, number, now=NOW + timedelta(days=2)) == 0  # past the window: allowed
    assert row(tmp_path, number)['closed_how'] == 'dropped'


def test_for_owner_refused_for_unknown_last_activity(tmp_path):
    setup_project(tmp_path, jobs=0)
    put_file(tmp_path, SID_D, 'UI.')  # no transcript: last activity unknown
    number = made(tmp_path, SID_D, 'Dock lights')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=rf'is open or was active within {CLOSED_LONG_DAYS} days'):
        drop(tmp_path, number)
    assert database(tmp_path) == before


def test_for_owner_refused_for_started_current_or_set_aside_job(tmp_path):
    scene(tmp_path)
    spec = made(tmp_path, SID_D, 'Hull', stage='spec')
    aside = made(tmp_path, SID_D, 'Mast', current=True)
    current = made(tmp_path, SID_D, 'Sails', current=True)  # sets Mast aside
    was = made(tmp_path, SID_D, 'Deck')
    write(tmp_path, lambda conn: store.add_history(conn, was, 'intake', _stamp(OLD), 'command', CURRENT_NOTE))
    before = database(tmp_path)
    for number, why in ((spec, 'is at spec'), (aside, 'is set aside'), (current, 'is current'), (was, 'was current')):
        with pytest.raises(sessions.Refusal) as refused:
            drop(tmp_path, number)
        assert str(refused.value) == (
            f'j{number} {why}: only its owner acts on it. Tell the owner instead, or flag it:\n  sessions.py queue UI '
            f'--note "<what and why>"\n  sessions.py job j{number} --to-triage --why "<line>"')
    assert database(tmp_path) == before


def test_for_owner_refused_for_former_key_of_running_session(tmp_path):
    scene(tmp_path)  # SID_D's transcript is old, but SID_D is an id guns had before a /clear
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    number = made(tmp_path, SID_D, 'Dock lights')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        drop(tmp_path, number)
    assert str(refused.value) == refusal('guns', number)
    assert database(tmp_path) == before


def test_for_owner_drop_needs_because_and_why(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    before = database(tmp_path)
    needs = r'j\d+ (drop|done) --for-owner takes --because cancelled\|landed\|repeat and --why'
    with pytest.raises(sessions.Refusal, match=needs):
        job(tmp_path, [f'j{number}', 'drop'], for_owner=True, why='gone')
    with pytest.raises(sessions.Refusal, match=needs):
        job(tmp_path, [f'j{number}', 'drop'], for_owner=True, because='maybe', why='gone')
    with pytest.raises(sessions.Refusal, match=needs):
        job(tmp_path, [f'j{number}', 'done'], for_owner=True, because='landed')
    with pytest.raises(sessions.Refusal, match=r'--for-owner takes --why'):
        job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lamps')
    with pytest.raises(sessions.Refusal, match=r'--because goes with'):
        job(tmp_path, [f'j{number}'], because='cancelled', why='gone')
    assert database(tmp_path) == before


# -- act, tell, undo ----------------------------------------------------------------------------------------------------

def test_for_owner_drop_on_long_closed_intake_job_posts_owner_notice(tmp_path, capsys):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    capsys.readouterr()
    assert drop(tmp_path, number) == 0
    found = row(tmp_path, number)
    assert found['closed_how'] == 'dropped' and found['owner_id'] == SID_D
    assert history(tmp_path, number)[-1] == ('intake', 'session',
                                             'coordinator: dropped: cancelled: the owner cancelled it in n3')
    line = (f'coordinator: dropped j{number} "Dock lights": cancelled: the owner cancelled it in n3. Undo: sessions.py '
            f'job j{number} reopen --for-owner --why "<line>".')
    assert notices(tmp_path) == [('notice', line)]
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f'Closed j{number} (dropped) for UI: Dock lights.'
    assert out[-1].startswith('UI is told (n')


def test_for_owner_drop_unfolds_folded_jobs(tmp_path, capsys):
    scene(tmp_path)
    new = made(tmp_path, SID_D, 'Dock lights')
    old = made(tmp_path, SID_D, 'Dock lamps')
    folded(tmp_path, old, new)
    assert drop(tmp_path, new) == 0
    assert row(tmp_path, old)['closed_at'] is None  # closes only the named job
    with sessions._reading(project(tmp_path)) as conn:
        assert old not in fold.open_folds(conn)
    assert history(tmp_path, old)[-1][2] == f'unfolded: j{new} closed by coordinator --for-owner'
    assert f'j{old} back in the queue (unfolded: j{new} closed by coordinator --for-owner).' in capsys.readouterr().out
    assert job(tmp_path, [f'j{new}', 'reopen'], for_owner=True, why='not cancelled after all') == 0  # the undo
    with sessions._reading(project(tmp_path)) as conn:
        assert fold.open_folds(conn) == {old: new}  # folded back


def test_coordinator_undo_drop_not_current_not_started(tmp_path, capsys):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    assert drop(tmp_path, number) == 0
    capsys.readouterr()
    assert job(tmp_path, [f'j{number}', 'reopen'], for_owner=True, why='not cancelled after all') == 0
    assert capsys.readouterr().out.splitlines()[0] == (f'Reopened j{number} at intake for UI, not made current: '
                                                       'Dock lights.')
    found = row(tmp_path, number)
    assert found['closed_at'] is None and not found['current'] and found['set_aside'] is None
    assert CURRENT_NOTE not in [note for _, _, note in history(tmp_path, number)]
    with sessions._reading(project(tmp_path)) as conn:
        assert not tagged.ever_current(conn, number)
    assert notices(tmp_path)[0] == ('notice', f'coordinator: reopened j{number} "Dock lights": undo: not cancelled '
                                              'after all.')
    with pytest.raises(sessions.Refusal, match=rf'j{number} is open: nothing to reopen'):
        job(tmp_path, [f'j{number}', 'reopen'], for_owner=True, why='again')


def test_coordinator_undo_refused_for_owners_own_close(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    write(tmp_path, lambda conn: store.close_job(conn, number, 'dropped', _stamp(OLD), 'session'))
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=rf'j{number} was not closed by the coordinator'):
        job(tmp_path, [f'j{number}', 'reopen'], for_owner=True, why='undo')
    assert database(tmp_path) == before


def test_for_owner_retitle_writes_prefixed_history(tmp_path, capsys):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    capsys.readouterr()
    assert job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lamps', why='a clearer name') == 0
    assert row(tmp_path, number)['title'] == 'Dock lamps'
    assert history(tmp_path, number)[-1] == ('intake', 'session', 'coordinator: retitled from "Dock lights"')
    assert notices(tmp_path) == [('notice', f'coordinator: retitled j{number} "Dock lights" to "Dock lamps": a clearer '
                                            f'name. Undo: sessions.py job j{number} --for-owner --title <the old title '
                                            'above> --why "<line>".')]
    assert capsys.readouterr().out.splitlines()[0] == f'j{number} is called Dock lamps (was Dock lights) for UI.'
    assert job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lights', why='undo') == 0
    assert row(tmp_path, number)['title'] == 'Dock lights'


def test_coordinator_undo_needs_no_age_check(tmp_path):
    scene(tmp_path)
    dropped = made(tmp_path, SID_D, 'Dock lights')
    moved = made(tmp_path, SID_D, 'Dock lamps')
    assert drop(tmp_path, dropped) == 0
    assert job(tmp_path, [f'j{moved}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    assert row(tmp_path, moved)['owner_id'] == SID_B
    closed_owner(tmp_path, days=0)  # UI active today: a new action is refused, an undo is not
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{moved}'], for_owner=True, title='Docks', why='shorter')  # ships runs
    assert str(refused.value) == refusal('ships', moved)
    assert job(tmp_path, [f'j{dropped}', 'reopen'], for_owner=True, why='not cancelled') == 0
    assert row(tmp_path, dropped)['closed_at'] is None
    assert job(tmp_path, [f'j{moved}'], for_owner=True, owner='UI', why='back to UI') == 0
    assert row(tmp_path, moved)['owner_id'] == SID_D


# -- flag for triage ----------------------------------------------------------------------------------------------------

def test_to_triage_coordinator_only_writes_row_and_notice(tmp_path, capsys):
    setup_project(tmp_path, stamps=stamped(1), jobs=1)  # guns: job 1, triaged a day ago
    assert due(tmp_path) is False
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=r"--to-triage is the coordinator's"):
        job(tmp_path, ['j1'], by=SHIPS, to_triage=True, why='landed in j9')
    with pytest.raises(sessions.Refusal, match=r'--to-triage takes why'):
        job(tmp_path, ['j1'], to_triage=True)
    assert database(tmp_path) == before
    capsys.readouterr()
    assert job(tmp_path, ['j1'], to_triage=True, why='landed in j9', now=NOW - timedelta(hours=1)) == 0
    assert capsys.readouterr().out.startswith('j1 flagged for triage: landed in j9. guns is told (n')
    assert history(tmp_path, 1)[-1] == ('build', 'session', 'coordinator: to triage: landed in j9')
    assert notices(tmp_path, SID_A) == [('notice', 'coordinator flagged j1 for triage: landed in j9.')]
    assert due(tmp_path) is True  # a live flag makes the owner's triage due at once
    assert sessions.run_triage(tmp_path, me(tmp_path), NOW, ['done'], state_of=alive) == 0
    assert due(tmp_path) is False  # triage done: the stamp is newer than the flag


def test_to_triage_closes_and_moves_nothing(tmp_path):
    setup_project(tmp_path, jobs=0)
    number = made(tmp_path, SID_B, 'Dock lights')  # intake, untouched since OLD: tagged
    assert number in tags(tmp_path)
    with sessions._reading(project(tmp_path)) as conn:
        jobs_before = [tuple(found) for found in conn.execute('SELECT * FROM jobs ORDER BY id')]
    assert job(tmp_path, [f'j{number}'], to_triage=True, why='looks done') == 0
    with sessions._reading(project(tmp_path)) as conn:
        assert [tuple(found) for found in conn.execute('SELECT * FROM jobs ORDER BY id')] == jobs_before
    assert number in tags(tmp_path)  # the flag row is admin: the untouched clock runs on


# -- move ---------------------------------------------------------------------------------------------------------------

def test_move_keeps_history_and_notes(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    number = made(tmp_path, SID_A, 'Fit the gun', stage='build')
    write(tmp_path, lambda conn: notes_store.add_note(conn, store.key_of(conn, SID_A), 'Use the long barrel', '',
                                                      'into j1', 'queued', _stamp(OLD), job=number))
    before = history(tmp_path, number)
    capsys.readouterr()
    assert job(tmp_path, [f'j{number}'], by=GUNS, owner='ships') == 0
    assert capsys.readouterr().out == f'Moved j{number} from guns to ships: Fit the gun.\n'
    assert row(tmp_path, number)['owner_id'] == SID_B
    assert history(tmp_path, number) == [*before, ('build', 'session', 'moved from guns to ships')]
    with sessions._reading(project(tmp_path)) as conn:
        assert [found['owner'] for found in notes_store.notes_on_job(conn, number)] == [store.key_of(conn, SID_B)]


def test_move_next_and_handover_become_queued(tmp_path):
    setup_project(tmp_path, jobs=0)
    with sessions._writing(project(tmp_path)) as conn:
        _, (listed,), _, _ = store.set_next_list(conn, store.key_of(conn, SID_A), [(None, 'Rig the mast')],
                                                 _stamp(OLD), 'session')
        handed = store.new_job(conn, store.key_of(conn, SID_A), 'Paint the hull', 'intake', _stamp(OLD), 'command',
                               False, origin='handover')
    for number, origin in ((listed, 'next'), (handed, 'handover')):
        assert row(tmp_path, number)['origin'] == origin  # the premise
        assert job(tmp_path, [f'j{number}'], by=GUNS, owner='ships') == 0
        assert row(tmp_path, number)['origin'] == 'queued'
        assert history(tmp_path, number)[-1][2] == f'moved from guns to ships (was {origin})'
    with sessions._writing(project(tmp_path)) as conn:  # the point: ships' next list write leaves both open
        assert store.set_next_list(conn, store.key_of(conn, SID_B), [], _stamp(NOW), 'session')[2] == []
    assert row(tmp_path, listed)['closed_at'] is None and row(tmp_path, handed)['closed_at'] is None


def test_move_promotes_old_owners_set_aside(tmp_path):
    setup_project(tmp_path, jobs=0)
    aside = made(tmp_path, SID_A, 'Fit the gun', stage='build', current=True)
    working = made(tmp_path, SID_A, 'Load the gun', stage='build', current=True)
    assert job(tmp_path, [f'j{working}'], by=GUNS, owner='ships') == 0
    moved, back = row(tmp_path, working), row(tmp_path, aside)
    assert not moved['current'] and moved['set_aside'] is None and moved['owner_id'] == SID_B
    assert back['current']
    notes = [note for _, _, note in history(tmp_path, working)]
    assert notes[-2:] == [CURRENT_NOTE, 'moved from guns to ships']  # started, said before the move clears it


def test_move_and_unfold_by_coordinator_only_with_for_owner(tmp_path):
    scene(tmp_path)
    new = made(tmp_path, SID_D, 'Dock lights')
    old = made(tmp_path, SID_D, 'Dock lamps')
    crane = made(tmp_path, SID_D, 'Dock crane')
    folded(tmp_path, old, new)
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=rf'j{crane} is not an open job of yours'):
        job(tmp_path, [f'j{crane}'], owner='ships')
    with pytest.raises(sessions.Refusal, match=rf'j{crane} is not an open job of yours'):
        job(tmp_path, [f'j{crane}'], by=SHIPS, owner='guns')
    with pytest.raises(sessions.Refusal, match='only its owner unfolds it'):
        job(tmp_path, [f'j{old}'], unfold=True)
    assert database(tmp_path) == before
    assert job(tmp_path, [f'j{old}'], unfold=True, for_owner=True, why='separate work') == 0
    with sessions._reading(project(tmp_path)) as conn:
        assert fold.open_folds(conn) == {}
    assert history(tmp_path, old)[-1][2] == f'coordinator: unfolded from j{new}'
    assert job(tmp_path, [f'j{old}'], refold=True, for_owner=True, why='undo') == 0
    with sessions._reading(project(tmp_path)) as conn:
        assert fold.open_folds(conn) == {old: new}
    with pytest.raises(sessions.Refusal, match=rf'j{new} holds folded jobs'):  # folds stay within one owner
        job(tmp_path, [f'j{new}'], owner='ships', for_owner=True, why='ships builds the docks')
    assert job(tmp_path, [f'j{crane}'], owner='ships', for_owner=True, why='ships builds the docks') == 0
    assert row(tmp_path, crane)['owner_id'] == SID_B
    assert history(tmp_path, crane)[-1][2] == 'coordinator: moved from UI to ships'


def test_move_refused_to_the_coordinator_or_for_outside_work(tmp_path):
    setup_project(tmp_path, jobs=1)  # guns: j1
    with sessions._writing(project(tmp_path)) as conn:  # outside work, cleared: guns sees it
        outside = store.new_job(conn, store.key_of(conn, SID_A), 'Their fix', 'intake', _stamp(OLD), 'command', False,
                                origin='external')
        store.clear_external(conn, outside, _stamp(OLD))
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match='The coordinator does no project work'):
        job(tmp_path, ['j1'], by=GUNS, owner='terrain')
    with pytest.raises(sessions.Refusal, match=rf'j{outside} is outside work: it stays with the session it was sent'):
        job(tmp_path, [f'j{outside}'], by=GUNS, owner='ships')
    assert database(tmp_path) == before


def test_to_triage_refused_for_a_closed_job_or_the_coordinators_own(tmp_path):
    setup_project(tmp_path, jobs=1)  # guns: j1
    write(tmp_path, lambda conn: store.close_job(conn, 1, 'done', _stamp(OLD), 'session'))
    own = made(tmp_path, SID_C, 'Plan the day')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match='j1 is closed: --to-triage flags an open job'):
        job(tmp_path, ['j1'], to_triage=True, why='looks done')
    with pytest.raises(sessions.Refusal, match=rf"j{own} is your own: --to-triage flags another session's job"):
        job(tmp_path, [f'j{own}'], to_triage=True, why='looks done')
    assert database(tmp_path) == before


# -- fix round 1: an undo only undoes; a move leaves no stale plan item or grant -------------------------------------

def test_for_owner_redo_after_an_undo_is_a_new_act_retitle(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    assert job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lamps', why='a clearer name') == 0
    assert job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lights', why='undo') == 0
    assert history(tmp_path, number)[-1] == ('intake', 'session', 'coordinator: undo: retitled from "Dock lamps"')
    closed_owner(tmp_path, days=0)  # UI active today: the redo is a new act, F1 checks it
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lamps', why='redo')
    assert str(refused.value) == refusal('UI', number)
    assert database(tmp_path) == before


def test_for_owner_redo_after_an_undo_is_a_new_act_move(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lamps')
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='UI', why='undo') == 0
    assert row(tmp_path, number)['owner_id'] == SID_D
    assert history(tmp_path, number)[-1][2] == 'coordinator: undo: moved from ships to UI'
    closed_owner(tmp_path, days=0)
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='redo')
    assert str(refused.value) == refusal('UI', number)
    assert database(tmp_path) == before


def test_the_printed_undo_of_a_move_works_when_an_old_chat_shares_the_owners_name(tmp_path):
    scene(tmp_path)
    closed_owner(tmp_path, days=LONG + 60, sid=NAMESAKE)
    number = made(tmp_path, SID_D, 'Dock lamps')
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    with sessions._reading(project(tmp_path)) as conn:
        told = notes_store.notes_of(conn, [store.key_of(conn, SID_D)])[-1]['title']
    printed = told.split(f'job j{number} --for-owner --owner ')[1].split(' --why')[0]
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner=printed, why='undo') == 0
    assert row(tmp_path, number)['owner_id'] == SID_D


def test_coordinator_undo_refused_once_the_job_changed_since(tmp_path):
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lamps')
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    assert job(tmp_path, [f'j{number}', 'current'], by=SHIPS) == 0  # ships, running, starts it
    hull = made(tmp_path, SID_D, 'Hull')
    assert job(tmp_path, [f'j{hull}'], for_owner=True, title='Keel', why='its real name') == 0
    write(tmp_path, lambda conn: store.set_stage(conn, hull, 'spec', _stamp(NOW), 'session'))  # UI's own change
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{number}'], for_owner=True, owner='UI', why='undo')
    assert str(refused.value) == (f'Not an undo of the coordinator\'s "moved from UI to ships" (j{number}): an undo '
                                  'names its first session while the job is unchanged since. '
                                  + refusal('ships', number))
    with pytest.raises(sessions.Refusal, match=rf'j{hull} is at spec: only its owner acts on it'):
        job(tmp_path, [f'j{hull}'], for_owner=True, title='Hull', why='undo')
    assert database(tmp_path) == before


def test_coordinator_undo_of_a_next_list_drop_stays_open_through_the_next_list_write(tmp_path):
    scene(tmp_path)
    with sessions._writing(project(tmp_path)) as conn:
        _, (listed,), _, _ = store.set_next_list(conn, store.party(conn, SID_D, None), [(None, 'Rig the mast')],
                                                 _stamp(OLD), 'session')
    assert drop(tmp_path, listed) == 0
    assert job(tmp_path, [f'j{listed}', 'reopen'], for_owner=True, why='not cancelled after all') == 0
    found = row(tmp_path, listed)
    assert found['closed_at'] is None and found['origin'] == 'queued' and not found['current']
    assert history(tmp_path, listed)[-1][2] == 'coordinator: reopened (was next)'
    with sessions._writing(project(tmp_path)) as conn:  # UI's next status write, the job not on it
        assert store.set_next_list(conn, store.key_of(conn, SID_D), [], _stamp(NOW), 'session')[2] == []
    assert row(tmp_path, listed)['closed_at'] is None


def test_move_reowns_its_plan_item_and_advance_never_grants_the_old_owner(tmp_path, capsys):
    setting(tmp_path, at_once=1)  # guns j1 j2 (its next list), ships j3; a day open
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    capsys.readouterr()
    assert job(tmp_path, ['j1'], by=GUNS, owner='ships') == 0
    assert capsys.readouterr().out.splitlines()[1:] == ['Plan item p1 moved to ships with j1: pending.']
    assert [(item['id'], item['sessionId'], item['name'], item['state'])
            for item in role(tmp_path).data['plan']] == [('p1', SID_B, 'ships', 'pending')]
    assert advance(tmp_path, capsys) == [send('ships', 'j1')]
    assert [(grant.name, grant.tasks) for grant in role(tmp_path).grants] == [('ships', 'j1')]


def test_move_takes_back_a_grant_for_the_moved_job_alone(tmp_path, capsys):
    setting(tmp_path, at_once=1)
    plan(tmp_path, 'add', 'guns', 1, 'j1')
    assert advance(tmp_path, capsys) == [send('guns', 'j1')]
    capsys.readouterr()
    assert job(tmp_path, ['j1'], by=GUNS, owner='ships') == 0
    assert capsys.readouterr().out.splitlines()[1:] == ['Plan item p1 moved to ships with j1: pending.',
                                                        'The grant to guns for j1 is taken back: j1 moved to ships.']
    assert role(tmp_path).grants == ()
    assert advance(tmp_path, capsys) == [send('ships', 'j1')]
    assert [grant.name for grant in role(tmp_path).grants] == ['ships']


def test_move_refused_while_a_plan_item_names_another_open_job_too(tmp_path):
    setting(tmp_path)
    plan(tmp_path, 'add', 'guns', 2, 'j1, j2')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, ['j1'], by=GUNS, owner='ships')
    assert str(refused.value) == ('j1 is in plan item p1 with j2: the coordinator splits it first (sessions.py plan '
                                  'drop p1, then sessions.py plan add guns --count 1 --tasks "j2"), then move j1.')
    assert database(tmp_path) == before


def test_move_undo_refused_while_a_plan_item_names_another_open_job_too(tmp_path):
    """Ledger M-T14-4: the coordinator's own undo, refused the same way: the item, the commands, said to it."""
    setting(tmp_path)  # guns j1 j2, ships j3
    closed_owner(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lamps')
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    plan(tmp_path, 'add', 'ships', 2, f'j{number}, j3')
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{number}'], for_owner=True, owner='UI', why='undo')
    assert str(refused.value) == (f'j{number} is in plan item p1 with j3: split it first (sessions.py plan drop p1, '
                                  f'then sessions.py plan add ships --count 1 --tasks "j3"), then move j{number}.')
    assert database(tmp_path) == before


def test_title_undo_refused_once_the_job_moved_since(tmp_path):
    """Ledger M-T14-2: the coordinator's retitle, then its move to a running session: the old title back is a new
    act on that session's job, F1 checks it."""
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lights')
    assert job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lamps', why='a clearer name') == 0
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{number}'], for_owner=True, title='Dock lights', why='undo')
    assert str(refused.value) == refusal('ships', number)
    assert database(tmp_path) == before


def test_a_new_move_after_the_coordinators_move_says_no_undo(tmp_path):
    """Ledger M-T14-3: a move to a third session is no undo attempt: the plain refusal, no "Not an undo" lead."""
    scene(tmp_path)
    number = made(tmp_path, SID_D, 'Dock lamps')
    assert job(tmp_path, [f'j{number}'], for_owner=True, owner='ships', why='ships builds the docks') == 0
    with pytest.raises(sessions.Refusal) as refused:
        job(tmp_path, [f'j{number}'], for_owner=True, owner='guns', why='guns builds them')
    assert str(refused.value) == refusal('ships', number)


def test_own_move_takes_no_why(tmp_path):
    setup_project(tmp_path, jobs=1)  # guns: j1
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match='a move of your own job takes none'):
        job(tmp_path, ['j1'], by=GUNS, owner='ships', why='ships builds it')
    assert database(tmp_path) == before


@pytest.mark.parametrize('flags', [{'owner': 'ships'}, {'for_owner': True}, {'because': 'landed'},
                                   {'to_triage': True}, {'refold': True}])
def test_event_file_and_agent_seen_take_none_of_the_new_flags(tmp_path, flags):
    setup_project(tmp_path, jobs=1)
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match='--event-file takes nothing else'):
        job(tmp_path, [], by=GUNS, event_file='event.json', **flags)
    with pytest.raises(sessions.Refusal, match='--agent-seen takes nothing else'):
        job(tmp_path, [], by=GUNS, agent_seen='opus', **flags)
    assert database(tmp_path) == before


def test_the_command_line_takes_the_new_job_flags(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr('sessions_work.run_job', lambda *args, **kwargs: seen.update(kwargs, words=args[3]) or 0)
    assert cli(tmp_path, 'job', 'j5', 'drop', '--for-owner', '--because', 'landed', '--why', 'in j9') == 0
    assert (seen['words'], seen['for_owner'], seen['because'], seen['why']) == (['j5', 'drop'], True, 'landed', 'in j9')
    assert cli(tmp_path, 'job', 'j5', '--to-triage', '--why', 'looks done') == 0
    assert seen['to_triage'] is True and seen['for_owner'] is False
    assert cli(tmp_path, 'job', 'j5', '--owner', 'ships') == 0 and seen['owner'] == 'ships'
    assert cli(tmp_path, 'job', 'j5', '--refold', '--for-owner', '--why', 'undo') == 0 and seen['refold'] is True
