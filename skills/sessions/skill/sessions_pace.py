"""Pace scaling (j440, j497): with the day's pace on, the places at once follow the forward pace across the counted
accounts: the allowance still left in each window spread over the work time to its reset, against the even pace (spec
docs/2026-10-22-pace-across-accounts-design.md D2, D3). The week shown is the side bar's (`pace()`, `combinedPace()` in
mods/coordinator/dashboard/app.ts, usage accounts design D5): a shared case table (tests/pace_cases.json) holds the
two copies to one answer. Part of sessions.py, one module per area (j207).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from sessions_accounts import Account, accounts_path, active, in_use, load as load_accounts, Registry
from sessions_base import _parse_moment, FORWARD_MIN_HOURS, PACE_EXTRA_MAX
from sessions_coordination import _budget, Coordinator, Day
from sessions_files import project_usage

WEEK = timedelta(days=7)
DAY_SECONDS = 86400


@dataclasses.dataclass(frozen=True)
class ForwardPace:
    rate: float  # allowance (sizes) per work day the windows can still spend before their resets
    even: float  # allowance per work day at an even pace

    @property
    def rho(self) -> float:
        return self.rate / self.even


@dataclasses.dataclass(frozen=True)
class WeekPace:
    used: float  # percent of the week used
    gone: int | None  # where an even pace stands by now, percent; None with no reset time


def _round(value: float) -> int:
    """Math.round: halves up, as the side bar rounds."""
    return math.floor(value + 0.5)


def weekday_seconds(start: datetime, end: datetime) -> float:
    """Monday-Friday time between two instants, by local day (the side bar's `weekdayMs`)."""
    total = 0.0
    moment = start.astimezone()
    end = end.astimezone()
    while moment < end:
        midnight = (moment.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).astimezone()
        upto = min(end, midnight)
        if moment.weekday() < 5:
            total += (upto - moment).total_seconds()
        moment = upto
    return total


def week_length(week_days: int) -> int:
    """The work week in days: five when the budget says so, else seven (budget off paces on seven)."""
    return 5 if week_days == 5 else 7


def work_days(start: datetime, end: datetime, week_days: int) -> float:
    """Work time between two instants in days: weekday time on a five-day week, else the wall clock."""
    if end <= start:
        return 0.0
    seconds = weekday_seconds(start, end) if week_days == 5 else (end - start).total_seconds()
    return seconds / DAY_SECONDS


def window_pace(seven_day: dict | None, now: datetime, week_days: int) -> WeekPace | None:
    """One seven-day window's use against the share of it gone; a five-day week counts weekday time only."""
    if not seven_day or not isinstance(seven_day.get('percentUsed'), (int, float)):
        return None
    used = float(seven_day['percentUsed'])
    reset = _parse_moment(seven_day.get('resetsAt'))
    if reset is None:
        return WeekPace(used, None)
    start = reset - WEEK
    days = week_length(week_days)
    spent = work_days(start, min(now, reset), week_days) * DAY_SECONDS
    return WeekPace(used, _round(min(100.0, max(0.0, spent / (days * DAY_SECONDS) * 100))))


def current_week(account: Account, now: datetime) -> dict | None:
    """The account's current window: a reset already past moves on by whole weeks, nothing used in it yet."""
    week = account.seven_day
    if not week:
        return None
    reset = _parse_moment(week.get('resetsAt'))
    if reset is None or reset > now:
        return week
    weeks = (now - reset) // WEEK + 1
    return {'percentUsed': 0, 'resetsAt': (reset + weeks * WEEK).isoformat()}


def counted_accounts(accounts: Sequence[Account], now: datetime) -> list[Account]:
    return [account for account in accounts
            if active(account, now) and account.size is not None and account.size > 0 and account.seven_day]


def chosen_window(registry: Registry, newest: dict | None, now: datetime) -> dict | None:
    """The one window the week is read from when fewer than two accounts count: the one active tracked account's,
    else the newest reading's."""
    live = [account for account in registry.tracked if active(account, now)]
    if len(live) == 1:
        return current_week(live[0], now)
    return (newest or {}).get('sevenDay')


def week_pace(registry: Registry, newest: dict | None, now: datetime, week_days: int) -> WeekPace | None:
    """The week the board shows (D5, D8): two or more tracked accounts counted, sizes weigh them; one tracked and
    active, its own; else the newest reading's."""
    counted = counted_accounts(registry.tracked, now)
    if len(counted) >= 2:
        paces = [(account.size or 0.0, window_pace(current_week(account, now), now, week_days)) for account in counted]
        total = sum(size for size, _ in paces)
        used = sum(size * (pace.used if pace else 0.0) for size, pace in paces) / total
        gones = [pace.gone for _, pace in paces if pace is not None and pace.gone is not None]
        if len(gones) < len(paces):
            return WeekPace(used, None)
        return WeekPace(used, _round(sum(size * gone for (size, _), gone in zip(paces, gones)) / total))
    return window_pace(chosen_window(registry, newest, now), now, week_days)


def _window_rate(size: float, window: dict | None, now: datetime, week_days: int, capped: bool) -> float | None:
    """What a window can spend per work day before it resets: what is left over the time to the reset (at least
    FORWARD_MIN_HOURS); capped at its even share when the user cannot spend the surplus without switching (D2)."""
    if not window or not isinstance(window.get('percentUsed'), (int, float)):
        return None
    reset = _parse_moment(window.get('resetsAt'))
    if reset is None:
        return None
    left = size * (100 - min(100.0, max(0.0, float(window['percentUsed'])))) / 100
    rate = left / max(work_days(now, reset, week_days), FORWARD_MIN_HOURS / 24)
    return min(rate, size / week_length(week_days)) if capped else rate


def pool_pace(accounts: Sequence[Account], using: Account | None, now: datetime, week_days: int) -> ForwardPace | None:
    """D2: the counted accounts' rates added, each but the one in use capped at its even; None when any lacks a
    reset time or a reading."""
    rate = even = 0.0
    for account in accounts:
        size = account.size or 0.0
        one = _window_rate(size, current_week(account, now), now, week_days,
                           using is None or account.anchor != using.anchor)
        if one is None:
            return None
        rate += one
        even += size / week_length(week_days)
    return ForwardPace(rate, even) if even > 0 else None


def forward_pace(registry: Registry, newest: dict | None, now: datetime, week_days: int) -> ForwardPace | None:
    """The forward pace the places follow: the pool of two or more counted accounts, else the one window the week is
    read from as a size-1 account in use (D1)."""
    counted = counted_accounts(registry.tracked, now)
    if len(counted) >= 2:
        return pool_pace(counted, in_use(registry, now), now, week_days)
    rate = _window_rate(1.0, chosen_window(registry, newest, now), now, week_days, False)
    return None if rate is None else ForwardPace(rate, 1 / week_length(week_days))


def paced(base: int, forward: ForwardPace | None) -> int:
    """The places at once the forward pace allows: the day's number scaled by it, rounded half up, at most
    PACE_EXTRA_MAX more, never under one."""
    if forward is None:
        return base
    return max(1, min(base + PACE_EXTRA_MAX, _round(base * forward.rho)))


def places_now(day: Day, coordinator: Coordinator, project: Path, now: datetime,
               env: Mapping[str, str] | None = None) -> tuple[int, str | None]:
    """The day's places at once now, and why when the pace moved it: `day.at_once` while the pace is off."""
    if not day.pace:
        return day.at_once, None
    ledger = _budget(coordinator.data.get('budget'))
    pace = forward_pace(load_accounts(accounts_path(env)), project_usage(project), now, ledger.week_days)
    places = paced(day.at_once, pace)
    if pace is None:
        return places, 'pace on, no week reading yet'
    sign = f' + {places - day.at_once}' if places > day.at_once else f' - {day.at_once - places}' if places < day.at_once else ''
    return places, f'{day.at_once}{sign}: pace {_round(pace.rho * 100)}% of even until the resets'
