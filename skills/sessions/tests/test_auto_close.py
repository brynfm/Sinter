"""j169 rev 3 (R2-R4): one rule at the PC and away. The board marks a running session the coordinator reopened, now
idle with nothing queued and not looked at within USER_QUIET_MINUTES (seen.json), `closeByCoordinator`; `sessions.py
close-ask` asks the claude-board extension to close it (close.json). Remote and presence play no part."""
import json
import re
from datetime import timedelta

import pytest

import sessions
from helpers import (NOW, SID_A, SID_B, SID_C, START, alive, coordinated, coordinator_file, crew, me, project,
                     put_file, write_record)
from sessions_base import (CLOSE_FILE, FILES_DIR, OPENED_FILE, Refusal, _stamp, REOPEN_WAIT_MINUTES, SEEN_FILE,
                           USER_QUIET_MINUTES)
from sessions_files import _writing
from sessions_remote import Remote, _put_remote
from test_board_json import board_json, session

NOW_MS = 1791316800000  # NOW, in milliseconds
STARTED_MS = NOW_MS - 30 * 60_000  # ships's process started half an hour ago


def dashboard(root):
    folder = project(root) / FILES_DIR / 'dashboard'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def seen(root, at):
    """ships seen at `at` (the extension's stamp: its tab in front while a window was focused and in use)."""
    (dashboard(root) / SEEN_FILE).write_text(json.dumps({SID_B: at.strftime('%Y-%m-%dT%H:%M:%S.000Z')}),
                                             encoding='utf-8')


def opened(root, entries):
    (dashboard(root) / OPENED_FILE).write_text(json.dumps(entries), encoding='utf-8')


def remote_on(root, since):
    with _writing(project(root)) as conn:
        _put_remote(conn, Remote(on=True, since=_stamp(since), by=SID_C))


def scene(root, started=STARTED_MS, opened_at=STARTED_MS - 60_000, **record):
    """terrain (102) the coordinator; ships (101) idle past CLOSE_IDLE_MINUTES, nothing queued, started `started`
    (ms), reopened by the coordinator at `opened_at` (ms); remote off, no presence.json, no seen.json."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)
    idle_since = NOW_MS - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000
    write_record(root, 101, SID_B, statusUpdatedAt=idle_since, startedAt=started, **record)
    put_file(root, SID_B, 'Craft.')
    if opened_at is not None:
        opened(root, {SID_B: opened_at})


def data(root):
    return board_json(root, sid=SID_C, pid=102)


def ships(root):
    return session(data(root), 'ships')


# -- presence and remote out (R4) ------------------------------------------------------------------------------------

def test_board_json_has_no_presence_fields_nor_the_old_names(tmp_path):
    scene(tmp_path)
    board = data(tmp_path)
    assert not {'away', 'present', 'reopenAttended'} & set(board)
    assert 'autoClose' not in ships(tmp_path) and 'closeByCoordinator' in ships(tmp_path)


def test_board_json_carries_user_quiet_minutes(tmp_path):
    # final review I1: the mod waits this long after its last close ask before asking again; no TS copy of the number
    scene(tmp_path)
    assert data(tmp_path)['userQuietMinutes'] == USER_QUIET_MINUTES


def test_remote_off_and_no_presence_file_closes_by_coordinator(tmp_path):
    scene(tmp_path)
    assert not (dashboard(tmp_path) / 'presence.json').exists() and data(tmp_path)['remote'] is False
    row = ships(tmp_path)
    assert (row['canClose'], row['closeByCoordinator']) == (True, True)


def test_a_leftover_presence_file_is_ignored(tmp_path):
    scene(tmp_path)
    (dashboard(tmp_path) / 'presence.json').write_text(json.dumps({'at': '2026-10-06T20:00:00.000Z'}),
                                                       encoding='utf-8')
    assert ships(tmp_path)['closeByCoordinator'] is True


def test_remote_on_changes_nothing(tmp_path):
    # R2: remote.since no longer read; an open long before remote went on still counts
    scene(tmp_path)
    remote_on(tmp_path, NOW - timedelta(minutes=5))
    assert ships(tmp_path)['closeByCoordinator'] is True


# -- not used within USER_QUIET_MINUTES (R3) ---------------------------------------------------------------------------

@pytest.mark.parametrize('minutes, expected', [
    (0, False), (USER_QUIET_MINUTES - 1, False),  # used lately
    (USER_QUIET_MINUTES, True), (USER_QUIET_MINUTES + 1, True),  # at the edge and after: not used lately
    (-30, False),  # a stamp ahead of now (clocks) counts as now
])
def test_seen_within_user_quiet_minutes_never_closes(tmp_path, minutes, expected):
    scene(tmp_path)
    seen(tmp_path, NOW - timedelta(minutes=minutes))
    assert ships(tmp_path)['closeByCoordinator'] is expected


@pytest.mark.parametrize('text', ['{"' + SID_B, '[1, 2]', json.dumps({SID_B: 'yesterday'}), json.dumps({SID_B: 5}),
                                  json.dumps({SID_B: '9999-12-31T23:59:59-01:00'})])
def test_damaged_seen_reads_as_never_seen(tmp_path, capsys, text):
    # an unreadable file or value = never seen; a moment past datetime's range (OverflowError) too
    scene(tmp_path)
    (dashboard(tmp_path) / SEEN_FILE).write_text(text, encoding='utf-8')
    assert ships(tmp_path)['closeByCoordinator'] is True
    assert 'auto close' in board_text(tmp_path, capsys)


def test_another_sessions_stamp_does_not_count(tmp_path):
    scene(tmp_path)
    (dashboard(tmp_path) / SEEN_FILE).write_text(json.dumps({SID_A: '2026-10-06T20:00:00.000Z'}), encoding='utf-8')
    assert ships(tmp_path)['closeByCoordinator'] is True


# -- coordinator-opened (R2) and closeByCoordinator (R3) ---------------------------------------------------------------------

def test_started_at_is_ms_and_auto_close_marks_a_reopened_idle_session(tmp_path):
    scene(tmp_path)
    row = ships(tmp_path)
    assert row['startedAt'] == STARTED_MS and isinstance(row['startedAt'], int)
    assert (row['canClose'], row['closeByCoordinator']) == (True, True)
    assert session(data(tmp_path), 'guns')['closeByCoordinator'] is False  # never opened by the coordinator


def test_started_at_null_without_one(tmp_path):
    scene(tmp_path, started=None)
    row = ships(tmp_path)
    assert row['startedAt'] is None and row['closeByCoordinator'] is False


@pytest.mark.parametrize('opened_at, expected', [
    (STARTED_MS, True),  # started the same millisecond it was opened
    (STARTED_MS - REOPEN_WAIT_MINUTES * 60_000, True),  # started at the wait's end exactly
    (STARTED_MS - REOPEN_WAIT_MINUTES * 60_000 - 1, False),  # one ms past the wait: a reload's restart, say
    (STARTED_MS + 1, False),  # opened after its process started: another process
    (STARTED_MS - 60 * 60_000, False),  # an hour before: the start is past the wait
])
def test_coordinator_opened_window_edges(tmp_path, opened_at, expected):
    scene(tmp_path, opened_at=opened_at)
    assert ships(tmp_path)['closeByCoordinator'] is expected


def test_an_id_with_no_entry_is_never_auto_closed(tmp_path):
    # a /clear keeps the process and its startedAt, under a new id the extension never opened
    scene(tmp_path, opened_at=None)
    opened(tmp_path, {SID_A: STARTED_MS - 60_000})
    assert ships(tmp_path)['closeByCoordinator'] is False


@pytest.mark.parametrize('text', ['{"5061', '[1, 2]', json.dumps({SID_B: 'soon'}), json.dumps({SID_B: True})])
def test_damaged_opened_is_empty(tmp_path, text):
    scene(tmp_path, opened_at=None)
    (dashboard(tmp_path) / OPENED_FILE).write_text(text, encoding='utf-8')
    assert ships(tmp_path)['closeByCoordinator'] is False


@pytest.mark.parametrize('value', ['Infinity', '-Infinity', 'NaN', '1e999', '"x"', str(STARTED_MS - 60_000) + '.5'])
def test_a_non_finite_or_non_integer_opened_value_is_skipped(tmp_path, capsys, value):
    # T1 m1: Python's json takes Infinity, NaN and 1e999 (inf); int() of them raised, so every board read and mod tick
    # failed until the file was mended by hand. Such an entry is skipped; a good one beside it still counts.
    scene(tmp_path, opened_at=None)
    good = STARTED_MS - 60_000
    (dashboard(tmp_path) / OPENED_FILE).write_text('{"%s": %s, "%s": %d}' % (SID_B, value, SID_A, good),
                                                   encoding='utf-8')
    assert ships(tmp_path)['closeByCoordinator'] is False
    assert 'ships (' in board_text(tmp_path, capsys)  # the text board is built too
    (dashboard(tmp_path) / OPENED_FILE).write_text('{"%s": %s, "%s": %d}' % (SID_A, value, SID_B, good),
                                                   encoding='utf-8')
    assert ships(tmp_path)['closeByCoordinator'] is True


def test_a_stuck_line_or_waiting_for_never_auto_closes(tmp_path):
    scene(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': [], 'stuck': 'which hull?', 'at': '2026-10-06T19:00:00Z'})
    assert ships(tmp_path)['closeByCoordinator'] is False
    put_file(tmp_path, SID_B, 'Craft.')
    assert ships(tmp_path)['closeByCoordinator'] is True
    write_record(tmp_path, 101, SID_B, statusUpdatedAt=NOW_MS - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000,
                 startedAt=STARTED_MS, waitingFor='permission to run tests')
    row = ships(tmp_path)
    assert row['canClose'] is True and row['closeByCoordinator'] is False


@pytest.mark.parametrize('blocker', ['grant', 'park', 'ask'])
def test_a_grant_park_or_unanswered_ask_never_auto_closes(tmp_path, blocker):
    # T1 m3: can_close's own exclusions, pinned at this seam too
    scene(tmp_path)
    assert ships(tmp_path)['closeByCoordinator'] is True
    if blocker == 'grant':
        coordinator_file(tmp_path, SID_C, 102, START + 102,
                         grants={SID_B: {'name': 'ships', 'count': 1, 'tasks': 'j9', 'granted': '2026-10-06T13:00:00Z',
                                         'pid': 101, 'procStart': str(START + 101)}})
    elif blocker == 'park':
        coordinator_file(tmp_path, SID_C, 102, START + 102,
                         parks={SID_B: {'by': 'coordinator', 'since': '2026-10-06T19:00:00Z', 'until': None,
                                        'reason': 'review'}})
    else:
        put_file(tmp_path, SID_B, 'Craft.', asks=[{'id': 1, 'run': '', 'why': 'Hull colour?',
                                                   'at': '2026-10-06T19:50:00Z'}], askLast=1)
    row = ships(tmp_path)
    assert (row['canClose'], row['closeByCoordinator']) == (False, False)


def test_work_or_running_agents_never_auto_close(tmp_path):
    scene(tmp_path)
    sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 1)
    assert ships(tmp_path)['closeByCoordinator'] is False
    sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 0)
    assert ships(tmp_path)['closeByCoordinator'] is True
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': ['the hull'], 'stuck': '',
                                                'at': '2026-10-06T19:00:00Z'})
    row = ships(tmp_path)
    assert row['work'] == 1 and row['closeByCoordinator'] is False


def test_the_coordinator_is_never_auto_closed(tmp_path):
    scene(tmp_path)
    write_record(tmp_path, 102, SID_C, statusUpdatedAt=NOW_MS - 60 * 60_000, startedAt=STARTED_MS)
    opened(tmp_path, {SID_B: STARTED_MS - 60_000, SID_C: STARTED_MS - 60_000})
    # the coordinator is no row of `sessions` from any caller, so never auto close (close-ask refuses it too)
    for board in (data(tmp_path), board_json(tmp_path, sid=SID_A, pid=100)):
        assert SID_C not in [row['id'] for row in board['sessions']] and 'closeByCoordinator' not in board['coordinator']
        assert session(board, 'ships')['closeByCoordinator'] is True


# -- text board ----------------------------------------------------------------------------------------------------

def board_text(root, capsys):
    capsys.readouterr()
    sessions.run_board(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive)
    return capsys.readouterr().out


def test_text_board_marks_auto_close(tmp_path, capsys):
    scene(tmp_path)
    head = next(line for line in board_text(tmp_path, capsys).splitlines() if line.startswith('ships ('))
    assert head.endswith('; no status; auto close)')
    seen(tmp_path, NOW)
    assert 'auto close' not in board_text(tmp_path, capsys)


def test_text_board_marks_auto_close_on_a_head_with_status(tmp_path, capsys):
    # T1 m2: the head with a status line carries the mark inside its parentheses, before the doing text
    scene(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', status={'doing': 'hull done', 'next': [], 'stuck': '',
                                                'at': '2026-10-06T19:00:00Z'})
    head = next(line for line in board_text(tmp_path, capsys).splitlines() if line.startswith('ships ('))
    assert '; status ' in head and head.endswith('; auto close): hull done'), head
    seen(tmp_path, NOW)
    head = next(line for line in board_text(tmp_path, capsys).splitlines() if line.startswith('ships ('))
    assert '; status ' in head and 'auto close' not in head, head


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
    assert sorted(path.name for path in dashboard(tmp_path).iterdir()) == sorted([CLOSE_FILE, OPENED_FILE])  # no temp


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
    seen(tmp_path, NOW)
    with pytest.raises(Refusal, match='ships is not marked auto close'):
        close_ask(tmp_path, 'ships', capsys)
    assert not (dashboard(tmp_path) / CLOSE_FILE).exists()


@pytest.mark.parametrize('blocker, why', [
    ('used', f'the user looked at it in the last {USER_QUIET_MINUTES} minutes'),
    ('agents', 'it cannot close now (work, agents, a grant, an ask, or idle too briefly)'),
    ('stuck', 'it has a stuck line or a question open'),
    ('question', 'it has a stuck line or a question open'),
    ('not opened', 'the coordinator did not reopen it'),
])
def test_close_ask_says_why_it_refuses(tmp_path, capsys, blocker, why):
    # T1 m3: each refusal names its reason, and writes nothing; none speaks of away (R3)
    scene(tmp_path)
    if blocker == 'used':
        seen(tmp_path, NOW - timedelta(minutes=1))
    elif blocker == 'agents':
        sessions.run_agents(tmp_path, me(tmp_path, sid=SID_B, pid=101), NOW, 1)
    elif blocker == 'stuck':
        put_file(tmp_path, SID_B, 'Craft.', status={'doing': '', 'next': [], 'stuck': 'which hull?',
                                                    'at': '2026-10-06T19:00:00Z'})
    elif blocker == 'question':
        write_record(tmp_path, 101, SID_B, statusUpdatedAt=NOW_MS - (sessions.CLOSE_IDLE_MINUTES + 5) * 60_000,
                     startedAt=STARTED_MS, waitingFor='permission to run tests')
    else:
        opened(tmp_path, {})
    with pytest.raises(Refusal, match=re.escape(f'ships is not marked auto close: {why}.')) as refused:
        close_ask(tmp_path, 'ships', capsys)
    assert 'away' not in str(refused.value)
    assert not (dashboard(tmp_path) / CLOSE_FILE).exists()


def test_close_ask_names_a_user_opened_session_before_its_use(tmp_path, capsys):
    # final review M3 (t4m2): reasons follow the predicate's order; a session the user opened and used lately is
    # told the coordinator did not reopen it
    scene(tmp_path)
    opened(tmp_path, {})
    seen(tmp_path, NOW - timedelta(minutes=1))
    with pytest.raises(Refusal, match=re.escape('ships is not marked auto close: the coordinator did not reopen it.')):
        close_ask(tmp_path, 'ships', capsys)


def test_close_ask_refuses_an_unknown_name_or_the_coordinator(tmp_path, capsys):
    scene(tmp_path)
    with pytest.raises(Refusal, match='No session in this project is called boats'):
        close_ask(tmp_path, 'boats', capsys)
    with pytest.raises(Refusal, match='coordinator'):
        close_ask(tmp_path, 'terrain', capsys)
    assert not (dashboard(tmp_path) / CLOSE_FILE).exists()


def test_close_ask_cli_exits_non_zero_on_refusal(tmp_path, capsys):
    scene(tmp_path)
    seen(tmp_path, NOW)
    capsys.readouterr()
    assert sessions.main(['close-ask', 'ships'], env=me(tmp_path, sid=SID_C, pid=102), now=NOW) != 0
