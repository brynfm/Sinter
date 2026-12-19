"""Review F9: the guard's own-load hook (mods/guard/hooks/ownload.ts) copies a constant and the places folder rule from
Python; a change on either side fails here, not silently (a guard reading a folder Python never writes)."""
import re
import sys
from pathlib import Path

import sessions_machine
import sessions_own_load

GUARD = Path(__file__).resolve().parents[3] / 'mods' / 'guard' / 'hooks' / 'ownload.ts'


def test_trust_window_is_min_elapsed():
    found = re.search(r'export const OWN_TRUST_SECONDS = (\d+(?:\.\d+)?)', GUARD.read_text(encoding='utf-8'))
    assert found and float(found.group(1)) == sessions_own_load.MIN_ELAPSED


def test_places_rule_matches(monkeypatch):
    text = GUARD.read_text(encoding='utf-8')
    body = text[text.index('const placesDir'):]
    body = body[:body.index('\n}\n')]
    assert f"$.env.get('{sessions_machine.ENV_PLACES_DIR}')" in body
    windows = re.search(r"\$\.env\.get\('(\w+)'\)\)\) \|\| `\$\{home\}/([\w/]+)`\)\}(/[\w/]+)`", body)
    posix = re.search(r"return `\$\{home\}(/[\w./]+)`", body)
    assert windows and posix, body
    monkeypatch.setattr(Path, 'home', lambda: Path('/h'))
    monkeypatch.setattr(sys, 'platform', 'win32')
    assert sessions_machine.places_dir({windows.group(1): '/l'}).as_posix() == '/l' + windows.group(3)
    assert sessions_machine.places_dir({}).as_posix() == f'/h/{windows.group(2)}{windows.group(3)}'
    monkeypatch.setattr(sys, 'platform', 'linux')
    assert sessions_machine.places_dir({}).as_posix() == '/h' + posix.group(1)
    assert sessions_machine.places_dir({sessions_machine.ENV_PLACES_DIR: '/p'}).as_posix() == '/p'
    assert "OS'))) === 'Windows_NT'" in text  # Windows by OS, as worktrees.ts picks python
