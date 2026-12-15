"""sessions_land (j208 T3a, landing-gate spec G5): the `land` parser and dispatch, `--open`, `--agents`, `--status`,
`--snapshot`, the usage checks and the exit table, reached through sessions.main."""
import json
import os
import sys

import pytest

import sessions
import sessions_land_state as land_state
from helpers import NOW, git, patch_all
from land_helpers import NL, PLAN, TICK, commit, edit, land, lane_repo, land_stays_in_tmp, main_state, plant_lock
from sessions_base import process_creation_time
from sessions_land_state import BatchRecord, Landing, Lane
from sessions_lanes import load_lane_rules
from sessions_worktrees import AGENT_PREFIX

STAMP = NOW.isoformat(timespec='seconds')


@pytest.fixture(autouse=True)
def stays_in_tmp(tmp_path, monkeypatch):
    land_stays_in_tmp(tmp_path, monkeypatch)


@pytest.fixture(autouse=True)
def host_view(monkeypatch):
    """This run's pid view is faked: no test reads /proc, and every system answers alike."""
    patch_all(monkeypatch, 'pid_view', lambda: 'host', raising=False)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return lane_repo(tmp_path, monkeypatch)


def record_path(repo):
    return repo.main / '.git' / land_state.STATE_FOLDER / land_state.RECORD_NAME


def lock_path(repo):
    return repo.main / '.git' / land_state.STATE_FOLDER / land_state.LOCK_NAME


def record(repo):
    return json.loads(record_path(repo).read_bytes())


def said(capsys):
    return capsys.readouterr().out.strip()


def stored_snapshot(repo, number=1):
    return land_state.snapshot(repo.main, repo.main / 'plan.md', number, load_lane_rules(repo.main))


def opened(repo, capsys):
    assert land(repo, '--open', 'plan.md', '1') == 0
    return said(capsys)


def batch_line(repo):
    return f'Batch 1: BASE {repo.base}; snapshot {record(repo)["snapshot"]}'


# -- --open -----------------------------------------------------------------------------------------


def test_open_writes_record_and_line(repo, capsys):
    hex_before = stored_snapshot(repo)
    out = opened(repo, capsys)
    assert out == f'Batch 1: BASE {repo.base}; snapshot {hex_before}'
    lanes = [{'task': '1', 'agent': None, 'owned': ['tools/alpha.py', 'tools/tests/test_alpha.py'], 'state': 'open',
              'pending': None, 'landings': []},
             {'task': '2', 'agent': None, 'owned': ['tools/beta.py', 'tools/tests/test_beta.py'], 'state': 'open',
              'pending': None, 'landings': []}]
    data = record(repo)
    assert list(data) == ['version', 'plan', 'number', 'ref', 'base', 'head', 'snapshot', 'lanes']
    assert data == {'version': 1, 'plan': land_state.plan_key(repo.main / 'plan.md'), 'number': 1,
                    'ref': 'refs/heads/main', 'base': repo.base, 'head': repo.base, 'snapshot': hex_before,
                    'lanes': lanes}
    assert not lock_path(repo).exists()


def test_open_idempotent(repo, capsys):
    first = opened(repo, capsys)
    before = record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns
    (repo.main / 'tools' / 'alpha.py').write_text('dirty' + NL, encoding='utf-8')  # snapshot moves: stored line prints
    assert opened(repo, capsys) == first
    assert (record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns) == before


def test_open_idempotent_after_a_landing_tracked_a_create(repo, capsys):
    """Review I1: the record check comes before B1-B5, so a lane's Create file landed on main (now tracked: B-checks
    would refuse it) still reopens to the stored line."""
    alpha = '- Modify: ' + TICK + 'tools/alpha.py' + TICK
    (repo.main / 'plan.md').write_text(PLAN.replace(alpha, '- Create: ' + TICK + 'tools/new.py' + TICK + NL + alpha),
                                       encoding='utf-8')
    first = opened(repo, capsys)
    before = record_path(repo).read_bytes()
    edit(repo.main, 'tools/new.py', 'made = 1' + NL)
    commit(repo.main, 'task 1 landed')
    assert land(repo, '--open', 'plan.md', '1') == 0
    assert said(capsys) == first
    assert record_path(repo).read_bytes() == before


def _overlap(repo):
    (repo.main / 'plan.md').write_text(PLAN + NL.join(['- Modify: ' + TICK + 'tools/alpha.py' + TICK, '']),
                                       encoding='utf-8')
    return 'tools/alpha.py'


def _near_mark(repo):
    (repo.main / 'plan.md').write_text(PLAN + NL + '**Batch:** Task 1, Task 2' + NL, encoding='utf-8')
    return 'a batch mark starts its line'


@pytest.mark.parametrize('spoil', [_overlap, _near_mark], ids=['b1-overlap', 'parse-refusal'])
def test_open_refuses_batch_problems(repo, capsys, spoil):
    words = spoil(repo)
    state = main_state(repo)
    assert land(repo, '--open', 'plan.md', '1') == 1
    out = said(capsys)
    assert words in out and 'Batch 1: BASE' not in out
    assert main_state(repo) == state and not record_path(repo).exists()


def test_open_unknown_batch_number_exit_2(repo, capsys):
    state = main_state(repo)
    assert land(repo, '--open', 'plan.md', '3') == 2
    assert said(capsys) == f'Batch 3 is not in the plan {repo.main / "plan.md"}.'
    assert main_state(repo) == state


def test_open_names_the_plan_resolved(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo.main / 'tools')
    assert land(repo, '--open', '../plan.md', '3') == 2
    assert said(capsys) == f'Batch 3 is not in the plan {(repo.main / "plan.md").resolve()}.'


def test_open_refuses_no_test_map(repo, capsys):
    (repo.main / '.claude' / 'tests.json').unlink()
    state = main_state(repo)
    assert land(repo, '--open', 'plan.md', '1') == 1
    assert said(capsys) == 'Lanes need a test map: .claude/tests.json is absent.'
    assert main_state(repo) == state


def test_open_refuses_other_batch(repo, capsys):
    opened(repo, capsys)
    (repo.main / 'other.md').write_text(PLAN, encoding='utf-8')
    state = main_state(repo)
    assert land(repo, '--open', 'other.md', '1') == 1
    key = land_state.plan_key(repo.main / 'plan.md')
    assert said(capsys) == f'Batch 1 of {key} is open: sessions.py land --status; close it first.'
    assert main_state(repo) == state


def test_open_same_number_other_members_refused(repo, capsys):
    """Final review T3a-r1: the plan edited after --open, batch 1 with another member set -> not the batch open."""
    opened(repo, capsys)
    plan_text = (repo.main / 'plan.md').read_text(encoding='utf-8')
    assert plan_text.count('Batch: Task 1, Task 2') == 1
    (repo.main / 'plan.md').write_text(plan_text.replace('Batch: Task 1, Task 2', 'Batch: Task 1'), encoding='utf-8')
    state = main_state(repo)
    assert land(repo, '--open', 'plan.md', '1') == 1
    key = land_state.plan_key(repo.main / 'plan.md')
    assert said(capsys) == f'Batch 1 of {key} is open: sessions.py land --status; close it first.'
    assert main_state(repo) == state


def test_open_refuses_detached(repo, capsys):
    git(repo.main, 'checkout', '-q', '--detach')
    state = main_state(repo)
    assert land(repo, '--open', 'plan.md', '1') == 2
    assert said(capsys) == 'Main is detached: a batch opens on a branch.'
    assert main_state(repo) == state


def test_open_from_linked_worktree_exit_2(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo.lanes['a1'])
    state = main_state(repo)
    assert land(repo, '--open', 'plan.md', '1') == 2
    assert said(capsys).startswith('Run land from the main tree ')
    assert main_state(repo) == state


def test_open_relative_and_absolute_plan_one_record(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo.main / 'tools')
    assert land(repo, '--open', '../plan.md', '1') == 0
    line = said(capsys)
    stored = record_path(repo).read_bytes()
    forms = [str(repo.main / 'plan.md')] + ([str(repo.main / 'plan.md').upper()] if sys.platform == 'win32' else [])
    for form in forms:
        assert land(repo, '--open', form, '1') == 0
        assert said(capsys) == line
        assert record_path(repo).read_bytes() == stored
    assert record(repo)['plan'] == land_state.plan_key(repo.main / 'plan.md')


def test_open_owned_holds_derived_files(repo, capsys):
    edit(repo.main, 'tools/registry.py', 'names = []' + NL)
    commit(repo.main, 'registry')
    rules = {'derived': [{'file': 'tools/registry.py', 'from': ['tools/alpha.py']}]}
    (repo.main / '.claude' / 'lane-rules.json').write_text(json.dumps(rules), encoding='utf-8')
    opened(repo, capsys)
    lanes = record(repo)['lanes']
    assert lanes[0]['owned'] == ['tools/alpha.py', 'tools/registry.py', 'tools/tests/test_alpha.py']
    assert lanes[1]['owned'] == ['tools/beta.py', 'tools/tests/test_beta.py']


# -- --agents ---------------------------------------------------------------------------------------


def test_agents_sets_and_prints_arrows(repo, capsys):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1') == 0
    assert said(capsys) == batch_line(repo) + '; Task 1 -> agent a1; Task 2 -> agent none'
    assert [lane['agent'] for lane in record(repo)['lanes']] == ['a1', None]
    assert land(repo, '--agents', 'plan.md', '1', '2=a2') == 0
    assert said(capsys) == batch_line(repo) + '; Task 1 -> agent a1; Task 2 -> agent a2'


def test_agents_idempotent(repo, capsys):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1', '2=a2') == 0
    first = said(capsys)
    before = record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns
    assert land(repo, '--agents', 'plan.md', '1', '2=a2', '1=a1') == 0
    assert said(capsys) == first
    assert (record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns) == before


@pytest.mark.parametrize('pairs', [['1a1'], ['1='], ['1=../x'], ['1=' + 'a' * 65], ['9=a1'], ['1=a1', '2=a1'],
                                   ['=a1'], ['1=a1=b'], ['1=a1', '1=a2'], ['1=' + 'a' * 59], ['1=a..b']])
def test_agents_usage_exit_2(repo, capsys, pairs):
    opened(repo, capsys)
    state = main_state(repo)
    assert land(repo, '--agents', 'plan.md', '1', *pairs) == 2
    assert said(capsys)
    assert main_state(repo) == state


def test_agents_id_set_on_another_task_exit_2(repo, capsys):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1') == 0
    said(capsys)
    state = main_state(repo)
    assert land(repo, '--agents', 'plan.md', '1', '2=a1') == 2
    assert 'a1' in said(capsys)
    assert main_state(repo) == state


def test_agents_bad_id_line_names_the_rule(repo, capsys):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=a..b') == 2
    out = said(capsys)
    most = land_state.AGENT_NAME_MOST - len(AGENT_PREFIX)
    assert f'1-{most} ' in out and '..' in out and 'underscore' in out and NL not in out


def test_agents_longest_id_reaches_the_branch_check(repo, capsys):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=' + 'a' * 58) == 1
    assert 'run the batch in order' in said(capsys)


def test_land_help_names_every_mode():
    parser = sessions.build_parser()
    commands = next(action for action in parser._actions
                    if isinstance(getattr(action, 'choices', None), dict) and 'land' in action.choices)
    text = next(choice.help for choice in commands._choices_actions if choice.dest == 'land')
    assert all('--' + mode in text for mode in ('open', 'agents', 'accept', 'close', 'snapshot', 'status'))


def test_agents_missing_branch(repo, capsys):
    opened(repo, capsys)
    state = main_state(repo)
    assert land(repo, '--agents', 'plan.md', '1', '1=zz') == 1
    assert said(capsys) == ('No branch worktree-agent-zz: no worktree for this agent (web and chat surfaces make '
                            'none: run the batch in order).')
    assert main_state(repo) == state


def test_agents_branch_without_tree(repo, capsys):
    opened(repo, capsys)
    git(repo.main, 'branch', 'worktree-agent-zz')
    state = main_state(repo)
    assert land(repo, '--agents', 'plan.md', '1', '1=zz') == 1
    assert said(capsys) == 'Branch worktree-agent-zz has no worktree listed.'
    assert main_state(repo) == state


def test_agents_other_id_refused(repo, capsys):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1') == 0
    said(capsys)
    state = main_state(repo)
    assert land(repo, '--agents', 'plan.md', '1', '1=a2') == 1
    assert said(capsys) == 'Task 1 already has agent a1.'
    assert main_state(repo) == state


def test_agents_no_record_refused(repo, capsys):
    state = main_state(repo)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1') == 1
    assert '--open' in said(capsys)
    assert main_state(repo) == state


# -- --status, --snapshot ---------------------------------------------------------------------------


def test_status_no_batch_line(repo, capsys):
    assert land(repo, '--status') == 0
    assert said(capsys) == 'No open batch.'


def test_status_lines(repo, capsys):
    landing = Landing('b' * 40, 'c' * 40, 'd' * 40, 'unit: 3 passed', STAMP)
    pending = Landing('c' * 40, 'e' * 40, 'f' * 40, 'unit: 4 passed', STAMP)
    lanes = [Lane('1', 'a1', ['tools/alpha.py'], 'landed', None, [landing]),
             Lane('2', None, ['tools/beta.py'], 'open', pending, [])]
    key = land_state.plan_key(repo.main / 'plan.md')
    land_state.write_record(repo.main / '.git', BatchRecord(key, 1, 'refs/heads/main', 'a' * 40, 'c' * 40,
                                                            '0123456789abcdef', lanes))
    assert land(repo, '--status') == 0
    assert said(capsys).split(NL) == [
        f'Batch 1 of {key}: ref refs/heads/main; base {"a" * 40}; head {"c" * 40}; snapshot 0123456789abcdef',
        'Task 1: agent a1; landed; 1 landings',
        '  ' + land_state.landing_line('1', landing),
        f'Task 2: agent none; open; 0 landings; pending {"c" * 40}..{"e" * 40}']


def test_status_read_only(repo, capsys, monkeypatch):
    opened(repo, capsys)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1') == 0
    said(capsys)
    before = record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns

    def refused(*_args, **_options):
        raise AssertionError('--status wrote or locked')
    patch_all(monkeypatch, 'write_record', refused)
    patch_all(monkeypatch, 'land_lock', refused)
    assert land(repo, '--status') == 0
    assert said(capsys).startswith('Batch 1 of ')
    assert (record_path(repo).read_bytes(), record_path(repo).stat().st_mtime_ns) == before
    assert not lock_path(repo).exists()


def test_snapshot_command_prints_hex(repo, capsys, monkeypatch):
    (repo.main / 'tools' / 'alpha.py').write_text('dirty' + NL, encoding='utf-8')

    def refused(*_args, **_options):
        raise AssertionError('--snapshot wrote or locked')
    patch_all(monkeypatch, 'write_record', refused)
    patch_all(monkeypatch, 'land_lock', refused)
    assert land(repo, '--snapshot', 'plan.md', '2') == 0
    assert said(capsys) == stored_snapshot(repo, 2)
    assert not record_path(repo).exists() and not lock_path(repo).exists()


# -- parser, usage, lock, foreign faults ------------------------------------------------------------


FORMS = [(['--open', 'plan.md', '1'], 'open'), (['--agents', 'plan.md', '1', '1=a1', '2=a2'], 'agents'),
         (['plan.md', '1'], None), (['--accept', 'plan.md', '1'], 'accept'),
         (['--close', 'plan.md', '1', '--given-up', '1', '--given-up', '2'], 'close'),
         (['--close', 'plan.md', '1'], 'close'), (['--snapshot', 'plan.md', '1'], 'snapshot'), (['--status'], 'status')]
MODES = ('open', 'agents', 'accept', 'close', 'snapshot', 'status')


@pytest.mark.parametrize('words, mode', FORMS)
def test_command_forms_parse(words, mode):
    args = sessions.build_parser().parse_args(['land', *words])
    assert args.command == 'land'
    assert [name for name in MODES if getattr(args, name)] == ([mode] if mode else [])
    positionals = [word for word in words if not word.startswith('--')]
    if '--given-up' in words:
        assert args.given_up == ['1', '2']
        positionals = positionals[:2]
    else:
        assert args.given_up == []
    assert [args.plan, args.item, *args.pairs][:len(positionals)] == positionals


def test_two_mode_flags_exit_2():
    with pytest.raises(SystemExit) as raised:
        sessions.build_parser().parse_args(['land', '--open', '--close', 'plan.md', '1'])
    assert raised.value.code == 2


@pytest.mark.parametrize('words', [[], ['--open', 'plan.md'], ['--status', 'plan.md'], ['plan.md', '1', '1=a1'],
                                   ['--open', 'plan.md', '1', '--given-up', '1'], ['--open', 'plan.md', 'x'],
                                   ['--open', 'plan.md', '0'], ['--agents', 'plan.md', '1'],
                                   ['--snapshot', 'plan.md', '1', '1=a1'], ['--status', '--given-up', '1'],
                                   ['--open', 'plan.md', '1', '--tests', 'on'], ['--status', '--tests', 'off']])
def test_usage_exit_2(repo, capsys, words):
    state = main_state(repo)
    assert land(repo, *words) == 2
    out = said(capsys)
    assert out.startswith('Usage: sessions.py land')
    assert out == sessions.LAND_USAGE
    assert main_state(repo) == state


def test_usage_lists_the_eight_forms():
    assert sessions.LAND_USAGE.split(NL) == [
        'Usage: sessions.py land --open <plan.md> <n>',
        '       sessions.py land --agents <plan.md> <n> <task id>=<agent id> ...',
        '       sessions.py land <plan.md> <task id> [--tests on|off]',
        '       sessions.py land --accept <plan.md> <n>',
        '       sessions.py land --close <plan.md> <n> [--given-up <task id>]...',
        '       sessions.py land --snapshot <plan.md> <n>',
        '       sessions.py land --status',
        '       sessions.py land --branch <pi/role|j<N>|worktree-agent-id> --commit <sha> [--protected-ok] [--ok d<N>] '
        '[--tests on|off]']


def test_mutating_commands_hold_the_lock(repo, capsys):
    opened(repo, capsys)
    plant_lock(repo.main / '.git', os.getpid(), process_creation_time(os.getpid()))
    stored = record_path(repo).read_bytes()
    os.remove(record_path(repo))
    assert land(repo, '--open', 'plan.md', '1') == 75
    assert not record_path(repo).exists()
    record_path(repo).write_bytes(stored)
    assert land(repo, '--agents', 'plan.md', '1', '1=a1') == 75
    assert record_path(repo).read_bytes() == stored
    said(capsys)
    assert land(repo, '--status') == 0
    assert land(repo, '--snapshot', 'plan.md', '1') == 0
    assert lock_path(repo).exists()


def test_foreign_errors_exit_2(repo, capsys):
    (repo.main / '.claude' / 'lane-rules.json').write_text('{', encoding='utf-8')
    assert land(repo, '--open', 'plan.md', '1') == 2
    assert said(capsys).startswith('.claude/lane-rules.json: ')
    assert land(repo, '--snapshot', 'plan.md', '1') == 2
    assert said(capsys).startswith('.claude/lane-rules.json: ')
    assert not record_path(repo).exists()
    (repo.main / '.claude' / 'lane-rules.json').unlink()
    (repo.main / 'plan.md').write_bytes(bytes([0xFF, 0xFE, 0xFF]))
    assert land(repo, '--open', 'plan.md', '1') == 2
    assert said(capsys).startswith('Cannot read the plan ')
    assert not record_path(repo).exists()
