"""j529 spec D4, T8, T9, T6b: board data carries roles; a role write refreshes them in the published board-data.js.
Every project, dashboard folder and worktree sits under tmp_path (`inside` asserts each patch target first)."""
import importlib
import importlib.util
import json
import re
import sqlite3
import sys
import threading
from datetime import timedelta

import pytest

import harness_table
import role_identity as identity
import sessions
import sessions_coordination
import sessions_files
import sessions_publish
import sessions_notes_store as notes_store
import sessions_role as role
import sessions_role_seat as seat_mod
import sessions_role_lines as lines
import sessions_role_store as roles
import sessions_role_work as work
import sessions_store as store
import sessions_workload as workload
from helpers import NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, directory, me, \
    project, put_file, use_home, write_record
from sessions_agreement import _script_path
from sessions_agreement import Space
from sessions_base import DATABASE, process_state
from sessions_directory import find_caller
from test_board_json import bar, board_json as board_of, closed_entry, own_job
from test_go import folder_of, go, REPO_TAIL, workspace
from test_plan_advance import _closed_ui_setting, advance
from test_role_claim import folder  # noqa: F401 - the claim fixture: walk, console and holder_gone confined
from test_role_commands import CLAUDE_WALK, run, seat
from test_outside_rows import bind, env_of, moment, PI_ROW, state_file
from test_role_codex import damaged_table
from test_role_lines import _bare, _linked_tree, PROJECTION
from test_role_standby import moved_on, ROLE
from test_role_work import ask
from write_roles_fixture import CLAIM_TIP, CLOSED, FENCE_HASH, JOINED, LOST, MEMBER_PID, _row, add, build_store
from write_roles_fixture import moved_on as work_moved, seat as seat_role

MOD_FIELDS = {'error': None, 'usage': {'fiveHour': {'percent': 40}, 'sevenDay': None, 'readAt': '2026-12-14T09:00'},
              'mod': {'writtenAt': '2026-12-14T09:00', 'nextTickAt': '2026-12-14T09:02', 'lastWake': 'x',
                      'holdUntil': None, 'log': ['woke'], 'notices': ['n'], 'requests': []}}
BOARD = {'generatedAt': '2026-12-14T09:00', 'project': 'p', 'sessions': [{'id': 's1'}], 'jobs': [{'id': 7}],
         'roles': [], 'rolesVersion': 1}


def inside(tmp_path, path):
    """Confinement: a patch target or seeded file is under the test's own folder, never a real dashboard."""
    assert path.resolve().is_relative_to(tmp_path.resolve()), path
    return path


def data_file(tmp_path, project):
    return inside(tmp_path, project / '.claude' / 'session-roles' / 'dashboard' / 'board-data.js')


def publish(tmp_path, project, data=None, text=None):
    """board-data.js in the mod's framing (JSON.stringify: no spaces)."""
    target = data_file(tmp_path, project)
    target.parent.mkdir(parents=True, exist_ok=True)
    if text is None:
        text = 'window.__BOARD__ = ' + json.dumps(data, separators=(',', ':')) + ';\n'
    target.write_bytes(text.encode('utf-8'))
    return target


def read_data(target):
    parsed = sessions_publish._parse_board_data(target.read_text(encoding='utf-8'))
    assert parsed is not None
    return parsed


def without_roles(data):
    return {**data, 'board': {k: v for k, v in data['board'].items() if k not in ('roles', 'rolesVersion')}}


def claim(tmp_path):
    return run(tmp_path, 'claim', 'coordinator', '--because', 'the user said so', sid=SID_A)


def board_json(tmp_path, capsys, state_of=alive):
    capsys.readouterr()
    assert sessions.run_board(tmp_path, me(tmp_path), NOW, state_of, as_json=True) == 0
    return json.loads(capsys.readouterr().out)


# -- T8: board data -------------------------------------------------------------------------------------------------

def test_board_json_roles_equal_role_show(tmp_path, capsys):
    folder = build_store(tmp_path)
    work_moved(folder)
    with sessions_files._writing(folder) as conn:
        first, second = work.open_ids(conn, work.work_row(conn, 'reviewer'))
        notes_store.add_link(conn, first, second, 'folds', JOINED, store.key_of(conn, SID_A))
    board = board_json(tmp_path, capsys, process_state)  # role show judges processes by process_state too
    args = sessions.build_parser().parse_args(['role', 'show', '--json'])
    assert role.run_role(tmp_path, args, me(tmp_path), NOW) == 0
    shown = json.loads(capsys.readouterr().out)
    assert board['rolesVersion'] == lines.ROLE_LINES_VERSION
    assert _bare(board)['roles'] == [{k: v for k, v in entry.items() if k not in ('note', 'work')}
                                     for entry in shown['roles']]
    # Neither counts a folded job; the full list, which a move takes along, stands beside
    reviewer = next(entry for entry in shown['roles'] if entry['role'] == 'reviewer')
    assert reviewer['openJobs'] == 1 and reviewer['work']['openJobs'] == [first, second]


def test_role_lines_failure_leaves_the_board_without_roles(tmp_path, capsys, monkeypatch):
    build_store(tmp_path)

    def planted(*args, **named):
        raise sqlite3.OperationalError('planted')
    monkeypatch.setattr(lines, 'role_lines', planted)
    board = board_json(tmp_path, capsys)
    assert 'roles' not in board and 'rolesVersion' not in board
    assert isinstance(board['sessions'], list)


def test_board_data_holds_no_command_text(tmp_path, capsys):
    """j531 T9's assertion on a role fixture: no command text, script path, id of a conversation, token, hash or pid."""
    build_store(tmp_path)
    board = board_json(tmp_path, capsys)
    dashboard = sessions_publish.dashboard_data(board, None, NOW)
    script = _script_path(tmp_path)
    for data in (board, dashboard):
        text = json.dumps(data)
        assert not re.search(r'--resume [0-9A-Za-z-]+|recover-prompt [0-9a-f]{8}|role claim', text), text
        assert script not in text and json.dumps(script)[1:-1] not in text
    roles_text = json.dumps(board['roles'])
    for secret in (FENCE_HASH, CLAIM_TIP, str(MEMBER_PID), CLOSED, LOST, SID_A, str(tmp_path),
                   json.dumps(str(tmp_path))[1:-1]):
        assert secret not in roles_text, secret


def test_board_roles_stay_within_the_readers_member_cap(tmp_path):
    """A long-lived role past the readers' member cap (they drop every role past it): board data keeps every current
    member and the newest left ones, never more than the cap."""
    folder = build_store(tmp_path)
    extra = lines.ROLE_MEMBERS_MAX + 2
    with sessions_files._writing(folder) as conn:
        for number in range(extra):
            roles.add_member(conn, roles.Member('tester', f'gone-{number}', None, 'codex', None, None, 'x', JOINED,
                                                'session', None))
            roles.set_left(conn, 'tester', f'gone-{number}', f'2026-12-15T10:{number // 60:02d}:{number % 60:02d}+0000')
    env = me(tmp_path)
    board = lines.board_roles(tmp_path, find_caller(tmp_path, env), None, NOW, alive, env)
    tester = next(entry for entry in board['roles'] if entry['role'] == 'tester')
    kept = [member['member'] for member in tester['members']]
    assert len(kept) == lines.ROLE_MEMBERS_MAX
    assert {'3', '4', f'gone-{extra - 1}'} <= set(kept) and 'gone-0' not in kept and '1' not in kept


# -- T9: the patch after a role write -------------------------------------------------------------------------------

def test_claim_patches_roles_and_keeps_every_other_field(folder, tmp_path, capsys):  # noqa: F811
    seat(folder, holder=None)
    target = publish(tmp_path, folder, {'board': BOARD, **MOD_FIELDS})
    assert claim(tmp_path) == 0
    data = read_data(target)
    entry = next(item for item in data['board']['roles'] if item['role'] == 'coordinator')
    assert (entry['state'], entry['holder']['member']) == ('held', '1')
    assert data['board']['rolesVersion'] == lines.ROLE_LINES_VERSION
    assert without_roles(data) == without_roles({'board': BOARD, **MOD_FIELDS})
    assert 'roles not refreshed' not in capsys.readouterr().out


@pytest.mark.parametrize('case, expected_notes', [('error board', 1), ('unparsable', 1), ('roles unreadable', 1),
                                                   ('missing', 0)])
def test_error_board_unparsable_or_missing_file_writes_nothing(folder, tmp_path, capsys, monkeypatch, case,  # noqa: F811
                                                               expected_notes):
    """Nothing written in every case. An error board, an unparsable file or roles that cannot be read: exactly one
    note line. A MISSING file: no note (a project without a board is normal; controller ruling j529 T4)."""
    seat(folder, holder=None)
    target = data_file(tmp_path, folder)
    if case == 'error board':
        publish(tmp_path, folder, {'board': None, **MOD_FIELDS, 'error': 'The sessions database is busy.'})
    elif case == 'unparsable':
        publish(tmp_path, folder, text='window.__BOARD__ = {"board": {"sessions": [}};\n')
    elif case == 'roles unreadable':
        publish(tmp_path, folder, {'board': BOARD, **MOD_FIELDS})
        monkeypatch.setattr(lines, 'board_roles', lambda *args: None)
    before = target.read_bytes() if target.exists() else None
    capsys.readouterr()
    assert claim(tmp_path) == 0
    assert (target.read_bytes() if target.exists() else None) == before
    notes = [line for line in capsys.readouterr().out.splitlines() if 'roles not refreshed' in line]
    assert len(notes) == expected_notes
    assert list(target.parent.glob('*.tmp')) == [] if target.parent.exists() else True


def test_patch_from_a_worktree_targets_the_main_tree(tmp_path, privacy_git, monkeypatch):
    """A role verb run by a caller whose record sits in a linked worktree: run_role patches the main tree's file only."""
    monkeypatch.setattr(identity, 'read_walk', lambda pid=None: CLAUDE_WALK)  # confined as the claim fixture
    monkeypatch.setattr(identity, 'open_console', lambda: None)
    monkeypatch.setattr(seat_mod, 'holder_gone', lambda conn, held, records, state_of: False)
    main = build_store(tmp_path)
    other = str(_row(main, SID_B))
    add(main, 'reviewer', other, 'claude', int(other))
    with sessions_files._writing(main) as conn:  # the caller holds no role yet: one chat, one building role
        roles.move_seat(conn, 'reviewer', roles.binding(conn, 'reviewer').revision, holder=other, reserved_for=None,
                        fence_hash=None, claim_tip=None, since=JOINED)
    tree = _linked_tree(tmp_path, main)
    main_file = publish(tmp_path, main, {'board': BOARD, **MOD_FIELDS})
    tree_file = publish(tmp_path, tree, {'board': BOARD, **MOD_FIELDS})
    tree_bytes = tree_file.read_bytes()
    write_record(tmp_path, 100, SID_A, cwd=str(tree))
    assert find_caller(tmp_path, me(tmp_path)).root != main
    assert run(tmp_path, 'claim', 'builder', '--because', 'reserved for me', extra={'CLAUDE_PID': '100'}) == 0
    builder = next(item for item in read_data(main_file)['board']['roles'] if item['role'] == 'builder')
    assert builder['state'] == 'held' and tree_file.read_bytes() == tree_bytes


def test_patch_from_a_worktree_plans_main_tree_members(tmp_path, privacy_git):
    """T6b: the patch run by a caller in a linked worktree writes the same roles (modes, states) as from the main tree."""
    main = build_store(tmp_path)
    coordinated(tmp_path, main)
    tree = _linked_tree(tmp_path, main)
    env = me(tmp_path, SID_C, 300)
    patched = []
    for where in (main, tree):
        write_record(tmp_path, 300, SID_C, cwd=str(where))
        target = publish(tmp_path, main, {'board': BOARD, **MOD_FIELDS})
        assert sessions_publish.patch_roles(tmp_path, main, env, NOW, alive) is None
        patched.append(read_data(target)['board']['roles'])
    assert patched[0] == patched[1] == lines.board_roles(tmp_path, find_caller(tmp_path, env), None, NOW, alive,
                                                         env)['roles']
    assert not (tree / '.claude' / 'session-roles').exists()


@pytest.mark.parametrize('case', ['write fails', 'patch raises'])
def test_failing_patch_leaves_the_verb_untouched(folder, tmp_path, capsys, monkeypatch, case):  # noqa: F811
    """The verb writes in the command's scope (as the real caller lookup claims it); a patch that fails inside
    patch_roles adds its note after the verb's output, one that raises past it (once_saved swallows) adds nothing."""
    seat(folder, holder=None)
    target = publish(tmp_path, folder, {'board': BOARD, **MOD_FIELDS})
    before = target.read_bytes()

    def broken(*args, **named):
        raise PermissionError('held by a reader')
    monkeypatch.setattr(sessions_publish, 'write_atomic' if case == 'write fails' else 'patch_roles', broken)

    def claim_in_scope():
        sessions_files._claim(folder)
        return claim(tmp_path)
    capsys.readouterr()
    assert sessions_files._in_scope(claim_in_scope) == 0
    said = capsys.readouterr().out.splitlines()
    verb = said[:-1] if case == 'write fails' else said
    if case == 'write fails':
        assert said[-1] == sessions_publish.ROLES_NOT_REFRESHED.format(why='PermissionError')
    assert verb and not any('roles not refreshed' in line for line in verb)  # the verb's own output, first
    with sessions_files._writing(folder) as conn:
        bound = roles.binding(conn, 'coordinator')
    assert (bound.holder, bound.revision) == ('1', 2) and target.read_bytes() == before


def test_patch_runs_after_commit(folder, tmp_path, monkeypatch):  # noqa: F811
    """Inside the patch a second connection writes without waiting: the command's write transaction has ended."""
    seat(folder, holder=None)
    publish(tmp_path, folder, {'board': BOARD, **MOD_FIELDS})
    real, wrote = sessions_publish.patch_roles, []

    def second_writer(*args):
        other = sqlite3.connect(folder / DATABASE, timeout=0.2)
        try:
            other.execute('BEGIN IMMEDIATE')
            other.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (SID_C, 'acme-c'))
            other.commit()
            wrote.append('written')
        except sqlite3.OperationalError as busy:
            wrote.append(str(busy))
        finally:
            other.close()
        return real(*args)
    monkeypatch.setattr(sessions_publish, 'patch_roles', second_writer)

    def claim_in_scope():
        sessions_files._claim(folder)  # as the real command's caller lookup does: the verb writes in the scope's transaction
        return claim(tmp_path)
    assert sessions_files._in_scope(claim_in_scope) == 0
    assert wrote == ['written']
    with sessions_files._writing(folder) as conn:
        assert conn.execute('SELECT name FROM sessions WHERE conversation_id = ?', (SID_C,)).fetchone()[0] == 'acme-c'
        assert roles.binding(conn, 'coordinator').holder == '1'


@pytest.mark.parametrize('case', ['kept no-op claim', 'refused claim', 'refused leave'])
def test_refused_or_unchanged_verb_registers_nothing(folder, tmp_path, monkeypatch, case):  # noqa: F811
    if case == 'kept no-op claim':
        seat(folder, holder='1')  # SID_A's member 1 already holds: `you already hold`, exit 0
        argv = ('claim', 'coordinator', '--because', 'x')
    elif case == 'refused claim':
        seat(folder, holder='2', member_rows=((1, 'claude'), (2, 'claude')))  # held by a live holder
        argv = ('claim', 'coordinator', '--because', 'x')
    else:
        seat(folder, holder='1')  # the holder may not leave
        argv = ('leave', 'coordinator')
    registered = []
    monkeypatch.setattr(sessions_files, 'once_saved', registered.append)
    with sessions_files._writing(folder) as conn:
        revision = roles.binding(conn, 'coordinator').revision
    code = run(tmp_path, *argv, sid=SID_A)
    assert code == (0 if case == 'kept no-op claim' else 1)
    assert registered == []
    with sessions_files._writing(folder) as conn:
        assert roles.binding(conn, 'coordinator').revision == revision


def test_file_changed_between_read_and_write_is_still_whole(folder, tmp_path, monkeypatch):  # noqa: F811
    """A write racing the mod's (its file lands between the patch's read and write): the result parses and is one
    writer's whole file, here the patch over what it read; never a mix of the two. This proves that one interleaving;
    the replace itself is atomic because the patch writes through write_atomic once (spied here), whose tests own it."""
    seat(folder, holder=None)
    target = publish(tmp_path, folder, {'board': BOARD, **MOD_FIELDS})
    real_write, writes = sessions_publish.write_atomic, []

    def spied_write(path, *rest):
        writes.append(path)
        return real_write(path, *rest)
    monkeypatch.setattr(sessions_publish, 'write_atomic', spied_write)
    theirs = {'board': {**BOARD, 'jobs': [{'id': 8}]}, **MOD_FIELDS}
    real_parse, read = sessions_publish._parse_board_data, []

    def other_writer_lands(text):
        parsed = real_parse(text)
        read.append(parsed)
        publish(tmp_path, folder, theirs)  # the mod's whole-file write, after the patch read
        return parsed
    monkeypatch.setattr(sessions_publish, '_parse_board_data', other_writer_lands)
    assert claim(tmp_path) == 0
    monkeypatch.setattr(sessions_publish, '_parse_board_data', real_parse)
    data = read_data(target)
    assert without_roles(data) in (without_roles(read[0]), without_roles(theirs))
    assert next(item for item in data['board']['roles'] if item['role'] == 'coordinator')['holder']['member'] == '1'
    assert list(target.parent.glob('*.tmp')) == [] and writes == [target]


def test_older_patch_after_a_newer_commit_loses_nothing(folder, tmp_path, monkeypatch):  # noqa: F811
    """Patch A computes its roles, then a claim commits and its own patch runs before A writes: the file ends with the
    claim's roles (A's compute and write hold one lock, so the later patch waits and writes last)."""
    seat(folder, holder=None)
    target = publish(tmp_path, folder, {'board': BOARD, **MOD_FIELDS})
    monkeypatch.setattr(sessions_coordination, 'LOCK_WAIT_SECONDS', 10.0)
    real, calls, computed, claimed = lines.board_roles, [], threading.Event(), threading.Event()

    def slow_first(*args):
        roles_now = real(*args)
        calls.append(roles_now)
        if len(calls) == 1:  # A: computed before the claim; it writes after the claim's patch ran, or after 1.5 s
            computed.set()
            claimed.wait(1.5)
        return roles_now
    monkeypatch.setattr(lines, 'board_roles', slow_first)
    older = threading.Thread(target=sessions_publish.patch_roles, args=(tmp_path, folder, me(tmp_path), NOW, alive))
    older.start()
    assert computed.wait(10)
    try:
        assert claim(tmp_path) == 0
    finally:
        claimed.set()
        older.join(10)
    coordinator = next(item for item in calls[0]['roles'] if item['role'] == 'coordinator')
    assert coordinator['state'] == 'vacant'  # A's roles were older than the claim
    entry = next(item for item in read_data(target)['board']['roles'] if item['role'] == 'coordinator')
    assert (entry['state'], entry['holder']['member']) == ('held', '1')


# -- j614 S6 T3: role-first board ------------------------------------------------------------------------------------

@pytest.fixture
def acme(tmp_path, monkeypatch):
    """test_outside_rows' board: guns, ships, terrain running in Acme (terrain the coordinator); home a temp one."""
    use_home(monkeypatch, tmp_path / 'home')
    crew(tmp_path)
    folder = project(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102)
    return folder


def _board_of(tmp_path):
    env = env_of(tmp_path)
    caller = sessions.find_caller(tmp_path, env)
    found = sessions.build_directory(tmp_path, env, NOW, alive, caller=caller)
    return sessions.board_data(tmp_path, caller, found, sessions.load_session_files(caller.root), NOW, alive, env)


def _projection():
    """The terminal board's projection, loaded from the extension's folder as test_role_lines does."""
    package = importlib.util.spec_from_file_location('roles_board_viewer', PROJECTION / '__init__.py',
                                                     submodule_search_locations=[str(PROJECTION)])
    sys.modules['roles_board_viewer'] = importlib.util.module_from_spec(package)
    package.loader.exec_module(sys.modules['roles_board_viewer'])
    return importlib.import_module('roles_board_viewer.projection')


def _crew_rows(tmp_path, folder):
    """guns and ships with session files, so the store has their rows (role member ids); a busy Pi chat seen 5 min ago."""
    put_file(tmp_path, SID_A, 'Guns.', name='guns')
    put_file(tmp_path, SID_B, 'Ships.', name='ships')
    bind(tmp_path)
    state_file(tmp_path, folder, seenAt=moment(NOW - timedelta(minutes=5)), busy=True)
    return str(_row(folder, SID_A)), str(_row(folder, SID_B))


def test_role_row_shows_holder_tool_and_members(acme, tmp_path):
    """Review Focus 4: a Claude holder and a Pi member in one role -> one role entry: the holder with its tool label,
    each member with its chat's state; the Pi member joins its chat by `row`, the Claude one by chats[] `member` (a
    conversation id never enters roles[])."""
    guns, _ = _crew_rows(tmp_path, acme)
    seat_role(acme, 'reviewer', holder=guns)
    add(acme, 'reviewer', guns, 'claude', int(guns), label='guns')
    add(acme, 'reviewer', PI_ROW, 'pi', label='mapper')
    got = _board_of(tmp_path)  # conftest checks it against board.ts and the AHEAD table
    entry = next(item for item in got['roles'] if item['role'] == 'reviewer')
    assert (entry['state'], entry['holder']['member']) == ('held', guns)
    assert entry['holder']['harnessLabel'] == harness_table.get('claude').label
    members = {member['member']: member for member in entry['members']}
    assert (members[guns]['row'], members[guns]['state']) == (None, 'idle')
    assert (members[PI_ROW]['row'], members[PI_ROW]['state'], members[PI_ROW]['tag']) == (PI_ROW, 'busy', 'pi')
    assert members[PI_ROW]['chat']['label'] == harness_table.get('pi').label
    chats = {chat['row']: chat for chat in got['chats']}
    assert (chats[SID_A]['role'], chats[SID_A]['holder'], chats[SID_A]['member']) == ('reviewer', True, guns)
    assert (chats[PI_ROW]['role'], chats[PI_ROW]['holder'], chats[PI_ROW]['member']) == ('reviewer', False, PI_ROW)
    assert SID_A not in json.dumps(got['roles'])


def test_vacant_role_orders_by_its_best_member(acme, tmp_path):
    """Review Focus 4: a vacant role whose best member is busy (a Pi chat) comes before a role whose Claude holder is
    idle; a role with no member (the legacy coordinator here) comes last. The terminal board's order, from the
    board's own data."""
    guns, ships = _crew_rows(tmp_path, acme)
    seat_role(acme, 'reviewer', holder=guns)
    add(acme, 'reviewer', guns, 'claude', int(guns))
    seat_role(acme, 'planner')  # vacant
    add(acme, 'planner', ships, 'claude', int(ships))
    add(acme, 'planner', PI_ROW, 'pi')
    got = _board_of(tmp_path)
    planner = next(item for item in got['roles'] if item['role'] == 'planner')
    assert planner['state'] == 'vacant' and {m['state'] for m in planner['members']} == {'idle', 'busy'}
    ranked = [item['role'] for item in sorted(got['roles'], key=_projection()._role_rank)]
    assert ranked.index('planner') < ranked.index('reviewer') < ranked.index('coordinator')


# -- a role whose work moves with its seat ---------------------------------------------------------------------------

def _entry_of(got, role_name=ROLE):
    return next(item for item in got['roles'] if item['role'] == role_name)


def test_a_role_says_its_jobs_and_its_chats_by_name_and_never_an_id(acme, tmp_path, monkeypatch):
    """Faults: a chat without a name shown by the start of its conversation id; the coordinator's own jobs counted as a
    role's; a damaged harness table empties the whole role list."""
    guns, ships = _crew_rows(tmp_path, acme)
    moved_on(acme)  # guns handed the role to ships
    with sessions_files._writing(acme) as conn:
        pi, chief = store.key_of(conn, PI_ROW), store.party(conn, SID_C, 'terrain')
    add(acme, ROLE, PI_ROW, 'pi', pi, label='mapper')
    add(acme, 'coordinator', str(chief), 'claude', chief)
    for sid in (SID_A, SID_B, SID_B, SID_C):
        own_job(tmp_path, sid, 'Moss')
    folded, under = own_job(tmp_path, SID_A, 'Reeds'), own_job(tmp_path, SID_A, 'Reeds again')
    with sessions_files._writing(acme) as conn:  # one standby chat's job in another of its own
        notes_store.add_link(conn, folded, under, 'folds', JOINED, int(guns))
    got = _board_of(tmp_path)
    entry, seat_alone = _entry_of(got), _entry_of(got, 'coordinator')
    assert (entry['openJobs'], entry['sharedWith'], entry['shownAs']) == (2, [], None)
    marks = {member['member']: (member['chatName'], member['standby'], member['ownJobs']) for member in entry['members']}
    assert marks == {guns: ('guns', True, 2), ships: ('ships', False, 0), PI_ROW: ('pi:builder', True, 0)}
    assert (seat_alone['openJobs'], seat_alone['sharedWith'], seat_alone['shownAs']) == (None, [], None)
    assert {(member['chatName'], member['standby'], member['ownJobs']) for member in seat_alone['members']} == {
        (None, False, 0)}

    seat_role(acme, 'reviewer', holder=ships)  # one list for two roles
    add(acme, 'reviewer', ships, 'claude', int(ships))
    got = _board_of(tmp_path)
    assert [(_entry_of(got, name)['openJobs'], _entry_of(got, name)['sharedWith']) for name in (ROLE, 'reviewer')] == [
        (2, ['reviewer']), (2, [ROLE])]

    with sessions_files._writing(acme) as conn:
        conn.execute('UPDATE sessions SET name = NULL WHERE id = ?', (guns,))
        roles.move_seat(conn, ROLE, roles.binding(conn, ROLE).revision, holder=None, reserved_for=guns, fence_hash=None,
                        claim_tip=None, since=JOINED)
    entry = _entry_of(_board_of(tmp_path))
    assert entry['shownAs'] == 'waiting for x'  # the name it joined with
    assert next(member for member in entry['members'] if member['member'] == guns)['chatName'] is None
    assert SID_A[:8] not in json.dumps(entry) and SID_B[:8] not in json.dumps(entry)

    before = [item['role'] for item in got['roles']]
    monkeypatch.setattr(harness_table, 'names', damaged_table)
    monkeypatch.setattr(harness_table, 'get', damaged_table)
    with sessions_files._reading(acme) as conn:
        entries = lines.role_lines(tmp_path, me(tmp_path), NOW, conn, None, alive, project=acme)
    held = _entry_of({'roles': entries}, 'reviewer')
    assert [item['role'] for item in entries] == before and held['state'] == 'held'
    assert (held['openJobs'], held['members'][0]['chatName'], held['members'][0]['standby']) == (None, None, False)


def test_a_closed_standby_chat_with_its_own_job_is_nowhere_to_be_opened(tmp_path, capsys):
    """Faults: the board, its text or advance says `open me` of a chat whose role moved on, so the mod reopens it; a
    pending plan reopens it for a question; the coordinator's full board leaves out a role that waits."""
    def said():
        got = board_of(tmp_path, SID_C, 102)
        capsys.readouterr()
        texts = []
        for brief in (False, True):
            assert sessions.run_board(tmp_path, me(tmp_path, sid=SID_C, pid=102), NOW, alive, brief=brief) == 0
            texts.append(capsys.readouterr().out)
        needs = [need['text'] for need in advance(tmp_path, capsys, as_json=True)['needs']]
        return got, texts, needs

    _closed_ui_setting(tmp_path)
    folder = project(tmp_path)
    got, texts, needs = said()
    assert bar(got, SID_D)['openMe'] and closed_entry(got, SID_D)['openMe']
    assert all('open me: UI' in text for text in texts) and any('open me: UI' in need for need in needs)

    moved_on(folder, holder=None, old=SID_D)
    with sessions_files._writing(folder) as conn:
        store.new_job(conn, work.shelf_row(conn, ROLE), 'Reeds', 'build', JOINED, 'command', False)
    got, texts, needs = said()
    for item in (bar(got, SID_D), closed_entry(got, SID_D)):
        assert (item['openMe'], item['ready']) == (False, 1)  # its own job stays in sight
    assert not any('open me: UI' in text for text in texts) and not any('open me' in need for need in needs)
    assert 'UI: closed, on standby, 1 job of its own' in texts[0]
    assert all(f'{ROLE} (nobody holds it), 1 open job: choose a chat to claim it' in text for text in texts)

    with sessions_files._writing(folder) as conn:
        row = store.key_of(conn, SID_D)
        ask(conn, row, 1, 'Which colour?')
    found = workload.session_work(folder, directory(tmp_path), None, NOW)[SID_D]
    assert found.standby and found.user_wait_jobs == ()


def test_a_space_that_names_the_role_keeps_its_new_holder(tmp_path, capsys):
    """Fault: after a switch the holder, called otherwise than the list says, is in no space, and `go` names it no
    repository. A chat the lists name itself stays where they put it."""
    crew(tmp_path)
    folder = project(tmp_path)
    for sid, name in ((SID_A, 'guns'), (SID_B, 'ships')):
        put_file(tmp_path, sid, 'Mine.', name=name)
    moved_on(folder, holder=SID_A, old=SID_B)
    world, sea = Space('World', 'the land.', (ROLE,), ('alpha',)), Space('Sea', 'the water.', ('ships',), ())
    workspace(tmp_path, world)
    assert {item['name']: item['space'] for item in board_of(tmp_path)['sessions']} == {
        'guns': 'World', 'ships': 'World', 'terrain': None}
    capsys.readouterr()
    assert sessions.run_board(tmp_path, me(tmp_path), NOW, alive) == 0
    assert '[World] 2 running' in capsys.readouterr().out
    assert sessions.run_space(tmp_path, me(tmp_path), NOW, None, state_of=alive) == 0
    assert f'sessions: {ROLE} (role, held by guns)' in capsys.readouterr().out
    assert go(tmp_path, 'attachments task 5') == 0
    assert capsys.readouterr().out.endswith('\nRepository: ' + folder_of(tmp_path, 'alpha') + REPO_TAIL + '\n')
    workspace(tmp_path, world, sea)
    moved_on(folder, holder=None)
    assert sessions.run_space(tmp_path, me(tmp_path), NOW, None, state_of=alive) == 0
    assert f'sessions: {ROLE} (role)\n' in capsys.readouterr().out
    moved_on(folder, holder=SID_A, old=SID_B)
    assert {item['name']: item['space'] for item in board_of(tmp_path)['sessions']} == {
        'guns': 'World', 'ships': 'Sea', 'terrain': None}
