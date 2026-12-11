"""testing.py models: per subagent of a session, the model asked for (its meta file, else the parent's Agent call)
beside the model its transcript says ran; a mismatch exits 1. Fixtures live in the test's own config folder."""
import json
import os
from pathlib import Path

import pytest

import testing_models

SESSION = '11111111-aaaa-4bbb-8ccc-000000000001'


@pytest.mark.parametrize('requested, ran, same', [
    ('opus', 'claude-opus-5-5', True),
    ('opus[1m]', 'claude-opus-5-5', True),
    ('sonnet', 'claude-sonnet-4-5-20250929', True),
    ('claude-haiku-5-5', 'claude-haiku-5-5', True),
    ('fable', 'claude-opus-5-5', False),
    ('opus', 'claude-opusplan-1', False),
    (None, 'claude-opus-5-5', None),
    ('inherit', 'claude-opus-5-5', None),
])
def test_an_alias_matches_the_ids_of_its_family(requested, ran, same):
    assert testing_models.same(requested, ran) is same


def assistant(model: str, agent: str) -> dict:
    return {'parentUuid': None, 'isSidechain': True, 'agentId': agent,
            'message': {'model': model, 'role': 'assistant', 'content': []}, 'type': 'assistant'}


def write_lines(path: Path, lines) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(line) + '\n' for line in lines), encoding='utf-8')


def write_agent(project: Path, agent: str, ran, meta: dict | None, session: str = SESSION) -> Path:
    folder = project / session / 'subagents'
    write_lines(folder / f'agent-{agent}.jsonl', [{'type': 'user', 'agentId': agent, 'message': {'role': 'user'}},
                                                  *(assistant(model, agent) for model in ran)])
    if meta is not None:
        (folder / f'agent-{agent}.meta.json').write_text(json.dumps(meta), encoding='utf-8')
    return folder


@pytest.fixture
def project(repo) -> Path:
    """This repo's project folder in the test's config folder (conftest points CLAUDE_CONFIG_DIR at tmp_path)."""
    folder = Path(os.environ['CLAUDE_CONFIG_DIR']) / 'projects' / testing_models.project_key(repo.path)
    write_lines(folder / f'{SESSION}.jsonl', [{'type': 'user'}])
    return folder


def test_an_agent_that_ran_its_alias_is_ok(repo, project):
    write_agent(project, 'a1', ['claude-opus-5-5'], {'model': 'opus', 'description': 'Build x'})
    result = repo.cli('models')
    assert result.code == 0 and 'a1  opus  claude-opus-5-5  ok' in result.out, result.out + result.err


def test_a_fallback_to_another_model_is_flagged(repo, project):
    write_agent(project, 'a1', ['claude-opus-5-5'], {'model': 'fable'})
    result = repo.cli('models')
    assert result.code == 1 and 'a1  fable  claude-opus-5-5  DIFFERS' in result.out, result.out


def test_the_request_comes_from_the_parent_call_when_no_meta_names_it(repo, project):
    write_agent(project, 'a1', ['claude-sonnet-5-5'], None)
    call = {'type': 'assistant', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': 'toolu_1', 'name': 'Agent', 'input': {'model': 'sonnet', 'prompt': 'x'}}]}}
    launched = {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'toolu_1'}]},
                'toolUseResult': {'agentId': 'a1', 'status': 'async_launched'}}
    write_lines(project / f'{SESSION}.jsonl', [call, launched])
    result = repo.cli('models')
    assert result.code == 0 and 'a1  sonnet  claude-sonnet-5-5  ok' in result.out, result.out


def test_an_unknown_request_reports_what_ran_only(repo, project):
    write_agent(project, 'a1', ['claude-opus-5-5'], None)
    result = repo.cli('models')
    assert result.code == 0 and 'a1  ?  claude-opus-5-5' in result.out, result.out


def test_a_model_the_call_did_not_name_is_marked_default(repo, project):
    write_agent(project, 'a1', ['claude-haiku-5-5'], {'model': 'claude-haiku-5-5', 'modelNotNamed': True})
    assert 'a1  claude-haiku-5-5 (default)  claude-haiku-5-5  ok' in repo.cli('models').out


def test_synthetic_entries_are_not_a_model(repo, project):
    write_agent(project, 'a1', ['claude-opus-5-5', '<synthetic>'], {'model': 'opus'})
    result = repo.cli('models')
    assert result.code == 0 and '<synthetic>' not in result.out, result.out


def test_the_model_key_need_not_come_first(repo, project):
    folder = write_agent(project, 'a1', [], {'model': 'opus'})
    line = {'type': 'assistant', 'message': {'role': 'assistant', 'content': [], 'model': 'claude-opus-5-5'}}
    write_lines(folder / 'agent-a1.jsonl', [line])
    assert 'a1  opus  claude-opus-5-5  ok' in repo.cli('models').out


def test_the_newest_session_is_the_default(repo, project):
    write_agent(project, 'old', ['claude-opus-5-5'], {'model': 'opus'})
    newer = '22222222-aaaa-4bbb-8ccc-000000000002'
    write_lines(project / f'{newer}.jsonl', [{'type': 'user'}])
    write_agent(project, 'new', ['claude-opus-5-5'], {'model': 'opus'}, session=newer)
    os.utime(project / f'{SESSION}.jsonl', (1_000_000, 1_000_000))
    result = repo.cli('models')
    assert newer in result.out and 'new  opus' in result.out and 'old  opus' not in result.out, result.out


def test_a_named_session_is_read(repo, project):
    write_agent(project, 'old', ['claude-opus-5-5'], {'model': 'opus'})
    write_lines(project / '22222222-aaaa-4bbb-8ccc-000000000002.jsonl', [{'type': 'user'}])
    os.utime(project / f'{SESSION}.jsonl', (1_000_000, 1_000_000))
    assert 'old  opus' in repo.cli('models', SESSION).out


def test_last_keeps_the_newest_agents(repo, project):
    first = write_agent(project, 'first', ['claude-opus-5-5'], {'model': 'opus'})
    write_agent(project, 'second', ['claude-opus-5-5'], {'model': 'opus'})
    os.utime(first / 'agent-first.jsonl', (1_000_000, 1_000_000))
    result = repo.cli('models', '--last', '1')
    assert 'second  opus' in result.out and 'first  opus' not in result.out, result.out


def test_no_project_folder_exits_2(repo):
    result = repo.cli('models')
    assert result.code == 2 and 'no project folder' in result.err, result.out + result.err
