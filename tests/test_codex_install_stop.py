"""install/uninstall --harness codex after a stop (final review F-1, F-12, T7-1, T7-2) and the Codex-only lines (F-8,
F-10, F-11).

Confined: every home root under tmp_path, CODEX_HOME and CLAUDE_CONFIG_DIR unset; writes fail by a patched writer, never
by touching real folders. Never the real ~/.codex, ~/.agents or ~/.claude."""
import json
import re

import pytest

from sinterlib import antigravity, codex, shared_skills
from sinterlib import plan as planning
from sinterlib import apply as applying
from test_codex_install import HEAD, INTERPRETER, MINE, NOW, ROOT_VARIABLES, agents_md, codex_world, install, live, \
    plant, snapshot


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(codex, 'interpreter_present', lambda path: True)  # INTERPRETER is a stand-in path
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])


def uninstall_module():
    from sinterlib import codex_uninstall  # here: run time, as test_codex_uninstall
    return codex_uninstall


def uninstall(world, *more):
    return world.run('uninstall', '--harness', 'codex', *more, now=NOW)


def files(root) -> dict:
    return {rel: data for rel, data in snapshot(root).items() if data is not None}


def stop_at(monkeypatch, when) -> None:
    """apply.write_bytes raises at the first write `when(path, count)` names (count: writes so far, 1-based)."""
    real, seen = applying.write_bytes, []

    def write(path, data):
        seen.append(path)
        if when(path, len(seen)):
            raise OSError(f'locked: {path.name}')
        real(path, data)
    monkeypatch.setattr(applying, 'write_bytes', write)


AFTER_FIRST = lambda path, count: count == 2  # noqa: E731 (the first live write lands, the second stops)
AT_AGENTS = lambda path, count: path.name == 'AGENTS.md'  # noqa: E731 (hooks.json, guard, skills all written)
# j614 D10 write order: skill files -> shared record -> Codex files -> Codex record; a stop after each part
AT_SHARED_RECORD = lambda path, count: path.as_posix().endswith('.agents/sinter/installed.json')  # noqa: E731
AT_CODEX_FILES = lambda path, count: '.codex' in path.parts  # noqa: E731 (the shared record is written)
AT_CODEX_RECORD = lambda path, count: path.as_posix().endswith('.codex/sinter/installed.json')  # noqa: E731
STOPS = (AFTER_FIRST, AT_AGENTS, AT_SHARED_RECORD, AT_CODEX_FILES, AT_CODEX_RECORD)
STOP_IDS = ('after-first-write', 'at-agents-md', 'after-skill-files', 'after-shared-record', 'after-codex-files')


def stopped_first_apply(world, monkeypatch, when) -> None:
    with monkeypatch.context() as patch:
        stop_at(patch, when)
        code, out = install(world, '--apply')
    assert code == 1 and 'Check: FAIL: stopped at' in out, out
    assert not live(world, '.codex/sinter/installed.json').exists()


def owned_once(world, skills: list) -> None:
    """D10: the shared record owns every skill file, live as recorded; Codex's record none (no folder doubly owned)."""
    record = planning.load_record(world.home / '.codex')
    assert record.files and not any(item_id.startswith('.agents/') for item_id in record.files)
    shared = shared_skills.load(world.home)
    assert shared.tools == {'codex': sorted(skills)}
    assert {item_id.split('/')[2] for item_id in shared.files} == set(skills)
    assert all(planning.sha(live(world, item_id).read_bytes()) == sha for item_id, sha in shared.files.items())
    assert {path.name for path in live(world, '.agents/skills').iterdir()} == set(skills)  # none orphaned


@pytest.mark.parametrize('when', STOPS, ids=STOP_IDS)
def test_rerun_after_stopped_first_apply_completes(tmp_path, monkeypatch, when):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, MINE)
    stopped_first_apply(world, monkeypatch, when)
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    agents = live(world, codex.AGENTS).read_bytes()
    assert agents.startswith(HEAD.split(b'\n')[0]) and agents.endswith(MINE) and agents.count(MINE) == 1
    assert live(world, codex.OWN_FILE).read_bytes() == MINE and live(world, '.codex/sinter/installed.json').is_file()
    owned_once(world, ['knowledge', 'sinter-check', 'sinter-roles'])


def test_rerun_after_two_stops_completes(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    stopped_first_apply(world, monkeypatch, AFTER_FIRST)
    stopped_first_apply(world, monkeypatch, AT_AGENTS)  # lists only what it changed: the first stop's file is still known
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    owned_once(world, ['knowledge', 'sinter-check', 'sinter-roles'])


EXTRA = b'---\nname: extra\ndescription: An extra skill for the stop tests\n---\n\n# extra\n'


def stopped_reinstall_adding_a_skill(tmp_path, monkeypatch, when):
    """An install, then a reinstall that adds skill `extra`, stopped at `when`: the new folder holds its file."""
    world = codex_world(tmp_path)
    code, out = install(world, '--apply')
    assert code == 0, out
    world.sinter_file('skills/extra/skill/SKILL.md', EXTRA)
    listing = world.sinter.parent / 'codex.json'
    listed = {**json.loads(listing.read_text(encoding='utf-8')), 'skills': ['knowledge', 'extra']}
    listing.write_text(json.dumps(listed), encoding='utf-8')
    with monkeypatch.context() as patch:
        stop_at(patch, when)
        code, out = install(world, '--apply')
    assert code == 1 and 'Check: FAIL: stopped at' in out, out
    assert live(world, '.agents/skills/extra/SKILL.md').read_bytes() == EXTRA
    return world


@pytest.mark.parametrize('when', (AT_SHARED_RECORD, AT_CODEX_FILES, AT_CODEX_RECORD), ids=STOP_IDS[2:])
def test_rerun_after_stopped_reinstall_completes(tmp_path, monkeypatch, when):
    world = stopped_reinstall_adding_a_skill(tmp_path, monkeypatch, when)
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    owned_once(world, ['knowledge', 'extra', 'sinter-check', 'sinter-roles'])


@pytest.mark.parametrize('when', (AT_SHARED_RECORD, AT_CODEX_FILES, AT_CODEX_RECORD), ids=STOP_IDS[2:])
def test_uninstall_after_stopped_reinstall_removes_new_folder(tmp_path, monkeypatch, when):
    world = stopped_reinstall_adding_a_skill(tmp_path, monkeypatch, when)
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not live(world, '.agents/skills/extra').exists() and not live(world, '.agents/sinter').exists()
    assert not any(live(world, '.agents/skills').iterdir()) and not live(world, '.codex/sinter').exists()


def test_uninstall_stopped_twice_after_stopped_reinstall_removes_new_folder(tmp_path, monkeypatch):
    """Review T1-3: the stopped uninstall's own backup folder must not hide the stopped reinstall's manifest."""
    world = stopped_reinstall_adding_a_skill(tmp_path, monkeypatch, AT_SHARED_RECORD)
    module, real = uninstall_module(), uninstall_module()._remove

    def remove(path):
        if path.name == 'hooks.json':
            raise OSError('locked: hooks.json')
        real(path)
    with monkeypatch.context() as patch:
        patch.setattr(module, '_remove', remove)
        code, out = uninstall(world, '--apply')
    assert code == 1 and 'locked' in out, out
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not live(world, '.agents/skills/extra').exists() and not live(world, '.agents/sinter').exists()
    assert not any(live(world, '.agents/skills').iterdir()) and not live(world, '.codex/sinter').exists()


@pytest.mark.parametrize('when', STOPS, ids=STOP_IDS)
def test_uninstall_after_stopped_first_apply_removes_it(tmp_path, monkeypatch, when):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, MINE)
    before = files(world.home)
    stopped_first_apply(world, monkeypatch, when)
    code, out = uninstall(world)
    assert code == 0 and 'a first install that stopped' in out, out
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert files(world.home) == before and not live(world, '.codex/sinter').exists()


def test_generated_agents_md_without_record_is_sinters(tmp_path):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, HEAD + b'\nRules an older Sinter wrote.\n')  # ~/.codex/sinter gone by hand
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert not live(world, codex.OWN_FILE).exists()
    assert live(world, codex.AGENTS).read_bytes() == agents_md(world).encode('utf-8')


def test_uninstall_skips_guard_temp_files(tmp_path):
    world = codex_world(tmp_path)
    code, out = install(world, '--apply')
    assert code == 0, out
    plant(world, '.codex/sinter/guard-proven.json.k3x9q.tmp', b'{')
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not live(world, '.codex/sinter').exists()


def test_uninstall_removes_record_last(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, MINE)
    code, out = install(world, '--apply')
    assert code == 0, out
    module, removed = uninstall_module(), []
    real = module._remove_entry

    def remove_entry(path):
        if path.name == 'own.md':
            raise OSError('locked: own.md')
        removed.append(path.name)
        real(path)
    with monkeypatch.context() as patch:
        patch.setattr(module, '_remove_entry', remove_entry)
        code, out = uninstall(world, '--apply')
    assert code == 1 and 'locked' in out, out
    assert live(world, '.codex/sinter/installed.json').is_file() and 'installed.json' not in removed
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert not live(world, '.codex/sinter').exists() and live(world, codex.AGENTS).read_bytes() == MINE


@pytest.mark.parametrize('command', ('update', 'doctor', 'migrate'))
def test_command_without_harness_flag_says_not_built(tmp_path, command):
    world = codex_world(tmp_path)
    before = snapshot(tmp_path)
    code, out = world.run(command, '--harness', 'codex', now=NOW)
    assert (code, out.strip()) == (1, f'{command} is not built for Codex yet. Nothing was written.')
    assert snapshot(tmp_path) == before


def test_override_file_warned(tmp_path):
    world = codex_world(tmp_path)
    plant(world, '.codex/AGENTS.override.md', b'# Mine instead\n')
    code, out = install(world)
    assert code == 0 and f'{world.home.as_posix()}/.codex/AGENTS.override.md exists' in out, out
    plant(world, '.codex/AGENTS.override.md', b'').unlink()
    code, out = install(world)
    assert 'AGENTS.override.md' not in out


def test_codex_wording(tmp_path):
    world = codex_world(tmp_path)
    (tmp_path / 'dev').mkdir()
    code, out = install(world, '--root', str(tmp_path / 'dev'))
    assert code == 0 and 'projects folder' not in out.splitlines()[0], out
    code, out = install(world, '--apply')
    assert code == 0, out
    marks = list(live(world, '.codex/sinter/backup').glob(f'*/{applying.FIRST_BACKUP_MARK}'))
    assert len(marks) == 1
    text = marks[0].read_text(encoding='utf-8')
    assert 'settings.json' not in text and 'Codex' in text


def codex_section() -> str:
    from helpers import ROOT
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    return ' '.join(text.split('## OpenAI Codex', 1)[1].split('\n## ', 1)[0].split())


def test_install_md_codex_minors():
    section = codex_section()
    assert 'every `git push`' not in section and 'programs it does not model' in section  # F-3
    assert re.search(r'role join <role> .{0,100}`--new`', section)  # B-4
    assert '`~/.codex/AGENTS.override.md`' in section  # F-10


def test_sessions_command_quotes_spaces_refuses_unsafe():
    assert codex.sessions_command('/usr/bin/python3', '/home/a b/.claude') == \
        '/usr/bin/python3 "/home/a b/.claude/skills/sessions/sessions.py"'  # T5-2
    assert codex.sessions_command('C:/py/python.exe', 'C:/Users/a/.claude') == \
        'C:/py/python.exe C:/Users/a/.claude/skills/sessions/sessions.py'
    for config_dir in ('/home/a;rm/.claude', '/home/$x/.claude', '/home/a`b/.claude', '~/.claude'):
        with pytest.raises(codex.Refusal, match='sessions command for Codex'):
            codex.sessions_command('/usr/bin/python3', config_dir)
