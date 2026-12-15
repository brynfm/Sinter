"""j56 T4: testing.py finds the record folder and sessions.py from its own path (Antigravity plugin layout), else
from the config dir as before."""
import os

import testing


def layout(tmp_path, *parts):
    """<tmp>/.gemini/config/plugins/sinter/skills/<parts>"""
    return tmp_path.joinpath('.gemini', 'config', 'plugins', 'sinter', 'skills', *parts)


def fake_sessions(path, line):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'import sys\nprint({line!r})\nsys.exit(75)\n', encoding='utf-8')


def busy_saying(reason):
    """An older sessions skill's `busy --json`: busy, for `reason`."""
    return f'{{"busy": true, "reasons": ["{reason}"]}}'


def test_record_base_in_antigravity_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(testing, '__file__', str(layout(tmp_path, 'testing', 'testing.py')))
    monkeypatch.delenv('SINTER_TESTS_DIR', raising=False)
    assert testing.record_base(os.environ) == tmp_path / '.gemini' / 'sinter' / 'tests'


def test_record_base_outside_antigravity_is_the_config_dir(tmp_path, monkeypatch):
    monkeypatch.delenv('SINTER_TESTS_DIR', raising=False)
    assert testing.record_base(os.environ) == tmp_path / 'claude' / 'sinter' / 'tests'


def test_busy_uses_sibling_sessions(tmp_path, monkeypatch):
    fake_sessions(layout(tmp_path, 'sessions', 'sessions.py'), busy_saying('BUSY x'))
    monkeypatch.setattr(testing, '__file__', str(layout(tmp_path, 'testing', 'testing.py')))
    assert testing._busy_gate(os.environ, ()).pause == 'BUSY x'


def test_busy_falls_back_to_config_root_sessions(tmp_path, monkeypatch):
    # pin: passes before the change too (today's lookup is the config dir)
    fake_sessions(tmp_path / 'claude' / 'skills' / 'sessions' / 'sessions.py', busy_saying('BUSY y'))
    monkeypatch.setattr(testing, '__file__', str(tmp_path / 'repo' / 'skills' / 'testing' / 'skill' / 'testing.py'))
    assert testing._busy_gate(os.environ, ()).pause == 'BUSY y'


def test_cpu_probe_uses_sibling_sessions(tmp_path, monkeypatch):
    sibling = layout(tmp_path, 'sessions', 'sessions.py')
    fake_sessions(sibling, '{}')
    monkeypatch.setattr(testing, '__file__', str(layout(tmp_path, 'testing', 'testing.py')))
    assert testing._sessions_script(os.environ) == sibling
    probe = testing._start_cpu_probe(os.environ)
    assert probe is not None
    probe.communicate(timeout=30)


def test_no_sessions_script_anywhere_is_none_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(testing, '__file__', str(tmp_path / 'repo' / 'skills' / 'testing' / 'skill' / 'testing.py'))
    assert testing._busy_gate(os.environ, ()).pause is None
    assert testing._start_cpu_probe(os.environ) is None
