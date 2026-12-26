"""A test that scans files beyond its own group's paths and inputs is not run when one of them changes: such a check
sits in group `repo-scans`, which runs whole on every change outside docs. Gaps inside one group: not judged here."""
import collections
import sys
from pathlib import Path, PurePosixPath

import pytest

import scan_places

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'skills' / 'testing' / 'skill'))
import testing  # noqa: E402
import testing_select  # noqa: E402

GROUP = 'repo-scans'
LEFT_OUT = {'tests/test_linux_install.py',  # copies the tracked tree to install from it: judges no file
            'tests/test_migrate_machines.py',  # lists uncommitted files: runs in the full tier only
            'tests/test_split_groups.py'}  # scans the test folders the map names: this group's own inputs hold them


@pytest.fixture(scope='module')
def config():
    return testing.load_config(ROOT)


@pytest.fixture(scope='module')
def files():
    return testing_select._repo_files(ROOT)


def modules(files) -> dict[str, list[str]]:
    named = collections.defaultdict(list)
    for path in files:
        if path.endswith('.py'):
            named[PurePosixPath(path).stem].append(path)
    return named


def groups(config, files) -> dict[str, list]:
    """Test-folder Python file -> the groups that run it; a helper, or a file no pytest command lists: those owning
    its path."""
    run = collections.defaultdict(list)
    for target in config.targets:
        words = [word for word in target.command if not word.startswith('--rootdir')]  # it makes the reader give up
        command = testing_select._read_pytest(words, ROOT)
        for path in () if isinstance(command, str) else testing_select._universe(ROOT, words, command):
            run[path].append(target)
    for path in files:
        if path.endswith('.py') and {'tests', 'test'} & set(PurePosixPath(path).parts[:-1]) and path not in run:
            run[path] = [target for target in config.targets if testing.matches(target.paths, path)]
    return run


def judged(config, files, group_of) -> list[str]:
    named, wrong = modules(files), []
    code = [path for path in files if not testing.matches(config.no_tests, path)]
    for path, targets in sorted(group_of.items()):
        targets = [target for target in targets if target.name != GROUP]
        if path in LEFT_OUT or not targets:
            continue
        for line, found in scan_places.scans(ROOT, path, named):
            if scan_places.UNPLACED in found:
                wrong.append(f'{path}:{line}: cannot tell what it scans: build the path from ROOT in this file '
                             f'(a copy in a temp folder: scan it by the temp name)')
                continue
            read = [one for one in code if testing.matches([glob or '**' for glob in found], one)]
            for target in targets:
                beyond = [one for one in read if not testing.matches((*target.paths, *target.inputs), one)]
                if beyond:
                    wrong.append(f'{path}:{line}: scans {beyond[0]} (of {len(beyond)}), outside group {target.name}: '
                                 f'move the check to tests/test_repo_scans.py')
    return wrong


def test_no_scan_reaches_beyond_its_group(config, files):
    assert judged(config, files, groups(config, files)) == []


def test_the_group_runs_whole_on_every_change_outside_docs(config, files):
    """Whole: `--rootdir` in its command keeps testing_select from narrowing it (a changed test picks only itself)."""
    target = config.target(GROUP)
    missed = [path for path in files if not path.startswith('docs/') and not testing.matches(target.paths, path)]
    assert missed == [], f'add these to the paths of {GROUP}'
    for path in ('tests/test_config.py', 'skills/stacks/tests/test_stacks.py', 'sinterlib/config.py', 'WHY.md'):
        assert GROUP in testing.select(config, [path]).targets
        whole = testing_select.narrow(ROOT, {GROUP: (target.command, target.paths)}, {GROUP: [path]})[GROUP]
        assert whole.files is None


@pytest.mark.parametrize('body, expected', [
    ("def test_a():\n    for folder in ('tests', 'skills/*/tests'):\n        list(ROOT.glob(f'{folder}/*.py'))",
     {'tests/*.py', 'skills/*/tests/*.py'}),
    ("def test_a():\n    subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT)", {'**'}),
    ("def test_a():\n    subprocess.run(['git', '-C', str(ROOT / 'mods'), 'grep', 'x'])", {'mods/**'}),
    ("def texts(top):\n    return top.rglob('*.md')\ndef test_a():\n    texts(ROOT / 'rules')", {'rules/**/*.md'}),
    ("def texts(top=ROOT):\n    return os.walk(top)", {'**'}),
    ("@pytest.mark.parametrize('name', ['a', 'b'])\ndef test_a(name):\n    list((ROOT / name).iterdir())",
     {'a/*', 'b/*'}),
    ("def test_a():\n    git(ROOT, 'ls-files')", {'**'}),
    ("@pytest.mark.parametrize('verb', ['status', 'ls-files'])\ndef test_a(verb):\n    fails(verb)", set()),
    ("def test_a():\n    subprocess.run(['git', 'ls-files'])", {'**'}),
    ("def test_a(tmp_path):\n    git(tmp_path, 'ls-files')\n    run(['git', 'ls-files'], cwd=tmp_path)", set()),
    ("@pytest.fixture\ndef tree():\n    yield ROOT\ndef test_a(tree):\n    tree.glob('*.md')", {'*.md'}),
    ("def test_a():\n    folder('x').glob('*.md')\ndef folder(name):\n    return ROOT / name", {'x/*.md'}),
    ("def test_a():\n    glob.glob(f'{ROOT}/skills/*/x.py')", {'skills/*/x.py'}),
    ("PLACES = {'a': ROOT / 'a', 'b': ROOT / 'b'}\ndef test_a():\n    PLACES['a'].rglob('*.py')", {'a/**/*.py'}),
    ("def test_a(tmp_path):\n    Path(shutil.copytree(ROOT / 'rules', tmp_path / 'r')).rglob('*')", set()),
    ("def test_a():\n    Path(other.__file__).parent.glob('*.py')", {'lib/*.py'}),
    ("def test_a(tmp_path):\n    list((tmp_path / 'x').rglob('*'))", set()),
    ("def test_a(tmp_path):\n    copied(ROOT, tmp_path).rglob('*')", {scan_places.UNPLACED}),
])
def test_the_reader_places_each_form_of_scan(tmp_path, body, expected):
    (tmp_path / 'tests').mkdir()
    source = 'import other\nROOT = Path(__file__).resolve().parents[1]\n' + body
    (tmp_path / 'tests' / 'test_x.py').write_text(source, encoding='utf-8')
    found = scan_places.scans(tmp_path, 'tests/test_x.py', {'other': ['lib/other.py']})
    assert {glob for _, globs in found for glob in globs} == expected


def test_a_wide_scan_in_a_narrow_group_is_named(config, files):
    group_of = {'tests/test_repo_scans.py': [config.target('root')]}
    assert any('outside group root' in line for line in judged(config, files, group_of))
