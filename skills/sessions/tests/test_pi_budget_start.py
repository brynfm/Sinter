"""j550 T10 (spec C3, Pi row): Pi's `start` adds the rule-budget line once per notify key `budget:<key>`, bound or
not, inside the extension's time limit; other events never spawn; a busy lock at the mark leaves the line printed and
unmarked. A stand-in knowledge.py in a temp Claude config records each call; project, home, {pi_state} and the OS temp
folder are temp folders."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import outside_hook_core as core
from helpers import NOW, project

SKILL = Path(__file__).resolve().parents[1] / 'skill'
HOOK_FILE = SKILL / 'pi' / 'pi_session_hook.py'
INDEX_TS = SKILL / 'pi' / 'sinter-session' / 'index.ts'
SESSION = '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'
LINE = "Sinter: this project's rule files are over budget, 1 items; worst: x."
FAKE = ('import json, os, sys, time, pathlib\n'
        'config = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])\n'
        'with open(config / "budget-calls.jsonl", "a", encoding="utf-8") as handle:\n'
        '    print(json.dumps({"argv": sys.argv[1:], "isolated": sys.flags.isolated,\n'
        '                      "no_bytecode": sys.flags.dont_write_bytecode}), file=handle)\n'
        'if (config / "slow").exists():\n'
        '    for tick in range(300):\n'
        '        (config / "beat").write_text(str(tick))\n'
        '        time.sleep(0.1)\n'
        'print((config / "answer.json").read_text(encoding="utf-8"))\n')


@pytest.fixture(autouse=True)
def os_temp_in_tmp(tmp_path, monkeypatch):
    """A bound start makes its scratch folder under the OS temp folder: tmp_path here."""
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))


@pytest.fixture
def hook():
    spec = importlib.util.spec_from_file_location('pi_session_hook_budget_tests', HOOK_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def world(tmp_path):
    config, home = tmp_path / 'config', tmp_path / 'home'
    script = config / 'skills' / 'knowledge' / 'knowledge.py'
    script.parent.mkdir(parents=True)
    home.mkdir()
    script.write_bytes(FAKE.encode('utf-8'))
    env = {**os.environ, 'CLAUDE_CONFIG_DIR': str(config), 'HOME': str(home), 'USERPROFILE': str(home),
           'SINTER_PI_STATE': str(tmp_path / 'pi-state'), 'TEMP': str(tmp_path), 'TMP': str(tmp_path),
           'TMPDIR': str(tmp_path), core.PI_VERSION_ENV: '.'.join(map(str, core.PI_TESTED_FROM))}
    for name in (core.PI_MARK_ENV, core.PI_PID_ENV):
        env.pop(name, None)
    answer(config, LINE, 'k1')
    return config, env


def test_knowledge_script_found_below_sinters_own_folder(hook, tmp_path):
    """Sinter installed for another tool than Claude Code: no start line, or a `.claude` the machine does not have."""
    own = tmp_path / 'home' / '.sinter'
    script = own / 'skills' / 'knowledge' / 'knowledge.py'
    for path in (script, own / 'sinter' / 'installed.json'):
        path.parent.mkdir(parents=True)
        path.write_text('{}', encoding='utf-8')
    assert hook.budget_start.knowledge_script({}, tmp_path / 'home') == script
    assert hook.budget_start.knowledge_script({'CLAUDE_CONFIG_DIR': 'relative'}, tmp_path / 'home') is None


def answer(config: Path, line: str, key: str) -> None:
    (config / 'answer.json').write_bytes(json.dumps({'line': line, 'key': key}).encode('utf-8'))


def calls(config: Path) -> list[dict]:
    path = config / 'budget-calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def state_path(tmp_path: Path) -> Path:
    return core.state_file(tmp_path / 'pi-state', core.row_id(SESSION, core.PI_PREFIX))


def notified(tmp_path: Path) -> list[str]:
    path = state_path(tmp_path)
    return json.loads(path.read_text(encoding='utf-8')).get(core.KEY_NOTIFIED, []) if path.exists() else []


def reply(hook, env, event, cwd, tmp_path):
    shown = []
    got = hook.reply(event, SESSION, str(cwd), str(tmp_path / 'no-file-yet.jsonl'), None, env, NOW,
                     prefix_files=(), emit=shown.append)
    assert shown == [got]
    return got


@pytest.mark.parametrize('bound', [False, True], ids=['unbound', 'bound'])
def test_start_adds_the_line_once_per_key(hook, world, tmp_path, bound):
    config, env = world
    folder = project(tmp_path)
    if bound:
        path = state_path(tmp_path)
        path.parent.mkdir(parents=True)
        tree = tmp_path / 'tree'
        path.write_bytes(json.dumps({core.KEY_PROJECT: os.path.realpath(folder),
                                     core.KEY_BOUND: {core.BOUND_NAME: 'pi:dev', core.BOUND_TREE: str(tree)}})
                         .encode('utf-8'))
    first = reply(hook, env, 'start', folder, tmp_path)
    assert first['bound'] is bound and first['lines'].count(LINE) == 1 and first['lines'][-1] == LINE
    assert 'budget:k1' in notified(tmp_path)
    assert LINE not in reply(hook, env, 'start', folder, tmp_path)['lines']  # same key: once
    answer(config, LINE, 'k2')
    assert reply(hook, env, 'start', folder, tmp_path)['lines'][-1] == LINE  # a new key: shown again
    assert notified(tmp_path)[-2:] == ['budget:k1', 'budget:k2']
    made = calls(config)
    assert len(made) == 3
    argv = made[0]['argv']
    assert argv[:3] == ['budget', '--start-line', '--json'] and argv[argv.index('--cwd') + 1] == str(folder)
    assert (made[0]['isolated'], made[0]['no_bytecode']) == (1, True)  # -I -B: no project code, no .pyc writes
    budget = hook.budget_start
    seconds = float(argv[argv.index('--deadline-seconds') + 1])
    window = budget.EVENT_LIMIT_SECONDS - budget.START_MARGIN_SECONDS - budget.steps_worst(hook.END_LOCK_WAIT_S)
    assert 0 < seconds <= window - budget.START_MARGIN_SECONDS


@pytest.mark.parametrize('event', ['turn', 'heartbeat', 'idle', 'end', 'compact'])
def test_only_start_spawns(hook, world, tmp_path, event):
    config, env = world
    got = reply(hook, env, event, project(tmp_path), tmp_path)
    assert calls(config) == [] and LINE not in got['lines']


def test_with_no_agreement_every_start_spawns_and_shows_the_line(hook, world, tmp_path):
    """No agreement: the hook keeps no state, so no notify key holds: the line shows at every start (ruling)."""
    config, env = world
    bare = tmp_path / 'bare'
    bare.mkdir()
    for _ in range(2):
        assert reply(hook, env, 'start', bare, tmp_path)['lines'] == [LINE]
    assert len(calls(config)) == 2 and not state_path(tmp_path).exists()


@pytest.mark.parametrize('refused', ['mark', 'both'])
def test_lock_busy_at_the_mark_prints_unmarked(hook, world, tmp_path, monkeypatch, refused):
    """`both`: the state lock busy too: the line from reply's unlocked read, then the mark tries its own lock."""
    config, env = world
    folder = project(tmp_path)
    held, real, waits = core.lock_file(state_path(tmp_path)), core.lock, []

    def lock(path, wait=None):
        if path != held:
            return real(path, wait)
        waits.append(wait)
        return refused == 'mark' and len(waits) == 1 and real(path, wait)  # the state lock taken or not; mark's refused

    monkeypatch.setattr(core, 'lock', lock)
    assert reply(hook, env, 'start', folder, tmp_path)['lines'][-1] == LINE
    assert waits == [hook.END_LOCK_WAIT_S, hook.END_LOCK_WAIT_S]
    assert not any(key.startswith('budget:') for key in notified(tmp_path))
    monkeypatch.setattr(core, 'lock', real)
    assert reply(hook, env, 'start', folder, tmp_path)['lines'][-1] == LINE  # shows next start, marked then
    assert 'budget:k1' in notified(tmp_path)


def test_slow_child_start_ends_under_the_extension_timeout(hook, world, tmp_path):
    """The whole hook process, interpreter start included, as the extension runs it."""
    config, env = world
    (config / 'slow').write_bytes(b'')
    folder = project(tmp_path)
    started = time.monotonic()
    done = subprocess.run([sys.executable, '-I', '-B', str(HOOK_FILE), 'start', SESSION, str(folder),
                           str(tmp_path / 'no-file-yet.jsonl')], capture_output=True, env=env, cwd=folder, timeout=60,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    elapsed = time.monotonic() - started
    assert done.returncode == 0, done.stderr
    [line] = done.stdout.decode('utf-8').splitlines()
    assert LINE not in json.loads(line)['lines'] and len(calls(config)) == 1
    assert elapsed < timeout_ms() / 1000
    beat = config / 'beat'
    first = beat.read_bytes()
    time.sleep(0.5)
    assert beat.read_bytes() == first  # killed at the collect deadline, not left running


def timeout_ms() -> int:
    [value] = re.findall(r'const TIMEOUT_MS = ([0-9_]+);', INDEX_TS.read_text(encoding='utf-8'))
    return int(value.replace('_', ''))


def test_event_limit_is_the_extension_timeout(hook):
    assert hook.budget_start.EVENT_LIMIT_SECONDS * 1000 == timeout_ms()


def test_start_waits_and_margin_fit_the_limit(hook):
    """Spec C3 pin list: END_LOCK_WAIT_S x 2, LOCK_WAIT_S, DB_TIMEOUT_S, REPLACE_TRIES x REPLACE_PAUSE_S (once per
    write: the state's and the mark's)."""
    budget = hook.budget_start
    worst = (2 * hook.END_LOCK_WAIT_S + core.LOCK_WAIT_S + core.DB_TIMEOUT_S
             + 2 * core.REPLACE_TRIES * core.REPLACE_PAUSE_S)
    assert budget.steps_worst(hook.END_LOCK_WAIT_S) == pytest.approx(worst)
    assert worst + budget.START_MARGIN_SECONDS < budget.EVENT_LIMIT_SECONDS
