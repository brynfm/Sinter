"""A Codex chat as the holder of a building role, by the user's typed takeover or by release and claim: the work goes to
it and comes back whole, and the seat gives it no push and no Claude chat's rights."""
import dataclasses
import json
import re
import shlex
import threading
from datetime import timedelta

import pytest

import harness_table
import role_fence
import role_identity as identity
import role_note_text as note_text
import sessions_harness
import sessions_key as key
import sessions_msg_members as members
import sessions_msg_send as msg_send
import sessions_msg_store as msg_store
import sessions_role_codex as codex
import sessions_role_release as hand
import sessions_role_seat as seat_mod
import sessions_role_shelf as shelf
import sessions_role_standby as standby
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
import sessions_user_view as user_view
from helpers import directory, listing, NOW, SID_A, SID_B, SID_C
from sessions_adopt import handoff_folders
from sessions_base import Refusal
from sessions_board_activity import _stuck_on_name
from sessions_directory import _owner_name
from sessions_external import PRIVATE_NAMES
from sessions_files import _reading, _writing, load_session_files, Status
from sessions_outside_rows import _stuck_on_shown
from test_role_adopt import CHAT, OLD_CODEX, STAMP, codex_chat
from test_role_commands import CLAUDE_WALK, SHELL_WALK, Console, run
from test_role_identity import claude_record, env_of
from test_role_moves import confirm, ROLE, folder, git, older_copy, work_of  # noqa: F401
from test_role_work import coordinator, job, note, open_of, project, stuck, wait, write_again

THREAD = 'thread-1'
AGAIN = 'codex-0e0e0e0e'  # the chat's id after it joined the message box again
CODEX_WALK = [identity.Proc(10, 1, 'codex.exe', 5, '')]
CODEX_ENV = {members.CODEX_THREAD_ENV: THREAD}
AS_CODEX = ('--harness', 'codex', '--label', 'typed at join', '--chat')
JOIN = ('join', ROLE, *AS_CODEX, CHAT)
COMMAND = re.compile(r'sessions\.py"? role (claim .+)')
REJOIN = re.compile(r'sessions\.py role (join .+?)\. Then: ')
RELEASE = re.compile(r'sessions\.py role (release .+)')
UNDER_CLAUDE = [*CODEX_WALK, *CLAUDE_WALK]


@pytest.fixture
def user(folder, monkeypatch):  # noqa: F811
    """The user's own terminal, an admitted Codex chat called Reviewer, and a list of private names with none in it."""
    (folder / PRIVATE_NAMES).write_text('', encoding='utf-8')
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    with _writing(folder) as conn:
        codex_chat(conn)
        conn.execute('UPDATE chat_members SET thread_hash = ? WHERE member_id = ?', (members._sha(THREAD), CHAT))
    return folder


def damaged_table(*_):
    raise harness_table.HarnessTableError('damaged by the test')


def takeover(tmp_path, to, *more):
    return run(tmp_path, 'claim', ROLE, '--takeover', '--to', to, *more, sid=None)


def turn(tmp_path, monkeypatch, who, *argv, walk=None, extra=None):
    """One seat command of the Codex chat, the user in their own terminal, or the Claude chat with session id `who`.
    `extra`: None takes a variable out."""
    above = walk or {'codex': CODEX_WALK, 'user': SHELL_WALK}.get(who, CLAUDE_WALK)
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: above)
    given = {**(CODEX_ENV if who == 'codex' else {}), **(extra or {})}
    return run(tmp_path, *argv, sid=None if who in ('codex', 'user') else who,
               extra={name: value for name, value in given.items() if value is not None})


def given_to_codex(tmp_path, monkeypatch, capsys):
    """The chat joined, terrain released to it for the first time, not claimed yet: its member id."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    assert run(tmp_path, *JOIN, sid=None) == 0
    member = capsys.readouterr().out.strip()
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)
    listed, code = confirm(tmp_path, capsys, '--to', 'Reviewer')
    assert code == 0 and 'only Claude and Codex chats take this role' in listed
    return member


def carried(conn, row):
    """The ids of everything a move of the role takes along, where row `row` has them."""
    return [open_of(conn, row), *({found[0] for found in conn.execute(query, (row,))} for query in (
        'SELECT id FROM notes WHERE owner = ?', 'SELECT id FROM projects WHERE lead = ?',
        'SELECT session FROM waits WHERE on_session = ?', 'SELECT job FROM waits WHERE session = ?',
        'SELECT session FROM statuses WHERE stuck_on = (SELECT conversation_id FROM sessions WHERE id = ?)'))]


@pytest.mark.parametrize('way', ['linked', 'revoked', 'unlinked', 'older copy', 'older copy, then vacant'])
def test_the_users_takeover_brings_all_work_to_a_codex_chat_and_back(user, tmp_path, monkeypatch, capsys, way):
    with _writing(user) as conn:
        first = job(conn, 1, 'Slope', current=1)
        job(conn, 1, 'River', 'next', next_rank=0)
        note(conn, 1, 'Seed changed', on=first)
        project(conn, 'Rivers', 1)
        wait(conn, 2, 1, SID_A, 'the river')
        stuck(conn, 2, 'the river', SID_A)
        wait(conn, 1, 3, SID_C, 'the rivers')
        before = carried(conn, 1)
        sent = msg_store.insert_message(conn, msg_store.Message(0, '3', 'claude', None, ROLE, 'note', None, 'Mind the moss.',
                                                                'd' * 64, STAMP, None, None, None))
        roles.add_member(conn, roles.Member(ROLE, OLD_CODEX, None, 'codex', None, None, 'Old', STAMP, 'owner', None))
    assert all(before) and takeover(tmp_path, OLD_CODEX) == 1
    assert f'role join {ROLE} --harness codex' in capsys.readouterr().out
    assert run(tmp_path, *JOIN, sid=None) == 0
    member = capsys.readouterr().out.strip()
    if way == 'unlinked':  # moved there before a chat had a row: the work is on the shelf
        with _writing(user) as conn:
            conn.execute('UPDATE role_members SET session_row = NULL WHERE member_id = ?', (member,))
            conn.execute("DELETE FROM sessions WHERE conversation_id = ?", (CHAT,))
            work.move_work(conn, work.planned_move(conn, ROLE, 1, work.NO_SHELF_YET), STAMP)
            roles.move_seat(conn, ROLE, 1, holder=member, reserved_for=None, fence_hash='e' * 64, claim_tip=None, since=STAMP)
            with pytest.raises(Refusal, match='the user moves it'):  # never the seat alone
                hand.for_release(conn, ROLE, roles.binding(conn, ROLE), None, None)
        assert run(tmp_path, *JOIN, sid=None) == 1 and 'waits with the role' in capsys.readouterr().out
    else:
        assert takeover(tmp_path, 'reviewer' if way == 'linked' else CHAT) == 0
        said = capsys.readouterr().out
        assert f'{ROLE} moved to Reviewer (codex), revision 2' in said and 'SINTER_ROLE_FENCE' not in said
        assert codex.OPEN_THERE.format(label='Reviewer', role=ROLE) in said and 'role show' not in said
        with _writing(user) as conn:
            write_again(conn, SID_B)  # the waiting chat's next command keeps what it waits on
            row = store.key_of(conn, CHAT)
            assert carried(conn, row) == before and not any(carried(conn, 1))
            assert work.work_row(conn, ROLE) == row and roles.binding(conn, ROLE).fence_hash is None
            assert conn.execute('SELECT COUNT(*) FROM sessions WHERE conversation_id = ?', (CHAT,)).fetchone()[0] == 1
            assert conn.execute('SELECT 1 FROM jobs WHERE owner = ? AND current = 1', (row,)).fetchone()
        kept = work_of(user)
        monkeypatch.setattr(user_view, 'process_walk', lambda: CODEX_WALK)
        for peek, there in ((True, True), (False, True), (False, False)):  # read once, then not again
            assert msg_send.run_inbox(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), **CODEX_ENV}, NOW, peek, None) == 0
            said = capsys.readouterr().out
            assert (f'm{sent}' in said, 'Mind the moss.' in said) == (there, there)
        assert members.run_leave(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), **CODEX_ENV}, NOW) == 1
        assert members.RELEASE_FIRST.format(role=ROLE) in capsys.readouterr().out
        assert takeover(tmp_path, '1', '--mine', f'j{first}') == 1 and 'own jobs stay by themselves' in capsys.readouterr().out
        assert work_of(user) == kept
    if way == 'revoked':
        monkeypatch.setattr(user_view, 'process_walk', lambda: SHELL_WALK)
        monkeypatch.setattr(members, '_console_owner', lambda env, walk, what: True)
        assert members.run_revoke(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}, NOW, CHAT) == 0
        assert f'role claim {ROLE} --takeover --to' in capsys.readouterr().out
        with _writing(user) as conn:
            codex_chat(conn, AGAIN)
        gone = msg_store.CHAT_GONE
        assert run(tmp_path, 'join', ROLE, *AS_CODEX, AGAIN, sid=None) == 0
        again = capsys.readouterr().out.strip()
        assert takeover(tmp_path, 'reviewer', '--dry-run') == 1  # two of that name: which one is dead is said
        assert f'Reviewer ({member}, {gone})' in (said := capsys.readouterr().out) and f'Reviewer ({again})' in said
        assert run(tmp_path, 'show', ROLE, sid=None) == 0
        lines = [line for line in capsys.readouterr().out.splitlines() if '  member Reviewer' in line]
        assert {(member in line, again in line, gone in line) for line in lines} == {(True, False, True), (False, True, False)}
    if way.startswith('older copy'):  # it moves the seat alone, so the jobs stay with the Codex chat
        older_copy(user, holder='1')
        with _reading(user) as conn:
            [line] = shelf.coordinator_lines(conn, NOW)
            assert '2 open jobs are still with Reviewer' in line and f'role release {ROLE} --to {member}' in line
        if way == 'older copy, then vacant':  # nobody holds it, so nobody could release it
            older_copy(user)
            with _reading(user) as conn:
                line = shelf.left_line(conn, ROLE)
            assert COMMAND.search(line).group(1) == f'claim {ROLE} --takeover --to {member}' and 'has left' not in line
        assert takeover(tmp_path, member) == 0 and "terrain's from now on" in capsys.readouterr().out
    if way == 'revoked':  # possible: the way back for work left there
        assert takeover(tmp_path, '1') == 0 and takeover(tmp_path, member, '--dry-run') == 0
        assert f'  Reviewer {gone}' in capsys.readouterr().out.splitlines() and takeover(tmp_path, member) == 0
    assert takeover(tmp_path, '1') == 0
    with _reading(user) as conn:
        assert carried(conn, 1) == before and shelf.left_line(conn, ROLE) is None and roles.own_job_lists(conn) == {}
        assert not any(open_of(conn, row) for row in (work.shelf_row(conn, ROLE), store.key_of(conn, CHAT)) if row)


@pytest.mark.parametrize('member_is', ['there', 'left', 'left, its chat gone'])
def test_a_role_does_not_take_the_work_another_left_with_the_codex_chat(user, tmp_path, capsys, member_is):
    with _writing(user) as conn:
        left = job(conn, 1, 'Slope', current=1)
    assert run(tmp_path, *JOIN, sid=None) == 0
    member = capsys.readouterr().out.strip()
    assert takeover(tmp_path, CHAT) == 0
    older_copy(user, holder='1')
    assert run(tmp_path, 'join', 'river', '--new', *AS_CODEX, CHAT, sid=None) == 0
    if member_is != 'there':
        assert run(tmp_path, 'leave', ROLE, '--member', member, sid=None) == 0
    if member_is == 'left, its chat gone':
        with _writing(user) as conn:
            msg_store.set_state(conn, CHAT, 'revoked', STAMP, None)
    capsys.readouterr()
    to_river = ('claim', 'river', '--takeover', '--to', CHAT)
    kept = work_of(user)
    assert run(tmp_path, *to_river, sid=None) == 1
    said = capsys.readouterr().out
    assert '1 open job is still with Reviewer (codex), which does not hold terrain' in said and work_of(user) == kept
    again = REJOIN.search(said)
    assert bool(again) == (member_is == 'left')
    if again:  # without it the next command names no member
        assert run(tmp_path, *shlex.split(again.group(1)), sid=None) == 0
    assert run(tmp_path, *COMMAND.search(said).group(1).split(), sid=None) == 0  # the way out it names, and back
    assert takeover(tmp_path, '1') == 0 and run(tmp_path, *to_river, sid=None) == 0
    with _reading(user) as conn:
        assert roles.binding(conn, 'river').revision == 1 and open_of(conn, 1) == {left}
        assert not open_of(conn, store.key_of(conn, CHAT))


@pytest.mark.parametrize('way', ['the users takeover', 'a claim between Claude chats', 'a note an older copy wrote'])
def test_no_codex_chat_is_told_where_a_closed_chats_own_handoff_file_is(user, tmp_path, monkeypatch, capsys, way):
    """That file is a Claude chat's own notes: no private-name check has read it."""
    folder = handoff_folders(tmp_path, SID_A)[0]
    folder.mkdir(parents=True)
    (folder / 'handoff.md').write_text('Next: call Zorbel.', encoding='utf-8')
    own_file = (folder / 'handoff.md').as_posix()
    with _writing(user) as conn:
        job(conn, 1, 'Slope', current=1)
    assert run(tmp_path, *JOIN, sid=None) == 0
    member = capsys.readouterr().out.strip()
    if way == 'a claim between Claude chats':
        monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: True)
        assert turn(tmp_path, monkeypatch, SID_B, 'claim', ROLE, '--because', 'it is closed') == 0
        assert own_file in capsys.readouterr().out
        with _reading(user) as conn:
            assert own_file in '\n'.join(note_text.session_role_lines(conn, SID_B))
    else:
        assert takeover(tmp_path, CHAT) == 0
    if way == 'a note an older copy wrote':
        with _writing(user) as conn:
            conn.execute("UPDATE role_notes SET facts = '{}', text = ?",
                         (f'{note_text.COULD_NOT_WRITE} Its own handoff file: {own_file}',))
    with _writing(user) as conn:  # the seat kept for the chat: its claim shows the note too
        conn.execute('UPDATE role_bindings SET holder = NULL, reserved_for = ?', (member,))
    capsys.readouterr()
    asked = [('show', ROLE), ('show', ROLE, '--json'), ('claim', ROLE)]
    for command in asked:
        assert turn(tmp_path, monkeypatch, 'codex', *command) == 0
        said = capsys.readouterr().out
        assert note_text.COULD_NOT_WRITE in said and 'handoff' not in said, command
    for command in asked[:2]:
        assert turn(tmp_path, monkeypatch, SID_C, *command) == 0
        assert own_file in capsys.readouterr().out


def test_a_role_goes_from_claude_to_codex_and_back_by_release_and_claim(user, tmp_path, monkeypatch, capsys):
    """Twice, from a role that never moved: the work whole each time, nothing left on the Codex row, the newer scope
    note with it."""
    noted = 'SELECT note FROM sessions WHERE id = ?'
    with _writing(user) as conn:
        conn.execute("UPDATE sessions SET note = 'Slopes.' WHERE id = 1")
        first = job(conn, 1, 'Slope', current=1)
        job(conn, 1, 'River', 'next', next_rank=0)
        note(conn, 1, 'Seed changed', on=first)
        project(conn, 'Rivers', 1)
        wait(conn, 2, 1, SID_A, 'the river')
        stuck(conn, 2, 'the river', SID_A)
        wait(conn, 1, 3, SID_C, 'the rivers')
        before = carried(conn, 1)
    member = given_to_codex(tmp_path, monkeypatch, capsys)
    for walk in (CODEX_WALK, SHELL_WALK):  # its own process above it; then the desktop app, where none is seen
        if walk is SHELL_WALK:
            with _writing(user) as conn:
                conn.execute("UPDATE sessions SET note = 'Slopes and rivers.' WHERE id = 1")
            assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', 'Reviewer') == 0
            said = capsys.readouterr().out
            assert f'Open the Codex chat Reviewer and say: take over {ROLE}.' in said and '--takeover' not in said
        assert turn(tmp_path, monkeypatch, 'codex', 'claim', ROLE, walk=walk) == 0
        assert f'you hold {ROLE} now' in capsys.readouterr().out
        with _reading(user) as conn:
            row = store.key_of(conn, CHAT)
            assert carried(conn, row) == before and not any(carried(conn, 1)) and work.work_row(conn, ROLE) == row
            scope = conn.execute(noted, (1,)).fetchone()[0]
            assert conn.execute(noted, (row,)).fetchone()[0] == scope
        assert turn(tmp_path, monkeypatch, 'codex', 'release', ROLE, '--to', 'acme-a', walk=walk) == 0
        assert f'Reviewer: {codex.HELPERS_UNCOUNTED}' in capsys.readouterr().out
        with _reading(user) as conn:
            on_shelf = work.shelf_row(conn, ROLE)
            assert not any(carried(conn, row)) and open_of(conn, on_shelf) == before[0]
            assert [conn.execute(noted, (at,)).fetchone()[0] for at in (on_shelf, row)] == [scope, None]
        assert turn(tmp_path, monkeypatch, SID_A, 'claim', ROLE) == 0
        with _reading(user) as conn:
            assert carried(conn, 1) == before and not any(carried(conn, row))
    with _reading(user) as conn:
        logged = [(found['action'], json.loads(found['detail'])['proof']) for found in conn.execute(
            "SELECT action, detail FROM role_log WHERE member_id = ? AND action IN ('claim', 'release') ORDER BY rowid",
            (member,))]
    assert logged == [('claim', 'walk'), ('release', 'walk'), ('claim', 'env'), ('release', 'env')]
    assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, '--to', member) == 0
    assert turn(tmp_path, monkeypatch, 'codex', 'claim', ROLE) == 0
    older_copy(user, holder='1')  # the seat alone: the jobs stay with the Codex chat
    with _reading(user) as conn:
        [line] = shelf.coordinator_lines(conn, NOW)
    assert turn(tmp_path, monkeypatch, SID_A, *RELEASE.search(line).group(1).split()) == 0  # as printed
    capsys.readouterr()
    assert turn(tmp_path, monkeypatch, 'codex', 'claim', ROLE) == 0
    assert f"Already open there, {ROLE}'s from now on" in capsys.readouterr().out
    assert turn(tmp_path, monkeypatch, 'codex', 'release', ROLE, '--to', '1') == 0
    assert turn(tmp_path, monkeypatch, SID_A, 'claim', ROLE) == 0
    with _reading(user) as conn:
        assert open_of(conn, 1) == before[0] and not open_of(conn, row) and shelf.left_line(conn, ROLE) is None


# why -> (how the role stands, who asks, the command, the refusal's words)
CLAIM, GIVE = ('claim', ROLE), ('release', ROLE, '--to', 'acme-a')
TAKE, TO_MEMBER = (*CLAIM, '--takeover', '--to', '1', '--dry-run'), (*CLAIM, '--takeover', '--to', '{member}')
REFUSED = {
    'not reserved': ('vacant', 'codex', CLAIM, 'nobody holds it: the user gives it to you, in their own terminal: python'),
    'reserved for another': ('for acme-b', 'codex', CLAIM, 'is reserved for acme-b'),
    'held, its chat closed': ('held', 'codex', CLAIM, 'is held by acme-a'),
    'coordinator': ('kept', 'codex', ('claim', 'coordinator'), 'only a Claude member of coordinator claims it'),
    'sub-agent': ('kept', 'codex', CLAIM, members.SUBAGENT_REFUSED),
    'worker under Claude': ('kept', 'codex', CLAIM, members.WORKER_NO_MEMBERSHIP),
    'thread id under Claude, no process found': ('kept', 'codex', CLAIM, members.NOT_MEMBER),
    'unlinked': ('kept', 'codex', CLAIM, 'is not linked to its chat'),
    'left the role': ('kept', 'codex', CLAIM, 'This chat is not a member of'),
    'revoked': ('kept', 'codex', CLAIM, members.NOT_MEMBER),
    'claim --mine': ('kept', 'codex', (*CLAIM, '--mine', 'j1'), 'own jobs stay by themselves'),
    'claim --because': ('kept', 'codex', (*CLAIM, '--because', 'x'), '--because is for'),
    'claim --takeover': ('kept', 'codex', (*CLAIM, '--takeover', '--to', '1'), 'Only the user takes a role over'),
    'takeover, seen by its process alone': ('kept', 'codex', TAKE, 'Only the user takes a role over'),
    'takeover, its session id alone': ('kept', 'codex', TAKE, 'Only the user takes a role over'),
    'takeover to a member that left': ('kept', 'user', TO_MEMBER, 'is not a member of'),
    'takeover to one gone without work': ('kept', 'user', TO_MEMBER, 'is not a member of'),
    'harness table damaged': ('kept', 'codex', CLAIM, 'harness table'),
    'harness table damaged, Claude under Codex': ('kept', SID_A, CLAIM, role_fence.NESTED_REFUSED),
    "another role's jobs there": ('kept', 'codex', CLAIM, 'would take the work of river'),
    'release, not the holder': ('held', 'codex', GIVE, 'acme-a'),
    'release by a sub-agent': ('codex holds', 'codex', GIVE, members.SUBAGENT_REFUSED),
    'release by the revoked': ('codex holds', 'codex', GIVE, members.NOT_MEMBER),
    'release --mine': ('codex holds', 'codex', (*GIVE, '--mine', 'none'), 'A chat that holds two roles'),
    'release of one of two': ('codex holds', 'codex', GIVE, 'holds terrain and river'),
    'release, unlinked': ('codex holds', 'codex', GIVE, 'cannot hand over the work'),
    'to an unlinked member': ('held', SID_A, ('release', ROLE, '--to', '{member}'), 'is not linked to its chat'),
    'to a chat that is gone': ('held', SID_A, ('release', ROLE, '--to', '{member}'), 'It cannot claim'),
    'to a member that left': ('held', SID_A, ('release', ROLE, '--to', '{member}'), 'is not a member of'),
}
UNLINKED = ('unlinked', 'release, unlinked', 'to an unlinked member')
GONE = ('revoked', 'release by the revoked', 'to a chat that is gone', 'takeover to one gone without work')
LEFT_IT = ('left the role', 'to a member that left', 'takeover to a member that left',
           'takeover to one gone without work')
CALLED = {  # why -> (the processes above, what the environment adds or lacks)
    'worker under Claude': (UNDER_CLAUDE, {}),
    'thread id under Claude, no process found': (SHELL_WALK, {identity.SESSION_ENV: SID_A}),
    'sub-agent': (CODEX_WALK, {members.CODEX_SESSION_ENV: 'its-sub-agent'}),
    'release by a sub-agent': (CODEX_WALK, {members.CODEX_SESSION_ENV: 'its-sub-agent'}),
    'takeover, seen by its process alone': (CODEX_WALK, {members.CODEX_THREAD_ENV: None}),
    'takeover, its session id alone': (SHELL_WALK, {members.CODEX_THREAD_ENV: None, members.CODEX_SESSION_ENV: THREAD}),
    'harness table damaged, Claude under Codex': ([*CLAUDE_WALK, *CODEX_WALK], {})}


@pytest.mark.parametrize('why', REFUSED)
def test_what_a_codex_chat_may_not_do_with_a_seat_changes_nothing(user, tmp_path, monkeypatch, capsys, why):
    stands, who, argv, words = REFUSED[why]
    with _writing(user) as conn:
        job(conn, 1, 'Slope', current=1)
    member = given_to_codex(tmp_path, monkeypatch, capsys)
    monkeypatch.setattr(seat_mod, 'setup_first', lambda project, name: False)
    if stands == 'codex holds':
        assert turn(tmp_path, monkeypatch, 'codex', 'claim', ROLE) == 0
    elif stands != 'kept':
        assert turn(tmp_path, monkeypatch, SID_A, 'claim', ROLE) == 0
    if stands in ('vacant', 'for acme-b'):
        assert turn(tmp_path, monkeypatch, SID_A, 'release', ROLE, *(['--to', 'acme-b'] if stands != 'vacant' else [])) == 0
    if stands == 'held':
        monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: True)
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        if why == 'coordinator release':
            roles.add_member(conn, roles.Member('coordinator', '1', 1, 'claude', None, None, 'x', STAMP, 'session', None))
            roles.move_seat(conn, 'coordinator', None, holder='1', reserved_for=None, fence_hash=None, claim_tip=None,
                            since=STAMP)
        if why in UNLINKED:
            conn.execute('UPDATE role_members SET session_row = NULL WHERE member_id = ?', (member,))
        if why in GONE:
            msg_store.set_state(conn, CHAT, 'revoked', STAMP, None)
        if why in LEFT_IT:
            roles.set_left(conn, ROLE, member, STAMP)
        if why in ("another role's jobs there", 'release of one of two'):
            roles.add_member(conn, roles.Member('river', member, None, 'codex', None, None, 'x', STAMP, 'owner', None, CHAT))
            roles.set_row(conn, 'river', member, row)
        if why == 'release of one of two':
            roles.move_seat(conn, 'river', None, holder=member, reserved_for=None, fence_hash=None, claim_tip=None,
                            since=STAMP)
        if why == "another role's jobs there":
            job(conn, row, 'Moss')
            roles.log(conn, STAMP, 'river', 1, member, work.WORK_MOVED, {'target': row})
    capsys.readouterr()
    kept, count = work_of(user), 'SELECT COUNT(*) FROM role_log'
    with _reading(user) as conn:
        logged = conn.execute(count).fetchone()[0]
    walk, extra = CALLED.get(why, (None, None))
    if 'table damaged' in why:
        monkeypatch.setattr(harness_table, 'names', damaged_table)
        monkeypatch.setattr(harness_table, 'get', damaged_table)
    monkeypatch.setattr(codex.Speech, 'shown', lambda self, *texts, by=None: '<' + '\n'.join(texts) + '>')
    argv = [word.format(member=member) for word in argv]
    assert turn(tmp_path, monkeypatch, who, *argv, walk=walk, extra=extra) == 1
    said = capsys.readouterr().out
    assert words in said and work_of(user) == kept
    assert (said[0] + said[-2:] == '<>\n') == (who == 'codex')  # every word to it through the one way out
    with _reading(user) as conn:
        assert conn.execute(count).fetchone()[0] == logged + ('--dry-run' not in argv)
        last = conn.execute('SELECT action, detail FROM role_log ORDER BY rowid DESC LIMIT 1').fetchone()
    if '--dry-run' in argv:
        return
    assert last['action'].endswith(' refused')
    assert ('proof' in json.loads(last['detail'])) == (who == 'codex' and 'coordinator' not in why)


@pytest.mark.parametrize('verb', ['claim', 'release'])
def test_a_chat_revoked_between_plan_and_write_moves_nothing(user, tmp_path, monkeypatch, capsys, verb):
    with _writing(user) as conn:
        job(conn, 1, 'Slope', current=1)
    given_to_codex(tmp_path, monkeypatch, capsys)
    if verb == 'release':
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    capsys.readouterr()
    kept = work_of(user)

    def revoked(project, now):
        with _writing(user) as conn:
            msg_store.set_state(conn, CHAT, 'revoked', STAMP, None)
    monkeypatch.setattr(hand, 'drop_old_snapshots', revoked)
    assert turn(tmp_path, monkeypatch, 'codex', *(CLAIM if verb == 'claim' else GIVE)) == 1
    assert members.NOT_MEMBER in capsys.readouterr().out and work_of(user) == kept


@pytest.mark.parametrize('codex_released', [False, True])
def test_claude_and_codex_claim_at_once_and_the_work_lands_on_one(user, tmp_path, monkeypatch, capsys, codex_released):
    """One claims what was released to it while the other takes its release back."""
    with _writing(user) as conn:
        jobs = {job(conn, 1, 'Slope', current=1), job(conn, 1, 'River')}
    given_to_codex(tmp_path, monkeypatch, capsys)
    if codex_released:
        assert turn(tmp_path, monkeypatch, 'codex', 'claim', ROLE) == 0
        assert turn(tmp_path, monkeypatch, 'codex', 'release', ROLE, '--to', '2') == 0
    claude, claude_row = (SID_B, 2) if codex_released else (SID_A, 1)
    barrier, codes = threading.Barrier(2), {}
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: (
        CODEX_WALK if threading.current_thread().name == 'codex' else CLAUDE_WALK))
    monkeypatch.setattr(seat_mod, '_main_tip', lambda project: barrier.wait(20) and None)  # both planned, none wrote
    capsys.readouterr()
    threads = [threading.Thread(name=name, target=lambda name=name, sid=sid, extra=extra: codes.__setitem__(
        name, run(tmp_path, *CLAIM, sid=sid, extra=extra))) for name, sid, extra in (
            ('codex', None, CODEX_ENV), ('claude', claude, None))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(codes.values()) == [0, 1]
    assert f'{ROLE} is held by' in capsys.readouterr().out
    with _reading(user) as conn:
        rows = {'codex': store.key_of(conn, CHAT), 'claude': claude_row}
        winner = rows[min(codes, key=codes.get)]
        assert work.work_row(conn, ROLE) == winner and open_of(conn, winner) == jobs
        assert not any(open_of(conn, other) for other in (*rows.values(), work.shelf_row(conn, ROLE)) if other != winner)


def test_a_codex_holder_pushes_nothing_and_its_row_is_no_claude_chats(user, tmp_path, monkeypatch):
    """Its seat stays without a token, so neither a push role nor a grant to the role proves it."""
    sha = 'a' * 40
    monkeypatch.setattr(identity, 'BOUND_SESSION', identity.bound_session)  # a claimed id counts by the process's record
    claude_record(tmp_path, pid=CLAUDE_WALK[0].pid, start=CLAUDE_WALK[0].created, sid=SID_B)
    granted = {'granted': '2026-12-23T10:00:00+0000', 'count': 1, 'tasks': 'Roads'}
    with _writing(user) as conn:
        coordinator(conn, grants={SID_A: granted, SID_B: granted})
    assert run(tmp_path, *JOIN, sid=None) == 0 and takeover(tmp_path, CHAT) == 0
    with _writing(user) as conn:
        row = store.key_of(conn, CHAT)
        store.set_key_flag(conn, CHAT, True)
        store.set_setting(conn, role_fence.PUSH_ROLES_KEY, [ROLE])
        store.set_setting(conn, role_fence.PUSH_GRANTS_KEY, [
            {'id': f'g{number}', 'to_kind': kind, 'to': to, 'sha': sha, 'ref': role_fence.GRANT_REF,
             'at': '2026-12-23T10:00:00+00:00', 'expires': '2999-01-01T00:00:00+00:00', 'used': None}
            for number, kind, to in ((1, 'role', ROLE), (2, 'session', str(row)), (3, 'session', '2'))])
        push = role_fence.Push('origin', (role_fence.PushUpdate(sha, role_fence.GRANT_REF, 'b' * 40),), lambda update: True)
        for env, walk in ((CODEX_ENV, CODEX_WALK), ({**CODEX_ENV, identity.SESSION_ENV: CHAT}, CODEX_WALK),
                          ({identity.SESSION_ENV: CHAT}, CLAUDE_WALK), ({identity.SESSION_ENV: SID_B}, CLAUDE_WALK)):
            caller = identity.resolve(env_of(tmp_path, **env), user, walk, conn)
            own = env == {identity.SESSION_ENV: SID_B}  # the control: a like grant to it does count
            assert caller.session_rows == ((2,) if own else ())
            assert role_fence.push_basis(caller, conn, push) == (role_fence.GRANT_BASIS.format(id='g3') if own else None)
        assert codex.is_codex_row(conn, row) and conn.execute('SELECT has_file FROM sessions WHERE id = ?',
                                                              (row,)).fetchone()[0] == 0
        record = json.dumps(store.read_coordinator(conn))
        assert SID_B in record and CHAT not in record
    assert key.is_key(user, CHAT) and not key.is_key(user, SID_B)  # the flag is the row's alone, and no caller has the row


def refused(call, *args):
    with pytest.raises(Refusal) as why:
        call(*args)
    return str(why.value)


def reopened(conn):
    return ' '.join(standby.reopened_lines(conn, job(conn, 1, 'Old')))


def gone_there(conn):
    msg_store.set_state(conn, CHAT, 'revoked', STAMP, None)
    return shelf.coordinator_lines(conn, NOW + timedelta(days=900))[0]


def waiting_there(conn):
    wait(conn, 1, store.key_of(conn, CHAT), CHAT, 'the slope')
    conn.execute('UPDATE sessions SET has_file = 1 WHERE id = 1')


AS_TASK = f'the coordinator gives it work as a task, sessions.py msg send --kind task --to role:{ROLE} '
# place -> (what is read, whether the chat holds the role or it waits for it, what it says, what it must not say)
READ_AS = {
    'resume': (lambda at: sessions_harness.resume_plan(at.root, {'CLAUDE_CONFIG_DIR': str(at.root)}, NOW,
                                                       f'{ROLE}:{at.member}').mode, 'held', 'picker', 'recover'),
    'role line, mode': (lambda at: next(each['chat']['mode'] for each in json.loads(at.shown('--json'))['roles'][0]['members']
                                        if each['member'] == at.member), 'held', 'picker', 'recover'),
    'role line, kept for it': (lambda at: at.shown(), 'waits', f'# then say in that chat:\n    take over {ROLE}\n',
                               '--takeover --to codex'),
    'a role named as a chat': (lambda at: refused(shelf.named_chat, directory(at.root), ROLE), 'held', AS_TASK, 'name Rev'),
    'standby': (lambda at: standby.refusal_for(at.conn, SID_A, 'acme-a'), 'held', AS_TASK, 'Name that chat'),
    'standby, to itself': (lambda at: refused(standby.refuse_own_filing, at.conn, SID_A), 'held', AS_TASK, 'give it to'),
    'standby, a merge': (lambda at: standby.join_refusal(at.conn, 1, [2]), 'held', 'the Codex chat Reviewer does', 'msg send'),
    'standby, from outside': (lambda at: refused(standby.refuse_from_outside, at.conn, SID_A, 'acme-a', str), 'held',
                              'ask the coordinator', 'send it to'),
    'reopened': (lambda at: reopened(at.conn), 'held', f'It stays with acme-a until {ROLE} is back there. ', '--owner'),
    'may claim': (lambda at: str([standby._standby(at.conn, ROLE, row).may_claim for row in (at.row, 1, 2)]), 'waits',
                  '[True, True, False]', '?'),  # kept for it; released it; neither
    'listing, a wait': (lambda at: listing(at.root), 'held, waited on', 'acme-a waits on Reviewer (codex): the wait ends',
                        'not running: '),
    'owner': (lambda at: _owner_name(at.root, directory(at.root), CHAT), 'held', 'Reviewer (codex)', 'codex-'),
    'stuck on it': (lambda at: _stuck_on_name(directory(at.root), CHAT), 'held', 'Reviewer (codex)', 'codex-'),
    'stuck on it, outside row': (lambda at: _stuck_on_shown(at.project, dataclasses.replace(
        next(iter(load_session_files(at.project).values())), status=Status('', (), 'x', '', CHAT)), {}), 'held, waited on',
        'Reviewer (codex)', 'codex-'),
    'start hook, held': (lambda at: '\n'.join(note_text.session_role_lines(at.conn, SID_A)), 'held',
                         'is held by Reviewer (codex) since', '?'),
    'start hook, kept': (lambda at: '\n'.join(note_text.session_role_lines(at.conn, SID_A)), 'waits',
                         f'{ROLE} waits for Reviewer (codex) since', '?'),
    'shelf': (lambda at: shelf.shelf_label(at.conn, ROLE), 'waits', '(waiting for Reviewer (codex))', '?'),
    'waits long': (lambda at: shelf.coordinator_lines(at.conn, NOW + timedelta(days=900))[0], 'waits',
                   f'the user opens that chat and says: take over {ROLE}', 'claim it,'),
    'waits long, its chat gone': (lambda at: gone_there(at.conn), 'waits',
                                  f'sessions.py role claim {ROLE} --takeover --to <chat>', 'take over')}


@dataclasses.dataclass
class At:
    root: object
    project: object
    member: str
    row: int
    conn: object
    shown: object


@pytest.mark.parametrize('place', READ_AS)
def test_a_codex_chats_work_row_is_never_read_as_a_claude_chat(user, tmp_path, monkeypatch, capsys, place):
    """What each reader of that row tells: a command its reader cannot run sends work where nobody sees it."""
    read, state, says, never = READ_AS[place]
    with _writing(user) as conn:
        job(conn, 1, 'Slope', current=1)
    member = given_to_codex(tmp_path, monkeypatch, capsys)
    if state != 'waits':
        assert turn(tmp_path, monkeypatch, 'codex', *CLAIM) == 0
    if state == 'held, waited on':
        with _writing(user) as conn:
            waiting_there(conn)
    capsys.readouterr()

    def shown(*more):
        assert turn(tmp_path, monkeypatch, SID_A, 'show', ROLE, *more) == 0
        return capsys.readouterr().out
    if place in ('standby', 'standby, to itself', 'standby, a merge', 'standby, from outside', 'reopened', 'may claim',
                 'start hook, held', 'start hook, kept', 'shelf', 'waits long', 'waits long, its chat gone'):
        with _writing(user) as conn:
            said = read(At(tmp_path, user, member, store.key_of(conn, CHAT), conn, shown))
    else:
        said = read(At(tmp_path, user, member, 0, None, shown))
    assert says in said and never not in said
