"""sinter.py install and uninstall with Sinter's Pi session extension (Pi sessions plan R2, R6, N2, N8; rulings T9-c,
T9-d): the plan lists the step and writes nothing; the apply writes skills/sessions/pi-command.json and the extension
(an absolute interpreter, never the WindowsApps alias; a path a pasted shell line breaks on refused); uninstall takes
both away. Temp homes only: the World's env names no PI_CODING_AGENT_DIR, so Pi's agent folder is <temp home>/.pi/agent."""
import dataclasses
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World
from sinterlib import antigravity, config, pi_session
from sinterlib import pack as packing
from sinterlib import plan as planning
from sinterlib import status as statusing

NOW = datetime(2026, 12, 7, 9, 30, 0)
SKILL = ROOT / 'skills' / 'sessions' / 'skill'
PYTHON = 'C:/Py/python.exe' if os.name == 'nt' else '/usr/bin/python3'  # absolute on this platform, clean
REAL_FIND_INTERPRETER = antigravity.find_interpreter


@pytest.fixture(autouse=True)
def interpreter(monkeypatch):
    """No PATH lookup: a fixed absolute interpreter."""
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: PYTHON)


def installer():
    return pi_session.installer()


def agent(world):
    return world.home / '.pi' / 'agent'


def extension(world):
    return installer().extension_dir(agent(world))


def sessions_world(tmp_path, pi=True, skills=('sessions',)):
    """A World whose list `box` installs the sessions skill (the extension's four sources from this checkout); Pi set
    up (its agent folder made) unless `pi` is False."""
    world = World(tmp_path)
    character = antigravity.unsafe_character(world.claude.as_posix())
    if character is not None:
        pytest.skip(f'the temp path {world.claude.as_posix()} holds {character!r}: the command prefix refuses it')
    world.sinter_file('skills/sessions/skill/SKILL.md', 'S')
    world.sinter_file('skills/sessions/skill/sessions.py', 'print(1)\n')
    for rel in installer().SOURCES.values():
        world.sinter_file(f'skills/sessions/skill/{rel}', (SKILL / rel).read_bytes())
    world.sinter_file('skills/s/skill/SKILL.md', 'T')
    world.machine({'root': 'C:/Dev', 'skills': list(skills), 'rules': ['one']}, name='box')
    if pi:
        agent(world).mkdir(parents=True)
    return world


def install(world, *more):
    return world.run('install', '--machine', 'box', *more, now=NOW)


def the_prefix(world, python=PYTHON):
    return f'{python} {world.claude.as_posix()}/skills/sessions/sessions.py'


def nothing_written(world):
    return not (world.claude / config.PI_PREFIX_COPY).exists() and not (agent(world) / 'extensions').exists()


def test_sinter_install_plan_lists_pi_step_writes_nothing(tmp_path):
    world = sessions_world(tmp_path)
    code, out = install(world)
    lines = out.splitlines()
    assert code == 0, out
    copy = f'  add      {config.PI_PREFIX_COPY}'
    assert copy in lines and lines.index(copy) + 1 == lines.index('  add      skills/sessions/SKILL.md'), out
    would = installer().WOULD_WRITE.format(folder=extension(world).as_posix(), names=', '.join(installer().INSTALLED))
    assert would in lines, out
    assert nothing_written(world)


def test_sinter_install_writes_pi_prefix_copy(tmp_path):
    world = sessions_world(tmp_path)
    code, out = install(world, '--apply')
    folder = extension(world)
    wrote = installer().WROTE.format(folder=folder.as_posix(), names=', '.join(installer().INSTALLED))
    assert code == 0 and wrote in out.splitlines(), out
    assert json.loads(world.live_bytes(config.PI_PREFIX_COPY)) == {'prefix': the_prefix(world)}
    command = json.loads((folder / installer().COMMAND_FILE).read_bytes())
    script = f'{world.claude.as_posix()}/skills/sessions/sessions.py'
    assert command == {'python': PYTHON, 'prefix': the_prefix(world), 'sessions': script}
    assert os.path.isabs(command['sessions']) and os.path.isabs(command['python']) and 'windowsapps' not in command['python'].casefold()
    for name, rel in installer().SOURCES.items():
        assert (folder / name).read_bytes() == (SKILL / rel).read_bytes(), name
    code, out = install(world)
    assert code == 0 and installer().CURRENT.format(folder=folder.as_posix()) in out.splitlines(), out
    assert config.PI_PREFIX_COPY not in out  # current: no plan line


def test_sinter_install_refuses_store_python(tmp_path, monkeypatch):
    """N2: the WindowsApps alias (find_interpreter's Store stub) -> the installer's line; no prefix copy, no extension,
    the rest of the install goes on."""
    stub = tmp_path / 'AppData' / 'Local' / 'Microsoft' / 'WindowsApps' / 'python.exe'
    monkeypatch.setattr(antigravity, 'find_interpreter',
                        lambda command: REAL_FIND_INTERPRETER(command, which=lambda name: str(stub)))
    world = sessions_world(tmp_path)
    refused = installer().PYTHON_STORE.format(python='python')
    code, out = install(world)
    assert code == 0 and refused in out.splitlines() and config.PI_PREFIX_COPY not in out, out
    code, out = install(world, '--apply')
    assert code == 0 and refused in out.splitlines(), out
    assert nothing_written(world) and world.live_bytes('skills/sessions/SKILL.md') == b'S'


def test_sinter_install_python_not_on_path(tmp_path, monkeypatch):
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: None)
    world = sessions_world(tmp_path)
    code, out = install(world, '--apply')
    assert code == 0 and any(line.startswith('Pi session extension not installed: Python "python" is not on PATH')
                             for line in out.splitlines()), out
    assert nothing_written(world)


def test_sinter_install_refuses_prefix_path_with_space(tmp_path, monkeypatch):
    """T9-d: a path a pasted shell line breaks on refuses, never quoted."""
    spaced = 'C:/Program Files/Py/python.exe' if os.name == 'nt' else '/opt/my py/python3'
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: spaced)
    world = sessions_world(tmp_path)
    code, out = install(world, '--apply')
    refused = [line for line in out.splitlines()
               if line.startswith(f'Pi session extension not installed: the command prefix {the_prefix(world, spaced)} '
                                  'holds a space')]
    assert code == 0 and refused, out
    assert nothing_written(world)


def test_sinter_install_pi_absent_line(tmp_path):
    world = sessions_world(tmp_path, pi=False)
    code, out = install(world, '--apply')
    absent = installer().PI_ABSENT.format(agent=agent(world).as_posix())
    assert code == 0 and absent in out.splitlines() and config.PI_PREFIX_COPY not in out, out
    assert not (world.claude / config.PI_PREFIX_COPY).exists() and not agent(world).exists()


def test_sinter_install_without_sessions_skill_no_pi_step(tmp_path):
    world = sessions_world(tmp_path, skills=('s',))
    code, out = install(world, '--apply')
    assert code == 0 and 'Pi session extension' not in out and config.PI_PREFIX_COPY not in out, out
    assert nothing_written(world)


def test_sinter_install_unusable_agent_dir_line(tmp_path):
    world = sessions_world(tmp_path)
    world.env['PI_CODING_AGENT_DIR'] = 'relative/agent'  # Pi's working folder is not known here
    code, out = install(world)
    lines = [line for line in out.splitlines() if line.startswith('Pi session extension: skipped, PI_CODING_AGENT_DIR')]
    assert code == 0 and len(lines) == 1, out
    assert nothing_written(world)


def test_sinter_uninstall_removes_pi_files(tmp_path):
    world = sessions_world(tmp_path)
    assert install(world, '--apply')[0] == 0
    folder = extension(world)
    names = ', '.join(reversed(installer().INSTALLED))
    code, out = world.run('uninstall', now=NOW)
    lines = out.splitlines()
    would = installer().WOULD_REMOVE.format(folder=folder.as_posix(), names=names)
    assert code == 0 and lines[-2] == would and lines[-1].startswith('Remove it:'), out
    assert folder.is_dir() and (world.claude / config.PI_PREFIX_COPY).is_file()  # the plan writes nothing
    code, out = world.run('uninstall', '--apply', now=NOW)
    assert code == 0 and installer().REMOVED.format(folder=folder.as_posix(), names=names) in out.splitlines(), out
    assert not folder.exists() and not (world.claude / config.PI_PREFIX_COPY).exists()
    assert agent(world).is_dir()  # Pi's own folder stays


def test_unknown_agent_folder_keeps_live_prefix_copy(tmp_path):
    """T9-c: no agent folder known (the notice hook's copy of sinterlib) -> the live copy as it is, no false drift."""
    world = sessions_world(tmp_path)
    assert install(world, '--apply')[0] == 0
    context = config.load(world.sinter, world.env, 'box', planning.load_record(world.claude))
    assert context.pi_agent == agent(world) and context.pi_agent_problem == ''
    blind = dataclasses.replace(context, pi_agent=None)
    live = world.live_bytes(config.PI_PREFIX_COPY)
    assert config.desired(blind)[config.PI_PREFIX_COPY] == config.Want(live, config.GENERATED)
    (world.claude / config.PI_PREFIX_COPY).unlink()
    assert config.PI_PREFIX_COPY not in config.desired(blind)


def test_agent_dir_unknown_without_the_sessions_skill(tmp_path, monkeypatch):
    """The notice copy has no skills folder beside its sinterlib: no agent folder, no line."""
    monkeypatch.setattr(pi_session, 'SKILL_FOLDER', tmp_path / 'no-skill')
    assert pi_session.agent_dir({'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}) == (None, '')


def test_pi_prefix_copy_never_adopted(tmp_path):
    """Review M7 as for ag-command.json: Pi gone, the record still holds the copy; adopt never takes it."""
    world = sessions_world(tmp_path)
    assert install(world, '--apply')[0] == 0
    shutil.rmtree(world.home / '.pi')
    code, out = world.run('adopt', config.PI_PREFIX_COPY, '--harness', 'claude')
    assert code == 1 and 'generated' in out and 'Nothing was written.' in out, out
    assert not (world.sinter / 'skills' / 'sessions' / 'skill' / 'pi-command.json').exists()


@pytest.mark.parametrize('path', ['C:/Py/python.exe', 'C:/Program Files/py.exe', '~/py', 'C:/a&b/py', "C:/a'b",
                                  '/usr/bin/python3', 'C:/a"b', 'C:/a;b', 'C:/a$b', 'C:/a\tb'])
def test_verb_unsafe_rule_is_sinterlibs(path):
    """T9-d: the verb's fallback refuses by the same rule as sinterlib (the skill cannot import sinterlib)."""
    assert installer().unsafe_character(path) == antigravity.unsafe_character(path)


def test_extension_sources_ship():
    """A colleague's zip carries every file the extension copies (export-ignore leaves none out)."""
    paths = [f'skills/sessions/skill/{rel}' for rel in installer().SOURCES.values()]
    assert all((ROOT / path).is_file() for path in paths)
    assert packing._shipped(ROOT, paths) == paths


def test_installer_loads_from_this_checkout():
    assert Path(installer().__file__).resolve() == (SKILL / 'sessions_pi_session_install.py').resolve()


def test_failed_extension_write_fails_the_check(tmp_path, monkeypatch):
    """T9-M2: a failed write of the extension = a failed install step: its line, the extensions cause, Check: FAIL."""
    world = sessions_world(tmp_path)

    def refuse(path, data):
        raise PermissionError(13, 'Access is denied')
    monkeypatch.setattr(installer(), '_write', refuse)
    code, out = install(world, '--apply')
    lines = out.splitlines()
    assert code == 1 and lines[-1] == statusing.CHECK_FAIL, out
    assert any(line.startswith('Pi session extension: could not write') for line in lines), out
    assert statusing.EXTENSIONS_FAILED in lines, out


def refuse_index_removal(monkeypatch):
    """N-M1: index.ts cannot be removed (a running Pi); the other files would go. Returns the real seam."""
    real_remove = installer()._remove

    def remove(path):
        if path.name == 'index.ts':
            raise PermissionError(13, 'Access is denied')
        real_remove(path)
    monkeypatch.setattr(installer(), '_remove', remove)
    return real_remove


def test_uninstall_fails_when_index_ts_stays(tmp_path, monkeypatch):
    """N-M1, j380 I1: sinter.py uninstall --apply: the Pi side goes first; index.ts stays -> a line says close Pi,
    exit 1, the extension whole AND the Claude side untouched (install record, sessions skill), so the rerun the line
    names finds the record and removes both."""
    world = sessions_world(tmp_path)
    assert install(world, '--apply')[0] == 0
    real_remove = refuse_index_removal(monkeypatch)
    code, out = world.run('uninstall', '--apply', now=NOW)
    assert code == 1 and any(line.startswith('Pi session extension') and 'close every running Pi' in line
                             for line in out.splitlines()), out
    assert all((extension(world) / name).is_file() for name in installer().INSTALLED)
    assert planning.record_path(world.claude).is_file(), out  # the rerun needs it
    assert (world.claude / 'skills' / 'sessions' / 'SKILL.md').is_file(), out
    assert (world.claude / config.PI_PREFIX_COPY).is_file(), out
    monkeypatch.setattr(installer(), '_remove', real_remove)  # Pi closed: index.ts frees
    code, out = world.run('uninstall', '--apply', now=NOW)
    assert code == 0, out
    assert not extension(world).exists() and agent(world).is_dir(), out
    assert not planning.record_path(world.claude).exists(), out
    assert not (world.claude / 'skills' / 'sessions' / 'SKILL.md').exists(), out


def test_install_removal_fails_the_check_when_index_ts_stays(tmp_path, monkeypatch):
    """N-M1 in T9-e's removal: the extension stays whole, the extensions cause, Check: FAIL."""
    world = installed_world(tmp_path)
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}, name='box')
    refuse_index_removal(monkeypatch)
    code, out = install(world, '--apply')
    lines = out.splitlines()
    assert code == 1 and lines[-1] == statusing.CHECK_FAIL and statusing.EXTENSIONS_FAILED in lines, out
    assert any('close every running Pi' in line for line in lines), out
    assert all((extension(world) / name).is_file() for name in installer().INSTALLED)


def installed_world(tmp_path):
    """sessions_world after an install --apply: the extension in Pi's agent folder."""
    world = sessions_world(tmp_path)
    assert install(world, '--apply')[0] == 0
    assert extension(world).is_dir()
    return world


def assert_extension_goes(world):
    """T9-e: the plan says it would remove the extension and writes nothing; the apply removes it, one line."""
    folder = extension(world)
    names = ', '.join(reversed(installer().INSTALLED))
    code, out = install(world)
    assert code == 0 and installer().WOULD_REMOVE.format(folder=folder.as_posix(), names=names) in out.splitlines(), out
    assert all((folder / name).is_file() for name in installer().INSTALLED)
    code, out = install(world, '--apply')
    removed = [line for line in out.splitlines() if line.startswith('Pi session extension')]
    assert code == 0 and installer().REMOVED.format(folder=folder.as_posix(), names=names) in removed, out
    assert not folder.exists() and agent(world).is_dir()
    return removed


def test_install_removes_extension_when_list_drops_sessions_skill(tmp_path):
    world = installed_world(tmp_path)
    world.machine({'root': 'C:/Dev', 'skills': ['s'], 'rules': ['one']}, name='box')
    assert len(assert_extension_goes(world)) == 1


def test_install_removes_extension_when_files_only(tmp_path):
    world = installed_world(tmp_path)
    world.machine({'root': 'C:/Dev', 'skills': ['sessions'], 'rules': ['one'],
                   config.INSTALL_KEY: config.INSTALL_FILES}, name='box')
    assert len(assert_extension_goes(world)) == 1


def test_install_removes_extension_when_prefix_refused(tmp_path, monkeypatch):
    world = installed_world(tmp_path)
    spaced = 'C:/Program Files/Py/python.exe' if os.name == 'nt' else '/opt/my py/python3'
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: spaced)
    removed = assert_extension_goes(world)
    assert removed[0].startswith('Pi session extension not installed: the command prefix') and len(removed) == 2


def test_install_without_extension_no_removal_line(tmp_path):
    world = sessions_world(tmp_path, skills=('s',))
    code, out = install(world)
    assert code == 0 and 'Pi session extension' not in out, out
