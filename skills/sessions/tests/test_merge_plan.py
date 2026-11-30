"""Tests for merge's planner (j219 task 5, spec 2026-11-30 M1-M4, M7, M10, Rev 2.1 rulings): each refusal by its exact
text, the retired names, the merged note, counts per party by origin, the plan id; the planner reads only."""
import sessions
import sessions_land_state as land_state
import sessions_merge as merge
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, jsonl, me,
                     patch_all, project, put_file, title, wait_on, with_spaces, write_record, write_transcript)
from sessions import Space

SID_E = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # SFX's conversation before a /clear
SID_F = '4d2b7e10-3a5c-4f8e-9b1d-6c7a8e9f0a12'  # an earlier merge's source
AT = '2026-10-06T19:00:00Z'
NOTE = 'Effects: sound and visuals.'
ORIGINS = ('handover', 'queued', 'request', 'log', 'next', 'external')
OWN_JOBS = {'effects': ORIGINS, 'SFX': ('request', 'request', 'next'), 'VFX': ('log',)}


def ask(number):
    return {'id': number, 'run': '', 'why': f'Question {number}?', 'at': AT}


def status(stuck='', stuck_job=None):
    return {'doing': 'mixing', 'next': [], 'stuck': stuck, 'at': AT,
            **({'stuckJob': stuck_job} if stuck_job is not None else {})}


def board(root, monkeypatch, coordinator=None, asks=None, titled=True, target=True, statuses=None):
    """effects (SID_A, process 100, the caller: the target), terrain (SID_D, process 103, running, not a party), SFX
    (SID_B, closed, registered `sound`, before a /clear SID_E) and VFX (SID_C, closed, waits on SFX); terrain waits on
    SFX. Jobs: effects one of every origin, SFX two requests and a next line (and one closed), VFX a log. Asks: one
    each unless `asks` (name -> ids). `coordinator`: the record's fields, terrain holding the role by default, written
    before any job (a queue write closes unlisted queued jobs)."""
    patch_all(monkeypatch, 'process_state', alive)
    asks = asks or {'effects': [1], 'SFX': [2], 'VFX': [3]}
    statuses = statuses or {}
    folder = project(root)
    write_record(root, 100, SID_A)
    write_record(root, 103, SID_D)
    write_transcript(root, SID_A, jsonl(title(SID_A, 'effects')) if titled else b'')
    for sid, name in ((SID_D, 'terrain'), (SID_B, 'SFX'), (SID_C, 'VFX')):
        write_transcript(root, sid, jsonl(title(sid, name)))
    if coordinator is not None:
        coordinated(root)
        coordinator_file(root, *coordinator.pop('holder', (SID_D, 103, START + 103)), **coordinator)
    if target:
        put_file(root, SID_A, 'Effects lead.', asks=[ask(n) for n in asks['effects']], status=statuses.get('effects'))
    put_file(root, SID_B, 'Sound effects.', name='sound', formerIds=[SID_E], asks=[ask(n) for n in asks['SFX']],
             status=statuses.get('SFX'))
    put_file(root, SID_C, 'Visual effects.', name='VFX', waiting=wait_on(SID_B, 'SFX'),
             asks=[ask(n) for n in asks['VFX']])
    put_file(root, SID_D, 'Terrain.', name='terrain', waiting=wait_on(SID_B, 'SFX'))
    with sessions._writing(folder) as conn:
        for sid, name in ((SID_A, 'effects'), (SID_B, 'SFX'), (SID_C, 'VFX')):
            row = store.key_of(conn, sid)
            if row is None:
                continue
            for origin in OWN_JOBS[name]:
                store.new_job(conn, row, f'{name} {origin}', 'build', AT, 'command', False, origin=origin)
        closed = store.new_job(conn, store.key_of(conn, SID_B), 'SFX done', 'build', AT, 'command', False)
        store.close_job(conn, closed, 'done', AT, 'command')
    return folder


def plan(root, sources=('SFX', 'VFX'), new_name=None, note=NOTE, space=None):
    env = me(root, SID_A, 100)
    caller = sessions.find_caller(root, env)
    return merge.plan_merge(caller, env, NOW, list(sources), new_name, note, space)


def row_of(root, sid):
    with sessions._reading(project(root)) as conn:
        return store.key_of(conn, sid)


def merged_before(root, into, names, ids):
    """An earlier merge into `into`: its source (ids) recorded under `names`, its row gone."""
    with sessions._writing(project(root)) as conn:
        store.record_merge(conn, store.key_of(conn, into), 'effects', 'plan01', 'backup/x.db', {},
                           [{'ids': ids, 'name': names[0], 'registered': names[-1]}], names, AT)


# -- refusals, one per constant, exact text ---------------------------------------------------------------------------

def test_a_clean_plan_has_no_refusal(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    found = plan(tmp_path)
    assert found.refusals == []
    assert [source.who.name for source in found.sources] == ['SFX', 'VFX']
    assert found.target_name == 'effects' and found.new_name == 'effects'
    assert found.target_id == row_of(tmp_path, SID_A)
    assert [source.session_id for source in found.sources] == [row_of(tmp_path, SID_B), row_of(tmp_path, SID_C)]


def test_close_first(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    write_record(tmp_path, 101, SID_B)
    assert 'close SFX first' in plan(tmp_path).refusals


def test_holds_grant(tmp_path, monkeypatch):
    grant = {'count': 1, 'name': 'VFX', 'tasks': 'j1', 'granted': AT}
    board(tmp_path, monkeypatch, coordinator={'grants': {SID_C: grant}})
    assert plan(tmp_path).refusals == ['VFX holds a grant: let it finish or ask the coordinator to drop it']


def test_grant_under_former_id_refused(tmp_path, monkeypatch):
    grant = {'count': 1, 'name': 'sound', 'tasks': 'j1', 'granted': AT}
    board(tmp_path, monkeypatch, coordinator={'grants': {SID_E: grant}})
    assert plan(tmp_path).refusals == ['SFX holds a grant: let it finish or ask the coordinator to drop it']


def test_parked(tmp_path, monkeypatch):
    park = {'by': 'coordinator', 'since': AT, 'reason': 'waits for art'}
    board(tmp_path, monkeypatch, coordinator={'parks': {SID_C: park}})
    assert plan(tmp_path).refusals == ['VFX is parked']


def test_agents(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    with sessions._writing(folder) as conn:
        store.write_agents(conn, SID_A, 2, '2026-10-06T19:30:00Z')
    assert plan(tmp_path).refusals == ['effects has agents running']


def test_coordinator(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, coordinator={'holder': (SID_B, None, None)})
    assert plan(tmp_path).refusals == [
        'SFX holds the coordinator role: run the merge from another window, or move the role first '
        '(register --coordinator)']


def test_asks_over_cap_names_ids(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, asks={'effects': [1, 2], 'SFX': [3, 4, 5], 'VFX': [6, 7]})
    assert plan(tmp_path).refusals == ['answer or drop 2 asks first: effects 1, 2; SFX 3, 4, 5; VFX 6, 7']


def test_asks_at_cap_pass(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, asks={'effects': [1, 2], 'SFX': [3, 4], 'VFX': [5]})
    assert plan(tmp_path).refusals == []


def test_stuck_held(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, statuses={'effects': status('waits on art'), 'SFX': status('waits on a mix', 7)})
    assert plan(tmp_path).refusals == [
        'SFX holds j7 as stuck: clear it, or merge into a session without a stuck line']


def test_stuck_hold_carried_when_target_has_no_stuck_line(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, statuses={'SFX': status('waits on a mix', 7)})
    found = plan(tmp_path)
    assert found.refusals == []
    assert found.sources[0].record['stuck_job'] == 7


def test_in_batch(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    inner = folder / 'engine'
    (inner / '.git').mkdir(parents=True)
    land_state.write_record(inner / '.git', land_state.BatchRecord('plan.md', 1, 'ref', 'b', 'h', 's', []))
    assert plan(tmp_path).refusals == [f'{inner.as_posix()} has an open plan batch: land or close it first']


def test_name_taken(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    assert plan(tmp_path, new_name='terrain').refusals == ['terrain is the name of another session']


def test_name_needed(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, titled=False)
    assert plan(tmp_path).refusals == ['the target has no title: --name NEW']


def test_fresh_unregistered_target_refused(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, target=False)
    found = plan(tmp_path)
    assert found.refusals == ['this session has no record yet: register first (register --note ...)']
    assert found.sources == []


def test_note_needed(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    assert plan(tmp_path, note=None).refusals == ['a source has a note: --note TEXT covering every part']


def test_source_is_target(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    assert plan(tmp_path, sources=['effects', 'SFX']).refusals == ['effects is this session']


def test_merged_elsewhere(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_D, ['old'], [SID_F])
    assert plan(tmp_path, sources=['old']).refusals == ['old was merged into terrain']


def test_mixed_sources_refused(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    found = plan(tmp_path, sources=['old', 'SFX'])
    assert found.refusals == ['old is already merged: run the merge again without it']


def test_space_emptied(tmp_path, monkeypatch):
    """The file planner's refusals (T4 computes SPACE_EMPTIED; tests/test_merge_files.py) stand in the plan."""
    board(tmp_path, monkeypatch)
    emptied = 'space Audio would keep folders Audio and no session: --space NAME or merge the spaces first'
    seen = []

    def planned(project, config, target_name, sources, new_name, space):
        seen.append((target_name, [source.names for source in sources], new_name, space))
        return merge.FilePlan([], [], [], [emptied] if space is None else [])

    monkeypatch.setattr(merge, 'plan_files', planned)
    assert plan(tmp_path).refusals == [emptied]
    assert plan(tmp_path, space='Game').refusals == []
    assert seen[0] == ('effects', [('SFX', 'sound'), ('VFX',)], 'effects', None)


# -- already merged -----------------------------------------------------------------------------------------------

def test_already_merged_detected(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    found = plan(tmp_path, sources=['old'])
    assert found.already_merged == ['old']
    assert found.refusals == [] and found.sources == []


# -- names, note, counts --------------------------------------------------------------------------------------------

def test_names_title_and_registered(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    found = plan(tmp_path)
    assert found.names == ['SFX', 'sound', 'VFX']
    sfx = found.sources[0].record
    assert (sfx['ids'], sfx['name'], sfx['registered']) == ([SID_B, SID_E], 'SFX', 'sound')
    assert sfx['note'] == 'Sound effects.' and sfx['old_id'] == row_of(tmp_path, SID_B)
    assert set(sfx) == {'ids', 'old_id', 'name', 'registered', 'note', 'wait', 'doing', 'stuck', 'stuck_job',
                        'extra', 'ask_map', 'handoff'}
    assert found.sources[1].record['wait']['onId'] == SID_B


def test_name_equal_to_source_not_recorded(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    found = plan(tmp_path, new_name='SFX')
    assert found.refusals == []
    assert found.new_name == 'SFX' and found.names == ['sound', 'VFX']


def test_note_suffix_and_length(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    assert plan(tmp_path).note == NOTE + ' (was SFX, VFX)'
    assert plan(tmp_path, note=NOTE + ' (was SFX, VFX)').note == NOTE + ' (was SFX, VFX)'
    long = 'x' * 286  # + ' (was SFX, VFX)', 15: 301
    found = plan(tmp_path, note=long)
    assert found.refusals == ['merged note is 301 characters with its suffix, over 300']
    assert plan(tmp_path, note='x' * 285).refusals == []


def test_counts_per_party_by_origin(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    found = plan(tmp_path)
    assert found.counts == {
        str(row_of(tmp_path, SID_A)): {**{origin: 1 for origin in ORIGINS}, 'asks': 1},
        str(row_of(tmp_path, SID_B)): {'request': 2, 'next': 1, 'asks': 1},
        str(row_of(tmp_path, SID_C)): {'log': 1, 'asks': 1}}


def test_reference_lines_name_waits_and_jobs(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    lines = plan(tmp_path).reference_lines
    assert 'wait on SFX dissolved: its work is yours' in lines
    assert "terrain's wait on SFX -> effects" in lines
    assert any(line.startswith('SFX -> effects: open jobs j') for line in lines)


# -- the plan id --------------------------------------------------------------------------------------------------

def test_plan_id_stable_and_changes_with_each_input(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects', 'SFX', 'VFX')), Space('Tools', 'tools.', ('terrain',)))
    first = plan(tmp_path)
    assert first.refusals == [] and len(first.plan_id) == 12
    assert first.plan_id == plan(tmp_path).plan_id == merge.plan_id_of(first)
    seen = {first.plan_id}
    for changed in (plan(tmp_path, new_name='fx'), plan(tmp_path, space='Tools'), plan(tmp_path, note='Other.')):
        assert changed.plan_id not in seen
        seen.add(changed.plan_id)
    (folder / 'CLAUDE.md').write_text('Mixing goes to the SFX session.\n', encoding='utf-8')
    with_file = plan(tmp_path)
    assert with_file.files.changes and with_file.plan_id not in seen
    seen.add(with_file.plan_id)
    with sessions._writing(folder) as conn:
        store.new_job(conn, store.key_of(conn, SID_C), 'VFX more', 'build', AT, 'command', False)
    assert plan(tmp_path).plan_id not in seen


def test_plan_reads_only(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    database = folder / '.claude' / 'session-roles' / store.DB_NAME
    before = database.read_bytes()
    plan(tmp_path)
    assert database.read_bytes() == before
