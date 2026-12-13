"""Tests for merged conversations (j219 task 3, spec 2026-11-30 M7 R9, R23): a merged source's running tab lists as
merged, takes no name and writes nothing; its closed record never takes the name; restore and the board's reopen list
skip merged ids; it never can close; `reach` to a retired name answers no with the target, in a normal no's shape; a
project without merges reaches as before, byte for byte."""
import json
from pathlib import Path

import pytest

import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, alive, cli, directory, jobs_of, jsonl, listing, me, project,
                     put_file, read_coordinator, title, write_record, write_transcript)
from test_board import _can_close, board
from test_board_json import board_json, closed_session, own_job
from test_merge_resolve import AT, SID_F, guns_key, merged, ships, terrain
from test_plan_advance import plan, setting, status as plan_status
from test_reach import ADDRESS_B, idle_for, paced, verdict
from test_restore import Calls, put_list, restore, set_mode, URI

TAB = 'merged into guns: close this tab'
NEWLINE = chr(10)
GOLDEN_REACH = Path(__file__).parent / 'fixtures' / 'no_merge_reach.txt'
ADDRESS_A = 'acme-64'  # process 100, guns
ADDRESS_D = 'acme-67'  # process 103, SFX's tab
CLEARED = ('9c3e1a2b-7d4f-4e6a-8b5c-1f2e3d4c5b6a', '0e7f3c2d-5a6b-4c8d-9e1f-2a3b4c5d6e7f')  # SFX's tab, /clear twice


WAS = '(was SFX, sound)'  # the target's row names its former names (task 10, spec M7): never a session's row


def without_was(text):
    """The listing less WAS, after checking WAS sits once, on the target guns' row alone (T10 review m4)."""
    assert [line.split()[0] for line in text.splitlines() if WAS in line] == ['guns'], text
    assert text.count(WAS) == 1, text
    return text.replace(WAS, '')


def merge_into_guns(root, *ids):
    """A merge record: `ids` merged into guns (SID_A, which needs its record) under the new name effects."""
    with sessions._writing(project(root)) as conn:
        store.record_merge(conn, store.key_of(conn, SID_A), 'effects', 'plan01', 'backup/merge-plan01.db', {},
                           [{'ids': list(ids)}], ['SFX', 'sound'], AT)


# -- a merged source's running tab ---------------------------------------------------------------------------------

def test_running_merged_conversation_lists_as_merged_and_takes_no_name(tmp_path):
    merged(tmp_path, tab=True, leftover=True)  # SFX's tab open, titled SFX; its record left too, registered as sound
    found = directory(tmp_path)
    row = next(row for row in found.running if row.session_id == SID_D)
    assert (row.name, row.merged_into, row.note) == (None, SID_A, TAB)
    assert [row.session_id for row in found.running if row.merged_into is not None] == [SID_D]
    assert found.display[SID_D] == SID_D[:8]
    text = listing(tmp_path)
    assert [line.split()[:2] for line in text.splitlines() if TAB in line] == [['(no', 'name)']]
    text = without_was(text)
    assert 'SFX' not in text and 'sound' not in text.casefold()
    files = sessions.load_session_files(project(tmp_path))
    for name in ('SFX', 'sound'):
        assert sessions.resolve_session(found, name, files=files, follow_merged=True) == sessions.Who('guns', SID_A)


@pytest.mark.parametrize('argv', [('status', '--doing', 'Mixing'), ('register', '--note', 'Sound effects.'),
                                  ('go', '--task', 'Mix the shots')])
def test_merged_conversation_cannot_write(tmp_path, capsys, argv):
    merged(tmp_path, tab=True)
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    before = database.read_bytes()
    capsys.readouterr()
    assert cli(tmp_path, *argv, CLAUDE_CODE_SESSION_ID=SID_D, CLAUDE_PID='103') == 2
    assert capsys.readouterr().out == TAB + '\n'
    assert database.read_bytes() == before


def test_the_merged_tab_check_fails_closed(tmp_path, capsys, monkeypatch):  # review I2: a busy store refuses
    merged(tmp_path, tab=True)
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    before = database.read_bytes()

    def busy(conn):
        raise store.StoreBusy(database, 'database is locked')

    monkeypatch.setattr(store, 'merge_records', busy)
    capsys.readouterr()
    assert cli(tmp_path, 'status', '--doing', 'Mixing', CLAUDE_CODE_SESSION_ID=SID_D, CLAUDE_PID='103') == 2
    assert capsys.readouterr().out == sessions.BUSY + NEWLINE
    assert database.read_bytes() == before


def test_queue_and_grant_to_a_merged_tab_land_on_its_target(tmp_path):  # never on the merged conversation itself
    merged(tmp_path, tab=True)
    assert sessions.run_grant(tmp_path, terrain(tmp_path), NOW, SID_D[:8], 1, 'j1', state_of=alive) == 0
    assert list(read_coordinator(tmp_path)['grants']) == [SID_A]
    assert sessions.run_queue(tmp_path, ships(tmp_path), NOW, SID_D[:8], job='Mix the shots',
                              state_of=alive, work=True) == 0
    assert [job['owner'] for job in jobs_of(tmp_path) if job['title'] == 'Mix the shots'] == [guns_key(tmp_path)]


def test_retired_names_never_can_close(tmp_path):
    merged(tmp_path, tab=True)
    assert _can_close(tmp_path, SID_B) is True  # ships, idle as long: every condition met
    assert _can_close(tmp_path, SID_D, pid=103) is False
    closing = [line for line in board(tmp_path, sid=SID_C, pid=102).splitlines() if line.startswith('can close: ')]
    assert closing and not [line for line in closing if SID_D[:8] in line or 'SFX' in line]


def test_closed_namesake_wins_over_a_running_merged_tab(tmp_path):  # T2 review Minor 2, precedence R12
    merged(tmp_path, tab=True)  # SFX's tab running, titled SFX
    put_file(tmp_path, SID_F, 'Other effects.', name='SFX')  # closed, holding nothing
    assert sessions.resolve_session(directory(tmp_path), 'SFX', include_closed=True) == sessions.Who('SFX', SID_F)


def test_a_cleared_merged_tab_stays_merged(tmp_path, capsys):  # review I1: its leftover record never revives
    merged(tmp_path, leftover=True, by_tab=True)  # the leftover is the record the tab's process wrote
    database = project(tmp_path) / '.claude' / 'session-roles' / store.DB_NAME
    for sid in CLEARED:  # a /clear in the merged tab, then another: each new conversation continues the leftover
        write_record(tmp_path, 103, sid)
        found = directory(tmp_path)
        row = next(row for row in found.running if row.session_id == sid)
        assert (row.name, row.merged_into, row.note) == (None, SID_A, TAB)
        assert found.merged.ids[sid] == SID_A
        assert 'sound' not in without_was(listing(tmp_path)).casefold()
        files = sessions.load_session_files(project(tmp_path))
        assert sessions.resolve_session(found, 'sound', files=files, follow_merged=True) == sessions.Who('guns', SID_A)
        before = database.read_bytes()
        capsys.readouterr()
        assert cli(tmp_path, 'status', '--doing', 'Mixing', CLAUDE_CODE_SESSION_ID=sid, CLAUDE_PID='103') == 2
        assert capsys.readouterr().out == TAB + '\n'
        assert database.read_bytes() == before


# -- a merged source's closed record, restore, the reopen list -------------------------------------------------------

def test_closed_merged_file_never_takes_the_name(tmp_path):
    merged(tmp_path, leftover=True)  # SFX's record left by a partial apply, registered as sound; its tab closed
    write_transcript(tmp_path, SID_D, jsonl(title(SID_D, 'SFX')))  # recent: it would list as registered
    found = directory(tmp_path)
    assert SID_D not in [entry.session_id for entry in (*found.dormant, *found.old)]
    text = without_was(listing(tmp_path))
    assert 'SFX' not in text and 'sound' not in text.casefold()
    files = sessions.load_session_files(project(tmp_path))
    assert sessions.resolve_session(found, 'sound', files=files, follow_merged=True) == sessions.Who('guns', SID_A)


def test_restore_skips_merged_ids(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    monkeypatch.chdir(folder)
    set_mode(folder, 'autonomous')
    put_list(folder)  # terrain (the coordinator), guns, and ships (no name in the list)
    put_file(tmp_path, SID_A, 'Weapons.', name='guns')
    put_file(tmp_path, SID_B, 'Craft.', name='ships')
    merge_into_guns(tmp_path, SID_B)
    calls = Calls()
    assert restore(tmp_path, calls) == 0
    assert calls.seen == [['code', '--open-url', URI + SID_A], ('sleep', 3), ['code', '--open-url', URI + SID_C]]
    assert f'{SID_B[:8]}: merged into guns, skipped' in capsys.readouterr().out.splitlines()


def test_reopen_list_skips_merged_ids(tmp_path):
    for pid, sid, name in ((100, SID_A, 'guns'), (101, SID_B, 'ships')):
        write_record(tmp_path, pid, sid)
        write_transcript(tmp_path, sid, jsonl(title(sid, name)))
    put_file(tmp_path, SID_A, 'Weapons.')
    closed_session(tmp_path)  # UI (SID_D), closed, with ready work: the mod would reopen it
    own_job(tmp_path, SID_D, 'the panel')
    data = board_json(tmp_path)
    assert SID_D in [entry['id'] for entry in data['notRunning']]
    assert SID_D in [entry['id'] for entry in data['closedBars']]
    merge_into_guns(tmp_path, SID_D)
    data = board_json(tmp_path)
    assert SID_D not in [entry['id'] for entry in (*data['notRunning'], *data['closedBars'])]


def test_plan_not_running_skips_merged_ids(tmp_path):  # review M3: a merged id has no closed entry, so no Work
    setting(tmp_path, at_once=1)
    closed_session(tmp_path, status=plan_status('panel'))  # UI (SID_D), closed, j4 ready
    plan(tmp_path, 'add', 'UI', 1, 'j4')
    assert board_json(tmp_path, sid=SID_C, pid=102)['planNotRunning'] == [{'item': 'p1', 'id': SID_D}]
    merge_into_guns(tmp_path, SID_D)
    assert board_json(tmp_path, sid=SID_C, pid=102)['planNotRunning'] == []


# -- reach ---------------------------------------------------------------------------------------------------------

def test_reach_retired_name_shape(tmp_path, capsys):
    merged(tmp_path, tab=True)
    idle_for(tmp_path, SID_A, 'guns', 120)  # cold, as the normal no is
    normal = verdict(tmp_path, ADDRESS_A, capsys, sid=SID_B, pid=101)  # ships asks guns, a peer, by address
    assert (normal['allow'], normal['why']) == (False, 'cold')
    for to in ('sound', 'SFX', SID_D[:8], ADDRESS_D):  # recorded names, the merged id, the merged tab's address
        retired = verdict(tmp_path, to, capsys, sid=SID_B, pid=101)
        assert {key: type(value) for key, value in retired.items()} == {
            key: type(value) for key, value in normal.items()}
        assert retired == {**normal, 'why': 'merged into guns'}
    assert (retired['id'], retired['name'], retired['sendTo']) == (SID_A, 'guns', ADDRESS_A)
    capsys.readouterr()
    assert sessions.run_reach(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 'sound', state_of=alive) == 0
    assert capsys.readouterr().out == 'deny: merged into guns (guns, idle 120 min, 150k context, send to acme-64)\n'


def test_reach_to_your_own_retired_name_is_yourself(tmp_path, capsys):  # review M2: yourself before merged
    merged(tmp_path, tab=True)
    idle_for(tmp_path, SID_A, 'guns', 120)
    for to in ('sound', SID_D[:8], ADDRESS_D):  # the target to its own retired names and its merged tab
        said = verdict(tmp_path, to, capsys, sid=SID_A, pid=100)
        assert (said['allow'], said['why'], said['id'], said['name']) == (True, 'yourself', SID_A, 'guns')
    said = verdict(tmp_path, ADDRESS_D, capsys, sid=SID_D, pid=103)  # the merged tab to its own address
    assert (said['allow'], said['why'], said['id']) == (True, 'yourself', SID_D)
    said = verdict(tmp_path, 'sound', capsys, sid=SID_B, pid=101)  # anyone else: the merged rule
    assert (said['allow'], said['why']) == (False, 'merged into guns')


def test_reach_retired_name_of_a_closed_target_names_its_id(tmp_path, capsys):
    merged(tmp_path)

    def guns_closed(pid, start):
        return sessions.State.GONE if pid == 100 else sessions.State.RUNNING

    capsys.readouterr()
    assert sessions.run_reach(tmp_path, ships(tmp_path), NOW, 'sound', as_json=True, state_of=guns_closed) == 0
    said = json.loads(capsys.readouterr().out)
    assert (said['allow'], said['id'], said['name'], said['why'], said['sendTo']) == (
        False, SID_A, 'guns', 'merged into guns', None)
    assert isinstance(said['cold'], bool)


def reach_outputs(root, capsys):
    """Every reach answer, JSON and line, for a project with no merge: two askers, each kind of `to`."""
    paced(root)
    closed_session(root)  # UI (SID_D), closed
    said = []
    for sid, pid in ((SID_A, 100), (SID_B, 101)):
        for to in (ADDRESS_B, 'ships', SID_B[:8], ADDRESS_A, 'guns', 'terrain', 'UI', SID_D[:8], 'nobody-00'):
            for as_json in (True, False):
                capsys.readouterr()
                assert sessions.run_reach(root, me(root, sid=sid, pid=pid), NOW, to, as_json=as_json,
                                          state_of=alive) == 0
                said.append(capsys.readouterr().out)
    return ''.join(said)


def test_reach_without_merges_unchanged(tmp_path, capsys):  # golden: captured from the code at BASE d988aff
    assert reach_outputs(tmp_path, capsys) == GOLDEN_REACH.read_text(encoding='utf-8')
