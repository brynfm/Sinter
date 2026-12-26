"""The Fable spend guard's verdict (j116, spec docs/2026-11-12-fable-spend-guard-spec.md D1, D2, D7, D8): the share
setting, the reading's record (read time, a probe that found no window), the verdict table, who counts as
unattended, `--refresh`, `--hook`, the board's `fableGuard` and the settings entries. Injected clock throughout."""
import io
import json
from datetime import timedelta
from pathlib import Path

import pytest

import sessions
import sessions_accounts as accounts
import sessions_fable as fable
from sessions_base import _stamp
from helpers import (NOW, SID_A, SID_B, START, cli, coordinated, coordinator_file, jsonl, me, message, patch_all, project,
                     write_record, write_transcript)

RESETS = '2026-10-09T15:00:00Z'  # the account's seven-day reset
AHEAD = _stamp(NOW + timedelta(days=3))  # a Fable reset still ahead
PASSED = _stamp(NOW - timedelta(minutes=1))
REPO = Path(__file__).resolve().parents[3]


def ago(**delta):
    return _stamp(NOW - timedelta(**delta))


def reading(percent, resets=AHEAD, read=None):
    return fable.Reading(percent=percent, resets_at=resets, read_at=ago(minutes=10) if read is None else read)


def decide(found, share=80, source='setting', unattended=False, headless=False):
    return fable.decide(found, share, source, unattended, NOW, headless=headless)


# -- the share setting (D1) ----------------------------------------------------------------------

@pytest.mark.parametrize('value, expected', [
    (None, (80, 'default')), ('', (80, 'default')), ('80', (80, 'setting')), (' 50 ', (50, 'setting')),
    ('0', (0, 'setting')), ('100', (100, 'setting')), ('abc', (80, 'unreadable')), ('101', (80, 'unreadable')),
    ('-5', (80, 'unreadable')), ('50%', (80, 'unreadable')), ('8.5', (80, 'unreadable'))])
def test_the_share_reads_the_setting_and_falls_back_to_the_default(value, expected):
    env = {} if value is None else {'SINTER_FABLE_SHARE': value}
    assert fable.read_share(env) == expected


def test_an_absent_or_unreadable_share_says_so_in_the_reason():
    assert decide(reading(40.0), source='unreadable')['reason'].endswith('; SINTER_FABLE_SHARE unreadable: 80')
    assert decide(reading(40.0), source='default')['reason'].endswith('; SINTER_FABLE_SHARE not set: 80')
    assert 'SINTER_FABLE_SHARE not set' not in decide(reading(40.0), source='setting')['reason']


# -- the Fable predicate: one rule in all four (M3; the same rows in fable.test.ts, rules.test.ts, test_status.py) ---

FABLE_ROWS = [
    ('fable', True), ('Fable', True), (' FABLE ', True), ('fable[1m]', True), ('fable-5-2', True), ('Fable-5-2[1m]', True),
    ('claude-fable-5', True), ('CLAUDE-FABLE-5-2[1m]', True), ('us.anthropic.claude-fable-5-v1', True),
    ('fables', False), ('fable5', False), ('fable_x', False), ('fable.x', False), ('xfable', False), ('not-fable', False),
    ('fable[1m]x', False), ('opus', False), ('claude-opus-5-5', False), ('inherit', False), ('', False)]


@pytest.mark.parametrize('model, expected', [*FABLE_ROWS, (None, False), (5, False)])
def test_the_fable_predicate(model, expected):
    assert fable.is_fable(model) is expected


# -- the verdict table (D2) -----------------------------------------------------------------------

@pytest.mark.parametrize('found, attended, unattended, state', [
    (reading(40.0), 'fable', 'fable', 'under'),  # fresh, under the share
    (reading(85.0), 'opus', 'opus', 'over'),  # fresh, over
    (reading(80.0), 'opus', 'opus', 'over'),  # at the share counts as over
    (reading(85.0, read=ago(hours=5)), 'opus', 'opus', 'over'),  # over and stale: held until its reset
    (reading(85.0, resets=PASSED, read=ago(days=5)), 'fable', 'opus', 'unknown'),  # over, but the week reset since
    (reading(40.0, read=ago(hours=3)), 'fable', 'opus', 'unknown'),  # stale
    (reading(40.0, read=ago(hours=2)), 'fable', 'fable', 'under'),  # exactly FABLE_FRESH old: still fresh
    (reading(40.0, read=ago(hours=2, seconds=1)), 'fable', 'opus', 'unknown'),
    (reading(40.0, resets=PASSED), 'fable', 'opus', 'unknown'),  # reset passed
    (fable.Reading(40.0, AHEAD, None), 'fable', 'opus', 'unknown'),  # an old record: no read time = stale
    (fable.Reading(None, None, ago(minutes=10)), 'fable', 'opus', 'unknown'),  # probed, no Fable window
    (None, 'fable', 'opus', 'unknown'),  # never read
])
def test_the_verdict_table(found, attended, unattended, state):
    for who, verdict in ((False, attended), (True, unattended)):
        result = decide(found, unattended=who)
        assert (result['verdict'], result['state'], result['unattended']) == (verdict, state, who), result


def test_the_verdict_object_carries_the_reading_and_the_share():
    result = decide(reading(85.0), share=80, source='setting')
    assert result == {'verdict': 'opus', 'state': 'over', 'percentUsed': 85.0, 'share': 80, 'shareSource': 'setting',
                      'readAt': ago(minutes=10), 'resetsAt': AHEAD, 'unattended': False,
                      'cause': 'share', 'reason': result['reason']}
    assert '85% >= share 80%' in result['reason'] and 'SINTER_FABLE_SHARE' in result['reason']
    assert decide(None)['percentUsed'] is None and decide(None)['readAt'] is None


def test_the_reasons_say_why():
    assert 'no Fable window' in decide(fable.Reading(None, None, ago(minutes=10)))['reason']
    assert 'no Fable reading' in decide(None)['reason']
    assert 'stale' in decide(reading(40.0, read=ago(hours=3)))['reason']
    assert 'reset' in decide(reading(40.0, resets=PASSED))['reason']
    assert 'unattended' in decide(None, unattended=True)['reason']


def test_share_0_is_opus_always_before_any_reading():
    for found in (None, reading(10.0), fable.Reading(None, None, ago(minutes=1))):
        result = decide(found, share=0)
        assert result['verdict'] == 'opus' and 'SINTER_FABLE_SHARE' in result['reason'], result


def test_share_100_never_puts_an_attended_session_on_opus():
    """I4: paying on purpose. Claude Code's own credit prompt asks the person; no one to ask -> opus as before."""
    assert decide(reading(99.0), share=100)['verdict'] == 'fable'
    attended = decide(reading(100.0), share=100)
    assert (attended['verdict'], attended['state']) == ('fable', 'over')
    assert 'share 100' in attended['reason'] and 'Claude Code asks' in attended['reason']
    assert decide(reading(120.0, read=ago(hours=5)), share=100)['verdict'] == 'fable'  # held over: still attended
    assert decide(reading(100.0), share=100, unattended=True)['verdict'] == 'opus'
    assert decide(reading(100.0), share=100, headless=True)['verdict'] == 'opus'
    assert decide(reading(100.0), share=99)['verdict'] == 'opus'


@pytest.mark.parametrize('found', [reading(40.0), reading(40.0, read=ago(hours=3)), reading(85.0), None,
                                   fable.Reading(None, None, ago(minutes=10))])
def test_a_headless_session_is_opus_whatever_the_reading(found):
    """C1: a `claude -p` run has no person and no credit prompt: never Fable, the state as read."""
    for share in (80, 100):
        result = decide(found, share=share, headless=True)
        assert result['verdict'] == 'opus' and result['unattended'] is True, result
        assert result['state'] == decide(found, share=share)['state'] and 'headless' in result['reason'], result


def test_a_read_time_ahead_of_now_reads_stale():
    """M8: a clock set back leaves a read time in the future; past the slack it never counts as fresh."""
    ahead = _stamp(NOW + accounts.FABLE_CLOCK_SLACK + timedelta(minutes=1))
    assert decide(reading(40.0, read=ahead))['state'] == 'unknown'
    assert decide(reading(40.0, read=ahead), unattended=True)['verdict'] == 'opus'
    assert decide(reading(40.0, read=_stamp(NOW + timedelta(minutes=1))))['state'] == 'under'  # within the slack


# -- the reading's record (I1): read time, and a probe that found no window -------------------------

def seed(at='2026-10-06T19:00:00Z'):
    return accounts.record_reading(accounts.accounts_path({}), {'percentUsed': 40.0, 'resetsAt': RESETS}, None, at,
                                   None)


FABLE_WINDOW = {'percentUsed': 15.0, 'resetsAt': '2026-10-10T08:00:00Z'}


def newest():
    registry = accounts.load(accounts.accounts_path({}))
    return next(item for item in registry.accounts if item.anchor == registry.newest_anchor)


def test_a_fable_reading_is_recorded_with_its_read_time(tmp_path):
    seed()
    accounts.record_fable(accounts.accounts_path({}), FABLE_WINDOW, RESETS, _stamp(NOW))
    account = newest()
    assert account.fable == FABLE_WINDOW and account.fable_read_at == _stamp(NOW)
    stored = json.loads(accounts.accounts_path({}).read_text(encoding='utf-8'))['accounts'][0]
    assert stored['fableReadAt'] == _stamp(NOW)
    assert fable.reading_of(accounts.load(accounts.accounts_path({}))) == fable.Reading(15.0, FABLE_WINDOW['resetsAt'],
                                                                                       _stamp(NOW))


def test_a_probe_that_found_no_window_is_recorded_and_clears_one_whose_reset_passed(tmp_path):
    seed()
    path = accounts.accounts_path({})
    accounts.record_fable(path, {'percentUsed': 85.0, 'resetsAt': ago(minutes=5)}, RESETS, ago(hours=1))
    assert accounts.record_fable(path, None, RESETS, _stamp(NOW)) is not None
    account = newest()
    assert account.fable is None and account.fable_read_at == _stamp(NOW)
    assert fable.reading_of(accounts.load(path)) == fable.Reading(None, None, _stamp(NOW))


def test_a_probe_that_found_no_window_never_clears_one_still_in_force(tmp_path):
    """I3: 85% held until its reset; one reply without the Fable row must not hand Fable back."""
    seed()
    path = accounts.accounts_path({})
    held = {'percentUsed': 85.0, 'resetsAt': AHEAD}
    accounts.record_fable(path, held, RESETS, ago(hours=1))
    assert accounts.record_fable(path, None, RESETS, _stamp(NOW)) is not None
    assert (newest().fable, newest().fable_read_at) == (held, ago(hours=1))
    assert decide(fable.reading_of(accounts.load(path)))['verdict'] == 'opus'


def test_an_older_fable_reading_never_overwrites_a_newer_one(tmp_path):
    seed()
    path = accounts.accounts_path({})
    accounts.record_fable(path, FABLE_WINDOW, RESETS, _stamp(NOW))
    accounts.record_fable(path, {'percentUsed': 1.0, 'resetsAt': AHEAD}, RESETS, ago(minutes=5))
    assert newest().fable == FABLE_WINDOW and newest().fable_read_at == _stamp(NOW)


def test_a_read_time_further_ahead_than_the_slack_is_overwritten(tmp_path):
    """M8: a reading stamped by a clock since set back would otherwise block every newer one."""
    seed()
    path = accounts.accounts_path({})
    accounts.record_fable(path, FABLE_WINDOW, RESETS, _stamp(NOW + timedelta(days=1)))
    newer = {'percentUsed': 30.0, 'resetsAt': AHEAD}
    accounts.record_fable(path, newer, RESETS, _stamp(NOW))
    assert (newest().fable, newest().fable_read_at) == (newer, _stamp(NOW))


def test_an_old_record_without_a_read_time_reads_stale(tmp_path):
    seed()
    path = accounts.accounts_path({})
    accounts.record_fable(path, FABLE_WINDOW, RESETS, _stamp(NOW))
    document = json.loads(path.read_text(encoding='utf-8'))
    del document['accounts'][0]['fableReadAt']
    path.write_text(json.dumps(document), encoding='utf-8')
    found = fable.reading_of(accounts.load(path))
    assert found == fable.Reading(15.0, FABLE_WINDOW['resetsAt'], None)
    assert decide(found)['state'] == 'unknown'


def test_usage_fable_records_the_read_time_and_a_reply_with_no_window(tmp_path, capsys):
    seed()
    reply = {'limits': [{'kind': 'weekly_scoped', 'group': 'weekly', 'percent': 15.0,
                         'resets_at': FABLE_WINDOW['resetsAt'],
                         'scope': {'model': {'display_name': 'Fable', 'id': None}, 'surface': None}}]}
    assert sessions.run_usage_fable(tmp_path, me(tmp_path), NOW - timedelta(hours=2), read=lambda env: {'limits': []}) == 0
    assert capsys.readouterr().out.splitlines()[-1].startswith('Fable week: none (')
    assert (newest().fable, newest().fable_read_at) == (None, ago(hours=2))
    assert sessions.run_usage_fable(tmp_path, me(tmp_path), NOW - timedelta(hours=1), read=lambda env: reply) == 0
    assert newest().fable_read_at == ago(hours=1)
    assert sessions.run_usage_fable(tmp_path, me(tmp_path), NOW, read=lambda env: {'limits': []}) == 0
    assert (newest().fable, newest().fable_read_at) == (FABLE_WINDOW, ago(hours=1))  # still in force (I3)


def test_no_registry_reads_no_reading(tmp_path):
    assert fable.reading_of(accounts.load(accounts.accounts_path({}))) is None


# -- unattended (I3): the flag, an autonomous project, a headless session -------------------------

def test_unattended_by_flag_autonomous_project_or_a_record_not_interactive(tmp_path):
    env = me(tmp_path)
    write_record(tmp_path, 100, SID_A)
    assert fable.unattended(tmp_path, env, False) is False
    assert fable.unattended(tmp_path, env, True) is True
    write_record(tmp_path, 100, SID_A, kind='sdk-cli')
    assert fable.unattended(tmp_path, env, False) is True
    write_record(tmp_path, 100, SID_A)
    with sessions._writing(project(tmp_path)) as conn:
        sessions.store.set_setting(conn, 'mode', 'autonomous')
    assert fable.unattended(tmp_path, env, False) is True


def test_headless_is_a_session_started_with_print(tmp_path):
    env = me(tmp_path)
    assert fable.headless(env, lambda pid: ['claude', '-p', 'go']) is True
    assert fable.headless(env, lambda pid: ['claude.exe', '--print']) is True
    assert fable.headless(env, lambda pid: ['claude.exe']) is False
    assert fable.headless(env, lambda pid: None) is False
    assert fable.headless({}, lambda pid: ['claude', '-p']) is False  # no session's process to read


def test_a_headless_session_gets_opus_from_the_command_whatever_the_reading(tmp_path, capsys, quiet, monkeypatch):
    fresh_registry(40.0)
    patch_all(monkeypatch, 'process_arguments', lambda pid: ['claude', '-p', 'go'])
    capsys.readouterr()
    assert cli(tmp_path, 'fable', '--json', CLAUDE_PID='100') == 0
    data = json.loads(capsys.readouterr().out)
    assert (data['verdict'], data['state'], data['unattended']) == ('opus', 'under', True) and 'headless' in data['reason']
    _, out = hook(tmp_path, capsys, switch(), CLAUDE_PID='100')
    assert json.loads(out)['hookSpecificOutput']['permissionDecision'] == 'deny'


def test_unattended_outside_a_session_or_a_set_up_project_reads_attended(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert fable.unattended(tmp_path / 'nowhere', {}, False) is False
    assert fable.headless({}, lambda pid: None) is False


# -- the command ----------------------------------------------------------------------------------

def fresh_registry(percent=40.0, read=None):
    seed()
    accounts.record_fable(accounts.accounts_path({}), {'percentUsed': percent, 'resetsAt': AHEAD}, RESETS,
                          read or ago(minutes=10))


@pytest.fixture
def quiet(monkeypatch):
    """The session reads attended, and no reading starts for real."""
    patch_all(monkeypatch, 'process_arguments', lambda pid: ['claude.exe'])
    started = []
    monkeypatch.setattr(fable, '_start_reading', lambda: started.append(1) or True)
    return started


def test_the_command_prints_one_line_and_json_and_exits_0_on_any_verdict(tmp_path, capsys, quiet):
    fresh_registry(85.0)
    capsys.readouterr()
    assert cli(tmp_path, 'fable', SINTER_FABLE_SHARE='80') == 0
    assert capsys.readouterr().out == 'Fable: opus (Fable week 85% >= share 80% (SINTER_FABLE_SHARE))\n'
    assert cli(tmp_path, 'fable', '--json', SINTER_FABLE_SHARE='90') == 0
    data = json.loads(capsys.readouterr().out)
    assert (data['verdict'], data['state'], data['share'], data['shareSource']) == ('fable', 'under', 90, 'setting')
    assert cli(tmp_path, 'fable', '--json', '--unattended') == 0
    assert json.loads(capsys.readouterr().out)['unattended'] is True


def test_refresh_starts_a_reading_for_a_stale_one_at_most_once_per_period(tmp_path, quiet):
    fresh_registry(40.0, read=ago(hours=3))
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    for minutes, starts in ((0, 1), (0, 1), (4, 1), (5, 2), (6, 2)):
        assert fable.run_fable(tmp_path, env, NOW + timedelta(minutes=minutes), refresh=True) == 0
        assert len(quiet) == starts, minutes
    assert (accounts.accounts_path({}).parent / fable.REFRESH_STAMP).is_file()


def test_refresh_leaves_a_fresh_reading_and_one_held_over_the_share_alone(tmp_path, quiet):
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path)}
    fresh_registry(40.0)
    assert fable.run_fable(tmp_path, env, NOW, refresh=True) == 0
    accounts.accounts_path({}).unlink()
    fresh_registry(85.0, read=ago(hours=5))  # over and stale: held until the reset, no probing (D5)
    assert fable.decide(fable.reading_of(accounts.load(accounts.accounts_path({}))), 80, 'default', False,
                        NOW)['state'] == 'over'
    assert fable.run_fable(tmp_path, env, NOW, refresh=True) == 0
    assert quiet == []
    assert fable.run_fable(tmp_path, env, NOW, refresh=False) == 0
    accounts.accounts_path({}).unlink()  # never read: a reading starts
    assert fable.run_fable(tmp_path, env, NOW, refresh=True) == 0
    assert quiet == [1]


@pytest.mark.parametrize('percent, minutes, starts', [
    (70.0, 6, 1), (65.0, 6, 1), (79.9, 6, 1),  # just under the share and older than NEAR: a new reading (M7)
    (70.0, 4, 0),  # just under, but read within NEAR
    (64.9, 6, 0), (40.0, 30, 0),  # below the band: fresh is enough
])
def test_refresh_reads_again_just_under_the_share_once_the_reading_is_older_than_near(tmp_path, quiet, percent,
                                                                                         minutes, starts):
    fresh_registry(percent, read=ago(minutes=minutes))
    assert fable.run_fable(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), 'SINTER_FABLE_SHARE': '80'}, NOW,
                           refresh=True) == 0
    assert len(quiet) == starts


# -- --hook: the PreModelSwitch hook (D7) -----------------------------------------------------------

def switch(to_model='claude-fable-5', requested='fable'):
    return json.dumps({'session_id': SID_A, 'hook_event_name': 'PreModelSwitch', 'from_model': 'claude-opus-5-5',
                       'to_model': to_model, 'requested_model': requested, 'source': 'command'})


def hook(tmp_path, capsys, text, **env):
    capsys.readouterr()
    code = fable.run_fable(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), **env}, NOW, hook=text)
    return code, capsys.readouterr().out


def test_the_hook_denies_a_switch_to_fable_past_the_share(tmp_path, capsys, quiet):
    fresh_registry(85.0)
    code, out = hook(tmp_path, capsys, switch())
    assert code == 0 and out.endswith('\n')
    answer = json.loads(out)
    assert set(answer) == {'hookSpecificOutput'}
    said = answer['hookSpecificOutput']
    assert (said['hookEventName'], said['permissionDecision']) == ('PreModelSwitch', 'deny')
    assert 'SINTER_FABLE_SHARE' in said['permissionDecisionReason'] and '/model opus' in said['permissionDecisionReason']
    assert json.loads(hook(tmp_path, capsys, switch(to_model='claude-fable-5[1m]', requested=None))[1])


def test_the_hook_never_runs_the_key_lookup(tmp_path, capsys, quiet, monkeypatch):
    """M3: the hook's 5 s limit blocks a switch when it times out; it needs only the verdict."""
    fresh_registry(85.0)

    def lookup(*args, **kwargs):
        raise AssertionError('the hook ran the key lookup')

    monkeypatch.setattr(fable, '_autonomous_key', lookup)
    code, out = hook(tmp_path, capsys, switch())
    assert code == 0 and json.loads(out)['hookSpecificOutput']['permissionDecision'] == 'deny'
    with pytest.raises(AssertionError):
        fable.verdict(tmp_path, me(tmp_path), NOW)  # the default still runs it


def test_the_hook_is_silent_under_the_share_for_other_models_and_on_any_error(tmp_path, capsys, quiet, monkeypatch):
    fresh_registry(40.0)
    assert hook(tmp_path, capsys, switch()) == (0, '')
    fresh_registry(85.0)
    assert hook(tmp_path, capsys, switch(to_model='claude-opus-5-5', requested='opus')) == (0, '')
    for text in ('', 'not json', '[1]', '{}', '{"to_model": 5}'):
        assert hook(tmp_path, capsys, text) == (0, '')

    def broken(*args, **kwargs):
        raise RuntimeError('boom')
    monkeypatch.setattr(fable, 'decide', broken)
    assert hook(tmp_path, capsys, switch()) == (0, '')


def test_the_hook_reads_stdin_through_the_command(tmp_path, capsys, quiet, monkeypatch):
    fresh_registry(85.0)
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(switch().encode('utf-8'))))
    capsys.readouterr()
    assert cli(tmp_path, 'fable', '--hook') == 0
    assert json.loads(capsys.readouterr().out)['hookSpecificOutput']['permissionDecision'] == 'deny'


def test_the_hook_command_prints_nothing_and_exits_0_on_any_error(tmp_path, capsys, quiet, monkeypatch):
    """M14: exit 2 from a PreModelSwitch hook would block the switch; argument parsing and sessions.py's own
    refusals included, the hook path says nothing and lets it through."""
    fresh_registry(85.0)
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(switch().encode('utf-8'))))
    capsys.readouterr()
    assert cli(tmp_path, 'fable', '--hook', '--no-such-flag') == 0
    assert capsys.readouterr() == ('', '')

    def refused(*args, **kwargs):
        raise sessions.Refusal('the registry stays locked')
    monkeypatch.setattr('sessions_fable.run_fable', refused)
    assert cli(tmp_path, 'fable', '--hook') == 0
    assert capsys.readouterr() == ('', '')
    monkeypatch.setattr('sessions_fable.run_fable', lambda *args, **kwargs: 1 / 0)
    assert cli(tmp_path, 'fable', '--hook') == 0
    assert capsys.readouterr() == ('', '')


# -- the board (D8 data) ----------------------------------------------------------------------------

def board(tmp_path, env):
    caller = sessions.find_caller(tmp_path, me(tmp_path))
    directory = sessions.build_directory(tmp_path, me(tmp_path), NOW, lambda pid, start: sessions.State.RUNNING,
                                         caller=caller)
    return sessions.board_data(tmp_path, caller, directory, sessions.load_session_files(caller.root), NOW,
                               lambda pid, start: sessions.State.RUNNING, env)


def test_the_board_carries_the_attended_verdict_or_null_without_a_registry(tmp_path):
    write_record(tmp_path, 100, SID_A)
    env = {**me(tmp_path), 'SINTER_FABLE_SHARE': 'lots'}
    assert board(tmp_path, env)['fableGuard'] is None
    fresh_registry(85.0)
    guard = board(tmp_path, env)['fableGuard']
    assert {key: value for key, value in guard.items() if key != 'aheadOfPace'} == fable.decide(
        fable.reading_of(accounts.load(accounts.accounts_path({}))), 80, 'unreadable', False, NOW)
    assert guard['verdict'] == 'opus' and guard['shareSource'] == 'unreadable' and guard['unattended'] is False


# -- the settings that ship it (D1, D7) -------------------------------------------------------------

def test_shared_settings_carry_the_share_and_the_model_switch_hook():
    shared = json.loads((REPO / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    # j388 (owner 2026-12-08): shipped 50, past half the allowance Fable rows fall back to Opus; SHARE_DEFAULT stays
    # the cautious fallback.
    assert shared['env']['SINTER_FABLE_SHARE'] == '50'
    [entry] = shared['hooks']['PreModelSwitch']
    # Matcher: only a switch to Fable runs the hook; a timed-out PreModelSwitch hook blocks the switch (hooks reference,
    # read 2026-11-12), so a slow machine must never block `/model opus`.
    assert entry['matcher'] == '.*fable.*'
    assert entry['hooks'] == [{'type': 'command', 'command': '{python} "{claude}/skills/sessions/sessions.py" fable --hook',
                               'timeout': 5}]


# -- j108 D2: the verdict's cause ------------------------------------------------------------------

@pytest.mark.parametrize('found, share, unattended, headless, verdict, cause', [
    (reading(40.0), 0, False, False, 'opus', 'zero'),
    (reading(40.0), 80, False, True, 'opus', 'headless'),
    (reading(85.0), 80, True, False, 'opus', 'share'),
    (None, 80, True, False, 'opus', 'unknown'),
    (reading(40.0), 80, True, False, 'fable', None),
    (None, 80, False, False, 'fable', None),
])
def test_cause_per_verdict(found, share, unattended, headless, verdict, cause):
    result = decide(found, share=share, unattended=unattended, headless=headless)
    assert (result['verdict'], result['cause']) == (verdict, cause)


def test_the_command_object_carries_the_cause(tmp_path, capsys, quiet):
    fresh_registry(85.0)
    capsys.readouterr()
    assert cli(tmp_path, 'fable', '--json', '--unattended', SINTER_FABLE_SHARE='80') == 0
    assert json.loads(capsys.readouterr().out)['cause'] == 'share'
    assert cli(tmp_path, 'fable', '--json', SINTER_FABLE_SHARE='90') == 0
    assert json.loads(capsys.readouterr().out)['cause'] is None


# -- j108 D1/D2: key sessions and the main loop ----------------------------------------------------

def autonomous_project(root, lead=SID_A, autonomous=True):
    """Session A (process 100) in a project whose p1 has `lead`; mode autonomous unless told otherwise."""
    write_record(root, 100, SID_A)
    with sessions._writing(project(root)) as conn:
        if autonomous:
            sessions.store.set_setting(conn, 'mode', 'autonomous')
        sessions.store.new_project(conn, 'One', sessions.store.party(conn, lead, None), '2026-10-01', None, '',
                                   '2026-10-06T19:00:00Z', 'session')


@pytest.fixture
def main_loop_on_fable(monkeypatch):
    """The retained j108 D3 machinery, switched on: KEY_MAIN_LOOP_ON_FABLE is False since owner 2026-12-09."""
    monkeypatch.setattr(fable, 'KEY_MAIN_LOOP_ON_FABLE', True)


@pytest.mark.usefixtures('main_loop_on_fable')
@pytest.mark.parametrize('autonomous, lead, arguments, key, main_loop, cause', [
    (True, SID_A, ['claude.exe'], True, 'fable', None),
    (True, SID_B, ['claude.exe'], False, 'opus', None),
    (False, SID_A, ['claude.exe'], False, 'opus', None),
    (True, SID_A, ['claude', '-p'], True, 'opus', 'headless'),
])
def test_main_loop_table(tmp_path, autonomous, lead, arguments, key, main_loop, cause):
    fresh_registry(40.0)
    autonomous_project(tmp_path, lead, autonomous)
    result, _ = fable.verdict(tmp_path, me(tmp_path), NOW, arguments_of=lambda pid: arguments)
    assert (result['key'], result['mainLoop'], result['cause']) == (key, main_loop, cause)
    assert result['keyMainLoop'] is True


def test_key_session_main_loop_stays_opus(tmp_path):
    """Owner 2026-12-09: a key, unattended session with a fable verdict still gets mainLoop opus (constant off)."""
    fresh_registry(40.0)
    autonomous_project(tmp_path)
    result, _ = fable.verdict(tmp_path, me(tmp_path), NOW, arguments_of=lambda pid: ['claude.exe'])
    assert (result['key'], result['unattended'], result['verdict'], result['mainLoop']) == (True, True, 'fable', 'opus')
    assert fable.KEY_MAIN_LOOP_ON_FABLE is False
    assert result['keyMainLoop'] is False  # the mod's main loop then rests its asking


def test_board_marks_nothing_while_key_main_loops_stay_off_fable(tmp_path):
    """Owner 2026-12-09: no `Fable (key)`, no `Fable -> opus (<cause>)`: the main loop was never on Fable."""
    autonomous_project(tmp_path)
    env = {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'}
    for percent in (40.0, 85.0):
        fresh_registry(percent, read=ago(minutes=5) if percent > 50 else None)
        assert fable.board_marks(project(tmp_path), env, NOW) == {}
    write_transcript(tmp_path, SID_A, jsonl(message('hello', SID_A)))
    assert {entry['id']: entry['fableMark'] for entry in board(tmp_path, env)['sessions']} == {SID_A: None}


@pytest.mark.usefixtures('main_loop_on_fable')
def test_the_verdict_reads_the_mode_and_finds_the_caller_once(tmp_path, quiet, monkeypatch):
    """j108 final M1: one caller lookup and one mode read per verdict, shared by unattended and the key lookup."""
    fresh_registry(40.0)
    autonomous_project(tmp_path)
    calls = []
    for name in ('find_caller', 'read_mode'):
        original = getattr(fable, name)
        monkeypatch.setattr(fable, name, lambda *args, _name=name, _original=original, **kwargs:
                            calls.append(_name) or _original(*args, **kwargs))
    result, _ = fable.verdict(tmp_path, me(tmp_path), NOW, arguments_of=lambda pid: ['claude.exe'])
    assert (result['key'], result['mainLoop']) == (True, 'fable')
    assert sorted(calls) == ['find_caller', 'read_mode']


@pytest.mark.parametrize('stale', [False, True])
def test_a_key_session_without_a_fresh_reading_stays_on_opus_unknown(tmp_path, stale):
    """j108 final T1: no reading, or a stale one, unattended in mode autonomous: opus, cause unknown, no flag."""
    seed()
    if stale:
        accounts.record_fable(accounts.accounts_path({}), {'percentUsed': 40.0, 'resetsAt': AHEAD}, RESETS,
                              ago(hours=3))
    autonomous_project(tmp_path)
    result, _ = fable.verdict(tmp_path, me(tmp_path), NOW, arguments_of=lambda pid: ['claude.exe'])
    assert (result['key'], result['verdict'], result['mainLoop'], result['cause']) == (True, 'opus', 'opus', 'unknown')


@pytest.mark.usefixtures('main_loop_on_fable')
def test_key_set_and_board_marks_on_a_v14_database_do_not_raise(tmp_path):
    """j108 final M6/T5: a database before key_flag, first met by a read, is brought forward; no flags, no failure."""
    fresh_registry(40.0)
    autonomous_project(tmp_path)
    path = project(tmp_path) / sessions.DATABASE
    conn = sessions.store.connect(path)
    sessions.store.begin_write(conn)
    conn.execute('ALTER TABLE sessions DROP COLUMN key_flag')
    conn.execute('PRAGMA user_version = 14')
    sessions.store.commit(conn)
    conn.close()
    env = {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'}
    write_transcript(tmp_path, SID_A, jsonl(message('hello', SID_A)))
    assert {entry['id']: entry['fableMark'] for entry in board(tmp_path, env)['sessions']} == {SID_A: 'Fable (key)'}
    assert fable.board_marks(project(tmp_path), env, NOW) == {SID_A: 'Fable (key)'}


@pytest.mark.usefixtures('main_loop_on_fable')
def test_a_file_without_the_flag_column_reads_no_flags(tmp_path):
    """j108 final M6: the column gone under a current version number: the key set falls back to the defaults."""
    fresh_registry(40.0)
    autonomous_project(tmp_path)
    path = project(tmp_path) / sessions.DATABASE
    conn = sessions.store.connect(path)
    sessions.store.begin_write(conn)
    conn.execute('ALTER TABLE sessions DROP COLUMN key_flag')
    sessions.store.commit(conn)
    conn.close()
    env = {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'}
    assert fable.board_marks(project(tmp_path), env, NOW) == {SID_A: 'Fable (key)'}


def test_no_caller_is_not_key(tmp_path, capsys, quiet, monkeypatch):
    fresh_registry(40.0)
    autonomous_project(tmp_path)

    def lost(*args, **kwargs):
        raise RuntimeError('no record, no stamp')

    monkeypatch.setattr(fable, 'find_caller', lost)
    capsys.readouterr()
    assert cli(tmp_path, 'fable', '--json', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    data = json.loads(capsys.readouterr().out)
    assert (data['key'], data['mainLoop']) == (False, 'opus')


@pytest.mark.usefixtures('main_loop_on_fable')
def test_autonomous_text_line_names_key_and_cause(tmp_path, capsys, quiet):
    fresh_registry(40.0)
    autonomous_project(tmp_path)
    capsys.readouterr()
    assert cli(tmp_path, 'fable', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    out = capsys.readouterr().out
    assert out.startswith('Fable: fable (') and out.endswith('); key session: yes; cause: none; main loop: fable\n')
    fresh_registry(85.0, read=ago(minutes=5))  # newer than the first: it replaces it
    write_record(tmp_path, 101, SID_B)  # B leads nothing: not key
    assert cli(tmp_path, 'fable', CLAUDE_CODE_SESSION_ID=SID_B, CLAUDE_PID='101') == 0
    assert capsys.readouterr().out.endswith('); key session: no; cause: share; main loop: opus\n')


def test_attended_text_line_unchanged(tmp_path, capsys, quiet):
    fresh_registry(85.0)
    autonomous_project(tmp_path, autonomous=False)
    capsys.readouterr()
    assert cli(tmp_path, 'fable', SINTER_FABLE_SHARE='80', CLAUDE_CODE_SESSION_ID=SID_A, CLAUDE_PID='100') == 0
    assert capsys.readouterr().out == 'Fable: opus (Fable week 85% >= share 80% (SINTER_FABLE_SHARE))\n'


# -- j108 D3: the board's marker per key session, and the pace indication ---------------------------

@pytest.mark.usefixtures('main_loop_on_fable')
def test_board_marks_key_sessions(tmp_path):
    autonomous_project(tmp_path)  # session A leads p1
    env = {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'}
    assert fable.board_marks(project(tmp_path), env, NOW) == {}  # no accounts registry
    fresh_registry(40.0)
    assert fable.board_marks(project(tmp_path), env, NOW) == {SID_A: 'Fable (key)'}
    fresh_registry(85.0, read=ago(minutes=5))
    assert fable.board_marks(project(tmp_path), env, NOW) == {SID_A: 'Fable -> opus (share)'}
    with sessions._writing(project(tmp_path)) as conn:
        sessions.store.set_setting(conn, 'mode', 'attended')
    assert fable.board_marks(project(tmp_path), env, NOW) == {}


@pytest.mark.usefixtures('main_loop_on_fable')
def test_board_marks_follow_the_main_loop_rule_for_a_headless_key_session(tmp_path):
    """j108 final L2: a key session started with -p never runs Fable: its mark says so, as its verdict does."""
    fresh_registry(40.0)
    autonomous_project(tmp_path)  # session A (process 100) leads p1
    env = {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'}
    records = sessions.find_caller(tmp_path, me(tmp_path)).records
    marks = lambda arguments: fable.board_marks(project(tmp_path), env, NOW, records, arguments_of=lambda pid: arguments)
    assert marks(['claude', '-p']) == {SID_A: 'Fable -> opus (headless)'}
    assert marks(['claude.exe']) == {SID_A: 'Fable (key)'}
    assert marks(None) == {SID_A: 'Fable (key)'}  # unreadable: as the verdict, not headless


@pytest.mark.usefixtures('main_loop_on_fable')
def test_board_entries_carry_the_mark_of_a_key_session_only(tmp_path):
    fresh_registry(40.0)
    autonomous_project(tmp_path)
    write_record(tmp_path, 101, SID_B)  # B leads nothing
    for sid in (SID_A, SID_B):  # a transcript each: not an empty tab
        write_transcript(tmp_path, sid, jsonl(message('hello', sid)))
    data = board(tmp_path, {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'})
    marks = {entry['id']: entry['fableMark'] for entry in data['sessions']}
    assert marks == {SID_A: 'Fable (key)', SID_B: None}


@pytest.mark.parametrize('percent, share, days, ahead', [
    (57.0, 80, 4, False),  # 80 x 5 / 7 = 57.14
    (58.0, 80, 4, True),
    (11.5, 80, 0, True),  # 80 x 1 / 7 = 11.43
    (11.0, 80, 0, False),
    (80.0, 80, 6, True),  # the last day: the whole share
    (79.0, 80, 6, False),
    (0.0, 0, 3, False),  # share 0: no pace note, Fable is off (j108 final L3)
    (50.0, 0, 6, False),
])
def test_ahead_of_even_pace_table(percent, share, days, ahead):
    resets = NOW + timedelta(days=7 - days) - timedelta(hours=1)  # `days` whole days past the week's start, plus 1 h
    assert fable.ahead_of_even_pace(percent, share, _stamp(resets), NOW) is ahead


def test_ahead_of_even_pace_needs_a_window_and_a_reset_still_ahead():
    assert fable.ahead_of_even_pace(90.0, 80, None, NOW) is False
    assert fable.ahead_of_even_pace(90.0, 80, 'soon', NOW) is False
    assert fable.ahead_of_even_pace(None, 80, AHEAD, NOW) is False
    assert fable.ahead_of_even_pace(90.0, 80, PASSED, NOW) is False


def test_the_board_guard_carries_the_pace_note_and_the_verdict_never_reads_it(tmp_path):
    write_record(tmp_path, 100, SID_A)
    fresh_registry(60.0)  # AHEAD: 4 days in -> 80 x 5 / 7 = 57.1: ahead, still under the share
    guard = board(tmp_path, {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'})['fableGuard']
    assert guard['aheadOfPace'] is True and guard['verdict'] == 'fable' and guard['cause'] is None
    fresh_registry(50.0, read=ago(minutes=5))
    guard = board(tmp_path, {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'})['fableGuard']
    assert guard['aheadOfPace'] is False and guard['verdict'] == 'fable'
    assert 'aheadOfPace' not in decide(reading(60.0))  # the verdict's own dict has no pace


@pytest.mark.usefixtures('main_loop_on_fable')
def test_board_coordinator_entry_carries_the_mark_when_it_is_the_key_session(tmp_path):
    fresh_registry(85.0)
    write_record(tmp_path, 100, SID_A)
    with sessions._writing(project(tmp_path)) as conn:
        sessions.store.set_setting(conn, 'mode', 'autonomous')  # no project open: the coordinator is key
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_A, 100, START + 100)
    data = board(tmp_path, {**me(tmp_path), 'SINTER_FABLE_SHARE': '80'})
    assert data['coordinator']['fableMark'] == 'Fable -> opus (share)'
