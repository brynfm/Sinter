"""j529 spec D4, T8, T9, T6b: board data carries roles; a role write refreshes them in the published board-data.js.
Every project, dashboard folder and worktree sits under tmp_path (`inside` asserts each patch target first)."""
import json
import re
import sqlite3
import threading

import pytest

import role_identity as identity
import sessions
import sessions_coordination
import sessions_files
import sessions_publish
import sessions_role as role
import sessions_role_seat as seat_mod
import sessions_role_lines as lines
import sessions_role_store as roles
from helpers import NOW, SID_A, SID_C, alive, coordinated, me, write_record
from sessions_agreement import _script_path
from sessions_base import DATABASE, process_state
from sessions_directory import find_caller
from test_role_claim import folder  # noqa: F401 - the claim fixture: walk, console and holder_gone confined
from test_role_commands import CLAUDE_WALK, run, seat
from test_role_lines import _linked_tree
from write_roles_fixture import CLAIM_TIP, CLOSED, FENCE_HASH, JOINED, LOST, MEMBER_PID, build_store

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
    build_store(tmp_path)
    board = board_json(tmp_path, capsys, process_state)  # role show judges processes by process_state too
    args = sessions.build_parser().parse_args(['role', 'show', '--json'])
    assert role.run_role(tmp_path, args, me(tmp_path), NOW) == 0
    shown = json.loads(capsys.readouterr().out)
    assert board['rolesVersion'] == lines.ROLE_LINES_VERSION
    assert board['roles'] == [{k: v for k, v in entry.items() if k != 'note'} for entry in shown['roles']]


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
