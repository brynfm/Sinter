"""mods/tools/modtest.py: named test files of a mod run without its others. `claude` is a stand-in here."""
import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parent.parent / 'mods' / 'tools' / 'modtest.py'
PASSED = b'(pass) it\n\n 1 pass\n 0 fail\nRan 1 test across 1 file. [0.1s]\n'


@pytest.fixture
def modtest():
    spec = importlib.util.spec_from_file_location('modtest', TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mod(tmp_path):
    folder = tmp_path / 'repo' / 'mods' / 'acme'
    for path in ('hooks/register.ts', 'tests/world.ts', 'tests/fixtures/a.json', 'tests/one.test.ts',
                 'tests/two.test.tsx', 'tests/deep/three.test.ts'):
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(path, encoding='utf-8')
    return folder


class Claude:
    """Stands in for `claude plugin test FOLDER`: notes the folder's name and files."""

    def __init__(self, code=0, output=PASSED):
        self.seen, self.answer = [], (code, output)

    def __call__(self, folder):
        self.seen.append((folder.name, sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file())))
        return self.answer


@pytest.mark.parametrize('name', ['one', 'one.test.ts', 'tests/one.test.ts', 'mods/acme/tests/one.test.ts',
                                  'mods\\acme\\tests\\one.test.ts'])
def test_one_file_however_named_runs_beside_the_mods_other_files(modtest, mod, name):
    claude = Claude()
    assert modtest.run(mod, [name], claude) == 0
    assert claude.seen == [('acme', ['hooks/register.ts', 'tests/fixtures/a.json', 'tests/one.test.ts', 'tests/world.ts'])]


def test_two_files_run_together(modtest, mod):
    claude = Claude(output=b'Ran 5 tests across 2 files. [0.1s]\n')
    assert modtest.run(mod, ['two', 'three'], claude) == 0
    assert [f for f in claude.seen[0][1] if '.test.' in f] == ['tests/deep/three.test.ts', 'tests/two.test.tsx']


def test_an_unknown_file_runs_nothing(modtest, mod, capsys):
    claude = Claude()
    assert modtest.run(mod, ['one', 'none'], claude) == 2
    assert claude.seen == []
    assert 'not one test file: none;' in capsys.readouterr().err


def test_a_failure_keeps_its_exit_code_and_output(modtest, mod, capsys):
    assert modtest.run(mod, ['one'], Claude(1, b'(fail) the guns\nRan 1 test across 1 file. [1s]\n')) == 1
    assert '(fail) the guns' in capsys.readouterr().out


@pytest.mark.parametrize('output', [b'', b'Ran 0 tests across 1 file. [0.1s]\n', b'Ran 4 tests across 2 files. [0.1s]\n'])
def test_exit_0_without_that_files_tests_is_a_failure(modtest, mod, output):
    assert modtest.run(mod, ['one'], Claude(output=output)) == 1


def test_no_claude_says_so(modtest, mod, monkeypatch, capsys):
    monkeypatch.setattr(modtest.shutil, 'which', lambda name: None)
    assert modtest.main([str(mod), 'one']) == 1
    assert 'claude is not on PATH' in capsys.readouterr().err
