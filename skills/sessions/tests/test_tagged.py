"""j478 task 11 (spec B): an intake job never started, untouched for UNTOUCHED_DAYS, is tagged to triage, computed
live: it leaves ready, work, top, open-me and needs-you counts and is counted `to triage`; nothing closes, drops or
moves it. `job jN keep --why` quiets it for KEPT_QUIET_DAYS. Admin history notes never restart its clock; a test
lists every note the skill writes and classifies it. Temp project only, injected now."""
import ast
import json
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_fold as fold
import sessions_notes_store as notes_store
import sessions_tagged as tagged
import sessions_workload as workload
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, directory,
                     me, project, put_file, store)
from sessions_base import (CLEARED_NOTE, CURRENT_NOTE, KEPT_NOTE, KEPT_QUIET_DAYS, LINK_BY, MERGE_MOVED, MERGE_NOTE,
                           MOVE_NOTE, MOVED_NOTE, MOVED_TO, NEW_NOTE, QUEUED_TO, Refusal, STAGE_2_NOTE, _stamp,
                           TO_TRIAGE_NOTE, TRIAGE_NOTE, UNTOUCHED_DAYS)
from sessions_fold import (CARRIED, CLOSED_WITH, FOLDED_UNDER, REOPENED_WITH, UNFOLDED_APART, UNFOLDED_BY,
                           UNFOLDED_FROM, UNFOLDED_LEFT)
from sessions_relabel import RELABELLED
from sessions_owner import RETITLED

OLD = NOW - timedelta(days=UNTOUCHED_DAYS + 1)  # untouched past the window
RECENT = NOW - timedelta(days=1)
GUNS, SHIPS, TERRAIN = (SID_A, 100), (SID_B, 101), (SID_C, 102)  # terrain is the coordinator


@pytest.fixture
def crewed(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def env(root, by):
    sid, pid = by
    return me(root, sid=sid, pid=pid)


def made(root, sid, title, when=OLD, stage='intake'):
    """A job of the session's own, not current, made at `when` (one `new` history row then)."""
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.party(conn, sid, None), title, stage, _stamp(when), 'command', False)


def write(root, action):
    with sessions._writing(project(root)) as conn:
        return action(conn)


def tags(root, sid=SID_B, now=NOW, held=(), next_listed=()):
    with sessions._reading(project(root)) as conn:
        return tagged.tagged_jobs(conn, [store.key_of(conn, sid)], now, set(held), set(next_listed))


def work(root, sid=SID_B, now=NOW, states=None):
    return workload.session_work(project(root), directory(root, states=states),
                                 sessions.load_coordinator(project(root)), now)[sid]


def history(root, number):
    with sessions._reading(project(root)) as conn:
        return [(row['stage'], row['by'], row['note']) for row in store.history(conn, number)]


def snapshot(root):
    with sessions._reading(project(root)) as conn:
        return ([tuple(row) for row in conn.execute('SELECT * FROM jobs ORDER BY id')],
                [tuple(row) for row in conn.execute('SELECT rowid, * FROM job_history ORDER BY rowid')])


def database(root):
    """Every table's rows: a refused command leaves the whole database as it was (a Refusal commits earlier writes)."""
    with sessions._reading(project(root)) as conn:
        names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {name: sorted((tuple(row) for row in conn.execute(f'SELECT * FROM "{name}"')), key=repr)
                for name in names}


# -- every history note the skill writes, admin or activity ----------------------------------------------------------

SKILL = Path(sessions.__file__).resolve().parent
WRITERS = ('_history', 'add_history', 'set_stage', 'close_job', 'reopen_job', 'link_job')  # note: 6th argument
NOT_JOB_HISTORY = ('sessions_accounts.py', 'sessions_worktrees.py')  # a `_history` of their own (accounts, git)
PASS = ('passthrough', ())  # a writer's own `note` parameter: its callers' notes are listed


def _sample(template, **fields):
    return template.format(**fields)


# (file, the note argument as written) -> (admin | activity | passthrough, notes it writes). A new writer fails the
# test until it is listed here; an admin note restarts no job's untouched clock (sessions_tagged.ADMIN_NOTES).
NOTES = {
    ('sessions_store.py', 'note'): PASS,  # set_stage, reopen_job, link_job
    ('sessions_store.py', 'note or how'): PASS,  # close_job
    ('sessions_store.py', 'NEW_NOTE'): ('admin', (NEW_NOTE,)),
    ('sessions_store.py', 'CURRENT_NOTE'): ('admin', (CURRENT_NOTE,)),
    ('sessions_store.py', 'MOVED_TO.format(owner=owner_name) if owner_name else MOVED_NOTE'):
        ('admin', (_sample(MOVED_TO, owner='ships'), MOVED_NOTE)),
    ('sessions_store.py', "'done'"): ('activity', ('done',)),
    ('sessions_store.py', "'dropped'"): ('activity', ('dropped',)),
    ('sessions_store.py', "'off the next list'"): ('activity', ('off the next list',)),
    ('sessions_coordinator_store.py', 'NEW_NOTE'): ('admin', (NEW_NOTE,)),
    ('sessions_coordinator_store.py', 'QUEUED_TO.format(name=name)'): ('admin', (_sample(QUEUED_TO, name='ships'),)),
    ('sessions_coordinator_store.py', "'dropped'"): ('activity', ('dropped',)),
    ('sessions_coordinator_store.py', "RETITLED.format(old=found['title'] or '')"):
        ('activity', (_sample(RETITLED, old='Queued'),)),  # ledger M-T13-3: as `job --title` writes
    ('sessions_external_store.py', 'NEW_NOTE'): ('admin', (NEW_NOTE,)),
    ('sessions_external_store.py', 'CLEARED_NOTE'): ('admin', (CLEARED_NOTE,)),
    ('sessions_external_store.py', "'dropped by the coordinator'"): ('activity', ('dropped by the coordinator',)),
    ('sessions_merge_fold.py', 'MOVED.format(source=fold.noted)'): ('admin', (_sample(MERGE_MOVED, source='Old'),)),
    ('sessions_project_commands.py', 'LINK_BY.format(change=_link_change(found, new_project, new_phase), who=who)'):
        ('admin', (_sample(LINK_BY, change='project none -> p1', who='guns'),
                   _sample(LINK_BY, change='phase none -> build', who='project manager'),
                   _sample(LINK_BY, change='project p1 -> p2, phase build', who='guns'),
                   _sample(LINK_BY, change='project p2 -> none, phase build -> none', who='terrain'))),
    ('sessions_fold.py', 'FOLDED_UNDER.format(new=new_job, caller=caller_name)'):
        ('activity', (_sample(FOLDED_UNDER, new=9, caller='guns'),)),
    ('sessions_fold.py', 'UNFOLDED_FROM.format(new=new)'): ('activity', (_sample(UNFOLDED_FROM, new=9),)),
    ('sessions_fold.py', 'CLOSED_WITH.format(new=new)'): ('activity', (_sample(CLOSED_WITH, new=9),)),
    ('sessions_fold.py', 'UNFOLDED_BY.format(new=new, path=path)'):
        ('activity', (_sample(UNFOLDED_BY, new=9, path='queue --drop'),)),
    ('sessions_fold.py', 'CARRIED.format(target=target, new=new)'): ('activity', (_sample(CARRIED, target=8, new=9),)),
    ('sessions_fold.py', 'REOPENED_WITH.format(new=new)'): ('activity', (_sample(REOPENED_WITH, new=9),)),
    # UNFOLDED_FROM above: written twice (unfold, carry_folds)
    ('sessions_fold.py', 'why'): ('activity', (_sample(UNFOLDED_APART, new=9), _sample(UNFOLDED_LEFT, new=9))),
    ('sessions_handover.py', "'done'"): ('activity', ('done',)),
    ('sessions_outside.py', "'done'"): ('activity', ('done',)),
    ('sessions_jobs.py', "'gate'"): ('activity', ('gate',)),
    ('sessions_jobs.py', 'name'): ('activity', ('brainstorming', 'writing-plans', 'subagent-driven-development')),
    ('sessions_jobs.py', "f'{invocation.script} {task}'"): ('activity', ('task-done 3', 'task-brief 4')),
    ('sessions_jobs.py', "'review-package'"): ('activity', ('review-package',)),
    ('sessions_relabel.py', 'RELABELLED.format(note=made)'): ('activity', (_sample(RELABELLED, note=4),)),
    ('sessions_relabel.py', "f'from note n{number}'"): ('activity', ('from note n4',)),
    ('sessions_repeat.py', "f'not a repeat of j{other}'"): ('activity', ('not a repeat of j9',)),
    ('sessions_work.py', "'dropped from the queue'"): ('activity', ('dropped from the queue',)),
    ('sessions_work.py', "'correction'"): ('activity', ('correction',)),
    ('sessions_work.py', "MERGE_NOTE.format(target=target['id'])"): ('activity', (_sample(MERGE_NOTE, target=9),)),
    ('sessions_work.py', 'note'): ('activity', ('', 'not needed: the panel went')),  # drop, its --why or none
    ('sessions_work.py', "'reopened'"): ('activity', ('reopened',)),
    ('sessions_work.py', 'KEPT_NOTE.format(why=kept)'): ('activity', (_sample(KEPT_NOTE, why='still wanted'),)),
    ('sessions_triage.py', 'note'): ('activity', (_sample(TRIAGE_NOTE, why='landed in j9'),)),  # triage close
    # F3: a retitle is an edit (restarts the clock); an untitled job named by --doing, the coordinator's (prefix) too
    ('sessions_owner.py', "prefix + RETITLED.format(old=found['title'] or '')"):
        ('activity', (_sample(RETITLED, old='Dock lights'), _sample(RETITLED, old='untitled (brainstorming)'),
                      _sample(RETITLED, old=''), 'coordinator: ' + _sample(RETITLED, old='Dock lights'),
                      'coordinator: undo: ' + _sample(RETITLED, old='Dock lamps'))),  # the undo's: the same action
    # F1, F2 (task 14): the flag and a move are bookkeeping; the coordinator's close, reopen and unfold are activity,
    # as the owner's own (ruling R11: a coordinator's action is classified as the same action by the owner)
    ('sessions_owner.py', 'CURRENT_NOTE'): ('admin', (CURRENT_NOTE,)),  # a moved job stays started
    ('sessions_owner.py', 'prefix + moved'):
        ('admin', (_sample(MOVE_NOTE, source='guns', target='ships'), 'moved from guns to ships (was next)',
                   'coordinator: ' + _sample(MOVE_NOTE, source='UI', target='ships'),
                   'coordinator: undo: ' + _sample(MOVE_NOTE, source='ships', target='UI'))),
    ('sessions_owner.py', 'PREFIX + TO_TRIAGE_NOTE.format(why=change.why)'):
        ('admin', ('coordinator: ' + _sample(TO_TRIAGE_NOTE, why='landed in j9'),)),
    ('sessions_owner.py', 'PREFIX + CLOSED_FOR.format(how=how, because=change.because, why=change.why)'):
        ('activity', ('coordinator: dropped: cancelled: the owner cancelled it', 'coordinator: done: landed: in j9')),
    ('sessions_owner.py', 'PREFIX + REOPENED + was'): ('activity', ('coordinator: reopened',
                                                                   'coordinator: reopened (was next)')),
    ('sessions_owner.py', 'PREFIX + sessions_fold.UNFOLDED_FROM.format(new=new)'):
        ('activity', ('coordinator: ' + _sample(UNFOLDED_FROM, new=9),)),
}


def _note_argument(call, name):
    """The note a writer call passes, as written; None when it writes no row (link_job without a stamp)."""
    keywords = {item.arg: item.value for item in call.keywords}
    if name == 'link_job' and len(call.args) < 5 and 'stamp' not in keywords:
        return None
    given = call.args[5] if len(call.args) > 5 else keywords.get('note')
    if given is not None:
        return ast.unparse(given)
    if name == 'close_job':
        return ast.unparse(call.args[2])  # no note: the row's note is how it closed
    return "'reopened'" if name == 'reopen_job' else "''"


def _notes_written():
    found = []
    for path in sorted(SKILL.glob('*.py')):
        for call in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if not isinstance(call, ast.Call):
                continue
            name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, 'id', None)
            if name not in WRITERS or (name == '_history' and path.name in NOT_JOB_HISTORY):
                continue
            note = _note_argument(call, name)
            if note is not None:
                found.append((path.name, note))
    return found


def test_every_history_note_literal_is_classified():
    written = _notes_written()
    assert [item for item in written if item not in NOTES] == []  # a new note: classify it in NOTES
    assert [item for item in NOTES if item not in written] == []  # a note no longer written: its entry goes
    for (file, argument), (kind, samples) in NOTES.items():
        for sample in samples:
            assert tagged.is_admin(sample) is (kind == 'admin'), (file, argument, sample)
    # rows written by SQL, not a writer call: the 2 -> 3 upgrade's one row per job, and _history itself
    inserts = {path.name: path.read_text(encoding='utf-8').count('INSERT INTO job_history')
               for path in SKILL.glob('*.py')}
    assert {name: count for name, count in inserts.items() if count} == {'sessions_store.py': 2}
    assert tagged.is_admin(STAGE_2_NOTE) and tagged.is_admin(_sample(MOVE_NOTE, source='guns', target='ships'))
    assert tagged.is_admin('coordinator: ' + _sample(QUEUED_TO, name='ships'))  # by the rest of the note
    assert not tagged.is_admin('') and not tagged.is_admin('coordinator: ')
    assert not tagged.is_admin('new work came in') and not tagged.is_admin('current affairs')


# -- the tag -----------------------------------------------------------------------------------------------------------

def test_untouched_intake_past_window_is_tagged(crewed):
    old = made(crewed, SID_B, 'Dock lights')
    fresh = made(crewed, SID_B, 'Harbour', when=NOW - timedelta(days=UNTOUCHED_DAYS - 1))
    built = made(crewed, SID_B, 'Hull', stage='spec')  # past intake: started
    assert tags(crewed) == {old: OLD + timedelta(days=UNTOUCHED_DAYS)}
    assert fresh not in tags(crewed) and built not in tags(crewed)
    assert tags(crewed, now=OLD + timedelta(days=UNTOUCHED_DAYS)) == {}  # older than the window, not as old


def test_admin_notes_do_not_restart_the_clock(crewed):
    number = made(crewed, SID_B, 'Dock lights')
    for note in (_sample(QUEUED_TO, name='ships'), CLEARED_NOTE, _sample(MOVED_TO, owner='ships'),
                 _sample(MERGE_MOVED, source='Old'), _sample(MOVE_NOTE, source='guns', target='ships'),
                 _sample(LINK_BY, change='project none -> p1', who='guns'), 'coordinator: ' + NEW_NOTE):
        write(crewed, lambda conn: store.add_history(conn, number, 'intake', _stamp(RECENT), 'command', note))
    assert tags(crewed) == {number: OLD + timedelta(days=UNTOUCHED_DAYS)}
    write(crewed, lambda conn: store.add_history(conn, number, 'intake', _stamp(RECENT), 'session',
                                                 f'not a repeat of j{number + 1}'))
    assert tags(crewed) == {}
    assert tags(crewed, now=RECENT + timedelta(days=UNTOUCHED_DAYS + 1)) == {
        number: RECENT + timedelta(days=UNTOUCHED_DAYS)}


def test_make_current_and_promote_write_a_current_row(crewed):
    first = made(crewed, SID_B, 'Dock lights')
    write(crewed, lambda conn: store.make_current(conn, first, _stamp(RECENT)))
    assert history(crewed, first) == [('intake', 'command', NEW_NOTE), ('intake', 'command', CURRENT_NOTE)]
    second = write(crewed, lambda conn: store.new_job(conn, store.key_of(conn, SID_B), 'Harbour', 'spec',
                                                      _stamp(RECENT), 'session', current=True))
    assert history(crewed, second) == [('spec', 'session', NEW_NOTE), ('spec', 'command', CURRENT_NOTE)]
    write(crewed, lambda conn: store.close_job(conn, second, 'done', _stamp(NOW), 'session'))  # first comes back
    assert history(crewed, first)[-1] == ('intake', 'command', CURRENT_NOTE)
    with sessions._reading(project(crewed)) as conn:
        assert store.current_job(conn, store.key_of(conn, SID_B))['id'] == first
        assert tagged.ever_current(conn, first) and tagged.ever_current(conn, second)
    write(crewed, lambda conn: store.reopen_job(conn, second, _stamp(NOW), 'session'))
    assert history(crewed, second)[-2:] == [('spec', 'session', 'reopened'), ('spec', 'command', CURRENT_NOTE)]


def test_note_into_job_restarts_the_clock(crewed):
    number = made(crewed, SID_B, 'Dock lights')
    write(crewed, lambda conn: notes_store.add_note(conn, store.key_of(conn, SID_B), 'Blue lights', 'Blue ones.',
                                                    f'into j{number}', 'queued', _stamp(RECENT), job=number))
    assert tags(crewed) == {}
    assert tags(crewed, now=RECENT + timedelta(days=UNTOUCHED_DAYS + 1)) == {
        number: RECENT + timedelta(days=UNTOUCHED_DAYS)}


def test_once_current_job_never_tagged(crewed):
    number = made(crewed, SID_B, 'Dock lights')
    write(crewed, lambda conn: store.make_current(conn, number, _stamp(OLD)))
    write(crewed, lambda conn: store.close_job(conn, number, 'done', _stamp(OLD), 'session'))
    write(crewed, lambda conn: store.reopen_job(conn, number, _stamp(OLD), 'session', make_current=False))
    with sessions._reading(project(crewed)) as conn:
        found = store.job(conn, number)
        assert (found['stage'], found['current'], found['set_aside'], found['closed_at']) == ('intake', 0, None, None)
        assert tagged.ever_current(conn, number)
    assert tags(crewed) == {}
    plain = made(crewed, SID_B, 'Harbour')
    with sessions._reading(project(crewed)) as conn:
        assert not tagged.ever_current(conn, plain)
    assert tags(crewed) == {plain: OLD + timedelta(days=UNTOUCHED_DAYS)}


def test_pre_upgrade_started_job_never_tagged(crewed):
    # made before schema 21 wrote current rows (none in the database yet): started = a stage past intake, or facts
    staged = made(crewed, SID_B, 'Dock lights')
    write(crewed, lambda conn: store.set_stage(conn, staged, 'spec', _stamp(OLD), 'session', 'correction'))
    write(crewed, lambda conn: store.set_stage(conn, staged, 'intake', _stamp(OLD), 'session', 'correction'))
    facts = made(crewed, SID_B, 'Harbour')
    write(crewed, lambda conn: store.add_job_fact(conn, facts, 'committed', '1a2b3c4', _stamp(OLD)))
    plain = made(crewed, SID_B, 'Hull')
    assert tags(crewed) == {plain: OLD + timedelta(days=UNTOUCHED_DAYS)}
    # once a current row exists, a job made after it is judged by current rows alone
    other = made(crewed, SID_A, 'Recoil')
    write(crewed, lambda conn: store.make_current(conn, other, _stamp(OLD)))
    later = made(crewed, SID_B, 'Mast')
    write(crewed, lambda conn: store.set_stage(conn, later, 'spec', _stamp(OLD), 'session', 'correction'))
    write(crewed, lambda conn: store.set_stage(conn, later, 'intake', _stamp(OLD), 'session', 'correction'))
    assert set(tags(crewed)) == {plain, later}


def test_set_aside_and_folded_never_tagged(crewed):
    aside = made(crewed, SID_B, 'Dock lights')
    write(crewed, lambda conn: store.make_current(conn, aside, _stamp(OLD)))
    new = made(crewed, SID_B, 'Harbour')
    write(crewed, lambda conn: store.make_current(conn, new, _stamp(OLD)))  # aside set aside
    folded = made(crewed, SID_B, 'Hull')
    write(crewed, lambda conn: fold.apply_replaces(conn, new, [folded], store.key_of(conn, SID_B), False,
                                                   _stamp(OLD)))
    with sessions._reading(project(crewed)) as conn:
        assert store.job(conn, aside)['set_aside'] is not None and fold.open_folds(conn) == {folded: new}
    assert tags(crewed) == {}
    write(crewed, lambda conn: fold.unfold(conn, folded, _stamp(OLD), store.key_of(conn, SID_B)))
    assert tags(crewed) == {folded: OLD + timedelta(days=UNTOUCHED_DAYS)}  # unfolded: back, still untouched


def test_plan_grant_ask_after_named_job_never_tagged(crewed):
    planned, granted, asked, blocked, waits, waited_on, done_plan, plain = (
        made(crewed, SID_B, title) for title in ('Planned', 'Granted', 'Asked', 'Blocked', 'Waits', 'Waited on',
                                                 'Done plan', 'Plain'))
    write(crewed, lambda conn: store.set_after(conn, waits, [waited_on]))
    coordinator_file(crewed, SID_C, 102, START + 102,
                     plan=[{'id': 'p1', 'sessionId': SID_B, 'name': 'ships', 'count': 1, 'state': 'pending',
                            'tasks': f'j{planned}'},
                           {'id': 'p2', 'sessionId': SID_B, 'name': 'ships', 'count': 1, 'state': 'done',
                            'tasks': f'j{done_plan}'}],
                     grants={SID_B: {'name': 'ships', 'count': 1, 'tasks': f'j{granted} the grant',
                                     'granted': _stamp(RECENT), 'pid': 101, 'procStart': str(START + 101)}})
    put_file(crewed, SID_B, 'Craft.', asks=[
        {'id': 1, 'run': '', 'why': 'Which lights?', 'at': _stamp(RECENT), 'job': asked},
        {'id': 2, 'run': '', 'why': 'Which hull?', 'at': _stamp(RECENT), 'blocks': blocked}], askLast=2)
    with sessions._reading(project(crewed)) as conn:
        named = tagged.held_jobs(conn, sessions.load_coordinator(project(crewed)),
                                 sessions.load_session_files(project(crewed)))
        assert {planned, granted, asked, blocked, waits, waited_on} <= named
        assert done_plan not in named and plain not in named
    assert set(tags(crewed, held=named)) == {done_plan, plain}
    assert work(crewed).to_triage == 2


def test_next_listed_job_of_running_session_not_tagged_closed_session_tagged(crewed):
    put_file(crewed, SID_B, 'Craft.', status={'doing': '', 'next': ['hull'], 'stuck': '', 'at': _stamp(OLD)})
    with sessions._reading(project(crewed)) as conn:
        listed = [row['id'] for row in store.open_jobs(conn, store.key_of(conn, SID_B)) if row['next_rank'] is not None]
    assert len(listed) == 1
    running = work(crewed)
    assert (running.to_triage, running.jobs) == (0, tuple(listed))
    (crewed / 'sessions' / '101.json').unlink()  # ships closes
    closed = work(crewed)
    assert (closed.to_triage, closed.ready, closed.work, closed.top) == (1, 0, 0, None)
    assert not workload.open_me(closed, False)


def test_tagged_off_ready_work_top_open_me_counted_to_triage(crewed):
    old = made(crewed, SID_B, 'Dock lights')
    fresh = made(crewed, SID_B, 'Harbour', when=NOW - timedelta(hours=1))  # not passed over: `1 ready` alone
    found = work(crewed)
    assert (found.work, found.ready, found.top, found.jobs, found.open_jobs, found.to_triage) == (
        1, 1, fresh, (fresh,), 2, 1)
    assert found.tagged == (old,)
    put_file(crewed, SID_B, 'Craft.')
    text = sessions_board_text(crewed)
    row = next(line for line in text.splitlines() if line.startswith('ships ('))
    assert '; 1 ready' in row and row.endswith('; 1 to triage)')
    data = board_data(crewed)
    entry = next(item for item in data['sessions'] if item['name'] == 'ships')
    assert (entry['work'], entry['ready'], entry['toTriage']) == (1, 1, 1)
    with sessions._reading(project(crewed)) as conn:
        assert store.job(conn, old)['closed_at'] is None  # tagged, never closed


def test_needs_you_ignores_tagged(crewed, capsys):
    put_file(crewed, SID_A, 'Weapons.', status={'doing': '', 'next': ['recoil'], 'stuck': '', 'at': _stamp(RECENT)})
    put_file(crewed, SID_B, 'Craft.', status={'doing': '', 'next': [], 'stuck': '', 'at': _stamp(RECENT)})
    assert sessions.run_queue(crewed, env(crewed, TERRAIN), OLD, 'ships', job='Dock lights', text='', work=True,
                              state_of=alive) == 0  # queued a month ago, untouched since
    closed_session(crewed, SID_D, 'UI')
    made(crewed, SID_D, 'Panel')  # UI's only job: tagged
    sessions.run_day(crewed, env(crewed, TERRAIN), NOW, 'open', at_once=3, total=None, unlimited=True,
                     state_of=alive)
    capsys.readouterr()
    assert sessions.run_advance(crewed, env(crewed, TERRAIN), NOW, as_json=True, state_of=alive) == 0
    needs = json.loads(capsys.readouterr().out)['needs']
    assert [need['text'] for need in needs] == ['3 places free; ready: guns']  # ships' queued job, UI's: tagged
    assert work(crewed).to_triage == 1 and work(crewed, SID_D).to_triage == 1


def test_a_session_holding_only_tagged_jobs_never_closes(tmp_path):
    # review I1: tagged jobs wait for the owner's triage (spec B), so their tab stays: no `can close`, no auto close
    from test_auto_close import scene, ships
    scene(tmp_path)  # ships: reopened by the coordinator, idle past CLOSE_IDLE_MINUTES, nothing queued
    line = f'can close: ships (nothing queued, idle {sessions.CLOSE_IDLE_MINUTES + 5} min)'
    assert line in sessions_board_text(tmp_path).splitlines()  # the control: no jobs, closable
    made(tmp_path, SID_B, 'Dock lights')
    made(tmp_path, SID_B, 'Harbour')
    assert len(tags(tmp_path)) == 2
    row = ships(tmp_path)
    assert (row['work'], row['toTriage'], row['canClose'], row['closeByCoordinator']) == (0, 2, False, False)
    assert not [text for text in sessions_board_text(tmp_path).splitlines() if text.startswith('can close: ships')]


@pytest.mark.parametrize('queued, holding', [(RECENT, True), (OLD, False)])
def test_a_tagged_queued_job_makes_no_session_ready_for_a_held_place(tmp_path, queued, holding):
    # review M1: the board's `not offered` and `holding a place` leave tagged jobs out, as advance's need 4 does
    from test_board import HOLDING, board, holding_setting, holds_place
    from test_board_json import board_json, session
    holding_setting(tmp_path, ships_next=())  # one place, held by guns cleared and idle; ships: no next line
    assert sessions.run_queue(tmp_path, env(tmp_path, TERRAIN), queued, 'ships', job='Dock lights', text='',
                              work=True, state_of=alive) == 0  # ships's only work
    assert len(tags(tmp_path)) == (0 if holding else 1)
    assert (HOLDING in board(tmp_path, sid=SID_C, pid=102, brief=True).splitlines()) is holding
    assert bool(holds_place(tmp_path)) is holding
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'ships')['notReady'] == (
        None if holding else 'only to triage')  # M-T11-1: not the empty queue's `no next line`


def test_closed_session_with_only_tagged_jobs_shows_no_open_me(crewed):
    closed_session(crewed, SID_D, 'UI')
    made(crewed, SID_D, 'Panel')
    made(crewed, SID_D, 'Icons')
    found = work(crewed, SID_D)
    assert (found.work, found.ready, found.to_triage) == (0, 0, 2) and not workload.open_me(found, False)
    lines = [line for line in sessions_board_text(crewed).split('Jobs: ')[0].splitlines() if 'UI' in line]
    assert lines == ['UI: closed, 2 to triage']
    data = board_data(crewed)
    entry = next(item for item in data['notRunning'] if item['id'] == SID_D)
    assert (entry['openMe'], entry['work'], entry['toTriage']) == (False, 0, 2)
    assert next(item for item in data['closedBars'] if item['id'] == SID_D)['toTriage'] == 2


# -- keep ------------------------------------------------------------------------------------------------------------

def keep(root, number, why='still wanted', by=SHIPS, now=NOW):
    return sessions.run_job(root, env(root, by), now, [f'j{number}', 'keep'], why=why, state_of=alive)


def test_keep_quiets_then_retags_after_kept_quiet_days(crewed, capsys):
    number = made(crewed, SID_B, 'Dock lights')
    assert set(tags(crewed)) == {number}
    capsys.readouterr()
    assert keep(crewed, number) == 0
    assert capsys.readouterr().out == (f'j{number} kept (still wanted): not tagged to triage again for '
                                       f'{KEPT_QUIET_DAYS} days.\n')
    assert history(crewed, number)[-1] == ('intake', 'session', _sample(KEPT_NOTE, why='still wanted'))
    assert tags(crewed) == {}
    assert tags(crewed, now=NOW + timedelta(days=UNTOUCHED_DAYS + 1)) == {}
    assert tags(crewed, now=NOW + timedelta(days=KEPT_QUIET_DAYS + 1)) == {
        number: NOW + timedelta(days=KEPT_QUIET_DAYS)}
    with sessions._reading(project(crewed)) as conn:
        assert store.job(conn, number)['stage'] == 'intake'
    # any later activity is the newest: the month's clock again
    write(crewed, lambda conn: store.add_history(conn, number, 'intake', _stamp(NOW + timedelta(days=1)), 'session',
                                                 f'not a repeat of j{number + 1}'))
    assert tags(crewed, now=NOW + timedelta(days=UNTOUCHED_DAYS + 2)) == {
        number: NOW + timedelta(days=UNTOUCHED_DAYS + 1)}


def test_keep_refused_for_non_owner(crewed):
    number = made(crewed, SID_B, 'Dock lights')
    before = database(crewed)  # review M4: guns has no row yet; the refusal adds none
    assert GUNS[0] not in {row[1] for row in before['sessions']}  # column 1: conversation_id
    for by in (GUNS, TERRAIN):  # as sessions.main runs it: a Refusal commits what was written before it
        with pytest.raises(Refusal, match=f'j{number} is not an open job of yours'):
            sessions._in_scope(lambda: keep(crewed, number, by=by))
    with pytest.raises(Refusal, match='--why'):
        keep(crewed, number, why=None)
    with pytest.raises(Refusal, match='--why'):
        keep(crewed, number, why='  ')
    with pytest.raises(Refusal, match='job keep takes the job'):
        sessions.run_job(crewed, env(crewed, SHIPS), NOW, ['keep'], why='still wanted', state_of=alive)
    assert database(crewed) == before


@pytest.mark.parametrize('action', ['drop', 'done', 'current'])
def test_drop_done_current_refused_for_non_owner_write_nothing(crewed, action):
    # M-T11-4: as keep (review M4): the non-owner refusal comes before any write, a party row included
    number = made(crewed, SID_B, 'Dock lights')
    before = database(crewed)
    assert GUNS[0] not in {row[1] for row in before['sessions']}  # column 1: conversation_id
    with pytest.raises(Refusal):
        sessions._in_scope(lambda: sessions.run_job(crewed, env(crewed, GUNS), NOW, [f'j{number}', action],
                                                    state_of=alive))
    assert database(crewed) == before


def test_stage_change_restarts_the_clock(crewed):
    other = made(crewed, SID_A, 'Recoil')
    write(crewed, lambda conn: store.make_current(conn, other, _stamp(OLD)))  # schema 21: current rows written
    number = made(crewed, SID_B, 'Dock lights')
    assert set(tags(crewed)) == {number}
    write(crewed, lambda conn: store.set_stage(conn, number, 'spec', _stamp(RECENT), 'session', 'correction'))
    assert tags(crewed) == {}
    write(crewed, lambda conn: store.set_stage(conn, number, 'intake', _stamp(RECENT), 'session', 'correction'))
    assert tags(crewed) == {}
    assert tags(crewed, now=RECENT + timedelta(days=UNTOUCHED_DAYS + 1)) == {
        number: RECENT + timedelta(days=UNTOUCHED_DAYS)}


def test_reading_paths_leave_tagged_jobs_unchanged(crewed, capsys, monkeypatch):
    put_file(crewed, SID_B, 'Craft.')
    first = made(crewed, SID_B, 'Dock lights')
    made(crewed, SID_B, 'Harbour')
    closed_session(crewed, SID_D, 'UI')
    made(crewed, SID_D, 'Panel')
    assert set(tags(crewed)) == {first, first + 1}
    sessions.run_day(crewed, env(crewed, TERRAIN), NOW, 'open', at_once=3, total=None, unlimited=True,
                     state_of=alive)  # advance reads work (so the tags) only while filling a day's places
    read, calls = tagged.tagged_jobs, []
    monkeypatch.setattr(tagged, 'tagged_jobs', lambda *args: calls.append(args) or read(*args))
    before = snapshot(crewed)
    sessions.run_board(crewed, env(crewed, TERRAIN), NOW, state_of=alive, as_json=True)
    sessions.run_board(crewed, env(crewed, TERRAIN), NOW, state_of=alive)
    boards = len(calls)
    sessions.run_advance(crewed, env(crewed, TERRAIN), NOW, as_json=True, state_of=alive)
    assert len(calls) > boards  # review M2: advance's needs read the tags
    sessions.run_jobs(crewed, env(crewed, SHIPS), NOW)
    sessions.run_jobs(crewed, env(crewed, TERRAIN), NOW, everyone=True)
    capsys.readouterr()
    assert snapshot(crewed) == before


# -- board helpers ---------------------------------------------------------------------------------------------------

def closed_session(root, sid, name):
    from helpers import jsonl, title, write_transcript
    write_transcript(root, sid, jsonl(title(sid, name)))
    put_file(root, sid, f'{name}.')


def sessions_board_text(root):
    from test_board import board
    return board(root)


def board_data(root):
    from test_board_json import board_json
    return board_json(root)


def test_transcript_gone_session_counts_tagged_jobs_to_triage_not_as_work(crewed):
    # RR-2: a closed session whose transcript is gone counts tagged jobs `N to triage`, as the live rows do; the
    # real run (487a2633) listed every queued title there, the tagged one as work
    put_file(crewed, SID_D, 'UI.', name='ui')  # closed, no transcript: gone
    assert sessions.run_queue(crewed, env(crewed, TERRAIN), OLD, 'ui', job='Dock lights', text='', work=True,
                              state_of=alive) == 0  # queued a month ago, untouched since: tagged
    assert sessions.run_queue(crewed, env(crewed, TERRAIN), RECENT, 'ui', job='Harbour', text='', work=True,
                              state_of=alive) == 0
    found = work(crewed, SID_D)
    assert (found.ready, found.to_triage) == (1, 1)
    text = sessions_board_text(crewed)
    assert 'Dock lights' not in text
    start = text.splitlines().index('not running: ui')
    assert text.splitlines()[start:start + 4] == ['not running: ui', '  transcript gone: recover-prompt',
                                                  '  1 to triage', '  1 other job']
    entry = next(item for item in board_data(crewed)['notRunning'] if item['id'] == SID_D)
    assert (entry['transcriptGone'], entry['work'], entry['ready'], entry['toTriage']) == (True, 1, 1, 1)
