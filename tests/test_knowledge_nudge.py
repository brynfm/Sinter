"""hooks/knowledge-nudge.py (Stop hook), run by subprocess as test_compact_hook does: the script is copied beside a
fresh config dir, a project holding the knowledge rule and a transcript path. A dead script is silent too, so every
test that expects no output also checks the state file."""
import importlib.util
import io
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
REASON = ('{count} web results since the last record: record what is durable (knowledge skill, capture), then end with '
          'Recorded: <path> or Recorded: nothing durable -- <reason>.')


def text(words):
    return {'type': 'text', 'text': words}


def tool_use(name, **arguments):
    return {'type': 'tool_use', 'id': 'toolu_01', 'name': name, 'input': arguments}


def assistant(*blocks):
    return {'type': 'assistant', 'message': {'role': 'assistant', 'content': list(blocks)}}


def user(content):
    return {'type': 'user', 'message': {'role': 'user', 'content': content}}


def web(name='WebSearch'):
    return assistant(tool_use(name, query='q'))


LARGE = 1_100_000  # bytes: a file this big is registered at first sight, whichever way a megabyte is counted
FILLER = assistant(text('x' * LARGE))


def old_part(web_calls: int) -> list:
    """Lines of a transcript the hook must register without counting: web calls, then filler that makes it large."""
    return [*[web() for _ in range(web_calls)], FILLER]


def jsonl(*lines) -> bytes:
    """Transcript bytes: a dict is one JSON line; a str or bytes is written as given (a damaged line)."""
    def encode(line) -> bytes:
        if isinstance(line, dict):
            line = json.dumps(line)
        return line if isinstance(line, bytes) else line.encode('utf-8')
    return b''.join(encode(line) + b'\n' for line in lines)


def sizes(*paths) -> dict:
    return {path: path.stat().st_size for path in paths}


class Scene:
    """A project (git root, knowledge rule), a config dir, the hook copied beside, and the session's transcript path."""

    def __init__(self, tmp: Path, rule: bool = True, git: str | None = 'dir'):
        self.project = tmp / 'project'
        self.project.mkdir()
        if git == 'dir':
            (self.project / '.git').mkdir()
        elif git == 'file':  # a linked worktree's .git is a file
            (self.project / '.git').write_text('gitdir: ../elsewhere\n', encoding='utf-8')
        if rule:
            self.add_rule()
        self.home = tmp / 'home'
        self.home.mkdir()
        self.config = tmp / 'config'
        self.transcript = self.config / 'projects' / 'c--Dev-X' / f'{SESSION}.jsonl'
        self.transcript.parent.mkdir(parents=True)
        self.hook = tmp / 'hooks' / 'knowledge-nudge.py'
        self.hook.parent.mkdir()
        shutil.copy(ROOT / 'hooks' / 'knowledge-nudge.py', self.hook)
        self.env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(self.config), 'HOME': str(self.home),
                    'USERPROFILE': str(self.home)}
        self.state_file = self.config / 'sinter' / 'knowledge-nudge' / f'{SESSION}.json'

    def add_rule(self):
        rule = self.project / '.claude' / 'rules' / 'knowledge.md'
        rule.parent.mkdir(parents=True, exist_ok=True)
        rule.write_text('# Knowledge\n', encoding='utf-8')

    def append_bytes(self, data: bytes, path=None):
        with open(path or self.transcript, 'ab') as handle:
            handle.write(data)

    def append(self, *lines, path=None):
        self.append_bytes(jsonl(*lines), path)

    def run_raw(self, data: bytes) -> bytes:
        done = run_script(self.hook, data, env=self.env, cwd=self.home)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def payload(self, **fields) -> dict:
        return {'session_id': SESSION, 'transcript_path': str(self.transcript), 'cwd': str(self.project),
                'stop_hook_active': False, 'last_assistant_message': '', **fields}

    def run(self, **fields) -> bytes:
        return self.run_raw(json.dumps(self.payload(**fields)).encode('utf-8'))

    def run_process(self, timeout: int = 30, **fields) -> bytes:
        """The script run as Claude Code runs it: its own Python."""
        done = subprocess.run([sys.executable, str(self.hook)], input=json.dumps(self.payload(**fields)).encode('utf-8'),
                              capture_output=True, env=self.env, cwd=self.home, timeout=timeout)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def nudge(self, **fields) -> str:
        """The reason the hook blocked with; fails when it printed nothing."""
        out = self.run(**fields)
        assert out, 'the hook printed nothing'
        decision = json.loads(out)
        assert decision['decision'] == 'block'
        return decision['reason']

    def state(self):
        return json.loads(self.state_file.read_text(encoding='utf-8')) if self.state_file.is_file() else None

    def offsets(self) -> dict:
        """The stored offsets keyed by Path, so the slash style the hook stores cannot fail a test."""
        return {Path(name): offset for name, offset in self.state()['offsets'].items()}


def started(tmp: Path, old: int = 5) -> Scene:
    """A scene whose large transcript holds `old` web calls and has been seen once: they are history, never counted."""
    scene = Scene(tmp)
    scene.append(*old_part(old))
    assert scene.run() == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)
    return scene


def subagent(scene: Scene, name: str = 'agent-1.jsonl') -> Path:
    path = scene.transcript.with_suffix('') / 'subagents' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_the_script_run_as_its_own_process_blocks_the_stop(tmp_path):
    scene = Scene(tmp_path)
    scene.append(web(), web(), web())
    assert json.loads(scene.run_process())['decision'] == 'block'


def test_silent_without_knowledge_rule(tmp_path):
    scene = Scene(tmp_path, rule=False)
    scene.append(*old_part(3))
    assert scene.run() == b''
    assert scene.state() is None and not (scene.config / 'sinter').exists()  # nothing was read, nothing written
    scene.add_rule()  # the same script is alive: once the project opts in it records its state
    assert scene.run() == b'' and scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)


def test_first_sight_counts_nothing(tmp_path):
    # An old transcript (they reach hundreds of MB) is registered at its size: its web calls are history.
    scene = Scene(tmp_path)
    scene.append(*old_part(5))
    assert scene.transcript.stat().st_size >= 1024 * 1024
    assert scene.run() == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)


def test_small_new_transcript_counts_from_zero(tmp_path):
    # No state and a small file: the session's own first turn, counted whole.
    scene = Scene(tmp_path)
    scene.append(web(), web(), web())
    assert scene.nudge().startswith('3 web results')
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)


def test_a_file_just_under_the_limit_counts_whole(tmp_path):
    scene = Scene(tmp_path)
    scene.append(assistant(text('x' * 950_000)), web(), web(), web())
    assert 900_000 < scene.transcript.stat().st_size < 1_000_000
    assert scene.nudge().startswith('3 web results')


def test_the_first_run_counts_small_files_and_skips_large_ones(tmp_path):
    scene = Scene(tmp_path)
    old_agent, small_agent = subagent(scene, 'agent-old.jsonl'), subagent(scene, 'agent-small.jsonl')
    scene.append(web())
    scene.append(*old_part(5), path=old_agent)  # large: its 5 are history
    scene.append(web(), web(), path=small_agent)
    assert scene.nudge().startswith('3 web results')  # 1 + 0 + 2
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript, old_agent, small_agent)


def test_silent_under_three(tmp_path):
    scene = started(tmp_path)
    scene.append(web(), web())
    assert scene.run() == b''
    assert scene.state()['web'] == 2 and scene.offsets() == sizes(scene.transcript)


@pytest.mark.parametrize('count', [3, 5])
def test_blocks_at_three_then_resets(tmp_path, count):
    scene = started(tmp_path)
    scene.append(*[web(('WebSearch', 'WebFetch')[number % 2]) for number in range(count)])  # both tools count
    assert scene.nudge() == REASON.format(count=count)
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)
    scene.append(web(), web())  # once per batch: the next batch counts from zero
    assert scene.run() == b'' and scene.state()['web'] == 2
    scene.append(web())
    assert scene.nudge().startswith('3 web results')


RECORDS = {
    'recorded line': assistant(text('Notes written.\nRecorded: docs/knowledge/x.md')),
    'bold recorded': assistant(text('Notes written.\n**Recorded:** docs/knowledge/x.md')),
    'bullet recorded': assistant(text('Notes written.\n- Recorded: nothing durable -- none')),
    'write': assistant(tool_use('Write', file_path='C:/proj/docs/knowledge/x.md', content='c')),
    'edit with backslashes': assistant(
        tool_use('Edit', file_path='C:\\proj\\docs\\knowledge\\x.md', old_string='a', new_string='b')),
    'bash index': assistant(tool_use('Bash', command='python ~/.claude/skills/knowledge/knowledge.py index')),
    'quoted index in a chain': assistant(
        tool_use('Bash', command='cd docs && python "C:\\a b\\knowledge.py" index && python knowledge.py check')),
    'powershell index': assistant(tool_use('PowerShell', command='python .\\knowledge.py index')),
}

LOOKUPS = ['python ~/.claude/skills/knowledge/knowledge.py find hooks', 'python knowledge.py show docs/knowledge/x.md',
           'python knowledge.py check', 'python knowledge.py find index', 'python knowledge.py indexes',
           'cat skills/knowledge/skill/knowledge.py', 'grep -n index knowledge.py']


@pytest.mark.parametrize('record', list(RECORDS.values()), ids=list(RECORDS))
def test_record_kinds_reset(tmp_path, record):
    scene = started(tmp_path)
    scene.append(web(), web(), record, web(), web())
    assert scene.run() == b''
    assert scene.state()['web'] == 2 and scene.offsets() == sizes(scene.transcript)


@pytest.mark.parametrize('command', LOOKUPS)
def test_knowledge_lookups_are_not_records(tmp_path, command):
    # find precedes every design (the rules say so): counting it as a record would defeat the nudge.
    scene = started(tmp_path)
    scene.append(web(), web(), assistant(tool_use('Bash', command=command)),
                 assistant(tool_use('PowerShell', command=command)), web())
    assert scene.nudge().startswith('3 web results')


def test_other_lines_do_not_reset(tmp_path):
    scene = started(tmp_path)
    scene.append(web(),
                 assistant(tool_use('Write', file_path='C:/proj/docs/other/x.md', content='c')),
                 assistant(tool_use('Read', file_path='C:/proj/docs/knowledge/x.md')),
                 assistant(tool_use('Bash', command='ls docs')),
                 web(),
                 assistant(text('Recorded nothing yet\nit says Recorded: later\nI Recorded: it')),  # not at line start
                 web())
    assert scene.nudge().startswith('3 web results')


def test_user_line_recorded_text_does_not_reset(tmp_path):
    scene = started(tmp_path)
    scene.append(web(), user([text('Recorded: x')]), user('Recorded: x'), web(), web())
    assert scene.nudge().startswith('3 web results')


@pytest.mark.parametrize('message', ['done\nRecorded: docs/knowledge/x.md', 'Recorded: nothing durable -- none',
                                     'done\n**Recorded:** docs/knowledge/x.md', 'done\n- Recorded: nothing -- x',
                                     '> Recorded: x', '  Recorded: x'])
def test_recorded_in_last_assistant_message_resets(tmp_path, message):
    scene = started(tmp_path)
    scene.append(web(), web(), web())  # the transcript may lag at Stop time: this message is not in it yet
    assert scene.run(last_assistant_message=message) == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)


@pytest.mark.parametrize('message', ['', 'I Recorded: it', 'recorded: x', 'Recorded it'])
def test_other_last_assistant_messages_do_not_reset(tmp_path, message):
    scene = started(tmp_path)
    scene.append(web(), web(), web())
    assert scene.nudge(last_assistant_message=message).startswith('3 web results')


def test_blocks_in_one_line_count_in_order(tmp_path):
    scene = started(tmp_path)
    scene.append(assistant(tool_use('WebSearch', query='a'), tool_use('WebFetch', url='u'),
                           tool_use('Write', file_path='docs/knowledge/x.md', content='c'),
                           tool_use('WebSearch', query='b')))
    assert scene.run() == b''
    assert scene.state()['web'] == 1 and scene.offsets() == sizes(scene.transcript)


def test_counts_subagent_files(tmp_path):
    scene = Scene(tmp_path)
    agent = subagent(scene)
    scene.append(*old_part(1))
    scene.append(*old_part(1), path=agent)
    assert scene.run() == b''  # both are large: registered at their sizes
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript, agent)
    scene.append(web(), web())
    scene.append(web(), path=agent)
    assert scene.nudge().startswith('3 web results')
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript, agent)


@pytest.mark.parametrize('padding', [[], [FILLER]], ids=['small', 'large'])
def test_new_subagent_after_state_counts_from_zero(tmp_path, padding):
    scene = started(tmp_path)  # the session has state, so a file it has not seen is new, however big
    agent = subagent(scene, 'agent-2.jsonl')
    scene.append(web(), web(), web(), *padding, path=agent)
    assert scene.nudge().startswith('3 web results')
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript, agent)
    scene.append(web(), path=agent)  # tracked from its end on
    assert scene.run() == b'' and scene.state()['web'] == 1


def registered_with_agent(tmp: Path):
    """A scene whose transcript and one subagent file are both large and registered: only later lines count."""
    scene = Scene(tmp)
    agent = subagent(scene)
    scene.append(*old_part(1))
    scene.append(*old_part(1), path=agent)
    assert scene.run() == b''
    return scene, agent


def test_subagent_text_never_resets(tmp_path):
    scene, agent = registered_with_agent(tmp_path)
    scene.append(web(), web(), web())
    scene.append(assistant(text('Recorded: docs/knowledge/x.md')), path=agent)  # it only reports to its parent
    assert scene.nudge().startswith('3 web results')


@pytest.mark.parametrize('kind', ['write', 'edit with backslashes', 'bash index', 'powershell index'])
def test_subagent_writes_and_index_runs_still_reset(tmp_path, kind):
    scene, agent = registered_with_agent(tmp_path)
    scene.append(web(), web(), web())
    scene.append(RECORDS[kind], path=agent)  # the agent's files are read after the main transcript
    assert scene.run() == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript, agent)


def test_resumes_from_offset(tmp_path):
    scene = started(tmp_path)  # its 5 old web calls would make a recount from zero say 8
    scene.append(web(), web())
    assert scene.run() == b'' and scene.state()['web'] == 2
    scene.append(web())
    assert scene.nudge().startswith('3 web results')


def test_shrunk_transcript_restarts_at_size(tmp_path):
    scene = started(tmp_path)
    old_size = scene.transcript.stat().st_size
    scene.transcript.write_bytes(jsonl(web(), web(), web(), web()))  # rewritten shorter than the stored offset
    assert scene.transcript.stat().st_size < old_size
    assert scene.run() == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)
    scene.append(web())
    assert scene.run() == b'' and scene.state()['web'] == 1


def test_partial_last_line_waits(tmp_path):
    scene = started(tmp_path)
    scene.append(web(), web())
    partial = jsonl(web())[:-1]  # a whole JSON object whose newline is not written yet
    scene.append_bytes(partial)
    assert scene.run() == b''
    assert scene.state()['web'] == 2
    assert scene.offsets() == {scene.transcript: scene.transcript.stat().st_size - len(partial)}
    scene.append_bytes(b'\n')
    assert scene.nudge().startswith('3 web results')  # counted once, when complete
    assert scene.offsets() == sizes(scene.transcript)


def test_stop_hook_active_silent(tmp_path):
    scene = started(tmp_path)
    scene.append(web(), web(), web())
    before = scene.state_file.read_bytes()
    assert scene.run(stop_hook_active=True) == b''
    assert scene.state_file.read_bytes() == before
    assert scene.nudge().startswith('3 web results')  # nothing was consumed


ODD_LINES = [
    'not json', '{"truncated": ', '[1, 2]', '5', 'null', b'{"a": "\xff"}', b'[' * 5000 + b']' * 5000,
    {'message': 5},
    {'type': 'assistant', 'message': {'content': 'text'}},
    {'type': 'assistant', 'message': {'content': [5, None, {'type': 'tool_use'}, {'type': 'text'}]}},
    {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 5}]}},
    {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Write', 'input': 'x'}]}},
    {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Write', 'input': {'file_path': 5}}]}},
    {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Bash', 'input': {'command': None}}]}},
]


def test_bad_lines_are_skipped(tmp_path):
    scene = started(tmp_path)
    scene.append(web(), *ODD_LINES, web(), web())
    assert scene.nudge().startswith('3 web results')  # none of them stopped the scan, counted or reset


@pytest.mark.parametrize('git', ['dir', 'file'])
def test_the_project_root_is_the_git_root_above_cwd(tmp_path, git):
    scene = Scene(tmp_path, git=git)
    deeper = scene.project / 'sub' / 'deeper'
    deeper.mkdir(parents=True)
    scene.append(*old_part(1))
    assert scene.run(cwd=str(deeper)) == b'' and scene.state()['web'] == 0  # the rule was found at the root
    scene.append(web(), web(), web())
    assert scene.nudge(cwd=str(deeper)).startswith('3 web results')


def test_without_git_the_root_is_cwd(tmp_path):
    if any((folder / '.git').exists() for folder in tmp_path.parents):
        pytest.skip('a .git above the temp folder would be the root')
    scene = Scene(tmp_path, git=None)
    inside = scene.project / 'sub'
    inside.mkdir()
    scene.append(web())
    assert scene.run(cwd=str(inside)) == b'' and scene.state() is None  # the rule is a level up: not the root
    assert scene.run() == b'' and scene.state() is not None  # cwd holding the rule is


def test_bad_input_says_nothing(tmp_path):
    scene = Scene(tmp_path)
    scene.append(web())
    good = {'session_id': SESSION, 'transcript_path': str(scene.transcript), 'cwd': str(scene.project)}
    no_cwd = {key: value for key, value in good.items() if key != 'cwd'}
    bad = [b'', b'{not json', b'[]', b'null']
    bad += [json.dumps(fields).encode() for fields in ({**good, 'session_id': '../evil'}, {**good, 'session_id': ''},
                                                       {**good, 'cwd': ''}, {**good, 'cwd': 5}, no_cwd)]
    for data in bad:
        assert scene.run_raw(data) == b''
    assert not (scene.config / 'sinter').exists() and not (scene.config / 'evil.json').exists()
    assert scene.run() == b'' and scene.state() is not None  # the same script is alive


def test_state_defaults_to_the_claude_folder_in_home(tmp_path):
    scene = Scene(tmp_path)
    del scene.env['CLAUDE_CONFIG_DIR']
    scene.append(web())
    assert scene.run() == b''
    assert (scene.home / '.claude' / 'sinter' / 'knowledge-nudge' / f'{SESSION}.json').is_file()
    assert scene.state() is None


@pytest.mark.parametrize('damaged', [b'{broken', b'[]', b'{"offsets": 5, "web": "x"}', b'{"web": 2}', b'',
                                     b'{"offsets": {"a": -4}, "web": 1}', b'{"offsets": {"a": "x"}, "web": 1}'])
def test_damaged_state_is_a_new_session(tmp_path, damaged):
    # Not "a session with state": its large files register at their size, they are not counted whole as new files.
    scene = Scene(tmp_path)
    agent = subagent(scene)
    scene.state_file.parent.mkdir(parents=True)
    scene.state_file.write_bytes(damaged)
    scene.append(*old_part(3))
    scene.append(*old_part(3), path=agent)
    assert scene.run() == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript, agent)


def test_a_negative_offset_in_state_is_damage(tmp_path):
    scene = started(tmp_path)
    scene.state_file.write_text(json.dumps({'offsets': {scene.transcript.as_posix(): -4}, 'web': 2}), encoding='utf-8')
    assert scene.run() == b''  # a new session: the large transcript restarts at its size
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)


def test_missing_transcript_is_silent(tmp_path):
    scene = Scene(tmp_path)
    assert scene.run() == b''
    assert scene.run(transcript_path='') == b''
    scene.append(web())  # the same script is alive: the file registers once it exists
    assert scene.run() == b'' and scene.offsets() == sizes(scene.transcript)


OVER_CAP = 34 * 1024 * 1024  # more than the 32 MiB of one file's unread bytes a run will scan


def grow_to(path: Path, size: int) -> None:
    """Extend a file to `size` with zero bytes, which the file system need not write."""
    with open(path, 'r+b') as handle:
        handle.truncate(size)


def test_new_subagent_file_over_the_cap_is_skipped(tmp_path):
    scene = started(tmp_path)  # the session has state, so an unseen file counts whole, unless it is too big to read
    scene.append(web(), web())
    assert scene.run() == b'' and scene.state()['web'] == 2
    agent = subagent(scene, 'agent-huge.jsonl')
    scene.append(web(), web(), web(), path=agent)
    grow_to(agent, OVER_CAP)
    assert scene.run() == b''  # its 3 web calls stay unread: a missed nudge is the cheap failure
    assert scene.state()['web'] == 2 and scene.offsets() == sizes(scene.transcript, agent)
    assert agent.stat().st_size == OVER_CAP


def test_delta_over_the_cap_is_skipped(tmp_path):
    scene = started(tmp_path)
    scene.append(web(), web(), web())
    grow_to(scene.transcript, scene.transcript.stat().st_size + OVER_CAP)
    assert scene.run() == b''
    assert scene.state()['web'] == 0 and scene.offsets() == sizes(scene.transcript)


def test_files_under_the_cap_are_read(tmp_path):
    scene = started(tmp_path)
    agent = subagent(scene, 'agent-30mb.jsonl')
    scene.append(web(), web(), web(), assistant(text('x' * 30_000_000)), path=agent)
    assert agent.stat().st_size < 32 * 1024 * 1024
    assert scene.nudge().startswith('3 web results')
    assert scene.offsets() == sizes(scene.transcript, agent)
    scene.append(assistant(text('x' * 30_000_000)), web(), web(), web())  # a 30 MB delta of a seen file too
    assert scene.nudge().startswith('3 web results')


def load_hook(scene: Scene):
    spec = importlib.util.spec_from_file_location('knowledge_nudge', scene.hook)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def test_state_is_saved_after_each_file(tmp_path, monkeypatch):
    # A run that dies on a later file (the hook's timeout, an error) keeps what the earlier files gave.
    scene = Scene(tmp_path)
    agent = subagent(scene)
    scene.append(web(), web())
    scene.append(web(), path=agent)
    hook = load_hook(scene)
    real_scan = hook.scan

    def scan(path, *arguments):
        if path.name == agent.name:
            raise RuntimeError('killed while reading the second file')
        return real_scan(path, *arguments)
    monkeypatch.setattr(hook, 'scan', scan)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(scene.config))
    monkeypatch.setattr(sys, 'stdin', io.TextIOWrapper(io.BytesIO(json.dumps(scene.payload()).encode('utf-8'))))
    assert hook.main() == 0
    assert scene.state()['web'] == 2 and scene.offsets() == sizes(scene.transcript)


def test_old_state_files_are_pruned(tmp_path):
    scene = Scene(tmp_path)
    folder = scene.state_file.parent
    folder.mkdir(parents=True)
    for name, days in (('old.json', 31), ('stray.json.tmp', 40), ('recent.json', 29), ('notes.txt', 40)):
        (folder / name).write_text('{}', encoding='utf-8')
        then = time.time() - days * 86400
        os.utime(folder / name, (then, then))
    scene.append(web())
    assert scene.run() == b''
    assert sorted(path.name for path in folder.iterdir()) == sorted(['recent.json', 'notes.txt', f'{SESSION}.json'])


def test_a_long_run_of_blank_lines_is_cheap(tmp_path):
    # A pattern letting whitespace span lines backtracks quadratically on blank lines (16,000 cost 224 ms).
    scene = started(tmp_path)
    scene.append(assistant(text('\n' * 300_000 + 'x')), web(), web(), web())
    assert b'3 web results' in scene.run_process(timeout=10)  # its own process: the one call that can be timed out
