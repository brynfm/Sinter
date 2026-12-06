"""design_system_owner: `new` starts a private system from a shipped one; `release` records edits as a version."""
import json
import shutil
from pathlib import Path

import pytest

from design_system_core import MANIFEST, machine_list_path, read_machine_list, verify
from design_system_owner import own_header


def _start(env, tmp_path, cli, name='acme'):
    folder = tmp_path / 'own' / name
    code, out, err = cli(env, 'new', name, '--to', str(folder))
    assert code == 0, err
    return folder


def _manifest(folder):
    return json.loads((folder / MANIFEST).read_text(encoding='utf-8'))


def _set_version(folder, version):
    data = _manifest(folder)
    data['version'] = version
    (folder / MANIFEST).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def test_new_copies_renames_and_registers(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    assert (folder / 'fonts' / 'OFL.txt').is_file()
    assert (folder / 'guidance' / 'principles.md').is_file()
    data = _manifest(folder)
    assert (data['name'], data['version'], data['released'], data['shipped']) == ('acme', '0.1.0', '0.1.0', False)
    assert data['description'].startswith('acme: started from sinter ')
    first_css = (folder / 'build' / 'tokens.css').read_text(encoding='utf-8').splitlines()[0]
    first_python = (folder / 'build' / 'design_tokens.py').read_text(encoding='utf-8').splitlines()[0]
    assert first_css == own_header('acme', 'web')
    assert first_python == own_header('acme', 'python')
    assert 'edit here, then run design_system.py release acme' in first_css
    assert first_python.startswith('"""') and first_python.endswith('"""')
    assert verify(folder) == []
    assert read_machine_list(env) == {'acme': str(folder.resolve())}
    code, out, _ = cli(env, 'list')
    assert code == 0
    assert 'acme 0.1.0 registered web,python ok' in out.splitlines()


def test_new_leaves_the_shipped_system_alone(tmp_path, env, shipped, cli):
    before = (shipped / 'sinter' / MANIFEST).read_bytes()
    _start(env, tmp_path, cli)
    assert (shipped / 'sinter' / MANIFEST).read_bytes() == before


def _listing(folder):
    return set(folder.rglob('*')) if folder.exists() else None


def _name_sinter(tmp_path, env, shipped, sample, cli):
    return ['sinter', '--to', str(tmp_path / 'own' / 'x')], 'shipped'


def _from_registered(tmp_path, env, shipped, sample, cli):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    return ['acme', '--to', str(tmp_path / 'own' / 'x'), '--from', 'sample'], 'new starts only from a shipped'


def _to_inside_checkout(tmp_path, env, shipped, sample, cli):
    fake = tmp_path / 'fake'
    (fake / 'sinterlib').mkdir(parents=True)
    (fake / 'sinter.py').write_text('', encoding='utf-8')
    return ['acme', '--to', str(fake / 'systems' / 'acme')], 'Sinter checkout'


def _to_not_empty(tmp_path, env, shipped, sample, cli):
    target = tmp_path / 'own' / 'busy'
    target.mkdir(parents=True)
    (target / 'keep.txt').write_text('mine', encoding='utf-8')
    return ['acme', '--to', str(target)], 'not empty'


def _name_registered(tmp_path, env, shipped, sample, cli):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    return ['sample', '--to', str(tmp_path / 'own' / 'x')], 'registered'


def _bad_slug(tmp_path, env, shipped, sample, cli):
    return ['Acme_1', '--to', str(tmp_path / 'own' / 'x')], 'slug'


@pytest.mark.parametrize('case', [_name_sinter, _from_registered, _to_inside_checkout, _to_not_empty,
                                  _name_registered, _bad_slug], ids=lambda case: case.__name__.strip('_'))
def test_new_refuses(tmp_path, env, shipped, sample, cli, case):
    args, cause = case(tmp_path, env, shipped, sample, cli)
    target = args[args.index('--to') + 1]
    path = machine_list_path(env)
    before = path.read_bytes() if path.exists() else None
    existed = _listing(Path(target))
    code, _, err = cli(env, 'new', *args)
    assert code == 2
    assert cause in err
    assert 'Traceback' not in err
    assert (path.read_bytes() if path.exists() else None) == before
    assert _listing(Path(target)) == existed


def test_release_refuses_a_change_without_a_version_bump(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    css = folder / 'build' / 'tokens.css'
    css.write_text(css.read_text(encoding='utf-8') + '/* tweak */\n', encoding='utf-8')
    before = (folder / MANIFEST).read_bytes()
    code, _, err = cli(env, 'release', 'acme')
    assert code == 2
    assert 'build/tokens.css' in err and 'version' in err
    assert (folder / MANIFEST).read_bytes() == before


def test_release_after_bump_rehashes(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    css = folder / 'build' / 'tokens.css'
    css.write_text(css.read_text(encoding='utf-8') + '/* tweak */\n', encoding='utf-8')
    _set_version(folder, '0.2.0')
    code, out, err = cli(env, 'release', 'acme')
    assert code == 0, err
    assert out.strip() == 'released acme 0.2.0'
    assert _manifest(folder)['released'] == '0.2.0'
    assert verify(folder) == []


def test_version_only_release_is_allowed(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    _set_version(folder, '0.1.1')
    code, out, err = cli(env, 'release', 'acme')
    assert code == 0, err
    assert out.strip() == 'released acme 0.1.1'
    assert _manifest(folder)['released'] == '0.1.1'
    assert verify(folder) == []


def test_release_with_nothing_changed(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    before = (folder / MANIFEST).read_bytes()
    code, out, _ = cli(env, 'release', 'acme')
    assert code == 0
    assert out.strip() == 'nothing changed: acme 0.1.0'
    assert (folder / MANIFEST).read_bytes() == before


def test_release_refuses_shipped_and_lower_version(tmp_path, env, shipped, cli):
    code, _, err = cli(env, 'release', 'sinter')
    assert code == 2
    assert "Sinter's own is released by mods/build/make_themes.py" in err
    folder = _start(env, tmp_path, cli)
    _set_version(folder, '0.2.0')
    assert cli(env, 'release', 'acme')[0] == 0
    _set_version(folder, '0.1.5')
    code, _, err = cli(env, 'release', 'acme')
    assert code == 2
    assert '0.1.5' in err and '0.2.0' in err
    assert _manifest(folder)['released'] == '0.2.0'


def test_release_refuses_unknown_and_gone_folder(tmp_path, env, shipped, cli):
    code, _, err = cli(env, 'release', 'nothing')
    assert code == 2 and 'nothing' in err
    folder = _start(env, tmp_path, cli)
    shutil.rmtree(folder)
    code, _, err = cli(env, 'release', 'acme')
    assert code == 2 and 'gone' in err


def test_release_refuses_a_dropped_required_token(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    css = folder / 'build' / 'tokens.css'
    lines = css.read_text(encoding='utf-8').splitlines(keepends=True)
    css.write_text(''.join(line for line in lines if '--radius-2:' not in line), encoding='utf-8')
    _set_version(folder, '0.2.0')
    before = (folder / MANIFEST).read_bytes()
    code, _, err = cli(env, 'release', 'acme')
    assert code == 2
    assert '--radius-2' in err
    assert (folder / MANIFEST).read_bytes() == before


def test_release_refuses_a_python_file_missing_a_constant(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    python_file = folder / 'build' / 'design_tokens.py'
    lines = python_file.read_text(encoding='utf-8').splitlines(keepends=True)
    python_file.write_text(''.join(line for line in lines if not line.startswith('RADIUS_2 = ')), encoding='utf-8')
    _set_version(folder, '0.2.0')
    before = (folder / MANIFEST).read_bytes()
    code, _, err = cli(env, 'release', 'acme')
    assert code == 2
    assert 'build/design_tokens.py' in err and 'RADIUS_2' in err
    assert (folder / MANIFEST).read_bytes() == before


def test_release_skips_system_litter_in_fonts(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    for litter in ('.DS_Store', 'Thumbs.db', 'desktop.ini'):
        (folder / 'fonts' / litter).write_bytes(b'litter')
    _set_version(folder, '0.2.0')
    code, _, err = cli(env, 'release', 'acme')
    assert code == 0, err
    assert sorted(_manifest(folder)['fonts']['files']) == sorted(
        f'fonts/{path.name}' for path in (shipped / 'sinter' / 'fonts').iterdir())
    assert verify(folder) == []


def test_release_keeps_non_ascii_text_unescaped(tmp_path, env, shipped, cli):
    folder = _start(env, tmp_path, cli)
    data = _manifest(folder)
    word = 'caf' + chr(0xe9)  # non-ASCII, kept out of the source
    data.update(description=f'acme: {word} colours', version='0.2.0')
    (folder / MANIFEST).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    assert cli(env, 'release', 'acme')[0] == 0
    text = (folder / MANIFEST).read_text(encoding='utf-8')
    assert f'{word} colours' in text and 'u00e9' not in text


def test_new_into_an_existing_empty_folder(tmp_path, env, shipped, cli):
    folder = tmp_path / 'own' / 'acme'
    folder.mkdir(parents=True)
    assert cli(env, 'new', 'acme', '--to', str(folder))[0] == 0
    assert verify(folder) == []


def test_new_rollback_restores_the_empty_folder(tmp_path, env, shipped, cli, monkeypatch):
    import design_system_core

    def fail(*_):
        raise OSError('disk full')
    monkeypatch.setattr(design_system_core, 'write_machine_list', fail)
    folder = tmp_path / 'own' / 'acme'
    folder.mkdir(parents=True)
    code, _, err = cli(env, 'new', 'acme', '--to', str(folder))
    assert code == 2 and 'disk full' in err
    assert folder.is_dir() and list(folder.iterdir()) == []
    assert read_machine_list(env) == {}


def test_new_to_a_file_refused(tmp_path, env, shipped, cli):
    target = tmp_path / 'own' / 'afile'
    target.parent.mkdir(parents=True)
    target.write_bytes(b'mine')
    code, _, err = cli(env, 'new', 'acme', '--to', str(target))
    assert code == 2 and 'afile' in err and 'Traceback' not in err
    assert target.read_bytes() == b'mine'
    assert read_machine_list(env) == {}


def test_design_system_old_name_alias(tmp_path, env, shipped, monkeypatch):
    """The shipped system's earlier name still names it: find_source and `new --from` take it (neutral old name)."""
    import design_system_core as core
    import design_system_owner as owner
    monkeypatch.setattr(core, 'OLD_DESIGN_SYSTEM', 'oldname')
    assert core.find_source('oldname', env) == ('shipped', shipped / core.SHIPPED_DESIGN_SYSTEM)
    assert core.find_source(core.SHIPPED_DESIGN_SYSTEM, env)[0] == 'shipped'
    folder = tmp_path / 'own' / 'acme'
    owner.new_system('acme', folder, 'oldname', env)
    assert _manifest(folder)['name'] == 'acme' and verify(folder) == []
    with pytest.raises(core.Refused):
        core.find_source('nothing-by-that-name', env)
