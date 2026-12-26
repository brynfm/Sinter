"""The same target in two worktrees at once: own lock, own temp folder, own record line. Real runs of small targets."""
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

import testing
import testing_copies
from conftest import NO_WINDOW, SKILL
from test_run import project  # noqa: F401  (fixture)

MEET = '''import os, pathlib, sys, time
temp, meet = pathlib.Path(sys.argv[1]), pathlib.Path(os.environ['MEET'])
temp.mkdir(parents=True, exist_ok=True)
(temp / 'mine').write_text(os.getcwd())
(meet / str(os.getpid())).write_text(str(temp))
until = time.monotonic() + 60
while len(list(meet.iterdir())) < 2:  # neither ends before both have started
    if time.monotonic() > until:
        sys.exit('never ran beside the other')
    time.sleep(0.05)
time.sleep(0.5)
assert (temp / 'mine').read_text() == os.getcwd()
'''


def start(root):
    return subprocess.Popen([sys.executable, str(SKILL / 'testing.py'), 'run', '--target', 'a'], cwd=root,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)


@pytest.mark.usefixtures('own_temp')
def test_two_worktrees_run_one_target_at_once_and_each_keeps_its_own_line(project, tmp_path, monkeypatch):  # noqa: F811
    """Faults: the second run waits for the first; one wipes the other's temp folder; a line is lost or takes the
    other's content id."""
    project.data['full']['side_by_side'] = True
    project.data['targets'][0]['command'] = ['{python}', 'a/t.py', '{basetemp}']
    project.set_map()
    project.repo.write('a/t.py', MEET)
    project.repo.commit()
    other = tmp_path / 'other'
    project.repo.git('worktree', 'add', '-q', '--detach', str(other))
    (other / 'a' / 'x.py').write_text('other content\n')
    meet = tmp_path / 'meet'
    meet.mkdir()
    monkeypatch.setenv('MEET', str(meet))
    runs = [start(project.repo.path), start(other)]
    said = [run.communicate(timeout=120)[0].decode('utf-8', 'replace') for run in runs]
    assert [run.returncode for run in runs] == [0, 0], said
    assert len({path.read_text() for path in meet.iterdir()}) == 2
    lines = [line for line in project.lines() if line['kind'] == 'run']
    assert len(lines) == 2 and all(line['passed'] for line in lines) and len({line['target_id'] for line in lines}) == 2, lines
    assert list((project.folder / 'locks').iterdir()) == []


@pytest.mark.parametrize('why', ['no side_by_side', 'alone', 'same worktree', 'every copy taken'])
def test_these_wait_for_the_run_that_has_the_target(project, tmp_path, why):  # noqa: F811
    """Fault: a target with a fixed port or folder, or one worktree's own files, used by two runs at once."""
    config = SimpleNamespace(full=SimpleNamespace(side_by_side=why != 'no side_by_side'),
                             target=lambda name: SimpleNamespace(alone=why == 'alone'))

    def tree(name):
        return SimpleNamespace(config=config, root=tmp_path / name, folder=tmp_path / 'record', hooks=testing)

    def names(name):
        return set(testing_copies.turn_names(config, ['a'], tmp_path / name, {}))

    others = testing_copies.UNIT_COPIES if why == 'every copy taken' else 1
    for number in range(others):
        assert testing_copies.take(tree(f'tree{number}'), 'a', 60)[0] is None
    asking = 'tree0' if why == 'same worktree' else 'another'
    assert testing_copies.take(tree(asking), 'a', 60) == (f'pid {os.getpid()}', '')
    assert bool(names('tree0') & names(asking)) == (why != 'every copy taken')  # the test turn agrees


def test_a_dead_runs_lock_blocks_nobody_and_look_and_take_are_one_step(project, tmp_path, monkeypatch):  # noqa: F811
    """Faults: a killed run's lock whose pid another program has now holds its worktree's target for good; two runs that
    start together both find the same copy free, so share its temp folder."""
    config = SimpleNamespace(full=SimpleNamespace(side_by_side=True), target=lambda name: SimpleNamespace(alone=False))
    ctx = SimpleNamespace(config=config, root=tmp_path, folder=tmp_path / 'record', hooks=testing)
    assert testing_copies.take(ctx, 'a', 60) == (None, 'a')
    old = os.stat(tmp_path / 'record' / 'locks' / 'a.lock').st_mtime - 60 - testing.LOCK_GRACE_SECONDS - 5
    os.utime(tmp_path / 'record' / 'locks' / 'a.lock', (old, old))
    assert testing_copies.take(ctx, 'a', 60) == (None, 'a')
    monkeypatch.setattr(testing_copies, 'TAKE_WAIT_SECONDS', 0.1)
    with testing_copies.one_at_a_time(tmp_path / 'record' / testing_copies.TAKE_LOCK, 1) as mine:
        assert mine and testing_copies.take(ctx, 'b', 60) == ('another run is starting', '')


def test_two_worktrees_of_one_content_wait_for_each_other(tmp_path):
    """Fault: both run it in full, where the second could reuse the first one's pass."""
    config = SimpleNamespace(full=SimpleNamespace(side_by_side=True), target=lambda name: SimpleNamespace(alone=False))
    one, same, other = (set(testing_copies.turn_names(config, ['a'], tmp_path / tree, {'a': content}))
                        for tree, content in (('one', '1' * 64), ('two', '1' * 64), ('three', '2' * 64)))
    assert one & same and not one & other


WRITER = '''import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from testing_records import _append_lines
for number in range(150):
    assert _append_lines(Path(sys.argv[2]), [{'who': sys.argv[3], 'number': number, 'pad': 'x' * 300}])
'''


def test_runs_that_end_together_lose_no_record_line(tmp_path):
    """Fault: on Windows an append seeks, then writes: two runs at once overwrite each other's line."""
    writers = [subprocess.Popen([sys.executable, '-c', WRITER, str(SKILL), str(tmp_path), str(number)],
                                creationflags=NO_WINDOW) for number in range(4)]
    assert [writer.wait(120) for writer in writers] == [0] * 4
    lines = (tmp_path / 'runs.jsonl').read_text().splitlines()
    assert len({(json.loads(line)['who'], json.loads(line)['number']) for line in lines}) == len(lines) == 600
