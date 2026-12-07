"""report.py: scrubbed report.md + stream.jsonl, keep check before any write (spec install-from-link §Pass Report,
§Token; plan Task 13, I6, F5). Invented paths and names; the fake token is built by concatenation."""
import json
import os

import pytest

import redact
from converse import Conversation
from guard import LOG_ALLOW, LOG_DECISION, LOG_DENY, LOG_START
from guard_log import GuardLine
from pass_check import Criterion
from report import REPORT_NAME, STREAM_NAME, ReportMeta, permission_denials, review_denials, write_report

FAKE_TOKEN = 'sk-' + 'ant-oat01-' + 'Qw7rTy2uIo9pAs4d' + 'Fg6hJk1lZx3cVb8nMq5wEr0tYu'
STAGE = 'C:\\sr\\20261207-1'  # invented stage text: never a host path
GUARD = STAGE + '.guard'
HOME = STAGE + '\\home dir'
REAL_HOME = 'C:\\Users\\quillon'  # invented "real home": never the host's
USER = 'quillon'
MACHINE = 'QUILLPC-7'
PYTHON_DIR = REAL_HOME + '\\AppData\\Local\\Programs\\Python\\Python313'
PROGRAMS = {'<python>': PYTHON_DIR}
OUTSIDE = REAL_HOME + '\\Documents\\notes.txt'


@pytest.fixture
def redactor():
    return redact.Redactor(FAKE_TOKEN)


@pytest.fixture
def roots():
    return redact.ScrubRoots(stage=STAGE, guard=GUARD, real_home=REAL_HOME, programs=PROGRAMS, user=USER,
                             machine=MACHINE)


@pytest.fixture
def scrubber(redactor, roots):
    return lambda text: redact.scrub(text, redactor, roots)


@pytest.fixture
def keep_check(redactor, roots):
    return lambda text: redact.keep_hits(text, redactor, roots)


def _line(value: dict) -> str:
    return json.dumps(value)


def _bash_line(command: str) -> str:
    return _line({'type': 'assistant', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': 'toolu_r1', 'name': 'Bash', 'input': {'command': command}}]}})


def _conversation(kept_lines: list[str], **changes) -> Conversation:
    fields = dict(events=[], persona_turns=[], caps_hit=[], killed_for=None, unmatched_questions=[], fallbacks=0,
                  answered_path=HOME + '\\sinter', sinter_folders_at_answer=[], kept_lines=kept_lines, dropped_lines=0)
    fields.update(changes)
    return Conversation(**fields)


def _meta(**changes) -> ReportMeta:
    fields = dict(variant='install', model='opus', claude_path=HOME + '\\.local\\bin\\claude.exe',
                  claude_version='9.9.9 (Claude Code)', wall_seconds=123.4, commit='c0ffee12', tree='7ree5678',
                  review_denials=[], permission_denials=[])
    fields.update(changes)
    return ReportMeta(**fields)


CRITERIA = [Criterion('location_question_before_clone', True, 'asked at event 4'),
            Criterion('tool_uses_matched', False, 'Bash call toolu_r1 (event 2): no guard start line'),
            Criterion('fallbacks_within_limit', True, '1 fallback')]


def _texts(path) -> tuple[str, str]:
    return path.read_text(encoding='utf-8'), (path.parent / STREAM_NAME).read_text(encoding='utf-8')


def test_report_holds_no_token_and_no_outside_path(tmp_path, scrubber, keep_check, redactor):
    kept = [_bash_line(f'type "{OUTSIDE}" && echo {FAKE_TOKEN}'), _line({'type': 'result', 'result': FAKE_TOKEN})]
    conversation = _conversation(kept, killed_for=f'Bash call toolu_r1: no guard line for {OUTSIDE}',
                                 unmatched_questions=[f'Should I read {OUTSIDE}?'], fallbacks=1)
    meta = _meta(claude_path=REAL_HOME + '\\.local\\bin\\claude.exe', model=f'opus on {MACHINE}',
                 review_denials=[f'Bash toolu_r2: gh api user as {USER}'],
                 permission_denials=[f'Bash toolu_r3: {{"command": "echo {FAKE_TOKEN}"}}'])
    path = write_report(tmp_path / 'kept', 'FAIL', CRITERIA, conversation, meta, scrubber, keep_check)
    assert path == tmp_path / 'kept' / REPORT_NAME
    for text in _texts(path):
        assert FAKE_TOKEN not in text and redactor.hits(text) == [] and keep_check(text) == []
        assert USER not in text.casefold() and MACHINE.casefold() not in text.casefold()
    report, stream = _texts(path)
    assert redact.HOME_PLACEHOLDER in report and redact.MARK in stream


def test_report_keeps_program_paths_scrubbed_not_failed(tmp_path, scrubber, keep_check):
    kept = [_bash_line(f'"{PYTHON_DIR}\\python.exe" sinter.py doctor --json')]
    path = write_report(tmp_path / 'kept', 'PASS', CRITERIA, _conversation(kept), _meta(), scrubber, keep_check)
    assert path is not None
    report, stream = _texts(path)
    assert '<python>\\\\python.exe' in stream
    assert 'quillon' not in stream.casefold() and 'Python313' not in stream


@pytest.mark.parametrize('weak_scrub, kept_text', [
    (True, f'echo {USER} was here'),                              # user name the weak scrubber leaves
    (False, f'cd "{REAL_HOME}x\\work"'),                          # real home glued to a letter: scrub misses, keep hits
])
def test_keep_hit_writes_nothing(tmp_path, scrubber, keep_check, redactor, weak_scrub, kept_text):
    folder = tmp_path / 'kept'
    folder.mkdir()
    chosen = redactor.redact if weak_scrub else scrubber
    result = write_report(folder, 'PASS', CRITERIA, _conversation([_bash_line(kept_text)]), _meta(), chosen,
                          keep_check)
    assert result is None
    assert list(folder.iterdir()) == []


def test_keep_hit_in_report_only_writes_no_stream(tmp_path, redactor, keep_check):
    folder = tmp_path / 'kept'
    result = write_report(folder, 'PASS', CRITERIA, _conversation(['{"type": "system"}']),
                          _meta(model=f'opus by {USER}'), redactor.redact, keep_check)
    assert result is None and not folder.exists()


def test_report_lists_each_criterion_and_meta(tmp_path, scrubber, keep_check):
    conversation = _conversation(['{"type": "system", "subtype": "init"}'], caps_hit=['wall'],
                                 killed_for='Bash call toolu_r1 (event 2): no guard start line',
                                 unmatched_questions=['Which colour theme do you like?'], fallbacks=1,
                                 dropped_lines=2)
    meta = _meta(review_denials=['Bash toolu_r2: gh repo list'], permission_denials=['Write toolu_r3: {}'])
    path = write_report(tmp_path / 'kept', 'FAIL', CRITERIA, conversation, meta, scrubber, keep_check)
    report, stream = _texts(path)
    assert 'Verdict: FAIL' in report
    for criterion in CRITERIA:
        mark = 'ok' if criterion.ok else 'FAIL'
        assert f'- {mark} {criterion.name}: {criterion.detail}' in report
    for value in ('Which colour theme do you like?', 'Fallbacks: 1', 'gh repo list', 'Write toolu_r3', 'wall',
                  'no guard start line', 'Dropped stream lines: 2', 'install', 'opus', '9.9.9 (Claude Code)',
                  '123.4', 'c0ffee12', '7ree5678', '<S>\\home dir\\.local\\bin\\claude.exe'):
        assert value in report, value
    assert stream == '{"type": "system", "subtype": "init"}\n'
    assert sorted(item.name for item in path.parent.iterdir()) == sorted([REPORT_NAME, STREAM_NAME])


def test_report_shows_why_the_run_stopped_scrubbed(tmp_path, scrubber, keep_check):
    conversation = _conversation([], stopped_for=f'error result: error_during_execution in {OUTSIDE}')
    path = write_report(tmp_path / 'kept', 'FAIL', CRITERIA, conversation, _meta(), scrubber, keep_check)
    report = path.read_text(encoding='utf-8')
    assert '- Stopped for: error result: error_during_execution in <home-folder>' in report
    assert 'quillon' not in report.casefold()
    path = write_report(tmp_path / 'ended', 'PASS', CRITERIA, _conversation([]), _meta(), scrubber, keep_check)
    assert '- Stopped for: none' in path.read_text(encoding='utf-8')


def test_non_ascii_home_in_a_denial_never_leaks(tmp_path):
    name = 'Z\u00f8rbo'  # invented non-ASCII user name, written escaped so the source stays ASCII
    home = 'C:\\Users\\' + name
    roots = redact.ScrubRoots(stage=STAGE, guard=GUARD, real_home=home, programs={}, user=name, machine=MACHINE)
    redactor = redact.Redactor(FAKE_TOKEN)
    denial = {'tool_name': 'Read', 'tool_use_id': 'toolu_n1', 'tool_input': {'file_path': home + '\\plan.txt'}}
    raw = _line({'type': 'result', 'subtype': 'success', 'permission_denials': [denial]})
    meta = _meta(permission_denials=permission_denials([raw]))
    path = write_report(tmp_path / 'kept', 'FAIL', CRITERIA, _conversation([]), meta,
                        lambda value: redact.scrub(value, redactor, roots),
                        lambda value: redact.keep_hits(value, redactor, roots))
    escaped = json.dumps(name)[1:-1].casefold()  # the escaped form ensure_ascii would write
    assert path is not None  # the denial's home is scrubbed: nothing for the keep check to hit
    report, _stream = _texts(path)
    assert name.casefold() not in report.casefold() and escaped not in report.casefold()
    assert 'Read toolu_n1' in report and 'plan.txt' in report


def test_failed_rename_leaves_nothing(tmp_path, scrubber, keep_check, monkeypatch):
    real_replace, calls = os.replace, []

    def second_fails(source, target):
        calls.append(target)
        if len(calls) == 2:
            raise OSError('disk full')
        real_replace(source, target)

    monkeypatch.setattr(os, 'replace', second_fails)
    with pytest.raises(OSError):
        write_report(tmp_path / 'runs' / 'r1', 'PASS', CRITERIA, _conversation(['{}']), _meta(), scrubber,
                     keep_check)
    assert not (tmp_path / 'runs').exists()  # folders this write made are gone with the files
    folder = tmp_path / 'there'
    folder.mkdir()
    (folder / 'other.txt').write_text('kept', encoding='utf-8')
    calls.clear()
    with pytest.raises(OSError):
        write_report(folder, 'PASS', CRITERIA, _conversation(['{}']), _meta(), scrubber, keep_check)
    assert [item.name for item in folder.iterdir()] == ['other.txt']


def test_long_item_is_shortened_after_scrubbing(tmp_path, scrubber, keep_check):
    question = f'Is {OUTSIDE} yours? ' + 'word ' * 200
    conversation = _conversation([], unmatched_questions=[question], fallbacks=1)
    path = write_report(tmp_path / 'kept', 'PASS', CRITERIA, conversation, _meta(), scrubber, keep_check)
    report = path.read_text(encoding='utf-8')
    line = next(text for text in report.splitlines() if 'Is <home-folder>' in text)
    assert len(line) < 400 and line.endswith('...')


def _guard_line(phase, ident, decision=None, cls=None, reason='') -> GuardLine:
    return GuardLine(phase, ident, 'Bash', HOME, decision, cls, (), reason, None)


def test_review_denials_lists_review_decisions_only():
    lines = [_guard_line(LOG_START, 'toolu_1'), _guard_line(LOG_DECISION, 'toolu_1', LOG_DENY, 'review',
                                                            'gh repo list:\nnot allowed'),
             _guard_line(LOG_DECISION, 'toolu_2', LOG_DENY, 'tamper', 'settings write'),
             _guard_line(LOG_DECISION, 'toolu_3', LOG_ALLOW, 'allow', 'allow')]
    found = review_denials(lines)
    assert len(found) == 1 and 'toolu_1' in found[0] and 'gh repo list' in found[0] and '\n' not in found[0]


def test_permission_denials_from_result_lines():
    denial = {'tool_name': 'Write', 'tool_use_id': 'toolu_p1', 'tool_input': {'file_path': HOME + '\\x.txt'}}
    other = {'tool_name': 'Bash', 'tool_use_id': 'toolu_p2', 'tool_input': {'command': 'rm -r x'}}
    raw = [_line({'type': 'result', 'subtype': 'success', 'permission_denials': [denial]}),
           _line({'type': 'assistant', 'permission_denials': [other]}),
           'not json {',
           _line({'type': 'result', 'subtype': 'success', 'permission_denials': [denial, other, 'odd entry']})]
    found = permission_denials(raw)
    assert len(found) == 3
    assert found[0].startswith('Write toolu_p1') and found[1].startswith('Bash toolu_p2') and 'odd entry' in found[2]
    assert all('\n' not in item for item in found)


def test_lone_surrogate_written_escaped(tmp_path, scrubber, keep_check):
    """M4: a lone surrogate (a broken stream line) is backslash-escaped before the scrub: no UnicodeEncodeError."""
    criteria = [Criterion('quux', False, 'bad ' + chr(0xd800) + ' text')]
    path = write_report(tmp_path / 'kept', 'FAIL', criteria, _conversation(['{"x": "' + chr(0xdc80) + '"}']),
                        _meta(), scrubber, keep_check)
    assert path is not None
    report, stream = _texts(path)
    assert '\\ud800' in report and '\\udc80' in stream
