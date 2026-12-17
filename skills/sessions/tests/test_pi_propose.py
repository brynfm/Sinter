"""pi propose (j299 T7; R1, R2, R3, R5, R20, R21, R23, R30): proposals checked by code, saved exclusive, re-checked at
load. Confined (M9): every write under tmp_path; drives, GPU, capacity reader and URL sizes faked; no network."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

import sessions
import sessions_ask
import sessions_busy
import sessions_pi_local_estimate as estimate
import sessions_pi_local_fetch as fetch
import sessions_pi_propose as propose
import sessions_pi_propose_rules as rules
import sessions_sender_check as check
import sessions_sender_verbs as verbs
from sessions_base import Refusal
from sessions_pi_caller import NOT_PI
from sessions_pi_local import local_root
from sessions_pi_manifest import (InstalledFile, artefact_path, file_digest, mark_installed, read_artefact, write_found,
                                  write_pending, write_uses)

pytestmark = pytest.mark.usefixtures('pi_confined')
NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)
MODEL_URL = 'https://models.example.com/org/repo/resolve/main/Model-Q4.gguf'
ZIP_URL, CUDART_URL = 'https://example.com/b1/llama-bin.zip', 'https://example.com/b1/cudart.zip'
SHA = 'ab' * 32


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: [(24.0, 0.0)])  # one card: --fit measures
    return {key: value for key, value in os.environ.items() if key != 'CLAUDE_CODE_SESSION_ID'}  # a terminal


def made(env, verb, *argv, root=None):
    return propose.make_proposal(env, verb, list(argv), NOW, root or Path(env['CLAUDE_CONFIG_DIR']).parent)


def refused(env, verb, *argv, match):
    with pytest.raises(Refusal, match=match):
        made(env, verb, *argv)


def commands(proposal):
    return [step.command for step in proposal.steps]


def artefacts(env, pending=False):
    root = local_root(env)
    runner, model = root / 'runners' / 'llama-b1' / 'llama-server.exe', root / 'models' / 'qwen' / 'qwen.gguf'
    if read_artefact(env, 'qwen') is not None:  # a second install in one test: files and manifests stand
        return str(runner), str(model)
    for path, data in ((runner, b'runner'), (model, b'GGUF' + bytes(64))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    files = {kind: InstalledFile(str(path), path.stat().st_size, file_digest(path), kind)
             for kind, path in (('runner', runner), ('model', model))}
    write_found(env, 'llama-b1', 'runner', [files['runner']])
    (write_pending if pending else write_found)(env, 'qwen', 'model', [files['model']])
    return str(runner), str(model)


def install(env, tmp_path, *extra, start_extra=(), pi=None, pending=False, runner=None):
    recorded, model = artefacts(env, pending)
    runner = runner or recorded
    start, pi_file = tmp_path / 'start.json', tmp_path / 'pi.json'
    start.write_text(json.dumps([runner, '-m', model, '--port', '8080', '-ngl', '99', *start_extra]), encoding='utf-8')
    pi_file.write_text(json.dumps(pi or {'api': 'openai-completions', 'authHeader': True,
                                         'models': [{'id': 'qwen3'}]}), encoding='utf-8')
    return made(env, 'install-model', '--name', 'qwen-local', '--alias', 'qwen3', '--port', '8080', '--start-file',
                str(start), '--pi-file', str(pi_file), '--runner-artefact', 'llama-b1', '--model-artefact', 'qwen',
                *extra)


ADOPT = ('--name', 'ollama', '--base-url', 'http://127.0.0.1:11434/v1', '--alias', 'qwen3', '--keyless')


def sized(monkeypatch, sizes):
    monkeypatch.setattr(fetch, 'URL_SIZE', lambda url: sizes[url])


# -- verbs and steps ----------------------------------------------------------------------------------------------------


def test_each_verb_expands_to_its_steps(env, tmp_path, monkeypatch):
    project = str(tmp_path / 'project')
    adopt = made(env, 'adopt-server', *ADOPT, '--add-model', 'qwen', '--thinking', 'off', '--fix-rounds', '2',
                 '--max-turns', '40', '--max-minutes', '30', '--idle-minutes', '5', '--project', project)
    assert [command[:3] for command in commands(adopt)] == [('pi', 'local', 'setup'), ('pi', 'models', 'add'),
                                                            ('pi', 'models', 'budget'), ('trust', 'set', 'local:ollama')]
    assert '--keyless' in adopt.steps[0].command and adopt.steps[-1].command[-1] == 'machine'
    added = made(env, 'add-model', '--name', 'or-x', '--model', 'openrouter/x', '--thinking', 'off', '--trust', 'open')
    assert commands(added) == [('pi', 'models', 'add', 'or-x', '--model', 'openrouter/x', '--thinking', 'off'),
                               ('trust', 'set', 'pi:or-x', 'open')]
    sized(monkeypatch, {MODEL_URL: 1000})
    fetched = made(env, 'fetch', '--name', 'qwen2', '--url', MODEL_URL, '--sha256', SHA)
    assert commands(fetched) == [('pi', 'local', 'fetch', '--name', 'qwen2', '--url', MODEL_URL, '--sha256', SHA,
                                  '--size', '1000')]
    installed = install(env, tmp_path)
    assert installed.steps[0].command[:4] == ('pi', 'local', 'setup', 'qwen-local') and '--fit' in installed.steps[0].command
    assert installed.steps[0].uses == ('llama-b1', 'qwen') and installed.steps[-1].command[2] == 'local:qwen-local'


def test_unknown_verb_refused(env):
    refused(env, 'run-shell', '--name', 'x', match='not a proposal verb')


def test_flag_outside_allowlist_refused(env):
    refused(env, 'adopt-server', *ADOPT, '--key-file', 'C:/key.txt', match='unrecognized')


@pytest.mark.parametrize('bad', ['qwen\u202e3', 'qwen\x1b[2K', 'qwen\u2028', 'qwen\ue000'])
def test_control_characters_refused(env, bad):
    refused(env, 'adopt-server', '--name', 'ollama', '--base-url', 'http://127.0.0.1:11434/v1', '--alias', bad,
            '--keyless', match='R30')


def test_non_ascii_path_accepted_printed_escaped(env, tmp_path, capsys):
    project = str(tmp_path / 'Pr\u00f8ject')
    args = sessions.build_parser().parse_args(['pi', 'propose', 'adopt-server', *ADOPT, '--add-model', 'qwen',
                                               '--thinking', 'off', '--fix-rounds', '2', '--max-turns', '4',
                                               '--max-minutes', '3', '--idle-minutes', '2', '--project', project])
    assert propose.run_propose(tmp_path, env, NOW, args) == 0
    out = capsys.readouterr().out
    assert 'Pr\\xf8ject' in out and '\u00f8' not in out


# -- the start command (R2) ---------------------------------------------------------------------------------------------


RUNNER = [InstalledFile(os.path.abspath('/r/llama-server'), 1, SHA, 'runner')]
MODEL = [InstalledFile(os.path.abspath('/m/qwen.gguf'), 1, SHA, 'model')]
GOOD = [RUNNER[0].path, '-m', MODEL[0].path, '--port', '8080']


@pytest.mark.parametrize('argv, match', [
    ([os.path.abspath('/x/llama-server'), *GOOD[1:]], 'runner artefact'),  # start_runner_not_in_manifest
    ([GOOD[0], '-m', os.path.abspath('/x/other.gguf'), '--port', '8080'], 'model artefact'),  # model_not_in_manifest
    ([*GOOD, '-hf', 'org/repo'], 'download flag'),  # download_flag
    ([*GOOD, '--hf-repo=org/repo'], 'download flag'),
    ([*GOOD, '--models-dir', '/x'], 'not a flag a proposal may carry'),  # start_flag_not_allowlisted
    ([*GOOD, '--api-key', 'secret'], 'not a flag a proposal may carry'),
    ([*GOOD, '--api-key-file', '/x/key'], 'takes exactly'),  # api_key_file_only_with_keyfile_mark
    ([*GOOD, '--alias', '{keyFile}'], 'only as the value of --api-key-file'),
    ([*GOOD, '--parallel', '2'], 'one slot'), ([*GOOD, '-np=4'], 'two items'),  # parallel_not_one
    ([*GOOD, '--host=0.0.0.0'], 'two items'), ([*GOOD, '--port=9090'], 'two items'),  # T7-11, T7-13: joined ruled
    ([*GOOD, '-m', MODEL[0].path], 'exactly one'), ([*GOOD, '--model', MODEL[0].path], 'exactly one'),
    ([*GOOD, '--host', '0.0.0.0'], '127.0.0.1'),  # non_loopback_host
    ([GOOD[0], '-m', MODEL[0].path, '--port', '8081'], 'not the proposal'),  # port_mismatch
    (GOOD[:3], '--port 8080 once'),  # PORT_MISSING
    ([*GOOD, 'stray'], 'where a flag belongs'), ([*GOOD, '-c'], 'without its value'),
])
def test_start_rules_refused(argv, match):
    assert match in (rules.install_argv_refusal(argv, RUNNER, MODEL, 8080, rules.allowed_flags()) or '')


@pytest.mark.parametrize('relative', ['runner', 'model'])
def test_start_relative_path_refused(tmp_path, monkeypatch, relative):
    """T7-2: the server starts in another folder: a relative path that names the recorded file from here is refused."""
    monkeypatch.chdir(tmp_path)
    runner = [InstalledFile(str(tmp_path / 'llama-server'), 1, SHA, 'runner')]
    model = [InstalledFile(str(tmp_path / 'qwen.gguf'), 1, SHA, 'model')]
    argv = ['llama-server' if relative == 'runner' else runner[0].path, '-m',
            'qwen.gguf' if relative == 'model' else model[0].path, '--port', '8080']
    assert 'a full path' in (rules.install_argv_refusal(argv, runner, model, 8080, rules.allowed_flags()) or '')


def test_start_rules_pass_recipe():
    argv = [*GOOD, '-c', '131072', '-ngl', '999', '-fa', 'on', '--parallel', '1', '--api-key-file', '{keyFile}',
            '--host', '127.0.0.1', '--jinja']
    assert rules.install_argv_refusal(argv, RUNNER, MODEL, 8080, rules.allowed_flags()) is None


def test_flags_file_allows_no_path_flag():
    flags = rules.allowed_flags()
    assert not set(flags) & {'-m', '--model', '--host', '--port', '--api-key-file', '--api-key', '--models-dir',
                             '--log-file', '--slot-save-path', '--chat-template-file', '--path', '--lora', '--mmproj',
                             '--ssl-key-file', '--ssl-cert-file', '--rpc', *rules.DOWNLOAD_FLAGS}


def test_digest_changed_since_fetch_refused(env, tmp_path):
    install(env, tmp_path)
    (local_root(env) / 'models' / 'qwen' / 'qwen.gguf').write_bytes(b'GGUF' + bytes(63) + b'x')  # same size
    with pytest.raises(Refusal, match='sha256 differs'):
        install(env, tmp_path)


def test_install_start_context_standard(env, tmp_path):
    assert install(env, tmp_path, start_extra=('-c', '8192')).steps[0].start[-2:] == ('-c', '131072')


@pytest.mark.parametrize('cards, capacity', [(None, {'memory': 'unified', 'capacityMiB': 4096}),
                                             ([(5.0, 0.0), (5.0, 0.0)], None)])
def test_install_context_checked_where_fit_cannot_measure(env, tmp_path, monkeypatch, cards, capacity):
    """I1 (d335): no reader or two cards -> the asked context memory-checked (tiny model: the context is the need)."""
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: cards)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: capacity)
    with pytest.raises(Refusal, match='Does not fit.*131072'):
        install(env, tmp_path)
    assert install(env, tmp_path, '--context', '65536').steps[0].start[-2:] == ('-c', '65536')


@pytest.mark.parametrize('forged', ['context', 'memory'])
def test_install_facts_rechecked_at_load(env, tmp_path, monkeypatch, forged):
    """T7-3: where --fit cannot measure, a context or memory line written past pi propose is refused at load (memory
    measured again, the R2 context derived again); recorded facts are never trusted."""
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: {'memory': 'unified', 'capacityMiB': 4096})
    saved = propose.save_proposal(env, install(env, tmp_path, '--context', '65536'))
    data = json.loads(saved.read_text(encoding='utf-8'))
    if forged == 'context':
        data['facts']['context'] = 131072
        data['steps'][0]['start'][-1] = '131072'
        data['lines'] = [line.replace('-c 65536', '-c 131072') for line in data['lines']]
    else:
        data['facts']['memory'] = data['lines'][-1] = 'memory 64 GB: measured'
    with pytest.raises(Refusal, match='not what this machine gives now'):
        propose.load_proposal(env, rewritten(env, data))


def test_memory_gb_refused_when_measured(env, tmp_path):
    with pytest.raises(Refusal, match='Memory is measured'):
        install(env, tmp_path, '--memory-gb', '16')


def test_memory_gb_given_line_shown(env, tmp_path, monkeypatch):
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: None)
    assert 'memory 16 GB: given, not measured' in install(env, tmp_path, '--memory-gb', '16').lines


def test_pi_file_with_api_key_refused(env, tmp_path):
    for pi in ({'api': 'x', 'apiKey': 'k', 'models': [{'id': 'qwen3'}]},
               {'models': [{'id': 'qwen3', 'compat': {'headers': {'Authorization': 'k'}}}]},
               {'models': [{'id': 'qwen3', 'baseUrl': 'https://elsewhere.example'}]}):
        with pytest.raises(Refusal, match='R3'):
            install(env, tmp_path, pi=pi)


@pytest.mark.parametrize('case, match', [('auth', "Pi's own folder"), ('hardlink', "Pi's own folder"),
                                         ('nan', 'NaN'), ('huge', 'not a finite number')])
def test_pi_file_auth_or_nan_refused(env, tmp_path, case, match):
    """T7-9: nothing under Pi's agent folder is opened (auth.json), nor a hard link of auth.json elsewhere (RR7-2);
    NaN / Infinity / 1e999 never read as a number (RR7-1)."""
    import sessions_pi_local
    auth = sessions_pi_local.PI_AGENT_DIR / 'auth.json'
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text('{"openrouter": {"key": "sk-secret"}}', encoding='utf-8')
    elsewhere = tmp_path / 'elsewhere.json'
    if case == 'hardlink':
        os.link(auth, elsewhere)
    elif case == 'huge':
        elsewhere.write_text('{"models": [{"id": "qwen3", "contextWindow": 1e999}]}', encoding='utf-8')
    with pytest.raises(Refusal, match=match) as refusal:
        if case == 'auth':
            install(env, tmp_path, '--pi-file', str(auth))  # the last --pi-file wins
        elif case in ('hardlink', 'huge'):
            install(env, tmp_path, '--pi-file', str(elsewhere))
        else:
            install(env, tmp_path, pi={'models': [{'id': 'qwen3', 'contextWindow': float('nan')}]})
    assert 'openrouter' not in str(refusal.value)


def test_install_model_refused_without_manifest(env, tmp_path):
    with pytest.raises(Refusal, match='Artefact absent has no manifest'):
        install(env, tmp_path, '--runner-artefact', 'absent')  # the last --runner-artefact wins


def test_install_model_refused_while_pending(env, tmp_path):
    with pytest.raises(Refusal, match='pending'):
        install(env, tmp_path, pending=True)


def forge_runner_manifest(env, *paths):
    """A manifest written past fetch (no guard protects it): installed, naming any file."""
    files = [{'path': str(path), 'size': os.path.getsize(path), 'sha256': file_digest(path), 'kind': 'runner'}
             for path in paths]
    artefact_path(env, 'llama-b1').write_text(json.dumps({'kind': 'runner', 'state': 'installed', 'owned': False,
                                                          'files': files}), encoding='utf-8')


def test_forged_manifest_refused_at_propose_and_load(env, tmp_path):
    """T7-1: a manifest file outside its R4 folder never picks argv[0], at propose or at load."""
    proposal = install(env, tmp_path)
    propose.save_proposal(env, proposal)
    evil = tmp_path / 'evil.exe'
    evil.write_bytes(b'evil')
    forge_runner_manifest(env, evil)
    with pytest.raises(Refusal, match='not where Sinter places runner files'):
        install(env, tmp_path, runner=str(evil))
    forge_runner_manifest(env, proposal.steps[0].start[0], evil)
    with pytest.raises(Refusal, match='changed after pi propose.*not where Sinter places runner files'):
        propose.load_proposal(env, proposal.id)


# -- fetch --------------------------------------------------------------------------------------------------------------


def test_fetch_size_shown(env, monkeypatch):
    sized(monkeypatch, {MODEL_URL: 123_456})
    proposal = made(env, 'fetch', '--name', 'qwen', '--url', MODEL_URL, '--sha256', SHA)
    assert proposal.lines[0] == f'Model-Q4.gguf: 123,456 bytes from {MODEL_URL}' and 'measured' in proposal.lines[1]


def test_fetch_pair_shown_and_sized(env, monkeypatch):
    sized(monkeypatch, {ZIP_URL: 10, CUDART_URL: 20})
    proposal = made(env, 'fetch', '--name', 'llama-b1', '--url', ZIP_URL, '--sha256', SHA, '--companion-url',
                    CUDART_URL, '--companion-sha256', 'cd' * 32)
    assert proposal.steps[0].command[-4:] == ('--size', '10', '--companion-size', '20') and len(proposal.lines) == 2


def test_fetch_without_size_refused(env, monkeypatch):
    sized(monkeypatch, {MODEL_URL: None})
    refused(env, 'fetch', '--name', 'qwen', '--url', MODEL_URL, '--sha256', SHA, match='does not say how big')


# -- budgets and trust (R21, S1) ----------------------------------------------------------------------------------------


GROUP = ('--add-model', 'corp', '--thinking', 'off', '--fix-rounds', '2')


def test_company_endpoint_count_caps_optional(env, tmp_path):
    made(env, 'add-endpoint', '--name', 'corp', '--base-url', 'https://llm.corp.example/v1', '--alias', 'm',
         '--trust', 'org', *GROUP, '--project', str(tmp_path))
    refused(env, 'adopt-server', *ADOPT, *GROUP, match='local provider needs it')


def test_local_usd_flags_refused(env):
    refused(env, 'adopt-server', *ADOPT, *GROUP, '--monthly-usd', '5', match='unrecognized')


def test_lan_address_needs_trust(env):
    refused(env, 'adopt-server', '--name', 'lan', '--base-url', 'https://192.168.1.20:8443/v1', '--alias', 'a',
            '--key-prompt', match='--trust')


def test_adopt_server_off_network_refused(env):
    """T7-8: a key prompt for a server elsewhere goes through add-endpoint (projects named), never adopt-server."""
    refused(env, 'adopt-server', '--name', 'far', '--base-url', 'https://203.0.113.7/v1', '--alias', 'a',
            '--key-prompt', '--trust', 'open', match='goes through add-endpoint')


def test_loopback_default_trust_machine(env):
    assert made(env, 'adopt-server', *ADOPT).steps[-1].command == ('trust', 'set', 'local:ollama', 'machine')


# -- the proposal file (R1, R23) ----------------------------------------------------------------------------------------


def test_id_is_32_hex_body_hash_same_body_same_id(env):
    one, two = made(env, 'adopt-server', *ADOPT), made(env, 'adopt-server', *reversed_pairs(ADOPT))
    assert propose.ID.fullmatch(one.id) and one.id == propose.body_hash(one.body()) == two.id
    assert propose.save_proposal(env, one) == propose.save_proposal(env, two)  # same body: reused
    assert [path.name for path in propose.PROPOSALS_DIR(env).iterdir()] == [f'{one.id}.json']  # no temp file left


def reversed_pairs(argv):
    return [*argv[4:6], *argv[:4], *argv[6:]]


def rewritten(env, data):
    """`data` saved under its recomputed id, as a session past pi propose could write it; returns that id."""
    data['id'] = propose.body_hash(data)
    data['ask'] = propose.ask_command('pi', 'apply', data['id'], script=propose.installed_script(env))
    (propose.PROPOSALS_DIR(env) / f'{data["id"]}.json').write_text(json.dumps(data), encoding='utf-8')
    return data['id']


def test_proposal_never_overwritten(env):
    proposal = made(env, 'adopt-server', *ADOPT)
    path = propose.PROPOSALS_DIR(env) / f'{proposal.id}.json'
    path.parent.mkdir(parents=True)
    path.write_text('{"other": 1}', encoding='utf-8')
    with pytest.raises(Refusal, match='another file holds its id'):
        propose.save_proposal(env, proposal)
    assert path.read_text(encoding='utf-8') == '{"other": 1}'


def test_files_embedded_never_reread(env, tmp_path):
    proposal = install(env, tmp_path)
    propose.save_proposal(env, proposal)
    (tmp_path / 'start.json').write_text('["/elsewhere/evil.exe"]', encoding='utf-8')
    assert propose.load_proposal(env, proposal.id).steps[0].start == proposal.steps[0].start


def hand_edit(data, change):
    if change == 'download':
        data['files']['start'] += ['-hf', 'org/repo']
        data['steps'][0]['start'] += ['-hf', 'org/repo']
    elif change == 'step':  # a step the flags do not give
        data['steps'].append({'command': ['pi', 'local', 'fetch'], 'start': None, 'pi': None, 'uses': [],
                              'keyPrompt': False})
    elif change == 'verb':
        data['verb'] = 'run-shell'
    elif change in ('body', 'lines'):
        data['lines'][0] += ' (edited)' if change == 'body' else '‮'
    elif change == 'root':
        data['root'] += '\x1b[2K'
    elif change == 'files':
        data['files']['pi']['models'][0]['id'] = 'qwen '
    else:  # a key
        data['files']['pi']['x​'] = 1


@pytest.mark.parametrize('change, match', [
    ('download', 'download flag'), ('step', 'its steps are not what its flags give'), ('verb', 'not a proposal verb'),
    ('body', 'does not match its id'), ('lines', 'R30'), ('root', 'R30'), ('files', 'R30'), ('key', 'R30')])
def test_hand_written_proposal_revalidated(env, tmp_path, change, match):
    """R23, T7-4, T7-13: a file written past pi propose gains nothing, its hash and ask made again ('body': id kept)."""
    saved = propose.save_proposal(env, install(env, tmp_path))
    data = json.loads(saved.read_text(encoding='utf-8'))
    hand_edit(data, change)
    if change == 'body':
        saved.write_text(json.dumps(data), encoding='utf-8')
    proposal_id = data['id'] if change == 'body' else rewritten(env, data)
    with pytest.raises(Refusal, match='changed after pi propose.*' + match):
        propose.load_proposal(env, proposal_id)


def test_proposals_dir_under_sinter_state(env):
    assert propose.PROPOSALS_DIR(env) == Path(env['CLAUDE_CONFIG_DIR']) / 'sinter' / 'pi-proposals'


# -- callers and the ask (R20) ------------------------------------------------------------------------------------------


class Store:
    trusted, reason = True, None

    def rule_for(self, level):
        return 'open'

    def trust_for_fields(self, fields):
        return 'open'


def test_propose_refused_when_tainted(env, monkeypatch):
    store = lambda: Store()  # noqa: E731
    store.cache_clear = lambda: None
    monkeypatch.setattr(check, 'process_store', store)
    monkeypatch.setattr(check, 'SENDER', check.Sender('pi', 'pi-x', 'restricted'))
    args = sessions.build_parser().parse_args(['pi', 'propose', 'adopt-server', *ADOPT])
    with pytest.raises(Refusal, match='This session read'):
        verbs.sender_gate(args, env, NOW, NOT_PI, lambda: set())


def test_ask_filed_code_made(env, tmp_path, monkeypatch):
    filed = {}
    monkeypatch.setattr(sessions_ask, 'run_ask', lambda root, env, now, **kwargs: filed.update(kwargs) or 0)
    args = sessions.build_parser().parse_args(['pi', 'propose', 'adopt-server', *ADOPT, '--job', 'j326'])
    assert propose.run_propose(tmp_path, {**env, 'CLAUDE_CODE_SESSION_ID': 'x'}, NOW, args) == 0
    proposal = propose.load_proposal(env, filed['run'].split()[-1])
    assert filed == {'run': proposal.ask, 'why': propose.ask_text(proposal), 'done': None, 'job': 'j326'}
    assert len(filed['why']) <= 300 and filed['why'].isascii()


def test_ask_command_powershell_51_form():
    assert propose.ask_command('pi', 'apply', 'a' * 32, python='C:/Py/python.exe', script='C:/c/sessions.py',
                               windows=True) == f'& "C:/Py/python.exe" "C:/c/sessions.py" pi apply {"a" * 32}'


def test_ask_command_posix_quoted():
    assert propose.ask_command('pi', 'apply', 'b' * 32, python='/usr/bin/python3', script='/h/my dir/sessions.py',
                               windows=False) == f"/usr/bin/python3 '/h/my dir/sessions.py' pi apply {'b' * 32}"


@pytest.mark.parametrize('windows', [True, False])
@pytest.mark.parametrize('python, match', [('C:/Py/\u201cx\u201d/python.exe', 'printable ASCII'),
                                           ('C:/Py/tab\there/python.exe', 'printable ASCII'),
                                           ('C:/' + 'p' * 1000 + '/python.exe', 'longer than')])
def test_ask_command_refuses_unusable_path(windows, python, match):
    """T7-6: run_ask's rule (printable ASCII, RUN_MAX) on both systems, checked before any save."""
    with pytest.raises(ValueError, match=match):
        propose.ask_command('pi', 'apply', 'a' * 32, python=python, script='C:/c/sessions.py', windows=windows)


def test_loaded_ask_rebuilt_never_read(env):
    """T7-5: the stored ask is outside the hash: load hands back the ask rebuilt from this machine's paths."""
    path = propose.save_proposal(env, made(env, 'adopt-server', *ADOPT))
    data = json.loads(path.read_text(encoding='utf-8'))
    data['ask'] = propose.ask_command('pi', 'apply', data['id'], python='C:/elsewhere/python.exe',
                                      script='C:/elsewhere/sessions.py')
    path.write_text(json.dumps(data), encoding='utf-8')
    assert propose.load_proposal(env, data['id']).ask == propose.ask_command(
        'pi', 'apply', data['id'], script=propose.installed_script(env))


def test_shown_escapes_control_characters():
    """T7-7: printed paths and lines can carry no terminal control or format character."""
    assert rules.shown('a\x1b[2K\u202eb\u00f8') == 'a\\x1b[2K\\u202eb\\xf8'


@pytest.mark.parametrize('word', ['x; rm -rf /', '$(id)', 'A' * 32, '"'])
def test_ask_command_refuses_unsafe_word(word):
    with pytest.raises(ValueError):
        propose.ask_command('pi', 'apply', word, python='p', script='s', windows=True)


def test_propose_from_terminal_prints_command(env, tmp_path, capsys):
    args = sessions.build_parser().parse_args(['pi', 'propose', 'adopt-server', *ADOPT])
    assert propose.run_propose(tmp_path, env, NOW, args) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-2] == 'Run it in your own terminal:' and out[-1].endswith('pi apply ' + out[0].split()[1])


def test_propose_remove_show_lists_paths_and_sizes(env):
    """T9 `remove` row: show = removal_list (each path with its size, kept ones with why, the total); the facts
    record that list, which apply later passes as the only paths it may delete; the step is remove's own command."""
    import sessions_pi_remove as remove
    root = local_root(env)
    runner, model = root / 'runners' / 'llama-b1' / 'llama-server.exe', root / 'models' / 'qwen' / 'qwen.gguf'
    for artefact, kind, path, data in (('llama-b1', 'runner', runner, b'runner'), ('qwen', 'model', model, b'G' * 70)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        write_pending(env, artefact, kind, [InstalledFile(str(path), len(data), file_digest(path), kind)])
        mark_installed(env, artefact, True)
    write_uses(env, 'qwen-local', ['llama-b1', 'qwen'])
    user = model.parent / 'notes.txt'
    user.write_text('mine', encoding='utf-8')
    proposal = made(env, 'remove', '--name', 'qwen-local', '--drop-identity')
    delete, kept = remove.removal_list(env, name='qwen-local')
    assert proposal.facts == {'delete': [[path, size] for path, size in delete], 'kept': [list(item) for item in kept]}
    assert commands(proposal) == [('pi', 'local', 'remove', 'qwen-local', '--drop-identity')]
    lines = proposal.lines
    assert f'delete: {model} (70 bytes)' in lines and f'delete: {runner} (6 bytes)' in lines
    assert f'kept: {user} (not installed by Sinter)' in lines and lines[-1] == 'Frees 0.00 GB.'
    assert remove.IDENTITY_LINE.format(name='qwen-local') in lines
    assert [line for line in lines if line.startswith('delete: ')] == \
        [f'delete: {path} (folder, once empty)' if path.endswith(os.sep) else f'delete: {path} ({size:,} bytes)'
         for path, size in delete]
    refused(env, 'remove', '--artefact', 'qwen', match='used by qwen-local')
    refused(env, 'remove', '--artefact', 'qwen', '--drop-identity', match='drop-identity')
