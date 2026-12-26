"""j529 spec D1-D3, T1-T5, T7: role lines from a tmp store (conftest roots), the golden fixture beside the mod."""
import importlib.util
import json
import subprocess
import sys

import pytest

import harness_table
import sessions_files
import sessions_directory
import sessions_harness
import sessions_role
import sessions_role_lines as lines
from sessions_base import RecordsUnavailable
from helpers import NOW, SID_A, SID_C, alive, coordinated, drop_coordinator, me, write_record
from sessions_directory import find_caller
from write_roles_fixture import CLAIM_TIP, CLOSED, FENCE_HASH, FIXTURE, LOST, MEMBER_PID, \
    MEMBER_START, SCRIPT, SID_B, build_store, fixture_data, roles_of

PROJECTION = FIXTURE.parents[3] / 'sinter-extension' / 'workspace' / 'board_viewer'


def by_role(board):
    return {entry['role']: entry for entry in board}


def member_of(board, role, member):
    return next(m for m in by_role(board)[role]['members'] if m['member'] == member)


@pytest.fixture
def board(tmp_path):
    return roles_of(tmp_path, build_store(tmp_path))


@pytest.mark.parametrize('role, state, legacy', [
    ('coordinator', 'held', True), ('reviewer', 'held', False), ('tester', 'holder-gone', False),
    ('builder', 'reserved', None), ('planner', 'vacant', None), ('writer', 'held', False)])
def test_state(board, role, state, legacy):
    entry = by_role(board)[role]
    assert entry['state'] == state
    assert (entry['holder']['legacy'] if entry['holder'] else None) == legacy


def test_state_vacant_without_binding_and_legacy_gone(tmp_path):
    folder = build_store(tmp_path)
    with sessions_files._writing(folder) as conn:
        conn.execute('DELETE FROM role_bindings')
    assert by_role(roles_of(tmp_path, folder))['coordinator']['state'] == 'held'  # legacy, its process running
    (tmp_path / 'sessions' / '200.json').unlink()
    assert by_role(roles_of(tmp_path, folder))['coordinator']['state'] == 'holder-gone'


def test_holder_without_member_row(board):
    assert by_role(board)['writer']['holder'] == {'member': 'ghost-1', 'harness': None, 'harnessLabel': None,
                                                  'label': 'ghost-1', 'legacy': False}


@pytest.mark.parametrize('role, member, how', [
    ('planner', '3', 'claim'),  # Claude, binding holder NULL, not reserved
    ('coordinator', '2', 'setup'),  # own session is the legacy holder, no section: claim refuses SETUP_FIRST first
    ('builder', '1', 'claim'),  # reserved for it
    ('builder', '999', 'owner-takeover'),  # Claude, reserved for another (its row deleted: by the rules)
    ('reviewer', '4', 'owner-takeover'),  # Claude, not holder, held by a live Claude
    ('tester', '4', 'claim'),  # Claude, not holder, holder-gone
    ('reviewer', '1', 'holds'),  # Claude holder, held
    ('tester', '3', 'holds'),  # Claude holder, holder-gone
    ('reviewer', 'codex-0a1b2c3d', 'owner-takeover'),  # Codex, not holder
    ('tester', '1', None),  # member left
    ('coordinator', '3', 'setup'),  # agreement without the coordinator section
    ('reviewer', 'pi-mapper', None),  # Pi written straight in: joins by its extension (`extension-join`), no line
    ('planner', 'ag-builder', 'none')])  # Antigravity written straight in: no route yet
def test_continue_matches_the_table(board, role, member, how):
    assert member_of(board, role, member)['continue'] == how


def _no_binding_coordinator(tmp_path, folder, seat_case):
    coordinated(tmp_path, folder)  # the section present: rule 3 (setup) no longer decides
    if seat_case == 'no-legacy':
        drop_coordinator(tmp_path, folder)
    elif seat_case == 'legacy-gone':
        (tmp_path / 'sessions' / '200.json').unlink()


@pytest.mark.parametrize('seat_case, member, state, how', [
    ('no-legacy', '3', 'vacant', 'claim'),  # Claude, no binding, no legacy
    ('legacy-gone', '3', 'holder-gone', 'claim'),  # Claude, no binding, legacy holder gone
    ('legacy-running', '3', 'held', 'owner-takeover'),  # Claude, another session is the legacy holder, running
    ('legacy-running', '2', 'held', 'claim')],  # Claude, own session is the legacy holder, section present
    ids=['no_binding_no_legacy_claims', 'legacy_holder_gone_claims', 'other_legacy_holder_running_takeover',
         'own_legacy_holder_with_section_claims'])
def test_continue_without_a_binding(tmp_path, seat_case, member, state, how):
    folder = build_store(tmp_path)
    _no_binding_coordinator(tmp_path, folder, seat_case)
    board = roles_of(tmp_path, folder)
    assert by_role(board)['coordinator']['state'] == state
    assert member_of(board, 'coordinator', member)['continue'] == how


def test_own_legacy_holder_without_section_gets_setup_lines(tmp_path):
    """I1: claim refuses SETUP_FIRST before it looks at the legacy holder: the line is setup, never a claim."""
    board = roles_of(tmp_path, build_store(tmp_path))
    entry = by_role(board)['coordinator']
    own = member_of(board, 'coordinator', '2')
    assert (entry['state'], own['continue']) == ('held', 'setup')
    assert not any('claim' in line for line in lines.text_lines(entry, own, SCRIPT, 'python'))


def _bare(board):
    """board_roles' data less each member's chat join (T3 `row`, `state`): the role lines `role show` prints."""
    return {**board, 'roles': [{**entry, 'members': [{key: value for key, value in member.items()
                                                      if key not in ('row', 'state')} for member in entry['members']]}
                               for entry in board['roles']]}


def test_board_roles_gives_roles_and_version(tmp_path):
    folder = build_store(tmp_path)
    env = me(tmp_path)
    caller = find_caller(tmp_path, env)
    assert _bare(lines.board_roles(tmp_path, caller, None, NOW, alive, env)) == {
        'roles': roles_of(tmp_path, folder), 'rolesVersion': lines.ROLE_LINES_VERSION}


@pytest.mark.parametrize('break_at', ['role_lines', 'main_tree'])
def test_board_roles_failure_gives_nothing(tmp_path, monkeypatch, break_at):
    build_store(tmp_path)
    env = me(tmp_path)
    caller = find_caller(tmp_path, env)

    def planted(*args, **named):
        raise RuntimeError('planted')

    if break_at == 'role_lines':
        monkeypatch.setattr(lines, 'role_lines', planted)
    else:
        monkeypatch.setattr(sessions_role, 'main_tree', lambda folder: None)  # git cannot say
    assert lines.board_roles(tmp_path, caller, None, NOW, alive, env) == {}


def _git(folder, *args):
    """git inside tmp_path only: cwd in the test's folder, no user or system config (privacy_git)."""
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=folder,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_main_tree_by_files_is_the_folder_itself_or_none(tmp_path, privacy_git):
    """Fault: another folder's role store than git would name; a `.git` file followed with no git to refuse it."""
    main, tree, inner = tmp_path / 'main', tmp_path / 'tree', tmp_path / 'main' / 'inner'
    inner.mkdir(parents=True)
    _git(main, 'init', '-q')
    _git(main, 'commit', '-q', '--allow-empty', '-m', 'start')
    _git(main, 'worktree', 'add', '-q', '-b', 'side', str(tree))
    assert lines._main_by_files(main) == sessions_role.main_tree(main) == main.resolve()
    for folder in (tree, inner):  # git is asked
        assert lines._main_by_files(folder) is None and sessions_role.main_tree(folder) == main.resolve()


def test_role_lines_from_a_worktree_equal_the_main_tree(tmp_path, privacy_git):
    """T6b: a caller in a linked worktree gets the main tree's states, modes and continues (store, agreement and
    session files read from the main tree, never the worktree)."""
    folder = build_store(tmp_path)
    coordinated(tmp_path, folder)  # main tree only: a worktree read would see no section and say `setup`
    _git(folder, 'init', '-q')
    _git(folder, 'commit', '-q', '--allow-empty', '-m', 'start')
    tree = tmp_path / 'tree'
    _git(folder, 'worktree', 'add', '-q', '-b', 'side', str(tree))
    env = me(tmp_path, SID_C, 300)  # an observer, no member: only where it stands changes between the two reads
    write_record(tmp_path, 300, SID_C)
    from_main = roles_of(tmp_path, folder, env)
    board_main = lines.board_roles(tmp_path, find_caller(tmp_path, env), None, NOW, alive, env)
    write_record(tmp_path, 300, SID_C, cwd=str(tree))
    caller = find_caller(tmp_path, env)
    assert caller.root != folder and sessions_role.main_tree(caller.root) is not None
    from_tree = roles_of(tmp_path, folder, env)
    assert from_tree == from_main
    assert lines.board_roles(tmp_path, caller, None, NOW, alive, env) == board_main
    assert _bare(board_main) == {'roles': from_main, 'rolesVersion': lines.ROLE_LINES_VERSION}
    assert member_of(from_tree, 'reviewer', next(
        m['member'] for m in by_role(from_tree)['reviewer']['members'] if m['continue'] == 'holds'))['chat'][
        'mode'] == 'running'
    assert 'setup' not in {m['continue'] for m in by_role(from_tree)['coordinator']['members']}
    assert not (tree / '.claude' / 'session-roles').exists()


def _linked_tree(tmp_path, folder):
    _git(folder, 'init', '-q')
    _git(folder, 'commit', '-q', '--allow-empty', '-m', 'start')
    tree = tmp_path / 'tree'
    _git(folder, 'worktree', 'add', '-q', '-b', 'side', str(tree))
    return tree


def test_running_member_in_a_linked_worktree_reads_running(tmp_path, privacy_git):
    """I2: member 1's session runs in a linked worktree (its record's cwd there): running from both callers, and
    `resume R:M` plans no new start."""
    folder = build_store(tmp_path)
    tree = _linked_tree(tmp_path, folder)
    write_record(tmp_path, 100, SID_A, cwd=str(tree))
    env = me(tmp_path, SID_C, 300)
    for where in (folder, tree):
        write_record(tmp_path, 300, SID_C, cwd=str(where))
        board = roles_of(tmp_path, folder, env)
        assert member_of(board, 'reviewer', '1')['chat']['mode'] == 'running', where
        plan = sessions_harness.resume_plan(tmp_path, env, NOW, 'reviewer:1', state_of=alive)
        assert (plan.mode, plan.argv, plan.recover) == ('running', None, None), where


def test_unreadable_records_never_offer_a_resume(tmp_path, monkeypatch, privacy_git):
    """Lead ruling on I2: the records cannot say -> chat mode unknown, and `resume R:M` starts nothing."""
    folder = build_store(tmp_path)
    with sessions_files._reading(folder) as conn:
        board = lines.role_lines(tmp_path, me(tmp_path), NOW, conn, None, alive, project=folder)
    assert {m['chat']['mode'] for entry in board for m in entry['members'] if m['harness'] == 'claude'} == {'unknown'}

    def unreadable(root, stamp):
        raise RecordsUnavailable('no records')

    monkeypatch.setattr(sessions_directory, 'load_records', unreadable)
    monkeypatch.chdir(folder)
    for target in ('tester:3', 'reviewer:4', 'reviewer:1'):  # closed with transcript, transcript gone, running
        plan = sessions_harness.resume_plan(tmp_path, me(tmp_path), NOW, target, state_of=alive)
        assert (plan.mode, plan.argv, plan.recover) == ('none', None, None), target


def test_pid_without_a_start_time_is_unknown_never_resumable(tmp_path, monkeypatch, privacy_git):
    """Re-review N1, lead ruling: a stored pid with no start time and no record by conversation id cannot say whether
    the chat runs -> mode unknown, and `resume R:M` starts nothing."""
    folder = build_store(tmp_path)
    assert member_of(roles_of(tmp_path, folder), 'tester', member_id(folder))['chat']['mode'] == 'resume'  # before
    with sessions_files._writing(folder) as conn:
        changed = conn.execute("UPDATE role_members SET proc_start = NULL WHERE role = 'tester' AND member_id = ?",
                               (member_id(folder),)).rowcount
    assert changed == 1
    assert member_of(roles_of(tmp_path, folder), 'tester', member_id(folder))['chat']['mode'] == 'unknown'
    monkeypatch.chdir(folder)
    plan = sessions_harness.resume_plan(tmp_path, me(tmp_path), NOW, f'tester:{member_id(folder)}', state_of=alive)
    assert (plan.mode, plan.argv, plan.recover) == ('none', None, None)


def member_id(folder):
    with sessions_files._reading(folder) as conn:
        return str(conn.execute('SELECT id FROM sessions WHERE conversation_id = ?', (CLOSED,)).fetchone()[0])


def test_codex_holder_holds_and_deleted_row_is_unknown(tmp_path):
    folder = build_store(tmp_path)
    with sessions_files._writing(folder) as conn:
        conn.execute("UPDATE role_bindings SET holder = 'codex-0a1b2c3d' WHERE role = 'reviewer'")
    board = roles_of(tmp_path, folder)
    assert by_role(board)['reviewer']['state'] == 'held'
    assert member_of(board, 'reviewer', 'codex-0a1b2c3d')['continue'] == 'holds'
    assert member_of(board, 'reviewer', '4')['continue'] == 'owner-takeover'  # M4: Claude under a Codex holder
    assert member_of(board, 'builder', '999')['chat']['mode'] == 'unknown'


@pytest.mark.parametrize('bad', ['a b', 'a"b', '$(x)', 'a&b', 'a`b', 'a\nb'])
def test_unsafe_role_or_member_id_gets_no_continue(tmp_path, bad):
    folder = build_store(tmp_path)
    with sessions_files._writing(folder) as conn:
        conn.execute("UPDATE role_members SET member_id = ? WHERE role = 'planner' AND member_id = '3'", (bad,))
        conn.execute("UPDATE role_members SET role = ? WHERE role = 'tester'", (bad,))
    board = roles_of(tmp_path, folder)
    assert member_of(board, 'planner', bad)['continue'] is None
    assert all(m['continue'] is None for m in by_role(board)[bad]['members'])
    assert lines.text_lines({'role': bad}, {'member': '1', 'continue': 'claim'}, SCRIPT, 'python') == []


def test_no_label_reaches_a_line():
    hostile = 'x" & calc & "$(x)`y`\nz'
    for how in lines.HOWS:
        built = lines.text_lines({'role': 'coordinator', 'label': hostile},
                                 {'member': '5', 'label': hostile, 'continue': how}, SCRIPT, 'python')
        assert built and all('\n' not in line and not set('$&`') & set(line) for line in built), how


@pytest.mark.parametrize('path', ['C:/Us$er/sessions.py', "C:/o'k/sessions.py", 'C:/J\u00f6rg/sessions.py',
                                  'C:/a&b/sessions.py', 'C:/a`b/sessions.py'])
def test_script_path_outside_the_rule_builds_no_lines(path):
    for how in ('holds', 'claim', 'owner-takeover', 'setup'):
        assert lines.text_lines({'role': 'r'}, {'member': '1', 'continue': how}, path, 'python') == [lines.NO_LINES]


def test_exact_key_sets(board):
    for entry in board:
        assert list(entry) == ['role', 'revision', 'since', 'reservedFor', 'state', 'fenceOff', 'holder',
                               'openJobs', 'sharedWith', 'shownAs', 'members']
        assert entry['holder'] is None or list(entry['holder']) == ['member', 'harness', 'harnessLabel', 'label',
                                                                     'legacy']
        for member in entry['members']:
            assert list(member) == ['member', 'harness', 'label', 'joinedAt', 'leftAt', 'tag', 'chat', 'continue',
                                    'chatName', 'standby', 'ownJobs']
            assert list(member['chat']) == ['harness', 'label', 'mode']
            assert member['chat']['mode'] in lines.CHAT_MODES and member['continue'] in (*lines.HOWS, None)
        assert entry['state'] in lines.STATES


def test_output_holds_no_secret_or_local_fact(tmp_path, board):
    text = json.dumps(board)
    for secret in (FENCE_HASH, CLAIM_TIP, str(MEMBER_PID), MEMBER_START, SID_A, SID_B, CLOSED, LOST,
                   str(tmp_path), json.dumps(str(tmp_path))[1:-1], str(tmp_path.as_posix()), SCRIPT.as_posix()):
        assert secret not in text, secret


def test_one_failing_plan_marks_only_that_member_unknown(tmp_path, monkeypatch):
    folder = build_store(tmp_path)
    real = sessions_harness.plan_for_row

    def failing(directory, files, session_id, root, *rest, **named):
        if session_id == LOST:
            raise RuntimeError('planted')
        return real(directory, files, session_id, root, *rest, **named)

    monkeypatch.setattr(sessions_harness, 'plan_for_row', failing)
    board = roles_of(tmp_path, folder)
    lost = member_of(board, 'reviewer', '4')
    assert (lost['chat']['mode'], lost['continue']) == ('unknown', 'owner-takeover')
    assert member_of(board, 'reviewer', '1')['chat']['mode'] == 'running'


def test_unreadable_table_marks_every_mode_unknown(tmp_path, monkeypatch):
    folder = build_store(tmp_path)
    broken = tmp_path / 'harnesses.json'
    broken.write_text('{', encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', broken)
    board = roles_of(tmp_path, folder)
    # a live record is a fact the table does not decide: running stays running, every other mode unknown
    modes = {(m['member'], m['chat']['mode']) for entry in board for m in entry['members'] if entry['role'] == 'reviewer'}
    assert ('1', 'running') in modes
    assert {m['chat']['mode'] for entry in board for m in entry['members']} - {'running'} == {'unknown'}
    assert member_of(board, 'reviewer', '1')['continue'] == 'holds'


def test_unreadable_records_mean_not_gone(tmp_path):
    folder = build_store(tmp_path)
    with sessions_files._reading(folder) as conn:
        board = lines.role_lines(tmp_path, me(tmp_path), NOW, conn, None, lambda pid, start: None)
    assert by_role(board)['tester']['state'] == 'held'
    (tmp_path / 'sessions' / '200.json').unlink()  # M3: the legacy holder's record gone, yet records unreadable
    with sessions_files._reading(folder) as conn:
        board = lines.role_lines(tmp_path, me(tmp_path), NOW, conn, None, lambda pid, start: None)
    assert by_role(board)['coordinator']['state'] == 'held' and by_role(board)['coordinator']['holder']['legacy']


def test_fixture_equals_role_lines_and_text_lines(tmp_path):
    assert fixture_data(tmp_path) == json.loads(FIXTURE.read_text(encoding='utf-8')), \
        'regenerate only by: python skills/sessions/tests/write_roles_fixture.py'


def test_enum_tuples_match_the_projection():
    package = importlib.util.spec_from_file_location('roles_board_viewer', PROJECTION / '__init__.py',
                                                     submodule_search_locations=[str(PROJECTION)])
    sys.modules['roles_board_viewer'] = importlib.util.module_from_spec(package)
    package.loader.exec_module(sys.modules['roles_board_viewer'])
    projection = importlib.import_module('roles_board_viewer.projection')
    assert (projection.STATES, projection.HOWS, projection.CHAT_MODES) == (lines.STATES, lines.HOWS,
                                                                            lines.CHAT_MODES)
    assert projection.CHAT_STATES == lines.CHAT_STATES  # j614 S6 T3
