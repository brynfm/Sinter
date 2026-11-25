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


def clear(root, gh, now=NOW, origin=None, note=None):
    return closed.clear_closed_issue_asks(root, me(root), now, gh=gh, origin=origin, note=note)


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
])
def test_any_other_command_is_no_close_ask(command):
    assert closed.parse_close(command) is None


@pytest.mark.parametrize('url, repo', [
    ('https://github.com/o/n.git', 'o/n'), ('https://github.com/o/n', 'o/n'), ('git@github.com:o/n.git', 'o/n'),
    ('ssh://git@github.com/o/n.git\n', 'o/n'), ('https://github.com/o/n.js.git', 'o/n.js'),
    ('https://gitlab.com/o/n.git', None), ('', None),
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
