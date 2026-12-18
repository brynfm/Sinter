"""Seam tests for Codex and Antigravity usage beside the Claude accounts (j707, spec
docs/2026-12-18-j707-codex-antigravity-usage-design.md): `other_tools`, the tool request, the board key. The Codex
folder is the temp one conftest's codex_seams gives; the accounts file is the temp one accounts_registry gives."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_accounts as accounts
import sessions_other_usage as other_usage
from sessions_base import OTHER_TOOL_NEAR_PERCENT
from helpers import NOW, SID_A, SID_C, START, alive, coordinated, coordinator_file, crew, me, project

RESETS = datetime(2026, 10, 9, 15, 0, tzinfo=timezone.utc)  # a weekly reset ahead of NOW
OTHER_RESETS = datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc)
DAY = {'id': '2026-10-06T09:00:00Z', 'closed': None, 'mode': 'normal', 'atOnce': 3, 'total': None}
MARKER = 'zq-private-marker-7731'


def stamp(moment):
    return moment.strftime('%Y-%m-%dT%H:%M:%S.123Z')


def limits(percent, resets=RESETS, minutes=10080, plan='plus', **extra):
    return {'primary': {'used_percent': percent, 'window_minutes': minutes, 'resets_at': int(resets.timestamp())},
            'secondary': None, 'plan_type': plan, **extra}


def token(at, rate_limits, **extra):
    return json.dumps({'timestamp': stamp(at), 'type': 'event_msg',
                       'payload': {'type': 'token_count', 'info': {'total_tokens': 5}, 'rate_limits': rate_limits,
                                   **extra}})


def said(at, text):
    return json.dumps({'timestamp': stamp(at), 'type': 'response_item',
                       'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': text}]}})


def chat(tmp_path, number, *lines, day=NOW):
    folder = tmp_path / 'codex-sessions' / f'{day:%Y}' / f'{day:%m}' / f'{day:%d}'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'rollout-{day:%Y-%m-%dT%H-%M-%S}-0199aaaa-bbbb-cccc-dddd-{number:012d}.jsonl'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return path


def tools():
    return other_usage.other_tools({}, NOW)


def key_of(resets):
    return 'codex-' + accounts.account_key(accounts.anchor_of(resets.strftime('%Y-%m-%dT%H:%M:%SZ')))


def board(root):
    env = me(root, sid=SID_C, pid=102)
    caller = sessions.find_caller(root, env)
    directory = sessions.build_directory(root, env, NOW, alive, caller=caller)
    return sessions.board_data(root, caller, directory, sessions.load_session_files(caller.root), NOW, alive)


def coordinate(root):
    crew(root)
    coordinated(root)
    coordinator_file(root, SID_C, 102, START + 102, day=DAY, grants={})


def apply_requests(root, capsys):
    capsys.readouterr()
    assert sessions.run_requests(root, me(root, sid=SID_C, pid=102), NOW, state_of=alive) == 0
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def project_requests(root):
    return project(root) / '.claude' / 'session-roles' / 'dashboard' / 'requests'


def account_cli(root, *words):
    return sessions.main(['account', *words], {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_CODE_SESSION_ID': SID_A,
                                               'CLAUDE_PID': '100'}, NOW)


def test_the_last_reading_gives_the_entry(tmp_path):
    hour = timedelta(hours=1)
    chat(tmp_path, 1, said(NOW - 2 * hour, 'hello'), token(NOW - 2 * hour, limits(30.0)),
         token(NOW - hour, limits(40.0)), said(NOW - hour, 'more'))
    assert tools() == [{'tool': 'codex', 'key': key_of(RESETS), 'name': None, 'plan': 'plus',
                        'windows': [{'label': 'weekly', 'percentUsed': 40.0, 'resetsAt': '2026-10-09T15:00:00Z'}],
                        'at': '2026-10-06T19:00:00Z', 'state': 'read', 'near': False}]


def test_a_reset_passed_says_reset_and_an_old_reading_is_dropped(tmp_path):
    passed = NOW - timedelta(hours=2)
    chat(tmp_path, 1, token(NOW - timedelta(hours=3), limits(99.0, resets=passed)))
    [entry] = tools()
    assert entry['state'] == 'reset' and entry['near'] is False
    assert entry['windows'][0]['percentUsed'] is None
    old = NOW - timedelta(days=accounts.ACTIVE_ACCOUNT_DAYS + 1)
    chat(tmp_path, 2, token(old, limits(50.0, resets=OTHER_RESETS)), day=old)
    assert [item['key'] for item in tools()] == [entry['key']]


def test_garbage_and_null_limits_are_skipped(tmp_path):
    (tmp_path / 'other-usage-cache.json').write_text('{not json', encoding='utf-8')  # a lost cache: rebuilt
    chat(tmp_path, 1, '{not json "token_count"', token(NOW, None))
    chat(tmp_path, 2, token(NOW, {'primary': {'used_percent': 'x', 'window_minutes': 10080}}))
    path = chat(tmp_path, 3, 'x')
    path.write_bytes(b'\xff\xfe"token_count"\x00\n')
    assert tools() == []


def test_two_weekly_anchors_are_two_accounts_newest_first(tmp_path):
    chat(tmp_path, 1, token(NOW - timedelta(hours=2), limits(20.0, plan='pro')))
    chat(tmp_path, 2, token(NOW - timedelta(hours=1), limits(60.0, resets=OTHER_RESETS)))
    chat(tmp_path, 3, token(NOW - timedelta(hours=3), limits(10.0, resets=RESETS + timedelta(minutes=5))))
    entries = tools()
    assert [item['key'] for item in entries] == [key_of(OTHER_RESETS), key_of(RESETS)]
    assert entries[1]['plan'] == 'pro' and entries[1]['windows'][0]['percentUsed'] == 20.0


def test_near_at_the_threshold(tmp_path):
    chat(tmp_path, 1, token(NOW - timedelta(minutes=1), limits(OTHER_TOOL_NEAR_PERCENT - 0.1)))
    assert tools()[0]['near'] is False
    chat(tmp_path, 2, token(NOW + timedelta(seconds=1), limits(float(OTHER_TOOL_NEAR_PERCENT))))
    assert tools()[0]['near'] is True


def test_a_reading_behind_a_long_line_is_found(tmp_path):
    chat(tmp_path, 1, token(NOW - timedelta(minutes=5), limits(70.0)), said(NOW, 'y' * (300 * 1024)))
    assert tools()[0]['windows'][0]['percentUsed'] == 70.0


def test_a_tool_entry_leaves_the_accounts_file_and_board_accounts_alone(tmp_path, capsys):
    coordinate(tmp_path)
    registry_file = accounts.accounts_path({})
    seen = accounts.record_reading(registry_file, {'percentUsed': 40.0, 'resetsAt': '2026-10-08T10:00:00Z'}, None,
                                   '2026-10-06T19:00:00Z', None)
    assert accounts.apply_request(registry_file, {'action': 'track', 'anchor': seen.anchor, 'plan': 'max'}, NOW)[0]
    before_bytes, before_accounts = registry_file.read_bytes(), board(tmp_path)['accounts']
    chat(tmp_path, 1, token(NOW, limits(100.0)))
    assert account_cli(tmp_path, 'tool', 'codex', '--plan', 'pro', '--name', 'Work') == 0
    [reply] = apply_requests(tmp_path, capsys)
    assert reply['ok'] is True
    assert registry_file.read_bytes() == before_bytes
    data = board(tmp_path)
    assert data['accounts'] == before_accounts
    [entry] = data['otherTools']
    assert (entry['plan'], entry['name'], entry['near']) == ('pro', 'Work', True)
    with pytest.raises(sessions.Refusal):
        sessions.run_account(tmp_path, me(tmp_path), NOW, ['tool', 'codex'], 'ultra-mega', state_of=alive)
    assert account_cli(tmp_path, 'tool', 'antigravity', '--plan', 'pro') == 0
    assert account_cli(tmp_path, 'tool', 'codex', '--off') == 0
    assert [reply['ok'] for reply in apply_requests(tmp_path, capsys)] == [True, True]
    entries = other_usage.other_tools({}, NOW)
    assert [(item['tool'], item['plan'], item['state']) for item in entries] == [
        ('codex', 'plus', 'read'), ('antigravity', 'pro', 'none')]
    assert registry_file.read_bytes() == before_bytes


def test_a_bad_tool_request_is_refused_and_the_run_goes_on(tmp_path, capsys):
    coordinate(tmp_path)
    assert account_cli(tmp_path, 'tool', 'antigravity', '--plan', 'pro') == 0
    [good] = list(project_requests(tmp_path).iterdir())
    bad = good.with_name('0000000000001-dead.json')  # sorts first
    bad.write_text(json.dumps({'at': int(NOW.timestamp() * 1000), 'tool': {'tool': []}}), encoding='utf-8')
    replies = apply_requests(tmp_path, capsys)
    assert [reply['ok'] for reply in replies] == [False, True]
    assert [item['tool'] for item in tools()] == ['antigravity']


def test_a_name_with_a_line_break_is_refused_and_never_read(tmp_path):
    crew(tmp_path)
    with pytest.raises(sessions.Refusal):
        sessions.run_account(tmp_path, me(tmp_path), NOW, ['tool', 'codex'], 'pro', None, 'Work\nforged line',
                             state_of=alive)
    other_usage.tools_path({}).write_text(json.dumps({'version': 1, 'tools': {'codex': {
        'plan': 'mega', 'name': 'Work\nforged line'}}}), encoding='utf-8')
    [entry] = tools()
    assert (entry['name'], entry['plan']) == (None, None)


def test_an_old_reset_anchor_gives_way_to_a_newer_reading(tmp_path):
    passed = NOW - timedelta(hours=5)
    chat(tmp_path, 1, token(NOW - timedelta(hours=6), limits(50.0, resets=passed)))
    chat(tmp_path, 2, token(NOW - timedelta(hours=1), limits(10.0, resets=OTHER_RESETS)))
    assert [item['key'] for item in tools()] == [key_of(OTHER_RESETS)]


def test_a_failing_reader_never_breaks_the_board(tmp_path, monkeypatch):
    crew(tmp_path)

    def broken(env, now):
        raise RuntimeError('reader broke')

    monkeypatch.setattr(other_usage, 'other_tools', broken)
    assert board(tmp_path)['otherTools'] == []


def test_chat_text_reaches_nothing(tmp_path, capsys):
    """Coordinator's condition: only token_count rate limits are parsed and only the kept fields leave."""
    crew(tmp_path)
    hour = timedelta(hours=1)
    chat(tmp_path, 1,
         said(NOW - 2 * hour, MARKER), said(NOW - 2 * hour, f'"token_count" {MARKER}'),
         token(NOW - hour, limits(90.0, note=MARKER), info_text=MARKER),
         json.dumps({'timestamp': MARKER, 'type': 'event_msg', 'payload': {'type': 'token_count',
                                                                         'rate_limits': limits(10.0)}}),
         '{"type": "event_msg", "payload": {"type": "token_count", "rate_limits": "' + MARKER,
         said(NOW, MARKER))
    entries = other_usage.other_tools({}, NOW)
    assert entries and entries[0]['windows'][0]['percentUsed'] == 90.0
    cache = accounts.accounts_path({}).parent / 'other-usage-cache.json'
    capsys.readouterr()
    assert sessions.run_account(tmp_path, me(tmp_path), NOW, []) == 0
    printed = capsys.readouterr()
    shown = board(tmp_path)
    for text in (json.dumps(entries), cache.read_text(encoding='utf-8'), json.dumps(shown['otherTools']),
                 json.dumps(shown, default=str), printed.out, printed.err):
        assert MARKER not in text
    assert key_of(RESETS) in printed.out
