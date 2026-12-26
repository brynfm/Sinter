"""Shared setup: the skill on the import path; every root (config, shipped, home, cwd) inside tmp_path."""
import json
import shutil
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / 'skill'
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SKILL))


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    """A test that forgets env or --project still never reaches the real ~/.claude or Sinter's own files."""
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'config'))
    monkeypatch.setenv('SINTER_DESIGN_SYSTEMS_SHIPPED', str(tmp_path / 'shipped'))
    monkeypatch.setenv('HOME', str(tmp_path))  # home: the walk for instruction files above a project ends here
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def env(tmp_path) -> dict[str, str]:
    return {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'),
            'SINTER_DESIGN_SYSTEMS_SHIPPED': str(tmp_path / 'shipped')}


def includes() -> dict[str, str]:
    return json.loads((REPO / 'skills' / 'design-systems' / 'includes.json').read_text(encoding='utf-8'))


@pytest.fixture
def shipped(env) -> Path:
    """The shipped root as an install lays it out: each includes entry under systems/, copied from the repo."""
    root = Path(env['SINTER_DESIGN_SYSTEMS_SHIPPED'])
    for inner, source in includes().items():
        if not inner.startswith('systems/'):
            continue
        target = root / inner[len('systems/'):]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / source, target)
    return root


@pytest.fixture
def shipped_version(shipped) -> str:
    """The shipped system's version as its manifest holds it (raised whenever its build files change)."""
    return json.loads((shipped / 'sinter' / 'design-system.json').read_text(encoding='utf-8'))['version']


@pytest.fixture
def sample(tmp_path, shipped) -> Path:
    """A private system: the shipped sinter folder copied, renamed `sample`, not shipped, version 0.1.0."""
    folder = tmp_path / 'own' / 'sample'
    shutil.copytree(shipped / 'sinter', folder)
    path = folder / 'design-system.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest.update(name='sample', shipped=False, version='0.1.0', released='0.1.0')
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return folder


@pytest.fixture
def cli(capsys):
    """cli(env, *args) -> (exit code, stdout, stderr) of design_system.main."""
    import design_system

    def run(env, *args):
        code = design_system.main(list(args), env)
        captured = capsys.readouterr()
        return code, captured.out, captured.err
    return run
