"""A fixed memory fault: its recorded peaks stop counting, nothing else does."""
import json

import testing_lanes
import testing_peak
import testing_peak_reset
import testing_records
from test_run import project  # noqa: F401  (fixture)

GIB = 1024 ** 3


def peak(gib, target='a', **more):
    return {'kind': 'run', 'target': target, 'passed': True, 'peak_rss_bytes': int(gib * GIB),
            'peak_scope': testing_peak.PEAK_SCOPE, **more}


def test_only_the_targets_high_peaks_from_before_the_last_reset_stop_counting():
    """Faults: normal peaks go too (the target falls back to the big standard share); a new high peak is hidden; another
    target loses its peaks; a mistaken reset cannot be taken back."""
    reset = {'kind': testing_peak_reset.KIND, 'target': 'a', 'above_bytes': 2 * GIB}
    normal, high, part = peak(1), peak(3), peak(3, files=['x'], passed=False)
    lines = [normal, high, part, peak(3, 'b'), reset, peak(3.5)]
    gone = {'peak_rss_bytes': None}  # the line stays: a pass is reused
    assert testing_peak_reset.counting(lines) == [normal, {**high, **gone}, {**part, **gone}, peak(3, 'b'), reset,
                                                  peak(3.5)]
    back = {**reset, 'above_bytes': 100 * GIB}
    assert testing_peak_reset.counting([*lines, back]) == [*lines, back]


def test_the_command_records_the_reset_and_a_run_sets_less_aside(project):  # noqa: F811
    """Faults: the line is written but no run reads it, or no behind pass, which joins the main record's lines by time;
    a wrong name is recorded as if it worked; so few runs are left that a failed run's high peak is ignored."""
    project.folder.mkdir(parents=True, exist_ok=True)
    runs = [peak(size) for size in (1, 1, 1, 1, 1, 3, 3)]
    (project.folder / 'runs.jsonl').write_text('\n'.join(map(json.dumps, runs)) + '\n', encoding='utf-8')
    assert project.repo.cli('forget-peaks', 'nobody', '--above', '2', '--why', 'fixed').code == 2
    result = project.repo.cli('forget-peaks', 'a', '--above', '2', '--why', 'fixed in abc1234')
    assert result.code == 0, result.out
    assert 'sets aside 4.50 GB -> 1.25 GB' in result.out or testing_peak.PEAK_SCOPE != 'tree', result.out
    [line] = [line for line in project.lines() if line['kind'] == testing_peak_reset.KIND]
    assert line['target'] == 'a' and line['why'] == 'fixed in abc1234' and line['above_bytes'] == 2 * GIB, line
    behind = testing_records.with_shared([], {testing_records.SHARED_ENV: str(project.folder)})
    for seen in (project.lines(), behind):
        counted = [run.get('peak_rss_bytes') for run in testing_lanes.own_peaks(None, seen) if run['kind'] == 'run']
        assert counted == [GIB] * 5 + [None] * 2
    few = project.repo.cli('forget-peaks', 'a', '--above', '0.5', '--why', 'fixed')
    assert few.code == 2 and '0 whole runs' in few.out + few.err, few
