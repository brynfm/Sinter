"""Sinter's own root and launcher in a record of their own (sinterlib/own_root.py), through Codex's install and uninstall.
Confined as test_codex_main: every root under tmp_path."""
import json
from pathlib import Path

import pytest

from sinterlib import codex_texts, own_root
from sinterlib import plan as planning
from test_codex_install import NOW, live, plant, snapshot
from test_codex_install_stop import stop_at
from test_codex_main import by_name, confined, files_under, own_world, through_run  # noqa: F401  (confined: autouse)

SCRIPT, FIRST = '.sinter/skills/sessions/sessions.py', '.sinter/skills/knowledge/knowledge.py'
CODEX_RECORD = '.codex/sinter/installed.json'
ANTIGRAVITY_RECORD = '.gemini/sinter/installed.json'
HOLDER = b'{"machine": "robin", "sinter": "C:/clone", "level": "max"}'
DATA = '.sinter/sinter/private-names.txt'


def installed(tmp_path, **keys):
    world = own_world(tmp_path, small=True, **keys)
    code, out = by_name(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    return world


def uninstall(world, *more):
    return world.run('uninstall', '--harness', 'codex', *more, now=NOW)


def shipped(world, item_id: str, text: str) -> None:
    """A later Sinter's script."""
    skill, name = item_id.split('/')[2:]
    world.sinter_file(f'skills/{skill}/skill/{name}', text)


def data(world, item_id: str) -> dict:
    return json.loads(live(world, item_id).read_text(encoding='utf-8'))


def as_before_the_record(world) -> None:
    """The install as Sinter wrote it before root.json: the root's ids in Codex's record, a mark that names Codex."""
    mark = json.dumps({**data(world, own_root.MARK), 'harness': 'codex'}).encode()
    plant(world, own_root.MARK, mark)
    record = data(world, CODEX_RECORD)
    record['files'] |= {item_id: sha for item_id, sha in own_root.load(world.home).files.items()
                        if item_id != own_root.LAUNCHER} | {own_root.MARK: planning.sha(mark)}
    plant(world, CODEX_RECORD, json.dumps(record).encode())
    for item_id in (own_root.RECORD, own_root.LAUNCHER):
        live(world, item_id).unlink()


def checks_pass(world, tmp_path) -> bool:
    status = world.run('status', '--harness', 'codex', now=NOW)[1]
    return status.rstrip().endswith('Check: pass') and through_run(
        world, tmp_path, codex_texts.BUILT_IN_CHECK).stdout.rstrip().endswith('Files: pass')


def test_old_codex_install_moves_to_the_new_record(tmp_path):
    """Else an old install's scripts read as the user's: the next install refuses, or its uninstall leaves them."""
    world = installed(tmp_path)
    as_before_the_record(world)
    assert checks_pass(world, tmp_path)
    shipped(world, SCRIPT, '# newer\n')
    code, plan = by_name(world)
    assert code == 0 and all(f'  {line}' in plan for line in (
        f'replace  {SCRIPT}', f'add      {own_root.LAUNCHER}', f'add      {own_root.RECORD}')), plan
    code, out = by_name(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass') and checks_pass(world, tmp_path), out
    assert not [item_id for item_id in data(world, CODEX_RECORD)['files'] if own_root.owns(item_id)]
    assert 'harness' not in data(world, own_root.MARK) and FIRST in data(world, own_root.RECORD)['files']


def test_a_stopped_own_root_write_goes_on(tmp_path, monkeypatch):
    """Else bytes a stopped install wrote read as the user's once Sinter ships others, after one stop or two."""
    world = installed(tmp_path)
    for text, stopped_at in (('# one\n', SCRIPT), ('# two\n', FIRST)):  # the second stop leaves the first one's bytes
        shipped(world, FIRST, text)
        shipped(world, SCRIPT, text)
        with monkeypatch.context() as patch:
            stop_at(patch, lambda path, count, at=stopped_at: path.as_posix().endswith(at))
            assert by_name(world, '--apply')[0] == 1
        assert live(world, FIRST).read_text(encoding='utf-8') == '# one\n' and data(world, own_root.RECORD)['pending']
    shipped(world, FIRST, '# three\n')
    code, out = by_name(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert live(world, FIRST).read_text(encoding='utf-8') == '# three\n'
    assert 'pending' not in data(world, own_root.RECORD)


@pytest.mark.parametrize('at, is_old', ((SCRIPT, False), (own_root.LAUNCHER, False), (own_root.RECORD, False),
                                        ('.agents/sinter', False), (SCRIPT, True)))
def test_a_stopped_release_goes_on(tmp_path, monkeypatch, at, is_old):
    """Else what the stop left is nobody's and stays for good."""
    world = installed(tmp_path)
    if is_old:
        as_before_the_record(world)

    def locked(real):
        def remove(path, *words, **more):
            if path == live(world, at):
                raise OSError('locked')
            real(path, *words, **more)
        return remove
    with monkeypatch.context() as patch:
        for name in ('unlink', 'rmdir'):
            patch.setattr(Path, name, locked(getattr(Path, name)))
        code, out = uninstall(world, '--apply')
    assert code == 1 and 'locked' in out and live(world, CODEX_RECORD).is_file(), out
    code, out = uninstall(world, '--apply')
    assert code == 0 and not live(world, '.sinter').exists() and not live(world, '.agents/sinter').exists(), out
    assert files_under(world.home / '.agents') == files_under(world.home / '.codex') == []


@pytest.mark.parametrize('edited', (SCRIPT, own_root.LAUNCHER))
def test_edited_shared_script_refuses(tmp_path, edited):
    """Else an install or an uninstall deletes the user's edit without a word; the mark is nobody's text."""
    world = installed(tmp_path)
    plant(world, own_root.MARK, b'{}')
    plant(world, edited, b'# mine\n')
    before = snapshot(world.home)
    for code, out in (by_name(world, '--apply'), uninstall(world, '--apply')):
        assert code == 1 and edited in out and own_root.MARK not in out, out
    assert snapshot(world.home) == before
    code, out = by_name(world, '--discard', edited, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert data(world, own_root.MARK)['machine'] == 'codex-windows'


def second_holder(world, install_record: bytes | None) -> None:
    """Antigravity written into the record by hand; None: gone since, without an install record."""
    record = data(world, own_root.RECORD)
    record['tools']['antigravity'] = {'skills': ['sessions'], 'root': live(world, '.sinter').as_posix()}
    plant(world, own_root.RECORD, json.dumps(record).encode())
    if install_record is not None:
        plant(world, ANTIGRAVITY_RECORD, install_record)


@pytest.mark.parametrize('damaged, content', ((own_root.RECORD, b'{'), (own_root.RECORD, None), (ANTIGRAVITY_RECORD, b'{'),
                                              (ANTIGRAVITY_RECORD, b'[]'), (ANTIGRAVITY_RECORD, b'{}')))
def test_damaged_records_refuse_before_any_removal(tmp_path, damaged, content):
    """Else Codex is half gone when the damage is met, or its scripts stay for good as the user's."""
    world = installed(tmp_path)
    if damaged == ANTIGRAVITY_RECORD:
        second_holder(world, content)
    elif content is None:
        live(world, damaged).unlink()
    else:
        plant(world, damaged, content)
    before = snapshot(world.home)
    for more in ((), ('--apply',)):
        code, out = uninstall(world, *more)
        assert code == 1 and live(world, damaged).as_posix() in out and 'Nothing was ' in out, out
    assert snapshot(world.home) == before


def test_a_missing_record_is_said_and_mended(tmp_path):
    """Else both checks pass while nothing looks at the shared scripts."""
    world = installed(tmp_path)
    live(world, own_root.RECORD).unlink()
    said = own_root.MISSING.format(path=live(world, own_root.RECORD).as_posix())
    status = world.run('status', '--harness', 'codex', now=NOW)[1]
    check = through_run(world, tmp_path, codex_texts.BUILT_IN_CHECK).stdout
    assert said in status and status.rstrip().endswith('Check: FAIL'), status
    assert said in check and check.rstrip().endswith('Files: FAILED'), check
    assert by_name(world, '--apply')[0] == 0 and checks_pass(world, tmp_path)
    code, out = uninstall(world, '--apply')
    assert code == 0 and not live(world, '.sinter').exists(), out


@pytest.mark.parametrize('at', (own_root.RECORD, SCRIPT))
def test_a_stopped_mend_leaves_nothing_behind(tmp_path, monkeypatch, at):
    """Else the uninstall after it says done and leaves the scripts in place, unnamed."""
    world = installed(tmp_path)
    for item_id in (own_root.RECORD, SCRIPT):
        live(world, item_id).unlink()
    with monkeypatch.context() as patch:
        stop_at(patch, lambda path, count: path.as_posix().endswith(at))
        assert by_name(world, '--apply')[0] == 1
    code, out = uninstall(world, '--apply')
    if at == own_root.RECORD:  # nothing written yet: the record is still missing
        assert code == 1 and 'is missing' in out and live(world, FIRST).is_file(), out
        assert by_name(world, '--apply')[0] == 0
        code, out = uninstall(world, '--apply')
    assert code == 0 and not live(world, '.sinter').exists() and not live(world, '.agents/sinter').exists(), out


def test_the_mark_is_the_main_tools(tmp_path):
    """Else the mark names the machine list of a tool that is not the main one."""
    world = installed(tmp_path)
    second_holder(world, HOLDER)
    for main, machine in (('antigravity', 'robin'), ('codex', 'codex-windows')):
        code, out = by_name(world, '--main', main, '--apply')
        assert code == 0 and data(world, own_root.MARK)['machine'] == machine, out


@pytest.mark.parametrize('is_there', (True, False))
def test_release_with_another_holder_keeps_what_it_needs(tmp_path, is_there):
    """Else removing Codex breaks the tool that stays, or a tool long gone keeps the scripts for good."""
    world = installed(tmp_path)
    second_holder(world, HOLDER if is_there else None)
    plant(world, DATA, b'Robin Example\n')
    code, out = uninstall(world, '--apply')
    assert code == 0 and '~/' + DATA in out and f'~/{SCRIPT}' not in out, out
    assert live(world, DATA).is_file() and not live(world, FIRST).exists()
    for item_id in (SCRIPT, own_root.LAUNCHER, own_root.RECORD, own_root.MARK):
        assert live(world, item_id).is_file() == is_there, item_id
    if is_there:
        assert set(data(world, own_root.RECORD)['tools']) == {'antigravity'}
        assert data(world, own_root.MARK) == {'schema': 1, 'sinter': 'C:/clone', 'machine': 'robin', 'level': 'max'}


def test_launcher_refuses_the_server(tmp_path):
    """Else a chat starts Sinter's tool for Codex past the guard of the one that may."""
    world = installed(tmp_path)
    for name in ('codex_server', 'Codex_Server_Child'):
        done = through_run(world, tmp_path, f'sessions/{name}.py', run=own_root.LAUNCHER)
        assert (done.returncode, done.stdout) == (2, '') and 'not a script to run by hand' in done.stderr, done


def test_launcher_beside_claude_is_no_root(tmp_path):
    """Else Sinter would have two homes, or a project's files name a launcher that is not there."""
    world = installed(tmp_path, claude_record=True)
    record = own_root.load(world.home)
    assert record.tools == {'codex': {'skills': [], 'root': world.claude.as_posix()}}
    assert set(record.files) == {own_root.LAUNCHER} and not live(world, '.sinter').exists()
    world.live_file('skills/knowledge/knowledge.py', 'print(__file__)')
    done = through_run(world, tmp_path, 'knowledge/knowledge.py', run=own_root.LAUNCHER)
    assert done.returncode == 0 and Path(done.stdout.strip()) == world.claude / 'skills/knowledge/knowledge.py', done
    code, out = uninstall(world, '--apply')
    assert code == 0 and files_under(world.home / '.agents') == [], out
