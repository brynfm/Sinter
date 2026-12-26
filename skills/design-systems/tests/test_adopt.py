"""adopt: plan vs apply, the record, refusals before any write, take-over, re-adopt, the CLAUDE.md block."""
import json
import shutil
from pathlib import Path, PurePosixPath

import pytest

from design_system_adopt import BEGIN, END, RECORD, apply_adopt, claude_line, plan_adopt, project_root


@pytest.fixture
def project(tmp_path) -> Path:
    folder = tmp_path / 'project'
    (folder / '.git').mkdir(parents=True)
    return folder


def tree(project: Path) -> dict[str, bytes]:
    """Every file of the project but .git, posix path -> bytes."""
    return {path.relative_to(project).as_posix(): path.read_bytes() for path in project.rglob('*')
            if path.is_file() and '.git' not in path.relative_to(project).parts}


def record_of(project: Path) -> dict:
    return json.loads((project / RECORD).read_text(encoding='utf-8'))


def block(name: str) -> bytes:
    return f'{BEGIN}\n{claude_line(name)}\n{END}'.encode()


def adopt(cli, env, project, *args):
    return cli(env, 'adopt', *args, '--project', str(project))


def test_claude_line_is_exact():
    assert claude_line('sinter') == (
        'Design system: sinter (.claude/design-system.json). Before styling: '
        'python "$HOME/.claude/skills/design-systems/design_system.py" show sinter; use its tokens; '
        'project additions in tokens.local.css / theme.py.')


def test_plan_writes_nothing(env, shipped, cli, project):
    before = tree(project)
    code, out, err = adopt(cli, env, project, 'sinter')
    assert (code, err) == (0, '')
    assert tree(project) == before
    assert 'copy build/tokens.css -> assets/tokens.css' in out
    assert 'plan only' in out


def test_apply_copies_records_and_writes_the_line(tmp_path, env, shipped, shipped_version, project):
    plan = plan_adopt(project, 'sinter', None, {}, False, env, '2026-12-03')
    apply_adopt(project, plan)
    source = shipped / 'sinter'
    expected = {'assets/tokens.css': 'build/tokens.css', 'design_tokens.py': 'build/design_tokens.py',
                'assets/fonts/JetBrainsMono-Regular.ttf': 'fonts/JetBrainsMono-Regular.ttf',
                'assets/fonts/JetBrainsMono-Bold.ttf': 'fonts/JetBrainsMono-Bold.ttf',
                'assets/fonts/OFL.txt': 'fonts/OFL.txt',
                'assets/fonts/Inter-Regular.ttf': 'fonts/Inter-Regular.ttf',
                'assets/fonts/Inter-SemiBold.ttf': 'fonts/Inter-SemiBold.ttf',
                'assets/fonts/Inter-OFL.txt': 'fonts/Inter-OFL.txt'}
    for path, origin in expected.items():
        assert (project / path).read_bytes() == (source / origin).read_bytes(), path
    record = record_of(project)
    assert (record['name'], record['version'], record['source'], record['adopted']) == (
        'sinter', shipped_version, 'shipped', '2026-12-03')
    assert len(record['files']) == 8
    assert [entry['path'] for entry in record['files']] == sorted(expected)
    assert {entry['path']: entry['from'] for entry in record['files']} == expected
    assert {entry['path']: entry['platform'] for entry in record['files']}['design_tokens.py'] == 'python'
    text = (project / RECORD).read_text(encoding='utf-8')
    assert str(tmp_path) not in text and tmp_path.as_posix() not in text
    for entry in record['files']:
        for value in (entry['path'], entry['from']):
            assert not PurePosixPath(value).is_absolute() and ':' not in value and '\\' not in value
    claude = (project / 'CLAUDE.md').read_text(encoding='utf-8')
    assert claude.count(claude_line('sinter')) == 1
    assert claude.index(BEGIN) < claude.index(claude_line('sinter')) < claude.index(END)


def test_python_only_with_to(env, shipped, cli, project):
    code, _, err = adopt(cli, env, project, 'sinter', '--platform', 'python', '--to', 'gui', '--apply')
    assert (code, err) == (0, '')
    copied = set(tree(project)) - {'CLAUDE.md', RECORD.as_posix()}
    assert copied == {'gui/design_tokens.py'}
    assert [entry['platform'] for entry in record_of(project)['files']] == ['python']


def test_two_platforms_need_platform_dir_form(env, shipped, cli, project):
    code, _, err = adopt(cli, env, project, 'sinter', '--to', 'gui', '--apply')
    assert code == 2
    assert 'web=' in err
    assert tree(project) == {}


def test_per_platform_destinations(env, shipped, cli, project):
    code, _, err = adopt(cli, env, project, 'sinter', '--to', 'web=gui/assets', '--to', 'python=gui', '--apply')
    assert (code, err) == (0, '')
    for path in ('gui/assets/tokens.css', 'gui/assets/fonts/OFL.txt', 'gui/design_tokens.py'):
        assert (project / path).is_file(), path


def test_unrecorded_file_is_refused_then_taken_over(env, shipped, cli, project):
    target = project / 'assets' / 'tokens.css'
    target.parent.mkdir()
    target.write_bytes(b'old\n')
    code, _, err = adopt(cli, env, project, 'sinter', '--apply')
    assert code == 2
    assert 'assets/tokens.css' in err
    assert tree(project) == {'assets/tokens.css': b'old\n'}
    code, out, err = adopt(cli, env, project, 'sinter', '--take-over', '--apply')
    assert (code, err) == (0, '')
    assert 'rename assets/tokens.css -> assets/tokens.css.pre-adopt' in out
    assert (project / 'assets' / 'tokens.css.pre-adopt').read_bytes() == b'old\n'
    assert target.read_bytes() == (shipped / 'sinter' / 'build' / 'tokens.css').read_bytes()


def test_take_over_refuses_when_pre_adopt_exists(env, shipped, cli, project):
    folder = project / 'assets'
    folder.mkdir()
    (folder / 'tokens.css').write_bytes(b'old\n')
    (folder / 'tokens.css.pre-adopt').write_bytes(b'older\n')
    before = tree(project)
    code, _, err = adopt(cli, env, project, 'sinter', '--take-over', '--apply')
    assert code == 2
    assert 'assets/tokens.css ' in err or 'assets/tokens.css:' in err
    assert 'assets/tokens.css.pre-adopt' in err
    assert tree(project) == before


def test_edited_copy_refused_on_readopt(env, shipped, cli, project):
    assert adopt(cli, env, project, 'sinter', '--apply')[0] == 0
    target = project / 'assets' / 'tokens.css'
    target.write_bytes(target.read_bytes() + b'/* mine */\n')
    before = tree(project)
    code, _, err = adopt(cli, env, project, 'sinter', '--apply')
    assert code == 2
    assert 'assets/tokens.css' in err
    assert tree(project) == before


def test_crlf_only_copy_counts_as_unedited(env, shipped, cli, project):
    assert adopt(cli, env, project, 'sinter', '--apply')[0] == 0
    target = project / 'assets' / 'tokens.css'
    target.write_bytes(target.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
    code, out, _ = cli(env, 'check', '--project', str(project))
    assert code == 0
    assert 'same: assets/tokens.css' in out.splitlines()
    code, _, err = adopt(cli, env, project, 'sinter', '--apply')
    assert (code, err) == (0, '')
    code, out, _ = cli(env, 'check', '--project', str(project))
    assert code == 0
    assert 'same: assets/tokens.css' in out.splitlines()


def test_dropped_platform_removes_unedited_and_leaves_edited(env, shipped, cli, project):
    assert adopt(cli, env, project, 'sinter', '--apply')[0] == 0
    python_file = project / 'design_tokens.py'
    python_file.write_bytes(python_file.read_bytes() + b'# mine\n')
    edited = python_file.read_bytes()
    code, out, err = adopt(cli, env, project, 'sinter', '--platform', 'web', '--apply')
    assert (code, err) == (0, '')
    assert python_file.read_bytes() == edited
    assert 'left (edited here): design_tokens.py' in out.splitlines()
    assert 'python' not in {entry['platform'] for entry in record_of(project)['files']}

    python_file.unlink()
    assert adopt(cli, env, project, 'sinter', '--platform', 'web', '--platform', 'python', '--apply')[0] == 0
    assert python_file.is_file()
    code, out, err = adopt(cli, env, project, 'sinter', '--platform', 'web', '--apply')
    assert (code, err) == (0, '')
    assert 'remove design_tokens.py' in out.splitlines()
    assert not python_file.exists()
    assert 'python' not in {entry['platform'] for entry in record_of(project)['files']}


SINTER_BLOCK_FILE = b'# P\n\n' + block('sinter') + b'\ntail\n'


@pytest.mark.parametrize('case, before, expected', [
    ('absent', None, block('sinter') + b'\n'),
    ('no markers', b'# Project\n\nNotes.\n', b'# Project\n\nNotes.\n\n' + block('sinter') + b'\n'),
    ('one block', SINTER_BLOCK_FILE, b'# P\n\n' + block('sample') + b'\ntail\n'),
    ('only begin', b'# P\n' + BEGIN.encode() + b'\nx\n', None),
    ('two blocks', b'# P\n' + block('sinter') + b'\n' + block('sinter') + b'\n', None),
    ('end before begin', b'# P\n' + END.encode() + b'\nx\n' + BEGIN.encode() + b'\n', None),
], ids=lambda value: value if isinstance(value, str) else '')
def test_claude_md_markers(env, shipped, sample, cli, project, case, before, expected):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    name = 'sample' if case == 'one block' else 'sinter'
    claude = project / 'CLAUDE.md'
    if before is not None:
        claude.write_bytes(before)
    snapshot = tree(project)
    code, _, err = adopt(cli, env, project, name, '--apply')
    if expected is None:
        assert code == 2
        assert 'CLAUDE.md' in err
        assert tree(project) == snapshot
        return
    assert (code, err) == (0, '')
    assert claude.read_bytes() == expected
    if case == 'one block':
        text = claude.read_text(encoding='utf-8')
        assert text.count(claude_line('sample')) == 1
        assert 'sinter' not in text


def test_destination_outside_project_refused(tmp_path, env, shipped, cli, project):
    code, _, err = adopt(cli, env, project, 'sinter', '--platform', 'python', '--to', '../out', '--apply')
    assert code == 2
    assert 'out/design_tokens.py' in err
    assert tree(project) == {}
    assert not (tmp_path / 'out').exists()


def test_crlf_claude_md_stays_crlf(env, shipped, cli, project):
    old = b'# P\r\n\r\nNotes.\r\n'
    claude = project / 'CLAUDE.md'
    claude.write_bytes(old)
    assert adopt(cli, env, project, 'sinter', '--apply')[0] == 0
    data = claude.read_bytes()
    assert data.startswith(old)
    assert claude_line('sinter').encode() in data
    assert data.count(b'\n') == data.count(b'\r\n')
    assert data.endswith(b'\r\n')


def test_registered_source_with_unreleased_edit_refused(env, shipped, sample, cli, project):
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    path = sample / 'build' / 'tokens.css'
    path.write_bytes(path.read_bytes() + b'/* edited */\n')
    code, _, err = adopt(cli, env, project, 'sample', '--apply')
    assert code == 2
    assert 'release' in err
    assert tree(project) == {}


def test_adopt_unknown_or_vanished_source_names_register(env, shipped, sample, cli, project):
    code, _, err = adopt(cli, env, project, 'acme')
    assert code == 2 and 'register' in err
    assert cli(env, 'register', 'sample', str(sample))[0] == 0
    shutil.rmtree(sample)
    code, _, err = adopt(cli, env, project, 'sample', '--apply')
    assert code == 2
    assert 'register' in err
    assert 'Traceback' not in err
    assert tree(project) == {}


def test_project_root_found_from_a_subfolder(tmp_path, project):
    (project / 'src').mkdir()
    assert project_root(project / 'src') == project
    worktree = tmp_path / 'worktree'
    (worktree / 'deep').mkdir(parents=True)
    (worktree / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')
    assert project_root(worktree / 'deep') == worktree


PLAIN = b'# P\n'


@pytest.mark.parametrize('present, holding, written', [
    (('AGENTS.md',), None, 'AGENTS.md'),
    (('CLAUDE.md',), None, 'CLAUDE.md'),
    (('AGENTS.md', 'CLAUDE.md'), None, 'CLAUDE.md'),
    (('AGENTS.md', 'CLAUDE.md'), 'AGENTS.md', 'AGENTS.md'),
    ((), None, 'CLAUDE.md'),
], ids=['agents only', 'claude only', 'both, no block', 'both, AGENTS.md holds it', 'neither'])
def test_block_goes_to_the_file_holding_it_else_the_one_claude_code_loads(env, shipped, cli, project, present, holding, written):
    for name in present:
        (project / name).write_bytes(PLAIN + b'\n' + block('old') + b'\n' if name == holding else PLAIN)
    code, _, err = adopt(cli, env, project, 'sinter', '--apply')
    assert (code, err) == (0, '')
    assert claude_line('sinter') in (project / written).read_text(encoding='utf-8')
    for name in {'AGENTS.md', 'CLAUDE.md'} - {written}:
        path = project / name
        assert (path.read_bytes() == PLAIN) if name in present else not path.exists()


def test_both_holding_the_block_refused_naming_both(env, shipped, cli, project):
    for name in ('AGENTS.md', 'CLAUDE.md'):
        (project / name).write_bytes(PLAIN + block('old') + b'\n')
    snapshot = tree(project)
    code, _, err = adopt(cli, env, project, 'sinter', '--apply')
    assert code == 2
    assert 'AGENTS.md' in err and 'CLAUDE.md' in err
    assert tree(project) == snapshot


def test_a_claude_md_above_the_project_decides_too(env, shipped, cli, project):
    # fault: the block in an AGENTS.md Claude Code skips
    (project / 'AGENTS.md').write_bytes(PLAIN)
    (project.parent / 'CLAUDE.md').write_bytes(PLAIN)
    assert adopt(cli, env, project, 'sinter', '--apply')[0] == 0
    assert claude_line('sinter') in (project / 'CLAUDE.md').read_text(encoding='utf-8')
    assert (project / 'AGENTS.md').read_bytes() == PLAIN


def test_the_instruction_file_rules_are_the_sessions_skills():
    skills = Path(__file__).resolve().parents[2]
    ours, theirs = (skills / name / 'skill' / 'instruction_files.py' for name in ('design-systems', 'sessions'))
    assert ours.read_bytes() == theirs.read_bytes()
