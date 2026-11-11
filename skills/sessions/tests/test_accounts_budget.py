"""Tests for the daily ledger per tracked account (usage accounts, j276 task 3; spec
docs/2026-10-20-usage-accounts-design.md D6): untracked mode keeps today's ledger; tracking mode keeps each tracked
account's move today and weights them at read time."""
import json
from datetime import datetime

import pytest

import sessions
import sessions_accounts as accounts
from helpers import SID_C, START, alive, coordinated, coordinator_file, crew, me, project, read_coordinator

BIG = '2026-10-09T15:00:00Z'  # the 20x account's week resets on Friday
SMALL = '2026-10-12T08:00:00Z'  # the 5x account's on Monday
DAY = {'id': '2026-10-05T07:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
SPENT = "today's usage share is spent"


def local(year, month, day_of_month, hour=0, minute=0):
    """A local wall-clock moment, as an aware datetime."""
    return datetime(year, month, day_of_month, hour, minute).astimezone()


def stamp(moment):
    return sessions._stamp(moment)


def paced(root, day=DAY):
    """guns, ships and terrain running here, terrain (process 102) the coordinator, with its day."""
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=day, grants={})


def registry():
    return accounts.load(accounts.accounts_path())


def record(resets, percent, moment):
    """One session's reading, as `usage` records it in the machine-wide registry."""
    accounts.record_reading(accounts.accounts_path(), {'percentUsed': percent, 'resetsAt': resets}, None,
                            stamp(moment), None)


def budget(root, capsys, resets, percent, moment, recorded=True):
    """The newest reading: `usage` records it (unless told not to), then the coordinator mod reports it to `budget`.
    The JSON line `budget` printed."""
    if recorded:
        record(resets, percent, moment)
    capsys.readouterr()
    assert sessions.run_budget(root, me(root, sid=SID_C, pid=102), moment, percent, resets, stamp(moment),
                               state_of=alive) == 0
    return json.loads(capsys.readouterr().out.splitlines()[-1])


def account_request(moment, **body):
    applied, said = accounts.apply_request(accounts.accounts_path(), body, moment)
    assert applied, said


def track(resets, plan, size, moment):
    account_request(moment, action='track', anchor=accounts.anchor_of(resets), plan=plan, size=size)


def ledger(root):
    return read_coordinator(root)['budget']


def board_json(root, now):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), now, alive)


def board_text(root, now):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, now, alive, caller=caller)
    return sessions.format_board(root, caller, directory, sessions.load_session_files(caller.root), now, alive)


def both_tracked(root, capsys, big=30, small=50):
    """The 20x and 5x accounts read at 08:00 on Monday 5 October, both tracked, the day's first reading counted."""
    paced(root)
    record(SMALL, small, local(2026, 10, 5, 8))
    record(BIG, big, local(2026, 10, 5, 8))
    track(BIG, 'ultra', 20, local(2026, 10, 5, 8))
    track(SMALL, 'max', 5, local(2026, 10, 5, 8))
    return budget(root, capsys, BIG, big, local(2026, 10, 5, 8), recorded=False)


def day_of(root, resets):
    anchor = accounts.anchor_of(resets)
    return next(item for item in ledger(root)['accounts'] if accounts.anchors_match(item['anchor'], anchor))


# -- untracked mode ----------------------------------------------------------------------------------

def no_registry(moment):
    pass


def seen_only(moment):
    record(BIG, 5, moment)
    record(SMALL, 5, moment)


def retired(moment):
    record(BIG, 5, moment)
    track(BIG, 'ultra', 20, moment)
    account_request(moment, action='retire', anchor=accounts.anchor_of(BIG))


@pytest.mark.parametrize('registry_state', [no_registry, seen_only, retired])
def test_untracked_ledger_is_unchanged(tmp_path, capsys, registry_state):
    """No account tracked (none, only seen ones, the only one retired): today's ledger, numbers and all, the j202
    switch and its stray readings included; the registry's readings change nothing."""
    paced(tmp_path)
    registry_state(local(2026, 10, 5, 8))
    recorded = registry_state is not no_registry
    plain = {'budget': 20.0, 'weekDays': 5, 'date': '2026-10-05', 'paused': False, 'pausedUntil': None}
    assert budget(tmp_path, capsys, BIG, 10, local(2026, 10, 5, 9), recorded) == {
        **plain, 'used': 0.0, 'spent': False, 'justSpent': False}
    assert budget(tmp_path, capsys, BIG, 14, local(2026, 10, 5, 10), recorded)['used'] == 4.0
    assert board_json(tmp_path, local(2026, 10, 5, 10, 30))['budget'] == {
        'weekDays': 5, 'date': '2026-10-05', 'used': 4.0, 'last': 14, 'resetsAt': BIG,
        'at': stamp(local(2026, 10, 5, 10)), 'budget': 20, 'usedToday': 4.0}
    assert budget(tmp_path, capsys, SMALL, 30, local(2026, 10, 5, 11), recorded)['used'] == 0.0  # a switch (j202)
    assert budget(tmp_path, capsys, BIG, 50, local(2026, 10, 5, 12), recorded)['used'] == 0.0  # stray: counts nothing
    assert budget(tmp_path, capsys, SMALL, 52, local(2026, 10, 5, 13), recorded) == {
        **plain, 'used': 22.0, 'spent': True, 'justSpent': True}
    assert ledger(tmp_path) == {'weekDays': 5, 'date': '2026-10-05', 'used': 22.0, 'last': 52, 'resetsAt': SMALL,
                                'at': stamp(local(2026, 10, 5, 13)), 'left': BIG}


def test_old_ledger_without_accounts_reads_as_untracked(tmp_path, capsys):
    """A ledger written before accounts existed loads with none and writes back exactly as it was; its next reading
    takes today's path."""
    old = {'weekDays': 5, 'date': '2026-10-05', 'used': 4.0, 'last': 14, 'resetsAt': BIG,
           'at': stamp(local(2026, 10, 5, 10))}
    paced(tmp_path)
    coordinator_file(tmp_path, SID_C, 102, START + 102, day=DAY, grants={}, budget=old)
    parsed = sessions._budget(old)
    assert parsed.accounts == () and parsed.spent_reported == ''
    assert sessions._budget_data(parsed) == old
    record(SMALL, 5, local(2026, 10, 5, 10))  # another account seen, none tracked
    assert budget(tmp_path, capsys, BIG, 17, local(2026, 10, 5, 11))['used'] == 7.0
    assert ledger(tmp_path) == {**old, 'used': 7.0, 'last': 17, 'at': stamp(local(2026, 10, 5, 11))}


# -- tracking mode -----------------------------------------------------------------------------------

def test_switch_between_tracked_accounts_counts_both_weighted(tmp_path, capsys):
    """20x (size 20) moves 10 and 5x (size 5) moves 20: (20 x 10 + 5 x 20) / 25 = 12. The board's budget carries the
    weighted figure and none of the per-account days."""
    assert both_tracked(tmp_path, capsys)['used'] == 0.0
    assert budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 9))['used'] == 8.0  # (20 x 10) / 25
    out = budget(tmp_path, capsys, SMALL, 70, local(2026, 10, 5, 10))
    assert out['used'] == 12.0 and out['spent'] is False
    assert day_of(tmp_path, BIG)['moved'] == 10.0 and day_of(tmp_path, SMALL)['moved'] == 20.0
    board = board_json(tmp_path, local(2026, 10, 5, 11))['budget']
    assert board['usedToday'] == 12.0
    assert set(board) == {'weekDays', 'date', 'used', 'last', 'resetsAt', 'at', 'budget', 'usedToday'}


def test_size_change_reweights_today_and_just_spent_fires_once(tmp_path, capsys):
    """Sizes weigh at read time: a size change that crosses today's share reports justSpent on the next reading,
    and only on that one."""
    both_tracked(tmp_path, capsys)
    budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 9))
    out = budget(tmp_path, capsys, SMALL, 80, local(2026, 10, 5, 10))
    assert out['used'] == 14.0 and out['justSpent'] is False  # (20 x 10 + 5 x 30) / 25
    account_request(local(2026, 10, 5, 10, 30), action='set', anchor=accounts.anchor_of(BIG), size=1)
    assert board_json(tmp_path, local(2026, 10, 5, 10, 30))['budget']['usedToday'] == 26.7  # (1 x 10 + 5 x 30) / 6
    out = budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 11))
    assert (out['used'], out['spent'], out['justSpent']) == (26.7, True, True)
    out = budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 12))
    assert (out['used'], out['spent'], out['justSpent']) == (26.7, True, False)


def test_untracked_reading_counts_nothing_in_tracking_mode(tmp_path, capsys):
    """One account tracked: another account's readings count nothing until the user answers its prompt (D3)."""
    paced(tmp_path)
    record(BIG, 30, local(2026, 10, 5, 8))
    track(BIG, 'ultra', 20, local(2026, 10, 5, 8))
    assert budget(tmp_path, capsys, BIG, 30, local(2026, 10, 5, 8))['used'] == 0.0
    assert budget(tmp_path, capsys, SMALL, 50, local(2026, 10, 5, 9))['used'] == 0.0
    assert budget(tmp_path, capsys, SMALL, 80, local(2026, 10, 5, 10))['used'] == 0.0
    assert budget(tmp_path, capsys, BIG, 35, local(2026, 10, 5, 11))['used'] == 5.0
    assert [item['anchor'] for item in ledger(tmp_path)['accounts']] == [accounts.anchor_of(BIG)]


def test_global_reset_counts_the_new_window_whole(tmp_path, capsys):
    """Anthropic resets everyone at once: each account reads under a new anchor, untracked (counts nothing) until the
    user says it is the tracked account whose reset moved; then its new window's percent counts whole."""
    both_tracked(tmp_path, capsys)
    budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 9))  # 20x moved 10: 8.0
    new_big, new_small = '2026-10-12T09:30:00Z', '2026-10-12T13:45:00Z'  # a week after each account's next reading
    assert budget(tmp_path, capsys, new_big, 2, local(2026, 10, 5, 10, 30))['used'] == 8.0
    assert budget(tmp_path, capsys, new_small, 3, local(2026, 10, 5, 10, 45))['used'] == 8.0
    for new, old in ((new_big, BIG), (new_small, SMALL)):
        account_request(local(2026, 10, 5, 10, 50), action='moved', anchor=accounts.anchor_of(new),
                        into=accounts.anchor_of(old))
    assert len(registry().accounts) == 2  # merged: the old anchors live on in history
    out = budget(tmp_path, capsys, new_big, 2, local(2026, 10, 5, 11))
    assert out['used'] == 10.2  # (20 x (10 + 2) + 5 x 3) / 25
    assert day_of(tmp_path, new_big)['moved'] == 12.0 and day_of(tmp_path, new_small)['moved'] == 3.0
    assert sorted(item['anchor'] for item in ledger(tmp_path)['accounts']) == sorted(
        [accounts.anchor_of(new_big), accounts.anchor_of(new_small)])


def test_moved_account_keeps_todays_moves(tmp_path, capsys):
    """A tracked account whose reset moved: its day is found by its old anchor (history) at once, and the next
    reading moves the day onto the new anchor, today's moves kept."""
    paced(tmp_path)
    record(BIG, 30, local(2026, 10, 5, 8))
    track(BIG, 'ultra', 20, local(2026, 10, 5, 8))
    budget(tmp_path, capsys, BIG, 30, local(2026, 10, 5, 8))
    assert budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 9))['used'] == 10.0
    moved = '2026-10-09T19:00:00Z'  # four hours later: another anchor
    assert budget(tmp_path, capsys, moved, 2, local(2026, 10, 5, 10))['used'] == 10.0  # untracked until answered
    account_request(local(2026, 10, 5, 10, 5), action='moved', anchor=accounts.anchor_of(moved),
                    into=accounts.anchor_of(BIG))
    assert board_json(tmp_path, local(2026, 10, 5, 10, 10))['budget']['usedToday'] == 10.0
    assert budget(tmp_path, capsys, moved, 2, local(2026, 10, 5, 11), recorded=False)['used'] == 12.0
    assert [item['anchor'] for item in ledger(tmp_path)['accounts']] == [accounts.anchor_of(moved)]


def test_local_midnight_restarts_every_account_and_just_spent_fires_once_a_day(tmp_path, capsys):
    """A new local date starts every account's day at zero: the night's use and the move since an account's reading
    yesterday count nothing. justSpent fires on the reading that spends the share, once each day."""
    both_tracked(tmp_path, capsys, big=10, small=10)
    out = budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 9))
    assert (out['used'], out['justSpent']) == (24.0, True)  # (20 x 30) / 25
    out = budget(tmp_path, capsys, BIG, 45, local(2026, 10, 5, 10))
    assert (out['used'], out['spent'], out['justSpent']) == (28.0, True, False)
    out = budget(tmp_path, capsys, BIG, 50, local(2026, 10, 6, 8))
    assert (out['used'], out['date'], out['spent'], out['justSpent']) == (0.0, '2026-10-06', False, False)
    assert day_of(tmp_path, SMALL)['moved'] == 0.0
    assert budget(tmp_path, capsys, SMALL, 40, local(2026, 10, 6, 9))['used'] == 0.0  # 10 -> 40 began yesterday
    out = budget(tmp_path, capsys, BIG, 80, local(2026, 10, 6, 10))
    assert (out['used'], out['justSpent']) == (24.0, True)
    out = budget(tmp_path, capsys, BIG, 81, local(2026, 10, 6, 11))
    assert (out['used'], out['justSpent']) == (24.8, False)


def test_tracking_starts_mid_day_seeding_the_used_so_far(tmp_path, capsys):
    """The first tracking reading of a day that the untracked ledger already counted: the account that ledger
    counted starts from its used so far."""
    paced(tmp_path)
    record(SMALL, 50, local(2026, 10, 5, 8))
    assert budget(tmp_path, capsys, BIG, 30, local(2026, 10, 5, 8))['used'] == 0.0
    assert budget(tmp_path, capsys, BIG, 38, local(2026, 10, 5, 9))['used'] == 8.0
    track(BIG, 'ultra', 20, local(2026, 10, 5, 9, 30))
    track(SMALL, 'max', 5, local(2026, 10, 5, 9, 30))
    out = budget(tmp_path, capsys, BIG, 41, local(2026, 10, 5, 10))
    assert out['used'] == 8.8  # (20 x (8 + 3) + 5 x 0) / 25
    assert day_of(tmp_path, BIG)['moved'] == 11.0 and day_of(tmp_path, SMALL)['moved'] == 0.0


def test_a_shorter_week_and_the_day_say_spent_from_the_weighted_used(tmp_path, capsys):
    """The board's day line, a work-week request and day open read today's used weighted now, not as the last
    reading stored it."""
    both_tracked(tmp_path, capsys)
    budget(tmp_path, capsys, BIG, 40, local(2026, 10, 5, 9))
    assert budget(tmp_path, capsys, SMALL, 90, local(2026, 10, 5, 10))['used'] == 16.0  # (20 x 10 + 5 x 40) / 25
    now = local(2026, 10, 5, 10, 30)
    assert SPENT not in board_text(tmp_path, now)
    account_request(now, action='set', anchor=accounts.anchor_of(BIG), size=1)  # (1 x 10 + 5 x 40) / 6 = 35
    assert f"{SPENT} (1.8 days' worth)" in board_text(tmp_path, now)
    folder = project(tmp_path) / '.claude' / 'session-roles' / 'dashboard' / 'requests'
    folder.mkdir(parents=True, exist_ok=True)
    milliseconds = int(now.timestamp() * 1000)
    (folder / f'{milliseconds}-a1b2.json').write_text(json.dumps({'at': milliseconds, 'weekDays': 7}),
                                                      encoding='utf-8')
    capsys.readouterr()
    assert sessions.run_requests(tmp_path, me(tmp_path, sid=SID_C, pid=102), now, state_of=alive) == 0
    reply = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert reply['ok'] and f"{SPENT} (2.4 days' worth)" in reply['said']
    env = me(tmp_path, sid=SID_C, pid=102)
    assert sessions.run_day(tmp_path, env, now, 'close', state_of=alive) == 0
    capsys.readouterr()
    assert sessions.run_day(tmp_path, env, now, 'open', at_once=3, unlimited=True, state_of=alive) == 0
    assert "Today's usage share is spent (2.4 days' worth)" in capsys.readouterr().out


def test_a_registry_that_cannot_be_read_leaves_the_ledger_untouched(tmp_path, capsys):
    """Review C-F5: a damaged registry is no empty one: no untracked branch over a tracked ledger, this tick."""
    paced(tmp_path)
    budget(tmp_path, capsys, BIG, 10, local(2026, 10, 5, 9), recorded=False)
    before = read_coordinator(tmp_path)['budget']
    path = accounts.accounts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'not json')
    with pytest.raises(sessions.Refusal, match='accounts registry .* cannot be read'):
        sessions.run_budget(tmp_path, me(tmp_path, sid=SID_C, pid=102), local(2026, 10, 5, 10), 14, BIG,
                            stamp(local(2026, 10, 5, 10)), state_of=alive)
    assert read_coordinator(tmp_path)['budget'] == before
    assert path.read_bytes() == b'not json'
