"""A targeted run takes only the test files the change feeds (testing_select), through its function and the CLI."""
import json
import sys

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
