"""j277 Task 15: the private-run guard (spec S6, P11): in a private run the worker's file tools reach its own run folder
(read, write) and the real path of the private file (read-only), each read judged by the level function against the
run's trust. In-process `judge`, a fake StoreView, temp folders only (the conftest points the store at the temp folder
and stops the level walk there)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import outside_hook_privacy as privacy
import sessions_pi_private as private_cli
import sessions_pi_private_runner as private_runner
import sessions_pi_runner as runner
from outside_hook_privacy import Floor, NoTrustedStore
from test_pi_guard import NODE, UNAVAILABLE, shim_answer

GUARD_FILE = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'guard_pi.py'
RUN = 'j7-1'
MARKS = (('data', 'own'), ('data/clients', 'restricted'), ('other', 'own'))
TRUST_WORDS = ('open', 'org', 'machine')


@pytest.fixture(scope='module')
def guard() -> ModuleType:
    spec = importlib.util.spec_from_file_location('guard_pi_private', GUARD_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConfirmingStore:
    """A fake trusted store: every written mark confirmed at its level (S2), rules own -> org, else machine."""
    trusted = True
    reason = None

    def __init__(self) -> None:
        self.rules = {'own': 'org', 'personal': 'machine', 'restricted': 'machine'}

    def trust_for_fields(self, fields):
        return 'org'

    def rule_for(self, level):
        return self.rules[level]

    def floor_for_root(self, root):
        if not (Path(root) / privacy.CONFIG).is_file():
            return None
        return Floor({mark.pattern: mark.level for mark in privacy.marks_at(Path(root))})


@pytest.fixture
def rig(tmp_path: Path) -> SimpleNamespace:
    """<state>/private/<run>/ (the run folder), a sibling run folder, the run's agent dir; a project with marks
    `data` own, `data/clients` restricted, `other` own; a folder under no mark."""
    state = tmp_path / 'pistate'
    folder = state / 'private' / RUN
    folder.mkdir(parents=True)
    (folder / 'brief.md').write_text('task\n', encoding='utf-8')
    sibling = state / 'private' / 'j7-2'
    sibling.mkdir()
    (sibling / 'secret.txt').write_text('another run\n', encoding='utf-8')
    agent = state / 'private' / f'{RUN}.agent'
    agent.mkdir()
    (agent / 'models.json').write_text('{}\n', encoding='utf-8')
    runs = state / 'runs'
    runs.mkdir()
    brief = runs / f'{RUN}.brief.md'
    brief.write_text('task\n', encoding='utf-8')
    project = tmp_path / 'proj'
    (project / '.claude').mkdir(parents=True)
    (project / '.claude' / 'privacy.json').write_text(json.dumps(
        {'private': [{'path': pattern, 'level': level} for pattern, level in MARKS]}), encoding='utf-8')
    for name in ('data/people.csv', 'data/sub/x.csv', 'data/clients/c.csv', 'other/o.csv'):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text('name\nA\n', encoding='utf-8')
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (elsewhere / 's.txt').write_text('secret\n', encoding='utf-8')
    return SimpleNamespace(tmp=tmp_path, state=state, folder=folder, sibling=sibling, agent=agent, brief=brief,
                           project=project, data=project / 'data', elsewhere=elsewhere)


def ask(guard: ModuleType, rig: SimpleNamespace, tool: str, source: Path, trust: str = 'machine', store=None,
        clone: Path | None = None, **tool_input: object) -> tuple:
    run = guard.PrivateRun(str(rig.folder), str(source), trust)
    return guard.judge({'toolName': tool, 'input': tool_input}, str(clone or rig.folder), str(rig.brief),
                       private=run, store=store)


def real(path: Path | str) -> str:
    return os.path.realpath(path)


def assert_allowed(answer: tuple, path: Path | str) -> None:
    assert answer == (None, real(path)), answer


def assert_denied(answer: tuple) -> str:
    reason, path = answer
    assert path is None and isinstance(reason, str) and reason, answer
    assert not reason.startswith(UNAVAILABLE), reason  # a judged deny, not a broken guard
    return reason


def link_folder(link: Path, target: Path) -> None:
    """A folder link: a symlink where allowed, else (win32) a junction; neither -> skip."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if sys.platform == 'win32':
        made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True, check=False)
        if made.returncode == 0:
            return
    pytest.skip('this machine makes no folder link')


# --- the spec S6 cases ---


def test_read_outside_path_refused(guard, rig):
    source = rig.data / 'people.csv'
    assert_allowed(ask(guard, rig, 'read', source, path=str(source)), source)
    for outside in (rig.elsewhere / 's.txt', rig.data / 'sub' / 'x.csv', rig.project / 'other' / 'o.csv'):
        assert_denied(ask(guard, rig, 'read', source, path=str(outside)))
    assert_denied(ask(guard, rig, 'read', source, path='../../../elsewhere/s.txt'))
    assert_denied(ask(guard, rig, 'grep', source, pattern='A', path=str(rig.elsewhere)))


def test_sibling_run_folder_refused(guard, rig):
    secret = rig.sibling / 'secret.txt'
    for source in (rig.data, rig.tmp):  # the second private path covers the whole state folder
        assert_denied(ask(guard, rig, 'read', source, path=str(secret)))
        assert_denied(ask(guard, rig, 'read', source, path='../j7-2/secret.txt'))
        assert_denied(ask(guard, rig, 'ls', source, path='..'))
        assert_denied(ask(guard, rig, 'grep', source, pattern='run', path=str(rig.state / 'private')))
    for tool, extra in (('grep', {'pattern': 'run'}), ('find', {'pattern': '*.txt'}), ('ls', {})):
        for above in (rig.state, rig.tmp):  # a search from above the private folder would reach every run in it
            assert_denied(ask(guard, rig, tool, rig.tmp, path=str(above), **extra))


def test_worker_write_to_agent_dir_refused(guard, rig):
    """P11: the agent dir (the gated model file) sits beside the run folder: Pi writes it itself, outside the tool
    calls the guard sees; the worker's tools never reach it, even when the private path covers it."""
    models = rig.agent / 'models.json'
    for source in (rig.data, rig.tmp):
        for raw in (str(models), f'../{RUN}.agent/models.json', f'../{RUN}.agent/auth.json'):
            assert_denied(ask(guard, rig, 'write', source, path=raw, content='{}'))
            assert_denied(ask(guard, rig, 'edit', source, path=raw, edits=[]))
        assert_denied(ask(guard, rig, 'read', source, path=str(models)))


def test_other_mark_above_trust_refused(guard, rig):
    store = ConfirmingStore()
    people, clients = rig.data / 'people.csv', rig.data / 'clients' / 'c.csv'
    assert_allowed(ask(guard, rig, 'read', rig.data, 'org', store, path=str(people)), people)
    for answer in (ask(guard, rig, 'read', rig.data, 'org', store, path=str(clients)),
                   ask(guard, rig, 'grep', rig.data, 'org', store, pattern='A', path=str(rig.data / 'clients')),
                   ask(guard, rig, 'grep', rig.data, 'org', store, pattern='A', path=str(rig.data))):
        reason = assert_denied(answer)
        assert not any(word in reason.split() for word in TRUST_WORDS), reason  # block text holds no trust value
    assert_allowed(ask(guard, rig, 'read', rig.data, 'machine', store, path=str(clients)), clients)


def test_s4_machine_trust_reads_inside_path_allowed(guard, rig):
    """No store (S4: the conftest's store folder is absent), trust machine: every mark counts restricted, which a
    machine-trusted run may read inside its path; a mark outside the path stays refused."""
    for inside in (rig.data / 'people.csv', rig.data / 'sub' / 'x.csv', rig.data / 'clients' / 'c.csv'):
        assert_allowed(ask(guard, rig, 'read', rig.data, path=str(inside)), inside)
    assert_allowed(ask(guard, rig, 'grep', rig.data, pattern='A', path=str(rig.data)), rig.data)
    assert_denied(ask(guard, rig, 'read', rig.data, path=str(rig.project / 'other' / 'o.csv')))


def test_own_run_folder_allowed(guard, rig):
    """The run's own folder is not `restricted` to its own worker: read and write there at any trust."""
    store = ConfirmingStore()
    for trust in TRUST_WORDS:
        assert_allowed(ask(guard, rig, 'write', rig.data, trust, store, path='schema.json', content='{}'),
                       rig.folder / 'schema.json')
        assert_allowed(ask(guard, rig, 'write', rig.data, trust, store, path='out/result.csv', content='x'),
                       rig.folder / 'out' / 'result.csv')
        assert_allowed(ask(guard, rig, 'read', rig.data, trust, store, path='brief.md'), rig.folder / 'brief.md')
        assert_allowed(ask(guard, rig, 'ls', rig.data, trust, store), rig.folder)


def test_write_to_source_refused(guard, rig):
    source = rig.data / 'people.csv'
    for root in (source, rig.data):
        assert_denied(ask(guard, rig, 'write', root, path=str(source), content='x'))
        assert_denied(ask(guard, rig, 'edit', root, path=str(source), edits=[]))
        assert_denied(ask(guard, rig, 'write', root, path=str(rig.data / 'new.csv'), content='x'))
    assert source.read_text(encoding='utf-8') == 'name\nA\n'


# --- fail closed ---


def test_unknown_trust_refused(guard, rig):
    assert_denied(ask(guard, rig, 'read', rig.data, 'everyone', path=str(rig.data / 'people.csv')))


def test_unjudged_store_refuses_a_private_read(guard, rig):
    store = NoTrustedStore('unjudged')
    assert_denied(ask(guard, rig, 'read', rig.data, 'machine', store, path=str(rig.data / 'people.csv')))
    assert_allowed(ask(guard, rig, 'write', rig.data, 'machine', store, path='schema.json', content='{}'),
                   rig.folder / 'schema.json')


def test_working_folder_other_than_the_run_folder_refused(guard, rig):
    assert_denied(ask(guard, rig, 'read', rig.data, clone=rig.sibling, path='secret.txt'))


def test_link_out_of_the_roots_refused(guard, rig):
    link_folder(rig.folder / 'away', rig.elsewhere)
    assert_denied(ask(guard, rig, 'read', rig.data, path='away/s.txt'))
    assert_denied(ask(guard, rig, 'write', rig.data, path='away/new.txt', content='x'))
    link_folder(rig.folder / 'next', rig.sibling)
    assert_denied(ask(guard, rig, 'read', rig.data, path='next/secret.txt'))


def test_link_into_the_source_judged_as_the_source(guard, rig):
    link_folder(rig.folder / 'in', rig.data)
    store = ConfirmingStore()
    assert_allowed(ask(guard, rig, 'read', rig.data, 'org', store, path='in/people.csv'), rig.data / 'people.csv')
    assert_denied(ask(guard, rig, 'read', rig.data, 'org', store, path='in/clients/c.csv'))
    assert_denied(ask(guard, rig, 'write', rig.data, 'org', store, path='in/new.csv', content='x'))


def test_clone_runs_unchanged_without_private(guard, rig):
    """No --private: the clone root alone, as before (test_pi_guard holds the full set)."""
    answer = guard.judge({'toolName': 'read', 'input': {'path': 'brief.md'}}, str(rig.folder), str(rig.brief))
    assert answer == (None, real(rig.folder / 'brief.md'))
    assert_denied(guard.judge({'toolName': 'read', 'input': {'path': str(rig.data / 'people.csv')}},
                              str(rig.folder), str(rig.brief)))


# --- main: --private FILE ---


def write_private_config(rig: SimpleNamespace, **changes: object) -> Path:
    config = {'runFolder': str(rig.folder), 'source': str(rig.data), 'trust': 'machine', 'agentDir': str(rig.agent),
              'modelSha256': '0' * 64, 'want': 'headers', 'out': str(rig.tmp / 'handed'), 'resultDir': None, **changes}
    path = rig.state / 'runs' / f'{RUN}.private.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    return path


def run_main(guard, rig, capsys, private: Path | str, path: str) -> dict:
    argv = ['--clone', str(rig.folder), '--brief', str(rig.brief), '--private', str(private)]
    assert guard.main(json.dumps({'toolName': 'read', 'input': {'path': path}}), argv) == 0
    return json.loads(capsys.readouterr().out)


def test_main_reads_the_private_config(guard, rig, capsys):
    config = write_private_config(rig)
    people = str(rig.data / 'people.csv')
    assert run_main(guard, rig, capsys, config, people) == {'block': False, 'path': real(people)}
    answer = run_main(guard, rig, capsys, config, str(rig.elsewhere / 's.txt'))
    assert answer['block'] is True and not answer['reason'].startswith(UNAVAILABLE)


@pytest.mark.parametrize('case', ['missing', 'junk', 'list', 'no-source', 'relative', 'unknown-trust'])
def test_main_fails_closed_on_a_bad_private_config(guard, rig, capsys, case):
    if case == 'missing':
        config: Path | str = rig.state / 'runs' / 'none.private.json'
    elif case == 'junk':
        config = rig.state / 'runs' / 'junk.private.json'
        config.write_text('{not json', encoding='utf-8')
    elif case == 'list':
        config = rig.state / 'runs' / 'list.private.json'
        config.write_text('[]', encoding='utf-8')
    else:
        changes = {'no-source': {'source': None}, 'relative': {'source': 'data'},
                   'unknown-trust': {'trust': 'everyone'}}[case]
        config = write_private_config(rig, **changes)
    answer = run_main(guard, rig, capsys, config, str(rig.data / 'people.csv'))
    assert answer['block'] is True and answer['reason'].startswith(UNAVAILABLE), answer


def test_main_refuses_a_private_flag_without_a_file(guard, rig, capsys):
    argv = ['--clone', str(rig.folder), '--brief', str(rig.brief), '--private']
    assert guard.main(json.dumps({'toolName': 'read', 'input': {'path': 'brief.md'}}), argv) == 0
    assert json.loads(capsys.readouterr().out)['reason'].startswith(UNAVAILABLE)


# --- the runner side: the guard config names the private config ---


def test_guard_config_names_the_private_config_outside_the_run_folder(rig):
    config = private_cli.config_path(rig.state, RUN)
    path = runner.write_guard_config(rig.state, RUN, sys.executable, rig.folder, rig.brief, config)
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['private'] == str(config) and data['clone'] == str(rig.folder)
    without = json.loads(runner.write_guard_config(rig.state, RUN, sys.executable, rig.folder, rig.brief)
                         .read_text(encoding='utf-8'))
    assert 'private' not in without
    with pytest.raises(ValueError):
        runner.write_guard_config(rig.state, RUN, sys.executable, rig.folder, rig.brief, rig.folder / 'p.json')


def test_private_runner_passes_its_private_config(rig):
    assert private_runner.PrivateRunner(rig.state, RUN).guard_private_file() == private_cli.config_path(rig.state, RUN)
    assert runner._Runner(rig.state, RUN).guard_private_file() is None


# --- the shim passes --private (node strips the TypeScript types) ---

ECHO_GUARD = 'import json, sys\nprint(json.dumps({"block": True, "reason": json.dumps(sys.argv[1:])}))\n'


@pytest.mark.skipif(NODE is None, reason='no node on PATH')
def test_the_shim_passes_private_when_present(tmp_path):
    echo = tmp_path / 'echo_guard.py'
    echo.write_text(ECHO_GUARD, encoding='utf-8')
    config = {'python': sys.executable, 'guard': str(echo), 'clone': str(tmp_path / 'clone'),
              'brief': str(tmp_path / 'brief.md')}
    plain = json.loads(shim_answer(tmp_path, config)['reason'])
    assert plain == ['--clone', config['clone'], '--brief', config['brief']]
    private = str(tmp_path / 'runs' / f'{RUN}.private.json')
    passed = json.loads(shim_answer(tmp_path, {**config, 'private': private})['reason'])
    assert passed == ['--clone', config['clone'], '--brief', config['brief'], '--private', private]
    for bad in ('runs/x.private.json', None, 7):
        assert shim_answer(tmp_path, {**config, 'private': bad}) == {'block': True, 'reason': f'{UNAVAILABLE}: config'}


# --- fix round 1 (review C1, I1, M1) ---


def keep_case(guard, monkeypatch):
    """darwin: POSIX realpath keeps the given case while the volume folds it; settle stubbed to keep case here."""
    monkeypatch.setattr(guard, '_settle', lambda path, windows: os.path.abspath(path))
    monkeypatch.setattr(guard.path_rules, 'settle', lambda path, windows: os.path.abspath(path))


def ask_on(guard, rig, platform, tool, source, **tool_input):
    run = guard.PrivateRun(str(rig.folder), str(source), 'machine')
    return guard.judge({'toolName': tool, 'input': tool_input}, str(rig.folder), str(rig.brief), platform,
                       private=run, store=NoTrustedStore('absent'))


def test_darwin_case_variants_of_the_private_folder_refused(guard, rig, monkeypatch):
    keep_case(guard, monkeypatch)
    agent = rig.state / 'Private' / f'{RUN}.agent'
    for raw in (str(rig.state / 'PRIVATE' / 'j7-2' / 'secret.txt'), str(agent / 'models.json')):
        assert_denied(ask_on(guard, rig, 'darwin', 'read', rig.tmp, path=raw))
    assert_denied(ask_on(guard, rig, 'darwin', 'write', rig.tmp, path=str(agent / 'auth.json'), content='{}'))
    assert_denied(ask_on(guard, rig, 'darwin', 'grep', rig.tmp, pattern='x', path=str(rig.tmp / 'PISTATE')))


def test_alias_of_the_private_folder_refused_by_identity(guard, rig, monkeypatch):
    """G1 N1: a path whose text never matches the private folder (a link alias kept as written, no case folding) but
    names the same folder: only the identity step of _under refuses it (review C1)."""
    keep_case(guard, monkeypatch)
    alias = rig.tmp / 'alias'
    link_folder(alias, rig.state / 'private')
    # text: no match
    assert guard.path_rules.names_below(str(alias / 'j7-2'), str(rig.state / 'private'), False) is None
    reason = assert_denied(ask_on(guard, rig, 'linux', 'read', rig.tmp, path=str(alias / 'j7-2' / 'secret.txt')))
    assert "another private run's files" in reason
    assert_denied(ask_on(guard, rig, 'linux', 'write', rig.tmp, path=str(alias / f'{RUN}.agent' / 'auth.json'),
                         content='{}'))


def test_strict_search_over_an_unlistable_folder_refused(guard, rig, monkeypatch):
    """G1 N2: a search under a mark walks strictly: a folder below it that cannot be listed refuses the search (never
    counted `restricted`, which machine trust would pass)."""
    store = ConfirmingStore()
    assert_allowed(ask(guard, rig, 'grep', rig.data, 'machine', store, pattern='A', path=str(rig.data)), rig.data)
    unlistable, scandir = os.path.normcase(real(rig.data / 'sub')), os.scandir

    def refusing(path='.'):
        if os.path.normcase(os.path.realpath(path)) == unlistable:
            raise PermissionError('denied')
        return scandir(path)
    monkeypatch.setattr(os, 'scandir', refusing)
    reason = assert_denied(ask(guard, rig, 'grep', rig.data, 'machine', store, pattern='A', path=str(rig.data)))
    assert 'cannot be listed' in reason


def test_search_over_a_git_entry_refused(guard, rig):
    (rig.data / 'sub' / '.git').mkdir()
    (rig.data / 'sub' / '.git' / 'config').write_text('[remote]\n', encoding='utf-8')
    store = ConfirmingStore()
    for tool, extra in (('grep', {'pattern': 'A'}), ('find', {'pattern': '*.csv'}), ('ls', {})):
        assert_denied(ask(guard, rig, tool, rig.data, 'machine', store, path=str(rig.data), **extra))
    (rig.project / 'other' / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')  # a worktree's .git file
    assert_denied(ask(guard, rig, 'grep', rig.project, 'machine', store, pattern='A', path=str(rig.project / 'other')))
    clients = rig.data / 'clients'
    assert_allowed(ask(guard, rig, 'grep', rig.data, 'machine', store, pattern='A', path=str(clients)), clients)


def test_search_over_an_unmarked_file_refused_as_its_read(guard, rig):
    nested = rig.project / 'nested'
    (nested / '.claude').mkdir(parents=True)
    (nested / '.claude' / 'privacy.json').write_text(json.dumps({'private': [{'path': 'docs', 'level': 'own'}]}),
                                                     encoding='utf-8')
    (nested / 'docs').mkdir()
    (nested / 'docs' / 'd.txt').write_text('d\n', encoding='utf-8')
    (nested / 'notes.txt').write_text('n\n', encoding='utf-8')
    store = ConfirmingStore()
    assert_allowed(ask(guard, rig, 'read', nested, 'org', store, path=str(nested / 'docs' / 'd.txt')), nested / 'docs' / 'd.txt')
    assert_denied(ask(guard, rig, 'read', nested, 'org', store, path=str(nested / 'notes.txt')))
    assert_denied(ask(guard, rig, 'grep', nested, 'org', store, pattern='n', path=str(nested)))
    assert_allowed(ask(guard, rig, 'grep', nested, 'org', store, pattern='d', path=str(nested / 'docs')), nested / 'docs')
