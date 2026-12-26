"""A Codex chat (its variables in the shell, or a Codex process above) runs only sessions_codex_gate's forms: every other
verb is refused before it reads or writes anything. The walk is the gates' own (`sessions_process_chain._ancestry`)."""
import os

import pytest

import role_identity as identity
import sessions
import sessions_directory
import sessions_files
import sessions_msg
import sessions_msg_send
import sessions_parser
import sessions_process_chain
import sessions_role
import sessions_notes_store as notes_store
import sessions_role_store as roles
import sessions_store as store
from helpers import cli, patch_all
from sessions_codex_gate import codex_allowed, CODEX_VERBS
from sessions_files import _reading, _writing
from test_role_adopt import CHAT
from test_role_codex import CLAIM, CODEX_ENV, CODEX_WALK, given_to_codex, GIVE, user  # noqa: F401
from test_role_moves import folder, git, ROLE  # noqa: F401
from test_role_work import job, note

REAL_MARKERS = sessions_directory._markers_above  # conftest replaces it in every test
THREAD, SESSION = {'CODEX_THREAD_ID': 't1'}, {'CODEX_SESSION_ID': ''}
REFUSED = [
    [], ['all'], ['status', '--doing', 'x'], ['go', '--task', 'x'], ['job'], ['register', '--note', 'n'],
    ['setup'], ['tidy'], ['tidy', '--dry-run'], ['worktrees', '--clean'], ['strays'], ['strays', '--stop', '1'],
    ['rename-project', '--from', 'a', '--to', 'b'], ['raise', '--title', 't', '--text-file', 'x.md'],
    ['bridge', '--apply'], ['instructions', '--to-agents'], ['push-main', '--good-only'], ['push-main', '--protected-ok', 'd1'], ['push-rights'], ['role', 'join', 'builder', '--harness', 'codex'], ['key'],
    ['restore', '--dry-run'], ['raised', '--post', 'x.md'], ['external', 'add', 'codex:x'],
    ['send', '--to', 'y', '--text', 't'], ['busy', '--own', '--json'], ['busy', '--ignore-disk'], ['ag', 'inbox'],
    ['backup'], ['board', '--json'], ['jobs'], ['jobs', '--closed'], ['jobs', '--closed', '--since', '2026-12-01'],
    ['jobs', '--all', '--stale'], ['catch-up', 'j1', '--drop'], ['catch-up', 'j1', '--why', 'x'],
    ['catch-up', 'j1', '--drop', '--why', 'x'],
    ['role', 'claim', 'builder', '--takeover'], ['role', 'claim', 'builder', '--because', 'x'],
    ['role', 'claim', 'builder', '--to', '1'], ['role', 'claim', 'builder', '--mine', 'none'],
    ['role', 'release', 'builder', '--text', 'x'],
    ['role', 'release', 'builder', '--mine', 'none'], ['role', 'claim', 'coordinator'],
    ['role', 'release', 'coordinator'], ['role', 'leave', 'builder'],
    *(['role', 'release', 'coordinator', '--to', '1', *more] for more in (
        ['--dry-run'], ['--confirm', '0a1b2c3d'], ['--unfinished'], ['--mine', 'none'])),
]
ALLOWED = [['msg', 'inbox'], ['msg', 'members'], ['role', 'show'], ['inbox', '--external', 'codex:x'],
           ['send', '--external', 'codex:x', '--to', 'y', '--text', 't'], ['external'], ['harnesses'],
           ['role', 'claim', 'builder'], ['role', 'claim', 'builder', '--dry-run'],
           ['role', 'release', 'builder', '--to', '1', '--text-file', 'x.md', '--confirm', '0a1b2c3d', '--unfinished'],
           ['role', 'release', 'builder', '--dry-run'], ['role', 'work'], ['role', 'work', 'j1', '--current'],
           ['role', 'work', 'j1', '--stage', 'build', '--note', 'x'], ['role', 'work', 'j1', '--done', '--note', 'x']]


def ancestors(*names):
    """This process, then `names` from its parent upward: pid -> (parent pid, exe name, creation time)."""
    pids = [os.getpid(), *range(1000, 1000 + len(names))]
    return {pid: (1000 + at, name, 100 - at) for at, (pid, name) in enumerate(zip(pids, ('python.exe', *names)))}


@pytest.fixture
def walk(monkeypatch):
    """`walk(*names)`: the gate's real walk over these processes; returns the calls (one per walk)."""
    monkeypatch.setattr(sessions_directory, '_markers_above', REAL_MARKERS)
    patch_all(monkeypatch, 'read_processes', lambda: None)

    def use(*names):
        calls = []
        table = ancestors(*names)
        monkeypatch.setattr(sessions_process_chain, '_ancestry', lambda: calls.append(1) or (table.get, True))
        return calls
    return use


CALLERS = {'thread id': (THREAD, ('pwsh.exe',)), 'empty session id': (SESSION, ('pwsh.exe',)),
           'process above': ({}, ('cmd.exe', 'codex.exe')), 'claude inside codex': ({}, ('claude.exe', 'codex.exe'))}


@pytest.mark.parametrize('caller', CALLERS)
@pytest.mark.parametrize('argv', REFUSED, ids=[' '.join(argv) or 'listing' for argv in REFUSED])
def test_other_verbs_refused(tmp_path, capsys, walk, argv, caller):
    env, above = CALLERS[caller]
    walk(*above)
    assert cli(tmp_path, *argv, **env) == 2
    assert CODEX_VERBS in capsys.readouterr().out


@pytest.mark.parametrize('argv', ALLOWED, ids=[' '.join(argv) for argv in ALLOWED])
def test_named_forms_pass_with_at_most_one_walk(tmp_path, capsys, walk, monkeypatch, argv):
    monkeypatch.setattr(sessions_role, 'run_role', lambda *args, **given: 0)  # the gate's walk alone: a role verb
    # proves its caller again
    calls = walk('cmd.exe', 'codex.exe')
    cli(tmp_path, *argv, **THREAD)
    assert CODEX_VERBS not in capsys.readouterr().out
    assert len(calls) <= 1


@pytest.mark.parametrize('argv', [['catch-up', 'j1', '--json'], ['jobs', '--all', '--closed', '--since', '2026-12-01']],
                         ids=' '.join)
def test_an_option_added_to_a_reading_form_later_is_refused(argv):
    args = sessions_parser.build_parser().parse_args(argv)
    assert codex_allowed(args)
    args.later = True
    assert not codex_allowed(args)


@pytest.mark.parametrize('argv', [['busy'], ['busy', '--json']], ids=' '.join)
def test_busy_reading_runs(tmp_path, walk, monkeypatch, argv):
    walk('cmd.exe', 'codex.exe')
    patch_all(monkeypatch, 'run_busy', lambda *args, **given: 0)
    assert cli(tmp_path, *argv, **THREAD) == 0


def test_claude_session_with_inherited_variables_passes(tmp_path, capsys, walk):
    """Claude Code started from a Codex shell keeps the variables; no Codex runs above it."""
    walk('bash.exe', 'claude.exe')
    cli(tmp_path, 'job', **THREAD)
    assert CODEX_VERBS not in capsys.readouterr().out


def test_node_running_the_npm_package_is_codex(tmp_path, capsys, walk, monkeypatch):
    walk('cmd.exe', 'node.exe')
    script = 'C:/npm/node_modules/@openai/codex/bin/codex.js'
    monkeypatch.setattr(sessions_process_chain, '_arguments', lambda pid: ['node.exe', script])
    assert cli(tmp_path, 'job') == 2
    assert CODEX_VERBS in capsys.readouterr().out


def test_a_codex_chat_claims_works_and_releases_through_the_gate(user, tmp_path, monkeypatch, capsys):  # noqa: F811
    """Gate and verb together: a form the one lets through and the other cannot serve, a note file from the config
    folder, a sandbox that cannot write the store, an option added later that comes in unseen."""
    with _writing(user) as conn:
        slope = job(conn, 1, 'Slope', current=1)
        unread = {note(conn, 1, 'Weather'), note(conn, 1, 'Seed changed', on=slope)}
    given_to_codex(tmp_path, monkeypatch, capsys)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CODEX_WALK)
    config = tmp_path / 'config'
    config.mkdir()
    for place in (config, user):
        (place / 'note.md').write_text(f'From {place.name}.', encoding='utf-8')

    def codex(*argv):
        code = cli(config, 'role', *argv, **CODEX_ENV)
        return code, capsys.readouterr().out
    assert codex(*CLAIM)[0] == 0
    code, said = codex('work', f'j{slope}', '--stage', 'review')
    assert (code, said) == (0, f'j{slope} is at review.\n')

    def sealed(project):
        raise store.StoreReadOnly(project, 'attempt to write a readonly database')
    with monkeypatch.context() as sandbox:
        sandbox.setattr(sessions_files, '_open_write', sealed)
        for argv in (CLAIM, GIVE, ('work', f'j{slope}', '--done')):
            assert codex(*argv) == (1, f'role: {sessions_msg.UNWRITABLE.format(folder=user)}\n')
        for argv, shown in ((('work',), 'Weather'), (('work', f'j{slope}'), 'Seed changed')):  # a read says what it read
            code, said = codex(*argv)
            assert code == 1 and shown in said and f'j{slope} Slope' in said
            assert said.endswith(f'role: {sessions_msg.UNWRITABLE.format(folder=user)}\n')
    with _reading(user) as conn:
        assert unread == {found['id'] for found in notes_store.unread_notes(conn, (store.key_of(conn, CHAT),))}
    code, said = codex(*GIVE, '--text-file', '')
    assert code == 1 and 'cannot read the note file ""' in said
    code, said = codex(*GIVE, '--text-file', str(config / 'note.md'))
    assert code == 1 and sessions_msg_send.TEXT_FILE_PLACE in said
    assert codex(*GIVE, '--text-file', 'note.md')[0] == 0
    with _reading(user) as conn:
        assert (roles.binding(conn, ROLE).holder, roles.binding(conn, ROLE).reserved_for) == (None, '1')
        assert roles.latest_note(conn, ROLE).text == f'From {user.name}.' and store.job(conn, slope)['stage'] == 'review'

    def with_one_more(commands, add=sessions_parser.add_role_parser):
        add(commands)
        commands.choices['role']._verbs()['claim'].add_argument('--helpers', type=int, default=2)
    monkeypatch.setattr(sessions_parser, 'add_role_parser', with_one_more)
    monkeypatch.setattr(sessions, 'build_parser', sessions_parser.build_parser)  # conftest keeps the one built before
    assert codex(*CLAIM, '--helpers', '3') == (2, CODEX_VERBS + '\n')
    assert codex(*CLAIM)[0] == 0  # its own release, claimed by nobody; the new option at its default
