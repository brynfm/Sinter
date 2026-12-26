"""testing.py shape: comment share of the added lines and of the file, history in added comments, function growth;
only the change's own lines are judged (moved text, other jobs' commits and dirty files never are); `run` prints and
records the flags without changing its exit code."""
import json
import os
import subprocess

import pytest

import testing
import testing_shape
import testing_shape_command
import testing_sizes

JOB = 'j' + '900'            # built at run time: no job id in a shipped file's text
OTHER_JOB = 'j' + '901'
HISTORY = 'fixed in ' + 'j' + '123, ' + '-'.join(('2026', '01', '02'))


def code(count: int, prefix: str = 'v', indent: str = '') -> list[str]:
    """`count` distinct code lines, 40 characters each when unindented."""
    return [f"{indent}{prefix}{n:03d} = '{'x' * 31}'"[:40 + len(indent)] for n in range(count)]


def comments(count: int, tag: str = 'c', indent: str = '') -> list[str]:
    """`count` distinct comment lines, 40 characters each when unindented."""
    return [f'{indent}# {tag}{n:03d} '.ljust(40 + len(indent), 'c') for n in range(count)]


def text(lines: list[str]) -> str:
    return ''.join(line + '\n' for line in lines)


def shape_flags(repo, base, shape=testing_shape.CodeShape()):
    paths = testing.changed_paths(repo.path, base, None, None).paths
    checked = testing_sizes.checked_paths(repo.path, paths, testing_sizes.FileLines())
    return testing_shape.flags(testing_shape.worktree_changes(repo.path, base, paths), shape, checked)


def judged(flags):
    return [flag for flag in flags if flag['status'] != 'STANDING']


def heavy_block() -> tuple[list[str], float]:
    """30 lines, 20 of them comment (docstring, `#`, inline), and their exact comment share by characters."""
    lines = ['def documented():', '    """' + 'd' * 37, *[f'    d{n:03d}'.ljust(44, 'd') for n in range(7)], '    """',
             *comments(10, 'k', '    '), '    value = 1  # ' + 'i' * 20, *code(8, 'w', '    '), '    return value']
    said = 40 + 7 * 40 + 3 + 10 * 40 + 22
    width = sum(len(line.strip()) for line in lines)
    return lines, said / width


def test_added_share_fails_over_half_and_needs_the_floor(repo):
    repo.write('a/m.py', text(code(40)))
    base = repo.commit()
    block, share = heavy_block()
    repo.write('a/m.py', text(code(40) + block))
    added = [flag for flag in shape_flags(repo, base) if flag['measure'] == 'added']
    assert added == [{'path': '*', 'measure': 'added', 'status': 'FAIL', 'share': round(share, 4),
                      'lines_share': round(19 / 30, 4)},
                     {'path': 'a/m.py', 'measure': 'added', 'status': 'FAIL', 'share': round(share, 4),
                      'lines_share': round(19 / 30, 4)}]
    repo.write('a/m.py', text(code(40) + comments(4) + code(2, 'w')))  # same ratio, 6 lines: under the floor
    assert shape_flags(repo, base) == []
    repo.write('a/m.py', text(code(40)))
    for name, prefix in (('b/one.py', 'y'), ('b/two.py', 'z')):  # 19 lines each: under the floor alone, not together
        repo.write(name, text(comments(15, prefix) + code(4, prefix)))
    assert [(f['path'], f['measure'], f['status']) for f in shape_flags(repo, base)] == [('*', 'added', 'FAIL')]


def test_file_fails_only_when_the_job_pushes_it_past_the_line(repo):
    standing = comments(30) + code(20)   # 60% comment: past the fail line before the job
    under = comments(20) + code(30)      # 40%
    repo.write('a/doc.py', text(standing))
    repo.write('a/under.py', text(under))
    repo.write('a/small.py', text(comments(6) + code(4)))
    base = repo.commit()
    repo.write('a/doc.py', text(standing + code(5, 'w')))
    assert [(f['measure'], f['status']) for f in shape_flags(repo, base)] == [('file', 'STANDING')]
    repo.write('a/doc.py', text(standing + comments(1, 'n') + code(1, 'w')))   # a map line and an import
    assert [(f['measure'], f['status']) for f in shape_flags(repo, base)] == [('file', 'STANDING')]
    repo.write('a/doc.py', text(standing))
    repo.write('a/under.py', text(under + comments(15, 'n')))
    flags = [f for f in shape_flags(repo, base) if f['measure'] == 'file']
    assert [(f['path'], f['status'], f['grew']) for f in flags] == [('a/under.py', 'FAIL', True)]
    assert flags[0]['basis'] == 0.4 and flags[0]['share'] > 0.5
    repo.write('a/under.py', text(under))
    repo.write('a/doc.py', text(standing))
    repo.write('a/small.py', text(comments(6) + code(4) + comments(5, 'n')))  # under FILE_FLOOR_LINES
    assert shape_flags(repo, base) == []


def test_history_in_added_comment_fails_not_in_code(repo):
    repo.write('a/m.py', text(code(40) + [f'# old: {HISTORY}']))
    base = repo.commit()
    repo.write('a/m.py', text(code(40) + [f'# old: {HISTORY}', f'# {HISTORY}', f'note = "{HISTORY}"']))
    repo.write('b/small.py', text(['x = 1', f'y = 2  # {HISTORY}']))
    flags = shape_flags(repo, base)
    assert [(f['path'], f['measure'], f['status'], f['line']) for f in flags] == [
        ('a/m.py', 'history', 'FAIL', 42), ('b/small.py', 'history', 'FAIL', 2)]
    assert flags[0]['text'] == f'# {HISTORY}'
    assert testing_shape.WAY_OUT in testing_shape_command.flag_text(flags[0])


def test_moved_block_not_judged(repo):
    block = [f'# {HISTORY}', *comments(29), 'def moved():', *code(14, 'm', '    ')]   # 45 lines, mostly comment
    repo.write('a/old.py', text(code(20) + block))
    base = repo.commit()
    repo.write('a/old.py', text(code(20)))
    repo.write('a/new.py', text(block))
    flags = shape_flags(repo, base)
    assert judged(flags) == []
    assert [(f['path'], f['measure']) for f in flags] == [('a/new.py', 'file')]   # standing: carried, not written


def test_function_grown_past_line_warns(repo):
    grown = ['def grown():', *code(49, 'g', '    ')]
    untouched = ['def untouched():', *code(199, 'u', '    ')]
    repo.write('a/f.py', text(grown + untouched))
    base = repo.commit()
    repo.write('a/f.py', text(grown + code(20, 'h', '    ') + untouched))
    assert shape_flags(repo, base) == [{'path': 'a/f.py', 'measure': 'function', 'status': 'WARN', 'name': 'grown',
                                        'lines': 70, 'basis': 50}]


def test_c_like_never_fails(repo):
    lines = [f'const s{n:03d} = "a // not a comment";' for n in range(40)]
    repo.write('a/m.ts', text(lines))
    base = repo.commit()
    repo.write('b/strings.ts', text(lines))   # new: every line added, `//` inside quotes is code
    assert shape_flags(repo, base) == []
    repo.write('a/m.ts', text(lines + ['// ' + 'c' * 37] * 30))
    flags = shape_flags(repo, base)
    assert {(f['path'], f['measure'], f['status']) for f in flags} == {
        ('*', 'added', 'WARN'), ('a/m.ts', 'added', 'WARN'), ('a/m.ts', 'file', 'WARN')}


def test_exempt_needs_reason(repo, simple_map):
    repo.write_map(simple_map(codeShape={'exempt': [{'glob': 'a/**', 'measure': 'history', 'reason': ' '}]}))
    with pytest.raises(testing.ConfigError, match=r'codeShape\.exempt'):
        testing.load_config(repo.path)
    reason = 'a command list docstring'
    repo.write_map(simple_map(codeShape={'exempt': [{'glob': 'a/**', 'measure': 'history', 'reason': reason}]}))
    shape = testing.load_config(repo.path).code_shape
    assert shape.exempt == (testing_shape.Exempt('a/**', 'history', reason),)
    repo.write('a/m.py', text(code(40)))
    base = repo.commit()
    block, _ = heavy_block()
    repo.write('a/m.py', text(code(40) + block + [f'# {HISTORY}']))
    assert {(f['path'], f['measure']) for f in shape_flags(repo, base, shape)} == {('*', 'added'), ('a/m.py', 'added')}


def test_untracked_file_counts_as_added(repo):
    base = repo.commit()
    repo.write('a/new.py', text(comments(30) + code(15)))
    assert {(f['path'], f['measure'], f['status']) for f in shape_flags(repo, base)} == {
        ('*', 'added', 'FAIL'), ('a/new.py', 'added', 'FAIL'), ('a/new.py', 'file', 'FAIL')}


# --- shape command ----------------------------------------------------------------------------------------------------

def test_shape_job_exits_1_then_0_after_fix_without_a_run(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/m.py', text(code(40)))
    repo.commit()
    block, _ = heavy_block()
    repo.write('a/m.py', text(code(40) + block))
    repo.commit(message=f'Add ({JOB} review M1)')
    breach = repo.cli('shape', '--job', JOB)
    assert breach.code == 1, breach.out + breach.err
    assert 'FAIL shape added a/m.py' in breach.out and testing_shape.WAY_OUT in breach.out
    repo.write('a/m.py', text(code(40) + code(10, 'w')))
    repo.commit(message=f'{JOB}: trim')
    fixed = repo.cli('shape', '--job', JOB)
    assert fixed.code == 0, fixed.out + fixed.err
    assert 'FAIL shape' not in fixed.out and '0 FAIL' in fixed.out
    assert testing.read_records(testing.record_dir(repo.path, os.environ)) == []


def test_shape_job_ignores_other_jobs_commits(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/m.py', text(code(40)))
    repo.commit()
    repo.write('a/m.py', text(code(40) + code(5, 'w')))
    repo.commit(message=f'{JOB}: code')
    block, _ = heavy_block()
    repo.write('a/m.py', text(code(40) + code(5, 'w') + block))
    repo.write('a/other.py', text(block + [f'# {HISTORY}']))
    repo.commit(message=f'{OTHER_JOB}: comments ({JOB} note)')
    repo.write('a/m.py', text(code(40) + code(5, 'w') + block + code(5, 'z')))
    repo.commit(message=f'{JOB}: more code')
    repo.write('a/dirty.py', text(block))   # another session's uncommitted file
    repo.write('a/m.py', text(code(40) + code(5, 'w') + block + code(5, 'z') + block))
    result = repo.cli('shape', '--job', JOB)
    assert result.code == 0, result.out + result.err
    assert 'FAIL shape' not in result.out and 'other.py' not in result.out and 'dirty.py' not in result.out


def test_shape_job_without_commits_says_not_measured_exit_0(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/m.py', text(comments(40)))
    repo.commit(message=f'{OTHER_JOB}: comments')
    result = repo.cli('shape', '--job', JOB)
    assert result.code == 0 and result.out.startswith(f'not measured: no commit names {JOB} '), result.out


def test_shape_all_lists_standing_exit_0(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/doc.py', text(comments(30) + code(20)))
    repo.write('a/plain.py', text(code(45)))
    repo.commit()
    result = repo.cli('shape', '--all')
    assert result.code == 0, result.out + result.err
    lines = result.out.splitlines()
    assert lines[0].startswith('STANDING shape file a/doc.py: comment 60% of characters')
    assert 'plain.py' not in result.out and lines[-1].startswith('code shape: 2 files measured')


# --- run ----------------------------------------------------------------------------------------------------------

def test_run_records_shape_flags_and_keeps_exit(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/m.py', text(code(40)))
    base = repo.commit()
    block, _ = heavy_block()
    repo.write('a/m.py', text(code(40) + block))
    result = repo.cli('run', '--since', base)
    assert result.code == 0, result.out + result.err
    assert any(line.startswith('FAIL shape added a/m.py') for line in result.out.splitlines()), result.out
    expected = shape_flags(repo, base)
    assert expected and all(flag['status'] == 'FAIL' for flag in expected)
    records = testing.read_records(testing.record_dir(repo.path, os.environ))
    assert [record['shapeFlags'] for record in records] == [expected]
    status = repo.cli('status', '--json')
    assert json.loads(status.out)['targets']['a']['last']['shapeFlags'] == expected


def test_duplicate_block_warns_once(repo, simple_map):
    repo.write_map(simple_map())
    block = [f'value_{n} = compute_{n}(first_argument, second_argument)' for n in range(10)]
    repo.write('a/orig.py', text(code(5) + block))
    base = repo.commit()
    repo.write('a/copy.py', text(['import os'] + block))
    result = repo.cli('shape', '--since', base, '--json')
    assert result.code == 0, result.out + result.err
    assert json.loads(result.out)['flags'] == [{'path': 'a/copy.py', 'measure': 'duplicate', 'status': 'WARN',
                                                'line': 2, 'other': 'a/orig.py:6'}]


def test_new_tests_past_the_limit_per_new_module_warn_and_moved_ones_are_not_new(repo, simple_map):
    def tests(names):
        return text([line for name in names for line in (f'def test_{name}():', '    assert 1', '')])

    repo.write_map(simple_map())
    repo.write('tests/test_old.py', tests(['kept', 'fixture', 'split']))
    repo.write('tests/test_gone.py', tests(['moved', 'moved_too']))
    base = repo.commit()
    repo.write('tests/test_old.py', tests(['kept', 'fixture']).replace('fixture()', 'fixture(tmp_path)'))
    (repo.path / 'tests/test_gone.py').unlink()
    repo.write('a/one.py', text(code(5)))
    repo.write('tests/test_one.py', tests(['moved', 'moved_too', 'split', *'abcde']).replace('split()', 'split(tmp_path)'))
    result = repo.cli('shape', '--since', base, '--json')
    assert json.loads(result.out)['flags'] == [], result.out  # five for one new module; the rest moved or changed
    repo.write('tests/one.test.ts', "test('split', () => {});\nit.each([f(1)])(\"it's\", () => {});\n"
               "it.each`a`(\"it's not\", () => {});\n")
    asked = repo.cli('shape', '--since', base, '--only', 'tests', '--json')  # as a landing asks: these keys
    counts = [(flag['tests'], flag['modules'], flag['limit']) for flag in json.loads(asked.out)['flags']]
    assert asked.code == 0 and counts == [(8, 1, 5)], asked.out
    result = repo.cli('shape', '--since', base)
    assert result.code == 0 and 'WARN shape tests: 8 new tests for 1 new code files (limit 5)' in result.out, result.out


def test_shape_job_blames_only_its_own_lines_across_consecutive_commits(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/m.py', text(code(40) + [f'# old: {HISTORY}'] + comments(30)))
    repo.commit()
    repo.write('a/other.py', text(code(5)))
    repo.commit(message=f'{JOB}: other file first')   # the parent of the next job commit is a job commit
    repo.write('a/m.py', text(code(40) + [f'# old: {HISTORY}'] + comments(30) + code(5, 'w')))
    repo.commit(message=f'{JOB}: code only')
    result = repo.cli('shape', '--job', JOB, '--json')
    assert result.code == 0, result.out + result.err
    assert [flag for flag in json.loads(result.out)['flags'] if flag['status'] != 'STANDING'] == []


def test_one_non_python_file_keeps_the_job_wide_fail(repo):
    base = repo.commit()
    for name, prefix in (('b/one.py', 'y'), ('b/two.py', 'z')):
        repo.write(name, text(comments(15, prefix) + code(4, prefix)))
    repo.write('b/tiny.ts', 'const a = 1;\n')
    assert ('*', 'added', 'FAIL') in {(f['path'], f['measure'], f['status']) for f in shape_flags(repo, base)}


def test_a_name_with_a_space_is_measured(repo):
    repo.write('a/my file.py', text(code(40)))
    base = repo.commit()
    repo.write('a/my file.py', text(code(40) + [f'# {HISTORY}']))
    assert [(f['path'], f['measure']) for f in shape_flags(repo, base)] == [('a/my file.py', 'history')]


def test_shape_job_reads_the_committed_map(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/m.py', text(code(40)))
    repo.commit()
    repo.write('a/m.py', text(code(40) + [f'# {HISTORY}']))
    repo.commit(message=f'{JOB}: note')
    repo.write_map(simple_map(codeShape={'exempt': [{'glob': 'a/**', 'measure': 'all', 'reason': 'dirty, uncommitted'}]}))
    assert repo.cli('shape', '--job', JOB).code == 1   # the uncommitted exemption does not loosen the close


def test_function_warn_counts_only_the_jobs_own_lines(repo, simple_map):
    repo.write_map(simple_map())
    body = code(51, 'g', '    ')
    repo.write('a/f.py', text(['def grown():', *body]))
    repo.commit()
    repo.write('a/f.py', text(['def grown():', *body[:-1], "    g999 = 'one line'"]))
    repo.commit(message=f'{JOB}: one line')
    repo.write('a/f.py', text(['def grown():', *body[:-1], "    g999 = 'one line'", *code(30, 'o', '    ')]))
    repo.commit(message=f'{OTHER_JOB}: grows it')
    result = repo.cli('shape', '--job', JOB)
    assert result.code == 0 and 'function' not in result.out, result.out + result.err


def test_shape_job_keeps_its_lines_through_its_own_rename(repo, simple_map):
    repo.write_map(simple_map())
    repo.write('a/old.py', text(code(40)))
    repo.commit()
    repo.write('a/old.py', text(code(40) + [f'# {HISTORY} {n}' for n in range(3)]))
    repo.commit(message=f'{JOB}: notes')
    repo.write('a/other.py', text(code(10, 'o')))
    repo.commit(message=f'{OTHER_JOB}: other')
    repo.git('mv', 'a/old.py', 'a/new.py')
    repo.commit(message=f'{JOB}: rename')
    result = repo.cli('shape', '--job', JOB)
    assert result.code == 1 and 'history' in result.out and 'a/new.py' in result.out, result.out + result.err


def test_blame_starts_no_program_the_config_names(repo, tmp_path):
    """Fault: judging a change runs the text conversion a file's attributes name."""
    mark = tmp_path / 'started'
    repo.write('a/m.py', 'one\n')
    repo.commit()
    subprocess.run(['git', 'config', 'diff.x.textconv', f"sh -c 'echo x >> {mark.as_posix()}; cat \"$0\"'"],
                   cwd=repo.path, check=True)
    (repo.path / '.git' / 'info').mkdir(exist_ok=True)
    (repo.path / '.git' / 'info' / 'attributes').write_text('* diff=x\n')
    blame = ('blame', '--porcelain', 'HEAD', '--', 'a/m.py')
    subprocess.run(['git', *blame], cwd=repo.path, capture_output=True, check=True)
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    assert testing._git(repo.path, *blame).endswith('\tone\n') and not mark.exists()
