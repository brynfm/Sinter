"""A targeted run takes only the test files the change feeds (testing_select), through its function and the CLI."""
import json
import sys

import pytest
import testing_select

CONFTEST = "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent.parent / 'pkg'))\n"
FILES = {
    'pkg/core.py': 'VALUE = 1\n',
    'pkg/leaf.py': 'DEPTH = 2\n',
    'pkg/mid.py': 'import leaf\n',
    'pkg/data.json': '{}\n',
    'tests/conftest.py': CONFTEST,
    'tests/test_core.py': 'import core\ndef test_core():\n    assert core.VALUE == 1\n',
    'tests/test_mid.py': 'from mid import leaf\ndef test_mid():\n    assert leaf.DEPTH == 2\n',
    'tests/test_data.py': "def test_data():\n    assert 'data.json'\n",
    'tests/test_other.py': 'def test_other():\n    pass\n',
}
COMMAND = [sys.executable, '-m', 'pytest', 'tests', '-q', '-p', 'no:cacheprovider']
MAP = {'version': 1, 'full': {'budget_minutes': 5}, 'no_tests': ['.claude/**'],
       'targets': [{'name': 't', 'paths': ['pkg/**', 'tests/**'], 'command': COMMAND}]}


def project(repo):
    repo.write_map(MAP)
    for path, text in FILES.items():
        repo.write(path, text)
    return repo.commit()


def picked(repo, *changed):
    return testing_select.narrow(repo.path, {'t': (COMMAND, MAP['targets'][0]['paths'])}, {'t': list(changed)})['t']


def test_each_change_picks_the_nearest_tests_that_read_it(repo):
    project(repo)
    assert picked(repo, 'pkg/core.py').files == ('tests/test_core.py',)  # direct importer; no other test
    assert picked(repo, 'pkg/leaf.py').files == ('tests/test_mid.py',)  # no test imports it: one level up
    assert picked(repo, 'pkg/data.json').files == ('tests/test_data.py',)  # named in a test's text
    assert picked(repo, 'tests/test_other.py').files == ('tests/test_other.py',)  # a changed test: itself
    assert len(picked(repo, 'tests/conftest.py').files) == 4  # conftest: its folder's tests
    assert picked(repo, 'pkg/core.py', 'pkg/leaf.py').universe == 4
    assert picked(repo, 'pkg/gone.py').files is None  # cannot be scanned: the whole target


def test_a_narrowed_run_records_its_files_and_is_never_reused_as_the_whole_target(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    base = project(repo)
    repo.write('pkg/core.py', 'VALUE = 1  # edited\n')
    plan = repo.cli('run', '--plan', '--since', base)
    assert 'tests/test_core.py' in plan.out and 'test_other' not in plan.out, plan.out
    assert repo.cli('run', '--since', base, '--job', 'none').code == 0
    lines = [json.loads(line) for line in (repo.path.parent / 'records').rglob('runs.jsonl').__next__()
             .read_text(encoding='utf-8').splitlines()]
    [run] = [line for line in lines if line.get('kind') == 'run']
    assert run['files'] == ['tests/test_core.py'] and 'tests/test_core.py' in run['command']
    whole = repo.cli('run', '--plan', '--target', 't')
    assert 'REUSED' not in whole.out and 'RUN' in whole.out, whole.out
    status = json.loads(next((repo.path.parent / 'records').rglob('status.json')).read_text(encoding='utf-8'))
    assert status['targets']['t']['last']['files'] == 1  # the PASS shown is one test file's, not the target's
    assert 'committed_tree' not in run and status['full_by_head'] == {}, status  # a narrowed run proves no head


def two_targets(repo, monkeypatch, code='0'):
    """Target t narrows, target u is one command that exits `code`; then a commit of job j7 that feeds both. The base."""
    monkeypatch.delenv('SINTER_JOB', raising=False)
    project(repo)
    command = ['{python}', '-c', f'import os; raise SystemExit({code})']
    repo.write_map({**MAP, 'targets': [*MAP['targets'], {'name': 'u', 'paths': ['pkg/**'], 'command': command}]})
    repo.write('.gitignore', '__pycache__/\n')
    base = repo.commit()
    repo.write('pkg/core.py', 'VALUE = 1  # edited\n')
    repo.commit(message='j7: edit')
    return base


def job_lines(repo, job):
    record = next((repo.path.parent / 'records').rglob('runs.jsonl')).read_text(encoding='utf-8')
    return [line for line in map(json.loads, record.splitlines()) if line.get('job') == job and line['kind'] == 'job-run']


def test_a_run_paused_part_way_keeps_the_narrowed_targets_that_passed(repo, monkeypatch):
    base = two_targets(repo, monkeypatch, "75 if os.environ.get('MACHINE_BUSY') else 0")
    monkeypatch.setenv('MACHINE_BUSY', '1')
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 75
    monkeypatch.delenv('MACHINE_BUSY')
    again = repo.cli('run', '--since', base, '--job', 'j7')
    assert again.code == 0 and '1 to run, 1 reused' in again.out, again.out
    assert repo.cli('covered', base, 'HEAD').code == 0


def test_a_jobs_first_run_that_reuses_every_target_is_its_run(repo, monkeypatch):
    base = two_targets(repo, monkeypatch)
    assert repo.cli('run', '--since', base, '--job', 'none').code == 0
    assert repo.cli('run', '--files', 'pkg/core.py', '--job', 'j7').code == 0 and not job_lines(repo, 'j7')  # no base
    repo.write('.claude/note.txt', 'x\n')
    repo.git('add', '.claude/note.txt')
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 0 and not job_lines(repo, 'j7')  # uncommitted work
    repo.git('rm', '-q', '-f', '.claude/note.txt')
    assert repo.cli('covered', base, 'HEAD').code == 1
    for _ in range(2):  # the second adds nothing
        reused = repo.cli('run', '--since', base, '--job', 'j7')
        assert reused.code == 0 and '0 to run, 2 reused' in reused.out, reused.out
        assert len(job_lines(repo, 'j7')) == 1
    assert repo.cli('covered', base, 'HEAD').code == 0


def test_a_failed_job_stays_failed_whatever_passes_it_reuses(repo, monkeypatch):
    base = two_targets(repo, monkeypatch, '1')
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 1
    for pick in (['--since', base, '--only', 't'], ['--target', 't'], ['--files', 'tests/test_core.py']):
        repo.cli('run', *pick, '--job', 'j7')
        assert job_lines(repo, 'j7')[-1]['failed'] == {'u': []}, pick
    assert repo.cli('covered', base, 'HEAD').code == 1


def test_a_commit_landing_during_an_all_reused_run_is_not_in_its_line(repo, monkeypatch):
    import testing_lanes
    base = two_targets(repo, monkeypatch)
    assert repo.cli('run', '--since', base, '--job', 'none').code == 0
    run_units = testing_lanes.run_units

    def commit_first(*args, **kwargs):
        repo.write('pkg/core.py', 'VALUE = 2\n')
        repo.commit(message='j7: more')
        return run_units(*args, **kwargs)

    monkeypatch.setattr(testing_lanes, 'run_units', commit_first)
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 0 and not job_lines(repo, 'j7')


def test_a_run_of_one_target_leaves_the_jobs_run_to_come(repo, monkeypatch):
    base = two_targets(repo, monkeypatch, '1')
    for name, code in (('t', 0), ('u', 1)):
        assert repo.cli('run', '--since', base, '--only', name, '--job', 'j7').code == code
        assert not job_lines(repo, 'j7') and repo.cli('covered', base, 'HEAD').code == 1
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 1  # u runs again, and fails


FAILS = ['{python}', '-c', 'raise SystemExit(1)']


@pytest.mark.parametrize('pick, command, code', [
    (['--target', 't'], FAILS, 1), (['--since', 'HEAD~1'], FAILS, 1),
    (['--since', 'HEAD~2'], ['no-such-program'], 3)])
def test_a_fix_run_after_a_run_that_proved_less_takes_the_whole_range(repo, monkeypatch, pick, command, code):
    base = two_targets(repo, monkeypatch)
    repo.write_map({**MAP, 'targets': [*MAP['targets'], {'name': 'u', 'paths': ['pkg/core.py'], 'command': command}]})
    repo.write('pkg/leaf.py', FILES['pkg/leaf.py'] + '# edited\n')
    repo.commit(message='j7: leaf')
    assert repo.cli('run', *pick, '--job', 'j7').code == (3 if code == 3 else 0) and job_lines(repo, 'j7')
    repo.write('pkg/leaf.py', FILES['pkg/leaf.py'] + '# edited again\n')
    repo.commit(message='j7: review fix')
    fixed = repo.cli('run', '--since', base, '--fix', '--job', 'j7')
    assert fixed.code == code and repo.cli('covered', base, 'HEAD').code == 1, fixed.out


def test_an_uncovered_path_gives_a_reused_run_no_line(repo, monkeypatch):
    base = two_targets(repo, monkeypatch)
    repo.write('elsewhere/x.txt', 'x\n')
    repo.commit(message='j7: a path no target reads')
    repo.cli('run', '--since', base, '--job', 'none')
    assert repo.cli('run', '--since', base, '--job', 'j7').code == 2 and not job_lines(repo, 'j7')


def reuses(repo, *picks):
    return ' 1 reused' in repo.cli('run', '--plan', *picks).out


def test_a_narrowed_pass_counts_only_for_its_files_and_content(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    project(repo)
    repo.write('.gitignore', '__pycache__/\n')
    repo.write('pkg/core.py', 'VALUE = 1  # edited\n')
    repo.write('pkg/leaf.py', FILES['pkg/leaf.py'] + '# edited\n')
    assert repo.cli('run', '--files', 'pkg/core.py', '--job', 'none').code == 0
    assert reuses(repo, '--files', 'pkg/core.py')
    assert not reuses(repo, '--files', 'pkg/core.py', 'pkg/leaf.py') and not reuses(repo, '--target', 't')
    repo.write('pkg/leaf.py', FILES['pkg/leaf.py'])
    assert not reuses(repo, '--files', 'pkg/core.py')  # other content
    repo.write('pkg/leaf.py', FILES['pkg/leaf.py'] + '# edited\n')
    repo.write_map({**MAP, 'targets': [{**MAP['targets'][0], 'command': [*COMMAND, '-q']}]})
    assert not reuses(repo, '--files', 'pkg/core.py')  # another command


def test_a_narrowed_pass_never_outranks_a_failure_on_the_same_content(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    project(repo)
    repo.write('.gitignore', '__pycache__/\n')
    repo.write('tests/test_other.py', 'def test_other():\n    assert False\n')
    assert repo.cli('run', '--target', 't', '--job', 'none').code == 1
    assert repo.cli('run', '--files', 'pkg/core.py', '--job', 'none').code == 0
    assert not reuses(repo, '--files', 'pkg/core.py')


def test_a_narrowed_run_executes_only_its_files(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    project(repo)
    repo.write('tests/test_other.py', 'def test_other():\n    assert False\n')  # fails if the whole target runs
    base = repo.commit()
    repo.write('pkg/core.py', 'VALUE = 1  # edited\n')
    result = repo.cli('run', '--since', base, '--job', 'none')
    assert result.code == 0, result.out


def test_a_module_no_test_reaches_runs_nothing(repo):
    base = project(repo)
    repo.write('pkg/unused.py', 'X = 1\n')
    result = repo.cli('run', '--since', base, '--job', 'none')
    assert result.code == 0 and testing_select.NO_TEST_READS in result.out, result.out


def extra(repo, files, command=COMMAND):
    """The project plus `files`; the narrowing of `changed` under `command`."""
    project(repo)
    for path, text in files.items():
        repo.write(path, text)
    repo.commit()
    return lambda *changed: testing_select.narrow(repo.path, {'t': (command, ['pkg/**', 'tests/**'])},
                                                  {'t': list(changed)})['t']


def test_a_non_python_file_no_test_names_runs_the_whole_target(repo):
    narrow = extra(repo, {'pkg/notes.txt': 'nobody reads this\n'})
    assert narrow('pkg/notes.txt').files is None


def test_a_file_read_by_glob_or_through_a_module_picks_those_tests(repo):
    narrow = extra(repo, {'pkg/rules/a.md': 'words\n',
                          'tests/test_rules.py': "import pathlib\nRULES = pathlib.Path('pkg') / 'rules'\n"
                                                 "def test_size():\n    assert list(RULES.glob('*.md'))\n",
                          'pkg/style.css': 'p {}\n',
                          'pkg/app.py': "STYLE = 'style.css'\n",
                          'tests/test_app.py': 'import app\ndef test_app():\n    assert app.STYLE\n'})
    assert narrow('pkg/rules/a.md').files == ('tests/test_rules.py',)
    assert narrow('pkg/style.css').files == ('tests/test_app.py',)


def test_a_module_globbed_by_part_of_its_name_picks_that_test_too(repo):
    glob = "import pathlib\nPARTS = (pathlib.Path('.') / 'pkg').glob('{}')\ndef test_parts():\n    assert PARTS\n"
    narrow = extra(repo, {'pkg/part_one.py': 'X = 1\n', 'tests/test_one.py': 'import part_one\n',
                          'tests/test_types.py': glob.format('part*.py'), 'tests/test_every.py': glob.format('*.py'),
                          'tests/test_others.py': glob.format('other*.py')})
    assert narrow('pkg/part_one.py').files == ('tests/test_one.py', 'tests/test_types.py')


def test_a_dotfile_named_in_a_test_picks_it(repo):
    narrow = extra(repo, {'pkg/.gitignore': 'x\n',
                          'tests/test_ignore.py': "def test_ignore():\n    assert '.gitignore'\n"})
    assert narrow('pkg/.gitignore').files == ('tests/test_ignore.py',)


def test_files_git_cannot_list_run_the_whole_target(tmp_path):
    folder = tmp_path / 'plain'
    for path, text in FILES.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding='utf-8')
    found = testing_select.narrow(folder, {'t': (COMMAND, ['pkg/**'])}, {'t': ['pkg/core.py']})['t']
    assert found.files is None


def test_a_module_only_conftest_imports_picks_the_conftest_folder(repo):
    narrow = extra(repo, {'pkg/fixture.py': 'X = 1\n', 'tests/conftest.py': CONFTEST + 'import fixture\n'})
    assert len(narrow('pkg/fixture.py').files) == 4


def test_a_module_picks_the_test_named_after_it_when_only_others_name_the_module(repo):
    """Else a change breaks the module's own test, which reaches it through the program, and no run says so."""
    narrow = extra(repo, {'pkg/app_check.py': 'X = 1\n', 'tests/test_check.py': 'def test_check():\n    pass\n',
                          'tests/test_near.py': 'import app_check\ndef test_near():\n    pass\n'})
    assert narrow('pkg/app_check.py').files == ('tests/test_check.py', 'tests/test_near.py')


MARK = '# testing-select: entry ' + 'test\n'


@pytest.mark.parametrize('files, changed, picked_files', [
    ({}, ['lib/tool.py'], ('tests/test_entry.py', 'tests/test_near.py')),  # an input: the near test and the entry test
    ({}, ['lib/tool.py', 'tests/conftest.py'], None),  # a changed conftest: its whole folder
    ({}, ['lib/tool.json'], None),  # not Python: what reads it is less sure
    ({'pkg/core.py': 'import tool\n'}, ['pkg/core.py'], None),  # the target's own path
    ({'tests/test_near.py': 'def test_near():\n    pass\n'}, ['lib/tool.py'], None),  # no near test
    ({'tests/test_entry.py': 'def test_entry():\n    pass\n'}, ['lib/tool.py'], None),  # no entry test
    ({'tests/conftest.py': CONFTEST}, ['lib/tool.py'], ('tests/test_entry.py', 'tests/test_near.py')),  # conftest not met
    ({'tests/sub/conftest.py': "READS = 'tool.py'\n", 'tests/sub/test_sub.py': 'def test_sub():\n    pass\n',
      'tests/sub/test_sub_entry.py': MARK + 'def test_sub_entry():\n    pass\n'}, ['lib/tool.py'],  # sub: no near test
     ('tests/sub/test_sub.py', 'tests/sub/test_sub_entry.py', 'tests/test_entry.py', 'tests/test_near.py')),
])
def test_an_input_that_reaches_conftest_picks_its_near_tests_and_the_entry_tests(repo, files, changed, picked_files):
    project(repo)
    for path, text in {
            'lib/tool.py': 'X = 1\n', 'lib/tool.json': '{}\n', 'pkg/core.py': 'VALUE = 1\n',
            'tests/conftest.py': CONFTEST + "import core\nREADS = 'tool.py', 'tool.json'\n",
            'tests/test_near.py': "def test_near():\n    assert 'tool.py', 'tool.json'\n",
            'tests/test_entry.py': MARK + 'def test_entry():\n    pass\n', **files}.items():
        repo.write(path, text)
    target = {**MAP['targets'][0], 'inputs': ['lib/**']}
    repo.write_map({**MAP, 'targets': [target]})
    repo.commit()
    plan = json.loads(repo.cli('run', '--plan', '--json', '--files', *changed).out)
    everything = sorted(path.relative_to(repo.path).as_posix() for path in repo.path.glob('tests/test_*.py'))
    assert sorted(plan['files']['t']) == (everything if picked_files is None else list(picked_files))


def test_a_reads_line_adds_its_test_to_what_else_a_change_picks(repo):
    """Fault: a test that globs a folder of modules is left out when a new module breaks it, and main goes red later."""
    scan = '# testing-select: reads ' + 'lib/**/*.py, pkg/*.py\ndef test_scan():\n    pass\n'
    narrow = extra(repo, {'tests/test_scan.py': scan, 'pkg/alone.py': 'X = 1\n', 'pkg/notes.json': '{}\n'})
    assert narrow('pkg/core.py').files == ('tests/test_core.py', 'tests/test_scan.py')
    assert narrow('pkg/alone.py').files == ('tests/test_scan.py',)
    assert 'tests/test_scan.py' not in narrow('tests/test_core.py').files
    assert narrow('pkg/notes.json').files is None  # no test names it: whole, as before
    repo.write('tests/test_scan.py', scan.replace('*.py\n', '*.json\n'))
    assert narrow('pkg/notes.json').files is None  # a READS line never narrows what runs whole
    assert testing_select.reached(repo.path, ['pkg/alone.py'], ['tests/test_scan.py']) == set()


def test_an_import_after_a_byte_order_mark_counts(repo):
    narrow = extra(repo, {'pkg/marked.py': 'X = 1\n', 'tests/test_marked.py': '﻿import marked\n'})
    assert narrow('pkg/marked.py').files == ('tests/test_marked.py',)


def test_a_root_test_path_is_read_as_the_scan_writes_it(repo):
    command = [sys.executable, '-m', 'pytest', '.', '-q']
    narrow = extra(repo, {'test_top.py': 'import core\n'}, command)  # a test at the root: `./test_top.py` once
    assert set(narrow('pkg/core.py').files) == {'tests/test_core.py', 'test_top.py'}


def test_commands_or_settings_it_cannot_read_run_whole(repo, monkeypatch):
    narrow = extra(repo, {})
    for options in (['--cov', 'pkg'], ['-k', 'core'], ['-m', 'slow']):  # unknown option, filters
        command = [*COMMAND[:3], *options, *COMMAND[3:]]
        assert testing_select.narrow(repo.path, {'t': (command, ['pkg/**'])}, {'t': ['pkg/core.py']})['t'].files \
            is None, options
    room = testing_select.ARGV_ROOM
    monkeypatch.setattr(testing_select, 'ARGV_ROOM', 5)  # past Windows' command line
    assert narrow('pkg/core.py').files is None
    monkeypatch.setattr(testing_select, 'ARGV_ROOM', room)
    assert narrow('pkg/core.py').files == ('tests/test_core.py',)
    repo.write('pytest.ini', '[pytest]\npython_files = check_*.py\n')
    assert narrow('pkg/core.py').files is None


def test_a_narrowed_command_differs_only_in_its_test_paths(repo):
    project(repo)  # pytest picks rootdir as for the whole command: JUnit names and conftest reach stay the same
    assert testing_select.narrow_argv(COMMAND, ['tests/test_core.py'], repo.path) == \
        (*COMMAND[:3], 'tests/test_core.py', *COMMAND[4:])


def test_a_narrowed_run_is_no_memory_baseline():
    import testing_slots  # noqa: PLC0415
    line = {'kind': 'run', 'target': 't', 'passed': True, 'peak_rss_bytes': 10}
    assert testing_slots._eligible(line, 't') and not testing_slots._eligible({**line, 'files': ['a']}, 't')


def test_run_main_takes_the_targets_marked_main_and_never_counts_as_a_job_run(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    project(repo)
    assert repo.cli('run', '--main', '--plan').code == 2  # no target marked: the error names the key
    repo.write_map({**MAP, 'targets': [{**MAP['targets'][0], 'main': True},
                                       {'name': 'u', 'paths': ['pkg/**'], 'command': COMMAND}]})
    repo.commit()
    plan = json.loads(repo.cli('run', '--main', '--plan', '--json').out)
    assert plan['selected'] == ['t']
    assert repo.cli('run', '--main', '--job', 'j1').code == 2  # --job is refused with --main, never ignored
    assert repo.cli('run', '--main').code == 0
    assert repo.cli('run', '--main', '--fresh').code == 0  # a main run is not a job's one run


def test_repeated_target_flags_add_up_and_never_drop_the_first(repo, monkeypatch):
    monkeypatch.delenv('SINTER_JOB', raising=False)
    project(repo)
    repo.write_map({**MAP, 'targets': [*MAP['targets'], {'name': 'u', 'paths': ['pkg/**'], 'command': COMMAND}]})
    repo.commit()
    plan = json.loads(repo.cli('run', '--plan', '--json', '--target', 't', '--target', 'u').out)
    assert sorted(plan['selected']) == ['t', 'u']
    plan = json.loads(repo.cli('run', '--plan', '--json', '--target', 't', 'u').out)
    assert sorted(plan['selected']) == ['t', 'u']  # the one-flag list form still works
    plan = json.loads(repo.cli('run', '--plan', '--json', '--target', 't', '--target', 't').out)
    assert plan['selected'] == ['t']  # a name given twice runs once
