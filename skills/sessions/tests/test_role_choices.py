"""Project-local role selection. A switch is a request, never an approval."""
import itertools
from dataclasses import replace

import pytest

from sessions_role_choices import Evidence, Member, Policy, Selection, choose


def member(name, project='one', role=16, generation=1):
    return Member(project, role, name, generation)


A = member('first')
B = member('second')
C = member('third')
NEED = frozenset({'build', 'git'})
OK = Evidence(A, 100, NEED, True, True, True, 'ok', 'shared')
SPARE = replace(OK, member=B, pool='other')
LOCAL = replace(OK, member=C, allowance='unmetered', pool='')
DEFAULT = Policy('one', 16, 1, 'suggest', (A, B, C))
INPUT = Selection('one', 16, 2, A, (A, B, C), NEED, True, True, True)


def pick(*observations, mode='suggest', ask=None, start=INPUT, policy=DEFAULT, now=100):
    return choose(start, replace(policy, mode=mode), observations or (OK, SPARE, LOCAL), now, requested=ask)


def test_keep_current_even_if_a_preferred_session_is_also_idle():
    for order in itertools.permutations(DEFAULT.allowed):
        result = pick(mode='automatic', policy=replace(DEFAULT, allowed=order))
        assert result.action == 'keep' and result.target is None


def test_suggestions_explain_without_passing_approval():
    for key, active in [('allowance', replace(OK, allowance='low')),
                        ('capability', replace(OK, capabilities=frozenset({'git'}))),
                        ('capacity', replace(OK, capacity=False))]:
        result = pick(active, SPARE)
        assert result.action == 'suggest' and result.reason == key and result.target == B
        assert pick(active, SPARE, mode='manual').target is None
        assert pick(active, SPARE, mode='automatic').action == 'request'


def test_requested_handoff_never_becomes_automatic_and_never_substitutes_another_target():
    for mode in ('manual', 'suggest', 'automatic'):
        result = pick(mode=mode, ask=B)
        assert result.action == 'confirm' and result.target == B and result.reason == 'selected'
        assert pick(mode=mode, ask=A).action == 'keep'
        assert pick(mode=mode, ask=member('unverified')).target is None
        assert pick(OK, replace(SPARE, budget=False), LOCAL, mode=mode, ask=B).target is None


def test_same_allowance_is_not_new_capacity_and_order_comes_from_owner():
    empty = replace(OK, allowance='empty')
    for order in itertools.permutations((empty, replace(SPARE, pool='shared'), LOCAL)):
        assert pick(*order, mode='automatic').target == C
    assert pick(empty, LOCAL, SPARE, mode='automatic').target == B
    assert pick(empty, LOCAL, SPARE, policy=replace(DEFAULT, allowed=(C, A, B))).target == C
    assert pick(empty, replace(SPARE, pool='shared'), mode='automatic').target is None
    assert pick(empty, replace(SPARE, pool='shared'), ask=B).target is None


@pytest.mark.parametrize('override', [
    {'capacity': None}, {'capacity': 1}, {'budget': False}, {'budget': 1}, {'permitted': None},
    {'permitted': False}, {'allowance': 'unknown'}, {'allowance': 'low'}, {'allowance': 'empty'},
    {'allowance': 'ok', 'pool': ''}, {'allowance': 'unexpected'}, {'allowance': 'unmetered', 'pool': 'a'},
    {'observed': 101}, {'observed': 39}, {'observed': True}, {'capabilities': frozenset({'git'})},
])
def test_no_automatic_or_unverified_manual_target(override):
    evidence = replace(SPARE, **override)
    for ask in (B, None):
        assert pick(replace(OK, allowance='low'), evidence, mode='automatic', ask=ask).target is None


@pytest.mark.parametrize('other', [
    member('second', project='two'), member('second', role=3), member('second', generation=2),
    member('second', generation=True), member('second', role=16.0), member('first', generation=3)
])
def test_different_scope_or_run_cannot_reuse_membership(other):
    assert pick(ask=other).target is None
    assert pick(replace(OK, allowance='empty'), replace(SPARE, member=other), mode='automatic').target is None


def test_switch_requires_fresh_active_and_verified_role_even_for_manual_calls():
    for active in (replace(OK, allowance='unknown'), replace(OK, observed=12), None):
        data = (active, SPARE) if active else (SPARE,)
        for mode in ('automatic', 'suggest', 'manual'):
            assert pick(*data, mode=mode).target is None
            assert pick(*data, mode=mode, ask=B).target is None
    for changes in ({'certain': False}, {'open': False}, {'revision': 0}, {'active': None},
                    {'eligible': (B, C)}, {'eligible': (A, A, B)}, {'role': 5}, {'project': 'two'}):
        assert pick(ask=B, start=replace(INPUT, **changes)).target is None


def test_no_interruption_in_flight_and_no_automatic_resume_after_restart():
    low = replace(OK, allowance='low')
    for mode in ('manual', 'suggest', 'automatic'):
        result = pick(low, SPARE, start=replace(INPUT, safe=False), mode=mode, ask=B)
        assert result.target is None and result.reason == 'handoff'
    assert pick(low, SPARE, mode='automatic', start=replace(INPUT, safe=False)).target is None
    assert pick(low, SPARE, mode='automatic', start=replace(INPUT, active=None)).target is None


def test_no_automatic_crossing_policy_or_duplicate_observations():
    low = replace(OK, allowance='low')
    for policy in (replace(DEFAULT, project='two'), replace(DEFAULT, role=17), replace(DEFAULT, revision=False),
                   replace(DEFAULT, allowed=(A,)), replace(DEFAULT, allowed=(B, C)),
                   replace(DEFAULT, allowed=(A, B, B)), replace(DEFAULT, allowed=(A, member('second', project='two')))):
        assert pick(low, SPARE, policy=policy, mode='automatic').target is None
    assert pick(low, SPARE, SPARE, mode='automatic').target is None
    assert pick(low, SPARE, mode='unexpected').target is None


def test_choice_is_bound_to_role_and_policy_revision_without_authorizing_any_change():
    low = replace(OK, allowance='low')
    result = pick(low, SPARE, mode='automatic')
    assert result.matches(INPUT, replace(DEFAULT, mode='automatic'))
    assert not result.matches(replace(INPUT, revision=3), replace(DEFAULT, mode='automatic'))
    assert not result.matches(INPUT, replace(DEFAULT, mode='automatic', revision=2))
    assert not result.matches(replace(INPUT, required=frozenset({'build'})), replace(DEFAULT, mode='automatic'))
    assert not result.matches(INPUT, replace(DEFAULT, mode='manual'))
    assert 'first' not in repr(result) and 'second' not in repr(result)


@pytest.mark.parametrize('denied', [{'budget': False}, {'permitted': False}, {'capacity': None}])
def test_depleted_pool_is_known_even_when_that_session_cannot_accept_work(denied):
    busy = replace(OK, capacity=False)
    warning = replace(LOCAL, allowance='empty', pool=SPARE.pool, **denied)
    for order in itertools.permutations((busy, SPARE, warning)):
        assert pick(*order, mode='automatic').target is None
        assert pick(*order, ask=B).target is None
    assert pick(busy, SPARE, replace(warning, observed=20)).target == B
    conflict = pick(OK, SPARE, replace(warning, pool=OK.pool))
    assert (conflict.action, conflict.reason) == ('hold', 'allowance')


@pytest.mark.parametrize('mode,manual', [('manual', B), ('suggest', None), ('automatic', None)])
def test_review_expires_and_must_be_repeated_for_changed_routes(mode, manual):
    low = replace(OK, allowance='low')
    policy = replace(DEFAULT, mode=mode)
    decision = choose(INPUT, policy, (low, SPARE, LOCAL), 100, requested=manual)
    assert decision.target == B
    assert decision.current(INPUT, policy, (SPARE, low, LOCAL), 160)
    assert not decision.current(INPUT, policy, (low, SPARE, LOCAL), 161)
    renewal = tuple(replace(row, observed=161) for row in (low, SPARE, LOCAL))
    assert decision.current(INPUT, policy, renewal, 162)
    assert not decision.current(INPUT, policy, (low, replace(SPARE, capacity=False), LOCAL), 101)
    assert not decision.current(INPUT, policy, (low, replace(SPARE, pool='changed'), LOCAL), 101)
    assert not decision.current(INPUT, policy, (replace(low, pool='moved'), SPARE, LOCAL), 101)
    assert not decision.current(INPUT, policy, (low, replace(SPARE, permitted=False)), 101)
    assert not decision.current(INPUT, policy, (low, replace(SPARE, budget=None)), 101)
    assert not decision.current(replace(INPUT, revision=3), policy, renewal, 162)
    assert not decision.current(INPUT, replace(policy, revision=2), renewal, 162)
    assert 'shared' not in repr(decision) and 'other' not in repr(decision)
