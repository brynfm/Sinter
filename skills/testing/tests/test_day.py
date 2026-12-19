"""day_budget: the day's wall minutes against a figure per kind of day; a warning in status, never a cap."""
from datetime import datetime, timezone

import pytest

import testing
import testing_day
import testing_records

BUDGET = {'quiet': 60, 'building': 180, 'heavy': 360, 'building_from_jobs': 3, 'heavy_from_jobs': 16}
NOW = datetime(2026, 12, 18, 18, 0, tzinfo=timezone.utc)


def run(start, seconds, target='a'):
    return {'kind': 'run', 'time': f'2026-12-18T{start}Z', 'seconds': seconds, 'target': target}


def jobs(count):
    return [{'kind': 'job-run', 'job': f'j{n}', 'time': '2026-12-18T09:00:00Z'} for n in range(count)]


def test_parallel_targets_count_once_and_the_kind_follows_the_jobs_landed():
    budget = testing_day.parse({'day_budget': BUDGET})
    records = [run('08:00:00', 600), run('08:05:00', 600, 'b'), run('10:00:00', 300),  # 08:00-08:15 + 10:00-10:05
               run('11:00:00', 600), run('11:09:00', 60),  # a short run starting late in a long one: 11:00-11:10
               run('12:00:00', float('inf')), run('12:00:00', -5), {**run('12:00:00', 60), 'job': 'x'},
               {'kind': 'job-run', 'job': ['j9'], 'time': '2026-12-18T09:00:00Z'},  # bad lines: ignored
               {'kind': 'run', 'time': '2026-12-17T10:00:00Z', 'seconds': 9999}]  # yesterday: not counted
    found = testing_day.today(budget, [*records, *jobs(2)], NOW)
    assert (found['wall_minutes'], found['kind'], found['budget_minutes'], found['over']) == (31.0, 'quiet', 60, False)
    assert testing_day.today(budget, [*records, *jobs(3)], NOW)['kind'] == 'building'
    heavy = testing_day.today(budget, [run('00:00:00', 7200), *jobs(16)], NOW)
    assert (heavy['kind'], heavy['over']) == ('heavy', False)  # 120 min of 360
    over = testing_day.today(budget, [run('00:00:00', 4000), *jobs(1)], NOW)
    assert over['over'] is True and 'OVER DAY BUDGET' in testing_records._flag_texts({'over_day': True})[0]
    assert testing_day.today(None, records, NOW) is None


@pytest.mark.parametrize('bad', [{'quiet': 60}, {**BUDGET, 'quiet': 400}, {**BUDGET, 'heavy_from_jobs': 3},
                                 {**BUDGET, 'extra': 1}, {**BUDGET, 'building': 'x'}])
def test_a_bad_day_budget_is_a_map_error(bad):
    with pytest.raises(testing.ConfigError):
        testing_day.parse({'day_budget': bad})
