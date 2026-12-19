"""`beside` targets (run beside the suite, never in full.covers) and the `{knowledge}` placeholder (j550 C4 key gate)."""
import copy
import os
import re

import pytest

import testing
import testing_argv

T0 = '2026-10-01T12:00:00Z'
RAN = ("import os, sys\n"
       "with open(os.environ['RAN_LOG'], 'a', encoding='utf-8') as ran:\n"
       "    ran.write({name!r} + '\\n')\n")


def line_of(word: str, name: str, out: str) -> str | None:
    found = re.search(rf'^{word}\s+{re.escape(name)}(\s.*)?$', out, re.M)
    return found.group(0) if found else None


@pytest.fixture
def gate(repo, simple_map, tmp_path, monkeypatch):
    """Targets a, b and the beside target `rules` (.claude/rules/**); full command ci/full.py covers 'all'."""
    monkeypatch.setenv('RAN_LOG', str(tmp_path / 'ran.txt'))
    monkeypatch.setenv('SINTER_TESTS_NOW', T0)
    data = simple_map()
    for target in data['targets']:
        target['command'] = ['{python}', f'{target["name"]}/t.py']
    data['targets'].append({'name': 'rules', 'beside': True, 'paths': ['.claude/rules/**'],
                            'command': ['{python}', 'rules/t.py']})
    data['full'] = {'command': ['{python}', 'ci/full.py'], 'covers': 'all', 'budget_minutes': 5}
    data['full_on'] = ['ci/**']
    repo.write_map(data)
    for name, path in (('a', 'a/t.py'), ('b', 'b/t.py'), ('rules', 'rules/t.py'), ('full', 'ci/full.py')):
        repo.write(path, RAN.format(name=name))
    repo.write('a/x.py')
    repo.write('.claude/rules/r.md', 'rule\n')
    repo.commit()
    return repo, data


def ran(tmp_path) -> list[str]:
    log = tmp_path / 'ran.txt'
    return log.read_text(encoding='utf-8').split() if log.exists() else []


def test_covers_all_leaves_out_a_beside_target_and_the_full_tier_runs_it(gate, tmp_path):
    repo, _ = gate
    config = testing.load_config(repo.path)
    assert config.full.covers == ('a', 'b') and config.beside == ('rules',)
    result = repo.cli('run', '--full')
    assert result.code == 0, result.out + result.err
    assert sorted(ran(tmp_path)) == ['full', 'rules'], result.out
    assert line_of('PASS', 'rules', result.out), result.out


def test_a_covers_list_naming_a_beside_target_is_a_map_error(gate):
    repo, data = gate
    listed = copy.deepcopy(data)
    listed['full']['covers'] = ['a', 'rules']
    repo.write_map(listed)
    with pytest.raises(testing.ConfigError, match='beside target.*rules'):
        testing.load_config(repo.path)


def test_with_no_full_command_the_full_tier_runs_the_beside_target_as_any_target(gate, tmp_path):
    repo, data = gate
    data['full'] = {'budget_minutes': 5}
    repo.write_map(data)
    repo.commit()
    config = testing.load_config(repo.path)
    assert config.full.command is None and config.beside == ('rules',)
    result = repo.cli('run', '--full')
    assert result.code == 0, result.out + result.err
    assert sorted(ran(tmp_path)) == ['a', 'b', 'rules'], result.out
    assert line_of('PASS', 'rules', result.out), result.out


def test_a_rule_file_change_selects_the_beside_target_on_a_targeted_run(gate, tmp_path):
    repo, _ = gate
    repo.write('.claude/rules/r.md', 'rule changed\n')
    result = repo.cli('run', '--since', 'HEAD')
    assert result.code == 0, result.out + result.err
    assert ran(tmp_path) == ['rules'], result.out
    assert line_of('PASS', 'rules', result.out), result.out


def _skills(tmp_path, testing_dir: str, knowledge: str | None):
    skill_dir = tmp_path / 'skills' / testing_dir
    skill_dir.mkdir(parents=True)
    if knowledge is not None:
        script = tmp_path / 'skills' / knowledge
        script.parent.mkdir(parents=True)
        script.write_text('', encoding='utf-8')
    return skill_dir


@pytest.mark.parametrize('testing_dir, knowledge', [('testing', 'knowledge/knowledge.py'),  # installed
                                                    ('testing/skill', 'knowledge/skill/knowledge.py')])  # repo
def test_knowledge_placeholder_finds_knowledge_beside_the_testing_skill(tmp_path, monkeypatch, testing_dir, knowledge):
    monkeypatch.setattr(testing_argv, 'SKILL_DIR', _skills(tmp_path, testing_dir, knowledge))
    resolved = testing_argv.resolve_argv(['{python}', '{knowledge}', 'budget'], os.environ, None)
    assert resolved is not None
    assert resolved[0][1:] == [str(tmp_path / 'skills' / knowledge), 'budget']


def test_knowledge_placeholder_without_knowledge_cannot_run(gate, tmp_path, monkeypatch):
    repo, data = gate
    monkeypatch.setattr(testing_argv, 'SKILL_DIR', _skills(tmp_path, 'testing', None))
    data['targets'][-1]['command'] = ['{python}', '{knowledge}', 'budget']
    repo.write_map(data)
    repo.commit()
    repo.write('.claude/rules/r.md', 'rule changed\n')
    result = repo.cli('run', '--since', 'HEAD')
    assert result.code == 3, result.out + result.err
    assert line_of('CANNOT RUN', 'rules', result.out), result.out
    assert testing_argv.KNOWLEDGE_MISSING in result.out
    assert line_of('PASS', 'rules', result.out) is None
