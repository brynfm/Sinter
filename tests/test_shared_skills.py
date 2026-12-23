"""The shared skill record (j614 spec D10): ~/.agents/sinter/installed.json lists the tools using ~/.agents/skills;
a Codex install adds codex, its uninstall drops it and removes only the folders no other tool lists; the last tool out
removes the record. Frontmatter read line by line; descriptions within Codex's skill list budget.

Confined: every home root under tmp_path, CODEX_HOME and CLAUDE_CONFIG_DIR unset. Never the real ~/.codex, ~/.agents
or ~/.claude."""
import json

import pytest

from sinterlib import antigravity, codex, config, shared_skills
from sinterlib import plan as planning
from test_codex_install import INTERPRETER, NOW, ROOT_VARIABLES, codex_world, context, install, live, plant

PI_SKILL = b'---\nname: pi-notes\ndescription: Notes only Pi uses\n---\n\n# pi-notes\n'


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(codex, 'interpreter_present', lambda path: True)  # INTERPRETER is a stand-in path
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])


def applied(world, *more):
    code, out = install(world, '--apply', *more)
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    return out


def uninstall(world, *more):
    return world.run('uninstall', '--harness', 'codex', *more, now=NOW)


def listed(world, skills: list) -> None:
    path = world.sinter.parent / 'codex.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(json.dumps({**data, 'skills': skills}), encoding='utf-8')


def add_pi(world, names: list) -> None:
    """A second tool written into the shared record by hand: its own folder, plus `names` it shares."""
    plant(world, '.agents/skills/pi-notes/SKILL.md', PI_SKILL)
    shared = shared_skills.load(world.home)
    shared.tools['pi'] = [*names, 'pi-notes']
    shared.files['.agents/skills/pi-notes/SKILL.md'] = planning.sha(PI_SKILL)
    shared_skills.save(world.home, shared)


def matches_live(world, files: dict) -> bool:
    return all(live(world, item_id).is_file() and planning.sha(live(world, item_id).read_bytes()) == sha
               for item_id, sha in files.items())


def test_load_save_round_trip_keeps_tools(tmp_path):
    record = shared_skills.SharedRecord({'codex': ['knowledge', 'sinter-check', 'sinter-roles'], 'pi': ['knowledge']},
                                        {'.agents/skills/knowledge/SKILL.md': 'a' * 64})
    shared_skills.save(tmp_path, record)
    loaded = shared_skills.load(tmp_path)
    assert loaded.tools == record.tools and loaded.files == record.files
    shared_skills.save(tmp_path, loaded)
    assert shared_skills.load(tmp_path).tools == record.tools


@pytest.mark.parametrize('data', ({'schema': 1, 'files': {}}, {'schema': 1, 'tools': {'pi': 'knowledge'}, 'files': {}},
                                  {'schema': 2, 'tools': {}, 'files': {}}, 'not json',
                                  {'schema': 1, 'tools': {'..': ['knowledge']}, 'files': {}},
                                  {'schema': 1, 'tools': {}, 'files': {'.agents/skills/knowledge/../../x': 'a' * 64}}))
def test_damaged_record_refuses_install_and_uninstall(tmp_path, data):
    world = codex_world(tmp_path)
    applied(world)
    path = shared_skills.record_path(world.home)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding='utf-8')
    for run in (lambda: install(world, '--apply'), lambda: uninstall(world, '--apply')):
        code, out = run()
        assert code == 1 and path.as_posix() in out, out
    assert live(world, '.agents/skills/knowledge/SKILL.md').is_file()  # nothing removed on a guess


def test_second_tool_keeps_its_folders(tmp_path):
    world = codex_world(tmp_path)
    applied(world)
    add_pi(world, ['knowledge'])
    knowledge = {item_id: sha for item_id, sha in shared_skills.load(world.home).files.items()
                 if item_id.startswith('.agents/skills/knowledge/')}
    applied(world)  # reinstall
    shared = shared_skills.load(world.home)
    assert shared.tools == {'codex': ['knowledge', 'sinter-check', 'sinter-roles'], 'pi': ['knowledge', 'pi-notes']}
    listed(world, [])  # Codex drops knowledge: pi still lists it, so it stays
    applied(world)
    shared = shared_skills.load(world.home)
    assert shared.tools == {'codex': ['sinter-check', 'sinter-roles'], 'pi': ['knowledge', 'pi-notes']}
    assert matches_live(world, knowledge) and set(knowledge) <= set(shared.files)
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    shared = shared_skills.load(world.home)
    assert shared.tools == {'pi': ['knowledge', 'pi-notes']}
    assert matches_live(world, shared.files) and set(knowledge) <= set(shared.files)
    assert live(world, '.agents/skills/pi-notes/SKILL.md').read_bytes() == PI_SKILL
    assert not live(world, '.agents/skills/sinter-roles').exists() and not live(world, '.codex/sinter').exists()


def test_drop_after_stopped_reinstall_keeps_other_tools_copy(tmp_path, monkeypatch):
    """Review T1-1: a stopped apply's ids under a folder another tool lists are never judged, so never removed."""
    from test_codex_install_stop import AT_SHARED_RECORD, stop_at
    world = codex_world(tmp_path)
    applied(world)
    add_pi(world, ['knowledge'])
    skill = world.sinter / 'skills' / 'knowledge' / 'skill' / 'SKILL.md'
    skill.write_bytes(skill.read_bytes() + b'\nA line a later Sinter adds.\n')
    with monkeypatch.context() as patch:
        stop_at(patch, AT_SHARED_RECORD)
        code, out = install(world, '--apply')
    assert code == 1 and 'Check: FAIL: stopped at' in out, out
    folder = live(world, '.agents/skills/knowledge')
    knowledge = {path: path.read_bytes() for path in folder.rglob('*') if path.is_file()}
    listed(world, [])
    applied(world)
    assert {path: path.read_bytes() for path in folder.rglob('*') if path.is_file()} == knowledge
    assert shared_skills.load(world.home).tools == {'codex': ['sinter-check', 'sinter-roles'],
                                                    'pi': ['knowledge', 'pi-notes']}


def test_dropped_skill_removed_when_no_tool_lists_it(tmp_path):
    world = codex_world(tmp_path)
    applied(world)
    listed(world, [])
    applied(world)
    assert not live(world, '.agents/skills/knowledge').exists()
    shared = shared_skills.load(world.home)
    assert shared.tools == {'codex': ['sinter-check', 'sinter-roles']}
    assert not any(item_id.startswith('.agents/skills/knowledge/') for item_id in shared.files)


def test_last_tool_out_removes_folders_and_record(tmp_path):
    from sinterlib import codex_uninstall
    world = codex_world(tmp_path)
    applied(world)
    record = config.posix(shared_skills.record_path(world.home))
    last = codex_uninstall.LAST_TOOL.format(record=record)
    code, out = uninstall(world)
    assert code == 0 and last in out, out
    code, out = uninstall(world, '--apply')
    assert code == 0 and last in out.splitlines()[-1], out
    assert not live(world, '.agents/sinter').exists()
    assert live(world, '.agents/skills').is_dir() and not any(live(world, '.agents/skills').iterdir())


def test_folder_another_tool_lists_is_not_foreign(tmp_path):
    world = codex_world(tmp_path)
    knowledge = {item_id: want.data for item_id, want in config.desired(context(world)).items()
                 if item_id.startswith('.agents/skills/knowledge/')}
    for item_id, data in knowledge.items():
        plant(world, item_id, data)
    shared_skills.save(world.home, shared_skills.SharedRecord(
        {'pi': ['knowledge']}, {item_id: planning.sha(data) for item_id, data in knowledge.items()}))
    applied(world)
    assert shared_skills.load(world.home).tools == {'pi': ['knowledge'],
                                                    'codex': ['knowledge', 'sinter-check', 'sinter-roles']}


@pytest.mark.parametrize('line, ok', [('description: Use when: you research', False),
                                      ('description: "Use when: you research"', True),
                                      ('description: Use it # not a comment', False),
                                      ('description: [a, b]', False),
                                      ("description: 'it's'", False),
                                      ("description: 'Use it''s way'", True),
                                      ('description: "Use \\d"', False),
                                      ('description: "Use "x" here"', False),
                                      ('description: - Use', False),
                                      ('description: ? Use', False),
                                      ('description: Use when researching, recording', True),
                                      ('  continued: line', False)])
def test_frontmatter_reader(line, ok):
    data = f'---\nname: knowledge\n{line}\n---\n\n# x\n'.encode('utf-8')
    if ok:
        assert shared_skills.frontmatter(data, 'x', 'codex')['description'].startswith('Use')
    else:
        with pytest.raises(config.Refusal):
            shared_skills.frontmatter(data, 'x', 'codex')


def test_shipped_skills_parse_within_budget(tmp_path):
    wants = config.desired(context(codex_world(tmp_path)))
    skills = [item_id for item_id in wants if item_id.endswith('/SKILL.md') and item_id.startswith('.agents/skills/')]
    assert {item_id.split('/')[2] for item_id in skills} == {'knowledge', *codex.HARNESS_SKILLS}
    assert 0 < shared_skills.description_bytes(wants) <= codex.CODEX_SKILL_LIST_BYTES


def test_over_budget_refused(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    monkeypatch.setattr(codex, 'CODEX_SKILL_LIST_BYTES', 10)
    code, out = install(world, '--apply')
    assert code == 1 and 'CODEX_SKILL_LIST_BYTES' in out, out
    assert not live(world, '.agents').exists()
