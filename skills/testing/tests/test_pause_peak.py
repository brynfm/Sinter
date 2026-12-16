"""j287: a pause leaves a `paused` record line (unit, reason, load reading); a run line carries peak_rss_bytes."""
import subprocess
import sys

import pytest

import testing_peak
from test_run import project, run_lines, script  # noqa: F401  (the fixture)


def busy_json_stub(tmp_path, reading: str):
    """A sessions.py whose `busy --json` prints `reading` (the runner asks only that); `busy` exits 75."""
    stub = tmp_path / 'claude' / 'skills' / 'sessions' / 'sessions.py'
    stub.parent.mkdir(parents=True, exist_ok=True)
    stub.write_text("import sys\n"
                    "if sys.argv[1:] == ['busy', '--json']:\n"
                    f"    print({reading!r})\n"
                    "    sys.exit(0)\n"
                    "if sys.argv[1:] == ['busy']:\n"
                    "    print('BUSY stub: cpu 99%')\n"
                    "    sys.exit(75)\n")


def test_a_busy_full_tier_records_a_paused_line_with_the_load(project, tmp_path):
    busy_json_stub(tmp_path, '{"busy": true, "reasons": ["BUSY stub"], "cpu": 97.5, "memory": 80.0}')
    assert project.run('--full').code == 75
    [line] = project.lines()
    assert line['kind'] == 'paused' and line['unit'] == 'full'
    assert 'BUSY stub' in line['reason']
    assert line['load'] == {'busy': True, 'reasons': ['BUSY stub'], 'cpu': 97.5, 'memory': 80.0}
    assert line['time'] and 'who' in line


def test_a_pause_without_a_sessions_skill_records_an_empty_load(project):
    project.repo.write('a/x.py', 'changed\n')
    project.repo.write('b/y.py', 'changed\n')
    project.repo.write('a/t.py', "import sys\nsys.exit(75)\n")
    assert project.run('--target', 'a').code == 75
    [line] = project.lines()
    assert line['kind'] == 'paused' and line['unit'] == 'a' and line['load'] == {}


def test_a_paused_fresh_run_marks_its_finished_targets_fresh(project):
    """W0-m1: a `--fresh` run that pauses keeps `fresh` on the run lines of the targets it finished."""
    project.repo.write('a/x.py', 'changed\n')
    project.repo.write('b/t.py', script('b', code=75))
    assert project.run('--since', 'HEAD', '--fresh').code == 75
    [line] = run_lines(project)
    assert line['target'] == 'a' and line['passed'] is True and line['fresh'] is True, line
    assert project.lines()[-1]['kind'] == 'paused'


def test_a_no_record_pause_writes_nothing(project, tmp_path):
    busy_json_stub(tmp_path, '{"busy": true}')
    assert project.run('--full', '--no-record').code == 75
    assert project.lines() == []


def test_a_run_line_has_the_peak_field_known_or_absent_without_error(project):
    project.repo.write('a/x.py', 'changed\n')
    assert project.run('--since', 'HEAD').code == 0
    [line] = run_lines(project)
    assert 'peak_rss_bytes' in line
    peak = line['peak_rss_bytes']
    assert peak is None or (isinstance(peak, int) and peak > 0)
    if sys.platform != 'win32' or testing_peak.psutil is not None:
        assert peak is not None  # this platform gives it


@pytest.mark.skipif(sys.platform != 'win32', reason='the Windows branch')
def test_without_psutil_windows_records_no_peak_and_still_waits(monkeypatch):
    monkeypatch.setattr(testing_peak, 'psutil', None)
    proc = subprocess.Popen([sys.executable, '-c', 'import sys; sys.exit(3)'])
    assert testing_peak.wait_with_peak(proc, 30) == (3, None)


def test_a_wait_past_the_timeout_still_raises(monkeypatch):
    proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            testing_peak.wait_with_peak(proc, 0.3)
    finally:
        proc.kill()
        proc.wait()
