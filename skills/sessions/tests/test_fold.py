"""j478 task 9 (spec S): `--replaces j<A>[,j<B>]` on queue, backlog add and job new folds old jobs under the new one.
A folded job stays open with its text and history, leaves ready, work, top and open-me counts, and is listed at
pickup with its unfold command; `job j<new> done|drop` closes it with the new job, every other close unfolds it, a
merge carries it, a reopen brings back what closed with it. Links are append-only: a pair's state is its newest
row. Temp project only."""
import pytest

import sessions
import sessions_fold as fold
import sessions_notes_store as notes_store
import sessions_workload as workload
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, directory,
                     event_file, me, project, store)
from sessions_base import Refusal

GUNS, SHIPS, TERRAIN = (SID_A, 100), (SID_B, 101), (SID_C, 102)  # terrain is the coordinator
STAMP = '2026-10-06T19:10:00Z'


@pytest.fixture
def crewed(tmp_path):
    """guns (A, 100), ships (B, 101), terrain (C, 102) running; terrain the coordinator."""
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def env(root, by):
    sid, pid = by
    return me(root, sid=sid, pid=pid)


def job(root, words, by=SHIPS, **flags):
    return sessions.run_job(root, env(root, by), NOW, words, state_of=alive, **flags)


def queue(root, job_title, by=GUNS, **flags):
    return sessions.run_queue(root, env(root, by), NOW, 'ships', job=job_title, text='', state_of=alive, **flags)


def key(root, sid):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, sid)


def row(root, number):
    with sessions._reading(project(root)) as conn:
        return dict(store.job(conn, number))


def notes_of(root, number):
    with sessions._reading(project(root)) as conn:
        return [entry['note'] for entry in store.history(conn, number)]


def links(root):
    with sessions._reading(project(root)) as conn:
        return [tuple(entry) for entry in conn.execute("SELECT job, other, kind FROM job_links WHERE kind IN "
                                                       "('folds', 'unfolds') ORDER BY rowid")]


def held(root):
    with sessions._reading(project(root)) as conn:
        return fold.open_folds(conn)


def own_job(root, sid, title, text=''):
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), title, 'intake', STAMP, 'command', False, text=text)


def newest(root):
    with sessions._reading(project(root)) as conn:
        return conn.execute('SELECT MAX(id) FROM jobs').fetchone()[0]


def queued(root, capsys, title, by=GUNS, **flags):
    """Work queued for ships by `by`; its number and what was said."""
    capsys.readouterr()
    assert queue(root, title, by=by, work=True, **flags) == 0
    out = capsys.readouterr().out
    return int(out.split(' as j', 1)[1].split(':', 1)[0]), out


def new_job(root, capsys, title, replaces, by=SHIPS):
    """`job new "<title>" --replaces ...` by `by`; the new job and what was said."""
    capsys.readouterr()
    assert job(root, ['new', title], by=by, replaces=replaces) == 0
    return newest(root), capsys.readouterr().out


def folded_under_new(root, capsys, *titles):
    """Ships' own jobs `titles`, folded under a new job `Harbour`; their numbers, then the new one."""
    old = [own_job(root, SID_B, title, f'{title} text.') for title in titles]
    number, _ = new_job(root, capsys, 'Harbour', old)
    assert {each: number for each in old}.items() <= held(root).items()
    return (*old, number)



def folded_note(number, new, title='Harbour'):
    """What a folded job made current, or listed by backlog, says (no refusal, no change)."""
    return (f'j{number} is folded under j{new} "{title}": work from j{new}, or sessions.py job j{number} --unfold '
            'if separate.')


def backlog_done(root, number, by=SHIPS):
    return sessions.run_backlog(root, env(root, by), NOW, 'done', number=f'j{number}', state_of=alive)


# -- who folds -----------------------------------------------------------------------------------------------------

def test_owner_folds_own_job_under_new(crewed, capsys):
    old = own_job(crewed, SID_B, 'Dock lights', 'Blue ones.')
    capsys.readouterr()
    assert sessions.main(['job', 'new', 'Harbour rework', '--replaces', f'j{old}'], env(crewed, SHIPS), NOW) == 0
    out = capsys.readouterr().out
    new = newest(crewed)
    assert f'j{new} is your current job: Harbour rework.' in out
    assert f'j{old} folded under j{new}: Dock lights.' in out
    assert links(crewed) == [(old, new, 'folds')]
    assert notes_of(crewed, old)[-1] == f'folded under j{new} (ships)'
    found = row(crewed, old)
    assert (found['closed_at'], found['text']) == (None, 'Blue ones.')
    with sessions._reading(project(crewed)) as conn:
        by = conn.execute('SELECT by FROM job_links').fetchone()[0]
    assert by == key(crewed, SID_B)


def test_filer_folds_intake_job_it_filed(crewed, capsys):
    first, _ = queued(crewed, capsys, 'Dock lights')
    new, out = queued(crewed, capsys, 'Harbour rework', replaces=[first])
    assert f'j{first} folded under j{new}: Dock lights.' in out
    assert notes_of(crewed, first)[-1] == f'folded under j{new} (guns)'
    by_coordinator, _ = queued(crewed, capsys, 'Paint the hull', by=TERRAIN)
    third, out = queued(crewed, capsys, 'Hull and rigging', by=TERRAIN, replaces=[by_coordinator])
    assert f'j{by_coordinator} folded under j{third}' in out
    assert notes_of(crewed, by_coordinator)[-1] == f'folded under j{third} (terrain)'
    assert held(crewed) == {first: new, by_coordinator: third}


def test_coordinator_folds_intake_job_another_session_filed(crewed, capsys):
    filed, _ = queued(crewed, capsys, 'Dock lights')  # filed by guns, not by the coordinator
    new, out = queued(crewed, capsys, 'Harbour rework', by=TERRAIN, replaces=[filed])
    assert f'j{filed} folded under j{new}: Dock lights.' in out
    assert notes_of(crewed, filed)[-1] == f'folded under j{new} (terrain)'
    assert held(crewed) == {filed: new}


def test_filer_cannot_fold_current_or_set_aside_job(crewed, capsys):
    aside, _ = queued(crewed, capsys, 'Dock lights')
    job(crewed, [f'j{aside}', 'current'])
    current, _ = queued(crewed, capsys, 'Paint the hull')
    job(crewed, [f'j{current}', 'current'])
    staged, _ = queued(crewed, capsys, 'Rig the sails')
    with sessions._writing(project(crewed)) as conn:
        store.set_stage(conn, staged, 'build', STAMP, 'session')
    other, _ = queued(crewed, capsys, 'Mast', by=TERRAIN)  # filed by the coordinator, not by guns
    new, out = queued(crewed, capsys, 'Harbour rework', replaces=[aside, current, staged, other])
    assert f'j{aside} not folded: it is set aside: only its owner folds it now.' in out
    assert f'j{current} not folded: it is current: set it aside or finish it first.' in out
    assert f'j{staged} not folded: it is at build: only its owner folds it now.' in out
    assert (f"j{other} not folded: it is another session's: only its owner, its filer or the coordinator folds "
            'it.') in out
    assert links(crewed) == [] and row(crewed, new)['closed_at'] is None


def test_filer_cannot_fold_a_ranked_job(crewed, capsys):
    ranked, _ = queued(crewed, capsys, 'Dock lights')
    with sessions._writing(project(crewed)) as conn:  # final review F4: its owner ranked it on its next list
        conn.execute('UPDATE jobs SET next_rank = 0 WHERE id = ?', (ranked,))
    new, out = queued(crewed, capsys, 'Harbour rework', replaces=[ranked])
    assert f'j{ranked} not folded: it is on its next list: only its owner folds it now.' in out
    assert links(crewed) == [] and row(crewed, ranked)['closed_at'] is None


def test_owner_cannot_fold_its_current_job(crewed, capsys):
    current, _ = new_job(crewed, capsys, 'Dock lights', None)
    capsys.readouterr()
    assert sessions.run_backlog(crewed, env(crewed, SHIPS), NOW, 'add', sender='guns', job='Work: Harbour',
                                text='All of it.', state_of=alive, replaces=[current]) == 0
    assert f'j{current} not folded: it is current: set it aside or finish it first.' in capsys.readouterr().out
    assert links(crewed) == [] and row(crewed, current)['current'] == 1


def test_job_new_folds_the_current_job_it_sets_aside(crewed, capsys):
    old, _ = new_job(crewed, capsys, 'Dock lights', None)
    new, out = new_job(crewed, capsys, 'Harbour', [old])
    assert f'j{old} folded under j{new}: Dock lights.' in out
    assert held(crewed) == {old: new} and row(crewed, new)['current'] == 1 and row(crewed, old)['current'] == 0


def test_cross_owner_fold_refused_with_move_hint(crewed, capsys):
    theirs = own_job(crewed, SID_A, 'Guns own job')
    new, out = new_job(crewed, capsys, 'Harbour', [theirs])
    assert f'j{theirs} not folded: j{theirs} belongs to guns: move it first (job j{theirs} --owner ships).' in out
    _, out = queued(crewed, capsys, 'Hull', by=TERRAIN, replaces=[theirs])
    assert f'j{theirs} belongs to guns: move it first (job j{theirs} --owner ships)' in out
    assert links(crewed) == [] and row(crewed, theirs)['closed_at'] is None


def test_external_self_and_folded_refused(crewed, capsys):
    with sessions._writing(project(crewed)) as conn:
        outside = store.file_external(conn, store.party(conn, SID_B, None), 'pi:scout', 'Look around', 'x.', STAMP)
        store.clear_external(conn, outside, STAMP)
    same = own_job(crewed, SID_B, 'Dock lights')
    _, out = new_job(crewed, capsys, 'Dock lights', [same, outside, 99])  # the title names j<same>: a reuse
    assert f'j{same} not folded: it is the new job itself.' in out
    assert f'j{outside} not folded: it is outside work.' in out
    assert 'j99 not folded: it is not an open job.' in out
    first, under = folded_under_new(crewed, capsys, 'Paint')
    _, out = new_job(crewed, capsys, 'Paint again', [first])
    assert f'j{first} not folded: it is folded under j{under} already.' in out
    assert links(crewed) == [(first, under, 'folds')]


def test_new_job_made_when_a_listed_job_is_refused(crewed, capsys):
    theirs = own_job(crewed, SID_A, 'Guns own job')
    mine = own_job(crewed, SID_B, 'Dock lights')
    new, out = new_job(crewed, capsys, 'Harbour', [theirs, mine])
    assert row(crewed, new)['title'] == 'Harbour' and row(crewed, new)['current'] == 1
    assert f'j{theirs} not folded' in out and f'j{mine} folded under j{new}' in out
    queued_new, out = queued(crewed, capsys, 'Hull', replaces=[98])
    assert row(crewed, queued_new)['title'] == 'Hull' and 'j98 not folded: it is not an open job.' in out


@pytest.mark.parametrize('title, flags', [('Docs moved', {'note': True}), ('Note: Docs moved', {})])
def test_replaces_refused_on_a_note(crewed, capsys, title, flags):
    mine = own_job(crewed, SID_B, 'Dock lights')
    before = newest(crewed)
    with pytest.raises(Refusal, match='--replaces folds old jobs under new work'):
        queue(crewed, title, replaces=[mine], **flags)
    with sessions._reading(project(crewed)) as conn:
        assert conn.execute('SELECT COUNT(*) FROM notes').fetchone()[0] == 0
    assert newest(crewed) == before and links(crewed) == []


def test_replaces_refused_on_job_drop(crewed, capsys):
    mine = own_job(crewed, SID_B, 'Dock lights')
    with pytest.raises(Refusal, match='--replaces goes with job new'):
        job(crewed, [f'j{mine}', 'drop'], replaces=[mine])
    assert row(crewed, mine)['closed_at'] is None and links(crewed) == []


def test_replaces_refused_on_queue_drop(crewed, capsys):
    mine = own_job(crewed, SID_B, 'Dock lights')
    with pytest.raises(Refusal, match='--replaces goes with --job'):
        sessions.run_queue(crewed, env(crewed, TERRAIN), NOW, 'ships', drop=f'j{mine}', state_of=alive,
                           replaces=[mine])
    assert row(crewed, mine)['closed_at'] is None and links(crewed) == []


def test_replaces_takes_job_handles(crewed, capsys):
    before = newest(crewed)
    with pytest.raises(SystemExit):
        sessions.main(['job', 'new', 'Harbour', '--replaces', 'seven'], env(crewed, SHIPS), NOW)
    assert newest(crewed) == before and links(crewed) == []


def test_backlog_add_job_part_refuses_replaces(crewed, capsys):
    mine = own_job(crewed, SID_B, 'Dock lights')
    theirs = own_job(crewed, SID_A, 'Guns own job')
    before = newest(crewed)
    with pytest.raises(Refusal, match='--job j<id> takes part of an existing job: leave --replaces off'):
        sessions.run_backlog(crewed, env(crewed, SHIPS), NOW, 'add', sender='guns', job=f'j{theirs}',
                             text='Part of it.', state_of=alive, replaces=[mine])
    assert newest(crewed) == before and links(crewed) == []


def test_job_holding_folds_cannot_fold(crewed, capsys):
    first, under = folded_under_new(crewed, capsys, 'Paint')
    _, out = new_job(crewed, capsys, 'Bigger harbour', [under])
    assert f'j{under} not folded: it holds folded jobs (j{first}): a job holding folds never folds.' in out
    assert held(crewed) == {first: under}


# -- counts and pickup -----------------------------------------------------------------------------------------------

def test_folded_out_of_ready_work_top_open_me_counted(crewed, capsys):
    old = own_job(crewed, SID_B, 'Dock lights')
    new = own_job(crewed, SID_B, 'Harbour')
    with sessions._writing(project(crewed)) as conn:
        store.set_stage(conn, new, 'spec', STAMP, 'session')  # designed, not built: never ready itself
    before = workload.session_work(project(crewed), directory(crewed), None, NOW)[SID_B]
    assert (before.work, before.ready, before.top, before.jobs, before.folded) == (2, 1, old, (old,), 0)
    assert workload.open_me(before, False)
    with sessions._writing(project(crewed)) as conn:
        said = fold.apply_replaces(conn, new, [old], store.key_of(conn, SID_B), False, STAMP)
    assert said == [f'j{old} folded under j{new}: Dock lights.']
    after = workload.session_work(project(crewed), directory(crewed), None, NOW)[SID_B]
    assert (after.work, after.ready, after.top, after.jobs, after.open_jobs, after.folded) == (1, 0, None, (), 1, 1)
    assert not workload.open_me(after, False)
    capsys.readouterr()
    sessions.run_jobs(crewed, env(crewed, SHIPS), NOW)
    lines = capsys.readouterr().out.splitlines()
    assert '+1 folded' in next(line for line in lines if line.startswith(f'j{new} '))
    assert f'folded under j{new}' in next(line for line in lines if line.startswith(f'j{old} '))


@pytest.fixture
def picked(tmp_path, capsys):
    """No coordinator (go goes): guns' Dock lights (a long text) folded under its Harbour, then Other its current
    job. The root, the folded job, the new one, and the pickup line."""
    crew(tmp_path)
    text = 'Blue ones, ' + 'z' * 300
    old = own_job(tmp_path, SID_A, 'Dock lights', text)
    new, _ = new_job(tmp_path, capsys, 'Harbour', [old], by=GUNS)
    new_job(tmp_path, capsys, 'Other', None, by=GUNS)
    capsys.readouterr()
    return tmp_path, new, f'folded: j{old} Dock lights -- {text[:200]}. Separate work? sessions.py job j{old} --unfold.'


def test_pickup_job_current_lists_folded(picked, capsys):
    root, new, shown = picked
    assert job(root, [f'j{new}', 'current'], by=GUNS) == 0
    assert shown in capsys.readouterr().out.splitlines()


def test_pickup_job_shown_lists_folded_and_count(picked, capsys):
    root, new, shown = picked
    assert job(root, [f'j{new}'], by=GUNS) == 0
    out = capsys.readouterr().out
    assert shown in out.splitlines() and '+1 folded' in out


def test_pickup_go_lists_folded(picked, capsys):
    root, new, shown = picked
    assert sessions.run_go(root, me(root), NOW, None, f'j{new}', state_of=alive) == 0
    assert shown in capsys.readouterr().out.splitlines()
    assert row(root, new)['current'] == 1


def test_pickup_stage_event_lists_folded(picked, capsys):
    root, new, shown = picked
    job(root, [], by=GUNS, stage='build')  # past spec: a brainstorming skill on Harbour's title picks it up
    path = event_file(root, {'kind': 'skill', 'skill': 'brainstorming', 'args': 'Harbour'})
    capsys.readouterr()
    assert sessions.run_job(root, me(root), NOW, event_file=str(path)) == 0
    out = capsys.readouterr().out.splitlines()
    assert f'j{new}: current, intake -> spec' in out and shown in out


def test_closing_a_job_not_current_says_no_pickup(picked, capsys):
    """Ledger M-T9-3: `job j<id> drop` on a job that was not current leaves the current job as it was: no pickup."""
    root, new, shown = picked
    assert job(root, [f'j{new}', 'current'], by=GUNS) == 0
    spare = own_job(root, SID_A, 'Spare')
    capsys.readouterr()
    assert job(root, [f'j{spare}', 'drop'], by=GUNS) == 0
    assert capsys.readouterr().out.splitlines() == [f'Closed j{spare} (dropped): Spare. Current: j{new}.']


def test_backlog_tags_a_folded_job(crewed, capsys):
    filed, _ = queued(crewed, capsys, 'Dock lights')
    new, _ = new_job(crewed, capsys, 'Harbour', [filed])
    assert held(crewed) == {filed: new}
    capsys.readouterr()
    assert sessions.run_backlog(crewed, env(crewed, SHIPS), NOW, None, state_of=alive) == 0
    block = capsys.readouterr().out.split(f'j{filed}. ', 1)[1].split('\n\n', 1)[0]
    assert '   ' + folded_note(filed, new) in block.splitlines()
    assert held(crewed) == {filed: new}


def test_job_current_on_a_folded_job_says_so(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    capsys.readouterr()
    assert job(crewed, [f'j{first}', 'current']) == 0
    assert folded_note(first, new) in capsys.readouterr().out.splitlines()
    assert held(crewed) == {first: new} and row(crewed, first)['current'] == 1  # said; nothing changed


def test_go_on_a_folded_job_says_so(tmp_path, capsys):
    crew(tmp_path)  # no coordinator: go goes
    old = own_job(tmp_path, SID_A, 'Dock lights')
    new, _ = new_job(tmp_path, capsys, 'Harbour', [old], by=GUNS)
    capsys.readouterr()
    assert sessions.run_go(tmp_path, me(tmp_path), NOW, None, f'j{old}', state_of=alive) == 0
    assert folded_note(old, new) in capsys.readouterr().out.splitlines()
    assert row(tmp_path, old)['current'] == 1 and held(tmp_path) == {old: new}


@pytest.mark.parametrize('how', ['title reuse', 'merge'])
def test_other_paths_making_a_folded_job_current_say_so(crewed, capsys, how):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    if how == 'merge':
        other = own_job(crewed, SID_B, 'Rig')
        capsys.readouterr()
        assert job(crewed, [f'j{other}'], merge=f'j{first}') == 0
    else:
        capsys.readouterr()
        assert job(crewed, ['new', 'Paint']) == 0
    assert folded_note(first, new) in capsys.readouterr().out.splitlines()
    assert row(crewed, first)['current'] == 1 and held(crewed) == {first: new}


# -- closes ----------------------------------------------------------------------------------------------------------

def test_done_closes_folded_together_with_history(crewed, capsys):
    first, second, new = folded_under_new(crewed, capsys, 'Paint', 'Rig')
    capsys.readouterr()
    assert job(crewed, [f'j{new}', 'done']) == 0
    out = capsys.readouterr().out.splitlines()
    closed = out.index(next(line for line in out if line.startswith(f'Closed j{new} (done)')))
    assert out.index(next(line for line in out if line.startswith(f'folded: j{first} Paint'))) < closed
    assert f'Closed j{first} with j{new} (folded): Paint.' in out[closed:]
    assert f'Closed j{second} with j{new} (folded): Rig.' in out[closed:]
    for each in (first, second):
        assert row(crewed, each)['closed_how'] == 'done'
        assert notes_of(crewed, each)[-1] == f'closed with j{new} (folded)'


def test_drop_closes_folded_together_with_history(crewed, capsys):
    dropped, under = folded_under_new(crewed, capsys, 'Mast')
    assert job(crewed, [f'j{under}', 'drop'], why='not needed') == 0
    assert row(crewed, dropped)['closed_how'] == 'dropped'
    assert notes_of(crewed, dropped)[-1] == f'closed with j{under} (folded)'
    assert notes_of(crewed, under)[-1] == 'not needed'


def test_reopen_reopens_only_jobs_closed_with_it(crewed, capsys):
    closes, unfolded, alone, new = folded_under_new(crewed, capsys, 'Paint', 'Rig', 'Mast')
    job(crewed, [f'j{unfolded}'], unfold=True)
    job(crewed, [f'j{alone}', 'drop'])
    job(crewed, [f'j{new}', 'done'])
    assert row(crewed, closes)['closed_how'] == 'done'
    capsys.readouterr()
    assert job(crewed, [f'j{new}', 'reopen']) == 0
    out = capsys.readouterr().out
    assert f'Reopened with it: j{closes} (folded under j{new} again).' in out
    assert row(crewed, closes)['closed_at'] is None and notes_of(crewed, closes)[-1] == f'reopened with j{new}'
    assert row(crewed, alone)['closed_how'] == 'dropped'
    assert row(crewed, unfolded)['closed_at'] is None
    assert held(crewed) == {closes: new}


def test_reopen_never_refolds_a_job_taken_back_alone(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    job(crewed, [f'j{new}', 'done'])
    job(crewed, [f'j{first}', 'reopen'])  # the owner takes it back alone
    capsys.readouterr()
    assert job(crewed, [f'j{new}', 'reopen']) == 0
    assert f'j{first} back in the queue (unfolded: j{new} was closed apart from it).' in capsys.readouterr().out
    assert held(crewed) == {} and links(crewed)[-1] == (first, new, 'unfolds')
    assert notes_of(crewed, first)[-1] == f'unfolded: j{new} was closed apart from it'
    assert row(crewed, first)['closed_at'] is None


def test_reopen_leaves_a_job_folded_since_under_its_new_holder(crewed, capsys):
    first, old_holder = folded_under_new(crewed, capsys, 'Paint')
    job(crewed, [f'j{old_holder}', 'done'])
    job(crewed, [f'j{first}', 'reopen'])
    new_holder, out = new_job(crewed, capsys, 'Shipyard', [first])
    assert f'j{first} folded under j{new_holder}' in out
    assert job(crewed, [f'j{old_holder}', 'reopen']) == 0
    assert held(crewed) == {first: new_holder}
    with sessions._reading(project(crewed)) as conn:
        assert fold.folded_ids(conn, old_holder) == []
    assert job(crewed, [f'j{old_holder}', 'done']) == 0
    assert row(crewed, first)['closed_at'] is None  # never closed "with" a job it no longer folds under


def test_reopen_unfolds_a_job_closed_apart_from_it(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    job(crewed, [f'j{new}', 'done'])
    job(crewed, [f'j{first}', 'reopen'])
    job(crewed, [f'j{first}', 'drop'])  # closed again, on its own
    capsys.readouterr()
    assert job(crewed, [f'j{new}', 'reopen']) == 0
    assert f'j{first} stays closed (unfolded: j{new} reopened without it).' in capsys.readouterr().out
    assert row(crewed, first)['closed_how'] == 'dropped' and links(crewed)[-1] == (first, new, 'unfolds')
    job(crewed, [f'j{first}', 'reopen'])
    assert held(crewed) == {}  # its own reopen later folds nothing back


def test_reopen_with_new_keeps_new_current(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    job(crewed, [f'j{new}', 'done'])
    job(crewed, [f'j{new}', 'reopen'])
    with sessions._reading(project(crewed)) as conn:
        assert store.current_job(conn, store.key_of(conn, SID_B))['id'] == new
    assert (row(crewed, first)['current'], row(crewed, first)['closed_at']) == (0, None)


def test_merge_carries_folds_and_unfolds_old_pair(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    target = own_job(crewed, SID_B, 'Shipyard')
    capsys.readouterr()
    assert job(crewed, [f'j{new}'], merge=f'j{target}') == 0
    assert f'folded: j{first} Paint' in capsys.readouterr().out
    assert links(crewed)[-2:] == [(first, new, 'unfolds'), (first, target, 'folds')]
    assert held(crewed) == {first: target}
    assert notes_of(crewed, first)[-1] == f'folded under j{target} (carried from j{new})'


def test_merge_into_own_folded_job_unfolds_it(crewed, capsys):
    inner, outer = folded_under_new(crewed, capsys, 'Rig')
    assert job(crewed, [f'j{outer}'], merge=f'j{inner}') == 0  # into its own folded job: unfolded, never self-folded
    assert links(crewed)[-1] == (inner, outer, 'unfolds') and inner not in held(crewed)
    assert row(crewed, inner)['current'] == 1


def test_merge_refused_into_a_job_folded_elsewhere(crewed, capsys):
    first, holder = folded_under_new(crewed, capsys, 'Paint')
    elsewhere = own_job(crewed, SID_B, 'Rig')
    other_holder, _ = new_job(crewed, capsys, 'Shipyard', [elsewhere])
    before = links(crewed)
    with pytest.raises(Refusal, match=f'j{elsewhere} is folded under j{other_holder}: unfold it first'):
        job(crewed, [f'j{holder}'], merge=f'j{elsewhere}')
    assert links(crewed) == before and row(crewed, holder)['closed_at'] is None
    assert held(crewed) == {first: holder, elsewhere: other_holder}


def test_unfold_returns_job_to_queue(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    capsys.readouterr()
    assert sessions.main(['job', f'j{first}', '--unfold'], env(crewed, SHIPS), NOW) == 0
    assert f'j{first} unfolded from j{new}: back in your queue.' in capsys.readouterr().out
    assert links(crewed) == [(first, new, 'folds'), (first, new, 'unfolds')]
    assert notes_of(crewed, first)[-1] == f'unfolded from j{new}'
    work = workload.session_work(project(crewed), directory(crewed), None, NOW)[SID_B]
    assert work.folded == 0 and first in work.jobs


def test_unfold_only_by_the_new_jobs_owner(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    with pytest.raises(Refusal, match='only its owner unfolds it'):
        job(crewed, [f'j{first}'], by=GUNS, unfold=True)
    assert held(crewed) == {first: new}


def test_unfold_refused_for_a_job_not_folded(crewed, capsys):
    mine = own_job(crewed, SID_B, 'Paint')
    with pytest.raises(Refusal, match=f'j{mine} is not folded'):
        job(crewed, [f'j{mine}'], unfold=True)


def test_unfold_is_one_change(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    with pytest.raises(Refusal, match='One change at a time'):
        job(crewed, [f'j{first}'], unfold=True, title='Other')
    assert held(crewed) == {first: new}


def test_backlog_done_unfolds(crewed, capsys):
    old = own_job(crewed, SID_B, 'Paint')
    capsys.readouterr()
    assert sessions.run_backlog(crewed, env(crewed, SHIPS), NOW, 'add', sender='guns', job='Work: Harbour',
                                text='All of it.', state_of=alive, replaces=[old]) == 0
    handover = newest(crewed)
    assert f'j{old} folded under j{handover}: Paint.' in capsys.readouterr().out
    assert backlog_done(crewed, handover) == 0
    assert f'j{old} back in the queue (unfolded: j{handover} closed by backlog done).' in capsys.readouterr().out
    assert links(crewed) == [(old, handover, 'folds'), (old, handover, 'unfolds')]
    assert notes_of(crewed, old)[-1] == f'unfolded: j{handover} closed by backlog done'
    assert row(crewed, old)['closed_at'] is None


def test_backlog_done_of_queued_work_unfolds(crewed, capsys):
    first, _ = queued(crewed, capsys, 'Dock lights')
    new, _ = queued(crewed, capsys, 'Harbour rework', replaces=[first])
    capsys.readouterr()
    assert backlog_done(crewed, new) == 0
    assert f'j{first} back in the queue (unfolded: j{new} closed by backlog done).' in capsys.readouterr().out
    assert notes_of(crewed, first)[-1] == f'unfolded: j{new} closed by backlog done'
    assert row(crewed, new)['closed_at'] is not None and row(crewed, first)['closed_at'] is None
    assert held(crewed) == {}


def test_status_job_done_unfolds(crewed, capsys):
    second, new = folded_under_new(crewed, capsys, 'Rig')
    capsys.readouterr()
    assert sessions.run_status(crewed, env(crewed, SHIPS), NOW, None, None, None, job_done=True,
                               state_of=alive) == 0
    out = capsys.readouterr().out
    assert f'Closed j{new}: Harbour.' in out
    assert f'j{second} back in the queue (unfolded: j{new} closed by status --job-done).' in out
    assert notes_of(crewed, second)[-1] == f'unfolded: j{new} closed by status --job-done'
    assert row(crewed, second)['closed_at'] is None and second not in held(crewed)


def test_reopen_after_an_unfolding_close_folds_nothing_back(crewed, capsys):
    second, new = folded_under_new(crewed, capsys, 'Rig')
    sessions.run_status(crewed, env(crewed, SHIPS), NOW, None, None, None, job_done=True, state_of=alive)
    job(crewed, [f'j{new}', 'reopen'])
    assert second not in held(crewed)  # unfolded, so a reopen folds nothing back


def test_queue_drop_unfolds(crewed, capsys):
    filed, _ = queued(crewed, capsys, 'Dock lights')
    new, _ = queued(crewed, capsys, 'Harbour rework', by=TERRAIN, replaces=[filed])
    capsys.readouterr()
    assert sessions.run_queue(crewed, env(crewed, TERRAIN), NOW, 'ships', drop=f'j{new}', state_of=alive) == 0
    assert f'j{filed} back in the queue (unfolded: j{new} closed by queue --drop).' in capsys.readouterr().out
    assert notes_of(crewed, filed)[-1] == f'unfolded: j{new} closed by queue --drop'
    assert row(crewed, filed)['closed_at'] is None and held(crewed) == {}


def test_relabel_unfolds(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    capsys.readouterr()
    assert sessions.run_relabel(crewed, env(crewed, SHIPS), NOW, f'j{new}', False, True, None, state_of=alive) == 0
    assert f'j{first} back in the queue (unfolded: j{new} closed by relabel).' in capsys.readouterr().out
    assert notes_of(crewed, first)[-1] == f'unfolded: j{new} closed by relabel'
    assert row(crewed, first)['closed_at'] is None and held(crewed) == {}


def test_external_drop_unfolds(crewed, capsys):
    with sessions._writing(project(crewed)) as conn:
        outside = store.file_external(conn, store.party(conn, SID_B, None), 'pi:scout', 'Look around', 'x.', STAMP)
        store.clear_external(conn, outside, STAMP)
    first, new = folded_under_new(crewed, capsys, 'Paint')
    assert job(crewed, [f'j{new}'], merge=f'j{outside}') == 0  # the outside job now holds the fold
    assert held(crewed) == {first: outside}
    capsys.readouterr()
    assert sessions.run_external(crewed, env(crewed, TERRAIN), NOW, 'drop', f'j{outside}', state_of=alive,
                                 in_chain=lambda pid: pid == TERRAIN[1]) == 0
    assert f'j{first} back in the queue (unfolded: j{outside} closed by external drop).' in capsys.readouterr().out
    assert notes_of(crewed, first)[-1] == f'unfolded: j{outside} closed by external drop'
    assert row(crewed, first)['closed_at'] is None and held(crewed) == {}


def test_links_append_only_state_newest_row(crewed, capsys):
    first, new = folded_under_new(crewed, capsys, 'Paint')
    job(crewed, [f'j{first}'], unfold=True)
    with sessions._writing(project(crewed)) as conn:
        said = fold.apply_replaces(conn, new, [first], store.key_of(conn, SID_B), False, STAMP)
        assert notes_store.pair_state(conn, first, new) == 'folds'
    assert said == [f'j{first} folded under j{new}: Paint.']
    assert links(crewed) == [(first, new, 'folds'), (first, new, 'unfolds'), (first, new, 'folds')]
    assert held(crewed) == {first: new}
