"""j362 T9 (Pi sessions spec D5 install; plan R2; rulings T9-a, T9-b): `sessions.py pi install-session` puts Sinter's
Pi session extension into Pi's agent folder: index.ts, the hook and both core files in one folder, a generated
session-command.json {python, prefix}, no package.json. Pi absent -> skipped; uninstall removes; refused for Pi
callers; workers never load it (-ne). Every agent folder here is a temp one (PI_CODING_AGENT_DIR), never ~/.pi."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_pi_caller as caller
import sessions_pi_runner as runner
import sessions_pi_session_install as install
from helpers import cli
from sessions_base import NO_WINDOW

SKILL = Path(__file__).resolve().parents[1] / 'skill'
SESSIONS = (SKILL / 'sessions.py').as_posix()  # session-command.json "sessions": the script the extension spawns
PI_ENV = {'PI_CODING_AGENT': 'true', 'PI_SESSION_ID': '7c1e9a20-3b4d-4f5e-8a6b-9c0d1e2f3a4b'}
COPIES = {'index.ts': SKILL / 'pi' / 'sinter-session' / 'index.ts',
          'joins.ts': SKILL / 'pi' / 'sinter-session' / 'joins.ts',
          'config.ts': SKILL / 'pi' / 'sinter-session' / 'config.ts',
          'board.ts': SKILL / 'pi' / 'sinter-session' / 'board.ts',
          'woken.ts': SKILL / 'pi' / 'sinter-session' / 'woken.ts',
          'filetools.ts': SKILL / 'pi' / 'sinter-session' / 'filetools.ts',
          'pi_session_hook.py': SKILL / 'pi' / 'pi_session_hook.py',
          'pi_session_snapshot.py': SKILL / 'pi' / 'pi_session_snapshot.py',
          'pi_budget_start.py': SKILL / 'pi' / 'pi_budget_start.py',
          'outside_hook_core.py': SKILL / 'outside_hook_core.py',
          'outside_hook_paths.py': SKILL / 'outside_hook_paths.py',
          'outside_hook_cost.py': SKILL / 'outside_hook_cost.py',
          'outside_hook_plan.py': SKILL / 'outside_hook_plan.py',
          'outside_hook_process.py': SKILL / 'outside_hook_process.py',
          'outside_hook_privacy.py': SKILL / 'outside_hook_privacy.py',
          **{f'guard/{name}': SKILL / 'pi' / 'sinter-session' / 'guard' / name for name in install.GUARD}}  # j363 D1


@pytest.fixture
def clean_prefix():
    """T9-M7: the verb's prefix is this Python and this checkout's sessions.py; a path it refuses (a space: T9-d) would
    turn each install test into exit 2 on such a machine: skip them, as tests/test_sinter_pi_session.py does."""
    for path in (Path(sys.executable).as_posix(), (SKILL / 'sessions.py').as_posix()):
        character = install.unsafe_character(path)
        if character is not None:
            pytest.skip(f'{path} holds {character!r}: the command prefix refuses it')


@pytest.fixture
def agent(tmp_path):
    """Pi's agent folder, set up (Pi made it), in the temp folder."""
    folder = tmp_path / 'pi-agent'
    folder.mkdir()
    return folder


def verb(tmp_path, agent, *more, **env):
    return cli(tmp_path, 'pi', 'install-session', *more, PI_CODING_AGENT_DIR=str(agent), **env)


def installed(agent):
    """Every file below the extension folder, as a `/` path relative to it (guard/ copies included)."""
    folder = install.extension_dir(agent)
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob('*') if path.is_file()) if (
        folder.is_dir()) else []


def test_install_copies_index_hook_core(tmp_path, agent, capsys, clean_prefix):
    """--plan writes nothing; the install writes the four copies and session-command.json (absolute python, the
    prefix), no package.json; a second run finds it current."""
    folder = agent / 'extensions' / 'sinter-session'
    assert verb(tmp_path, agent, '--plan') == 0
    assert capsys.readouterr().out.strip() == install.WOULD_WRITE.format(
        folder=folder.as_posix(), names=', '.join(install.INSTALLED))
    assert not (agent / 'extensions').exists()
    assert verb(tmp_path, agent) == 0
    assert capsys.readouterr().out.strip() == install.WROTE.format(folder=folder.as_posix(),
                                                                    names=', '.join(install.INSTALLED))
    assert installed(agent) == sorted([*COPIES, 'session-command.json']) and 'package.json' not in installed(agent)
    command = json.loads((folder / 'session-command.json').read_text(encoding='utf-8'))
    assert command == {'python': sys.executable,
                       'prefix': f'{Path(sys.executable).as_posix()} {SESSIONS}', 'sessions': SESSIONS}
    assert Path(command['python']).is_absolute()
    assert verb(tmp_path, agent) == 0
    assert capsys.readouterr().out.strip() == install.CURRENT.format(folder=folder.as_posix())


def test_install_takes_prefix_copy_beside_sessions_py(tmp_path, agent):
    """pi-command.json beside sessions.py (sinter.py install wrote it) gives the prefix; a damaged one is passed over."""
    skill = tmp_path / 'skill'
    skill.mkdir()
    (skill / install.PREFIX_COPY).write_text(json.dumps({'prefix': 'C:/Py/python.exe C:/c/sessions.py'}) + '\n',
                                             encoding='utf-8')
    assert install.verb_prefix(skill, 'C:/Other/python.exe') == 'C:/Py/python.exe C:/c/sessions.py'
    (skill / install.PREFIX_COPY).write_text('{"prefix": 5}', encoding='utf-8')
    assert install.verb_prefix(skill, 'C:/Other/python.exe') == f'C:/Other/python.exe {skill.as_posix()}/sessions.py'


@pytest.mark.parametrize('python, skill', [('C:/Program Files/Py/python.exe', 'C:/c/skills/sessions'),
                                           ('C:/Py/python.exe', 'C:/my config/skills/sessions'),
                                           ('C:/Py/python.exe', '~/skills/sessions')])
def test_verb_fallback_prefix_refuses_unsafe_path(python, skill):
    """Ruling T9-d: no pi-command.json -> the fallback prefix; a path a pasted shell line breaks on refuses, never
    quoted (sinterlib's rule: tests/test_sinter_pi_session.py checks they agree)."""
    with pytest.raises(install.InstallRefused) as refused:
        install.verb_prefix(Path(skill), python)
    assert str(refused.value).startswith('Pi session extension not installed: the command prefix')


def test_skip_when_no_agent_dir(tmp_path, capsys, clean_prefix):
    """Pi not set up (no agent folder): one line, nothing made, exit 0."""
    missing = tmp_path / 'no-pi' / 'agent'
    for more in ((), ('--plan',)):
        assert verb(tmp_path, missing, *more) == 0
        assert capsys.readouterr().out.strip() == install.PI_ABSENT.format(agent=missing.as_posix())
    assert not missing.exists() and not missing.parent.exists()


def test_uninstall_removes(tmp_path, agent, capsys, clean_prefix):
    """--uninstall --plan names the files and removes none; --uninstall removes them, index.ts first, and the folder;
    a file of the user's there keeps the folder; nothing installed -> no line."""
    folder = install.extension_dir(agent)
    assert verb(tmp_path, agent) == 0
    capsys.readouterr()
    order = ', '.join(reversed(install.INSTALLED))
    assert verb(tmp_path, agent, '--uninstall', '--plan') == 0
    assert capsys.readouterr().out.strip() == install.WOULD_REMOVE.format(folder=folder.as_posix(), names=order)
    assert len(installed(agent)) == len(install.INSTALLED)
    assert verb(tmp_path, agent, '--uninstall') == 0
    assert capsys.readouterr().out.strip() == install.REMOVED.format(folder=folder.as_posix(), names=order)
    assert not folder.exists() and (agent / 'extensions').is_dir()  # guard/ emptied and removed first
    assert verb(tmp_path, agent, '--uninstall') == 0 and capsys.readouterr().out.strip() == ''
    assert verb(tmp_path, agent) == 0
    (folder / 'notes.md').write_text('mine\n', encoding='utf-8')
    assert verb(tmp_path, agent, '--uninstall') == 0
    assert installed(agent) == ['notes.md']


def test_refused_while_pi_install_records_it(tmp_path, agent, capsys, clean_prefix):
    """Pi's own Sinter install record there: install, plan and uninstall each refuse naming sinter.py's Pi command;
    the extension stays as it is."""
    assert verb(tmp_path, agent) == 0
    record = agent / install.PI_RECORD
    record.parent.mkdir(parents=True)
    record.write_text('{"harness": "pi"}', encoding='utf-8')
    (install.extension_dir(agent) / 'index.ts').write_text('// newer elsewhere\n', encoding='utf-8')
    before = {name: (install.extension_dir(agent) / name).read_bytes() for name in installed(agent)}
    capsys.readouterr()
    for more, command in (((), 'install'), (('--plan',), 'install'), (('--uninstall',), 'uninstall')):
        assert verb(tmp_path, agent, *more) == 2, more
        assert install.PI_OWNS.format(record=record.as_posix(), verb=command) in capsys.readouterr().out
    assert {name: (install.extension_dir(agent) / name).read_bytes() for name in installed(agent)} == before


def test_retired_guard_copies_removed_on_install_and_uninstall(tmp_path, agent, capsys, clean_prefix):
    """Final review F-M6: the guard copies the guard cut retired, left by an older install, go on the next install
    (--plan names them, removes none) and on uninstall, so guard/ and the folder go too. All under tmp_path."""
    folder = install.extension_dir(agent)
    retired = ['guard/dbwrite.ts', 'guard/envforge.ts', 'guard/requests.ts', 'guard/sessionsmode.ts']
    assert verb(tmp_path, agent) == 0
    for name in retired:
        (folder / name).write_text('// old copy\n', encoding='utf-8')
    capsys.readouterr()
    assert verb(tmp_path, agent, '--plan') == 0
    assert capsys.readouterr().out.strip() == install.WOULD_REMOVE.format(folder=folder.as_posix(),
                                                                          names=', '.join(retired))
    assert all((folder / name).is_file() for name in retired)
    assert verb(tmp_path, agent) == 0
    assert capsys.readouterr().out.strip() == install.REMOVED.format(folder=folder.as_posix(), names=', '.join(retired))
    assert installed(agent) == sorted([*COPIES, 'session-command.json'])
    for name in retired:
        (folder / name).write_text('// old copy\n', encoding='utf-8')
    assert verb(tmp_path, agent, '--uninstall') == 0
    assert not folder.exists()


def test_pi_caller_refused_install(tmp_path, agent, capsys):
    """Plan R2 [I5]: a Pi session never installs or removes its own extension."""
    for more in ((), ('--plan',), ('--uninstall',)):
        assert verb(tmp_path, agent, *more, **PI_ENV) == 2, more
        assert caller.PI_ONLY in capsys.readouterr().out
    assert not (agent / 'extensions').exists()


@pytest.mark.parametrize('python', ['python', 'bin/python3', '',
                                    'C:/Users/u/AppData/Local/Microsoft/WindowsApps/python.exe',
                                    'C:/Users/u/AppData/Local/Microsoft/WindowsApps/PythonSoftwareFoundation.Python.3.13'
                                    '_qbz5n2kfra8p0/python.exe'])
def test_python_relative_or_store_alias_refused(tmp_path, agent, python):
    """Ruling T9-b: session-command.json's python is absolute and never the WindowsApps alias; nothing written."""
    with pytest.raises(install.InstallRefused):
        install.install(agent, SKILL, python, 'p sessions.py', apply=True, sessions=SESSIONS)
    assert not (agent / 'extensions').exists()


def test_store_install_real_path_accepted():
    """A real Store install lives under Program Files\\WindowsApps: not the alias."""
    real = 'C:/Program Files/WindowsApps/PythonSoftwareFoundation.Python.3.13_x64/python.exe'
    if Path(real).is_absolute():
        assert install.checked_python(real) == real


def test_missing_source_refused(tmp_path, agent):
    with pytest.raises(install.InstallRefused, match='this Sinter has no'):
        install.install(agent, tmp_path / 'empty', sys.executable, 'p', apply=True, sessions=SESSIONS)
    assert not (agent / 'extensions').exists()


def test_install_sessions_path(tmp_path, agent, clean_prefix):
    """Spec D2: session-command.json carries {python, prefix, sessions}: the absolute sessions.py the extension spawns;
    a relative one is refused with nothing written; every installed copy equals its source."""
    with pytest.raises(install.InstallRefused) as refused:
        install.install(agent, SKILL, sys.executable, 'p sessions.py', apply=True, sessions='rel/sessions.py')
    assert str(refused.value) == install.SESSIONS_RELATIVE.format(sessions='rel/sessions.py')
    assert not (agent / 'extensions').exists()
    assert json.loads(install.command_json(sys.executable, 'p sessions.py', SESSIONS)) == {
        'python': sys.executable, 'prefix': 'p sessions.py', 'sessions': SESSIONS}
    assert verb(tmp_path, agent) == 0
    folder = install.extension_dir(agent)
    command = json.loads((folder / 'session-command.json').read_text(encoding='utf-8'))
    assert command == {'python': sys.executable, 'prefix': f'{Path(sys.executable).as_posix()} {SESSIONS}',
                       'sessions': SESSIONS} and Path(command['sessions']).is_absolute()
    for name, source in COPIES.items():
        assert (folder / name).read_bytes() == source.read_bytes(), name


def test_worker_argv_keeps_ne(tmp_path):
    """Spec D5: workers never load the session extension: every argv form keeps -ne, and its one -e is the guard."""
    record = {'run': 'j7-1', 'piModel': 'anthropic/m', 'thinking': 'off', 'sessionDir': str(tmp_path / 's')}
    for argv in (runner.pi_argv(record, False, tmp_path / 'b.md'), runner.pi_argv(record, True, tmp_path / 'f.md'),
                 runner.pi_argv({**record, 'readOnly': True}, True, tmp_path / 'f.md')):
        assert '-ne' in argv and argv.count('-e') == 1
        assert argv[argv.index('-e') + 1] == str(SKILL / 'pi' / 'sinter-guard.ts')
        assert not any(install.EXTENSION in part for part in argv)


def test_installed_core_equals_source(tmp_path, agent, clean_prefix):
    """Each installed copy equals its source, every core file included (T9-a); the installed hook, run alone under
    `python -I`, loads each core file from its own folder."""
    assert verb(tmp_path, agent) == 0
    folder = install.extension_dir(agent)
    for name, source in COPIES.items():
        assert (folder / name).read_bytes() == source.read_bytes(), name
    script = ('import runpy, sys; runpy.run_path(sys.argv[1]); '
              "print(sys.modules['outside_hook_core'].__file__); print(sys.modules['outside_hook_paths'].__file__); "
              "print(sys.modules['outside_hook_cost'].__file__)")
    found = subprocess.run([sys.executable, '-I', '-c', script, str(folder / 'pi_session_hook.py')],
                           capture_output=True, text=True, cwd=tmp_path, timeout=60,
                           creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
    assert found.returncode == 0, found.stderr
    assert [Path(line) for line in found.stdout.splitlines()] == [folder / 'outside_hook_core.py',
                                                                   folder / 'outside_hook_paths.py',
                                                                   folder / 'outside_hook_cost.py']


def test_uninstall_unlink_failure_is_a_line(tmp_path, agent, monkeypatch):
    """A-M7, T9-M1: a file that cannot be removed (a hook reading it, an antivirus scan) never raises: the others go,
    a line names what stayed for deletion by hand, so sinter.py uninstall still prints its own lines."""
    import sys
    install.install(agent, SKILL, sys.executable, 'p sessions.py', apply=True, sessions=SESSIONS)
    folder, real_unlink = install.extension_dir(agent), Path.unlink

    def unlink(path, *args, **kwargs):
        if path.name == 'pi_session_hook.py':
            raise PermissionError(13, 'in use')
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', unlink)
    lines = install.uninstall(agent, apply=True)
    gone = [name for name in reversed(install.INSTALLED) if name != 'pi_session_hook.py']
    assert lines == [install.REMOVED.format(folder=folder.as_posix(), names=', '.join(gone)),
                     install.NOT_REMOVED.format(folder=folder.as_posix(), names='pi_session_hook.py')]
    assert [each.name for each in folder.iterdir()] == ['pi_session_hook.py']


def test_uninstall_stops_when_index_ts_stays(tmp_path, agent, capsys, monkeypatch, clean_prefix):
    """N-M1: index.ts cannot go (Pi running, an antivirus scan): nothing else goes, so Pi keeps a whole, working
    extension; the line says to close Pi and the verb exits non-zero."""
    assert verb(tmp_path, agent) == 0
    folder, real_remove, removed = install.extension_dir(agent), install._remove, []

    def remove(path):
        if path.name == 'index.ts':
            raise PermissionError(13, 'Access is denied')
        removed.append(path.name)
        real_remove(path)

    monkeypatch.setattr(install, '_remove', remove)
    capsys.readouterr()
    assert verb(tmp_path, agent, '--uninstall') != 0
    line = install.INDEX_STAYS.format(folder=folder.as_posix(), error='Access is denied')
    assert capsys.readouterr().out.strip() == line and 'close every running Pi' in line
    assert removed == [] and installed(agent) == sorted(install.INSTALLED)
    with pytest.raises(install.RemoveFailed, match='removed nothing'):
        install.uninstall(agent, apply=True)
    assert removed == [] and installed(agent) == sorted(install.INSTALLED)
