"""j614 S2b T6: schema 24 makes each `externals` `pi:<role>` a project role, a bound Pi row its member (risky: a data
migration). Every table but the role tables unchanged (jobs, outbox, grants, sessions, externals); branch and worktree
are files the migration never touches. One temp store per test, through sessions_store's own upgrade.
T7: `pi session join` and the owner's `role claim --takeover` move a seat between Pi and other tools (risky: seat
moves): free or holder-gone seats taken, live holders refused naming the owner's command, a move from or to a Pi member
followed by its row's name, state `bound`, wake file and one hook line; only the seat moves.
T8: `/sinter-join` with no role: `pi session roles` names the role to retake after /new, else the free roles (no role
power); the hook's hint reads the same seats."""
import importlib.util
import json
import os
from pathlib import Path

import outside_hook_core as core

import pytest

import role_identity as identity
import sessions_external as external
import sessions_pi_roles_migrate as pi_roles
import sessions_pi_seat as pi_seat
import sessions_role
import sessions_role_seat as role_seat
import sessions_role_store as roles
import sessions_store as store
import sessions_files
import sessions_pi_session
from helpers import alive, me, NOW, SID_C, sessions
from sessions_base import Refusal
from outside_cases import PI_MARK, pi_session_file
from test_pi_session_verbs import (CHAT_A, CHAT_B, NAME, PREFIX, ROLE, named, pi, pi_board, repo,  # noqa: F401
                                   state as pi_state, state_path, tree_of)
from test_role_commands import SHELL_WALK, Console, run as role_run

STAMP = '2026-12-17T09:00:00Z'
PI_ROW = 'pi-7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'
CLAUDE = '0b1c2d3e-4f50-4617-8293-a4b5c6d7e8f9'
ROLE_TABLES = ('role_members', 'role_bindings', 'role_notes', 'role_log')


@pytest.fixture
def conn(tmp_path):
    """A schema 23 store with `pi:helper` listed and a Claude session; rolled back after."""
    connection = store.connect(tmp_path / store.DB_NAME)
    store.begin_write(connection)
    store.create(connection)
    connection.execute('PRAGMA user_version = 23')
    connection.execute("INSERT INTO externals (name, added_at) VALUES ('pi:helper', ?)", (STAMP,))
    connection.execute('INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (1, ?, ?, 1)',
                       (CLAUDE, 'Builder'))
    yield connection
    store.rollback(connection)
    connection.close()


def bind_pi(conn, name='pi:helper'):
    """A Pi row joined as `name`, with an open job, an outbox item and the coordinator's grant keyed as today."""
    conn.execute('INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (2, ?, ?, 1)', (PI_ROW, name))
    store.new_job(conn, 2, 'Map the parser', 'build', STAMP, 'session', True)
    conn.execute('INSERT INTO outbox (to_name, from_session, from_name, text, created_at) VALUES (?, ?, ?, ?, ?)',
                 (name, CLAUDE, 'Builder', 'Look at the map.', STAMP))
    grant = {'name': name, 'count': 2, 'tasks': 'two jobs', 'granted': STAMP, 'pid': None, 'procStart': None}
    conn.execute('INSERT INTO coordinator (only, data) VALUES (1, ?)',
                 (json.dumps({'holder': CLAUDE, 'grants': {PI_ROW: grant}}),))


def tables(conn, but=ROLE_TABLES):
    names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {name: sorted(tuple(row) for row in conn.execute(f'SELECT * FROM {name}'))
            for name in names if name not in but and name != 'sqlite_sequence'}


def role_rows(conn):
    return {name: sorted(tuple(row) for row in conn.execute(f'SELECT * FROM {name}')) for name in ROLE_TABLES}


def test_bound_pi_helper_becomes_member_and_holder_all_else_kept(conn, tmp_path):
    bind_pi(conn)
    before = tables(conn)  # branch pi/helper and worktree pi-helper: files the migration never opens (no I/O)
    store.upgrade(conn, 23)
    assert store.version(conn) == store.SCHEMA_VERSION >= 24  # 25 (j614 S6) adds role_members.chat_member
    assert tables(conn) == before  # job, outbox item, grant, Pi row name, externals row: as they were
    seat = roles.binding(conn, 'helper')
    assert seat.holder == PI_ROW and seat.revision == 1
    member = roles.member(conn, 'helper', PI_ROW)
    assert (member.harness, member.session_row, member.left_at) == ('pi', 2, None)
    view = sessions_role._seat_view(conn, 'helper')  # the seam `role show helper` prints from (the verb not run)
    assert view['holder']['member'] == PI_ROW and view['holder']['harness'] == 'pi'


def test_unbound_external_becomes_a_vacant_role(conn):
    store.upgrade(conn, 23)
    seat = roles.binding(conn, 'helper')
    assert seat is not None and seat.holder is None and seat.reserved_for is None
    assert roles.members(conn, 'helper') == []


def test_live_other_tool_holder_kept_pi_added_as_member(conn, tmp_path):
    conn.execute('INSERT INTO role_members (role, member_id, session_row, harness, pid, proc_start, label, joined_at, '
                 "joined_how, left_at) VALUES ('helper', '1', 1, 'claude', 4100, 'x', 'Builder', ?, 'session', NULL)",
                 (STAMP,))
    roles.move_seat(conn, 'helper', None, holder='1', reserved_for=None, fence_hash=None, claim_tip=None, since=STAMP)
    bind_pi(conn)
    state = core.state_file(core.pi_state_dir(os.environ), PI_ROW)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({'project': str(tmp_path), 'bound': {'name': 'pi:helper', 'tree': 'x'}}), encoding='utf-8')
    store.upgrade(conn, 23)
    seat = roles.binding(conn, 'helper')
    assert seat.holder == '1' and seat.revision == 1
    assert conn.execute('SELECT name FROM sessions WHERE id = 2').fetchone()[0] is None  # review I2: one party acts
    assert 'bound' in json.loads(state.read_text(encoding='utf-8'))  # review M8: dropped only once the upgrade commits
    store.commit(conn)
    assert 'bound' not in json.loads(state.read_text(encoding='utf-8'))
    assert conn.execute('SELECT COUNT(*) FROM jobs WHERE owner = 2').fetchone()[0] == 1  # its job stays
    assert roles.member(conn, 'helper', PI_ROW) is not None
    logged = [json.loads(detail) for (detail,) in conn.execute(
        "SELECT detail FROM role_log WHERE role = 'helper' AND action = ?", (pi_roles.MIGRATED,))]
    assert logged and logged[-1]['kept'] == '1' and logged[-1]['member'] == PI_ROW


def test_upgrade_rolled_back_keeps_bound_and_off_shape_row_skipped(conn, tmp_path):
    """Review M8: a rollback undoes the unbind and leaves `bound`. M6: a `PI-...` id (off core.ROW_ID) is no Pi row:
    the upgrade neither raises on it nor unbinds it."""
    conn.execute('INSERT INTO role_members (role, member_id, session_row, harness, pid, proc_start, label, joined_at, '
                 "joined_how, left_at) VALUES ('helper', '1', 1, 'claude', 4100, 'x', 'Builder', ?, 'session', NULL)",
                 (STAMP,))
    roles.move_seat(conn, 'helper', None, holder='1', reserved_for=None, fence_hash=None, claim_tip=None, since=STAMP)
    bind_pi(conn)
    conn.execute("INSERT INTO sessions (id, conversation_id, name, has_file) VALUES (3, 'PI-x y', 'pi:helper', 1)")
    state = core.state_file(core.pi_state_dir(os.environ), PI_ROW)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({'project': str(tmp_path), 'bound': {'name': 'pi:helper', 'tree': 'x'}}), encoding='utf-8')
    store.upgrade(conn, 23)
    assert conn.execute('SELECT name FROM sessions WHERE id = 3').fetchone()[0] == 'pi:helper'
    assert roles.member(conn, 'helper', 'PI-x y') is None
    store.rollback(conn)
    assert 'bound' in json.loads(state.read_text(encoding='utf-8'))


def test_bound_left_by_a_held_state_lock_healed_by_leave(pi_board, tmp_path, monkeypatch):
    """Review M7: the upgrade's drop of `bound` meets the chat's state lock held past a writer's wait: the row is
    unnamed, the seat another's, `bound` still there; the chat's `pi session leave` drops it."""
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    claude_member(pi_board)  # the seat now a Claude member's
    monkeypatch.setattr(pi_roles, 'STATE_LOCK_WAIT_S', 0.1)
    with core.locked(core.lock_file(state_path())):  # held through the commit: the drop after it is refused
        with sessions._writing(pi_board) as conn:
            pi_roles._unbind(conn, store.key_of(conn, ROW_A), ROW_A, NAME)
    assert named(pi_board) is None and pi_state()['bound']['name'] == NAME
    assert pi(tmp_path, 'leave') == 0
    assert 'bound' not in pi_state() and seat_of(pi_board).holder == CLAUDE_MEMBER


def test_role_power_gets_no_binding(conn):
    """A vacant coordinator binding would hide the project's coordinator (role_store.mirror_fields)."""
    conn.execute("INSERT INTO externals (name, added_at) VALUES ('pi:coordinator', ?)", (STAMP,))
    store.upgrade(conn, 23)
    assert roles.binding(conn, 'coordinator') is None


def test_second_run_changes_nothing(conn):
    bind_pi(conn)
    conn.execute("INSERT INTO externals (name, added_at) VALUES ('pi:mapper', ?)", (STAMP,))
    store.upgrade(conn, 23)
    after = role_rows(conn)
    pi_roles.migrate(conn)
    assert role_rows(conn) == after


# -- T7: /sinter-join and seat moves ----------------------------------------------------------------------------------

HOOK_FILE = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'pi_session_hook.py'
ROW_A, ROW_B = 'pi-' + CHAT_A, 'pi-' + CHAT_B
CLAUDE_MEMBER, CLAUDE_LABEL = '1', 'builder'


def owner_command(row=ROW_A):
    return f'{PREFIX} role claim {ROLE} --takeover --to {row}'


def seat_of(board):
    with sessions._reading(board) as conn:
        return roles.binding(conn, ROLE)


def claude_member(board, holds=True, reserved=None):
    """A Claude member of the role; `holds`: its seat (a binding moved from whatever is there)."""
    with sessions._writing(board) as conn:
        roles.add_member(conn, roles.Member(ROLE, CLAUDE_MEMBER, 1, 'claude', 4100, 'x', CLAUDE_LABEL, STAMP,
                                            'session', None))
        if holds or reserved:
            seat = roles.binding(conn, ROLE)
            roles.move_seat(conn, ROLE, seat.revision if seat else None, holder=CLAUDE_MEMBER if holds else None,
                            reserved_for=reserved, fence_hash=None, claim_tip=None, since=STAMP)


def owner_takeover(tmp_path, monkeypatch, to):
    """The user's own console (no harness above, the typed code right): `role claim mapper --takeover --to <to>`."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: SHELL_WALK)
    monkeypatch.setattr(identity, 'open_console', lambda: Console())
    return role_run(tmp_path, 'claim', ROLE, '--takeover', '--to', to, sid=None)


def hook_turn(board, tmp_path):
    """The Pi chat's next turn as its extension asks the hook (the shipped file, loaded apart)."""
    spec = importlib.util.spec_from_file_location('pi_session_hook_for_roles', HOOK_FILE)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    env = {'SINTER_PI_STATE': os.environ['SINTER_PI_STATE'], core.PI_MARK_ENV: PI_MARK}
    answer = hook.reply('turn', CHAT_A, str(board), str(pi_session_file(CHAT_A)), None, env, NOW,
                        prefix_files=(tmp_path / 'skill' / 'pi-command.json',))
    return hook, answer


@pytest.mark.parametrize('before', ['free', 'claude gone'])
def test_join_takes_a_free_seat_or_one_whose_holder_is_gone(pi_board, tmp_path, monkeypatch, before):
    """Free -> the Pi chat holds it. Ruling M1: a migrated Pi member (name cleared, member only) under a Claude holder
    whose process is gone joins and holds it; the Claude member stays a member (as after role claim)."""
    if before == 'claude gone':
        assert pi(tmp_path, 'join', '--role', ROLE) == 0 and pi(tmp_path, 'leave') == 0  # A: a row, no name
        claude_member(pi_board)
        with sessions._writing(pi_board) as conn:  # the migration's shape: A a member only (joined_how migration)
            roles.add_member(conn, pi_roles.pi_member(ROLE, ROW_A, store.key_of(conn, ROW_A), NAME, STAMP,
                                                      pi_roles.JOINED_HOW))
        monkeypatch.setattr(role_seat, 'holder_gone', lambda conn, held, records, state_of: True)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    seat = seat_of(pi_board)
    assert seat.holder == ROW_A and named(pi_board) == NAME and pi_state()['bound']['name'] == NAME
    with sessions._reading(pi_board) as conn:
        assert roles.member(conn, ROLE, ROW_A).left_at is None
        if before == 'claude gone':
            assert roles.member(conn, ROLE, CLAUDE_MEMBER).left_at is None
            detail = json.loads(conn.execute("SELECT detail FROM role_log WHERE action = 'takeover' ORDER BY rowid DESC "
                                             'LIMIT 1').fetchone()[0])
            assert detail['from'] == CLAUDE_MEMBER and detail['holderGone'] is True


@pytest.mark.parametrize('holder', ['claude', 'pi', 'reserved'])
def test_held_seat_refused_naming_the_owner_command(pi_board, tmp_path, capsys, monkeypatch, holder):
    """A live holder of any tool, or a seat reserved for another: exit 2, one line naming the owner's takeover command
    to this Pi member; nothing written, no tree (no confirm route: decision 2026-12-13)."""
    monkeypatch.setattr(role_seat, 'holder_gone', lambda conn, held, records, state_of: False)
    if holder == 'pi':
        assert pi(tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == 0
    else:
        claude_member(pi_board, holds=holder == 'claude', reserved=CLAUDE_MEMBER if holder == 'reserved' else None)
    before = seat_of(pi_board)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    out = capsys.readouterr().out.strip()
    assert out.count('\n') == 0 and out.endswith(owner_command()), out
    if holder != 'pi':
        assert f'{CLAUDE_LABEL} (claude member {CLAUDE_MEMBER})' in out
    assert seat_of(pi_board) == before and named(pi_board) is None and 'bound' not in pi_state()
    assert holder == 'pi' or not tree_of(pi_board).exists()


def test_coordinator_refused_for_a_pi_chat(pi_board, tmp_path, capsys):
    """Role powers: never a Pi chat's this slice (it cannot read the board or act on them)."""
    with sessions._reading(pi_board) as conn:
        before = roles.binding(conn, 'coordinator')
    assert pi(tmp_path, 'join', '--role', 'coordinator') == 2
    assert capsys.readouterr().out.strip() == pi_seat.POWER_ROLE.format(role='coordinator')
    with sessions._reading(pi_board) as conn:
        assert roles.binding(conn, 'coordinator') == before and roles.member(conn, 'coordinator', ROW_A) is None
    assert named(pi_board) is None


def test_owner_moves_the_seat_off_a_pi_holder_and_back(pi_board, tmp_path, capsys, monkeypatch):
    """Review focus 4. Reverse: the owner's takeover from the Pi holder to a Claude member clears the Pi row's name,
    `bound` and wake file in that write; its next turn tells it once; `role show` names the new holder; its open job
    stays its own (the seat only). Forward: the owner's takeover back to the Pi member names its row and leaves a
    placeholder `bound` (no tree: writes refused) until its join makes the tree."""
    monkeypatch.chdir(pi_board)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    claude_member(pi_board, holds=False)
    with sessions._writing(pi_board) as conn:
        key = store.key_of(conn, ROW_A)
        job = store.new_job(conn, key, 'Map the parser', 'build', STAMP, 'session', True)
    wake = core.wake_file(ROW_A, Path(os.environ['SINTER_PI_STATE']))
    wake.write_text('', encoding='utf-8')
    capsys.readouterr()
    assert owner_takeover(tmp_path, monkeypatch, CLAUDE_MEMBER) == 0
    assert seat_of(pi_board).holder == CLAUDE_MEMBER
    assert named(pi_board) is None and 'bound' not in pi_state() and not wake.exists()
    with sessions._reading(pi_board) as conn:
        assert [found['id'] for found in store.open_jobs(conn, key)] == [job]
        assert roles.member(conn, ROLE, ROW_A).left_at is None  # still a member: its msg reads
    hook, answer = hook_turn(pi_board, tmp_path)
    assert answer['bound'] is False
    assert answer['lines'][0] == hook.SEAT_LOST.format(name=NAME, to=CLAUDE_LABEL)
    assert not any('moved' in line for line in hook_turn(pi_board, tmp_path)[1]['lines'])  # once
    capsys.readouterr()
    assert role_run(tmp_path, 'show', ROLE, sid=None) == 0
    assert capsys.readouterr().out.startswith(f'{ROLE}: held by {CLAUDE_MEMBER} (claude)')

    assert owner_takeover(tmp_path, monkeypatch, ROW_A) == 0
    assert seat_of(pi_board).holder == ROW_A and named(pi_board) == NAME
    assert pi_state()['bound'] == {'name': NAME, 'tree': ''}  # a placeholder: the hook's path refuses writes
    _, answer = hook_turn(pi_board, tmp_path)
    assert answer['bound'] is True and hook.SEAT_GAINED.format(name=NAME, role=ROLE) in answer['lines']
    assert pi(tmp_path, 'join', '--role', ROLE) == 0  # same row, same name: the tree made, `bound` rewritten
    assert Path(pi_state()['bound']['tree']).resolve() == tree_of(pi_board).resolve()


def test_owner_move_to_a_pi_member_joined_elsewhere_refused(pi_board, tmp_path, capsys, monkeypatch):
    """A Pi member holding another role's name is no target: nothing moves (one Pi chat, one name)."""
    monkeypatch.chdir(pi_board)
    claude_member(pi_board)
    with sessions._writing(pi_board) as conn:
        store.add_external(conn, 'pi:scout', STAMP)
    assert pi(tmp_path, 'join', '--role', 'scout') == 0
    with sessions._writing(pi_board) as conn:
        roles.add_member(conn, pi_roles.pi_member(ROLE, ROW_A, store.key_of(conn, ROW_A), NAME, STAMP, 'extension'))
    before = seat_of(pi_board)
    capsys.readouterr()
    assert owner_takeover(tmp_path, monkeypatch, ROW_A) == 1
    assert capsys.readouterr().out.strip() == pi_seat.TO_OTHER_ROLE.format(member=ROW_A, held='pi:scout')
    assert seat_of(pi_board) == before and named(pi_board) == 'pi:scout'


def test_rejoin_refused_when_the_owner_moved_the_seat_during_make_tree(pi_board, tmp_path, capsys, monkeypatch):
    """Review I1: the holder's own re-join re-reads the seat in its write; the owner's takeover landing while the tree
    is made -> SEAT_CHANGED, no `bound` put back (never two holders in effect)."""
    monkeypatch.chdir(pi_board)
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    claude_member(pi_board, holds=False)
    real = sessions_pi_session.make_tree

    def racing(project, role, made=None):
        saved, sessions_files._WRITES = sessions_files._WRITES, None  # the owner's own process: no shared scope
        try:
            assert owner_takeover(tmp_path, monkeypatch, CLAUDE_MEMBER) == 0
        finally:
            sessions_files._WRITES = saved
        return real(project, role, made)
    monkeypatch.setattr(sessions_pi_session, 'make_tree', racing)
    capsys.readouterr()
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert capsys.readouterr().out.strip().endswith(sessions_pi_session.SEAT_CHANGED.format(role=ROLE))
    assert seat_of(pi_board).holder == CLAUDE_MEMBER and named(pi_board) is None and 'bound' not in pi_state()


def test_gone_verdict_judged_again_in_the_write(pi_board, tmp_path, capsys, monkeypatch):
    """Review N1: gone at the read, running again by the write (resumed during make_tree) -> refused, seat kept."""
    claude_member(pi_board)
    verdicts = iter([True, False])
    monkeypatch.setattr(role_seat, 'holder_gone', lambda conn, held, records, state_of: next(verdicts))
    before = seat_of(pi_board)
    assert pi(tmp_path, 'join', '--role', ROLE) == 2
    assert capsys.readouterr().out.strip().endswith(owner_command())
    assert seat_of(pi_board) == before and named(pi_board) is None


def test_owner_move_to_a_pi_target_refused_without_a_row_or_for_a_role_power(pi_board, tmp_path, capsys, monkeypatch):
    """target_refusal: a Pi member with no session row; a role power (coordinator) -> refused, nothing moved."""
    monkeypatch.chdir(pi_board)
    ghost = 'pi-0f0e0d0c-0b0a-4909-8807-060504030201'
    with sessions._writing(pi_board) as conn:
        roles.add_member(conn, pi_roles.pi_member(ROLE, ghost, None, NAME, STAMP, 'extension'))
        roles.add_member(conn, pi_roles.pi_member('coordinator', ghost, None, 'pi:coordinator', STAMP, 'extension'))
        before = roles.binding(conn, 'coordinator')
    capsys.readouterr()
    assert owner_takeover(tmp_path, monkeypatch, ghost) == 1
    assert capsys.readouterr().out.strip() == pi_seat.TO_NO_ROW.format(member=ghost)
    assert seat_of(pi_board) is None or seat_of(pi_board).holder != ghost
    assert role_run(tmp_path, 'claim', 'coordinator', '--takeover', '--to', ghost, sid=None) == 1
    assert capsys.readouterr().out.strip() == pi_seat.POWER_ROLE.format(role='coordinator')
    with sessions._reading(pi_board) as conn:
        assert roles.binding(conn, 'coordinator') == before


def test_owner_move_undone_when_the_new_pi_holder_cannot_be_written(pi_board, tmp_path, monkeypatch):
    """Review N4: Pi to Pi, the target's state another project's -> refused after the old holder's side ran: the
    transaction rolls back and the undo puts A's `bound` back; its name, seat and wake file intact."""
    monkeypatch.chdir(pi_board)
    with sessions._writing(pi_board) as conn:
        store.add_external(conn, 'pi:scout', STAMP)
    assert pi(tmp_path, 'join', '--role', 'scout', chat=CHAT_B) == 0 and pi(tmp_path, 'leave', chat=CHAT_B) == 0
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions._writing(pi_board) as conn:
        roles.add_member(conn, pi_roles.pi_member(ROLE, ROW_B, store.key_of(conn, ROW_B), NAME, STAMP, 'extension'))
    other = pi_state(CHAT_B)
    other['project'] = str(tmp_path / 'elsewhere')
    core.state_file(Path(os.environ['SINTER_PI_STATE']), ROW_B).write_text(json.dumps(other), encoding='utf-8')
    wake = core.wake_file(ROW_A, Path(os.environ['SINTER_PI_STATE']))
    wake.write_text('', encoding='utf-8')
    bound = pi_state()['bound']
    with pytest.raises(Refusal):
        owner_takeover(tmp_path, monkeypatch, ROW_B)
    assert seat_of(pi_board).holder == ROW_A and named(pi_board) == NAME and named(pi_board, CHAT_B) is None
    assert pi_state()['bound'] == bound and core.KEY_SEAT_MOVED not in pi_state() and wake.exists()


# -- T8: /sinter-join with no role (`pi session roles`, sessions_pi_pick) ----------------------------------------------

CHAT_C = 'c3d4e5f6-0718-4293-a4b5-c6d7e8f90a1b'
SEEN, ENDED = '2026-12-17T09:30:00Z', '2026-12-17T09:40:00Z'  # the old session's last hook call, then its shutdown


def roles_line(tmp_path, capsys, chat=CHAT_A, previous=None):
    """`pi session roles` as the extension runs it: its one JSON line."""
    capsys.readouterr()
    assert pi(tmp_path, 'roles', *([f'--previous={previous}'] if previous is not None else []), chat=chat) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_bare_join_after_new_retakes_the_role_the_window_held(pi_board, tmp_path, capsys):
    """/new: the old runtime's shutdown marks the new row its successor; `roles --previous <old file>` names the role
    to retake, and the join takes the seat over (the hook reads the binding from the seat). Another window given the
    same file: no retake, the role held; no previous file: no retake, the marked role listed free."""
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    data = {**pi_state(), core.KEY_SEEN_AT: SEEN, core.KEY_SUCCESSOR: ROW_B, core.KEY_ENDED_AT: ENDED}
    state_path().write_text(json.dumps(data), encoding='utf-8')
    previous = str(pi_session_file(CHAT_A))
    assert roles_line(tmp_path, capsys, CHAT_C, previous) == {'retake': None, 'free': [], 'held': [ROLE]}
    assert roles_line(tmp_path, capsys, CHAT_B) == {'retake': None, 'free': [ROLE], 'held': []}
    assert roles_line(tmp_path, capsys, CHAT_B, previous)['retake'] == ROLE
    assert pi(tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == 0
    db = pi_board / core.DATABASE
    assert seat_of(pi_board).holder == ROW_B and core.binding(db, ROW_B, core.PI_HARNESS).name == NAME
    assert core.binding(db, ROW_A, core.PI_HARNESS) is None


def test_fresh_window_lists_free_roles_never_coordinator(pi_board, tmp_path, capsys, monkeypatch):
    """Review focus 5: a fresh window -> no retake; free = vacant seats, listed names never joined, a seat whose
    Claude holder is gone; held = a live holder, a reserved seat; `coordinator` in neither. The hook's hint
    (free_roles_in, no process check: 1 s budget) reads the same set less the holder-gone seat."""
    monkeypatch.setattr(role_seat, 'holder_gone', lambda conn, held, records, state_of: held.role == 'gone')
    with sessions._writing(pi_board) as conn:
        for role, holder, reserved in (('live', CLAUDE_MEMBER, None), ('gone', CLAUDE_MEMBER, None),
                                       ('kept', None, CLAUDE_MEMBER), ('vacant', None, None)):
            roles.add_member(conn, roles.Member(role, CLAUDE_MEMBER, 1, 'claude', 4100, 'x', CLAUDE_LABEL, STAMP,
                                                'session', None))
            roles.move_seat(conn, role, None, holder=holder, reserved_for=reserved, fence_hash=None, claim_tip=None,
                            since=STAMP)
        roles.add_member(conn, roles.Member('coordinator', '9', None, 'claude', None, None, 'boss', STAMP, 'session',
                                            None))
    with sessions._reading(pi_board) as conn:
        assert 'pi:coordinator' in sessions_pi_session.known_roles(conn, store.externals(conn))  # a join would see it
    assert roles_line(tmp_path, capsys) == {'retake': None, 'free': ['gone', ROLE, 'vacant'], 'held': ['kept', 'live']}
    with core.snapshot(pi_board / core.DATABASE) as conn:
        assert core.free_roles_in(conn, core.PI_HARNESS) == [ROLE, 'vacant']


def test_a_role_taken_off_again_is_unknown_until_added(pi_board, tmp_path, capsys):
    """`external release`, then `external remove`: no Pi chat finds the role in the pick list or the hint, a plain join
    is asked to add it (exit 4), and its rows stay, the seat's revision included. A chat that lost the seat to a move
    before (still a member) does not keep it known; a chat of another tool that joined it does."""
    assert pi(tmp_path, 'join', '--role', ROLE) == 0
    with sessions._writing(pi_board) as conn:
        roles.add_member(conn, pi_roles.pi_member(ROLE, 'pi-' + CHAT_C, None, NAME, STAMP, 'extension'))
    coordinator = {**me(tmp_path), 'CLAUDE_CODE_SESSION_ID': SID_C, 'CLAUDE_PID': '102'}
    assert sessions_files._in_scope(lambda: external.run_release(
        tmp_path, coordinator, NOW, NAME, False, state_of=alive, in_chain=lambda pid: pid == 102)) == 0
    assert roles_line(tmp_path, capsys, CHAT_B)['free'] == [ROLE]  # released alone: free for the next Pi chat
    assert external.run_external(tmp_path, coordinator, NOW, 'remove', NAME, state_of=alive,
                                 in_chain=lambda pid: pid == 102) == 0
    seat = seat_of(pi_board)
    assert roles_line(tmp_path, capsys, CHAT_B) == {'retake': None, 'free': [], 'held': []}
    with core.snapshot(pi_board / core.DATABASE) as conn:
        assert core.free_roles_in(conn, core.PI_HARNESS) == []
    assert pi(tmp_path, 'join', '--role', ROLE, chat=CHAT_B) == sessions_pi_session.JOIN_NOT_LISTED_EXIT
    assert seat_of(pi_board) == seat and seat.holder is None and seat.revision > 1
    claude_member(pi_board, holds=False)
    assert roles_line(tmp_path, capsys, CHAT_B)['free'] == [ROLE]
