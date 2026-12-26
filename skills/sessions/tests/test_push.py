"""`sessions.py push`: the user tests and pushes a batch from a terminal of their own. Real git, a bare server in the temp
folder and the real test runner on a tiny map; the process walk and the console are the test's. What it guards: content
nobody tested, another ref, or a chat's push reaching the server; an ordinary user refused for good."""
import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import role_fence
import role_identity as identity
import sessions_directory
import sessions_pi_caller
import sessions_push
import sessions_push_main
import sessions_store
from helpers import trap
from privacy_hooks_install import MARKER
from sessions_base import State
from sessions_codex_gate import codex_allowed
from test_privacy_hooks import privacy_on

REPO = Path(__file__).resolve().parents[3]
RUNNER = REPO / 'skills' / 'testing' / 'skill' / 'testing.py'
SHELL = [identity.Proc(10, 1, 'pwsh.exe', 5, '')]
# The tiny map's one test: runs during.py when there is one (git ignores it: the machine's side), then reads a/a.txt.
CHECK = ("import pathlib; during = pathlib.Path('during.py'); "
         "exec(during.read_text()) if during.exists() else None; "
         "pathlib.Path('runs.log').open('a').write('ran\\n'); "
         "raise SystemExit('bad' in pathlib.Path('a/a.txt').read_text())")
MAP = {'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**', 'docs/**'],
       'targets': [{'name': 'a', 'paths': ['a/**'], 'command': ['{python}', '-c', CHECK]}]}


class Console:
    """Types the code back; `answers` first: what to say in its place, None for no answer in time."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def ask(self, prompt, seconds):
        self.prompts.append(prompt)
        return self.answers.pop(0) if self.answers else re.search(r'Type ([A-Z]{4}) to', prompt).group(1)


class World:
    def __init__(self, tmp_path, monkeypatch, capsys):
        self.path, self.server, self.capsys = tmp_path / 'repo', tmp_path / 'server.git', capsys
        self.env = {**os.environ, 'SINTER_TESTS_DIR': str(tmp_path / 'records')}
        self.git('init', '-q', '--bare', '-b', 'main', str(self.server), cwd=tmp_path)
        self.git('init', '-q', '-b', 'main', str(self.path), cwd=tmp_path)
        for key, value in {'user.name': 'Test', 'user.email': 'test@example.invalid', 'core.autocrlf': 'false',
                           'commit.gpgsign': 'false'}.items():
            self.git('config', key, value)
        (self.path / '.claude').mkdir()
        (self.path / '.claude' / 'tests.json').write_text(json.dumps(MAP))
        (self.path / '.gitignore').write_text('during.py\nruns.log\n.claude/session-roles/\n')
        self.base = self.commit('start', '1')
        self.git('remote', 'add', 'origin', self.server.as_posix())
        self.git('push', '-q', '-u', 'origin', 'main')

    def git(self, *args, cwd=None):
        ran = subprocess.run(['git', *args], cwd=cwd or self.path, capture_output=True, text=True, env=self.env)
        assert ran.returncode == 0, ran.stderr
        return ran.stdout.strip()

    def commit(self, message, text, path='a/a.txt'):
        (self.path / path).parent.mkdir(exist_ok=True)
        (self.path / path).write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def refs(self):
        return dict(line.split()[::-1] for line in self.git('for-each-ref', '--format=%(objectname) %(refname)',
                                                            cwd=self.server).splitlines())

    def ran(self):
        log = self.path / 'runs.log'
        return len(log.read_text().splitlines()) if log.exists() else 0

    def push(self, console=None, walk=SHELL, dry_run=False, runner=RUNNER, **env):
        self.console = Console() if console is None else console
        self.capsys.readouterr()
        code = sessions_push.run_push(self.path, {**self.env, **env}, dry_run, walk=lambda: walk,
                                      console=lambda: self.console or None, runner=runner)
        said = self.capsys.readouterr()
        self.said = said.err + said.out  # on a screen the scan's line comes before the question
        return code


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(tmp_path / 'no-gitconfig'))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setattr(identity, 'BASH_SANDBOX', lambda: False)
    return World(tmp_path, monkeypatch, capsys)


def test_a_batch_is_tested_once_and_only_its_branch_moves(world):
    world.git('config', 'push.followTags', 'true')
    for text in ('2', '3', '4'):
        world.commit('j12: menu', text)
    world.git('tag', '-a', 'v1', '-m', 'v1')
    before = world.refs()
    assert world.push(dry_run=True) == 0 and not world.console.prompts and not world.ran() and world.refs() == before
    (world.path / 'notes.txt').write_text('x')
    assert world.push() == 0, world.said
    head = world.git('rev-parse', 'HEAD')
    assert world.refs() == {'refs/heads/main': head} and world.ran() == 1 and len(world.console.prompts) == 1
    assert 'origin/main' in world.said and '3 commits' in world.said and 'notes.txt' in world.said
    again = world.commit('j12: menu', '5')  # the job had its one run: no limit here
    assert world.push(Console(None)) == 0 and world.ran() == 2, world.said  # late once: asked again
    assert world.refs() == {'refs/heads/main': again}
    assert world.push() == 0 and 'Nothing to push' in world.said and not world.console.prompts


@pytest.mark.parametrize('case, names', [
    *(({'walk': [*SHELL, identity.Proc(9, 1, name, 4, '')]}, 'Open a terminal') for name in
      ('claude.exe', 'pi.exe', 'agy.exe', 'codex.exe')),
    *(({name: ''}, name) for name in ('CLAUDE_CODE_SESSION_ID', 'PI_SESSION_ID', 'ANTIGRAVITY_X', 'CODEX_THREAD_ID',
                                      'CODEX_SANDBOX_NETWORK_DISABLED')),
    ({'HERDR_ENV': '1'}, 'Herdr window'), *(({'walk': [*SHELL, identity.Proc(9, 1, name, 4, '')]}, 'Herdr window')
      for name in ('herdr.exe', 'herdr-linux-x86_64')),
    ({'walk': None}, 'Open a terminal'), ({'console': False}, 'no terminal'),
    ({'console': ('WRNG!',)}, 'not the code'), ({'console': (None, None)}, 'Run this again')])
def test_only_a_person_at_a_terminal_starts_it(world, case, names):
    world.commit('change', '2')
    before, case = world.refs(), dict(case)
    if isinstance(case.get('console'), tuple):
        case['console'] = Console(*case['console'])
    assert world.push(**case) == 1
    assert names in world.said and world.said.endswith('Nothing was pushed.\n'), world.said
    assert world.refs() == before and not world.ran()


def test_no_chats_gate_lets_it_through_and_its_code_is_protected():
    asked = argparse.Namespace(command='push', dry_run=False)
    assert not codex_allowed(asked) and not sessions_directory.outside_allowed(asked)
    assert not any(sessions_pi_caller.pi_allowed(asked, sessions_pi_caller.PiContext(kind, '', None))
                   for kind in ('caller', 'refused'))
    ours = [*(f'skills/sessions/skill/{name}.py' for name in (
        'sessions_push', 'push_range', 'prepush_scan', 'privacy_hooks', 'role_identity')),
        'skills/testing/skill/testing_proof.py', 'skills/sessions/includes.json', 'mods/coordinator/scripts/toast.ps1',
        *(f'skills/sessions/skill/{name}.py' for name in (
            'sessions_press', 'sessions_seat_press', 'sessions_seat_silent', 'sessions_seat_backup', 'sessions_seat_look', 'sessions_seat_start', 'sessions_seat_move', 'sessions_seat_tool',
            'sessions_seat_handover', 'sessions_role_seat',
            'sessions_join_started', 'sessions_join_pressed', 'sessions_msg_trust', 'sessions_launch',
            'sessions_offer_start', 'sessions_offer_outside', 'codex_server', 'codex_server_child', 'codex_server_table',
            'codex_server_store', 'outside_hook_high_water',
            'sessions_land', 'sessions_land_branch', 'sessions_land_worktree', 'sessions_land_press', 'sessions_relayed',
            'sessions_msg_members', 'sessions_claude_wake', 'sessions_msg_store')),
        *(f'mods/sinter-extension/{name}.{kind}' for name in ('offers', 'seatMove', 'seatPress', 'seatAsk', 'pressAsk', 'openrequests', 'seatBackup', 'terminalEnv', 'pythonProgram') for kind in ('ts', 'js')),
        *(f'skills/sessions/skill/outside_hook_{name}.py' for name in ('core', 'paths', 'privacy', 'store', 'honour')),
        *(f'skills/sessions/skill/sessions_pi_{name}.py' for name in ('runner', 'private_runner', 'private', 'session_install')),
        *(path.relative_to(REPO).as_posix() for path in sorted((REPO / 'skills/sessions/skill/pi').rglob('*'))  # a new file of it too
          if path.suffix in ('.py', '.ts'))]
    assert len(ours) > 60 and sessions_push_main.protected(ours) == ours
    sandbox = (RUNNER.parent / 'testing_sandbox.py').read_text(encoding='utf-8')
    assert f"\nSANDBOX_ENV = '{sessions_push.CODEX_SANDBOX}'" in sandbox


@pytest.mark.parametrize('seat, code, said', [
    ('absent', 0, None), ('fence off', 0, None), ('vacant', 0, sessions_push.SEAT_CODE),
    ('codex', 0, sessions_push.SEAT_CODE), ('closed', 0, sessions_push.SEAT_UNCHECKED),
    ('running', 1, 'acme-lead pushes'), ('taken meanwhile', 1, 'acme-lead pushes'), ('newer store', 1, 'newer than this'),
    ('damaged', 1, 'cannot read role holder')])
def test_the_coordinators_seat(world, monkeypatch, seat, code, said):
    """Refused only for a chat that can push itself; any other seat goes on, its second code said beforehand where
    Sinter's push hook is there to ask it."""
    if seat != 'closed':
        hook = world.path / '.git' / 'hooks' / 'pre-push'
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f'#!/bin/sh\n{MARKER}\nexit 0\n', newline='\n')
        hook.chmod(0o755)
    db = world.path / identity.PROJECT_DB
    if seat != 'absent':
        db.parent.mkdir(parents=True)
        conn = sessions_store.connect(db)
        sessions_store.begin_write(conn)
        sessions_store.create(conn)
        conn.commit()
        holder = {'vacant': None, 'codex': 'codex-1'}.get(seat, '1')
        conn.execute("INSERT INTO sessions (id, conversation_id) VALUES (1, '11111111-1111-1111-1111-111111111111')")
        for member, harness, row in (('1', 'claude', 1), ('codex-1', 'codex', None)):
            conn.execute('INSERT INTO role_members (role, member_id, session_row, harness, pid, proc_start, label, '
                         "joined_at, joined_how) VALUES ('coordinator', ?, ?, ?, 100, '5', 'acme-lead', 't', 'x')",
                         (member, row, harness))
        conn.execute("INSERT INTO role_bindings (role, holder, since, revision) VALUES ('coordinator', ?, 't', 1)",
                     (holder,))
        if seat == 'fence off':
            conn.execute('INSERT INTO settings (key, value) VALUES (?, ?)',
                         (role_fence.ROLE_FENCE_OFF_KEY, '["coordinator"]'))
        if seat == 'newer store':
            conn.execute('PRAGMA user_version = 9999')
        conn.commit()
        conn.close()
        if seat == 'damaged':
            db.write_bytes(b'not a database' * 100)
    record = SimpleNamespace(pid=100, proc_start=5, session_id='11111111-1111-1111-1111-111111111111')
    monkeypatch.setattr(sessions_push, 'load_records', lambda root, stamp: ([record], 0))
    monkeypatch.setattr(sessions_push, 'record_state', lambda found, state_of: state_of(found.pid, found.proc_start))
    monkeypatch.setattr('sessions_coordination.record_state', lambda found, state_of: state_of(found.pid, found.proc_start))
    monkeypatch.setattr(sessions_push, 'process_state', lambda pid, start: State.RUNNING if seat == 'running' or (
        seat == 'taken meanwhile' and world.ran()) else State.GONE)
    world.commit('change', '2')
    before = world.refs()
    assert world.push() == code, world.said
    assert (said or 'Pushed') in world.said and (sessions_push.SEAT_CODE in world.said) == (
        said == sessions_push.SEAT_CODE or seat == 'taken meanwhile')
    assert (world.refs() == before) == bool(code) and world.ran() == (seat == 'taken meanwhile' or not code)


def test_the_branch_goes_under_its_own_name_or_nowhere(world):
    """One case after another on one repository; the server's main never moves."""
    world.git('switch', '-q', '-c', 'feature', '--track', 'origin/main')
    head = world.commit('feature', '2')
    assert world.push() == 0 and '(new branch)' in world.said, world.said
    assert world.refs() == {'refs/heads/main': world.base, 'refs/heads/feature': head}
    assert world.git('config', 'branch.feature.merge') == 'refs/heads/feature'
    world.commit('no map', '1', path='docs/x.md')
    world.git('rm', '-q', '.claude/tests.json')
    world.git('commit', '-qm', 'no map')
    assert world.push(dry_run=True) == 0 and sessions_push.TESTS_REMOVED in world.said, world.said
    assert world.push() == 0, world.said
    world.commit('still none', '2', path='docs/x.md')
    assert world.push(dry_run=True) == 0 and sessions_push.NO_TESTS in world.said, world.said
    before = world.refs()

    def refused(words):
        assert world.push() == 1 and words in world.said and not world.console.prompts, world.said
        assert world.refs() == before
    (world.path / '.git' / 'MERGE_HEAD').write_text(head)
    refused('merge is under way')
    (world.path / '.git' / 'MERGE_HEAD').unlink()
    world.git('remote', 'set-url', '--add', '--push', 'origin', world.server.as_posix())
    world.git('remote', 'set-url', '--add', '--push', 'origin', 'https://me:s3cret@example.invalid/x.git')
    refused('2 push addresses')
    world.git('checkout', '-q', '--detach')
    refused('No branch')
    world.git('checkout', '-q', 'feature')
    world.git('remote', 'remove', 'origin')
    refused('no server')
    assert [sessions_push.shown_address(each) for each in ('https://me:s3cret@example.invalid/x.git?k=1',
                                                           'git@example.invalid:me/x.git', 'C:/x/y')] == [
        'example.invalid/x', 'example.invalid/me/x', 'C:/x/y']


@pytest.mark.parametrize('settings, remote', [
    ({'remote.pushDefault': 'second'}, 'second'),
    ({'remote.pushDefault': 'origin', 'branch.main.pushRemote': 'second'}, 'second')])
def test_of_several_servers_gits_own_choice_is_taken(world, tmp_path, settings, remote):
    world.git('init', '-q', '--bare', str(tmp_path / 'second.git'))
    world.git('remote', 'add', 'second', (tmp_path / 'second.git').as_posix())
    for key, value in settings.items():
        world.git('config', key, value)
    world.commit('change', '2')
    assert world.push(dry_run=True) == 0 and f'to {remote}/main (new branch)' in world.said, world.said


def test_what_the_server_holds_is_never_overwritten(world, tmp_path):
    """On a branch that follows origin/main: a bare `git pull` would bring main, never what is missing."""
    world.git('switch', '-q', '-c', 'feature', '--track', 'origin/main')
    world.git('push', '-q', 'origin', 'feature')
    other = tmp_path / 'other'
    world.git('clone', '-q', '-b', 'feature', world.server.as_posix(), str(other), cwd=tmp_path)
    world.commit('change', '2')
    move = ("import subprocess\nfor args in (['-c', 'user.name=o', '-c', 'user.email=o@example.invalid', 'commit', "
            f"'-q', '--allow-empty', '-m', 'theirs'], ['push', '-q', 'origin', 'feature']):\n"
            f"    subprocess.run(['git', *args], cwd={str(other)!r}, check=True)\n")
    (world.path / 'during.py').write_text(move)
    assert world.push() == 1 and 'git did not finish the push' in world.said, world.said  # moved during the tests
    theirs = world.git('rev-parse', 'HEAD', cwd=other)
    after = {'refs/heads/main': world.base, 'refs/heads/feature': theirs}
    assert world.ran() == 1 and world.refs() == after
    assert world.push() == 1 and 'The server has 1 commit you do not have' in world.said and world.ran() == 1
    assert 'git pull --no-rebase origin feature\n' in world.said and world.refs() == after
    # Fault: the pull it prints replaces a file git ignores without a word
    (other / 'local.log').write_text('theirs')
    for args in (['add', '-f', 'local.log'], ['-c', 'user.name=o', '-c', 'user.email=o@example.invalid', 'commit', '-q', '-m',
                                              'log'], ['push', '-q', 'origin', 'feature']):
        world.git(*args, cwd=other)
    (world.path / '.git' / 'info' / 'exclude').write_text('*.log\n')
    (world.path / 'local.log').write_text('mine')
    assert world.push() == 1 and 'git pull' not in world.said and '  local.log' in world.said, world.said
    # Fault: a file our own commit took out of git and ignores stands in the way of a pull that leaves it alone
    world.git('pull', '-q', '--no-rebase', 'origin', 'feature')
    world.git('rm', '-q', '--cached', 'local.log')
    world.git('commit', '-q', '-m', 'local.log is ours')
    world.git(*'-c user.name=o -c user.email=o@example.invalid commit -q --allow-empty -m more'.split(), cwd=other)
    world.git('push', '-q', 'origin', 'feature', cwd=other)
    assert world.push() == 1 and 'git pull --no-rebase origin feature\n' in world.said, world.said
    world.git('config', 'merge.ours.driver', 'true')  # a driver in the config changes no word of it
    assert world.push() == 1 and 'git pull --no-rebase origin feature\n' in world.said, world.said


GIT = "import subprocess; subprocess.run(['git', {}], check=True)"
DURING = {
    'fails': ('bad', '', 'Nothing was pushed: tests failed on'),
    'edit': ('2', "pathlib.Path('a/a.txt').write_text('3')", 'Not proven: '),
    'commit': ('2', GIT.format("'commit', '-q', '--allow-empty', '-m', 'more'"), 'another commit'),
    'settings': ('2', GIT.format("'config', 'core.sshCommand', 'x'"), "git's settings changed"),
    'paused': ('2', None, 'Another test run is going. Run this again later.')}


@pytest.mark.parametrize('case', DURING)
def test_only_what_passed_goes_out(world, tmp_path, case):
    text, during, said = DURING[case]
    world.commit('change', text)
    before, runner = world.refs(), RUNNER
    if during is None:
        runner = tmp_path / 'paused.py'
        runner.write_text(f"import runpy, sys\nif sys.argv[1] == 'run':\n    print('PAUSED: another test run holds the "
                          f"machine (x): run this again when it ends')\n    sys.exit(75)\nsys.argv[0] = {str(RUNNER)!r}\n"
                          f"sys.path.insert(0, {str(RUNNER.parent)!r})\nrunpy.run_path({str(RUNNER)!r}, run_name='__main__')\n")
    elif during:
        (world.path / 'during.py').write_text(during)
    assert world.push(runner=runner) == 1 and said in world.said, world.said
    assert world.refs() == before and len(world.console.prompts) == 1
    if case == 'fails':
        assert '(target a)' in world.said and 'Log: ' in world.said and world.said.endswith(sessions_push.TELL + '\n')


def test_a_secret_stops_it_before_the_code(world):
    first = world.commit('key', 'gh' + 'p_' + 'a1B2' * 9)
    world.commit('key gone', '2')
    before = world.refs()
    assert world.push() == 1 and f'out of commit {first[:7]}:' in world.said, world.said
    assert world.refs() == before and not world.ran() and not world.console.prompts


@pytest.mark.parametrize('case, mode_on', [
    ('branch deleted on the server', True), ('another push address', False), ('its address rewritten when asked', False)])
def test_only_what_the_push_address_holds_goes_unscanned(world, tmp_path, case, mode_on):
    """Fault: a tracking ref left here, or the fetch server, is taken for what the push server holds."""
    if mode_on:
        privacy_on(world.path, tmp_path)
    world.git('switch', '-q', '-c', 'old')
    key = world.commit('key', 'gh' + 'p_' + 'a1B2' * 9)
    world.commit('key gone', '2')
    world.git('push', '-q', 'origin', 'old')
    world.git('switch', '-q', '-c', 'new')
    server = world.server
    said = f'out of commit {key[:7]}:'
    if case != 'branch deleted on the server':
        server = tmp_path / 'other.git'
        world.git('init', '-q', '--bare', '-b', 'main', str(server))
        world.git('remote', 'set-url', '--push', 'origin', server.as_posix())
        if 'rewritten' in case:
            world.git('remote', 'set-url', '--push', 'origin', 'alias:x')
            world.git('config', f'url.{server.as_posix()}.insteadOf', 'alias:x')
            world.git('config', f'url.{world.server.as_posix()}.insteadOf', server.as_posix())
            said = sessions_push.ANOTHER_SERVER
    else:
        world.git('update-ref', '-d', 'refs/heads/old', cwd=server)
    before = world.git('for-each-ref', cwd=server)
    assert world.push() == 1 and said in world.said, world.said
    assert world.git('for-each-ref', cwd=server) == before and not world.console.prompts


def test_before_the_code_no_command_of_the_project_runs(world, tmp_path):
    marker = tmp_path / 'marker'
    (world.path / '.claude' / 'tests.json').write_text(json.dumps({**MAP, 'tool_versions': [
        ['{python}', '-c', f'open({str(marker)!r}, "w")']]}))
    hook = world.path / 'hooks' / 'reference-transaction'  # git runs it when the plan's fetch moves a ref
    hook.parent.mkdir()
    hook.write_bytes(b'#!/bin/sh\necho ran > "$(dirname "$0")/../../hook-ran"\n')
    hook.chmod(0o755)
    world.commit('change', '2')
    for ref in world.git('for-each-ref', '--format=%(refname)', 'refs/remotes').splitlines():
        world.git('update-ref', '--no-deref', '-d', ref)
    world.git('config', 'core.hooksPath', 'hooks')
    assert world.push(dry_run=True) == 0 and 'at most 1 of 1 target' in world.said, world.said
    assert world.push(Console('WRNG!')) == 1 and not marker.exists()
    assert world.git('for-each-ref', 'refs/remotes') and not (world.path.parent / 'hook-ran').exists()
    assert world.push() == 0 and marker.exists() and world.ran() == 1, world.said


def test_a_plan_starts_no_program_the_config_names(world, tmp_path):
    """Fault: a dry run with nothing to push, or behind the server, runs a program of the project's config."""
    mark, other = tmp_path / 'started', tmp_path / 'other'
    world.git('clone', '-q', world.server.as_posix(), str(other), cwd=tmp_path)
    (other / 'a' / 'a.txt').write_text('theirs')
    world.git('-c', 'user.name=o', '-c', 'user.email=o@example.invalid', 'commit', '-qam', 'theirs', cwd=other)
    trap(world.path, mark)
    assert world.push(dry_run=True) == 0 and 'Nothing to push' in world.said and not mark.exists(), world.said
    world.git('config', '--unset', 'core.fsmonitor')
    world.commit('change', '2')
    world.git('push', '-q', 'origin', 'main', cwd=other)
    world.git('fetch', '-q', 'origin')
    world.git('config', 'merge.x.driver', f"sh -c 'echo x >> {mark.as_posix()}'")
    (world.path / '.git' / 'info').mkdir(exist_ok=True)
    (world.path / '.git' / 'info' / 'attributes').write_text('a/a.txt merge=x\n')
    subprocess.run(['git', 'merge-tree', '--write-tree', 'HEAD', 'origin/main'], cwd=world.path, env=world.env,
                   capture_output=True)
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    assert world.push(dry_run=True) == 1 and 'The server has 1 commit you do not have' in world.said, world.said
    assert not mark.exists()
