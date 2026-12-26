"""uninstall --harness pi and what update does for a Pi install.

Confined: every home root under tmp_path; PI_CODING_AGENT_DIR, CLAUDE_CONFIG_DIR, CODEX_HOME and SINTER_PI_STATE unset
unless a test points one into tmp. Never the real home, ~/.pi, Pi's state folder or ~/.claude."""
import json
import os
import sys

import pytest

from sinterlib import antigravity, config, pi_harness, pi_session, pi_uninstall, update, update_move
from sinterlib import apply as applying
from sinterlib import plan as planning
from test_pi_harness import MINE, NOW, PYTHON, install, make_link, pi_world, put, skilled, snapshot
from update_repos import Repos, environment, isolated_git, write_record  # noqa: F401  (isolated_git: autouse)

ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
PI_OWN = ('settings.json', 'auth.json', 'models.json', 'sessions/one.jsonl', 'extensions/other/index.ts',
          'skills/mine/SKILL.md')  # Pi's and the user's files in the agent folder: uninstall never touches them


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    for name in ('PI_CODING_AGENT_DIR', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'SINTER_PI_STATE'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: PYTHON)  # Pi's session extension


def uninstall(world, *more):
    return world.run('uninstall', '--harness', 'pi', *more, now=NOW)


def installed(world):
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out


def removed(agent) -> None:
    """Every part Sinter wrote for Pi is gone."""
    assert not (agent / pi_uninstall.extension_folder()).exists()
    assert not (agent / 'AGENTS.md').exists() and not (agent / 'skills' / 'backup').exists()
    assert [path.name for path in (agent / pi_uninstall.STATE).iterdir()] == [pi_uninstall.BACKUP_NAME]
    assert pi_session.installer().pi_record(agent) is None


def test_uninstall_removes_sinters_files_only(tmp_path):
    world, agent = pi_world(tmp_path, agent_outside=True)
    skilled(world, ['knowledge', 'backup'])
    put(world.home / '.agents/skills/theirs/SKILL.md', b'theirs')
    outside = snapshot(world.home)
    world.env['SINTER_PI_STATE'] = str(tmp_path / 'pi-state')
    state = pi_session.installer().core.pi_state_dir(world.env)
    assert state.is_relative_to(tmp_path)
    (state / 'seats').mkdir(parents=True)
    (state / 'seats' / 'one.json').write_text('{}', encoding='utf-8')
    for rel in PI_OWN:
        (agent / rel).parent.mkdir(parents=True, exist_ok=True)
        (agent / rel).write_bytes(b'mine\n')
    installed(world)
    assert (agent / 'skills' / 'backup').is_dir()
    kept = {rel: (agent / rel).read_bytes() for rel in PI_OWN}
    state_before = snapshot(state)
    before = snapshot(tmp_path)
    code, out = uninstall(world)  # the plan writes nothing
    assert code == 0 and snapshot(tmp_path) == before, out
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    removed(agent)
    assert {rel: (agent / rel).read_bytes() for rel in PI_OWN} == kept
    assert snapshot(state) == state_before and snapshot(world.home) == outside


def test_own_text_goes_back_as_agents_md(tmp_path):
    world, agent = pi_world(tmp_path)
    (agent / 'AGENTS.md').write_bytes(MINE)
    installed(world)
    assert (agent / 'sinter' / 'own.md').read_bytes() == MINE and (agent / 'AGENTS.md').read_bytes() != MINE
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert (agent / 'AGENTS.md').read_bytes() == MINE and not (agent / 'sinter/own.md').exists()


def test_file_that_discard_replaced_outlives_the_uninstall(tmp_path):
    world, agent = pi_world(tmp_path)
    skilled(world, ['backup'])
    put(agent / 'skills/backup/SKILL.md', MINE)
    code, out = install(world, '--apply')
    assert code == 1 and 'adopt' not in out, out  # Pi has no adopt to offer
    code, out = install(world, '--apply', '--discard', 'skills/backup/SKILL.md')
    assert code == 0, out
    for number in range(applying.BACKUPS_KEPT):  # newer ones past the limit an install keeps
        put(agent / f'sinter/backup/2099-01-01_{number:06}/kept.txt', b'x')
    code, out = uninstall(world, '--apply')
    assert code == 0 and config.posix(agent / 'sinter/backup') in out, out
    assert MINE in [path.read_bytes() for path in (agent / 'sinter/backup').rglob('SKILL.md')]


def test_only_own_text_left_by_a_stop_is_finished(tmp_path):
    """A stopped first install's uninstall, itself stopped at own.md: no record, nothing of Sinter's but that copy."""
    world, agent = pi_world(tmp_path)
    put(agent / 'AGENTS.md', MINE)
    put(agent / 'sinter/own.md', MINE)
    code, out = uninstall(world, '--apply')
    assert code == 0 and (agent / 'AGENTS.md').read_bytes() == MINE and not (agent / 'sinter/own.md').exists(), out


def test_locked_index_ts_changes_nothing(tmp_path, monkeypatch):
    world, agent = pi_world(tmp_path)
    installed(world)
    index = agent / pi_uninstall.index_id()
    before = snapshot(tmp_path)
    if sys.platform == 'win32':
        with open(index, 'rb'):  # open without delete sharing (a scanner): no rename on Windows
            code, out = uninstall(world, '--apply')
    else:
        def move(source, target):
            if source.name == 'index.ts':
                raise PermissionError(13, 'in use')
            os.rename(source, target)
        monkeypatch.setattr(pi_uninstall, '_move', move)
        code, out = uninstall(world, '--apply')
    assert code == 1 and index.as_posix() in out, out
    assert snapshot(tmp_path) == before


def _fails(real, when):
    """`real`, raising OSError whenever `when(path)` holds."""
    def wrapped(path):
        if when(path):
            raise PermissionError(13, 'in use')
        return real(path)
    return wrapped


STOPS = {'extension': ('_remove', lambda path: path.name == 'sinter-session'),
         'agent-skill': ('_remove', lambda path: path.parts[-2:] == ('skills', 'backup')),
         'state': ('_remove', lambda path: path.name == 'sinter')}


@pytest.mark.parametrize('stop', STOPS)
def test_rerun_after_stopped_uninstall_finishes(tmp_path, monkeypatch, stop):
    world, agent = pi_world(tmp_path)
    skilled(world, ['knowledge', 'backup'])
    installed(world)
    name, when = STOPS[stop]
    with monkeypatch.context() as patch:
        patch.setattr(pi_uninstall, name, _fails(getattr(pi_uninstall, name), when))
        code, out = uninstall(world, '--apply')
    assert code == 1 and out.strip().splitlines()[-1].startswith(pi_uninstall.STOPPED), out
    assert pi_session.installer().pi_record(agent) is not None  # the record stays for the rerun
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    removed(agent)


class Installs:
    def __init__(self, failing=()):
        self.harnesses, self.failing = [], failing

    def __call__(self, clone, harness, env=None):
        self.harnesses.append(harness)
        return 1 if harness in self.failing else 0


def _updated(tmp_path, pi_sinter, failing=(), tool=config.CLAUDE, pi_record=None) -> list:
    """An update of a clone with `tool`'s record naming it and a Pi record naming `pi_sinter` (None: this clone), or
    holding `pi_record`; the installs in `failing` exit 1."""
    (tmp_path / 'repos').mkdir()
    repos = Repos(tmp_path / 'repos')
    clone = repos.clone()
    write_record(clone, tool)
    write_record(clone if pi_sinter is None else pi_sinter, config.PI)
    if pi_record is not None:
        pi_harness.record_file(environment()).write_text(pi_record, encoding='utf-8')
    repos.commit('second')
    installs = Installs(failing)
    code = update_move.apply(clone, environment(), run_install=installs, now=lambda: NOW)
    assert code == (1 if failing else 0)
    return installs.harnesses


def test_update_installs_pi_recorded_here(tmp_path):
    assert _updated(tmp_path, None) == [config.CLAUDE, config.PI]


def test_update_leaves_pi_record_of_other_clone(tmp_path):
    assert _updated(tmp_path, tmp_path / 'elsewhere') == [config.CLAUDE]


def test_damaged_pi_record_stops_no_update(tmp_path, capsys):
    assert _updated(tmp_path, None, pi_record='[]') == [config.CLAUDE]
    assert 'Pi install not updated' in capsys.readouterr().out


def test_update_leaves_pi_where_claude_codes_install_is_gone(tmp_path, capsys):
    assert _updated(tmp_path, None, tool=config.CODEX) == [config.CODEX]
    assert update.PI_ALONE in capsys.readouterr().out


def test_update_waits_on_claude_for_pi(tmp_path, capsys):
    assert _updated(tmp_path, None, failing=(config.CLAUDE,)) == [config.CLAUDE]
    assert update.PI_WAITS in capsys.readouterr().out


def test_running_pi_changes_nothing(tmp_path):
    """The session hook's process list names a live process (this test's own): refused before any change."""
    world, agent = pi_world(tmp_path)
    installed(world)
    world.env['SINTER_PI_STATE'] = str(tmp_path / 'pi-state')
    core = pi_session.installer().core
    import outside_hook_process as process
    folder = core.pi_state_dir(world.env) / core.SESSIONS_FOLDER
    assert folder.is_relative_to(tmp_path)
    folder.mkdir(parents=True)
    pid = os.getpid()
    entry = {core.PROCESS_PID: pid, core.PROCESS_START: process.process_creation_time(pid),
             core.PROCESS_VIEW: process.pid_view()}
    (folder / 'r1.json').write_text(json.dumps({core.KEY_PROCESSES: [entry]}), encoding='utf-8')
    before = snapshot(tmp_path)
    code, out = uninstall(world, '--apply')
    assert code == 1 and str(pid) in out and config.posix(folder / 'r1.json') in out, out
    assert snapshot(tmp_path) == before
    entry[core.PROCESS_START] -= 10 ** 9  # past every system's tolerance: the number now belongs to another process: that Pi has gone
    (folder / 'r1.json').write_text(json.dumps({core.KEY_PROCESSES: [entry]}), encoding='utf-8')
    code, out = uninstall(world, '--apply')
    assert code == 0, out


@pytest.mark.parametrize('held', [pi_uninstall.OWN_NAME, pi_uninstall.RECORD_NAME])
def test_stop_in_the_last_step_keeps_own_text(tmp_path, monkeypatch, held):
    """The rerun finishes: with own.md still there, and with only the record left."""
    world, agent = pi_world(tmp_path)
    (agent / 'AGENTS.md').write_bytes(MINE)
    installed(world)
    with monkeypatch.context() as patch:
        patch.setattr(pi_uninstall, '_remove_entry',
                      _fails(pi_uninstall._remove_entry, lambda path: path.name == held))
        code, out = uninstall(world, '--apply')
    assert code == 1 and (agent / 'AGENTS.md').read_bytes() == MINE, out
    code, out = uninstall(world, '--apply')
    assert code == 0, out
    assert (agent / 'AGENTS.md').read_bytes() == MINE and not planning.record_path(agent).exists()


# What uninstall must never delete: a file of the user's in a folder it removes whole, an edited recorded file, an
# unknown file in its state folder. Each refuses with the name, nothing changed.
LINK = b'a link'
GUARDED = {'link': lambda world, agent: (agent / 'skills/backup/theirs', LINK),
           'extension-file': lambda world, agent: (agent / pi_uninstall.extension_folder() / 'mine.ts', None),
           'agent-skill-file': lambda world, agent: (agent / 'skills' / 'backup' / 'mine.md', None),
           'edited-file': lambda world, agent: (agent / pi_uninstall.extension_folder() / 'config.ts', b'edited'),
           'state-file': lambda world, agent: (agent / 'sinter' / 'notes.txt', None)}


@pytest.mark.parametrize('case', GUARDED)
def test_user_files_refuse_uninstall(tmp_path, case):
    world, agent = pi_world(tmp_path)
    skilled(world, ['knowledge', 'backup'])
    installed(world)
    path, data = GUARDED[case](world, agent)
    if data == LINK:
        put(tmp_path / 'elsewhere/keep.txt', MINE)
        make_link(tmp_path / 'elsewhere', path)
    else:
        path.write_bytes(data if data is not None else b'mine\n')
    before = snapshot(tmp_path)
    code, out = uninstall(world, '--apply')
    assert code == 1 and path.name in out, out
    assert snapshot(tmp_path) == before


OVERLAPS = {'home': lambda world, tmp: world.home, 'holds-home': lambda world, tmp: tmp,
            'agents': lambda world, tmp: world.home / '.agents',
            'inside-agents': lambda world, tmp: world.home / '.agents' / 'skills',
            'claude': lambda world, tmp: config.config_dir(world.env),
            'codex': lambda world, tmp: world.home / '.codex', 'state': lambda world, tmp: tmp / 'pi-state'}


@pytest.mark.parametrize('case', OVERLAPS)
def test_agent_folder_on_another_tools_folder_refused(tmp_path, case):
    world, _ = pi_world(tmp_path)
    world.env['SINTER_PI_STATE'] = str(tmp_path / 'pi-state')
    agent = OVERLAPS[case](world, tmp_path)
    agent.mkdir(parents=True, exist_ok=True)
    world.env['PI_CODING_AGENT_DIR'] = str(agent)
    with pytest.raises(config.Refusal):
        pi_harness.refuse_overlap(world.env, agent)
    before = snapshot(tmp_path)
    for command in (install, uninstall):
        code, out = command(world, '--apply')
        assert code == 1, out
    assert snapshot(tmp_path) == before
