"""j478 spec T: each session triages its own list about weekly. Code stamps `triage done` and puts triage first when
due (go, grant, jobs, backlog); it never wakes, sends, queues or picks; closing is the session's own `triage close`.
Also `job drop --why` and the top job on closed entries (j161 Part 4b, ledger m3)."""
import sqlite3
from datetime import timedelta

import pytest

import sessions
import sessions_base
import sessions_go
import sessions_notes_store as notes_store
import sessions_store as store
import sessions_triage
import sessions_workload
from helpers import (NOW, SID_A, SID_B, SID_C, SID_D, START, alive, cli, coordinated, coordinator_file, crew, jobs_of,
                     me, project, put_file, read_coordinator, read_file, request, wait_on)
from sessions_base import TO_TRIAGE_NOTE, TRIAGE_DUE_DAYS, UNTOUCHED_DAYS, _stamp
from test_board import board
from test_board_json import bar, board_json, closed_entry, closed_session, next_status, own_job, session
from sessions_base import State
from test_advance_autonomous import setting as autonomous_setting
from test_go import DAY, GRANT, go, paced
from test_jobs_stale import commit, repo
from test_shares import put, SPENT, two_days_of_30

GUNS = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
SHIPS = {'CLAUDE_CODE_SESSION_ID': SID_B, 'CLAUDE_PID': '101'}
TODAY = NOW.astimezone().date().isoformat()
FIRST = ('Triage first: read your list (sessions.py triage), close what is done or not needed (sessions.py triage '
         'close ...), then sessions.py triage done. Then run go again.')


def stamped(days=0.0, sid=SID_A, count=1):
    """A triage stamp `days` before NOW, as `triage done` writes it."""
    moment = NOW - timedelta(days=days)
    return {sid: {'date': moment.astimezone().date().isoformat(), 'at': _stamp(moment), 'count': count}}


def setup_project(root, stamps=None, jobs=1):
    """Three running sessions, SID_C the coordinator; guns (SID_A) holds `jobs` open jobs of its own."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, **({'triage': stamps} if stamps is not None else {}))
    put_file(root, SID_A, 'Guns.')
    for number in range(jobs):
        own_job(root, SID_A, f'job {number}')


def triage_lines(text):
    return [line for line in text.splitlines() if line.startswith('triage: ')]


def due(root, now=NOW, sid=SID_A, pid=100):
    """triage_due for a session, as the board reads it at `now`."""
    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    coordinator = sessions.project_coordinator(caller.root)
    work = sessions_workload.session_work(caller.root, directory, coordinator, now)[sid]
    return sessions_workload.triage_due(coordinator, sessions_workload._ids_of(directory, sid), work, now)


def make(root, sid, title, stage='build', days=0.0, text=''):
    """An open job of the session's, made `days` before NOW."""
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.key_of(conn, sid), title, stage, _stamp(NOW - timedelta(days=days)),
                             'command', False, text=text)


def flag(root, number, why, hours):
    """The coordinator's F1 flag on a job (Task 14 writes it): a history row `coordinator: to triage: <why>`."""
    with sessions._writing(project(root)) as conn:
        store.add_history(conn, number, store.job(conn, number)['stage'], _stamp(NOW - timedelta(hours=hours)),
                          'command', 'coordinator: ' + TO_TRIAGE_NOTE.format(why=why))


def link(root, job, other, kind):
    with sessions._writing(project(root)) as conn:
        notes_store.add_link(conn, job, other, kind, _stamp(NOW), None)


def snapshot(root):
    """Every row of the project's database, and the files beside it: a reading path changes neither."""
    folder = project(root) / '.claude' / 'session-roles'
    with sqlite3.connect(folder / store.DB_NAME) as conn:
        rows = list(conn.iterdump())
    return rows, sorted(path.name for path in folder.rglob('*') if not path.name.startswith(store.DB_NAME))


def test_the_board_json_carries_the_text_boards_line_width(tmp_path):
    crew(tmp_path)
    assert board_json(tmp_path)['lineMax'] == sessions.BOARD_LINE_MAX


# -- due --------------------------------------------------------------------------------------------------------------

def test_due_without_stamp_or_stamp_older_than_triage_due_days(tmp_path):
    setup_project(tmp_path)
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == ['triage: guns due (last never)']
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102, brief=True)) == ['triage: guns due (last never)']
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert session(data, 'guns')['triage'] is True and session(data, 'ships')['triage'] is False  # ships: no jobs
    coordinator_file(tmp_path, SID_C, 102, START + 102, triage=stamped(TRIAGE_DUE_DAYS - 0.5))
    assert due(tmp_path) is False and triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    old = stamped(TRIAGE_DUE_DAYS + 0.1)
    coordinator_file(tmp_path, SID_C, 102, START + 102, triage=old)
    assert due(tmp_path) is True
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == [f"triage: guns due (last {old[SID_A]['date']})"]
    coordinator_file(tmp_path, SID_C, 102, START + 102, triage={SID_A: {'date': TODAY, 'count': 30}})
    assert due(tmp_path) is False  # an old date-only stamp counts to the end of its day


def test_count_rule_gone(tmp_path):
    assert not hasattr(sessions_base, 'TRIAGE_OVER')
    setup_project(tmp_path, stamps=stamped(1), jobs=30)
    assert due(tmp_path) is False  # thirty jobs, stamped yesterday: not due
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    assert due(tmp_path) is True  # no stamp: due whatever the count


def test_answered_asks_alone_never_make_triage_due(tmp_path):
    setup_project(tmp_path, jobs=0)
    put_file(tmp_path, SID_A, 'Guns.', asks=[{'id': 1, 'run': '', 'why': 'Which way?', 'at': '2026-10-06T19:50:00Z'}],
             askLast=1)
    with sessions._writing(project(tmp_path)) as conn:
        store.put_answer(conn, SID_A, 1, 'Left.', '2026-10-06T19:55:00Z', SID_C)
    guns = session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')
    assert (guns['work'], guns['triage']) == (1, False)


def test_tagged_job_makes_due(tmp_path):
    setup_project(tmp_path, stamps=stamped(2), jobs=0)
    make(tmp_path, SID_A, 'Old idea', 'intake', days=UNTOUCHED_DAYS + 3)  # tagged 3 days ago: before the stamp
    assert due(tmp_path) is False
    make(tmp_path, SID_A, 'Dock lights', 'intake', days=UNTOUCHED_DAYS + 1)  # tagged a day ago: after the stamp
    assert due(tmp_path) is True
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == [
        f"triage: guns due (last {stamped(2)[SID_A]['date']})"]


def test_live_flag_makes_due_and_triage_done_clears_it(tmp_path):
    setup_project(tmp_path, stamps=stamped(1))
    flag(tmp_path, 1, 'landed in j9', hours=30)  # before the stamp: spent
    assert due(tmp_path) is False
    flag(tmp_path, 1, 'landed in j9', hours=2)
    assert due(tmp_path) is True
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    assert due(tmp_path) is False
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')['triage'] is False


def test_triage_done_with_tagged_left_not_due_until_weekly(tmp_path):
    setup_project(tmp_path, jobs=0)
    make(tmp_path, SID_A, 'Old idea', 'intake', days=UNTOUCHED_DAYS + 10)
    assert due(tmp_path) is True
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0  # left as is: still tagged
    assert due(tmp_path) is False
    assert due(tmp_path, now=NOW + timedelta(days=TRIAGE_DUE_DAYS, hours=-1)) is False
    assert due(tmp_path, now=NOW + timedelta(days=TRIAGE_DUE_DAYS, hours=1)) is True


def test_a_stamp_under_a_former_id_counts(tmp_path):
    setup_project(tmp_path, stamps=stamped(1, sid=SID_D))
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []


def test_closed_session_never_due(tmp_path):
    crew(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    closed_session(tmp_path)
    own_job(tmp_path, SID_D, 'panel')
    make(tmp_path, SID_D, 'Old idea', 'intake', days=UNTOUCHED_DAYS + 1)
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert closed_entry(data, SID_D)['triage'] is False and bar(data, SID_D)['triage'] is False


def test_no_coordinator_no_due(tmp_path, capsys):
    crew(tmp_path)
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'job 1')
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    assert session(board_json(tmp_path, sid=SID_C, pid=102), 'guns')['triage'] is False
    capsys.readouterr()
    assert cli(tmp_path, 'jobs', **GUNS) == 0 and FIRST not in capsys.readouterr().out
    assert go(tmp_path, entry='j1') == 0


def test_coordinator_itself_never_due(tmp_path, capsys):
    setup_project(tmp_path)  # no stamps: guns due, the control
    put_file(tmp_path, SID_C, 'Terrain.')
    own_job(tmp_path, SID_C, 'terrain job')
    data = board_json(tmp_path, sid=SID_C, pid=102)
    assert session(data, 'guns')['triage'] is True and 'terrain' not in [row['name'] for row in data['sessions']]
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == ['triage: guns due (last never)']
    capsys.readouterr()
    assert cli(tmp_path, 'jobs', CLAUDE_CODE_SESSION_ID=SID_C, CLAUDE_PID='102') == 0
    assert FIRST not in capsys.readouterr().out


# -- put first, never woken ---------------------------------------------------------------------------------------------

def test_go_while_due_answers_triage_first_and_clears_nothing(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT}, stamps={})  # no stamp: due
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'attachments task 5')
    before = read_coordinator(tmp_path), read_file(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == sessions_go.STOP
    assert go(tmp_path, task='attachments task 6') == sessions_go.STOP
    assert capsys.readouterr().out == f'{FIRST}\n' * 2
    assert (read_coordinator(tmp_path), read_file(tmp_path)) == before  # no start, no grant spent
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out.startswith('Go: ')


def test_go_for_task_started_today_not_stopped(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT}, stamps={})  # no stamp: due
    put_file(tmp_path, SID_A, 'Guns.', starts=[{'day': DAY['id'], 'task': 'attachments task 5',
                                                 'at': '2026-10-06T19:00:00Z', 'by': 'grant'}])
    own_job(tmp_path, SID_A, 'other work')
    capsys.readouterr()
    assert go(tmp_path, task='attachments task 5') == 0
    assert capsys.readouterr().out.startswith('Go (already started: attachments task 5).')
    assert go(tmp_path, task='other work') == sessions_go.STOP  # the control: due
    assert capsys.readouterr().out == f'{FIRST}\n'


def test_go_with_a_waiting_sender_not_stopped(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT}, stamps={})  # no stamp: due; a grant, so work could start (R14)
    put_file(tmp_path, SID_A, 'Weapons.', backlog=[request(SID_B, 'ships', job='fit the craft guns')])
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    capsys.readouterr()
    assert go(tmp_path, task='other work') == sessions_go.STOP  # the control: due, nothing started
    assert capsys.readouterr().out == f'{FIRST}\n'
    assert go(tmp_path, entry='j1') == 0
    assert capsys.readouterr().out == 'Go: ships is waiting on this. Think which of your skills fit it, then start.\n'


def test_go_stops_holding_all_work_answer_before_triage_first(tmp_path, capsys):
    """R14 (controller ruling on task 12 review m1): triage first replaces only an answer that lets work start; no
    day open, no grant and the coordinator gone answer first (never woken or granted just to triage)."""
    paced(tmp_path, stamps={})  # no stamp: due
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'attachments task 5')
    coordinator_file(tmp_path, SID_C, 102, START + 102, grants={SID_A: GRANT}, triage={})  # no day open
    capsys.readouterr()
    assert go(tmp_path, entry='j1') == sessions_go.STOP
    assert capsys.readouterr().out == 'Not cleared: no day is open. Write your status line and stop.\n'
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, triage={})  # a day open, no grant
    assert go(tmp_path, entry='j1') == sessions_go.STOP
    assert capsys.readouterr().out == sessions_go.NO_GRANT + '\n'
    assert go(tmp_path, entry='j1', states={102: State.GONE}) == sessions_go.STOP
    assert capsys.readouterr().out.startswith('The coordinator is not running: ')
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={SID_A: GRANT}, triage={})  # the control
    assert go(tmp_path, entry='j1') == sessions_go.STOP
    assert capsys.readouterr().out == f'{FIRST}\n'


@pytest.mark.parametrize('share, said', [(50, SPENT), (70, FIRST)])  # 70: the control, under the share
def test_go_past_the_share_answers_share_spent_before_triage_first(tmp_path, capsys, share, said):
    """R14: a project past its week share hears that, not Triage first (triage would spend usage past the share)."""
    autonomous_setting(tmp_path)  # guns holds open jobs (recoil, spread)
    put(project(tmp_path), 'share', share)
    paced(tmp_path, grants={SID_A: GRANT}, stamps={})  # no stamp: due
    two_days_of_30(tmp_path)
    capsys.readouterr()
    assert go(tmp_path, 'attachments task 5') == sessions_go.STOP
    assert capsys.readouterr().out == f'{said}\n'


def test_grant_names_the_first_task(tmp_path, capsys):
    paced(tmp_path, stamps={})  # no stamp: due
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'attachments task 5')
    put_file(tmp_path, SID_B, 'Ships.')
    coordinator_env = me(tmp_path, sid=SID_C, pid=102)
    capsys.readouterr()
    assert sessions.run_grant(tmp_path, coordinator_env, NOW, 'guns', 1, 'j1', state_of=alive) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('guns is cleared for its next task')
    assert out[1] == "guns's first task: triage its own list (last never)."
    assert sessions.run_grant(tmp_path, coordinator_env, NOW, 'ships', 1, 'hull', state_of=alive) == 0
    assert 'first task' not in capsys.readouterr().out  # no open job: nothing to triage
    old = stamped(TRIAGE_DUE_DAYS + 3)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, triage=old)
    assert sessions.run_grant(tmp_path, coordinator_env, NOW, 'guns', 1, 'j1', state_of=alive) == 0
    assert f"guns's first task: triage its own list (last {old[SID_A]['date']})." in capsys.readouterr().out
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, triage=stamped(1))
    assert sessions.run_grant(tmp_path, coordinator_env, NOW, 'guns', 1, 'j1', state_of=alive) == 0
    assert 'first task' not in capsys.readouterr().out


def test_jobs_and_backlog_top_line(tmp_path, capsys):
    setup_project(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'jobs', **GUNS) == 0
    assert capsys.readouterr().out.splitlines()[0] == FIRST
    assert cli(tmp_path, 'backlog', **GUNS) == 0
    assert capsys.readouterr().out.splitlines()[0] == FIRST
    assert cli(tmp_path, 'jobs', **SHIPS) == 0 and FIRST not in capsys.readouterr().out  # ships holds no job
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    capsys.readouterr()
    assert cli(tmp_path, 'jobs', **GUNS) == 0 and cli(tmp_path, 'backlog', **GUNS) == 0
    assert FIRST not in capsys.readouterr().out


def test_due_sends_and_queues_nothing(tmp_path, capsys):
    paced(tmp_path, grants={SID_A: GRANT}, stamps={})  # no stamp: due
    put_file(tmp_path, SID_A, 'Guns.')
    own_job(tmp_path, SID_A, 'attachments task 5')
    make(tmp_path, SID_A, 'Old idea', 'intake', days=UNTOUCHED_DAYS + 1)
    before = snapshot(tmp_path)
    board(tmp_path, sid=SID_C, pid=102)
    board_json(tmp_path, sid=SID_C, pid=102)
    assert cli(tmp_path, 'jobs', **GUNS) == 0 and cli(tmp_path, 'backlog', **GUNS) == 0
    assert cli(tmp_path, 'triage', **GUNS) == 0 and cli(tmp_path, 'triage', '--hints', **GUNS) == 0
    assert go(tmp_path, entry='j1') == sessions_go.STOP
    assert snapshot(tmp_path) == before


# -- triage: the session's own list ------------------------------------------------------------------------------------

def test_triage_lists_every_open_job_tagged_and_flagged_first(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    make(tmp_path, SID_A, 'Fit the guns', days=2, text='line one\nline two\n\nline three\nline four')
    make(tmp_path, SID_A, 'Old idea', 'intake', days=UNTOUCHED_DAYS + 10)
    make(tmp_path, SID_A, 'Hull paint', days=1)
    flag(tmp_path, 3, 'landed in j9', hours=2)
    put_file(tmp_path, SID_B, 'Ships.')
    make(tmp_path, SID_B, 'Not mine', days=1)
    capsys.readouterr()
    assert cli(tmp_path, 'triage', **GUNS) == 0
    assert capsys.readouterr().out.splitlines() == [
        'To triage first:',
        f'j2 Old idea: untouched {UNTOUCHED_DAYS + 10} days',
        'j3 Hull paint: flagged: landed in j9',
        'Your open jobs:',
        'j1 Fit the guns [build] -- 2 d since last change',
        '  line one',
        '  line two',
        '  line three',
        f'j2 Old idea [intake] -- {UNTOUCHED_DAYS + 10} d since last change',
        'j3 Hull paint [build] -- 2 h since last change',
        'Close: sessions.py triage close j<N>,j<M> --why "<line>" [--done]. Then: sessions.py triage done.']


def test_triage_folded_under_their_job(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    make(tmp_path, SID_A, 'Harbour', days=1)
    make(tmp_path, SID_A, 'Dock lights', days=3, text='Blue ones.')
    link(tmp_path, 2, 1, 'folds')
    capsys.readouterr()
    assert cli(tmp_path, 'triage', **GUNS) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:3] == ['Your open jobs:', 'j1 Harbour [build] -- 24 h since last change',
                         '  folded: j2 Dock lights -- Blue ones.. Separate work? sessions.py job j2 --unfold.']
    assert not any(line.startswith('j2 ') for line in lines)


def test_triage_hints_only_landed_and_repeat(tmp_path, capsys, monkeypatch):
    setup_project(tmp_path, jobs=0)
    folder = repo(tmp_path, monkeypatch)
    commit(folder, 'Fit the guns (j1)', NOW - timedelta(hours=3))
    commit(folder, 'Other work (j7)', NOW - timedelta(hours=2))
    make(tmp_path, SID_A, 'Fit the guns', days=2)
    make(tmp_path, SID_A, 'Hull paint', days=2)
    make(tmp_path, SID_A, 'Paint the hull', days=1)
    link(tmp_path, 3, 2, 'possible_repeat')
    capsys.readouterr()
    assert cli(tmp_path, 'triage', **GUNS) == 0
    plain = capsys.readouterr().out
    assert 'work landed' not in plain and 'possible repeat' not in plain
    assert cli(tmp_path, 'triage', '--hints', **GUNS) == 0
    lines = capsys.readouterr().out.splitlines()
    hints = [line for line in lines if line.startswith('  ')]
    assert len(hints) == 2 and hints[1] == '  possible repeat of j2'
    assert hints[0].startswith('  work landed: ') and 'Fit the guns (j1)' in hints[0] and '3 h ago' in hints[0]
    assert lines[lines.index('j1 Fit the guns [build] -- 2 d since last change') + 1] == hints[0]
    assert lines[lines.index('j3 Paint the hull [build] -- 24 h since last change') + 1] == hints[1]


# -- triage close ------------------------------------------------------------------------------------------------------

def test_triage_close_closes_only_named_own_ids(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    for title in ('Fit the guns', 'Hull paint', 'Old idea', 'Harbour', 'Dock lights'):
        make(tmp_path, SID_A, title, days=1)
    link(tmp_path, 5, 3, 'folds')
    capsys.readouterr()
    assert cli(tmp_path, 'triage', 'close', 'j1,j3', '--why', 'landed in j9', **GUNS) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith('Closed j1 (dropped): Fit the guns.')
    assert out[1].startswith('folded: j5 Dock lights') and out[2] == 'Closed j3 (dropped): Old idea.'
    assert out[3] == 'Closed j5 with j3 (folded): Dock lights.'
    rows = {row['id']: row for row in jobs_of(tmp_path)}
    assert [number for number, row in rows.items() if row['closed_at'] is not None] == [1, 3, 5]
    with sessions._reading(project(tmp_path)) as conn:
        assert store.history(conn, 1)[-1]['note'] == 'triage: landed in j9'
        assert store.history(conn, 3)[-1]['note'] == 'triage: landed in j9'
    assert cli(tmp_path, 'triage', 'close', 'j2', '--why', 'built and shipped', '--done', **GUNS) == 0
    assert jobs_of(tmp_path)[1]['closed_how'] == 'done' and jobs_of(tmp_path)[3]['closed_at'] is None
    assert cli(tmp_path, 'triage', 'close', 'j4', **GUNS) == 2  # a reason, always
    assert cli(tmp_path, 'triage', 'close', '--why', 'x', **GUNS) == 2  # ids, always
    assert cli(tmp_path, 'triage', '--why', 'x', **GUNS) == 2 and cli(tmp_path, 'triage', 'done', '--hints', **GUNS) == 2
    assert jobs_of(tmp_path)[3]['closed_at'] is None


def test_triage_close_refuses_another_sessions_job(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    put_file(tmp_path, SID_B, 'Ships.')
    make(tmp_path, SID_A, 'Fit the guns', days=1)
    make(tmp_path, SID_B, 'Hull paint', days=1)
    make(tmp_path, SID_A, 'Old idea', days=1)
    before = snapshot(tmp_path)
    assert cli(tmp_path, 'triage', 'close', 'j1,j2', '--why', 'not needed', **GUNS) == 2
    assert 'j2 is not an open job of yours' in capsys.readouterr().out
    assert cli(tmp_path, 'triage', 'close', 'j3,j9', '--why', 'not needed', **GUNS) == 2  # no such job
    assert snapshot(tmp_path) == before  # nothing closed, nothing written


def test_triage_close_takes_a_space_after_a_comma(tmp_path, capsys):
    """Task 12 review m2: `j1, j3` is the same list as `j1,j3`; a list with no id at all is still refused."""
    setup_project(tmp_path, jobs=0)
    for title in ('Fit the guns', 'Hull paint', 'Old idea'):
        make(tmp_path, SID_A, title, days=1)
    assert cli(tmp_path, 'triage', 'close', 'j1,', 'j3', '--why', 'not needed', **GUNS) == 0
    assert [row['closed_at'] is not None for row in jobs_of(tmp_path)] == [True, False, True]
    assert cli(tmp_path, 'triage', 'close', ',', '--why', 'not needed', **GUNS) == 2
    assert 'Nothing closed.' in capsys.readouterr().out


def test_triage_close_done_refuses_an_unbuilt_job_among_several(tmp_path, capsys):
    """Task 12 review m4: --done on a job at spec or plan refuses the whole call before any write."""
    setup_project(tmp_path, jobs=0)
    make(tmp_path, SID_A, 'Fit the guns', days=1)
    make(tmp_path, SID_A, 'Hull design', 'spec', days=1)
    make(tmp_path, SID_A, 'Harbour plan', 'plan', days=1)
    before = snapshot(tmp_path)
    for named in ('j1,j2', 'j1,j3'):
        assert cli(tmp_path, 'triage', 'close', named, '--why', 'built', '--done', **GUNS) == 2, named
        assert 'designed, not built, so not done' in capsys.readouterr().out
    assert snapshot(tmp_path) == before  # j1, checked first, not closed either


def test_triage_close_a_named_job_folded_under_another_named_one(tmp_path, capsys):
    """Task 12 review m4: both close, each with its own `triage:` row (the folded one first, so not `closed with`);
    the folded line is still said under its job."""
    setup_project(tmp_path, jobs=0)
    make(tmp_path, SID_A, 'Harbour', days=1)
    make(tmp_path, SID_A, 'Dock lights', days=1, text='Blue ones.')
    link(tmp_path, 2, 1, 'folds')
    capsys.readouterr()
    assert cli(tmp_path, 'triage', 'close', 'j1,j2', '--why', 'not needed', **GUNS) == 0
    assert capsys.readouterr().out.splitlines() == [
        'folded: j2 Dock lights -- Blue ones.. Separate work? sessions.py job j2 --unfold.',
        'Closed j1 (dropped): Harbour.', 'Closed j2 (dropped): Dock lights.',
        'Undo any: sessions.py job j<N> reopen.']
    with sessions._reading(project(tmp_path)) as conn:
        assert [store.history(conn, number)[-1]['note'] for number in (1, 2)] == ['triage: not needed'] * 2
    assert all(row['closed_how'] == 'dropped' for row in jobs_of(tmp_path))


def test_every_job_triage_close_closes_reopens(tmp_path, capsys):
    """Task 12 review I2: its undo line holds for each job it can close: dropped, done, closed with a named job."""
    setup_project(tmp_path, jobs=0)
    for title in ('Fit the guns', 'Hull paint', 'Harbour', 'Dock lights'):
        make(tmp_path, SID_A, title, days=1)
    link(tmp_path, 4, 3, 'folds')
    assert cli(tmp_path, 'triage', 'close', 'j1,j3', '--why', 'not needed', **GUNS) == 0
    assert cli(tmp_path, 'triage', 'close', 'j2', '--why', 'landed', '--done', **GUNS) == 0
    assert [row['closed_how'] for row in jobs_of(tmp_path)] == ['dropped', 'done', 'dropped', 'dropped']
    for number in (1, 2, 4, 3):
        assert cli(tmp_path, 'job', f'j{number}', 'reopen', **GUNS) == 0, number
    assert [row['closed_at'] for row in jobs_of(tmp_path)] == [None] * 4


def test_triage_close_of_a_job_under_a_former_id_reopens(tmp_path, capsys):
    """Task 12 review I2: triage lists and closes a job held under an id the session had before (its own row, as
    session_work folds it in); `job jN reopen` takes it back too, and still for that session only."""
    setup_project(tmp_path, jobs=0)
    put_file(tmp_path, SID_D, 'Guns before a clear.')  # a record row of its own: never merged (store._write_former)
    number = make(tmp_path, SID_D, 'Old guns work', days=1)
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    put_file(tmp_path, SID_B, 'Ships.')
    with sessions._reading(project(tmp_path)) as conn:  # the premise: held under another row than guns' own
        assert store.job(conn, number)['owner'] == store.key_of(conn, SID_D) != store.key_of(conn, SID_A)
    guns, ships = me(tmp_path, sid=SID_A, pid=100), me(tmp_path, sid=SID_B, pid=101)
    capsys.readouterr()
    assert sessions.run_triage(tmp_path, guns, NOW, state_of=alive) == 0
    assert f'j{number} Old guns work [build] -- 24 h since last change' in capsys.readouterr().out
    assert sessions.run_triage(tmp_path, guns, NOW, ['close', f'j{number}'], why='not needed', state_of=alive) == 0
    assert jobs_of(tmp_path)[0]['closed_how'] == 'dropped'
    with pytest.raises(sessions.Refusal, match=f'j{number} is not a job of yours'):  # another session: never
        sessions.run_job(tmp_path, ships, NOW, [f'j{number}', 'reopen'], state_of=alive)
    assert sessions.run_job(tmp_path, guns, NOW, [f'j{number}', 'reopen'], state_of=alive) == 0
    assert jobs_of(tmp_path)[0]['closed_at'] is None


def test_jobs_top_line_reads_through_the_injected_state_of(tmp_path, capsys, monkeypatch):
    """M-T12-2: jobs' Triage first line uses the state_of run_jobs is given, as backlog's does."""
    setup_project(tmp_path)
    passed = []
    monkeypatch.setattr(sessions_triage, 'caller_due', lambda root, env, now, caller, state_of: passed.append(
        state_of) or True)
    capsys.readouterr()
    assert sessions.run_jobs(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, state_of=alive) == 0
    assert passed == [alive] and capsys.readouterr().out.splitlines()[0] == FIRST


def test_backlog_top_line_reads_through_the_injected_state_of(tmp_path, capsys, monkeypatch):
    """Task 12 review m5: backlog's Triage first line uses the state_of run_backlog is given."""
    setup_project(tmp_path)
    passed = []
    monkeypatch.setattr(sessions_triage, 'caller_due', lambda root, env, now, caller, state_of: passed.append(
        state_of) or True)
    capsys.readouterr()
    assert sessions.run_backlog(tmp_path, me(tmp_path, sid=SID_A, pid=100), NOW, None, state_of=alive) == 0
    assert passed == [alive] and capsys.readouterr().out.splitlines()[0] == FIRST


# -- triage done -------------------------------------------------------------------------------------------------------

def test_triage_done_stamps(tmp_path, capsys):
    setup_project(tmp_path, jobs=3)
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    assert read_coordinator(tmp_path)['triage'] == {SID_A: {'date': TODAY, 'at': _stamp(NOW), 'count': 3}}
    following = (NOW + timedelta(days=TRIAGE_DUE_DAYS)).astimezone().date().isoformat()
    assert f'next due {following}' in capsys.readouterr().out
    assert triage_lines(board(tmp_path, sid=SID_C, pid=102)) == []
    assert read_coordinator(tmp_path)['holder'] == SID_C  # the rest of the record is kept


def test_two_sessions_stamping_on_different_days_keep_both(tmp_path):
    setup_project(tmp_path, stamps={**stamped(3, sid=SID_B), SID_A: {'date': '2026-09-01', 'count': 12}})
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 0
    stamps = read_coordinator(tmp_path)['triage']
    assert stamps[SID_B] == stamped(3, sid=SID_B)[SID_B]  # another day's stamp of another session: kept
    assert stamps[SID_A] == {'date': TODAY, 'at': _stamp(NOW), 'count': 1}  # its own: the newest only


def test_triage_done_refuses_an_unregistered_caller(tmp_path, capsys):
    setup_project(tmp_path)
    assert cli(tmp_path, 'triage', 'done', CLAUDE_CODE_SESSION_ID=SID_D, CLAUDE_PID='999') == 2
    assert 'triage' not in read_coordinator(tmp_path)


def test_triage_done_refuses_without_a_coordinator(tmp_path, capsys):
    crew(tmp_path)
    assert cli(tmp_path, 'triage', 'done', **GUNS) == 2


def test_triage_takes_list_close_or_done(tmp_path):
    setup_project(tmp_path)
    assert cli(tmp_path, 'triage', **GUNS) == 0
    assert cli(tmp_path, 'triage', 'now', **GUNS) == 2
    assert sessions_triage.TRIAGE_FIRST == FIRST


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
