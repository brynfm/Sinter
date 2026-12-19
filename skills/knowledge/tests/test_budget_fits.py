"""Tests for `knowledge.py fits` (j550 C1, D5): a rule-file change set priced against the per-file cap before saving.

Real git in tmp repos, reading no machine config. Limits are test values passed as parameters (the CLI tests patch
the constant, as test_budget_gate does). No escape sequences in this file: chr() spells newline, CR and backslash.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import knowledge
import knowledge_budget as budget
import knowledge_budget_files as files
from knowledge_budget_fits import REFUSED, fits

LIMIT = 20
TIMEOUT = 60.0
NEWLINE = chr(10)
CR = chr(13)
BACKSLASH = chr(92)
RULES = '.claude/rules'


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    """No real global or system git config (hooks, signing, fsmonitor, autocrlf) in any test git call."""
    config = tmp_path_factory.mktemp('git-config') / 'gitconfig'
    config.write_bytes(b'')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')


def setup_git(top: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'core.hooksPath=', '-c', 'core.fsmonitor=false', '-c', 'user.name=Test',
                    '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false', *args],
                   cwd=top, check=True, capture_output=True)


def body(size: int) -> str:
    """A rule-file text priced at `size` tokens."""
    return 'x' * round(size * budget.CHARS_PER_TOKEN)


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def rule(root: Path, name: str, size: int) -> Path:
    return put(root / RULES / name, body(size))


def commit(root: Path) -> None:
    setup_git(root, 'add', '-A')
    setup_git(root, 'commit', '-q', '-m', 'state')


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / 'proj'
    root.mkdir()
    setup_git(root, 'init', '-q')
    put(root / 'README.md', 'project')
    commit(root)
    return root


def run(root: Path, named=(), texts=(), new=(), ref='HEAD', limit=LIMIT, cwd=None,
        cap=1 << 20) -> tuple[int, list[str]]:
    return fits(root, list(named), [(name, text) for name, text in texts], list(new), ref=ref, limit=limit,
                cwd=root if cwd is None else cwd, cap=cap, timeout=TIMEOUT)


def proposal(tmp_path: Path, text: str, name: str = 'proposed.md') -> str:
    """A proposed text outside the project, as a capture writes one."""
    return str(put(tmp_path / 'proposals' / name, text))


def ok(path: str, before: int, after: int) -> str:
    return f'fits: ok {path} ~{before:,} -> ~{after:,}'


# --- one file ---

def test_growth_past_the_cap_exits_1_with_the_over_line_then_the_refusal(repo):
    rule(repo, 'a.md', 10)
    commit(repo)
    rule(repo, 'a.md', 30)
    assert run(repo, [f'{RULES}/a.md']) == (1, [f'over: {RULES}/a.md before ~10, after ~30, RULE_FILE_TOKENS {LIMIT}',
                                               REFUSED])


def test_the_over_line_formats_the_limit_like_the_sizes(repo):
    rule(repo, 'a.md', 900)
    commit(repo)
    rule(repo, 'a.md', 1_200)
    over = run(repo, [f'{RULES}/a.md'], limit=1_000)[1][0]
    assert over == f'over: {RULES}/a.md before ~900, after ~1,200, RULE_FILE_TOKENS 1,000'


def test_a_blob_over_the_cap_is_read_to_the_cap_and_priced_from_its_size(repo):
    rule(repo, 'a.md', 30)  # 105 bytes
    commit(repo)
    assert run(repo, [f'{RULES}/a.md'], cap=50) == (0, [ok(f'{RULES}/a.md', 30, 30)])


def test_a_blob_not_utf8_names_it_at_ref(repo, tmp_path):
    (repo / RULES).mkdir(parents=True)
    (repo / RULES / 'a.md').write_bytes(bytes([0x41, 0xFF, 0x41]))
    commit(repo)
    fixed = proposal(tmp_path, body(5))
    assert run(repo, texts=[(f'{RULES}/a.md', fixed)]) == (2, [f'not UTF-8: HEAD:{RULES}/a.md'])


def test_a_shrink_exits_0_with_one_ok_line(repo):
    rule(repo, 'a.md', 15)
    commit(repo)
    rule(repo, 'a.md', 5)
    assert run(repo, [f'{RULES}/a.md']) == (0, [ok(f'{RULES}/a.md', 15, 5)])


def test_a_new_small_file_by_text_file_exits_0_and_nothing_is_written(repo, tmp_path):
    proposed = proposal(tmp_path, body(8))
    assert run(repo, texts=[(f'{RULES}/new.md', proposed)]) == (0, [ok(f'{RULES}/new.md', 0, 8)])
    assert not (repo / RULES / 'new.md').exists()


def test_a_deletion_prices_the_after_side_as_zero(repo):
    rule(repo, 'a.md', 12)
    commit(repo)
    (repo / RULES / 'a.md').unlink()
    assert run(repo, [f'{RULES}/a.md']) == (0, [ok(f'{RULES}/a.md', 12, 0)])


@pytest.mark.parametrize('name', ['notes.md', '.claude/other/a.md', f'{RULES}/a.txt', '../outside/.claude/rules/a.md'])
def test_a_file_outside_a_rules_folder_or_not_md_is_not_a_rule_file(repo, tmp_path, name):
    put(repo / name, body(5)) if not name.startswith('..') else put(tmp_path / 'outside' / RULES / 'a.md', body(5))
    code, lines = run(repo, [name])
    assert code == 2 and len(lines) == 1 and lines[0].startswith('not a rule file: ')


def test_a_start_folder_rule_file_is_a_rule_file(repo):
    put(repo / 'sub' / RULES / 'a.md', body(5))
    assert run(repo, [f'sub/{RULES}/a.md']) == (0, [ok(f'sub/{RULES}/a.md', 0, 5)])


def test_an_unknown_ref_exits_2(repo):
    rule(repo, 'a.md', 5)
    assert run(repo, [f'{RULES}/a.md'], ref='no-such-branch') == (2, ['unknown REF: no-such-branch'])


@pytest.mark.parametrize('how', ['not a work tree', 'git missing'])
def test_with_no_git_the_before_side_is_absent(tmp_path, monkeypatch, how):
    root = tmp_path / 'plain'
    rule(root, 'small.md', 5)
    rule(root, 'big.md', 30)
    if how == 'git missing':
        monkeypatch.setattr(files, '_git_program', lambda: None)
    assert run(root, [f'{RULES}/small.md']) == (0, [ok(f'{RULES}/small.md', 0, 5)])
    code, lines = run(root, [f'{RULES}/big.md'])
    assert code == 1 and lines[0].startswith(f'over: {RULES}/big.md before ~0, after ~30')


def test_an_unborn_head_prices_every_before_as_absent(tmp_path):
    root = tmp_path / 'fresh'
    root.mkdir()
    setup_git(root, 'init', '-q')
    rule(root, 'a.md', 5)
    assert run(root, [f'{RULES}/a.md']) == (0, [ok(f'{RULES}/a.md', 0, 5)])


def test_an_unborn_head_still_guards_an_ignored_file(tmp_path):
    root = tmp_path / 'fresh'
    root.mkdir()
    setup_git(root, 'init', '-q')
    put(root / '.gitignore', f'{RULES}/local.md{NEWLINE}')
    rule(root, 'local.md', 5)
    assert run(root, [f'{RULES}/local.md']) == (2, [f'no before: pass --text-file: {RULES}/local.md'])


def test_a_crlf_text_file_against_its_lf_blob_prices_the_same(repo, tmp_path):
    lines = ['abcdef'] * 10  # 70 characters with LF: LIMIT exactly, not over; with CR LF it would be
    put(repo / RULES / 'a.md', NEWLINE.join(lines) + NEWLINE)
    commit(repo)
    crlf = proposal(tmp_path, (CR + NEWLINE).join(lines) + CR + NEWLINE)
    assert run(repo, texts=[(f'{RULES}/a.md', crlf)]) == (0, [ok(f'{RULES}/a.md', LIMIT, LIMIT)])


# --- git-ignored and new files ---

@pytest.fixture
def ignored(repo) -> Path:
    """`.claude/rules/local.md` ignored, over the cap on disk (Sinter's own sessions.md is such a file)."""
    put(repo / '.gitignore', f'{RULES}/local.md{NEWLINE}')
    commit(repo)
    rule(repo, 'local.md', 40)
    return repo


def test_an_ignored_over_file_shrunk_by_text_file_takes_its_disk_text_as_before(ignored, tmp_path):
    shrunk = proposal(tmp_path, body(35))  # still over: passes only because before = disk (40), already over
    assert run(ignored, texts=[(f'{RULES}/local.md', shrunk)]) == (0, [ok(f'{RULES}/local.md', 40, 35)])


def test_an_ignored_file_named_alone_has_no_before(ignored):
    assert run(ignored, [f'{RULES}/local.md']) == (2, [f'no before: pass --text-file: {RULES}/local.md'])


def test_new_on_an_ignored_file_makes_its_before_absent(ignored):
    code, lines = run(ignored, new=[f'{RULES}/local.md'])
    assert code == 1 and lines[0].startswith(f'over: {RULES}/local.md before ~0, after ~40')


def test_a_name_absent_at_ref_and_on_disk_is_no_such_file(repo):
    assert run(repo, [f'{RULES}/typo.md']) == (2, [f'no such file: {RULES}/typo.md'])


def test_new_with_no_disk_text_and_no_text_file_is_no_such_file(repo):
    assert run(repo, new=[f'{RULES}/later.md']) == (2, [f'no such file: {RULES}/later.md'])


@pytest.mark.parametrize('spelling', ['absolute', 'backslash', 'case', 'text file', 'new twice'])
def test_one_file_named_twice_in_any_spelling_exits_2(repo, tmp_path, spelling):
    if spelling == 'case' and os.name != 'nt':
        pytest.skip('one file in two cases: Windows only')
    rule(repo, 'a.md', 5)
    name = f'{RULES}/a.md'
    other = {'absolute': str(repo / RULES / 'a.md'), 'backslash': name.replace('/', BACKSLASH),
             'case': name.upper().replace('.MD', '.md')}
    if spelling == 'text file':
        result = run(repo, [name], texts=[(name, proposal(tmp_path, body(5)))])
    elif spelling == 'new twice':
        result = run(repo, new=[name, name])
    else:
        result = run(repo, [name, other[spelling]])
    assert result == (2, [f'named twice: {name}'])


def test_a_text_file_not_utf8_or_missing_exits_2(repo, tmp_path):
    bad = tmp_path / 'bad.md'
    bad.write_bytes(bytes([0xFF, 0xFE, 0x41]))
    assert run(repo, texts=[(f'{RULES}/a.md', str(bad))]) == (2, [f'not UTF-8: {bad}'])
    missing = tmp_path / 'missing.md'
    assert run(repo, texts=[(f'{RULES}/a.md', str(missing))]) == (2, [f'unreadable: {missing}'])


def test_a_relative_text_file_reads_from_the_cwd_and_prints_as_given(repo, tmp_path):
    put(tmp_path / 'drafts' / 'a.md', body(5))
    relative = 'drafts/a.md'
    assert run(repo, texts=[(f'{RULES}/a.md', relative)], cwd=tmp_path) == (0, [ok(f'{RULES}/a.md', 0, 5)])
    assert run(repo, texts=[(f'{RULES}/a.md', 'drafts/gone.md')], cwd=tmp_path) == (2, ['unreadable: drafts/gone.md'])


# --- change sets (D5 per-file) ---

def test_a_section_moved_to_a_new_file_with_the_same_paths_exits_0(repo):
    front = f'---{NEWLINE}paths:{NEWLINE}  - src/**{NEWLINE}---{NEWLINE}'
    put(repo / RULES / 'a.md', front + body(18))
    commit(repo)
    put(repo / RULES / 'a.md', front + body(10))
    put(repo / RULES / 'b.md', front + body(9))
    code, lines = run(repo, [f'{RULES}/a.md', f'{RULES}/b.md'])
    assert code == 0 and [line.split(' ~')[0] for line in lines] == [f'fits: ok {RULES}/a.md', f'fits: ok {RULES}/b.md']


def test_a_pure_rename_of_an_over_file_exits_0_and_a_grown_rename_is_refused(repo):
    rule(repo, 'old.md', 30)
    commit(repo)
    setup_git(repo, 'mv', f'{RULES}/old.md', f'{RULES}/new.md')
    names = [f'{RULES}/old.md', f'{RULES}/new.md']
    assert run(repo, names) == (0, [ok(names[0], 30, 0), ok(names[1], 30, 30)])
    rule(repo, 'new.md', 31)
    assert run(repo, names)[0] == 1


def test_growth_of_a_file_already_over_exits_0(repo):
    rule(repo, 'a.md', 30)
    commit(repo)
    rule(repo, 'a.md', 40)
    assert run(repo, [f'{RULES}/a.md']) == (0, [ok(f'{RULES}/a.md', 30, 40)])


def test_an_addition_to_a_file_in_an_over_read_exits_0(repo):
    """Two files loaded by one read, together over any read cap; one grows, still under the per-file cap."""
    front = f'---{NEWLINE}paths:{NEWLINE}  - src/**{NEWLINE}---{NEWLINE}'
    put(repo / RULES / 'a.md', front + body(15))
    put(repo / RULES / 'b.md', front + body(15))
    commit(repo)
    put(repo / RULES / 'a.md', front + body(18))
    code, lines = run(repo, [f'{RULES}/a.md'])
    assert code == 0 and lines[0].startswith(f'fits: ok {RULES}/a.md ~15 -> ~')


def test_an_over_file_split_into_parts_each_under_the_cap_exits_0(repo):
    rule(repo, 'a.md', 30)
    commit(repo)
    for name in ('a.md', 'b.md', 'c.md'):
        rule(repo, name, 10)
    names = [f'{RULES}/{name}' for name in ('a.md', 'b.md', 'c.md')]
    assert run(repo, names) == (0, [ok(names[0], 30, 10), ok(names[1], 0, 10), ok(names[2], 0, 10)])


def test_a_split_with_one_new_part_over_the_cap_names_that_part(repo):
    rule(repo, 'a.md', 40)
    commit(repo)
    rule(repo, 'a.md', 15)
    rule(repo, 'b.md', 25)
    code, lines = run(repo, [f'{RULES}/a.md', f'{RULES}/b.md'])
    assert code == 1
    assert lines == [f'over: {RULES}/b.md before ~0, after ~25, RULE_FILE_TOKENS {LIMIT}', REFUSED]


def test_fits_never_lists_files(repo, tmp_path, monkeypatch):
    rule(repo, 'a.md', 10)
    put(repo / '.gitignore', f'{RULES}/local.md{NEWLINE}')
    commit(repo)
    rule(repo, 'a.md', 12)
    rule(repo, 'local.md', 5)
    calls: list[tuple[str, ...]] = []
    real_run = files._run

    def spy(top, args, timeout, *rest):
        calls.append(args)
        return real_run(top, args, timeout, *rest)

    monkeypatch.setattr(files, '_run', spy)
    result = run(repo, [f'{RULES}/a.md', f'{RULES}/b.md'],
                 texts=[(f'{RULES}/local.md', proposal(tmp_path, body(4)))], new=[f'{RULES}/b.md'])
    assert result[0] == 2  # b.md: --new with no text; every other file priced first
    result = run(repo, [f'{RULES}/a.md'], texts=[(f'{RULES}/local.md', proposal(tmp_path, body(4)))])
    assert result[0] == 0
    assert calls and not [args for args in calls if 'ls-files' in args]


def test_a_planted_fsmonitor_never_runs(repo, tmp_path):
    log = tmp_path / 'ran.txt'
    script = put(tmp_path / 'tools' / 'record.py', NEWLINE.join([
        'import sys', 'with open(sys.argv[1], "a") as log:', '    log.write("ran" + chr(10))', 'sys.exit(1)', '']))
    command = f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}" "{log.as_posix()}"'
    rule(repo, 'a.md', 10)
    put(repo / '.gitignore', f'{RULES}/local.md{NEWLINE}')
    commit(repo)
    setup_git(repo, 'config', 'core.fsmonitor', command)
    rule(repo, 'local.md', 5)
    run(repo, [f'{RULES}/a.md'], texts=[(f'{RULES}/local.md', proposal(tmp_path, body(4)))])
    assert not log.exists()


# --- the command ---

def test_the_command_prints_ok_lines_and_exits_0(repo, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', LIMIT)
    monkeypatch.chdir(repo)
    rule(repo, 'a.md', 10)
    proposed = proposal(tmp_path, body(6))
    assert knowledge.main(['fits', f'{RULES}/a.md', '--text-file', f'{RULES}/b.md', proposed]) == 0
    assert capsys.readouterr().out.splitlines() == [ok(f'{RULES}/a.md', 0, 10), ok(f'{RULES}/b.md', 0, 6)]


def test_from_a_subfolder_names_are_root_relative_and_refuse_a_crossing(repo, monkeypatch, capsys):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', LIMIT)
    rule(repo, 'a.md', 30)
    put(repo / 'sub' / RULES / 'a.md', body(5))  # a start folder's own a.md: never the one named
    monkeypatch.chdir(repo / 'sub')
    assert knowledge.main(['fits', f'{RULES}/a.md', '--before', 'HEAD']) == 1
    assert capsys.readouterr().out.splitlines() == [
        f'over: {RULES}/a.md before ~0, after ~30, RULE_FILE_TOKENS {LIMIT}', REFUSED]


def test_names_may_follow_options(repo, monkeypatch, capsys):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', LIMIT)
    for name in ('a.md', 'b.md', 'c.md'):
        rule(repo, name, 5)
    monkeypatch.chdir(repo)
    assert knowledge.main(['fits', f'{RULES}/a.md', '--new', f'{RULES}/b.md', f'{RULES}/c.md']) == 0
    assert len(capsys.readouterr().out.splitlines()) == 3


@pytest.mark.parametrize('argv', [['fits'], ['fits', '--no-such-flag'], ['fits', '--text-file', 'only-one']])
def test_a_bad_command_line_is_argparse_usage_exit_2(repo, monkeypatch, capsys, argv):
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit) as stopped:
        knowledge.main(argv)
    assert stopped.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == '' and captured.err.startswith('usage:')
