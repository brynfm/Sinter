"""j169 T1: while the user is away (remote on, no VS Code window of the project focused lately) the board says so
(`away`, `present`, `reopenAttended`), and marks a running session the coordinator reopened, now idle with nothing
queued, `autoClose`; `sessions.py close-ask` asks the claude-board extension to close it (close.json)."""
import json
from datetime import timedelta

import pytest

import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project,
                     put_file, write_record)
from sessions_base import (CLOSE_FILE, FILES_DIR, OPENED_FILE, PRESENCE_FILE, PRESENT_MINUTES, Refusal, _stamp,
                           REOPEN_WAIT_MINUTES)
from sessions_remote import Remote, write_remote
from test_board_json import board_json, session

NOW_MS = 1791316800000  # NOW, in milliseconds
STARTED_MS = NOW_MS - 30 * 60_000  # ships's process started half an hour ago
SINCE = NOW - timedelta(hours=1)  # remote switched on an hour ago
SINCE_MS = NOW_MS - 60 * 60_000


def dashboard(root):
    folder = project(root) / FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def presence(root, at):
    (dashboard(root) / PRESENCE_FILE).write_text(json.dumps({'at': at.strftime('%Y-%m-%dT%H:%M:%S.000Z')}),
                                                 encoding='utf-8')


def opened(root, entries):
    (dashboard(root) / OPENED_FILE).write_text(json.dumps(entries), encoding='utf-8')


def remote_on(root, since=SINCE):
    write_remote(project(root), Remote(on=True, since=_stamp(since), by=SID_C))


def scene(root, started=STARTED_MS, opened_at=STARTED_MS - 60_000, **record):
    """terrain (102) the coordinator; ships (101) idle past CLOSE_IDLE_MINUTES, nothing queued, started `started`
    (ms), reopened by the coordinator at `opened_at` (ms); remote on an hour ago; no presence file: away."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    idle_since = NOW_MS - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000
    write_record(root, 101, SID_B, statusUpdatedAt=idle_since, startedAt=started, **record)
    put_file(root, SID_B, 'Craft.')
    remote_on(root)
    if opened_at is not None:
        opened(root, {SID_B: opened_at})


def data(root):
    return board_json(root, sid=SID_C, pid=102)


def ships(root):
    return session(data(root), 'ships')


# -- presence, away, reopenAttended ------------------------------------------------------------------------------

def test_remote_off_is_never_away(tmp_path):
    crew(tmp_path)
    board = data(tmp_path)
    assert (board['away'], board['present'], board['reopenAttended']) == (False, False, False)


def test_remote_on_and_no_presence_is_away(tmp_path):
    scene(tmp_path)
    board = data(tmp_path)
    assert (board['away'], board['present'], board['reopenAttended']) == (True, False, True)


@pytest.mark.parametrize('minutes, present', [(0, True), (5, True), (PRESENT_MINUTES, True),
                                              (PRESENT_MINUTES + 1, False), (-30, True)])
def test_presence_fresh_stale_and_future(tmp_path, minutes, present):
    # future (-30: a clock ahead) counts as now
    scene(tmp_path)
    presence(tmp_path, NOW - timedelta(minutes=minutes))
    board = data(tmp_path)
    assert (board['present'], board['away'], board['reopenAttended']) == (present, not present, not present)


@pytest.mark.parametrize('text', ['{"at": "2026-10-06T20:00', '[]', '{"at": "yesterday"}', '{}'])
def test_damaged_presence_is_not_present(tmp_path, text):
    scene(tmp_path)
    (dashboard(tmp_path) / PRESENCE_FILE).write_text(text, encoding='utf-8')
    board = data(tmp_path)
    assert (board['present'], board['away']) == (False, True)


def test_present_with_remote_off_is_not_away(tmp_path):
    crew(tmp_path)
    presence(tmp_path, NOW)
    board = data(tmp_path)
    assert (board['present'], board['away'], board['reopenAttended']) == (True, False, False)


# -- coordinator-opened (D3) and autoClose (D4) ---------------------------------------------------------------------

def test_started_at_is_ms_and_auto_close_marks_a_reopened_idle_session(tmp_path):
    scene(tmp_path)
    row = ships(tmp_path)
    assert row['startedAt'] == STARTED_MS and isinstance(row['startedAt'], int)
    assert (row['canClose'], row['autoClose']) == (True, True)
    assert session(data(tmp_path), 'guns')['autoClose'] is False  # never opened by the coordinator


def test_started_at_null_without_one(tmp_path):
    scene(tmp_path, started=None)
    row = ships(tmp_path)
    assert row['startedAt'] is None and row['autoClose'] is False


@pytest.mark.parametrize('opened_at, expected', [
    (STARTED_MS, True),  # started the same millisecond it was opened
    (STARTED_MS - REOPEN_WAIT_MINUTES * 60_000, True),  # started at the wait's end exactly
    (STARTED_MS - REOPEN_WAIT_MINUTES * 60_000 - 1, False),  # one ms past the wait: a reload's restart, say
    (STARTED_MS + 1, False),  # opened after its process started: another process
    (SINCE_MS, False),  # inside since, but the start is past the wait
])
def test_coordinator_opened_window_edges(tmp_path, opened_at, expected):
    scene(tmp_path, opened_at=opened_at)
    assert ships(tmp_path)['autoClose'] is expected


def test_opened_before_remote_since_is_forgotten(tmp_path):
    # review I3: a new remote stretch forgets old opens
    started = SINCE_MS - 2 * 60_000
    scene(tmp_path, started=started, opened_at=started - 60_000)
    assert ships(tmp_path)['autoClose'] is False
    remote_on(tmp_path, since=SINCE - timedelta(minutes=5))
    assert ships(tmp_path)['autoClose'] is True


def test_opened_at_since_exactly_counts(tmp_path):
    scene(tmp_path, started=SINCE_MS + 60_000, opened_at=SINCE_MS)
    assert ships(tmp_path)['autoClose'] is True


def test_an_id_with_no_entry_is_never_auto_closed(tmp_path):
    # a /clear keeps the process and its startedAt, under a new id the extension never opened
    scene(tmp_path, opened_at=None)
    opened(tmp_path, {SID_A: STARTED_MS - 60_000})
    assert ships(tmp_path)['autoClose'] is False


@pytest.mark.parametrize('text', ['{"5061', '[1, 2]', json.dumps({SID_B: 'soon'}), json.dumps({SID_B: True})])
def test_damaged_opened_is_empty(tmp_path, text):
    scene(tmp_path, opened_at=None)
    (dashboard(tmp_path) / OPENED_FILE).write_text(text, encoding='utf-8')
    assert ships(tmp_path)['autoClose'] is False


def test_not_away_never_auto_closes(tmp_path):
    scene(tmp_path)
    presence(tmp_path, NOW)
    assert ships(tmp_path)['autoClose'] is False


def test_a_stuck_line_or_waiting_for_never_auto_closes(tmp_path):
    scene(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': [], 'stuck': 'which hull?', 'at': '2026-10-06T19:00:00Z'})
    assert ships(tmp_path)['autoClose'] is False
    put_file(tmp_path, SID_B, 'Craft.')
    assert ships(tmp_path)['autoClose'] is True
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=NOW_MS - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000,
                 startedAt=STARTED_MS, waitingFor='permission to run tests')
    row = ships(tmp_path)
    assert row['canClose'] is True and row['autoClose'] is False


def test_work_or_running_agents_never_auto_close(tmp_path):
    scene(tmp_path)
    sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 1)
    assert ships(tmp_path)['autoClose'] is False
    sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 0)
    assert ships(tmp_path)['autoClose'] is True
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': ['the hull'], 'stuck': '',
                                                'at': '2026-10-06T19:00:00Z'})
    row = ships(tmp_path)
    assert row['work'] == 1 and row['autoClose'] is False


def test_the_coordinator_is_never_auto_closed(tmp_path):
    scene(tmp_path)
    write_record(tmp_path, 102, SID_C, statusUpdatedAt=NOW_MS - 60 * 60_000, startedAt=STARTED_MS)
    opened(tmp_path, {SID_B: STARTED_MS - 60_000, SID_C: STARTED_MS - 60_000})
    # the coordinator is no row of `sessions` from any caller, so never auto close (close-ask refuses it too)
    for board in (data(tmp_path), board_json(tmp_path, sid=SID_A, pid=100)):
        assert SID_C not in [row['id'] for row in board['sessions']] and 'autoClose' not in board['coordinator']
        assert session(board, 'ships')['autoClose'] is True


# -- text board ----------------------------------------------------------------------------------------------------

def board_text(root, capsys):
    capsys.readouterr()
    sessions.run_board(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive)
    return capsys.readouterr().out


def test_text_board_marks_auto_close(tmp_path, capsys):
    scene(tmp_path)
    head = next(line for line in board_text(tmp_path, capsys).splitlines() if line.startswith('ships ('))
    assert head.endswith('; no status; auto close)')
    presence(tmp_path, NOW)
    assert 'auto close' not in board_text(tmp_path, capsys)


# -- close-ask (D5) ------------------------------------------------------------------------------------------------

def close_ask(root, name, capsys):
    capsys.readouterr()
    code = sessions.run_close_ask(root, me(root, sid=SID_C, pid=102), NOW, name, state_of=alive)
    return code, capsys.readouterr().out


def test_close_ask_writes_close_json(tmp_path, capsys):
    scene(tmp_path)
    assert close_ask(tmp_path, 'ships', capsys) == (0, 'Asked to close ships.\n')
    written = json.loads((dashboard(tmp_path) / CLOSE_FILE).read_text(encoding='utf-8'))
    assert written == {'id': SID_B, 'at': '2026-10-06T20:00:00.000Z'}
    assert [path.name for path in dashboard(tmp_path).iterdir()] == sorted([CLOSE_FILE, OPENED_FILE])  # no temp left


def test_close_ask_by_id_start(tmp_path, capsys):
    scene(tmp_path)
    assert close_ask(tmp_path, SID_B[:8], capsys)[0] == 0


def test_close_ask_writes_atomically(tmp_path, capsys, monkeypatch):
    # temp + os.replace: a reader never sees a half-written file
    import sessions_files
    scene(tmp_path)
    seen = []
    real = sessions_files._replace_with_retries

    def spy(source, target):
        seen.append((str(source), str(target)))
        real(source, target)
    monkeypatch.setattr(sessions_files, '_replace_with_retries', spy)
    close_ask(tmp_path, 'ships', capsys)
    assert len(seen) == 1 and seen[0][1].endswith(CLOSE_FILE) and seen[0][0] != seen[0][1]


def test_close_ask_refuses_when_not_auto_close(tmp_path, capsys):
    scene(tmp_path)
    presence(tmp_path, NOW)
    with pytest.raises(Refusal, match='ships is not marked auto close'):
        close_ask(tmp_path, 'ships', capsys)
    assert not (dashboard(tmp_path) / CLOSE_FILE).exists()


def test_close_ask_refuses_an_unknown_name_or_the_coordinator(tmp_path, capsys):
    scene(tmp_path)
    with pytest.raises(Refusal, match='No session in this project is called boats'):
        close_ask(tmp_path, 'boats', capsys)
    with pytest.raises(Refusal, match='coordinator'):
        close_ask(tmp_path, 'terrain', capsys)
    assert not (dashboard(tmp_path) / CLOSE_FILE).exists()


def test_close_ask_cli_exits_non_zero_on_refusal(tmp_path, capsys):
    scene(tmp_path)
    presence(tmp_path, NOW)
    capsys.readouterr()
    assert sessions.main(['close-ask', 'ships'], env=me(tmp_path, sid=SID_C, pid=102), now=NOW) != 0
