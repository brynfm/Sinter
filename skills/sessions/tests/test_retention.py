"""j151 / GitHub #42: the retention `check` and setup report is the effective one: a managed cleanupPeriodDays wins over
the user's settings.json. Managed sources are read-only; folders and config root are always tmp."""
import json

import pytest

import sessions
import sessions_setup
from helpers import cli, setup
from test_check import checked_session


@pytest.fixture
def managed(tmp_path, monkeypatch):
    """A fake managed-settings folder; returns it. The real machine's folders are never read."""
    folder = tmp_path / 'managed-etc'
    folder.mkdir()
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [folder])
    return folder


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def test_remote_settings_beat_the_users_value_and_check_fails_with_risk_and_fix(tmp_path, monkeypatch, capsys):
    _, env = checked_session(tmp_path, monkeypatch)
    put(tmp_path / 'remote-settings.json', {'cleanupPeriodDays': 7})
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    out = capsys.readouterr().out
    assert 'FAIL  Claude Code deletes a conversation left unused 7 days (managed:' in out
    assert 'remote-settings.json' in out
    assert 'idle sessions lose their transcript after 7 days unused' in out
    assert 'The policy owner raises it' in out and 'touch it within 7 days' in out
    assert "the user's cleanupPeriodDays 365 in settings.json does not apply" in out


def test_a_managed_value_above_the_default_passes_and_names_its_source(tmp_path, monkeypatch, capsys):
    _, env = checked_session(tmp_path, monkeypatch)
    put(tmp_path / 'remote-settings.json', {'cleanupPeriodDays': 90})
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    assert 'ok    Claude Code keeps conversations 90 days (managed:' in capsys.readouterr().out


def test_empty_remote_settings_fall_through_to_the_managed_file(tmp_path, managed):
    put(tmp_path / 'remote-settings.json', {})
    put(managed / 'managed-settings.json', {'cleanupPeriodDays': 14})
    got = sessions_setup.effective_kept_days(tmp_path, {'cleanupPeriodDays': 365})
    assert (got.days, got.managed) == (14, True)
    assert got.source == (managed / 'managed-settings.json').as_posix()


def test_a_later_drop_in_wins_over_the_managed_settings_file(tmp_path, managed):
    put(managed / 'managed-settings.json', {'cleanupPeriodDays': 14})
    put(managed / 'managed-settings.d' / '10-a.json', {'cleanupPeriodDays': 20})
    put(managed / 'managed-settings.d' / '20-b.json', {'cleanupPeriodDays': 45})
    got = sessions_setup.effective_kept_days(tmp_path, {})
    assert got.days == 45 and got.source.endswith('20-b.json')


def test_the_highest_managed_source_wins(tmp_path, managed):
    put(tmp_path / 'remote-settings.json', {'cleanupPeriodDays': 7})
    put(managed / 'managed-settings.json', {'cleanupPeriodDays': 60})
    got = sessions_setup.effective_kept_days(tmp_path, {})
    assert got.days == 7 and got.source.endswith('remote-settings.json')


@pytest.mark.parametrize('bad', [0, -3, 'x', True, 2.5, None])
def test_an_invalid_managed_value_falls_through(tmp_path, managed, bad):
    put(tmp_path / 'remote-settings.json', {'cleanupPeriodDays': bad})
    put(managed / 'managed-settings.json', {'cleanupPeriodDays': 14})
    assert sessions_setup.effective_kept_days(tmp_path, {'cleanupPeriodDays': 365}).days == 14
    (managed / 'managed-settings.json').unlink()
    got = sessions_setup.effective_kept_days(tmp_path, {'cleanupPeriodDays': 365})
    assert (got.days, got.managed, got.source) == (365, False, (tmp_path / 'settings.json').as_posix())


def test_without_managed_sources_the_users_value_and_the_default_stand(tmp_path, managed):
    assert sessions_setup.effective_kept_days(tmp_path, {'cleanupPeriodDays': 90}).days == 90
    got = sessions_setup.effective_kept_days(tmp_path, {})
    assert (got.days, got.source, got.managed) == (30, 'default', False)


def test_an_unreadable_managed_file_is_skipped(tmp_path, managed):
    (managed / 'managed-settings.json').write_text('{ broken', encoding='utf-8')
    (tmp_path / 'remote-settings.json').write_text('[1]', encoding='utf-8')
    assert sessions_setup.effective_kept_days(tmp_path, {'cleanupPeriodDays': 90}).days == 90


def test_setup_with_a_managed_value_says_it_wins_and_writes_no_managed_file(tmp_path, monkeypatch, capsys):
    remote = put(tmp_path / 'remote-settings.json', {'cleanupPeriodDays': 7})
    before = remote.read_bytes()
    settings = put(tmp_path / 'settings.json', {'model': 'opus'})
    from helpers import project, live_record
    folder = project(tmp_path, 'Fresh', set_up=False)
    monkeypatch.chdir(folder)
    live_record(tmp_path, cwd=str(folder))
    capsys.readouterr()
    assert setup(tmp_path, 'Robin') == 0
    out = capsys.readouterr().out
    assert 'managed' in out and 'remote-settings.json' in out and 'wins' in out
    assert remote.read_bytes() == before
    assert json.loads(settings.read_text(encoding='utf-8')) == {'model': 'opus'}


def test_tidy_conversation_days_under_a_managed_value_does_not_claim_a_change(tmp_path, capsys):
    remote = put(tmp_path / 'remote-settings.json', {'cleanupPeriodDays': 7})
    settings = put(tmp_path / 'settings.json', {'cleanupPeriodDays': 365})
    assert cli(tmp_path, 'tidy', '--conversation-days', '180') == 1
    out = capsys.readouterr().out
    assert 'now keeps' not in out and 'wins' in out and 'remote-settings.json' in out
    assert json.loads(settings.read_text(encoding='utf-8')) == {'cleanupPeriodDays': 365}
    assert json.loads(remote.read_text(encoding='utf-8')) == {'cleanupPeriodDays': 7}
