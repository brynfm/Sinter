"""The new-project skill: its steps, a paragraph per project type, and templates that hold no person or machine."""
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
TEMPLATES = SKILL / 'templates'


def skill_text() -> str:
    return (SKILL / 'SKILL.md').read_text(encoding='utf-8')


def test_skill_frontmatter():
    head = skill_text().split('---\n')[1]
    fields = dict(line.split(': ', 1) for line in head.strip().splitlines())
    assert fields['name'] == 'new-project' and 0 < len(fields['description']) <= 300
    # j786 D5: it fires in an existing repo and in a folder of repos too, not only an empty folder
    assert all(case in fields['description'] for case in ('empty', 'an existing repo', 'a folder of repos'))


def test_claude_template_sections():
    text = (TEMPLATES / 'CLAUDE.md').read_text(encoding='utf-8')
    headings = re.findall(r'^#{1,2} .*$', text, re.MULTILINE)
    assert headings == ['# <Project>', '## What it is', '## How work is checked', '## Done means',
                        '## Architecture rules', '## Areas']


def test_each_kind_of_project_has_a_paragraph():
    # Review A-F13: code defers to the stacks INDEX; work system and no-code work keep their own branch.
    text = skill_text()
    for heading in ('**Code**', '**Work system / deployment**', '**No code**'):
        assert heading in text, heading


STACKS = SKILL.parent.parent / 'stacks' / 'skill'
CHAT_VARIANT = SKILL.parent.parent.parent / 'chat' / 'skills' / 'new-project' / 'SKILL.md'


def index_stacks(index: str) -> set[str]:
    return set(re.findall(r'^- \[([a-z0-9-]+)\]\(stacks/[a-z0-9-]+\.md\) stack,', index, re.MULTILINE))


def test_every_stack_in_the_index_is_reachable():
    # Review A-F13: a stack list here drifts behind INDEX.md; name no stack, or all of them.
    for path in (SKILL / 'SKILL.md', CHAT_VARIANT):
        stacks = index_stacks((STACKS / 'INDEX.md').read_text(encoding='utf-8'))
        assert {'media-production', 'presentation', 'unreal-multiplayer-game'} <= stacks
        text = path.read_text(encoding='utf-8')
        named = {stack for stack in stacks if f'`{stack}`' in text}  # a name, not the word (a dashboard)
        assert named in (set(), stacks), (path.name, sorted(stacks - named))
        assert 'INDEX' in text, path


def test_no_code_work_gets_its_own_checks_not_a_code_scaffold():
    # Review A-F13: documents, records, office outputs, media: their skills' checkers are the gates.
    for path in (SKILL / 'SKILL.md', CHAT_VARIANT):
        text = path.read_text(encoding='utf-8')
        branch = text[text.index('**No code**'):]
        for mark in ('office', 'media', 'private-data skill', 'check_record.py', 'no test map until a script exists'):
            assert mark in branch, (path.name, mark)


def test_each_gitignore_exists():
    for kind in ('web', 'python', 'desktop', 'unreal'):
        assert (TEMPLATES / f'gitignore-{kind}.txt').read_text(encoding='utf-8').strip(), kind


def test_steps_in_spec_order():
    text = skill_text()
    marks = ['**Survey**', '**Empty or near-empty**', '**Scaffold**', 'superpowers:brainstorming', 'stacks skill', 'languages.md', 'knowledge skill',
             '/sessions setup', 'walking skeleton', 'testing skill']  # j446: the stack before the language rule
    places = [text.index(mark) for mark in marks]
    assert places == sorted(places)


def test_survey_offers_each_leftover_and_branches_three_ways():
    # j786 D5: an earlier failed setup left folders behind; the survey names them, removal only on a yes
    text = skill_text()
    survey = text[text.index('**Survey**'):text.index('**Empty or near-empty**')]
    for leftover in ('.claude/rules/sessions.md', '.claude/session-roles/', '.cide/', 'docs/backup.md'):
        assert leftover in survey, leftover
    assert 'on yes' in survey
    places = [text.index(mark) for mark in ('**Empty or near-empty**', '**An existing repo**', '**A folder of repos**')]
    assert places == sorted(places)


def test_workspace_states_its_costs_and_leaves_inner_repos_alone():
    text = skill_text()
    workspace = text[text.index('**A folder of repos**'):]
    for cost in ('worktrees', 'testing.py run --since', 'backup'):
        assert cost in workspace, cost
    assert 'never moved, renamed or edited' in text


def test_repo_safety_rules_stand():
    # j786 review I3: deleting any of these lets the skill scaffold over a repo or act before the survey
    text = skill_text()
    assert "Nothing is made, moved, renamed or deleted before the survey and the user's yes." in \
        text[:text.index('**Survey**')]
    existing = text[text.index('**An existing repo**'):text.index('**A folder of repos**')]
    assert 'no scaffold' in existing
    repos = text[text.index('**A folder of repos**'):text.index('Inner repos are never')]
    assert 'two shapes' in repos and repos.index('Per-project (default)') < repos.index('Workspace')


def test_survey_lists_every_cide_made_path_with_its_date():
    # j786 review M2: in a folder of repos every leftover has code beside it; list them all, dated
    text = skill_text()
    survey = text[text.index('**Survey**'):text.index('**Empty or near-empty**')]
    assert 'each with its date' in survey and 'look like an earlier setup' in survey


def test_templates_hold_no_machine_path():
    for path in [SKILL / 'SKILL.md', *TEMPLATES.iterdir()]:
        text = path.read_text(encoding='utf-8')
        assert not re.search(r'[A-Za-z]:[\\/]|/home/|Users/', text), path.name


def test_the_test_gate_keeps_every_test_off_the_projects_real_data():
    # j512 (data-app, 2026-10-23): one unconfined red run deleted real, gitignored data; a suite-wide guard
    # holds whatever one test does.
    assert 'suite-wide guard' in skill_text()
    assert 'suite-wide guard' in (TEMPLATES / 'CLAUDE.md').read_text(encoding='utf-8')


def test_template_names_both_test_tiers():
    # D9 (test strategy): targeted while working, the full suite at key gates.
    template = (TEMPLATES / 'CLAUDE.md').read_text(encoding='utf-8')
    assert 'testing.py run --since' in template and 'key gate' in template
