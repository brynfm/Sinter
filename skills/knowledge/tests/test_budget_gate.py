"""budget, the gate (j550 T3): item lines, `fix:` blocks, the last line, exit codes, `--warn-only`, start folders by
the gate flag. Limits and the gate flag are passed as parameters; projects are real `git init` folders in tmp."""
import subprocess
from pathlib import Path

import pytest

import knowledge
import knowledge_budget as budget
import knowledge_budget_files
import knowledge_budget_fix as fix
from knowledge_notes import PATHS_UNPARSED
from knowledge_setup import PROJECT_MARKER, standard_part

TEXT = 'word ' * 70  # 350 characters = 100 tokens
LOOSE = dict(rule=10**6, read=10**6, always=10**6, index=10**6)
SKILLS = Path(__file__).resolve().parents[2]


def put(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def rule(root: Path, relative: str, paths=None, body=TEXT) -> Path:
    head = '---\npaths:\n' + ''.join(f'  - "{pattern}"\n' for pattern in paths) + '---\n' if paths else ''
    return put(root, relative, head + body)


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A git work tree (no commits: git lists untracked files) that is also the cwd."""
    root = tmp_path / 'proj'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True, capture_output=True)
    monkeypatch.chdir(root)
    return root


def gate(root: Path, warn_only=False, flag=True, worst_reads=5, list_files=None, **limits):
    verdict = fix.gate_verdict(root, start_folders_gate=flag, limit=budget.limits(**{**LOOSE, **limits}),
                               list_files=list_files)
    return fix.outcome(verdict, root, warn_only=warn_only, start_folders_gate=flag, worst_reads=worst_reads)


def block(lines: list[str], start: str) -> list[str]:
    """The `fix:` block whose first line starts with `start`."""
    first = next(index for index, line in enumerate(lines) if line.startswith(start))
    end = next((index for index in range(first + 1, len(lines)) if not lines[index].startswith(' ')), len(lines))
    return lines[first:end]


# --- exit 0 and 1 ------------------------------------------------------------------------------------------------

def test_a_project_within_budget_exits_0_with_budget_within(repo, capsys):
    rule(repo, '.claude/rules/a.md', ['src/**'], body='one line\n')
    put(repo, 'src/a.py', 'x\n')
    assert knowledge.main(['budget']) == 0
    assert capsys.readouterr().out.splitlines()[-1] == 'budget: within'


def test_a_rule_file_over_fails_with_a_block_naming_its_three_largest_sections(repo):
    sections = '# A\n' + 'word ' * 100 + '\n## B\n' + 'word ' * 60 + '\n## C\n' + 'word ' * 30 + '\n## D\nx\n'
    rule(repo, '.claude/rules/big.md', ['src/**'], body=sections)
    lines, code = gate(repo, rule=50)
    assert code == 1
    assert lines[0].startswith('budget: .claude/rules/big.md: ~') and 'over the 50 one rule file may hold' in lines[0]
    found = block(lines, 'fix: .claude/rules/big.md')
    assert [line.split(':')[0].strip() for line in found[1:4]] == ['A', 'B', 'C']
    assert not any(line.strip().startswith('D:') for line in found)
    assert fix.RULE_FILE_FIX in found[-1]
    assert lines[-1] == 'budget: over, 1 items, 1 failing'


def test_a_read_over_names_its_group_rule_files_patterns_and_match_counts(repo):
    rule(repo, '.claude/rules/a.md', ['src/**'])
    rule(repo, '.claude/rules/b.md', ['src/net/*.py'])
    put(repo, 'src/net/socket.py', 'x\n')
    put(repo, 'src/ui/view.py', 'x\n')
    lines, code = gate(repo, read=150)
    assert code == 1
    assert block(lines, 'fix: read group') == [
        'fix: read group, 1 file over READ_TOKENS 150 (worst src/net/socket.py, ~200 tokens), loading:',
        '  .claude/rules/a.md: `src/**` matches 2 project files',
        '  .claude/rules/b.md: `src/net/*.py` matches 1 project files',
        f'  {fix.READ_FIX}']
    assert lines[-1] == 'budget: over, 1 items, 1 failing'


def test_read_groups_past_worst_reads_are_counted_and_the_last_line_counts_every_item(repo):
    for number in range(4):
        rule(repo, f'.claude/rules/r{number}.md', [f'g{number}/**'])
        put(repo, f'g{number}/a.py', 'x\n')
    put(repo, 'g0/b.py', 'x\n')
    lines, code = gate(repo, read=50, worst_reads=2)
    assert code == 1
    assert sum(line.startswith('fix: read group') for line in lines) == 2
    assert '+2 more read groups over' in lines
    assert 'budget: and 3 more files whose read loads over 50 tokens' in lines
    assert lines[-1] == 'budget: over, 5 items, 5 failing'


def test_malformed_paths_shows_as_an_always_item_with_the_reason(repo):
    put(repo, '.claude/rules/typo.md', '---\npaths: [src/**\n---\n' + TEXT)
    lines, code = gate(repo, always=50)
    assert code == 1
    assert 'budget: always loaded: 1 rule file without paths:, ~100 tokens, over 50' in lines
    found = block(lines, 'fix: always loaded in .')
    assert any(line.startswith('    .claude/rules/typo.md: ~') and PATHS_UNPARSED in line for line in found)


def test_an_import_outside_the_project_prints_its_not_priced_line(repo):
    put(repo, 'CLAUDE.md', '# P\n@~/secret.md\n@../x.md\n')
    lines, code = gate(repo)
    assert code == 0
    assert 'budget: import outside the project, not priced: ~/secret.md' in lines
    assert 'budget: import outside the project, not priced: ../x.md' in lines
    assert lines[-1] == 'budget: within'


def test_sinter_written_rule_files_name_sinter_as_the_fix_owner(repo):
    put(repo, '.claude/rules/sessions.md', '<!-- /sessions agreement for: Owner -->\n# Working\n' + TEXT)
    put(repo, '.claude/rules/knowledge.md', standard_part() + PROJECT_MARKER + '\n## This project\n')
    put(repo, '.claude/rules/notes.md', '# Notes\n' + TEXT)
    lines, code = gate(repo, always=50)
    assert code == 1
    found = block(lines, 'fix: always loaded in .')
    owners = [line.strip().split(':')[0] for line in found if fix.SINTER_WRITTEN in line]
    assert sorted(owners) == ['.claude/rules/knowledge.md', '.claude/rules/sessions.md']


def test_a_tab_in_a_heading_never_breaks_the_fix_block(repo):
    rule(repo, '.claude/rules/big.md', ['src/**'], body='# A\tB\n' + TEXT)
    lines, code = gate(repo, rule=50)
    assert code == 1
    assert block(lines, 'fix: .claude/rules/big.md')[1].startswith('  A B: ~')


def test_a_read_loading_a_claude_md_says_files_not_rule_files(repo):
    rule(repo, '.claude/rules/a.md', ['sub/**'])
    put(repo, 'sub/CLAUDE.md', TEXT)
    put(repo, 'sub/x.py', 'x\n')
    lines, code = gate(repo, read=150)
    assert code == 1
    assert any(line.startswith('budget: sub/x.py: reading it loads 2 files (.claude/rules/a.md, sub/CLAUDE.md)')
               for line in lines)


def test_a_rule_file_linked_out_of_the_root_is_named_not_priced(repo, monkeypatch):
    rule(repo, '.claude/rules/linked.md', ['src/**'])
    real = budget.read_inside

    def linked_out(path, root, cap):
        return None if Path(path).name == 'linked.md' else real(path, root, cap)
    monkeypatch.setattr(budget, 'read_inside', linked_out)
    assert gate(repo) == (['budget: rule file outside the project, not priced: .claude/rules/linked.md',
                           'budget: within'], 0)


# --- exit 2 ------------------------------------------------------------------------------------------------------

def test_a_rules_folder_unreadable_is_one_line_exit_2(repo, monkeypatch):
    rule(repo, '.claude/rules/a.md')
    real = budget.os.scandir

    def refuse(path):
        if '.claude' in str(path):
            raise PermissionError(13, 'denied')
        return real(path)
    monkeypatch.setattr(budget.os, 'scandir', refuse)
    assert gate(repo, warn_only=True) == (['rules folder unreadable: .claude/rules'], 2)


def test_a_rule_file_not_utf8_is_one_line_exit_2(repo):
    (repo / '.claude/rules').mkdir(parents=True)
    (repo / '.claude/rules/a.md').write_bytes(b'\xff\xfe bad')
    assert gate(repo) == (['not UTF-8: .claude/rules/a.md'], 2)


def test_an_unreadable_guide_is_one_line_exit_2(repo, monkeypatch):
    put(repo, 'CLAUDE.md', '# P\n')
    put(repo, 'AGENTS.md', '# Guide\n')
    real = budget.read_inside

    def refuse(path, root, cap):
        if Path(path).name == 'AGENTS.md':
            raise knowledge_budget_files.Unreadable(f'{path}: denied')
        return real(path, root, cap)
    monkeypatch.setattr(budget, 'read_inside', refuse)
    assert gate(repo) == (['unreadable: AGENTS.md'], 2)


def test_a_failing_file_list_is_one_line_exit_2_with_no_walk(repo, monkeypatch):
    def late(top):
        raise knowledge_budget_files.GitTimeout('git ls-files past 1 s')
    walked = []  # spec Tests: no rglob fallback when git cannot list
    monkeypatch.setattr(Path, 'rglob', lambda self, *args, **kwargs: walked.append(self) or iter(()))
    assert gate(repo, list_files=late) == (['cannot list files: git ls-files past 1 s'], 2)
    assert walked == []


def test_outside_a_work_tree_the_command_cannot_list_files(project, capsys):
    assert knowledge.main(['budget']) == 2
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith('cannot list files: ')


def test_a_bad_argument_is_argparse_usage_exit_2(repo, capsys):
    with pytest.raises(SystemExit) as stopped:
        knowledge.main(['budget', '--no-such-flag'])
    assert stopped.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == '' and captured.err.startswith('usage:')


@pytest.mark.parametrize('flag', [['--json'], ['--cwd', '.'], ['--deadline-seconds', '1']],
                         ids=['json', 'cwd', 'deadline'])
def test_a_start_line_option_without_start_line_is_usage_exit_2(repo, capsys, flag):
    with pytest.raises(SystemExit) as stopped:
        knowledge.main(['budget', *flag])
    captured = capsys.readouterr()
    assert stopped.value.code == 2 and captured.out == '' and '--start-line' in captured.err


# --- start folders by the gate flag ------------------------------------------------------------------------------

def test_a_start_folder_over_item_fails_with_the_gate_and_is_a_note_without_it(repo):
    put(repo, 'sub/CLAUDE.md', '# Sub\n')
    rule(repo, 'sub/.claude/rules/big.md', ['x/**'])
    lines, code = gate(repo, rule=50, flag=True)
    assert code == 1
    assert lines[0].startswith('budget: sub/.claude/rules/big.md: ~100 tokens, over the 50')
    assert lines[-1] == 'budget: over, 1 items, 1 failing'
    lines, code = gate(repo, rule=50, flag=False)
    assert code == 0
    assert lines[0].startswith('budget: note sub/.claude/rules/big.md: ~100 tokens, over the 50')
    assert not any(line.startswith('fix:') for line in lines)
    assert lines[-1] == 'budget: over, 1 items, 0 failing'


def test_a_start_folder_not_priced_is_exit_2_with_the_gate_and_a_counted_note_without_it(repo):
    put(repo, 'sub/CLAUDE.md', '# Sub\n')
    (repo / 'sub/.claude/rules').mkdir(parents=True)
    (repo / 'sub/.claude/rules/a.md').write_bytes(b'\xff bad')
    line = 'start folder not priced: sub (not UTF-8: sub/.claude/rules/a.md)'
    assert gate(repo, flag=True) == ([line], 2)
    lines, code = gate(repo, flag=False)
    assert code == 0
    assert lines == [f'budget: note {line}', 'budget: over, 1 items, 0 failing']


@pytest.mark.parametrize('flag', [True, False])
def test_start_folders_past_the_cap_are_a_counted_note_with_or_without_the_gate(repo, flag):
    # Ruling R3 (j760 review M5): a pricing limit, not an unreadable project: never exit 2.
    put(repo, 'sub/CLAUDE.md', '# Sub\n')
    assert gate(repo, start_folders=0, flag=flag) == (
        ['budget: note start folder not priced: sub: past START_FOLDERS_MAX', 'budget: over, 1 items, 0 failing'], 0)


def test_a_git_ignored_claude_local_md_start_folder_is_skipped_and_counted(repo):
    put(repo, '.gitignore', 'CLAUDE.local.md\n')
    put(repo, 'sub/CLAUDE.local.md', '# Local\n')
    lines, code = gate(repo)
    assert (lines, code) == (['budget: note start folders skipped: 1', 'budget: within'], 0)


# --- the AGENTS.md fallback, per start-folder chain (j760 review I1) ----------------------------------------------

def test_a_claude_md_in_a_start_folder_turns_the_root_agents_md_fallback_off_there(repo):
    put(repo, 'AGENTS.md', '# Root guide\n' + TEXT)
    put(repo, 'sub/CLAUDE.md', '# Sub\n' + 'word ' * 50)
    found = fix.gate_verdict(repo, start_folders_gate=True, limit=budget.limits(**{**LOOSE, 'always': 150}))
    sub = [item for item in found.items if item.kind == 'always' and item.root == 'sub']
    assert [line.split('\t')[0] for line in sub[0].detail.splitlines()] == ['sub/CLAUDE.md']
    assert fix.outcome(found, repo, start_folders_gate=True)[1] == 0


def test_a_start_folder_under_the_fallback_loads_every_agents_md_on_its_chain(repo):
    put(repo, 'AGENTS.md', '# Root guide\n' + TEXT)
    put(repo, 'sub/AGENTS.md', '# Sub guide\n' + TEXT)
    rule(repo, 'sub/.claude/rules/r.md', ['q/**'], body='# r\n')
    lines, code = gate(repo, always=150)
    assert code == 1
    assert any(line.startswith('budget: always loaded in sub: AGENTS.md + sub/AGENTS.md, ~') for line in lines)
    assert not any('guide' in line for line in lines if line.startswith('budget: '))


# --- the D2 switch -----------------------------------------------------------------------------------------------

def test_warn_only_prints_the_items_and_exits_0_where_the_strict_run_exits_1(repo):
    rule(repo, '.claude/rules/big.md', ['src/**'])
    strict, strict_code = gate(repo, rule=50)
    warned, warned_code = gate(repo, rule=50, warn_only=True)
    assert (strict_code, warned_code) == (1, 0)
    assert warned == [strict[0], 'budget: over, 1 items, 0 failing']


def test_the_warn_only_flag_reaches_the_gate_from_the_command_line(repo, capsys, monkeypatch):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', 50)
    rule(repo, '.claude/rules/big.md', ['src/**'])
    assert knowledge.main(['budget', '--warn-only']) == 0
    assert capsys.readouterr().out.splitlines()[-1] == 'budget: over, 1 items, 0 failing'
    assert knowledge.main(['budget']) == 1
    assert capsys.readouterr().out.splitlines()[-1] == 'budget: over, 1 items, 1 failing'


# --- generators, Sinter's share, check -----------------------------------------------------------------------------

def test_a_refresh_in_an_over_project_still_writes(repo):
    old = '<!-- knowledge standard part v1: refreshed by knowledge.py setup --refresh; edit the project part below -->'
    big = 'word ' * (budget.RULE_FILE_TOKENS * 2)
    put(repo, '.claude/rules/knowledge.md', f'{old}\nold text\n{PROJECT_MARKER}\n## This project\n{big}\n')
    lines, code = gate(repo, **budget.limits().__dict__)
    assert code == 1
    # Mostly the project's own part: the cut is that part, never "raise it to Sinter" (j760 review I2).
    assert not any(fix.SINTER_WRITTEN in line for line in lines)
    assert any(line.startswith("  .claude/rules/knowledge.md: cut this project's part") for line in lines)
    assert knowledge.main(['setup', '--refresh']) == 0
    assert (repo / '.claude/rules/knowledge.md').read_bytes().decode('utf-8').startswith(standard_part())


@pytest.mark.parametrize('excess_below_sinter, sinter_owns', [(True, True), (False, False)])
def test_sinter_owns_a_rule_file_only_when_cutting_its_part_alone_brings_the_file_within(repo, excess_below_sinter,
                                                                                         sinter_owns):
    text = f'{standard_part()}{PROJECT_MARKER}\n## This project\n{TEXT}'
    put(repo, '.claude/rules/knowledge.md', text)
    sinter, project = fix.sinter_split(repo, '.claude/rules/knowledge.md')
    assert sinter > project  # the bigger share is Sinter's either way: the excess decides
    size = budget.tokens(text)
    cap = size - sinter + 1 if excess_below_sinter else size - sinter - 1  # excess = sinter -1 / +1
    lines, code = gate(repo, rule=cap)
    found = block(lines, 'fix: .claude/rules/knowledge.md')
    assert code == 1 and any(fix.SINTER_WRITTEN in line for line in found) is sinter_owns


def test_sinter_written_standard_parts_stay_within_their_share_of_always_loaded():
    sessions = SKILLS / 'sessions' / 'skill'
    script = '~/.claude/skills/sessions/sessions.py'
    agreement = '\n'.join((sessions / name).read_text(encoding='utf-8').partition('<!-- below:')[0].replace('<user>', 'Owner')
                          .replace('<script>', script) for name in ('agreement.md', 'coordinator-rules.md'))
    priced = budget.tokens(standard_part()) + budget.tokens('<!-- /sessions agreement for: Owner -->\n' + agreement)
    assert priced <= budget.SINTER_ALWAYS_SHARE * budget.ALWAYS_TOKENS


def test_the_agreement_copies_equal_the_sessions_skill_ones():
    source = (SKILLS / 'sessions' / 'skill' / 'sessions_base.py').read_text(encoding='utf-8')
    assert f"AGREEMENT_MARK = re.compile(r'{fix.AGREEMENT_MARK.pattern}', re.MULTILINE)" in source
    assert f"PROJECT_PART = '{fix.PROJECT_PART}'" in source


def test_check_output_exit_and_files_are_unchanged_by_budget_on_the_same_project(repo, capsys, monkeypatch):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', 50)
    rule(repo, '.claude/rules/big.md', ['src/**'])
    put(repo, 'src/a.py', 'x\n')
    put(repo, 'docs/knowledge/glossary.md', '# Glossary\n')
    knowledge.main(['index'])
    capsys.readouterr()

    def files() -> dict[str, bytes]:
        return {path.relative_to(repo).as_posix(): path.read_bytes() for path in repo.rglob('*')
                if path.is_file() and '.git' not in path.relative_to(repo).parts}
    before = files()
    assert knowledge.main(['check']) == 0
    checked = capsys.readouterr().out
    assert checked.splitlines() == [
        'budget: .claude/rules/big.md: ~100 tokens, over the 50 one rule file may hold: rules only '
        '(history to docs/evidence/), split by subsystem']
    assert knowledge.main(['budget']) == 1
    capsys.readouterr()
    assert files() == before
    assert knowledge.main(['check']) == 0
    assert capsys.readouterr().out == checked
