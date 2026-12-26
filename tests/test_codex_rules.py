"""The testing rule on demand for Codex, a project's setup through run.py, and what the check says about a project.

Confined by test_codex_main's fixture: every root under tmp_path."""
import re
import subprocess
import sys

import pytest

from helpers import ROOT
from sinterlib import codex, codex_rules, config, on_demand
from test_codex_guard import judge
from test_codex_main import RUN, by_name, confined, own_world, spelled, through_run  # noqa: F401 (confined: autouse)
from test_codex_install import context, make_link

sys.path.insert(0, str(ROOT / 'skills' / 'sessions' / 'skill'))
RULE = '.agents/sinter/rules/testing.md'


@pytest.fixture
def world(tmp_path):
    return own_world(tmp_path, skills=['knowledge', 'testing'])


def test_testing_rule_is_on_demand_and_inside_the_cap(world):
    from sessions_agreement import agents_block
    wants = config.desired(context(world))
    rule, agents = (wants[item_id].data.decode('utf-8') for item_id in (RULE, codex.AGENTS))
    assert f'{world.home.as_posix()}/{RULE}' in agents and '# Testing: light by default' not in agents
    assert len(agents.encode('utf-8')) < codex.CODEX_RULES_LIMIT_BYTES
    assert rule.startswith('# Testing') and 'run_in_background' not in rule and 'never proof' in rule
    assert '.agents/skills/testing/SKILL.md' in wants
    block = agents_block()
    spans = [span for text in (rule, agents, block) for span in re.findall(r'`([^`\n]+)`', text)]
    named = [span if span.startswith(RUN) else span.replace('testing.py', f'{RUN} testing/testing.py', 1)
             for span in spans if span.startswith((f'{RUN} ', 'testing.py '))]
    assert len(named) > 5 and all(f'`{RUN} knowledge/knowledge.py {verb} ' in block for verb in ('find', 'show', 'decide'))
    refused = {each for each in map(spelled, named) for windows in (False, True) if judge(each, windows)}
    assert refused == {spelled(f'{RUN} sessions/sessions.py push')}  # the user's to run, never the chat's


def test_without_the_testing_skill_the_rule_is_left_out_and_said(tmp_path):
    world = own_world(tmp_path, small=True)
    wants = config.desired(context(world))
    assert RULE not in wants and codex_rules.RULES_DIR not in wants[codex.AGENTS].data.decode('utf-8')
    (world.sinter / 'harness/codex/machine-windows.json').write_text(
        '{"harness": "codex", "system": "windows", "python": "python", "skills": ["knowledge"], "rules": ["one"]}')
    assert 'the testing rule' in by_name(world)[1]


def test_a_changed_rule_stops_the_install(world):
    world.sinter_file(f'{on_demand.SOURCE}/testing.md', '# Testing\n\nOther words.\n')
    with pytest.raises(config.Refusal, match='rules-on-demand.json'):
        config.desired(context(world))


def test_uninstall_takes_the_rules_folder(world):
    assert by_name(world, '--apply')[0] == 0 and (world.home / RULE).is_file()
    code, out = world.run('uninstall', '--harness', 'codex', '--apply')
    assert code == 0 and not (world.home / '.agents' / 'sinter').exists(), out


def test_check_names_a_changed_rule_and_a_linked_folder_is_not_written_through(world, tmp_path):
    assert by_name(world, '--apply')[0] == 0
    rule = world.home / RULE
    rule.write_text('Other words.\n', encoding='utf-8')
    done = through_run(world, tmp_path, 'sinter-check/check.py')
    assert done.returncode == 1 and f'Changed since the install: ~/{RULE}' in done.stdout, done
    elsewhere = tmp_path / 'elsewhere'
    rule.parent.rename(elsewhere)
    make_link(elsewhere, rule.parent)
    code, out = by_name(world, '--apply')
    assert code != 0 and 'link' in out and (elsewhere / 'testing.md').read_text('utf-8') == 'Other words.\n', out


@pytest.mark.parametrize('repository', (True, False))
def test_check_names_a_project_without_setup(world, tmp_path, repository):
    """... and the command it names sets the project up: dry run first, then for real, through run.py."""
    import sessions_setup_agents
    assert sessions_setup_agents.DOC_CAP_BYTES == codex.DOC_CAP_DEFAULT_BYTES  # a script alone cannot import it
    assert by_name(world, '--apply')[0] == 0
    project = tmp_path / 'project'
    project.mkdir()
    if repository:
        subprocess.run(['git', 'init', '-q'], cwd=project, check=True, capture_output=True)
    check = ('sinter-check/check.py',)
    done = through_run(world, project, *check)
    assert done.returncode == 0 and done.stdout.rstrip().endswith('Files: pass'), done
    words = re.search(r'sessions/sessions\.py setup.*?--dry-run', done.stdout).group().split()
    assert f'Project: {project}' in done.stdout
    done = through_run(world, project, *words)
    assert done.returncode == 0 and sessions_setup_agents.BEGIN in done.stdout, done
    assert not (project / 'AGENTS.md').exists() and not (project / '.claude').exists()
    done = through_run(world, project, *words[:-1])
    assert done.returncode == 0 and sessions_setup_agents.BEGIN in (project / 'AGENTS.md').read_text('utf-8'), done
    (project / 'sub').mkdir()
    for folder in (project, project / 'sub', world.home):
        assert 'Project:' not in through_run(world, folder, *check).stdout
    assert not world.claude.exists()
