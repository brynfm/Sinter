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
from in_process import run_script

SESSION = '12345678-aaaa-bbbb-cccc-1234567890ab'
NOTE = '# Handoff\n\nNext: ≠ → × done.\n'
PATH_LINE = 'Sinter handoff file for this session: '


def handoff_file(tmp, session=SESSION):
    """j143: the permanent per-session note, under the (redirected) config root, outside any repo."""
    return tmp / 'config' / 'sinter' / 'handoffs' / session / 'handoff.md'


def scratchpad_note(tmp, session=SESSION):
    """Where a session kept its note before j143; still read when the permanent file is absent."""
    return tmp / 'temp' / 'claude' / 'c--Dev-X' / session / 'scratchpad' / 'handoff.md'


def write_note(note, minutes_old, text=NOTE):
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_bytes(text.encode('utf-8'))
    then = time.time() - minutes_old * 60
    os.utime(note, (then, then))
    return note


def scene(tmp, minutes_old=5, where='new'):
    """A session's note (`where`: 'new' = the permanent file, 'scratchpad' = the old place, None = no note) and an empty
    hooks folder; every root the hook can resolve is redirected into tmp, never the real ~/.claude."""
    temp = tmp / 'temp'
    (temp / 'claude').mkdir(parents=True)
    place = {'new': handoff_file, 'scratchpad': scratchpad_note}.get(where)
    note = write_note(place(tmp), minutes_old) if place else handoff_file(tmp)
    hooks = tmp / 'hooks'
    hooks.mkdir()
    home = tmp / 'home'
    home.mkdir()
    env = {**os.environ, 'TEMP': str(temp), 'TMP': str(temp), 'LOCALAPPDATA': str(tmp / 'none'),
           'CLAUDE_CONFIG_DIR': str(tmp / 'config'), 'HOME': str(home), 'USERPROFILE': str(home)}
    return note, hooks, env


PLACEHOLDER = 'C:/t/x.jsonl'  # payload()'s transcript path until with_transcript swaps a tmp one in; run_hook refuses it


def payload(**extra):
    return json.dumps({'session_id': SESSION, 'source': 'compact', 'transcript_path': PLACEHOLDER, **extra}).encode()


def run_hook(tmp, hooks, data, env, **options):
    """One call of the hook installed in `hooks`. D6: it opens the payload's transcript, so that path lies under tmp
    (spec D6 helpers: never a real or made-up path)."""
    try:
        transcript = json.loads(data).get('transcript_path') or ''
    except ValueError:  # bad input: the hook parses nothing, opens nothing
        transcript = ''
    assert not transcript or Path(transcript).resolve().is_relative_to(Path(tmp).resolve()), transcript
    return run_script(hooks / 'compact-handoff.py', data, env=env, **options)


def with_transcript(tmp, data, note):
    """`data` with PLACEHOLDER swapped for a tmp transcript holding the Write of `note` (D6: fed as verified); its
    subagent file is 10 minutes old, past SUBAGENT_MINUTES, so no warning."""
    if PLACEHOLDER.encode() not in data:
        return data
    transcript = transcript_beside(tmp, 10, note=note)
    return data.replace(PLACEHOLDER.encode(), json.dumps(transcript)[1:-1].encode())


def run_py(tmp, data, minutes_old=5, env_extra=None, where='new'):
    """The hook in `scene`; a payload naming PLACEHOLDER gets with_transcript's tmp transcript."""
    note, hooks, env = scene(tmp, minutes_old, where)
    data = with_transcript(tmp, data, note)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    done = run_hook(tmp, hooks, data, {**env, **(env_extra or {})})
    return done, note, hooks


def named(tmp, session=SESSION):
    return PATH_LINE + str(handoff_file(tmp, session))


def test_the_script_run_as_its_own_process_feeds_the_note(tmp_path):
    note, hooks, env = scene(tmp_path)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    done = subprocess.run([sys.executable, str(hooks / 'compact-handoff.py')],
                          input=with_transcript(tmp_path, payload(), note), capture_output=True, env=env, timeout=30)
    assert done.returncode == 0 and done.stdout.decode('utf-8').startswith(named(tmp_path))


def test_the_note_is_fed_back_as_utf8_and_marked_used(tmp_path):
    done, note, hooks = run_py(tmp_path, payload())
    text = done.stdout.decode('utf-8')
    assert done.returncode == 0
    assert note == handoff_file(tmp_path)
    assert text.startswith(named(tmp_path) + '\n\n'
                           'POST-COMPACT HANDOFF NOTE. This session wrote it 5 minute(s) before this compaction')
    assert 'It is current' in text and text.endswith(NOTE)
    assert not note.exists() and len(list(note.parent.glob('handoff.used-*.md'))) == 1
    assert 'session=12345678 source=compact agent_id=False subagent_path=False' in \
        (hooks / 'compact-handoff.log').read_text(encoding='utf-8')


@pytest.mark.parametrize('source', ['startup', 'resume'])
def test_a_start_or_resume_names_the_handoff_file_and_feeds_nothing(tmp_path, source):
    # j143: Claude does not know its session id; this line is how a session learns where its note goes. Cheap: no log,
    # no search, the note left alone.
    done, note, hooks = run_py(tmp_path, payload(source=source))
    assert (done.returncode, done.stdout.decode('utf-8')) == (0, named(tmp_path) + '\n')
    assert note.exists() and not list(note.parent.glob('handoff.used-*.md'))
    assert not (hooks / 'compact-handoff.log').exists()


def test_a_compaction_with_no_note_still_names_the_handoff_file(tmp_path):
    done, _, _ = run_py(tmp_path, payload(), where=None)
    assert (done.returncode, done.stdout.decode('utf-8')) == (0, named(tmp_path) + '\n')


def test_an_old_scratchpad_note_is_fed_when_the_new_file_is_absent(tmp_path):
    # j143 migration: a session started before the move kept its note in the scratchpad; it is fed, renamed there.
    done, note, _ = run_py(tmp_path, payload(), where='scratchpad')
    text = done.stdout.decode('utf-8')
    assert note == scratchpad_note(tmp_path)
    assert text.startswith(named(tmp_path) + '\n\nPOST-COMPACT HANDOFF NOTE.') and text.endswith(NOTE)
    assert not note.exists() and len(list(note.parent.glob('handoff.used-*.md'))) == 1


def test_the_new_file_wins_over_an_old_scratchpad_note(tmp_path):
    note, hooks, env = scene(tmp_path)
    old = write_note(scratchpad_note(tmp_path), 5, text='# Old\n')
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    done = run_hook(tmp_path, hooks, with_transcript(tmp_path, payload(), note), env)
    assert done.stdout.decode('utf-8').endswith(NOTE) and not note.exists() and old.exists()


def test_with_no_config_dir_set_the_file_is_under_the_home_claude_folder(tmp_path):
    done, _, _ = run_py(tmp_path, payload(source='startup'), where=None, env_extra={'CLAUDE_CONFIG_DIR': ''})
    expected = tmp_path / 'home' / '.claude' / 'sinter' / 'handoffs' / SESSION / 'handoff.md'
    assert done.stdout.decode('utf-8') == PATH_LINE + str(expected) + '\n'


def test_in_the_usage_probe_the_hook_does_nothing(tmp_path):
    # j74: `sessions.py usage --fable` starts a headless Claude Code with SINTER_USAGE_PROBE=1; its hooks stay silent.
    done, note, hooks = run_py(tmp_path, payload(), env_extra={'SINTER_USAGE_PROBE': '1'})
    assert (done.returncode, done.stdout) == (0, b'')
    assert note.exists() and not (hooks / 'compact-handoff.log').exists()


def test_an_old_note_is_called_not_fresh(tmp_path):
    done, _, _ = run_py(tmp_path, payload(), minutes_old=180)
    assert 'wrote it 3 hour(s) before' in done.stdout.decode('utf-8') and 'NOT FRESH' in done.stdout.decode('utf-8')


@pytest.mark.parametrize('source', ['compact', 'startup', 'resume', 'clear'])
@pytest.mark.parametrize('sign', ['agent_id', 'subagent_path'])
def test_a_subagents_compaction_is_skipped_and_the_note_kept(tmp_path, sign, source):
    # No path line either: it would name the parent's file to the subagent.
    extra = ({'agent_id': 'a1'} if sign == 'agent_id' else
             {'transcript_path': str(tmp_path / 'projects' / SESSION / 'subagents' / 'agent-a1.jsonl')})
    done, note, _ = run_py(tmp_path, payload(source=source, **extra))
    assert done.stdout == b'' and note.exists()


@pytest.mark.parametrize('source', ['startup', 'compact'])
@pytest.mark.parametrize('odd', ['../x', 'a/b', 'a' + chr(92) + 'b', 'C:x', ''])
def test_an_odd_session_id_names_no_file_and_touches_nothing(tmp_path, source, odd):
    # j143 review: the id becomes a path the hook prints and the session then writes; only [0-9A-Za-z-] passes.
    note, hooks, env = scene(tmp_path)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    data = with_transcript(tmp_path, payload(session_id=odd, source=source), note)
    before = tree(tmp_path)
    done = run_hook(tmp_path, hooks, data, env)
    assert (done.returncode, done.stdout) == (0, b'')
    assert tree(tmp_path) == before


def agent_file(folder, minutes_old):
    agent = folder / 'subagents' / 'agent-a1.jsonl'
    agent.parent.mkdir(parents=True, exist_ok=True)
    agent.write_text('{}\n', encoding='utf-8')
    then = time.time() - minutes_old * 60
    os.utime(agent, (then, then))


def write_line(file_path, content, name='Write'):
    """One assistant transcript line as Claude Code writes it (compact JSON): a `name` tool_use of `content` to
    `file_path`."""
    item = {'type': 'tool_use', 'id': 'toolu_01', 'name': name,
            'input': {'file_path': str(file_path), 'content': content}}
    entry = {'type': 'assistant', 'message': {'role': 'assistant', 'content': [item]}}
    return json.dumps(entry, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n'


def transcript_beside(tmp, minutes_old, note=None, text=NOTE):
    """A transcript path for SESSION, its subagent's file beside it written `minutes_old` ago; given `note`, the
    transcript holds one Write of `text` to it."""
    folder = tmp / 'projects' / 'c--Dev-X' / SESSION
    agent_file(folder, minutes_old)
    transcript = folder.parent / f'{SESSION}.jsonl'
    if note is not None:
        transcript.write_bytes(write_line(note, text))
    return str(transcript)


def test_a_fresh_subagent_file_means_the_note_is_fed_with_a_warning_and_kept(tmp_path):
    # Doctrine, 2026-10-14: one compaction path builds the hook input from the session alone, so a subagent's
    # compaction carries no agent_id and the parent's transcript (3 cases). A subagent that just wrote is the only sign;
    # the parent may be the one compacting, so the note is still fed, and kept for the next compaction. The warning
    # comes first: it covers the path line too.
    transcript = transcript_beside(tmp_path, minutes_old=1, note=handoff_file(tmp_path))
    done, note, hooks = run_py(tmp_path, payload(transcript_path=transcript))
    text = done.stdout.decode('utf-8')
    assert text.startswith("If you are a subagent, this is your parent session's note: ignore it.\n\n"
                           + named(tmp_path) + '\n\nPOST-COMPACT HANDOFF NOTE.') and text.endswith(NOTE)
    assert note.exists() and not list(note.parent.glob('handoff.used-*.md'))
    assert 'recent_subagent=True' in (hooks / 'compact-handoff.log').read_text(encoding='utf-8')


def test_a_fresh_subagent_file_and_no_note_give_the_warning_and_the_line_alone(tmp_path):
    done, _, _ = run_py(tmp_path, payload(transcript_path=transcript_beside(tmp_path, minutes_old=1)), where=None)
    assert done.stdout.decode('utf-8') == ("If you are a subagent, this is your parent session's note: ignore it.\n\n"
                                           + named(tmp_path) + '\n')


def test_a_subagent_file_older_than_five_minutes_changes_nothing(tmp_path):
    transcript = transcript_beside(tmp_path, minutes_old=10, note=handoff_file(tmp_path))
    done, note, _ = run_py(tmp_path, payload(transcript_path=transcript))
    assert done.stdout.decode('utf-8').startswith(named(tmp_path) + '\n\nPOST-COMPACT HANDOFF NOTE.')
    assert not note.exists()


def test_with_no_transcript_path_the_subagents_are_found_under_the_config_root(tmp_path):
    config = tmp_path / 'config'
    agent_file(config / 'projects' / 'c--Dev-X' / SESSION, minutes_old=1)
    done, note, _ = run_py(tmp_path, payload(transcript_path=''), env_extra={'CLAUDE_CONFIG_DIR': str(config)})
    assert done.stdout.decode('utf-8').startswith('If you are a subagent') and note.exists()


def test_an_unreadable_project_folder_does_not_hide_the_note(tmp_path, monkeypatch):
    # Final review minor: before Python 3.13 Path.is_file raises PermissionError on another user's folder under a
    # shared /tmp/claude, and the whole search gave up.
    note, _, env = scene(tmp_path, where='scratchpad')
    (note.parents[3] / 'a-blocked-project').mkdir()  # sorts before the note's project
    hook = hook_module()
    real = Path.is_file

    def is_file(self):
        if 'a-blocked-project' in str(self):
            raise PermissionError(13, 'Permission denied', str(self))
        return real(self)
    monkeypatch.setattr(Path, 'is_file', is_file)
    assert hook.find_note(SESSION, env) == note


NEW_SESSION = '87654321-aaaa-bbbb-cccc-1234567890ab'


def clear_scene(tmp, minutes_old=90, where='new'):
    """A cold session's note and an installed hook; returns run(data, pid) for one hook call in that scene."""
    note, hooks, env = scene(tmp, minutes_old, where)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)

    def run(data, pid='4242'):
        extra = {'CLAUDE_PID': pid} if pid else {}
        child = {key: value for key, value in env.items() if key != 'CLAUDE_PID'}
        return run_hook(tmp, hooks, with_transcript(tmp, data, note), {**child, **extra})
    return note, hooks, run


def session_end(reason='clear'):
    return json.dumps({'session_id': SESSION, 'hook_event_name': 'SessionEnd', 'reason': reason,
                       'transcript_path': PLACEHOLDER}).encode()


def clear_start():
    return json.dumps({'session_id': NEW_SESSION, 'hook_event_name': 'SessionStart', 'source': 'clear',
                       'transcript_path': PLACEHOLDER}).encode()


def only_new_path_line(done, tmp):
    """A clear with nothing to feed still tells the new conversation where its own note goes."""
    return done.stdout.decode('utf-8') == named(tmp, NEW_SESSION) + '\n'


@pytest.mark.parametrize('where', ['new', 'scratchpad'])
def test_after_a_clear_the_previous_conversations_note_is_fed_and_marked_used(tmp_path, where):
    note, hooks, run = clear_scene(tmp_path, where=where)
    ended = run(session_end())
    assert ended.returncode == 0 and ended.stdout == b'' and note.exists()
    started = run(clear_start())
    text = started.stdout.decode('utf-8')
    assert started.returncode == 0
    assert text.startswith(named(tmp_path, NEW_SESSION) + '\n\n'
                           'POST-CLEAR HANDOFF NOTE. The user cleared the conversation; the previous one wrote this '
                           'note 2 hour(s) before.')
    assert text.endswith(NOTE)
    assert not note.exists() and len(list(note.parent.glob('handoff.used-*.md'))) == 1
    assert 'session=87654321 source=clear previous=12345678' in \
        (hooks / 'compact-handoff.log').read_text(encoding='utf-8')
    assert only_new_path_line(run(clear_start()), tmp_path)  # the record is spent: a second clear has nothing to feed


def test_a_clear_in_another_process_feeds_nothing(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end(), pid='4242')
    assert only_new_path_line(run(clear_start(), pid='999'), tmp_path) and note.exists()


def test_a_session_end_that_is_not_a_clear_records_nothing(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end(reason='prompt_input_exit'))
    assert only_new_path_line(run(clear_start()), tmp_path) and note.exists()


def test_a_clear_record_older_than_ten_minutes_is_a_reused_pid_and_ignored(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end())
    records = list((tmp_path / 'config' / '.handoff-on-clear').iterdir())
    assert [record.name for record in records] == ['4242']
    then = time.time() - 11 * 60
    os.utime(records[0], (then, then))
    assert only_new_path_line(run(clear_start()), tmp_path) and note.exists() and not records[0].exists()


def test_without_claude_pid_a_clear_feeds_nothing(tmp_path):
    note, _, run = clear_scene(tmp_path)
    run(session_end(), pid=None)
    assert only_new_path_line(run(clear_start(), pid=None), tmp_path) and note.exists()


def test_bad_input_says_nothing(tmp_path):
    done, note, _ = run_py(tmp_path, b'{not json')
    assert done.returncode == 0 and done.stdout == b'' and note.exists()


def tree(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob('*'))


def test_the_path_comes_from_the_config_root_never_the_working_folder(tmp_path):
    """j143 review M4, what this proves: the hook takes no path from the project (process cwd, payload cwd,
    CLAUDE_PROJECT_DIR), so no note lands in the project's repo through it; every source and the /clear pair leave the
    repo untouched and name exactly the config-root file. A config root that is itself in a repo (a dotfiles ~/.claude)
    is not detected: the rule says "in the Claude config folder", not "outside git"."""
    repo = tmp_path / 'repo'
    (repo / '.git').mkdir(parents=True)
    (repo / 'README.md').write_text('x\n', encoding='utf-8')
    before = tree(repo)
    note, hooks, env = scene(tmp_path)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    inputs = [payload(source='startup', cwd=str(repo)), payload(source='resume', cwd=str(repo)),
              payload(cwd=str(repo)), session_end(), clear_start(), payload(source='compact', cwd=str(repo))]
    project = {**env, 'CLAUDE_PID': '4242', 'CLAUDE_PROJECT_DIR': str(repo)}
    outputs = [run_hook(tmp_path, hooks, with_transcript(tmp_path, data, note), project, cwd=repo)
               .stdout.decode('utf-8') for data in inputs]
    assert tree(repo) == before
    named_paths = [line[len(PATH_LINE):] for text in outputs for line in text.splitlines() if line.startswith(PATH_LINE)]
    mine, after_clear = str(handoff_file(tmp_path)), str(handoff_file(tmp_path, NEW_SESSION))
    assert named_paths == [mine, mine, mine, after_clear, mine]  # every SessionStart; the SessionEnd says nothing


def test_the_retired_powershell_hook_is_gone_and_the_python_hook_holds_its_reasons():
    """j83 F9: one hook to change; its why lives in the file that implements it."""
    assert not (ROOT / 'hooks' / 'legacy').exists()
    doc = (ROOT / 'hooks' / 'compact-handoff.py').read_text(encoding='utf-8').split('"""')[1]
    assert 'legacy' not in doc and '2026-10-11' in doc and 'autoCompactWindow' in doc


def test_the_rule_recommends_no_clear_but_says_what_follows_one():
    """The user, 2026-10-20 (j387): each /clear leaves a conversation to archive by hand, so the rule recommends none;
    the hook above still feeds the note after one, and the rule says so."""
    rule = (ROOT / 'rules' / 'compacting.md').read_text(encoding='utf-8')
    assert 'cheap compaction' not in rule
    assert '**`/clear` is not recommended**' in rule
    assert "the same hook feeds the previous conversation's `handoff.md`" in rule


def test_the_rule_names_the_line_the_hook_prints_not_the_scratchpad():
    """j143 (d112): Claude Code 2.1.325 may clear the scratchpad, so the note moved; the rule quotes the hook's own line,
    and without that line (no hook: a sandbox or cloud session) the prompt goes in a code block."""
    rule = (ROOT / 'rules' / 'compacting.md').read_text(encoding='utf-8')
    assert f'`{hook_module().PATH_LINE}<path>`' in rule
    assert 'scratchpad' not in rule.lower()
    assert 'code block' in rule
    # j143 review: a fork-session resume brings a new id, so one context can hold two lines; the config folder, since
    # nothing detects a config root that is itself in a repo.
    assert 'the latest one wins' in rule and 'in the Claude config folder' in rule and 'outside git' not in rule


def test_settings_allow_edits_in_the_handoffs_folder_and_nothing_more(tmp_path, monkeypatch):
    """j143 review I1 (d114): the scratchpad sat in the session's additionalDirectories, so its writes never asked; the
    handoffs folder is outside every working folder. One Edit rule (it covers Write) for exactly the hook's folder, in
    the `~/` form machines/linux.json ships: {claude} renders as C:/... on Windows, neither `//` nor `~/`."""
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    hook = hook_module()
    folder = '~/.claude/' + '/'.join(hook.HANDOFFS)
    assert shared['permissions']['allow'] == [f'Edit({folder}/**)']
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)  # fresh home: the real one may hold an old install's folder
    default = hook.handoff_file(SESSION, {}).relative_to(Path.home()).as_posix()
    assert default == f'{folder[2:]}/{SESSION}/handoff.md'
    for machine in sorted((ROOT / 'machines').glob('*.json')):  # a list replaces, never merges (config.deep_merge)
        listed = json.loads(machine.read_text(encoding='utf-8')).get('settings', {}).get('permissions', {})
        assert 'allow' not in listed, machine.name


def test_settings_run_the_hook_on_every_session_start_and_on_clear():
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))['hooks']

    def timeouts(event):
        return {group.get('matcher', ''): hook['timeout'] for group in shared[event] for hook in group['hooks']
                if 'compact-handoff.py' in hook['command']}
    starts = timeouts('SessionStart')
    assert set(starts) == {'startup', 'resume', 'compact', 'clear'}
    assert starts['startup'] <= 5 and starts['resume'] <= 5  # every start pays it: name the file, nothing else
    assert set(timeouts('SessionEnd')) == {'clear'}


def hook_module():
    spec = importlib.util.spec_from_file_location('compact_handoff', ROOT / 'hooks' / 'compact-handoff.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_clear_record_is_in_the_users_own_config_folder_not_temp(tmp_path):
    """Security scan F5: another account can pre-create a folder in a shared temp, with a symlink in it."""
    _, _, run = clear_scene(tmp_path)
    run(session_end())
    assert [path.name for path in (tmp_path / 'config' / '.handoff-on-clear').iterdir()] == ['4242']
    assert not (tmp_path / 'temp' / 'claude' / '.handoff-on-clear').exists()


def test_a_clear_record_planted_in_temp_feeds_nothing(tmp_path):
    """Security scan F3: a planted record and note would be the session's only context after /clear."""
    note, _, run = clear_scene(tmp_path, where='scratchpad')
    planted = tmp_path / 'temp' / 'claude' / '.handoff-on-clear' / '4242'
    planted.parent.mkdir()
    planted.write_bytes(SESSION.encode('ascii'))
    assert only_new_path_line(run(clear_start()), tmp_path) and note.exists()


def test_another_accounts_note_is_passed_over_for_this_users_own(tmp_path, monkeypatch):
    module = hook_module()
    for where in ('new', 'scratchpad'):
        case = tmp_path / where
        case.mkdir()
        note, _, env = scene(case, where=where)
        monkeypatch.undo()
        assert module.find_note(SESSION, env) == note
        assert module.read_own_note(note)[0] == NOTE
        monkeypatch.setattr(os, 'geteuid', lambda: 123456, raising=False)
        assert module.find_note(SESSION, env) is None
        assert module.read_own_note(note) is None


@pytest.mark.parametrize('where', ['new', 'scratchpad'])
def test_a_symlink_is_no_note(tmp_path, where):
    note, _, env = scene(tmp_path, where=where)
    target = tmp_path / 'elsewhere.md'
    os.replace(note, target)
    try:
        os.symlink(target, note)
    except OSError:
        pytest.skip('no symlinks here')
    assert hook_module().find_note(SESSION, env) is None


def test_the_per_user_temp_folder_is_searched_too(tmp_path, monkeypatch):
    """`<temp>/claude-<uid>` is where a POSIX host keeps scratchpads (sinterlib/settings.py, CIDE #20)."""
    note, _, env = scene(tmp_path, where='scratchpad')
    monkeypatch.setattr(os, 'getuid', lambda: 1000, raising=False)
    moved = note.parents[4] / 'claude-1000' / 'c--Dev-X' / SESSION / 'scratchpad' / 'handoff.md'
    moved.parent.mkdir(parents=True)
    os.replace(note, moved)
    assert hook_module().find_note(SESSION, env) == moved


# j146: the hook prunes its own used notes after the feed (compact, clear only).
OTHER = 'aaaaaaaa-1111-2222-3333-444444444444'
DAY_MINUTES = 24 * 60


def stamps(count):
    """Rename stamps (YYYYmmdd-HHMMSS) from 2025: older than any rename the hook makes now."""
    return [f'20250101-00000{number}' for number in range(1, count + 1)]


def used_note(folder, stamp, days_old):
    return write_note(folder / f'handoff.used-{stamp}.md', days_old * DAY_MINUTES)


def age(path, days_old):
    then = time.time() - days_old * DAY_MINUTES * 60
    os.utime(path, (then, then))


def used_names(folder):
    return sorted(name for name in os.listdir(folder) if name.startswith('handoff.used-'))


def hook_scene(tmp, where='new', minutes_old=5):
    """scene() plus the installed hook; run(source) is one SessionStart call of this session."""
    note, hooks, env = scene(tmp, minutes_old, where)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)

    def run(source='compact'):
        return run_hook(tmp, hooks, with_transcript(tmp, payload(source=source), note), env)
    return note, run


def idle_folder(tmp, name, days_old, extra=()):
    """Another session's folder under the handoffs root: three used notes and `extra` files, all `days_old`."""
    folder = handoff_file(tmp, name).parent
    for stamp in stamps(3):
        used_note(folder, stamp, days_old)
    for extra_name in extra:
        write_note(folder / extra_name, days_old * DAY_MINUTES)
    age(folder, days_old)
    return folder


def fed(done):
    return done.returncode == 0 and done.stdout.decode('utf-8').endswith(NOTE)


def test_a_compaction_keeps_the_five_newest_used_notes_by_the_stamp_in_the_name(tmp_path):
    note, run = hook_scene(tmp_path)
    # mtimes run against the names: the newest stamp has the oldest mtime, so an mtime order would keep the wrong ones
    old = [used_note(note.parent, stamp, days_old=number).name for number, stamp in enumerate(stamps(7), 1)]
    assert fed(run())
    kept = used_names(note.parent)
    assert len(kept) == 5 and kept[:4] == old[3:] and kept[4] not in old and not note.exists()


@pytest.mark.parametrize('source', ['startup', 'resume'])
def test_a_start_or_resume_prunes_nothing(tmp_path, source):
    note, run = hook_scene(tmp_path)
    for stamp in stamps(7):
        used_note(note.parent, stamp, 40)
    idle_folder(tmp_path, OTHER, 40)
    before = tree(tmp_path / 'config')
    assert run(source).returncode == 0
    assert tree(tmp_path / 'config') == before


def test_an_idle_session_folder_loses_its_used_notes_and_goes_and_nothing_else_does(tmp_path):
    note, run = hook_scene(tmp_path)
    gone = idle_folder(tmp_path, OTHER, 31)
    live = idle_folder(tmp_path, 'bbbbbbbb-1111-2222-3333-444444444444', 31, extra=['handoff.md'])
    young = idle_folder(tmp_path, 'cccccccc-1111-2222-3333-444444444444', 29)
    odd = idle_folder(tmp_path, 'not_a_session', 31)  # '_' is outside SESSION_ID
    strays = idle_folder(tmp_path, 'dddddddd-1111-2222-3333-444444444444', 31,
                         extra=['notes.txt', 'handoff.used-x.md', 'handoff.used-20250101-000001.md.bak'])
    before = {folder: tree(folder) for folder in (young, odd)}
    assert fed(run())
    assert not gone.exists()
    assert os.listdir(live) == ['handoff.md']  # Claude's file, never the hook's: it and its folder stay
    assert sorted(os.listdir(strays)) == ['handoff.used-20250101-000001.md.bak', 'handoff.used-x.md', 'notes.txt']
    assert {folder: tree(folder) for folder in (young, odd)} == before


def test_the_current_sessions_folder_is_never_idle_even_with_an_old_note(tmp_path):
    note, run = hook_scene(tmp_path, minutes_old=40 * DAY_MINUTES)
    for stamp in stamps(7):
        used_note(note.parent, stamp, 40)
    age(note.parent, 40)
    assert fed(run())
    assert len(used_names(note.parent)) == 5


def test_a_clear_prunes_the_previous_conversations_folder_and_never_removes_it(tmp_path):
    note, _, run = clear_scene(tmp_path, minutes_old=40 * DAY_MINUTES)
    for stamp in stamps(7):
        used_note(note.parent, stamp, 40)
    age(note.parent, 40)
    run(session_end())
    assert fed(run(clear_start()))
    assert len(used_names(note.parent)) == 5


def test_a_note_fed_from_the_scratchpad_prunes_nothing_there(tmp_path):
    note, run = hook_scene(tmp_path, where='scratchpad')
    handoff_file(tmp_path).parent.mkdir(parents=True)  # the handoffs root exists: pruning runs, only not here
    for stamp in stamps(7):
        used_note(note.parent, stamp, 40)
    write_note(note.parent / 'notes.txt', 40 * DAY_MINUTES)
    age(note.parent, 40)
    others = set(os.listdir(note.parent)) - {'handoff.md'}
    assert fed(run())
    after = set(os.listdir(note.parent))
    assert others < after and len(after - others) == 1 and len(used_names(note.parent)) == 8


def test_a_used_note_that_cannot_be_deleted_stops_neither_the_feed_nor_the_rest(tmp_path):
    note, run = hook_scene(tmp_path)
    if os.name == 'nt':  # Windows refuses to delete a read-only file: the first of the three the prune deletes (s3)
        stuck = [used_note(note.parent, stamp, 1) for stamp in stamps(7)][2]  # a later one's failure would hide a missing per-file try
        os.chmod(stuck, 0o444)
        try:
            done = run()
        finally:
            os.chmod(stuck, 0o644)
        assert fed(done) and stuck.exists() and len(used_names(note.parent)) == 6
    else:  # POSIX: an idle folder without write permission keeps its notes; another idle folder still goes
        if os.geteuid() == 0:
            pytest.skip('root deletes anyway')
        stuck = idle_folder(tmp_path, OTHER, 31)
        gone = idle_folder(tmp_path, 'bbbbbbbb-1111-2222-3333-444444444444', 31)
        os.chmod(stuck, 0o555)
        try:
            done = run()
        finally:
            os.chmod(stuck, 0o755)
        assert fed(done) and len(used_names(stuck)) == 3 and not gone.exists()


def test_delete_files_goes_on_past_a_name_that_is_absent(tmp_path):
    existing = write_note(tmp_path / 'handoff.used-20250101-000001.md', 1)
    hook_module().delete_files(tmp_path, ['handoff.used-20250101-000009.md', existing.name])
    assert not existing.exists()


def test_a_folder_with_old_entries_but_a_fresh_own_mtime_is_not_idle(tmp_path):
    """os.replace keeps a note's mtime: a live session feeding an old note shows old entries and a fresh folder."""
    note, run = hook_scene(tmp_path)
    live = idle_folder(tmp_path, OTHER, 31)
    now = time.time()
    os.utime(live, (now, now))  # the folder's own mtime moved on (a rename in it), the entries did not
    before = tree(live)
    assert fed(run())
    assert tree(live) == before


def test_the_note_just_renamed_is_never_pruned_even_with_later_stamps_in_the_folder(tmp_path):
    """A clock moved back leaves older notes with later stamps than the rename's: it must not sort past KEEP_USED."""
    note, run = hook_scene(tmp_path)
    future = [f'20990101-00000{number}' for number in range(1, 8)]
    for stamp in future:
        used_note(note.parent, stamp, 1)
    assert fed(run())
    kept = used_names(note.parent)
    renamed = [name for name in kept if not name.startswith('handoff.used-2099')]
    assert len(kept) == 5 and len(renamed) == 1


def test_a_linked_current_session_folder_is_not_pruned_through_the_link(tmp_path):
    note, run = hook_scene(tmp_path)
    outside = tmp_path / 'outside'
    write_note(outside / 'handoff.md', 5)
    for stamp in stamps(7):
        used_note(outside, stamp, 1)
    shutil.rmtree(note.parent)
    link_folder(outside, note.parent)
    assert fed(run())
    assert len(used_names(outside)) == 8  # fed and renamed there, nothing deleted


def test_a_linked_handoffs_root_is_not_pruned_through_the_link(tmp_path):
    note, run = hook_scene(tmp_path)
    outside = tmp_path / 'outside'
    write_note(outside / SESSION / 'handoff.md', 5)
    for stamp in stamps(7):
        used_note(outside / SESSION, stamp, 1)
    idle = idle_folder(tmp_path, OTHER, 31)
    shutil.move(str(idle), str(outside / OTHER))
    shutil.rmtree(note.parent.parent)
    link_folder(outside, note.parent.parent)
    before = tree(outside / OTHER)
    assert fed(run())
    assert len(used_names(outside / SESSION)) == 8 and tree(outside / OTHER) == before


def test_no_more_session_folders_than_the_scan_limit_are_examined_per_run(tmp_path, monkeypatch):
    note, _, env = scene(tmp_path)
    module = hook_module()
    monkeypatch.setattr(module, 'IDLE_SCAN_LIMIT', 2)
    folders = [idle_folder(tmp_path, f'{letter * 8}-1111-2222-3333-444444444444', 31) for letter in 'bcd']
    module.prune(note, SESSION, SESSION, env, time.time())
    assert sum(not folder.exists() for folder in folders) == 2


def link_folder(target, link):
    """A directory symlink; on Windows without the symlink privilege a junction, which needs none."""
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != 'nt':
            pytest.skip('no symlinks here')
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def test_a_linked_session_folder_is_not_followed(tmp_path):
    note, run = hook_scene(tmp_path)
    outside = tmp_path / 'outside'
    for stamp in stamps(3):
        used_note(outside, stamp, 40)
    age(outside, 40)
    link_folder(outside, handoff_file(tmp_path, OTHER).parent)
    before = tree(outside)
    assert fed(run())
    assert tree(outside) == before and os.path.lexists(handoff_file(tmp_path, OTHER).parent)


def test_a_linked_used_note_is_neither_counted_nor_deleted(tmp_path):
    note, run = hook_scene(tmp_path)
    target = write_note(tmp_path / 'outside.md', 40 * DAY_MINUTES)
    link = note.parent / 'handoff.used-20240101-000000.md'  # the oldest name: first to go if it counted
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip('no symlinks here')
    for stamp in stamps(7):
        used_note(note.parent, stamp, 1)
    assert fed(run())
    assert target.exists() and os.path.lexists(link) and len(used_names(note.parent)) == 6


def test_the_handoff_points_to_decision_notes_never_copies_them():
    """j194 D5 (owner, a145): a decision lives in its note; the handoff names the path, an unrecorded one is recorded
    first."""
    rule = (ROOT / 'rules' / 'compacting.md').read_text(encoding='utf-8')
    start = rule.index('**Keep `handoff.md` current.**')
    handoff = ' '.join(rule[start:rule.index('\n\n', start)].split())
    for needle in ('decisions -> their note paths', 'never their content',
                   'owner decision with no note -> `knowledge.py decide`',
                   'with Write, whole file (an Edit-made note reads NOT VERIFIED after compaction)'):
        assert needle in handoff, needle


def test_handoff_old_path_found_by_fallback(tmp_path, monkeypatch):
    """The state move copies: a note still only in the old state folder is found when the new folder lacks it."""
    note, _, env = scene(tmp_path, where=None)
    module = hook_module()
    monkeypatch.setattr(module, 'state_dir', lambda parent: parent / 'newname')
    monkeypatch.setattr(module, 'OLD_STATE_NAME', 'oldname')
    old = write_note(tmp_path / 'config' / 'oldname' / 'handoffs' / SESSION / 'handoff.md', 5)
    assert module.find_note(SESSION, env) == old
    new = write_note(tmp_path / 'config' / 'newname' / 'handoffs' / SESSION / 'handoff.md', 5)
    assert module.find_note(SESSION, env) == new  # the new file wins
    new.unlink()
    old.unlink()
    assert module.find_note(SESSION, env) is None


def test_handoff_fallback_skipped_when_migrated(tmp_path, monkeypatch):
    """I-7: once the state move finished (MIGRATED_MARK in the new folder) the old folder's note is a stale copy (a fed
    note was renamed in the new folder): no fallback to it. Without the marker the fallback stands."""
    _, _, env = scene(tmp_path, where=None)
    module = hook_module()
    monkeypatch.setattr(module, 'state_dir', lambda parent: parent / 'newname')
    monkeypatch.setattr(module, 'STATE_NAME', 'newname')
    monkeypatch.setattr(module, 'OLD_STATE_NAME', 'oldname')
    old = write_note(tmp_path / 'config' / 'oldname' / 'handoffs' / SESSION / 'handoff.md', 5)
    mark = tmp_path / 'config' / 'newname' / module.MIGRATED_MARK
    mark.parent.mkdir(parents=True)
    mark.write_text('20261206-120000', encoding='utf-8')
    assert module.find_note(SESSION, env) is None
    mark.unlink()
    assert module.find_note(SESSION, env) == old


# -- j508 D8: the role line after the path line (hook role_line) -------------------------------------------------------

SESSIONS_SKILL = ROOT / 'skills' / 'sessions' / 'skill'
HOLDER_LINE = 'You hold coordinator (revision'
ROLE_TEXT = 'Next: land j9.'
ROLE_DB = Path('.claude', 'session-roles', 'sessions.db')  # the main tree's db, as role_identity.PROJECT_DB


def role_db(path, holder_session=SESSION, other=OTHER, former=False):
    """A schema-22 db made by the repo's own store in a tmp repo: member 1 = holder_session, member 2 = other; seat
    held by 1 with a release note, or (former) moved from 1 to 2 by a logged claim."""
    if str(SESSIONS_SKILL) not in sys.path:
        sys.path.insert(0, str(SESSIONS_SKILL))
    import sessions_role_store as roles
    import sessions_store as store
    conn = store.connect(path)
    try:
        store.begin_write(conn)
        store.create(conn)
        for conversation, name in ((holder_session, 'acme-a'), (other, 'acme-b')):
            conn.execute('INSERT INTO sessions (conversation_id, name) VALUES (?, ?)', (conversation, name))
        rows = {str(conversation): row for conversation, row in conn.execute('SELECT conversation_id, id FROM sessions')}
        for conversation in (holder_session, other):
            row = rows[conversation]
            roles.add_member(conn, roles.Member('coordinator', str(row), row, 'claude', None, None, 'x',
                                                '2026-12-14T10:00', 'session', None))
        first, second = str(rows[holder_session]), str(rows[other])
        roles.move_seat(conn, 'coordinator', None, holder=first, reserved_for=None, fence_hash=None, claim_tip=None,
                        since='2026-12-14T10:00')
        roles.log(conn, '2026-12-14T10:00', 'coordinator', 1, first, 'claim', {'from': None, 'to': first})
        roles.write_note(conn, 'coordinator', 1, first, '2026-12-14T10:00', {'tips': 'main abc'}, ROLE_TEXT)
        if former:
            roles.move_seat(conn, 'coordinator', 1, holder=second, reserved_for=None, fence_hash=None, claim_tip=None,
                            since='2026-12-14T12:00')
            roles.log(conn, '2026-12-14T12:00', 'coordinator', 2, second, 'claim', {'from': first, 'to': second})
        store.commit(conn)
    finally:
        conn.close()


def git_repo(folder):
    """A tmp git repo (git init only: no real repo touched); no global or system git config read (no real template
    hooks copied in), as the suite's other git tests."""
    folder.mkdir(parents=True)
    quiet = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    subprocess.run(['git', 'init', '-q', str(folder)], check=True, capture_output=True, timeout=30, env=quiet)
    return folder


def role_scene(tmp, with_db=True, **db):
    """scene() plus copies of the two stdlib role modules under the tmp config root, a tmp repo and its db; git never
    climbs out of tmp (GIT_CEILING_DIRECTORIES)."""
    note, hooks, env = scene(tmp, where=None)
    shutil.copy(ROOT / 'hooks' / 'compact-handoff.py', hooks)
    skill = tmp / 'config' / 'skills' / 'sessions'
    skill.mkdir(parents=True)
    for name in ('role_identity.py', 'role_note_text.py'):
        shutil.copy(SESSIONS_SKILL / name, skill)
    repo = git_repo(tmp / 'repo')
    if with_db:
        role_db(repo / '.claude' / 'session-roles' / 'sessions.db', **db)
    env = {**env, 'GIT_CEILING_DIRECTORIES': str(tmp), 'CLAUDE_PID': '4242'}
    return note, hooks, env, repo


def role_payload(source, cwd, session=SESSION):
    """No transcript: none of these branches reads one (startup, resume, clear, compact with no note)."""
    return json.dumps({'session_id': session, 'hook_event_name': 'SessionStart', 'source': source,
                       'cwd': str(cwd)}).encode()


def start_with_role(tmp, source, **db):
    """One hook call for `source` against a bound repo; 'clear' = a clear start of SESSION with no SessionEnd record
    (previous None: its own id); 'clear-record-no-note' = SessionEnd clear of SESSION then a clear start of NEW_SESSION;
    'clear-note' the same with SESSION's note; 'compact' with no note."""
    note, hooks, env, repo = role_scene(tmp, **db)
    if source == 'clear':
        data = role_payload('clear', repo)
    elif source.startswith('clear'):
        if source == 'clear-note':
            write_note(note, 5)
        run_hook(tmp, hooks, with_transcript(tmp, session_end(), note), env)
        data = role_payload('clear', repo, NEW_SESSION)
    else:
        data = role_payload(source, repo)
    return run_hook(tmp, hooks, data, env, patch=unhurried)


def unhurried(hook):
    """A test of what the role line says never races the clock (a loaded machine): the deadline has its own tests."""
    hook.ROLE_DEADLINE_SECONDS = 30.0


@pytest.mark.parametrize('source', ['startup', 'resume', 'clear', 'clear-record-no-note', 'clear-note', 'compact'])
def test_role_line_holder_on_each_source(tmp_path, source):
    done = start_with_role(tmp_path, source)
    text = done.stdout.decode('utf-8')
    assert done.returncode == 0
    lines = text.splitlines()
    assert lines[0].startswith(PATH_LINE)
    assert lines[1].startswith(HOLDER_LINE) and 'since 2026-12-14T10:00' in lines[1]
    assert 'tips: main abc' in text and ROLE_TEXT in text


# Appended to the copied role_identity: git answers only under a limit near the deadline (unhurried: 30 s) and
# below it, so a short limit of its own, or none left to kill git before the hook gives up, both time out.
SLOW_GIT = '''

_real_project_db = project_db
def project_db(cwd, timeout_s=5.0):
    if not 20 <= timeout_s < 30:
        raise subprocess.TimeoutExpired('git', timeout_s)
    return _real_project_db(cwd, timeout_s=30)
'''


def test_a_git_slower_than_a_quiet_one_still_gets_the_role_line(tmp_path):
    """A loaded machine starts git slowly: any answer inside the role deadline counts, no shorter limit of its own."""
    _, hooks, env, repo = role_scene(tmp_path)
    identity = tmp_path / 'config' / 'skills' / 'sessions' / 'role_identity.py'
    identity.write_text(identity.read_text(encoding='utf-8') + SLOW_GIT, encoding='utf-8')
    hook = hooks / 'compact-handoff.py'  # its own process, as the stall test below; the copy lifts its own deadline
    lifted = hook.read_bytes().replace(b'ROLE_DEADLINE_SECONDS = 1.0', b'ROLE_DEADLINE_SECONDS = 30.0')
    assert lifted != hook.read_bytes()
    hook.write_bytes(lifted)
    done = subprocess.run([sys.executable, str(hook)], input=role_payload('startup', repo), capture_output=True,
                          env=env, timeout=60)
    assert done.stdout.decode('utf-8').splitlines()[1].startswith(HOLDER_LINE)


def test_role_line_member_not_holding(tmp_path):
    done = start_with_role(tmp_path, 'startup', holder_session=OTHER, other=SESSION)
    lines = done.stdout.decode('utf-8').splitlines()
    assert lines[1:] == ['member of coordinator; held by 1 (claude): read and discuss only']


def test_role_line_former_holder(tmp_path):
    done = start_with_role(tmp_path, 'startup', former=True)
    lines = done.stdout.decode('utf-8').splitlines()
    assert lines[1:] == ['you no longer hold coordinator since 2026-12-14T12:00 (revision 2)']


def test_clear_uses_previous_id(tmp_path):
    """The holder is the conversation before the /clear (SESSION); the new id (NEW_SESSION) is in no db row."""
    done = start_with_role(tmp_path, 'clear-record-no-note')
    lines = done.stdout.decode('utf-8').splitlines()
    assert lines[0] == named(tmp_path, NEW_SESSION) and lines[1].startswith(HOLDER_LINE)


def test_role_line_error_is_silent(tmp_path):
    _, hooks, env, repo = role_scene(tmp_path, with_db=False)
    database = repo / '.claude' / 'session-roles' / 'sessions.db'
    database.parent.mkdir(parents=True)
    database.write_bytes(b'not a database' * 100)
    done = run_hook(tmp_path, hooks, role_payload('startup', repo), env)
    assert (done.returncode, done.stdout.decode('utf-8')) == (0, named(tmp_path) + '\n')


@pytest.mark.parametrize('where', ['not-git', 'no-db'])
def test_role_line_silent_outside_git_and_without_db(tmp_path, where):
    """Review Focus 5: a folder in no repo, or a repo with no db: the path line only, no db made, within start_bound
    (under the hook's own timeout)."""
    _, hooks, env, repo = role_scene(tmp_path, with_db=False)
    cwd = repo
    if where == 'not-git':
        cwd = tmp_path / 'plain'
        cwd.mkdir()
    began = time.monotonic()
    done = run_hook(tmp_path, hooks, role_payload('startup', cwd), env)
    assert (done.returncode, done.stdout.decode('utf-8')) == (0, named(tmp_path) + '\n')
    assert time.monotonic() - began < start_bound()
    assert not (repo / '.claude').exists()


START_MARGIN_SECONDS = 2.0  # Python start and a loaded test machine, on top of the hook's role deadline
SLOW_LOOKUP = 'import time\n\n\ndef project_db(cwd, timeout_s=0):\n    time.sleep(8)\n'


def start_bound():
    """How long a start with a role lookup may take: the hook's ROLE_DEADLINE_SECONDS + START_MARGIN_SECONDS, itself
    under the startup and resume hook timeouts in settings/shared.json (past them Claude Code kills the hook)."""
    bound = hook_module().ROLE_DEADLINE_SECONDS + START_MARGIN_SECONDS
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))['hooks']['SessionStart']
    for group in shared:
        for hook in group['hooks']:
            if 'compact-handoff.py' in hook['command'] and group.get('matcher') in ('startup', 'resume'):
                assert bound < hook['timeout']
    return bound


def test_a_slow_role_lookup_is_skipped_at_the_deadline(tmp_path):
    """T6-M1: a lookup that stalls (git on Windows can outlive its own timeout) costs the start no more than the
    deadline: the path line comes alone and in time."""
    _, hooks, env, repo = role_scene(tmp_path)
    (tmp_path / 'config' / 'skills' / 'sessions' / 'role_identity.py').write_text(SLOW_LOOKUP, encoding='utf-8')
    began = time.monotonic()
    # Its own process (F-I2, after j539 moved hook tests in process): in this one the checkout's role_identity sits
    # earlier on sys.path (role_db's import) and shadows the slow copy the hook should load.
    done = subprocess.run([sys.executable, str(hooks / 'compact-handoff.py')], input=role_payload('startup', repo),
                          capture_output=True, env=env, timeout=30)
    elapsed = time.monotonic() - began
    assert (done.returncode, done.stdout.decode('utf-8')) == (0, named(tmp_path) + '\n')
    assert elapsed < start_bound(), elapsed


EXE_SEARCH = 'NoDefaultCurrentDirectoryInExePath'  # Windows: set, an exe in the current folder never runs as git


def test_the_role_lookup_starts_git_with_no_exe_search_in_the_current_folder(tmp_path):
    """F-M2: the hook starts git on every Claude start; as every other entry script it sets EXE_SEARCH first, never
    resting on Claude Code's own env (a git.exe planted in the project would run)."""
    _, hooks, env, repo = role_scene(tmp_path)
    env = {name: value for name, value in env.items() if name.casefold() != EXE_SEARCH.casefold()}
    seen = []

    def patch(module):
        real = module.role_lines

        def spy(cwd, session, environment):
            seen.append(os.environ.get(EXE_SEARCH))
            return real(cwd, session, environment)
        module.role_lines = spy
    done = run_script(hooks / 'compact-handoff.py', role_payload('startup', repo), env=env, patch=patch)
    assert done.returncode == 0 and seen == ['1']


def test_a_failing_role_lookup_never_drops_the_path_line(tmp_path):
    """F-M2: a failure in the role step itself (here role_line raising, as a thread that cannot start would) ->
    the path line alone, never silence."""
    _, hooks, env, repo = role_scene(tmp_path)

    def patch(module):
        def broken(cwd, session, environment):
            raise RuntimeError("can't start new thread")
        module.role_line = broken
    done = run_script(hooks / 'compact-handoff.py', role_payload('startup', repo), env=env, patch=patch)
    assert (done.returncode, done.stdout.decode('utf-8')) == (0, named(tmp_path) + '\n')


def test_role_lines_open_the_db_through_db_uri(tmp_path, monkeypatch):
    """F-M1: the hook's read-only URI is role_identity.db_uri's (a UNC path, a share or a mapped drive, gets the empty
    authority SQLite needs), never a bare as_uri() SQLite refuses there."""
    _, _, env, repo = role_scene(tmp_path)
    monkeypatch.setattr(sys, 'path', [str(SESSIONS_SKILL), *sys.path])
    import role_identity  # the module the hook's own import finds in this process
    built = []

    def spy(path):
        built.append(path)
        return role_identity.Path(path).resolve().as_uri() + '?mode=ro'
    monkeypatch.setattr(role_identity, 'db_uri', spy, raising=False)
    hook = hook_module()
    unhurried(hook)
    assert hook.role_lines(str(repo), SESSION, env).startswith(HOLDER_LINE)
    assert built == [repo.resolve() / ROLE_DB]


def test_role_line_from_worktree_of_a_non_ascii_main_tree(tmp_path):
    """F-I1, the hook route: a start in a linked worktree of a main tree under `Jørg` finds the main tree's db (git's
    UTF-8 output read as UTF-8) and prints the role line."""
    _, hooks, env, _ = role_scene(tmp_path, with_db=False)
    quiet = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    main = git_repo(tmp_path / 'Jørg' / 'main')
    for args in (('commit', '-q', '--allow-empty', '-m', 'one'), ('worktree', 'add', '-q', str(tmp_path / 'tree'))):
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=main, check=True,
                       capture_output=True, timeout=60, env=quiet)
    role_db(main / ROLE_DB)
    done = run_hook(tmp_path, hooks, role_payload('startup', tmp_path / 'tree'), env, patch=unhurried)
    lines = done.stdout.decode('utf-8').splitlines()
    assert lines[0] == named(tmp_path) and lines[1].startswith(HOLDER_LINE)
