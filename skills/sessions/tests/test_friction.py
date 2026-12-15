"""j478 task 13 (spec F3, F4, F5, F7): every retitle keeps the old title in history; `job jN reopen --keep-current`
reopens without making it current (a `next` job refused); a former-id job reopens not current; close-ask on a closed
session says so and names the ask command; a park or pause stamp not today prints its date. Temp project only,
injected now."""
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, alive, jobs_of, me, project, put_file
from sessions_base import UNTOUCHED_DAYS, _stamp
from test_auto_close import scene
from test_board_json import closed_session
from test_budget import DAY, paced, role
from test_park import out_of, park, setting
from job_helpers import crewed, database, history, made, setup_project, tags  # noqa: F401 -- a fixture


def job(root, words, sid=SID_A, pid=100, **options):
    return sessions.run_job(root, me(root, sid=sid, pid=pid), NOW, words, state_of=alive, **options)


def make(root, sid, title, current=False, stage='build'):
    with sessions._writing(project(root)) as conn:
        return store.new_job(conn, store.key_of(conn, sid), title, stage, _stamp(NOW - timedelta(days=1)), 'command',
                             current)


def close(root, number, how='done'):
    with sessions._writing(project(root)) as conn:
        store.close_job(conn, number, how, _stamp(NOW - timedelta(hours=1)), 'session')


def by_id(root):
    return {row['id']: row for row in jobs_of(root)}


def local_text(moment):
    """The expected text, worked out here: HH:MM on NOW's local day, else YYYY-MM-DD HH:MM (local)."""
    local = moment.astimezone()
    return local.strftime('%H:%M' if local.date() == NOW.astimezone().date() else '%Y-%m-%d %H:%M')


# -- F3: retitles keep the old title ---------------------------------------------------------------------------------

def test_job_title_writes_old_title(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    number = make(tmp_path, SID_A, 'Dock lights')
    assert job(tmp_path, [f'j{number}'], title='Dock lamps') == 0
    assert capsys.readouterr().out.endswith(f'j{number} is called Dock lamps.\n')
    assert by_id(tmp_path)[number]['title'] == 'Dock lamps'
    assert history(tmp_path, number)[-1] == ('build', 'session', 'retitled from "Dock lights"')


def test_retitle_restarts_untouched_clock(crewed):  # noqa: F811 -- the fixture imported above
    number = made(crewed, SID_B, 'Dock lights')
    assert number in tags(crewed)  # the premise: past UNTOUCHED_DAYS, tagged
    assert sessions.run_job(crewed, me(crewed, sid=SID_B, pid=101), NOW, [f'j{number}'],
                            title='Dock lamps', state_of=alive) == 0
    assert number not in tags(crewed)  # a retitle is an edit: the clock starts again at NOW
    assert number in tags(crewed, now=NOW + timedelta(days=UNTOUCHED_DAYS + 1))


def test_name_untitled_writes_retitle_history(tmp_path):
    setup_project(tmp_path, jobs=0)
    number = make(tmp_path, SID_A, 'untitled (brainstorming)', current=True, stage='spec')
    assert sessions.run_status(tmp_path, me(tmp_path), NOW, 'Fit the gun', None, None, state_of=alive) == 0
    assert by_id(tmp_path)[number]['title'] == 'Fit the gun'
    assert history(tmp_path, number)[-1] == ('spec', 'session', 'retitled from "untitled (brainstorming)"')


# -- F7: reopen --keep-current; a former id's job reopens not current -------------------------------------------------

def test_reopen_keep_current(tmp_path, capsys):
    setup_project(tmp_path, jobs=0)
    working = make(tmp_path, SID_A, 'Fit the gun', current=True)
    closed = make(tmp_path, SID_A, 'Paint the hull')
    close(tmp_path, closed)
    capsys.readouterr()
    assert job(tmp_path, [f'j{closed}', 'reopen'], keep_current=True) == 0
    assert capsys.readouterr().out.splitlines()[0] == f'Reopened j{closed} at build, not made current: Paint the hull.'
    rows = by_id(tmp_path)
    assert rows[closed]['closed_at'] is None and not rows[closed]['current']
    assert rows[working]['current'] and rows[working]['set_aside'] is None


def test_reopen_keep_current_refused_for_next_origin(tmp_path):
    setup_project(tmp_path, jobs=0)
    with sessions._writing(project(tmp_path)) as conn:
        _, (listed,), _, _ = store.set_next_list(conn, store.key_of(conn, SID_A), [(None, 'Rig the mast')],
                                                 _stamp(NOW - timedelta(days=1)), 'session')
    close(tmp_path, listed, 'dropped')
    assert by_id(tmp_path)[listed]['origin'] == 'next'  # the premise
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=rf'j{listed} came from your next list: the next status write would '
                                               rf'drop it again\. Reopen it without --keep-current, or list it: '
                                               rf'sessions\.py status --next j{listed}\.'):
        job(tmp_path, [f'j{listed}', 'reopen'], keep_current=True)
    assert database(tmp_path) == before  # refused before any write


def test_keep_current_goes_only_with_reopen(tmp_path):
    setup_project(tmp_path, jobs=0)
    number = make(tmp_path, SID_A, 'Fit the gun', current=True)
    before = database(tmp_path)
    with pytest.raises(sessions.Refusal, match=r'--keep-current goes with reopen: job j<id> reopen --keep-current\.'):
        job(tmp_path, [f'j{number}', 'done'], keep_current=True)
    assert database(tmp_path) == before


def test_reopen_under_a_former_id_never_makes_two_current(tmp_path, capsys):
    """Ledger M-T12-3: a job held under a row of an id the session had before reopens open, not current: the session's
    own row keeps its one current job."""
    setup_project(tmp_path, jobs=0)
    put_file(tmp_path, SID_D, 'Guns before a clear.')
    old = make(tmp_path, SID_D, 'Old guns work', current=True)
    close(tmp_path, old)
    put_file(tmp_path, SID_A, 'Guns.', formerIds=[SID_D])
    working = make(tmp_path, SID_A, 'Fit the gun', current=True)
    capsys.readouterr()
    assert job(tmp_path, [f'j{old}', 'reopen']) == 0
    assert capsys.readouterr().out.splitlines()[0] == (f'Reopened j{old} at build, under a former id of yours, not '
                                                       'made current: Old guns work.')
    rows = by_id(tmp_path)
    assert rows[old]['closed_at'] is None
    assert [number for number, row in rows.items() if row['current']] == [working]


# -- F5: close-ask on a closed session --------------------------------------------------------------------------------

def test_close_ask_closed_session_message(tmp_path):
    scene(tmp_path)
    closed_session(tmp_path, asks=[{'id': 3, 'run': '', 'why': 'Close UI?', 'at': _stamp(NOW)}], askLast=3)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_close_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'UI', state_of=alive)
    assert str(refused.value) == ('UI is closed: nothing to close. A close ask on record: sessions.py ask --for UI '
                                  '--done a3.')


def test_close_ask_closed_session_without_asks(tmp_path):
    scene(tmp_path)
    closed_session(tmp_path)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_close_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'UI', state_of=alive)
    assert str(refused.value) == 'UI is closed: nothing to close.'


# -- F4: a park or pause stamp not today shows its date ---------------------------------------------------------------

def test_when_text_today_and_another_day():
    from sessions_when import when_text  # the module this task adds
    assert when_text(_stamp(NOW), NOW) == NOW.astimezone().strftime('%H:%M')
    later = NOW + timedelta(days=2)
    assert when_text(_stamp(later), NOW) == later.astimezone().strftime('%Y-%m-%d %H:%M')
    assert when_text('not a stamp', NOW) == '?'


def test_park_until_other_day_shows_date(tmp_path, capsys):
    setting(tmp_path)
    until = NOW + timedelta(days=2)
    assert park(tmp_path, 'guns', 'away', until=_stamp(until)) == 0
    assert out_of(capsys)[-1].endswith(f"`park guns --off` or {until.astimezone():%Y-%m-%d %H:%M}.")
    park(tmp_path)
    assert out_of(capsys) == [f'guns: by coordinator since {local_text(NOW)}, until '
                              f'{until.astimezone():%Y-%m-%d %H:%M}: away']


def test_pause_until_other_day_shows_date(tmp_path, capsys):
    until = NOW + timedelta(days=2)
    paced(tmp_path, day=DAY)
    assert sessions.run_day(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'pause', state_of=alive,
                            until=_stamp(until), reason='away') == 0
    assert capsys.readouterr().out.startswith(f'Day paused until {until.astimezone():%Y-%m-%d %H:%M}: away.')
    assert role(tmp_path).day.paused_until == _stamp(until)  # stored exactly
    assert sessions.run_go(tmp_path, me(tmp_path), NOW, 'attachments task 5', None, state_of=alive) == sessions.STOP
    assert capsys.readouterr().out.startswith(f'Paused until {until.astimezone():%Y-%m-%d %H:%M} (away): ')


# -- task 13 review: m2 local midnight, m3 close asks only, m4 same title --------------------------------------------

def test_when_text_local_midnight_boundary_in_a_fixed_zone():
    """Literal expectations in a fixed UTC+2 zone: 23:59 yesterday shows its date at 00:01 today; today's does not."""
    from sessions_when import when_text
    zone = timezone(timedelta(hours=2))
    now = datetime(2026, 10, 6, 22, 1, tzinfo=timezone.utc)  # 2026-10-07 00:01 in the zone
    assert when_text('2026-10-06T21:59:00Z', now, zone) == '2026-10-06 23:59'
    assert when_text('2026-10-06T22:30:00Z', now, zone) == '00:30'
    assert when_text('2026-10-07T21:59:00Z', now, zone) == '23:59'  # the zone's same day, past UTC midnight
    assert when_text('2026-10-07T22:00:00Z', now, zone) == '2026-10-08 00:00'


def test_close_ask_names_only_a_close_ask(tmp_path):
    scene(tmp_path)
    closed_session(tmp_path, asks=[{'id': 2, 'run': '', 'why': 'Zoom level?', 'at': _stamp(NOW)}], askLast=2)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_close_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'UI', state_of=alive)
    assert str(refused.value) == 'UI is closed: nothing to close.'  # a question on its card is no close ask


def test_close_ask_names_each_close_ask_and_no_other(tmp_path):
    scene(tmp_path)
    closed_session(tmp_path, asks=[{'id': 2, 'run': '', 'why': 'Zoom level?', 'at': _stamp(NOW)},
                                   {'id': 3, 'run': '', 'why': 'Close UI?', 'at': _stamp(NOW)},
                                   {'id': 4, 'run': '', 'why': 'UI tab closing: ok?', 'at': _stamp(NOW)}], askLast=4)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_close_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'UI', state_of=alive)
    assert str(refused.value) == ('UI is closed: nothing to close. A close ask on record: sessions.py ask --for UI '
                                  '--done a3. A close ask on record: sessions.py ask --for UI --done a4.')


def test_close_ask_by_its_run_text_and_never_a_pull_request_close(tmp_path):
    """Ledger M-T13-4, M-T13-6: a command closing the tab is a close ask; `gh pr close`, `gh issue close` and a
    question about something closed are not."""
    scene(tmp_path)
    closed_session(tmp_path, asks=[{'id': 2, 'run': 'gh pr close 12', 'why': 'Merge done?', 'at': _stamp(NOW)},
                                   {'id': 3, 'run': 'gh issue close 7', 'why': 'Is the issue closed?',
                                    'at': _stamp(NOW)},
                                   {'id': 4, 'run': 'close this tab', 'why': 'Done here?', 'at': _stamp(NOW)},
                                   {'id': 5, 'run': '', 'why': 'OK to close UI?', 'at': _stamp(NOW)},
                                   {'id': 6, 'run': '', 'why': 'Can I close the UI session?', 'at': _stamp(NOW)},
                                   {'id': 7, 'run': '', 'why': 'Shall I close the idle UI tab?', 'at': _stamp(NOW)}],
                   askLast=7)
    with pytest.raises(sessions.Refusal) as refused:
        sessions.run_close_ask(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, 'UI', state_of=alive)
    assert str(refused.value) == 'UI is closed: nothing to close. ' + ' '.join(
        f'A close ask on record: sessions.py ask --for UI --done a{number}.' for number in (4, 5, 6, 7))


def test_same_title_writes_nothing(crewed, capsys):  # noqa: F811 -- the fixture imported above
    """m4: `job --title` with the title it has: no history row, the untouched clock not restarted."""
    number = made(crewed, SID_B, 'Dock lights')
    before = database(crewed)
    capsys.readouterr()
    assert sessions.run_job(crewed, me(crewed, sid=SID_B, pid=101), NOW, [f'j{number}'], title='Dock lights',
                            state_of=alive) == 0
    assert capsys.readouterr().out.endswith(f'j{number} is already called Dock lights: nothing changed.\n')
    assert database(crewed) == before and number in tags(crewed)
