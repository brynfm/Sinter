import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import ROOT

SESSION = '12345678-aaaa-bbbb-cccc-1234567890ab'
NOTE = '# Handoff\n\nNext: ≠ → × done.\n'


def scene(tmp, minutes_old=5):
    temp = tmp / 'temp'
    note = temp / 'claude' / 'c--Dev-X' / SESSION / 'scratchpad' / 'handoff.md'
    note.parent.mkdir(parents=True)
    note.write_bytes(NOTE.encode('utf-8'))
    then = time.time() - minutes_old * 60
    os.utime(note, (then, then))
    hooks = tmp / 'hooks'
    hooks.mkdir()
    env = {**os.environ, 'TEMP': str(temp), 'TMP': str(temp), 'LOCALAPPDATA': str(tmp / 'none'),
           'CLAUDE_CONFIG_DIR': str(tmp / 'config')}
    return note, hooks, env


def payload(**extra):
    return json.dumps({'session_id': SESSION, 'source': 'compact', 'transcript_path': 'C:/t/x.jsonl', **extra}).encode()


def run_py(tmp, data, minutes_old=5, env_extra=None):
    note, hooks, env = scene(tmp, minutes_old)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    done = subprocess.run([sys.executable, str(hooks / 'compact-handoff.py')], input=data, capture_output=True,
                          env={**env, **(env_extra or {})}, timeout=30)
    return done, note, hooks


def test_the_note_is_fed_back_as_utf8_and_marked_used(tmp_path):
    done, note, hooks = run_py(tmp_path, payload())
    text = done.stdout.decode('utf-8')
    assert done.returncode == 0
    assert text.startswith('POST-COMPACT HANDOFF NOTE. This session wrote it 5 minute(s) before this compaction')
    assert 'It is current' in text and text.endswith(NOTE)
    assert not note.exists() and len(list(note.parent.glob('handoff.used-*.md'))) == 1
    assert 'session=12345678 source=compact agent_id=False subagent_path=False' in \
        (hooks / 'compact-handoff.log').read_text(encoding='utf-8')


def test_in_the_usage_probe_the_hook_does_nothing(tmp_path):
    # j74: `sessions.py usage --fable` starts a headless Claude Code with CIDE_USAGE_PROBE=1; its hooks stay silent.
    done, note, hooks = run_py(tmp_path, payload(), env_extra={'CIDE_USAGE_PROBE': '1'})
    assert (done.returncode, done.stdout) == (0, b'')
    assert note.exists() and not (hooks / 'compact-handoff.log').exists()


def test_an_old_note_is_called_not_fresh(tmp_path):
    done, _, _ = run_py(tmp_path, payload(), minutes_old=180)
    assert 'wrote it 3 hour(s) before' in done.stdout.decode('utf-8') and 'NOT FRESH' in done.stdout.decode('utf-8')


@pytest.mark.parametrize('extra', [{'agent_id': 'a1'}, {'transcript_path': 'C:/t/subagents/x.jsonl'}])
def test_a_subagents_compaction_is_skipped_and_the_note_kept(tmp_path, extra):
    done, note, _ = run_py(tmp_path, payload(**extra))
    assert done.stdout == b'' and note.exists()


def agent_file(folder, minutes_old):
    agent = folder / 'subagents' / 'agent-a1.jsonl'
    agent.parent.mkdir(parents=True, exist_ok=True)
    agent.write_text('{}\n', encoding='utf-8')
    then = time.time() - minutes_old * 60
    os.utime(agent, (then, then))


def transcript_beside(tmp, minutes_old):
    """A transcript for SESSION, its subagent's file beside it written `minutes_old` ago."""
    folder = tmp / 'projects' / 'c--Dev-X' / SESSION
    agent_file(folder, minutes_old)
    return str(folder.parent / f'{SESSION}.jsonl')


def test_a_fresh_subagent_file_means_the_note_is_fed_with_a_warning_and_kept(tmp_path):
    # Doctrine, 2026-10-14: one compaction path builds the hook input from the session alone, so a subagent's
    # compaction carries no agent_id and the parent's transcript (3 cases). A subagent that just wrote is the only sign;
    # the parent may be the one compacting, so the note is still fed, and kept for the next compaction.
    done, note, hooks = run_py(tmp_path, payload(transcript_path=transcript_beside(tmp_path, minutes_old=1)))
    text = done.stdout.decode('utf-8')
    assert text.startswith("If you are a subagent, this is your parent session's note: ignore it.\n\n"
                           'POST-COMPACT HANDOFF NOTE.') and text.endswith(NOTE)
    assert note.exists() and not list(note.parent.glob('handoff.used-*.md'))
    assert 'recent_subagent=True' in (hooks / 'compact-handoff.log').read_text(encoding='utf-8')


def test_a_subagent_file_older_than_five_minutes_changes_nothing(tmp_path):
    done, note, _ = run_py(tmp_path, payload(transcript_path=transcript_beside(tmp_path, minutes_old=10)))
    assert done.stdout.decode('utf-8').startswith('POST-COMPACT HANDOFF NOTE.') and not note.exists()


def test_with_no_transcript_path_the_subagents_are_found_under_the_config_root(tmp_path):
    config = tmp_path / 'config'
    agent_file(config / 'projects' / 'c--Dev-X' / SESSION, minutes_old=1)
    done, note, _ = run_py(tmp_path, payload(transcript_path=''), env_extra={'CLAUDE_CONFIG_DIR': str(config)})
    assert done.stdout.decode('utf-8').startswith('If you are a subagent') and note.exists()


def test_an_unreadable_project_folder_does_not_hide_the_note(tmp_path, monkeypatch):
    # Final review minor: before Python 3.13 Path.is_file raises PermissionError on another user's folder under a
    # shared /tmp/claude, and the whole search gave up.
    import importlib.util
    note, _, env = scene(tmp_path)
    (note.parents[3] / 'a-blocked-project').mkdir()  # sorts before the note's project
    spec = importlib.util.spec_from_file_location('compact_handoff', ROOT / 'hooks' / 'compact-handoff.py')
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    real = Path.is_file

    def is_file(self):
        if 'a-blocked-project' in str(self):
            raise PermissionError(13, 'Permission denied', str(self))
        return real(self)
    monkeypatch.setattr(Path, 'is_file', is_file)
    assert hook.find_note(SESSION, env) == note


NEW_SESSION = '87654321-aaaa-bbbb-cccc-1234567890ab'


def clear_scene(tmp, minutes_old=90):
    """A cold session's note and an installed hook; returns run(data, pid) for one hook call in that scene."""
    note, hooks, env = scene(tmp, minutes_old)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)

    def run(data, pid='4242'):
        extra = {'CLAUDE_PID': pid} if pid else {}
        child = {key: value for key, value in env.items() if key != 'CLAUDE_PID'}
        return subprocess.run([sys.executable, str(hooks / 'compact-handoff.py')], input=data, capture_output=True,
                              env={**child, **extra}, timeout=30)
    return note, hooks, run


def session_end(reason='clear'):
    return json.dumps({'session_id': SESSION, 'hook_event_name': 'SessionEnd', 'reason': reason,
                       'transcript_path': f'C:/t/{SESSION}.jsonl'}).encode()


def clear_start():
    return json.dumps({'session_id': NEW_SESSION, 'hook_event_name': 'SessionStart', 'source': 'clear',
                       'transcript_path': f'C:/t/{NEW_SESSION}.jsonl'}).encode()


def test_after_a_clear_the_previous_conversations_note_is_fed_and_marked_used(tmp_path):
    note, hooks, run = clear_scene(tmp_path)
    ended = run(session_end())
    assert ended.returncode == 0 and ended.stdout == b'' and note.exists()
    started = run(clear_start())
    text = started.stdout.decode('utf-8')
    assert started.returncode == 0
    assert text.startswith('POST-CLEAR HANDOFF NOTE. The user cleared the conversation; the previous one wrote this '
                           'note 2 hour(s) before.')
    assert text.endswith(NOTE)
    assert not note.exists() and len(list(note.parent.glob('handoff.used-*.md'))) == 1
    assert 'session=87654321 source=clear previous=12345678' in \
        (hooks / 'compact-handoff.log').read_text(encoding='utf-8')
    assert run(clear_start()).stdout == b''  # the record is spent: a second clear has nothing to feed


def test_a_clear_in_another_process_feeds_nothing(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end(), pid='4242')
    assert run(clear_start(), pid='999').stdout == b'' and note.exists()


def test_a_session_end_that_is_not_a_clear_records_nothing(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end(reason='prompt_input_exit'))
    assert run(clear_start()).stdout == b'' and note.exists()


def test_a_clear_record_older_than_ten_minutes_is_a_reused_pid_and_ignored(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end())
    records = list((tmp_path / 'config' / '.handoff-on-clear').iterdir())
    assert [record.name for record in records] == ['4242']
    then = time.time() - 11 * 60
    os.utime(records[0], (then, then))
    assert run(clear_start()).stdout == b'' and note.exists() and not records[0].exists()


def test_without_claude_pid_a_clear_feeds_nothing(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end(), pid=None)
    assert run(clear_start(), pid=None).stdout == b'' and note.exists()


def test_bad_input_says_nothing(tmp_path):
    done, note, _ = run_py(tmp_path, b'{not json')
    assert done.returncode == 0 and done.stdout == b'' and note.exists()


@pytest.mark.skipif(os.name != 'nt' or not shutil.which('powershell'), reason='the legacy hook is Windows-only')
def test_the_port_prints_what_the_powershell_hook_prints(tmp_path):
    outputs = []
    for script, command in (('compact-handoff.ps1', ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File']),
                            ('compact-handoff.py', [sys.executable])):
        tmp = tmp_path / script
        tmp.mkdir()
        note, hooks, env = scene(tmp)
        source = ROOT / 'hooks' / ('legacy' if script.endswith('.ps1') else '') / script
        shutil.copy(source, hooks)
        done = subprocess.run(command + [str(hooks / script)], input=payload(), capture_output=True, env=env,
                              timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        outputs.append((done.stdout, note.exists(), (hooks / 'compact-handoff.log').read_text(encoding='utf-8')[19:]))
    assert outputs[0] == outputs[1]


def test_the_rule_recommends_no_clear_but_says_what_follows_one():
    """The user, 2026-10-20 (j387): each /clear leaves a conversation to archive by hand, so the rule recommends none;
    the hook above still feeds the note after one, and the rule says so."""
    rule = (ROOT / 'rules' / 'compacting.md').read_text(encoding='utf-8')
    assert 'cheap compaction' not in rule
    assert '**`/clear` is not recommended**' in rule
    assert "the same hook feeds the previous conversation's `handoff.md`" in rule


def hook_module():
    spec = importlib.util.spec_from_file_location('compact_handoff', ROOT / 'hooks' / 'compact-handoff.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_clear_record_is_in_the_users_own_config_folder_not_temp(tmp_path):
    """Security scan F5: another account can pre-create a folder in a shared temp, with a symlink in it."""
    note, _, run = clear_scene(tmp_path)
    run(session_end())
    assert [path.name for path in (tmp_path / 'config' / '.handoff-on-clear').iterdir()] == ['4242']
    assert not (note.parents[3] / '.handoff-on-clear').exists()


def test_a_clear_record_planted_in_temp_feeds_nothing(tmp_path):
    """Security scan F3: a planted record and note would be the session's only context after /clear."""
    note, _, run = clear_scene(tmp_path)
    planted = note.parents[3] / '.handoff-on-clear' / '4242'
    planted.parent.mkdir()
    planted.write_bytes(SESSION.encode('ascii'))
    assert run(clear_start()).stdout == b'' and note.exists()


def test_another_accounts_note_is_passed_over_for_this_users_own(tmp_path, monkeypatch):
    note, _, env = scene(tmp_path)
    module = hook_module()
    assert module.find_note(SESSION, env) == note
    assert module.read_own_note(note)[0] == NOTE
    monkeypatch.setattr(os, 'geteuid', lambda: 123456, raising=False)
    assert module.find_note(SESSION, env) is None
    assert module.read_own_note(note) is None


def test_a_symlink_is_no_note(tmp_path):
    note, _, env = scene(tmp_path)
    target = tmp_path / 'elsewhere.md'
    os.replace(note, target)
    try:
        os.symlink(target, note)
    except OSError:
        pytest.skip('no symlinks here')
    assert hook_module().find_note(SESSION, env) is None


def test_the_per_user_temp_folder_is_searched_too(tmp_path, monkeypatch):
    """`<temp>/claude-<uid>` is where a POSIX host keeps scratchpads (cidelib/settings.py, CIDE #20)."""
    note, _, env = scene(tmp_path)
    monkeypatch.setattr(os, 'getuid', lambda: 1000, raising=False)
    moved = note.parents[4] / 'claude-1000' / 'c--Dev-X' / SESSION / 'scratchpad' / 'handoff.md'
    moved.parent.mkdir(parents=True)
    os.replace(note, moved)
    assert hook_module().find_note(SESSION, env) == moved
