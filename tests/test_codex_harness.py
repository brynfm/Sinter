"""Codex harness plumbing (j637 T1): config's third harness, the command gate, and the sweeps that never reach it.

Confined: every home root (HOME, USERPROFILE, LOCALAPPDATA, APPDATA) under tmp_path, CODEX_HOME and CLAUDE_CONFIG_DIR
unset unless a test sets them under tmp. Never the real ~/.codex, ~/.agents or ~/.claude."""
import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import ROOT, World, installer
from sinterlib import config, doctor, migrate_plan, migrate_view, update, update_move
from update_repos import Repos, environment, isolated_git, write_record  # noqa: F401  (isolated_git: autouse)

NOW = datetime(2026, 12, 16, 12, 0, 0)
ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
# Commands with --harness that codex refuses in slice 1, with the arguments each parser needs.
REFUSED = {'status': (), 'adopt': ('some/id',), 'keep-local': ('some/path',)}


@pytest.fixture(autouse=True)
def confined_home(tmp_path, monkeypatch):
    home = tmp_path / 'confined-home'
    home.mkdir()
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(home))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    return home


def snapshot(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in sorted(root.rglob('*'))}


def record(env, harness: str, data=None) -> Path:
    path = config.harness_dirs(env, harness)[1] / 'sinter' / 'installed.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data or {'machine': 'home'}), encoding='utf-8')
    return path


def own_list(tmp_path, harness: str) -> Path:
    path = tmp_path / 'mine.json'
    path.write_text(json.dumps({'harness': harness, 'root': 'C:/Dev', 'skills': [], 'rules': ['one']}),
                    encoding='utf-8')
    return path


def harnessed_commands() -> list[str]:
    parser = installer().build_parser(sinter_dir=ROOT)
    commands = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    return sorted(name for name, sub in commands.choices.items()
                  if any('--harness' in action.option_strings for action in sub._actions))


def test_harness_dirs_codex(tmp_path):
    assert config.harness_dirs({'USERPROFILE': str(tmp_path)}, 'codex') == (tmp_path, tmp_path / '.codex')


@pytest.mark.parametrize('present', [('claude', 'codex'), ('codex',), ('antigravity', 'codex'),
                                     ('claude', 'antigravity', 'codex')])
def test_select_never_codex_without_flag(tmp_path, present):
    world = World(tmp_path)
    paths = {name: record(world.env, name) for name in present}
    note = config.CODEX_RECORDED_NOTE.format(path=config.posix(paths['codex']))
    choice = config.select_harness(None, world.env)
    if present == ('claude', 'codex'):
        assert choice == config.HarnessChoice(config.CLAUDE, True, note)
    elif present == ('codex',):
        assert choice == config.HarnessChoice(config.CLAUDE, False, note)
    elif present == ('antigravity', 'codex'):
        assert choice == config.HarnessChoice(config.ANTIGRAVITY, True, note)
    else:
        assert (choice.name, choice.fixed) == (config.CLAUDE, True)
        assert '--harness antigravity' in choice.note and note in choice.note


def test_select_codex_by_flag(tmp_path):
    world = World(tmp_path)
    record(world.env, 'claude')
    assert config.select_harness('codex', world.env) == config.HarnessChoice(config.CODEX, True)


def test_list_codex_without_flag_refused(tmp_path):
    world = World(tmp_path)
    own = own_list(tmp_path, 'codex')
    before = snapshot(tmp_path)
    code, out = world.run('install', '--machine-file', str(own))
    assert code == 1, out
    assert re.fullmatch(r'The machine list .+ says "harness": "codex": pass --harness codex\. Nothing was written\.',
                        out.strip()), out
    assert snapshot(tmp_path) == before


def test_list_harness_names_three(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install', '--machine-file', str(own_list(tmp_path, 'pi')))
    assert code == 1 and 'must be "claude", "antigravity" or "codex".' in out, out


def test_claude_config_set_for_codex(tmp_path):
    world = World(tmp_path)
    choice = config.HarnessChoice(config.CODEX, True)
    context = config.load(world.sinter, world.env, 'home', harness=choice)
    assert context.harness == config.CODEX
    assert context.values['claude_config'] == config.posix(world.home / '.claude')
    env = {**world.env, 'CLAUDE_CONFIG_DIR': str(tmp_path / 'cfg')}
    assert config.load(world.sinter, env, 'home', harness=choice).values['claude_config'] == config.posix(
        tmp_path / 'cfg')


def test_refused_set_is_every_harnessed_command_but_install_uninstall():
    assert sorted(set(harnessed_commands()) - set(config.traits(config.CODEX).commands)) == sorted(REFUSED)


@pytest.mark.parametrize('argv', [(name, *args) for name, args in REFUSED.items()] + [('status', '--brief')])
def test_unsupported_commands_refused(tmp_path, argv):
    world = World(tmp_path)
    record(world.env, 'claude')
    before = snapshot(tmp_path)
    code, out = world.run(*argv, '--harness', 'codex')
    assert code == 1, out
    assert out.strip() == config.NOT_FOR_CODEX.format(what=argv[0]), out
    assert 'is not built for Codex yet' in out
    assert snapshot(tmp_path) == before


def test_harness_flag_codex():
    assert config.harness_flag(SimpleNamespace(harness=config.CODEX)) == ' --harness codex'


class Installs:
    def __init__(self):
        self.harnesses = []

    def __call__(self, clone, harness, env=None):
        self.harnesses.append(harness)
        return 0


def test_update_skips_codex(tmp_path, capsys):
    (tmp_path / 'repos').mkdir()
    repos = Repos(tmp_path / 'repos')
    clone = repos.clone()
    write_record(clone)
    write_record(clone, config.CODEX)
    assert update.harnesses(clone, environment()) == [config.CLAUDE]
    repos.commit('second')
    installs = Installs()
    code = update_move.apply(clone, environment(), run_install=installs, now=lambda: NOW)
    out = capsys.readouterr().out
    assert code == 0, out
    assert installs.harnesses == [config.CLAUDE]
    assert update.CODEX_NOT_UPDATED in out


def test_update_ignores_codex_record_of_other_clone(tmp_path, capsys):
    (tmp_path / 'repos').mkdir()
    repos = Repos(tmp_path / 'repos')
    clone = repos.clone()
    write_record(clone)
    record(environment(), config.CODEX, {'machine': 'home', 'sinter': config.posix(tmp_path / 'elsewhere')})
    repos.commit('second')
    installs = Installs()
    code = update_move.apply(clone, environment(), run_install=installs, now=lambda: NOW)
    out = capsys.readouterr().out
    assert code == 0, out
    assert installs.harnesses == [config.CLAUDE]
    assert update.CODEX_NOT_UPDATED not in out


def test_migrate_roots_skip_codex(tmp_path, monkeypatch, confined_home):
    env = environment()
    record(env, config.CODEX)
    monkeypatch.setattr(migrate_plan, 'INSTALL_PREDICTED', lambda env, checkout: [])
    roots = migrate_plan.saved_sources(env, tmp_path / 'checkout', []).roots
    assert confined_home not in roots and confined_home / '.codex' not in roots
    assert config.harness_dirs(env, config.CLAUDE)[0] in roots


def test_verify_skips_codex(monkeypatch, confined_home):
    env = environment()
    record(env, config.CODEX)
    (confined_home / '.agents' / 'skills' / 'x').mkdir(parents=True)
    checked, globbed = [], []
    real_checks, real_rglob = migrate_view._harness_checks, Path.rglob

    def spy_checks(env, checkout, harness):
        checked.append(harness)
        return real_checks(env, checkout, harness)

    def spy_rglob(self, pattern, *args, **kwargs):
        globbed.append(Path(self))
        return real_rglob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(migrate_view, '_harness_checks', spy_checks)
    monkeypatch.setattr(Path, 'rglob', spy_rglob)
    migrate_view.verify_after_install(env)
    assert checked and config.CODEX not in checked
    for folder in (confined_home / '.codex', confined_home / '.agents'):
        assert not [path for path in globbed if path == folder or folder in path.parents]


def test_doctor_skips_codex(tmp_path, monkeypatch):
    from test_doctor import a_zip, probes
    made, _ = probes(tmp_path, monkeypatch)
    record(made.env, config.CODEX)
    asked = []
    monkeypatch.setattr(doctor.old_install, 'find', lambda env, harness: asked.append(harness))
    doctor.survey(a_zip(tmp_path), made)
    assert asked and config.CODEX not in asked


def test_no_loop_over_all_harnesses():
    loop = re.compile(r'for\s+\w+\s+in\s+(?:config\.)?HARNESSES\b|\bin\s+(?:config\.)?HARNESSES\s*\]')
    sources = [*sorted((ROOT / 'sinterlib').glob('*.py')), ROOT / 'sinter.py']
    hits = [f'{path.name}:{number}' for path in sources
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
            if loop.search(line) and not line.startswith('SWEPT_HARNESSES = ')]  # the swept list's own definition
    assert hits == []
