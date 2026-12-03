"""adopt's guards: record paths, files in a folder's place, read-only and symlinked targets, a failed apply."""
import hashlib
import json
import os
import stat
from pathlib import Path

import pytest

import design_system_core
from design_system_adopt import RECORD, claude_line


@pytest.fixture
def project(tmp_path) -> Path:
    folder = tmp_path / 'project'
    (folder / '.git').mkdir(parents=True)
    return folder


def tree(project: Path) -> dict[str, bytes]:
    return {path.relative_to(project).as_posix(): path.read_bytes() for path in project.rglob('*')
            if path.is_file() and '.git' not in path.relative_to(project).parts}


def adopt(cli, env, project, *args):
    return cli(env, 'adopt', *args, '--project', str(project))


def write_record(project: Path, record: dict) -> None:
    (project / RECORD).parent.mkdir(parents=True, exist_ok=True)
    (project / RECORD).write_text(json.dumps(record, indent=2), encoding='utf-8')


def _assets_is_a_file(project):
    (project / 'assets').write_bytes(b'not a folder\n')
    return [], 'assets'


def _to_a_file(project):
    (project / 'README.md').write_bytes(b'# readme\n')
    return ['--platform', 'python', '--to', 'README.md'], 'README.md'


def _claude_folder_is_a_file(project):
    (project / '.claude').write_bytes(b'not a folder\n')
    return [], '.claude'


@pytest.mark.parametrize('case', [_assets_is_a_file, _to_a_file, _claude_folder_is_a_file],
                         ids=lambda case: case.__name__.strip('_'))
def test_file_where_a_folder_must_be_refused(env, shipped, cli, project, case):
    args, named = case(project)
    before = tree(project)
    code, _, err = adopt(cli, env, project, 'cide', *args, '--apply')
    assert code == 2
    assert named in err
    assert 'Traceback' not in err
    assert tree(project) == before


def test_record_path_outside_project_refused(tmp_path, env, shipped, cli, project):
    outside = tmp_path / 'outside.txt'
    outside.write_bytes(b'keep me\n')
    write_record(project, {'name': 'cide', 'version': '1.0.0', 'source': 'shipped', 'adopted': '2026-12-03',
                           'files': [{'path': '../outside.txt', 'platform': 'python', 'from': 'x',
                                      'sha256': hashlib.sha256(b'keep me\n').hexdigest()}]})
    code, _, err = adopt(cli, env, project, 'cide', '--platform', 'web', '--apply')
    assert code == 2
    assert '../outside.txt' in err
    assert outside.read_bytes() == b'keep me\n'
    assert cli(env, 'check', '--project', str(project))[0] == 2


def test_record_path_not_canonical_refused(env, shipped, cli, project):
    assert adopt(cli, env, project, 'cide', '--apply')[0] == 0
    record = json.loads((project / RECORD).read_text(encoding='utf-8'))
    for entry in record['files']:
        if entry['path'] == 'assets/tokens.css':
            entry['path'] = 'assets/./tokens.css'
    write_record(project, record)
    before = tree(project)
    code, _, err = adopt(cli, env, project, 'cide', '--apply')
    assert code == 2
    assert 'assets/./tokens.css' in err
    assert tree(project) == before


@pytest.mark.parametrize('broken', ['name', 'version', 'source', 'entry path'])
def test_record_fields_required(env, shipped, cli, project, broken):
    assert adopt(cli, env, project, 'cide', '--apply')[0] == 0
    record = json.loads((project / RECORD).read_text(encoding='utf-8'))
    if broken == 'entry path':
        record['files'][0]['path'] = 7
    else:
        del record[broken]
    write_record(project, record)
    for args in (['check', '--project', str(project)], ['adopt', 'cide', '--project', str(project), '--apply']):
        code, _, err = cli(env, *args)
        assert code == 2, args
        assert '.claude/design-system.json' in err, args
        assert 'Traceback' not in err


def test_unreadable_record_refused(env, shipped, cli, project):
    write_record(project, {})
    (project / RECORD).write_bytes(b'{not json')
    for args in (['check', '--project', str(project)], ['adopt', 'cide', '--project', str(project), '--apply']):
        code, _, err = cli(env, *args)
        assert code == 2, args
        assert '.claude/design-system.json' in err, args
    assert (project / RECORD).read_bytes() == b'{not json'


def test_claude_md_not_a_file_refused(env, shipped, cli, project):
    (project / 'CLAUDE.md').mkdir()
    code, _, err = adopt(cli, env, project, 'cide', '--apply')
    assert code == 2
    assert 'CLAUDE.md' in err
    assert tree(project) == {}


def test_folder_in_the_way_refused(env, shipped, cli, project):
    (project / 'assets' / 'tokens.css').mkdir(parents=True)
    code, _, err = adopt(cli, env, project, 'cide', '--apply')
    assert code == 2
    assert 'assets/tokens.css: a folder is in the way' in err
    assert tree(project) == {}


def test_two_files_to_one_path_refused(env, shipped, sample, cli, project):
    """sample's python build file renamed OFL.txt: --to python=gui/fonts lands it on the web font licence."""
    (sample / 'build' / 'design_tokens.py').rename(sample / 'build' / 'OFL.txt')
    path = sample / 'design-system.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest['platforms']['python'] = 'build/OFL.txt'
    manifest['files']['build/OFL.txt'] = manifest['files'].pop('build/design_tokens.py')
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    code, _, err = adopt(cli, env, project, 'sample', '--to', 'web=gui', '--to', 'python=gui/fonts', '--apply')
    assert code == 2
    assert 'gui/fonts/OFL.txt: two files of sample would land here' in err
    assert tree(project) == {}


def test_unrecorded_copy_equal_to_source_is_accepted(env, shipped, cli, project):
    source = (shipped / 'cide' / 'build' / 'tokens.css').read_bytes()
    target = project / 'assets' / 'tokens.css'
    target.parent.mkdir()
    target.write_bytes(source.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
    code, out, err = adopt(cli, env, project, 'cide', '--apply')
    assert (code, err) == (0, '')
    assert 'rename' not in out
    assert not (project / 'assets' / 'tokens.css.pre-adopt').exists()
    record = json.loads((project / RECORD).read_text(encoding='utf-8'))
    assert 'assets/tokens.css' in [entry['path'] for entry in record['files']]


def test_os_error_mid_apply_reports_and_recovers(env, shipped, cli, project, monkeypatch):
    real = design_system_core.write_bytes

    def failing(path, data):
        if path.name == 'OFL.txt':
            raise PermissionError(13, 'locked by another program', str(path))
        real(path, data)
    monkeypatch.setattr(design_system_core, 'write_bytes', failing)
    code, _, err = adopt(cli, env, project, 'cide', '--apply')
    assert code == 2
    assert 'Traceback' not in err
    assert 'copy fonts/OFL.txt -> assets/fonts/OFL.txt' in err
    assert 'locked by another program' in err
    assert 'copy build/tokens.css -> assets/tokens.css' in err
    assert not (project / RECORD).exists()
    monkeypatch.setattr(design_system_core, 'write_bytes', real)
    code, out, err = adopt(cli, env, project, 'cide', '--apply')
    assert (code, err) == (0, '')
    assert 'rename' not in out
    assert (project / 'assets' / 'fonts' / 'OFL.txt').is_file()


def test_read_only_destination_refused(env, shipped, cli, project):
    assert adopt(cli, env, project, 'cide', '--apply')[0] == 0
    target = project / 'assets' / 'tokens.css'
    target.chmod(stat.S_IREAD)
    try:
        if os.access(target, os.W_OK):
            pytest.skip('read-only has no effect here (root)')
        before = tree(project)
        code, _, err = adopt(cli, env, project, 'cide', '--apply')
        assert code == 2
        assert 'assets/tokens.css' in err and 'read-only' in err
        assert tree(project) == before
    finally:
        target.chmod(stat.S_IREAD | stat.S_IWRITE)


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip('symlinks cannot be made here')


def test_claude_md_symlink_inside_is_kept(env, shipped, cli, project):
    real = project / 'docs' / 'AGENTS.md'
    real.parent.mkdir()
    real.write_bytes(b'# agents\n')
    _symlink(project / 'CLAUDE.md', real)
    code, _, err = adopt(cli, env, project, 'cide', '--apply')
    assert (code, err) == (0, '')
    assert (project / 'CLAUDE.md').is_symlink()
    assert claude_line('cide').encode() in real.read_bytes()


def test_claude_md_symlink_outside_refused(tmp_path, env, shipped, cli, project):
    outside = tmp_path / 'outside.md'
    outside.write_bytes(b'# elsewhere\n')
    _symlink(project / 'CLAUDE.md', outside)
    code, _, err = adopt(cli, env, project, 'cide', '--apply')
    assert code == 2
    assert 'CLAUDE.md' in err
    assert outside.read_bytes() == b'# elsewhere\n'
    assert not (project / 'assets').exists()
