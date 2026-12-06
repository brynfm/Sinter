"""The accounts registry core: anchors, readings, in use, warnings, prompts, requests (usage accounts plan j276
task 1; spec docs/2026-10-20-usage-accounts-design.md D1-D4, D7, D9)."""
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import sessions_accounts as accounts
from sessions_base import Refusal, _stamp

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)  # a Tuesday
RESET_A = '2026-10-22T10:00:00Z'  # Thursday
RESET_B = '2026-10-24T18:00:00Z'  # Saturday


def window(percent, resets):
    return {'percentUsed': percent, 'resetsAt': resets}


def stamp(hours=0.0, days=0.0):
    return _stamp(NOW + timedelta(hours=hours, days=days))


def moment(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00'))


@pytest.fixture
def path(tmp_path):
    return tmp_path / 'registry' / 'accounts.json'


def read(path, resets, percent=10.0, at=None, five_hour=None, previous=None):
    seven_day = window(percent, resets) if resets else None
    return accounts.record_reading(path, seven_day, five_hour, at or stamp(), previous)


def request(path, action, resets, **extra):
    return accounts.apply_request(path, {'action': action, 'anchor': accounts.anchor_of(resets), **extra}, NOW)


def track(path, resets, plan='max', **extra):
    done, said = request(path, 'track', resets, plan=plan, **extra)
    assert done, said


def account(path, resets):
    found = [item for item in accounts.load(path).accounts if item.anchor == accounts.anchor_of(resets)]
    assert len(found) == 1, found
    return found[0]


def test_anchor_is_seconds_into_the_week_and_survives_a_rollover():
    anchor = accounts.anchor_of(RESET_A)
    assert 0 <= anchor < accounts.WEEK_SECONDS
    assert accounts.anchor_of(_stamp(moment(RESET_A) + timedelta(days=7))) == anchor
    assert accounts.anchor_of('2026-10-22T11:00:00.250+01:00') == anchor  # offset and fraction
    assert accounts.account_key(anchor) == 'thu-1000'
    assert accounts.account_key(accounts.anchor_of(RESET_B)) == 'sat-1800'
    assert accounts.anchor_of('not a time') is None
    assert accounts.anchor_of('2026-10-22T10:00:00') is None  # no offset: no moment


def test_anchors_match_within_slack_across_the_week_boundary():
    assert accounts.anchors_match(30, accounts.WEEK_SECONDS - 30)
    assert accounts.anchors_match(accounts.WEEK_SECONDS - 30, 30)
    assert not accounts.anchors_match(0, 7200)
    assert accounts.anchors_match(1000, 1000 + 40 * 60)


def test_first_reading_records_a_seen_account(path):
    found = read(path, RESET_A, percent=12, at=stamp(), five_hour=window(30, '2026-10-20T15:00:00Z'))
    assert found is not None
    assert found.anchor == accounts.anchor_of(RESET_A)
    assert found.state == 'seen' and found.kind == 'subscription' and not found.retired
    assert found.first_seen == found.last_seen == found.at == stamp()
    assert found.seven_day == window(12, RESET_A)
    assert found.five_hour == window(30, '2026-10-20T15:00:00Z')
    registry = accounts.load(path)
    assert registry.accounts == (found,)
    assert registry.newest_anchor == found.anchor and registry.newest_at == stamp()
    assert not registry.tracking and registry.tracked == ()
    stored = json.loads(path.read_text(encoding='utf-8'))
    assert stored['version'] == 1 and stored['newest'] == {'anchor': found.anchor, 'at': stamp()}
    assert stored['accounts'][0]['firstSeen'] == stamp()  # camelCase, like the rest of the store


def test_a_wandering_reset_is_the_same_account(path):
    first = read(path, RESET_A, at=stamp())
    wandered = _stamp(moment(RESET_A) + timedelta(minutes=40))
    second = read(path, wandered, percent=20, at=stamp(hours=1))
    assert len(accounts.load(path).accounts) == 1
    assert second.anchor == first.anchor  # the anchor stays: a reset that moves further is `moved`
    assert second.seven_day == window(20, wandered)
    assert second.first_seen == stamp() and second.last_seen == stamp(hours=1)


def test_an_older_reading_never_regresses_an_account(path):
    read(path, RESET_A, percent=50, at=stamp(hours=2))
    kept = read(path, RESET_A, percent=20, at=stamp(hours=1))  # a session whose clock runs behind
    assert kept.seven_day == window(50, RESET_A) and kept.at == stamp(hours=2)
    assert kept.first_seen == stamp(hours=1) and kept.last_seen == stamp(hours=2)
    registry = accounts.load(path)
    assert registry.newest_at == stamp(hours=2)
    assert registry.accounts[0].seven_day == window(50, RESET_A)


def run_together(*calls):
    barrier = threading.Barrier(len(calls))
    failures = []

    def run(call):
        try:
            barrier.wait()
            call()
        except BaseException as error:  # noqa: BLE001 - reported below, on the test's thread
            failures.append(error)

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failures, failures


def test_two_writers_of_one_new_anchor_make_one_account(path):
    run_together(lambda: read(path, RESET_A, percent=10, at=stamp()),
                 lambda: read(path, RESET_A, percent=11, at=stamp(hours=1)))
    registry = accounts.load(path)
    assert len(registry.accounts) == 1
    assert registry.accounts[0].seven_day == window(11, RESET_A)  # the newer reading, whichever wrote last
    assert not path.with_suffix('.lock').exists()


def test_two_writers_of_different_new_anchors_keep_both(path):
    run_together(lambda: read(path, RESET_A, at=stamp()), lambda: read(path, RESET_B, at=stamp(hours=1)))
    anchors = {item.anchor for item in accounts.load(path).accounts}
    assert anchors == {accounts.anchor_of(RESET_A), accounts.anchor_of(RESET_B)}


def test_five_hour_only_reading_uses_the_sessions_previous_reset(path):
    five = window(40, '2026-10-20T15:00:00Z')
    found = accounts.record_reading(path, None, five, stamp(), RESET_A)
    assert found.anchor == accounts.anchor_of(RESET_A)
    assert found.five_hour == five and found.seven_day is None
    read(path, RESET_A, percent=30, at=stamp(hours=1))
    later = accounts.record_reading(path, None, window(60, '2026-10-20T15:00:00Z'), stamp(hours=2), RESET_A)
    assert later.seven_day == window(30, RESET_A)  # a window the reading lacks keeps its last value
    assert later.five_hour == window(60, '2026-10-20T15:00:00Z')
    no_reset = accounts.record_reading(path, window(35, None), None, stamp(hours=3), RESET_B)
    assert no_reset.anchor == accounts.anchor_of(RESET_B)  # a seven-day window without a reset: the previous one


def test_no_reset_known_records_nothing(path):
    assert accounts.record_reading(path, None, window(40, '2026-10-20T15:00:00Z'), stamp(), None) is None
    assert accounts.record_reading(path, window(40, None), None, stamp(), None) is None
    assert accounts.record_reading(path, window(40, RESET_A), None, 'not a stamp', None) is None
    assert not path.exists()
    assert accounts.load(path) == accounts.Registry()


def test_switching_in_stamps_switched_in_at(path):
    assert read(path, RESET_A, at=stamp()).switched_in_at == stamp()
    assert read(path, RESET_B, at=stamp(hours=1)).switched_in_at == stamp(hours=1)
    assert read(path, RESET_A, at=stamp(hours=2)).switched_in_at == stamp(hours=2)
    assert read(path, RESET_A, at=stamp(hours=3)).switched_in_at == stamp(hours=2)  # still on it: no switch
    assert account(path, RESET_B).switched_in_at == stamp(hours=1)
    assert accounts.load(path).newest_anchor == accounts.anchor_of(RESET_A)


def test_a_stray_at_limit_reading_keeps_the_new_account_in_use(path):
    read(path, RESET_A, percent=100, at=stamp(hours=-2))
    read(path, RESET_B, percent=20, at=stamp(hours=-1))
    track(path, RESET_A)
    track(path, RESET_B, plan='ultra')
    read(path, RESET_A, percent=100, at=stamp())  # a session left on the exhausted account
    registry = accounts.load(path)
    assert registry.newest_anchor == accounts.anchor_of(RESET_B)
    assert accounts.in_use(registry, NOW).anchor == accounts.anchor_of(RESET_B)
    assert account(path, RESET_B).switched_in_at == stamp(hours=-1)
    assert account(path, RESET_A).seven_day == window(100, RESET_A)  # its own numbers still recorded
    assert account(path, RESET_A).switched_in_at == stamp(hours=-2)
    read(path, RESET_B, percent=100, at=stamp(hours=1))
    read(path, RESET_A, percent=100, at=stamp(hours=2))  # both at their limits: the newest reading wins
    registry = accounts.load(path)
    assert accounts.in_use(registry, NOW + timedelta(hours=2)).anchor == accounts.anchor_of(RESET_A)
    assert account(path, RESET_A).switched_in_at == stamp(hours=2)


def test_both_at_their_limits_the_one_that_frees_first_is_in_use(path):
    read(path, RESET_A, percent=100, at=stamp(hours=-2))  # A at its weekly limit, free Thursday
    track(path, RESET_A)
    read(path, RESET_B, percent=40, at=stamp(hours=-1), five_hour=window(100, stamp(hours=3)))  # B: five-hour, 3 h
    track(path, RESET_B)
    assert accounts.in_use(accounts.load(path), NOW).anchor == accounts.anchor_of(RESET_B)
    read(path, RESET_A, percent=100, at=stamp())  # a session left on A: a newer reading, freeing later
    assert accounts.in_use(accounts.load(path), NOW).anchor == accounts.anchor_of(RESET_B)
    assert account(path, RESET_B).switched_in_at == stamp(hours=-1)


def test_one_account_at_its_limit_stays_in_use_over_an_idle_one(path):
    read(path, RESET_B, percent=30, at=stamp(days=-3))
    read(path, RESET_A, percent=50, at=stamp(days=-1))
    track(path, RESET_A)
    track(path, RESET_B)
    read(path, RESET_A, percent=100, at=stamp())
    read(path, RESET_B, percent=30, at=stamp(days=-3, hours=1))  # an idle session's late, days-old reading
    registry = accounts.load(path)
    assert accounts.in_use(registry, NOW).anchor == accounts.anchor_of(RESET_A)


def test_a_passed_reset_counts_as_under_the_limit(path):
    def limited(seven=None, five=None):
        return accounts.Account(anchor=0, state='tracked', name=None, plan=None, size=None, first_seen=stamp(),
                                last_seen=stamp(), history=(), seven_day=seven, five_hour=five, at=stamp(),
                                switched_in_at=None, snoozed_at=None)

    assert accounts.at_limit(limited(seven=window(100, stamp(hours=1))), NOW)
    assert accounts.at_limit(limited(five=window(99, stamp(hours=1))), NOW)
    assert not accounts.at_limit(limited(seven=window(100, stamp(hours=-1))), NOW)
    assert not accounts.at_limit(limited(seven=window(98, stamp(hours=1))), NOW)
    assert not accounts.at_limit(limited(seven=window(100, None)), NOW)  # no reset known: not provably at it
    assert not accounts.at_limit(limited(), NOW)
    # B's five-hour limit reset before A's at-limit reading: B counts as under, so A does not take it.
    read(path, RESET_B, percent=40, at=stamp(), five_hour=window(100, stamp(hours=1)))
    read(path, RESET_A, percent=100, at=stamp(hours=2))
    assert accounts.load(path).newest_anchor == accounts.anchor_of(RESET_B)


def test_an_inactive_account_is_not_in_use_and_back_on_a_reading(path):
    read(path, RESET_A, at=stamp(days=-15))
    track(path, RESET_A)
    registry = accounts.load(path)
    assert not accounts.active(registry.accounts[0], NOW)
    assert accounts.in_use(registry, NOW) is None
    read(path, RESET_A, at=stamp())
    registry = accounts.load(path)
    assert accounts.active(registry.accounts[0], NOW)
    assert accounts.in_use(registry, NOW).anchor == accounts.anchor_of(RESET_A)
    request(path, 'retire', RESET_A)
    registry = accounts.load(path)
    assert not accounts.active(registry.accounts[0], NOW) and accounts.in_use(registry, NOW) is None


def test_an_untracked_newest_account_leaves_none_in_use(path):
    read(path, RESET_A, at=stamp(hours=-1))
    track(path, RESET_A)
    read(path, RESET_B, at=stamp())
    assert accounts.in_use(accounts.load(path), NOW) is None


def test_prompted(path):
    def prompted_anchors():
        return [item.anchor for item in accounts.prompted(accounts.load(path), NOW)]

    read(path, RESET_A, at=stamp(hours=-3))
    assert prompted_anchors() == []  # one account alone: nothing to tell apart
    read(path, RESET_B, at=stamp(hours=-2))
    assert prompted_anchors() == [accounts.anchor_of(RESET_A), accounts.anchor_of(RESET_B)]
    track(path, RESET_A)
    assert prompted_anchors() == [accounts.anchor_of(RESET_B)]
    done, _ = request(path, 'notNow', RESET_B)
    assert done and prompted_anchors() == []
    read(path, RESET_A, at=stamp(hours=1))
    read(path, RESET_B, at=stamp(hours=2))  # switched to it again: asked again
    assert prompted_anchors() == [accounts.anchor_of(RESET_B)]
    done, _ = request(path, 'never', RESET_B)
    assert done and prompted_anchors() == []
    assert account(path, RESET_B).state == 'ignored'
    done, _ = request(path, 'reset', RESET_B)
    assert done and prompted_anchors() == [accounts.anchor_of(RESET_B)]


def test_an_inactive_seen_account_is_not_prompted(path):
    read(path, RESET_A, at=stamp(days=-20))
    read(path, RESET_B, at=stamp())
    track(path, RESET_B)
    assert accounts.prompted(accounts.load(path), NOW) == ()


def test_plans_are_pro_max_ultra_and_the_teams_seats():
    # j74: Anthropic renamed Max 5x and Max 20x to Max and Ultra; sizes unchanged.
    assert accounts.PLANS == ('pro', 'max', 'ultra', 'teams-standard', 'teams-premium')
    assert [accounts.PLAN_LABELS[plan] for plan in accounts.PLANS] == ['Pro', 'Max', 'Ultra', 'Teams Standard',
                                                                       'Teams Premium']
    assert [accounts.PLAN_SIZES[plan] for plan in accounts.PLANS] == [1, 5, 20, 1.25, 6.25]
    assert accounts.FIVE_HOUR_PLANS == ('pro', 'max', 'teams-standard', 'teams-premium')  # Ultra: weekly limits only


def test_a_stored_old_plan_key_reads_as_its_new_plan_and_is_stored_so_on_the_next_write(path):
    read(path, RESET_A, at=stamp(hours=-2))
    read(path, RESET_B, at=stamp(hours=-1))
    document = json.loads(path.read_text(encoding='utf-8'))
    first, second = document['accounts']
    first.update(state='tracked', plan='max20x', name='Max 20x', size=20)  # its default name
    second.update(state='tracked', plan='max5x', name='Home', size=5)  # a name set by hand
    path.write_text(json.dumps(document), encoding='utf-8')
    a, b = account(path, RESET_A), account(path, RESET_B)
    assert (a.plan, a.name, a.size) == ('ultra', 'Ultra', 20)
    assert (b.plan, b.name, b.size) == ('max', 'Home', 5)
    read(path, RESET_B, at=stamp())
    stored = {item['anchor']: item for item in json.loads(path.read_text(encoding='utf-8'))['accounts']}
    assert (stored[a.anchor]['plan'], stored[a.anchor]['name']) == ('ultra', 'Ultra')
    assert (stored[b.anchor]['plan'], stored[b.anchor]['name']) == ('max', 'Home')


def test_a_stored_unknown_plan_reads_as_none_and_keeps_its_name(path):
    read(path, RESET_A, at=stamp())
    document = json.loads(path.read_text(encoding='utf-8'))
    document['accounts'][0].update(state='tracked', plan='enterprise', name='Work', size=3)
    path.write_text(json.dumps(document), encoding='utf-8')
    a = account(path, RESET_A)
    assert (a.plan, a.name, a.size) == (None, 'Work', 3)


def test_a_request_with_an_old_plan_key_applies_its_new_plan(path):
    read(path, RESET_A, at=stamp(hours=-2))
    read(path, RESET_B, at=stamp(hours=-1))
    track(path, RESET_A, plan='max20x')
    assert (account(path, RESET_A).plan, account(path, RESET_A).name, account(path, RESET_A).size) == ('ultra',
                                                                                                    'Ultra', 20)
    track(path, RESET_B, plan='pro')
    assert request(path, 'set', RESET_B, plan='max5x')[0]
    assert (account(path, RESET_B).plan, account(path, RESET_B).name) == ('max', 'Max')
    assert request(path, 'set', RESET_B, plan='max10x') == (False, 'A plan is one of pro, max, ultra, teams-standard, '
                                                                   'teams-premium.')


def test_an_ultra_account_has_no_five_hour_limit(path):
    def limited(plan, seven=None, five=None):
        return accounts.Account(anchor=0, state='tracked', name=None, plan=plan, size=None, first_seen=stamp(),
                                last_seen=stamp(), history=(), seven_day=seven, five_hour=five, at=stamp(),
                                switched_in_at=None, snoozed_at=None)

    full = window(100, stamp(hours=1))
    assert not accounts.at_limit(limited('ultra', five=full), NOW)
    assert accounts.at_limit(limited('ultra', seven=full, five=full), NOW)  # its week still limits it
    assert accounts.at_limit(limited('max', five=full), NOW)
    assert accounts.at_limit(limited(None, five=full), NOW)  # no plan known: as before
    # An Ultra account's full five-hour reading never keeps the newest from it.
    read(path, RESET_B, percent=40, at=stamp(hours=-2))
    track(path, RESET_B, plan='ultra')
    read(path, RESET_A, percent=40, at=stamp(hours=-1))
    track(path, RESET_A, plan='max')
    read(path, RESET_B, percent=40, at=stamp(), five_hour=full)
    assert accounts.load(path).newest_anchor == accounts.anchor_of(RESET_B)


def test_requests(path):
    read(path, RESET_A, percent=20, at=stamp(hours=-2))
    read(path, RESET_B, percent=30, at=stamp(hours=-1))
    track(path, RESET_A)
    tracked = account(path, RESET_A)
    assert (tracked.state, tracked.plan, tracked.size, tracked.name) == ('tracked', 'max', 5, 'Max')
    assert accounts.load(path).tracking
    track(path, RESET_B, plan='pro', size=2.5, name='Work')
    assert (account(path, RESET_B).size, account(path, RESET_B).name) == (2.5, 'Work')

    assert request(path, 'set', RESET_A, size=8)[0]
    assert account(path, RESET_A).size == 8
    assert request(path, 'set', RESET_A, plan='ultra')[0]
    assert (account(path, RESET_A).plan, account(path, RESET_A).size) == ('ultra', 8)  # a set size is kept
    assert request(path, 'set', RESET_B, plan='max')[0]
    assert (account(path, RESET_B).size, account(path, RESET_B).name) == (2.5, 'Work')
    assert request(path, 'set', RESET_A, name='Home', size=accounts.PLAN_SIZES['ultra'])[0]
    assert request(path, 'set', RESET_A, plan='pro')[0]
    assert account(path, RESET_A).size == accounts.PLAN_SIZES['pro']  # a default size follows the plan

    # Anthropic moves A's reset: its new anchor reports as a seen account, merged back in by `moved`.
    moved_reset = '2026-10-23T07:00:00Z'
    read(path, moved_reset, percent=5, at=stamp())
    old_anchor = accounts.anchor_of(RESET_A)
    done, said = request(path, 'moved', moved_reset, into=old_anchor)
    assert done, said
    merged = account(path, moved_reset)
    assert (merged.state, merged.name, merged.size, merged.plan) == ('tracked', 'Home', accounts.PLAN_SIZES['pro'],
                                                                    'pro')
    assert merged.history == ({'anchor': old_anchor, 'until': stamp()},)
    assert merged.seven_day == window(5, moved_reset) and merged.at == stamp()
    assert merged.first_seen == stamp(hours=-2)
    assert old_anchor not in {item.anchor for item in accounts.load(path).accounts}
    assert accounts.load(path).newest_anchor == merged.anchor
    # Applied twice (the coordinator's save after it failed): refused, nothing changes.
    before = path.read_text(encoding='utf-8')
    assert not request(path, 'moved', moved_reset, into=old_anchor)[0]
    assert path.read_text(encoding='utf-8') == before

    done, _ = request(path, 'retire', RESET_B)
    assert done and account(path, RESET_B).retired
    assert account(path, RESET_B) not in accounts.load(path).tracked

    refusals = [
        accounts.apply_request(path, {'action': 'explode', 'anchor': merged.anchor}, NOW),
        accounts.apply_request(path, {'action': 'track', 'anchor': 12345, 'plan': 'pro'}, NOW),
        accounts.apply_request(path, {'action': 'track', 'plan': 'pro'}, NOW),
        accounts.apply_request(path, ['not', 'a', 'body'], NOW),
        request(path, 'track', RESET_B, plan='max100x'),
        request(path, 'track', RESET_B),
        request(path, 'set', moved_reset, size=0),
        request(path, 'set', moved_reset, size=101),
        request(path, 'set', moved_reset, size='5'),
        request(path, 'set', moved_reset, size=float('nan')),
        request(path, 'set', moved_reset, name='x' * 41),
        request(path, 'set', moved_reset, name=''),
        request(path, 'set', moved_reset, plan='team'),
        request(path, 'set', moved_reset),
        request(path, 'track', moved_reset, plan='pro'),  # already tracked
        request(path, 'moved', RESET_B, into=merged.anchor),  # RESET_B is no longer a seen entry
    ]
    read(path, '2026-10-25T09:00:00Z', at=stamp(hours=1))
    refusals += [
        request(path, 'moved', '2026-10-25T09:00:00Z', into=accounts.anchor_of(RESET_B) + 9000),  # into unknown
        request(path, 'moved', '2026-10-25T09:00:00Z'),
        request(path, 'set', '2026-10-25T09:00:00Z', size=3),  # set needs a tracked account
    ]
    request(path, 'never', '2026-10-25T09:00:00Z')
    refusals.append(request(path, 'moved', '2026-10-25T09:00:00Z', into=merged.anchor))  # ignored, not seen
    for done, said in refusals:
        assert done is False
        assert said.endswith('.') and said.count('. ') == 0, said  # one sentence
    assert account(path, moved_reset).size == accounts.PLAN_SIZES['pro']


def test_a_corrupt_registry_loads_empty(path):
    path.parent.mkdir(parents=True)
    for text in ('not json', '[]', '{"version": 1, "accounts": "none"}', '\x00\xff'):
        path.write_text(text, encoding='utf-8')
        assert accounts.load(path) == accounts.Registry()
    path.write_text(json.dumps({'version': 1, 'newest': None, 'accounts': [
        {'anchor': 'x', 'state': 'seen'}, {'anchor': 5, 'state': 'odd'}, 7]}), encoding='utf-8')
    assert accounts.load(path).accounts == ()
    path.write_bytes(b'\xff\xfe\x00garbage')
    assert accounts.load(path) == accounts.Registry()
    assert accounts.load(path.parent / 'missing.json') == accounts.Registry()


def test_a_writer_never_saves_over_a_registry_it_cannot_read(path):
    """Review C-F5: a reading, a Fable reading or a request on a registry that does not parse refuses, file kept;
    only a missing registry starts empty."""
    path.parent.mkdir(parents=True)
    for garbage in (b'\xff\xfe\x00garbage', b'not json', b'{"version": 1, "accounts": "none"}'):
        path.write_bytes(garbage)
        with pytest.raises(Refusal, match='accounts registry .* cannot be read'):
            read(path, RESET_A, at=stamp())
        with pytest.raises(Refusal, match='cannot be read'):
            accounts.record_fable(path, window(10.0, RESET_A), RESET_A, stamp())
        assert path.read_bytes() == garbage
    assert read(path.parent / 'missing.json', RESET_A, at=stamp()) is not None


def test_a_request_keeps_an_entry_this_version_cannot_parse(path):
    read(path, RESET_A)
    track(path, RESET_A)
    data = json.loads(path.read_text(encoding='utf-8'))
    data['accounts'].append({**data['accounts'][0], 'anchor': accounts.anchor_of(RESET_B), 'state': 'paused'})
    path.write_text(json.dumps(data), encoding='utf-8')
    before = path.read_bytes()
    with pytest.raises(Refusal, match='cannot be read'):
        request(path, 'retire', RESET_A)
    assert path.read_bytes() == before


def test_accounts_path_prefers_env_then_process_then_home(monkeypatch, tmp_path):
    assert accounts.accounts_path({'SINTER_ACCOUNTS': str(tmp_path / 'a.json')}) == tmp_path / 'a.json'
    monkeypatch.setenv('SINTER_ACCOUNTS', str(tmp_path / 'b.json'))
    assert accounts.accounts_path({}) == tmp_path / 'b.json'
    assert accounts.accounts_path() == tmp_path / 'b.json'
    monkeypatch.delenv('SINTER_ACCOUNTS')
    assert accounts.accounts_path({}) == Path.home() / '.claude' / 'sinter' / 'accounts.json'


def test_no_test_reaches_the_real_registry(tmp_path):
    assert accounts.accounts_path() == tmp_path / 'accounts.json'  # conftest's autouse fixture


def test_accounts_path_in_antigravity_layout(tmp_path, monkeypatch):
    monkeypatch.delenv('SINTER_ACCOUNTS', raising=False)
    here = tmp_path.joinpath('.gemini', 'config', 'plugins', 'sinter', 'skills', 'sessions', 'sessions_accounts.py')
    monkeypatch.setattr(accounts, '__file__', str(here))
    assert accounts.accounts_path({}) == tmp_path / '.gemini' / 'sinter' / 'accounts.json'
