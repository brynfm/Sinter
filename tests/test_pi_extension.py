"""Pi's session extension in Pi's own install: Pi's install records it, taking over the copy Claude's install
or `sessions.py pi install-session` wrote; with Pi's record there, Claude's install, files-only install and uninstall
leave it as it is (one line), and a machine never holds Pi's record without the extension.

Confined: every home root under tmp_path, PI_CODING_AGENT_DIR, CLAUDE_CONFIG_DIR and CODEX_HOME unset; Pi's agent
folder and the Claude config are the World's temp ones. Never the real home, ~/.pi or ~/.claude."""
import json
import os
from pathlib import Path

import pytest

from sinterlib import antigravity, config, pi_harness, pi_session
from sinterlib import plan as planning
from test_pi_harness import NOW, PYTHON, ROOT, ROOT_VARIABLES, extension_ready, install, pi_world, snapshot
from test_sinter_pi_session import sessions_world

OTHER_PYTHON = 'C:/Other/python.exe' if os.name == 'nt' else '/opt/other/python3'  # the verb's: absolute, clean


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    for name in ('PI_CODING_AGENT_DIR', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: PYTHON)


def module():
    return pi_session.installer()


def folder(agent):
    return module().extension_dir(agent)


def extension_ids() -> list:
    base = config.posix(module().extension_dir(Path('.')))
    return [f'{base}/{name}' for name in module().INSTALLED]


def applied(world) -> str:
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    return out


def recorded_as_live(agent) -> bool:
    """Pi's record lists every extension file at its live bytes."""
    files = planning.load_record(agent).files
    return all(item_id in files and planning.sha((agent / item_id).read_bytes()) == files[item_id]
               for item_id in extension_ids())


def verb_set_up(world, agent, python=OTHER_PYTHON) -> None:
    """`sessions.py pi install-session` as run from the Claude tree's sessions skill, with another interpreter."""
    skill = world.claude / 'skills' / 'sessions'
    for rel in module().SOURCES.values():
        source = world.sinter / pi_session.SKILL_SOURCE / rel
        (skill / rel).parent.mkdir(parents=True, exist_ok=True)
        (skill / rel).write_bytes(source.read_bytes())
    module().run_verb(world.env, skill, python, plan=False, remove=False)
    assert (folder(agent) / 'index.ts').is_file()


def test_record_names_agree():
    assert module().PI_RECORD == pi_harness.RECORD_ID


def claude_then_pi(tmp_path):
    """sessions_world after Claude's install (it writes the extension), then Pi's install: (world, agent)."""
    world = sessions_world(tmp_path)
    assert world.run('install', '--machine', 'box', '--apply', now=NOW)[0] == 0
    world.sinter_file(pi_harness.HEAD_SOURCE, (ROOT / pi_harness.HEAD_SOURCE).read_bytes())
    extension_ready(world)
    (tmp_path / 'pi.json').write_text(json.dumps({'harness': 'pi', 'skills': [], 'rules': ['one']}), encoding='utf-8')
    agent = world.home / '.pi' / 'agent'
    before = snapshot(folder(agent))
    applied(world)
    assert snapshot(folder(agent)) == before and recorded_as_live(agent)  # adopted as it was
    return world, agent


def test_hand_over_adopts_claude_written_extension(tmp_path):
    world, agent = claude_then_pi(tmp_path)  # adopted: bytes kept, each recorded
    before = snapshot(folder(agent))
    applied(world)  # a second run changes nothing there
    assert snapshot(folder(agent)) == before and recorded_as_live(agent)


@pytest.mark.parametrize('how', ['full', 'files-only', 'uninstall'])
def test_claude_side_leaves_pi_owned_extension(tmp_path, how):
    world, agent = claude_then_pi(tmp_path)
    if how == 'full':  # a newer index.ts in the checkout: Claude's install would write it without Pi's record
        world.sinter_file(f'{pi_session.SKILL_SOURCE}/{module().SOURCES["index.ts"]}', '// newer\n')
    if how == 'files-only':
        world.machine({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one'],
                       config.INSTALL_KEY: config.INSTALL_FILES}, name='box')
    argv = ('uninstall',) if how == 'uninstall' else ('install', '--machine', 'box')
    before = snapshot(folder(agent))
    said = pi_session.PI_LEFT if how == 'uninstall' else pi_session.PI_OWNS
    line = said.format(folder=config.posix(folder(agent)), record=config.posix(agent / pi_harness.RECORD_ID))
    for more in ((), ('--apply',)):
        code, out = world.run(*argv, *more, now=NOW)
        assert code == 0 and out.splitlines().count(line) == 1, out
        assert snapshot(folder(agent)) == before
    assert recorded_as_live(agent)


def test_verb_set_up_hands_over(tmp_path):
    world, agent = pi_world(tmp_path)
    verb_set_up(world, agent)
    command = folder(agent) / module().COMMAND_FILE
    assert json.loads(command.read_bytes())['python'] == OTHER_PYTHON
    shipped = {name: (folder(agent) / name).read_bytes() for name in module().INSTALLED if name != module().COMMAND_FILE}
    applied(world)
    assert json.loads(command.read_bytes())['python'] == PYTHON  # written again from this install's list
    assert all((folder(agent) / name).read_bytes() == data for name, data in shipped.items())
    assert recorded_as_live(agent)


def foreign_command(world) -> bytes:
    return json.dumps({'python': OTHER_PYTHON, 'prefix': 'x', 'sessions': '/elsewhere/sessions.py'}).encode('utf-8')


@pytest.mark.parametrize('name, data', [('guard/rules.ts', lambda world: b'// mine\n'),
                                        ('session-command.json', foreign_command)])
def test_edited_extension_file_refused(tmp_path, name, data):
    world, agent = pi_world(tmp_path)
    verb_set_up(world, agent)
    (folder(agent) / name).write_bytes(data(world))
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    item_id = f'{config.posix(folder(agent).relative_to(agent))}/{name}'
    assert code == 1 and item_id in out, out
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('missing', ['interpreter', 'claude-install'])
def test_no_pi_record_without_extension(tmp_path, monkeypatch, missing):
    world, agent = pi_world(tmp_path)
    if missing == 'interpreter':
        monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: None)
    else:
        planning.record_path(world.claude).unlink()
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1, out
    assert snapshot(tmp_path) == before and not (agent / pi_harness.RECORD_ID).exists()


def test_stop_before_pi_record_then_rerun_finishes(tmp_path, monkeypatch):
    from test_codex_install_stop import stop_at
    world, agent = pi_world(tmp_path)
    with monkeypatch.context() as patch:
        stop_at(patch, lambda path, count: path.name == 'installed.json' and '.agents' not in path.parts)  # Pi's
        code, out = install(world, '--apply')
    assert code == 1 and 'Check: FAIL: stopped at' in out, out
    assert (folder(agent) / 'index.ts').is_file() and not (agent / pi_harness.RECORD_ID).exists()
    applied(world)
    assert recorded_as_live(agent)


def test_retired_guard_copy_removed(tmp_path):
    world, agent = pi_world(tmp_path)
    verb_set_up(world, agent)
    retired = folder(agent) / module().RETIRED[0]
    retired.write_bytes(b'// old copy\n')
    applied(world)
    assert not retired.exists() and recorded_as_live(agent)
    assert not any(item_id.endswith(module().RETIRED[0]) for item_id in planning.load_record(agent).files)
