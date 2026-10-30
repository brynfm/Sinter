"""Spend order and switch advice (j497, spec docs/2026-10-22-pace-across-accounts-design.md D5): which tracked
account to be on, and which comes next."""
from datetime import datetime, timedelta, timezone

from sessions_accounts import _day_time, Account, Registry
from sessions_base import LIMIT_PERCENT
from sessions_spend import Advice, spend_advice

NOW = datetime(2026, 10, 22, 20, 22, tzinfo=timezone.utc)  # the report (spec, Worked example)
GMAIL_RESET = datetime(2026, 10, 27, 18, tzinfo=timezone.utc)
ICLOUD_RESET = datetime(2026, 10, 29, 15, tzinfo=timezone.utc)
GMAIL, ICLOUD, OTHER = 1, 2, 3


def account(anchor, name, size, percent, resets, *, five_hour=None, seen_days=0.0, state='tracked', now=NOW):
    seen = (now - timedelta(days=seen_days)).isoformat()
    week = None if percent is None else {'percentUsed': percent, 'resetsAt': resets.isoformat()}
    return Account(anchor=anchor, state=state, name=name, plan=None, size=size, first_seen=seen, last_seen=seen,
                   history=(), seven_day=week, five_hour=five_hour, at=seen, switched_in_at=None, snoozed_at=None)


def registry(*accounts, using):
    return Registry(accounts=tuple(accounts), newest_anchor=using)


def report(icloud_percent=1, now=NOW):
    return registry(account(GMAIL, 'Gmail', 20, 63, GMAIL_RESET, now=now),
                    account(ICLOUD, 'iCloud', 5, icloud_percent, ICLOUD_RESET, now=now), using=ICLOUD)


def switches(advice):
    return {anchor: item for anchor, item in advice.items() if item.kind == 'switch'}


def test_the_report_advises_gmail_then_names_icloud_next():
    assert spend_advice(report(), NOW, 7) == {
        GMAIL: Advice('switch', f'switch to Gmail: it resets first ({_day_time(GMAIL_RESET)}) with 37% left'),
        ICLOUD: Advice('next', 'next, once Gmail is used up')}


def test_used_up_switches_to_the_soonest_candidate_without_a_worth_test():
    held = registry(account(GMAIL, 'Gmail', 20, LIMIT_PERCENT, GMAIL_RESET),
                    account(ICLOUD, 'iCloud', 5, 98, ICLOUD_RESET), using=GMAIL)
    assert spend_advice(held, NOW, 7) == {
        ICLOUD: Advice('switch', f'switch to iCloud: Gmail is used up until {_day_time(GMAIL_RESET)}')}


def test_a_five_hour_limit_alone_gives_no_advice():
    five = {'percentUsed': 100, 'resetsAt': (NOW + timedelta(hours=2)).isoformat()}
    held = registry(account(GMAIL, 'Gmail', 20, 40, GMAIL_RESET, five_hour=five),
                    account(ICLOUD, 'iCloud', 5, 10, ICLOUD_RESET), using=GMAIL)
    assert switches(spend_advice(held, NOW, 7)) == {}


def test_worth_is_in_pool_days():
    # (a) 20% of a 20x three days out is days of the pool's even pace: worth a switch.
    big = registry(account(ICLOUD, 'iCloud', 5, 10, NOW + timedelta(days=6)),
                   account(GMAIL, 'Gmail', 20, 80, NOW + timedelta(days=3)), using=ICLOUD)
    assert list(switches(spend_advice(big, NOW, 7))) == [GMAIL]
    # (b) 25% of a 5x 90 minutes out is nearly nothing: stay.
    small = registry(account(GMAIL, 'Gmail', 20, 10, NOW + timedelta(days=6)),
                     account(ICLOUD, 'iCloud', 5, 75, NOW + timedelta(minutes=90)), using=GMAIL)
    assert switches(spend_advice(small, NOW, 7)) == {}


def test_no_switch_when_the_account_in_use_resets_first():
    first = registry(account(GMAIL, 'Gmail', 20, 40, NOW + timedelta(days=2)),
                     account(ICLOUD, 'iCloud', 5, 10, NOW + timedelta(days=5)), using=GMAIL)
    assert spend_advice(first, NOW, 7) == {ICLOUD: Advice('next', 'next, once Gmail is used up')}


def test_no_advice_while_on_an_untracked_account():
    stray = registry(account(GMAIL, 'Gmail', 20, 63, GMAIL_RESET), account(ICLOUD, 'iCloud', 5, 1, ICLOUD_RESET),
                     account(OTHER, None, None, 5, NOW + timedelta(days=4), state='seen'), using=OTHER)
    assert spend_advice(stray, NOW, 7) == {}


def test_no_advice_with_one_tracked_account():
    alone = registry(account(GMAIL, 'Gmail', 20, LIMIT_PERCENT, GMAIL_RESET),
                     account(OTHER, None, None, 5, NOW + timedelta(days=4), state='seen'), using=GMAIL)
    assert spend_advice(alone, NOW, 7) == {}


def test_no_advice_when_the_account_in_use_is_unsized_or_unread():
    unsized = registry(account(GMAIL, 'Gmail', None, LIMIT_PERCENT, GMAIL_RESET),
                       account(ICLOUD, 'iCloud', 5, 1, ICLOUD_RESET), using=GMAIL)
    assert spend_advice(unsized, NOW, 7) == {}
    unread = registry(account(GMAIL, 'Gmail', 20, None, GMAIL_RESET),
                      account(ICLOUD, 'iCloud', 5, 1, ICLOUD_RESET), using=GMAIL)
    assert spend_advice(unread, NOW, 7) == {}


def test_an_idle_account_is_a_candidate_with_a_fresh_week():
    idle = registry(account(GMAIL, 'Gmail', 20, LIMIT_PERCENT, GMAIL_RESET),
                    account(ICLOUD, 'iCloud', 5, 50, NOW - timedelta(days=13), seen_days=20), using=GMAIL)
    assert spend_advice(idle, NOW, 7) == {
        ICLOUD: Advice('switch', f'switch to iCloud: Gmail is used up until {_day_time(GMAIL_RESET)}')}


def test_advice_does_not_flap_with_pace():
    later = NOW + timedelta(hours=6)
    assert spend_advice(report(1), NOW, 7) == spend_advice(report(8, now=later), later, 7)


def test_the_target_changes_once_as_the_account_in_use_is_used_up():
    targets = []
    for hour, percent in enumerate((40, 60, 80, 98, LIMIT_PERCENT)):
        now = NOW + timedelta(hours=hour)
        walk = registry(account(GMAIL, 'Gmail', 20, percent, NOW + timedelta(days=2), now=now),
                        account(ICLOUD, 'iCloud', 5, 10, NOW + timedelta(days=5), now=now), using=GMAIL)
        switch = list(switches(spend_advice(walk, now, 7)))
        targets.append(switch[0] if switch else GMAIL)
    assert targets == [GMAIL, GMAIL, GMAIL, GMAIL, ICLOUD]


def test_an_idle_sooner_account_with_a_fresh_week_is_worth_a_switch():
    # Final review 2026-10-22: worth read the pool's rate, which needs two counted accounts, so an idle account's
    # fresh week resetting first was never worth a switch and was lost.
    rolled = NOW + timedelta(days=2)
    idle = registry(account(GMAIL, 'Gmail', 20, 40, NOW + timedelta(days=5)),
                    account(ICLOUD, 'iCloud', 5, 50, rolled - timedelta(weeks=3), seen_days=20), using=GMAIL)
    assert spend_advice(idle, NOW, 7) == {
        ICLOUD: Advice('switch', f'switch to iCloud: it resets first ({_day_time(rolled)}) with 100% left'),
        GMAIL: Advice('next', 'next, once iCloud is used up')}


def test_worth_does_not_fall_as_the_account_in_use_is_spent():
    # Final review 2026-10-22: worth by the pool's rate fell with the in-use account's own rate, so the advice went
    # switch (55%), none (70%), switch again (used up): one account used up, two target changes.
    targets = []
    for hour, percent in enumerate((55, 65, 75, 85, 95, LIMIT_PERCENT)):
        now = NOW + timedelta(hours=hour)
        walk = registry(account(GMAIL, 'Gmail', 20, percent, NOW + timedelta(days=6), now=now),
                        account(ICLOUD, 'iCloud', 5, 40, NOW + timedelta(days=1), now=now), using=GMAIL)
        switch = list(switches(spend_advice(walk, now, 7)))
        targets.append(switch[0] if switch else GMAIL)
    assert targets == [ICLOUD] * 6
