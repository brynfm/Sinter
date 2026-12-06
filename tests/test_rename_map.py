"""scripts/sinter_rename.py with the shipped token rules, on small fixture trees in tmp git repos (plan j285 T1).
Excluded from the rename itself: it holds old-name fixtures on purpose."""
import importlib.util
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAP_FILE = ROOT / 'scripts' / 'sinter_rename_map.json'
IDENTITY = ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', '-c', 'core.autocrlf=false']


def _load_script():
    spec = importlib.util.spec_from_file_location('sinter_rename', ROOT / 'scripts' / 'sinter_rename.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['sinter_rename'] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


rename = _load_script()


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(['git', *IDENTITY, '-C', str(repo), *args], capture_output=True, text=True,
                          encoding='utf-8')
    assert done.returncode == 0, done.stderr
    return done.stdout


def make_map(tmp_path: Path, **changes):
    """The shipped map's rules with this test's own `paths` and other keys."""
    data = json.loads(MAP_FILE.read_text(encoding='utf-8'))
    data['paths'] = []
    data.update(changes)
    path = tmp_path / 'map.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return rename.load_map(path)


def make_repo(tmp_path: Path, files: dict) -> Path:
    repo = tmp_path / 'repo'
    repo.mkdir()
    git(repo, 'init', '-q')
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'fixture')
    return repo


def read(repo: Path, name: str) -> str:
    return (repo / name).read_bytes().decode('utf-8')


def commit_all(repo: Path) -> None:
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'renamed')


def test_decide_incident_unchanged(tmp_path):
    rules = make_map(tmp_path)
    text = 'decide decided incident accidental DecideRefusal knowledge_decide.py fableHoldDecided\n'
    assert rename.rewrite_text(text, rules, 'a.py') == (text, {})
    repo = make_repo(tmp_path, {'notes.txt': text, 'skills/k/knowledge_decide.py': 'x = 1\n'})
    assert rename.gate(repo, rules) == []


def test_escape_case_renamed(tmp_path):
    rules = make_map(tmp_path)
    text = '{"old": "\\nCIDE: framework mapping", "tab": "\\tcide.py"}\n'
    new, counts = rename.rewrite_text(text, rules, 'chat/manifest.json')
    assert new == '{"old": "\\nSinter: framework mapping", "tab": "\\tsinter.py"}\n'
    assert counts == {'CIDE': 1, 'cide': 1}


def test_longest_first(tmp_path):
    rules = make_map(tmp_path)
    text = 'from cidelib import x; guard@cide-mods; cide.cide; cide.boardElsewhere; {cide}\n'
    new, counts = rename.rewrite_text(text, rules, 'a.txt')
    assert new == 'from sinterlib import x; guard@sinter-mods; sinter.sinter; sinter.boardElsewhere; {sinter}\n'
    assert counts == {'cidelib': 1, 'cide-mods': 1, 'cide\\.cide': 1, 'cide': 2}


def test_upper_identifier_cases(tmp_path):
    rules = make_map(tmp_path)
    text = ('X_CIDE = 1\nCIDE = 2\nCIDE_URL = "u"\nclass CideArm:\n    pass\n'
            'print(CIDE, X_CIDE, "in CIDE")\n'
            'MARK = "BEFORE-CIDE.txt"  # CIDE writes it; zip CIDE-2026-01-01-abc/CIDE/\n')
    new, _counts = rename.rewrite_text(text, rules, 'tests/test_x.py')
    assert new == ('X_SINTER = 1\nSINTER = 2\nSINTER_URL = "u"\nclass SinterArm:\n    pass\n'
                   'print(SINTER, X_SINTER, "in Sinter")\n'
                   'MARK = "BEFORE-SINTER.txt"  # Sinter writes it; zip Sinter-2026-01-01-abc/Sinter/\n')
    prose = 'CIDE = 2 in a note\n'
    assert rename.rewrite_text(prose, rules, 'notes.md')[0] == 'Sinter = 2 in a note\n'


def test_frozen_refs_kept(tmp_path):
    rules = make_map(tmp_path)
    text = 'Fixed in CIDE #12 and CIDE j85; CIDE now.\n'
    assert rename.rewrite_text(text, rules, 'a.md')[0] == 'Fixed in CIDE #12 and CIDE j85; Sinter now.\n'


def test_frozen_ids_never_rewritten(tmp_path):
    rules = make_map(tmp_path)
    text = "RETIRED = ('cide.claude-board', 'cide.cide-look')\nID = 'cide.cide'\n"
    new, counts = rename.rewrite_text(text, rules, 'mods/x/install.py')
    assert new == "RETIRED = ('cide.claude-board', 'cide.cide-look')\nID = 'sinter.sinter'\n"
    assert counts == {'cide\\.cide': 1}
    repo = make_repo(tmp_path, {'install.py': new})
    assert rename.gate(repo, rules) == []


def test_reader_constant_line_kept(tmp_path):
    rules = make_map(tmp_path, readers=[['hooks/notice.py', 'OLD_MARKERS', 'MARKERS'],
                                        ['hooks/notice.py', 'OLD_KEY', None]])
    text = ("OLD_MARKERS = ('.cide',\n               'cide-x')\nOLD_KEY: str = 'cide'\n"
            "MARKERS = ('.cide',)\nprint(OLD_MARKERS == 'cide')\n")
    new, _counts = rename.rewrite_text(text, rules, 'hooks/notice.py')
    assert new == ("OLD_MARKERS = ('.cide',\n               'cide-x')\nOLD_KEY: str = 'cide'\n"
                   "MARKERS = ('.sinter',)\nprint(OLD_MARKERS == 'sinter')\n")
    assert rename.rewrite_text(text, rules, 'hooks/other.py')[0].count('sinter') == 5


def test_reader_in_renamed_file_kept(tmp_path):
    rules = make_map(tmp_path, paths=[['cidelib/reader.py', 'sinterlib/reader.py']],
                     readers=[['cidelib/reader.py', 'OLD_STATE', 'STATE']])
    repo = make_repo(tmp_path, {'cidelib/reader.py': "OLD_STATE = 'cide'\nSTATE = 'cide'\n"})
    assert rename.apply(repo, rules) == 0
    assert read(repo, 'sinterlib/reader.py') == "OLD_STATE = 'cide'\nSTATE = 'sinter'\n"
    commit_all(repo)
    assert rename.gate(repo, rules) == []
    assert rename.apply(repo, rules) == 0
    assert git(repo, 'status', '--porcelain') == ''


def test_excluded_paths_untouched(tmp_path):
    rules = make_map(tmp_path)
    excluded = ['docs/design.md', 'temp/note.md', 'old.bundle', 'skills/sessions/docs/x.md', 'mods/docs/y.md',
                'scripts/sinter_window.py', 'tests/test_sinter_window.py', 'tests/sinter_window_fakes.py',
                'tests/test_rename_map.py', 'scripts/sinter_rename.py', 'scripts/sinter_rename_map.json']
    files = {name: 'CIDE and cide stay\n' for name in excluded}
    files.update({'docs/macos-clone.md': 'run cide.py\n', 'docs/linux-team-sandbox.md': 'CIDE here\n',
                  'notes.md': 'CIDE goes\n'})
    repo = make_repo(tmp_path, files)
    assert rename.apply(repo, rules) == 0
    assert {name: read(repo, name) for name in excluded} == {name: 'CIDE and cide stay\n' for name in excluded}
    assert read(repo, 'docs/macos-clone.md') == 'run sinter.py\n'
    assert read(repo, 'docs/linux-team-sandbox.md') == 'Sinter here\n'
    assert read(repo, 'notes.md') == 'Sinter goes\n'


def test_excluded_file_under_renamed_folder_stays(tmp_path):
    rules = make_map(tmp_path, paths=[['cidelib/config.py', 'sinterlib/config.py']])
    kept = "OLD_STATE = 'cide'\nOLD_PRODUCT = 'CIDE'\n"
    repo = make_repo(tmp_path, {'cidelib/old_names.py': kept, 'cidelib/config.py': "STATE = 'cide'\n"})
    assert rename.apply(repo, rules) == 0
    assert read(repo, 'sinterlib/old_names.py') == kept
    assert read(repo, 'sinterlib/config.py') == "STATE = 'sinter'\n"
    assert not (repo / 'cidelib').exists()
    commit_all(repo)
    assert rename.apply(repo, rules) == 0
    assert git(repo, 'status', '--porcelain') == ''
    assert read(repo, 'sinterlib/old_names.py') == kept
    assert rename.gate(repo, rules) == []


def test_import_only_file_other_hit_fails_plan(tmp_path):
    rules = make_map(tmp_path)
    repo = make_repo(tmp_path, {'tests/test_migrate_state.py': 'from cidelib import old_names\nkey = "cide_dir"\n',
                                'tests/old_home.py': 'from cidelib.old_names import OLD_STATE\n',
                                'cidelib/migrate.py': 'import cidelib\n'})
    result = rename.plan(repo, rules)
    assert result.violations == ['tests/test_migrate_state.py: import_only, would change cide x1']
    assert not result.clean
    assert rename.apply(repo, rules) == 1
    assert read(repo, 'tests/old_home.py') == 'from cidelib.old_names import OLD_STATE\n'
    assert git(repo, 'status', '--porcelain') == ''


def test_paths_git_moved(tmp_path):
    pairs = [['cide.py', 'sinter.py'], ['cidelib/a.py', 'sinterlib/a.py'],
             ['hooks/cide-notice.py', 'hooks/sinter-notice.py']]
    shipped = json.loads(MAP_FILE.read_text(encoding='utf-8'))['exclude_paths']
    stub_free = [entry for entry in shipped if entry != 'cide.p[y]']  # the stub entry keeps cide.py as written
    assert len(stub_free) == len(shipped) - 1
    rules = make_map(tmp_path, paths=pairs, exclude_paths=stub_free)
    repo = make_repo(tmp_path, {'cide.py': 'import cidelib\n', 'cidelib/a.py': 'x = 1\n',
                                'cidelib/b.py': 'y = 2\n', 'hooks/cide-notice.py': 'z = 3\n'})
    assert rename.apply(repo, rules) == 0
    assert sorted(git(repo, 'ls-files').split()) == ['hooks/sinter-notice.py', 'sinter.py', 'sinterlib/a.py',
                                                     'sinterlib/b.py']
    assert read(repo, 'sinter.py') == 'import sinterlib\n'
    renamed = [line for line in git(repo, 'status', '--porcelain').splitlines() if line.startswith('R')]
    assert len(renamed) == 4


def test_idempotent(tmp_path):
    rules = make_map(tmp_path, paths=[['cidelib/a.py', 'sinterlib/a.py']])
    repo = make_repo(tmp_path, {'cidelib/a.py': "NAME = 'CIDE'\nENV = 'CIDE_URL'\n", 'README.md': 'CIDE\n'})
    assert rename.apply(repo, rules) == 0
    commit_all(repo)
    second = rename.plan(repo, rules)
    assert (second.files, second.moves, second.violations) == ({}, [], [])
    assert rename.apply(repo, rules) == 0
    assert git(repo, 'status', '--porcelain') == ''
    assert read(repo, 'sinterlib/a.py') == "NAME = 'Sinter'\nENV = 'SINTER_URL'\n"


def test_refuses_dirty_tree(tmp_path):
    rules = make_map(tmp_path, paths=[['cidelib/a.py', 'sinterlib/a.py']])
    repo = make_repo(tmp_path, {'cidelib/a.py': 'x = "cide"\n', 'README.md': 'CIDE\n'})
    (repo / 'README.md').write_bytes(b'CIDE edited\n')
    assert rename.apply(repo, rules) == 1
    assert read(repo, 'cidelib/a.py') == 'x = "cide"\n'
    assert read(repo, 'README.md') == 'CIDE edited\n'
    assert git(repo, 'ls-files').split() == ['README.md', 'cidelib/a.py']


def test_gate_lists_leftover_only(tmp_path):
    rules = make_map(tmp_path, readers=[['hooks/notice.py', 'OLD_STATE', None]])
    repo = make_repo(tmp_path, {
        'keep.md': 'decide; CIDE #4; CIDE j9; cide.claude-board; cide.cide-look\n',
        'hooks/notice.py': "OLD_STATE = 'cide'\n",
        'docs/old.md': 'cide\n',
        'left.md': 'clean line\na cide b\n\\nCIDE: escaped\nxcide\n',
    })
    assert rename.gate(repo, rules) == ['left.md:2: a cide b', 'left.md:3: \\nCIDE: escaped', 'left.md:4: xcide']


def test_gate_lists_tracked_path_names(tmp_path):
    rules = make_map(tmp_path)
    repo = make_repo(tmp_path, {'tools/cide-x.txt': 'plain\n', 'docs/cide-y.md': 'plain\n',
                                'skills/k/knowledge_decide.py': 'plain = 1\n'})
    assert rename.gate(repo, rules) == ['path: tools/cide-x.txt']


def test_shipped_map_paths_are_token_rewrites():
    rules = rename.load_map(MAP_FILE)
    assert rules.paths and rules.folders['cidelib'] == 'sinterlib'
    for old, new in rules.paths.items():
        assert rename.rewrite_text(old, rules, old + '.path')[0] == new
    assert rules.map_path('cidelib/migrate*.py') == 'sinterlib/migrate*.py'
    assert rules.listed('cidelib/old_names.py', 'sinterlib/old_names.py')
    assert rules.excluded('docs/a.md') and not rules.excluded('docs/macos-clone.md')


@pytest.mark.parametrize('entry', [['a', 'b', 'c'], ['a']])
def test_malformed_token_refused(tmp_path, entry):
    with pytest.raises(rename.MapError):
        make_map(tmp_path, tokens=[entry])


READER_FILES = {
    'a.py': 'import re\nOLD_RE = re.compile(r"cide[(]")\nSTATE = "cide"\n',
    'b.ts': "export const OLD_RE = /cide[(]/u\nconst OLD_LABEL = 'cide (old' // note [\nconst STATE = `cide ${(1)}`\n",
    'c.json': '{\n  "OLD_KEY": "cide [",\n  "state": "cide"\n}\n',
}


def test_reader_span_ignores_brackets_inside_strings(tmp_path):
    rules = make_map(tmp_path, readers=[['a.py', 'OLD_RE', None], ['b.ts', 'OLD_RE', None],
                                        ['b.ts', 'OLD_LABEL', None], ['c.json', 'OLD_KEY', None]])
    for name, text in READER_FILES.items():
        expected = '\n'.join(line if 'OLD_' in line else line.replace('cide', 'sinter') for line in text.split('\n'))
        assert rename.rewrite_text(text, rules, name)[0] == expected, name
    repo = make_repo(tmp_path, READER_FILES)
    assert rename.gate(repo, rules) == ['a.py:3: STATE = "cide"', 'b.ts:3: const STATE = `cide ${(1)}`',
                                        'c.json:3: "state": "cide"']


def test_reader_span_to_end_of_file_refused(tmp_path):
    rules = make_map(tmp_path, readers=[['b.ts', 'OLD_LIST', None], ['a.py', 'OLD_LIST', None]])
    files = {'b.ts': "const OLD_LIST = [\n  'cide',\nconst STATE = 'cide'\n",
             'a.py': "OLD_LIST = ('cide',\nSTATE = 'cide'\n"}
    repo = make_repo(tmp_path, files)
    assert rename.apply(repo, rules) == 1
    assert {name: read(repo, name) for name in files} == files
    unreadable = rename.plan(repo, rules).unreadable
    assert [line.split(':')[0] for line in unreadable] == ['a.py', 'b.ts']
    assert 'b.ts:1: reader OLD_LIST: its definition never closes' in unreadable[1]
    assert [line.split(':')[0] for line in rename.gate(repo, rules)] == ['a.py', 'b.ts']


def test_python_that_does_not_tokenize_refused(tmp_path):
    rules = make_map(tmp_path)
    broken = 'CIDE = (1,\n'
    repo = make_repo(tmp_path, {'broken.py': broken, 'prose.py': 'x = (\n# cide note\n'})
    assert rename.apply(repo, rules) == 1
    assert read(repo, 'broken.py') == broken
    result = rename.plan(repo, rules)
    assert [line.split(':')[0] for line in result.unreadable] == ['broken.py']
    assert result.texts == {'prose.py': 'x = (\n# sinter note\n'}


def test_main_refuses_old_python(tmp_path, monkeypatch, capsys):
    make_map(tmp_path)
    repo = make_repo(tmp_path, {'a.md': 'cide\n'})
    monkeypatch.setattr(rename, 'MIN_PYTHON', (99, 0), raising=False)
    assert rename.main(['--plan', '--root', str(repo), '--map', str(tmp_path / 'map.json')]) == 2
    assert 'Python 99.0' in capsys.readouterr().err


@pytest.mark.parametrize('phase', ['write', 'move'])
def test_apply_stopped_part_way_names_recovery(tmp_path, monkeypatch, capsys, phase):
    rules = make_map(tmp_path, paths=[['cidelib/a.py', 'sinterlib/a.py'], ['cidelib/b.py', 'sinterlib/b.py']])
    files = {'README.md': 'CIDE\n', 'cidelib/a.py': "A = 'cide'\n", 'cidelib/b.py': "B = 'cide'\n"}
    repo = make_repo(tmp_path, files)
    head = git(repo, 'rev-parse', 'HEAD').strip()
    calls = []
    if phase == 'write':
        write = rename._write_whole

        def failing_write(path, text):
            calls.append(path)
            if len(calls) == 2:
                raise PermissionError(13, 'in use by another program', str(path))
            write(path, text)
        monkeypatch.setattr(rename, '_write_whole', failing_write)
    else:
        run_git = rename._git

        def failing_git(root, *args):
            if args[0] == 'mv':
                calls.append(args)
                if len(calls) == 2:
                    raise RuntimeError('git mv: in use by another program')
            return run_git(root, *args)
        monkeypatch.setattr(rename, '_git', failing_git)
    assert rename.apply(repo, rules) == 2
    line = next(line for line in capsys.readouterr().err.splitlines() if 'reset --hard' in line)
    command = shlex.split(line.split(': ', 1)[1])
    assert command[-1] == head
    git(repo, 'config', 'core.autocrlf', 'false')  # the printed command runs without this file's -c flags
    subprocess.run(command, check=True, capture_output=True)
    assert git(repo, 'status', '--porcelain') == ''
    assert {name: read(repo, name) for name in files} == files


def test_apply_clears_caches_from_moved_folders(tmp_path):
    rules = make_map(tmp_path, paths=[['cidelib/a.py', 'sinterlib/a.py']])
    repo = make_repo(tmp_path, {'.gitignore': '__pycache__/\n', 'cidelib/a.py': 'x = 1\n', 'cidelib/sub/b.py': 'y = 2\n',
                                'tools/t.py': 'z = 3\n'})
    for folder in ('cidelib/__pycache__', 'cidelib/sub/__pycache__', 'tools/__pycache__'):
        (repo / folder).mkdir()
        (repo / folder / 'm.cpython-313.pyc').write_bytes(b'\0')
    assert rename.apply(repo, rules) == 0
    assert not (repo / 'cidelib').exists()
    assert (repo / 'sinterlib' / 'sub' / 'b.py').is_file()
    assert (repo / 'tools' / '__pycache__' / 'm.cpython-313.pyc').is_file()


def test_frozen_path_entry_after_move(tmp_path):
    frozen = json.loads(MAP_FILE.read_text(encoding='utf-8'))['frozen'] + [['cidelib/x.py', 'cide.old']]
    rules = make_map(tmp_path, paths=[['cidelib/x.py', 'sinterlib/x.py']], frozen=frozen)
    repo = make_repo(tmp_path, {'cidelib/x.py': "ID = 'cide.old'\nNAME = 'cide'\n", 'notes.md': 'cide.old\n'})
    assert rename.apply(repo, rules) == 0
    assert read(repo, 'sinterlib/x.py') == "ID = 'cide.old'\nNAME = 'sinter'\n"
    assert read(repo, 'notes.md') == 'sinter.old\n'
    commit_all(repo)
    assert rename.gate(repo, rules) == []
    assert rename.apply(repo, rules) == 0
    assert git(repo, 'status', '--porcelain') == ''
    assert read(repo, 'sinterlib/x.py') == "ID = 'cide.old'\nNAME = 'sinter'\n"


def test_import_only_glob_after_move(tmp_path):
    rules = make_map(tmp_path, paths=[['cidelib/a.py', 'sinterlib/a.py']])
    repo = make_repo(tmp_path, {'cidelib/a.py': 'x = 1\n',
                                'cidelib/migrate_state.py': 'from cidelib import old_names\nKEY = "cide_dir"\n'})
    assert rename.plan(repo, rules).violations == ['cidelib/migrate_state.py: import_only, would change cide x1']
    (repo / 'cidelib' / 'migrate_state.py').write_bytes(b'from cidelib import old_names\n')
    commit_all(repo)
    assert rename.apply(repo, rules) == 0
    assert read(repo, 'sinterlib/migrate_state.py') == 'from sinterlib import old_names\n'
    (repo / 'sinterlib' / 'migrate_state.py').write_bytes(b'from sinterlib import old_names\nKEY = "cide_dir"\n')
    commit_all(repo)
    assert rename.plan(repo, rules).violations == ['sinterlib/migrate_state.py: import_only, would change cide x1']
    assert rename.apply(repo, rules) == 1
