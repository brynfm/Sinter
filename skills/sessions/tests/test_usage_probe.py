"""Tests for the Fable weekly reading (j74 B): `get_usage` asked of a headless Claude Code through a fake Popen (never
the real program), the Fable window picked from its reply, the newest extension binary found, and `usage --fable`
recording the window on the account in use."""
import json
import queue
import sys

import pytest

import sessions
import sessions_accounts as accounts
import sessions_usage_probe as probe
from helpers import NOW, cli, me

REQUEST = '{"type":"control_request","request_id":"1","request":{"subtype":"get_usage","skip_behaviors":true}}\n'
RESETS = '2026-10-09T15:00:00Z'
FABLE_RESETS = '2026-10-10T08:00:00Z'
HOOK = {'type': 'system', 'subtype': 'hook_started', 'hook_name': 'SessionStart:startup'}
REPLY = {
    'rate_limits': {'seven_day': {'utilization': 40.0, 'resets_at': RESETS},
                    'model_scoped': [{'display_name': 'Fable', 'utilization': 12.0, 'resets_at': FABLE_RESETS}]},
    'limits': [{'kind': 'weekly_all', 'group': 'weekly', 'scope': None, 'percent': 40.0, 'resets_at': RESETS},
               {'kind': 'weekly_scoped', 'group': 'weekly', 'percent': 15.0, 'resets_at': FABLE_RESETS,
                'scope': {'model': {'display_name': 'Fable', 'id': None}, 'surface': None}}],
}


def answer(reply=REPLY, request_id='1', subtype='success'):
    return {'type': 'control_response', 'response': {'subtype': subtype, 'request_id': request_id, 'response': reply}}


class FakeStdin:
    def __init__(self, process):
        self.process, self.written, self.closed = process, [], False

    def write(self, text):
        assert not self.closed
        self.written.append(text)
        self.process.on_write()
        return len(text)

    def flush(self):
        pass

    def close(self):
        self.closed = True
        self.process.on_close()


class FakeProcess:
    """A headless Claude Code: after the request line it prints `lines`; `hang` prints nothing until killed; an exit
    after the lines when `exits` (no reply)."""

    def __init__(self, argv, lines=(), hang=False, exits=False, **options):
        self.argv, self.options, self.lines, self.hang, self.exits = argv, options, list(lines), hang, exits
        self.out = queue.Queue()
        self.stdin = FakeStdin(self)
        self.stdout = iter(self.out.get, None)
        self.killed, self.returncode, self.open_at_reply = False, None, None

    def on_write(self):
        if self.hang:
            return
        for line in self.lines:
            if isinstance(line, dict) and line.get('type') == 'control_response':
                self.open_at_reply = not self.stdin.closed
            self.out.put(line if isinstance(line, str) else json.dumps(line) + '\n')
        if self.exits:
            self.returncode = 1
            self.out.put(None)

    def on_close(self):
        if self.hang:
            return  # a hung program ignores its input closing
        self.returncode = 0
        self.out.put(None)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None and not self.killed:
            raise probe.subprocess.TimeoutExpired(self.argv, timeout)
        return self.returncode

    def kill(self):
        self.killed, self.returncode = True, -9
        self.out.put(None)


def runner(**behaviour):
    made = []

    def run(argv, **options):
        made.append(FakeProcess(argv, **behaviour, **options))
        return made[-1]
    return run, made


def test_the_probe_asks_get_usage_once_and_returns_the_reply(tmp_path):
    run, made = runner(lines=[HOOK, answer()])
    folder = tmp_path / 'probe'
    reply = probe.probe(tmp_path / 'claude.exe', folder, {'PATH': 'x', 'CLAUDE_PID': '7', 'CLAUDE_CODE_SESSION_ID': 's'},
                        timeout=5, run=run)
    assert reply == REPLY
    [process] = made
    assert process.argv == [str(tmp_path / 'claude.exe'), '-p', '--input-format', 'stream-json', '--output-format',
                            'stream-json', '--verbose', '--no-session-persistence']
    assert process.stdin.written == [REQUEST]  # one request line, never a user message


def test_stdin_stays_open_until_the_reply_then_closes(tmp_path):
    run, made = runner(lines=[HOOK, answer()])
    probe.probe(tmp_path / 'claude.exe', tmp_path / 'probe', {}, timeout=5, run=run)
    assert made[0].open_at_reply is True and made[0].stdin.closed


def test_the_probe_runs_in_its_own_folder_as_no_session_of_the_caller(tmp_path):
    run, made = runner(lines=[answer()])
    folder = tmp_path / 'probe'
    probe.probe(tmp_path / 'claude.exe', folder, {'PATH': 'x', 'CLAUDE_PID': '7', 'CLAUDE_CODE_SESSION_ID': 's'},
                timeout=5, run=run)
    process = made[0]
    assert folder.is_dir() and process.options['cwd'] == str(folder)
    env = process.options['env']
    assert env['SINTER_USAGE_PROBE'] == '1' and env['PATH'] == 'x'
    assert 'CLAUDE_PID' not in env and 'CLAUDE_CODE_SESSION_ID' not in env  # the probe is no session of the caller's


def test_lines_before_the_reply_and_other_requests_answers_are_skipped(tmp_path):
    run, _ = runner(lines=[HOOK, {'type': 'system', 'subtype': 'hook_response'}, answer({'other': 1}, request_id='9'),
                           answer()])
    assert probe.probe(tmp_path / 'claude', tmp_path / 'p', {}, timeout=5, run=run) == REPLY


def test_no_reply_in_time_fails_and_kills_the_process_tree(tmp_path):
    run, made = runner(hang=True)
    killed = []
    with pytest.raises(probe.ProbeFailed, match='no answer'):
        probe.probe(tmp_path / 'claude', tmp_path / 'p', {}, timeout=0.2, run=run, kill=killed.append)
    assert killed == [made[0]]


def test_the_tree_kill_on_windows_is_taskkill_with_children(monkeypatch):
    ran = []
    monkeypatch.setattr(probe.sys, 'platform', 'win32')
    monkeypatch.setattr(probe.subprocess, 'run', lambda argv, **options: ran.append(argv))
    process = FakeProcess(['claude'])
    process.pid = 4321
    probe.kill_tree(process)
    assert ran == [['taskkill', '/T', '/F', '/PID', '4321']] and process.killed


def test_an_error_reply_fails_with_its_message(tmp_path):
    error = {'type': 'control_response', 'response': {'subtype': 'error', 'request_id': '1', 'error': 'not supported'}}
    run, _ = runner(lines=[error])
    with pytest.raises(probe.ProbeFailed, match='not supported'):
        probe.probe(tmp_path / 'claude', tmp_path / 'p', {}, timeout=5, run=run)


def test_an_exit_before_the_reply_fails(tmp_path):
    run, _ = runner(lines=[HOOK], exits=True)
    with pytest.raises(probe.ProbeFailed, match='exited'):
        probe.probe(tmp_path / 'claude', tmp_path / 'p', {}, timeout=5, run=run)


def test_a_plain_line_before_the_reply_is_skipped(tmp_path):
    run, _ = runner(lines=['a hook printed this' + chr(10), answer()])
    assert probe.probe(tmp_path / 'claude', tmp_path / 'p', {}, timeout=5, run=run) == REPLY


def test_a_program_that_will_not_start_fails(tmp_path):
    def run(argv, **options):
        raise FileNotFoundError(argv[0])
    with pytest.raises(probe.ProbeFailed, match='start'):
        probe.probe(tmp_path / 'claude', tmp_path / 'p', {}, timeout=5, run=run)


def test_the_fable_window_comes_from_the_limits_rows_first():
    assert probe.fable_window(REPLY) == {'percentUsed': 15.0, 'resetsAt': FABLE_RESETS}


def test_the_fable_window_falls_back_to_model_scoped_and_matches_any_case():
    reply = {'rate_limits': {'model_scoped': [{'display_name': 'Opus', 'utilization': 3, 'resets_at': RESETS},
                                              {'display_name': 'fable', 'utilization': 12.0, 'resets_at': FABLE_RESETS}]},
             'limits': [{'kind': 'weekly_all', 'percent': 40.0, 'scope': None}]}
    assert probe.fable_window(reply) == {'percentUsed': 12.0, 'resetsAt': FABLE_RESETS}


def test_no_fable_window_reads_none():
    assert probe.fable_window({'rate_limits': {'seven_day': {}}, 'limits': []}) is None
    assert probe.fable_window({}) is None
    assert probe.fable_window({'limits': 'x', 'rate_limits': {'model_scoped': None}}) is None


def test_the_week_reset_comes_from_seven_day():
    assert probe.week_resets(REPLY) == RESETS
    assert probe.week_resets({'limits': [{'kind': 'weekly_all', 'resets_at': RESETS}]}) == RESETS
    assert probe.week_resets({}) is None


def binary(folder, version, editor='.vscode', platform='win32-x64'):
    name = 'claude.exe' if sys.platform == 'win32' else 'claude'
    path = folder / editor / 'extensions' / f'anthropic.claude-code-{version}-{platform}' / 'resources' / 'native-binary' / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b'')
    return path


def on_path(tmp_path):
    folder = tmp_path / 'bin'
    folder.mkdir()
    path = folder / ('claude.exe' if sys.platform == 'win32' else 'claude')
    path.write_bytes(b'')
    path.chmod(0o755)
    return folder


def test_the_newest_extension_binary_wins_over_path(tmp_path):
    home = tmp_path / 'home'
    binary(home, '2.1.99')
    newest = binary(home, '2.1.322')
    binary(home, '2.0.400')
    env = {'USERPROFILE': str(home), 'HOME': str(home), 'PATH': str(on_path(tmp_path))}
    assert probe.claude_program(env) == newest


# Review C-F19: a remote or Coder server keeps its extensions in ~/.vscode-server; Insiders and Cursor in their own.
def test_the_newest_binary_across_every_editors_extension_folder_wins_over_path(tmp_path):
    home = tmp_path / 'home'
    binary(home, '2.1.99')
    newest = binary(home, '9.9.9', '.vscode-server', 'linux-x64')
    binary(home, '2.1.300', '.vscode-insiders')
    binary(home, '2.1.301', '.cursor')
    env = {'USERPROFILE': str(home), 'HOME': str(home), 'PATH': str(on_path(tmp_path))}
    assert probe.claude_program(env) == newest


# j89 M2: Coder's web IDE (code-server) keeps its extensions in ~/.local/share/code-server.
def test_a_code_server_extension_binary_wins_over_path(tmp_path):
    home = tmp_path / 'home'
    binary(home, '2.1.99')
    newest = binary(home, '9.9.9', '.local/share/code-server', 'linux-x64')
    env = {'USERPROFILE': str(home), 'HOME': str(home), 'PATH': str(on_path(tmp_path))}
    assert probe.claude_program(env) == newest


def test_without_an_extension_binary_the_path_one_is_used(tmp_path):
    home = tmp_path / 'home'
    (home / '.vscode' / 'extensions' / 'anthropic.claude-code-2.1.400-win32-x64').mkdir(parents=True)  # no binary
    folder = on_path(tmp_path)
    found = probe.claude_program({'USERPROFILE': str(home), 'HOME': str(home), 'PATH': str(folder)})
    assert found is not None and found.parent == folder


def test_no_program_anywhere_is_none(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    assert probe.claude_program({'USERPROFILE': str(home), 'HOME': str(home), 'PATH': str(tmp_path / 'none')}) is None


# `usage --fable`: the probe's reply recorded on the account in use.

def seed(at='2026-10-06T19:00:00Z', resets=RESETS):
    return accounts.record_reading(accounts.accounts_path({}), {'percentUsed': 40.0, 'resetsAt': resets}, None, at, None)


def fable(tmp_path, capsys, reply=REPLY, fails=None):
    def read(env):
        if fails:
            raise probe.ProbeFailed(fails)
        return reply
    capsys.readouterr()
    code = sessions.run_usage_fable(tmp_path, me(tmp_path), NOW, read=read)
    return code, capsys.readouterr().out.strip()


def test_usage_fable_records_the_window_on_the_account_in_use(tmp_path, capsys):
    seed(resets='2026-10-12T08:00:00Z')  # another account, read earlier
    seed(at='2026-10-06T19:30:00Z')  # the account in use: the reply's week
    code, said = fable(tmp_path, capsys)
    assert code == 0
    assert said.startswith('Fable week: 15% used, resets ')
    by_anchor = {item.anchor: item for item in accounts.load(accounts.accounts_path({})).accounts}
    assert by_anchor[accounts.anchor_of(RESETS)].fable == {'percentUsed': 15.0, 'resetsAt': FABLE_RESETS}
    assert by_anchor[accounts.anchor_of('2026-10-12T08:00:00Z')].fable is None


def test_usage_fable_without_the_reply_s_week_records_on_the_newest_account(tmp_path, capsys):
    seed()
    reply = {'limits': [REPLY['limits'][1]]}
    assert fable(tmp_path, capsys, reply=reply)[0] == 0
    [account] = accounts.load(accounts.accounts_path({})).accounts
    assert account.fable == {'percentUsed': 15.0, 'resetsAt': FABLE_RESETS}


def test_a_new_reading_keeps_the_fable_window_and_the_board_carries_it(tmp_path, capsys):
    seed()
    fable(tmp_path, capsys)
    accounts.record_reading(accounts.accounts_path({}), {'percentUsed': 50.0, 'resetsAt': RESETS}, None,
                            '2026-10-06T20:00:00Z', None)
    registry = accounts.load(accounts.accounts_path({}))
    assert registry.accounts[0].fable == {'percentUsed': 15.0, 'resetsAt': FABLE_RESETS}
    registry = accounts.Registry(tuple(accounts.dataclasses.replace(item, state='tracked') for item in registry.accounts),
                                 registry.newest_anchor, registry.newest_at)
    [entry] = accounts.board_entries(registry, NOW)
    assert entry['fable'] == {'percentUsed': 15.0, 'resetsAt': FABLE_RESETS}


def test_an_old_account_record_without_fable_reads_none(tmp_path):
    seed()
    path = accounts.accounts_path({})
    document = json.loads(path.read_text(encoding='utf-8'))
    assert 'fable' in document['accounts'][0]
    del document['accounts'][0]['fable']
    path.write_text(json.dumps(document), encoding='utf-8')
    [account] = accounts.load(path).accounts
    assert account.fable is None


def test_usage_fable_with_no_fable_window_says_so_and_is_no_failure(tmp_path, capsys):
    seed()
    code, said = fable(tmp_path, capsys, reply={'limits': [], 'rate_limits': {'seven_day': REPLY['rate_limits']['seven_day']}})
    assert code == 0 and said.startswith('Fable week: none (')


def test_usage_fable_with_no_account_to_record_on_fails(tmp_path, capsys):
    code, said = fable(tmp_path, capsys)
    assert code == 1 and said.endswith('(no account to record it on)')


def test_usage_fable_when_the_probe_fails_says_why(tmp_path, capsys):
    code, said = fable(tmp_path, capsys, fails='no answer within 60 s')
    assert (code, said) == (1, 'Fable week: no reading (no answer within 60 s)')


def test_the_usage_command_takes_fable(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr('sessions_usage.run_usage_fable', lambda root, env, now: called.append(root) or 0)
    assert cli(tmp_path, 'usage', '--fable') == 0
    assert called == [tmp_path]
