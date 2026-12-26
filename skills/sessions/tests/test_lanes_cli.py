"""j207 T2c: `sessions.py batch <plan.md>`: git facts into the checks, the printed lines and exit codes, the run-and-land
procedure. Each test builds a temp git repo (never the real one) with CLAUDE_CONFIG_DIR in another folder; plans are
synthetic text in the shape of real plans."""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

import sessions
import sessions_batch
import sessions_land
import sessions_lanes
import sessions_parser
from helpers import NOW, fresh_repo, git
from sessions_batch import procedure
from sessions_lanes import Batch

TICK = chr(96)
NL = chr(10)
BOM = chr(0xFEFF)

TRACKED = ('tools/alpha.py', 'tools/beta.py', 'tools/tests/test_alpha.py', 'tools/tests/test_beta.py')


def code(text):
    return TICK + text + TICK


def task(task_id, *paths):
    lines = ['### Task ' + task_id + ': a piece', '', '**Files:**']
    lines += ['- Modify: ' + code(path) for path in paths]
    return [*lines, '']


def plan_text(*blocks, marks=('Batch: Task 1, Task 2',)):
    lines = ['# A plan', '', *marks, '']
    for block in blocks:
        lines += block
    return NL.join(lines) + NL


TWO = plan_text(task('1', 'tools/alpha.py', 'tools/tests/test_alpha.py'),
                task('2', 'tools/beta.py', 'tools/tests/test_beta.py'))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repo holding the TRACKED files, made the current directory; the config root is another folder."""
    folder = fresh_repo(tmp_path, monkeypatch)
    for path in TRACKED:
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text('x' + NL, encoding='utf-8')
    git(folder, 'add', '.')
    return folder


def batch(tmp_path, *words):
    config = tmp_path / 'config'
    config.mkdir(exist_ok=True)
    return sessions.main(['batch', *words], {'CLAUDE_CONFIG_DIR': str(config)}, NOW)


def put_plan(folder, text, name='plan.md', raw=None):
    path = folder / name
    path.write_bytes(raw if raw is not None else text.encode('utf-8'))
    return name


def run(tmp_path, capsys, folder, text, name='plan.md'):
    put_plan(folder, text, name)
    capsys.readouterr()
    code_ = batch(tmp_path, name)
    return code_, capsys.readouterr().out


def put_map(folder, targets):
    (folder / '.claude').mkdir(exist_ok=True)
    (folder / '.claude' / 'tests.json').write_text(json.dumps({'version': 1, 'targets': targets}), encoding='utf-8')


PASS_LINE = 'Batch 1: Task 1, Task 2: disjoint (4 paths), no dependency.'


def test_no_batch_line(tmp_path, capsys, repo):
    status, out = run(tmp_path, capsys, repo, plan_text(task('1', 'tools/alpha.py'), marks=()))
    assert status == 0
    assert out.strip() == 'No batch: every task runs in order.'


def test_no_mark_with_a_parse_refusal_is_no_batch(tmp_path, capsys, repo):
    # Spec D2 (review N1): no `Batch:` line -> `No batch`, exit 0, whatever else the parser would refuse.
    verbless = ['### Task 2: a piece', '', '**Files:** ' + code('tools/beta.py'), '']
    status, out = run(tmp_path, capsys, repo, plan_text(task('1', 'tools/alpha.py'), verbless, marks=()))
    assert (status, out.strip()) == (0, 'No batch: every task runs in order.')


def test_near_miss_mark_alone_refuses(tmp_path, capsys, repo):
    # review N2: a bold mark is a refusal, never a silent `No batch`.
    text = plan_text(task('1', 'tools/alpha.py'), task('2', 'tools/beta.py'), marks=('**Batch:** Task 1, Task 2',))
    status, out = run(tmp_path, capsys, repo, text)
    assert status == 1
    assert 'a batch mark starts its line' in out and 'No batch' not in out


def test_pass_prints_line_and_steps(tmp_path, capsys, repo):
    put_map(repo, [{'name': 'x', 'paths': ['other/**']}])
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 0
    assert out.splitlines()[0] == PASS_LINE
    assert 'Component independence' not in out
    assert len([line for line in out.splitlines() if re.match('[1-6][.] ', line)]) == 6
    assert '1=<agent id> 2=<agent id>' in out


def step(out, number):
    return next(line for line in out.splitlines() if line.startswith(f'{number}. '))


def test_procedure_pins_each_step(tmp_path, capsys, repo):
    put_map(repo, [])
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 0
    tree = sessions_batch._top(repo).as_posix()
    one, two, three, four, five, six = (step(out, number) for number in range(1, 7))
    assert 'sessions.py land --open plan.md 1' in one
    assert '`Batch 1: BASE <sha>; snapshot <hex>`' in one
    assert "this plan's SDD progress.md" in one and '.superpowers/sdd/plan/progress.md' in one
    assert 'sessions.py land --status' in one
    assert 'It refuses (exit 1) on a batch problem or a missing test map: run the members in order' in one  # T5-m3
    assert '`lean-worker`' in two
    assert 'isolation: "worktree"' in two
    assert 'run --one' in two
    assert 'gc.auto=0' in two
    assert 'no sessions.py state commands' in two
    assert tree + '/temp/batch1-task-1-report.md' in two and tree + '/temp/batch1-task-2-run.txt' in two
    assert "a builder edits only inside its own tree; the main tree's path is for its two temp/ files" in two
    assert 'a member whose worktree is refused (size cap, disk floor) runs in order after the batch' in two
    assert 'Every task before Task 1 closed' in two
    assert 'sessions.py land --agents plan.md 1 1=<agent id> 2=<agent id>' in two
    assert 'sessions.py land plan.md <task id>' in three
    assert three.startswith('3. Land one at a time in the main tree, ')  # T5-m4: the plan path is the main tree's
    assert '2 = usage or environment (fix the command or the machine, then rerun)' in three  # T5-m1
    assert 'a refusal (1 or 2) that says stop for the owner waits for the owner' in three
    assert 'copy each landing line into progress.md' in three and 'its accept line into progress.md' in three  # T5-m2
    for phrase in ('0 = landed', '1 = refused', '2 = usage or environment', '3 = tests could not prove it',
                   '75 = hold', 'sessions.py land --accept plan.md 1', 'stop for the owner',
                   "the tool's longest timeout", 'background command', 'wait for its notice',
                   'safe to kill and rerun'):
        assert phrase in three
    assert 'runs the tests only when the setting is on (`--tests on`' in three
    assert '`tests: off at landing (push batch runs the full tier)`' in three
    assert four.startswith('4. Review: a task review only for a risky lane')  # j596 Q3 B
    assert "the landing line's `<land_base>..<tip>`; its fix rounds resume the lane's builder" in four
    assert 'Else the feature review follows by that rule.' in four
    assert 'resume' in four and 'resume' in five
    order = [five.index(words) for words in (  # j824: close, combined run, a fix on its lane, only then the cleaning
        'sessions.py land --close plan.md 1', "testing.py run --since <the job's BASE> --job j<id>",
        'sessions.py land --branch worktree-agent-<agent id> --commit <sha>',
        'testing.py run --failed --job j<id>', 'Only after the combined run passed', 'worktrees --clean agent-')]
    assert order == sorted(order)
    assert "After the plan's last task or batch" in five and 'goes on without a test run' in five
    assert "After the combined run passed: the project's push step." in five
    assert '--given-up <task id>' in five
    assert five.startswith('5. Close the batch in the main tree ')  # T5-m4
    assert '`sessions.py land --close plan.md 1 --given-up <task id>`' in five  # T5-m5: the whole form, parsed below
    assert ('The close line goes into progress.md; it holds no landing lines (the record goes with it): copy them '
            'first.') in five  # T5-m2
    assert '(ledger line)' not in five and 'a progress.md line names the lane and why it was given up' in five
    assert 'The next task or batch starts once every member is closed; never two batches at once' in five
    assert "the project's push step" in five
    assert 'sessions.py land --status' in six
    assert 'never re-dispatch' in six
    assert 'nothing to main but landings' in six
    assert out.count("the project's push step") == 1
    for gone in ('git hash-object', 'merge --ff-only', '--lane-paths', ':(exclude)', 'LAND_BASE'):
        assert gone not in out


def test_procedure_is_one_function_with_the_ids():
    lines = procedure(Batch(2, 5, ('3a', '3b')), Path('p.md'))
    text = NL.join(lines)
    assert 'Batch 2' in text and 'Task 3a' in text and 'Task 3b' in text and '<main tree>/temp/batch2-task-3a' in text


def test_batch_brief_protects_evidence_on_a_retry(tmp_path):
    # The same plan, another plan and a resumed builder can all receive the same suggested names.
    batch = Batch(2, 5, ('3a', '3b'))
    old = tmp_path / 'temp' / 'batch2-task-3a-report.md'
    old.parent.mkdir()
    with old.open('x', encoding='utf-8') as handle:
        handle.write('prior evidence')
    for plan in ('one.md', 'another.md'):
        brief = next(line for line in procedure(batch, tmp_path / plan, tmp_path) if line.startswith('2. '))
        for member in batch.members:
            for suffix in ('report.md', 'run.txt'):
                assert f'{tmp_path.as_posix()}/temp/batch2-task-{member}-{suffix}' in brief
        for rule in ('create each file exclusively', 'keep the prefix', 'report the actual paths',
                     'distinct commit subject', 'generated files', 'map coverage'):
            assert rule in brief, rule
    assert old.read_text(encoding='utf-8') == 'prior evidence'


def board_above(repo, style_line=''):
    # an agreement in the folder holding the repository: a workspace with `Style: workspace`, else a per-project board
    rules = repo.parent / '.claude' / 'rules'
    rules.mkdir(parents=True, exist_ok=True)
    (rules / 'sessions.md').write_text('<!-- /sessions agreement for: Robin -->' + NL + style_line + '# Working' + NL,
                                       encoding='utf-8')


def test_inside_a_workspace_the_procedure_gains_the_dispatch_line_after_its_header(tmp_path, capsys, repo):
    # j233 (design 2026-11-30 D4): an isolated agent's worktree is made in the repository the controller's shell is in
    put_map(repo, [])
    status, plain = run(tmp_path, capsys, repo, TWO)
    board_above(repo, 'Style: workspace' + NL)
    workspace_status, out = run(tmp_path, capsys, repo, TWO)
    tree = sessions_batch._top(repo).as_posix()
    lines = plain.splitlines()
    assert lines[1] == 'Run and land Batch 1 (Task 1, Task 2):'
    dispatch = (f'Dispatch from inside {tree}: cd there first (an isolated agent' + "'" + 's worktree is made in the '
                'repository your shell is in).')
    assert (status, workspace_status) == (0, 0)
    assert out.splitlines() == [*lines[:2], dispatch, *lines[2:]]


@pytest.mark.parametrize('parent', [None, ''])
def test_per_project_the_batch_prints_the_procedure_unchanged(tmp_path, capsys, repo, parent):
    # D5 pin: no workspace above (none, or a board with no Style line) -> procedure()'s own text, byte for byte
    put_map(repo, [])
    if parent is not None:
        board_above(repo, parent)
    status, out = run(tmp_path, capsys, repo, TWO)
    checked = sessions_batch.check_plan(repo, Path('plan.md'))
    steps = procedure(sessions_batch._plan_order(checked.batches[0], checked.tasks), checked.plan_path, checked.top)
    assert status == 0 and out == NL.join([PASS_LINE, *steps]) + NL
    assert 'Dispatch from inside' not in out


def test_the_dispatch_line_is_procedures_own_text_given_by_its_caller():
    plain = procedure(Batch(2, 5, ('3a', '3b')), Path('p.md'), Path('/w/app'))
    lines = procedure(Batch(2, 5, ('3a', '3b')), Path('p.md'), Path('/w/app'), workspace=True)
    assert lines[1].startswith('Dispatch from inside /w/app: cd there first') and [lines[0], *lines[2:]] == plain


def test_plan_outside_the_main_tree_printed_absolute(tmp_path, capsys, repo):
    # review I4 (a), T2c-m2: a plan outside the main tree is named by its absolute path, with no exclude anywhere.
    outside = tmp_path / 'plans'
    outside.mkdir()
    (outside / 'plan.md').write_text(TWO, encoding='utf-8')
    capsys.readouterr()
    assert batch(tmp_path, str(outside / 'plan.md')) == 0
    out = capsys.readouterr().out
    assert 'sessions.py land --open ' + outside.as_posix() + '/plan.md 1' in step(out, 1)
    assert 'sessions.py land ' + outside.as_posix() + '/plan.md <task id>' in step(out, 3)
    assert ':(exclude)' not in out


def test_plan_path_with_a_space_is_quoted(tmp_path, capsys, repo):
    # review N3 (f): the printed command keeps a path with a space whole.
    (repo / 'my plans').mkdir()
    status, out = run(tmp_path, capsys, repo, TWO, name='my plans/plan.md')
    assert status == 0
    assert 'sessions.py land "my plans/plan.md" <task id>' in step(out, 3)
    assert 'sessions.py land --open "my plans/plan.md" 1' in step(out, 1)


def test_printed_land_commands_parse(tmp_path, capsys, repo):
    # every `sessions.py land ...` the procedure prints is a form the parser accepts, placeholders filled.
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 0
    spans = re.findall('`(sessions[.]py land [^`]*)`', out)
    assert len(spans) >= 7
    assert any(span.startswith('sessions.py land --close') and '--given-up' in span for span in spans)  # T5-m5
    for span in spans:
        words = shlex.split(span.replace('<task id>', '1').replace('<agent id>', 'a1'))
        assert words[:2] == ['sessions.py', 'land']
        arguments = sessions.build_parser().parse_args(words[1:])
        assert arguments.command == 'land', span
        mode = next((name for name in sessions_land.MODES if getattr(arguments, name)),
                    'branch' if arguments.branch else 'lane')
        assert sessions_land._usage(mode, arguments) is not None, span  # the words the mode takes, as run_land checks


def test_landing_order_is_plan_order(tmp_path, capsys, repo):
    # review N3 (e): a mark listing Task 2 first still lands Task 1 first.
    text = plan_text(task('1', 'tools/alpha.py'), task('2', 'tools/beta.py'), marks=('Batch: Task 2, Task 1',))
    status, out = run(tmp_path, capsys, repo, text)
    assert status == 0
    assert 'plan order (Task 1, then Task 2)' in step(out, 3)
    assert 'Every task before Task 1 closed' in step(out, 2)


def test_two_batches_one_bad_both_reported(tmp_path, capsys, repo):
    text = plan_text(task('1', 'tools/alpha.py'), task('2', 'tools/beta.py'), task('3', 'tools/alpha.py'),
                     task('4', 'tools/alpha.py'),
                     marks=('Batch: Task 1, Task 2', 'Batch: Task 3, Task 4'))
    status, out = run(tmp_path, capsys, repo, text)
    assert status == 1
    assert 'Batch 1: Task 1, Task 2: disjoint (2 paths), no dependency.' in out
    assert 'Batch 2' in out and 'can name the same file' in out
    assert not [line for line in out.splitlines() if re.match('[1-6][.] ', line)]
    assert 'Run and land' not in out


def test_parser_refusal_is_exit_1_without_steps(tmp_path, capsys, repo):
    text = TWO + '### Task x1 a heading whose id does not parse' + NL
    status, out = run(tmp_path, capsys, repo, text)
    assert status == 1
    assert re.search('^Line [0-9]+: ', out, re.MULTILINE)
    assert 'Run and land' not in out


def test_ignored_span_refused(tmp_path, capsys, repo):
    (repo / '.gitignore').write_text('*.log' + NL, encoding='utf-8')
    text = plan_text(task('1', 'tools/alpha.py'), [*task('2', 'tools/beta.py')[:-1], '- Create: ' + code('tools/out.log'), ''])
    status, out = run(tmp_path, capsys, repo, text)
    assert status == 1
    assert 'ignored' in out and 'tools/out.log' in out


def test_no_map_suffix(tmp_path, capsys, repo):
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 0
    assert out.splitlines()[0] == PASS_LINE + ' Component independence not checked.'


def test_test_target_collision_refused(tmp_path, capsys, repo):
    put_map(repo, [{'name': 'tools', 'paths': ['tools/**']}])
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 1
    assert 'one test target' in out
    assert 'mark its target `batch_shared: true` in .claude/tests.json' in out  # j500 T4: the way out


def test_batch_shared_target_is_no_collision(tmp_path, capsys, repo):
    # j500 A2: a structural check whose paths glob every test file (`tools/tests/test_*.py`) runs beside each lane;
    # the map marks it `batch_shared: true`, and B5 leaves it out. The same target unmarked still refuses.
    scan = {'name': 'parts', 'paths': ['tools/tests/test_*.py'], 'command': ['python', 'scan.py']}
    put_map(repo, [scan])
    assert run(tmp_path, capsys, repo, TWO)[0] == 1
    put_map(repo, [{**scan, 'batch_shared': True}])
    status, out = run(tmp_path, capsys, repo, TWO)
    assert (status, out.splitlines()[0]) == (0, PASS_LINE)


def test_batch_shared_must_be_true_or_false(tmp_path, capsys, repo):
    put_map(repo, [{'name': 'parts', 'paths': ['tools/tests/test_*.py'], 'batch_shared': 'yes'}])
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 2
    assert 'batch_shared' in out


def test_malformed_tests_json_exit_2(tmp_path, capsys, repo):
    (repo / '.claude').mkdir()
    (repo / '.claude' / 'tests.json').write_text('{not json', encoding='utf-8')
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 2
    assert 'tests.json' in out
    assert 'Run and land' not in out


def test_tests_json_wrong_shape_exit_2(tmp_path, capsys, repo):
    (repo / '.claude').mkdir()
    (repo / '.claude' / 'tests.json').write_text(json.dumps({'version': 1, 'targets': [{'name': 'x'}]}),
                                                 encoding='utf-8')
    status, out = run(tmp_path, capsys, repo, TWO)
    assert status == 2


def test_not_a_repo_exit_2(tmp_path, monkeypatch, capsys):
    folder = tmp_path / 'plain'
    folder.mkdir()
    monkeypatch.chdir(folder)
    put_plan(folder, TWO)
    capsys.readouterr()
    assert batch(tmp_path, 'plan.md') == 2
    assert 'Not a git repository' in capsys.readouterr().out


def test_unreadable_plan_exit_2(tmp_path, capsys, repo):
    capsys.readouterr()
    assert batch(tmp_path, 'missing.md') == 2
    assert 'Cannot read the plan' in capsys.readouterr().out


def test_runs_from_subfolder(tmp_path, monkeypatch, capsys, repo):
    put_map(repo, [])
    put_plan(repo, TWO)
    (repo / 'tools' / 'deep').mkdir()
    monkeypatch.chdir(repo / 'tools' / 'deep')
    capsys.readouterr()
    assert batch(tmp_path, '../../plan.md') == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == PASS_LINE
    assert 'sessions.py land plan.md <task id>' in out  # printed relative to the main tree, where it runs


def test_config_root_is_not_the_repo(tmp_path, capsys, repo):
    config = tmp_path / 'config'
    config.mkdir()
    (config / 'tools').mkdir()
    (config / 'tools' / 'alpha.py').write_text('x', encoding='utf-8')  # the config root holds look-alike files
    put_plan(repo, TWO)
    capsys.readouterr()
    assert batch(tmp_path, 'plan.md') == 0
    assert capsys.readouterr().out.splitlines()[0].startswith(PASS_LINE)
    assert not (repo / 'sessions.db').exists()


def test_runs_without_session_id_or_db(tmp_path, monkeypatch, capsys, repo):
    for name in ('CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID', 'CLAUDE_SESSION_ID'):
        monkeypatch.delenv(name, raising=False)
    put_plan(repo, TWO)
    before = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*') if '.git' not in path.parts)
    capsys.readouterr()
    status = sessions.main(['batch', 'plan.md'], {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}, NOW)
    assert status == 0
    after = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*') if '.git' not in path.parts)
    assert after == before  # nothing written anywhere: no database, no record, no stamp
    assert not list(tmp_path.rglob('*.db'))


def test_crlf_and_bom_plan_same_result(tmp_path, capsys, repo):
    put_map(repo, [])
    plain, out_plain = run(tmp_path, capsys, repo, TWO)
    raw = (BOM + TWO.replace(NL, chr(13) + NL)).encode('utf-8')
    put_plan(repo, None, 'crlf.md', raw=raw)
    capsys.readouterr()
    assert batch(tmp_path, 'crlf.md') == plain == 0
    crlf_out = capsys.readouterr().out.replace('crlf.md', 'plan.md').replace('sdd/crlf/', 'sdd/plan/')
    assert crlf_out == out_plain  # the whole output, the plan's name aside (review T2c-m7)


def test_batch_help_names_the_member_cap(monkeypatch):
    # review T2c-m4: the help reads BATCH_MOST, never a copy of it.
    monkeypatch.setattr(sessions_lanes, 'BATCH_MOST', 5)
    parser = sessions_parser.build_parser()  # built here: conftest's remembered one has the number it was built with
    commands = next(action for action in parser._actions if action.dest == 'command')
    help_text = next(choice.help for choice in commands._choices_actions if choice.dest == 'batch')
    assert '(2-5 tasks at once' in help_text


def test_usage_exit_2(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        batch(tmp_path)
    assert stop.value.code == 2


def test_real_command_line(tmp_path, repo):
    """The script itself, from the repo folder: exit code and first line."""
    put_plan(repo, TWO)
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}
    ran = subprocess.run([sys.executable, str(Path(sessions.__file__)), 'batch', 'plan.md'], cwd=repo,
                         capture_output=True, text=True, env=env, timeout=120)
    assert ran.returncode == 0
    assert ran.stdout.splitlines()[0].startswith(PASS_LINE)


# -- `batch --lane-paths <plan> <task id> <base>..<head>`: a lane's changed paths against the task's Files (j207 T3) ------

def commit(folder, message='change'):
    git(folder, '-c', 'user.name=Lane', '-c', 'user.email=lane@example.com', '-c', 'commit.gpgsign=false',
        'commit', '-q', '-m', message)
    return git(folder, 'rev-parse', 'HEAD').stdout.strip()


def edit(folder, path, text='y'):
    (folder / path).parent.mkdir(parents=True, exist_ok=True)
    (folder / path).write_text(text + NL, encoding='utf-8')
    git(folder, 'add', path)


@pytest.fixture
def lane(repo):
    """The repo with TRACKED committed (the base sha) and TWO as plan.md (untracked); Task 1 owns alpha and its test."""
    put_plan(repo, TWO)
    return commit(repo, 'base')


def lane_paths(tmp_path, capsys, *words):
    capsys.readouterr()
    status = batch(tmp_path, '--lane-paths', 'plan.md', *words)
    return status, capsys.readouterr().out


def test_lane_inside(tmp_path, capsys, repo, lane):
    edit(repo, 'tools/alpha.py')
    edit(repo, 'tools/tests/test_alpha.py')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..HEAD')
    assert (status, out.splitlines()) == (0, ["Within Task 1's files: 2 paths."])


def test_lane_outside_listed(tmp_path, capsys, repo, lane):
    edit(repo, 'tools/alpha.py')
    edit(repo, 'tools/beta.py')
    edit(repo, 'tools/new.py')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..HEAD')
    assert status == 1
    assert out.splitlines() == ["Outside Task 1's files:", 'tools/beta.py', 'tools/new.py']


def test_lane_rename_shows_both_names(tmp_path, capsys, repo, lane):
    git(repo, 'mv', 'tools/beta.py', 'tools/gamma.py')
    git(repo, 'mv', 'tools/alpha.py', 'tools/delta.py')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..HEAD')
    assert status == 1
    # beta -> gamma: both names outside; alpha -> delta: the old name is inside, the new one is not
    assert out.splitlines() == ["Outside Task 1's files:", 'tools/beta.py', 'tools/delta.py', 'tools/gamma.py']


def test_added_then_deleted_outside_refused(tmp_path, capsys, repo, lane):
    edit(repo, 'tools/stray.py')
    commit(repo, 'add a stray')
    git(repo, 'rm', '-q', 'tools/stray.py')
    head = commit(repo, 'delete it again')
    assert git(repo, 'diff', '--name-only', lane + '..' + head).stdout.strip() == ''  # the two-dot diff shows nothing
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..' + head)
    assert status == 1
    assert out.splitlines() == ["Outside Task 1's files:", 'tools/stray.py']


def test_glob_files_cover_changed(tmp_path, capsys, repo):
    text = plan_text(task('1', 'tools/*.py', 'docs/**'), task('2', 'tools/beta.py'), marks=())
    put_plan(repo, text)
    base = commit(repo, 'base')
    edit(repo, 'tools/alpha.py')
    edit(repo, 'docs/deep/note.md')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', base + '..HEAD')
    assert (status, out.splitlines()) == (0, ["Within Task 1's files: 2 paths."])
    edit(repo, 'tools/tests/test_alpha.py')  # one folder deeper than `tools/*.py` reaches
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', base + '..HEAD')
    assert (status, out.splitlines()) == (1, ["Outside Task 1's files:", 'tools/tests/test_alpha.py'])


def test_rebased_over_other_lane_main_range_ok(tmp_path, capsys, repo, lane):
    git(repo, 'checkout', '-q', '-b', 'worktree-agent-one')
    edit(repo, 'tools/alpha.py')
    commit(repo, 'lane work')
    git(repo, 'checkout', '-q', '-b', 'landed-other', lane)
    edit(repo, 'tools/beta.py')
    main_head = commit(repo, 'the other lane landed')
    git(repo, 'checkout', '-q', 'worktree-agent-one')
    ran = git(repo, '-c', 'user.name=Lane', '-c', 'user.email=lane@example.com', 'rebase', main_head)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    status, out = lane_paths(tmp_path, capsys, '1', main_head + '..worktree-agent-one')
    assert (status, out.splitlines()) == (0, ["Within Task 1's files: 1 paths."])
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..worktree-agent-one')  # a stale base blames the lane
    assert status == 1 and 'tools/beta.py' in out


def test_bad_range_exit_2(tmp_path, capsys, repo, lane):
    for text in ('nosuchbranch..HEAD', lane + '..nosuchbranch', 'HEAD'):
        status, out = lane_paths(tmp_path, capsys, '1', text)
        assert status == 2, text
        assert 'Within' not in out


def test_dash_range_exit_2(tmp_path, capsys, repo, lane):
    mark = tmp_path / 'written.txt'
    dashed = '--output=' + str(mark) + '..HEAD'
    with pytest.raises(SystemExit) as stop:  # the command line: argparse takes it for an option
        lane_paths(tmp_path, capsys, '1', dashed)
    assert stop.value.code == 2
    capsys.readouterr()
    assert sessions_batch.run_lane_paths(repo, Path('plan.md'), '1', dashed, None) == 2  # the function refuses it too
    assert not mark.exists()


def test_unknown_task_exit_2(tmp_path, capsys, repo, lane):
    status, out = lane_paths(tmp_path, capsys, '9', lane + '..HEAD')
    assert status == 2
    assert 'Task 9' in out


def test_empty_range_zero_paths(tmp_path, capsys, repo, lane):
    status, out = lane_paths(tmp_path, capsys, '1', 'HEAD..HEAD')
    assert (status, out.splitlines()) == (0, ["Within Task 1's files: 0 paths."])


def test_lane_paths_needs_task_and_range(tmp_path, capsys, repo, lane):
    for words in ((), ('1',)):
        status, out = lane_paths(tmp_path, capsys, *words)
        assert status == 2
        assert 'Usage' in out
    capsys.readouterr()
    assert batch(tmp_path, 'plan.md', '1', lane + '..HEAD') == 2  # extra words without --lane-paths


def test_repo_option_names_the_repo(tmp_path, monkeypatch, capsys, repo, lane):
    edit(repo, 'tools/alpha.py')
    commit(repo)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    put_plan(elsewhere, TWO)
    monkeypatch.chdir(elsewhere)
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..HEAD')
    assert status == 2 and 'Not a git repository' in out
    status, out = lane_paths(tmp_path, capsys, '1', lane + '..HEAD', '--repo', str(repo))
    assert (status, out.splitlines()) == (0, ["Within Task 1's files: 1 paths."])


def test_outside_paths_function():
    tasks = sessions_lanes.parse_plan(plan_text(task('1', 'tools/alpha.py', 'docs/**'), marks=()))[0]
    assert sessions_batch.outside_paths(tasks[0], ['tools/alpha.py', 'docs/a/b.md', 'z.py', 'a.py']) == ['a.py', 'z.py']


def test_lane_paths_command_line_and_writes_nothing(tmp_path, tmp_path_factory, repo, lane):
    edit(repo, 'tools/beta.py')
    commit(repo)
    before = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*') if '.git' not in path.parts)
    # The call log (sessions_calls.py: one line per call, beside the accounts file) goes to its own temp folder,
    # so the listing below still proves the command itself writes nothing.
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'),
           'SINTER_ACCOUNTS': str(tmp_path_factory.mktemp('call-log') / 'accounts.json')}
    ran = subprocess.run([sys.executable, str(Path(sessions.__file__)), 'batch', '--lane-paths', 'plan.md', '1',
                          lane + '..HEAD'], cwd=repo, capture_output=True, text=True, env=env, timeout=120)
    assert ran.returncode == 1
    assert ran.stdout.splitlines() == ["Outside Task 1's files:", 'tools/beta.py']
    after = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob('*') if '.git' not in path.parts)
    assert after == before


def test_folder_files_span_covers_everything_below(tmp_path, capsys, repo):
    """A Files span `dir/` reads as `dir/**` (the parser's rule), so a lane's `dir/x.py` is within."""
    text = plan_text(task('1', 'tools/'), task('2', 'docs/other.md'), marks=())
    put_plan(repo, text)
    base = commit(repo, 'base')
    edit(repo, 'tools/x.py')
    edit(repo, 'tools/tests/deep/y.py')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', base + '..HEAD')
    assert (status, out.splitlines()) == (0, ["Within Task 1's files: 2 paths."])
    edit(repo, 'docs/z.md')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', base + '..HEAD')
    assert (status, out.splitlines()) == (1, ["Outside Task 1's files:", 'docs/z.md'])


def test_three_dot_range_exit_2(tmp_path, capsys, repo, lane):
    edit(repo, 'tools/alpha.py')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', lane + '...HEAD')
    assert status == 2
    assert 'Within' not in out and 'Outside' not in out


def test_task_with_two_headings_exit_2(tmp_path, capsys, repo):
    text = plan_text(task('1', 'tools/alpha.py'), task('2', 'tools/beta.py'), task('1', 'tools/beta.py'), marks=())
    put_plan(repo, text)
    base = commit(repo, 'base')
    edit(repo, 'tools/alpha.py')
    commit(repo)
    status, out = lane_paths(tmp_path, capsys, '1', base + '..HEAD')
    assert status == 2
    assert 'Task 1' in out and 'two headings' in out
    lines = text.splitlines()
    first, second = [number + 1 for number, line in enumerate(lines) if line.startswith('### Task 1')]
    assert f'lines {first} and {second}' in out
    status, out = lane_paths(tmp_path, capsys, '2', base + '..HEAD')  # a task with one heading is unaffected
    assert status == 1
