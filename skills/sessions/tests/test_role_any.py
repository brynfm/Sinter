"""j637 Task 8: any role joinable across harnesses (spec §Roles across harnesses, S1c): role names by
outside_hook_core.ROLE_PATTERN, `--new` typo guard, token-less Codex seat for roles without powers, one token line (L3).
Walk and console injected (conftest's role_identity_scrubbed makes the real ones raise); git only in tmp repos."""
# testing-select: entry test
# (test_no_give_token_text_shipped reads every file)
import os
import re
import subprocess
from pathlib import Path

import pytest

import role_fence
import role_identity as identity
import sessions_role as role
import sessions_role_seat as role_seat
import sessions_role_store as roles
from helpers import SID_A, SID_B, project
from sessions_files import _writing
from test_role_commands import CLAUDE_WALK, SHELL_WALK, Console, git, log_rows, never_opened, run

REPO = Path(__file__).resolve().parents[3]
TOKEN = re.compile(r'\b[0-9a-f]{48}\b')
CODEX_EXE = [identity.Proc(10, 1, 'codex.exe', 5, '')]
CODEX_NODE = [identity.Proc(10, 1, 'node', 5, 'node /npm/node_modules/@openai/codex/bin/codex.js',
                            ('node', '/npm/node_modules/@openai/codex/bin/codex.js'))]  # the reader's exact argv


@pytest.fixture
def folder(tmp_path, monkeypatch):
    found = project(tmp_path)
    monkeypatch.chdir(found)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    with _writing(found) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
    return found


def owner_console(monkeypatch):
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: Console())


def members(folder, name='builder'):
    with _writing(folder) as conn:
        return roles.members(conn, name)


def counts(folder):
    with _writing(folder) as conn:
        return tuple(conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                     for table in ('role_members', 'role_bindings', 'role_log'))


def add(folder, name, member_id, harness):
    with _writing(folder) as conn:
        roles.add_member(conn, roles.Member(name, member_id, int(member_id) if harness == 'claude' else None, harness,
                                            None, None, 'x', '2026-12-14T10:00', 'session', None))


def bind(folder, name, holder):
    with _writing(folder) as conn:
        roles.move_seat(conn, name, None, holder=holder, reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026-12-14T10:00')


def binding(folder, name):
    with _writing(folder) as conn:
        return roles.binding(conn, name)


def test_claude_session_joins_new_role(folder, tmp_path, capsys):
    assert run(tmp_path, 'join', 'builder', '--new') == 0
    out = capsys.readouterr().out
    assert role.NEW_ROLE.format(name='builder') in out.splitlines()
    assert [(m.member_id, m.harness) for m in members(folder)] == [('1', 'claude')]


def test_unknown_role_needs_new(folder, tmp_path, capsys):
    assert run(tmp_path, 'join', 'buildr') == 1
    assert capsys.readouterr().out.strip() == role.NO_SUCH_ROLE.format(name='buildr')
    assert members(folder, 'buildr') == []


def test_existing_role_joins_without_new(folder, tmp_path, capsys):
    assert run(tmp_path, 'join', 'builder', '--new') == 0
    capsys.readouterr()
    assert run(tmp_path, 'join', 'builder', sid=SID_B) == 0
    out = capsys.readouterr().out
    assert 'new role' not in out and 'joined builder as member 2' in out
    assert sorted(m.member_id for m in members(folder)) == ['1', '2']


@pytest.mark.parametrize('name', ['Builder', 'a_b', 'x' * 33, ''])
@pytest.mark.parametrize('verb', [('join', '{name}', '--new'), ('claim', '{name}'),
                                  ('claim', '{name}', '--takeover', '--to', '1')])
def test_bad_role_name_refused(folder, tmp_path, monkeypatch, capsys, name, verb):
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    before = counts(folder)
    assert run(tmp_path, *(part.format(name=name) for part in verb), sid=None) == 1
    assert capsys.readouterr().out == role.BAD_ROLE.format(name=name) + '\n'
    assert counts(folder) == before


@pytest.mark.parametrize('name', ['x\nforged: line', 'x\x1b[2Jy', 'x\u2028y'])
def test_bad_role_name_shown_on_one_line(folder, tmp_path, monkeypatch, capsys, name):
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    assert run(tmp_path, 'join', name, '--new', sid=None) == 1
    out = capsys.readouterr().out
    assert out.count('\n') == 1 and out.endswith('\n') and '\x1b' not in out and '\u2028' not in out, repr(out)
    assert out.startswith(role.BAD_ROLE.format(name='x'))


def test_codex_join_non_power_role_owner_proof(folder, tmp_path, monkeypatch, capsys):
    owner_console(monkeypatch)
    assert run(tmp_path, 'join', 'builder', '--new', '--harness', 'codex', '--label', 'chat, gpt', sid=None) == 0
    member_id = capsys.readouterr().out.strip().splitlines()[-1]
    assert re.fullmatch(r'codex-[0-9a-f]{8}', member_id)
    assert [(m.member_id, m.harness, m.label) for m in members(folder)] == [(member_id, 'codex', 'chat, gpt')]


@pytest.mark.parametrize('walk', [CODEX_EXE, CODEX_NODE])
@pytest.mark.parametrize('argv, refusal', [(('join', 'builder', '--new'), role.NOT_SESSION),
                                           (('join', 'builder', '--new', '--harness', 'codex', '--label', 'x'),
                                            role.OWNER_ONLY)])
def test_join_refused_inside_codex_walk(folder, tmp_path, monkeypatch, capsys, walk, argv, refusal):
    asked = []

    class Asked(Console):
        def ask(self, prompt, seconds):
            asked.append(prompt)
            return super().ask(prompt, seconds)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: walk)
    monkeypatch.setattr(identity, 'open_console', Asked)  # the walk alone refuses: the owner is never asked
    assert run(tmp_path, *argv, sid=None) == 1
    assert capsys.readouterr().out.strip() == refusal and asked == []
    assert members(folder) == []


def test_takeover_to_codex_non_power_no_token(folder, tmp_path, monkeypatch, capsys):
    add(folder, 'builder', '1', 'claude')
    add(folder, 'builder', 'codex-1a2b3c4d', 'codex')
    bind(folder, 'builder', '1')
    owner_console(monkeypatch)
    assert run(tmp_path, 'claim', 'builder', '--takeover', '--to', 'codex-1a2b3c4d', sid=None) == 0
    out = capsys.readouterr().out
    assert out.strip() == role_seat.SEAT_MOVED.format(member='codex-1a2b3c4d')
    assert TOKEN.search(out) is None
    seat = binding(folder, 'builder')
    assert seat.fence_hash is not None and seat.holder == 'codex-1a2b3c4d'


def test_token_line_one_sentence(folder, tmp_path, monkeypatch, capsys):
    with _writing(folder) as conn:
        for member_id, row, harness in (('1', 1, 'claude'), ('codex-1a2b3c4d', None, 'codex')):
            roles.add_member(conn, roles.Member('coordinator', member_id, row, harness, None, None, 'x',
                                                '2026-12-14T10:00', 'session', None))
    bind(folder, 'coordinator', '1')
    owner_console(monkeypatch)
    assert run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', 'codex-1a2b3c4d', sid=None) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    tokens = [index for index, line in enumerate(lines) if TOKEN.fullmatch(line)]
    assert len(tokens) == 1 and len(TOKEN.findall('\n'.join(lines))) == 1
    assert lines[tokens[0] + 1] == role_fence.TOKEN_LINE
    assert binding(folder, 'coordinator').fence_hash == role.fence_hash(lines[tokens[0]])


def _tracked_texts():
    env = {key: value for key, value in os.environ.items() if key != 'GIT_CEILING_DIRECTORIES'}
    listed = subprocess.run(['git', '-C', str(REPO), 'ls-files', '-z'], capture_output=True, check=True, env=env)
    for name in listed.stdout.decode('utf-8').split('\0'):
        if not name or name.startswith('docs/'):
            continue
        try:
            data = (REPO / name).read_bytes()
        except OSError:  # deleted in the work tree, a submodule folder
            continue
        if b'\0' not in data:
            yield name, data.decode('utf-8', errors='ignore')


def test_no_give_token_text_shipped():
    """L3: one token sentence everywhere shipped; phrases built by concatenation so this file never holds them."""
    old = 'give this token' + ' to that chat'
    tail = 'never paste it' + ' into a chat'
    seen = list(_tracked_texts())
    assert any(name == 'skills/sessions/skill/role_fence.py' for name, _ in seen)
    for name, text in seen:
        assert old not in text.lower(), name
        if tail in text and name != 'skills/sessions/skill/role_fence.py':
            assert role_fence.TOKEN_LINE in text, name


def test_role_check_push_unaffected(folder, tmp_path, capsys):
    with _writing(folder) as conn:
        for row in (1, 2):
            roles.add_member(conn, roles.Member('coordinator', str(row), row, 'claude', None, None, 'x',
                                                '2026-12-14T10:00', 'session', None))
    bind(folder, 'coordinator', '1')

    def checked():
        said = [(run(tmp_path, 'check', 'push', sid=sid), capsys.readouterr().out) for sid in (SID_A, SID_B)]
        return said
    before = checked()
    add(folder, 'builder', '2', 'claude')
    bind(folder, 'builder', '2')
    assert checked() == before
    assert before[0][0] == 0 and before[1][0] == 1


def test_role_show_from_outside_worktree(folder, tmp_path, monkeypatch, privacy_git, capsys):
    """W1, Open question 2: a Codex worktree under ~/.codex/worktrees reads the main tree's roles database."""
    add(folder, 'builder', '1', 'claude')
    bind(folder, 'builder', '1')
    git(folder, 'init', '-q')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'start')
    tree = tmp_path / '.codex' / 'worktrees' / 'a'
    tree.parent.mkdir(parents=True)
    git(folder, 'worktree', 'add', '-q', '-b', 'side', str(tree))
    monkeypatch.chdir(tree)
    assert run(tmp_path, 'show', 'builder', sid=None) == 0
    assert 'builder: held by 1 (claude)' in capsys.readouterr().out
    assert not (tree / '.claude').exists()


def test_show_no_s1_limit_for_non_power(folder, tmp_path, capsys):
    add(folder, 'builder', 'codex-1a2b3c4d', 'codex')
    bind(folder, 'builder', 'codex-1a2b3c4d')
    assert run(tmp_path, 'show', 'builder') == 0
    out = capsys.readouterr().out
    assert role.S1_LIMIT not in out and role.CODEX_HOLDER not in out
    assert run(tmp_path, 'show', 'coordinator') == 0
    assert role.S1_LIMIT in capsys.readouterr().out  # vacant power role: unchanged
