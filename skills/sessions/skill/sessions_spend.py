"""Spend order (j497, spec docs/2026-10-22-pace-across-accounts-design.md D5): which tracked account to be on, the
switch advice that names it, and the account next after it. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
from datetime import datetime

from sessions_accounts import _day_time, Account, account_label, in_use, Registry
from sessions_base import _parse_moment, LIMIT_PERCENT, SWITCH_WORTH_DAYS
from sessions_pace import counted_accounts, current_week, week_length, work_days


@dataclasses.dataclass(frozen=True)
class Advice:
    kind: str  # 'switch': be on this account now; 'next': the one after the target is used up
    text: str


def _window(account: Account, now: datetime) -> tuple[float, datetime] | None:
    """The current window's percent used and reset; None when unread or with no reset time."""
    week = current_week(account, now)
    if not week or not isinstance(week.get('percentUsed'), (int, float)):
        return None
    reset = _parse_moment(week.get('resetsAt'))
    return None if reset is None else (min(100.0, max(0.0, float(week['percentUsed']))), reset)


def _worth(account: Account, used: float, reset: datetime, even: float, now: datetime, week_days: int) -> bool:
    """D5: its allowance left in days of even pace across the counted accounts (`even` a day's), at most the work
    days to its reset, reaches SWITCH_WORTH_DAYS; never unsized. Not the pool's forward rate: that holds the in-use
    account's own, which falls as it is spent, and the advice flapped (final review 2026-10-22)."""
    if even <= 0 or not account.size:
        return False
    left = account.size * (100 - used) / 100
    return min(left / even, work_days(now, reset, week_days)) >= SWITCH_WORTH_DAYS


def spend_advice(registry: Registry, now: datetime, week_days: int) -> dict[int, Advice]:
    """D5 by anchor: `switch` on the target when it is not the account in use, `next` on the candidate after it.
    Candidates: tracked accounts whose current window is under LIMIT_PERCENT, idle or unsized ones too. The target
    is the one in use while a candidate, unless a worth candidate resets before it; once it is used up, the
    candidate resetting first. None with fewer than two tracked, none in use, or the one in use unsized or unread."""
    tracked = registry.tracked
    using = in_use(registry, now)
    own = None if using is None else _window(using, now)
    if len(tracked) < 2 or using is None or not using.size or own is None:
        return {}
    candidates: list[tuple[datetime, float, Account]] = []  # (reset, used, account), soonest reset first
    for account in tracked:
        window = _window(account, now)
        if window is not None and window[0] < LIMIT_PERCENT:
            candidates.append((window[1], window[0], account))
    candidates.sort(key=lambda item: (item[0], item[2].anchor))
    even = sum(account.size or 0.0 for account in counted_accounts(tracked, now)) / week_length(week_days)
    if own[0] < LIMIT_PERCENT:
        sooner = [account for reset, used, account in candidates
                  if reset < own[1] and _worth(account, used, reset, even, now, week_days)]
        target = sooner[0] if sooner else using
    elif candidates:
        target = candidates[0][2]
    else:
        return {}
    advice: dict[int, Advice] = {}
    if target.anchor != using.anchor:
        reset, used, _ = next(item for item in candidates if item[2].anchor == target.anchor)
        reason = (f'it resets first ({_day_time(reset)}) with {round(100 - used)}% left' if own[0] < LIMIT_PERCENT
                  else f'{account_label(using)} is used up until {_day_time(own[1])}')
        advice[target.anchor] = Advice('switch', f'switch to {account_label(target)}: {reason}')
    following = next((account for _, _, account in candidates if account.anchor != target.anchor), None)
    if following is not None:
        advice[following.anchor] = Advice('next', f'next, once {account_label(target)} is used up')
    return advice
