"""design_system.py list/show/register/forget: output lines, refusals, the machine list never rewritten when bad."""
import shutil
from pathlib import Path

import pytest

from design_system_core import machine_list_path, read_machine_list


def test_list_shows_sinter_shipped_ok(env, shipped, shipped_version, cli):
    code, out, err = cli(env, 'list')
    assert (code, err) == (0, '')
    assert out.splitlines() == [f'sinter {shipped_version} shipped web,python ok']


def test_list_with_nothing_says_so(env, cli):
    assert cli(env, 'list') == (0, 'no design systems on this machine\n', '')


def test_usage_error_returns_2(env, cli):
    code, _, err = cli(env, 'no-such-command')
    assert code == 2 and err


def test_show_lists_guidance_paths_that_exist(env, shipped, shipped_version, cli):
    code, out, _ = cli(env, 'show', 'sinter')
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == f'sinter {shipped_version} (shipped)'
    assert 'platforms: web build/tokens.css, python build/design_tokens.py' in lines
    start = lines.index('Read first:') + 1
    paths = [Path(line) for line in lines[start:start + 3]]
    guidance = (shipped / 'sinter' / 'guidance').resolve()
    assert len(paths) == 3
    for path in paths:
        assert path.is_absolute() and path.is_file() and path.resolve().parent == guidance, path
    fonts = [Path(line.removeprefix('fonts: ')) for line in lines if line.startswith('fonts: ')]
    assert [path.name for path in fonts] == ['OFL.txt', 'Inter-OFL.txt']  # a line per licence: JetBrains Mono, Inter
    assert all(path.is_absolute() and path.is_file() for path in fonts)


def test_register_then_list_then_forget(env, shipped, shipped_version, sample, cli):
    code, _, err = cli(env, 'register', 'sample', str(sample))
    assert (code, err) == (0, '')
    assert read_machine_list(env) == {'sample': str(sample.resolve())}
    code, out, _ = cli(env, 'list')
    assert code == 0
    assert out.splitlines() == [f'sinter {shipped_version} shipped web,python ok',
                                'sample 0.1.0 registered web,python ok']
    assert cli(env, 'forget', 'sample')[0] == 0
    assert read_machine_list(env) == {}


def _shipped_name(tmp_path, env, shipped, sample, cli):
    folder = tmp_path / 'own' / 'sinter'
    shutil.copytree(shipped / 'sinter', folder)
    return ['sinter', str(folder)], 'shipped'


def _inside_checkout(tmp_path, env, shipped, sample, cli):
    fake = tmp_path / 'fake'
    (fake / 'sinterlib').mkdir(parents=True)
    (fake / 'sinter.py').write_text('', encoding='utf-8')
    folder = fake / 'systems' / 'sample'
    shutil.copytree(sample, folder)
    return ['sample', str(folder)], 'checkout'


def _changed_build_file(tmp_path, env, shipped, sample, cli):
    path = sample / 'build' / 'tokens.css'
    path.write_text(path.read_text(encoding='utf-8') + '/* edited */\n', encoding='utf-8')
    return ['sample', str(sample)], 'build/tokens.css'


def _name_mismatch(tmp_path, env, shipped, sample, cli):
    return ['acme', str(sample)], 'design-system.json'


def _already_registered(tmp_path, env, shipped, sample, cli):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    again = tmp_path / 'own' / 'again'
    shutil.copytree(sample, again)
    return ['sample', str(again)], 'already registered'


@pytest.mark.parametrize('case', [_shipped_name, _inside_checkout, _changed_build_file, _name_mismatch,
                                  _already_registered], ids=lambda case: case.__name__.strip('_'))
def test_register_refuses(tmp_path, env, shipped, sample, cli, case):
    args, cause = case(tmp_path, env, shipped, sample, cli)
    path = machine_list_path(env)
    before = path.read_bytes() if path.exists() else None
    code, _, err = cli(env, 'register', *args)
    assert code == 2
    assert cause in err
    assert 'Traceback' not in err
    assert (path.read_bytes() if path.exists() else None) == before


def test_list_marks_a_moved_folder_missing(env, shipped, sample, cli):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    shutil.rmtree(sample)
    code, out, _ = cli(env, 'list')
    assert code == 0
    line = out.splitlines()[1]
    assert line.startswith('sample ') and ' registered ' in line
    assert line.endswith(f'missing: {sample.resolve().as_posix()}')


@pytest.mark.parametrize('content', [b'[1, 2]', b'{not json'])
def test_corrupt_machine_list_is_refused_not_rewritten(env, shipped, sample, cli, content):
    path = machine_list_path(env)
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    for args in (['list'], ['register', 'sample', str(sample)], ['forget', 'sample']):
        code, _, err = cli(env, *args)
        assert code == 2, args
        assert 'design-systems.json' in err, args
        assert path.read_bytes() == content, args


def test_unknown_show_names_list_and_register(env, shipped, cli):
    code, out, err = cli(env, 'show', 'acme')
    assert code == 2
    assert 'list' in err and 'register' in err
