"""j152 M8: the coordinator mod toasts when `sessions.py remote on` prints a line starting with ON_PREFIX; its
copy in person.ts must equal sessions_remote.py's."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTE = ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_remote.py'
HOOKS = ROOT / 'mods' / 'coordinator' / 'hooks'
PERSON = HOOKS / 'person.ts'


def _python_constant(name: str) -> str:
    for node in ast.parse(REMOTE.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            assert isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            return node.value.value
    raise AssertionError(f'{name} not found in {REMOTE.name}')


def test_the_mods_on_prefix_equals_sessions_remote_on_prefix():
    found = re.findall(r"^const REMOTE_ON_PREFIX = '([^']*)'$", PERSON.read_text(encoding='utf-8'), re.MULTILINE)
    assert found == [_python_constant('ON_PREFIX')]


def test_the_mod_switches_remote_on_only():
    # d118: no automatic off; OFF_PREFIX has no copy in the mod to keep equal
    text = PERSON.read_text(encoding='utf-8')
    assert "'off'" not in text.split('function switchRemoteOn')[1].split('function remoteToast')[0]
    assert "['remote', 'on']" in text
    modules = sorted(HOOKS.glob('*.ts*'))  # mod-wide: every engine-side module, .tsx too
    assert PERSON in modules
    for module in modules:
        source = module.read_text(encoding='utf-8')
        assert 'REMOTE_OFF_PREFIX' not in source, module.name
        assert '--auto' not in source, module.name  # j163: the flag is gone
