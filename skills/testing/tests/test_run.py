"""run: selection, reuse, the record lines, timeouts, JUnit, exit codes, --plan, --no-record, --json (plan Task 3)."""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

import testing
import testing_records
import testing_argv
import testing_peak

WINDOWS = os.name == 'nt'
T0 = '2026-10-01T12:00:00Z'


def script(name: str, code: int = 0, body: str = '') -> str:
    """A target: writes its name to RAN_LOG (proof it ran), runs body, exits with code."""
    return ("import os, sys, time\n"
            "with open(os.environ['RAN_LOG'], 'a', encoding='utf-8') as ran:\n"
            f"    ran.write({name!r} + '\\n')\n"
            f"{body}\n"
            f"sys.exit({code})\n")


class Project:
    """Targets a (a/**) and b (b/**) run a/t.py and b/t.py; docs/** and .claude/** are no_tests."""

    def __init__(self, repo, data, tmp_path, monkeypatch):
        self.repo, self.data, self.tmp, self.mp = repo, data, tmp_path, monkeypatch

    def run(self, *args, cwd=None):
        return self.repo.cli('run', *args, cwd=cwd)

    def ran(self) -> list[str]:
        log = self.tmp / 'ran.txt'
        return log.read_text(encoding='utf-8').split() if log.exists() else []

    @property
    def folder(self):
        return testing.record_dir(self.repo.path, os.environ)

    def lines(self) -> list[dict]:
        return testing.read_records(self.folder)

    def set_map(self, data=None):
        self.data = data if data is not None else self.data
        self.repo.write_map(self.data)

    def at(self, hours: float):
        """SINTER_TESTS_NOW = T0 + hours."""
        moment = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc) + timedelta(hours=hours)
        self.mp.setenv('SINTER_TESTS_NOW', moment.strftime('%Y-%m-%dT%H:%M:%SZ'))

    def use_record(self, name: str):
        """A new, empty record folder."""
        self.mp.setenv('SINTER_TESTS_DIR', str(self.tmp / name))


@pytest.fixture
def project(repo, simple_map, tmp_path, monkeypatch):
    monkeypatch.setenv('RAN_LOG', str(tmp_path / 'ran.txt'))
    monkeypatch.setenv('SINTER_TESTS_NOW', T0)
    data = simple_map()
    for target in data['targets']:
        target['command'] = ['{python}', f'{target["name"]}/t.py']

    def build() -> None:
        repo.write_map(data)
        repo.write('a/t.py', script('a'))
        repo.write('b/t.py', script('b'))
        repo.write('a/x.py')
        repo.write('b/y.py')
        repo.write('docs/x.md')
        repo.commit()
    repo.start_from('project', build)
    return Project(repo, data, tmp_path, monkeypatch)


def line_of(word: str, name: str, out: str) -> str | None:
    found = re.search(rf'^{word}\s+{re.escape(name)}(\s.*)?$', out, re.M)
    return found.group(0) if found else None


def with_full_command(project, covers, body=''):
    data = copy.deepcopy(project.data)
    data['full'] = {'command': ['{python}', 'ci/full.py'], 'covers': covers, 'budget_minutes': 5}
    data['full_on'] = ['ci/**']
    project.set_map(data)
    project.repo.write('ci/full.py', script('full', body=body))
    project.repo.commit()


def test_targeted_run_records_and_reuses(project, monkeypatch):
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'sess4242-abcd')
    project.repo.write('a/x.py', 'changed\n')
    first = project.run('--since', 'HEAD')
    assert first.code == 0, first.out + first.err
    assert line_of('RUN', 'a', first.out) and line_of('PASS', 'a', first.out)
    assert line_of('RUN', 'b', first.out) is None
    assert re.search(r'^\s+b\s', first.out.split('NOT RUNNING')[1], re.M)
    assert project.ran() == ['a']
    lines = project.lines()
    assert [line['target'] for line in lines] == ['a'] and lines[0]['passed'] is True
    head = project.repo.git('rev-parse', 'HEAD')
    assert lines[0]['head'] == head and lines[0]['who']['session'] == 'sess4242-abcd'

    second = project.run('--since', 'HEAD')
    assert second.code == 0, second.out
    reused = line_of('REUSED', 'a', second.out)
    assert reused and 'ago' in reused and 'sess4242' in reused and head[:12] in reused
    assert line_of('RUN', 'a', second.out) is None
    assert project.ran() == ['a'] and len(project.lines()) == 1


def test_a_run_with_a_shared_record_folder_reuses_its_passes_and_writes_none_there(project, tmp_path):
    """behind records in a folder of its own and reuses what the main folder passed (same id, command, config)."""
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    main_folder, main_lines = project.folder, project.lines()
    project.use_record('behind-records')
    project.mp.setenv('SINTER_TESTS_REUSE_FROM', str(main_folder))
    again = project.run('--since', 'HEAD')
    assert again.code == 0 and line_of('REUSED', 'a', again.out), again.out
    assert project.ran() == ['a'] and project.lines() == []  # nothing reran, nothing written to the shared folder
    assert testing.read_records(main_folder) == main_lines


def test_only_runs_one_of_the_selected_targets_and_needs_since_or_files(project):
    project.repo.write('a/x.py', 'changed\n')
    project.repo.write('b/y.py', 'changed\n')
    one = project.run('--since', 'HEAD', '--only', 'b')
    assert one.code == 0 and project.ran() == ['b'], one.out
    bare = project.run('--target', 'a', '--only', 'a')
    assert bare.code == 2 and '--only narrows a --since or --files run' in bare.err


def test_reuse_survives_commit_and_worktree(project, tmp_path):
    repo = project.repo
    base = repo.git('rev-parse', 'HEAD')
    repo.write('a/x.py', 'changed\n')
    assert project.run('--since', base).code == 0
    repo.commit()
    worktree = tmp_path / 'wt'
    repo.git('worktree', 'add', '-q', '--detach', str(worktree), 'HEAD')
    result = project.run('--since', base, cwd=worktree)
    assert result.code == 0, result.out + result.err
    assert line_of('REUSED', 'a', result.out), result.out
    assert project.ran() == ['a']


def test_no_changed_path_is_a_wrong_base_not_a_green_run(project):
    first = project.run('--since', 'HEAD')
    assert first.code == 2 and 'nothing changed' in first.err and 'base is wrong' in first.err, first.err
    assert project.ran() == [] and project.lines() == []
    project.use_record('failing')
    project.repo.write('b/t.py', script('b', code=1))
    project.repo.commit()
    failed = project.run('--since', 'HEAD~1')
    assert failed.code == 1 and line_of('FAIL', 'b', failed.out)


def test_nothing_selected_runs_nothing_and_exits_0(project):
    project.repo.write('docs/x.md', 'edited by another session\n')  # dirty, no_tests
    for args in (('--since', 'HEAD'), ('--files', 'docs/x.md')):
        result = project.run(*args)
        assert result.code == 0 and 'NOTHING TO TEST' in result.out, result.out
        assert 'REUSED' not in result.out and 'RUN ' not in result.out
    assert project.ran() == [] and project.lines() == []
    as_json = project.run('--since', 'HEAD', '--json')
    assert json.loads(as_json.out).get('nothing_to_test') is True
    plan = project.run('--plan', '--since', 'HEAD')
    assert plan.code == 0 and 'NOTHING TO TEST' in plan.out


def test_reused_writes_no_line(project):
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--full').code == 0
    assert len(project.lines()) == 3 and len(project.ran()) == 2
    project.at(hours=23)
    full = project.run('--full')
    assert full.code == 0 and line_of('REUSED', 'full', full.out), full.out
    targeted = project.run('--since', 'HEAD')
    assert targeted.code == 0 and line_of('REUSED', 'a', targeted.out)
    assert len(project.lines()) == 3 and len(project.ran()) == 2  # the age cap counts from the run that executed
    project.at(hours=25)
    targeted = project.run('--since', 'HEAD')
    assert line_of('RUN', 'a', targeted.out) and len(project.ran()) == 3
    full = project.run('--full')  # a's fresh pass is reused one by one; b's is past the age cap
    assert full.code == 0 and line_of('REUSED', 'a', full.out) and line_of('RUN', 'b', full.out), full.out
    assert len(project.ran()) == 4 and len(project.lines()) == 6


def test_a_whole_tier_reuse_on_a_new_head_records_a_full_line_for_it(project):
    """push-main needs a passed full line on the exact sha it pushes: after a docs-only commit the whole tier is
    reused and a full line for the new head records it (marked reused, nothing rerun). Its covers keep the executed
    pass's time, so the age cap still counts from that run; the same head again writes nothing."""
    first = project.run('--full')
    assert first.code == 0 and project.ran() == ['a', 'b'], first.out
    executed = project.lines()[-1]
    project.repo.write('docs/x.md', 'edited\n')
    two = project.repo.commit()
    project.at(hours=23)
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out) and project.ran() == ['a', 'b'], again.out
    line = project.lines()[-1]
    assert line['target'] == 'full' and line['head'] == two and line['passed'] is True and line['exit'] == 0, line
    assert line['reused'] == ['a', 'b'] and line['whole_reuse'] is True, line
    assert line['full_id'] == executed['full_id'] is not None, line
    assert {name: entry['time'] for name, entry in line['covers_ids'].items()} == {'a': executed['time'],
                                                                                   'b': executed['time']}, line
    entry = json.loads(project.repo.cli('status', '--json').out)['full_by_head'][two]
    assert entry['passed'] is True and entry['exit'] == 0 and entry['full_id'] and entry['covered'] == 2, entry
    count = len(project.lines())
    assert project.run('--full').code == 0 and len(project.lines()) == count  # same head: no second line
    project.at(hours=25)
    late = project.run('--full')  # past the age cap of the run that executed: runs again
    assert late.code == 0 and project.ran() == ['a', 'b', 'a', 'b'], late.out


@pytest.mark.parametrize('dirt, committed', [(None, True), ('tracked', False), ('untracked', False),
                                             ('ignored', True), ('no_tests doc', True)])
def test_a_full_line_says_whether_it_tested_heads_committed_tree(project, dirt, committed):
    """committed_tree: true only when no counted path differs from HEAD's tree (the content id's own rule)."""
    project.repo.write('.gitignore', 'out/\n')
    project.repo.commit()
    write = {'tracked': ('a/x.py', 'edited\n'), 'untracked': ('b/new.py', 'new\n'), 'ignored': ('out/x.py', 'x\n'),
             'no_tests doc': ('docs/x.md', 'edited\n')}.get(dirt)
    if write is not None:
        project.repo.write(*write)
    assert project.run('--full').code == 0
    line = project.lines()[-1]
    assert line['target'] == 'full' and line['committed_tree'] is committed, line
    head = json.loads(project.repo.cli('status', '--json').out)['full_by_head'][line['head']]
    assert head['committed_tree'] is committed, head


@pytest.mark.parametrize('clean', [True, False])
def test_a_whole_tier_reuse_line_says_whether_heads_tree_was_tested(project, clean):
    """The reuse line proves the new head only when the working tree is that head's committed tree: code committed
    then reverted in the working tree alone matches the old pass but proves nothing for the new head."""
    assert project.run('--full').code == 0
    project.repo.write('docs/x.md' if clean else 'a/x.py', 'changed\n')
    project.repo.commit()
    if not clean:
        project.repo.write('a/x.py')  # back to the content the first pass proved, uncommitted
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out), again.out
    line = project.lines()[-1]
    assert line['whole_reuse'] is True and line['committed_tree'] is clean, line


def test_a_head_moved_mid_run_with_the_same_tree_still_proves_the_new_head(project):
    mid_run_commit = ("import subprocess\n"
                      "subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'mid'], check=True)")
    project.repo.write('a/t.py', script('a', body=mid_run_commit))
    project.repo.commit()
    assert project.run('--full').code == 0
    line = project.lines()[-1]
    assert line['head'] == project.repo.git('rev-parse', 'HEAD') and line['committed_tree'] is True, line


def test_a_heads_clean_pass_after_an_unknown_failure_is_proven_again_by_a_whole_reuse(project):
    """A failed full line of unknown content (full_id None) on the head replaces its clean pass; a clean --full then
    reuses that pass whole on the same head and must write the line that proves it again."""
    assert project.run('--full').code == 0
    head = project.lines()[-1]['head']
    testing._append_lines(project.folder, [dict(project.lines()[-1], passed=False, exit=1, full_id=None,
                                                committed_tree=False, time='2026-10-01T12:30:00Z')])
    project.at(hours=1)
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out), again.out
    entry = json.loads(project.repo.cli('status', '--json').out)['full_by_head'][head]
    assert entry['passed'] is True and entry['committed_tree'] is True, entry


def test_an_absent_skip_worktree_file_is_not_heads_committed_tree(project):
    project.repo.git('update-index', '--skip-worktree', 'b/y.py')
    (project.repo.path / 'b' / 'y.py').unlink()
    assert project.run('--full').code == 0
    assert project.lines()[-1]['committed_tree'] is False, project.lines()[-1]


def test_an_uninitialised_submodule_is_not_heads_committed_tree(project):
    head = project.repo.git('rev-parse', 'HEAD')
    project.repo.git('update-index', '--add', '--cacheinfo', f'160000,{head},sub')
    project.repo.git('commit', '-q', '-m', 'submodule')
    (project.repo.path / 'sub').mkdir()  # as `git clone` leaves it: an empty folder, no checkout
    assert project.run('--full').code == 0
    assert project.lines()[-1]['committed_tree'] is False, project.lines()[-1]


def test_a_targeted_run_reads_no_committed_tree(project, monkeypatch):
    """committed_tree is for full lines only: a targeted run lists no tree for it."""
    calls = []
    real = testing._git

    def spy(cwd, *args, **kwargs):
        calls.append(args)
        return real(cwd, *args, **kwargs)
    monkeypatch.setattr(testing, '_git', spy)
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    assert not [args for args in calls if args[0] == 'ls-tree' and args[-1] != 'HEAD'], calls


def test_a_full_pass_failed_since_on_the_same_content_is_never_reused_whole(project):
    """A --fresh full run that fails on the content an earlier full pass proved (a flaky test) outranks that pass: after
    a docs-only commit, --full reruns the failing target and records no passed full line for the new head."""
    project.repo.write('a/t.py', script('a', body="if os.environ.get('FLAKY_FAIL'):\n    sys.exit(1)"))
    project.repo.commit()
    assert project.run('--full').code == 0
    project.mp.setenv('FLAKY_FAIL', '1')
    project.at(hours=1)  # the failure comes after the pass, as on a real clock
    assert project.run('--full', '--fresh').code == 1
    project.repo.write('docs/x.md', 'edited\n')
    two = project.repo.commit()
    again = project.run('--full')
    assert again.code == 1 and not line_of('REUSED', 'full', again.out) and line_of('RUN', 'a', again.out), again.out
    last = project.lines()[-1]
    assert last['target'] == 'full' and last['head'] == two and last['passed'] is False, last
    assert json.loads(project.repo.cli('status', '--json').out)['full_by_head'][two]['passed'] is False


def test_reuse_refused_on_changed_command(project):
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    project.data['targets'][0]['command'] = ['{python}', 'a/t.py', '--edited']
    project.set_map()
    result = project.run('--since', 'HEAD')
    assert result.code == 0 and line_of('RUN', 'a', result.out), result.out
    assert project.ran() == ['a', 'a']
    assert project.lines()[-1]['command'] == ['{python}', 'a/t.py', '--edited']


def test_covers_reuse_needs_the_targets_config(project):
    with_full_command(project, 'all')
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--full').code == 0
    assert project.ran() == ['full']
    assert [line['target'] for line in project.lines()] == ['full']
    reused = project.run('--since', 'HEAD')
    assert reused.code == 0 and line_of('REUSED', 'a', reused.out), reused.out
    assert project.ran() == ['full']
    project.data['targets'][0]['command'] = ['{python}', 'a/t.py', '--edited']
    project.set_map()
    rerun = project.run('--since', 'HEAD')
    assert rerun.code == 0 and line_of('RUN', 'a', rerun.out), rerun.out
    assert project.ran() == ['full', 'a']


def test_full_without_command_runs_every_target_and_writes_a_full_line(project):
    result = project.run('--full')
    assert result.code == 0, result.out
    assert project.ran() == ['a', 'b']
    lines = project.lines()
    assert [line['target'] for line in lines] == ['a', 'b', 'full']
    full = lines[-1]
    assert full['passed'] is True and full['command'] == [] and full['full_id']
    assert full['covers_ids'] == {line['target']: {'id': line['target_id'], 'config': line['config']}
                                  for line in lines[:2]}
    assert all(line['target_id'] for line in lines[:2])
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out), again.out
    assert project.ran() == ['a', 'b'] and len(project.lines()) == 3


def test_full_command_and_covers(project):
    with_full_command(project, ['a'])
    result = project.run('--full')
    assert result.code == 0, result.out
    assert project.ran() == ['full', 'b']  # b is outside covers: it runs beside the full command
    lines = project.lines()
    assert [line['target'] for line in lines] == ['b', 'full']
    assert set(lines[-1]['covers_ids']) == {'a', 'b'}
    assert lines[-1]['command'] == ['{python}', 'ci/full.py']
    assert line_of('REUSED', 'full', project.run('--full').out)
    # A covered target's own command is not run by the tier: editing it keeps the tier reusable.
    project.data['targets'][0]['command'] = ['{python}', 'a/t.py', '--edited']
    project.set_map()
    assert line_of('REUSED', 'full', project.run('--full').out)
    # A beside target's command is: editing it re-runs the tier at the next key gate.
    project.data['targets'][1]['command'] = ['{python}', 'b/t.py', '--edited']
    project.set_map()
    again = project.run('--full')
    assert again.code == 0 and line_of('RUN', 'full', again.out), again.out
    assert project.ran() == ['full', 'b', 'full', 'b']


def test_full_reuse_keys_on_the_whole_tree(project):
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--full').code == 0
    project.repo.write('other/z.txt', 'new\n')  # in the full id, in no target's inputs
    targeted = project.run('--files', 'a/x.py')
    assert targeted.code == 0 and line_of('REUSED', 'a', targeted.out), targeted.out
    full = project.run('--full')  # the whole tree changed (no whole-tier reuse), but each target's id did not
    assert full.code == 0 and line_of('REUSED', 'a', full.out) and line_of('REUSED', 'b', full.out), full.out
    assert project.ran() == ['a', 'b'] and project.lines()[-1]['target'] == 'full'


def test_fresh_reuses_nothing(project):
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    fresh = project.run('--since', 'HEAD', '--fresh')
    assert fresh.code == 0 and line_of('RUN', 'a', fresh.out)
    assert project.ran() == ['a', 'a'] and len(project.lines()) == 2


def test_age_cap(project):
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    project.at(hours=25)
    assert line_of('RUN', 'a', project.run('--since', 'HEAD').out)
    project.at(hours=-2)  # the clock went back: a record from the future is not reused
    assert line_of('RUN', 'a', project.run('--since', 'HEAD').out)
    assert project.ran() == ['a', 'a', 'a']


def test_failure_exit_1_with_log_tail(project):
    body = "for i in range(30):\n    print(f'line {i:02d}')"
    project.repo.write('a/t.py', script('a', code=1, body=body))
    result = project.run('--since', 'HEAD')
    assert result.code == 1 and line_of('FAIL', 'a', result.out), result.out
    assert 'line 29' in result.out and 'line 10' in result.out and 'line 09' not in result.out
    line = project.lines()[-1]
    assert line['passed'] is False and line['exit'] == 1 and line['reason'] is None
    again = project.run('--since', 'HEAD')  # a failed run is never reused
    assert again.code == 1 and project.ran() == ['a', 'a']


def test_a_failure_prints_the_failing_tests_names_before_the_tail(project):
    # j153: a CI log showed only the last 20 lines: the "(fail) <name>" line, long scrolled up, never reached it.
    body = ("print('error: expected 1 got 2')\n"
            "print('(fail) guard > the flaky one [5.00ms]')\n"
            "print('FAILED tests/test_x.py::test_other - assert False')\n"
            "for i in range(40):\n"
            "    print(f'pass line {i:02d}')")
    project.repo.write('a/t.py', script('a', code=1, body=body))
    result = project.run('--since', 'HEAD')
    assert result.code == 1, result.out
    assert '(fail) guard > the flaky one' in result.out and 'error: expected 1 got 2' in result.out
    assert 'FAILED tests/test_x.py::test_other' in result.out
    assert 'pass line 39' in result.out and 'pass line 05' not in result.out  # the tail stays 20 lines


def test_one_timeout_leaves_the_other_targets_to_run_and_a_second_stops_the_rest(project, tmp_path):
    """Faults: one tight limit throws away what every later target would have said; on a starved machine every target
    runs into its limit, one after the other; a timed out target's own children live on, or the run waits for them."""
    child = tmp_path / 'child.txt'
    sleeper = ("import subprocess\n"
               "child = subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(60)'],"
               " creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n"
               f"open({str(child)!r}, 'w').write(str(child.pid))\n"
               "time.sleep(60)")
    for name in 'cd':
        project.data['targets'].append({'name': name, 'paths': [f'{name}/**'], 'command': ['{python}', f'{name}/t.py']})
    for index, seconds in ((0, 4), (2, 1)):  # a: Python and its child both start in it, c
        project.data['targets'][index]['timeout_seconds'] = seconds
    project.repo.write('a/t.py', script('a', body=sleeper))
    project.repo.write('c/t.py', script('c', body='time.sleep(60)'))
    project.repo.write('d/t.py', script('d'))
    project.set_map()
    began = time.monotonic()
    result = project.run('--files', 'a/x.py', 'b/y.py', 'c/z.py', 'd/z.py')
    assert time.monotonic() - began < 35  # both sleep 60
    assert result.code == 1 and 'STOPPED: a, c timed out; not run: d' in result.out, result.out
    # The cause is named: a timeout on a loaded machine must not read as a test failure (final review I2).
    assert 'timed out after 4 s: raise timeout_seconds if the machine was busy' in line_of('FAIL', 'a', result.out)
    assert line_of('PASS', 'b', result.out) and 'd' not in project.ran(), result.out
    line = next(line for line in project.lines() if line.get('target') == 'a')
    assert line['reason'] == 'timeout' and line['passed'] is False and line['exit'] is None
    pid = int(child.read_text())  # missing: the child never started, this run proves nothing
    deadline = time.monotonic() + 10
    while testing._pid_running(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not testing._pid_running(pid)



def run_lines(project) -> list[dict]:
    return [line for line in project.lines() if line['kind'] == 'run']


def test_paused_exit_75_records_no_run(project):
    project.repo.write('a/t.py', script('a', code=75))
    project.repo.write('b/y.py', 'changed\n')
    result = project.run('--since', 'HEAD')
    assert result.code == 75 and 'PAUSED' in result.out, result.out
    assert project.ran() == ['a']  # b, after a in map order, never started
    assert run_lines(project) == []  # a pause is no run: only its own line
    [paused] = project.lines()
    assert paused['kind'] == 'paused' and paused['unit'] == 'a' and paused['reason'] == 'exited 75'
    assert isinstance(paused['load'], dict)


def test_cannot_run_exit_3(project, monkeypatch):
    project.repo.write('a/x.py', 'changed\n')
    project.data['targets'][0]['command'] = ['no-such-program-xyz']
    project.set_map()
    missing = project.run('--since', 'HEAD')
    assert missing.code == 3 and line_of('CANNOT RUN', 'a', missing.out), missing.out
    assert line_of('PASS', 'a', missing.out) is None
    assert project.lines() == []

    real_which = shutil.which
    monkeypatch.setattr(testing.shutil, 'which', lambda cmd, mode=os.F_OK | os.X_OK, path=None:
                        None if cmd in ('node', 'code') else real_which(cmd, mode, path))
    monkeypatch.setattr(testing_argv, 'NODE_FALLBACKS', ())
    project.data['targets'][0]['command'] = ['{node}', 'a/t.js']
    project.set_map()
    node = project.run('--since', 'HEAD')
    assert node.code == 3 and line_of('CANNOT RUN', 'a', node.out), node.out
    assert project.lines() == []

    project.repo.write('b/t.py', script('b', code=1))  # a failure beside a CANNOT RUN: exit 1
    both = project.run('--since', 'HEAD')
    assert both.code == 1 and line_of('CANNOT RUN', 'a', both.out) and line_of('FAIL', 'b', both.out)
    assert [line['target'] for line in project.lines()] == ['b']


JUNIT_BODY = (
    "cases = [('t1', 0.5), ('t2', 2.0), ('t3', 1.0)]\n"
    "xml = '<testsuites><testsuite name=\"s\">' + ''.join("
    "'<testcase classname=\"m\" name=\"%s\" time=\"%s\"/>' % case for case in cases) + '</testsuite></testsuites>'\n"
    "with open(sys.argv[1], 'w', encoding='utf-8') as out:\n"
    "    out.write(xml)")


def test_a_junit_report_with_no_test_cases_is_a_failure_never_reused(project):
    # j158: a runner that collected nothing (a test file not committed yet) wrote tests="0", exit 0: recorded PASS,
    # then REUSED once the tests existed. Nothing ran: not a pass.
    empty = "import sys\nopen(sys.argv[1], 'w').write('<testsuites tests=\"0\"/>')\n"
    project.repo.write('a/t.py', script('a', body=empty))
    project.data['targets'][0].update(command=['{python}', 'a/t.py', '{junit}'], junit=True)
    project.set_map()
    first = project.run('--since', 'HEAD')
    assert first.code == 1 and line_of('FAIL', 'a', first.out) and 'ran no tests' in first.out, first.out
    assert project.lines()[-1]['passed'] is False and project.lines()[-1]['reason'] == 'no tests'
    again = project.run('--since', 'HEAD')
    assert again.code == 1 and line_of('REUSED', 'a', again.out) is None and project.ran() == ['a', 'a']
    project.repo.write('a/t.py', script('a', body=JUNIT_BODY))  # tests exist now: it runs and passes
    ok = project.run('--since', 'HEAD')
    assert ok.code == 0 and line_of('PASS', 'a', ok.out), ok.out


def test_each_target_gets_its_own_basetemp_in_the_temp_folder(project, own_temp):
    # j304: pytest's shared temp cleanup was billed to whichever target ran next; each target now owns one folder.
    # pytest makes --basetemp without parents: the runner must have made <folder>/tmp before the command starts.
    body = ("open(os.environ['RAN_LOG'] + '.' + sys.argv[1], 'w', encoding='utf-8')"
            ".write(sys.argv[2] + ' ' + str(os.path.isdir(os.path.dirname(sys.argv[2]))))")
    for name in ('a', 'b'):
        project.repo.write(f'{name}/t.py', script(name, body=body))
    for target in project.data['targets']:
        target['command'] = ['{python}', f'{target["name"]}/t.py', target['name'], '{basetemp}']
    project.set_map()
    result = project.run('--full')
    assert result.code == 0, result.out + result.err
    seen = {name: (project.tmp / f'ran.txt.{name}').read_text(encoding='utf-8') for name in ('a', 'b')}
    # Under the system temp folder: tests that guard real data (sessions_files) accept only temp paths.
    base = own_temp / 'sinter-tests' / project.folder.name
    assert seen == {name: f'{base / name} True' for name in ('a', 'b')}


@pytest.mark.skipif(not testing.WINDOWS, reason='a .sh script runs directly elsewhere')
def test_a_sh_command_runs_through_git_bash_on_windows(project, monkeypatch):
    # j158: Windows cannot exec a shebang script: CANNOT RUN "program not found". Run it through Git's bash, never the
    # WSL launcher in System32.
    project.repo.write('scripts/gate.sh', '#!/usr/bin/env bash\necho a >> "$RAN_LOG"\nexit 0\n')
    project.data['targets'][0]['command'] = ['./scripts/gate.sh']
    project.set_map()
    project.repo.commit()
    project.repo.write('a/x.py', 'changed\n')
    result = project.run('--since', 'HEAD')
    assert result.code == 0 and line_of('PASS', 'a', result.out), result.out
    assert project.ran() == ['a']
    monkeypatch.setenv('SINTER_BASH', str(project.tmp / 'no-such-bash.exe'))
    project.repo.write('a/x.py', 'changed again\n')
    missing = project.run('--since', 'HEAD')
    assert missing.code == 3 and 'bash not found' in missing.out, missing.out


def test_a_fallback_target_is_selected_only_by_paths_no_other_target_claims(project):
    # j158: a catch-all target (tests no named target claims) ran on every test-file change, claimed or not.
    project.repo.write('a/test_claimed.py', 'x = 1\n')
    project.repo.write('c/t.py', script('c'))
    project.data['targets'].append({'name': 'other', 'paths': ['a/test_*.py', 'c/**'], 'command': ['{python}', 'c/t.py'],
                                    'fallback': True})
    project.set_map()
    project.repo.commit()
    plan = project.run('--files', 'a/test_claimed.py', '--plan')  # named target a claims it: other stays out
    assert line_of('RUN', 'a', plan.out) and line_of('RUN', 'other', plan.out) is None, plan.out
    project.repo.write('c/test_brand_new.py', 'x = 1\n')  # no named target: the fallback runs, never a full tier
    fresh = project.run('--files', 'c/test_brand_new.py', '--plan')
    assert line_of('RUN', 'other', fresh.out) and 'NOT COVERED' not in fresh.out, fresh.out
    assert line_of('RUN', 'a', fresh.out) is None
    both = project.run('--files', 'a/test_claimed.py', 'c/test_brand_new.py', '--plan')
    assert line_of('RUN', 'a', both.out) and line_of('RUN', 'other', both.out), both.out
    assert testing.load_config(project.repo.path).target('other').fallback is True


def _with_always_scan(project):
    """j294: target scan, `always: true`, no paths (default `**`): a secret scan every change needs."""
    project.repo.write('tools/scan.py', script('scan'))
    project.data['targets'].append({'name': 'scan', 'command': ['{python}', 'tools/scan.py'], 'always': True})
    project.set_map()
    project.repo.commit()


def test_an_always_target_runs_alone_on_a_docs_only_change(project):
    _with_always_scan(project)
    project.repo.write('docs/x.md', 'a secret maybe\n')
    result = project.run('--since', 'HEAD')
    assert result.code == 0 and project.ran() == ['scan'], result.out
    assert line_of('PASS', 'scan', result.out) and 'NOT COVERED' not in result.out, result.out


def test_an_always_target_runs_beside_the_selected_targets(project):
    _with_always_scan(project)
    project.repo.write('a/x.py', 'changed\n')
    result = project.run('--since', 'HEAD')
    assert result.code == 0 and project.ran() == ['a', 'scan'], result.out


def test_an_always_target_never_covers_an_unmatched_path(project):
    _with_always_scan(project)
    project.repo.write('loose.txt', 'new\n')  # matched by scan's `**` only
    result = project.run('--since', 'HEAD')
    assert result.code == 2 and 'NOT COVERED' in result.out and 'loose.txt' in result.out, result.out
    assert project.ran() == ['scan']


def test_a_docs_commit_after_a_full_run_reruns_only_the_always_target(project):
    _with_always_scan(project)
    first = project.run('--full')
    assert first.code == 0 and project.ran() == ['a', 'b', 'scan'], first.out
    project.repo.write('docs/x.md', 'edited\n')
    project.repo.commit()
    again = project.run('--full')
    assert again.code == 0 and project.ran() == ['a', 'b', 'scan', 'scan'], again.out
    assert line_of('REUSED', 'a', again.out) and line_of('REUSED', 'b', again.out), again.out


def test_a_docs_commit_after_a_full_command_run_reruns_it_when_it_covers_an_always_target(project):
    # j301 review I1: docs leave the full id alone; the always target's own id must stop a whole reuse.
    project.repo.write('tools/scan.py', script('scan'))
    project.data['targets'].append({'name': 'scan', 'command': ['{python}', 'tools/scan.py'], 'always': True})
    with_full_command(project, 'all')
    first = project.run('--full')
    assert first.code == 0 and project.ran() == ['full'], first.out
    project.repo.write('docs/x.md', 'a secret maybe\n')
    project.repo.commit()
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out) is None, again.out
    assert project.ran() == ['full', 'full']


def test_an_always_target_with_its_own_paths_is_selected_by_what_it_reads(project):
    # j301 review M2: explicit paths plus inputs: a changed input selects it, a path outside both does not.
    project.repo.write('tools/scan.py', script('scan'))
    project.data['targets'].append({'name': 'scan', 'command': ['{python}', 'tools/scan.py'], 'always': True,
                                    'paths': ['src/**'], 'inputs': ['cfg/x']})
    project.set_map()
    project.repo.commit()
    for changed in ('src/m.py', 'cfg/x'):
        plan = project.run('--files', changed, '--plan')
        assert line_of('RUN', 'scan', plan.out), (changed, plan.out)
    docs = project.run('--files', 'docs/x.md', '--plan')
    assert line_of('RUN', 'scan', docs.out) is None, docs.out


def _junit_cases(cases: str) -> str:
    """A script body writing a JUnit report holding `cases` to argv[1]."""
    xml = '<testsuites><testsuite name="s">' + cases + '</testsuite></testsuites>'
    return f"with open(sys.argv[1], 'w', encoding='utf-8') as out:\n    out.write({xml!r})"


SKIPPED_CASE = '<testcase classname="m" name="t1" time="0.1"><skipped message="no tool"/></testcase>'
PASSED_CASE = '<testcase classname="m" name="t2" time="0.1"/>'


def _junit_target_a(project, cases: str):
    project.repo.write('a/t.py', script('a', body=_junit_cases(cases)))
    project.data['targets'][0].update(command=['{python}', 'a/t.py', '{junit}'], junit=True)
    project.set_map()


def test_an_all_skipped_junit_passes_but_says_nothing_proven_and_is_never_reused(project):
    # j295 B2: a test that SKIPs when its tool is missing exits 0: reused, it hid the lint after the tool came.
    _junit_target_a(project, SKIPPED_CASE)
    first = project.run('--since', 'HEAD')
    assert first.code == 0 and 'all skipped: nothing proven' in (line_of('PASS', 'a', first.out) or ''), first.out
    assert project.lines()[-1]['passed'] is True and project.lines()[-1]['reason'] == 'all skipped'
    status = json.loads(project.repo.cli('status', '--json').out)  # j301 review M3: a reviewer reads it here
    assert status['targets']['a']['last']['reason'] == 'all skipped', status['targets']['a']
    again = project.run('--since', 'HEAD')
    assert again.code == 0 and line_of('REUSED', 'a', again.out) is None and project.ran() == ['a', 'a'], again.out


def test_an_all_skipped_target_is_left_out_of_a_full_line_and_reruns(project):
    _junit_target_a(project, SKIPPED_CASE)
    project.repo.commit()
    first = project.run('--full')
    assert first.code == 0 and 'a' not in project.lines()[-1]['covers_ids'], first.out
    again = project.run('--full')
    assert again.code == 0 and project.ran() == ['a', 'b', 'a'] and line_of('REUSED', 'b', again.out), again.out


def test_an_all_skipped_full_command_is_never_reused_whole(project):
    # j301 review M2: the full line takes the full command's `all skipped` reason, so the next --full runs it again.
    data = copy.deepcopy(project.data)
    data['full'] = {'command': ['{python}', 'ci/full.py', '{junit}'], 'covers': 'all', 'budget_minutes': 5,
                    'junit': True}
    data['full_on'] = ['ci/**']
    project.set_map(data)
    project.repo.write('ci/full.py', script('full', body=_junit_cases(SKIPPED_CASE)))
    project.repo.commit()
    first = project.run('--full')
    assert first.code == 0 and project.lines()[-1]['reason'] == 'all skipped', first.out
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out) is None, again.out
    assert project.ran() == ['full', 'full']


def test_a_junit_with_one_skipped_and_one_passed_is_a_normal_pass(project):
    _junit_target_a(project, SKIPPED_CASE + PASSED_CASE)
    first = project.run('--since', 'HEAD')
    assert first.code == 0 and 'nothing proven' not in first.out and line_of('PASS', 'a', first.out), first.out
    again = project.run('--since', 'HEAD')
    assert again.code == 0 and line_of('REUSED', 'a', again.out), again.out


def test_junit_slowest(project):
    project.repo.write('a/t.py', script('a', body=JUNIT_BODY))
    project.data['targets'][0].update(command=['{python}', 'a/t.py', '{junit}'], junit=True)
    project.set_map()
    result = project.run('--since', 'HEAD')
    assert result.code == 0, result.out + result.err
    positions = [result.out.find(name) for name in ('m::t2', 'm::t3', 'm::t1')]
    assert -1 not in positions and positions == sorted(positions), result.out
    line = project.lines()[-1]
    assert line['test_seconds'] == 3.5
    assert line['slowest'] == [['m::t2', 2.0], ['m::t3', 1.0], ['m::t1', 0.5]]
    assert not list(project.repo.path.rglob('*.xml'))  # the JUnit file lives in the record folder


def test_plan_runs_nothing(project):
    project.repo.write('a/x.py', 'changed\n')
    plan = project.run('--plan', '--since', 'HEAD')
    assert plan.code == 0, plan.out
    assert line_of('RUN', 'a', plan.out) and 'expected unknown' in plan.out
    assert project.ran() == [] and not (project.folder / 'runs.jsonl').exists()
    assert project.run('--since', 'HEAD').code == 0
    assert line_of('REUSED', 'a', project.run('--plan', '--since', 'HEAD').out)
    fresh = project.run('--plan', '--fresh', '--since', 'HEAD')
    assert line_of('RUN', 'a', fresh.out) and re.search(r'expected \d', fresh.out), fresh.out
    assert project.ran() == ['a'] and len(project.lines()) == 1


def test_plan_runs_no_tool_versions_command(project, tmp_path):
    """Security scan F1: a dry run runs none of a project's commands, tests.json's id-joining ones included."""
    marker = tmp_path / 'tool-ran'
    project.data['tool_versions'] = [['{python}', '-c', f'open({str(marker)!r}, "w").close()']]
    project.repo.write_map(project.data)
    project.repo.write('a/x.py', 'changed\n')
    plan = project.run('--plan', '--since', 'HEAD')
    assert plan.code == 0, plan.out
    assert not marker.exists() and 'tool_versions' in plan.out and 'not checked' in plan.out
    assert line_of('RUN', 'a', plan.out)
    assert project.run('--since', 'HEAD').code == 0 and marker.exists()


def test_no_record(project):
    project.repo.write('a/x.py', 'changed\n')
    result = project.run('--no-record', '--since', 'HEAD')
    assert result.code == 0 and line_of('PASS', 'a', result.out), result.out
    assert project.ran() == ['a']
    assert not project.folder.exists()  # logs and JUnit went to a temporary folder


def test_a_run_records_machine_cpu_and_its_spike_names_it(project, tmp_path):
    stub = tmp_path / 'claude' / 'skills' / 'sessions' / 'sessions.py'
    stub.parent.mkdir(parents=True)
    stub.write_text("import json\nprint(json.dumps({'cpu': 92.4}))\n")
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    line = json.loads((project.folder / 'runs.jsonl').read_text().splitlines()[-1])
    assert line['cpu_percent'] == 92.4
    assert testing._spike_text({'target': 'a', 'flag': 'over budget', 'time': '2026-10-28', 'seconds': 40.5,
                                'limit_seconds': 10, 'cpu_percent': line['cpu_percent']}).endswith(
        '(40.5 s > 10 s, CPU 92%)')
    stub.write_text("print('not json')\n")  # a failed reading never fails the run
    project.repo.write('a/x.py', 'changed again\n')
    assert project.run('--since', 'HEAD').code == 0
    assert json.loads((project.folder / 'runs.jsonl').read_text().splitlines()[-1])['cpu_percent'] is None


BUSY_JSON_STUB = ("import sys\nprint('{\"busy\": true, \"running\": [\"blender\"], \"busy_at\": {}}')\n"
                  "sys.exit(75)\n")  # a heavy program runs: the one load a current sessions skill pauses for


def test_busy_pauses_full(project, tmp_path):
    stub = tmp_path / 'claude' / 'skills' / 'sessions' / 'sessions.py'
    stub.parent.mkdir(parents=True)
    stub.write_text(BUSY_JSON_STUB)
    full = project.run('--full')
    assert full.code == 75 and 'PAUSED' in full.out, full.out
    assert project.ran() == [] and run_lines(project) == []
    project.repo.write('a/x.py', 'changed\n')
    targeted = project.run('--since', 'HEAD')
    assert targeted.code == 0 and project.ran() == ['a']
    stub.write_text("import sys\nsys.exit(1)\n")  # any other answer: proceed
    assert project.run('--full').code == 0 and project.ran() == ['a', 'b']  # a rests on its pass above


def test_busy_pauses_a_fallback_full_tier(project, tmp_path):
    """Final review M2: a full_on path falls back to the full tier: the same heavy run as --full, so it waits for a
    free machine too. --plan never waits. No ref to compare with, or an unusable one, is an error."""
    stub = tmp_path / 'claude' / 'skills' / 'sessions' / 'sessions.py'
    stub.parent.mkdir(parents=True)
    stub.write_text(BUSY_JSON_STUB)
    project.repo.write('ci/f.txt', 'new\n')
    data = copy.deepcopy(project.data)
    data['full_on'] = ['ci/**']
    project.set_map(data)
    full_on = project.run('--since', 'HEAD')
    assert full_on.code == 75 and 'PAUSED' in full_on.out, full_on.out
    no_ref = project.run()  # no passed full run to compare with: an error, never a full run
    assert no_ref.code == 2 and 'pick --since' in no_ref.err and project.ran() == [], no_ref.err
    bad = project.run('--since', 'no-such-ref')
    assert bad.code == 2 and 'no-such-ref' in bad.err and project.ran() == [], bad.err
    assert project.run('--plan', '--since', 'HEAD').code == 0
    assert project.ran() == [] and run_lines(project) == []


def test_json_output(project):
    project.repo.write('a/x.py', 'changed\n')
    result = project.run('--json', '--since', 'HEAD')
    data = json.loads(result.out)
    assert {'selected', 'reused', 'not_running', 'results', 'flags', 'exit'} <= set(data)
    assert data['exit'] == result.code == 0
    assert data['selected'] == ['a'] and 'b' in data['not_running']
    assert [(r['name'], r['outcome']) for r in data['results']] == [('a', 'PASS')]
    again = json.loads(project.run('--json', '--since', 'HEAD').out)
    assert [r['name'] for r in again['reused']] == ['a'] and again['results'] == []


def test_relative_program_resolves_against_the_root(project, monkeypatch):
    """Controller ruling: an argv[0] naming a folder is the repo's own program, found from the root."""
    rel, text = ('scripts/ok.cmd', '@exit /b 0\r\n') if WINDOWS else ('scripts/ok.sh', '#!/bin/sh\nexit 0\n')
    path = project.repo.write(rel, text)
    if not WINDOWS:
        os.chmod(path, 0o755)
    project.data['targets'][0]['command'] = [rel]
    project.set_map()
    project.repo.commit()
    sub = project.repo.path / 'a'
    monkeypatch.chdir(sub)
    resolved = testing.resolve_argv([rel], dict(os.environ), None, project.repo.path)
    assert resolved is not None
    assert os.path.normcase(os.path.normpath(resolved[0][0])) == os.path.normcase(str(path))
    project.repo.write('a/x.py', 'changed\n')
    result = project.run('--since', 'HEAD', cwd=sub)
    assert result.code == 0 and line_of('PASS', 'a', result.out), result.out


def test_nothing_selected_with_no_targets_runs_nothing(project):
    """A map whose only coverage is the full command (`targets: []`): a docs-only change still runs nothing."""
    data = {'version': 1, 'targets': [], 'no_tests': ['docs/**', '.claude/**'], 'full_on': ['ci/**', 'a/**', 'b/**'],
            'full': {'command': ['{python}', 'ci/full.py'], 'covers': 'all', 'budget_minutes': 5}}
    project.set_map(data)
    project.repo.write('ci/full.py', script('full'))
    project.repo.commit()
    project.repo.write('docs/x.md', 'docs only\n')
    docs = project.run('--since', 'HEAD')
    assert docs.code == 0 and 'NOTHING TO TEST' in docs.out and project.ran() == [], docs.out
    project.repo.write('a/x.py', 'changed\n')  # a full_on path: the full command
    full = project.run('--since', 'HEAD')
    assert full.code == 0 and line_of('RUN', 'full', full.out) and project.ran() == ['full'], full.out


def test_each_run_keeps_its_own_log(project):
    """Review M1: logs (and JUnit files) are unique per run; old ones are removed at the status rebuild."""
    project.repo.write('a/x.py', 'changed\n')
    old = project.folder / 'logs' / 'a-1-1.log'
    old.parent.mkdir(parents=True)
    old.write_text('old')
    os.utime(old, (time.time() - 8 * 86400,) * 2)
    other = project.folder / 'logs' / 'notes.txt'  # not the runner's: kept
    other.write_text('x')
    os.utime(other, (time.time() - 8 * 86400,) * 2)
    assert project.run('--since', 'HEAD').code == 0
    assert project.run('--since', 'HEAD', '--fresh').code == 0
    logs = sorted(p.name for p in (project.folder / 'logs').glob('a-*.log'))
    assert len(logs) == 2 and not old.exists() and other.exists(), logs


def test_json_on_config_error(project):
    """Review M2: --json callers get one JSON object on a config error."""
    project.repo.write('.claude/tests.json', '{not json')
    result = project.run('--json', '--since', 'HEAD')
    assert result.code == 2 and 'not JSON' in result.err
    data = json.loads(result.out)
    assert data['exit'] == 2 and 'not JSON' in data['error']
    status = project.repo.cli('status', '--json')  # status still answers: budgets unknown
    assert json.loads(status.out)['budget_minutes'] is None


def test_nothing_selected_under_a_full_command_runs_nothing(project):
    with_full_command(project, 'all')
    project.repo.write('docs/x.md', 'docs only\n')
    result = project.run('--since', 'HEAD')
    assert result.code == 0 and 'NOTHING TO TEST' in result.out, result.out
    assert project.ran() == [] and project.lines() == []


def test_prune_goes_on_past_a_locked_file(tmp_path, monkeypatch):
    """Re-review N2: one file that cannot be removed never stops the others."""
    folder = tmp_path / 'prune'
    old = time.time() - 8 * 86400
    names = ['a-1-1.log', 'b-1-2.log', 'c-1-3.log']
    for name in names:
        path = folder / 'logs' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('x')
        os.utime(path, (old, old))
    real_unlink = testing.Path.unlink

    def locked(self, *args, **kwargs):
        if self.name == 'a-1-1.log':
            raise PermissionError('held by a reader')
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(testing.Path, 'unlink', locked)
    testing._remove_old_files(folder)
    assert sorted(p.name for p in (folder / 'logs').iterdir()) == ['a-1-1.log']


def test_full_on_bump_outside_the_range_is_not_reused(project):
    """Final review C1: a full_on file (a lockfile) changed and committed with no run, then a docs-only --since the
    new head: nothing runs, and a later --target a runs: never REUSED from its pass before the bump."""
    project.data['full_on'] = ['lock.txt']
    project.set_map()
    project.repo.write('lock.txt', 'v1\n')
    project.repo.commit()
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0 and project.ran() == ['a']
    project.repo.commit()
    project.repo.write('lock.txt', 'v2\n')
    head = project.repo.commit()  # another session's commit, a pull: no run here
    project.repo.write('docs/x.md', 'docs only\n')
    docs = project.run('--since', head)
    assert docs.code == 0 and 'NOTHING TO TEST' in docs.out and project.ran() == ['a'], docs.out
    result = project.run('--target', 'a')
    assert line_of('REUSED', 'a', result.out) is None and line_of('RUN', 'a', result.out), result.out


def test_timeout_default_has_a_floor(repo, simple_map):
    """Final review I2: the default timeout catches a hang, never load noise: a target max(5 x budget, 300 s), the
    full tier max(2 x budget, 600 s), a target without a budget the full tier's; timeout_seconds wins."""
    data = simple_map()
    data['targets'][0]['budget_seconds'] = 10
    data['targets'][1]['budget_seconds'] = 100
    repo.write_map(data)
    config = testing.load_config(repo.path)
    assert testing._timeout(config, 'a') == 300 and testing._timeout(config, 'b') == 500
    assert testing._timeout(config, 'full') == 600  # budget 5 min
    data['full']['budget_minutes'] = 10
    del data['targets'][1]['budget_seconds']
    repo.write_map(data)
    config = testing.load_config(repo.path)
    assert testing._timeout(config, 'full') == 1200 and testing._timeout(config, 'b') == 1200
    data['targets'][0]['timeout_seconds'] = 7
    data['full']['timeout_seconds'] = 9
    repo.write_map(data)
    config = testing.load_config(repo.path)
    assert testing._timeout(config, 'a') == 7 and testing._timeout(config, 'full') == 9


def test_budget_edit_keeps_reuse(project):
    """Final review M3: a budget or timeout edit (the routine check's own action) changes no result, so REUSED stays;
    a command edit re-runs (test_reuse_refused_on_changed_command)."""
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--full').code == 0 and project.ran() == ['a', 'b']
    project.data['targets'][0].update(budget_seconds=30, timeout_seconds=400)
    project.data['full'].update(budget_minutes=9, timeout_seconds=900)
    project.set_map()
    targeted = project.run('--since', 'HEAD')
    assert targeted.code == 0 and line_of('REUSED', 'a', targeted.out), targeted.out
    full = project.run('--full')
    assert full.code == 0 and line_of('REUSED', 'full', full.out), full.out
    assert project.ran() == ['a', 'b']


def test_full_command_edit_ends_cover_reuse(project):
    """Final review M4: a covered target reuses a full line only while that line's full config is the current one."""
    with_full_command(project, 'all')
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--full').code == 0
    [line] = [line for line in project.lines() if line['target'] == 'full']
    assert line['peak_rss_bytes'] or testing_peak.psutil is None, line  # what lets a later one share the machine
    assert line_of('REUSED', 'a', project.run('--since', 'HEAD').out)
    project.data['full']['command'] = ['{python}', 'ci/full.py', '--edited']
    project.set_map()
    rerun = project.run('--since', 'HEAD')
    assert rerun.code == 0 and line_of('RUN', 'a', rerun.out), rerun.out
    assert project.ran() == ['full', 'a']


def test_files_with_a_folder_selects_its_files(project):
    """Final review M5: a folder given to --files is the files under it (tracked and untracked, not ignored), never
    one unmatched path forcing the full tier."""
    project.repo.write('.gitignore', 'a/*.log\n')
    project.repo.write('a/new.py', 'untracked\n')
    project.repo.write('a/debug.log', 'ignored\n')
    changed = testing.changed_paths(project.repo.path, None, [str(project.repo.path / 'a')], None)
    assert changed is not None and changed.paths == ('a/new.py', 'a/t.py', 'a/x.py')
    result = project.run('--files', 'a')
    assert result.code == 0 and 'full tier' not in result.out and line_of('RUN', 'a', result.out), result.out
    assert project.ran() == ['a']


def test_except_drops_named_targets_from_full(project):
    """j48 T5: CI leaves out targets a runner cannot run; they show under NOT RUNNING."""
    result = project.run('--full', '--no-record', '--except', 'b')
    assert result.code == 0, result.out + result.err
    assert project.ran() == ['a']
    assert line_of('PASS', 'a', result.out) and line_of('RUN', 'b', result.out) is None
    assert re.search(r'^\s+b\s', result.out.split('NOT RUNNING')[1], re.M), result.out
    assert not project.folder.exists()


def test_except_unknown_name_is_an_error(project):
    result = project.run('--full', '--no-record', '--except', 'a', 'nope')
    assert result.code == 2, result.out + result.err
    assert 'nope' in result.err and project.ran() == []


def test_except_needs_full(project):
    project.repo.write('a/x.py', 'changed\n')
    for pick in (('--since', 'HEAD'), ()):
        result = project.run(*pick, '--no-record', '--except', 'b')
        assert result.code == 2 and '--full' in result.err, result.out + result.err
    assert project.ran() == []


def test_except_without_no_record_is_an_error(project):
    """A recorded run would mark the excepted targets covered by the full line."""
    result = project.run('--full', '--except', 'b')
    assert result.code == 2 and '--no-record' in result.err, result.out + result.err
    assert project.ran() == [] and project.lines() == []


def test_except_with_a_full_command_is_an_error(project):
    with_full_command(project, ['a'])
    result = project.run('--full', '--no-record', '--except', 'b')
    assert result.code == 2, result.out + result.err
    assert '--except needs a full tier made of targets' in result.err and project.ran() == []


PRIORITY_BODY = ("import os\n"
                 "if os.name == 'nt':\n"
                 "    import ctypes\n"
                 "    k = ctypes.windll.kernel32\n"
                 "    k.GetCurrentProcess.restype = ctypes.c_void_p\n"
                 "    k.GetPriorityClass.argtypes = [ctypes.c_void_p]\n"
                 "    value = k.GetPriorityClass(k.GetCurrentProcess())\n"
                 "else:\n"
                 "    value = os.nice(0)\n"
                 "open(os.environ['PRIORITY_LOG'], 'w').write(str(value))")
BELOW_NORMAL = 0x4000  # Windows BELOW_NORMAL_PRIORITY_CLASS


def own_priority() -> int:
    """This process's priority class (Windows) or nice value (POSIX): what an opted-out child inherits."""
    if WINDOWS:
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.GetPriorityClass.argtypes = [ctypes.c_void_p]
        return k.GetPriorityClass(k.GetCurrentProcess())
    return os.nice(0)


def priority_of_target(project, tmp_path, monkeypatch, opt_out=False):
    log = tmp_path / 'priority.txt'
    monkeypatch.setenv('PRIORITY_LOG', str(log))
    if opt_out:
        monkeypatch.setenv('SINTER_TESTS_NORMAL_PRIORITY', '1')
    project.repo.write('a/t.py', script('a', body=PRIORITY_BODY))
    project.repo.commit()
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    return int(log.read_text())


def test_a_target_runs_below_normal_priority_so_other_sessions_keep_the_machine(project, tmp_path, monkeypatch):
    value = priority_of_target(project, tmp_path, monkeypatch)
    assert value == BELOW_NORMAL if WINDOWS else value >= min(own_priority() + 10, 19)


def test_the_opt_out_keeps_normal_priority(project, tmp_path, monkeypatch):
    value = priority_of_target(project, tmp_path, monkeypatch, opt_out=True)
    assert value == own_priority()  # inherited as it is: the runner itself may run below normal


def busy_stub(project, answers):
    """The busy gate answers from `answers` in turn (0 = go, 75 = pause), the last one repeating; returns the list of
    asks. A seam, not a sessions.py: the CPU probe asks `busy --json` too, so a stub could not count the gate's asks."""
    import testing_budget
    asked: list = []

    def gate(env, argv, **options):
        asked.append(list(argv))
        busy = answers[min(len(asked), len(answers)) - 1] == 75
        return testing_budget.Gate(pause='stub busy') if busy else testing_budget.GO

    project.mp.setattr(testing, '_busy_gate', gate)
    return asked


def heavy(project, seconds=30):
    for target in project.data['targets']:
        target['budget_seconds'] = seconds
    project.set_map()
    project.repo.commit()


def test_a_heavy_targeted_run_waits_for_a_free_machine_before_each_target(project, tmp_path):
    heavy(project)
    busy_stub(project, [0, 75])  # free for a, busy by the time b would start
    project.repo.write('a/x.py', 'changed\n')
    project.repo.write('b/y.py', 'changed\n')
    result = project.run('--since', 'HEAD')
    assert result.code == 75 and 'PAUSED' in result.out, result.out
    assert project.ran() == ['a']  # b never started


def test_a_pause_keeps_the_targets_that_passed_so_a_rerun_reuses_them(project, tmp_path):
    heavy(project)
    busy_stub(project, [0, 75, 0])
    project.repo.write('a/x.py', 'changed\n')
    project.repo.write('b/y.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 75
    [line] = run_lines(project)
    assert line['target'] == 'a' and line['passed'] is True
    again = project.run('--since', 'HEAD')
    assert again.code == 0 and line_of('REUSED', 'a', again.out), again.out
    assert project.ran() == ['a', 'b']


def test_a_light_targeted_run_never_asks_the_machine(project, tmp_path):
    asked = busy_stub(project, [75])  # no budget, no history: not known to be heavy
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    assert asked == []


def test_target_runs_only_the_named_targets_whatever_changed(project):
    project.repo.write('other/z.txt', 'new\n')  # an unmatched path would force the full tier under --since
    result = project.run('--target', 'b')
    assert result.code == 0 and project.ran() == ['b'], result.out
    assert 'target b' in result.out and 'full tier' not in result.out, result.out


def test_target_reuses_a_pass_on_identical_code(project):
    assert project.run('--target', 'a').code == 0
    again = project.run('--target', 'a')
    assert again.code == 0 and line_of('REUSED', 'a', again.out) and project.ran() == ['a'], again.out


def test_target_names_must_exist_and_exclude_other_picks(project):
    unknown = project.run('--target', 'nope')
    assert unknown.code == 2 and 'nope' in unknown.err and project.ran() == []
    with pytest.raises(SystemExit) as err:  # argparse refuses two picks
        project.run('--target', 'a', '--full')
    assert err.value.code == 2 and project.ran() == []


def with_one(project, **extra):
    data = copy.deepcopy(project.data)
    for target in data['targets']:
        if target['name'] == 'a':
            target['one'] = ['{python}', 'a/t.py', '{test}']
    project.set_map(data)
    project.repo.write('a/t.py', script('a', body="print('arg', sys.argv[1:])"))
    project.repo.commit()


def test_one_runs_a_single_named_test_through_the_targets_one_command(project):
    with_one(project)
    result = project.run('--one', 'a', 'a/x.py')
    assert result.code == 0 and project.ran() == ['a'], result.out
    assert "arg ['a/x.py']" in result.out or 'a/x.py' in result.out, result.out
    assert 'full tier' not in result.out and project.lines() == []  # never recorded, so never reused


def test_one_never_reuses_and_never_escalates(project):
    with_one(project)
    project.repo.write('other/z.txt', 'new\n')  # unmatched path: --since would go full
    assert project.run('--one', 'a', 'a/x.py').code == 0
    assert project.run('--one', 'a', 'a/x.py').code == 0
    assert project.ran() == ['a', 'a']


def test_one_failure_exits_1(project):
    with_one(project)
    project.repo.write('a/t.py', script('a', code=1))
    project.repo.commit()
    assert project.run('--one', 'a', 'a/x.py').code == 1


def test_one_needs_a_target_with_a_one_command(project):
    missing = project.run('--one', 'b', 'b/y.py')
    assert missing.code == 2 and 'one' in missing.err and project.ran() == []
    unknown = project.run('--one', 'nope', 'x')
    assert unknown.code == 2 and 'nope' in unknown.err


def test_an_unmatched_path_runs_the_matched_targets_and_reports_the_rest_not_covered(project):
    project.repo.write('a/new.py', 'x\n')
    project.repo.write('other/z.txt', 'new\n')
    result = project.run('--since', 'HEAD')
    assert project.ran() == ['a'] and 'full tier' not in result.out, result.out
    assert result.code == 2 and 'NOT COVERED' in result.out and 'other/z.txt' in result.out, result.out
    assert line_of('PASS', 'a', result.out)


def test_an_unmatched_path_alone_runs_nothing_and_exits_2(project):
    project.repo.write('other/z.txt', 'new\n')
    result = project.run('--files', 'other/z.txt')
    assert project.ran() == [] and result.code == 2 and 'NOT COVERED' in result.out, result.out


def test_a_failing_matched_target_still_exits_1_with_unmatched_paths(project):
    project.repo.write('a/t.py', script('a', code=1))
    project.repo.write('other/z.txt', 'new\n')
    assert project.run('--since', 'HEAD').code == 1


def test_a_tier_full_target_waits_for_the_full_tier_on_its_inputs_but_its_own_paths_select_it(project):
    project.data['targets'][1].update(tier='full', inputs=['shared/**'])
    project.set_map()
    project.repo.write('shared/s.txt', 'changed\n')
    shared = project.run('--since', 'HEAD')
    assert shared.code == 0 and project.ran() == [] and 'NOT COVERED' not in shared.out, shared.out
    assert 'waits for the full tier' in shared.out
    project.repo.write('b/y.py', 'changed\n')  # its own paths: selected
    own = project.run('--since', 'HEAD')
    assert own.code == 0 and project.ran() == ['b'], own.out
    full = project.run('--full', '--fresh')
    assert full.code == 0 and sorted(project.ran()) == ['a', 'b', 'b'], full.out
    assert line_of('REUSED', 'b', project.run('--target', 'b').out)  # the pass above is for this content
    project.repo.write('shared/s.txt', 'again\n')  # an input changed: an old pass is not reused
    assert line_of('RUN', 'b', project.run('--target', 'b').out)

def test_a_new_test_file_in_a_targets_paths_ends_reuse(project):
    # j133: a record from before the file existed was reused for the run that includes it.
    assert project.run('--target', 'a').code == 0
    project.repo.write('a/test_new.py', 'x = 1\n')  # untracked
    untracked = project.run('--target', 'a')
    assert line_of('RUN', 'a', untracked.out) and line_of('REUSED', 'a', untracked.out) is None, untracked.out
    project.repo.commit()  # tracked now: a tracked-only runner would run it, so the untracked run's pass is not reused (j502)
    assert line_of('RUN', 'a', project.run('--target', 'a').out)


def test_a_test_file_the_command_names_outside_the_targets_inputs_still_keys_the_id(project):
    # j133: a game project's case: the command runs a file that no path or input of the target lists.
    data = copy.deepcopy(project.data)
    data['targets'][0]['command'] = ['{python}', 'a/t.py']
    project.set_map(data)
    project.repo.commit()
    assert project.run('--target', 'a').code == 0
    data['targets'][0]['command'] = ['{python}', 'a/t.py', 'extra/test_new.py']  # the command now names a new file
    project.set_map(data)
    changed = project.run('--target', 'a')
    assert line_of('RUN', 'a', changed.out) and line_of('REUSED', 'a', changed.out) is None, changed.out


def test_a_bare_run_picks_nothing_so_it_is_an_error(project):
    assert project.run('--full').code == 0
    bare = project.run()
    assert bare.code == 2 and 'pick --since' in bare.err and project.ran() == ['a', 'b'], bare.err


def test_a_target_already_running_in_another_session_pauses_the_run(project):
    lock = project.folder / 'locks' / 'a.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text(f'pid {os.getpid()}', encoding='utf-8')  # a live holder: this test process
    result = project.run('--target', 'a')
    assert result.code == 75 and 'already running' in result.out and project.ran() == [], result.out
    assert lock.exists()  # not ours: left alone


def test_a_lock_whose_holder_has_ended_is_taken_at_once(project):
    # j120: a builder's backgrounded run ended, its lock stayed fresh and paused the next run until deleted by hand.
    ended = subprocess.Popen([sys.executable, '-c', 'pass'])
    ended.wait()
    lock = project.folder / 'locks' / 'a.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text(f'pid {ended.pid}', encoding='utf-8')  # fresh mtime: age alone would hold it
    result = project.run('--target', 'a')
    assert result.code == 0 and project.ran() == ['a'], result.out
    assert not lock.exists()


def test_a_lock_with_no_readable_pid_is_judged_by_age_only(project):
    lock = project.folder / 'locks' / 'a.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text('another run', encoding='utf-8')
    result = project.run('--target', 'a')
    assert result.code == 75 and project.ran() == [], result.out


@pytest.mark.parametrize('seen', [True, False], ids=['still there', 'gone before the look'])
def test_a_lock_still_being_deleted_is_waited_for_not_run_past(tmp_path, monkeypatch, seen):
    # j584: Windows answers PermissionError, not FileExistsError, to an exclusive create while the last holder's lock is
    # delete-pending (about 1 in 10 contended opens); that once ran the unit with no lock at all.
    real_open, refused = os.open, []

    def pending(path, flags, *rest):
        if str(path).endswith('a.lock') and len(refused) < 3:
            refused.append(1)
            (tmp_path / 'locks').mkdir(exist_ok=True)
            if seen:
                (tmp_path / 'locks' / 'a.lock').write_text('pid 1', encoding='utf-8')  # still there while pending
            raise PermissionError(13, 'delete pending')
        return real_open(path, flags, *rest)

    monkeypatch.setattr(testing.os, 'open', pending)
    monkeypatch.setattr(testing.time, 'sleep', lambda seconds: (tmp_path / 'locks' / 'a.lock').unlink(missing_ok=True))
    assert testing._take_lock(tmp_path, 'a', 600) is None
    held = (tmp_path / 'locks' / 'a.lock').read_text(encoding='utf-8').splitlines()
    assert len(refused) == 3 and held == [f'pid {os.getpid()}', 'timeout 600']


def test_a_permission_error_with_no_lock_file_runs_without_one(tmp_path, monkeypatch):
    def refuse(path, flags, *rest):
        raise PermissionError(13, 'read-only folder')

    monkeypatch.setattr(testing.os, 'open', refuse)
    monkeypatch.setattr(testing, 'LOCK_PENDING_SECONDS', 0)
    assert testing._take_lock(tmp_path, 'a', 600) is None  # as for any other OSError: the record folder cannot lock


def test_a_lock_holds_for_its_holders_own_timeout(tmp_path):
    # A run with fewer workers holds its lock for its scaled timeout: a checker with a shorter one leaves it alone.
    lock = tmp_path / 'locks' / 'a.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text(f'pid {os.getpid()}\ntimeout 1200', encoding='utf-8')  # a live holder
    old = time.time() - 400
    os.utime(lock, (old, old))
    assert testing._take_lock(tmp_path, 'a', 300) == f'pid {os.getpid()}' and lock.exists()
    os.utime(lock, (old - 900, old - 900))  # past the holder's own timeout and the grace: a dead run's
    assert testing._take_lock(tmp_path, 'a', 300) is None
    assert lock.read_text(encoding='utf-8').splitlines() == [f'pid {os.getpid()}', 'timeout 300']


def test_a_stale_lock_is_replaced_and_a_finished_run_leaves_none(project):
    lock = project.folder / 'locks' / 'a.lock'
    lock.parent.mkdir(parents=True)
    lock.write_text('pid 1', encoding='utf-8')
    old = time.time() - 3600
    os.utime(lock, (old, old))
    result = project.run('--target', 'a')
    assert result.code == 0 and project.ran() == ['a'], result.out
    assert not lock.exists()


def full_line(project):
    return [line for line in project.lines() if line['target'] == 'full'][-1]


def test_a_full_tier_reuses_the_targets_with_a_pass_and_records_which(project):
    assert project.run('--target', 'a').code == 0
    result = project.run('--full')
    assert result.code == 0 and line_of('REUSED', 'a', result.out) and line_of('RUN', 'b', result.out), result.out
    assert project.ran() == ['a', 'b']
    line = full_line(project)
    assert line['reused'] == ['a'] and 'time' in line['covers_ids']['a'] and 'time' not in line['covers_ids']['b']
    assert line['passed'] is True


def test_status_says_how_much_of_a_full_record_was_reused(project):
    assert project.run('--target', 'a').code == 0
    project.at(3)
    assert project.run('--full').code == 0
    assert 'PASS' in (text := project.repo.cli('status').out) and '(1 ran, 1 reused, oldest 3 h)' in text, text
    last = json.loads(project.repo.cli('status', '--json').out)['last_full']
    assert (last['ran'], last['reused'], last['oldest_hours']) == (1, 1, 3.0), last
    assert project.run('--full', '--fresh').code == 0  # everything ran: no counts
    assert ' reused, oldest' not in project.repo.cli('status').out


def test_reuse_counts_of_old_records_and_uncovered_targets():
    at = '2026-10-01T12:00:00Z'
    assert testing_records._reuse_counts({'time': at, 'reused': ['a']}) == {}  # a line from before covers_ids
    line = {'time': at, 'reused': ['a', 'gone'], 'covers_ids': {'a': {}, 'b': {}}}  # `gone` had no id
    assert testing_records._reuse_counts(line) == {'ran': 1, 'reused': 1}


def test_a_rerun_after_one_failing_target_runs_only_that_one(project):
    project.repo.write('b/t.py', script('b', code=1))
    first = project.run('--full')
    assert first.code == 1 and project.ran() == ['a', 'b']
    project.repo.write('b/t.py', script('b'))
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'a', again.out) and project.ran() == ['a', 'b', 'b'], again.out


def test_a_partly_reused_full_line_is_reused_whole_by_the_next_full_run(project):
    assert project.run('--target', 'a').code == 0
    assert project.run('--full').code == 0
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'full', again.out) and project.ran() == ['a', 'b'], again.out


def test_a_full_line_cannot_carry_an_old_pass_past_the_age_cap(project):
    assert project.run('--target', 'a').code == 0
    project.at(hours=20)
    assert project.run('--full').code == 0  # a reused (20 h old); b runs now
    project.at(hours=30)  # the full line is 10 h old, a's pass 30 h: a must rerun, b (10 h) is reused
    result = project.run('--full')
    assert line_of('RUN', 'a', result.out) and line_of('REUSED', 'b', result.out), result.out


def test_a_pass_followed_by_a_failure_on_the_same_code_is_not_reused(project):
    assert project.run('--target', 'a').code == 0
    flaky = dict(project.lines()[-1], passed=False, exit=1, time='2026-10-01T12:30:00Z')
    testing._append_lines(project.folder, [flaky])
    project.at(hours=1)
    result = project.run('--target', 'a')
    assert line_of('RUN', 'a', result.out) and line_of('REUSED', 'a', result.out) is None, result.out


def test_a_failure_in_the_same_second_as_the_pass_is_not_reused(project):
    """Stamps have whole seconds and a line's time is its start: a failed run of the same code in the pass's second
    may follow it, so it blocks (never reused on doubt)."""
    assert project.run('--target', 'a').code == 0
    flaky = dict(project.lines()[-1], passed=False, exit=1)  # same time as the pass
    testing._append_lines(project.folder, [flaky])
    result = project.run('--target', 'a')
    assert line_of('RUN', 'a', result.out) and line_of('REUSED', 'a', result.out) is None, result.out


def test_an_own_target_failure_in_the_same_second_as_a_full_pass_blocks_its_whole_reuse(project):
    assert project.run('--full').code == 0
    own = next(line for line in project.lines() if line['target'] == 'a')
    testing._append_lines(project.folder, [dict(own, passed=False, exit=1)])  # the full pass's second
    project.repo.write('docs/x.md', 'edited\n')
    project.repo.commit()
    result = project.run('--full')
    assert line_of('REUSED', 'full', result.out) is None and line_of('RUN', 'a', result.out), result.out


def test_fresh_full_runs_every_target(project):
    assert project.run('--target', 'a').code == 0
    result = project.run('--full', '--fresh')
    assert line_of('RUN', 'a', result.out) and line_of('RUN', 'b', result.out) and project.ran() == ['a', 'a', 'b']


def test_a_paused_full_tier_keeps_its_passed_targets_for_the_rerun(project, tmp_path):
    busy_stub(project, [0, 75])  # free for the tier, busy before its second target
    heavy(project)
    first = project.run('--full')
    assert first.code == 75 and project.ran() == ['a'], first.out
    busy_stub(project, [0])
    again = project.run('--full')
    assert again.code == 0 and line_of('REUSED', 'a', again.out) and project.ran() == ['a', 'b'], again.out


def test_the_plan_estimate_ignores_partly_reused_full_lines(project):
    assert project.run('--target', 'a').code == 0
    assert project.run('--full').code == 0
    records = project.lines()
    assert testing._expected(records, 'full') is None


def test_a_failing_target_that_says_it_cannot_run_is_unverified_not_broken(project):
    # j782: a pending VS Code update blocks the smoke: the target prints a marker line, the runner reports CANNOT RUN.
    project.repo.write('a/t.py', script('a', code=1, body="print('SINTER-TESTS CANNOT RUN: VS Code update pending')"))
    first = project.run('--since', 'HEAD')
    assert first.code == 3 and 'CANNOT RUN' in first.out and 'VS Code update pending' in first.out, first.out
    assert line_of('FAIL', 'a', first.out) is None
    project.repo.write('a/t.py', script('a', code=1))  # a plain failure stays a failure
    assert project.run('--since', 'HEAD').code == 1


def test_a_job_whose_target_said_it_cannot_run_reruns_it_through_failed(project):
    # j782 review: after the machine is fixed (VS Code restarted) the job's run must be repeatable and then count.
    project.repo.write('a/t.py', script('a', code=1, body="print('SINTER-TESTS CANNOT RUN: VS Code update pending')"))
    project.repo.write('b/t.py', script('b', body='    pass'))  # a passing target beside it: the job's run is recorded
    base = project.repo.commit(message='j9: smoke')
    first = project.run('--since', base + '~1', '--job', 'j9')
    assert first.code == 3, first.out
    project.repo.write('a/t.py', script('a'))
    project.repo.commit(message='j9: machine fixed')
    again = project.repo.cli('run', '--failed', '--job', 'j9')
    assert again.code == 0 and 'what failed, in a' in again.out, again.out + again.err
    assert project.repo.cli('covered', base + '~1', 'HEAD').code == 0
