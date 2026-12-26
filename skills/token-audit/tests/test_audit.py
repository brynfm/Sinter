"""token-audit: read-only measures over a planted setup and planted transcripts; no real machine, no model calls."""
import contextlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'skill'))
import audit  # noqa: E402

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)


def call(when, read=0, write=0, output=10, short=0, id_=None):
    return {'type': 'assistant', 'timestamp': when.isoformat().replace('+00:00', 'Z'), 'uuid': id_ or when.isoformat(),
            'message': {'id': id_ or when.isoformat(), 'model': 'opus', 'usage': {
                'cache_read_input_tokens': read, 'cache_creation_input_tokens': write, 'input_tokens': 1, 'output_tokens': output,
                'cache_creation': {'ephemeral_5m_input_tokens': short}}}}


def lines(path: Path, entries: list):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(entry) + '\n' for entry in entries), encoding='utf-8')


def world(tmp_path):
    claude, project = tmp_path / 'home' / '.claude', tmp_path / 'proj'
    claude.mkdir(parents=True)
    (project / '.claude' / 'rules').mkdir(parents=True)
    return claude, project


def test_memory_counts_scope_imports_and_always_loaded_rules_only(tmp_path):
    claude, project = world(tmp_path)
    (claude / 'CLAUDE.md').write_text('x' * 24000 + '\n@extra.md\n', encoding='utf-8')
    (claude / 'extra.md').write_text('y' * 400, encoding='utf-8')
    (project / 'CLAUDE.md').write_text('z' * 400, encoding='utf-8')
    (project / '.claude' / 'rules' / 'always.md').write_text('a' * 400, encoding='utf-8')
    (project / '.claude' / 'rules' / 'scoped.md').write_text('---\npaths: src/**\n---\n' + 'b' * 4000, encoding='utf-8')
    section = audit.memory_section(project, claude)
    names = {Path(name).name for name in section['files']}
    assert {'CLAUDE.md', 'extra.md', 'always.md'} <= names and 'scoped.md' not in names
    assert section['total'] > audit.ONE_FILE_TOKENS and str(claude / 'CLAUDE.md') in section['over']


@pytest.mark.parametrize('beside, counted', [('', True), ('CLAUDE.md', False), ('CLAUDE.local.md', False)])
def test_agents_md_counts_only_where_claude_code_reads_it(tmp_path, beside, counted):
    claude, project = world(tmp_path)
    (project / 'CLAUDE.md').unlink(missing_ok=True)
    (project / 'AGENTS.md').write_text('w' * 400, encoding='utf-8')
    if beside:
        (tmp_path / beside).write_text('w' * 400, encoding='utf-8')
    assert (project / 'AGENTS.md' in audit.instruction_files(project, claude)) is counted


def test_a_proxy_is_named_and_its_value_never_shown(tmp_path):
    claude, project = world(tmp_path)
    (claude / 'settings.json').write_text(json.dumps({
        'mcpServers': {'one': {}}, 'enabledPlugins': {'p@m': True, 'off@m': False}}), encoding='utf-8')
    manifest = claude / 'plugins' / 'cache' / 'm' / 'p' / '1.0' / '.mcp.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({'mcpServers': {'two': {}}}), encoding='utf-8')
    section = audit.tool_section(project, claude, {'ANTHROPIC_BASE_URL': 'https://secret.example'})
    assert section['proxyVariables'] == ['ANTHROPIC_BASE_URL'] and 'secret.example' not in json.dumps(section)
    assert section['servers'] == ['one', 'p:two'] and section['plugins'] == ['p@m']


def test_model_and_agents(tmp_path):
    claude, project = world(tmp_path)
    (claude / 'settings.json').write_text(json.dumps({'model': 'opusplan', 'effortLevel': 'high'}), encoding='utf-8')
    (claude / 'agents').mkdir()
    (claude / 'agents' / 'set.md').write_text('---\nname: a\nmodel: sonnet\n---\nmodel: not this\n', encoding='utf-8')
    (claude / 'agents' / 'none.md').write_text('---\nname: b\n---\nmodel: not this\n', encoding='utf-8')
    assert audit.model_section(claude, {})['switchesByItself'] is True
    agents = {Path(k).name: v for k, v in audit.agent_section(project, claude).items()}
    assert agents == {'set.md': 'sonnet', 'none.md': 'inherits'}


def test_a_schedule_past_the_cache_lifetime_is_flagged(monkeypatch):
    monkeypatch.setattr(audit.sys, 'platform', 'linux')
    crontab = '*/45 * * * * claude -p a\n*/90 * * * * sinter b\n*/5 * * * * other\n# claude off\n0 3 * * * claude -p c\n'
    rows = audit.scheduled_section(lambda args: crontab)
    assert [row['missesCache'] for row in rows] == [False, True, None]


def test_cache_shares_cold_wakes_agents_and_shell_lengths(tmp_path):
    claude, _ = world(tmp_path)
    t = NOW - timedelta(days=1)
    entries = [call(t, write=10000), call(t + timedelta(minutes=1), read=10000),
               call(t + timedelta(hours=2), write=10000),  # cold
               call(t + timedelta(hours=4), write=100, read=10),  # the context fell: a compaction, not a wake
               {'type': 'assistant', 'timestamp': (t - timedelta(days=9)).isoformat(), 'message': {'content': [
                   {'type': 'tool_use', 'id': 'old', 'name': 'Bash'}]}},
               {'type': 'user', 'timestamp': (t - timedelta(days=9)).isoformat(), 'message': {'content': [
                   {'type': 'tool_result', 'tool_use_id': 'old', 'content': 'O' * audit.SHELL_CHARS}]}},
               {'type': 'assistant', 'timestamp': t.isoformat(), 'message': {'content': [
                   {'type': 'tool_use', 'id': 'a', 'name': 'Bash'}, {'type': 'tool_use', 'id': 'b', 'name': 'Read'}]}},
               {'type': 'user', 'timestamp': t.isoformat(), 'message': {'content': [
                   {'type': 'tool_result', 'tool_use_id': 'a', 'content': 'S' * audit.SHELL_CHARS},
                   {'type': 'tool_result', 'tool_use_id': 'b', 'content': 'R' * audit.SHELL_CHARS}]}}]
    lines(claude / 'projects' / 'p' / 's.jsonl', entries)
    repeated = call(t, read=1000, output=0, id_='same')
    lines(claude / 'projects' / 'p' / 's' / 'subagents' / 'agent-1.jsonl', [repeated, repeated])
    section = audit.cache_section(claude, NOW, 7)
    assert section['coldWakes'] == 1 and section['wakeContextMedian'] == 10001
    assert section['coldCostM'] == round(20000 / 1e6, 1)
    assert section['shellResults'] == 1 and section['shellLarge'] == 1
    assert 0 < section['agentsShare'] < 5  # the repeated request counted once: 1000 * 0.1 + 1 uncached
    assert section['newestSession']['calls'] == 4


def test_a_cache_read_weighs_by_its_model():
    assert audit.read_weight('claude-opus-5-6') == .05 and audit.read_weight('claude-sonnet-5-6') == .05
    assert audit.read_weight('claude-opus-5-5') == .05 and audit.read_weight('claude-sonnet-5-5') == .05
    assert audit.read_weight('claude-fable-5-1') == .025 and audit.read_weight('claude-opus-5') == .1
    assert audit.read_weight('claude-fable-5-2') == .025  # default Fable from 2.1.321


def test_old_calls_are_outside_the_window(tmp_path):
    claude, _ = world(tmp_path)
    lines(claude / 'projects' / 'p' / 's.jsonl', [call(NOW - timedelta(days=20), write=999999), call(NOW - timedelta(days=1), write=100)])
    assert audit.cache_section(claude, NOW, 7)['inputEquivalentM'] == 0.0


def test_a_broken_line_is_skipped(tmp_path):
    claude, _ = world(tmp_path)
    path = claude / 'projects' / 'p' / 's.jsonl'
    lines(path, [call(NOW - timedelta(hours=1), write=100)])
    with open(path, 'a', encoding='utf-8') as out:
        out.write('{"usage" broken\n')
    assert audit.cache_section(claude, NOW, 7)['newestSession']['calls'] == 1


def test_no_transcripts_is_a_report_not_a_crash(tmp_path):
    claude, project = world(tmp_path)
    report = audit.build(project, claude, {}, NOW, 7, run=lambda args: '')
    assert report['cache']['newestSession'] is None and report['findings']


def test_findings_are_sorted_by_cost_with_severity_from_the_numbers(tmp_path):
    claude, project = world(tmp_path)
    t = NOW - timedelta(days=1)
    lines(claude / 'projects' / 'p' / 's.jsonl', [call(t, write=1000000), call(t + timedelta(hours=2), write=1000000, read=0)])
    rows = audit.findings(audit.build(project, claude, {}, NOW, 7, run=lambda args: ''))
    assert rows[0][1] == 'Cold wakes rewrite the cache' and rows[0][2] == 'RED'
    assert [row[0] for row in rows] == sorted((row[0] for row in rows), reverse=True)


def test_due_first_then_after_a_new_plugin_a_major_file_or_the_interval_not_a_small_edit(tmp_path):
    claude, project = world(tmp_path)
    (claude / 'CLAUDE.md').write_text('x' * 4000, encoding='utf-8')
    settings = {'enabledPlugins': {'a@m': True}}
    (claude / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
    assert audit.due(project, claude, NOW)[0] is True
    assert 'Recorded' in audit.mark(project, claude, NOW)
    assert audit.due(project, claude, NOW + timedelta(days=1))[0] is False
    (claude / 'CLAUDE.md').write_text('x' * 4100, encoding='utf-8')
    assert audit.due(project, claude, NOW + timedelta(days=1))[0] is False
    (claude / 'CLAUDE.md').write_text('x' * 6000, encoding='utf-8')
    assert 'instruction file' in audit.due(project, claude, NOW)[1]
    (claude / 'CLAUDE.md').write_text('x' * 4000, encoding='utf-8')
    settings['enabledPlugins']['b@m'] = True
    (claude / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
    assert 'b@m' in audit.due(project, claude, NOW)[1]
    settings['enabledPlugins'].pop('b@m')
    (claude / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
    assert '30 days' in audit.due(project, claude, NOW + timedelta(days=30))[1]


def test_report_and_due_write_nothing_and_mark_only_its_own_state(tmp_path):
    claude, project = world(tmp_path)
    (claude / 'settings.json').write_text('{}', encoding='utf-8')
    env = {'CLAUDE_CONFIG_DIR': str(claude)}

    def files():
        return sorted(str(path) for path in tmp_path.rglob('*') if path.is_file())

    before = files()
    with contextlib.redirect_stdout(io.StringIO()):
        assert audit.main(['report', '--project', str(project)], env=env, now=NOW) == 0
        assert audit.main(['due', '--project', str(project)], env=env, now=NOW) == 0
    assert files() == before
    with contextlib.redirect_stdout(io.StringIO()):
        assert audit.main(['mark', '--project', str(project)], env=env, now=NOW) == 0
    assert set(files()) - set(before) == {str(audit.state_path(claude))}


def test_a_read_only_state_folder_says_so(tmp_path):
    claude, project = world(tmp_path)
    (claude / 'sinter').write_text('a file where the folder goes', encoding='utf-8')
    assert audit.mark(project, claude, NOW).startswith('Not recorded')


# --- lookback: skill use counts and repeated requests, over planted transcripts ---


def ts(days_ago, hour=0):
    return (NOW - timedelta(days=days_ago)).replace(hour=hour).isoformat().replace('+00:00', 'Z')


def typed(days_ago, text, hour=0, **extra):
    return {'type': 'user', 'timestamp': ts(days_ago, hour), 'message': {'role': 'user', 'content': text}, **extra}


def skill_call(days_ago, name):
    return {'type': 'assistant', 'timestamp': ts(days_ago), 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': 't1', 'name': 'Skill', 'input': {'skill': name}}]}}


def slash(days_ago, name):
    return typed(days_ago, f'<command-message>{name}</command-message>\n<command-name>/{name}</command-name>')


def install_skill(claude, name):
    (claude / 'skills' / name).mkdir(parents=True)
    (claude / 'skills' / name / 'SKILL.md').write_text('---\nname: x\n---\n', encoding='utf-8')


def by_name(report):
    return {row['name']: row for row in report['skills']}


def day(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime('%Y-%m-%d')


def test_lookback_counts_skill_tool_uses_and_slash_commands(tmp_path):
    claude, _ = world(tmp_path)
    install_skill(claude, 'alpha')
    install_skill(claude, 'beta')
    lines(claude / 'projects' / 'p1' / 's1.jsonl', [skill_call(3, 'alpha'), skill_call(1, 'alpha'), slash(2, 'beta')])
    report = audit.lookback(claude, NOW, 30)
    rows = by_name(report)
    assert (rows['alpha']['uses'], rows['alpha']['last']) == (2, day(1))
    assert (rows['beta']['uses'], rows['beta']['last']) == (1, day(2))
    assert report['unused'] == []


def test_lookback_skips_subagent_transcripts(tmp_path):
    claude, _ = world(tmp_path)
    install_skill(claude, 'alpha')
    lines(claude / 'projects' / 'p1' / 's1' / 'subagents' / 'agent-1.jsonl', [skill_call(1, 'alpha')])
    assert by_name(audit.lookback(claude, NOW, 30))['alpha']['uses'] == 0


def test_lookback_skips_entries_older_than_the_window(tmp_path):
    claude, _ = world(tmp_path)
    install_skill(claude, 'alpha')
    lines(claude / 'projects' / 'p1' / 's1.jsonl', [skill_call(40, 'alpha'), skill_call(5, 'alpha')])
    assert by_name(audit.lookback(claude, NOW, 30))['alpha']['uses'] == 1
    assert by_name(audit.lookback(claude, NOW, 3))['alpha']['uses'] == 0


def test_lookback_lists_an_installed_skill_never_used_as_a_retire_candidate(tmp_path):
    claude, _ = world(tmp_path)
    install_skill(claude, 'alpha')
    install_skill(claude, 'idle')
    lines(claude / 'projects' / 'p1' / 's1.jsonl', [skill_call(1, 'alpha'), skill_call(1, 'built-in')])
    report = audit.lookback(claude, NOW, 30)
    assert report['unused'] == ['idle'] and by_name(report)['idle']['last'] is None
    assert report['not_installed'] == [{'name': 'built-in', 'uses': 1}]
    text = audit.show_lookback(report, 30)
    assert 'SKILLS (30 days)' in text and 'RETIRE CANDIDATES (0 uses in 30 days): idle' in text and 'never' in text


def test_lookback_names_a_plugin_skill_with_its_plugin(tmp_path):
    claude, _ = world(tmp_path)
    install = tmp_path / 'plug' / 'superpowers' / '1.0'
    (install / 'skills' / 'brainstorming').mkdir(parents=True)
    (install / 'skills' / 'brainstorming' / 'SKILL.md').write_text('---\nname: x\n---\n', encoding='utf-8')
    (claude / 'plugins').mkdir()
    (claude / 'plugins' / 'installed_plugins.json').write_text(json.dumps({'version': 2, 'plugins': {
        'superpowers@market': [{'installPath': str(install)}]}}), encoding='utf-8')
    lines(claude / 'projects' / 'p1' / 's1.jsonl', [skill_call(1, 'superpowers:brainstorming')])
    rows = by_name(audit.lookback(claude, NOW, 30))
    assert rows['superpowers:brainstorming']['uses'] == 1
    assert audit.lookback(claude, NOW, 30)['not_installed'] == []


def test_lookback_repeats_need_three_uses_on_two_days(tmp_path):
    claude, _ = world(tmp_path)
    first = [typed(1, 'Run the tests for job 12 please'), typed(1, 'run the  tests for job 7 please', hour=5),
             typed(2, 'Run the tests for job 99 please'),  # 3 on 2 days: candidate
             typed(3, 'tidy the scratch folder now'), typed(3, 'tidy the scratch folder now', hour=2),
             typed(3, 'tidy the scratch folder now', hour=3)]  # 3 on 1 day: no
    second = [typed(1, 'continue'), typed(2, 'continue'), typed(3, 'Continue'), typed(4, 'continue'),
              typed(1, 'carry on'), typed(2, 'carry on'), typed(3, 'carry on')]
    lines(claude / 'projects' / 'secretname' / 's1.jsonl', first)
    lines(claude / 'projects' / 'p2' / 's2.jsonl', second)
    report = audit.lookback(claude, NOW, 30)
    assert len(report['repeats']) == 1
    row = report['repeats'][0]
    assert (row['key'], row['count'], row['days'], row['projects']) == ('run the tests for job #', 3, 2, 1)
    assert row['example'] == 'Run the tests for job 99 please'
    text = audit.show_lookback(report, 30)
    assert 'COUNT | DAYS | PROJECTS | EXAMPLE' in text and 'secretname' not in text


def test_lookback_repeats_ignore_what_the_person_did_not_type(tmp_path):
    claude, _ = world(tmp_path)
    entries = []
    for ago in (1, 2, 3):
        entries.append(typed(ago, 'same meta text every time', isMeta=True))
        entries.append(typed(ago, '<system-reminder>same reminder every time</system-reminder>'))
        entries.append({'type': 'user', 'timestamp': ts(ago), 'message': {'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': 't1', 'content': 'same output every time'}]}})
    lines(claude / 'projects' / 'p1' / 's1.jsonl', entries)
    assert audit.lookback(claude, NOW, 30)['repeats'] == []


def test_lookback_repeats_ignore_plugin_messages_headless_prompts_and_interrupts(tmp_path):
    claude, _ = world(tmp_path)
    entries = []
    for ago in (1, 2, 3):
        entries.append(typed(ago, 'The coordinator plugin sent a message: Heartbeat',
                             promptSource='system', origin={'kind': 'plugin', 'name': 'coordinator'}))
        entries.append(typed(ago, '﻿You are the automated nightly job', promptSource='sdk', entrypoint='sdk-cli'))
        entries.append(typed(ago, '[Request interrupted by user for tool use]'))
    lines(claude / 'projects' / 'p1' / 's1.jsonl', entries)
    assert audit.lookback(claude, NOW, 30)['repeats'] == []


def test_lookback_repeats_strip_a_leading_bom_from_typed_text(tmp_path):
    claude, _ = world(tmp_path)
    lines(claude / 'projects' / 'p1' / 's1.jsonl',
          [typed(1, '﻿check the build log'), typed(2, 'check the build log'), typed(3, 'check the build log')])
    assert [row['key'] for row in audit.lookback(claude, NOW, 30)['repeats']] == ['check the build log']


def test_lookback_repeats_keep_a_prompt_marked_as_typed_by_a_human(tmp_path):
    claude, _ = world(tmp_path)
    lines(claude / 'projects' / 'p1' / 's1.jsonl',
          [typed(ago, 'check the build log', origin={'kind': 'human'}, turnOrigin='human', promptSource='sdk',
                 entrypoint='claude-vscode') for ago in (1, 2)]
          + [{'type': 'user', 'timestamp': ts(3), 'origin': {'kind': 'human'}, 'message': {'role': 'user', 'content': [
              {'type': 'text', 'text': '<ide_opened_file>a.py</ide_opened_file>'},
              {'type': 'text', 'text': 'check the build log'}]}}]
          + [typed(ago, 'message from a peer session', turnOrigin='peer') for ago in (1, 2, 3)])
    assert [row['key'] for row in audit.lookback(claude, NOW, 30)['repeats']] == ['check the build log']


def test_lookback_skips_a_malformed_line(tmp_path):
    claude, _ = world(tmp_path)
    install_skill(claude, 'alpha')
    path = claude / 'projects' / 'p1' / 's1.jsonl'
    good = [json.dumps(skill_call(ago, 'alpha')).encode() for ago in (1, 2)]
    path.parent.mkdir(parents=True)
    path.write_bytes(good[0] + b'\n{"type": "user", broken "Skill"\n\xff\xfe not json "Skill"\n' + good[1] + b'\n')
    assert by_name(audit.lookback(claude, NOW, 30))['alpha']['uses'] == 2


def test_lookback_json_has_the_documented_shape_and_writes_nothing(tmp_path, capsys):
    claude, _ = world(tmp_path)
    install_skill(claude, 'idle')
    lines(claude / 'projects' / 'p1' / 's1.jsonl', [skill_call(1, 'built-in')])
    before = sorted(str(path) for path in tmp_path.rglob('*') if path.is_file())
    assert audit.main(['lookback', '--json'], env={'CLAUDE_CONFIG_DIR': str(claude)}, now=NOW) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {'skills', 'unused', 'not_installed', 'repeats'}
    assert report['skills'] == [{'name': 'idle', 'uses': 0, 'last': None}] and report['unused'] == ['idle']
    assert report['not_installed'] == [{'name': 'built-in', 'uses': 1}] and report['repeats'] == []
    assert sorted(str(path) for path in tmp_path.rglob('*') if path.is_file()) == before


def test_lookback_prints_a_prompt_the_console_encoding_cannot_hold(tmp_path, monkeypatch):
    claude, _ = world(tmp_path)
    text = '﻿check the → arrows in job 1'
    lines(claude / 'projects' / 'p1' / 's1.jsonl', [typed(1, text), typed(2, text), typed(3, text)])
    out = io.TextIOWrapper(io.BytesIO(), encoding='cp1252')
    monkeypatch.setattr(sys, 'stdout', out)
    assert audit.main(['lookback'], env={'CLAUDE_CONFIG_DIR': str(claude)}, now=NOW) == 0
    out.flush()
    assert b'check the' in out.buffer.getvalue()


def test_a_schtasks_exe_in_the_starting_folder_never_runs_in_place_of_the_real_one(tmp_path):
    """Windows runs an exe of that name from the starting folder first unless the guard variable is set (j83 F8)."""
    import os
    import shutil
    import subprocess
    import pytest
    if sys.platform != 'win32':
        pytest.skip('Windows lookup')
    shutil.copy(Path(os.environ['SystemRoot']) / 'System32' / 'whoami.exe', tmp_path / 'schtasks.exe')
    env = {key: value for key, value in os.environ.items() if key.lower() != 'nodefaultcurrentdirectoryinexepath'}
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import audit; "
            "print(len(audit._run(['schtasks', '/query', '/fo', 'csv', '/nh'])))")
    done = subprocess.run([sys.executable, '-c', code, str(Path(audit.__file__).parent)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() not in ('', '0'), done.stdout + done.stderr
