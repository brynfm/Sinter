"""The day's test machine time against a figure per kind of day (map key `day_budget`): a warning in `status`, never a
cap. Time = wall minutes of the UTC day with parallel targets counted once, from the project's run records and behind's.
Kind = how many distinct jobs landed with a job-run line that day: below `building_from_jobs` quiet, from
`heavy_from_jobs` heavy, else building. Figures are targets, not the measured median."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

KEYS = frozenset({'quiet', 'building', 'heavy', 'building_from_jobs', 'heavy_from_jobs'})


@dataclass(frozen=True)
class DayBudget:
    quiet: float             # wall minutes
    building: float
    heavy: float
    building_from_jobs: int  # distinct jobs landed that day
    heavy_from_jobs: int


def parse(data: Mapping[str, Any]) -> DayBudget | None:
    """The map's `day_budget` (absent: none); raises testing.ConfigError with the reason."""
    import testing  # noqa: PLC0415  testing.py is the running module: no import cycle at load
    if 'day_budget' not in data:
        return None
    raw = testing._check_keys(data['day_budget'], KEYS, 'day_budget')
    missing = sorted(KEYS - set(raw))
    if missing:
        raise testing._fail('day_budget', f'missing {", ".join(missing)}')
    figures = [testing._positive(raw[key], f'day_budget.{key}') for key in ('quiet', 'building', 'heavy')]
    jobs = []
    for key in ('building_from_jobs', 'heavy_from_jobs'):
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise testing._fail(f'day_budget.{key}', 'must be a whole number, 1 or more')
        jobs.append(value)
    if not figures[0] <= figures[1] <= figures[2] or jobs[0] >= jobs[1]:
        raise testing._fail('day_budget', 'quiet <= building <= heavy, and building_from_jobs < heavy_from_jobs')
    return DayBudget(figures[0], figures[1], figures[2], jobs[0], jobs[1])


def _wall_minutes(intervals: Sequence[tuple[datetime, datetime]]) -> float:
    total, current = timedelta(), None
    for start, end in sorted(intervals):
        if current is None:
            current = [start, end]
        elif start <= current[1]:
            current[1] = max(current[1], end)
        else:
            total += current[1] - current[0]
            current = [start, end]
    if current is not None:
        total += current[1] - current[0]
    return total.total_seconds() / 60


def today(budget: DayBudget | None, records: Sequence[Mapping[str, Any]], now: datetime) -> dict[str, Any] | None:
    """{day, wall_minutes, jobs, kind, budget_minutes, over} for the UTC day of `now`; None without a budget. `records`
    = the project's run lines and behind's, together."""
    if budget is None:
        return None
    from testing_records import parse_time  # noqa: PLC0415
    day = now.strftime('%Y-%m-%d')
    spans, jobs = [], set()
    for record in records:
        moment = parse_time(record.get('time'))
        if moment is None or moment.strftime('%Y-%m-%d') != day:
            continue
        seconds = record.get('seconds')
        if record.get('kind') == 'job-run' and isinstance(record.get('job'), str) and record['job']:
            jobs.add(record['job'])
        elif (record.get('kind') == 'run' and isinstance(seconds, (int, float)) and math.isfinite(seconds)
              and seconds >= 0):
            spans.append((moment, moment + timedelta(seconds=seconds)))  # `time` is the run's start
    kind = 'heavy' if len(jobs) >= budget.heavy_from_jobs else 'building' if len(jobs) >= budget.building_from_jobs \
        else 'quiet'
    limit = getattr(budget, kind)
    minutes = round(_wall_minutes(spans), 1)
    return {'day': day, 'wall_minutes': minutes, 'jobs': len(jobs), 'kind': kind, 'budget_minutes': limit,
            'over': minutes > limit}


def line(found: Mapping[str, Any]) -> str:
    return (f'  today      {found["wall_minutes"]:g} min of {found["budget_minutes"]:g} ({found["kind"]} day, '
            f'{found["jobs"]} job{"" if found["jobs"] == 1 else "s"})')
