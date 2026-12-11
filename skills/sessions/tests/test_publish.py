"""Tests for `board --publish`: the board page and its data, written as the coordinator mod writes them, for a machine
where the mod cannot load (CIDE #7: a Team plan's policy blocks every marketplace)."""
import json
from datetime import timedelta

import pytest

import board_contract
import sessions
import sessions_publish as publish
from helpers import NOW, SID_C, START, alive, cli, coordinated, coordinator_file, crew, me, project

TERRAIN = {'CLAUDE_CODE_SESSION_ID': SID_C, 'CLAUDE_PID': '102'}


def coordinated_crew(root):
    """guns, ships and terrain running here; terrain (process 102) is the coordinator."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102)


def page(tmp_path, monkeypatch, app='A'):
    """The page files as the install puts them beside sessions.py."""
    folder = tmp_path / 'page'
    folder.mkdir(exist_ok=True)
    for name, text in (('index.html', '<html>'), ('style.css', 'body {}'), ('app.js', app)):
        (folder / name).write_text(text, encoding='utf-8')
    monkeypatch.setattr(publish, 'page_folder', lambda: folder)
    return folder


def dashboard(tmp_path):
    return project(tmp_path) / '.claude' / 'session-roles' / 'dashboard'


def read_data(tmp_path):
    text = (dashboard(tmp_path) / 'board-data.js').read_text(encoding='utf-8')
    assert text.startswith('window.__BOARD__ = ') and text.endswith(';\n')
    return json.loads(text[len('window.__BOARD__ = '):-2])


def run(tmp_path, **options):
    return publish.run_publish(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, state_of=alive, **options)


@pytest.fixture(autouse=True)
def token_starts(monkeypatch):
    """The loop's hourly token scan, recorded and never started for real: (root, minutes) each call."""
    starts = []

    def start(root, minutes):
        starts.append((root, minutes))
        return True

    monkeypatch.setattr(publish, 'start_detached_update', start)
    return starts


def ticking(minutes_each=2):
    """A clock moving on `minutes_each` at every call."""
    calls = []

    def clock():
        calls.append(None)
        return NOW + timedelta(minutes=minutes_each * len(calls))
    return clock


def stop_after(count):
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) > count:
            raise KeyboardInterrupt
    return sleep


def test_publish_writes_the_page_and_the_boards_data_as_the_mod_does(tmp_path, monkeypatch, capsys):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    assert run(tmp_path) == 0
    assert sorted(path.name for path in dashboard(tmp_path).iterdir()) == ['app.js', 'board-data.js', 'index.html',
                                                                           'style.css']
    data = read_data(tmp_path)
    assert board_contract.problems(data, ('ref', 'DashboardData'), board_contract.board_types()) == []
    assert data['error'] is None and data['board']['projectName'] == 'Acme'
    assert (data['mod']['writtenAt'], data['mod']['nextTickAt']) == ('2026-10-06T20:00:00Z', '2026-10-06T20:02:00Z')
    assert 'board-data.js' in capsys.readouterr().out


def test_page_files_are_written_only_when_they_differ(tmp_path, monkeypatch):
    folder = page(tmp_path, monkeypatch)
    target = dashboard(tmp_path)
    assert publish.copy_page(folder, target) == ['index.html', 'style.css', 'app.js']
    assert publish.copy_page(folder, target) == []
    (folder / 'app.js').write_text('B', encoding='utf-8')
    assert publish.copy_page(folder, target) == ['app.js']
    assert (target / 'app.js').read_text(encoding='utf-8') == 'B'


def test_a_board_that_cannot_be_read_lands_in_error_with_no_board(tmp_path, monkeypatch):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)

    def refuse(*args, **kwargs):
        raise sessions.Refusal('the records cannot be read')

    monkeypatch.setattr(publish, 'board_data', refuse)
    assert run(tmp_path) == 0
    data = read_data(tmp_path)
    assert (data['board'], data['error']) == (None, 'the records cannot be read')
    assert board_contract.problems(data, ('ref', 'DashboardData'), board_contract.board_types()) == []


def test_the_data_script_cannot_close_its_script_tag():
    assert publish.data_script('__BOARD__', {'x': 'a</script>b'}) == 'window.__BOARD__ = {"x": "a<\\/script>b"};\n'


def test_loop_writes_again_every_two_minutes_until_stopped(tmp_path, monkeypatch):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            raise KeyboardInterrupt

    assert run(tmp_path, loop=True, sleep=sleep, clock=lambda: NOW + timedelta(minutes=2)) == 0
    assert waits == [120, 120]
    assert read_data(tmp_path)['mod']['writtenAt'] == '2026-10-06T20:02:00Z'


def test_loop_starts_the_token_scan_once_an_hour(tmp_path, monkeypatch, token_starts):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    assert run(tmp_path, loop=True, sleep=stop_after(30), clock=ticking()) == 0  # 30 writes, 2 to 60 min
    assert token_starts == [(tmp_path, 60)]
    token_starts.clear()
    assert run(tmp_path, loop=True, sleep=stop_after(31), clock=ticking()) == 0  # 2 to 62 min
    assert token_starts == [(tmp_path, 60), (tmp_path, 60)]


def test_once_publish_starts_no_token_scan(tmp_path, monkeypatch, token_starts):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    assert run(tmp_path) == 0
    assert token_starts == []


@pytest.mark.parametrize('failure', ['returns False', 'raises'])
def test_a_token_scan_that_cannot_start_never_stops_the_board(tmp_path, monkeypatch, capsys, failure):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)

    def start(root, minutes):
        if failure == 'raises':
            raise OSError('no process')
        return False

    monkeypatch.setattr(publish, 'start_detached_update', start)
    assert run(tmp_path, loop=True, sleep=stop_after(2), clock=ticking()) == 0
    assert read_data(tmp_path)['mod']['writtenAt'] == '2026-10-06T20:04:00Z'
    said = [line for line in capsys.readouterr().out.splitlines() if 'tokens:' in line]
    expected = ('  tokens: the token scan could not start: no process' if failure == 'raises'
                else '  tokens: the token scan could not start.')
    assert said == [expected]  # one line for the one failed start; the board's own lines unchanged


def test_publish_without_the_installed_page_says_how_to_get_it(tmp_path, monkeypatch):
    coordinated_crew(tmp_path)
    monkeypatch.setattr(publish, 'page_folder', lambda: tmp_path / 'nowhere')
    with pytest.raises(sessions.Refusal, match='board page is not installed'):
        run(tmp_path)
    assert not (dashboard(tmp_path) / 'board-data.js').exists()


def test_the_command_line_takes_publish_and_loop_only_with_it(tmp_path, monkeypatch, capsys):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    assert cli(tmp_path, 'board', '--publish', **TERRAIN) == 0
    assert read_data(tmp_path)['board'] is not None
    assert cli(tmp_path, 'board', '--loop', **TERRAIN) == 2
    assert '--loop goes with --publish' in capsys.readouterr().out


def failing_ticks(monkeypatch, failing):
    """`_publish` raising OSError at the calls numbered in `failing` (1 = the foreground write); the calls made."""
    real = publish._publish
    calls = []

    def flaky(*args, **kwargs):
        calls.append(None)
        if len(calls) in failing:
            raise OSError('board-data.js is held by another program')
        return real(*args, **kwargs)

    monkeypatch.setattr(publish, '_publish', flaky)
    return calls


def test_an_unexpected_error_in_the_loop_is_said_and_the_loop_carries_on(tmp_path, monkeypatch, capsys):
    # F10: one held file at one tick ended the background loop; the page went stale and nothing said why
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    calls = failing_ticks(monkeypatch, {2})
    waits = []
    sleep = stop_after(3)
    assert run(tmp_path, loop=True, sleep=lambda seconds: waits.append(seconds) or sleep(seconds), clock=ticking()) == 0
    assert len(calls) == 4  # the foreground write, then three ticks
    assert waits[:3] == [120, 240, 120]  # backed off after the failed tick, back to two minutes after a good one
    said = [line for line in capsys.readouterr().out.splitlines() if 'board:' in line]
    assert said == ['  board: board-data.js is held by another program', '  board: readable again.']


def test_errors_running_back_off_to_a_cap_and_are_said_once(tmp_path, monkeypatch, capsys):
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    failing_ticks(monkeypatch, set(range(2, 20)))
    waits = []
    sleep = stop_after(7)
    assert run(tmp_path, loop=True, sleep=lambda seconds: waits.append(seconds) or sleep(seconds), clock=ticking()) == 0
    cap = publish.BACKOFF_MOST.total_seconds()
    assert waits[:7] == [120, 240, 480, 960, min(1920, cap), cap, cap]
    assert sum('held by another program' in line for line in capsys.readouterr().out.splitlines()) == 1


def test_fifty_failed_ticks_running_leave_the_loop_running_at_the_cap(tmp_path, monkeypatch):
    # I1: TICK * 2 ** failures overflowed a timedelta at the 40th failure in a row and ended the loop
    coordinated_crew(tmp_path)
    page(tmp_path, monkeypatch)
    failing_ticks(monkeypatch, set(range(2, 70)))
    waits = []
    sleep = stop_after(50)
    assert run(tmp_path, loop=True, sleep=lambda seconds: waits.append(seconds) or sleep(seconds), clock=ticking()) == 0
    cap = publish.BACKOFF_MOST.total_seconds()
    assert len(waits) == 51 and set(waits[5:]) == {cap}


def test_publish_help_names_the_board_page_and_where_it_shows(capsys):
    # j387 2b (R6): the help text carries the board sentence; the page is never rebuilt elsewhere.
    with pytest.raises(SystemExit):
        sessions.build_parser().parse_args(['board', '-h'])
    shown = ''.join(capsys.readouterr().out.split())  # argparse wraps at hyphens too
    assert ''.join(("Board = <project>/.claude/session-roles/dashboard/index.html (workspace style: the folder's), written by "
            "the coordinator; VS Code shows it in Sinter's side bar, elsewhere open it in a browser; never build "
            "another.").split()) in shown
