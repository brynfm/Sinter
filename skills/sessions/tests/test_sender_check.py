"""j325 S1 T15 (R2, R20, R23; rev 2.4 I2, I3; rev 2.5 N2; Q6; Ruling F5): the sender check core. In process, fake
stores; conftest resets SENDER and the per-process store, points {pi_state} and the store root at temp folders."""
import builtins
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

import outside_hook_core as core
import outside_hook_privacy as privacy
import sessions_high_water as high_water
import sessions_outside_rows as outside_rows
import sessions_sender_check as check
from sessions_accounts import Account, account_key, Registry
from sessions_base import Refusal
from sessions_store import title_of

SKILL = Path(__file__).resolve().parent.parent / 'skill'
CLAUDE = '0b1c2d3e-4f50-4617-8293-a4b5c6d7e8f9'  # a Claude conversation id
PI_ROW = 'pi-0123456789abcdef'
AG_ROW = 'ag-fedcba9876543210'
IDENTITY = 'a' * 64  # a machine-trusted entry's identity_of hex
SECRET = 'payroll export of the north office: 4 rows'


class Store:
    """A trusted store: one rule for every level, every destination `trust`; records what it is asked."""

    def __init__(self, rule='org', trust='machine'):
        self.trusted, self.reason = True, None
        self.rule, self.trust, self.asked = rule, trust, []

    def trust_for_fields(self, fields):
        self.asked.append(('fields', fields))
        return self.trust

    def trust_for_identity(self, identity):
        self.asked.append(('identity', identity))
        return self.trust

    def rule_for(self, level):
        self.asked.append(('rule', level))
        return self.rule

    def floor_for_root(self, root):
        return None


class Row(NamedTuple):
    session_id: str
    name: str | None


def never(*args):
    raise AssertionError('called')


def account(anchor=1000):
    return Account(anchor=anchor, state='tracked', name=None, plan='max', size=None, first_seen='', last_seen='',
                   history=(), seven_day=None, five_hour=None, at='', switched_in_at=None, snoozed_at=None)


def refusal(level, rule, recipients):
    with pytest.raises(Refusal) as raised:
        check.check_free_text(level, lambda store: recipients, lambda: Store(rule))
    return str(raised.value)


def pi_state(row, data):
    """A Pi state file for `row` under the test's {pi_state}; returns its folder."""
    folder = outside_rows.state_folder(outside_rows.PI, os.environ)
    path = core.state_file(folder, row)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')
    return folder


def opened(monkeypatch):
    """Every path opened from here on (builtins, io, os): the list fills as the code runs."""
    seen = []
    for module in (builtins, io, os):
        real = module.open

        def spy(file, *args, _real=real, **kwargs):
            seen.append(os.fspath(file) if isinstance(file, (str, os.PathLike)) else repr(file))
            return _real(file, *args, **kwargs)
        monkeypatch.setattr(module, 'open', spy)
    return seen


def test_untainted_sender_passes():
    below = [check.Recipient('claude', 'open', below_every_rule=True), check.Recipient('pi-a', 'open')]
    assert check.check_free_text(None, lambda store: below, lambda: Store('machine')) is None


def test_untainted_sender_never_opens_store():
    assert check.check_free_text(None, never, never) is None


def test_sender_gate_opens_store_once(monkeypatch):
    opens = []
    monkeypatch.setattr(privacy, 'current_store', lambda: opens.append(1) or Store('open'))
    for _ in range(3):
        check.check_free_text('own', lambda store: [check.Recipient('pi-a', 'open')], check.process_store)
    assert opens == [1]
    assert check.process_store() is check.process_store()


def test_tainted_to_open_refused_names_both():
    said = refusal('personal', 'org', [check.Recipient('pi-a', 'org'), check.Recipient('pi-b', 'open')])
    assert said == check.SENDER_TAINTED.format(level='personal', rule='org', name='pi-b', trust='open')
    assert 'personal' in said and 'org or higher' in said and 'pi-b is open' in said
    for trust in ('org', 'machine'):  # at or above the rule: free text goes
        assert check.check_free_text('personal', lambda store: [check.Recipient('pi-a', trust)],
                                     lambda: Store('org')) is None


def test_claude_recipient_below_every_rule():
    assert check.CLAUDE_BELOW_EVERY_RULE is True
    store = Store(rule='open', trust='machine')
    for row_id in (CLAUDE, None):
        recipient = check.recipient_for_session(row_id, store)
        assert recipient.below_every_rule
        for level in privacy.LEVELS:  # even the lowest rule refuses a Claude reader (R2)
            said = refusal(level, 'open', [recipient])
            assert said == check.SENDER_TAINTED.format(level=level, rule='open', name=recipient.name,
                                                       trust=check.BELOW_EVERY_RULE)
    assert check.recipient_for_session(CLAUDE, store, 'dev').name == 'dev'
    assert store.asked == []


def test_broadcast_any_below_refuses():
    store = Store(rule='open')
    rows = [Row(PI_ROW, 'pi:dev'), Row(AG_ROW, None)]
    found = check.broadcast_recipients(rows, Registry(), store)
    assert found[:2] == [check.Recipient('pi:dev', 'open'), check.Recipient(AG_ROW, 'open')]
    with pytest.raises(Refusal):  # every row at the rule: Claude still reads the board (I1, R12)
        check.check_free_text('own', lambda view: check.broadcast_recipients(rows, Registry(), view), lambda: store)
    with_account = Registry(accounts=(account(),))
    found = check.broadcast_recipients(rows, with_account, store)
    named = [recipient for recipient in found[2:] if account_key(1000) in recipient.name]
    assert len(named) == 1 and named[0].below_every_rule  # every Claude account named
    said = refusal('own', 'open', found)
    assert named[0].name in said and check.BELOW_EVERY_RULE in said
    said = refusal('own', 'org', check.broadcast_recipients(rows, Registry(), store))  # any reader below
    assert 'pi:dev is open' in said
    with_claude_row = [*rows, Row(CLAUDE, 'lead')]
    assert 'lead is ' + check.BELOW_EVERY_RULE in refusal(
        'own', 'open', check.broadcast_recipients(with_claude_row, Registry(), store))


def test_broadcast_empty_registry_refused():
    """I1 (R12): a registry missing, moved or unreadable loads empty; a tainted broadcast still meets a Claude reader,
    even with every row at the rule."""
    rows = [Row(PI_ROW, 'pi:dev'), Row(AG_ROW, None)]
    with pytest.raises(Refusal) as raised:
        check.check_free_text('own', lambda view: check.broadcast_recipients(rows, Registry(), view),
                              lambda: Store('open'))
    assert str(raised.value) == check.SENDER_TAINTED.format(level='own', rule='open', name=check.CLAUDE_EVERY,
                                                            trust=check.BELOW_EVERY_RULE)


def test_broadcast_no_rows_refused():
    """I1 (R12): no registered reader and no registry: refused at every rule."""
    for rule in privacy.TRUSTS:
        with pytest.raises(Refusal, match=check.CLAUDE_EVERY):
            check.check_free_text('own', lambda view: check.broadcast_recipients([], Registry(), view),
                                  lambda: Store(rule))


def test_external_harness_one_constant():
    """M1: the harness an `external:` id names is defined once (the record writer's) and imported here."""
    assert check.EXTERNAL_HARNESS == high_water.record_harness('external:helper') == high_water.EXTERNAL_HARNESS
    assert check.EXTERNAL_HARNESS in check.SENDER_HARNESSES
    assert "'external'" not in Path(check.__file__).read_text(encoding='utf-8')


def test_no_store_rule_machine():
    assert privacy.current_store().reason == 'absent'  # conftest: the store root is a missing temp folder
    with pytest.raises(Refusal) as raised:
        check.check_free_text('own', lambda store: [check.Recipient('pi-a', 'org')], check.process_store)
    assert str(raised.value) == check.SENDER_TAINTED.format(level='own', rule='machine', name='pi-a', trust='org')
    assert check.check_free_text('own', lambda store: [check.Recipient('pi-a', 'machine')],
                                 check.process_store) is None


def test_pi_recipient_without_identity_open():
    store = Store(rule='open', trust='machine')
    assert check.recipient_for_session(PI_ROW, store) == check.Recipient(PI_ROW, 'open')  # no state file at all
    pi_state(PI_ROW, {core.KEY_PROJECT: str(Path.cwd())})
    assert check.recipient_for_session(PI_ROW, store, 'pi:dev') == check.Recipient('pi:dev', 'open')
    assert store.asked == []


def test_pi_recipient_model_key_never_trust_source(monkeypatch):
    store = Store(rule='open', trust='machine')  # every fields lookup: a machine-trusted entry
    folder = pi_state(PI_ROW, {core.KEY_MODEL: 'local/llama', core.KEY_PROJECT: str(Path.cwd())})
    seen = opened(monkeypatch)
    assert check.recipient_for_session(PI_ROW, store) == check.Recipient(PI_ROW, 'open')
    assert store.asked == [] and not [path for path in seen if path.startswith(str(folder))]


def test_pi_recipient_identity_ignored_in_s1(monkeypatch):
    assert core.KEY_IDENTITY == 'identity'  # named now for S2 (R23)
    store = Store(rule='open', trust='machine')
    folder = pi_state(PI_ROW, {core.KEY_IDENTITY: IDENTITY, core.KEY_PROJECT: str(Path.cwd())})
    seen = opened(monkeypatch)
    recipient = check.recipient_for_session(PI_ROW, store)
    assert recipient == check.Recipient(PI_ROW, 'open')
    assert store.asked == []  # the store is never asked for the claimed identity
    assert not [path for path in seen if path.startswith(str(folder))]  # the state file is never opened
    with pytest.raises(Refusal):
        check.check_free_text('own', lambda view: [check.recipient_for_session(PI_ROW, view)], lambda: Store('org'))


def test_ag_recipient_open():
    store = Store(rule='open', trust='machine')
    assert check.recipient_for_session(AG_ROW, store) == check.Recipient(AG_ROW, 'open')
    assert check.recipient_for_session('external:helper', store) == check.Recipient('external:helper', 'open')
    assert store.asked == []


def test_title_for_tainted_is_code_made(monkeypatch):
    assert check.title_for(SECRET) == title_of(SECRET)  # no gate ran
    monkeypatch.setattr(check, 'SENDER', check.Sender('pi', PI_ROW, None))
    assert check.title_for(SECRET) == title_of(SECRET)  # a sender with no level
    monkeypatch.setattr(check, 'SENDER', check.Sender('pi', PI_ROW, 'personal'))
    title = check.title_for(SECRET)
    assert title == 'pi work: sender read personal data'
    assert not [word for word in ('payroll', 'export', 'north', 'office', 'rows') if word in title]  # no sender text


def test_title_for_unknown_harness_refuses(monkeypatch):
    """A harness outside the fixed set gets no title at all (fail-closed): it joins SENDER_HARNESSES first (Q6)."""
    monkeypatch.setattr(check, 'SENDER', check.Sender('codex', 'codex-1', 'own'))
    with pytest.raises(ValueError, match='codex'):
        check.title_for(SECRET)


def test_is_sender_title_matches_every_code_made_title(monkeypatch):
    assert check.SENDER_HARNESSES == (outside_rows.PI, outside_rows.AG, high_water.EXTERNAL_HARNESS)
    made = set()
    for harness in check.SENDER_HARNESSES:
        for level in privacy.LEVELS:
            monkeypatch.setattr(check, 'SENDER', check.Sender(harness, None, level))
            made.add(check.title_for(SECRET))
    assert len(made) == len(check.SENDER_HARNESSES) * len(privacy.LEVELS)
    assert all(check.is_sender_title(title) for title in made)
    assert all(check.is_sender_title(title_of(title)) for title in made)  # the store's re-clean leaves it whole
    for ordinary in (SECRET, 'Fix the board refresh', 'pi work', 'sender read own data', title_of('')):
        assert not check.is_sender_title(title_of(ordinary))


@pytest.mark.parametrize('near_miss', ['codex work: sender read own data', 'pi work: sender read secret data',
                                       'PI Work: Sender Read Personal Data', '  pi  work:  sender read own data ',
                                       '[tag] pi work: sender read own data', 'pi work: sender read own data.',
                                       'antigravity work:\tsender read restricted data'])
def test_is_sender_title_near_miss_still_hides(near_miss):
    """Q6, M2: a title holding SENDER_TITLE's shape anywhere (a harness added later, an edit, a prefix tag, a trailing
    period) still hides its body."""
    assert check.is_sender_title(near_miss)


def test_sender_check_imports_first():
    """Ruling F5: a fresh interpreter imports the module first (no import cycle)."""
    code = f'import sys; sys.path.insert(0, sys.argv[1]); import {check.__name__}; print("ok")'
    ran = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(SKILL)], capture_output=True, text=True,
                         timeout=60)
    assert ran.returncode == 0 and ran.stdout.strip() == 'ok', ran.stderr[-2000:]
