"""sessions_pi_local_cli (j272 Task 5): pi local setup, start, stop, status. Fake server, process table, VRAM and RAM
from test_pi_server's Machine; temp roots only: {pi_state}, <localRoot> and Pi's agent folder (PI_AGENT_DIR seam and
PI_CODING_AGENT_DIR) are temp folders. Never the real ~/.pi, never a real server or download."""
import json

import pytest

import sessions
import sessions_busy
import sessions_directory
import sessions_gpu as gpu
import sessions_pi_local
import sessions_pi_local_cli as local_cli
import sessions_pi_server as server
import sessions_pi_state
from helpers import NOW
from sessions_land_state import pid_view
from sessions_pi_local import key_env_name, key_path, local_root
from sessions_pi_state import load_models, state_dir, write_record
from test_pi_server import (ENV, FIRST_SERVER_PID, KEY, Machine, engine_take, exits, is_up, key_of, lease, provider,
                            record, seam, set_up)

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
    assert written == {'api': 'openai-completions', 'authHeader': True, 'models': [{'id': 'model-a'}],
                       'baseUrl': URL, 'apiKey': '$PI_LOCAL_KEY_SINTER_LOCAL'}


@pytest.mark.parametrize('fields', [[1], {**PI_FIELDS, 'baseUrl': 'http://127.0.0.1:1/v1'},
                                    {**PI_FIELDS, 'apiKey': 'secret'}, {**PI_FIELDS, 'models': [{'id': 'other'}]},
                                    {**PI_FIELDS, 'models': 'model-a'}])
def test_setup_refuses_a_bad_pi_file(tmp_path, capsys, fields):
    pi_file = tmp_path / 'pi.json'
    pi_file.write_text(json.dumps(fields), encoding='utf-8')
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--pi-file', str(pi_file))) == 2
    out = capsys.readouterr().out
    assert '--pi-file' in out and 'secret' not in out
    assert nothing_written()


def test_setup_merges_only_own_pi_provider(tmp_path):
    path = pi_models_path()
    path.parent.mkdir(parents=True, exist_ok=True)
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
    monkeypatch.setattr(server, 'read_key', lambda p, env: KEY)  # the fake server takes the test key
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
    monkeypatch.setattr(server, 'read_key', lambda p, env: KEY)  # the fake server takes the test key
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 0, capsys.readouterr().out
    p = load_models(state_dir(ENV)).local['sinter-local']
    assert (p.vram_gb, p.ram_gb, p.vram_measurable) == (18.0, 4.5, True)
    assert len(machine.spawned) == 1 and exits(machine) == [('exit', FIRST_SERVER_PID)] and not is_up(p)


def test_setup_measure_without_vram_reader_says_so(tmp_path, machine, capsys, monkeypatch):
    machine.vram = None
    monkeypatch.setattr(server, 'read_key', lambda p, env: KEY)
    assert pi_local(*setup_args(tmp_path, 'sinter-local', '--measure')) == 0
    p = load_models(state_dir(ENV)).local['sinter-local']
    assert p.vram_gb is None and not p.vram_measurable
    assert 'video memory' in capsys.readouterr().out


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
