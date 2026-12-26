"""Tests for `busy` (j208): is the machine free for costly work? A heavy program running (the coordinator mod's
`heavyPrograms` option), or CPU, memory or GPU loaded, says busy (exit 75)."""
import os
import subprocess
import sys
import json
from types import SimpleNamespace

import pytest

import sessions
import sessions_busy
import sessions_busy_top
from sessions_busy_top import Proc

LOW = {'cpu': 10.0, 'memory': 40.0, 'gpu': 3.0}


def settings(root, programs=None, text=None):
    options = {} if programs is None else {'heavyPrograms': programs}
    body = text if text is not None else json.dumps({'pluginConfigs': {'coordinator@sinter-mods': {'options': options}}})
    (root / 'settings.json').write_text(body, encoding='utf-8')


def busy(root, running=(), load=LOW, as_json=False, tables=({}, {}), seconds=1.0, headroom=(None, None)):
    shots, ticks = iter(tables), iter((0.0, seconds))
    return sessions.run_busy({'CLAUDE_CONFIG_DIR': str(root)}, as_json, processes=lambda: list(running),
                             load=lambda: dict(load), machine=lambda: ([], None),
                             processes_top=lambda: next(shots, {}), clock=lambda: next(ticks, seconds),
                             headroom=lambda: headroom)


def test_a_heavy_program_running_is_busy_and_named(tmp_path, capsys):
    settings(tmp_path, 'Blender, Resolve-*')
    assert busy(tmp_path, running=['explorer', 'Resolve-Studio']) == sessions.MACHINE_BUSY == 75
    assert capsys.readouterr().out == ('Busy: Resolve-Studio runs. Hold costly work (a full build, a whole test suite, '
                                       'a render, a large download): do lighter work, tell the user once.\n')


def test_free_when_nothing_heavy_runs_and_the_load_is_low(tmp_path, capsys):
    settings(tmp_path, 'blender')
    assert busy(tmp_path, running=['explorer', 'BlenderLauncher']) == 0
    assert capsys.readouterr().out == 'Free: CPU 10%, memory 40%, GPU 3%.\n'


def test_only_memory_at_its_limit_is_busy_cpu_and_gpu_load_never(tmp_path, capsys):
    settings(tmp_path)
    assert busy(tmp_path, load={'cpu': 85.0, 'memory': 95.0, 'gpu': 85.0}) == sessions.MACHINE_BUSY
    assert capsys.readouterr().out.startswith('Busy: memory at 95%. Hold costly work')
    assert busy(tmp_path, load={'cpu': 100.0, 'memory': 94.9, 'gpu': 100.0}) == 0


def test_no_heavy_programs_named_reads_no_process_list(tmp_path):
    settings(tmp_path)

    def refused():
        raise AssertionError('the process list was read')

    assert sessions.run_busy({'CLAUDE_CONFIG_DIR': str(tmp_path)}, False, processes=refused,
                             load=lambda: dict(LOW), machine=lambda: ([], None), processes_top=dict) == 0


def test_a_process_list_that_comes_too_late_is_busy_never_free(tmp_path, capsys, monkeypatch):
    settings(tmp_path, 'blender')

    def late(*args, **given):
        raise subprocess.TimeoutExpired('tasklist', 15)

    monkeypatch.setattr(sessions_busy, 'snapshot', dict)  # the system call failed: the slow program is asked
    monkeypatch.setattr(sessions_busy.subprocess, 'run', late)
    for as_json in (False, True):
        assert sessions.run_busy({'CLAUDE_CONFIG_DIR': str(tmp_path)}, as_json, load=lambda: dict(LOW),
                                 machine=lambda: ([], None), headroom=lambda: (None, None)) == sessions.MACHINE_BUSY
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f'Busy: {sessions_busy.LATE_LIST} runs.')
    assert json.loads(out[-1])['running'] == [sessions_busy.LATE_LIST]  # what the test runner holds on


def test_json_starts_no_program_for_what_no_caller_reads(tmp_path, capsys, monkeypatch):
    """j964: strays, handles and the GPU cost PowerShell and nvidia-smi at every test the runner starts."""
    settings(tmp_path, 'blender')
    monkeypatch.setattr(sessions_busy, '_gpu_load', lambda: pytest.fail('the GPU was asked'))
    sessions.run_busy({'CLAUDE_CONFIG_DIR': str(tmp_path)}, True, processes=lambda: [], processes_top=dict,
                      machine=lambda: pytest.fail('strays were looked for'), headroom=lambda: (None, None))
    found = json.loads(capsys.readouterr().out)
    assert found['gpu'] is None and not {'strays', 'handles'} & set(found)


def test_unreadable_settings_or_load_unknown_still_answer(tmp_path, capsys):
    settings(tmp_path, text='{not json')
    assert busy(tmp_path, load={'cpu': None, 'memory': None, 'gpu': None}) == 0
    assert capsys.readouterr().out == 'Free: load unknown.\n'
    assert busy(tmp_path / 'none', load={'cpu': 20.0, 'memory': None, 'gpu': None}) == 0
    assert capsys.readouterr().out == 'Free: CPU 20%.\n'


def test_json_says_why(tmp_path, capsys):
    settings(tmp_path, 'blender')
    assert busy(tmp_path, running=['blender'], load={'cpu': 91.0, 'memory': 40.0, 'gpu': None}, as_json=True,
                headroom=(6.5, 12.0)) == 75
    assert json.loads(capsys.readouterr().out) == {
        'busy': True, 'running': ['blender'], 'cpu': 91.0, 'memory': 40.0, 'gpu': None,
        'reasons': ['blender runs'], 'top': [],
        'avail_gib': 6.5, 'commit_avail_gib': 12.0, 'busy_at': sessions_busy.BUSY_AT,
        'disks': []}


@pytest.mark.real_machine_readers
@pytest.mark.parametrize('total, free, held', [(2000, 49, True), (2000, 51, False), (200, 19, True), (200, 21, False)])
def test_a_low_disk_holds_heavy_work_at_fifty_gib_or_a_tenth_of_a_small_one(tmp_path, capsys, total, free, held):
    settings(tmp_path)
    space = SimpleNamespace(total=total * sessions_busy.GIB, free=free * sessions_busy.GIB)
    code = sessions.run_busy({'CLAUDE_CONFIG_DIR': str(tmp_path)}, load=lambda: dict(LOW), machine=lambda: ([], None),
                             processes_top=dict, disks=lambda env: sessions_busy.disk_rows(env, lambda path: space))
    out = capsys.readouterr().out
    assert code == (sessions.MACHINE_BUSY if held else 0)
    assert (f'has {free} GiB free' in out and 'sessions.py worktrees' in out) is held
    assert sessions.run_busy({'CLAUDE_CONFIG_DIR': str(tmp_path)}, ignore_disk=True, load=lambda: dict(LOW),
                             machine=lambda: ([], None), processes_top=dict, disks=lambda env: [{'low': True}]) == 0


@pytest.mark.real_machine_readers
def test_a_disk_that_cannot_be_read_never_holds_work(tmp_path):
    def unreadable(path):
        raise OSError('no such volume')
    assert sessions_busy.disk_rows({'CLAUDE_CONFIG_DIR': str(tmp_path)}, unreadable) == []


def test_json_memory_unknown_is_null_and_the_exit_is_unchanged(tmp_path, capsys):
    # the test runner decides on GiB from these; every other caller keeps the exit as before
    settings(tmp_path)
    assert busy(tmp_path, load={'cpu': 10.0, 'memory': 96.0, 'gpu': None}, as_json=True) == 75
    found = json.loads(capsys.readouterr().out)
    assert found['avail_gib'] is None and found['commit_avail_gib'] is None and found['busy'] is True
    assert busy(tmp_path, load=LOW, headroom=(1.0, 1.0)) == 0  # GiB never make it busy


def test_this_machine_reads_its_own_load_and_processes():
    load = sessions.machine_load()
    assert set(load) == {'cpu', 'memory', 'gpu'}
    assert all(value is None or 0 <= value <= 100 for value in load.values())
    running = sessions.running_programs()
    assert running is None or (running and all(isinstance(name, str) and not name.lower().endswith('.exe')
                                               for name in running))


# -- j360: macOS has no /proc; its load comes from top and memory_pressure (formats as macOS prints them;
# unverified on a Mac until run there)

TOP = """Processes: 512 total, 3 running, 509 sleeping, 2489 threads
2026/10/20 21:00:00
Load Avg: 2.10, 2.30, 2.40
CPU usage: 4.10% user, 3.20% sys, 92.70% idle
SharedLibs: 500M resident, 80M data, 40M linkedit.
Processes: 512 total, 3 running, 509 sleeping, 2489 threads
2026/10/20 21:00:01
Load Avg: 2.10, 2.30, 2.40
CPU usage: 61.50% user, 26.25% sys, 12.25% idle
"""
PRESSURE = """The system has 17179869184 (1048576 pages with a page size of 16384).

Stats:
Pages free: 20480
Pages purgeable: 1024

System-wide memory free percentage: 7%
"""


def test_macos_cpu_is_the_last_top_samples_use():
    # top's first sample counts from boot; the second covers the interval.
    assert sessions.darwin_cpu(TOP) == 87.8
    assert sessions.darwin_cpu('nothing here') is None


def test_macos_memory_is_what_memory_pressure_does_not_call_free():
    assert sessions.darwin_memory(PRESSURE) == 93.0
    assert sessions.darwin_memory('Stats:\nPages free: 1\n') is None


def test_macos_load_runs_top_and_memory_pressure():
    runs = []

    def run(command, **options):
        runs.append(command[0])
        return type('Done', (), {'returncode': 0, 'stdout': TOP if command[0] == 'top' else PRESSURE})()

    assert sessions.darwin_load(run=run) == (87.8, 93.0)
    assert runs == ['top', 'memory_pressure']


def test_macos_load_unreadable_is_unknown():
    def run(command, **options):
        raise FileNotFoundError(command[0])

    assert sessions.darwin_load(run=run) == (None, None)


# Review C-F19: Linux `ps -o comm=` cuts a name at 15 characters; a longer exact name still matches it there.
def test_a_long_heavy_name_matches_its_cut_name_where_ps_cuts_it(tmp_path, monkeypatch):
    settings(tmp_path, 'UnrealEditor-Cmd')
    monkeypatch.setattr(sessions_busy, 'NAMES_CUT', True)
    assert busy(tmp_path, running=['UnrealEditor-Cm']) == sessions.MACHINE_BUSY
    assert busy(tmp_path, running=['UnrealEditor-C']) == 0  # under 15: not cut, so not this program
    monkeypatch.setattr(sessions_busy, 'NAMES_CUT', False)
    assert busy(tmp_path, running=['UnrealEditor-Cm']) == 0  # tasklist cuts nothing


# -- j272: VRAM and RAM readers for local-model scheduling. `real_machine_readers` switches the conftest stub off; every
# test here injects its fake, so none touches the machine.

@pytest.mark.real_machine_readers
def test_free_vram_parses_nvidia_smi():
    seen = []

    def run(command, **options):
        seen.append((command, options))
        return type('Done', (), {'returncode': 0, 'stdout': '24564, 1362\n'})()

    free = sessions_busy.free_vram_gb(run=run, which=lambda name: '/bin/nvidia-smi')
    assert free is not None and abs(free - 22.6) < 0.1
    assert '--query-gpu=memory.total,memory.used' in seen[0][0]
    assert seen[0][1]['timeout'] > 0


@pytest.mark.real_machine_readers
def test_free_vram_takes_the_gpu_with_most_free():
    def run(command, **options):
        return type('Done', (), {'returncode': 0, 'stdout': '8192, 8000\n24564, 1362\n'})()

    free = sessions_busy.free_vram_gb(run=run, which=lambda name: 'nvidia-smi')
    assert free is not None and abs(free - 22.6) < 0.1


@pytest.mark.real_machine_readers
def test_free_vram_none_without_tool():
    assert sessions_busy.free_vram_gb(run=None, which=lambda name: None) is None

    def broken(command, **options):
        raise OSError('gone')

    assert sessions_busy.free_vram_gb(run=broken, which=lambda name: 'nvidia-smi') is None

    def junk(command, **options):
        return type('Done', (), {'returncode': 0, 'stdout': 'N/A, N/A\n'})()

    assert sessions_busy.free_vram_gb(run=junk, which=lambda name: 'nvidia-smi') is None


@pytest.mark.real_machine_readers
def test_available_ram_linux_meminfo():
    text = 'MemTotal: 33554432 kB\nMemFree: 1 kB\nMemAvailable: 16777216 kB\n'
    assert sessions_busy.available_ram_gb(platform='linux', source=lambda: text) == 16.0
    swapped = text + 'SwapFree: 2097152 kB\n'
    assert sessions_busy.available_ram_gb(platform='linux', source=lambda: swapped) == 18.0
    assert sessions_busy.available_ram_gb(platform='linux', source=lambda: 'nothing') is None


@pytest.mark.real_machine_readers
def test_available_ram_windows_uses_commit():
    # ramGb is the commit delta: free commit (ullAvailPageFile), not free physical memory.
    status = type('Status', (), {'free': 2 * 1024 ** 3, 'page_free': 20 * 1024 ** 3})()
    assert sessions_busy.available_ram_gb(platform='win32', source=lambda: status) == 20.0
    assert sessions_busy.available_ram_gb(platform='win32', source=lambda: None) is None


@pytest.mark.real_machine_readers
def test_memory_headroom_windows_is_available_physical_and_page_file():
    status = type('Status', (), {'free': 6 * 1024 ** 3, 'page_free': 12 * 1024 ** 3})()
    assert sessions_busy.memory_headroom(platform='win32', source=lambda: status) == (6.0, 12.0)
    assert sessions_busy.memory_headroom(platform='win32', source=lambda: None) == (None, None)


@pytest.mark.real_machine_readers
def test_memory_headroom_linux_commit_counts_under_strict_overcommit_only():
    text = 'MemAvailable: 8388608 kB\nCommitLimit: 20971520 kB\nCommitted_AS: 16777216 kB\n'
    assert sessions_busy.memory_headroom(platform='linux', source=lambda: (text, '2\n')) == (8.0, 4.0)
    assert sessions_busy.memory_headroom(platform='linux', source=lambda: (text, '0\n')) == (8.0, None)
    assert sessions_busy.memory_headroom(platform='linux', source=lambda: ('x', '2')) == (None, None)
    assert sessions_busy.memory_headroom(platform='darwin', source=lambda: 'x') == (None, None)


@pytest.mark.real_machine_readers
def test_available_ram_macos_vm_stat_free_plus_inactive():
    text = ('Mach Virtual Memory Statistics: (page size of 16384 bytes)\n'
            'Pages free:                               65536.\n'
            'Pages active:                            100000.\n'
            'Pages inactive:                           65536.\n')
    assert sessions_busy.available_ram_gb(platform='darwin', source=lambda: text) == 2.0


@pytest.mark.real_machine_readers
def test_available_ram_unreadable_source_is_none():
    def boom():
        raise OSError('no')

    assert sessions_busy.available_ram_gb(platform='linux', source=boom) is None
    assert sessions_busy.available_ram_gb(platform='plan9', source=lambda: 'x') is None


def test_the_stubs_refuse_the_real_readers_by_default():
    for reader in (sessions_busy.free_vram_gb, sessions_busy.available_ram_gb, sessions_busy.gpu_cards,
                   sessions_busy.memory_headroom):
        with pytest.raises(AssertionError, match='test touched the real'):
            reader()


@pytest.mark.real_machine_readers
def test_free_vram_skips_an_unreadable_gpu_row():
    """Ledger T1-M4: one GPU answering N/A no longer hides the others: its row is skipped."""
    def run(command, **options):
        return type('Done', (), {'returncode': 0, 'stdout': 'N/A, N/A\n24564, 1362\n'})()

    free = sessions_busy.free_vram_gb(run=run, which=lambda name: 'nvidia-smi')
    assert free is not None and abs(free - 22.6) < 0.1


def _smi(stdout, code=0):
    return lambda command, **options: type('Done', (), {'returncode': code, 'stdout': stdout})()


@pytest.mark.real_machine_readers
def test_gpu_cards_reads_total_and_used_per_card():
    """j374 D1: (total GiB, used GiB) per NVIDIA card, from free_vram_gb's nvidia-smi query."""
    seen = []

    def run(command, **options):
        seen.append(command)
        return _smi('24564, 565\n')(command, **options)

    assert sessions_busy.gpu_cards(run=run, which=lambda name: 'nvidia-smi') == [(23.99, 0.55)]
    assert '--query-gpu=memory.total,memory.used' in seen[0]
    assert sessions_busy.gpu_cards(run=_smi('8192, 100\n24564, 565\n'), which=lambda name: 'nvidia-smi') == [
        (8.0, 0.1), (23.99, 0.55)]


@pytest.mark.real_machine_readers
def test_gpu_cards_none_when_any_card_cannot_be_read():
    """A fit sizes against every card: one row answering N/A, no tool or a failing tool -> None; no rows -> []."""
    def which(name):
        return 'nvidia-smi'

    assert sessions_busy.gpu_cards(run=_smi('N/A, N/A\n24564, 565\n'), which=which) is None
    assert sessions_busy.gpu_cards(run=_smi('24564, 565\n', code=9), which=which) is None
    assert sessions_busy.gpu_cards(run=_smi(''), which=which) == []
    assert sessions_busy.gpu_cards(run=_smi('x'), which=lambda name: None) is None


CPUS = os.cpu_count() or 1


def tables():
    """One second apart: two pythons (one of them new), a scanner, a reused pid, and this test's own process."""
    cpu = CPUS / 100  # CPU seconds in one second that make 1% of the machine
    before = {(5, 1): Proc('python', 1.0, 100.0), (7, 1): Proc('MsMpEng', 10.0, 300.0),
              (9, 1): Proc('old', 500.0, 1.0), (os.getpid(), 1): Proc('me', 0.0, 1.0)}
    after = {(5, 1): Proc('python', 1.0 + 30 * cpu, 100.0), (6, 2): Proc('python', 8 * cpu, 60.0),
             (7, 1): Proc('MsMpEng', 10.0 + 22 * cpu, 300.0), (9, 2): Proc('node', 9 * cpu, 40.0),
             (os.getpid(), 1): Proc('me', 50.0 * cpu, 1.0)}
    return before, after


def test_busy_memory_names_by_memory(tmp_path, capsys):
    before, after = tables()
    after[7, 1] = Proc('MsMpEng', 10.0, 2048.0)
    assert busy(tmp_path, load={'cpu': 10.0, 'memory': 96.0, 'gpu': None}, tables=(before, after)) == 75
    assert capsys.readouterr().out.splitlines()[1].startswith('Using it: MsMpEng (2.0 GB), python x2 (0.2 GB)')


def test_busy_json_has_top(tmp_path, capsys):
    busy(tmp_path, load={'cpu': 91.0, 'memory': 10.0, 'gpu': None}, tables=tables(), as_json=True)
    first = json.loads(capsys.readouterr().out)['top'][0]
    assert (first['name'], first['count'], first['cpu']) == ('python', 2, 38.0)


def test_free_machine_prints_no_using_line(tmp_path, capsys):
    assert busy(tmp_path, tables=tables()) == 0
    assert 'Using it' not in capsys.readouterr().out


def test_busy_stands_when_the_snapshot_fails(tmp_path, capsys, monkeypatch):
    def broken():
        raise OSError('no process table')

    monkeypatch.setattr(sessions_busy_top.sys, 'platform', 'win32')
    monkeypatch.setattr(sessions_busy_top, '_windows', broken)
    assert sessions_busy_top.snapshot() == {}
    assert busy(tmp_path, load={'cpu': 91.0, 'memory': 96.0, 'gpu': None}) == 75
    assert 'Using it' not in capsys.readouterr().out


def test_linux_and_mac_rows_are_read():
    stat = '42 (my tool) S 1 1 1 0 -1 0 0 0 0 0 250 50 0 0 20 0 1 0 9999 0 0'
    assert sessions_busy_top.linux_row(stat, '100 512 0', 100, 4096) == ('9999', Proc('my tool', 3.0, 2.0))
    text = '  42 Mon Dec 14 09:00:00 2026   1:02.50 2048 /usr/local/bin/python3\njunk\n'
    assert sessions_busy_top.darwin_table(text) == {(42, 'Mon Dec 14 09:00:00 2026'): Proc('python3', 62.5, 2.0)}


@pytest.mark.skipif(sys.platform not in ('win32', 'linux', 'darwin'), reason='no process table reader')
@pytest.mark.real_machine_readers
def test_snapshot_sees_this_process():
    mine = [proc for (pid, _), proc in sessions_busy_top.snapshot().items() if pid == os.getpid()]
    assert len(mine) == 1 and mine[0].name and mine[0].memory_mb > 1
