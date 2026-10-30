"""Tests for `tidy`: subagent transcripts deleted after some days, Claude Code's conversation retention set."""
import json
import os

import pytest

import sessions
from helpers import NOW, cli

DAY = 86400


def written(path, days_ago, size=10):
    """A file of `size` bytes last written `days_ago` days before NOW."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'x' * size)
    stamp = NOW.timestamp() - days_ago * DAY
    os.utime(path, (stamp, stamp))
    return path


def agent(root, days_ago, name='agent-a1', session='0153a24d', project='C--Dev-Work', size=10, folder=''):
    """A subagent's transcript and its meta file, under a session's subagents folder."""
    base = root / 'projects' / project / session / 'subagents' / folder
    return [written(base / f'{name}.jsonl', days_ago, size), written(base / f'{name}.meta.json', days_ago, 1)]


def test_deletes_subagent_transcripts_older_than_the_days_and_keeps_the_rest(tmp_path, capsys):
    old = agent(tmp_path, 20, 'agent-old', size=1000)
    new = agent(tmp_path, 3, 'agent-new')
    assert cli(tmp_path, 'tidy', '--subagent-days', '14') == 0
    assert not any(p.exists() for p in old) and all(p.exists() for p in new)
    assert capsys.readouterr().out == 'Deleted 1 subagent transcript (0.0 MB) last written more than 14 days ago.\n'


def test_the_default_is_thirty_days(tmp_path):
    thirty_one = agent(tmp_path, 31, 'agent-x')
    twenty_nine = agent(tmp_path, 29, 'agent-y')
    assert sessions.SUBAGENT_DAYS == 30
    assert cli(tmp_path, 'tidy') == 0
    assert not thirty_one[0].exists() and twenty_nine[0].exists()


def test_an_agent_is_judged_by_its_newest_file(tmp_path):
    # A long-running agent's meta file is written at its start; its transcript keeps growing.
    jsonl, meta = agent(tmp_path, 20, 'agent-long')
    os.utime(jsonl, (NOW.timestamp() - DAY, NOW.timestamp() - DAY))
    assert cli(tmp_path, 'tidy') == 0
    assert jsonl.exists() and meta.exists()


def test_a_dry_run_counts_and_sizes_and_deletes_nothing(tmp_path, capsys):
    files = agent(tmp_path, 40, 'agent-a', size=3_000_000) + agent(tmp_path, 40, 'agent-b', session='94da244', size=2_000_000)
    assert cli(tmp_path, 'tidy', '--dry-run') == 0
    assert all(p.exists() for p in files)
    assert capsys.readouterr().out == ('Would delete 2 subagent transcripts (5.0 MB) last written more than 30 days '
                                       'ago.\n')


def test_workflow_agents_go_too_and_emptied_folders_with_them(tmp_path):
    files = agent(tmp_path, 40, 'agent-w', folder='workflows/wf_36f6')
    journal = written(files[0].parent / 'journal.jsonl', 40)
    assert cli(tmp_path, 'tidy') == 0
    assert not files[0].exists() and journal.exists()  # a workflow's journal stays: it is small and not an agent's
    lone = agent(tmp_path, 40, 'agent-z', session='1c54f88f')
    assert cli(tmp_path, 'tidy') == 0
    assert not lone[0].parent.exists() and lone[0].parent.parent.exists()  # subagents/ went; the session folder stays


def test_nothing_else_is_touched(tmp_path):
    keep = [written(tmp_path / 'projects' / 'C--Dev-Work' / 'fe81d7a0.jsonl', 400),  # a main conversation
            written(tmp_path / 'projects' / 'C--Dev-Work' / 'fe81d7a0' / 'tool-results' / 'out.txt', 400),
            written(tmp_path / 'projects' / 'C--Dev-Work' / 'fe81d7a0' / 'subagents' / 'notes.txt', 400),
            written(tmp_path / 'projects' / 'C--Dev-Work' / 'memory' / 'agent-a1.jsonl', 400),  # not under subagents
            written(tmp_path / 'file-history' / 'x' / 'agent-a1.jsonl', 400)]
    assert cli(tmp_path, 'tidy') == 0
    assert all(p.exists() for p in keep)


def test_no_projects_folder_is_nothing_to_do(tmp_path, capsys):
    assert cli(tmp_path, 'tidy') == 0
    assert capsys.readouterr().out == 'No subagent transcript was last written more than 30 days ago.\n'


def test_a_file_that_cannot_be_deleted_is_reported_and_the_rest_go(tmp_path, monkeypatch, capsys):
    locked = agent(tmp_path, 40, 'agent-locked')
    other = agent(tmp_path, 40, 'agent-other', session='94da244')
    real = sessions.Path.unlink

    def unlink(self, missing_ok=False):
        if self.name == 'agent-locked.jsonl':
            raise PermissionError(13, 'in use')
        return real(self, missing_ok)

    monkeypatch.setattr(sessions.Path, 'unlink', unlink)
    assert cli(tmp_path, 'tidy') == 1
    out = capsys.readouterr().out
    assert not other[0].exists() and locked[0].exists()
    assert 'Deleted 1 subagent transcript' in out
    assert f'Could not delete 1 file, for example {locked[0].as_posix()} (' in out and 'the next tidy tries again' in out


def test_conversation_days_sets_claude_codes_retention_exactly(tmp_path, capsys):
    settings = tmp_path / 'settings.json'
    settings.write_text(json.dumps({'model': 'opus', 'cleanupPeriodDays': 3650}), encoding='utf-8')
    assert cli(tmp_path, 'tidy', '--conversation-days', '180', '--dry-run') == 0
    assert json.loads(settings.read_text(encoding='utf-8'))['cleanupPeriodDays'] == 3650
    assert (f"Would keep Claude Code's conversations 180 days, not 3650 (cleanupPeriodDays in {settings.as_posix()})."
            in capsys.readouterr().out)
    assert cli(tmp_path, 'tidy', '--conversation-days', '180') == 0
    assert json.loads(settings.read_text(encoding='utf-8')) == {'model': 'opus', 'cleanupPeriodDays': 180}
    assert "Claude Code now keeps conversations 180 days, not 3650 (" in capsys.readouterr().out
    assert cli(tmp_path, 'tidy', '--conversation-days', '180') == 0
    assert 'conversations' not in capsys.readouterr().out  # unchanged: nothing to say


def test_days_below_one_are_refused(tmp_path, capsys):
    assert cli(tmp_path, 'tidy', '--subagent-days', '0') == 2
    assert cli(tmp_path, 'tidy', '--conversation-days', '0') == 2
    assert capsys.readouterr().out.count('at least 1') == 2


def test_unreadable_settings_are_left_alone_and_said_so(tmp_path, capsys):
    settings = tmp_path / 'settings.json'
    settings.write_text('{ broken', encoding='utf-8')
    assert cli(tmp_path, 'tidy', '--conversation-days', '365') == 1
    assert settings.read_text(encoding='utf-8') == '{ broken'
    assert f'WARNING: could not read {settings.as_posix()} (' in capsys.readouterr().out


def junction(link, target):
    """A Windows junction at `link` to `target`; the test is skipped where none can be made."""
    winapi = pytest.importorskip('_winapi')
    target.mkdir(parents=True, exist_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        winapi.CreateJunction(str(target), str(link))
    except (AttributeError, OSError) as error:
        pytest.skip(f'no junction here: {error}')
    return link


def test_a_junction_anywhere_on_the_way_is_never_followed(tmp_path):
    # os.walk(followlinks=False) still walks into a junction on Windows (Python 3.13): _linked is what stops it.
    # The decoys carry real agent names: a name the pattern rejects would pass this test with no guard at all.
    outside = tmp_path / 'elsewhere'
    decoys = [written(outside / 'in-subagents' / 'agent-a1.jsonl', 400),
              written(outside / 'as-session' / 'subagents' / 'agent-a2.jsonl', 400),
              written(outside / 'as-subagents' / 'agent-a3.jsonl', 400)]
    base = tmp_path / 'projects' / 'C--Dev-Work'
    junction(base / 's1' / 'subagents' / 'linked', outside / 'in-subagents')
    junction(base / 's2', outside / 'as-session')
    junction(base / 's3' / 'subagents', outside / 'as-subagents')
    real = agent(tmp_path, 400, 'agent-real', session='s1')
    assert [paths for _, paths in sessions.old_subagents(tmp_path, 30, NOW)] == [real]
    assert cli(tmp_path, 'tidy') == 0
    assert all(p.exists() for p in decoys)


def test_a_linked_projects_folder_is_said_and_not_examined(tmp_path, capsys):
    junction(tmp_path / 'projects', tmp_path / 'moved')
    written(tmp_path / 'moved' / 'C--Dev-Work' / 's1' / 'subagents' / 'agent-x.jsonl', 400)
    assert cli(tmp_path, 'tidy') == 0
    assert 'is a link: tidy does not follow it, so no subagent transcript was examined' in capsys.readouterr().out
    assert (tmp_path / 'moved' / 'C--Dev-Work' / 's1' / 'subagents' / 'agent-x.jsonl').exists()


def test_an_old_agent_goes_and_a_subagents_folder_holding_anything_else_stays(tmp_path):
    notes = written(tmp_path / 'projects' / 'C--Dev-Work' / 's1' / 'subagents' / 'notes.txt', 400)
    old = agent(tmp_path, 400, 'agent-old', session='s1')
    assert cli(tmp_path, 'tidy') == 0
    assert not old[0].exists() and notes.exists()


def test_a_folder_that_cannot_be_listed_is_skipped_and_the_rest_tidied(tmp_path, monkeypatch, capsys):
    locked = tmp_path / 'projects' / 'C--Locked'
    locked.mkdir(parents=True)
    old = agent(tmp_path, 400, 'agent-old')
    real = sessions.Path.iterdir

    def iterdir(self):
        if self == locked:
            raise PermissionError(13, 'denied')
        return real(self)

    monkeypatch.setattr(sessions.Path, 'iterdir', iterdir)
    assert cli(tmp_path, 'tidy') == 0
    assert not old[0].exists()


def test_a_linked_settings_file_is_written_through_its_link(tmp_path):
    kept = tmp_path / 'dotfiles' / 'claude-settings.json'
    kept.parent.mkdir()
    kept.write_text('{"model": "opus"}', encoding='utf-8')
    try:
        os.symlink(kept, tmp_path / 'settings.json')
    except OSError as error:  # Windows without developer mode cannot make one
        pytest.skip(f'no symbolic link here: {error}')
    assert cli(tmp_path, 'tidy', '--conversation-days', '180') == 0
    assert (tmp_path / 'settings.json').is_symlink()
    assert json.loads(kept.read_text(encoding='utf-8')) == {'model': 'opus', 'cleanupPeriodDays': 180}
