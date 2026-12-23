"""A split test group (a target with `keys`) runs when anything its test files import changes."""
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'skills' / 'testing' / 'skill'))
import testing  # noqa: E402


def imported(path):
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_every_local_import_of_a_split_group_selects_it():
    missing = []
    for target in testing.load_config(ROOT).targets:
        words = list(target.command)
        only = next((w.split('=', 1)[1].split() for w in words if w.startswith('python_files=')), None)
        if not target.keys or only is None:
            continue
        folder = ROOT / next(w for w in words if (ROOT / w).is_dir())
        todo = [p for pattern in only for p in folder.glob(pattern)]
        seen = set(todo)
        while todo:
            for name in imported(todo.pop()):
                found = folder / f'{name}.py'
                if found.is_file() and found not in seen:
                    seen.add(found)
                    todo.append(found)
        missing += [f'{target.name}: {relative}' for path in sorted(seen)
                    if not testing.matches(target.inputs, relative := path.relative_to(ROOT).as_posix())]
    assert missing == [], 'add these to the group in .claude/tests.json'


def test_the_rest_group_leaves_out_exactly_what_the_parts_run():
    targets = {t.name: t for t in testing.load_config(ROOT).targets}
    for rest in ('sessions', 'root'):
        parts = [t for n, t in targets.items() if n.startswith(rest + '-') and t.keys]
        run = {p for t in parts for w in t.command if w.startswith('python_files=') for p in w.split('=', 1)[1].split()}
        left_out = {w.split('=*/', 1)[1] for w in targets[rest].command if w.startswith('--ignore-glob=*/')}
        assert run == left_out, f'{rest}: its --ignore-glob list and its parts\' python_files differ'


def test_a_guide_page_and_an_agent_text_share_no_component_target():
    """`batch` ties two tasks under one target, a whole-repository check too unless it is marked `batch_shared`."""
    targets = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    tying = [target['name'] for target in targets if not target.get('batch_shared') and '**' not in target['paths']
             and all(testing.matches(target['paths'], path) for path in ('guide/source.md', 'agents/lean-worker.md'))]
    assert tying == [], 'mark a whole-repository check `batch_shared: true` in .claude/tests.json'
