"""testing.py sizes: code files past the soft or hard line limit; a file new or grown since REF past hard exits 1;
tests, generated, vendored, the map's exempt globs and non-code files aside; `run` prints and records the flags of
its touched files (sizeFlags) without changing its exit code."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import testing
import testing_sizes

SKILL = Path(__file__).resolve().parent.parent / 'skill'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LIMITS = {'soft': 3, 'hard': 6}
SHOWN = '(soft 3, hard 6)'


def lines(count: int) -> str:
    return ''.join(f'line {number}\n' for number in range(count))


@pytest.fixture
def mapped(repo, simple_map):
    """A repo whose map sets soft 3, hard 6; nothing committed yet."""
    repo.write_map(simple_map(fileLines=LIMITS))
    return repo


def test_soft_file_warns_and_exits_0(mapped):
    mapped.write('a/mid.py', lines(4))
    mapped.write('a/small.py', lines(3))
    mapped.commit()
    result = mapped.cli('sizes')
    assert result.code == 0, result.out + result.err
    assert f'SOFT 4 a/mid.py {SHOWN}' in result.out.splitlines()
    assert 'small.py' not in result.out
    assert result.out.splitlines()[-1].startswith('sizes: ') and '1 SOFT' in result.out.splitlines()[-1]


def test_hard_file_unchanged_or_shrunk_exits_0(mapped):
    mapped.write('a/big.py', lines(9))
    mapped.commit()
    result = mapped.cli('sizes')
    assert result.code == 0 and f'HARD 9 a/big.py {SHOWN}' in result.out.splitlines(), result.out
    mapped.write('a/big.py', lines(8))
    result = mapped.cli('sizes')
    assert result.code == 0 and f'HARD 8 a/big.py {SHOWN}' in result.out.splitlines(), result.out


def test_hard_file_that_grew_exits_1_with_the_fix(mapped):
    mapped.write('a/big.py', lines(9))
    mapped.commit()
    mapped.write('a/big.py', lines(10))
    result = mapped.cli('sizes')
    assert result.code == 1, result.out
    assert f'HARD+GREW 10 a/big.py {SHOWN}: {testing_sizes.SPLIT_HINT}' in result.out.splitlines()
    assert '1 HARD+GREW' in result.out.splitlines()[-1]


def test_new_hard_file_exits_1(mapped):
    mapped.write('b/new.py', lines(7))
    assert mapped.cli('sizes').code == 1  # no commit yet: every file is new
    base = mapped.commit('.claude/tests.json')
    assert mapped.cli('sizes').code == 1  # untracked: new since HEAD
    mapped.commit()
    assert mapped.cli('sizes').code == 0  # committed: unchanged since HEAD
    result = mapped.cli('sizes', '--since', base)
    assert result.code == 1 and result.out.startswith(f'HARD+GREW 7 b/new.py {SHOWN}'), result.out


def test_a_since_that_names_no_commit_exits_2(mapped):
    mapped.commit()
    result = mapped.cli('sizes', '--since', 'no-such-ref')
    assert result.code == 2 and 'no-such-ref' in result.err


def test_json_lists_path_lines_status_grew(mapped):
    mapped.write('a/mid.py', lines(4))
    mapped.write('a/big.py', lines(9))
    mapped.commit()
    mapped.write('a/big.py', lines(10))
    result = mapped.cli('sizes', '--json')
    assert result.code == 1
    assert json.loads(result.out) == [{'path': 'a/big.py', 'lines': 10, 'status': 'HARD', 'grew': True},
                                      {'path': 'a/mid.py', 'lines': 4, 'status': 'SOFT', 'grew': False}]


EXEMPT = ['tests/t.py', 'pkg/tests/t.py', 'pkg/test/t.go', 'pkg/test_one.py', 'pkg/one_test.py', 'web/a.test.ts',
          'web/a.spec.js', 'web/lib.min.js', 'third-party/x.py', 'web/node_modules/m/i.js', 'go/vendor/v.go',
          'gen/set.py', 'gen/true.py', 'legacy/old.py', 'data/big.json', 'docs/big.md']


def test_tests_generated_vendored_mapped_and_non_code_files_are_exempt(repo, simple_map):
    repo.write_map(simple_map(fileLines={**LIMITS, 'exempt': ['legacy/**']}))
    attributes = ['gen/set.py linguist-generated', 'gen/true.py linguist-generated=true',
                  'gen/unset.py -linguist-generated']
    repo.write('.gitattributes', ''.join(f'{line}\n' for line in attributes))
    for path in [*EXEMPT, 'gen/unset.py']:
        repo.write(path, lines(9))
    repo.commit()
    repo.write('.gitignore', 'ignored/\n')
    repo.write('ignored/big.py', lines(9))  # untracked and ignored: never listed
    repo.write('pkg/grown.py', lines(9))
    result = repo.cli('sizes', '--json')
    assert sorted(flag['path'] for flag in json.loads(result.out)) == ['gen/unset.py', 'pkg/grown.py'], result.out


@pytest.mark.parametrize('file_lines, reason', [
    ({'soft': 0}, 'fileLines.soft'),
    ({'soft': True}, 'fileLines.soft'),
    ({'hard': 2.5}, 'fileLines.hard'),
    ({'soft': 6, 'hard': 6}, 'below'),
    ({'soft': testing_sizes.HARD_LINES}, 'below'),  # soft alone, past the default hard
    ({'exempt': 'legacy/**'}, 'fileLines.exempt'),
    ({'exempt': ['/legacy/**']}, 'fileLines.exempt'),
    ({'max': 5}, 'unknown key max'),
    ([], 'must be an object'),
])
def test_bad_file_lines_is_a_config_error(repo, simple_map, file_lines, reason):
    repo.write_map(simple_map(fileLines=file_lines))
    with pytest.raises(testing.ConfigError) as error:
        testing.load_config(repo.path)
    assert 'fileLines' in str(error.value) and reason in str(error.value)


def test_a_bad_map_exits_2_from_the_script_too(repo, simple_map):
    """Run as a script, the sizes module raises the script's own ConfigError: a reason, never a traceback."""
    repo.write_map(simple_map(fileLines={'soft': 0}))
    result = repo.cli_process('sizes')
    assert result.code == 2 and 'fileLines.soft' in result.err and 'Traceback' not in result.err, result.err


def test_no_map_runs_on_the_default_limits(repo):
    soft, hard = testing_sizes.SOFT_LINES, testing_sizes.HARD_LINES
    repo.write('src/long.py', lines(soft + 1))
    repo.write('src/short.py', lines(soft))
    result = repo.cli('sizes')
    assert result.code == 0, result.out + result.err
    assert f'SOFT {soft + 1} src/long.py (soft {soft}, hard {hard})' in result.out.splitlines()
    assert 'short.py' not in result.out


def test_run_since_prints_and_records_touched_flags(repo, simple_map):
    repo.write_map(simple_map(fileLines=LIMITS))
    repo.write('a/mid.py', lines(2))
    repo.write('a/big.py', lines(9))
    repo.write('b/untouched.py', lines(9))
    base = repo.commit()
    repo.write('a/mid.py', lines(4))
    repo.write('a/big.py', lines(10))  # grew past hard: the run's exit code stays its own
    result = repo.cli('run', '--since', base)
    assert result.code == 0, result.out + result.err
    out = result.out.splitlines()
    assert f'HARD 10 a/big.py {SHOWN}' in out and f'SOFT 4 a/mid.py {SHOWN}' in out
    assert 'untouched' not in result.out
    expected = [{'path': 'a/big.py', 'lines': 10, 'status': 'HARD'}, {'path': 'a/mid.py', 'lines': 4, 'status': 'SOFT'}]
    records = testing.read_records(testing.record_dir(repo.path, os.environ))
    assert [record['sizeFlags'] for record in records] == [expected]
    status = repo.cli('status', '--json')
    assert json.loads(status.out)['targets']['a']['last']['sizeFlags'] == expected


def test_loaded_by_path_under_another_name_its_siblings_import(tmp_path):
    """Another skill loads testing.py by path (its folder not on sys.path): the siblings import, and their
    `import testing` is that same module."""
    code = ('import importlib.util, sys\n'
            'spec = importlib.util.spec_from_file_location("other_name", sys.argv[1])\n'
            'module = importlib.util.module_from_spec(spec)\n'
            'sys.modules[spec.name] = module\n'
            'spec.loader.exec_module(module)\n'
            'print(module.testing_sizes._testing() is module, callable(module.read_records))\n')
    proc = subprocess.run([sys.executable, '-c', code, str(SKILL / 'testing.py')], cwd=tmp_path, capture_output=True,
                          text=True, env={**os.environ, 'PYTHONPATH': ''}, creationflags=NO_WINDOW)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ['True', 'True']


def test_the_sizes_module_imports_first_without_a_cycle(tmp_path):
    """`import testing_sizes` before testing has loaded: it reads testing only when a function runs."""
    code = ('import sys\n'
            'sys.path.insert(0, sys.argv[1])\n'
            'import testing_sizes\n'
            'print(testing_sizes.FileLines().soft == testing_sizes.SOFT_LINES, "testing" in sys.modules)\n')
    proc = subprocess.run([sys.executable, '-c', code, str(SKILL)], cwd=tmp_path, capture_output=True, text=True,
                          env={**os.environ, 'PYTHONPATH': ''}, creationflags=NO_WINDOW)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ['True', 'False']


def test_nothing_to_test_still_prints_the_touched_flags(repo, simple_map):
    repo.write_map(simple_map(fileLines=LIMITS))
    base = repo.commit()
    repo.write('docs/tool.py', lines(5))  # docs/** is no_tests: nothing to test
    result = repo.cli('run', '--since', base)
    assert result.code == 0 and 'NOTHING TO TEST' in result.out, result.out
    assert f'SOFT 5 docs/tool.py {SHOWN}' in result.out.splitlines()


def test_the_summary_names_files_checked_and_changed(mapped):
    mapped.write('a/one.py', lines(1))
    mapped.write('a/two.py', lines(1))
    mapped.commit()
    mapped.write('a/two.py', lines(2))
    mapped.write('a/three.py', lines(1))  # untracked: changed too
    last = mapped.cli('sizes').out.splitlines()[-1]
    assert last.startswith('sizes: 3 code files checked, 2 changed since HEAD'), last


@pytest.mark.parametrize('data, count', [(b'', 0), (b'a', 1), (b'a\n', 1), (b'a\r\nb', 2), (b'a\r\nb\r\n', 2)])
def test_count_lines_with_and_without_a_last_newline_and_crlf(data, count):
    assert testing_sizes.count_lines(data) == count
