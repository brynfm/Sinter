"""Tests for `updates` (j18): what is new and touches Sinter, once; a failure loses nothing."""
import json
from datetime import datetime, timedelta, timezone

import sessions_updates as updates

NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)
CHANGELOG = """# Changelog

## 2.1.10

- Added idle compaction in the terminal
- Fixed hooks firing twice
- Added a colour theme

## 2.1.9

- Changed a subagent's autoCompactWindow

## 2.1.8

- Added old plugin thing
"""
PAGE = """| API model name | Current state | Deprecated | Tentative retirement date |
| :--- | :--- | :--- | :--- |
| claude-opus-5-5 | Active | N/A | Not sooner than 2027 |
| claude-sonnet-4-5 | Deprecated | 2026 | November 30, 2026 |
"""


def get(url):
    return CHANGELOG if url == updates.CHANGELOG_URL else PAGE


def sinter_here(tmp_path):
    (tmp_path / 'sinter').mkdir(exist_ok=True)
    agreement(tmp_path)
    return tmp_path


def agreement(sinter):
    """Sinter's own project set up for /sessions: where its board, which shows raised reports, is read."""
    rules = sinter / '.claude' / 'rules'
    rules.mkdir(parents=True, exist_ok=True)
    (rules / 'sessions.md').write_text('# Working with the other sessions\n', encoding='utf-8')


def test_only_announced_changes_that_touch_sinter():
    lines = dict(updates.versions(CHANGELOG))['2.1.10']
    assert updates.relevant(lines) == ['- Added idle compaction in the terminal']


def test_new_versions_only_and_model_changes():
    seen = {'claude-opus-5-5': 'Active, Not sooner than 2027', 'claude-sonnet-4-5': 'Active, later'}
    report, newest, table = updates.build_report(CHANGELOG, PAGE, '2.1.8', seen, '2.1.8')
    text = '\n'.join(report)
    assert newest == '2.1.10' and len(table) == 2
    assert '2.1.9' in text and 'old plugin' not in text
    assert 'claude-sonnet-4-5: Active, later -> Deprecated, November 30, 2026' in text
    assert 'claude-opus-5-5' not in text
    assert '`claude` on PATH is 2.1.8; newest is 2.1.10.' in text


def test_nothing_new_is_an_empty_report():
    report, _, table = updates.build_report(CHANGELOG, PAGE, '2.1.10', updates.models(PAGE), '2.1.8')
    assert report == [] and table


def test_control_characters_and_length_are_cut():
    assert updates.relevant(['- Added hook \x1b[31m' + 'x' * 500])[0].startswith('- Added hook [31m')
    assert len(updates.relevant(['- Added hook ' + 'x' * 500])[0]) == updates.LINE_CHARS


def test_by_hand_prints_and_records(tmp_path, capsys):
    assert updates.run_updates(tmp_path, NOW, get=get, installed=lambda: None) == 0
    assert 'idle compaction' in capsys.readouterr().out
    assert updates.run_updates(tmp_path, NOW, get=get, installed=lambda: None) == 0
    assert 'Nothing new' in capsys.readouterr().out


def test_weekly_raises_once_then_waits(tmp_path, monkeypatch):
    raised = []
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path)
    monkeypatch.setattr(updates, 'run_raise', lambda *args: raised.append(args))
    claude = sinter_here(tmp_path)
    assert updates.run_updates(claude, NOW, weekly=True, get=get, installed=lambda: None) == 0
    assert len(raised) == 1 and '2.1.10' in raised[0][2]
    assert updates.run_updates(claude, NOW + timedelta(days=6), weekly=True, get=get, installed=lambda: None) == 0
    assert len(raised) == 1
    assert updates.run_updates(claude, NOW + timedelta(days=7), weekly=True, get=get, installed=lambda: None) == 0
    assert len(raised) == 1  # due, nothing new


def test_a_failed_read_records_no_version_and_retries_next_day(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path)
    def down(url):
        raise OSError('no network')
    claude = sinter_here(tmp_path)
    assert updates.run_updates(claude, NOW, weekly=True, get=down, installed=lambda: None) == 1
    state = json.loads((claude / 'sinter' / 'updates.json').read_text(encoding='utf-8'))
    assert 'version' not in state
    assert not updates.is_due(state, NOW + timedelta(hours=23))
    assert updates.is_due(state, NOW + timedelta(days=1))


def test_a_page_with_no_table_is_a_failure_not_silence(tmp_path, capsys):
    assert updates.run_updates(tmp_path, NOW, get=lambda url: CHANGELOG if url == updates.CHANGELOG_URL else 'moved',
                               installed=lambda: None) == 1
    assert 'no status table' in capsys.readouterr().out


def test_no_sinter_folder_never_reads_the_network(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: None)
    def forbidden(url):
        raise AssertionError('read the network')
    assert updates.run_updates(tmp_path, NOW, weekly=True, get=forbidden, installed=lambda: None) == 0


def down(url):
    raise OSError('no network')


def test_three_failed_weekly_runs_raise_one_report_and_a_fourth_none(tmp_path, monkeypatch):
    # F13: a failure printed to the detached scan's DEVNULL ended the feature with no notice
    raised = []
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path)
    monkeypatch.setattr(updates, 'run_raise', lambda *args: raised.append(args))
    claude = sinter_here(tmp_path)
    for day in range(2):
        assert updates.run_updates(claude, NOW + timedelta(days=day), weekly=True, get=down, installed=lambda: None) == 1
    assert raised == []
    assert updates.run_updates(claude, NOW + timedelta(days=2), weekly=True, get=down, installed=lambda: None) == 1
    assert len(raised) == 1 and raised[0][2] == 'updates check cannot read its sources: no network'
    assert updates.run_updates(claude, NOW + timedelta(days=3), weekly=True, get=down, installed=lambda: None) == 1
    assert len(raised) == 1  # once per streak


def test_the_failure_report_title_is_cut_like_its_body(tmp_path, monkeypatch):
    # M5: an HTTP reason or parse message can be long or carry control characters
    raised = []
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path)
    monkeypatch.setattr(updates, 'run_raise', lambda *args: raised.append(args))
    def noisy(url):
        raise OSError('bad \x1b[31m' + 'x' * 1000)
    claude = sinter_here(tmp_path)
    for day in range(3):
        updates.run_updates(claude, NOW + timedelta(days=day), weekly=True, get=noisy, installed=lambda: None)
    title = raised[0][2]
    assert '\x1b' not in title and len(title) <= len('updates check cannot read its sources: ') + updates.LINE_CHARS


def test_a_cut_short_read_counts_as_a_failure(tmp_path, monkeypatch):
    # M5: http.client.IncompleteRead is no OSError: it escaped the catch and was never counted in the streak
    import http.client
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path)
    def short(url):
        raise http.client.IncompleteRead(b'part')
    claude = sinter_here(tmp_path)
    assert updates.run_updates(claude, NOW, weekly=True, get=short, installed=lambda: None) == 1
    state = json.loads((claude / 'sinter' / 'updates.json').read_text(encoding='utf-8'))
    assert state['failed']['count'] == 1


def test_a_good_run_ends_the_failure_streak(tmp_path, monkeypatch):
    raised = []
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path)
    monkeypatch.setattr(updates, 'run_raise', lambda *args: raised.append(args))
    claude = sinter_here(tmp_path)
    for day in range(2):
        updates.run_updates(claude, NOW + timedelta(days=day), weekly=True, get=down, installed=lambda: None)
    assert updates.run_updates(claude, NOW + timedelta(days=2), weekly=True, get=get, installed=lambda: None) == 0
    raised.clear()
    for day in range(9, 11):
        updates.run_updates(claude, NOW + timedelta(days=day), weekly=True, get=down, installed=lambda: None)
    assert raised == []  # two failures since the good run: no streak of three yet


def test_a_machine_whose_sinter_folder_is_not_set_up_for_sessions_fetches_nothing(tmp_path, monkeypatch):
    # F13: Sinter's raised reports show only on Sinter's own board, which needs its project set up for /sessions
    monkeypatch.setattr(updates, 'sinter_folder', lambda claude: tmp_path / 'sinter-clone')
    (tmp_path / 'sinter-clone').mkdir()

    def forbidden(url):
        raise AssertionError('read the network')
    assert updates.run_updates(tmp_path, NOW, weekly=True, get=forbidden, installed=lambda: None) == 0
