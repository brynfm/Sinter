"""j508 Task 3: role show, join, leave, check, hook; the role_check rule (T6); note text; texts (T14). Walk and console
injected (conftest's role_identity_scrubbed makes the real ones raise); git only in tmp repos."""
import argparse
import re
import subprocess

import pytest

import role_identity as identity
import role_note_text as note_text
import sessions
import sessions_role as role
import sessions_role_store as roles
import sessions_sender_check as check
import sessions_sender_verbs as verbs
from helpers import NOW, SID_A, SID_B, project
from sessions_files import _writing
from sessions_pi_caller import NOT_PI

CODEX = [identity.Proc(10, 1, 'codex.exe', 5, '')]
UNDER_CLAUDE = [identity.Proc(10, 9, 'codex.exe', 5, ''), identity.Proc(9, 1, 'claude.exe', 4, '')]


class Console:
    def __init__(self, right=True):
        self.right = right

    def ask(self, prompt, seconds):
        code = re.search(r'Type (\w+) to', prompt).group(1)
        return code if self.right else 'NOPE'


@pytest.fixture
def folder(tmp_path, monkeypatch):
    found = project(tmp_path)
    monkeypatch.chdir(found)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: [])
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    with _writing(found) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
    return found


def env(tmp_path, sid=SID_A):
    return {'CLAUDE_CONFIG_DIR': str(tmp_path), **({identity.SESSION_ENV: sid} if sid else {})}


def run(tmp_path, *argv, sid=SID_A, extra=None):
    args = sessions.build_parser().parse_args(['role', *argv])
    return role.run_role(tmp_path, args, {**env(tmp_path, sid), **(extra or {})}, NOW)


def seat(folder, holder='1', fence=None, member_rows=((1, 'claude'),), left=()):
    with _writing(folder) as conn:
        for row, harness in member_rows:
            member_id = str(row) if harness == 'claude' else row
            roles.add_member(conn, roles.Member('coordinator', member_id, row if harness == 'claude' else None,
                                                harness, None, None, 'x', '2026-12-14T10:00', 'session', None))
        for member_id in left:
            roles.set_left(conn, 'coordinator', member_id, '2026-12-14T11:00')
        roles.move_seat(conn, 'coordinator', None, holder=holder, reserved_for=None,
                        fence_hash=role.fence_hash(fence) if fence else None, claim_tip=None, since='2026-12-14T10:00')


def check_as(folder, caller, fence=None, power='publish', owner=False):
    with _writing(folder) as conn:
        return role.role_check(power, caller, fence, conn, lambda: owner)


HOLDER = identity.Caller('claude', 'env', (1,), True)
OTHER = identity.Caller('claude', 'env', (2,), True)
ANON = identity.Caller('codex', 'anonymous', (), True)


@pytest.mark.parametrize('name, caller, fence, power, owner, allowed', [
    ('holder', HOLDER, None, 'publish', False, True), ('current token', ANON, 'tok-new', 'publish', False, True),
    ('owner proof', ANON, None, 'push', True, True), ('non-holder member', OTHER, None, 'publish', False, False),
    ('display form', ANON, '1@1', 'publish', False, False), ('old token', ANON, 'tok-old', 'publish', False, False),
    ('anonymous no token', ANON, None, 'land', False, False),
    ('worker with holder rows', identity.Caller('codex', 'worker', (), True), None, 'grant', False, False)])
def test_role_check_rule_table(folder, name, caller, fence, power, owner, allowed):
    seat(folder, fence='tok-new', member_rows=((1, 'claude'), (2, 'claude')))
    said = check_as(folder, caller, fence, power, owner)
    assert (said is None) == allowed, name
    if not allowed:
        assert said == role.POWER_REFUSED.format(role='coordinator', member='1', harness='claude',
                                                 time='2026-12-14T10:00')


def test_role_check_no_binding_and_land_rules(folder):
    assert check_as(folder, ANON) is None
    seat(folder, member_rows=((1, 'claude'), (2, 'claude')), left=('2',))
    assert check_as(folder, identity.Caller('claude', 'env', (3,), True), power='land') is None  # registered non-member
    assert check_as(folder, OTHER, power='land') is not None  # a left member
    with pytest.raises(sessions.Refusal):
        check_as(folder, HOLDER, power='fly')


def test_role_check_cli_exit_codes(folder, tmp_path, capsys):
    seat(folder)
    assert run(tmp_path, 'check', 'publish') == 0
    assert run(tmp_path, 'check', 'publish', sid=SID_B) == 1
    assert capsys.readouterr().out.strip().endswith('Ask the user if you think you should hold it.')
    with _writing(folder) as conn:
        actions = [row[0] for row in conn.execute('SELECT action FROM role_log')]
    assert actions == ['power allowed', 'power refused']


def test_join_claude_session_adds_member(folder, tmp_path):
    assert run(tmp_path, 'join', 'coordinator') == 0
    with _writing(folder) as conn:
        member = roles.member(conn, 'coordinator', '1')
    assert member.joined_how == 'session' and member.harness == 'claude' and member.label == 'acme-a'


def test_rejoin_after_leave_reactivates_row(folder, tmp_path):
    assert run(tmp_path, 'join', 'coordinator') == 0 and run(tmp_path, 'leave', 'coordinator') == 0
    assert run(tmp_path, 'join', 'coordinator') == 0
    with _writing(folder) as conn:
        assert [m.left_at for m in roles.members(conn, 'coordinator')] == [None]


def test_join_codex_needs_owner_proof(folder, tmp_path, monkeypatch, capsys):
    assert run(tmp_path, 'join', 'coordinator', '--harness', 'codex', '--label', 'chat', sid=None) == 1
    assert capsys.readouterr().out.strip() == role.OWNER_ONLY
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, 'join', 'coordinator', '--harness', 'codex', '--label', 'chat', sid=None) == 0
    assert re.fullmatch(r'codex-[0-9a-f]{8}', capsys.readouterr().out.strip())


@pytest.mark.parametrize('walk, said', [(UNDER_CLAUDE, role.WORKER_REFUSED),
                                         ([identity.Proc(10, 1, 'agy.exe', 5, '')], role.PI_AG_JOIN)])
def test_join_worker_and_pi_ag_refused(folder, tmp_path, monkeypatch, capsys, walk, said):
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: walk)
    assert run(tmp_path, 'join', 'coordinator') == 1 and capsys.readouterr().out.strip() == said


def test_leave_sets_left_at_keeps_row_and_holder_refused(folder, tmp_path, capsys):
    seat(folder, member_rows=((1, 'claude'), (2, 'claude')))
    assert run(tmp_path, 'leave', 'coordinator') == 1
    assert 'release it first' in capsys.readouterr().out
    assert run(tmp_path, 'leave', 'coordinator', sid=SID_B) == 0
    with _writing(folder) as conn:
        assert roles.member(conn, 'coordinator', '2').left_at is not None


def test_show_holder_members_and_hook_line(folder, tmp_path, capsys):
    seat(folder, holder='codex-1a2b3c4d', fence='secret-token', member_rows=(('codex-1a2b3c4d', 'codex'),))
    assert run(tmp_path, 'show', 'coordinator') == 0
    out = capsys.readouterr().out
    assert 'held by codex-1a2b3c4d (codex) since 2026-12-14T10:00, revision 1' in out and role.CODEX_HOLDER in out
    assert role.S1_LIMIT in out and role.NO_HOOK in out
    assert 'secret-token' not in out and role.fence_hash('secret-token') not in out


def test_show_agents_line_and_json(folder, tmp_path, capsys):
    assert run(tmp_path, 'show', '--agents-line') == 0 and capsys.readouterr().out == role.AGENTS_LINE + '\n'
    assert run(tmp_path, 'show', '--json') == 0
    assert '"fenceInstalled": false' in capsys.readouterr().out


def test_refusal_and_owner_texts_name_no_bypass():
    texts = [value for name, value in vars(role).items() if name.isupper() and isinstance(value, str)
             and name != 'FENCE_ENV']
    assert role.POWER_REFUSED in texts and role.OWNER_ONLY in texts
    for text in texts:
        assert not any(word in text for word in ('--no-verify', 'SINTER_ROLE_FENCE', 'terminal')), text


def test_role_free_text_checked_for_leveled_sender(monkeypatch):
    monkeypatch.setattr(check, 'SENDER', check.Sender('pi', 'pi-x', 'restricted'))
    store = type('Store', (), {'trusted': True, 'reason': None, 'rule_for': lambda self, level: 'open'})()
    store_of = lambda: store  # noqa: E731
    store_of.cache_clear = lambda: None  # conftest's teardown clears the per-process cache
    monkeypatch.setattr(check, 'process_store', store_of)
    args = sessions.build_parser().parse_args(['role', 'claim', 'coordinator', '--because', 'payroll of the north'])
    with pytest.raises(sessions.Refusal):
        verbs.sender_gate(args, {}, NOW, NOT_PI, lambda: set())


def test_hook_installs_shim_or_prints_chain_line(folder, tmp_path, monkeypatch, capsys):
    empty = tmp_path / 'gitconfig'
    empty.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(empty))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    subprocess.run(['git', 'init', '-q', str(folder)], check=True)
    assert run(tmp_path, 'hook') == 0 and role.fence_installed(folder)
    hook = folder / '.git' / 'hooks' / 'pre-push'
    hook.write_bytes(b'#!/bin/sh\necho mine\n')
    capsys.readouterr()
    assert run(tmp_path, 'hook') == 1 and hook.read_bytes() == b'#!/bin/sh\necho mine\n'
    assert 'is not ours' in capsys.readouterr().out


def test_render_note_caps_sixty_lines_facts_first():
    said = note_text.render_note({'tips': 'main abc', 'dirty': 'error: git failed'}, '\n'.join(map(str, range(100))))
    lines = said.splitlines()
    assert lines[:2] == ['tips: main abc', 'dirty: error: git failed'] and len(lines) == note_text.NOTE_LINES_MAX


def test_session_role_lines_holder_member_former(folder):
    seat(folder, member_rows=((1, 'claude'), (2, 'claude')))
    with _writing(folder) as conn:
        assert note_text.session_role_lines(conn, SID_A)[0].startswith('You hold coordinator (revision 1')
        assert note_text.session_role_lines(conn, SID_B) == [
            'member of coordinator; held by 1 (claude): read and discuss only']
        roles.move_seat(conn, 'coordinator', 1, holder='2', reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026-12-14T12:00')
        roles.log(conn, '2026-12-14T12:00', 'coordinator', 2, '2', 'claim', {'from': '1', 'to': '2'})
        assert note_text.session_role_lines(conn, SID_A) == ['you no longer hold coordinator since 2026-12-14T12:00 '
                                                             '(revision 2)']


def test_role_commands_refresh_member_process(folder, tmp_path, monkeypatch):
    own = argparse.Namespace(pid=4242, proc_start=777)
    monkeypatch.setattr(role, 'find_caller', lambda root, env, need_records=False:
                        argparse.Namespace(own=own, root=folder))
    assert run(tmp_path, 'join', 'coordinator') == 0
    own.pid, own.proc_start = 4343, 888
    assert run(tmp_path, 'join', 'coordinator') == 0
    with _writing(folder) as conn:
        member = roles.member(conn, 'coordinator', '1')
    assert (member.pid, member.proc_start) == (4343, '888')
