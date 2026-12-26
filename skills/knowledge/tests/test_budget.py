"""Tests for the rule budget (j278): what one rule file, one file read and every session load, as warnings."""
import pytest

import knowledge
import knowledge_budget as budget

BIG = 'word ' * 400  # 2,000 characters


def rule(write, name, paths, body=BIG):
    head = f'---\npaths:\n' + ''.join(f'  - "{pattern}"\n' for pattern in paths) + '---\n' if paths else ''
    return write(f'.claude/rules/{name}', head + f'# {name}\n' + body)


def test_patterns_match_as_claude_code_globs_do():
    assert budget.pattern_regex('src/**/*.ts').fullmatch('src/a.ts')
    assert budget.pattern_regex('src/**/*.ts').fullmatch('src/x/y/a.ts')
    assert not budget.pattern_regex('*.md').fullmatch('docs/a.md')
    assert budget.pattern_regex('*.md').fullmatch('README.md')
    assert budget.pattern_regex('**/*.h').fullmatch('a.h')
    assert budget.pattern_regex('src/**/*.{ts,tsx}').fullmatch('src/ui/x.tsx')
    assert budget.pattern_regex('Scripts/{perf,run}*.ps1').fullmatch('Scripts/perf-gate.ps1')
    assert not budget.pattern_regex('src/a?.py').fullmatch('src/a/b.py')


def test_a_rule_file_over_its_budget_is_named_and_one_under_is_not(write, project):
    rule(write, 'areas/big.md', ['src/**'])
    rule(write, 'areas/small.md', ['lib/**'], body='one line\n')
    lines = budget.report(project, rule_tokens=400, read_tokens=100_000, always_tokens=100_000)
    assert lines == ['.claude/rules/areas/big.md: ~576 tokens, over the 400 one rule file may hold: rules only '
                     '(history to docs/evidence/), split by subsystem']


def test_a_rule_file_is_priced_without_its_frontmatter_which_claude_code_strips(write, project):
    # A long paths: list costs nothing in context: the injected text starts at the body (transcript 5e0612ba).
    rule(write, 'areas/long.md', [f'src/module{number}/file.py' for number in range(200)], body='one line\n')
    write('src/module0/file.py', 'x\n')
    assert budget.report(project, rule_tokens=50, read_tokens=50, always_tokens=100_000) == []


def test_a_read_that_loads_rule_files_past_the_budget_names_the_file_and_the_rules(write, project):
    rule(write, 'areas/a.md', ['src/**'])
    rule(write, 'doctrine/b.md', ['src/net/*.py'])
    write('src/net/socket.py', 'x\n')
    write('src/ui/view.py', 'x\n')
    lines = budget.report(project, rule_tokens=100_000, read_tokens=1_000, always_tokens=100_000)
    assert lines == ['src/net/socket.py: reading it loads 2 rule files (.claude/rules/areas/a.md, '
                     '.claude/rules/doctrine/b.md), ~1,151 tokens, over 1,000: narrow their paths: or split them']


def test_only_the_worst_reads_are_listed_then_a_count(write, project):
    rule(write, 'areas/a.md', ['src/**'])
    for number in range(8):
        write(f'src/f{number}.py', 'x\n')
    lines = budget.report(project, rule_tokens=100_000, read_tokens=100, always_tokens=100_000)
    assert len(lines) == budget.WORST_READS + 1
    assert lines[-1] == f'and {8 - budget.WORST_READS} more files whose read loads over 100 tokens'


def test_claude_md_and_rules_without_paths_count_as_always_loaded(write, project):
    write('CLAUDE.md', '# Project\n' + BIG)
    rule(write, 'sessions.md', None)
    rule(write, 'areas/scoped.md', ['src/**'])
    lines = budget.report(project, rule_tokens=100_000, read_tokens=100_000, always_tokens=1_000)
    assert lines == ['always loaded: CLAUDE.md + 1 rule file without paths:, ~1,149 tokens, over 1,000']


def test_budget_lines_print_after_errors_and_never_fail_the_check(write, project, capsys, monkeypatch):
    monkeypatch.setattr(budget, 'RULE_FILE_TOKENS', 400)
    rule(write, 'areas/big.md', ['src/**'])
    write('docs/knowledge/glossary.md', '# Glossary\n')
    knowledge.main(['index'])
    capsys.readouterr()
    assert knowledge.main(['check']) == 0
    assert capsys.readouterr().out.splitlines() == [
        'budget: .claude/rules/areas/big.md: ~576 tokens, over the 400 one rule file may hold: rules only '
        '(history to docs/evidence/), split by subsystem']


def index_text(lines: int) -> str:
    return '# Project\n\n## Where facts live\n' + ''.join(
        f'- `.claude/rules/areas/topic{number}.md`: section {number}, what it guards\n' for number in range(lines))


def test_an_over_budget_claude_md_index_is_named_with_its_limit_constant(write, project):
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    write('CLAUDE.md', index_text(budget.CLAUDE_INDEX_LINES + 1))
    lines = budget.report(project, rule_tokens=100_000, read_tokens=100_000, always_tokens=100_000)
    assert lines == [f'CLAUDE.md: {budget.CLAUDE_INDEX_LINES + 1} index lines pointing into rule files, over '
                     f'CLAUDE_INDEX_LINES ({budget.CLAUDE_INDEX_LINES}): one line per topic folder of '
                     '.claude/rules/areas/, never one per area file or section']


def test_a_small_claude_md_index_gives_no_budget_line(write, project):
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    write('CLAUDE.md', index_text(budget.CLAUDE_INDEX_LINES))
    assert budget.report(project, rule_tokens=100_000, read_tokens=100_000, always_tokens=100_000) == []


def test_prose_lines_that_name_no_rule_file_are_not_index_lines(write, project):
    write('CLAUDE.md', '# Project\n' + 'a rule about the build, no rule file named\n' * 200)
    assert budget.report(project, rule_tokens=100_000, read_tokens=100_000, always_tokens=100_000) == []


def test_a_folder_line_counts_as_one_index_line(write, project):
    rule(write, 'doctrine/a.md', ['src/**'], body='one line\n')
    write('CLAUDE.md', '# P\n' + '- `.claude/rules/doctrine/`: all of it\n' * (budget.CLAUDE_INDEX_LINES + 1))
    assert len(budget.report(project, rule_tokens=100_000, read_tokens=100_000, always_tokens=100_000)) == 1


def test_the_index_budget_warns_through_check_and_leaves_the_exit_code(write, project, capsys):
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    write('CLAUDE.md', index_text(120))
    write('docs/knowledge/glossary.md', '# Glossary\n')
    knowledge.main(['index'])
    capsys.readouterr()
    assert knowledge.main(['check']) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith('budget: CLAUDE.md: 120 index lines') and 'CLAUDE_INDEX_LINES' in out[0]
    write('CLAUDE.md', index_text(10))
    assert knowledge.main(['check']) == 0
    assert 'budget:' not in capsys.readouterr().out


def test_report_lines_are_unchanged_on_a_project_with_every_line_kind(write, project):
    # Pin (j550): check's narrow set and wording; the widened set items() prices (imports, AGENTS.md) never reaches
    # report(). Same lines as before report() was rebuilt on Item.
    write('CLAUDE.md', '# P\n' + ''.join(f'- `.claude/rules/areas/t{n}.md`: x\n' for n in range(30)) + '@x.md\n')
    write('x.md', BIG)
    write('AGENTS.md', BIG)
    rule(write, 'areas/t0.md', ['src/**'])
    rule(write, 'sessions.md', None)
    for number in range(7):
        write(f'src/f{number}.py', 'x\n')
    lines = budget.report(project, rule_tokens=500, read_tokens=500, always_tokens=800)
    assert lines == [
        '.claude/rules/areas/t0.md: ~575 tokens, over the 500 one rule file may hold: rules only '
        '(history to docs/evidence/), split by subsystem',
        '.claude/rules/sessions.md: ~575 tokens, over the 500 one rule file may hold: rules only '
        '(history to docs/evidence/), split by subsystem'] + [
        f'src/f{number}.py: reading it loads 1 rule files (.claude/rules/areas/t0.md), ~575 tokens, over 500: '
        'narrow their paths: or split them' for number in range(budget.WORST_READS)] + [
        f'and {7 - budget.WORST_READS} more files whose read loads over 500 tokens',
        'always loaded: CLAUDE.md + 1 rule file without paths:, ~866 tokens, over 800',
        f'CLAUDE.md: 30 index lines pointing into rule files, over CLAUDE_INDEX_LINES ({budget.CLAUDE_INDEX_LINES}): '
        'one line per topic folder of .claude/rules/areas/, never one per area file or section']


# --- the guide: CLAUDE.md with text of its own, else AGENTS.md (j614) ---------------------------------------------

HUGE = 100_000


def test_an_agents_md_alone_is_counted_and_named(write, project, monkeypatch):
    monkeypatch.setattr(budget, '_no_memory_above', lambda root: True)  # whatever lies above the temp folder
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    write('AGENTS.md', index_text(budget.CLAUDE_INDEX_LINES + 1) + BIG)
    always, index = budget.report(project, rule_tokens=HUGE, read_tokens=HUGE, always_tokens=500)
    assert always.startswith('always loaded: AGENTS.md + 0 rule files without paths:, ~')
    assert index.startswith(f'AGENTS.md: {budget.CLAUDE_INDEX_LINES + 1} index lines')
    assert budget.index_lines(project, budget.load_rules(project)) == budget.CLAUDE_INDEX_LINES + 1


def test_an_agents_md_below_a_claude_md_that_shadows_it_is_not_counted(write, project, monkeypatch):
    monkeypatch.setattr(budget, '_no_memory_above', lambda root: False)
    write('AGENTS.md', BIG)
    assert budget.report(project, rule_tokens=HUGE, read_tokens=HUGE, always_tokens=100) == []


def test_a_claude_md_that_only_links_agents_md_is_reported_as_agents_md(write, project):
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    write('CLAUDE.md', '@AGENTS.md\n')
    write('AGENTS.md', index_text(budget.CLAUDE_INDEX_LINES + 1) + BIG)
    always, index = budget.report(project, rule_tokens=HUGE, read_tokens=HUGE, always_tokens=500)
    assert always.startswith('always loaded: AGENTS.md + 0 rule files without paths:, ~')
    assert index.startswith(f'AGENTS.md: {budget.CLAUDE_INDEX_LINES + 1} index lines')


def test_an_agents_md_beside_a_claude_md_with_text_of_its_own_is_not_counted(write, project):
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    write('CLAUDE.md', '# Project\n')
    write('AGENTS.md', index_text(budget.CLAUDE_INDEX_LINES + 1) + BIG)
    assert budget.report(project, rule_tokens=HUGE, read_tokens=HUGE, always_tokens=500) == []
    assert budget.index_lines(project, budget.load_rules(project)) == 0


@pytest.mark.parametrize('root_text', [None, '', '@AGENTS.md\n'])
def test_a_claude_md_in_the_claude_folder_is_counted_when_the_root_one_has_no_text(write, project, root_text):
    """Fault: an empty root CLAUDE.md, or one that only links, hides the file whose text sessions follow."""
    rule(write, 'areas/topic0.md', ['src/**'], body='one line\n')
    if root_text is not None:
        write('CLAUDE.md', root_text)
    write('.claude/CLAUDE.md', index_text(budget.CLAUDE_INDEX_LINES + 1))
    write('AGENTS.md', '# Other tools\n')
    index, = budget.report(project, rule_tokens=HUGE, read_tokens=HUGE, always_tokens=HUGE)
    assert index.startswith(f'.claude/CLAUDE.md: {budget.CLAUDE_INDEX_LINES + 1} index lines')


def test_an_agents_md_that_leads_to_another_host_is_not_opened(write, project, monkeypatch):
    monkeypatch.setattr(budget, '_no_memory_above', lambda root: True)
    monkeypatch.setattr(budget, 'leads_to_network', lambda path, root: path.name == 'AGENTS.md')
    write('AGENTS.md', index_text(budget.CLAUDE_INDEX_LINES + 1) + BIG)
    assert budget.report(project, rule_tokens=HUGE, read_tokens=HUGE, always_tokens=100) == []
