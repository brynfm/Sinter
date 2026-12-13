"""The explicit hardware command uses the workspace reader before any installer or account context."""
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from helpers import ROOT, installer


def test_capacity_before_context_or_setup(monkeypatch, capsys):
    entry = installer()
    stop = Mock(side_effect=AssertionError('must not be accessed'))
    monkeypatch.setattr(entry, '_context', stop)
    monkeypatch.setattr(entry.config, 'config_dir', stop)
    monkeypatch.setattr(entry.doctor, 'survey', stop)
    render = Mock(side_effect=['Model fit unmeasured.', '{"fit":"unmeasured"}', OSError('private detail')])
    monkeypatch.setitem(sys.modules, 'sinter_capacity_report', SimpleNamespace(render=render))
    path = list(sys.path)
    for args, expected in (([], 'Model fit unmeasured.'), (['--json'], '{"fit":"unmeasured"}')):
        assert entry.main(['hardware', *args], env={}) == 0
        assert capsys.readouterr().out.strip() == expected
        render.assert_called_with(as_json=bool(args))
    assert entry.main(['hardware'], env={}) == 1
    result = capsys.readouterr()
    assert result.out == '' and result.err.strip() == 'Hardware check unavailable.'
    assert sys.path == path
    assert render.call_count == 3
    stop.assert_not_called()
    with pytest.raises(SystemExit):
        entry.main(['hardware', '--apply'])
    assert render.call_count == 3


def test_installed_hardware_modules_come_from_the_same_workspace_sources():
    files = json.loads((ROOT / 'skills/sessions/includes.json').read_text(encoding='utf-8'))
    names = {'sinter_capacity.py', 'sinter_capacity_read.py', 'sinter_capacity_report.py', 'apu-families.json'}
    assert {key: value for key, value in files.items() if key.startswith('hardware/')} == {
        f'hardware/{name}': f'mods/sinter-extension/workspace/{name}' for name in names}
    assert all((ROOT / files['hardware/' + name]).is_file() for name in names)
