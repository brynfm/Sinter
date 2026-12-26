"""A file written beside its place first, under a name that can be guessed, is always a new one."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import privacy_hooks_install
import sessions_bridge
import sessions_claude_md
import sessions_land_run
import sessions_land_state
from helpers import project
from instruction_files import NAMES
from sessions_base import Refusal

PID = os.getpid()


def run_output(path):
    runner = path.parent / 'testing.py'
    runner.write_text('print("new")', encoding='utf-8')
    sessions_land_run.run_tests(path.parent, 'abc', sessions_land_run._free_name(path), dict(os.environ))


WRITERS = {
    'the bridge': ('rules.md', 'rules.md.bridge-tmp', lambda path: sessions_bridge._replace(path, b'new')),
    'an instruction file': (NAMES[1], f'{NAMES[1]}.{PID}.tmp',
                            lambda path: sessions_claude_md.write_section(path, '## Part\n\nnew\n', heading='## Part')),
    'a hook': ('pre-push', f'.pre-push.sinter-{PID}.tmp',
               lambda path: privacy_hooks_install._replace(path, b'new', executable=False)),
    'a landing record': ('batch.json', f'batch.json.{PID}.tmp',
                         lambda path: sessions_land_state.write_whole(path, 'new')),
    "a landing's test output": ('run.txt', 'run.txt', run_output),
}


@pytest.mark.parametrize('writer', WRITERS)
def test_a_link_made_after_the_removal_is_never_written_through(tmp_path, monkeypatch, writer):
    name, temporary, write = WRITERS[writer]
    folder, users = project(tmp_path), tmp_path / 'users.txt'
    users.write_text('mine', encoding='utf-8')
    monkeypatch.setattr(sessions_land_run, 'runner_path', lambda env, here=None: folder / 'testing.py')
    os.link(users, folder / temporary)
    monkeypatch.setattr(Path, 'unlink', lambda path, missing_ok=False: None)
    monkeypatch.setattr(os, 'unlink', lambda path: None)
    with pytest.raises((OSError, Refusal, sessions_land_run.LandError)):
        write(folder / name)
    assert users.read_text(encoding='utf-8') == 'mine'


def test_a_landing_runs_while_a_program_of_the_last_one_holds_its_output(tmp_path, monkeypatch):
    folder = project(tmp_path)
    monkeypatch.setattr(sessions_land_run, 'runner_path', lambda env, here=None: folder / 'testing.py')
    held, unlink = folder / 'run.txt', Path.unlink
    held.write_text('old', encoding='utf-8')

    def refusing(path, missing_ok=False):
        if path == held:
            raise PermissionError(32, 'held')
        unlink(path, missing_ok=missing_ok)
    monkeypatch.setattr(Path, 'unlink', refusing)
    monkeypatch.setattr(sessions_land_run, '_unchanged', lambda *given: None)
    (folder / 'testing.py').write_text('print("new")\nraise SystemExit(1)', encoding='utf-8')
    prepared = SimpleNamespace(tree=folder, head='abc', tip='abc')
    with pytest.raises(sessions_land_run.LandError) as failed:
        sessions_land_run._tested(held, 'Task 1', None, prepared, {}, sessions_land_run.run_tests)
    assert held.read_text(encoding='utf-8') == 'old'
    written, = folder.glob('run-*.txt')
    assert written.read_text(encoding='utf-8').strip() == 'new' and f'(output {written})' in str(failed.value)


@pytest.mark.parametrize('writer', WRITERS)
def test_a_link_waiting_at_the_temporary_name_is_never_written_through(tmp_path, monkeypatch, writer):
    """Fault: a link a project ships, or a sandboxed chat leaves, has Sinter write over a file of the user's. A hard
    link stands in for it: Windows gives the right to make one to everybody."""
    name, temporary, write = WRITERS[writer]
    folder, users = project(tmp_path), tmp_path / 'users.txt'
    users.write_text('mine', encoding='utf-8')
    monkeypatch.setattr(sessions_land_run, 'runner_path', lambda env, here=None: folder / 'testing.py')
    os.link(users, folder / temporary)
    write(folder / name)
    assert users.read_text(encoding='utf-8') == 'mine'
    assert 'new' in (folder / name).read_text(encoding='utf-8')
    assert temporary == name or not (folder / temporary).exists()
