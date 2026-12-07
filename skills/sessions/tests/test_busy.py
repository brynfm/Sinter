"""Tests for `busy` (j208): is the machine free for costly work? A heavy program running (the coordinator mod's
`heavyPrograms` option), or CPU, memory or GPU loaded, says busy (exit 75)."""
import json

import pytest

import sessions
import sessions_busy

LOW = {'cpu': 10.0, 'memory': 40.0, 'gpu': 3.0}


def settings(root, programs=None, text=None):
    options = {} if programs is None else {'heavyPrograms': programs}
    body = text if text is not None else json.dumps({'pluginConfigs': {'coordinator@sinter-mods': {'options': options}}})
    (root / 'settings.json').write_text(body, encoding='utf-8')


def busy(root, running=(), load=LOW, as_json=False):
    return sessions.run_busy({'CLAUDE_CONFIG_DIR': str(root)}, as_json, processes=lambda: list(running),
                             load=lambda: dict(load), machine=lambda: ([], None))


def test_a_heavy_program_running_is_busy_and_named(tmp_path, capsys):
    settings(tmp_path, 'Blender, Resolve-*')
    assert busy(tmp_path, running=['explorer', 'Resolve-Studio']) == sessions.MACHINE_BUSY == 75
    assert capsys.readouterr().out == ('Busy: Resolve-Studio runs. Hold costly work (a full build, a whole test suite, '
                                       'a render, a large download): do lighter work, tell the user once.\n')


def test_free_when_nothing_heavy_runs_and_the_load_is_low(tmp_path, capsys):
    settings(tmp_path, 'blender')
    assert busy(tmp_path, running=['explorer', 'BlenderLauncher']) == 0
    assert capsys.readouterr().out == 'Free: CPU 10%, memory 40%, GPU 3%.\n'


def test_cpu_memory_or_gpu_at_their_limits_is_busy(tmp_path, capsys):
    settings(tmp_path)
    assert busy(tmp_path, load={'cpu': 85.0, 'memory': 95.0, 'gpu': 85.0}) == sessions.MACHINE_BUSY
    assert capsys.readouterr().out.startswith('Busy: CPU at 85%, memory at 95%, GPU at 85%. Hold costly work')
    assert busy(tmp_path, load={'cpu': 84.9, 'memory': 94.9, 'gpu': 84.9}) == 0


def test_no_heavy_programs_named_reads_no_process_list(tmp_path):
    settings(tmp_path)

    def refused():
        raise AssertionError('the process list was read')

    assert sessions.run_busy({'CLAUDE_CONFIG_DIR': str(tmp_path)}, False, processes=refused,
                             load=lambda: dict(LOW), machine=lambda: ([], None)) == 0


def test_unreadable_settings_or_load_unknown_still_answer(tmp_path, capsys):
    settings(tmp_path, text='{not json')
    assert busy(tmp_path, load={'cpu': None, 'memory': None, 'gpu': None}) == 0
    assert capsys.readouterr().out == 'Free: load unknown.\n'
    assert busy(tmp_path / 'none', load={'cpu': 20.0, 'memory': None, 'gpu': None}) == 0
    assert capsys.readouterr().out == 'Free: CPU 20%.\n'


def test_json_says_why(tmp_path, capsys):
    settings(tmp_path, 'blender')
    assert busy(tmp_path, running=['blender'], load={'cpu': 91.0, 'memory': 40.0, 'gpu': None}, as_json=True) == 75
    assert json.loads(capsys.readouterr().out) == {
        'busy': True, 'running': ['blender'], 'cpu': 91.0, 'memory': 40.0, 'gpu': None,
        'reasons': ['blender runs', 'CPU at 91%'], 'strays': [], 'handles': None}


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
    for reader in (sessions_busy.free_vram_gb, sessions_busy.available_ram_gb, sessions_busy.gpu_cards):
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
