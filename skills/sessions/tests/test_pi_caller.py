"""The Pi caller (j353 spec D2): after the worker mark, an `agy` above -> the Antigravity gate; else a Pi env key -> the
Pi context: with Claude Code markers too, or no session id -> refused but bare `external` and `busy`; else a Pi caller,
`pi session <verb>` and bare `external` only. Then ANTIGRAVITY_ keys, then Claude Code as before. The project of a Pi
caller: the header `cwd` of its session file, mapped to the main tree (test_pi_caller_git.py), set up, coordinated.
Temp roots only; the ancestor walk is injected, never the machine's."""
import argparse
import json
import os

import pytest

import sessions_directory
import sessions_pi_caller as caller
import sessions_process_chain
import sessions_strays
from helpers import SID_A, SID_C, START, cli, coordinated, coordinator_file, patch_all, project
from sessions_base import NOT_SET_UP, Refusal
from sessions_directory import OUTSIDE_VERBS, _terminal_only
from sessions_pi_identity import PI_WORKER_ONLY
from sessions_strays import Process

PI_SESSION = '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'
PI_ENV = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': PI_SESSION}
AG_ENV = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
TEXTS = (caller.PI_ONLY, caller.PI_BOTH_MARKERS, caller.PI_NO_SESSION_ID, caller.PI_NO_EXTENSION, OUTSIDE_VERBS)
REAL_MARKERS = getattr(sessions_directory, '_markers_above', None)  # conftest replaces it in every test
PI_CLI_WINDOWS = 'C:\\npm\\node_modules\\@earendil-works\\pi-coding-agent\\dist\\bundle\\cli.js'  # pi.cmd's
PI_CLI_POSIX = '/usr/lib/node_modules/@earendil-works/pi-coding-agent/dist/cli.js'


def found(*names):
    """An injected ancestor walk answering `names`; `.calls` counts the walks."""
    def walk():
        walk.calls += 1
        return set(names)
    walk.calls = 0
    return walk


def above(monkeypatch, *names):
    """The gate's walk in sessions.py answers `names` (conftest: nothing above)."""
    monkeypatch.setattr(sessions_directory, '_markers_above', lambda: set(names))


def shown(capsys):
    """Which gate texts the last command printed."""
    out = capsys.readouterr().out
    return {text for text in TEXTS if text in out}


def namespace(command, **fields):
    return argparse.Namespace(command=command, **fields)


def test_order_agy_pi_antigravity_claude(tmp_path, capsys, monkeypatch):
    agy, nothing = found('agy'), found()
    assert caller.pi_context(PI_ENV, agy).kind == 'none'  # an agy above: the Antigravity gate's caller
    assert caller.pi_context({**PI_ENV, **AG_ENV}, nothing).kind == 'caller'  # Pi before ANTIGRAVITY_ keys
    claude_only = found('claude')
    assert caller.pi_context({**AG_ENV, 'CLAUDE_CODE_SESSION_ID': SID_A}, claude_only).kind == 'none'
    assert claude_only.calls == 1  # the walk runs every time: a Pi that dropped its keys is still Pi by its process
    above(monkeypatch, 'agy')
    assert cli(tmp_path, 'status', '--doing', 'x', **PI_ENV) == 2
    assert shown(capsys) == {OUTSIDE_VERBS}
    above(monkeypatch)
    assert cli(tmp_path, 'status', '--doing', 'x', **PI_ENV, **AG_ENV) == 2
    assert shown(capsys) == {caller.PI_ONLY}
    assert cli(tmp_path, 'status', '--doing', 'x', **AG_ENV) == 2
    assert shown(capsys) == {OUTSIDE_VERBS}
    cli(tmp_path, 'status', '--doing', 'x', CLAUDE_CODE_SESSION_ID=SID_A)
    assert shown(capsys) == set()


def test_either_pi_key_opens_the_pi_context():
    """Fail closed: a shell that kept one of Pi's keys is still a Pi shell."""
    assert caller.pi_context({'PI_SESSION_ID': PI_SESSION}, found()).kind == 'caller'
    assert caller.pi_context({'PI_CODING_AGENT': '1'}, found()).kind == 'refused'


def test_pi_with_claude_env_refused_both_markers_text(tmp_path, capsys):
    assert 'both Pi and Claude Code markers' in caller.PI_BOTH_MARKERS
    assert 'plain terminal' in caller.PI_BOTH_MARKERS
    for key, value in (('CLAUDE_CODE_SESSION_ID', SID_A), ('CLAUDE_PID', '4242'), ('CLAUDE_CODE_SESSION_ID', '')):
        context = caller.pi_context({**PI_ENV, key: value}, found())
        assert (context.kind, context.reason, context.session_id) == ('refused', caller.PI_BOTH_MARKERS, None)
        assert cli(tmp_path, 'status', '--doing', 'x', **PI_ENV, **{key: value}) == 2
        assert shown(capsys) == {caller.PI_BOTH_MARKERS}


def test_pi_with_claude_ancestor_refused(tmp_path, capsys, monkeypatch):
    context = caller.pi_context(PI_ENV, found('claude'))
    assert (context.kind, context.reason) == ('refused', caller.PI_BOTH_MARKERS)
    above(monkeypatch, 'claude')
    assert cli(tmp_path, 'status', '--doing', 'x', **PI_ENV) == 2
    assert shown(capsys) == {caller.PI_BOTH_MARKERS}


def test_claude_in_pi_shell_busy_allowed(tmp_path, capsys, monkeypatch):
    """Claude Code started from a Pi shell carries both: `busy` and the bare list still run, nothing else."""
    patch_all(monkeypatch, 'run_busy', lambda *args, **given: 0)
    env = {**PI_ENV, 'CLAUDE_CODE_SESSION_ID': SID_A}
    context = caller.pi_context(env, found())
    assert caller.pi_allowed(namespace('busy'), context)
    assert caller.pi_allowed(namespace('external', action=None), context)
    assert not caller.pi_allowed(namespace('external', action='add'), context)
    assert not caller.pi_allowed(namespace('pi', pi_verb='session'), context)
    assert cli(tmp_path, 'busy', **env) == 0
    assert shown(capsys) == set()
    cli(tmp_path, 'external', **env)
    assert caller.PI_BOTH_MARKERS not in capsys.readouterr().out
    assert cli(tmp_path, 'status', '--doing', 'x', **env) == 2
    assert shown(capsys) == {caller.PI_BOTH_MARKERS}


def test_remote_hook_never_blocks_under_both_markers(tmp_path, capsys):
    """B-M2 (T3-M1): `remote --hook` (PreToolUse on AskUserQuestion) runs as fable and permission hooks do: the
    both-markers refusal exits 0 with nothing printed, so Claude Code started from a Pi shell keeps its dialogs."""
    env = {**PI_ENV, 'CLAUDE_CODE_SESSION_ID': SID_A}
    assert cli(tmp_path, 'remote', '--hook', **env) == 0
    assert capsys.readouterr().out == ''


def test_no_session_id_refused(tmp_path, capsys):
    assert 'ask the model to run it' in caller.PI_NO_SESSION_ID
    for env in ({'PI_CODING_AGENT': 'true'}, {**PI_ENV, 'PI_SESSION_ID': ''}, {**PI_ENV, 'PI_SESSION_ID': '  '}):
        context = caller.pi_context(env, found())
        assert (context.kind, context.reason, context.session_id) == ('refused', caller.PI_NO_SESSION_ID, None)
        assert caller.pi_allowed(namespace('busy'), context)
        assert cli(tmp_path, 'status', '--doing', 'x', **env) == 2
        assert shown(capsys) == {caller.PI_NO_SESSION_ID}


def test_pi_caller_only_pi_session_verbs(tmp_path, capsys):
    context = caller.pi_context(PI_ENV, found())
    assert (context.kind, context.session_id) == ('caller', PI_SESSION)
    assert caller.pi_allowed(namespace('pi', pi_verb='session'), context)
    assert caller.pi_allowed(namespace('external', action=None), context)
    for refused in (namespace(None), namespace('busy'), namespace('external', action='add'), namespace('ag'),
                    namespace('inbox', external='pi:x'), namespace('send', external='pi:x'), namespace('status')):
        assert not caller.pi_allowed(refused, context), refused
    assert '`pi session <verb>`' in caller.PI_ONLY and '`external`' in caller.PI_ONLY
    for argv in (['status', '--doing', 'x'], ['busy'], ['external', 'add', 'pi:x'], ['ag', 'inbox'], []):
        assert cli(tmp_path, *argv, **PI_ENV) == 2, argv
        assert shown(capsys) == {caller.PI_ONLY}, argv
    cli(tmp_path, 'external', **PI_ENV)
    assert shown(capsys) == set()


def test_pi_caller_refused_pi_run_verdict_land_models_install(tmp_path, capsys):
    context = caller.pi_context(PI_ENV, found())
    for verb in ('run', 'verdict', 'land', 'models', 'install-session', 'status'):
        assert not caller.pi_allowed(namespace('pi', pi_verb=verb), context), verb
    for named in ('`pi run`', '`pi verdict`', '`pi land`', '`pi models`', '`pi install-session`'):
        assert named in caller.PI_ONLY
    for argv in (['pi', 'verdict', 'r1', 'accepted'], ['pi', 'land', 'r1'], ['pi', 'models'], ['pi', 'status']):
        assert cli(tmp_path, *argv, **PI_ENV) == 2, argv
        assert shown(capsys) == {caller.PI_ONLY}, argv


def test_worker_mark_refused_first(tmp_path, capsys):
    for argv in (['external'], ['status', '--doing', 'x']):
        assert cli(tmp_path, *argv, SINTER_PI_RUN='r1', **PI_ENV) == 2
        out = capsys.readouterr().out
        assert PI_WORKER_ONLY in out and caller.PI_ONLY not in out


# -- the project ----------------------------------------------------------------------------------------------------

def session_file(tmp_path, started, first_line=None):
    """A Pi session file: its header line (`cwd` = where Pi started), then one entry."""
    path = tmp_path / 'pi-sessions' / 'session.jsonl'
    path.parent.mkdir(exist_ok=True)
    header = {'type': 'session', 'version': 3, 'id': PI_SESSION, 'timestamp': '2026-12-06T10:00:00.000Z',
              'cwd': str(started)}
    path.write_text((first_line if first_line is not None else json.dumps(header)) + '\n'
                    + json.dumps({'type': 'message', 'id': 'e1'}) + '\n', encoding='utf-8')
    return path


def with_coordinator(tmp_path, folder):
    coordinated(tmp_path, folder)
    coordinator_file(tmp_path, SID_C, 102, START + 102, folder=folder)
    return folder


def same(path):
    return os.path.normcase(os.path.realpath(path))


def test_project_from_session_header(tmp_path):
    acme = with_coordinator(tmp_path, project(tmp_path))
    (acme / 'src').mkdir()
    env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, acme / 'src'))}
    assert same(caller.pi_project(env, acme)) == same(acme)
    assert same(caller.pi_project(env, acme / 'src')) == same(acme)


def test_header_without_cwd_refused(tmp_path):
    acme = with_coordinator(tmp_path, project(tmp_path))
    for first in ('not json', json.dumps({'type': 'session'}), json.dumps({'cwd': 'relative/folder'}), '[]'):
        env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, acme, first_line=first))}
        with pytest.raises(Refusal) as refused:
            caller.pi_project(env, acme)
        assert 'header' in str(refused.value), first


def test_cwd_other_project_refused(tmp_path):
    acme = with_coordinator(tmp_path, project(tmp_path))
    other = with_coordinator(tmp_path, project(tmp_path, 'Other'))
    env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, acme))}
    with pytest.raises(Refusal) as refused:
        caller.pi_project(env, other)
    assert acme.as_posix() in str(refused.value)


def test_ephemeral_refused(tmp_path):
    acme = with_coordinator(tmp_path, project(tmp_path))
    for env in (PI_ENV, {**PI_ENV, 'PI_SESSION_FILE': ''}, {**PI_ENV, 'PI_SESSION_FILE': '  '}):
        with pytest.raises(Refusal) as refused:
            caller.pi_project(env, acme)
        assert str(refused.value) == caller.PI_EPHEMERAL


def test_session_file_not_yet_on_disk_refused_first_message(tmp_path):
    """Spec D2: Pi writes the file at its first message; a path set but absent -> PI_FIRST_MESSAGE, not PI_EPHEMERAL."""
    acme = with_coordinator(tmp_path, project(tmp_path))
    env = {**PI_ENV, 'PI_SESSION_FILE': str(tmp_path / 'gone.jsonl')}
    with pytest.raises(Refusal) as refused:
        caller.pi_project(env, acme)
    assert str(refused.value) == caller.PI_FIRST_MESSAGE


def test_no_coordinator_refused(tmp_path):
    acme = project(tmp_path)  # set up, no coordinator section
    env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, acme))}
    with pytest.raises(Refusal) as refused:
        caller.pi_project(env, acme)
    assert str(refused.value) == caller.PI_NO_COORDINATOR
    loose = project(tmp_path, 'Loose', set_up=False)
    env = {**PI_ENV, 'PI_SESSION_FILE': str(session_file(tmp_path, loose))}
    with pytest.raises(Refusal) as refused:
        caller.pi_project(env, loose)
    assert str(refused.value) == NOT_SET_UP


def walk_over(monkeypatch, *names, argv=None):
    """The gate's real walk over this process, then `names` from its parent upward (each created before its child),
    never the machine's; `argv` = any process's command line when asked. Returns the pids asked for one."""
    monkeypatch.setattr(sessions_directory, '_markers_above', REAL_MARKERS)
    table, pid, created = {}, os.getpid(), 100
    for index, name in enumerate(('python.exe', *names)):
        parent = 1000 + index
        table[pid] = (parent, name, created)
        pid, created = parent, created - 1
    asked = []

    def arguments(asked_pid):
        asked.append(asked_pid)
        return argv
    monkeypatch.setattr(sessions_process_chain, '_ancestry', lambda: (table.get, True))
    monkeypatch.setattr(sessions_process_chain, '_arguments', arguments)
    return asked


PI_ABOVE = {'pi.exe': (('bash.exe', 'pi.exe'), None),
            'pi': (('bash', 'pi'), None),
            'node, Windows path': (('bash.exe', 'node.exe'), ['node.exe', PI_CLI_WINDOWS, '--model', 'm']),
            'node, POSIX path': (('sh', 'node'), ['node', PI_CLI_POSIX]),
            'node, options first': (('sh', 'node'), ['node', '--no-warnings', '-r', 'preload.js', '--', PI_CLI_POSIX])}


@pytest.mark.parametrize('case', PI_ABOVE)
def test_env_free_pi_above_refused_no_extension(tmp_path, capsys, monkeypatch, case):
    """`env -i`, `subprocess.run(env={})`: every Pi key and the mark dropped; Pi's process above still makes it Pi."""
    names, argv = PI_ABOVE[case]
    walk_over(monkeypatch, *names, argv=argv)
    context = caller.pi_context({}, sessions_directory._markers_above)
    assert (context.kind, context.reason, context.session_id) == ('refused', caller.PI_NO_EXTENSION, None)
    assert cli(tmp_path, 'status', '--doing', 'x') == 2
    assert shown(capsys) == {caller.PI_NO_EXTENSION}


def test_env_free_pi_above_with_the_mark_wants_a_session_id(monkeypatch):
    walk_over(monkeypatch, 'bash', 'pi')
    context = caller.pi_context({caller.PI_MARK_ENV: 'ab' * 32}, sessions_directory._markers_above)
    assert (context.kind, context.reason) == ('refused', caller.PI_NO_SESSION_ID)
    assert caller.pi_allowed(namespace('busy'), context)


NOT_PI_ABOVE = {'node, another script': (('bash.exe', 'node.exe'), ['node.exe', 'C:/tools/server/dist/cli.js']),
                'node, Pi source not dist': (('sh', 'node'), ['node', '/src/pi-coding-agent/src/cli.js']),
                'node, a linter over Pi': (('bash.exe', 'node.exe'), ['node.exe', 'C:/lint.js', PI_CLI_WINDOWS]),
                'node, Pi named in an option': (('sh', 'node'), ['node', f'--require={PI_CLI_POSIX}', 'server.js']),
                'node, eval': (('sh', 'node'), ['node', '-e', 'run()', PI_CLI_POSIX]),
                'node, unreadable': (('bash.exe', 'node.exe'), None),
                'no Pi': (('cmd.exe', 'explorer.exe'), None),
                'nothing above': ((), None)}


@pytest.mark.parametrize('case', NOT_PI_ABOVE)
def test_env_free_without_pi_above_stays_the_terminal(tmp_path, capsys, monkeypatch, case):
    names, argv = NOT_PI_ABOVE[case]
    walk_over(monkeypatch, *names, argv=argv)
    assert caller.pi_context({}, sessions_directory._markers_above) == caller.NOT_PI
    cli(tmp_path, 'status', '--doing', 'x')
    assert shown(capsys) == set()


def test_command_line_asked_for_node_only(monkeypatch):
    """The cheap walk stays cheap: one command-line read per node above, none for any other process."""
    assert walk_over(monkeypatch, 'bash.exe', 'claude.exe', 'explorer.exe') == []
    assert sessions_process_chain.markers_here() == {'claude'}
    asked = walk_over(monkeypatch, 'bash', 'node', argv=['node', PI_CLI_POSIX])
    assert sessions_process_chain.markers_here() == {'pi'}
    assert asked == [1001]


def pi_rows(name, command):
    """python <- bash <- `name` running `command`, this process at the bottom, as the full lister reads it."""
    return [Process(7, 1, name, 100.0, None, command), Process(8, 7, 'bash.exe', 50.0, None, 'bash.exe -c python'),
            Process(os.getpid(), 8, 'python.exe', 1.0, None, 'python.exe sessions.py')]


def test_terminal_only_refuses_with_pi_above():
    for name, command in (('pi', 'pi'), ('pi.exe', 'pi.exe'), ('node.exe', f'"C:/node/node.exe" "{PI_CLI_WINDOWS}"'),
                          ('node', f'node {PI_CLI_POSIX} -c')):
        with pytest.raises(Refusal, match='own terminal'):
            _terminal_only({}, processes=lambda rows=pi_rows(name, command): rows)
    _terminal_only({}, processes=lambda: pi_rows('node.exe', 'node.exe C:/tools/server/dist/cli.js'))  # not Pi
    for command in (f'node.exe C:/tools/eslint.js "{PI_CLI_WINDOWS}"', f'node {PI_CLI_POSIX}.map',
                    f'"C:/Program Files/nodejs/node.exe" C:/lint/run.js --file {PI_CLI_WINDOWS}'):
        _terminal_only({}, processes=lambda rows=pi_rows('node.exe', command): rows)  # Pi's cli.js not node's script
    for command in (f'"C:/Program Files/nodejs/node.exe" "{PI_CLI_WINDOWS}" --model m',
                    f'C:/Program Files/nodejs/node.exe {PI_CLI_WINDOWS}', f'node --no-warnings {PI_CLI_POSIX}'):
        assert sessions_strays.is_pi('node.exe', command), command
    assert sessions_strays.pi_above(os.getpid(), pi_rows('pi', 'pi')) == 7
    assert sessions_strays.pi_above(os.getpid(), pi_rows('bash', 'bash')) is None
