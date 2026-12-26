"""Room for a test run (testing_budget): free memory read in process; the busy gate pauses only for a named heavy
program or memory short of one worker, else runs pytest with fewer workers when memory or CPU is
tight. Fakes only: no real memory or CPU reading decides a test."""
import copy
import json
import sys
from types import SimpleNamespace

import pytest

import testing
import testing_budget
import testing_short
from test_pause_peak import busy_json_stub
from test_record import budget_config, history, run_line, status_of
from test_run import project, run_lines  # noqa: F401  (the fixture)
from testing_budget import GO, Gate, Memory

GIB = 1024 ** 3
FLOOR, EACH = testing_budget.FLOOR_GIB, testing_budget.PER_WORKER_GIB
PYTEST = ['/py/python', '-m', 'pytest', 'tests', '-n', '4']
COUNTS = {'auto': 12, 'logical': 12}


def load(**fields):
    """A current sessions skill's `busy --json` answer: a free machine unless `fields` say otherwise."""
    return {'busy': False, 'running': [], 'cpu': 10.0, 'memory': 50.0, 'gpu': None,
            'busy_at': {'cpu': 85.0, 'memory': 95.0, 'gpu': 85.0}, 'reasons': [], **fields}


def roomy():
    return Memory(64.0, 64.0)


def free_for(workers, commit=None):
    """Memory holding `workers` workers and half a worker more."""
    return lambda: Memory(FLOOR + (workers + 0.5) * EACH, commit)


# -- reading pytest's -n


@pytest.mark.parametrize('command, asked', [
    (['/py/python', '-m', 'pytest', '-n', '4'], 4),
    (['/py/python', '-m', 'pytest', '-n4'], 4),
    (['/py/python', '-m', 'pytest', '-n=4'], 4),
    (['/py/python', '-m', 'pytest', '--numprocesses', '4'], 4),
    (['/py/python', '-m', 'pytest', '--numprocesses=4'], 4),
    (['/py/python', '-m', 'pytest', '-n', 'auto'], 12),
    (['/py/python', '-m', 'pytest', '-n', 'logical'], 12),
    (['C:\\venv\\Scripts\\pytest.exe', 'tests', '-n', '6'], 6),
    (['/venv/bin/pytest', '-n', '2', '-n', '6'], 6),  # the last one counts, as pytest reads it
    (['/py/python', '-m', 'pytest', 'tests'], None),  # no -n: nothing to cut
    (['/node', '--test', '-n', '4'], None),  # not pytest: never rewritten
    (['/py/python', 'tool.py', '-n', '4'], None),
    (['/py/python', '-mpytest', '-n', '4'], 4),
    (['/bin/uv', 'run', 'pytest', '-n', '4'], 4),
    (['C:\\tools\\poetry.exe', 'run', 'pytest', '-n=4'], 4),
    (['/bin/uv', 'run', 'python', '-m', 'pytest', '-n', '4'], 4),
    (['/bin/uv', 'run', 'tool', '-n', '4'], None),
])
def test_the_workers_asked_come_from_a_pytest_command_only(command, asked):
    assert testing_budget.workers_asked(command, COUNTS) == asked
    if asked is not None:
        assert testing_budget.with_workers(command, 3) != command  # the rewrite finds the same -n


def test_auto_asks_what_xdist_would_start(monkeypatch):
    counts = {'auto': 8, 'logical': 16}
    assert testing_budget.workers_asked(['/venv/pytest', '-n', 'auto'], counts) == 8
    assert testing_budget.workers_asked(['/venv/pytest', '-n', 'logical'], counts) == 16
    assert testing_budget.workers_asked(['/venv/pytest', '-n', 'auto', '--maxprocesses', '3'], counts) == 3
    assert testing_budget.workers_asked(['/venv/pytest', '--maxprocesses=3', '-n', '6'], counts) == 3
    monkeypatch.delenv('PYTEST_XDIST_AUTO_NUM_WORKERS', raising=False)
    monkeypatch.setitem(sys.modules, 'psutil', SimpleNamespace(cpu_count=lambda logical=True: 16 if logical else 8))
    assert testing_budget.cpu_counts() == {'auto': 8, 'logical': 16}  # psutil: physical cores for auto
    monkeypatch.setitem(sys.modules, 'psutil', None)  # psutil cannot import: the CPU count for both
    assert testing_budget.cpu_counts() == {'auto': testing_budget.usable_cpus(), 'logical': testing_budget.usable_cpus()}
    monkeypatch.setenv('PYTEST_XDIST_AUTO_NUM_WORKERS', '5')  # xdist's own override
    assert testing_budget.cpu_counts() == {'auto': 5, 'logical': 5}


@pytest.mark.parametrize('option, rewritten', [
    (['-n', '8'], ['-n', '3']), (['-n8'], ['-n3']), (['-n=8'], ['-n=3']),
    (['--numprocesses', 'auto'], ['--numprocesses', '3']), (['--numprocesses=8'], ['--numprocesses=3'])])
def test_fewer_workers_rewrite_only_the_n_value(option, rewritten):
    command = ['/py/python', '-m', 'pytest', 'tests', *option, '-q']
    assert testing_budget.with_workers(command, 3) == ['/py/python', '-m', 'pytest', 'tests', *rewritten, '-q']
    assert testing_budget.with_workers(command, None) == command
    assert testing_budget.with_workers(['/node', '--test', '-n', '8'], 3) == ['/node', '--test', '-n', '8']


# -- the fit


def test_need_and_fit_follow_the_floor_and_the_share_per_worker():
    assert testing_budget.need_gib(0) == testing_budget.need_gib(1) == FLOOR + EACH
    assert testing_budget.need_gib(4) == FLOOR + 4 * EACH
    assert testing_budget.fit_workers(free_for(4)()) == 4
    assert testing_budget.fit_workers(Memory(testing_budget.SINGLE_FLOOR_GIB + 0.5 * EACH, None)) == 0
    commit = testing_budget.COMMIT_FACTOR * testing_budget.need_gib(3)  # commit holds 3: the tighter one caps
    assert testing_budget.fit_workers(Memory(FLOOR + 10 * EACH, commit)) == 3


def test_room_and_fit_agree():
    """The slot memory check and the busy gate read one room: avail, or commit / COMMIT_FACTOR, less the floor."""
    commit = testing_budget.COMMIT_FACTOR * testing_budget.need_gib(3)
    for memory in (Memory(FLOOR + 4.5 * EACH, None), Memory(FLOOR + 10 * EACH, commit)):
        room = testing_budget.room_gib(memory)
        assert testing_budget.fit_workers(memory) == int(room // EACH)
    assert testing_budget.room_gib(Memory(FLOOR + 4.5 * EACH, None)) == 4.5 * EACH
    assert testing_budget.room_gib(Memory(FLOOR + 10 * EACH, commit)) == 3 * EACH
    assert testing_budget.workers_gib(0) == testing_budget.workers_gib(1) == EACH
    assert testing_budget.workers_gib(4) == 4 * EACH


def test_the_timeout_scale_is_capped():
    assert Gate(asked=64, workers=0).scale == testing_budget.MAX_TIMEOUT_SCALE
    assert Gate(asked=3, workers=2).scale == 1.5


def test_memory_tight_runs_fewer_workers_with_the_timeout_scaled():
    gate = testing_budget.gate(load(), PYTEST, memory=free_for(2))
    assert gate == Gate(asked=4, workers=2, why='memory') and gate.pause is None
    assert gate.scale == 2.0 and gate.record == {'asked': 4, 'used': 2, 'why': 'memory'}
    single = testing_budget.gate(load(), PYTEST, memory=free_for(1))  # under two: in process, -n 0
    assert single == Gate(asked=4, workers=0, why='memory') and single.scale == 4.0
    assert testing_budget.gate(load(), PYTEST, memory=free_for(4)) == GO and GO.scale == 1.0 and GO.record is None


def test_cpu_at_its_limit_runs_two_workers_and_never_pauses():
    assert testing_budget.gate(load(cpu=97.0), PYTEST, memory=roomy) == Gate(asked=4, workers=2, why='cpu')
    assert testing_budget.gate(load(cpu=84.9), PYTEST, memory=roomy) == GO
    assert testing_budget.gate(load(cpu=97.0), ['/node', '--test'], memory=roomy) == GO  # not pytest: as written
    eight = [*PYTEST[:-1], '8']
    assert testing_budget.gate(load(cpu=97.0), eight, memory=free_for(3)) == Gate(asked=8, workers=2,
                                                                                    why='memory, cpu')


def test_one_worker_fits_on_the_smaller_floor_but_two_workers_keep_the_full_one():
    low = Memory(2.3, None)  # 3 GiB free was the old need for one worker; a lone run now needs 2
    assert testing_budget.fit_workers(low) == 1
    assert testing_budget.fit_workers(Memory(1.9, None)) == 0
    assert testing_budget.fit_workers(Memory(4.9, None)) == 2  # 4.9 - 2 floor = 2.9: two workers, never three


def test_a_lone_small_run_keeps_the_smaller_floor_in_the_slot_memory_check_a_second_holder_does_not():
    import testing_slots
    gib = testing_budget.GIB
    low = lambda: Memory(2.3, None)  # noqa: E731
    assert testing_slots.memory_short(gib, [], low) is None
    assert testing_slots.memory_short(gib, [gib // 2], low) is not None
    assert testing_slots.memory_short(2 * gib, [], low) is not None  # a run reserving over the lone cap


def test_a_pause_only_for_a_heavy_program_or_memory_short_of_one_worker():
    need = testing_budget.SINGLE_FLOOR_GIB + EACH  # one worker's need: the smaller floor
    assert testing_budget.gate(load(running=['blender']), PYTEST, memory=roomy).pause == 'blender runs'
    assert testing_budget.gate(load(gpu=99.0), PYTEST, memory=roomy).pause is None  # load never holds a run
    short = testing_budget.gate(load(), ['/node', '--test'], memory=lambda: Memory(need - 0.1, None))
    assert short.pause is not None and 'memory' in short.pause  # any command
    no_commit = Memory(64.0, testing_budget.COMMIT_FACTOR * need - 0.1)
    assert 'commit' in testing_budget.gate(load(), PYTEST, memory=lambda: no_commit).pause
    loaded = load(busy=True, cpu=99.0, memory=99.0, reasons=['CPU at 99%', 'memory at 99%'])
    assert testing_budget.gate(loaded, PYTEST, memory=lambda: Memory(need, None)).pause is None


def test_no_sessions_skill_or_an_older_one_answers_as_before():
    def refused():
        raise AssertionError('memory was read')

    assert testing_budget.gate({}, PYTEST, memory=refused) == GO
    older = testing_budget.gate({'busy': True, 'reasons': ['CPU at 99%']}, PYTEST, memory=refused)
    assert older.pause == 'CPU at 99%' and older.workers is None
    assert testing_budget.gate({'busy': False, 'cpu': 99.0}, PYTEST, memory=refused) == GO


def test_ignore_cpu_keeps_the_asked_workers():
    eight = [*PYTEST[:-1], '8']
    assert testing_budget.gate(load(cpu=97.0), eight, memory=roomy, ignore_cpu=True) == GO
    assert testing_budget.gate(load(cpu=97.0), eight, memory=roomy) == Gate(asked=8, workers=2, why='cpu')


def test_ignore_cpu_still_pauses_for_a_named_program():
    assert testing_budget.gate(load(running=['blender'], cpu=97.0), PYTEST, memory=roomy,
                               ignore_cpu=True).pause == 'blender runs'
    assert testing_budget.gate(load(gpu=99.0), PYTEST, memory=roomy, ignore_cpu=True).pause is None


def test_ignore_cpu_still_lowers_workers_for_memory():
    assert testing_budget.gate(load(cpu=97.0), PYTEST, memory=free_for(3),
                               ignore_cpu=True) == Gate(asked=4, workers=3, why='memory')


def test_ignore_cpu_drops_a_legacy_cpu_only_pause():
    def refused():
        raise AssertionError('memory was read')

    cpu_only = {'busy': True, 'reasons': ['CPU at 97%']}
    assert testing_budget.gate(cpu_only, PYTEST, memory=refused, ignore_cpu=True) == GO
    assert testing_budget.gate(cpu_only, PYTEST, memory=refused).pause == 'CPU at 97%'
    memory_full = {'busy': True, 'reasons': ['memory at 95%']}
    assert testing_budget.gate(memory_full, PYTEST, memory=refused, ignore_cpu=True).pause == 'memory at 95%'
    both = {'busy': True, 'reasons': ['CPU at 97%', 'memory at 95%']}
    assert testing_budget.gate(both, PYTEST, memory=refused, ignore_cpu=True).pause == 'CPU at 97%, memory at 95%'


def test_no_gib_reading_falls_back_to_the_memory_percent_verdict():
    full = load(busy=True, memory=99.5, reasons=['memory at 99.5%'])
    assert testing_budget.gate(full, PYTEST, memory=lambda: None).pause == 'memory at 99.5%'
    assert testing_budget.gate(load(memory=90.0), PYTEST, memory=lambda: None) == GO
    assert testing_budget.gate(full, PYTEST, memory=roomy).pause is None  # GiB known: the percent says nothing


def test_memory_unread_in_process_falls_back_to_the_busy_reading():
    from_busy = load(avail_gib=FLOOR + 2.5 * EACH, commit_avail_gib=None)
    assert testing_budget.gate(from_busy, PYTEST, memory=lambda: None).workers == 2
    assert testing_budget.gate(load(), PYTEST, memory=lambda: None) == GO  # nothing known: as asked


# -- the reader


def test_windows_reads_available_physical_and_page_file():
    status = SimpleNamespace(ullAvailPhys=6 * GIB, ullAvailPageFile=12 * GIB)
    assert testing_budget.read_memory('win32', lambda: status) == Memory(6.0, 12.0)
    assert testing_budget.read_memory('win32', lambda: None) is None


def test_linux_reads_mem_available_and_commit_left_under_strict_overcommit():
    text = 'MemTotal: 33554432 kB\nMemAvailable: 8388608 kB\nCommitLimit: 20971520 kB\nCommitted_AS: 16777216 kB\n'
    assert testing_budget.read_memory('linux', lambda: (text, '2\n')) == Memory(8.0, 4.0)
    assert testing_budget.read_memory('linux', lambda: (text, '0\n')) == Memory(8.0, None)  # no limit enforced
    assert testing_budget.read_memory('linux', lambda: ('nothing', '2')) is None


def test_other_platforms_and_unreadable_sources_read_nothing():
    def broken():
        raise OSError('no')

    assert testing_budget.read_memory('darwin', lambda: 'x') is None
    assert testing_budget.read_memory('linux', broken) is None
    assert testing_budget.read_memory('win32', broken) is None


# -- flags


def test_a_run_with_fewer_workers_raises_no_over_budget_or_slower(tmp_path, repo, simple_map):
    config = budget_config(repo, simple_map)  # a: 10 s
    fewer = {'workers': {'asked': 4, 'used': 0, 'why': 'memory'}}
    over = status_of(tmp_path, config, [{**run_line('a', 1, seconds=40), **fewer}], 'fewer-over')['flags']
    assert over['over_budget'] == [] and over['spikes'] == [] and over['check_due'] is False
    slow = history('b', [10] * 6) + [{**run_line('b', 0.5, seconds=16), **fewer}]
    assert status_of(tmp_path, config, slow, 'fewer-slow')['flags']['slower'] == []


# -- through testing.py run

FAKE_PYTEST = ("import json, os, sys\n"
               "with open(os.environ['PYTEST_ARGV'], 'a', encoding='utf-8') as out:\n"
               "    out.write(json.dumps(sys.argv[1:]) + '\\n')\n")


def pytest_target(project, tmp_path, option=('-n', '4')):
    """Target a runs `python -m pytest <option> a`, a heavy target: the repo's own pytest.py stands in (`-m` puts the
    cwd first on sys.path) and writes the argv it got."""
    project.mp.setenv('PYTEST_ARGV', str(tmp_path / 'argv.jsonl'))
    project.data['targets'][0]['command'] = ['{python}', '-m', 'pytest', *option, 'a']
    project.data['targets'][0]['budget_seconds'] = 60
    project.set_map()
    project.repo.write('pytest.py', FAKE_PYTEST)
    project.repo.commit()
    project.repo.write('a/x.py', 'changed\n')


def argv_seen(tmp_path):
    path = tmp_path / 'argv.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def test_cpu_at_its_limit_runs_fewer_workers_and_keeps_the_identity(project, tmp_path):
    pytest_target(project, tmp_path)
    project.mp.setattr(testing_short, 'SHORT_SECONDS', 0)  # a normal-slot run: the short lane caps -n at 2
    project.mp.setattr(testing_budget, 'read_memory', roomy)
    busy_json_stub(tmp_path, json.dumps(load(busy=True, cpu=97.0, reasons=['CPU at 97%'])))
    result = project.run('--target', 'a')
    assert result.code == 0, result.out
    assert argv_seen(tmp_path) == [['-n', '2', 'a']]
    assert sum('FEWER WORKERS' in text for text in result.out.splitlines()) == 1, result.out
    [line] = run_lines(project)
    assert line['workers'] == {'asked': 4, 'used': 2, 'why': 'cpu'}
    assert line['command'] == ['{python}', '-m', 'pytest', '-n', '4', 'a']  # the map's command, not the launch's
    assert 'REUSED' in project.run('--target', 'a').out  # reuse unaffected
    project.use_record('calm')
    busy_json_stub(tmp_path, json.dumps(load()))
    assert project.run('--target', 'a').code == 0
    [calm] = run_lines(project)
    assert argv_seen(tmp_path)[-1] == ['-n', '4', 'a'] and 'workers' not in calm
    assert (calm['target_id'], calm['config']) == (line['target_id'], line['config'])  # same code, same id


def test_memory_for_one_worker_runs_in_process_with_the_timeout_scaled(project, tmp_path):
    pytest_target(project, tmp_path, ('--numprocesses=4',))
    project.mp.setattr(testing_budget, 'read_memory', free_for(1))
    busy_json_stub(tmp_path, json.dumps(load()))
    limits, real = [], testing.start_command

    def spy(*args, **kwargs):
        limits.append(args[4])
        return real(*args, **kwargs)

    project.mp.setattr(testing, 'start_command', spy)
    assert project.run('--target', 'a').code == 0
    assert argv_seen(tmp_path) == [['--numprocesses=0', 'a']]
    scaled = testing._timeout(testing.load_config(project.repo.path), 'a') * 4
    assert limits == [min(scaled, testing_short.LANE_TIMEOUT_SECONDS)]  # 60 s: it runs in the short lane
    assert run_lines(project)[0]['workers'] == {'asked': 4, 'used': 0, 'why': 'memory'}


def test_memory_short_of_one_worker_pauses_and_cpu_alone_never_does(project, tmp_path):
    for target in project.data['targets']:
        target['budget_seconds'] = 60  # heavy: asks the machine first
    project.set_map()
    project.repo.commit()
    project.repo.write('a/x.py', 'changed\n')
    project.mp.setattr(testing_budget, 'read_memory', lambda: Memory(testing_budget.SINGLE_FLOOR_GIB + EACH - 0.5, None))
    busy_json_stub(tmp_path, json.dumps(load()))
    short = project.run('--target', 'a')
    assert short.code == 75 and project.ran() == [], short.out
    [paused] = project.lines()
    assert paused['kind'] == 'paused' and 'memory' in paused['reason']
    project.mp.setattr(testing_budget, 'read_memory', roomy)
    busy_json_stub(tmp_path, json.dumps(load(busy=True, cpu=99.0, reasons=['CPU at 99%'])))
    assert project.run('--target', 'a').code == 0 and project.ran() == ['a']


def test_the_full_command_runs_fewer_workers_when_it_is_pytest(project, tmp_path):
    project.mp.setenv('PYTEST_ARGV', str(tmp_path / 'argv.jsonl'))
    data = copy.deepcopy(project.data)
    data['full'] = {'command': ['{python}', '-m', 'pytest', '-n=8', 'ci'], 'covers': 'all', 'budget_minutes': 5}
    project.set_map(data)
    project.repo.write('pytest.py', FAKE_PYTEST)
    project.repo.commit()
    project.mp.setattr(testing_budget, 'read_memory', roomy)
    busy_json_stub(tmp_path, json.dumps(load(busy=True, cpu=97.0, reasons=['CPU at 97%'])))
    assert project.run('--full').code == 0
    assert argv_seen(tmp_path) == [['-n=2', 'ci']]
    [line] = run_lines(project)
    assert line['target'] == 'full' and line['workers'] == {'asked': 8, 'used': 2, 'why': 'cpu'}
