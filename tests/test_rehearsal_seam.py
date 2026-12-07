"""Rehearsal seam (j310 T3): honoured only when every condition holds; fakes doctor's drive list and nothing else.
Confined (conftest CONFINED_PREFIXES): every home root sits under a temp folder."""
import os
import sys
from pathlib import Path

import pytest

from sinterlib import doctor, rehearsal_seam

pytestmark = pytest.mark.usefixtures('confine_roots')

NONCE = 'n-4242'


def make_stage(parent: Path, name: str = 'stamp', nonce: str = NONCE, marker: bool = True) -> Path:
    stage = parent / name
    (stage / rehearsal_seam.HOME_NAME).mkdir(parents=True)
    if marker:
        (stage / rehearsal_seam.MARKER).write_text(nonce + '\n', encoding='utf-8')
    return stage


def seam_env(stage: Path, nonce: str | None = NONCE) -> dict[str, str]:
    env = {rehearsal_seam.ENV_STAGE: str(stage)}
    if nonce is not None:
        env[rehearsal_seam.ENV_NONCE] = nonce
    return env


@pytest.fixture
def parent(tmp_path):
    return tmp_path / rehearsal_seam.PARENT_NAME


def test_confinement_is_active(confine_roots, tmp_path_factory):
    assert confine_roots is not None
    base = tmp_path_factory.getbasetemp().resolve()
    for name in ('HOME', 'USERPROFILE', 'CLAUDE_CONFIG_DIR'):
        assert Path(os.environ[name]).resolve().is_relative_to(base)
    assert Path.home().resolve().is_relative_to(base)


def test_seam_honoured_only_when_every_condition_holds(parent):
    stage = make_stage(parent)
    assert rehearsal_seam.stage_root(seam_env(stage), stage / rehearsal_seam.HOME_NAME, parent) == stage


def test_seam_honoured_with_default_parent_from_the_function(parent, monkeypatch):
    stage = make_stage(parent)
    monkeypatch.setattr(rehearsal_seam, 'rehearsal_parent', lambda: parent)
    assert rehearsal_seam.stage_root(seam_env(stage), stage / rehearsal_seam.HOME_NAME) == stage


def test_no_default_parent_off_windows_ignores_the_seam(parent, monkeypatch):
    stage = make_stage(parent)
    monkeypatch.setattr(rehearsal_seam, 'rehearsal_parent', lambda: None)
    assert rehearsal_seam.stage_root(seam_env(stage), stage / rehearsal_seam.HOME_NAME) is None


@pytest.mark.parametrize('miss', ['no_env', 'no_nonce', 'wrong_nonce', 'empty_nonce', 'no_marker', 'home_elsewhere',
                                  'nested_deeper', 'other_parent', 'dot_dot', 'nul_in_name'])
def test_seam_ignored_on_any_miss(miss, parent, tmp_path):
    stage = make_stage(parent, nonce='' if miss == 'empty_nonce' else NONCE, marker=miss != 'no_marker')
    home = stage / rehearsal_seam.HOME_NAME
    env = seam_env(stage)
    if miss == 'no_env':
        env = {}
    elif miss == 'no_nonce':
        env = seam_env(stage, None)
    elif miss == 'wrong_nonce':
        env = seam_env(stage, 'other')
    elif miss == 'empty_nonce':
        env = seam_env(stage, '')
    elif miss == 'home_elsewhere':
        home = tmp_path / 'real home'
        home.mkdir()
    elif miss == 'nested_deeper':
        stage = make_stage(parent / 'one-deeper')
        env, home = seam_env(stage), stage / rehearsal_seam.HOME_NAME
    elif miss == 'other_parent':
        stage = make_stage(tmp_path / 'elsewhere')
        env, home = seam_env(stage), stage / rehearsal_seam.HOME_NAME
    elif miss == 'dot_dot':  # <parent>/.. passes a textual parent check; marker and home made where it lands
        (tmp_path / rehearsal_seam.MARKER).write_text(NONCE + '\n', encoding='utf-8')
        (tmp_path / rehearsal_seam.HOME_NAME).mkdir()
        stage = Path(str(parent) + os.sep + '..')
        env, home = seam_env(stage), stage / rehearsal_seam.HOME_NAME
    elif miss == 'nul_in_name':  # reading the marker raises ValueError
        stage = parent / ('st' + chr(0) + 'age')
        env, home = seam_env(stage), stage / rehearsal_seam.HOME_NAME
    assert rehearsal_seam.stage_root(env, home, parent) is None


def test_stage_root_without_env_touches_nothing(tmp_path, monkeypatch):
    def refuse():
        raise AssertionError('rehearsal_parent called')
    monkeypatch.setattr(rehearsal_seam, 'rehearsal_parent', refuse)
    assert rehearsal_seam.stage_root({}, tmp_path / 'home') is None
    assert rehearsal_seam.stage_root({rehearsal_seam.ENV_STAGE: ''}, tmp_path / 'home') is None


@pytest.mark.skipif(sys.platform != 'win32', reason='the system drive is read on Windows only')
def test_rehearsal_parent_is_the_system_drive_folder():
    found = rehearsal_seam.rehearsal_parent()
    assert found is not None and found.name == rehearsal_seam.PARENT_NAME
    assert found.parent == Path(found.anchor) and found.drive


def test_rehearsal_parent_is_none_off_windows():
    assert rehearsal_seam.rehearsal_parent('linux') is None
    assert rehearsal_seam.rehearsal_parent('darwin') is None


class BrokenWindll:
    @property
    def kernel32(self):
        raise OSError('kernel32 unavailable')


def test_rehearsal_parent_is_none_when_the_system_call_fails(monkeypatch):
    import ctypes
    monkeypatch.setattr(ctypes, 'windll', BrokenWindll(), raising=False)
    assert rehearsal_seam.rehearsal_parent('win32') is None


def test_real_home_with_env_and_marker_is_ignored(parent, tmp_path, monkeypatch):
    stage = make_stage(parent)
    real_home = tmp_path / 'users' / 'someone'
    real_home.mkdir(parents=True)
    monkeypatch.setattr(rehearsal_seam, 'rehearsal_parent', lambda: parent)
    env = {**seam_env(stage), 'USERPROFILE': str(real_home)}
    assert rehearsal_seam.stage_root(env, real_home) is None
    assert doctor.default_probes(env).drives is doctor.fixed_drives


def test_fake_drives_are_the_sorted_folders(parent):
    stage = make_stage(parent)
    for name in ('D', 'C', 'E'):
        (stage / 'drives' / name).mkdir(parents=True)
    (stage / 'drives' / 'file.txt').write_text('x', encoding='utf-8')
    assert rehearsal_seam.fake_drives(stage) == [stage / 'drives' / name for name in ('C', 'D', 'E')]


def test_fake_drives_without_a_drives_folder_is_empty(parent):
    assert rehearsal_seam.fake_drives(make_stage(parent)) == []


def test_doctor_drives_come_from_the_stage_under_the_seam(parent, monkeypatch):
    stage = make_stage(parent)
    (stage / 'drives' / 'Z').mkdir(parents=True)
    monkeypatch.setattr(rehearsal_seam, 'rehearsal_parent', lambda: parent)
    env = {**seam_env(stage), 'USERPROFILE': str(stage / rehearsal_seam.HOME_NAME)}
    assert doctor.default_probes(env).drives() == [stage / 'drives' / 'Z']


def test_doctor_drives_are_fixed_drives_without_the_seam(tmp_path):
    env = {'USERPROFILE': str(tmp_path / 'home')}
    assert doctor.default_probes(env).drives is doctor.fixed_drives
