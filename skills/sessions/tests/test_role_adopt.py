"""j614 S6 T2 (n63, P2, P8): Claude sessions join their project role themselves (`role adopt-names` proposes, `register
--join` joins), a Codex role member names its chat (schema 25: role_members.chat_member). Temp project and store
only; walk and console injected (test_role_commands' fixture)."""
import pytest

import role_identity as identity
import sessions
import sessions_chat_view as chat_view
import sessions_msg_store as msg_store
import sessions_role as role
import sessions_role_plan as planning
import sessions_role_store as roles
import sessions_store as store
from helpers import NOW, SID_A, SID_B, SID_C, project, register_env, write_record
from sessions_base import Refusal
from sessions_files import _writing, load_session_files
from test_role_commands import CLAUDE_WALK, SHELL_WALK, Console, folder, never_opened, run  # noqa: F401

STAMP = '2026-12-18T10:00:00Z'
CHAT = 'codex-0a1b2c3d'
OLD_CODEX = 'codex-9f8e7d6c'


def codex_chat(conn, member_id=CHAT, admitted=True):
    """A Codex chat's msg member row (S2 D1), admitted unless told."""
    msg_store.insert_pending(conn, msg_store.ChatMember(member_id, 'codex', 'Reviewer', member_id[-1] * 64, 'pending',
                                                        'c' * 64, STAMP, STAMP, None, None, None, None))
    if admitted:
        msg_store.set_state(conn, member_id, 'member', STAMP, '1')


def schema_24(path):
    """A store in schema 24's shape at `path`: one Codex member, no chat_member column."""
    connection = store.connect(path)
    try:
        store.begin_write(connection)
        store.create(connection)
        roles.add_member(connection, roles.Member('review', OLD_CODEX, None, 'codex', None, None, 'Old', STAMP, 'owner',
                                                  None))
        connection.execute('ALTER TABLE role_members DROP COLUMN chat_member')
        connection.execute('PRAGMA user_version = 24')
        store.commit(connection)
    finally:
        connection.close()


def test_names_give_roles_never_coordinator(folder, tmp_path, capsys):
    with _writing(folder) as conn:
        for sid, name in ((SID_A, 'sntr docs'), (SID_B, 'sntr coordinator')):
            conn.execute("UPDATE sessions SET name = ?, note = 'Works.' WHERE conversation_id = ?", (name, sid))
        conn.execute("INSERT INTO sessions (conversation_id, name, note) VALUES (?, 'helper', 'Helps.')", (SID_C,))
        conn.execute("INSERT INTO sessions (conversation_id, name, note) VALUES ('pi-7c1e9a20', 'pi tests', 'Pi.')")
        conn.execute("INSERT INTO sessions (conversation_id, name, note) VALUES ('5061669f', 'sntr Docs!', 'Bad.')")
    assert run(tmp_path, 'adopt-names') == 0
    assert capsys.readouterr().out.splitlines() == ['sntr docs: sessions.py role join docs --new']
    assert run(tmp_path, 'join', 'docs', '--new') == 0  # joined already: no line; a known role needs no --new
    with _writing(folder) as conn:
        conn.execute("UPDATE sessions SET name = 'acme docs' WHERE conversation_id = ?", (SID_B,))
    capsys.readouterr()
    assert run(tmp_path, 'adopt-names') == 0
    assert capsys.readouterr().out.splitlines() == ['acme docs: sessions.py role join docs']
    with _writing(folder) as conn:  # read only: proposals write nothing
        assert [m.member_id for m in roles.members(conn, 'docs')] == ['1']


def test_join_stays_self_only(folder, tmp_path, capsys):
    assert run(tmp_path, 'join', 'docs', '--new') == 0
    assert run(tmp_path, 'join', 'docs', sid=None) == 1  # nothing proves a session: never another's join
    assert capsys.readouterr().out.splitlines()[-1] == role.NOT_SESSION
    with pytest.raises(Refusal, match='--harness codex'):  # a session never names a chat for itself
        run(tmp_path, 'join', 'docs', '--chat', CHAT)
    with _writing(folder) as conn:
        assert [m.member_id for m in roles.members(conn, 'docs')] == ['1']
        assert roles.binding(conn, 'docs') is None  # a join never claims a seat


def test_register_join_joins_and_role_keeps_its_meaning(tmp_path, monkeypatch, capsys):
    root = project(tmp_path)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    with _writing(root) as conn:  # docs exists (a vacant seat): no --new needed
        roles.move_seat(conn, 'docs', None, holder=None, reserved_for=None, fence_hash=None, claim_tip=None,
                        since=STAMP)
    write_record(tmp_path, 100, SID_A, name='sntr docs')
    env = register_env(tmp_path, SID_A, 100)
    assert sessions.run_register(tmp_path, env, NOW, 'Writes the docs.', role='pm', join='docs') == 0
    with _writing(root) as conn:
        row = conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (SID_A,)).fetchone()[0]
        assert [m.member_id for m in roles.members(conn, 'docs')] == [str(row)]
        assert roles.binding(conn, 'docs').holder is None  # joined, never claimed
        assert roles.binding(conn, 'pm') is None and roles.members(conn, 'pm') == []  # --role: the core role only
    assert load_session_files(root)[SID_A].role == 'pm'
    assert f'joined docs as member {row}' in capsys.readouterr().out
    assert sessions.run_register(tmp_path, env, NOW, 'Writes the guides.', join='nosuch') == 0  # refused: one line
    assert capsys.readouterr().out.splitlines()[-1] == role.REGISTER_NO_SUCH_ROLE.format(name='nosuch')
    assert load_session_files(root)[SID_A].note == 'Writes the guides.'  # the registration stands


def test_the_typed_codes_question_names_the_chat_that_will_read_the_roles_messages(folder, tmp_path, monkeypatch,
                                                                                   capsys):
    """Fault: the user types a code for a chat they did not mean; the code is the only proof of the link."""
    asked = []

    class Asked(Console):
        def ask(self, prompt, seconds):
            asked.append(prompt)
            return super().ask(prompt, seconds)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', Asked)
    with _writing(folder) as conn:
        codex_chat(conn)
        conn.execute('UPDATE chat_members SET label = ?', ('Plans\n\x1b[2K the day',))
        roles.add_member(conn, roles.Member('coordinator', OLD_CODEX, None, 'codex', None, None, 'Old', STAMP, 'owner',
                                            None))
    assert run(tmp_path, 'join', 'coordinator', '--harness', 'codex', '--label', 'x', '--chat', CHAT, sid=None) == 0
    member = capsys.readouterr().out.strip()
    named = msg_store.chat_named(the_chat(folder))
    assert CHAT in named and named.startswith('Plans ') and named.isprintable()
    assert f'to join the Codex chat {named} to coordinator:' in asked[-1]
    for to, chat in ((member, f'the chat {named}'), (OLD_CODEX, planning.NO_CHAT_READS)):
        args = sessions.build_parser().parse_args(['role', 'claim', 'coordinator', '--takeover', '--to', to])
        assert planning.plan_takeover(tmp_path, folder, args, {}).asked == f'{to}, {chat}'


def the_chat(folder):
    with _writing(folder) as conn:
        return msg_store.chat_member(conn, CHAT)


def test_codex_member_links_its_chat(folder, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    with _writing(folder) as conn:
        codex_chat(conn)
        roles.add_member(conn, roles.Member('review', OLD_CODEX, None, 'codex', None, None, 'Old', STAMP, 'owner', None))
    codex = ('join', 'review', '--harness', 'codex', '--label', 'Reviewer', '--chat')
    assert run(tmp_path, *codex, 'codex-ffffffff', sid=None) == 1  # no such chat: refused before the owner prompt
    assert capsys.readouterr().out.strip() == role.NO_CHAT.format(chat='codex-ffffffff')
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, *codex, CHAT, sid=None) == 0
    member_id = capsys.readouterr().out.strip()
    assert run(tmp_path, *codex, CHAT, sid=None) == 0 and capsys.readouterr().out.strip() == member_id  # rejoin
    with _writing(folder) as conn:
        assert roles.member(conn, 'review', member_id).chat_member == CHAT
        assert chat_view._seats(conn)[CHAT] == ('review', False)  # the Codex chat's row reads its role
    assert run(tmp_path, 'show', 'review') == 0
    shown = {line.split()[1]: line for line in capsys.readouterr().out.splitlines() if line.startswith('  member ')}
    assert role.CHAT_UNKNOWN in shown[OLD_CODEX] and role.CHAT_UNKNOWN not in shown[member_id]


def test_upgrade_adds_chat_member(tmp_path):
    schema_24(tmp_path / 'old' / store.DB_NAME)
    connection = store.connect(tmp_path / 'old' / store.DB_NAME)
    try:
        before = [tuple(found) for found in connection.execute('SELECT * FROM role_members')]
        store.begin_write(connection)
        store.upgrade(connection, store.version(connection))
        store.commit(connection)
        assert store.version(connection) == store.SCHEMA_VERSION >= 25
        after = [tuple(found) for found in connection.execute('SELECT * FROM role_members')]
        assert [found[:-1] for found in after] == before and [found[-1] for found in after] == [None]
        assert roles.member(connection, 'review', OLD_CODEX).chat_member is None
    finally:
        connection.close()


def test_a_schema_24_store_reads_members_without_chat_member(tmp_path):
    """Review T2R7: a foreign read never upgrades; a store still at 24 reads its members, chat_member None."""
    schema_24(tmp_path / store.DB_NAME)
    connection = store.connect(tmp_path / store.DB_NAME)
    try:
        assert store.version(connection) == 24
        found = roles.members(connection, 'review')
        assert [(m.member_id, m.label, m.chat_member) for m in found] == [(OLD_CODEX, 'Old', None)]
        assert roles.member(connection, 'review', OLD_CODEX).chat_member is None
    finally:
        connection.close()


def test_chat_must_be_admitted(folder, tmp_path, monkeypatch, capsys):
    """Review T2R5: a pending (or left, revoked) chat is never linked; refused before the owner prompt."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', never_opened)
    with _writing(folder) as conn:
        codex_chat(conn, 'codex-0e0e0e0e', admitted=False)
    assert run(tmp_path, 'join', 'review', '--new', '--harness', 'codex', '--label', 'Reviewer', '--chat',
               'codex-0e0e0e0e', sid=None) == 1
    assert capsys.readouterr().out.strip() == role.NO_CHAT.format(chat='codex-0e0e0e0e')
    with _writing(folder) as conn:
        assert roles.members(conn, 'review') == []


def test_owner_drops_an_unlinked_codex_member(folder, tmp_path, monkeypatch, capsys):
    """Review T2R2: `role leave ROLE --member ID` is the owner's alone (a session's is refused), never the holder."""
    with _writing(folder) as conn:
        roles.add_member(conn, roles.Member('review', OLD_CODEX, None, 'codex', None, None, 'Old', STAMP, 'owner', None))
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    assert run(tmp_path, 'leave', 'review', '--member', OLD_CODEX) == 1  # a Claude session: no owner proof
    assert capsys.readouterr().out.strip() == role.OWNER_ONLY
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    assert run(tmp_path, 'leave', 'review', '--member', OLD_CODEX, sid=None) == 0
    with _writing(folder) as conn:
        assert roles.member(conn, 'review', OLD_CODEX).left_at is not None
    capsys.readouterr()
    assert run(tmp_path, 'leave', 'review', '--member', OLD_CODEX, sid=None) == 1  # gone already
    assert capsys.readouterr().out.strip() == role.NOT_MEMBER_ID.format(member=OLD_CODEX, role='review')
