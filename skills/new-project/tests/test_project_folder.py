"""Synthetic folders only. The checkout containing pytest's temp tree is outside the fictional volume."""
import importlib.util
import os
from pathlib import Path
import re
import stat
import sys

import pytest

spec = importlib.util.spec_from_file_location('project_folder', Path(__file__).parents[1] / 'skill/project_folder.py')
folder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(folder)
BRIEF = '# Example\nCafé\n'.encode()
START = 'SINTER-START.md'


@pytest.fixture
def parent(tmp_path, monkeypatch):
    if os.name != 'nt' and not sys.platform.startswith('linux'):
        pytest.skip('This platform has no local volume check.')
    root = tmp_path / 'volume'
    parent = root / 'Ideas and sketches' / 'Projects'
    parent.mkdir(parents=True)
    ancestors = folder._ancestors

    def synthetic(path):
        assert path.is_relative_to(root)
        return [p for p in ancestors(path) if p.is_relative_to(root)]

    monkeypatch.setattr(folder, '_ancestors', synthetic)
    for key in folder._CONFIG:
        monkeypatch.delenv(key, raising=False)
    return parent


def test_preview_and_create(parent):
    token = folder.preview(parent, 'oak2', BRIEF)
    assert re.fullmatch('[0-9a-f]{64}', token)
    assert folder.preview(parent, 'oak2', BRIEF) == token
    assert list(parent.iterdir()) == []
    target = folder.create(parent, 'oak2', BRIEF, token)
    assert target == parent / 'oak2'
    assert list(target.iterdir()) == [target / START]
    assert (target / START).read_bytes() == BRIEF
    with pytest.raises((ValueError, OSError)):
        folder.create(parent, 'oak2', BRIEF, token)
    assert (target / START).read_bytes() == BRIEF


def test_binding_and_replacement(parent):
    token = folder.preview(parent, 'oak', BRIEF)
    for args in [(parent, 'oak', BRIEF + b' ', token), (parent, 'elm', BRIEF, token),
                 (parent.parent, 'oak', BRIEF, token), (parent, 'oak', BRIEF, 'x' * 64)]:
        with pytest.raises(ValueError):
            folder.create(*args)
    assert not (parent.parent / 'oak').exists() and not list(parent.iterdir())
    parent.rename(parent.with_name('old'))
    parent.mkdir()
    with pytest.raises(ValueError):
        folder.create(parent, 'oak', BRIEF, token)
    assert not list(parent.iterdir())


def test_unknown_locality(parent, monkeypatch):
    monkeypatch.setattr(folder, '_local', lambda *args: False)
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)


@pytest.mark.parametrize('name', ['', '.', '..', 'New', 'e.l', 'a/b', 'a\\b', 'o:k', '1a', 'a ', 'ä', 'a\n',
                                  'con', 'com1', 'lpt9', 'prn', 'aux', 'nul', 'sinter', 'appdata', 'a' * 256, None])
def test_bad_name(parent, name):
    with pytest.raises(ValueError):
        folder.preview(parent, name, BRIEF)


@pytest.mark.parametrize('brief', [None, '', b'', b'\xff', b'\0', pytest.param(b'X' * 65537, id='oversize')])
def test_invalid_brief(parent, brief):
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', brief)


@pytest.mark.parametrize('name', ['.claude', '.CODEX', '.git', '.sinter', '.gemini', '.config', '.pi',
                                  'AppData', 'Sinter', 'Sinter-dev', 'custom'])
def test_protected_parent(parent, name, monkeypatch):
    bad = parent / name
    (bad / 'projects').mkdir(parents=True)
    if name == 'custom':
        monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(bad))
    with pytest.raises(ValueError):
        folder.preview(bad / 'projects', 'oak', BRIEF)


def test_invalid_paths(parent):
    for path in (Path('relative'), parent / '..', parent / 'missing', str(parent)):
        with pytest.raises((ValueError, OSError)):
            folder.preview(path, 'oak', BRIEF)


def test_unc_and_device_paths_refused_before_any_probe(monkeypatch):
    monkeypatch.setattr(folder, '_pin', lambda *a: pytest.fail('nonlocal lookup'))
    for remote in ('//example.invalid/shared/root', '//?/C:/Projects', '//./C:/Projects'):
        with pytest.raises(ValueError):
            folder.preview(Path(remote), 'oak', BRIEF)


def test_bare_git_ancestor(parent):
    (parent.parent / 'HEAD').touch()
    (parent.parent / 'objects').mkdir()
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)


def test_custom_state_root_added_after_preview(parent, monkeypatch):
    token = folder.preview(parent, 'oak', BRIEF)
    monkeypatch.setenv('SINTER_PI_STATE', str(parent.parent))
    with pytest.raises(ValueError):
        folder.create(parent, 'oak', BRIEF, token)
    assert not list(parent.iterdir())


def test_unknown_access_is_not_absence(parent, monkeypatch):
    real = Path.lstat

    def denied(path):
        if path == parent / '.git':
            raise PermissionError
        return real(path)

    monkeypatch.setattr(Path, 'lstat', denied)
    with pytest.raises(PermissionError):
        folder.preview(parent, 'oak', BRIEF)


@pytest.mark.parametrize('marker', ['.git', 'sinter.py', '.sinter', 'SINTER-START.md'])
def test_ancestor_marker_after_preview(parent, marker):
    token = folder.preview(parent, 'oak', BRIEF)
    (parent.parent / marker).touch()
    with pytest.raises(ValueError):
        folder.create(parent, 'oak', BRIEF, token)
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)
    assert not list(parent.iterdir())


def test_repository_directory_and_existing_target(parent):
    token = folder.preview(parent, 'oak', BRIEF)
    (parent / 'oak').write_bytes(b'keep')
    with pytest.raises((ValueError, OSError)):
        folder.create(parent, 'oak', BRIEF, token)
    assert (parent / 'oak').read_bytes() == b'keep'
    (parent / '.git').mkdir()
    with pytest.raises(ValueError):
        folder.preview(parent, 'elm', BRIEF)


def test_link_and_dangling_collision(parent):
    alias = parent.parent / 'link'
    try:
        alias.symlink_to(parent, target_is_directory=True)
        (parent / 'oak').symlink_to(parent / 'absent')
    except OSError:
        pytest.skip('No local symlink privilege')
    for path in (alias, parent):
        with pytest.raises((ValueError, OSError)):
            folder.preview(path, 'oak', BRIEF)


@pytest.mark.parametrize('link', [True, False], ids=['symlink', 'other-reparse'])
def test_linked_ancestor(parent, monkeypatch, link):
    from types import SimpleNamespace
    actual = Path.lstat

    def attributes(path):
        info = actual(path)
        if path == parent.parent:
            return SimpleNamespace(st_mode=stat.S_IFLNK if link else info.st_mode, st_file_attributes=0 if link else 0x400)
        return info

    monkeypatch.setattr(Path, 'lstat', attributes)
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)


def test_partial_collision_never_overwritten(parent, monkeypatch):
    token = folder.preview(parent, 'oak', BRIEF)
    write = folder._write

    def race(*args):
        (parent / 'oak' / START).write_bytes(b'already here')
        write(*args)

    monkeypatch.setattr(folder, '_write', race)
    with pytest.raises(folder.PartialCreation) as failure:
        folder.create(parent, 'oak', BRIEF, token)
    assert failure.value.path == parent / 'oak'
    assert (parent / 'oak' / START).read_bytes() == b'already here'


def test_failed_flush_no_cleanup_or_retry(parent, monkeypatch):
    token = folder.preview(parent, 'oak', BRIEF)

    def fail(fd):
        raise OSError('simulated disk failure')

    monkeypatch.setattr(os, 'fsync', fail)
    with pytest.raises(folder.PartialCreation):
        folder.create(parent, 'oak', BRIEF, token)
    assert (parent / 'oak' / START).exists()
    with pytest.raises((ValueError, OSError)):
        folder.create(parent, 'oak', BRIEF, token)


def test_disappearing_artifact_reported(parent, monkeypatch):
    token = folder.preview(parent, 'oak', BRIEF)
    # Simulate a successful write immediately followed by an empty directory.
    monkeypatch.setattr(folder, '_write', lambda *args: None)
    with pytest.raises(folder.PartialCreation):
        folder.create(parent, 'oak', BRIEF, token)
    assert not list((parent / 'oak').iterdir())


def test_parent_swap_during_creation(parent, monkeypatch):
    token = folder.preview(parent, 'oak', BRIEF)
    mkdir = os.mkdir
    moved = parent.with_name('moved')

    def race(*args, **kwargs):
        if os.name == 'nt':
            with pytest.raises(PermissionError):
                parent.rename(moved)
        else:
            parent.rename(moved)
            mkdir(parent)
        mkdir(*args, **kwargs)

    monkeypatch.setattr(os, 'mkdir', race)
    if os.name == 'nt':
        assert folder.create(parent, 'oak', BRIEF, token) == parent / 'oak'
        parent.rename(moved)  # handles released
        assert (moved / 'oak' / START).read_bytes() == BRIEF
    else:
        with pytest.raises(folder.PartialCreation):
            folder.create(parent, 'oak', BRIEF, token)
        assert not list(parent.iterdir())
        assert not list((moved / 'oak').iterdir())


def test_empty_replacement_before_pin(parent, monkeypatch):
    token = folder.preview(parent, 'oak', BRIEF)
    pin = folder._pin

    def swap(stack, path, previous):
        if path == parent / 'oak':
            path.rename(parent / 'original')
            path.mkdir()
        return pin(stack, path, previous)

    monkeypatch.setattr(folder, '_pin', swap)
    with pytest.raises(folder.PartialCreation) as failed:
        folder.create(parent, 'oak', BRIEF, token)
    if (parent / 'original').exists():
        assert not list((parent / 'original').iterdir())
    else:
        assert os.name == 'nt' and failed.value.__cause__.winerror == 32  # parent already pinned
    assert not list((parent / 'oak').iterdir())


@pytest.mark.parametrize('marker', ['.claude/session-roles', '.claude/rules/sessions.md', 'docs/backup.md'])
def test_existing_non_git_project_blocks_both_stages(parent, marker):
    token = folder.preview(parent, 'oak', BRIEF)
    item = parent.parent / marker
    if marker.endswith('.md'):
        item.parent.mkdir(parents=True)
        item.touch()
    else:
        item.mkdir(parents=True)
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)
    with pytest.raises(ValueError):
        folder.create(parent, 'oak', BRIEF, token)
    assert not list(parent.iterdir())


@pytest.mark.parametrize('marker', ['.claude', '.claude/rules', 'docs'])
def test_uncertain_survey_marker_refused(parent, marker):
    item = parent / marker
    item.parent.mkdir(exist_ok=True)
    item.touch()
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)


def link_config(alias, target):
    if os.name == 'nt':
        import _winapi
        _winapi.CreateJunction(str(target), str(alias))
    else:
        alias.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize('suffix', ['', 'projects'])
def test_config_alias_and_sibling_controls(parent, monkeypatch, suffix):
    alias = parent.parent / 'tools'
    target = parent / 'configuration'
    projects = target / 'projects'
    projects.mkdir(parents=True)
    sibling = parent / 'other'
    sibling.mkdir()
    token = folder.preview(projects, 'oak', BRIEF)
    link_config(alias, target)
    monkeypatch.setenv('CODEX_HOME', str(alias / suffix))
    with pytest.raises(ValueError):
        folder.preview(projects, 'oak', BRIEF)
    with pytest.raises(ValueError):
        folder.create(projects, 'oak', BRIEF, token)
    assert list(projects.iterdir()) == []
    other = folder.preview(sibling, 'oak', BRIEF)
    child = folder.create(sibling, 'oak', BRIEF, other)
    assert (child / START).read_bytes() == BRIEF


def test_config_alias_missing_suffix(parent, monkeypatch):
    alias = parent.parent / 'tools'
    link_config(alias, parent)
    monkeypatch.setenv('SINTER_HOME', str(alias / 'future'))
    with pytest.raises(ValueError):
        folder.preview(parent, 'future', BRIEF)
    assert not list(parent.iterdir())


def test_unreadable_root_cannot_be_assumed_safe(parent, monkeypatch):
    root = parent.parent / 'tools'
    root.mkdir()
    token = folder.preview(parent, 'oak', BRIEF)
    monkeypatch.setenv('PI_CODING_AGENT_DIR', str(root))
    original = Path.lstat

    def denied(path):
        if path == root:
            raise PermissionError
        return original(path)

    monkeypatch.setattr(Path, 'lstat', denied)
    with pytest.raises(PermissionError):
        folder.preview(parent, 'oak', BRIEF)
    with pytest.raises(PermissionError):
        folder.create(parent, 'oak', BRIEF, token)
    assert list(parent.iterdir()) == []


def test_ambiguous_configuration_root_refused_before_lookups(parent, monkeypatch):
    monkeypatch.setenv('XDG_CONFIG_HOME', '//example.invalid/share/config')
    monkeypatch.setattr(Path, 'lstat', lambda *a: pytest.fail('remote probe'))
    with pytest.raises(ValueError):
        folder.preview(parent, 'oak', BRIEF)
