"""j412 item 2: INSTALL.md "What the install writes" is generated from settings/shared.json, the machine lists and the
hooks/ and agents/ folders (sinterlib/install_doc.py); `sinter.py install-doc` rewrites the block, `--check` finds drift."""
import json
import shutil

import pytest

from helpers import ROOT, installer
from sinterlib import config, install_doc

SETUP_SKILL = ROOT / '.claude' / 'skills' / 'setup-sinter' / 'SKILL.md'


def copy_of_sinter(tmp_path):
    """The parts render() reads, plus INSTALL.md: a tmp copy, never the real clone or home."""
    folder = tmp_path / 'sinter'
    for name in ('settings', 'machines', 'hooks', 'agents'):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copyfile(ROOT / 'INSTALL.md', folder / 'INSTALL.md')
    return folder


def add_env(folder, name, value):
    path = folder / 'settings' / 'shared.json'
    shared = json.loads(path.read_text(encoding='utf-8'))
    shared['env'][name] = value
    path.write_text(json.dumps(shared, indent=2), encoding='utf-8')


def run(folder, *args):
    return installer().main(['install-doc', *args], env={}, sinter_dir=folder)


def test_install_md_block_is_the_rendered_one():
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    assert install_doc.current_block(text) == install_doc.render(ROOT)


def test_a_shared_key_with_no_reason_is_refused_naming_it(tmp_path):
    folder = copy_of_sinter(tmp_path)
    add_env(folder, 'SINTER_NEW_THING', '1')
    with pytest.raises(config.Refusal, match='env.SINTER_NEW_THING'):
        install_doc.render(folder)
    folder = copy_of_sinter(tmp_path / 'second')
    path = folder / 'settings' / 'shared.json'
    shared = json.loads(path.read_text(encoding='utf-8'))
    shared['brandNewKey'] = True
    path.write_text(json.dumps(shared), encoding='utf-8')
    with pytest.raises(config.Refusal, match='brandNewKey'):
        install_doc.render(folder)


def test_an_added_key_renders_with_its_value_and_reason(tmp_path, monkeypatch):
    folder = copy_of_sinter(tmp_path)
    add_env(folder, 'SINTER_NEW_THING', '7')
    monkeypatch.setitem(install_doc.REASONS, 'env.SINTER_NEW_THING', 'a reason for the test')
    [line] = [line for line in install_doc.render(folder).splitlines() if 'env.SINTER_NEW_THING' in line]
    assert '`"7"`' in line and 'a reason for the test' in line, line


def test_missing_or_doubled_markers_are_refused_and_the_file_is_unchanged(tmp_path, capsys):
    folder = copy_of_sinter(tmp_path)
    path = folder / 'INSTALL.md'
    original = path.read_text(encoding='utf-8')
    for broken in (original.replace(install_doc.END, ''), original.replace(install_doc.START, ''),
                   original.replace(install_doc.END, install_doc.END + '\n' + install_doc.END),
                   # end before start; start not on a line of its own (review M5, M3)
                   original.replace(install_doc.START, '@@').replace(install_doc.END, install_doc.START)
                   .replace('@@', install_doc.END),
                   original.replace(install_doc.START + '\n', install_doc.START + ' ')):
        path.write_text(broken, encoding='utf-8')
        before = path.read_bytes()
        assert run(folder) == 1
        assert path.read_bytes() == before
        assert 'marker' in capsys.readouterr().out


def test_check_names_drift_and_the_rewrite_ends_it(tmp_path, capsys):
    folder = copy_of_sinter(tmp_path)
    assert run(folder, '--check') == 0
    capsys.readouterr()
    add_env(folder, 'PYTHON_BASIC_REPL', '0')
    before = (folder / 'INSTALL.md').read_bytes()
    assert run(folder, '--check') == 1
    out = capsys.readouterr().out
    assert 'out of date' in out and 'PYTHON_BASIC_REPL' in out, out
    assert (folder / 'INSTALL.md').read_bytes() == before
    assert run(folder) == 0
    assert run(folder, '--check') == 0
    text = (folder / 'INSTALL.md').read_text(encoding='utf-8')
    assert text.count(install_doc.START) == 1 and text.count(install_doc.END) == 1
    assert text.split(install_doc.END, 1)[1] == before.decode('utf-8').split(install_doc.END, 1)[1]


def test_the_keys_guided_setup_drops_are_the_ones_its_skill_offers():
    skill = ' '.join(SETUP_SKILL.read_text(encoding='utf-8').split())
    for key in install_doc.DROPPABLE_AT_SETUP:
        assert f'Drop also puts `{key}` in `settings_remove`' in skill, key
