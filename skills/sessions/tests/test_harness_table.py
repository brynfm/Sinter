"""Harness capability table `SK/harnesses.json` and its reader `harness_table` (j530 spec D1, D2; tests T1-T4)."""
import ast
import json
import sys
from pathlib import Path

import pytest

import harness_table

SKILL = Path(harness_table.__file__).resolve().parent
REPO = SKILL.parents[2]
NAMES = ('claude', 'pi', 'antigravity', 'codex')
CLAUDE_ID = '0f8e6c2a-1b3d-4e5f-8a9b-0c1d2e3f4a5b'
PI_ID = 'a1b2c3d4-0000-4000-8000-0000feedface'
GOOD_ID = {'claude': CLAUDE_ID, 'pi': PI_ID, 'codex': CLAUDE_ID}
BY_ID = ('claude', 'pi', 'codex')
UNSAFE_IDS = ('a b', 'a"b', "a'b", '$(x)', chr(96) + 'x' + chr(96), 'a&b', 'a;b', '%PATH%', 'a^b', 'a' + chr(10),
              chr(10) + 'a', '-a', '--help', '')


def shipped():
    return json.loads(harness_table.TABLE_FILE.read_text(encoding='utf-8'))


def use_table(monkeypatch, tmp_path, data, text=None):
    path = tmp_path / 'harnesses.json'
    path.write_text(json.dumps(data) if text is None else text, encoding='utf-8')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)
    return path


def test_shipped_table_validates():
    assert harness_table.load() is not None
    assert harness_table.names() == NAMES
    assert harness_table.get('pi').label == 'Pi'
    assert harness_table.get('claude').resume.by_id is True
    assert harness_table.get('pi').membership == 'extension-join'  # j614 S2b: Pi joins through `pi session join`


def _extra_key(data):
    data['harnesses']['pi']['extra'] = 1
    return 'pi', 'extra'


def _missing_key(data):
    del data['harnesses']['codex']['wake']
    return 'codex', 'wake'


def _unknown_wake(data):
    data['harnesses']['antigravity']['wake'] = 'shout'
    return 'antigravity', 'wake'


def _unknown_hook(data):
    data['harnesses']['claude']['hooks'].append('on_lunch')
    return 'claude', 'hooks'


def _id_twice(data):
    data['harnesses']['codex']['resume']['argv'] = ['codex', 'resume', '{id}', '{id}']
    return 'codex', 'argv'


def _unanchored_pattern(data):
    data['harnesses']['pi']['resume']['id_pattern'] = '[a-z]+'
    return 'pi', 'id_pattern'


def _duplicate_process_name(data):
    data['harnesses']['codex']['process_names'] = ['codex', 'pi']
    return 'codex', 'process_names'


def _duplicate_row_prefix(data):
    data['harnesses']['antigravity']['row_prefix'] = 'pi-'
    return 'antigravity', 'row_prefix'


def _unknown_membership(data):
    data['harnesses']['pi']['membership'] = 'by-wish'
    return 'pi', 'membership'


def _empty_process_names(data):
    data['harnesses']['pi']['process_names'] = []
    return 'pi', 'process_names'


@pytest.mark.parametrize('defect', [_extra_key, _missing_key, _unknown_wake, _unknown_hook, _id_twice,
                                    _unanchored_pattern, _duplicate_process_name, _duplicate_row_prefix,
                                    _unknown_membership],
                         ids=lambda defect: defect.__name__.strip('_'))
def test_each_rule_rejects_its_fixture(monkeypatch, tmp_path, defect):
    data = shipped()
    harness, key = defect(data)
    use_table(monkeypatch, tmp_path, data)
    with pytest.raises(harness_table.HarnessTableError) as caught:
        harness_table.load()
    assert harness in caught.value.reason and key in caught.value.reason


@pytest.mark.parametrize('process_names', [[], [''], None], ids=['empty list', 'empty name', 'null'])
def test_empty_process_names_fixture(monkeypatch, tmp_path, process_names):
    """D2: process_names non-empty; an empty list, an empty name and null are each refused, naming pi.process_names."""
    data = shipped()
    data['harnesses']['pi']['process_names'] = process_names
    use_table(monkeypatch, tmp_path, data)
    with pytest.raises(harness_table.HarnessTableError) as caught:
        harness_table.load()
    assert 'pi.process_names' in caught.value.reason


def test_non_utf8_file_raises(monkeypatch, tmp_path):
    path = tmp_path / 'harnesses.json'
    path.write_bytes(bytes([0xff, 0xfe, 0x00]) + b'bad')
    monkeypatch.setattr(harness_table, 'TABLE_FILE', path)
    with pytest.raises(harness_table.HarnessTableError) as caught:
        harness_table.load()
    assert 'harnesses.json' in caught.value.reason and 'UTF-8' in caught.value.reason


BACKSLASH = chr(92)


@pytest.mark.parametrize('pattern,anchored', [
    ('^[a-z]+$', True),
    ('^[a-z]+' + BACKSLASH + '$', False),  # escaped dollar: a literal, not an anchor
    ('^[a-z]+' + BACKSLASH * 2 + '$', True),  # escaped backslash, then the anchor
    ('^[a-z]+' + BACKSLASH * 3 + '$', False),
], ids=['plain', 'escaped dollar', 'escaped backslash', 'three backslashes'])
def test_id_pattern_anchor_rule(monkeypatch, tmp_path, pattern, anchored):
    data = shipped()
    data['harnesses']['pi']['resume']['id_pattern'] = pattern
    use_table(monkeypatch, tmp_path, data)
    if anchored:
        assert harness_table.get('pi').resume.id_pattern == pattern
    else:
        with pytest.raises(harness_table.HarnessTableError) as caught:
            harness_table.load()
        assert 'pi.resume.id_pattern' in caught.value.reason


def test_patched_path_reloads(monkeypatch, tmp_path):
    assert harness_table.names() == NAMES
    data = shipped()
    del data['harnesses']['codex']
    use_table(monkeypatch, tmp_path, data)
    assert harness_table.names() == NAMES[:3]


@pytest.mark.parametrize('name', BY_ID)
def test_resume_argv_accepts_a_valid_id(name):
    expected = {'claude': ['claude', '--resume', CLAUDE_ID], 'pi': ['pi', '--session', PI_ID],
                'codex': ['codex', 'resume', CLAUDE_ID]}[name]
    assert harness_table.resume_argv(name, GOOD_ID[name]) == expected


@pytest.mark.parametrize('name', BY_ID)
@pytest.mark.parametrize('unsafe', UNSAFE_IDS, ids=repr)
def test_resume_argv_refuses_unsafe_ids(name, unsafe):
    with pytest.raises(ValueError):
        harness_table.resume_argv(name, unsafe)


@pytest.mark.parametrize('unsafe', UNSAFE_IDS, ids=repr)
def test_resume_argv_refuses_unsafe_ids_under_a_loose_pattern(monkeypatch, tmp_path, unsafe):
    data = shipped()
    data['harnesses']['pi']['resume']['id_pattern'] = '^.*$'
    use_table(monkeypatch, tmp_path, data)
    with pytest.raises(ValueError):
        harness_table.resume_argv('pi', unsafe)


def test_resume_argv_refuses_a_pattern_miss():
    with pytest.raises(ValueError):
        harness_table.resume_argv('claude', 'not-a-uuid')


def test_resume_argv_unknown_name_raises_key_error():
    with pytest.raises(KeyError):
        harness_table.resume_argv('nobody', CLAUDE_ID)


def test_resume_argv_is_none_without_by_id():
    assert harness_table.resume_argv('antigravity', 'anything') is None


def test_resume_argv_returns_a_new_list():
    first = harness_table.resume_argv('claude', CLAUDE_ID)
    first.append('--mutated')
    assert harness_table.resume_argv('claude', CLAUDE_ID) == ['claude', '--resume', CLAUDE_ID]
    assert harness_table.resume_argv('claude', CLAUDE_ID) is not harness_table.resume_argv('claude', CLAUDE_ID)


CAPABILITIES = ('wake', 'resume_by_id', 'stores_status', 'has_row', 'has_hook:permission_request')
TRUTH = {  # spec D1 cells, verified 2026-12-15
    'claude': (True, True, True, True, True),
    'pi': (True, True, True, True, False),
    'antigravity': (True, False, True, True, False),
    'codex': (False, True, False, False, False),
}


@pytest.mark.parametrize('name', NAMES)
def test_can_truth_table(name):
    assert tuple(harness_table.can(name, capability) for capability in CAPABILITIES) == TRUTH[name]


def test_can_is_false_for_an_unknown_name():
    assert not any(harness_table.can('nobody', capability) for capability in CAPABILITIES)


@pytest.mark.parametrize('name,event,expected', [('claude', 'compact', True), ('claude', 'turn_start', False),
                                                 ('pi', 'compact', True), ('antigravity', 'turn_start', True),
                                                 ('codex', 'tool_call', False)])
def test_can_has_hook(name, event, expected):
    assert harness_table.can(name, 'has_hook:' + event) is expected


@pytest.mark.parametrize('capability', ['fly', 'has_hook:on_lunch'])
def test_can_refuses_an_unknown_capability(capability):
    with pytest.raises(ValueError):
        harness_table.can('claude', capability)


def test_missing_or_unparsable_file_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(harness_table, 'TABLE_FILE', tmp_path / 'absent.json')
    with pytest.raises(harness_table.HarnessTableError):
        harness_table.load()
    use_table(monkeypatch, tmp_path, None, text='{not json')
    with pytest.raises(harness_table.HarnessTableError):
        harness_table.load()
    with pytest.raises(harness_table.HarnessTableError):
        harness_table.names()


def test_duplicate_json_key_raises(monkeypatch, tmp_path):
    text = json.dumps(shipped())
    use_table(monkeypatch, tmp_path, None, text=text.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1'))
    with pytest.raises(harness_table.HarnessTableError):
        harness_table.load()


def test_get_unknown_name_raises_key_error():
    with pytest.raises(KeyError):
        harness_table.get('nobody')


def _module_tree(path):
    return ast.parse(path.read_text(encoding='utf-8'))


def _allowed_calls(tree):
    """Dataclass decorators and `Path(__file__).with_name(...)` (with its inner `Path(__file__)`)."""
    allowed = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            allowed |= {id(decorator) for decorator in node.decorator_list if isinstance(decorator, ast.Call)
                        and isinstance(decorator.func, ast.Name) and decorator.func.id == 'dataclass'}
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'with_name'
                and isinstance(node.func.value, ast.Call) and isinstance(node.func.value.func, ast.Name)
                and node.func.value.func.id == 'Path'):
            allowed |= {id(node), id(node.func.value)}
    return allowed


def _module_level_nodes(statements):
    for statement in statements:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(statement, ast.ClassDef):
            yield from statement.decorator_list
            yield from statement.bases
            yield from _module_level_nodes(statement.body)
            continue
        yield statement


def test_reader_has_no_module_level_call():
    tree = _module_tree(SKILL / 'harness_table.py')
    allowed = _allowed_calls(tree)
    calls = [node for top in _module_level_nodes(tree.body) for node in ast.walk(top)
             if isinstance(node, ast.Call) and id(node) not in allowed]
    assert calls == [], [ast.unparse(call) for call in calls]


def test_reader_imports_only_stdlib():
    tree = _module_tree(SKILL / 'harness_table.py')
    imported = {alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split('.')[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module and node.level == 0}
    assert imported and imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
    assert not any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))


IDENTITY_PATH_ROOTS = ('skills/sessions/skill/role_identity.py', 'skills/sessions/skill/role_fence.py',
                       'skills/sessions/skill/privacy_hooks.py', 'hooks/compact-handoff.py')
def _imported_modules(tree):
    """Top-level names of absolute imports, and names a relative `from . import x` brings in."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split('.')[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {node.module.split('.')[0]} if node.module and not node.level else set()
            names |= {alias.name for alias in node.names} if node.level and not node.module else set()
    return names


def _import_closure(roots, folder):
    """Each root plus every folder/*.py it imports, recursively: what loading a root loads from the skill folder."""
    found, waiting = set(), list(roots)
    while waiting:
        path = waiting.pop()
        if path in found:
            continue
        found.add(path)
        waiting += [folder / f'{name}.py' for name in _imported_modules(_module_tree(path))
                    if (folder / f'{name}.py').is_file()]
    return found


IDENTITY_PATH_MODULES = sorted(path.relative_to(REPO).as_posix()
                               for path in _import_closure([REPO / root for root in IDENTITY_PATH_ROOTS], SKILL))


def test_import_closure_follows_skill_imports(tmp_path):
    (tmp_path / 'root.py').write_text('import os' + chr(10) + 'import middle', encoding='utf-8')
    (tmp_path / 'middle.py').write_text('from . import leaf', encoding='utf-8')
    (tmp_path / 'leaf.py').write_text('import root', encoding='utf-8')
    (tmp_path / 'unused.py').write_text('', encoding='utf-8')
    found = _import_closure([tmp_path / 'root.py'], tmp_path)
    assert found == {tmp_path / 'root.py', tmp_path / 'middle.py', tmp_path / 'leaf.py'}


def test_identity_path_covers_what_the_roots_load():
    """compact-handoff.py loads role_note_text; privacy_hooks loads privacy_scan, outside_hook_core and more."""
    assert {'skills/sessions/skill/role_note_text.py', 'skills/sessions/skill/privacy_scan.py',
            'skills/sessions/skill/outside_hook_core.py'} <= set(IDENTITY_PATH_MODULES)


@pytest.mark.parametrize('relative', IDENTITY_PATH_MODULES)
def test_identity_path_modules_do_not_import_the_table(relative):
    assert not _names_the_table(_module_tree(REPO / relative))


@pytest.mark.parametrize('source,flagged', [
    ('from . import harness_table', True),
    ('from sessions import harness_table as table', True),
    ('from harness_table import load', True),
    ('import harness_table as h', True),
    ('import importlib' + chr(10) + 'importlib.import_module("harness_table")', True),
    ('import role_fence' + chr(10) + 'from . import sessions_store', False),
], ids=['relative', 'from package', 'from module', 'import as', 'importlib', 'clean'])
def test_identity_path_check_flags_each_import_form(source, flagged):
    assert _names_the_table(ast.parse(source)) is flagged


def _names_the_table(tree):
    """Any import (module and alias names, relative included), name, attribute or string naming harness_table."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {alias.name for alias in node.names}
            names.add(getattr(node, 'module', None) or '')
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    return any('harness_table' in name for name in names)
