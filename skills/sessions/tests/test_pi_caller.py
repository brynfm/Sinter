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
from helpers import SID_A, SID_C, START, cli, coordinated, coordinator_file, patch_all, project
from sessions_base import NOT_SET_UP, Refusal
from sessions_directory import OUTSIDE_VERBS
from sessions_pi_identity import PI_WORKER_ONLY

PI_SESSION = '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'
PI_ENV = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': PI_SESSION}
AG_ENV = {'ANTIGRAVITY_CONVERSATION_ID': 'c1'}
TEXTS = (caller.PI_ONLY, caller.PI_BOTH_MARKERS, caller.PI_NO_SESSION_ID, OUTSIDE_VERBS)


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
    assert claude_only.calls == 0  # no Pi key: no walk for this gate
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
    for env in (PI_ENV, {**PI_ENV, 'PI_SESSION_FILE': ''}, {**PI_ENV, 'PI_SESSION_FILE': str(tmp_path / 'gone.jsonl')}):
        with pytest.raises(Refusal) as refused:
            caller.pi_project(env, acme)
        assert str(refused.value) == caller.PI_EPHEMERAL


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
