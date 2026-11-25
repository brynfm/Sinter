"""j189: a run ask for `gh issue close N` clears itself once GitHub shows #N closed. gh and git are stubbed: no test
calls the real gh or the network."""
import json
import subprocess
from datetime import timedelta

import pytest

import sessions
import sessions_gh_closed as closed
from helpers import NOW, SID_A, SID_B, SID_C, cli, coordinated, coordinator_file, crew, me, project, read_file, START

CLOSE = 'gh issue close 44 --repo o/n --comment "Done in abc123."'
WHY = 'closing needs the user'


class StubGh:
    """gh as a function of its arguments: `states` maps the issue number to the state it prints (None: failure)."""

    def __init__(self, **states):
        self.states = {int(name[1:]): state for name, state in states.items()}
        self.calls = []

    def __call__(self, arguments):
        self.calls.append(arguments)
        assert arguments[:2] == ['issue', 'view'] and arguments[3:5] == ['--repo', arguments[4]]
        return self.states.get(int(arguments[2]))


@pytest.fixture
def root(tmp_path):
    crew(tmp_path)  # guns (SID_A, 100), ships (SID_B, 101), terrain (SID_C, 102)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return tmp_path


def ask(root, sid, pid, run):
    return sessions.run_ask(root, me(root, sid=sid, pid=pid), NOW, run, WHY, None)


def asks(root, sid):
    return [item['run'] for item in read_file(root, sid=sid).get('asks', [])]


def clear(root, gh, now=NOW, origin=None, note=None, **options):
    return closed.clear_closed_issue_asks(root, me(root), now, gh=gh, origin=origin, note=note, **options)


class Clock:
    """A monotonic clock the stubs move: gh and git cost it what a slow GitHub would."""

    def __init__(self):
        self.at = 0.0

    def __call__(self):
        return self.at


# -- what is a close ask --------------------------------------------------------------------------

@pytest.mark.parametrize('command, expected', [
    ('gh issue close 44', (44, None)),
    ('gh issue close 44 --repo o/n', (44, 'o/n')),
    ('gh issue close 44 -R o/n -c "Done."', (44, 'o/n')),
    ('gh issue close 44 --comment "it is done, ok" --repo=o/n', (44, 'o/n')),
    ('gh issue close 7 --comment=fixed', (7, None)),
    ('"C:\\Program Files\\GitHub CLI\\gh.exe" issue close 12', (12, None)),
    ('& "C:\\Users\\x\\AppData\\gh.exe" issue close 37 --repo o/n --comment "Fixed; see abc."', (37, 'o/n')),
    ("& 'C:\\tools\\gh' issue close 37 -R o/n", (37, 'o/n')),
    ('&"C:\\tools\\gh.exe" issue close 38', (38, None)),
    ("gh issue close 9 -c 'a; b | c & d > e $(x) `y`'", (9, None)),
    ('gh issue close 9 -c "a; b | c & d > e < f"', (9, None)),
    ("gh issue close 9 -c \"it's $5 done\"", (9, None)),
    ('/usr/local/bin/gh issue close 5', (5, None)),
])
def test_a_close_command_is_read(command, expected):
    assert closed.parse_close(command) == expected


@pytest.mark.parametrize('command', [
    'gh issue comment 44 --body x', 'gh pr close 44', 'gh issue close', 'gh issue close x', 'gh issue close 0',
    'gh issue close -44', 'gh issue close 44 --reason completed', 'gh issue close 44 && git push',
    'gh issue close 44 ; rm x', 'gh issue close 44 --repo notarepo', 'gh issue close 44 --repo', 'gh issue close 44 -c',
    'echo gh issue close 44', 'ghx issue close 44', 'gh issue reopen 44', 'git push origin main',
    'gh issue close 44 --comment "unbalanced', 'gh issue close 44 --repo o/n/extra',
    # I2: shell metacharacters glued into an unquoted value, or a command carried by quotes or a new line
    'gh issue close 1 -c x;reboot', 'gh issue close 1 -c x|calc', 'gh issue close 1 --comment x&&reboot',
    'gh issue close 1 -c x>f', 'gh issue close 1 -c x<f', 'gh issue close 1 -c `calc`', 'gh issue close 1 -c $(calc)',
    'gh issue close 5 -c done;git push --force', 'gh issue close 1 -c "a `calc` b"', 'gh issue close 1 -c "a $(calc) b"',
    'gh issue close 1\ngit push --force', 'gh issue close 1\r\nrm x', 'gh issue close 1 -c "a\nb"',
    'gh issue close 1 -c x & calc', 'gh issue close 1 | cat', 'gh issue close 1 > out.txt', 'gh issue close 1 &',
    '& gh issue close 1 ; calc', '& gh issue close 1 -c x;calc', 'gh issue close 1 `calc`', 'gh issue close 1 $(calc)',
])
def test_any_other_command_is_no_close_ask(command):
    assert closed.parse_close(command) is None


@pytest.mark.parametrize('url, repo', [
    ('https://github.com/o/n.git', 'o/n'), ('https://github.com/o/n', 'o/n'), ('git@github.com:o/n.git', 'o/n'),
    ('ssh://git@github.com/o/n.git\n', 'o/n'), ('https://github.com/o/n.js.git', 'o/n.js'),
    ('https://gitlab.com/o/n.git', None), ('', None),
    # M1: the host is exactly github.com
    ('https://notgithub.com/a/b', None), ('https://github.com.evil/a/b', None), ('git@notgithub.com:a/b.git', None),
    ('https://evil.com/github.com/a/b', None), ('ssh://git@github.com.evil/a/b', None),
    ('git@github.com.evil:a/b', None), ('https://user@github.com/a/b.git', 'a/b'), ('http://github.com/a/b', 'a/b'),
])
def test_the_origin_remote_gives_owner_and_name(url, repo):
    assert closed.parse_origin(url) == repo


# -- clearing ---------------------------------------------------------------------------------------

def test_a_closed_issue_clears_every_copy_of_its_ask(root):
    ask(root, SID_A, 100, CLOSE)
    ask(root, SID_B, 101, CLOSE)
    ask(root, SID_B, 101, 'git push origin main')
    gh = StubGh(n44='CLOSED')
    assert clear(root, gh) == ['guns a1, ships a2 (#44 closed)']
    assert gh.calls == [['issue', 'view', '44', '--repo', 'o/n', '--json', 'state', '--jq', '.state']]
    assert asks(root, SID_A) == [] and asks(root, SID_B) == ['git push origin main']


def test_an_open_issue_keeps_its_ask(root):
    ask(root, SID_A, 100, CLOSE)
    assert clear(root, StubGh(n44='OPEN')) == []
    assert asks(root, SID_A) == [CLOSE]


@pytest.mark.parametrize('state', [None, '', 'closed', 'CLOSED\nand more'])
def test_a_failed_or_odd_read_keeps_the_ask(root, state):
    ask(root, SID_A, 100, CLOSE)
    assert clear(root, StubGh(n44=state)) == []
    assert asks(root, SID_A) == [CLOSE]


def test_no_gh_on_the_machine_keeps_the_ask(root, monkeypatch):
    ask(root, SID_A, 100, CLOSE)
    monkeypatch.setattr(closed, 'gh_path', lambda env: None)
    assert closed.clear_closed_issue_asks(root, me(root), NOW) == []
    assert asks(root, SID_A) == [CLOSE]


@pytest.mark.parametrize('failure', [subprocess.TimeoutExpired('gh', 10), OSError('no'),
                                     subprocess.CalledProcessError(1, 'gh')])
def test_a_gh_that_fails_or_times_out_reads_as_nothing(failure, monkeypatch):
    monkeypatch.setattr(closed, 'gh_path', lambda env: 'gh')

    def run(*arguments, **options):
        assert options['timeout'] == closed.GH_SECONDS
        raise failure
    monkeypatch.setattr(closed.subprocess, 'run', run)
    assert closed._run_gh({})(['issue', 'view', '1']) is None


def test_a_gh_exit_code_reads_as_nothing(monkeypatch):
    monkeypatch.setattr(closed, 'gh_path', lambda env: 'gh')
    monkeypatch.setattr(closed.subprocess, 'run', lambda *a, **o: subprocess.CompletedProcess(a, 1, 'CLOSED\n', 'err'))
    assert closed._run_gh({})(['issue', 'view', '1']) is None
    monkeypatch.setattr(closed.subprocess, 'run', lambda *a, **o: subprocess.CompletedProcess(a, 0, 'CLOSED\n', ''))
    assert closed._run_gh({})(['issue', 'view', '1']) == 'CLOSED'


def test_other_commands_and_other_questions_are_never_touched(root):
    commands = ['gh issue comment 44 --body x', 'gh pr close 44', 'gh issue close 44 --reason completed',
                'git push origin main']
    for command in commands:
        ask(root, SID_A, 100, command)
    sessions.run_ask(root, me(root, sid=SID_B, pid=101), NOW, None, 'Which one?', None)
    gh = StubGh(n44='CLOSED')
    assert clear(root, gh) == [] and gh.calls == []
    assert asks(root, SID_A) == commands and asks(root, SID_B) == ['']


def test_a_powershell_command_matches(root):
    command = '& "C:\\Users\\x\\AppData\\Local\\Microsoft\\WinGet\\gh.exe" issue close 37 --repo o/n --comment "Fixed."'
    ask(root, SID_A, 100, command)
    assert clear(root, StubGh(n37='CLOSED')) == ['guns a1 (#37 closed)']
    assert asks(root, SID_A) == []


def test_the_repository_comes_from_the_origin_remote_when_the_command_names_none(root):
    ask(root, SID_A, 100, 'gh issue close 44')
    gh = StubGh(n44='CLOSED')
    assert clear(root, gh, origin=lambda folder: 'git@github.com:acme/widgets.git') == ['guns a1 (#44 closed)']
    assert gh.calls[0][3:5] == ['--repo', 'acme/widgets']


@pytest.mark.parametrize('url', [None, 'https://example.com/o/n.git'])
def test_no_known_repository_skips_the_ask(root, url):
    ask(root, SID_A, 100, 'gh issue close 44')
    gh, said = StubGh(n44='CLOSED'), []
    assert clear(root, gh, origin=lambda folder: url, note=said.append) == [] and gh.calls == []
    assert asks(root, SID_A) == ['gh issue close 44'] and said == ['#44: no repository known']


# -- the bound and the cache ---------------------------------------------------------------------------

def test_a_second_read_waits_for_the_recheck_time(root):
    ask(root, SID_A, 100, CLOSE)
    gh = StubGh(n44='OPEN')
    clear(root, gh)
    clear(root, gh, now=NOW + timedelta(minutes=closed.RECHECK_MINUTES - 1))
    assert len(gh.calls) == 1
    gh.states[44] = 'CLOSED'
    assert clear(root, gh, now=NOW + timedelta(minutes=closed.RECHECK_MINUTES)) == ['guns a1 (#44 closed)']
    assert len(gh.calls) == 2


def test_a_failed_read_waits_too(root):
    ask(root, SID_A, 100, CLOSE)
    gh = StubGh(n44=None)
    clear(root, gh)
    clear(root, gh, now=NOW + timedelta(minutes=1))
    assert len(gh.calls) == 1


def test_an_unreadable_cache_counts_as_empty(root):
    ask(root, SID_A, 100, CLOSE)
    cache = project(root) / '.claude' / 'session-roles' / closed.CACHE_FILE
    cache.write_text('{not json', encoding='utf-8')
    assert clear(root, StubGh(n44='CLOSED')) == ['guns a1 (#44 closed)']
    cache.write_text('[1, 2]', encoding='utf-8')
    assert closed._read_cache(project(root)) == {}
    ask(root, SID_A, 100, CLOSE)
    assert clear(root, StubGh(n44='OPEN')) == []
    assert json.loads(cache.read_text(encoding='utf-8')) == {'o/n#44': NOW.isoformat()}


def test_the_cache_file_is_no_session_file(root):
    ask(root, SID_A, 100, CLOSE)
    before = sorted(sessions.load_session_files(project(root)))
    clear(root, StubGh(n44='OPEN'))
    assert (project(root) / '.claude' / 'session-roles' / closed.CACHE_FILE).is_file()
    assert sorted(sessions.load_session_files(project(root))) == before


def test_no_more_than_the_most_checks_a_call(root, monkeypatch):
    monkeypatch.setattr(closed, 'MAX_CHECKS', 2)
    for number in (1, 2, 3):
        ask(root, SID_A, 100, f'gh issue close {number} --repo o/n')
    gh = StubGh(n1='OPEN', n2='OPEN', n3='CLOSED')
    said = []
    assert clear(root, gh, note=said.append) == [] and len(gh.calls) == 2
    assert said[-1] == 'o/n#3: left for the next time'
    assert clear(root, gh, now=NOW + timedelta(minutes=1)) == ['guns a3 (#3 closed)']  # the first two wait; the third goes
    assert len(gh.calls) == 3


def test_the_constants_are_whole_numbers_of_the_one_source():
    assert closed.MAX_CHECKS == 5 and closed.RECHECK_MINUTES == 15
    assert closed.GH_SECONDS == 8 and closed.TOTAL_SECONDS == 20  # worst case well under the mod's 60 s board timeout


def test_each_issue_is_stamped_before_its_gh_call_so_a_killed_run_backs_off(root):
    for number in (1, 2, 3):
        ask(root, SID_A, 100, f'gh issue close {number} --repo o/n')
    cache = project(root) / '.claude' / 'session-roles' / closed.CACHE_FILE

    def killed(arguments):
        if arguments[2] == '2':
            assert json.loads(cache.read_text(encoding='utf-8')) == {'o/n#1': NOW.isoformat(), 'o/n#2': NOW.isoformat()}
            raise KeyboardInterrupt  # the mod's timeout kills the process here
        return 'OPEN'
    with pytest.raises(KeyboardInterrupt):
        clear(root, killed)
    assert set(json.loads(cache.read_text(encoding='utf-8'))) == {'o/n#1', 'o/n#2'}
    gh = StubGh(n1='OPEN', n2='OPEN', n3='OPEN')
    clear(root, gh, now=NOW + timedelta(minutes=1))
    assert [call[2] for call in gh.calls] == ['3']  # the run killed on #2 does not hang on it again


def test_the_total_time_budget_stops_further_gh_calls(root):
    for number in (1, 2, 3, 4, 5):
        ask(root, SID_A, 100, f'gh issue close {number} --repo o/n')
    clock, calls, said = Clock(), [], []

    def slow(arguments):
        calls.append(arguments[2])
        clock.at += closed.GH_SECONDS
        return None
    assert clear(root, slow, note=said.append, clock=clock) == []
    assert calls == ['1', '2', '3']  # 8, 16, 24 s: the fourth would start past TOTAL_SECONDS (20)
    assert said[-2:] == ['o/n#4: left for the next time', 'o/n#5: left for the next time']
    cache = json.loads((project(root) / '.claude' / 'session-roles' / closed.CACHE_FILE).read_text(encoding='utf-8'))
    assert set(cache) == {'o/n#1', 'o/n#2', 'o/n#3'}  # those not tried are not stamped: they go next time


def test_the_origin_lookup_counts_against_the_budget(root):
    for number in (1, 2, 3):
        ask(root, SID_A, 100, f'gh issue close {number}')
    clock, calls = Clock(), []

    def origin(folder):
        clock.at += 15
        return 'https://github.com/o/n.git'

    def stub(arguments):
        calls.append(arguments[2])
        clock.at += 4
        return 'OPEN'
    clear(root, stub, origin=origin, clock=clock)
    assert calls == ['1', '2']  # 15 s, then 19 s: a third would start at 23 s


# -- the callers -----------------------------------------------------------------------------------------

def test_the_board_clears_the_ask_before_it_lists_asks(root, monkeypatch, capsys):
    ask(root, SID_A, 100, CLOSE)
    monkeypatch.setattr(closed, '_run_gh', lambda env: StubGh(n44='CLOSED'))
    capsys.readouterr()
    assert sessions.run_board(root, me(root), NOW, state_of=lambda pid, start: sessions.State.RUNNING,
                              as_json=True) == 0
    board = json.loads(capsys.readouterr().out)
    assert 'gh issue close 44' not in json.dumps(board)
    assert asks(root, SID_A) == []


def test_the_board_hands_over_the_caller_and_files_it_loaded(root, monkeypatch):
    ask(root, SID_A, 100, CLOSE)
    monkeypatch.setattr(closed, '_run_gh', lambda env: StubGh(n44='OPEN'))
    import sessions_directory
    seen = {'caller': 0, 'files': 0}
    real_caller, real_files = sessions_directory.find_caller, closed.load_session_files

    def counted_caller(*arguments, **options):
        seen['caller'] += 1
        return real_caller(*arguments, **options)

    def counted_files(*arguments, **options):
        seen['files'] += 1
        return real_files(*arguments, **options)
    monkeypatch.setattr(sessions_directory, 'find_caller', counted_caller)
    monkeypatch.setattr(closed, 'load_session_files', counted_files)
    assert sessions.run_board(root, me(root), NOW, state_of=lambda pid, start: sessions.State.RUNNING) == 0
    assert seen == {'caller': 0, 'files': 0}


def test_the_board_survives_a_failure_of_the_check(root, monkeypatch, capsys):
    ask(root, SID_A, 100, CLOSE)

    def broken(*arguments, **options):
        raise RuntimeError('boom')
    monkeypatch.setattr(closed, 'clear_closed_issue_asks', broken)
    capsys.readouterr()
    assert sessions.run_board(root, me(root), NOW, state_of=lambda pid, start: sessions.State.RUNNING) == 0
    assert 'boom' not in capsys.readouterr().out
    assert asks(root, SID_A) == [CLOSE]


def test_ask_check_closed_prints_what_it_cleared(root, monkeypatch, capsys):
    ask(root, SID_A, 100, CLOSE)
    monkeypatch.setattr(closed, '_run_gh', lambda env: StubGh(n44='CLOSED'))
    capsys.readouterr()
    assert cli(root, 'ask', '--check-closed', **me(root, sid=SID_C, pid=102)) == 0
    assert capsys.readouterr().out == 'Cleared: guns a1 (#44 closed).\n'
    assert cli(root, 'ask', '--check-closed', **me(root, sid=SID_C, pid=102)) == 0
    assert capsys.readouterr().out == 'No closed-issue ask.\n'


def test_ask_check_closed_says_why_an_ask_stayed_on_stderr(root, monkeypatch, capsys):
    ask(root, SID_A, 100, CLOSE)
    monkeypatch.setattr(closed, '_run_gh', lambda env: StubGh(n44='OPEN'))
    capsys.readouterr()
    assert cli(root, 'ask', '--check-closed', **me(root, sid=SID_C, pid=102)) == 0
    shown = capsys.readouterr()
    assert shown.out == 'No closed-issue ask.\n' and shown.err == '  o/n#44: open\n'


def test_ask_check_closed_takes_no_other_option(root):
    assert cli(root, 'ask', '--check-closed', '--why', 'x', **me(root, sid=SID_C, pid=102)) == 2
