"""The install plan's Defender / Dev Drive offer at its seam: fake PowerShell runner, fake volume reader."""
import json
import sys
from types import SimpleNamespace

import pytest

from helpers import World
from sinterlib import config, devmachine


class Fakes:
    def __init__(self, answer='True\r\n', file_systems=None):
        self.answer, self.file_systems = answer, {'C:\\': 'NTFS'} if file_systems is None else file_systems
        self.commands, self.volumes = [], []

    def runner(self, args):
        self.commands.append(args)
        return self.answer

    def volume_reader(self, root):
        self.volumes.append(root)
        return self.file_systems.get(root)


def offer(fakes, drives=('C:/Dev/Sinter', 'c:/Dev'), platform='win32'):
    return devmachine.defender_offer(list(drives), fakes.runner, fakes.volume_reader, platform)


def test_scanning_on_and_ntfs_offers_once_per_drive():
    fakes = Fakes(file_systems={'C:\\': 'NTFS', 'D:\\': 'NTFS'})
    lines = offer(fakes, ('C:/Dev/Sinter', 'c:\\Dev', 'D:/Work'))
    assert lines[0].startswith('Windows Defender scans C: and D: in real time.')
    assert devmachine.REPORT_SCRIPT in lines[0] and 'changes no antivirus setting' in lines[0]
    assert devmachine.DEV_DRIVE_PAGE in lines[1] and '"defender_offer": false' in lines[1]
    assert fakes.volumes == ['C:\\', 'D:\\']
    assert fakes.commands == [['-Command', devmachine.REAL_TIME_QUERY]]


def test_scanning_off_says_nothing():
    assert offer(Fakes(answer='False\r\n')) == []


def test_runner_failure_says_nothing():
    assert offer(Fakes(answer=None)) == []


def test_dev_drive_refs_says_nothing():
    assert offer(Fakes(file_systems={'C:\\': 'ReFS'})) == []


def test_volume_unreadable_says_nothing():
    assert offer(Fakes(file_systems={})) == []


def test_only_the_non_dev_drive_is_named():
    lines = offer(Fakes(file_systems={'C:\\': 'ReFS', 'D:\\': 'NTFS'}), ('C:/Dev/Sinter', 'D:/Work'))
    assert lines[0].startswith('Windows Defender scans D: in real time.')


def test_not_windows_runs_nothing():
    fakes = Fakes()
    assert offer(fakes, platform='linux') == []
    assert fakes.commands == [] and fakes.volumes == []


def test_machine_list_false_silences_and_true_shows():
    context = SimpleNamespace(machine={'defender_offer': False}, values={'root': 'C:/Dev'})
    fakes = Fakes()
    assert devmachine.plan_lines(context, 'C:/Dev/Sinter', fakes.runner, fakes.volume_reader, 'win32') == []
    assert fakes.commands == []
    context.machine['defender_offer'] = True
    assert len(devmachine.plan_lines(context, 'C:/Dev/Sinter', fakes.runner, fakes.volume_reader, 'win32')) == 2


def test_a_defender_offer_that_is_not_true_or_false_is_refused(tmp_path):
    world = World(tmp_path)
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'defender_offer': 'no'}))
    with pytest.raises(config.Refusal, match='"defender_offer" in .*machine.local.json must be true or false'):
        config.load(world.sinter, world.env, 'home')


@pytest.mark.skipif(sys.platform != 'win32', reason='the offer is Windows only')
def test_install_plan_prints_the_offer_and_the_list_key_silences_it(tmp_path, monkeypatch):
    monkeypatch.setattr(devmachine, 'run_powershell', lambda args: 'True')
    monkeypatch.setattr(devmachine, 'volume_file_system', lambda root: 'NTFS')
    world = World(tmp_path)
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'Windows Defender scans ' in out and devmachine.DEV_DRIVE_PAGE in out
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'home', 'defender_offer': False}))
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and 'Windows Defender scans ' not in out
