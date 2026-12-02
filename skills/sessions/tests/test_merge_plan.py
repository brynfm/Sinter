"""Tests for merge's planner (j219 task 5, spec 2026-11-30 M1-M4, M7, M10, Rev 2.1 rulings): each refusal by its exact
text, the retired names, the merged note, counts per party by origin, the plan id; the planner reads only."""
import dataclasses

import pytest

import sessions
import sessions_land_state as land_state
import sessions_merge as merge
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, jsonl, me,
                     patch_all, project, put_file, title, wait_on, with_spaces, write_record, write_transcript)
from sessions import Space

SID_E = '9c1f4e2a-7b3d-4c5e-8f6a-1b2c3d4e5f60'  # SFX's conversation before a /clear
SID_F = '4d2b7e10-3a5c-4f8e-9b1d-6c7a8e9f0a12'  # an earlier merge's source
SID_G = '5e3a9c71-2b4d-4f6e-8a1c-7d9e0f1a2b34'  # lights: closed, not a party
AT = '2026-10-06T19:00:00Z'
NOTE = 'Effects: sound and visuals.'
ORIGINS = ('handover', 'queued', 'request', 'log', 'next', 'external')
OWN_JOBS = {'effects': ORIGINS, 'SFX': ('request', 'request', 'next'), 'VFX': ('log',)}


def ask(number):
    return {'id': number, 'run': '', 'why': f'Question {number}?', 'at': AT}


def status(stuck='', stuck_job=None, on=None):
    return {'doing': 'mixing', 'next': [], 'stuck': stuck, 'at': AT,
            **({'stuckJob': stuck_job} if stuck_job is not None else {}), **({'stuckOn': on} if on else {})}


def board(root, monkeypatch, coordinator=None, asks=None, titled=True, target=True, statuses=None, registered='sound',
          notes=('Sound effects.', 'Visual effects.'), sfx_waiting=None):
    """effects (SID_A, process 100, the caller: the target), terrain (SID_D, process 103, running, not a party), SFX
    (SID_B, closed, registered `registered`, before a /clear SID_E) and VFX (SID_C, closed, waits on SFX); terrain
    waits on SFX. Jobs: effects one of every origin, SFX two requests and a next line (and one closed), VFX a log.
    Asks: one each unless `asks` (name -> ids). `notes`: SFX's and VFX's. `coordinator`: the record's fields, terrain
    holding the role by default, written before any job (a queue write closes unlisted queued jobs)."""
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
    put_file(root, SID_B, notes[0], name=registered, formerIds=[SID_E], asks=[ask(n) for n in asks['SFX']],
             status=statuses.get('SFX'), waiting=sfx_waiting)
    put_file(root, SID_C, notes[1], name='VFX', waiting=wait_on(SID_B, 'SFX'),
             asks=[ask(n) for n in asks['VFX']], status=statuses.get('VFX'))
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


def merged_before(root, into, names, ids, new_name='effects'):
    """An earlier merge into `into` under `new_name`: its source (ids) recorded under `names` (titled the first,
    registered the last), its row gone."""
    with sessions._writing(project(root)) as conn:
        store.record_merge(conn, store.key_of(conn, into), new_name, 'plan01', 'backup/x.db', {},
                           [{'ids': ids, 'name': names[0], 'registered': names[-1]}], names, AT)


def rules(root, text):
    """The board's CLAUDE.md holding exactly `text` (LF ends)."""
    path = project(root) / 'CLAUDE.md'
    path.write_bytes(text.encode('utf-8'))
    return path


def after(found, path):
    return {change.path: change.after for change in found.files.changes}.get(path)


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


def test_parked_under_former_id(tmp_path, monkeypatch):
    park = {'by': 'coordinator', 'since': AT, 'reason': 'waits for art'}
    board(tmp_path, monkeypatch, coordinator={'parks': {SID_E: park}})
    assert plan(tmp_path).refusals == ['SFX is parked']


def test_coordinator_under_former_id(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, coordinator={'holder': (SID_E, None, None)})
    assert plan(tmp_path).refusals == [
        'SFX holds the coordinator role: run the merge from another window, or move the role first '
        '(register --coordinator)']


@pytest.mark.parametrize('held, refusal', [
    ({'grants': {SID_F: {'count': 1, 'name': 'old', 'tasks': 'j1', 'granted': AT}}},
     'SFX holds a grant: let it finish or ask the coordinator to drop it'),
    ({'parks': {SID_F: {'by': 'coordinator', 'since': AT, 'reason': 'waits'}}}, 'SFX is parked'),
    ({'holder': (SID_F, None, None)},
     'SFX holds the coordinator role: run the merge from another window, or move the role first '
     '(register --coordinator)')])
def test_held_under_an_id_merged_into_a_party_earlier(tmp_path, monkeypatch, held, refusal):
    """SID_F was merged into SFX before: a grant, park or role under it is SFX's (the records' ids)."""
    board(tmp_path, monkeypatch, coordinator=held)
    merged_before(tmp_path, SID_B, ['old'], [SID_F])
    assert plan(tmp_path).refusals == [refusal]


def test_agents(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    with sessions._writing(folder) as conn:
        store.write_agents(conn, SID_A, 2, '2026-10-06T19:30:00Z')
    assert plan(tmp_path).refusals == ['effects has agents running']


def test_closed_source_with_an_agents_row_has_none_running(tmp_path, monkeypatch):
    """The board's rule: no running record, no agents (a closed session's row is left over)."""
    folder = board(tmp_path, monkeypatch)
    with sessions._writing(folder) as conn:
        store.write_agents(conn, SID_B, 2, '2026-10-06T19:30:00Z')
    assert plan(tmp_path).refusals == []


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


def test_second_source_stuck_hold_refused_when_the_target_has_none(tmp_path, monkeypatch):
    """One stuck hold is carried at most: the first source's; the second refuses."""
    board(tmp_path, monkeypatch, statuses={'SFX': status('waits on a mix', 7), 'VFX': status('waits on art', 8)})
    assert plan(tmp_path).refusals == [
        'VFX holds j8 as stuck: clear it, or merge into a session without a stuck line']


@pytest.mark.parametrize('on, name', [(SID_A, 'effects'), (SID_C, 'VFX')], ids=['on the target', 'on a source'])
def test_stuck_hold_on_a_party_dissolved_and_uses_no_carry_slot(tmp_path, monkeypatch, on, name):
    """SFX holds j7 stuck on a party: dissolved, never carried, so VFX's real hold is carried (T8 review I2)."""
    board(tmp_path, monkeypatch, statuses={'SFX': status('waits on the mix', 7, on=on), 'VFX': status('waits on art', 8)})
    found = plan(tmp_path)
    assert found.refusals == []
    assert 'VFX: its stuck hold on j8 carried' in found.reference_lines
    assert not any(line.startswith('SFX: its stuck hold') for line in found.reference_lines)
    assert f'wait on {name} dissolved: its work is yours' in found.reference_lines


def test_a_line_dissolved_on_the_target_names_it_new_as_the_fold(tmp_path, monkeypatch):
    """T8-m12: a party's wait or stuck line on the target is dissolved under NEW, the name the fold's line uses."""
    board(tmp_path, monkeypatch, statuses={'SFX': status('waits on the mix', 7, on=SID_A), 'VFX': status('waits on art', 8)})
    lines = plan(tmp_path, new_name='sound design').reference_lines
    assert 'wait on sound design dissolved: its work is yours' in lines
    assert 'wait on effects dissolved: its work is yours' not in lines


def test_the_carried_wait_is_marked_on_its_source(tmp_path, monkeypatch):
    """The planner's wait decision is the one apply folds by (T8 review I1): SFX's wait on terrain, a non-party, is
    carried; VFX's on SFX is dissolved."""
    board(tmp_path, monkeypatch, sfx_waiting=wait_on(SID_D, 'terrain'))
    found = plan(tmp_path)
    assert "SFX's wait on terrain: carried" in found.reference_lines
    assert [(source.who.name, source.carry_wait) for source in found.sources] == [('SFX', True), ('VFX', False)]


def test_a_clashing_ask_is_shown_renumbered(tmp_path, monkeypatch):
    """SFX holds an ask 2 as the target does (ids from before d111): the dry run says the fold renumbers it past the
    project's last id, as the fold does (T8 review m5)."""
    board(tmp_path, monkeypatch, asks={'effects': [2], 'SFX': [2, 3], 'VFX': [4]})
    lines = plan(tmp_path).reference_lines
    assert 'SFX: asks 1 carried (1 open), ids kept: 3' in lines
    assert 'SFX: ask 2 renumbered 5 (the target holds an ask 2)' in lines
    assert 'VFX: asks 1 carried (1 open), ids kept: 4' in lines


def test_asks_line_counts_the_open_ones(tmp_path, monkeypatch):
    """j238 fix 4: ids are no count; an answered ask is carried, not open."""
    folder = board(tmp_path, monkeypatch, asks={'effects': [1], 'SFX': [268, 269], 'VFX': [4]})
    with sessions._writing(folder) as conn:
        store.put_answer(conn, SID_B, 268, 'Yes.', AT, 'coordinator')
    assert 'SFX: asks 2 carried (1 open), ids kept: 268, 269' in plan(tmp_path).reference_lines


def test_an_untitled_source_records_no_id_start_name(tmp_path, monkeypatch):
    """An untitled, unregistered source goes by its id's start: never a retired name (T8 review m9)."""
    board(tmp_path, monkeypatch, registered=None)
    write_transcript(tmp_path, SID_B, b'')
    found = plan(tmp_path, sources=(SID_B[:8], 'VFX'))
    assert found.refusals == []
    assert found.sources[0].record['name'] == SID_B[:8]  # shown so in the dry run; the fold stores ''
    assert found.names == ['VFX']


def test_an_untitled_source_leaves_no_id_start_in_the_files_or_the_note(tmp_path, monkeypatch):
    """Final review I1: an untitled source's id start reaches neither the receiving space's former line, nor a rule
    file's routing line, nor the target's note."""
    board(tmp_path, monkeypatch, registered=None)
    write_transcript(tmp_path, SID_B, b'')
    agreement = with_spaces(tmp_path, Space('Game', 'the play.', ('effects', 'VFX')))
    path = rules(tmp_path, f'Old mixes went to the {SID_B[:8]} session.\n')
    found = plan(tmp_path, sources=(SID_B[:8], 'VFX'))
    assert found.refusals == []
    text = after(found, agreement)
    assert 'former: VFX' in text and SID_B[:8] not in text
    assert after(found, path) is None
    assert found.note == f'{NOTE} (was VFX)'


def test_an_untitled_target_leaves_no_id_start_in_the_files(tmp_path, monkeypatch):
    """Final review I1: an untitled target goes by its id's start: never a former name nor a routing party."""
    board(tmp_path, monkeypatch, titled=False)
    agreement = with_spaces(tmp_path, Space('Game', 'the play.', ('SFX',)))
    path = rules(tmp_path, f'Reviews go to the {SID_A[:8]} session.\n')
    found = plan(tmp_path, new_name='fx')
    assert found.refusals == []
    text = after(found, agreement)
    assert 'former: SFX; sound; VFX' in text and SID_A[:8] not in text
    assert after(found, path) is None
    assert found.target_name == SID_A[:8]  # the dry run still shows it so


def batch_in(common):
    land_state.write_record(common, land_state.BatchRecord('plan.md', 1, 'ref', 'b', 'h', 's', []))


def test_in_batch(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    inner = folder / 'engine'
    (inner / '.git').mkdir(parents=True)
    batch_in(inner / '.git')
    assert plan(tmp_path).refusals == [f'{inner.as_posix()} has an open plan batch: land or close it first']


def test_in_batch_at_the_board_root(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    (folder / '.git').mkdir()
    batch_in(folder / '.git')
    assert plan(tmp_path).refusals == [merge.IN_BATCH.format(repository=folder.as_posix())]


def linked_worktree(folder, common):
    """`folder` a linked worktree of the repository whose git folder is `common`: a `.git` file naming its admin
    folder, whose commondir leads back."""
    admin = common / 'worktrees' / folder.name
    admin.mkdir(parents=True)
    (admin / 'commondir').write_text('../..\n', encoding='utf-8')
    folder.mkdir(parents=True, exist_ok=True)
    (folder / '.git').write_text(f'gitdir: {admin.as_posix()}\n', encoding='utf-8')


def test_in_batch_through_a_git_file(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    common = tmp_path / 'elsewhere' / '.git'
    linked_worktree(folder / 'engine', common)
    batch_in(common)
    assert plan(tmp_path).refusals == [merge.IN_BATCH.format(repository=(folder / 'engine').as_posix())]


def test_in_batch_when_the_record_cannot_be_read(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    record = folder / 'engine' / '.git' / land_state.STATE_FOLDER / land_state.RECORD_NAME
    record.parent.mkdir(parents=True)
    record.write_bytes(b'not json')
    assert plan(tmp_path).refusals == [merge.IN_BATCH.format(repository=(folder / 'engine').as_posix())]


@pytest.mark.parametrize('marker', [b'\xff\xfe not text', b'not a pointer\n', b'gitdir: ../nowhere\n'])
def test_in_batch_when_git_cannot_be_read(tmp_path, monkeypatch, marker):
    """Fails closed: a `.git` the planner cannot follow to a git folder counts as an open batch there."""
    folder = board(tmp_path, monkeypatch)
    (folder / 'engine').mkdir()
    (folder / 'engine' / '.git').write_bytes(marker)
    assert plan(tmp_path).refusals == [merge.IN_BATCH.format(repository=(folder / 'engine').as_posix())]


def test_in_batch_once_per_repository(tmp_path, monkeypatch):
    """An inner linked worktree shares the board root's git folder: one repository, one refusal."""
    folder = board(tmp_path, monkeypatch)
    (folder / '.git').mkdir()
    linked_worktree(folder / 'engine', folder / '.git')
    batch_in(folder / '.git')
    assert plan(tmp_path).refusals == [merge.IN_BATCH.format(repository=folder.as_posix())]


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


def test_no_note_needed_when_no_source_has_one(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch, notes=('', ''))
    found = plan(tmp_path, note=None)
    assert found.refusals == [] and found.note == 'Effects lead. (was SFX, VFX)'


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


def test_mixed_weighed_beside_a_refused_source(tmp_path, monkeypatch):
    """One round tells both: terrain still runs, and old was merged already."""
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    assert plan(tmp_path, sources=['old', 'terrain']).refusals == [
        'close terrain first', 'old is already merged: run the merge again without it']


def test_mixed_names_each_merged_source_once(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    found = plan(tmp_path, sources=['old', 'OLD', 'SFX'])
    assert found.already_merged == ['old']
    assert found.refusals == ['old is already merged: run the merge again without it']


def test_no_source_is_a_programming_error(tmp_path, monkeypatch):
    """The parser requires --from (task 6): an empty list never reaches the user as a plan."""
    board(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        plan(tmp_path, sources=[])


def test_merged_note_without_names_is_the_base():
    assert merge.merged_note(' Effects lead. ', []) == 'Effects lead.'


def test_space_emptied(tmp_path, monkeypatch):
    """The file planner's refusals stand in the plan; the agreement as with_spaces writes it (CRLF on Windows)."""
    board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects',)), Space('Audio', 'sound.', ('SFX',), ('Audio',)))
    assert plan(tmp_path).refusals == [
        'space Audio would keep folders Audio and no session: --space NAME or merge the spaces first']
    assert plan(tmp_path, space='Game').refusals == []


# -- already merged -----------------------------------------------------------------------------------------------

def test_already_merged_detected(tmp_path, monkeypatch):
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['old'], [SID_F])
    found = plan(tmp_path, sources=['old'])
    assert found.already_merged == ['old']
    assert found.refusals == [] and found.sources == []


def test_rerun_names_leave_out_new(tmp_path, monkeypatch):
    """Re-run path: NEW comes from the record; a recorded name equal to it is not a retired name."""
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['SFX2', 'sound2'], [SID_F], new_name='sound2')
    found = plan(tmp_path, sources=['SFX2'])
    assert found.refusals == [] and found.new_name == 'sound2'
    assert found.names == ['SFX2']


def test_rerun_refuses_a_name_other_than_the_records(tmp_path, monkeypatch):
    """Final review Minor 4: the re-run writes files only, under the record's new name; `--name` naming another is
    refused, the record's name in another case is taken as the record holds it."""
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['SFX2'], [SID_F], new_name='sound2')
    assert plan(tmp_path, sources=['SFX2'], new_name='audio').refusals == [
        'already merged under sound2: run it again without --name']
    found = plan(tmp_path, sources=['SFX2'], new_name='Sound2')
    assert found.refusals == [] and found.new_name == 'sound2'


def test_plan_id_holds_paths_relative_to_the_board(tmp_path, monkeypatch):
    """Final review Minor 6: the same plan read under another spelling of the board's root (a drive letter's case)
    keeps its id."""
    board(tmp_path, monkeypatch)
    rules(tmp_path, 'Mixing goes to the SFX session.\n')
    found = plan(tmp_path)
    root, other = found.caller.root, tmp_path / 'elsewhere'
    moved = dataclasses.replace(
        found, caller=dataclasses.replace(found.caller, root=other),
        files=dataclasses.replace(found.files, changes=[
            dataclasses.replace(change, path=other / change.path.relative_to(root), repository=other)
            for change in found.files.changes]))
    assert found.files.changes and merge.plan_id_of(moved) == merge.plan_id_of(found)


def test_rerun_names_leave_out_a_live_sessions_name(tmp_path, monkeypatch):
    """Re-run path, I1's case: the recorded `terrain` is the running terrain's (spec R12); its lines stay."""
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['SFX2', 'terrain'], [SID_F])
    path = rules(tmp_path, 'Heightmaps go to the terrain session.\nMixing goes to the SFX2 session.\n')
    found = plan(tmp_path, sources=['SFX2'])
    assert found.refusals == [] and found.names == ['SFX2']
    assert after(found, path) == 'Heightmaps go to the terrain session.\nMixing goes to the effects session.\n'


def test_rerun_by_an_id_start_records_no_name(tmp_path, monkeypatch):
    """`--from` the start of a merged id: the record's names and ids, never the id as a name."""
    board(tmp_path, monkeypatch)
    merged_before(tmp_path, SID_A, ['SFX2'], [SID_F])
    path = rules(tmp_path, 'Mixing goes to the SFX2 session.\n')
    found = plan(tmp_path, sources=[SID_F[:8]])
    assert found.already_merged == [SID_F[:8]] and found.refusals == []
    assert found.names == ['SFX2']
    assert after(found, path) == 'Mixing goes to the effects session.\n'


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


def test_new_equal_to_a_source_name_still_takes_the_targets_space(tmp_path, monkeypatch):
    """The file planner keeps NEW among SFX's names: SFX's space comes first, yet the merged session takes the
    target's place (spec M5: --space, else the target's space)."""
    board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Audio', 'sound.', ('SFX',)), Space('Game', 'the play.', ('effects', 'VFX')))
    found = plan(tmp_path, new_name='SFX')
    assert found.refusals == [] and found.names == ['sound', 'VFX']
    change, = found.files.changes
    spaces = sessions.parse_spaces(sessions._spaces_part(change.after.replace('\r\n', '\n'))).spaces
    assert [(space.name, space.sessions) for space in spaces] == [('Audio', ()), ('Game', ('SFX',))]


def test_a_name_a_live_session_carries_stays_its_own(tmp_path, monkeypatch):
    """SFX registered as `terrain` while the running terrain carries it (spec R12): not a retired name, and the
    routing lines naming terrain stay terrain's (review I1)."""
    board(tmp_path, monkeypatch, registered='terrain')
    path = rules(tmp_path, 'Heightmaps go to the terrain session.\nMixing goes to the SFX session.\n')
    found = plan(tmp_path)
    assert found.refusals == [] and found.names == ['SFX', 'VFX']
    assert after(found, path) == 'Heightmaps go to the terrain session.\nMixing goes to the effects session.\n'
    assert found.files.mentions == []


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


def test_reference_lines_name_a_waiter_missing_from_the_display_by_its_registered_name(tmp_path, monkeypatch):
    """lights was merged into terrain but its row and wait were left over: the directory shows it nowhere, so the
    line takes its registered name, never an id's start (review m5)."""
    board(tmp_path, monkeypatch)
    put_file(tmp_path, SID_G, 'Lights.', name='lights', waiting=wait_on(SID_B, 'SFX'))
    merged_before(tmp_path, SID_D, ['lamp'], [SID_G])
    assert "lights's wait on SFX -> effects" in plan(tmp_path).reference_lines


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


def test_space_flag_changes_the_id_with_the_files_alike(tmp_path, monkeypatch):
    """`--space` naming the target's own space leaves the files as without it: the id still differs."""
    board(tmp_path, monkeypatch)
    with_spaces(tmp_path, Space('Game', 'the play.', ('effects', 'SFX', 'VFX')), Space('Tools', 'tools.', ('terrain',)))
    plain, chosen = plan(tmp_path), plan(tmp_path, space='Game')
    assert chosen.refusals == [] and chosen.space == 'Game'
    assert [(c.path, c.after) for c in chosen.files.changes] == [(c.path, c.after) for c in plain.files.changes]
    assert chosen.plan_id != plain.plan_id


def snapshot(root):
    return {path: path.read_bytes() for path in root.rglob('*') if path.is_file()}


def test_plan_reads_only(tmp_path, monkeypatch):
    folder = board(tmp_path, monkeypatch)
    (folder / 'CLAUDE.md').write_text('Mixing goes to the SFX session.\n', encoding='utf-8')
    before = snapshot(tmp_path)
    assert plan(tmp_path).files.changes
    assert snapshot(tmp_path) == before  # no file written, none created (the database's included)
