"""check: adopted files vs the record, the source's version as a warning only."""
import json
from pathlib import Path

import pytest


@pytest.fixture
def project(tmp_path) -> Path:
    folder = tmp_path / 'project'
    (folder / '.git').mkdir(parents=True)
    return folder


def check(cli, env, project):
    return cli(env, 'check', '--project', str(project))


def test_no_record(env, cli, project):
    assert check(cli, env, project) == (0, 'no design system adopted\n', '')


def test_same_then_edited_then_missing(env, shipped, shipped_version, cli, project):
    assert cli(env, 'adopt', 'sinter', '--project', str(project), '--apply')[0] == 0
    code, out, err = check(cli, env, project)
    lines = out.splitlines()
    assert (code, err) == (0, '')
    assert lines[0] == f'sinter {shipped_version} (shipped)'
    assert 'same: assets/tokens.css' in lines and 'same: design_tokens.py' in lines
    assert lines[-1] == 'source: current'
    target = project / 'assets' / 'tokens.css'
    target.write_bytes(target.read_bytes() + b'/* mine */\n')
    code, out, _ = check(cli, env, project)
    assert code == 1
    assert 'edited here: assets/tokens.css' in out.splitlines()
    (project / 'design_tokens.py').unlink()
    code, out, _ = check(cli, env, project)
    assert code == 1
    assert 'missing: design_tokens.py' in out.splitlines()


def test_newer_source_is_a_warning(env, shipped, sample, cli, project):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    assert cli(env, 'adopt', 'sample', '--project', str(project), '--apply')[0] == 0
    path = sample / 'design-system.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest.update(version='0.2.0', released='0.2.0')
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    code, out, _ = check(cli, env, project)
    assert code == 0
    assert out.splitlines()[0] == 'sample 0.1.0 (registered)'
    assert out.splitlines()[-1] == 'source: newer: v0.2.0'


def test_source_missing_is_a_warning(env, shipped, sample, cli, project):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    assert cli(env, 'adopt', 'sample', '--project', str(project), '--apply')[0] == 0
    assert cli(env, 'forget', 'sample')[0] == 0
    code, out, _ = check(cli, env, project)
    assert code == 0
    assert out.splitlines()[-1] == 'source: source missing on this machine'
