"""measure.py: numbers of one conversation, and the before/after table."""
import json

import live_phase
import measure
from guard_log import GuardLine
from persona import Answer
from pass_check import PersonaTurn
from stream import Event


def result_line(**models):
    return json.dumps({'type': 'result', 'subtype': 'success', 'modelUsage': models})


def test_tokens_are_the_last_result_line_summed_over_models():
    early = result_line(quux={'inputTokens': 5, 'outputTokens': 5})
    last = result_line(quux={'inputTokens': 10, 'outputTokens': 20, 'cacheReadInputTokens': 30,
                             'cacheCreationInputTokens': 40}, zorbo={'inputTokens': 1, 'outputTokens': 2})
    assert measure.token_totals([early, 'not json', last]) == {
        'tokens_input': 11, 'tokens_output': 22, 'tokens_cache_read': 30, 'tokens_cache_write': 40}
    assert set(measure.token_totals(['{"type": "result"}']).values()) == {None}


def test_measure_counts_calls_errors_denials_and_replies():
    talk = live_phase.empty_conversation()
    talk.events += [Event(0, 'tool_use', name='Bash'), Event(1, 'tool_result', is_error=True),
                    Event(2, 'tool_use', name='Read'), Event(3, 'tool_result')]
    talk.persona_turns.append(PersonaTurn(0, 'Where?', Answer('There', 'location')))
    lines = [GuardLine('start', 'a', 'Bash', '', None, None, (), '', None),
             GuardLine('decision', 'a', 'Bash', '', 'deny', 'review', (), 'quux', None),
             GuardLine('decision', 'b', 'Read', '', 'allow', 'allow', (), 'allow', None)]
    found = measure.measure(talk, lines, 12.34)
    assert (found['tool_calls'], found['tool_errors'], found['guard_denials'], found['person_replies'],
            found['seconds'], found['stopped_for']) == (2, 1, 1, 1, 12.3, None)


def test_conditions_come_from_the_init_line():
    line = json.dumps({'type': 'system', 'subtype': 'init', 'model': 'quux', 'claude_code_version': '9',
                       'plugins': [{'name': 'zorbo', 'path': 'C:/secret'}], 'skills': ['b', 'a']})
    assert measure.conditions(['not json', line]) == {'model': 'quux', 'claude_version': '9', 'plugins': ['zorbo'],
                                                      'skills': ['a', 'b']}


def bench(tmp_path, name, seconds, works=True, stopped=None, model='quux'):
    path = tmp_path / name
    path.write_text(json.dumps({'install': {'seconds': 10, 'model': model},
                                'feature': {'seconds': seconds, 'works': works, 'stopped_for': stopped}}),
                    encoding='utf-8')
    return str(path)


def test_compare_counts_only_whole_runs_where_the_feature_worked(tmp_path, capsys):
    assert measure.main(['--before', bench(tmp_path, 'a', 100), bench(tmp_path, 'b', 300),
                         bench(tmp_path, 'c', 1, False),
                         '--after', bench(tmp_path, 'd', 50), bench(tmp_path, 'e', 1, True, 'wall cap')]) == 0
    out = capsys.readouterr().out
    assert '| feature | seconds | 200 | 50 | -75% |' in out
    assert 'install 3 before, 2 after; feature 2 before, 1 after' in out
    assert 'Feature worked, before: 2 of 3.' in out and 'NOT COMPARABLE' not in out


def test_compare_says_when_runs_are_not_comparable(tmp_path, capsys):
    measure.main(['--before', bench(tmp_path, 'a', 5), '--after', bench(tmp_path, 'b', 5, model='other')])
    assert 'NOT COMPARABLE: install runs differ in model: "other", "quux".' in capsys.readouterr().out
