"""j530 Task 2 (spec D3, D5; tests T5, T8): role member writes check the harness name against harnesses.json. A table
that cannot be read refuses every member write; the identity paths (role show, pre-push, the start hook's role line)
never read the table. A stored member whose name left the table: shown, powerless. Walk and console injected."""
import json

import pytest

import harness_table
import role_fence
import role_identity as identity
import role_note_text as note_text
import sessions_role as role
import sessions_role_store as roles
from helpers import SID_A, SID_B, coordinated, project
from sessions_base import DATABASE, Refusal
from sessions_files import _writing
from test_role_commands import CLAUDE_WALK, SHELL_WALK, Console, check_as, log_rows, move, never_opened, run, \
    seat

CLAUDE_A = {identity.SESSION_ENV: SID_A}  # sessions row 1
CODEX_ARGS = ('join', 'coordinator', '--harness', 'codex', '--label', 'chat')
EXTRA_NAME = 'gemini'  # a harness written while the table had it, later dropped


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A project with sessions rows SID_A = 1, SID_B = 2; the push fence reads its db (project_db faked, no git)."""
    found = project(tmp_path)
    monkeypatch.chdir(found)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(identity, 'project_db', lambda cwd, timeout_s=5.0: found / DATABASE)
    with _writing(found) as conn:
        for sid, name in ((SID_A, 'acme-a'), (SID_B, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (sid, name))
    return found


def shipped():
    return json.loads(harness_table.TABLE_FILE.read_text(encoding='utf-8'))


def use_table(monkeypatch, tmp_path, text, name='harnesses.json'):
    path = tmp_path / name
    path.write_text(text, encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)


def table_without(monkeypatch, tmp_path, name):
    data = shipped()
    del data['harnesses'][name]
    use_table(monkeypatch, tmp_path, json.dumps(data), f'without-{name}.json')


def broken_table(monkeypatch, tmp_path):
    use_table(monkeypatch, tmp_path, '{"schema_version": 1, "harnesses": ', 'broken.json')


def member_rows(folder):
    with _writing(folder) as conn:
        return conn.execute('SELECT member_id, harness FROM role_members').fetchall()


@pytest.mark.parametrize('name', ['claude', 'pi', 'antigravity', 'codex'])
def test_checked_harness_accepts_each_table_name(name):
    assert name in harness_table.names()
    role._checked_harness(name)  # no Refusal


def test_join_writes_for_claude_and_codex(folder, tmp_path, monkeypatch):
    assert run(tmp_path, 'join', 'coordinator') == 0
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, *CODEX_ARGS, sid=None) == 0
    assert sorted(harness for _, harness in member_rows(folder)) == ['claude', 'codex']


def test_join_refuses_a_name_not_in_the_table(folder, tmp_path, monkeypatch):
    table_without(monkeypatch, tmp_path, 'codex')
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)  # refused before the owner is asked
    expected = role.UNKNOWN_HARNESS.format(name='codex', names='claude, pi, antigravity')
    with pytest.raises(Refusal) as refused:
        run(tmp_path, *CODEX_ARGS, sid=None)
    assert str(refused.value) == expected
    assert member_rows(folder) == [] and log_rows(folder) == []


@pytest.mark.parametrize('argv, sid', [(('join', 'coordinator'), SID_A), (CODEX_ARGS, None)])
def test_join_refused_when_the_table_is_damaged(folder, tmp_path, monkeypatch, argv, sid):
    broken_table(monkeypatch, tmp_path)
    with pytest.raises(harness_table.HarnessTableError) as damaged:
        harness_table.names()
    monkeypatch.setattr(identity, 'open_console', never_opened)
    with pytest.raises(Refusal) as refused:
        run(tmp_path, *argv, sid=sid)
    assert str(refused.value) == role.TABLE_UNREADABLE.format(path=harness_table.TABLE_FILE,
                                                              reason=damaged.value.reason)
    assert member_rows(folder) == []


def test_damaged_table_leaves_identity_paths_working(folder, tmp_path, monkeypatch, capsys):
    seat(folder, member_rows=((1, 'claude'), (2, 'claude')))
    broken_table(monkeypatch, tmp_path)
    assert run(tmp_path, 'show', 'coordinator') == 0
    assert capsys.readouterr().out.startswith('coordinator: held by 1 (claude) since 2026-12-14T10:00, revision 1')
    assert role_fence.push_refusal(folder, CLAUDE_A, CLAUDE_WALK, never_opened) is None  # the holder pushes
    assert role_fence.push_gate(folder, CLAUDE_A) == 0
    with _writing(folder) as conn:
        assert note_text.session_role_lines(conn, SID_A)[0].startswith('You hold coordinator (revision 1')
        assert note_text.session_role_lines(conn, SID_B) == [
            'member of coordinator; held by 1 (claude): read and discuss only']


def stale_member(folder, tmp_path, monkeypatch, holder=None, fence=None):
    """A member written while the table had EXTRA_NAME, then the table back to the shipped copy. Returns its id."""
    original, data = shipped(), shipped()
    data['harnesses'][EXTRA_NAME] = {**data['harnesses']['codex'], 'label': 'Gemini', 'process_names': ['gemini']}
    use_table(monkeypatch, tmp_path, json.dumps(data), 'with-extra.json')
    role._checked_harness(EXTRA_NAME)
    member_id = f'{EXTRA_NAME}-1a2b3c4d'
    seat(folder, holder=holder or member_id, fence=fence, member_rows=((1, 'claude'), (member_id, EXTRA_NAME)))
    use_table(monkeypatch, tmp_path, json.dumps(original), 'shipped-copy.json')
    return member_id


def holder_of(folder):
    with _writing(folder) as conn:
        return roles.binding(conn, 'coordinator')


def test_member_with_unknown_harness_is_shown_and_cannot_join(folder, tmp_path, monkeypatch, capsys):
    member_id = stale_member(folder, tmp_path, monkeypatch)
    with pytest.raises(Refusal):
        role._checked_harness(EXTRA_NAME)
    assert run(tmp_path, 'show', 'coordinator') == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f'coordinator: held by {member_id} ({EXTRA_NAME}) since 2026-12-14T10:00, revision 1'
    assert f'  member {member_id} ({EXTRA_NAME}) x -- none' in out
    assert not any(harness_table.can(EXTRA_NAME, capability) for capability in harness_table.CAPABILITIES)


def test_stale_name_holder_keeps_fence_powers_only_with_proof(folder, tmp_path, monkeypatch):
    """Ruling (spec D5): a holder already proven by session row or fence token keeps the fence powers until the seat
    moves; the table is never read on the fence path. No proof route -> refused."""
    member_id = stale_member(folder, tmp_path, monkeypatch, fence='tok-stale')
    anonymous = identity.Caller(None, 'anonymous', (), True)
    assert check_as(folder, anonymous, fence='tok-stale') is None
    refused = role.POWER_REFUSED.format(role='coordinator', member=member_id, harness=EXTRA_NAME,
                                        time='2026-12-14T10:00')
    assert check_as(folder, anonymous) == refused
    assert check_as(folder, anonymous, fence='tok-other') == refused
    assert check_as(folder, identity.Caller('claude', 'env', (1,), True)) == refused  # a member not holding


def test_takeover_onto_a_member_not_in_the_table_refused(folder, tmp_path, monkeypatch):
    member_id = stale_member(folder, tmp_path, monkeypatch, holder='1')
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    before, logged = holder_of(folder), log_rows(folder)
    with pytest.raises(Refusal) as refused:
        run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', member_id, sid=None)
    assert str(refused.value) == role.UNKNOWN_HARNESS.format(name=EXTRA_NAME,
                                                             names='claude, pi, antigravity, codex')
    assert holder_of(folder) == before and log_rows(folder) == logged


def test_takeover_refused_when_the_table_is_damaged(folder, tmp_path, monkeypatch):
    seat(folder, member_rows=((1, 'claude'), (2, 'claude')))
    broken_table(monkeypatch, tmp_path)
    with pytest.raises(harness_table.HarnessTableError) as damaged:
        harness_table.names()
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)  # refused before the owner is asked
    before, logged = holder_of(folder), log_rows(folder)
    with pytest.raises(Refusal) as refused:
        run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', '2', sid=None)
    assert str(refused.value) == role.TABLE_UNREADABLE.format(path=harness_table.TABLE_FILE,
                                                              reason=damaged.value.reason)
    assert holder_of(folder) == before and log_rows(folder) == logged


def test_claim_of_a_vacant_seat_by_a_member_out_of_the_table_refused(folder, tmp_path, monkeypatch):
    """Ruling (spec D5): the table gates gaining a seat; a claim moves the seat, so it is a gain."""
    coordinated(tmp_path)
    seat(folder, holder=None, member_rows=((1, 'claude'), (2, 'claude')))
    table_without(monkeypatch, tmp_path, 'claude')
    before, logged = holder_of(folder), log_rows(folder)
    with pytest.raises(Refusal) as refused:
        run(tmp_path, 'claim', 'coordinator', sid=SID_B)
    assert str(refused.value) == role.UNKNOWN_HARNESS.format(name='claude', names=', '.join(harness_table.names()))
    assert holder_of(folder) == before
    assert log_rows(folder) == [*logged, ('claim refused', '2')]  # T7-M1: the refusal still leaves its row


def test_holder_out_of_the_table_reclaims_and_keeps_the_seat(folder, tmp_path, monkeypatch, capsys):
    """The holder's own claim is the kept no-op, not a gain: no table check."""
    coordinated(tmp_path)
    seat(folder, member_rows=((1, 'claude'), (2, 'claude')))
    table_without(monkeypatch, tmp_path, 'claude')
    assert run(tmp_path, 'claim', 'coordinator') == 0
    assert 'you already hold coordinator (revision 1)' in capsys.readouterr().out
    assert holder_of(folder).holder == '1' and holder_of(folder).revision == 1


def test_claim_refused_when_the_table_is_damaged(folder, tmp_path, monkeypatch, capsys):
    coordinated(tmp_path)
    seat(folder, holder=None, member_rows=((1, 'claude'), (2, 'claude')))
    broken_table(monkeypatch, tmp_path)
    with pytest.raises(harness_table.HarnessTableError) as damaged:
        harness_table.names()
    before = holder_of(folder)
    with pytest.raises(Refusal) as refused:
        run(tmp_path, 'claim', 'coordinator', sid=SID_B)
    assert str(refused.value) == (f'The harness table {harness_table.TABLE_FILE} cannot be read '
                                  f'({damaged.value.reason}): refused, nothing changed; reinstall Sinter to restore it.')
    assert holder_of(folder) == before
    assert run(tmp_path, 'show', 'coordinator') == 0
    assert capsys.readouterr().out.startswith('coordinator: vacant, revision 1')
    move(folder, '1')
    assert role_fence.push_refusal(folder, CLAUDE_A, CLAUDE_WALK, never_opened) is None  # the holder pushes
    assert check_as(folder, identity.Caller('claude', 'env', (2,), True)) is not None  # a member not holding
