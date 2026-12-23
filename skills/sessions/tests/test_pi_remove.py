"""pi local remove (j299 T9; R15, lead d336, d337): only Sinter's own files, stop first, nothing on a refused stop.
Confined (M9): pi_confined + DRIVE_ROOT; fake network (test_pi_local_fetch_name.net), fake machine (test_pi_server)."""
import builtins
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions
import sessions_busy
import sessions_gpu as gpu
import sessions_pi_local
import sessions_pi_local_fetch as fetch
import sessions_pi_remove as remove
import sessions_pi_server as server
import sessions_pi_server_stop as server_stop
import sessions_pi_state
import sessions_trust as trust
import sessions_trust_change as trust_change
import sessions_trust_check
import sessions_trust_cli as trust_cli
import sessions_trust_floor as floor
from helpers import NOW
from sessions_base import Refusal
from sessions_land_state import pid_view
from sessions_pi_local import key_env_name, key_path, local_root, provider_checksum, write_key
from sessions_pi_local_template import template_path
from sessions_pi_manifest import artefact_path, entry_uses_path, read_artefact, write_uses
from sessions_pi_state import ModelEntry, load_models, save_models, state_dir
from test_pi_local_fetch_name import ARTEFACT, MODEL, RUNNER, _link, model_fetch, net, runner_fetch  # noqa: F401
from test_pi_server import FIRST_SERVER_PID, KEY, Machine, provider, seam
from test_trust_cli import applying_helper, stored
from test_trust_floor import machine_store

pytestmark = pytest.mark.usefixtures('pi_confined')
NAME = 'qwen-local'
ENV = {}
YES = lambda _prompt: 'yes'  # noqa: E731


@pytest.fixture(autouse=True)
def terminal(monkeypatch):
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID', raising=False)


@pytest.fixture
def machine(monkeypatch):
    fake = Machine()
    for name, value in (('SPAWN', fake.spawn), ('HTTP_GET', fake.http), ('KILL_TREE', fake.kill),
                        ('PROCESS_ARGUMENTS', fake.arguments), ('_alive', fake.alive)):
        seam(monkeypatch, name, value)
    monkeypatch.setattr(sessions_pi_state, '_alive', fake.alive)
    monkeypatch.setattr(gpu, '_alive', fake.alive)
    monkeypatch.setattr(gpu, 'process_creation_time', lambda pid: pid * 10)
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: [])
    monkeypatch.setattr(sessions_busy, 'free_vram_gb', lambda: fake.vram)
    monkeypatch.setattr(sessions_busy, 'available_ram_gb', lambda: fake.ram)
    return fake


def installed(net, name=NAME, mode='on-demand'):
    """Runner + model fetched by Sinter (owned), entry `name` using both, its key, Pi provider block beside a hand one."""
    assert runner_fetch(net) == 0 and model_fetch('--name', ARTEFACT) == 0
    exe = local_root(ENV) / 'runners' / RUNNER / 'llama-server.exe'
    p = provider(name, start=(str(exe), '--port', '9931')) if mode == 'on-demand' else \
        provider(name, mode='always-on', start=())
    models = load_models(state_dir(ENV))
    save_models(state_dir(ENV), replace(models, entries={'qwen': ModelEntry('qwen', f'{name}/model-a', 'off',
                                                                              ('mechanical',), 1, (), '')},
                                        local={**models.local, name: p}))
    write_key(key_path(ENV, name), KEY)
    agent = sessions_pi_local.PI_AGENT_DIR
    agent.mkdir(parents=True, exist_ok=True)
    block = {'baseUrl': p.base_url, 'apiKey': '$' + key_env_name(name), 'api': 'openai-completions',
             'models': [{'id': p.alias}]}  # setup's own baseUrl + apiKey; resolves (trust)
    (agent / 'models.json').write_text(json.dumps({'providers': {name: block, 'hand': {}}}), encoding='utf-8')
    write_uses(ENV, name, [RUNNER, ARTEFACT])
    return p


def files(*roots):
    return {str(path) for root in roots for path in Path(root).rglob('*') if path.is_file() and path.suffix != '.lock'}


def snapshot():
    return {path: Path(path).read_bytes() for path in files(local_root(ENV), sessions_pi_local.PI_AGENT_DIR,
                                                              state_dir(ENV))}


def model_file():
    return local_root(ENV) / 'models' / ARTEFACT / 'Model-Q4.gguf'


def test_confined_and_kill_refused(tmp_path, pi_confined):
    """M9 before the first failing run: deletes outside tmp_path refused; KILL_TREE refused; drives under tmp."""
    outside = tmp_path.parent / f'{tmp_path.name}-outside'
    with pytest.raises(PermissionError):
        os.unlink(outside)
    with pytest.raises(PermissionError):
        os.rmdir(outside)
    with pytest.raises(AssertionError, match='real'):
        server_stop.KILL_TREE(2 ** 31 - 3, None, 0)
    assert fetch.DRIVE_ROOT('D') == tmp_path / 'drives' / 'D'
    assert len(pi_confined) == 2
    pi_confined.clear()


def test_remove_deletes_owned_files_only(net, tmp_path, capsys):
    installed(net)
    user = model_file().parent / 'notes.txt'
    user.write_text('mine', encoding='utf-8')
    beside = local_root(ENV) / 'models' / 'Other.gguf'
    beside.write_bytes(b'user')
    listed = remove.removal_list(ENV, name=NAME)[0]
    result = remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    out = capsys.readouterr().out
    assert not model_file().exists() and not (local_root(ENV) / 'runners' / RUNNER).exists()
    assert user.exists() and beside.exists() and f'kept: {user} (not installed by Sinter)' in out
    assert not key_path(ENV, NAME).exists() and NAME not in load_models(state_dir(ENV)).local
    assert load_models(state_dir(ENV)).entries == {}
    pi = json.loads((sessions_pi_local.PI_AGENT_DIR / 'models.json').read_text(encoding='utf-8'))
    assert pi == {'providers': {'hand': {}}}
    assert result.freed_bytes == sum(size for path, size in listed if not path.endswith(os.sep))  # freed = removed
    assert {os.path.normcase(path) for path in result.removed} <= {os.path.normcase(path) for path, _ in listed}
    assert 'Freed ' in out


def test_remove_refuses_path_outside_sinter_roots(net, tmp_path, capsys):
    installed(net)
    precious = tmp_path / 'user' / 'precious.gguf'
    precious.parent.mkdir()
    precious.write_bytes(MODEL)
    path = local_root(ENV) / 'installed' / 'artefacts' / f'{ARTEFACT}.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['files'][0]['path'] = str(precious)
    path.write_text(json.dumps(data), encoding='utf-8')
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert precious.read_bytes() == MODEL and str(precious) in capsys.readouterr().out


def test_user_identical_file_still_there_after_remove(net, capsys):
    model_file().parent.mkdir(parents=True)
    model_file().write_bytes(MODEL)  # there before fetch: found, owned false (d336)
    installed(net)
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert model_file().read_bytes() == MODEL
    assert f'kept: {model_file()} (found in place, not installed by Sinter)' in capsys.readouterr().out


def test_remove_keeps_runner_used_by_other_entry(net, capsys):
    installed(net)
    write_uses(ENV, 'other', [RUNNER])
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert (local_root(ENV) / 'runners' / RUNNER / 'llama-server.exe').exists() and not model_file().exists()
    assert 'used by other' in capsys.readouterr().out
    with pytest.raises(Refusal, match='used by other'):
        remove.remove_artefact(ENV, RUNNER, NOW, confirm=YES)


def test_remove_keeps_runner_an_entry_starts_by_hand(net, capsys):
    """T9-4: an entry set up by hand on an artefact's runner (its start names the file, no uses list) uses it: kept by
    remove NAME, refused by remove --artefact."""
    p = installed(net)
    models = load_models(state_dir(ENV))
    save_models(state_dir(ENV), replace(models, local={**models.local, 'by-hand': provider('by-hand', start=p.start)}))
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert (runner_folder() / 'llama-server.exe').exists() and not model_file().exists()
    assert 'used by by-hand' in capsys.readouterr().out
    with pytest.raises(Refusal, match='used by by-hand'):
        remove.remove_artefact(ENV, RUNNER, NOW, confirm=YES)


def test_remove_stops_server_sinter_started(net, machine, monkeypatch, capsys):
    """d337: stop first, then delete; remove never deletes the `.lock` (d336; server_lock's release does)."""
    p = installed(net)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    order = []
    seam(monkeypatch, 'KILL_TREE', lambda pid, start, grace: order.append('stop') or machine.kill(pid, start, grace))
    monkeypatch.setattr(remove, 'UNLINK', lambda path, real=os.unlink: order.append(path) or real(path))
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert order[0] == 'stop' and len(order) > 1 and not server.server_json(ENV, NAME).exists()
    lock = server.server_file(ENV, NAME, '.lock')
    assert norm(lock) not in {norm(path) for path in order[1:]}
    assert 'Local model qwen-local stopped.' in capsys.readouterr().out


def test_remove_ignores_server_json_pid_not_runner(net, machine, capsys):
    """d337: NotOurs -> never killed, the other program alive, the whole removal goes on."""
    p = installed(net)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    machine.argv_of[FIRST_SERVER_PID] = ['C:/Windows/notepad.exe', 'notes.txt']
    machine.up = False  # the server went; its port is silent (j681 F2: an answering port keeps the hold)
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert [event for event in machine.events if event[0] == 'exit'] == []
    assert (FIRST_SERVER_PID, FIRST_SERVER_PID * 10) in machine.running
    assert not model_file().exists() and not key_path(ENV, NAME).exists()
    assert 'not the server' in capsys.readouterr().out


def stop_refused(monkeypatch, capsys):
    """d337: the CLI after a refused stop: exit non-zero, every file, entry, key, manifest as before, no deletion."""
    before = snapshot()
    deleted = []
    monkeypatch.setattr(remove, 'UNLINK', deleted.append)
    monkeypatch.setattr(remove, 'RMDIR', deleted.append)
    monkeypatch.setattr(builtins, 'input', YES)
    assert sessions.main(['pi', 'local', 'remove', NAME], ENV, NOW) == 2
    out = capsys.readouterr().out
    assert 'Not stopped: ' in out and 'Nothing removed' in out
    assert snapshot() == before and deleted == []
    assert NAME in load_models(state_dir(ENV)).local and key_path(ENV, NAME).exists()


def test_remove_uncheckable_owner_deletes_nothing_exit_nonzero(net, machine, monkeypatch, capsys):
    p = installed(net)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    machine.argv_of[FIRST_SERVER_PID] = None  # its command line unreadable: UNCHECKABLE
    stop_refused(monkeypatch, capsys)
    assert (FIRST_SERVER_PID, FIRST_SERVER_PID * 10) in machine.running


def test_remove_meeting_a_hold_marker_says_the_hold_is_kept(net, machine, monkeypatch, capsys):
    """j681 P4: a hold marker (no pid) while another program answers on the port: the removal refuses with the
    PortHeld explanation, never as an unreadable record; nothing removed."""
    p = installed(net)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    path = server.server_json(ENV, NAME)
    path.write_text(json.dumps({'provider': NAME, 'portHeld': True, 'view': pid_view(), 'baseUrl': p.base_url,
                                'since': '2026-12-18T00:00:00Z',
                                'holder': {'root': '', 'session': '', 'job': '', 'what': f'server {NAME}'}}),
                    encoding='utf-8')
    machine.serve_foreign()
    with pytest.raises(Refusal, match='Not stopped: Hold kept for qwen-local: a program Sinter did not start'):
        remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert NAME in load_models(state_dir(ENV)).local and path.exists()


def test_remove_stop_failed_deletes_nothing_exit_nonzero(net, machine, monkeypatch, capsys):
    p = installed(net)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    seam(monkeypatch, 'KILL_TREE', lambda pid, start, grace: None)  # the kill does nothing: STOP_FAILED
    stop_refused(monkeypatch, capsys)


@pytest.mark.parametrize('port', ['answers', 'silent'])
def test_remove_junk_server_record_goes_on_only_on_a_silent_port(net, machine, monkeypatch, capsys, port):
    """T9-1 (d337): a server record holding no record Sinter can read (junk: a disk fault or forged) confirms no stop.
    The entry's loopback port answers -> NOT_STOPPED, nothing removed, exit 2, the server never killed; silent (probed
    lock-free first) -> main's clear counts as stopped, the removal goes on. remove_local itself: the CLI's
    reconcile_local (main, every pi verb) clears such a record before remove reads it."""
    p = installed(net)
    if port == 'answers':
        server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    record = written(server.server_json(ENV, NAME), b'not a record {')
    machine.calls.clear()
    if port == 'answers':
        before, deleted = snapshot(), []
        monkeypatch.setattr(remove, 'UNLINK', deleted.append)
        monkeypatch.setattr(remove, 'RMDIR', deleted.append)
        with pytest.raises(Refusal, match='Not stopped: its server record .* holds no record Sinter can read, and its '
                                          'port still answers. Nothing removed'):
            remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
        assert deleted == [] and snapshot() == before and NAME in load_models(state_dir(ENV)).local
        assert (FIRST_SERVER_PID, FIRST_SERVER_PID * 10) in machine.running
        assert [event for event in machine.events if event[0] == 'exit'] == []
    else:
        remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
        assert any(url.endswith('/v1/models') for url, _ in machine.calls)  # the port probed before the stop
        assert not record.exists() and not model_file().exists() and NAME not in load_models(state_dir(ENV)).local


def io_error(self, encoding=None):
    raise OSError(5, 'I/O error')


@pytest.mark.parametrize('case, why', [
    ('record_unreadable_under_lock', '.* cannot be read \\(.*I/O error\\): run again in a moment'),
    ('record_not_a_file', 'its server record .* is no file Sinter reads \\(a link or not a regular file'),
    ('server_started_after_the_list', remove.NOT_LISTED)])
def test_remove_stop_refusal_before_first_deletion(net, machine, monkeypatch, capsys, case, why):
    """d337: a stop refusal comes after the yes and before the first deletion: no UNLINK or RMDIR call at all. A
    regular server record whose read under server.lock fails (OS error: main's SERVER_FILE_UNREADABLE); a record that
    is no regular file (shown as kept: said so, T9-6); a server started after the list was shown (apply)."""
    p = installed(net)
    only = None
    if case == 'record_not_a_file':
        server.server_json(ENV, NAME).mkdir(parents=True)
    else:
        only = [path for path, _ in remove.removal_list(ENV, name=NAME)[0]] if case.startswith('server') else None
        server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    if case == 'record_unreadable_under_lock':
        real = server._read_file

        def failing(path, locked=False):
            if not locked:
                return real(path)
            with monkeypatch.context() as inner:
                inner.setattr(Path, 'read_text', io_error)
                return real(path, locked)
        monkeypatch.setattr(server, '_read_file', failing)
    before = snapshot()
    calls = []
    monkeypatch.setattr(remove, 'UNLINK', lambda path: calls.append(('unlink', path)))
    monkeypatch.setattr(remove, 'RMDIR', lambda path: calls.append(('rmdir', path)))
    with pytest.raises(Refusal, match=f'Not stopped: {why}.*Nothing removed'):
        remove.remove_local(ENV, NAME, NOW, False, confirm=lambda prompt: calls.append(('yes', prompt)) or 'yes',
                            only=only)
    assert [call[0] for call in calls] == ['yes'] and snapshot() == before
    assert [event for event in machine.events if event[0] == 'exit'] == []


def test_remove_terminal_only(net, capsys):
    installed(net)
    before = snapshot()
    assert sessions.main(['pi', 'local', 'remove', NAME], {'CLAUDE_CODE_SESSION_ID': 's1'}, NOW) == 2
    assert 'own terminal' in capsys.readouterr().out and snapshot() == before


def test_apply_deletes_only_shown_paths(net, capsys):
    """d336: a path not on the shown list (a log written after the proposal) stays; the shown ones go."""
    import sessions_pi_apply as apply
    import sessions_pi_propose as propose
    installed(net)
    proposal = propose.make_proposal(ENV, 'remove', ['--name', NAME], NOW, Path.cwd())
    propose.save_proposal(ENV, proposal)
    log = local_root(ENV) / 'logs' / f'{NAME}.log'
    log.parent.mkdir(parents=True)
    log.write_text('later', encoding='utf-8')
    asked = []
    code = apply.run_apply(Path.cwd(), ENV, NOW, proposal.id, False, read_line=lambda q: asked.append(q) or 'yes',
                           is_tty=lambda: True)
    assert code == 0 and len(asked) == 1  # never prompts twice
    assert log.exists() and not model_file().exists()
    assert f'kept: {log} (not on the list shown before the yes)' in capsys.readouterr().out


def test_apply_remove_with_a_stuck_file_is_not_done(net, capsys, monkeypatch):
    """F-4: the model file locked at delete time -> kept, the step not done (exit 1, the marker says why), the line
    names the command that finds it again; never ALREADY_APPLIED."""
    import sessions_pi_apply as apply
    import sessions_pi_propose as propose
    installed(net)
    proposal = propose.make_proposal(ENV, 'remove', ['--name', NAME], NOW, Path.cwd())
    propose.save_proposal(ENV, proposal)
    real = remove.UNLINK

    def locked(path):
        if os.path.normcase(path) == os.path.normcase(str(model_file())):
            raise PermissionError(13, 'in use')
        real(path)
    monkeypatch.setattr(remove, 'UNLINK', locked)
    code = apply.run_apply(Path.cwd(), ENV, NOW, proposal.id, False, read_line=lambda q: 'yes', is_tty=lambda: True)
    out = capsys.readouterr().out
    assert code == 1 and model_file().exists()
    assert apply.REMOVE_STUCK.format(target=NAME) in out
    assert apply.REMOVE_STUCK.format(target=NAME) in apply.marker_path(ENV, proposal.id).read_text(encoding='utf-8')


# -- finisher (j326): the rest of the brief's list --------------------------------------------------------------------


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def artefact_folder():
    return local_root(ENV) / 'models' / ARTEFACT


def runner_folder():
    return local_root(ENV) / 'runners' / RUNNER


def written(path, data=b'x'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def deletions(monkeypatch):
    """Every path remove's UNLINK and RMDIR seams are handed, in order; the deletions still happen."""
    gone = []
    monkeypatch.setattr(remove, 'UNLINK', lambda path, real=os.unlink: gone.append(path) or real(path))
    monkeypatch.setattr(remove, 'RMDIR', lambda path, real=os.rmdir: gone.append(path) or real(path))
    return gone


def set_local(**changes):
    """Sinter's record of NAME changed (its checksum made again for a new start)."""
    models = load_models(state_dir(ENV))
    p = replace(models.local[NAME], **changes)
    save_models(state_dir(ENV), replace(models, local={**models.local, NAME: replace(p, checksum=provider_checksum(p))}))


def linked_model_folder(tmp_path):
    """models/<A> moved away and a junction (a symlink off Windows) put in its place: the file reached through it."""
    elsewhere = tmp_path / 'elsewhere'
    os.rename(artefact_folder(), elsewhere)
    _link(artefact_folder(), elsewhere)
    return elsewhere / model_file().name


def test_owned_refusal_linked_folder(net, tmp_path):
    installed(net)
    assert remove.owned_refusal(ENV, ARTEFACT, model_file(), 'model') is None  # owned, unchanged: deletable
    real = linked_model_folder(tmp_path)
    assert real.read_bytes() == MODEL
    assert remove.owned_refusal(ENV, ARTEFACT, model_file(), 'model') is not None  # through the junction
    assert remove.owned_refusal(ENV, ARTEFACT, real, 'model') is not None  # the real path: not the one recorded


def test_remove_refuses_linked_folder(net, tmp_path, monkeypatch, capsys):
    installed(net)
    real = linked_model_folder(tmp_path)
    delete = remove.removal_list(ENV, name=NAME)[0]
    assert not [path for path, _ in delete if norm(path).startswith(norm(artefact_folder()))]
    gone = deletions(monkeypatch)
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert real.read_bytes() == MODEL and os.path.lexists(artefact_folder())
    assert not [path for path in gone if norm(path).startswith((norm(artefact_folder()), norm(real.parent)))]
    assert f'kept: {model_file()} (' in capsys.readouterr().out
    assert not (runner_folder()).exists()  # the rest of the removal went on


def test_removal_list_paths_and_sizes(net):
    installed(net)
    log = written(server._log(ENV, NAME), b'l' * 5)
    delete, kept = remove.removal_list(ENV, name=NAME)
    expected = [model_file(), runner_folder() / 'llama-server.exe', runner_folder() / 'lib' / 'ggml.dll',
                artefact_path(ENV, RUNNER), artefact_path(ENV, ARTEFACT), key_path(ENV, NAME), log,
                entry_uses_path(ENV, NAME)]
    assert {norm(path): size for path, size in delete if not path.endswith(os.sep)} == \
        {norm(path): path.stat().st_size for path in expected}
    folders = [norm(path) for path, size in delete if path.endswith(os.sep) and size == 0]
    assert sorted(folders) == sorted(norm(path) for path in (artefact_folder(), runner_folder(), runner_folder() / 'lib'))
    assert folders.index(norm(runner_folder() / 'lib')) < folders.index(norm(runner_folder()))  # deepest first
    assert norm(delete[-1][0]) == norm(entry_uses_path(ENV, NAME))  # the uses file last
    assert kept == []
    lines = remove.list_lines(delete, kept)
    assert f'delete: {model_file()} ({len(MODEL):,} bytes)' in lines
    assert f'delete: {runner_folder()}{os.sep} (folder, once empty)' in lines and lines[-1].startswith('Frees ')


def test_removal_list_owns_full_folder_sinter_models(net, tmp_path, capsys):
    """Q2: a model fetched --name to a full folder sits in <folder>/sinter-models/<A>/: that file and folder are
    Sinter's; <folder>/sinter-models and <folder> are not."""
    disk = tmp_path / 'data-disk'
    disk.mkdir()
    assert model_fetch('--name', ARTEFACT, '--to', str(disk)) == 0, capsys.readouterr().out
    placed = disk / 'sinter-models' / ARTEFACT / model_file().name
    delete, kept = remove.removal_list(ENV, artefact=ARTEFACT)
    manifest = artefact_path(ENV, ARTEFACT)
    assert {norm(path): size for path, size in delete} == {norm(placed): len(MODEL), norm(placed.parent): 0,
                                                           norm(manifest): manifest.stat().st_size}
    assert kept == []


def test_remove_keeps_full_folder_to_model_and_says_so(net, tmp_path, capsys):
    """Q2: removal deletes under <folder>/sinter-models/<A> only; a file directly in <folder> and a --to model fetched
    without --name (no manifest) stay, on no delete line."""
    disk = tmp_path / 'data-disk'
    disk.mkdir()
    assert model_fetch('--name', ARTEFACT, '--to', str(disk)) == 0, capsys.readouterr().out
    assert model_fetch('--to', str(disk)) == 0, capsys.readouterr().out
    unnamed, mine = disk / model_file().name, written(disk / 'readme.txt', b'mine')
    placed = disk / 'sinter-models' / ARTEFACT / model_file().name
    capsys.readouterr()
    remove.remove_artefact(ENV, ARTEFACT, NOW, confirm=YES)
    out = capsys.readouterr().out
    assert not placed.exists() and not placed.parent.exists() and (disk / 'sinter-models').is_dir()
    assert unnamed.read_bytes() == MODEL and mine.read_bytes() == b'mine' and read_artefact(ENV, ARTEFACT) is None
    deleted = [line for line in out.splitlines() if line.startswith('delete: ')]
    assert len(deleted) == 3 and not [line for line in deleted if str(unnamed) in line or str(mine) in line]
    assert 'Removed 3 path(s).' in out


def test_remove_full_folder_link_real_path(net, tmp_path, capsys):
    """Q2b: fetched --to a linked folder, the manifest holds the real path; removal deletes there, never through or
    of the link, and leaves the link and its target folder."""
    target, link = tmp_path / 'real-disk', tmp_path / 'linked-disk'
    target.mkdir()
    _link(link, target)
    assert model_fetch('--name', ARTEFACT, '--to', str(link)) == 0, capsys.readouterr().out
    placed = target / 'sinter-models' / ARTEFACT / model_file().name
    delete = remove.removal_list(ENV, artefact=ARTEFACT)[0]
    assert norm(placed) in {norm(path) for path, _ in delete}
    assert not [path for path, _ in delete if norm(path).startswith(norm(link))]
    remove.remove_artefact(ENV, ARTEFACT, NOW, confirm=YES)
    assert not placed.exists() and not placed.parent.exists() and (target / 'sinter-models').is_dir()
    assert os.path.lexists(link) and target.is_dir()


def test_remove_keeps_user_file_in_artefact_folder(net, capsys):
    """Q2c: the listed file goes; the user's file in <A> and <A> stay, the output names both."""
    installed(net)
    user = written(artefact_folder() / 'notes.txt', b'mine')
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    out = capsys.readouterr().out
    assert not model_file().exists() and user.read_bytes() == b'mine' and artefact_folder().is_dir()
    assert f'kept: {user} (not installed by Sinter)' in out
    assert f'kept: {artefact_folder()}{os.sep} (folder not empty)' in out


def test_remove_drops_key_and_log_by_derived_path(net, tmp_path):
    """M4: key, log and its rotation by the entry's derived paths only: a key_file the record names elsewhere, another
    entry's key and log, and a log Sinter never rotates to all stay."""
    installed(net)
    precious = written(tmp_path / 'precious-key', KEY.encode())
    set_local(key_file=str(precious))
    log = written(server._log(ENV, NAME))
    rotated = written(log.with_name(log.name + '.1'))
    older = written(log.with_name(log.name + '.2'))
    other_log = written(server._log(ENV, 'other-local'))
    other_key = key_path(ENV, 'other-local')
    write_key(other_key, KEY)
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert not key_path(ENV, NAME).exists() and not log.exists() and not rotated.exists()
    assert precious.read_bytes() == KEY.encode() and older.exists() and other_log.exists() and other_key.exists()


def test_remove_drops_template_by_derived_path(net, tmp_path):
    """M4: templates/<N>.jinja goes; a template the start command names elsewhere and another entry's stay."""
    installed(net)
    mine = written(tmp_path / 'my-template.jinja', b'{{ user }}')
    set_local(start=(str(runner_folder() / 'llama-server.exe'), '--port', '9931', '--chat-template-file', str(mine)))
    template = written(template_path(ENV, NAME), b'{{ sinter }}')
    other = written(template_path(ENV, 'other-local'), b'{{ other }}')
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert not template.exists() and mine.read_bytes() == b'{{ user }}' and other.exists()


def test_remove_drops_server_state_by_derived_path(net, machine, monkeypatch):
    """M4: the entry's server .json, .pid, .down go (its server stopped first); remove never deletes its .lock
    (server_lock's own release does); another entry's server state and a file only named like it stay."""
    p = installed(net)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    down = written(server.server_file(ENV, NAME, '.down'), b'j1')
    others = [written(server.server_file(ENV, 'other-local', suffix), b'other') for suffix in ('.json', '.pid', '.down')]
    near = written(down.with_name(f'{NAME}.json.bak'), b'mine')
    gone = deletions(monkeypatch)
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert not [suffix for suffix in ('.json', '.pid', '.down') if server.server_file(ENV, NAME, suffix).exists()]
    assert all(path.read_bytes() == b'other' for path in others) and near.exists()
    assert norm(down) in {norm(path) for path in gone}
    assert norm(server.server_file(ENV, NAME, '.lock')) not in {norm(path) for path in gone}


def test_remove_keeps_changed_file_and_says_so(net, capsys):
    """R15: same size, other bytes -> sha256 differs: kept, named before the yes and after; the rest goes."""
    installed(net)
    changed = bytes(reversed(MODEL))
    assert len(changed) == len(MODEL) and changed != MODEL
    model_file().write_bytes(changed)
    asked = []
    remove.remove_local(ENV, NAME, NOW, False, confirm=lambda prompt: asked.append(capsys.readouterr().out) or 'yes')
    line = f'kept: {model_file()} (changed since Sinter installed it)'
    assert line in asked[0] and model_file().read_bytes() == changed
    assert not runner_folder().exists() and not key_path(ENV, NAME).exists()


def test_remove_artefact_unused_only(net, capsys):
    assert runner_fetch(net) == 0 and model_fetch('--name', ARTEFACT) == 0
    write_uses(ENV, NAME, [ARTEFACT])
    before = snapshot()
    with pytest.raises(Refusal, match=f'used by {NAME}'):
        remove.remove_artefact(ENV, ARTEFACT, NOW, confirm=YES)
    with pytest.raises(Refusal, match=f'used by {NAME}'):
        remove.removal_list(ENV, artefact=ARTEFACT)
    assert snapshot() == before
    write_uses(ENV, NAME, [RUNNER])
    remove.remove_artefact(ENV, ARTEFACT, NOW, confirm=YES)
    assert not model_file().exists() and not artefact_folder().exists() and read_artefact(ENV, ARTEFACT) is None
    assert (runner_folder() / 'llama-server.exe').exists() and read_artefact(ENV, RUNNER) is not None
    assert entry_uses_path(ENV, NAME).exists()


def test_adopted_remove_leaves_server_files_never_stops(net, machine, monkeypatch, capsys):
    """An adopted (always-on) server: never stopped, its server state, log and template never touched, its artefacts
    kept with why; Sinter's records and key copy go."""
    installed(net, mode='always-on')
    state = [written(path, b'adopted') for path in (*(server.server_file(ENV, NAME, suffix) for suffix in
                                                      ('.json', '.pid', '.down')), server._log(ENV, NAME),
                                                    template_path(ENV, NAME))]
    monkeypatch.setattr(remove, 'stop_server', lambda *args: pytest.fail('an adopted server was stopped'))
    seam(monkeypatch, 'KILL_TREE', lambda *args: pytest.fail('an adopted server was killed'))
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert all(path.read_bytes() == b'adopted' for path in state)
    assert model_file().exists() and 'used by the adopted server' in capsys.readouterr().out
    assert not key_path(ENV, NAME).exists() and NAME not in load_models(state_dir(ENV)).local


def test_remove_leaves_lock_file_says_harmless(net, monkeypatch, capsys):
    """d336: a leftover server .lock (empty, left by a crash) is never on remove's delete list or its deletions
    (server_lock holds that path; its own take-over and release handle it), said harmless."""
    installed(net)
    lock = written(server.server_file(ENV, NAME, '.lock'), b'')
    old = lock.stat().st_mtime - 3600  # past LOCK_EMPTY_SECONDS: a crash's, not one being written
    os.utime(lock, (old, old))
    delete = remove.removal_list(ENV, name=NAME)[0]
    assert norm(lock) not in {norm(path) for path, _ in delete}
    gone = deletions(monkeypatch)
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    assert f'kept: {lock} ({remove.LOCK})' in capsys.readouterr().out
    assert norm(lock) not in {norm(path) for path in gone} and not model_file().exists()


def test_remove_list_shown_before_yes_holds_every_deleted_path(net, machine, monkeypatch, capsys):
    """d336: every path deleted is on a `delete:` line printed before the yes; any answer but yes -> nothing at all."""
    p = installed(net)
    for path in (server._log(ENV, NAME), template_path(ENV, NAME), server.server_file(ENV, NAME, '.down')):
        written(path)
    server.acquire(ENV, p, None, 'hand', NOW, lambda root, job: True)
    capsys.readouterr()
    before = snapshot()
    with pytest.raises(Refusal, match='Not removed'):
        remove.remove_local(ENV, NAME, NOW, False, confirm=lambda prompt: 'y')
    assert snapshot() == before and [event for event in machine.events if event[0] == 'exit'] == []
    shown_lines = []
    gone = deletions(monkeypatch)
    remove.remove_local(ENV, NAME, NOW, False,
                        confirm=lambda prompt: shown_lines.extend(capsys.readouterr().out.splitlines()) or 'yes')
    listed = {norm(line.removeprefix('delete: ').rsplit(' (', 1)[0]) for line in shown_lines
              if line.startswith('delete: ')}
    assert len(gone) > 10 and {norm(path) for path in gone} <= listed


def test_apply_remove_never_prompts_twice(net, monkeypatch, tmp_path, capsys):
    """pi apply: the owner's one yes stands for remove's own question (never input), plus one admin prompt for the
    identity; nothing else asks."""
    import sessions_pi_apply as apply
    import sessions_pi_propose as propose
    installed(net)
    _, identity, batches = trust_store(monkeypatch, tmp_path)
    proposal = propose.make_proposal(ENV, 'remove', ['--name', NAME, '--drop-identity'], NOW, Path.cwd())
    propose.save_proposal(ENV, proposal)
    monkeypatch.setattr(builtins, 'input', lambda prompt: pytest.fail(f'asked again: {prompt}'))
    asked = []
    code = apply.run_apply(Path.cwd(), ENV, NOW, proposal.id, False, read_line=lambda q: asked.append(q) or 'yes',
                           is_tty=lambda: True)
    assert code == 0 and len(asked) == 1 and len(batches) == 1, capsys.readouterr().out
    assert [change['identity'] for change in batches[0]] == [identity] and not model_file().exists()


def test_remove_drops_only_own_pi_provider_block(net):
    """Pi's models.json: only the block of the entry Sinter's record names goes, the rest of the file as it was; an
    entry with no Sinter record (only its uses file) leaves its Pi block of that name."""
    installed(net)
    write_uses(ENV, 'other-local', [RUNNER])
    path = sessions_pi_local.PI_AGENT_DIR / 'models.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data = {**data, 'providers': {**data['providers'], 'other-local': {'baseUrl': 'http://127.0.0.1:9932/v1'},
                                  'hand': {'baseUrl': 'https://example.org/v1', 'apiKey': 'HAND_KEY'}},
            'defaultProvider': 'hand'}
    path.write_text(json.dumps(data), encoding='utf-8')
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    left = {**data, 'providers': {key: value for key, value in data['providers'].items() if key != NAME}}
    assert json.loads(path.read_text(encoding='utf-8')) == left
    assert (runner_folder() / 'llama-server.exe').exists()  # other-local uses it
    remove.remove_local(ENV, 'other-local', NOW, False, confirm=YES)
    assert json.loads(path.read_text(encoding='utf-8')) == left and not runner_folder().exists()


@pytest.mark.parametrize('field, value', [('baseUrl', 'http://127.0.0.1:9940/v1'), ('apiKey', '$MY_OWN_KEY')])
def test_remove_keeps_changed_pi_provider_block_and_says_so(net, capsys, field, value):
    """T9-2: Pi's block of the entry no longer setup's own (baseUrl or apiKey edited since, or a forged Sinter record
    on the user's block) stays, named before the yes; the rest of the removal goes on."""
    installed(net)
    path = sessions_pi_local.PI_AGENT_DIR / 'models.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    data['providers'][NAME] = {**data['providers'][NAME], field: value}
    path.write_text(json.dumps(data), encoding='utf-8')
    asked = []
    remove.remove_local(ENV, NAME, NOW, False, confirm=lambda prompt: asked.append(capsys.readouterr().out) or 'yes')
    assert json.loads(path.read_text(encoding='utf-8')) == data
    assert f'kept: {path} (Pi provider block {NAME}: changed since Sinter set it up)' in asked[0]
    assert NAME not in load_models(state_dir(ENV)).local and not model_file().exists()


def test_freed_equals_removed_sizes(net, capsys):
    installed(net)
    written(server._log(ENV, NAME), b'l' * 1000)
    sizes = {norm(path): os.path.getsize(path) for path in files(local_root(ENV))}
    result = remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    removed = [path for path in result.removed if not path.endswith(os.sep)]
    assert removed and all(norm(path) in sizes for path in removed)
    assert result.freed_bytes == sum(sizes[norm(path)] for path in removed) > len(MODEL) + 1000
    assert remove.FREED.format(gb=result.freed_bytes / remove.GIB) in capsys.readouterr().out


# -- trust identity (drop, orphan) ------------------------------------------------------------------------------------


def no_git(argv):
    raise OSError('no git in this test')


def trust_store(monkeypatch, tmp_path):
    """A trusted machine store holding local:NAME at its identity now and a Claude account entry; ELEVATE as helper.py
    applying each batch. (store, identity, batches)."""
    monkeypatch.setattr(floor, 'PLATFORM', 'win32')  # the honour stubs are the win32 ones
    monkeypatch.setattr(trust_change, 'SYSTEM_FOLDERS', lambda: ('C:\\Windows', 'C:\\Windows\\System32'))
    monkeypatch.setattr(store_reader, 'GIT', no_git)  # no real git (pi_confined refuses a process)
    monkeypatch.setattr(floor, 'here', lambda: [])  # the trust verb's repo lookup runs git: no repo here
    fields = trust_cli.resolve_destination(f'local:{NAME}', ENV)
    account = trust.account_fields('claude', 'fri-0900')
    store = machine_store(monkeypatch, tmp_path, trust=[stored(fields, 'org', f'local:{NAME}'),
                                                        stored(account, 'org', 'claude:fri-0900')])
    return store, privacy.identity_of(fields), applying_helper(monkeypatch, store)


def test_drop_identity_local_one_prompt(net, monkeypatch, tmp_path, capsys):
    installed(net)
    store, identity, batches = trust_store(monkeypatch, tmp_path)
    asked = []
    remove.remove_local(ENV, NAME, NOW, True, confirm=lambda prompt: asked.append(prompt) or 'yes')
    out = capsys.readouterr().out
    assert len(asked) == 1 and len(batches) == 1, out
    assert [(change['kind'], change['identity'], change['label']) for change in batches[0]] == \
        [('trust-remove', identity, f'local:{NAME}')]
    assert store_reader.open_store(store, 'win32').trust_for_identity(identity) == 'open'
    assert remove.IDENTITY_LINE.format(name=NAME) in out and not model_file().exists()
    assert remove.orphan_identity_lines(ENV) == []


def test_check_lists_orphan_identity(net, monkeypatch, tmp_path, capsys):
    """A removed entry's identity left in the store: check lists it (a Claude account entry never), the line's command
    drops it."""
    installed(net)
    store, identity, batches = trust_store(monkeypatch, tmp_path)
    assert remove.orphan_identity_lines(ENV) == []  # it resolves now
    remove.remove_local(ENV, NAME, NOW, False, confirm=YES)
    lines = remove.orphan_identity_lines(ENV)
    assert lines == [remove.ORPHAN.format(key=identity[:12], label=trust_change.shown(f'local:{NAME}'))]
    assert batches == []
    capsys.readouterr()
    monkeypatch.setattr('sessions_check.run_check', lambda root, env: 0)  # the session checks: not this test's
    monkeypatch.setattr(sessions_trust_check, 'store_check_lines', lambda env: [])  # nor the store's advisories
    assert sessions.run_check(tmp_path, ENV) == 0
    assert f'info  {lines[0]}' in capsys.readouterr().out
    assert sessions.main(['trust', 'remove', f'identity:{identity[:12]}'], ENV, NOW) == 0, capsys.readouterr().out
    assert [(change['identity'], change['label']) for change in batches[0]] == [(identity, f'local:{NAME}')]
    assert remove.orphan_identity_lines(ENV) == []
    assert store_reader.open_store(store, 'win32').trust_for_identity(identity) == 'open'
