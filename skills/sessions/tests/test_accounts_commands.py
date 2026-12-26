"""Tests for the account commands (usage accounts, j276 task 2): `usage` feeds the machine-wide registry,
`requests` applies an account request, `account` lists accounts and writes such a request."""
import json
import os
import re
from datetime import timedelta

import pytest

import sessions
from sessions_store import StoreLinked
import sessions_accounts as accounts
import sessions_store as store
import sessions_usage
from helpers import NOW, SID_A, SID_C, START, alive, cli, coordinated, coordinator_file, crew, link_folder, me, project

NOW_MS = 1791316800000  # NOW, in milliseconds
READ_AT = '2026-10-06T19:00:00Z'
RESETS = '2026-10-09T15:00:00Z'  # a Friday
OTHER_RESETS = '2026-10-12T08:00:00Z'
PERCENT = {'percentUsed': 40.0, 'resetsAt': RESETS}
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
NAMING = re.compile(r'\d+-[0-9a-f]{4}\.json')


def registry_path(root):
    return accounts.accounts_path({})


def registry(root):
    return accounts.load(registry_path(root))


def seed(root, resets=RESETS, percent=40.0, at=READ_AT):
    """An account the registry has seen: another session's reading, before the command under test."""
    return accounts.record_reading(registry_path(root), {'percentUsed': percent, 'resetsAt': resets}, None, at, None)


def usage(root, sid=SID_A, pid=100, **options):
    return sessions.run_usage(root, me(root, sid=sid, pid=pid), NOW, **options)


def requests_folder(root):
    return project(root) / '.claude' / 'session-roles' / 'dashboard' / 'requests'


def ask(root, name, body):
    path = requests_folder(root) / f'{name}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding='utf-8')
    return path


def requests(root, capsys):
    capsys.readouterr()
    assert sessions.run_requests(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def coordinate(root):
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=DAY, grants={})


def account_run(root, *words, plan=None, size=None, name=None, into=None, env=None, state_of=alive):
    return sessions.run_account(root, env or me(root), NOW, list(words), plan, size, name, into, state_of=state_of)


def test_usage_records_into_the_registry(tmp_path):
    crew(tmp_path)
    assert usage(tmp_path, seven_day=42.0, seven_day_resets=RESETS, five_hour=10.0,
                 five_hour_resets='2026-10-06T23:00:00Z') == 0
    [account] = registry(tmp_path).accounts
    assert account.state == 'seen'
    assert account.seven_day == {'percentUsed': 42.0, 'resetsAt': RESETS}
    assert account.five_hour == {'percentUsed': 10.0, 'resetsAt': '2026-10-06T23:00:00Z'}


def test_a_five_hour_only_reading_joins_the_account_this_session_last_reported(tmp_path):
    crew(tmp_path)
    usage(tmp_path, seven_day=42.0, seven_day_resets=RESETS)
    sessions.run_usage(tmp_path, me(tmp_path), NOW + timedelta(minutes=5), five_hour=90.0,
                       five_hour_resets='2026-10-06T23:00:00Z')  # this session's stored reset
    [account] = registry(tmp_path).accounts
    assert account.five_hour['percentUsed'] == 90.0


def test_a_reading_with_no_known_weekly_reset_records_no_account(tmp_path):
    crew(tmp_path)
    assert usage(tmp_path, five_hour=90.0) == 0
    assert registry(tmp_path).accounts == ()


def test_usage_saves_its_row_when_the_registry_is_unwritable(tmp_path, monkeypatch, capsys):
    crew(tmp_path)
    blocked = tmp_path / 'blocked'
    blocked.mkdir()
    monkeypatch.setenv('SINTER_ACCOUNTS', str(blocked))  # a folder where the file belongs
    assert usage(tmp_path, seven_day=42.0, seven_day_resets=RESETS) == 0
    out = capsys.readouterr().out  # the registry refusal is told, the row still saved
    assert 'cannot be read' in out and 'nothing written' in out
    assert out.endswith('Usage saved.\n')
    with sessions._writing(project(tmp_path)) as conn:
        assert store.newest_usage(conn)['sevenDay'] == {'percentUsed': 42.0, 'resetsAt': RESETS}


def test_usage_saves_its_row_when_the_registry_stays_locked(tmp_path, monkeypatch):
    crew(tmp_path)

    def locked(*arguments):
        raise sessions.Refusal(accounts.REGISTRY_BUSY)

    monkeypatch.setattr(sessions_usage, 'record_reading', locked)
    assert usage(tmp_path, seven_day=42.0, seven_day_resets=RESETS) == 0
    with sessions._writing(project(tmp_path)) as conn:
        assert store.newest_usage(conn)['sevenDay']['percentUsed'] == 42.0


def test_requests_apply_an_account_request(tmp_path, capsys):
    coordinate(tmp_path)
    anchor = seed(tmp_path).anchor
    ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'account': {'action': 'track', 'anchor': anchor,
                                                                'plan': 'max'}})
    [reply] = requests(tmp_path, capsys)
    assert reply['id'] == f'{NOW_MS}-a1b2' and reply['ok'] is True and reply['said'].startswith('Tracking ')
    [account] = registry(tmp_path).accounts
    assert (account.state, account.plan, account.size) == ('tracked', 'max', 5.0)
    assert list(requests_folder(tmp_path).iterdir()) == []


def test_a_teams_seat_tracks_with_its_seat_size(tmp_path, capsys):
    # The user, 2026-10-22: Claude Team seats, Standard and Premium; sizes from Anthropic's help centre ("What is the
    # Team plan?", read 2026-10-22: 1.25x and 6.25x Pro's per-session allowance).
    coordinate(tmp_path)
    anchor = seed(tmp_path).anchor
    ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'account': {'action': 'track', 'anchor': anchor,
                                                                'plan': 'teams-premium'}})
    requests(tmp_path, capsys)
    [account] = registry(tmp_path).accounts
    assert (account.state, account.plan, account.size, account.name) == ('tracked', 'teams-premium', 6.25,
                                                                         'Teams Premium')
    assert (accounts.PLAN_SIZES['teams-standard'], accounts.PLAN_LABELS['teams-standard']) == (1.25, 'Teams Standard')


def test_a_refused_account_request_says_why(tmp_path, capsys):
    coordinate(tmp_path)
    ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'account': {'action': 'track', 'anchor': 1, 'plan': 'pro'}})
    [reply] = requests(tmp_path, capsys)
    assert reply['ok'] is False and reply['said'].startswith('refused: ')


def test_mixed_request_is_refused(tmp_path, capsys):
    coordinate(tmp_path)
    anchor = seed(tmp_path).anchor
    ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'total': 4,
                                     'account': {'action': 'track', 'anchor': anchor, 'plan': 'pro'}})
    [reply] = requests(tmp_path, capsys)
    assert reply == {'id': f'{NOW_MS}-a1b2', 'ok': False, 'said': 'refused: an account request changes nothing else'}
    assert registry(tmp_path).accounts[0].state == 'seen'


def test_an_account_request_leaves_the_coordinators_record_alone(tmp_path, capsys, monkeypatch):
    coordinate(tmp_path)
    anchor = seed(tmp_path).anchor
    saved = []
    monkeypatch.setattr(sessions_usage, '_save_coordinator', lambda *arguments: saved.append(arguments))
    ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'account': {'action': 'never', 'anchor': anchor}})
    assert requests(tmp_path, capsys)[0]['ok'] is True
    assert saved == []


def test_an_account_request_with_an_unwritable_registry_is_refused_not_a_crash(tmp_path, capsys, monkeypatch):
    coordinate(tmp_path)
    anchor = seed(tmp_path).anchor
    blocked = tmp_path / 'blocked'
    blocked.mkdir()
    monkeypatch.setenv('SINTER_ACCOUNTS', str(blocked))
    ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'account': {'action': 'never', 'anchor': anchor}})
    [reply] = requests(tmp_path, capsys)
    assert reply['ok'] is False and reply['said'].startswith('refused: ')


def tracked_pair(root):
    first, second = seed(root, RESETS), seed(root, OTHER_RESETS, percent=10.0, at='2026-10-06T19:30:00Z')
    for anchor, plan in ((first.anchor, 'max'), (second.anchor, 'pro')):
        assert accounts.apply_request(registry_path(root), {'action': 'track', 'anchor': anchor, 'plan': plan},
                                      NOW)[0]
    return first, second


def test_account_list_prints_each(tmp_path, capsys):
    crew(tmp_path)
    first, second = tracked_pair(tmp_path)
    capsys.readouterr()
    assert account_run(tmp_path) == 0
    level, *lines = capsys.readouterr().out.splitlines()
    assert level.startswith('Level: not recorded.') and len(lines) == 2
    by_key = {line.split()[0]: line for line in lines}
    assert set(by_key) == {accounts.account_key(first.anchor), accounts.account_key(second.anchor)}
    line = by_key[accounts.account_key(first.anchor)]
    for part in ('tracked', 'Max', 'plan max', 'size 5', 'used 40%', 'resets'):
        assert part in line
    in_use = [line for line in lines if line.endswith('in use')]
    assert in_use == [by_key[accounts.account_key(second.anchor)]]  # the newer reading
    capsys.readouterr()
    assert account_run(tmp_path, 'list') == 0
    assert len(capsys.readouterr().out.splitlines()) == 3


def test_account_list_with_no_account_says_so(tmp_path, capsys):
    crew(tmp_path)
    assert account_run(tmp_path) == 0
    assert capsys.readouterr().out.splitlines()[1].startswith('No account')


def written(root):
    files = sorted(requests_folder(root).iterdir())
    assert len(files) == 1 and NAMING.fullmatch(files[0].name)
    return json.loads(files[0].read_text(encoding='utf-8')), files[0]


def test_account_track_writes_a_request(tmp_path, capsys):
    crew(tmp_path)
    account = seed(tmp_path)
    capsys.readouterr()
    assert account_run(tmp_path, 'track', accounts.account_key(account.anchor), plan='ultra', name='Work') == 0
    body, path = written(tmp_path)
    assert body == {'at': NOW_MS, 'account': {'action': 'track', 'anchor': account.anchor, 'plan': 'ultra',
                                              'name': 'Work'}}
    assert path.name.startswith(f'{NOW_MS}-')
    out = capsys.readouterr().out
    assert out.startswith('Requested: ')


def test_an_account_request_says_when_it_applies(tmp_path, capsys):
    coordinate(tmp_path)
    key = accounts.account_key(seed(tmp_path).anchor)
    capsys.readouterr()
    assert account_run(tmp_path, 'never', key) == 0
    assert capsys.readouterr().out.endswith('; the coordinator mod applies it within a minute.\n')
    minutes = int(sessions_usage.REQUEST_MAX_AGE.total_seconds() // 60)
    waits = (f'; no coordinator runs in this project now: one that starts within {minutes} minutes applies it, '
             'else it lapses.\n')
    assert account_run(tmp_path, 'never', key, state_of=lambda pid, start: sessions.State.GONE) == 0
    assert capsys.readouterr().out.endswith(waits)
    other = tmp_path / 'other'
    crew(other)  # no coordinator at all
    key = accounts.account_key(seed(other).anchor)
    capsys.readouterr()
    assert account_run(other, 'never', key) == 0
    assert capsys.readouterr().out.endswith(waits)


def test_an_account_request_waits_while_the_registry_stays_locked(tmp_path, capsys, monkeypatch):
    coordinate(tmp_path)
    anchor = seed(tmp_path).anchor
    path = ask(tmp_path, f'{NOW_MS}-a1b2', {'at': NOW_MS, 'account': {'action': 'never', 'anchor': anchor}})

    def locked(*arguments):
        raise sessions.Refusal(accounts.REGISTRY_BUSY)

    monkeypatch.setattr(sessions_usage, 'apply_request', locked)
    assert requests(tmp_path, capsys) == []  # no reply: the side bar keeps it pending
    assert path.exists()
    monkeypatch.setattr(sessions_usage, 'apply_request', accounts.apply_request)
    [reply] = requests(tmp_path, capsys)
    assert reply['ok'] is True and not path.exists()
    assert registry(tmp_path).accounts[0].state == 'ignored'


def test_a_request_the_mod_applies_is_the_one_the_command_wrote(tmp_path, capsys):
    coordinate(tmp_path)
    account = seed(tmp_path)
    assert account_run(tmp_path, 'track', str(account.anchor), plan='pro') == 0
    capsys.readouterr()
    [reply] = requests(tmp_path, capsys)
    assert reply['ok'] is True
    assert registry(tmp_path).accounts[0].state == 'tracked'


def test_an_account_is_found_by_key_name_or_anchor_number(tmp_path):
    crew(tmp_path)
    first, _ = tracked_pair(tmp_path)
    for which in (accounts.account_key(first.anchor), 'max', str(first.anchor)):
        for stale in requests_folder(tmp_path).glob('*.json') if requests_folder(tmp_path).is_dir() else ():
            stale.unlink()
        assert account_run(tmp_path, 'set', which, size=7.0) == 0
        assert written(tmp_path)[0]['account']['anchor'] == first.anchor


def test_not_now_and_never_and_reset_and_retire_write_their_actions(tmp_path):
    crew(tmp_path)
    account = seed(tmp_path)
    key = accounts.account_key(account.anchor)
    for word, action in (('not-now', 'notNow'), ('never', 'never'), ('reset', 'reset'), ('retire', 'retire')):
        for stale in requests_folder(tmp_path).glob('*.json') if requests_folder(tmp_path).is_dir() else ():
            stale.unlink()
        assert account_run(tmp_path, word, key) == 0
        assert written(tmp_path)[0]['account'] == {'action': action, 'anchor': account.anchor}


def test_moved_names_the_tracked_account_it_merges_into(tmp_path):
    crew(tmp_path)
    tracked, other = tracked_pair(tmp_path)
    assert account_run(tmp_path, 'moved', accounts.account_key(other.anchor),
                       into=accounts.account_key(tracked.anchor)) == 0
    assert written(tmp_path)[0]['account'] == {'action': 'moved', 'anchor': other.anchor, 'into': tracked.anchor}


def test_unknown_account_is_refused(tmp_path):
    crew(tmp_path)
    seed(tmp_path)
    with pytest.raises(sessions.Refusal, match='No account'):
        account_run(tmp_path, 'track', 'nonesuch', plan='pro')
    assert not requests_folder(tmp_path).exists()


@pytest.mark.parametrize('words, options, why', [
    (('track', 'KEY'), {}, 'plan'),
    (('set', 'KEY'), {}, 'set needs'),
    (('moved', 'KEY'), {}, 'into'),
    (('track',), {'plan': 'pro'}, 'which'),
    (('explode', 'KEY'), {}, 'one of'),
    (('track', 'KEY'), {'plan': 'huge'}, 'plan is one of'),
])
def test_a_request_the_registry_would_refuse_is_refused_here(tmp_path, words, options, why):
    crew(tmp_path)
    key = accounts.account_key(seed(tmp_path).anchor)
    with pytest.raises(sessions.Refusal, match=why):
        account_run(tmp_path, *[key if word == 'KEY' else word for word in words], **options)
    assert not requests_folder(tmp_path).exists()


def test_the_command_line_reaches_account(tmp_path, capsys):
    crew(tmp_path)
    anchor = seed(tmp_path).anchor
    key = accounts.account_key(anchor)
    session = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    assert cli(tmp_path, 'account', 'track', key, '--plan', 'max', '--name', 'Work', **session) == 0
    assert written(tmp_path)[0]['account'] == {'action': 'track', 'anchor': anchor, 'plan': 'max', 'name': 'Work'}
    capsys.readouterr()
    assert cli(tmp_path, 'account', **session) == 0
    assert key in capsys.readouterr().out


def test_an_old_plan_key_on_the_command_line_requests_its_new_plan(tmp_path):
    # j74: Max 5x and Max 20x became Max and Ultra; an old command still works and asks for the new key.
    crew(tmp_path)
    anchor = seed(tmp_path).anchor
    session = {'CLAUDE_CODE_SESSION_ID': SID_A, 'CLAUDE_PID': '100'}
    assert cli(tmp_path, 'account', 'track', accounts.account_key(anchor), '--plan', 'max20x', **session) == 0
    assert written(tmp_path)[0]['account'] == {'action': 'track', 'anchor': anchor, 'plan': 'ultra'}


def test_requests_take_only_the_side_bars_files_from_a_folder_of_their_own(tmp_path, capsys):
    coordinate(tmp_path)
    home = tmp_path / 'made-up-home'
    home.mkdir()
    kept = [home / 'settings.json', home / f'{NOW_MS}-a1b2.json']
    for path in kept:
        path.write_text('mine', encoding='utf-8')
    folder = requests_folder(tmp_path)
    folder.parent.mkdir(parents=True, exist_ok=True)
    link_folder(folder, home)
    with pytest.raises(StoreLinked, match='is a link'):
        requests(tmp_path, capsys)
    assert [path.read_text(encoding='utf-8') for path in kept] == ['mine', 'mine']
    os.rmdir(folder) if os.name == 'nt' else folder.unlink()
    other = ask(tmp_path, 'settings', {'at': NOW_MS})
    assert requests(tmp_path, capsys) == []
    damaged = ask(tmp_path, f'{NOW_MS}-a1b2', 'not a request')
    [reply] = requests(tmp_path, capsys)
    assert reply['said'] == 'unreadable' and other.exists() and not damaged.exists()
