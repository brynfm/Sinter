"""Codex harness plumbing (j637 T1): config's third harness, the command gate, and the sweeps that never reach it.

Confined: every home root (HOME, USERPROFILE, LOCALAPPDATA, APPDATA) under tmp_path, CODEX_HOME and CLAUDE_CONFIG_DIR
unset unless a test sets them under tmp. Never the real ~/.codex, ~/.agents or ~/.claude."""
import argparse
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import ROOT, World, installer
from sinterlib import config, doctor, migrate_plan, migrate_view
from update_repos import environment, isolated_git  # noqa: F401  (isolated_git: autouse)

ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
# Commands with --harness that codex refuses in slice 1, with the arguments each parser needs.
REFUSED = {'adopt': ('some/id',), 'keep-local': ('some/path',)}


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
def test_select_without_a_value_takes_the_first_recorded(tmp_path, present):
    world = World(tmp_path)
    for name in present:
        record(world.env, name)
    choice = config.select_harness(None, world.env)
    assert (choice.name, choice.fixed) == (present[0], True)
    assert [f'--harness {name}' in (choice.note or '') for name in present] == [False, *(True for _ in present[1:])]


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


def test_list_harness_names_four(tmp_path):
    world = World(tmp_path)
    code, out = world.run('install', '--machine-file', str(own_list(tmp_path, 'gemini')))
    assert code == 1 and 'must be "claude", "antigravity", "codex" or "pi".' in out, out


def test_claude_config_set_for_codex(tmp_path):
    world = World(tmp_path)
    choice = config.HarnessChoice(config.CODEX, True)
    context = config.load(world.sinter, world.env, 'home', harness=choice)
    assert (context.kind, context.values['claude_config']) == ('own', config.posix(world.home / '.sinter'))
    record(world.env, 'claude')
    context = config.load(world.sinter, world.env, 'home', harness=choice)
    assert context.harness == config.CODEX
    assert context.values['claude_config'] == config.posix(world.home / '.claude')
    env = {**world.env, 'CLAUDE_CONFIG_DIR': str(tmp_path / 'cfg')}
    assert config.load(world.sinter, env, 'home', harness=choice).values['claude_config'] == config.posix(
        tmp_path / 'cfg')


def test_refused_set_is_every_harnessed_command_but_install_uninstall():
    assert sorted(set(harnessed_commands()) - set(config.traits(config.CODEX).commands)) == sorted(REFUSED)


@pytest.mark.parametrize('argv', [(name, *args) for name, args in REFUSED.items()])
def test_unsupported_commands_refused(tmp_path, argv):
    world = World(tmp_path)
    record(world.env, 'claude')
    before = snapshot(tmp_path)
    code, out = world.run(*argv, '--harness', 'codex')
    assert code == 1, out
    assert out.strip() == config.NOT_FOR_CODEX.format(what=argv[0]), out
    assert 'does not work for Codex yet' in out
    assert snapshot(tmp_path) == before


def test_harness_flag_codex():
    assert config.harness_flag(SimpleNamespace(harness=config.CODEX)) == ' --harness codex'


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
