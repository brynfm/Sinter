"""graph.py seams: the Graphify boundary (env, arguments), freshness, worktrees, retries. In-process, stub child."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

GRAPH_DIR = Path(__file__).resolve().parents[1] / 'skill' / 'graph'
sys.path.insert(0, str(GRAPH_DIR))

import graph  # noqa: E402
import graph_fresh  # noqa: E402
import graph_run  # noqa: E402

NL = chr(10)
REAL_COMMAND = graph_run.graphify_command
STUB = '''
import json, os, sys
from pathlib import Path
LOG = Path({log!r})
CONTROL = Path({control!r})
argv = sys.argv[1:]
with LOG.open('a', encoding='utf-8') as out:
    out.write(json.dumps({{'argv': argv, 'cwd': os.getcwd(), 'env': dict(os.environ)}}) + chr(10))
if argv[0] == 'update':
    if (CONTROL / 'fail-update').exists():
        print('boom', file=sys.stderr)
        sys.exit(1)
    (Path(argv[1]) / 'graphify-out' / 'graph.json').write_text('{{"nodes": []}}', encoding='utf-8')
    sys.exit(0)
if (CONTROL / 'crash').exists():
    print('Traceback (most recent call last):' + chr(10) + '  File x' + chr(10) + 'OSError: ' + repr(os.getcwd()),
          file=sys.stderr)
    sys.exit(2)
graph = Path(argv[argv.index('--graph') + 1])
if not graph.exists():
    print('error: graph file not found: ' + str(graph), file=sys.stderr)
    sys.exit(1)
answer = CONTROL / 'answer.txt'
print(answer.read_text(encoding='utf-8') if answer.exists() else 'a.py:1  target')
'''
LEAKY_ENV = {'ANTHROPIC_API_KEY': 'k', 'AWS_PROFILE': 'p', 'OLLAMA_HOST': 'h', 'AZURE_OPENAI_ENDPOINT': 'e',
             'GRAPHIFY_BACKEND': 'claude-cli'}


def git(cwd, *args):
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                    *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A main repo with a set-up graph, a stub Graphify, <state> in tmp; git config isolated from the user's."""
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES', str(tmp_path))
    monkeypatch.setenv(graph_run.STATE_ENV, str(tmp_path / 'state'))
    control = tmp_path / 'control'
    control.mkdir()
    log = tmp_path / 'calls.jsonl'
    stub = tmp_path / 'stub.py'
    stub.write_text(STUB.format(log=str(log), control=str(control)), encoding='utf-8')
    monkeypatch.setattr(graph_run, 'graphify_command', lambda state: [sys.executable, str(stub)])
    sleeps = []
    monkeypatch.setattr(graph_run, 'sleep', sleeps.append)
    main = tmp_path / 'main'
    main.mkdir()
    git(main, 'init', '-q', '-b', 'main')
    (main / 'a.py').write_text('def target():' + NL + '    pass' + NL, encoding='utf-8')
    (main / 'b.py').write_text('def other():' + NL + '    pass' + NL, encoding='utf-8')
    git(main, 'add', '.')
    git(main, 'commit', '-q', '-m', 'one')
    (main / '.git' / 'info' / 'exclude').write_text('graphify-out/' + NL + '.graphifyignore' + NL, encoding='utf-8')
    old = time.time() - 1000
    for name in ('a.py', 'b.py'):
        os.utime(main / name, (old, old))
    (main / 'graphify-out').mkdir()
    (main / 'graphify-out' / 'graph.json').write_text('{"nodes": []}', encoding='utf-8')
    graph_fresh.write_stamp(main, graph_fresh.make_stamp(main, '0.0.test'))
    state = tmp_path / 'state'
    state.mkdir()
    (state / 'roots.json').write_text(json.dumps({'roots': [str(main.resolve())]}), encoding='utf-8')
    install = state / graph_run.pinned_version()
    install.mkdir()
    (install / graph_run.INSTALL_MARKER).write_text(graph_run.lock_digest(), encoding='utf-8')
    monkeypatch.chdir(main)

    class World:
        pass
    w = World()
    w.tmp, w.main, w.control, w.log, w.sleeps, w.state = tmp_path, main, control, log, sleeps, tmp_path / 'state'
    w.calls = lambda: [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()] if log.exists() else []
    return w


def run(capsys, *argv):
    code = graph.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def subs(world):
    return [call['argv'][0] for call in world.calls()]


def add_worktree(world, monkeypatch):
    worktree = world.tmp / 'wt'
    git(world.main, 'worktree', 'add', '-q', '-b', 'branch', str(worktree))
    monkeypatch.chdir(worktree)
    return worktree


def test_child_env_is_the_allowlist_only():
    environ = {'PATH': 'p', 'SYSTEMROOT': 's', 'HOME': 'h', 'OPENAI_API_KEY': 'x', **LEAKY_ENV}
    env = graph_run.child_env(environ)
    assert env == {'PATH': 'p', 'SYSTEMROOT': 's', 'HOME': 'h', **graph_run.FORCED_ENV}
    assert env['NoDefaultCurrentDirectoryInExePath'] == '1'


def test_child_process_sees_no_model_keys_or_backend(world, capsys, monkeypatch):
    for name, value in LEAKY_ENV.items():
        monkeypatch.setenv(name, value)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'a.py:1  target' in out
    env = {name.upper(): value for name, value in world.calls()[0]['env'].items()}
    forced = {name.upper(): value for name, value in graph_run.FORCED_ENV.items()}
    assert set(env) <= set(graph_run.ALLOWED_ENV) | set(forced)
    assert not [name for name in env if name.endswith('_API_KEY') or name.startswith(('AWS_', 'OLLAMA_', 'AZURE_'))]
    assert {name: env[name] for name in forced} == forced
    assert env['NODEFAULTCURRENTDIRECTORYINEXEPATH'] == '1'


def test_programs_planted_in_the_repository_never_run(world, capsys, monkeypatch):
    marker = world.tmp / 'planted-ran'
    (world.main / 'graphify.py').write_text(f'open({str(marker)!r}, "w").close()' + NL, encoding='utf-8')
    git_name = 'git.exe' if os.name == 'nt' else 'git'
    (world.main / git_name).write_text('not a program', encoding='utf-8')
    (world.main / git_name).chmod(0o755)
    monkeypatch.setenv('PATH', os.pathsep.join(['', '.', str(world.main), os.environ['PATH']]))
    monkeypatch.setattr(graph_run, 'graphify_command', REAL_COMMAND)
    monkeypatch.setattr(graph_run, 'venv_python', lambda venv: Path(sys.executable))
    _code, out, _err = run(capsys, 'def', 'target')
    assert 'unavailable' not in out and not marker.exists()
    env, command = graph_run.child_env(os.environ), REAL_COMMAND(world.state)
    graph_run.run_child(command, world.main, env, 60)  # -P holds even with the repository as cwd
    assert not marker.exists()
    graph_run.run_child([part for part in command if part != '-P'], world.main, env, 60)
    assert marker.exists()  # control: the planted module is reachable without -P


@pytest.mark.parametrize('argv', [
    ['def', 'x', '--backend', 'claude-cli'], ['def', 'x', '--model', 'x'], ['def', 'x', '--postgres', 'x'],
    ['def', 'x', '--out', 'd'], ['def', 'x', '--graph', 'g'], ['def', 'https://x'], ['importers', 'C:/x'],
    ['outline', '../x'], ['extract', '.'], ['hook', 'install'], ['install'], ['query', 'x'],
    ['callees', 'x', '--depth', '2'], ['callers', 'x', '--depth', 'many'], ['callers', 'x', '--depth', chr(178)], ['update', '.'],
])
def test_refused_arguments_exit_2_without_running_graphify(world, capsys, argv):
    code, _out, err = run(capsys, *argv)
    assert code == 2 and 'refused' in err
    assert world.calls() == []


def test_fresh_graph_answers_without_update_and_logs_no_arguments(world, capsys):
    code, out, _err = run(capsys, 'callers', 'target', '--depth', '2')
    assert code == 0 and 'a.py:1  target' in out and 'older' not in out
    call = world.calls()[0]
    assert call['argv'] == ['callers', 'target', '--depth', '2', '--graph', str(world.main / 'graphify-out' / 'graph.json')]
    entry = json.loads((world.state / 'lookups.jsonl').read_text(encoding='utf-8'))
    assert set(entry) == {'time', 'project', 'sub', 'ms', 'bytes', 'refreshed', 'outcome'}
    assert entry['project'] == 'main' and entry['sub'] == 'callers' and entry['outcome'] == 'answered'
    assert 'target' not in json.dumps(entry)


def test_stale_change_holding_the_name_updates_first(world, capsys):
    before = graph_fresh.read_stamp(world.main)
    with (world.main / 'a.py').open('a', encoding='utf-8') as out:
        out.write('# edited' + NL)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'refreshing the code graph' in out and 'older' not in out
    assert subs(world) == ['update', 'def']
    assert world.calls()[0]['argv'] == ['update', str(world.main), '--no-cluster']
    after = graph_fresh.read_stamp(world.main)
    assert after['time'] > before['time'] and after['porcelain_digest'] != before['porcelain_digest']


def test_stale_change_elsewhere_answers_with_older_than(world, capsys):
    with (world.main / 'b.py').open('a', encoding='utf-8') as out:
        out.write('# edited' + NL)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'graph older than: b.py' in out
    assert subs(world) == ['def']


def test_head_moved_without_code_change_refreshes(world, capsys):
    git(world.main, 'commit', '-q', '--allow-empty', '-m', 'rebased')
    run(capsys, 'def', 'target')
    assert subs(world) == ['update', 'def']


def test_failed_update_answers_from_old_graph_with_note(world, capsys):
    (world.control / 'fail-update').touch()
    before = graph_fresh.read_stamp(world.main)
    with (world.main / 'a.py').open('a', encoding='utf-8') as out:
        out.write('# edited' + NL)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'a.py:1  target' in out and 'refresh failed (boom)' in out
    assert subs(world) == ['update', 'def']
    assert graph_fresh.read_stamp(world.main) == before


def test_write_refused_answers_read_only(world, capsys, monkeypatch):
    monkeypatch.setattr(graph_fresh, 'writable', lambda folder: False)
    with (world.main / 'a.py').open('a', encoding='utf-8') as out:
        out.write('# edited' + NL)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'a.py:1  target' in out and 'read-only here' in out
    assert subs(world) == ['def']


def test_worktree_queries_main_graph_and_drops_branch_lines(world, capsys, monkeypatch):
    worktree = add_worktree(world, monkeypatch)
    (worktree / 'b.py').write_text('def other():' + NL + '    target()' + NL, encoding='utf-8')
    git(worktree, 'commit', '-q', '-am', 'branch edit')
    (world.control / 'answer.txt').write_text('a.py:1  target' + NL + 'b.py:2  other' + NL + 'src/b.py:3  same',
                                                encoding='utf-8')
    code, out, _err = run(capsys, 'callers', 'target')
    assert code == 0
    call = world.calls()[0]
    assert Path(call['argv'][-1]).resolve() == (world.main / 'graphify-out' / 'graph.json').resolve()
    assert Path(call['cwd']).resolve() == world.state.resolve()
    assert 'a.py:1  target' in out and 'src/b.py:3  same' in out and 'b.py:2' not in out
    assert 'not in graph (branch changes): b.py; grep these (1 answer lines there dropped)' in out


def test_worktree_drops_branch_lines_of_affected(world, capsys, monkeypatch):
    worktree = add_worktree(world, monkeypatch)
    (worktree / 'b.py').write_text('def other():' + NL + '    target()' + NL, encoding='utf-8')
    (world.control / 'answer.txt').write_text(NL.join([
        'Affected nodes for target()', 'Relations: calls', 'Depth: 2', '- first() [calls] a.py:L1',
        '- other() [calls] b.py:L2', '- list[int] [imports] b.py:L1,L2', '- same() [calls] src/b.py:L3']), encoding='utf-8')
    code, out, _err = run(capsys, 'affected', 'target')
    assert code == 0 and 'a.py:L1' in out and 'src/b.py:L3' in out and 'Depth: 2' in out
    assert '] b.py' not in out and '(2 answer lines there dropped)' in out


@pytest.mark.parametrize('committed', [True, False])
def test_worktree_behind_main_flags_what_main_changed(world, capsys, monkeypatch, committed):
    add_worktree(world, monkeypatch)
    (world.main / 'b.py').write_text('def other():' + NL + NL + '    target()' + NL, encoding='utf-8')
    if committed:
        git(world.main, 'commit', '-q', '-am', 'main moves on')
    (world.control / 'answer.txt').write_text('a.py:1  target' + NL + 'b.py:3  other', encoding='utf-8')
    code, out, _err = run(capsys, 'callers', 'target')
    assert code == 0 and subs(world) == ['update', 'callers']
    assert 'branch changes): b.py;' in out and 'a.py:1  target' in out and 'b.py:3' not in out


def test_worktree_note_leaves_out_mains_uncommitted_notes_and_images(world, capsys, monkeypatch):
    (world.main / 'notes.md').write_text('note', encoding='utf-8')
    (world.main / 'b.py').write_text('def other():' + NL + '    pass  # edited' + NL, encoding='utf-8')
    graph_fresh.write_stamp(world.main, graph_fresh.make_stamp(world.main, '0.0.test'))
    add_worktree(world, monkeypatch)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'branch changes): b.py;' in out and 'notes.md' not in out


def test_non_git_folder_is_unavailable(world, capsys, monkeypatch):
    plain = world.tmp / 'plain'
    plain.mkdir()
    monkeypatch.chdir(plain)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'unavailable: not a git repository' in out
    assert world.calls() == []


def test_graph_missing_twice_then_present_is_answered(world, capsys, monkeypatch):
    graph_file = world.main / 'graphify-out' / 'graph.json'
    graph_file.unlink()
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            graph_file.write_text('{"nodes": []}', encoding='utf-8')
    monkeypatch.setattr(graph_run, 'sleep', sleep)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'a.py:1  target' in out
    assert sleeps == [1, 1] and subs(world) == ['def']


def test_graph_gone_through_every_retry_says_busy(world, capsys):
    (world.main / 'graphify-out' / 'graph.json').unlink()
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'graph busy, try again' in out
    assert world.sleeps == [1, 1, 1]


def test_no_stamp_is_not_set_up(world, capsys):
    (world.main / 'graphify-out' / graph_fresh.STAMP_FILE).unlink()
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'not set up here' in out
    assert world.calls() == []


@pytest.mark.parametrize('field, value', [
    ('head', '--output=planted'), ('time', float('inf')), ('time', float('nan')), ('time', 10 ** 400),
    ('porcelain_paths', 'b.py'),
])
def test_malformed_stamp_is_not_set_up(world, capsys, field, value):
    stamp_file = world.main / 'graphify-out' / graph_fresh.STAMP_FILE
    stamp = json.loads(stamp_file.read_text(encoding='utf-8'))
    stamp_file.write_text(json.dumps({**stamp, field: value}), encoding='utf-8')
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'not set up here' in out
    assert world.calls() == [] and not (world.main / 'planted').exists()


@pytest.mark.parametrize('roots', [None, '{"roots": []}', 'not json'])
def test_untracked_graph_without_setups_record_is_not_set_up(world, capsys, roots):
    record = world.state / graph_fresh.ROOTS_FILE
    if roots is None:
        record.unlink()
    else:
        record.write_text(roots, encoding='utf-8')
    assert graph_fresh.read_stamp(world.main)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'not set up here' in out
    assert world.calls() == []


@pytest.mark.parametrize('sub', [['def', 'target'], ['update']])
@pytest.mark.parametrize('recorded', [False, True])
def test_committed_graph_is_never_set_up(world, capsys, monkeypatch, recorded, sub):
    git(world.main, 'add', '-f', 'graphify-out')
    git(world.main, 'commit', '-q', '-m', 'planted graph')
    if not recorded:
        clone = world.tmp / 'clone'
        git(world.tmp, 'clone', '-q', str(world.main), str(clone))
        assert graph_fresh.read_stamp(clone)
        monkeypatch.chdir(clone)
    code, out, _err = run(capsys, *sub)
    assert code == 0 and 'not set up here' in out
    assert world.calls() == []


def test_linked_graph_folder_is_never_set_up(world, capsys):
    folder, elsewhere = world.main / 'graphify-out', world.tmp / 'elsewhere'
    shutil.move(str(folder), str(elsewhere))
    if os.name == 'nt':  # a junction needs no privilege
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(folder), str(elsewhere)], check=True, capture_output=True)
    else:
        folder.symlink_to(elsewhere, target_is_directory=True)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'not set up here' in out
    assert world.calls() == []


def test_child_crash_exits_1_without_naming_the_state_folder(world, capsys):
    (world.control / 'crash').touch()
    code, _out, err = run(capsys, 'def', 'target')
    assert code == 1 and err.strip() == "OSError: '<graphify>'"


def test_a_timeout_ends_the_childs_own_children_too(tmp_path, monkeypatch):
    monkeypatch.setattr(graph_run, 'KILL_WAIT_SECONDS', 1)
    beat = tmp_path / 'beat'
    worker = ('import time' + NL + 'for _ in range(200):' + NL + f'    open({str(beat)!r}, "a").write("x")' + NL
              + '    time.sleep(0.2)')
    child = f'import subprocess, sys, time; subprocess.Popen([sys.executable, "-c", {worker!r}]); time.sleep(40)'
    for timeout in (3, 20):  # the longer one for a busy machine that had not started the worker yet
        result = graph_run.run_child([sys.executable, '-c', child], tmp_path, graph_run.child_env(os.environ), timeout)
        assert result.code is None and result.stderr == graph_run.TIMED_OUT
        if beat.exists():
            break
    size = beat.stat().st_size
    time.sleep(1)
    assert size and beat.stat().st_size == size


def test_timed_out_lookup_is_not_called_busy(world, capsys, monkeypatch):
    monkeypatch.setattr(graph_run, 'LOOKUP_TIMEOUT_SECONDS', 0)
    code, out, _err = run(capsys, 'def', 'target')
    assert code == 0 and 'timed out; use grep' in out and 'busy' not in out


def test_no_program_the_projects_config_names_starts(world, capsys):
    """Fault: a lookup, or Graphify's own `git ls-files`, runs it."""
    mark = world.tmp / 'started'
    git(world.main, 'config', 'core.fsmonitor', f"sh -c 'echo x >> {mark.as_posix()}'")
    git(world.main, 'ls-files')
    assert mark.exists(), 'the trap itself does not work here'
    mark.unlink()
    (world.main / 'b.py').write_text('def third():' + NL + '    pass' + NL, encoding='utf-8')
    assert run(capsys, 'def', 'target')[0] == 0 and not mark.exists()
    listed = subprocess.run(['git', 'ls-files'], cwd=world.main, env=graph_run.child_env(os.environ), check=True,
                            capture_output=True, text=True)
    assert listed.stdout.split() == ['a.py', 'b.py'] and not mark.exists()
