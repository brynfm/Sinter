"""j209: a session whose work ended while the user was not watching it reads `finished, not seen` on the board. The
seen stamps live in the board folder's seen.json (the claude-board extension writes the tab in front; `sessions.py
seen` is the no-mod path); the rule is Python's, finished_unseen."""
import json
from datetime import timedelta

import pytest

import sessions
import sessions_seen
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, directory, jsonl, me,
                     message, project, put_file, write_record, write_transcript)
from sessions_base import ACTIVE_MINUTES, FILES_DIR, FRESH_START_SECONDS, Refusal, SEEN_FILE
from test_board import board
from test_board_json import board_json, session

NOW_MS = 1791316800000  # NOW, in milliseconds
STARTED = NOW - timedelta(hours=2)
IDLE_AT = NOW - timedelta(minutes=25)


def ms(moment):
    return round(moment.timestamp() * 1000)


def iso(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def seen_path(root):
    return project(root) / FILES_DIR / 'dashboard' / SEEN_FILE


def seen_file(root, entries):
    path = seen_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({sid: iso(at) for sid, at in entries.items()}), encoding='utf-8')


def read_seen_file(root):
    return json.loads(seen_path(root).read_text(encoding='utf-8'))


def scene(root, **record):
    """guns (100), ships (101), terrain (102); guns started STARTED, idle since IDLE_AT."""
    crew(root)
    fields = {'statusUpdatedAt': ms(IDLE_AT), 'startedAt': ms(STARTED), **record}
    write_record(root, 100, SID_A, **fields)


def guns_unseen(root):
    listing = directory(root)
    row = next(item for item in listing.running if item.session_id == SID_A)
    seen = sessions_seen.read_seen(project(root))
    return sessions.finished_unseen(row, sessions.load_session_files(project(root)).get(SID_A), seen, NOW)


# -- the rule ------------------------------------------------------------------------------------------------------

def test_idle_after_it_was_seen_is_unseen(tmp_path):
    scene(tmp_path)
    seen_file(tmp_path, {SID_A: IDLE_AT - timedelta(minutes=5)})
    assert guns_unseen(tmp_path) is True


def test_seen_after_it_went_idle_is_not_unseen(tmp_path):
    scene(tmp_path)
    seen_file(tmp_path, {SID_A: IDLE_AT + timedelta(minutes=5)})
    assert guns_unseen(tmp_path) is False


def test_no_entry_counts_from_its_start(tmp_path):
    scene(tmp_path)  # never looked at since it started, idle since
    assert guns_unseen(tmp_path) is True
    scene(tmp_path, startedAt=ms(IDLE_AT + timedelta(minutes=1)))  # started after its last state change
    assert guns_unseen(tmp_path) is False


@pytest.mark.parametrize('status', ['busy', 'waiting'])
def test_busy_or_waiting_is_not_unseen(tmp_path, status):
    scene(tmp_path, status=status, waitingFor='permission' if status == 'waiting' else None)
    assert guns_unseen(tmp_path) is False


def test_an_ask_on_the_user_is_not_unseen(tmp_path):
    scene(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', asks=[{'id': 1, 'run': '', 'why': 'Which sight?', 'at': iso(IDLE_AT)}],
             askLast=1)
    assert guns_unseen(tmp_path) is False


def test_no_status_change_is_not_unseen(tmp_path):
    crew(tmp_path)
    write_record(tmp_path, 100, SID_A, statusUpdatedAt=None, startedAt=ms(STARTED))
    assert guns_unseen(tmp_path) is False


def test_an_unverified_row_is_not_unseen(tmp_path):
    scene(tmp_path)
    listing = sessions.build_directory(tmp_path, {}, NOW, state_of=lambda p, start: sessions.State.UNVERIFIED)
    row = next(item for item in listing.running if item.session_id == SID_A)
    assert row.status.endswith(', unverified')
    assert sessions.finished_unseen(row, None, {}, NOW) is False


def test_the_coordinator_and_an_empty_row_are_never_unseen(tmp_path):
    scene(tmp_path)
    row = next(item for item in directory(tmp_path).running if item.session_id == SID_A)
    import dataclasses
    assert sessions.finished_unseen(row, None, {}, NOW) is True
    assert sessions.finished_unseen(dataclasses.replace(row, coordinator=True), None, {}, NOW) is False
    assert sessions.finished_unseen(dataclasses.replace(row, empty=True), None, {}, NOW) is False


def test_a_process_start_is_no_finished_work(tmp_path):
    # review I1: Claude Code writes statusUpdatedAt as a process starts (a reload, a reopen): 0.2 s after startedAt.
    crew(tmp_path)
    started = NOW - timedelta(hours=1)
    write_record(tmp_path, 100, SID_A, startedAt=ms(started), statusUpdatedAt=ms(started) + 200)
    write_transcript(tmp_path, SID_A, jsonl(message('old work')))  # resumed: not an empty tab
    assert guns_unseen(tmp_path) is False
    seen_file(tmp_path, {SID_A: started - timedelta(days=1)})  # seen before the reload
    assert guns_unseen(tmp_path) is False
    write_record(tmp_path, 100, SID_A, startedAt=ms(started),
                 statusUpdatedAt=ms(started + timedelta(seconds=FRESH_START_SECONDS)))  # a first turn ended
    assert guns_unseen(tmp_path) is True


def test_a_stuck_line_on_the_user_is_not_unseen(tmp_path):
    scene(tmp_path)
    put_file(tmp_path, SID_A, 'Weapons.', status={'doing': 'd', 'next': [], 'stuck': 'Which sight?', 'stuckOn': 'user',
                                                  'at': iso(IDLE_AT)})
    assert guns_unseen(tmp_path) is False


def test_a_stamp_ahead_of_the_clock_reads_as_now(tmp_path):
    # review M2: the clamp; a status stamp an hour ahead never beats a seen-now stamp
    scene(tmp_path, statusUpdatedAt=ms(NOW + timedelta(hours=1)))
    seen_file(tmp_path, {SID_A: NOW})
    assert guns_unseen(tmp_path) is False
    seen_file(tmp_path, {SID_A: NOW - timedelta(minutes=1)})
    assert guns_unseen(tmp_path) is True


def test_under_active_minutes_the_text_board_says_idle_not_seen(tmp_path):
    scene(tmp_path, statusUpdatedAt=ms(NOW - timedelta(minutes=ACTIVE_MINUTES - 5)))
    seen_file(tmp_path, {SID_B: NOW, SID_C: NOW})
    assert 'guns (idle, not seen; no status)' in board(tmp_path, sid=SID_C, pid=102)


# -- the store -----------------------------------------------------------------------------------------------------

def test_a_missing_or_unreadable_file_has_no_entries(tmp_path):
    assert sessions_seen.read_seen(project(tmp_path)) == {}
    seen_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    seen_path(tmp_path).write_text('{not json', encoding='utf-8')
    assert sessions_seen.read_seen(project(tmp_path)) == {}
    seen_path(tmp_path).write_text('["a list"]', encoding='utf-8')
    assert sessions_seen.read_seen(project(tmp_path)) == {}


def test_a_write_merges_and_drops_entries_over_thirty_days(tmp_path):
    seen_file(tmp_path, {SID_B: NOW - timedelta(days=2), SID_C: NOW - timedelta(days=31)})
    sessions_seen.write_seen(project(tmp_path), [SID_A], NOW)
    assert read_seen_file(tmp_path) == {SID_A: iso(NOW), SID_B: iso(NOW - timedelta(days=2))}


def test_a_write_over_an_unreadable_file_starts_afresh(tmp_path):
    seen_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    seen_path(tmp_path).write_text('{not json', encoding='utf-8')
    sessions_seen.write_seen(project(tmp_path), [SID_A], NOW)
    assert read_seen_file(tmp_path) == {SID_A: iso(NOW)}


# -- seen (the no-mod path) ----------------------------------------------------------------------------------------

def seen_command(root, target, capsys):
    capsys.readouterr()
    code = sessions_seen.run_seen(root, me(root, sid=SID_C, pid=102), NOW, target, state_of=alive)
    return code, capsys.readouterr().out


def test_seen_by_name_stamps_now(tmp_path, capsys):
    scene(tmp_path)
    seen_file(tmp_path, {SID_B: NOW - timedelta(days=1)})
    assert seen_command(tmp_path, 'guns', capsys) == (0, 'Seen: guns\n')
    assert read_seen_file(tmp_path) == {SID_A: iso(NOW), SID_B: iso(NOW - timedelta(days=1))}
    assert guns_unseen(tmp_path) is False


def test_seen_by_id_start(tmp_path, capsys):
    scene(tmp_path)
    assert seen_command(tmp_path, SID_B[:8], capsys) == (0, 'Seen: ships\n')
    assert read_seen_file(tmp_path) == {SID_B: iso(NOW)}


def test_seen_all_stamps_every_running_session(tmp_path, capsys):
    scene(tmp_path)
    assert seen_command(tmp_path, 'all', capsys) == (0, 'Seen: guns, ships, terrain\n')
    assert read_seen_file(tmp_path) == {SID_A: iso(NOW), SID_B: iso(NOW), SID_C: iso(NOW)}


def test_seen_refuses_an_unknown_name_and_writes_nothing(tmp_path, capsys):
    scene(tmp_path)
    with pytest.raises(Refusal):
        seen_command(tmp_path, 'nobody', capsys)
    assert not seen_path(tmp_path).exists()


def test_seen_on_the_command_line(tmp_path, capsys):
    scene(tmp_path)
    code = sessions.main(['seen', 'nobody'], me(tmp_path, sid=SID_C, pid=102), NOW)
    assert code == 2 and not seen_path(tmp_path).exists()


# -- the board -----------------------------------------------------------------------------------------------------

def test_the_text_board_says_finished_not_seen_and_sums_it_up(tmp_path):
    scene(tmp_path)
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=ms(IDLE_AT), startedAt=ms(STARTED))
    seen_file(tmp_path, {SID_B: NOW - timedelta(minutes=1), SID_C: NOW})
    text = board(tmp_path, sid=SID_C, pid=102)
    assert 'guns (idle for 25 min, not seen; no status)' in text  # review I2: `idle for` stays (coordinator.md)
    assert 'ships (idle for 25 min; no status)' in text
    assert '1 finished, not seen: guns' in text.splitlines()


def test_the_text_board_has_no_summary_when_all_are_seen(tmp_path):
    scene(tmp_path)
    seen_file(tmp_path, {SID_A: NOW, SID_B: NOW, SID_C: NOW})
    assert 'finished, not seen' not in board(tmp_path, sid=SID_C, pid=102)


def test_board_json_carries_finished_unseen(tmp_path):
    scene(tmp_path)
    seen_file(tmp_path, {SID_B: NOW, SID_C: NOW})
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert session(data, 'guns')['finishedUnseen'] is True
    assert session(data, 'ships')['finishedUnseen'] is False


def test_the_coordinator_is_never_listed(tmp_path):
    scene(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    seen_file(tmp_path, {SID_B: NOW, SID_C: NOW})
    assert 'finished, not seen' not in board(tmp_path, sid=SID_C, pid=102)
