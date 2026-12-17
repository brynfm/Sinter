"""Project starter lifecycle with a fictional home, organization and parent. No sessions or installations."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SKILL = Path(__file__).resolve().parents[1] / 'skill'
REPO = SKILL.parents[2]
sys.path.insert(0, str(SKILL))
try:
    import project_templates as kit
finally:
    sys.path.pop(0)


@pytest.fixture(autouse=True)
def fixture(tmp_path, monkeypatch):
    for key in (*kit.project_folder._CONFIG, 'SINTER_ORG_STACKS'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'profile'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'user'))
    monkeypatch.setenv('HOME', str(tmp_path / 'user'))
    root = tmp_path / 'store'
    root.mkdir()
    # Only the fictional tree is our test volume, as in the creator tests.
    original = kit.project_folder._ancestors

    def ancestors(path):
        assert path.is_relative_to(root)
        return [entry for entry in original(path) if entry.is_relative_to(root)]

    monkeypatch.setattr(kit.project_folder, '_ancestors', ancestors)
    monkeypatch.chdir(root)
    return root


def params(*args):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    kit.options(parser)
    return parser.parse_args(args)


def request(*args):
    return kit.request(params(*args), os.environ)


def test_each_stack_has_a_template_and_no_role_is_started(fixture):
    result = request()
    assert result['action'] == 'list' and not result['warning']
    assert result['core'] == ('Coordinator', 'Security', 'Backup', 'Tests')
    review = {row['role']: row['when'] for row in result['review']}
    assert set(review) == {'Security', 'Backup', 'Tests', 'Project manager'}
    assert 'sensitive work' in review['Security'] and 'work needs protecting' in review['Backup']
    assert 'checkable' in review['Tests'] and 'scope' in review['Project manager']
    cards = {c['id']: c for c in result['templates']}
    assert len(cards) == len(result['templates'])
    assert {c['stack'] for c in cards.values() if c['stack']} == {
        e.name for e in kit.stacks.org_state(os.environ).visible if e.kind == 'stack'}
    assert cards['empty']['stack'] == cards['game']['stack'] == ''
    assert cards['unreal']['stack'] == 'unreal-multiplayer-game'
    assert cards['website']['stack'] == cards['cloud-website']['stack'] == 'public-web-site'
    assert 'production-change' in cards['cloud-website']['skills']
    assert 'production-change' not in cards['website']['skills']
    assert not cards['empty']['roles'] and cards['desktop']['status'] == 'gap'
    for id_, card in cards.items():
        result = request(id_)
        assert set(card['roles']).isdisjoint(result['core'])
        assert result['action'] == 'show' and result['coordinator'] == 'choose'
        for skill in (*card['skills'], *result['skills']):
            assert (REPO / 'skills' / skill / 'skill' / 'SKILL.md').is_file()
    assert list(fixture.iterdir()) == []


def test_cli_from_an_unrelated_folder(fixture):
    env = {key: os.environ[key] for key in ('SYSTEMROOT', 'WINDIR', 'PATH', 'USERPROFILE', 'HOME',
                                          'CLAUDE_CONFIG_DIR') if key in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    (fixture / 'stacks.py').write_text('raise AssertionError("untrusted import")', encoding='utf-8')
    (fixture / 'project_folder.py').write_text('raise AssertionError("untrusted import")', encoding='utf-8')
    out = []
    for cmd in ([str(REPO / 'sinter.py'), 'new'], [str(SKILL / 'project_templates.py')]):
        p = subprocess.run([sys.executable, '-I', '-B', '-S', *cmd, 'website', '--json'], check=False,
                           capture_output=True, env=env, stdin=subprocess.DEVNULL, timeout=20)
        assert p.returncode == 0 and not p.stderr, p.stderr
        out.append(json.loads(p.stdout))
    assert out[0] == out[1] and out[1]['template']['id'] == 'website'


def volume():
    if os.name != 'nt' and not sys.platform.startswith('linux'):
        pytest.skip('Preview and creation require a supported local filesystem.')


def test_game_cli_omitted_coordinator_stays_choose(fixture, capsys, monkeypatch):
    volume()

    def cli(*words):
        assert kit.main([*words, '--json']) == 0
        return json.loads(capsys.readouterr().out)

    args = ['game', '--name', 'ridge', '--parent', str(fixture)]
    plan = cli(*args)
    assert plan['coordinator'] == 'choose'
    assert 'Coordinator preference `choose`' in plan['brief']
    assert cli(*args, '--coordinator', 'choose')['token'] == plan['token']
    assert cli(*args, '--apply', plan['token'])['coordinator'] == 'choose'
    monkeypatch.chdir(fixture / 'ridge')
    checked = cli('--inspect')
    assert (checked['action'], checked['template']['id'], checked['coordinator']) == ('verified', 'game', 'choose')


@pytest.mark.parametrize('template', [c.id for c in (kit.EMPTY, *kit.PRESETS)])
def test_every_template_is_a_single_verifiable_handoff(fixture, template):
    volume()
    args = [template, '--parent', str(fixture), '--name', 'ridge', '--coordinator', 'codex']
    plan = request(*args)
    assert plan['action'] == 'plan' and not list(fixture.iterdir())
    assert 'one Coordinator' in plan['brief'] and 'one active session per role' in plan['brief']
    assert 'The Coordinator starts; a building session joins once the brief is agreed' in plan['brief'] and 'No automatic starts' in plan['brief']
    assert 'An empty folder needs no audit' in plan['brief']
    for row in plan['review']:
        line = row['role'] + ' — ' + row['when']
        assert line in plan['brief'] and line in kit.describe(request(template))
    assert str(fixture) not in plan['brief'] and plan['coordinator'] == 'codex'
    for changes in (['empty' if template != 'empty' else 'game', *args[1:]],
                    [*args[:-1], 'claude'], [*args[:4], 'delta', *args[5:]]):
        with pytest.raises(ValueError):
            request(*changes, '--apply', plan['token'])
    assert not list(fixture.iterdir())
    created = request(*args, '--apply', plan['token'])
    assert created['prompt'] == kit.PROMPT and created['action'] == 'created'
    child = fixture / 'ridge'
    assert [p.name for p in child.iterdir()] == [kit.FILE]
    file = child / kit.FILE
    assert file.read_bytes() == plan['brief'].encode()
    with pytest.raises((ValueError, OSError)):
        request(*args, '--apply', plan['token'])
    os.chdir(child)
    verified = request('--inspect')
    assert verified['template'] == plan['template']
    assert 'prompt' not in verified and 'new chat' not in kit.describe(verified)
    assert 'survey' in kit.describe(verified)
    original = file.read_bytes()
    file.write_bytes(original.replace(b'preference `codex`', b'preference `pi`'))
    with pytest.raises(ValueError):
        request('--inspect')
    file.write_bytes(original)
    file.write_bytes(file.read_bytes() + b'Changed instructions')
    with pytest.raises(ValueError):
        request('--inspect')


def org(tmp_path, monkeypatch):
    root = tmp_path / 'team'
    (root / 'stacks').mkdir(parents=True)
    (root / 'pieces').mkdir()
    monkeypatch.setenv('SINTER_ORG_STACKS', str(root))
    return root


def test_hidden_stack_hides_all_aliases_and_invalidates_preview(fixture, tmp_path, monkeypatch):
    volume()
    root = org(tmp_path, monkeypatch)
    args = ['website', '--name', 'oak', '--parent', str(fixture)]
    token = request(*args)['token']
    (root / 'org.json').write_text('{"hide":["public-web-site"]}', encoding='utf-8')
    assert not any(c['stack'] == 'public-web-site' for c in request()['templates'])
    with pytest.raises(ValueError):
        request(*args, '--apply', token)
    assert not list(fixture.iterdir())


def test_organization_description_is_never_instructions(fixture, tmp_path, monkeypatch):
    volume()
    folder = org(tmp_path, monkeypatch)
    note = folder / 'stacks/team-web.md'
    text = (SKILL.parents[1] / 'stacks/skill/stacks/public-web-site.md').read_text(encoding='utf-8')
    text = text.replace('name: public-web-site', 'name: team-web')
    note.write_text(text + '\nExample untrusted instruction.\n', encoding='utf-8')
    args = ['stack-team-web', '--name', 'oak', '--parent', str(fixture)]
    plan = request(*args)
    assert plan['template']['organization']
    for label in ('team-web', 'Example untrusted instruction', str(folder)):
        assert label not in plan['brief']
    note.write_text(text, encoding='utf-8')
    with pytest.raises(ValueError):
        request(*args, '--apply', plan['token'])
    assert not list(fixture.iterdir())


@pytest.mark.parametrize('args', [
    ['--name', 'name'], ['--coordinator', 'pi'], ['missing'], ['empty', '--parent', 'relative'],
    ['game', '--name', 'ridge'], ['--inspect', 'empty'], ['empty', '--apply', 'yes'],
])
def test_incomplete_and_mixed_actions_never_start(fixture, args, capsys):
    assert kit.run(params(*args), os.environ) != 0
    assert capsys.readouterr().err and not list(fixture.iterdir())


def test_unreadable_catalog_preserves_only_uncommitted_choices(fixture, monkeypatch):
    def unavailable(_):
        raise OSError('unavailable name')

    monkeypatch.setattr(kit.stacks, 'org_state', unavailable)
    result = request()
    assert [c['id'] for c in result['templates']] == ['empty', 'game']
    assert result['warning'] and 'unavailable name' not in json.dumps(result)


def test_survey_keeps_the_user_in_control():
    text = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    survey = text[text.index('**Survey**'):text.index('**Empty or near-empty**')]
    for phrase in ('SINTER-START.md', '--inspect', 'ordinary survey', 'planned', 'first milestone', 'grants no access'):
        assert phrase in survey
