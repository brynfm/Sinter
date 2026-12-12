"""After the rename (plan j285 T12): the tree's names equal old_names' NEW_*, every reader keeps old_names' OLD_* value
and differs from its current twin, and the state folder is built only through the resolver or a listed MAP site.
Reads files only; values come from old_names and the files themselves, never a product literal here (Naming rule)."""
import ast
import dataclasses
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT
from mods.build.make_themes import editor_name
from sinterlib import apply, config, extensions, old_names, plan, proven, publish, publish_checks, rollback, uninstall

MAP_FILE = ROOT / 'scripts' / 'sinter_rename_map.json'
TEST_FOLDERS = ('tests', 'skills/*/tests')
NOT_SEARCHED = ('docs', 'temp', '*.md', '*.json', 'tests', '*/tests/*')


def _load_rename():
    if 'sinter_rename' in sys.modules:
        return sys.modules['sinter_rename']
    spec = importlib.util.spec_from_file_location('sinter_rename', ROOT / 'scripts' / 'sinter_rename.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['sinter_rename'] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


rename = _load_rename()
MAP = rename.load_map(MAP_FILE)


def _python_value(node: ast.expr):
    if isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'compile':  # re.compile(literal): the pattern
        return ast.literal_eval(node.args[0])
    return ast.literal_eval(node)


def constant(path: str, name: str):
    """`name`'s value as `path` (tree-relative) defines it: a module-level Python assignment, or a TS/JS const."""
    text = (ROOT / path).read_text(encoding='utf-8')
    if path.endswith('.py'):
        for node in ast.parse(text).body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(
                node, ast.AnnAssign) else []
            if any(isinstance(target, ast.Name) and target.id == name for target in targets):
                return _python_value(node.value)
        raise AssertionError(f'{path}: no module-level {name}')
    found = re.search(r'^[ \t]*(?:export[ \t]+)?const[ \t]+' + re.escape(name)
                      + r'\b[^=\n]*=[ \t]*(?P<value>.+?)[ \t]*(?://.*)?$', text, re.MULTILINE)
    assert found, f'{path}: no const {name}'
    return ast.literal_eval(found['value'])


def _shares(old, current) -> bool:
    """True when `current` still holds `old`: equal, contains it (text), or overlaps it (collections)."""
    if isinstance(old, re.Pattern):
        old = old.pattern
    if isinstance(current, re.Pattern):
        current = current.pattern
    if isinstance(old, (str, bytes)) and isinstance(current, (str, bytes)):
        return old == current or old in current
    if isinstance(old, (str, bytes)):
        return old in current
    if isinstance(current, (str, bytes)):
        return current in old
    return bool(set(old) & set(current))


def _git_grep(pattern: str) -> list[tuple[str, str]]:
    done = subprocess.run(['git', '-C', str(ROOT), 'grep', '-nE', pattern, '--', '.',
                           *[f':!{item}' for item in NOT_SEARCHED]],
                          capture_output=True, text=True, encoding='utf-8', check=False)
    assert done.returncode in (0, 1), done.stderr
    hits = []
    for line in done.stdout.splitlines():
        path, _number, text = line.split(':', 2)
        if not MAP.excluded(path):
            hits.append((path, text))
    return hits


def test_new_names_match_the_tree():
    assert config.RETIRE_KEY.partition(':')[0] == old_names.NEW_STATE
    assert old_names.OLD_RETIRE_KEY.partition(':')[2] == config.RETIRE_KEY.partition(':')[2]
    assert extensions.SINTER_EXTENSION == old_names.NEW_EXTENSION
    assert plan.record_path(Path('claude')) == Path('claude') / old_names.NEW_STATE / 'installed.json'
    assert old_names.NEW_RECORD_KEY in {field.name for field in dataclasses.fields(plan.Record)}
    assert old_names.NEW_BEFORE_FIELD in {field.name for field in dataclasses.fields(plan.Record)}
    assert (ROOT / old_names.NEW_INSTALLER).is_file()
    assert (ROOT / 'hooks' / old_names.NEW_NOTICE_HOOK).is_file()
    assert constant('skills/sessions/skill/sessions_resolve.py', 'NAME_PREFIX') == old_names.NEW_SESSION_PREFIX
    assert old_names.NEW_HANDOFF_ALLOW in (ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8')
    assert f'"name": "{old_names.NEW_MARKETPLACE}"' in (ROOT / 'mods' / '.claude-plugin' / 'marketplace.json').read_text(
        encoding='utf-8')


READER_ROWS = [pytest.param(MAP.map_path(path), old, current, id=f'{MAP.map_path(path)}:{old}')
               for path, old, current in MAP.readers]


@pytest.mark.parametrize('path, old, current', READER_ROWS)
def test_reader_constants_differ_from_current(path, old, current):
    value = constant(path, old)
    if current is None:  # a list of former names: the product's current one is never among them
        assert old_names.NEW_PRODUCT not in value and old_names.OLD_PRODUCT in value
    else:
        assert not _shares(value, constant(path, current)), f'{path}: {old} still equals {current}'


# Carry 1 (T3 review): readers that cannot import old_names hold the same old values. Constant name -> its expected
# value from old_names; a MAP readers row whose constant is missing here fails (add its row).
STAND_ALONE_OLD = {
    'OLD_STATE_NAME': lambda value: value == old_names.OLD_STATE,
    'OLD_ENV_PREFIX': lambda value: value == old_names.OLD_ENV_PREFIX,
    'OLD_RECORD_KEY': lambda value: value == old_names.OLD_RECORD_KEY,
    'OLD_ARCHIVE_PREFIX': lambda value: value == f'{old_names.OLD_PRODUCT}-backup_',
    'FORMER_NAMES': lambda value: tuple(value) == (old_names.OLD_PRODUCT,),
    'OLD_THEMES': lambda value: tuple(value[:len(old_names.OLD_THEMES)]) == old_names.OLD_THEMES
    and all(name.startswith(old_names.OLD_PRODUCT) for name in value),
    'OLD_SNAPSHOT_NAME': lambda value: value == old_names.OLD_EXPORT,
    'OLD_NAME_PREFIX': lambda value: value == old_names.OLD_SESSION_PREFIX,
    'OLD_OWNED_PREFIX': lambda value: value == old_names.OLD_BRIDGE_MARK.split()[0] + '-',
    'OLD_MARKER_FOUND': lambda value: value.startswith(f'<!-- {old_names.OLD_BRIDGE_MARK}:'),
    'OLD_PROJECT_MARKER': lambda value: value == old_names.OLD_PROJECT_MARKER,
    'OLD_STATE_FOLDER': lambda value: value == old_names.OLD_LAND_DIR,
    'OLD_SHARED_URL_KEY': lambda value: value == old_names.OLD_SHARED_URL_KEY,
    'OLD_DESIGN_SYSTEM': lambda value: value == old_names.OLD_DESIGN_SYSTEM,
    'OLD_EXTENSION': lambda value: value == old_names.OLD_EXTENSION,
}
EXTRA_STAND_ALONE = [('mods/sinter-extension/main.ts', 'OLD_BOARD'), ('mods/sinter-extension/main.js', 'OLD_BOARD')]


@pytest.mark.parametrize('path, old', [pytest.param(MAP.map_path(path), old, id=f'{MAP.map_path(path)}:{old}')
                                       for path, old, _current in MAP.readers])
def test_stand_alone_reader_constants_equal_old_names(path, old):
    assert old in STAND_ALONE_OLD, f'{path}: reader {old} has no old_names row here'
    assert STAND_ALONE_OLD[old](constant(path, old)), f'{path}: {old} = {constant(path, old)!r}'


@pytest.mark.parametrize('path, old', EXTRA_STAND_ALONE)
def test_old_board_id_is_a_retired_old_id(path, old):
    assert constant(path, old) in old_names.OLD_RETIRED_EXTENSIONS


def test_default_state_dir_names_differ():
    """Every state_dir resolver's defaults: the current name is NEW_STATE, the old one OLD_STATE."""
    sites = _git_grep(r'(def state_dir|function stateDir)\(.*name[^,]*= *STATE_NAME, *old[^,)]*= *OLD_STATE_NAME')
    assert len(sites) >= 10, sites
    for path, _text in sites:
        assert constant(path, 'STATE_NAME') == old_names.NEW_STATE, path
        assert constant(path, 'OLD_STATE_NAME') == old_names.OLD_STATE, path


def test_frozen_ids_still_retired():
    assert set(old_names.OLD_RETIRED_EXTENSIONS) <= set(extensions.RETIRED)


def test_state_folder_only_via_resolver():
    """A path built on the new state folder name outside tests is a MAP state_sites row (resolver or a named reason);
    rows match by mapped path and by their line pattern after the rename's own rewrite (m1)."""
    assert len(MAP.state_sites) > 0
    rows = []
    for path, pattern, _reason in MAP.state_sites:
        mapped = MAP.map_path(path)
        assert (ROOT / mapped).is_file(), f'state_sites row names a missing file: {path} -> {mapped}'
        rows.append((path, re.compile(rename.rewrite_text(pattern, MAP, path)[0])))
    name = re.escape(old_names.NEW_STATE)
    quote = r"['\"]"
    builder = re.compile(rf'/ *{quote}{name}{quote}|{quote}{name}{quote} */(?!/)|join\([^)]*{quote}{name}{quote}')
    hits = [(path, text) for path, text in _git_grep(rf"['\"]{name}['\"]") if builder.search(text)]
    record_site = Path(plan.__file__).relative_to(ROOT).as_posix()  # plan.record_path: a known installer site
    assert record_site in {path for path, _text in hits}, 'the census missed a known site: its pattern no longer fits'
    unlisted = [f'{path}: {text.strip()}' for path, text in hits
                if not any(MAP.listed(row_path, path) and pattern.search(text) for row_path, pattern in rows)]
    assert not unlisted, 'state folder built outside the resolver:\n' + '\n'.join(unlisted)


def _attribute(path: str, name: str):
    return lambda: constant(path, name)


def _editor_themes() -> tuple[str, ...]:
    themes = json.loads((ROOT / 'mods/build/palette.json').read_text(encoding='utf-8'))['themes']
    return tuple(editor_name(key, spec) for key, spec in themes.items())


# m3: every OLD_* without a NEW_* (and the before field) against the attribute the tree uses now; built from a grep of
# the tree at T12. OLD_MACHINE_TOKENS (old -> new itself) and OLD_RETIRED_EXTENSIONS (frozen ids) have their own tests.
OLD_TO_CURRENT = {
    'OLD_BEFORE_FIELD': lambda: plan.FORMER_RECORD_FIELDS[old_names.OLD_BEFORE_FIELD],
    'OLD_FIRST_BACKUP_MARK': lambda: apply.FIRST_BACKUP_MARK,
    'OLD_RECORD_ID': lambda: rollback.RECORD_ID,
    'OLD_MACHINE_ID': lambda: rollback.MACHINE_ID,
    'OLD_SHARED_URL_KEY': _attribute('skills/sessions/skill/prepush_scan.py', 'SHARED_URL_KEY'),
    'OLD_SHARED_REF': lambda: publish.SHARED_REF,
    'OLD_LAND_DIR': _attribute('skills/sessions/skill/sessions_land_state.py', 'STATE_FOLDER'),
    'OLD_TASK_PREFIX': lambda: uninstall.TASK_PREFIX,
    'OLD_PROVEN_REFLOG': lambda: proven.PROVEN_REFLOG,
    'OLD_THEMES': _editor_themes,
    'OLD_PLACEHOLDER': lambda: config.PATH_PLACEHOLDERS,
    'OLD_RETIRE_KEY': lambda: config.RETIRE_KEY,
    'OLD_PROJECT_MARKER': _attribute(f'hooks/{old_names.NEW_NOTICE_HOOK}', 'PROJECT_MARKER'),
    'OLD_EXPORT': _attribute('skills/sessions/skill/sessions_export.py', 'SNAPSHOT_NAME'),
    'OLD_BRIDGE_MARK': _attribute('skills/sessions/skill/sessions_bridge.py', 'MARKER'),
    'OLD_DESIGN_SYSTEM': _attribute('skills/design-systems/skill/design_system_core.py', 'SHIPPED_DESIGN_SYSTEM'),
    'OLD_PUBLISH_PERSON': lambda: publish_checks.PUBLISH_PERSON,
    'OLD_PUBLIC_TERMS': lambda: publish_checks.PUBLIC_TERMS,
}
OWN_TESTS = {'OLD_MACHINE_TOKENS', 'OLD_RETIRED_EXTENSIONS'}


def test_every_old_without_new_has_a_row():
    names = {name for name in vars(old_names) if name.startswith('OLD_')}
    without_new = {name for name in names if 'NEW_' + name[len('OLD_'):] not in vars(old_names)}
    assert without_new - OWN_TESTS <= set(OLD_TO_CURRENT), sorted(without_new - OWN_TESTS - set(OLD_TO_CURRENT))


@pytest.mark.parametrize('name', sorted(OLD_TO_CURRENT))
def test_old_constants_differ_from_module_attributes(name):
    current = OLD_TO_CURRENT[name]()
    assert current, f'{name}: its current attribute is empty'
    assert not _shares(getattr(old_names, name), current), f'{name} still in use: {current!r}'


INSTALLER_IMPORT = re.compile(r'^[ \t]*(?:import[ \t]+' + re.escape(Path(old_names.NEW_INSTALLER).stem)
                              + r'\b|from[ \t]+' + re.escape(Path(old_names.NEW_INSTALLER).stem) + r'[ \t]+import\b)',
                              re.MULTILINE)


def test_no_test_imports_installer_by_name():
    """m5: tests load the installer by path (helpers.installer / load_installer), never by its module name."""
    found = [f'{path.relative_to(ROOT).as_posix()}:{text[:match.start()].count(chr(10)) + 1}'
             for folder in TEST_FOLDERS for path in sorted(ROOT.glob(f'{folder}/*.py'))
             for text in [path.read_text(encoding='utf-8')] for match in INSTALLER_IMPORT.finditer(text)]
    assert not found, found


def test_stub_alone_is_excluded_from_the_rename():
    """The stub at the old installer name stays as written; the installer it forwards to stays under the gate."""
    assert MAP.excluded(old_names.OLD_INSTALLER)
    assert not MAP.excluded(old_names.NEW_INSTALLER)
