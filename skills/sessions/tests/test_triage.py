"""j161 task 2b: triage over a cap (board line, JSON flag, once-a-day stamp, `triage done`), `job drop --why`, and the
top job on closed entries (spec 2026-11-23 Part 4b, plan rulings R7 R12 R13, ledger m3)."""
import sessions
import sessions_store as store
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, cli, coordinated, coordinator_file, crew, jobs_of, project,
                     put_file, read_coordinator)
from test_board import board
from test_board_json import bar, board_json, closed_entry, closed_session, next_status, own_job, session

GUNS = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
TODAY = NOW.astimezone().date().isoformat()
OVER = sessions.TRIAGE_OVER


def setup_project(root, stamps=None, jobs=OVER + 1):
    """Three running sessions, SID_C the coordinator; guns (SID_A) holds `jobs` open jobs of its own."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **({'triage': stamps} if stamps is not None else {}))
    put_file(root, SID_A, 'Guns.')
    for number in range(jobs):
        own_job(root, SID_A, f'job {number}')


def triage_lines(text):
    return [line for line in text.splitlines() if line.startswith('triage: ')]


def test_the_board_json_carries_the_text_boards_line_width(tmp_path):
    crew(tmp_path)
    assert board_json(tmp_path)['lineMax'] == sessions.BOARD_LINE_MAX


def test_triage_over_is_ten():
    assert sessions.TRIAGE_OVER == 10


def test_triage_line_over_cap(tmp_path):
    setup_project(tmp_path)
    line = f'triage: guns holds {OVER + 1} open jobs (over {OVER})'
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == [line]
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102, brief=True)) == [line]  # brief shows it too (M6)
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')['triage'] is True


def test_triage_line_not_at_the_cap(tmp_path):
    setup_project(tmp_path, jobs=OVER)
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert session(data, 'guns')['triage'] is False and session(data, 'ships')['triage'] is False


def test_triage_counts_jobs_never_answered_asks(tmp_path):
    # final review M-c: an answered ask is work (it waits on the session), not an open job: at the cap, no triage
    setup_project(tmp_path, jobs=OVER)
    put_file(tmp_path, SID_A, 'Guns.', asks=[{'id': 1, 'run': '', 'why': 'Which way?', 'at': '2026-10-06T19:50:00Z'}],
             askLast=1)
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 1, 'Left.', '2026-10-06T19:55:00Z', SID_C)
    guns = session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')
    assert (guns['work'], guns['triage']) == (OVER + 1, False)
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    own_job(tmp_path, SID_A, 'one more')
    line = f'triage: guns holds {OVER + 1} open jobs (over {OVER})'
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == [line]
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0  # the stamp counts jobs too: OVER + 1, not OVER + 2
    assert read_coordinator(tmp_path)['triage'] == {SID_A: {'date': TODAY, 'count': OVER + 1}}


def test_triage_needs_a_coordinator(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    for number in range(OVER + 1):
        own_job(tmp_path, SID_A, f'job {number}')
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')['triage'] is False


def test_triage_once_a_day(tmp_path):
    setup_project(tmp_path, stamps={SID_A: {'date': TODAY, 'count': OVER + 1}})
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []  # stamped today
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')['triage'] is False
    for number in range(OVER // 2 - 1):  # rose by less than TRIAGE_OVER // 2: still quiet
        own_job(tmp_path, SID_A, f'more {number}')
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    own_job(tmp_path, SID_A, 'one more')  # rose by 5 since the stamp: again
    count = OVER + 1 + OVER // 2
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == [f'triage: guns holds {count} open jobs (over {OVER})']
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')['triage'] is True


def test_a_stamp_from_an_earlier_day_does_not_count(tmp_path):
    setup_project(tmp_path, stamps={SID_A: {'date': '2026-10-05', 'count': OVER + 1}})
    assert len(triage_lines(board(tmp_path, sid=SID_C, pid=102))) == 1


def test_a_stamp_under_a_former_id_counts(tmp_path):
    setup_project(tmp_path, stamps={SID_D: {'date': TODAY, 'count': OVER + 1}})
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []


def test_a_closed_session_over_the_cap_is_triaged_too(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    closed_session(tmp_path)
    for number in range(OVER + 1):
        own_job(tmp_path, SID_D, f'job {number}')
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == [f'triage: UI holds {OVER + 1} open jobs (over {OVER})']
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert closed_entry(data, SID_D)['triage'] is True and bar(data, SID_D)['triage'] is True


def test_triage_done_stamps(tmp_path, capsys):
    setup_project(tmp_path)
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    assert read_coordinator(tmp_path)['triage'] == {SID_A: {'date': TODAY, 'count': OVER + 1}}
    assert f'{OVER + 1} open jobs' in capsys.readouterr().out
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    assert read_coordinator(tmp_path)['holder'] == SID_C  # the rest of the record is kept


def test_triage_done_drops_the_stamps_of_other_days(tmp_path):
    setup_project(tmp_path, stamps={SID_B: {'date': '2026-10-01', 'count': 12}, SID_D: {'date': TODAY, 'count': 12}})
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    assert set(read_coordinator(tmp_path)['triage']) == {SID_A, SID_D}


def test_triage_done_refuses_an_unregistered_caller(tmp_path, capsys):
    setup_project(tmp_path)
    assert cli(tmp_path, 'triage', 'done', CLAUDE_CODE_SESSION_ID=SID_D, CLAUDE_PID='999') == 2
    assert 'triage' not in read_coordinator(tmp_path)


def test_triage_done_refuses_without_a_coordinator(tmp_path, capsys):
    crew(tmp_path)
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 2


def test_triage_done_at_or_under_the_cap_stamps_too(tmp_path):
    # decided: stamp, not refuse: a session that dropped under the cap records its count (triage.md ends every turn so)
    setup_project(tmp_path, jobs=3)
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    assert read_coordinator(tmp_path)['triage'] == {SID_A: {'date': TODAY, 'count': 3}}


def test_triage_takes_only_done(tmp_path):
    setup_project(tmp_path)
    assert cli(tmp_path, 'triage', **GUNS) == 2
    assert cli(tmp_path, 'triage', 'now', **GUNS) == 2


# -- job drop --why (R13 M5) ------------------------------------------------------------------------------------

def test_job_drop_why_recorded(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Stale idea', **GUNS)
    assert cli(tmp_path, 'job', 'j1', 'drop', '--why', 'superseded by j9', **GUNS) == 0
    with sessions._reading(project(tmp_path)) as conn:
        history = store.history(conn, 1)
    assert [(row['stage'], row['note']) for row in history][-1] == ('intake', 'superseded by j9')
    assert jobs_of(tmp_path)[0]['closed_how'] == 'dropped'


def test_job_drop_without_why_records_dropped(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Stale idea', **GUNS)
    assert cli(tmp_path, 'job', 'j1', 'drop', **GUNS) == 0
    with sessions._reading(project(tmp_path)) as conn:
        assert store.history(conn, 1)[-1]['note'] == 'dropped'


def test_why_goes_only_with_drop(tmp_path):
    crew(tmp_path)
    cli(tmp_path, 'job', 'new', 'Idea', **GUNS)
    assert cli(tmp_path, 'job', 'j1', 'done', '--why', 'x', **GUNS) == 2
    assert cli(tmp_path, 'job', '--why', 'x', **GUNS) == 2
    assert cli(tmp_path, 'job', 'j1', 'drop', '--why', '', **GUNS) == 2  # a reason, or no flag
    assert jobs_of(tmp_path)[0]['closed_how'] is None


# -- top job on closed entries (ledger m3) ----------------------------------------------------------------------

def test_closed_entries_carry_the_top_job_when_ready(tmp_path):
    crew(tmp_path)
    closed_session(tmp_path, status=next_status('panel', 'icons'))
    data = board_json(tmp_path)
    for entry in (closed_entry(data, SID_D), bar(data, SID_D)):
        assert (entry['top'], entry['topTitle']) == ('j1', 'panel')


def test_closed_entries_carry_no_top_without_ready_work(tmp_path):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    first = own_job(tmp_path, SID_A, 'the recoil')
    closed_session(tmp_path)
    own_job(tmp_path, SID_D, 'held one', after=[first])
    data = board_json(tmp_path)
    assert 'top' not in bar(data, SID_D) and 'topTitle' not in bar(data, SID_D)
