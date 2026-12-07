"""stream.py: Claude Code stream-json lines -> Event list (plan Task 11a; spec install-from-link §Pass)."""
import json

import pytest

import stream
from stream import Event


def _line(raw) -> str:
    return json.dumps(raw)


def test_init_line_is_one_init_event():
    assert stream.parse_line(_line({'type': 'system', 'subtype': 'init', 'model': 'm'}), 4) == [Event(4, 'init')]


def test_assistant_text_and_tool_use_get_consecutive_indices():
    raw = {'type': 'assistant', 'message': {'content': [
        {'type': 'text', 'text': 'Where should I clone Sinter?'},
        {'type': 'thinking', 'thinking': 'skipped'},
        {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Bash', 'input': {'command': 'git status'}},
    ]}}
    assert stream.parse_line(_line(raw), 7) == [
        Event(7, 'text', text='Where should I clone Sinter?'),
        Event(8, 'tool_use', tool_use_id='toolu_1', name='Bash', input={'command': 'git status'}),
    ]


def test_tool_use_without_dict_input_gets_empty_input():
    raw = {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 'toolu_2', 'name': 'Read'}]}}
    assert stream.parse_line(_line(raw), 0) == [Event(0, 'tool_use', tool_use_id='toolu_2', name='Read', input={})]


@pytest.mark.parametrize('content, text', [
    ('plain result', 'plain result'),
    ([{'type': 'text', 'text': 'one'}, {'type': 'image'}, {'type': 'text', 'text': 'two'}], 'one\ntwo'),
    (None, ''),
])
def test_tool_result_text_from_string_or_list(content, text):
    raw = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'toolu_1', 'content': content}]}}
    assert stream.parse_line(_line(raw), 2) == [Event(2, 'tool_result', tool_use_id='toolu_1', text=text)]


def test_error_result_carries_is_error_and_exit_code():
    raw = {'type': 'user', 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': 'toolu_3', 'content': 'Exit code 1\nfatal: no remote', 'is_error': True}]}}
    [event] = stream.parse_line(_line(raw), 0)
    assert (event.kind, event.is_error, event.exit_code) == ('tool_result', True, 1)


def test_result_without_exit_code_line_has_none():
    raw = {'type': 'user', 'message': {'content': [
        {'type': 'tool_result', 'tool_use_id': 'toolu_4', 'content': 'output\nExit code 3 later'}]}}
    assert stream.parse_line(_line(raw), 0)[0].exit_code is None


def test_user_plain_text_gives_no_event():
    raw = {'type': 'user', 'message': {'content': 'Install Sinter from this link'}}
    assert stream.parse_line(_line(raw), 0) == []


def test_result_line():
    raw = {'type': 'result', 'subtype': 'success', 'result': 'Done.', 'is_error': False}
    assert stream.parse_line(_line(raw), 9) == [Event(9, 'result', text='Done.')]


@pytest.mark.parametrize('event_key', ['hook_event', 'hook_event_name'])
def test_hook_start_and_end(event_key):
    start = {'type': 'system', 'subtype': 'hook_started', event_key: 'PreToolUse', 'tool_use_id': 'toolu_5'}
    end = {'type': 'system', 'subtype': 'hook_response', event_key: 'PreToolUse', 'tool_use_id': 'toolu_5',
           'exit_code': 2}
    assert stream.parse_line(_line(start), 1) == [Event(1, 'hook_start', tool_use_id='toolu_5', name='PreToolUse')]
    assert stream.parse_line(_line(end), 2) == [
        Event(2, 'hook_end', tool_use_id='toolu_5', name='PreToolUse', exit_code=2)]


@pytest.mark.parametrize('raw', [
    {'type': 'system', 'subtype': 'init'},
    {'type': 'system', 'subtype': 'compact_boundary'},
    {'type': 'assistant'},
    {'subtype': 'hook_started', 'hook_event': 'PreToolUse'},
])
def test_hook_event_of_ignores_other_lines(raw):
    assert stream.hook_event_of(raw) is None


@pytest.mark.parametrize('line', [
    'not json',
    '',
    '[1, 2]',
    '"text"',
    _line({'type': 'mystery'}),
    _line({'type': 'assistant'}),
    _line({'type': 'assistant', 'message': 'text'}),
    _line({'type': 'assistant', 'message': {'content': 'text'}}),
    _line({'type': 'assistant', 'message': {'content': [3, None, {'type': 'text', 'text': 5}]}}),
    _line({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': [7]}]}})[:-3],
    _line({'type': 'system', 'subtype': 'hook_response', 'hook_event': 'PreToolUse', 'exit_code': 'two'})[:-1],
])
def test_malformed_or_unknown_line_gives_no_events(line):
    assert stream.parse_line(line, 0) == []


def test_bad_field_types_never_raise():
    raw = {'type': 'system', 'subtype': 'hook_response', 'hook_event': 'PreToolUse', 'tool_use_id': 5,
           'exit_code': True}
    assert stream.parse_line(_line(raw), 0) == [Event(0, 'hook_end', name='PreToolUse')]


def test_parse_lines_numbers_events_across_lines_and_skips_bad_ones():
    lines = [
        _line({'type': 'system', 'subtype': 'init'}),
        'garbage',
        '',
        _line({'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': 'Hi'}, {'type': 'tool_use', 'id': 't1', 'name': 'Bash', 'input': {}}]}}),
        _line({'type': 'result', 'result': 'ok'}),
    ]
    events = stream.parse_lines(lines)
    assert [(event.index, event.kind) for event in events] == [
        (0, 'init'), (1, 'text'), (2, 'tool_use'), (3, 'result')]


def test_parse_lines_counted_reports_dropped_lines():
    """Malformed JSON, a non-object and an unknown type are dropped; blank lines and known lines with no event
    (user plain text) are not."""
    lines = ['{bad', '', '[1]', _line({'type': 'mystery'}), _line({'type': 'system', 'subtype': 'init'}),
             _line({'type': 'user', 'message': {'content': 'plain words'}}), '   ']
    events, dropped = stream.parse_lines_counted(lines)
    assert events == [Event(0, 'init')]
    assert dropped == 3
    assert stream.parse_lines(lines) == events
