"""sinterlib/update_notice.py: whether an update waits, read from update --check's cache only; its sessions-skill copy;
`sinter.py update --notice`; the session-start line (sinterlib/notice.py). Confined (conftest, test_update prefix): temp config folder, fake clone `.git` trees, no
git, no process."""
import ast
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import installer
from sinterlib import config, update_notice

ROOT = Path(__file__).resolve().parent.parent
COPY = ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_sinter_update.py'
SHA = 'a' * 40
OTHER = 'b' * 40
DETAIL = ('Reinstalls Sinter where this clone installed it. Open sessions keep the old files until you reload. '
          'Undo: python sinter.py rollback --apply.')
sinter = installer()


def fake_clone(folder: Path, head: str = SHA) -> Path:
    git = folder / '.git'
    (git / 'refs' / 'heads').mkdir(parents=True)
    (git / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    (git / 'refs' / 'heads' / 'main').write_text(head + '\n', encoding='utf-8')
    return folder


def setup(tmp_path, kind='forward', incoming=3, head=SHA, installed=None, cache_text=None) -> dict:
    """installed.json naming `installed` (default the clone) and a cache for the clone, in the confined config folder."""
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}
    clone = fake_clone(tmp_path / 'Sinter')
    state = config.config_dir(env) / 'sinter'
    state.mkdir(parents=True)
    (state / 'installed.json').write_text(json.dumps({'sinter': str(installed or clone)}), encoding='utf-8')
    (state / 'update-check.json').write_text(cache_text if cache_text is not None else json.dumps(
        {'checked': '2026-12-18T10:00:00+00:00', 'clone': clone.as_posix(), 'head': head, 'target_branch': 'main',
         'target': OTHER, 'class': kind, 'incoming': incoming}), encoding='utf-8')
    return env


@pytest.fixture(autouse=True)
def no_process(monkeypatch):
    """A notice read starts nothing: any process start fails the test."""
    def refuse(*args, **named):
        raise AssertionError(f'process started: {args!r}')
    monkeypatch.setattr(subprocess, 'Popen', refuse)
    monkeypatch.setattr(subprocess, 'run', refuse)


def test_forward_gives_count_title_detail_and_target(tmp_path):
    assert update_notice.update_notice(setup(tmp_path)) == {
        'class': 'forward', 'incoming': 3, 'target': OTHER,
        'line': 'Sinter update available: 3 new (python sinter.py update)',
        'title': 'Update Sinter: 3 new changes from its source.', 'detail': DETAIL}


def test_replaced_gives_the_new_history_title(tmp_path):
    notice = update_notice.update_notice(setup(tmp_path, kind='replaced', incoming=None))
    assert notice is not None
    assert (notice['title'], notice['detail'], notice['target']) == (
        'Update Sinter: its source has a new history; your old one is kept.', DETAIL, OTHER)


@pytest.mark.parametrize('case', ['no cache', 'other clone', 'head moved', 'bad json', 'ahead'])
def test_nothing_waiting(tmp_path, case):
    if case == 'no cache':
        env = setup(tmp_path)
        (config.config_dir(env) / 'sinter' / 'update-check.json').unlink()
    elif case == 'other clone':
        env = setup(tmp_path, installed=fake_clone(tmp_path / 'Elsewhere'))
    elif case == 'head moved':  # a hand `git pull` since the check
        env = setup(tmp_path, head=OTHER)
    elif case == 'bad json':
        env = setup(tmp_path, cache_text='{not json')
    else:
        env = setup(tmp_path, kind='ahead', incoming=0)
    assert update_notice.update_notice(env) is None


def _shared(path: Path) -> list[str]:
    """Every top-level node, in order, as an AST dump, but the docstring, the imports and `_state_folder`: each copy's
    own."""
    body = ast.parse(path.read_text(encoding='utf-8')).body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return [ast.dump(node) for node in body if not isinstance(node, (ast.Import, ast.ImportFrom))
            and not (isinstance(node, ast.FunctionDef) and node.name == '_state_folder')]


def test_sessions_copy_equals_sinterlib():
    ours = _shared(ROOT / 'sinterlib' / 'update_notice.py')
    assert any("name='update_notice'" in node for node in ours) and any("id='DETAIL'" in node for node in ours)
    assert _shared(COPY) == ours


@pytest.mark.parametrize('waiting', [True, False])
def test_sinter_py_update_notice_prints_json_or_null(tmp_path, capsys, waiting):
    env = setup(tmp_path, head=SHA if waiting else OTHER)
    capsys.readouterr()
    assert sinter.main(['update', '--notice'], env=env, sinter_dir=tmp_path / 'Sinter') == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == (update_notice.update_notice(env) if waiting else None)
    assert (printed is not None) == waiting


@pytest.mark.parametrize('kind, printed', [
    ('forward', ['Sinter update available: 3 new. Say "update Sinter" to get it.']),
    ('replaced', ['Sinter update available: a new history. Say "update Sinter" to get it.']),
    ('ahead', [])])
def test_session_start_line_from_the_cache(tmp_path, monkeypatch, capsys, kind, printed):
    """notice.py as the hook runs it: the update line when the cache holds one, nothing when not; no process (fixture)."""
    env = setup(tmp_path, kind=kind, incoming=None if kind == 'replaced' else 3)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', env['CLAUDE_CONFIG_DIR'])
    monkeypatch.setattr(sys, 'argv', ['notice.py', str(tmp_path / 'Sinter')])
    monkeypatch.setattr(sys, 'path', list(sys.path))
    capsys.readouterr()
    runpy.run_path(str(ROOT / 'sinterlib' / 'notice.py'), run_name='__main__')
    assert capsys.readouterr().out.splitlines() == printed
