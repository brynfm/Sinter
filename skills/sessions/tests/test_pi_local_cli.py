"""sessions_pi_local_cli (j272 Task 5): pi local setup, start, stop, status. Fake server, process table, VRAM and RAM
from test_pi_server's Machine; temp roots only: {pi_state}, <localRoot> and Pi's agent folder (PI_AGENT_DIR seam and
PI_CODING_AGENT_DIR) are temp folders. Never the real ~/.pi, never a real server or download."""
import json
import os
import stat
import sys
from dataclasses import replace
from datetime import timezone

import pytest

import sessions
import sessions_busy
import sessions_directory
import sessions_gpu as gpu
import sessions_pi_local
import sessions_pi_local_cli as local_cli
import sessions_pi_server as server
import sessions_pi_server_stop as server_stop
import sessions_pi_state
from helpers import NOW, SID_A, SID_B, cli, crew
from sessions_land_state import pid_view
from sessions_pi_local import key_env_name, key_path, local_root
from sessions_pi_local_template import later_system_fixed, template_path
from sessions_pi_state import Budget, Models, load_models, save_models, state_dir, write_record
from test_pi_server import (ENV, FIRST_SERVER_PID, KEY, Machine, engine_take, exits, is_up, key_of, lease, provider,
                            record, seam, set_up)
from test_pi_local_template import QWEN_LIKE, model_with_template

URL = 'http://127.0.0.1:9931/v1'
PI_FIELDS = {'api': 'openai-completions', 'authHeader': True,
             'models': [{'id': 'model-a', 'name': 'Qwen3.8 27B (local)', 'reasoning': True, 'input': ['text'],
                         'contextWindow': 40960, 'maxTokens': 8192,
                         'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0},
                         'compat': {'thinkingFormat': 'qwen-chat-template', 'supportsDeveloperRole': False}}]}


@pytest.fixture(autouse=True)
def pi_agent_in_temp(tmp_path, monkeypatch):
    """Pi's agent folder: the conftest's PI_AGENT_DIR seam, and PI_CODING_AGENT_DIR the same temp folder."""
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(tmp_path / 'pi-agent'))
    assert sessions_pi_local.PI_AGENT_DIR == tmp_path / 'pi-agent'


@pytest.fixture
def machine(monkeypatch):
    fake = Machine()
    for name, value in (('SPAWN', fake.spawn), ('HTTP_GET', fake.http), ('KILL_TREE', fake.kill),
                        ('PROCESS_ARGUMENTS', fake.arguments), ('_alive', fake.alive), ('SLEEP', fake.sleep),
                        ('MONOTONIC', fake.monotonic)):
        seam(monkeypatch, name, value)
    monkeypatch.setattr(sessions_pi_state, '_alive', fake.alive)
    monkeypatch.setattr(gpu, '_alive', fake.alive)
    monkeypatch.setattr(gpu, 'process_creation_time', lambda pid: pid * 10)
    monkeypatch.setattr(sessions_busy, 'busy_reasons', lambda env: list(fake.busy))
    monkeypatch.setattr(sessions_busy, 'free_vram_gb', lambda: fake.vram)
    monkeypatch.setattr(sessions_busy, 'available_ram_gb', lambda: fake.ram)
    monkeypatch.setattr(local_cli, 'SLEEP', fake.sleep)
    monkeypatch.setattr(local_cli, 'MONOTONIC', fake.monotonic)
    return fake


def pi_local(*argv, **env):
    return sessions.main(['pi', 'local', *argv], {**ENV, **env}, NOW)


def program():
    path = local_root(ENV) / 'b1' / 'llama-server.exe'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'MZ')
    return path


def start_file(tmp_path, argv=None):
    path = tmp_path / 'start.json'
    path.write_text(json.dumps(argv or [str(program()), '--api-key-file', '{keyFile}', '--port', '9931']),
                    encoding='utf-8')
    return path


def pi_models_path():
    return sessions_pi_local.PI_AGENT_DIR / sessions_pi_local.PI_MODELS_FILE


def setup_args(tmp_path, name='sinter-local', *extra):
    return ('setup', name, '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
            '--start-file', str(start_file(tmp_path)), *extra)


def nothing_written(name='sinter-local'):
    return (not (state_dir(ENV) / 'models.json').exists() and not pi_models_path().exists()
            and not key_path(ENV, name).exists())


# -- setup ------------------------------------------------------------------------------------------------------------


def test_setup_terminal_only(tmp_path, capsys):
    assert pi_local(*setup_args(tmp_path), CLAUDE_CODE_SESSION_ID='a-session') == 2
    assert capsys.readouterr().out.strip() == sessions_directory.TERMINAL_ONLY
    assert nothing_written()


def test_setup_writes_record_key_and_pi_provider(tmp_path, capsys):
    assert pi_local(*setup_args(tmp_path)) == 0, capsys.readouterr().out
    p = load_models(state_dir(ENV)).local['sinter-local']
    key = key_path(ENV, 'sinter-local')
    assert (p.mode, p.base_url, p.alias, p.key_file) == ('on-demand', URL, 'model-a', str(key))
    assert p.start == (str(program()), '--api-key-file', str(key), '--port', '9931')  # {keyFile} filled in
    assert p.checksum == sessions_pi_local.provider_checksum(p)
    assert len(key.read_text(encoding='utf-8')) == 64  # 32 random bytes, hex
    written = json.loads(pi_models_path().read_text(encoding='utf-8'))['providers']['sinter-local']
    assert written['apiKey'] == '$' + key_env_name('sinter-local') and written['baseUrl'] == URL
    assert key.read_text(encoding='utf-8') not in pi_models_path().read_text(encoding='utf-8')


def test_written_pi_provider_shape(tmp_path):
    pi_file = tmp_path / 'pi.json'
    pi_file.write_text(json.dumps(PI_FIELDS), encoding='utf-8')
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--pi-file', str(pi_file))) == 0
    written = json.loads(pi_models_path().read_text(encoding='utf-8'))['providers']['sinter-local']
    assert written == {**PI_FIELDS, 'baseUrl': URL, 'apiKey': '$PI_LOCAL_KEY_SINTER_LOCAL'}


def test_setup_without_pi_file_writes_the_least_provider(tmp_path):
    assert pi_local(*setup_args(tmp_path)) == 0
    written = json.loads(pi_models_path().read_text(encoding='utf-8'))['providers']['sinter-local']
    assert written == {'api': 'openai-completions', 'authHeader': True,
                       'models': [{'id': 'model-a',
                                   'cost': {'input': 0, 'output': 0, 'cacheRead': 0, 'cacheWrite': 0}}],
                       'baseUrl': URL, 'apiKey': '$PI_LOCAL_KEY_SINTER_LOCAL'}  # Ruling T6-b: cost 0 (spec D4)


@pytest.mark.parametrize('fields', [[1], {**PI_FIELDS, 'baseUrl': 'http://127.0.0.1:1/v1'},
                                    {**PI_FIELDS, 'apiKey': 'secret'}, {**PI_FIELDS, 'models': [{'id': 'other'}]},
                                    {**PI_FIELDS, 'models': 'model-a'},
                                    {**PI_FIELDS, 'models': [{**PI_FIELDS['models'][0], 'cost': {'input': 3}}]}])
def test_setup_refuses_a_bad_pi_file(tmp_path, capsys, fields):
    pi_file = tmp_path / 'pi.json'
    pi_file.write_text(json.dumps(fields), encoding='utf-8')
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--pi-file', str(pi_file))) == 2
    out = capsys.readouterr().out
    assert '--pi-file' in out and 'secret' not in out
    assert nothing_written()


def test_setup_merges_only_own_pi_provider(tmp_path):
    assert pi_local(*setup_args(tmp_path)) == 0  # sinter-local is Sinter's from here on
    path = pi_models_path()
    other = {'baseUrl': 'https://example.com/v1', 'api': 'openai-completions', 'models': [{'id': 'x'}]}
    path.write_text(json.dumps({'providers': {'other': other, 'sinter-local': {'baseUrl': 'old'}}, 'extra': [1, 2]}),
                    encoding='utf-8')
    assert pi_local(*setup_args(tmp_path)) == 0
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['providers']['other'] == other and data['extra'] == [1, 2]
    assert data['providers']['sinter-local']['baseUrl'] == URL
    assert sorted(item.name for item in path.parent.iterdir()) == ['models.json']  # no temp left


def test_setup_refuses_non_file_models_json(tmp_path, capsys):
    pi_models_path().mkdir(parents=True)  # a folder where the file should be
    assert pi_local(*setup_args(tmp_path)) == 2
    assert 'not a regular file' in capsys.readouterr().out
    assert pi_models_path().is_dir() and not (state_dir(ENV) / 'models.json').exists()
    assert not key_path(ENV, 'sinter-local').exists()


def test_setup_refuses_damaged_pi_models_json(tmp_path, capsys):
    pi_models_path().parent.mkdir(parents=True)
    pi_models_path().write_text('{not json', encoding='utf-8')
    assert pi_local(*setup_args(tmp_path)) == 2
    assert pi_models_path().read_text(encoding='utf-8') == '{not json'  # never overwritten
    assert 'cannot be read' in capsys.readouterr().out


def test_setup_key_name_clash_refused(tmp_path, capsys):
    assert pi_local(*setup_args(tmp_path, 'a.b')) == 0
    before = (state_dir(ENV) / 'models.json').read_bytes()
    capsys.readouterr()
    assert pi_local(*setup_args(tmp_path, 'a-b')) == 2  # both PI_LOCAL_KEY_A_B
    assert 'PI_LOCAL_KEY_A_B' in capsys.readouterr().out
    assert (state_dir(ENV) / 'models.json').read_bytes() == before and not key_path(ENV, 'a-b').exists()


@pytest.mark.parametrize('name', ['con', 'NUL', 'aux.json', 'com1', 'lpt9.x', '../escape', 'Upper', 'anthropic'])
def test_setup_checks_the_name_before_any_path(tmp_path, monkeypatch, capsys, name):
    """T2-R1, T2-R2: a provider name is checked first; key_path never sees a bad one (device names, a path, a
    provider Pi workers already know)."""
    monkeypatch.setattr(local_cli, 'key_path', lambda env, provider: pytest.fail('key_path reached'))
    assert pi_local(*setup_args(tmp_path, name)) == 2
    assert capsys.readouterr().out.strip()
    assert not (state_dir(ENV) / 'models.json').exists() and not pi_models_path().exists()


@pytest.mark.parametrize('url', ['http://user:hunter2@127.0.0.1:9931/v1', 'http://user:hun/ter2@127.0.0.1:9931/v1',
                                 'http://10.0.0.2:9931/v1', 'ftp://127.0.0.1/v1'])
def test_setup_refuses_url_without_echoing_userinfo(tmp_path, capsys, url):
    argv = list(setup_args(tmp_path))
    argv[argv.index(URL)] = url
    assert pi_local(*argv) == 2
    out = capsys.readouterr().out
    assert out.strip() and 'hunter2' not in out and 'ter2' not in out
    assert nothing_written()


def test_setup_on_demand_needs_loopback(tmp_path, capsys):
    argv = list(setup_args(tmp_path))
    argv[argv.index(URL)] = 'https://example.com/v1'
    assert pi_local(*argv) == 2
    assert 'loopback' in capsys.readouterr().out and nothing_written()


@pytest.mark.parametrize('argv', [[], ['llama-server', '--port', '1'], ['relative/llama-server'], [''], 'not-a-list'])
def test_setup_start_needs_an_absolute_program(tmp_path, capsys, argv):
    """T2 warning: the server spawns the approved absolute path; nothing is looked up on PATH."""
    path = tmp_path / 'start.json'
    path.write_text(json.dumps(argv), encoding='utf-8')
    assert pi_local('setup', 'sinter-local', '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
                    '--start-file', str(path)) == 2
    assert capsys.readouterr().out.strip() and nothing_written()


def test_setup_start_program_must_exist(tmp_path, capsys):
    missing = str(local_root(ENV) / 'b9' / 'llama-server.exe')
    assert pi_local('setup', 'sinter-local', '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
                    '--start', json.dumps([missing])) == 2
    assert 'b9' in capsys.readouterr().out and nothing_written()


def test_setup_always_on_takes_a_key_file_and_no_start(tmp_path, capsys):
    key_file = tmp_path / 'deployer-key'
    key_file.write_text('deployer-secret\n', encoding='utf-8')
    base = ('setup', 'rack', '--mode', 'always-on', '--alias', 'model-b', '--base-url', 'https://example.com/v1')
    assert pi_local(*base) == 2  # no key file
    assert pi_local(*base, '--key-file', str(key_file), '--start', json.dumps([str(program())])) == 2
    capsys.readouterr()
    assert pi_local(*base, '--key-file', str(key_file)) == 0, capsys.readouterr().out
    p = load_models(state_dir(ENV)).local['rack']
    assert p.mode == 'always-on' and p.start == () and key_path(ENV, 'rack').read_text(encoding='utf-8') == \
        'deployer-secret'
    assert 'deployer-secret' not in capsys.readouterr().out


def test_setup_refuses_while_its_server_is_up(tmp_path, machine, capsys, monkeypatch):
    """OS4: setup changes the start command and key a live server runs with: refused until pi local stop."""
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)  # the fake server takes the test key
    assert pi_local(*setup_args(tmp_path)) == 0
    assert pi_local('start', 'sinter-local') == 0
    before = (state_dir(ENV) / 'models.json').read_bytes(), key_path(ENV, 'sinter-local').read_bytes()
    capsys.readouterr()
    assert pi_local(*setup_args(tmp_path)) == 2
    assert 'pi local stop sinter-local' in capsys.readouterr().out
    assert ((state_dir(ENV) / 'models.json').read_bytes(), key_path(ENV, 'sinter-local').read_bytes()) == before


def test_setup_measure_records_the_load(tmp_path, machine, capsys, monkeypatch):
    spawn = machine.spawn

    def loading(argv, log, pidfile):
        machine.vram, machine.ram = machine.vram - 18.0, machine.ram - 4.5
        return spawn(argv, log, pidfile)

    seam(monkeypatch, 'SPAWN', loading)
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)  # the fake server takes the test key
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 0, capsys.readouterr().out
    p = load_models(state_dir(ENV)).local['sinter-local']
    assert (p.vram_gb, p.ram_gb, p.vram_measurable) == (18.0, 4.5, True)
    assert len(machine.spawned) == 1 and exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_setup_measure_without_vram_reader_says_so(tmp_path, machine, capsys, monkeypatch):
    machine.vram = None
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 0
    p = load_models(state_dir(ENV)).local['sinter-local']
    assert p.vram_gb is None and not p.vram_measurable
    assert 'video memory' in capsys.readouterr().out


@pytest.mark.parametrize('flag, model, drop, recorded, floored', [
    ('-m', 'model.gguf', 0.0, 0.1, True),
    ('--model', 'model.gguf', 0.0, 0.1, True),
    ('-m', 'model.gguf', 18.0, 18.0, False),
    ('-m', 'missing.gguf', 0.0, 0.0, False),
    (None, None, 0.0, 0.0, False),
])
def test_setup_measure_floors_vram_at_the_model_file(tmp_path, machine, capsys, monkeypatch, flag, model, drop,
                                                      recorded, floored):
    """j352 T10 F6: the drop in free video memory under-reads when other programs free theirs during the load: vramGb
    is at least the size of the file -m / --model names (GiB, rounded up to 0.1), said in one line. No -m, or no such
    file: the drop as measured."""
    (tmp_path / 'model.gguf').write_bytes(b'q' * 1000)  # 0.1 GiB rounded up
    spawn = machine.spawn

    def loading(argv, log, pidfile):
        machine.vram -= drop
        return spawn(argv, log, pidfile)

    seam(monkeypatch, 'SPAWN', loading)
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)
    model_args = [flag, str(tmp_path / model)] if flag else []
    argv = [str(program()), *model_args, '--api-key-file', '{keyFile}', '--port', '9931']
    assert pi_local('setup', 'sinter-local', '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
                    '--start-file', str(start_file(tmp_path, argv)), '--measure') == 0
    out = capsys.readouterr().out
    assert load_models(state_dir(ENV)).local['sinter-local'].vram_gb == recorded
    assert ('below its model file' in out) is floored, out


def test_gib_rounded_up():
    gib = 1024 ** 3
    assert [local_cli._gib_rounded_up(size) for size in (1, 18 * gib, 18 * gib + 1, int(17.61 * gib))] == [
        0.1, 18.0, 18.1, 17.7]


# -- start ------------------------------------------------------------------------------------------------------------


def test_start_refused_by_engine_holder_unless_force(tmp_path, machine, capsys):
    """M9 (D2 hand control): a live engine-GPU hold refuses a hand start (exit 75); --force starts over it."""
    p = set_up(provider())
    assert engine_take(tmp_path)[0]
    assert pi_local('start', p.name) == sessions_busy.MACHINE_BUSY
    assert 'GPU held by engine' in capsys.readouterr().out and machine.spawned == [] and not is_up(p)
    assert pi_local('start', p.name, '--force') == 0, capsys.readouterr().out
    assert is_up(p) and record(p)['startedBy'] == 'hand'
    assert [each['kind'] for each in json.loads(gpu.gpu_path(ENV).read_text(encoding='utf-8'))['holders']] == \
        ['engine', 'local']


def test_start_force_is_the_users_terminal(tmp_path, machine, capsys):
    p = set_up(provider())
    assert pi_local('start', p.name, '--force', CLAUDE_CODE_SESSION_ID='a-session') == 2
    assert capsys.readouterr().out.strip() == sessions_directory.TERMINAL_ONLY and machine.spawned == []


def test_start_refuses_a_server_serving_another_model(tmp_path, machine, capsys):
    """D2 step 4, on-demand only: the served model id must be the alias."""
    p = set_up(provider())
    machine.alias = 'model-b'
    assert pi_local('start', p.name) == 2
    assert 'model-b' in capsys.readouterr().out and not is_up(p)


def test_start_refuses_always_on_and_unknown(tmp_path, machine, capsys):
    set_up(provider(mode='always-on', start=()))
    assert pi_local('start', 'sinter-local') == 2
    assert 'not an on-demand provider' in capsys.readouterr().out
    assert pi_local('start', 'nobody') == 2
    assert 'nobody' in capsys.readouterr().out and machine.spawned == []


# -- stop ------------------------------------------------------------------------------------------------------------


def test_stop_ends_live_runs_first(tmp_path, machine, capsys, monkeypatch):
    p = set_up(provider())
    server.acquire(ENV, p, lease(tmp_path), 'run', NOW, lambda root, job: True)
    state = state_dir(ENV)
    write_record(state, 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'running', 'runnerPid': 210,
                                 'runnerStart': 2100, 'view': pid_view()})
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)

    def kill_runner(pid):
        machine.events.append(('runner', pid))
        machine.running.discard((pid, pid * 10))

    monkeypatch.setattr(local_cli, 'KILL_RUNNER', kill_runner)
    assert pi_local('stop', p.name) == 0, capsys.readouterr().out
    assert machine.events == [('runner', 210), ('exit', FIRST_SERVER_PID)]  # the run ended before the server
    ended = json.loads((state / 'runs' / 'j7-1.json').read_text(encoding='utf-8'))
    assert (ended['state'], ended['reason']) == ('failed', local_cli.LOCAL_STOPPED)
    assert not is_up(p)


def test_stop_without_name_stops_every_server(tmp_path, machine, capsys):
    p = set_up(provider())
    assert pi_local('start', p.name) == 0
    assert pi_local('stop') == 0
    assert not is_up(p) and 'sinter-local' in capsys.readouterr().out
    assert pi_local('stop') == 0
    assert 'No local model server is up' in capsys.readouterr().out


def test_stop_not_ours_prints_wake_lines_and_fails(tmp_path, machine, capsys):
    """T4 carry: NotOurs is caught; the waiters it freed get their wake lines; the exit is non-zero."""
    p = set_up(provider())
    server.acquire(ENV, p, lease(tmp_path), 'run', NOW, lambda root, job: True)
    assert not engine_take(tmp_path)[0]  # j9 waits for the GPU
    machine.argv_of[FIRST_SERVER_PID] = ['C:/Windows/notepad.exe', 'notes.txt']
    machine.up = False  # the server went; its port is silent (j681 F2: an answering port keeps the hold)
    assert pi_local('stop', p.name) != 0
    out = capsys.readouterr().out
    assert 'not the server' in out and 'GPU free: ' in out and 'j9' in out
    assert exits(machine) == []


def test_stop_of_nothing_named_refuses(machine, capsys):
    set_up(provider())
    assert pi_local('stop', 'sinter-local') == 2
    assert 'No local model server' in capsys.readouterr().out


# -- status ----------------------------------------------------------------------------------------------------------


def test_status_lines(tmp_path, machine, capsys):
    p = set_up(provider())
    assert pi_local('status') == 0
    out = capsys.readouterr().out
    assert 'sinter-local: on-demand' in out and 'No local model server is up' in out
    assert pi_local('start', p.name) == 0
    capsys.readouterr()
    assert pi_local('status') == 0
    assert 'Local model: sinter-local up, started by hand' in capsys.readouterr().out


def test_status_stops_an_orphan(tmp_path, machine, capsys):
    """D2c: any pi verb stops a run-started server with no live lease."""
    p = set_up(provider())
    server.acquire(ENV, p, lease(tmp_path, pid=250), 'run', NOW, lambda root, job: True)
    machine.running.discard((250, 2500))  # the dispatching pi run died
    assert pi_local('status') == 0
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


# -- fix round 1: setup's Pi file (M2, I2) -----------------------------------------------------------------------------


def test_setup_refuses_a_pi_provider_sinter_did_not_set_up(tmp_path, capsys):
    """M2: a provider of that name in Pi's models.json that is not Sinter's (a hand-written one) is never replaced."""
    path = pi_models_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({'providers': {'sinter-local': {'baseUrl': 'https://example.com/v1', 'apiKey': 'hand-key'}}})
    path.write_text(text, encoding='utf-8')
    assert pi_local(*setup_args(tmp_path)) == 2
    out = capsys.readouterr().out
    assert 'sinter-local' in out and 'hand-key' not in out
    assert path.read_text(encoding='utf-8') == text and not (state_dir(ENV) / 'models.json').exists()
    assert not key_path(ENV, 'sinter-local').exists()


def test_setup_keeps_the_pi_file_mode(tmp_path, monkeypatch):
    """I2: the rewrite passes the old file's mode to the atomic write; a new file gets 0600."""
    modes = []
    real = local_cli._write_atomic
    monkeypatch.setattr(local_cli, '_write_atomic', lambda path, text, mode=None: modes.append(mode) or real(
        path, text, mode=mode))
    assert pi_local(*setup_args(tmp_path)) == 0
    assert pi_local(*setup_args(tmp_path)) == 0
    assert modes == [0o600, stat.S_IMODE(os.lstat(pi_models_path()).st_mode)]


def test_write_atomic_sets_the_mode_before_the_replace(tmp_path, monkeypatch):
    """I2: the temp is made owner-only, then given the wanted mode, then moved over the file."""
    events = []
    real_chmod, real_replace = os.chmod, os.replace
    monkeypatch.setattr(os, 'chmod', lambda path, mode: events.append(('chmod', mode)) or real_chmod(path, mode))
    monkeypatch.setattr(os, 'replace', lambda source, target: events.append(('replace',)) or real_replace(source,
                                                                                                        target))
    path = tmp_path / 'models.json'
    path.write_text('old', encoding='utf-8')
    sessions_pi_state._write_atomic(path, 'new', mode=0o640)
    assert events == [('chmod', 0o640), ('replace',)] and path.read_text(encoding='utf-8') == 'new'
    events.clear()
    sessions_pi_state._write_atomic(path, 'plain')  # other callers: unchanged, no chmod
    assert events == [('replace',)]


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX file modes')
def test_setup_keeps_an_owner_only_pi_file_posix(tmp_path):
    """I2: a 0600 Pi models.json (it may hold another provider's literal key) stays 0600; a new one is 0600."""
    assert pi_local(*setup_args(tmp_path)) == 0
    assert stat.S_IMODE(os.stat(pi_models_path()).st_mode) == 0o600
    os.chmod(pi_models_path(), 0o600)
    assert pi_local(*setup_args(tmp_path)) == 0
    assert stat.S_IMODE(os.stat(pi_models_path()).st_mode) == 0o600


# -- fix round 1: stop (C1, I1, M1) -------------------------------------------------------------------------------------


@pytest.mark.parametrize('name', ['../decoy', 'ABSOLUTE', 'a/b', 'con', 'sinter-local/../../decoy', 'Upper'])
def test_stop_refuses_a_name_that_is_no_provider(tmp_path, machine, capsys, name):
    """C1: `pi local stop NAME` builds no path from a name that is neither a local provider nor a server file:
    nothing outside the servers folder is read, locked or deleted."""
    set_up(provider())
    (local_root(ENV) / 'servers').mkdir(parents=True, exist_ok=True)
    decoys = [local_root(ENV) / 'decoy.json', tmp_path / 'decoy.json']
    for decoy in decoys:
        decoy.write_text('{"keep": true}', encoding='utf-8')
    assert pi_local('stop', str(tmp_path / 'decoy') if name == 'ABSOLUTE' else name) == 2
    assert 'No local provider' in capsys.readouterr().out
    assert all(decoy.read_text(encoding='utf-8') == '{"keep": true}' for decoy in decoys)
    assert not [path for path in tmp_path.rglob('decoy.*') if path.suffix != '.json']  # no .lock, no .pid


@pytest.mark.parametrize('name', ['../x', 'a/b', 'C:/x', 'con', 'aux.json', 'Upper', '', 'a b'])
def test_server_paths_refuse_a_name_that_is_no_provider(name):
    """C1 defence in depth: every server path builder refuses a name outside the provider name pattern."""
    for build in (server_stop.server_json, server_stop._pidfile, server._log):
        with pytest.raises(ValueError):
            build(ENV, name)
    with pytest.raises(ValueError):
        with server.server_lock(ENV, name, NOW, 0.0):
            pass


def test_stray_files_in_the_servers_folder_are_skipped(tmp_path, machine, capsys):
    """Names no provider can have, found in the servers folder, are never turned into paths: skipped."""
    servers = local_root(ENV) / 'servers'
    servers.mkdir(parents=True)
    for stray in ('Notes.json', 'a b.pid', 'x y.json'):
        (servers / stray).write_text('{}', encoding='utf-8')
    assert pi_local('status') == 0
    assert pi_local('stop') == 0
    assert 'No local model server is up' in capsys.readouterr().out
    assert sorted(path.name for path in servers.iterdir()) == ['Notes.json', 'a b.pid', 'x y.json']


def run_on_server(tmp_path, p, dispatcher=SID_A):
    """A Pi run j7-1 on p's server, dispatched by `dispatcher`, its runner pid 210."""
    server.acquire(ENV, p, lease(tmp_path), 'run', NOW, lambda root, job: True)
    write_record(state_dir(ENV), 'j7-1', {'run': 'j7-1', 'job': 'j7', 'state': 'running', 'runnerPid': 210,
                                          'runnerStart': 2100, 'view': pid_view(), 'dispatcher': dispatcher})
    server.update_lease(ENV, p.name, key_of(tmp_path), 'j7-1', 210, 2100, NOW)


def runner_killer(machine, monkeypatch):
    def kill_runner(pid):
        machine.events.append(('runner', pid))
        machine.running.discard((pid, pid * 10))

    monkeypatch.setattr(local_cli, 'KILL_RUNNER', kill_runner)


def session_stop(tmp_path, *argv, sid=SID_B):
    crew(tmp_path)  # the sessions' records: the caller's ids are read from them
    return cli(tmp_path, 'pi', 'local', 'stop', *argv, CLAUDE_CODE_SESSION_ID=sid, CLAUDE_PID='101')


@pytest.mark.parametrize('named', [True, False])
def test_stop_from_a_session_refuses_another_sessions_run(tmp_path, machine, capsys, monkeypatch, named):
    """I1, ruling T5-d: a session never ends another session's run: refused before any kill, exit 2 (bare stop too)."""
    p = set_up(provider())
    run_on_server(tmp_path, p, dispatcher=SID_A)
    runner_killer(machine, monkeypatch)
    capsys.readouterr()
    assert session_stop(tmp_path, *([p.name] if named else []), sid=SID_B) == 2
    out = capsys.readouterr().out
    assert 'j7-1' in out and "only the user's terminal" in out
    assert machine.events == [] and is_up(p)
    assert json.loads((state_dir(ENV) / 'runs' / 'j7-1.json').read_text(encoding='utf-8'))['state'] == 'running'


def test_stop_from_a_session_ends_its_own_run(tmp_path, machine, capsys, monkeypatch):
    """I1: the dispatcher's own session may stop the server its run uses: the run ends first, then the server."""
    p = set_up(provider())
    run_on_server(tmp_path, p, dispatcher=SID_A)
    runner_killer(machine, monkeypatch)
    assert session_stop(tmp_path, p.name, sid=SID_A) == 0, capsys.readouterr().out
    assert machine.events == [('runner', 210), ('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_stop_from_a_session_respects_another_sessions_keep_up(tmp_path, machine, capsys, monkeypatch):
    """I1: another session's keep-up lease refuses a session's stop; the keep-up's own session stops it."""
    monkeypatch.setattr(local_cli, 'job_open', lambda root, job: True)
    p = set_up(provider())
    server.acquire(ENV, p, lease(tmp_path, keep_up=True, session=SID_A), 'run', NOW, lambda root, job: True)
    capsys.readouterr()
    assert session_stop(tmp_path, p.name, sid=SID_B) == 2
    assert 'kept up by' in capsys.readouterr().out and exits(machine) == [] and is_up(p)
    assert session_stop(tmp_path, p.name, sid=SID_A) == 0, capsys.readouterr().out
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_stop_from_a_session_stops_an_idle_server(tmp_path, machine, capsys):
    """I1: a server no live lease uses (started by hand) has no work to lose: any session may stop it."""
    p = set_up(provider())
    assert pi_local('start', p.name) == 0
    assert session_stop(tmp_path, sid=SID_B) == 0, capsys.readouterr().out
    assert not is_up(p)


def test_stop_from_the_terminal_ends_any_run(tmp_path, machine, capsys, monkeypatch):
    """I1: the user's terminal (no session id) stops whatever runs; the run's record ends as the shared forced stop
    writes it (M1: one stamp format with pi stop --force)."""
    p = set_up(provider())
    run_on_server(tmp_path, p, dispatcher=SID_A)
    runner_killer(machine, monkeypatch)
    assert pi_local('stop', p.name) == 0, capsys.readouterr().out
    ended = json.loads((state_dir(ENV) / 'runs' / 'j7-1.json').read_text(encoding='utf-8'))
    assert (ended['state'], ended['reason']) == ('failed', local_cli.LOCAL_STOPPED)
    assert ended['ended'] == NOW.astimezone(timezone.utc).isoformat()
    assert machine.events == [('runner', 210), ('exit', FIRST_SERVER_PID)]


def test_setup_over_a_usd_budget_refused(tmp_path, capsys):
    """I1: setup never leaves a budget the loader refuses (a USD cap on a now local provider): nothing written."""
    state = state_dir(ENV)
    save_models(state, Models({}, {'sinter-local': Budget(5.0, None, None, None, None, 1)}, {}))
    before = (state / 'models.json').read_bytes()
    assert pi_local(*setup_args(tmp_path)) == 2
    assert 'monthlyUsd' in capsys.readouterr().out
    assert (state / 'models.json').read_bytes() == before
    assert not pi_models_path().exists() and not key_path(ENV, 'sinter-local').exists()


def test_setup_again_keeps_the_measure_of_the_same_server(tmp_path, capsys):
    """Final review M5: setup again without --measure keeps vramGb / ramGb while start and baseUrl stay the same; a
    changed start drops them and says the memory check is off."""
    assert pi_local(*setup_args(tmp_path)) == 0
    state = state_dir(ENV)
    models = load_models(state)
    measured = replace(models.local['sinter-local'], vram_gb=18.0, ram_gb=4.5, vram_measurable=True)
    save_models(state, replace(models, local={'sinter-local': measured}))
    capsys.readouterr()
    assert pi_local(*setup_args(tmp_path)) == 0
    p = load_models(state).local['sinter-local']
    assert (p.vram_gb, p.ram_gb, p.vram_measurable) == (18.0, 4.5, True)
    assert 'vramGb' not in capsys.readouterr().out
    changed = start_file(tmp_path, [str(program()), '--api-key-file', '{keyFile}', '--port', '9931', '-c', '8192'])
    assert pi_local('setup', 'sinter-local', '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
                    '--start-file', str(changed)) == 0
    p = load_models(state).local['sinter-local']
    assert (p.vram_gb, p.ram_gb, p.vram_measurable) == (None, None, False)
    assert local_cli.MEASURE_DROPPED.format(name='sinter-local') in capsys.readouterr().out


def test_stop_from_a_session_fails_closed_on_an_unreadable_run_record(tmp_path, machine, capsys, monkeypatch):
    """Ledger T5-N5 (ruling T5-d): a run record that cannot be read now names no dispatcher, so even the dispatcher's
    own session is refused; nothing killed."""
    p = set_up(provider())
    run_on_server(tmp_path, p, dispatcher=SID_A)
    runner_killer(machine, monkeypatch)

    def unreadable(state, run):
        raise OSError('a scanner holds it')

    monkeypatch.setattr(server, 'read_run', unreadable)
    capsys.readouterr()
    assert session_stop(tmp_path, p.name, sid=SID_A) == 2
    assert "only the user's terminal" in capsys.readouterr().out and machine.events == [] and is_up(p)


def test_stop_from_a_session_reads_a_starting_lease_by_its_session(tmp_path, machine, capsys, monkeypatch):
    """Ledger T5-N5 (ruling T5-d): a lease with no run id yet (its pi run still starting) belongs to the lease's
    session: another session is refused, that session may stop it."""
    p = set_up(provider())
    server.acquire(ENV, p, lease(tmp_path, session=SID_A), 'run', NOW, lambda root, job: True)
    runner_killer(machine, monkeypatch)
    capsys.readouterr()
    assert session_stop(tmp_path, p.name, sid=SID_B) == 2
    assert 'starting for j7' in capsys.readouterr().out and is_up(p)
    assert session_stop(tmp_path, p.name, sid=SID_A) == 0, capsys.readouterr().out
    assert exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


# -- setup's chat template (j359) -------------------------------------------------------------------------------------


def template_setup(tmp_path, model, *flags):
    argv = [str(program()), '--api-key-file', '{keyFile}', '--jinja', '-m', str(model), '--port', '9931', *flags]
    return ('setup', 'sinter-local', '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
            '--start-file', str(start_file(tmp_path, argv)))


def stored_start():
    return load_models(state_dir(ENV)).local['sinter-local'].start


def test_setup_writes_the_fixed_template_and_appends_its_flag(tmp_path, capsys):
    path = template_path(ENV, 'sinter-local')
    assert pi_local(*template_setup(tmp_path, model_with_template(tmp_path))) == 0, capsys.readouterr().out
    assert path.read_text(encoding='utf-8') == later_system_fixed(QWEN_LIKE)
    p = load_models(state_dir(ENV)).local['sinter-local']
    assert p.start[-2:] == ('--chat-template-file', os.path.abspath(path)) and '--jinja' in p.start
    assert p.checksum == sessions_pi_local.provider_checksum(p)
    assert local_cli.TEMPLATE_WRITTEN.format(path=os.path.abspath(path)) in capsys.readouterr().out


def test_setup_without_jinja_keeps_the_start(tmp_path, capsys):
    argv = [str(program()), '--api-key-file', '{keyFile}', '-m', str(model_with_template(tmp_path)), '--port', '9931']
    assert pi_local('setup', 'sinter-local', '--mode', 'on-demand', '--alias', 'model-a', '--base-url', URL,
                    '--start-file', str(start_file(tmp_path, argv))) == 0
    assert '--chat-template-file' not in stored_start() and not template_path(ENV, 'sinter-local').exists()
    assert 'Chat template' not in capsys.readouterr().out


@pytest.mark.parametrize('flags', [('--chat-template-file', 'C:/mine.jinja'), ('--chat-template=chatml',)])
def test_setup_with_a_template_flag_keeps_the_start(tmp_path, flags):
    assert pi_local(*template_setup(tmp_path, model_with_template(tmp_path), *flags)) == 0
    assert stored_start()[-len(flags):] == flags and stored_start().count('--chat-template-file') <= 1
    assert not template_path(ENV, 'sinter-local').exists()


def test_setup_with_a_template_without_the_raise_keeps_the_start(tmp_path):
    model = model_with_template(tmp_path, "{{- '<|im_start|>' + message.role }}")
    assert pi_local(*template_setup(tmp_path, model)) == 0
    assert '--chat-template-file' not in stored_start() and not template_path(ENV, 'sinter-local').exists()


def test_setup_refused_when_the_template_cannot_be_written(tmp_path, capsys):
    blocker = template_path(ENV, 'sinter-local').parent
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text('a file where the folder goes', encoding='utf-8')
    assert pi_local(*template_setup(tmp_path, model_with_template(tmp_path))) == 2
    assert 'cannot be written' in capsys.readouterr().out
    assert nothing_written()


def test_setup_that_fails_to_save_puts_the_template_back(tmp_path, capsys, monkeypatch):
    """j359 review I1: a write after the template's failing (here the key) leaves the earlier template file as it was."""
    path = template_path(ENV, 'sinter-local')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('the template an earlier setup wrote', encoding='utf-8')

    def unwritable(key, secret):
        raise OSError('the disk is full')

    monkeypatch.setattr(local_cli, 'write_key', unwritable)
    with pytest.raises(OSError):
        pi_local(*template_setup(tmp_path, model_with_template(tmp_path)))
    assert path.read_text(encoding='utf-8') == 'the template an earlier setup wrote'
    assert 'Chat template:' not in capsys.readouterr().out


# -- j423: setup and measure reload models.json under models.lock -----------------------------------------------------

FLASH = {'entries': [{'name': 'flash', 'model': 'google/gemini-flash', 'thinking': 'low', 'tiers': [], 'atOnce': 1,
                      'projects': ['C:/Dev/Acme'], 'notes': ''}], 'budgets': {}}


def _add_flash():
    state = state_dir(ENV)
    models = load_models(state)
    added = sessions_pi_state.models_from(FLASH).entries
    save_models(state, replace(models, entries={**models.entries, **added}))


def test_setup_keeps_an_entry_added_while_it_runs(tmp_path, monkeypatch):
    real = local_cli._write_template

    def meanwhile(template):
        _add_flash()
        return real(template)

    monkeypatch.setattr(local_cli, '_write_template', meanwhile)
    assert pi_local(*setup_args(tmp_path)) == 0
    models = load_models(state_dir(ENV))
    assert 'flash' in models.entries and 'sinter-local' in models.local


def test_measure_keeps_an_entry_added_during_the_measure(tmp_path, machine, capsys, monkeypatch):
    spawn = machine.spawn

    def loading(argv, log, pidfile):
        _add_flash()
        return spawn(argv, log, pidfile)

    seam(monkeypatch, 'SPAWN', loading)
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 0, capsys.readouterr().out
    models = load_models(state_dir(ENV))
    assert 'flash' in models.entries and models.local['sinter-local'].vram_measurable


def test_setup_and_measure_save_under_the_models_lock(tmp_path, machine, capsys, monkeypatch):
    real, held = local_cli.save_models, []

    def saving(state, models):
        held.append((state / 'models.lock').exists())
        real(state, models)

    monkeypatch.setattr(local_cli, 'save_models', saving)
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 0, capsys.readouterr().out
    assert held == [True, True]


def test_measure_never_saves_over_a_record_changed_meanwhile(tmp_path, machine, capsys, monkeypatch):
    """Review M2: another setup rewrites the provider's record while it measures: that record stays, not measured."""
    reads, state = [], state_dir(ENV)

    def free_vram():
        reads.append(1)
        if len(reads) == 2:  # after the load: the record changes under the measure
            models = load_models(state)
            changed = replace(models.local['sinter-local'], alias='model-b')
            save_models(state, replace(models, local={'sinter-local': changed}))
        return machine.vram

    monkeypatch.setattr(sessions_busy, 'free_vram_gb', free_vram)
    monkeypatch.setattr(server, 'required_key', lambda p, env: KEY)
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 2
    assert 'changed while measuring' in capsys.readouterr().out
    p = load_models(state).local['sinter-local']
    assert (p.alias, p.vram_gb, p.vram_measurable) == ('model-b', None, False)
