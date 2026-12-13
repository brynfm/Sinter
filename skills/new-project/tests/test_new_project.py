"""The new-project skill: its steps, a paragraph per project type, and templates that hold no person or machine."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
TEMPLATES = SKILL / 'templates'


def skill_text() -> str:
    return (SKILL / 'SKILL.md').read_text(encoding='utf-8')


def test_skill_frontmatter():
    head = skill_text().split('---\n')[1]
    fields = {key: json.loads(value) if value.startswith('"') else value  # quoted for strict YAML readers
              for key, value in (line.split(': ', 1) for line in head.strip().splitlines())}
    assert fields['name'] == 'new-project' and 0 < len(fields['description']) <= 300
    # j786 D5: it fires in an existing repo and in a folder of repos too, not only an empty folder
    assert all(case in fields['description'] for case in ('empty', 'an existing repo', 'a folder of repos'))


DESIGN_OUTLINES = {
    'full': ['## Names', '## In one line', '## What it is', '## Who it is for', '## Who builds it', '## Features by area',
             '## Look and feel', '## Scope', '## Not doing', '## How', '## Open questions'],
    'one page': ['## Names', '## In one line', '## What and who', '## Must-do features', '## Look and feel',
                 '## First build', '## Not doing', '## How', '## Open questions'],
    'companion': ['## Names', '## In one line', '## Source map', '## Playback summary', '## Gap answers',
                  '## Who builds it', '## Features by area', '## Look and feel', '## First build', '## How', '## Changes since',
                  '## Open questions']}
# j322 F6: the sections setup steps read, by outline (one page: Must-do features stands for Features by area)
SETUP_READS = {'full': ('## In one line', '## Who builds it', '## Features by area', '## Look and feel', '## Scope', '## How'),
               'one page': ('## In one line', '## Must-do features', '## Look and feel', '## First build', '## How'),
               'companion': ('## In one line', '## Who builds it', '## Features by area', '## Look and feel',
                             '## First build', '## How')}  # review I2: one home for Who builds it
HOW_LABELS = ['- Where it runs:', '- Stack:', '- Data kept and where:', '- Outside services and accounts:',
              '- How it reaches people:', '- Licence:', '- How we know it works:']
CHAT_CLAUDE_TEMPLATE = SKILL.parent.parent.parent / 'chat' / 'skills' / 'new-project' / 'templates' / 'CLAUDE.md'


def design_outlines() -> dict[str, str]:
    parts = re.split(r'^<!-- outline: (full|one page|companion) -->$',
                     (TEMPLATES / 'design.md').read_text(encoding='utf-8'), flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def test_design_template_opens_with_the_product_name_and_the_status_line():
    text = (TEMPLATES / 'design.md').read_text(encoding='utf-8')
    lines = text.splitlines()
    assert lines[0] == '# <Product name>'
    assert lines[2] == 'Status: draft (<depth>), section <k> of <n>'
    comment = text.split('<!--', 1)[1].split('-->', 1)[0]
    assert 'status line' in comment
    assert '`Status: v1 agreed <date>`' in text
    assert "who it is not for" in design_outlines()['full'].split('## Who it is for', 1)[1].split('\n## ', 1)[0]


def test_design_template_holds_the_full_one_page_and_companion_outlines():
    outlines = design_outlines()
    assert list(outlines) == list(DESIGN_OUTLINES)
    for depth, headings in DESIGN_OUTLINES.items():
        assert re.findall(r'^## .*$', outlines[depth], flags=re.M) == headings, depth


def test_design_template_how_lists_where_stack_data_services_reach_checks():
    for depth in ('full', 'one page'):
        how = design_outlines()[depth].split('## How', 1)[1].split('\n## ', 1)[0]
        bullets = [line for line in how.splitlines() if line.startswith('- ')]
        assert [next(label for label in HOW_LABELS if bullet.startswith(label)) for bullet in bullets] == HOW_LABELS, depth
        lines = how.splitlines()
        reach = next(i for i, line in enumerate(lines) if line.startswith('- How it reaches people:'))
        assert lines[reach + 1].startswith('- Licence:'), depth
        assert lines[reach + 2].startswith('- How we know it works:'), depth


def test_design_template_how_holds_the_licence_line_in_every_outline():
    for depth, outline in design_outlines().items():
        how = outline.split('## How', 1)[1].split('\n## ', 1)[0]
        licence = next(l for l in how.splitlines() if l.startswith('- Licence:'))
        labels = [l.split(':', 1)[0] for l in how.splitlines() if l.startswith('- ')]
        assert labels[labels.index('- How it reaches people') + 1] == '- Licence', depth
        # T2 review M1: every placeholder bracket closes, none closes early
        depths = [licence[:i + 1].count('<') - licence[:i + 1].count('>') for i in range(len(licence))]
        assert min(depths) >= 0 and depths[-1] == 0, (depth, licence)
        if depth == 'companion':
            # final review F2 (T2 review M3): the source's licence copied in full, a gap when it is silent
            for mark in ("<the source's licence in full: <SPDX id>; holder: <name>; its section cited",
                         'the source is silent: a gap to ask when it will be shared'):
                assert mark in licence, (depth, mark)
        else:
            for mark in ('<SPDX id>', 'code: <id>; assets: <id or none>; holder: <the name the user gives>',
                         'none (all rights reserved)'):
                assert mark in licence, (depth, mark)


def test_every_outline_holds_the_sections_setup_reads():
    # j322 F6: setup steps 1-8 find their section in every outline; one rule maps what differs
    outlines = design_outlines()
    for depth, headings in SETUP_READS.items():
        found = re.findall(r'^## .*$', outlines[depth], flags=re.M)
        assert all(heading in found for heading in headings), depth
    phase = ' '.join((SKILL / 'design-phase.md').read_text(encoding='utf-8').split())
    assert 'one page: Must-do features stands for Features by area' in phase
    assert 'Picks are written back into How in every outline' in phase
    assert 'Who builds it' in phase  # j322 F11: read by steps 3 and 6


def test_brief_sensitivity_precedes_use_and_a_bare_start_gets_context():
    survey = survey_text()
    assert survey.index("If the folder fails") < survey.index("Will people see")
    assert survey.index("Stop before asking for a brief") < survey.index('Ask once:')
    assert survey.index('Is any of it confidential?') < survey.index('Before reading')
    for mark in ('already supplied', 'reuse its product name', 'what they want to make and for whom',
                 'before recommending depth', 'Without an answer, leave the source alone'):
        assert mark in survey, mark
    assert 'a brief alone' in flat(skill_text())
    assert 'in the same message' not in flat(skill_text()).split('0. **Survey**')[0]


def test_step_one_requires_a_verified_local_exclusion_before_staging():
    scaffold = flat(steps(skill_text())[1])
    for mark in ('already tracked or staged', 'never untrack it', 'git rev-parse --git-path info/exclude',
                 'git --literal-pathspecs ls-files -- <path>',
                 'root-anchored, escaped literal', 'git check-ignore -v --', 'before staging',
                 'never put the original name in a tracked ignore file', 'If verification fails, stop'):
        assert mark in scaffold, mark
    assert scaffold.index('git check-ignore') < scaffold.index('Ignore local-only destinations first') < scaffold.index('copied after')
    assert 'If needed and the user approved' in scaffold
    assert 'Never copy a restricted original on permission to use a summary alone' in scaffold
    assert 'when rendered' in flat(steps(skill_text())[7])
    assert 'neutral source paths' in flat(steps(skill_text())[6])


def test_progress_and_finish_are_explicit_in_every_outline():
    phase = flat((SKILL / 'design-phase.md').read_text(encoding='utf-8'))
    for mark in ('section 0 of n', 'Count Gap answers and How once each', 'contradiction pass adds no section',
                 'What it is and Who it is for', '5 survey/setup replies', '3 design replies',
                 'remove the working-title marker', 'local-only and absent from a fresh clone',
                 'reads or keeps', 'Gradle', 'no publication', 'public store release'):
        assert mark in phase, mark
    assert '3 short questions' not in phase
    assert 'from the user\'s first message' not in phase


def test_chat_variant_checks_the_brief_and_limits_the_zip():
    chat = flat(CHAT_VARIANT.read_text(encoding='utf-8'))
    assert chat.index('Is any of it confidential?') < chat.index('Given one: read it')
    for mark in ('safe summary', 'section 0 of n', 'use the name already supplied',
                 'Gradle', 'Exclude confidential sources and derivatives', 'info/exclude'):
        assert mark in chat, mark


def test_a_brought_document_is_copied_under_a_neutral_name():
    # j322 F5: the user's file name may hold the product name
    texts = {path.name: path.read_text(encoding='utf-8') for path in (SKILL / 'SKILL.md', SKILL / 'design-phase.md')}
    texts['chat'] = CHAT_VARIANT.read_text(encoding='utf-8')
    for name, text in texts.items():
        assert not re.search(r'source/<', text), name
        assert '`docs/design/source/brief.<ext>`' in text, name
    scaffold = flat(texts['SKILL.md'][texts['SKILL.md'].index('1. **Scaffold**'):])
    assert 'the Source map keeps its original title' in scaffold
    assert 'The original stays where it was, untracked' in scaffold


def test_a_new_code_name_folder_run_asks_its_own_go_ahead():
    # j322 review I1: only the run that sends the user away skips the go-ahead
    text = flat(skill_text())
    top = text[:text.index('**Survey**')]
    assert 'The run that sends the user to a new code-name folder asks neither; the new run asks both as a fresh run.' in top
    assert 'asks neither here' not in text


def test_step_5_and_step_3_cover_confidential_rows_and_the_game_template():
    # j322 review M6, M7
    text = skill_text()
    step5 = flat(text[text.index('5. **Knowledge:**'):text.index('6. **Sessions and board:**')])
    assert 'confidential: the row and notes name paths only, never content' in step5
    step3 = flat(text[text.index('3. **Stack:**'):text.index('4. **Look:**')])
    assert "a `game` template: adds the picked engine's ignore list" in step3
    game = (TEMPLATES / 'gitignore-game.txt').read_text(encoding='utf-8').split()
    assert '*.zip' not in game and '*.app' not in game


def test_the_scaffold_marks_the_brought_source_as_binary_for_git():
    # j322 F8: CRLF conversion broke byte-identity on checkout
    text = skill_text()
    scaffold = flat(text[text.index('1. **Scaffold**'):text.index('2. **Project design document:**')])
    assert '`.gitattributes` line `docs/design/source/** -text`' in scaffold
    assert 'written first, then the copy is added' in scaffold  # review M5: before git add, else autocrlf normalises
    end = flat((SKILL / 'design-phase.md').read_text(encoding='utf-8').split('## End of phase', 1)[1])
    assert '`.gitattributes`' in end.split('## Resume', 1)[0]


def test_design_template_companion_cites_sections_and_fills_only_silences():
    companion = design_outlines()['companion']
    assert 'each citing its source section' in companion
    assert 'where the source is silent' in companion


def test_claude_template_sections():
    text = (TEMPLATES / 'CLAUDE.md').read_text(encoding='utf-8')
    headings = re.findall(r'^#{1,2} .*$', text, re.MULTILINE)
    assert headings == ['# <code name>', '## What it is', '## Names', '## How work is checked', '## Done means',
                        '## Architecture rules', '## Areas']


def test_claude_template_names_hold_a_pointer_and_never_the_product_name():
    for path in (TEMPLATES / 'CLAUDE.md', CHAT_CLAUDE_TEMPLATE):
        text = path.read_text(encoding='utf-8')
        names = text.split('## Names', 1)[1].split('\n## ', 1)[0]
        assert '`<code name>`' in names, path
        assert 'never copied here' in names, path
        assert '`docs/design/design.md` Names' in names, path
        assert 'Never: the product name in a file, folder, module, identifier, env var or config key name' in names, path
        assert 'a rename changes that source' in names, path
        bullets = [line for line in names.strip().splitlines()]
        assert len(bullets) == 3 and all(line.startswith('- ') for line in bullets), path  # one file line each
        assert '<Product name>' not in names, path


def test_readme_template_title_is_the_product_name():
    lines = (TEMPLATES / 'README.md').read_text(encoding='utf-8').splitlines()
    assert lines[0] == '# <Product name>'
    assert '"In one line"' in lines[2]


def test_readme_template_holds_the_licence_section():
    lines = (TEMPLATES / 'README.md').read_text(encoding='utf-8').splitlines()
    assert lines.index('## Licence') > lines.index('## Check')
    section = ' '.join(lines[lines.index('## Licence') + 1:])
    for mark in ('Licence: <SPDX id> (LICENSE)', 'Copyright <year> <holder>.', 'All rights reserved.',
                 # final review F5: CC0 takes no copyright line; F3: the two-part form and assets none
                 'Apache-2.0, GPL, AGPL, MPL, CC BY and CC BY-SA then add', 'MIT, PolyForm and CC0 add nothing',
                 '"Code: <id>. Assets: <id>." (texts in "LICENSES/")', 'assets none: "Assets: all rights reserved."',
                 # final review F1, F9: a found licence names its own file; an existing section stays
                 'A licence already in the repo: name its own file, such as COPYING',
                 'A README that already has a licence section keeps it: leave this section out',
                 # T3 review M1: not settled -> no section
                 "Licence not settled, or the other authors' consent still needed: leave this section out"):
        assert mark in section, mark


def test_each_kind_of_project_has_a_paragraph():
    # Review A-F13: code defers to the stacks INDEX; work system and no-code work keep their own branch.
    text = skill_text()
    for heading in ('**Code**', '**Work system / deployment**', '**No code**'):
        assert heading in text, heading


STACKS = SKILL.parent.parent / 'stacks' / 'skill'
CHAT_VARIANT = SKILL.parent.parent.parent / 'chat' / 'skills' / 'new-project' / 'SKILL.md'


def index_stacks(index: str) -> set[str]:
    return set(re.findall(r'^- \[([a-z0-9-]+)\]\(stacks/[a-z0-9-]+\.md\) stack,', index, re.MULTILINE))


def named_stacks(text: str, stacks: set[str]) -> set[str]:
    """Stacks the text names: backticked or linked; a hyphenated id plain too. A one-word id plain is the word."""
    return {stack for stack in stacks if f'`{stack}`' in text or f'[{stack}](' in text
            or ('-' in stack and re.search(rf'(?<![\w-]){re.escape(stack)}(?![\w-])', text))}


def test_a_plain_or_linked_stack_name_counts_as_named():
    # j90B M9: an unquoted `local-data-web-app` passed the reachability test unseen
    stacks = {'local-data-web-app', 'presentation', 'dashboard'}
    assert named_stacks('Use local-data-web-app here.', stacks) == {'local-data-web-app'}
    assert named_stacks('See [presentation](stacks/presentation.md).', stacks) == {'presentation'}
    assert named_stacks('A dashboard, a presentation deck.', stacks) == set()


def test_every_stack_in_the_index_is_reachable():
    # Review A-F13: a stack list here drifts behind INDEX.md; name no stack, or all of them.
    for path in (SKILL / 'SKILL.md', CHAT_VARIANT):
        stacks = index_stacks((STACKS / 'INDEX.md').read_text(encoding='utf-8'))
        assert {'media-production', 'presentation', 'unreal-multiplayer-game'} <= stacks
        text = path.read_text(encoding='utf-8')
        named = named_stacks(text, stacks)
        assert named in (set(), stacks), (path.name, sorted(stacks - named))
        assert ('INDEX' in text) == (path == CHAT_VARIANT), path  # j460: the skill runs the script, chat reads INDEX
        assert (path == CHAT_VARIANT) or 'stacks.py' in text and 'index' in text, path


def test_the_gitignore_goes_by_kind_and_chat_builds_a_skeleton_only_for_code():
    # j90B M8: desktop and unreal are kinds, not languages; M6: the No code branch has no walking skeleton
    for path in (SKILL / 'SKILL.md', CHAT_VARIANT):
        assert 'per its language' not in path.read_text(encoding='utf-8'), path.name
    chat = ' '.join(CHAT_VARIANT.read_text(encoding='utf-8').split('## In chat', 1)[1].split('## In Claude Code')[0].split())
    bullet = next(part for part in chat.split(' - ') if 'walking skeleton' in part)
    assert 'code project' in bullet, bullet


def test_no_code_work_gets_its_own_checks_not_a_code_scaffold():
    # Review A-F13: documents, records, office outputs, media: their skills' checkers are the gates.
    for path in (SKILL / 'SKILL.md', CHAT_VARIANT):
        text = path.read_text(encoding='utf-8')
        branch = text[text.index('**No code**'):]
        for mark in ('office', 'media', 'private-data skill', 'check_record.py', 'no test map until a script exists'):
            assert mark in branch, (path.name, mark)


def test_each_gitignore_exists():
    for kind in ('web', 'python', 'desktop', 'unreal', 'mobile', 'game'):  # j322 F12: mobile, engine-undecided game
        assert (TEMPLATES / f'gitignore-{kind}.txt').read_text(encoding='utf-8').strip(), kind


def test_steps_in_spec_order():
    text = skill_text()
    marks = ['**Survey**', '**Empty or near-empty**', '**Scaffold**', '2. **Project design document:**', 'stacks skill', 'languages.md', '**Look:**', 'knowledge skill',
             'sessions.py setup --project-part', 'walking skeleton', 'testing skill']  # j446: the stack before the language rule
    places = [text.index(mark) for mark in marks]
    assert places == sorted(places)


def test_look_step_offers_family_sinter_own_none():
    text = skill_text()
    step = text[text.index('4. **Look:**'):text.index('5. **Knowledge:**')]
    for word in ('design_system.py', 'sinter', 'new', 'none', 'adopt'):
        assert word in step, word


def test_step_numbers_referenced_exist():
    text = skill_text()
    steps = [int(number) for number in re.findall(r'^(\d+)\. ', text, re.MULTILINE)]
    assert steps == list(range(0, 11))  # 0 = Survey
    assert re.search(r'^4\. \*\*Look:\*\*', text, re.MULTILINE)
    assert 'look (step 4' in text
    for phrase in ('Sessions (step 6)', 'backup (step 7)', 'test map (step 9', "Step 8's gates"):
        assert phrase in text, phrase
    mentions = re.findall(r'(?<!adopt )\b[Ss]teps? (\d+(?:-\d+)?(?:(?:, | and )\d+(?:-\d+)?)*)', text)
    assert mentions
    for mention in mentions:
        for number in re.findall(r'\d+', mention):
            assert 1 <= int(number) <= 10, mention


def test_survey_offers_each_leftover_and_branches_three_ways():
    # j786 D5: an earlier failed setup left folders behind; the survey names them, removal only on a yes
    text = skill_text()
    survey = text[text.index('**Survey**'):text.index('**Empty or near-empty**')]
    for leftover in ('.claude/rules/sessions.md', '.claude/session-roles/', '.sinter/', 'docs/backup.md'):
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
    # owner 2026-11-29: ask which style, no default, no recommendation
    assert 'ask which style' in repos and 'no default and no' in repos
    assert '(default)' not in repos and 'Recommend' not in repos
    assert 'Per project' in repos and repos.index('Per project') < repos.index('Workspace')
    assert '`Style: workspace`' in repos


def test_survey_lists_every_sinter_made_path_with_its_date():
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


def test_every_setup_gets_the_board_and_role_coverage():
    # j259 (owner decision 2026-11-29, core five from the start): the coordinator writes the board, so setup always
    # adds it; the existing-repo branch no longer asks; the last step refuses "ready" without a coordinator.
    text = ' '.join(skill_text().split())
    assert '`/sessions setup --user <name> --coordinator`' in text and '`sessions.py register --note "<what it handles>" --coordinator`' in text
    assert '(coordinator, project manager, tests, security, backup;' in text and 'never the coordinator' in text
    assert 'Sessions (step 6) always, not on yes: the full set.' in text
    assert 'run once, in this folder' in text
    assert 'one session.' not in text and '~3+' not in text and 'sessions (step 6), backup' not in text
    assert 'A fresh template starts only the Coordinator.' in text
    assert 'Review the roster at the first milestone' in text
    assert 'Without staged setup, default to all.' in text
    assert 'Never suggest fewer or later core roles' not in text
    # A deliberate decline is recorded separately from planning a future role.
    for phrase in ("only the session count is the user's to trim", 'the user trims the count', 'each on yes: look',
                   'until there is a lot to plan'):
        assert phrase not in text, phrase
    assert ('a decline is recorded (a session: `sessions.py decline <role>`; another piece: `knowledge.py decide`), '
            'never recommended') in text


def test_step_10_is_ready_when_sessions_py_ready_passes_and_writes_the_roadmap():
    # j387 R5: ready = `sessions.py ready` (coordinator, core roles registered or declined, board page)
    text = flat(skill_text())
    step = text[text.index('10. Commit by pathspec.'):text.index('Kind of project')]
    for mark in ('`sessions.py roadmap`', 'Ready only when `ready` passes', 'each core role registered or declined',
                 'planned or optional under staged setup',
                 'the board page present where the surface has a board', 'its fix, then `ready` again',
                 # j387 final review I1: a role's fix run here retagged the coordinator and passed `ready`
                 "A role's fix runs in that role's own session, never this one",
                 "the coordinator's (`register --coordinator`) in this Claude session, never a bare terminal",
                 '"Never read code" and "Staying cheap" apply', '`/loop` heartbeat starts'):
        assert mark in step, mark
    assert '`ok no coordinator`' not in text and 'its coordinator section matches' not in step


def test_step_1_sets_up_the_coordinator_and_step_6_the_project_part_and_sessions():
    # j387 R8: standard part + coordinator right after the scaffold; core and stack sessions after the design document
    text = flat(skill_text())
    scaffold = text[text.index('1. **Scaffold**'):text.index('2. **Project design document:**')]
    for mark in ('`/sessions setup --user <name> --coordinator`', 'standard part only', 'no project part yet',
                 'add `--staged-roles` to the first setup preview', 'Never infer the choice from a note',
                 '`sessions.py register --note "<what it handles>" --coordinator`', 'a workspace already set up: no setup',
                 '"Never read code" and "Staying cheap" apply from step 10',
                 # task review I1: a project stopped mid-design still has a board without the mod
                 'Without the coordinator mod: run `sessions.py board --publish --loop` now'):
        assert mark in scaffold, mark
    sessions = text[text.index('6. **Sessions and board:**'):text.index('7. **Backup:**')]
    for mark in ('the agreement and the coordinator exist since step 1', '`sessions.py setup --project-part FILE`',
                 'Asked for one session with agents: say what it loses', 'respect the approved roster',
                 'Leaving a role planned does not decline it', 'Without staged setup, default to all',
                 "Sinter's WHY.md, `## What the session team costs and buys`"):
        assert mark in sessions, mark
    assert sessions.count('/sessions setup --user') == 0


def test_the_existing_repo_gets_tests_backup_and_security_by_default():
    # j387 R1 / softening audit 5: no menu; security named
    text = flat(skill_text())
    existing = text[text.index('**An existing repo**'):text.index('**A folder of repos**')]
    assert 'By default, not on yes: tests:' in existing and "backup (step 7); security (the security session's audit plan" in existing
    assert 'Only on yes: look (step 4' in existing
    assert 'propose only the missing parts' not in existing


def test_both_styles_get_the_core_set_and_the_style_line_names_what_each_suits():
    # j387 R2: style question stays, no default; described by what each suits
    text = flat(skill_text())
    repos = text[text.index('**A folder of repos**'):text.index('Inner repos are never')]
    assert 'Both get the coordinator and the core sessions.' in repos
    assert 'one core set for the whole folder (coordinator, project manager, tests, security, backup)' in repos
    assert 'colleague new to AI' not in text


def flat(text: str) -> str:
    return ' '.join(text.split())


def test_the_survey_asks_once_for_a_design_document_and_copies_nothing():
    # j262 (spec j257 §1): the user's own design document is the starting input
    text = skill_text()
    survey = flat(text[text.index('**Survey**'):text.index('**Empty or near-empty**')])
    assert 'Ask once: "Do you have a design document, brief or notes?"' in survey
    for candidate in ('`*.pdf`', '`*.docx`', '`*.md`', 'GDD', 'top two levels'):
        assert candidate in survey, candidate
    assert 'Nothing is copied yet' in survey


def test_the_design_document_is_copied_after_git_init_and_committed_by_default():
    # owner call 1 (2026-12-05): committed by default; out only if confidential or very large
    text = skill_text()
    scaffold = flat(text[text.index('1. **Scaffold**'):text.index('2. **Project design document:**')])
    assert 'after `git init` to `docs/design/source/brief.<ext>` and committed' in scaffold
    assert 'confidential, or very large: gitignored, its path recorded in CLAUDE.md' in scaffold
    assert '`docs/design/design.md` and `docs/design/design.html` gitignored too' in scaffold
    assert '`docs/design/companion.md`' in scaffold and "tracked only on the user's yes" in scaffold
    assert 'README title = the product name, CLAUDE.md title = the code name' in scaffold
    assert 'kind unknown at step 1 -> step 3 completes it' in scaffold


def test_knowledge_core_runs_before_step_2_always():
    text = flat(skill_text())
    rule = ("Order: the survey (code name settled there), step 1 (scaffold, then the sessions agreement and the "
            "coordinator), step 5's knowledge core (`knowledge.py setup`), step 2; the knowledge project part after "
            "step 2. Steps 3-10 only after the user's yes on the design document.")
    assert rule in text and text.index(rule) < text.index('1. **Scaffold**')
    assert 'With a design document, step 5 runs before step 2' not in text


def test_step_2_reads_a_brought_document_plays_it_back_and_asks_only_gaps():
    text = skill_text()
    step = flat(text[text.index('2. **Project design document:**'):text.index('3. **Stack:**')])
    assert 'follow design-phase.md "Brought document"' in step
    design = (SKILL / 'design-phase.md').read_text(encoding='utf-8')
    step += ' ' + flat(design.split('## Brought document\n', 1)[1].split('\n## Confidential', 1)[0])
    for mark in ('at most 20 pages a call', '`python "${CLAUDE_SKILL_DIR}/docx_text.py" <file>`', 'MD or TXT whole',
                 'part by part', 'one screen', 'ranked by build impact', 'one at a time',
                 'never ask what the document answers', 'each citing its source section', 'never edited',
                 'authority on intent'):
        assert mark in step, mark
    assert "cites the document's section for each requirement" not in step


def test_step_2_points_to_the_design_phase_and_never_invokes_brainstorming():
    text = skill_text()
    step = flat(text[text.index('2. **Project design document:**'):text.index('3. **Stack:**')])
    for mark in ('`${CLAUDE_SKILL_DIR}/design-phase.md`', 'Do not invoke the brainstorming skill',
                 'After a compaction or in a new session: re-read `${CLAUDE_SKILL_DIR}/design-phase.md` and `docs/design/design.md`, resume at the first open section',
                 'an existing one is resumed, never overwritten',
                 'no skip for a new project', 'never a product name in a file, folder, module, identifier, env var or config key name',
                 "the user's yes", '`knowledge.py decide`', 'commit by pathspec', 'markdown link to `docs/design/design.md`'):
        assert mark in step, mark
    assert 'superpowers:brainstorming' not in text and 'Its spec lands' not in text


def survey_text() -> str:
    text = skill_text()
    return flat(text[text.index('**Survey**'):text.index('**Empty or near-empty**')])


def test_the_survey_settles_the_code_name_and_offers_a_new_folder():
    survey = survey_text()
    for mark in ("Will people see `<folder>` as the product's name?", 'lowercase ASCII letters and digits, starting with a letter',
                 'a new empty folder named with the chosen code name', 'runs new-project again',
                 "Keeping the product-name folder: only as the user's explicit choice, recorded by `knowledge.py decide`"):
        assert mark in survey, mark


def test_the_survey_offers_to_resume_an_unfinished_setup_before_the_branches():
    text = skill_text()
    survey = survey_text()
    # j387 R9: step 1 writes the agreement, so the marker is an agreement absent or without a project part
    for mark in ('a line starting `Status: draft (` or `Status: v1 agreed`',
                 '`.claude/rules/sessions.md` absent or without a project part (`## This project` absent, or only a `Declined roles:`'
                 ' line) = an unfinished setup',  # 3b review: decline writes the heading
                 "= this setup's own (step 1 wrote it): never offered for removal",
                 "or beside step 1's scaffold with no design document yet",  # task review M1
                 'A resume in a new session registers it as the coordinator again', 'done ones checked, not redone',
                 '`draft` -> step 2 at the first open section, at the depth in the status line',
                 # final review F8: the phase-end writes are checked before step 3
                 '`v1 agreed` -> design-phase.md End of phase items 4-7 checked first, then step 3 on',
                 '(or `docs/design/companion.md`)', '`${CLAUDE_SKILL_DIR}/adopt.md` instead, at its Design phase or Apply',
                 'A resume skips the two questions below'):
        assert mark in survey, mark
    assert survey.index('A resume skips the two questions below') < survey.index('Ask once:')
    assert survey.index('an unfinished setup') < survey.index('Ask once:')
    assert 'Status: approved' not in text
    assert text.index('an unfinished setup') < text.index('**An existing repo**')
    assert text.index('an unfinished setup') < text.index('Then the branch the survey found:')


def test_chat_step_1_runs_the_design_phase_in_chat_form():
    chat = flat(CHAT_VARIANT.read_text(encoding='utf-8'))
    step = chat[chat.index('1. **Design document:**'):chat.index('2. **Stack:**')]
    for mark in ('`docs/design/design.md`', '`templates/design.md`', 'Status: draft (<depth>), section <k> of <n>',
                 'one numbered round', 'plain text for people', 'your own separate review pass',
                 'never the product name in a file, folder or identifier name', 'Never invent', 'never the conversation'):
        assert mark in step, mark
    in_chat = chat[chat.index('## In chat'):chat.index('## In Claude Code')]
    assert '`docs/design/design.md` goes in the zip' in in_chat
    assert 'decide' not in in_chat
    assert 'brainstorming' not in chat and '/grilling' not in chat


def test_without_the_mod_the_board_is_published_and_prompts_are_kept_in_files():
    # spec j257 §2: a surface without the coordinator mod or Sinter extension still gets the board page
    text = skill_text()
    step = flat(text[text.index('6. **Sessions and board:**'):text.index('7. **Backup:**')])
    assert '`docs/sessions/<name>.md`' in step
    # j387 R6 (one board sentence) and R5 (the page is a ready condition where the surface has a board)
    board = ("Board = `<project>/.claude/session-roles/dashboard/index.html` (workspace style: the folder's), written by "
             "the coordinator; VS Code shows it in Sinter's side bar, elsewhere open it in a browser; never build another.")
    assert board in step
    assert "Without the coordinator mod (Desktop's Code tab, sandbox, a CLI without mods): `sessions.py board --publish --loop`" in step
    assert 'Claude Code on the web: no board.' in step
    assert 'never a ready condition' not in step and 'plain CLI, sandbox, web' not in step


def test_an_existing_repo_keeps_the_design_document_as_step_1_says():
    # j262 review M5: the survey asks in every branch; the existing repo gets no scaffold but still the copy rule
    text = skill_text()
    existing = flat(text[text.index('**An existing repo**'):text.index('**A folder of repos**')])
    assert "A design document: step 1's copy rule (`docs/design/source/brief.<ext>`, committed by default)." in existing
    chat = flat(CHAT_VARIANT.read_text(encoding='utf-8'))
    look_first = chat[chat.index('Look first:'):chat.index('After the scaffold:')]
    assert "a design document still goes in `docs/design/source/brief.<ext>` (step 3's rule)" in look_first


ADOPT_POINTER = '`${CLAUDE_SKILL_DIR}/adopt.md`'


def test_existing_repo_branch_points_to_adopt():
    # j257 step 2: a project not made with Sinter is adopted by adopt.md, from both branches
    text = flat(skill_text())
    existing = text[text.index('**An existing repo**'):text.index('**A folder of repos**')]
    assert ADOPT_POINTER in existing
    folder = text[text.index('**A folder of repos**'):text.index('Inner repos are never moved')]
    assert ADOPT_POINTER in folder


def test_adopt_sections_and_rules():
    text = (SKILL / 'adopt.md').read_text(encoding='utf-8')
    headings = ['## When', '## Who runs it', '## Detect', '## Design phase', '## Sessions already here', '## Apply', '## Never']
    positions = [text.index(heading + '\n') for heading in headings]
    assert positions == sorted(positions)
    flat_text = flat(text)
    for mark in ('sessions.py closed', 'title only', 'a fresh session', 'after step 6', 'dry run first',
                 'CLAUDE.md', 'AGENTS.md', '.cursor/rules', 'leave it closed'):
        assert mark in flat_text, mark
    before_never = text[:positions[-1]]
    for word in ('delete', 'reformat'):
        assert word not in before_never, word
        assert word in text[positions[-1]:], word


def test_adopt_offers_the_design_phase_before_apply_and_renames_nothing():
    text = (SKILL / 'adopt.md').read_text(encoding='utf-8')
    phase = flat(text[text.index('## Design phase\n'):text.index('## Sessions already here\n')])
    for mark in ('Offered after Detect, before Apply: one line, skippable.',
                 "Knowledge core first, on that yes (`knowledge.py setup`); Apply's knowledge item then does the project part only.",
                 "the companion goes to `docs/design/companion.md`", 'the name the code uses now', 'what users see now',
                 "join Apply's one shown diff, never written alone", 'Nothing renamed.',
                 'Short form drafted from what exists', 'one page, or a companion when a design document is found',
                 "CLAUDE.md's What it is and `## Names` point there",
                 'Folder of repos: no folder-level design document', '`design-phase.md` beside this file'):
        assert mark in phase, mark
    apply = flat(text[text.index('## Apply\n'):text.index('## Never\n')])
    assert '(`## Names` among them)' in apply and 'the core ran before the design phase, or runs now when the phase was skipped' in apply
    assert 'step 0' not in text


def test_adopt_detects_a_licence_and_asks_only_when_shared():
    text = flat((SKILL / 'adopt.md').read_text(encoding='utf-8'))
    detect = text[text.index('## Detect'):text.index('## Design phase')]
    design = text[text.index('## Design phase'):text.index('## Sessions already here')]
    apply = text[text.index('## Apply'):text.index('## Never')]
    for mark in ('`LICEN[CS]E*`', '`COPYING*`', '`LICENSES/`', 'manifest licence field', '`git shortlog -sne HEAD`',
                 # T5 review M3: nothing asked; why HEAD is explicit
                 'Found: reported, nothing asked', 'without a revision the command reads stdin',
                 # T5 review M1: other authors defined; no commits = no authors
                 "Other authors = authors other than the user's own identities", 'ask when unclear',
                 'no commits yet: no authors'):
        assert mark in detect, mark
    assert "CLAUDE.md, README and licence file changes join Apply's one shown diff, never written alone" in design
    for mark in ('the user says it is shared', 'no check of the remote', 'the Licence question once',
                 'never written unasked', 'Work or client project: no licence question', 'other authors',
                 'needs their consent', 'no `LICENSE` written', 'End of phase',
                 # T5 review M2 (spec B6): with no design phase, Apply's list raises "shared"
                 "phase skipped and no licence found: Apply's list asks once whether it will be shared"):
        assert mark in apply, mark


def test_adopt_names_no_job_id():
    # shipped text: an installed machine cannot resolve a job id
    text = (SKILL / 'adopt.md').read_text(encoding='utf-8')
    assert not re.search(r'\bj\d+\b', text)


def test_adopt_sessions_always_set_up_and_unknown_running_state_asks_the_user():
    text = flat((SKILL / 'adopt.md').read_text(encoding='utf-8'))
    assert 'Tests, backup, security and sessions (step 6) always, not on yes: the full set.' in text
    assert '`sessions.py decline <role>`' in text and "only the session count is the user's to trim" not in text
    # j387 R8: standard part and coordinator at adopt's start
    who = text[text.index('## Who runs it'):text.index('## Detect')]
    assert 'before Detect' in who and '`sessions.py register --note "<what it handles>" --coordinator`' in who
    assert "`register` is refused before setup" not in text
    assert 'Running state unknown -> ask the user whether that session is still open before resuming it' in text


def test_adopt_never_reads_transcript_messages_and_names_merge_md_by_skill():
    text = (SKILL / 'adopt.md').read_text(encoding='utf-8')
    never = flat(text[text.index('## Never'):])
    assert "Read a transcript's messages: title, date, size and folder only" in never
    assert "the sessions skill's `merge.md`" in flat(text)


def _stack_checks(entry):
    # The compact entry must send step 3 to the matching section in the required design guide.
    assert 'Follow design-phase.md "Setup reads the document"' in entry
    assert 'Follow its Step 3 checks' in entry
    design = (SKILL / 'design-phase.md').read_text(encoding='utf-8')
    section = design.split('## Setup reads the document\n', 1)[1]
    return flat(section.split('Step 3 checks\n', 1)[1].split("Step 8's licence,", 1)[0])


def test_setup_steps_read_the_design_document_never_the_chat():
    text = skill_text()
    steps = {3: ('3. **Stack:**', '4. **Look:**'), 4: ('4. **Look:**', '5. **Knowledge:**'),
             5: ('5. **Knowledge:**', '6. **Sessions and board:**'), 6: ('6. **Sessions and board:**', '7. **Backup:**'),
             7: ('7. **Backup:**', '8. **First plan'), 8: ('8. **First plan', '9. **Test map:**')}
    marks = {3: ('Steps 3-8 read the document, never the chat', "the document's How",'writes the pick back into How', 'the source section its Source map names', 'companion -> Changes since',
                 "not a well-known package name in the stack's registry", 'completes the `.gitignore`'),
             4: ('Look and feel', 'writes the adopted design system back into Look and feel'),
             5: ('`docs/design/`', 'will NOT answer: current behaviour'),
             6: ('drafted from the design document', 'come from Features by area in the first build',
                 "the project manager's starter prompt names the design document (`docs/design/design.md`", 'when the document is theirs'),
             7: ('How: data kept',),
             8: ('Scope: first build', 'how we know it works', 'the product name moves into one code source', '`## Names`')}
    for number, (start, end) in steps.items():
        step = flat(text[text.index(start):text.index(end)])
        if number == 3:
            step += ' ' + _stack_checks(step)
        for mark in marks[number]:
            assert mark in step, (number, mark)
        assert not re.search(r'\bspec\b', step), number


def test_an_existing_repo_is_offered_the_design_phase_and_nothing_is_renamed():
    text = flat(skill_text())
    existing = text[text.index('**An existing repo**'):text.index('**A folder of repos**')]
    for mark in ('Design phase: offered, one line, skippable: the short form', 'Names: the code name is the name the code uses now',
                 'nothing renamed', '`design-phase.md`', ADOPT_POINTER, 'no scaffold'):
        assert mark in existing, mark
    folder = text[text.index('**A folder of repos**'):text.index('Inner repos are never moved')]
    assert 'no folder-level design document; per repo, on the user\'s word only' in folder


def test_kind_paragraphs_scale_the_design_document():
    text = flat(skill_text())
    work = text[text.index('**Work system / deployment**'):text.index('**No code**')]
    for mark in ('project-analysis is the design phase there', 'the one-page outline, each section citing the analysis'):
        assert mark in work, mark
    assert 'design document: one page usually' in text[text.index('**No code**'):]


def test_chat_steps_read_the_design_document():
    chat = flat(CHAT_VARIANT.read_text(encoding='utf-8'))
    for mark in ("reads the design document's How", 'the source section its Source map names',
                 'README title = the product name, CLAUDE.md title = the code name', 'Scope: first build',
                 'project-analysis skill is the design phase there', 'one page usually'):
        assert mark in chat, mark


def test_stack_step_lists_dependency_licences_and_flags_copyleft():
    text = flat(skill_text())
    step = text[text.index('3. **Stack:**'):text.index('4. **Look:**')]
    step += ' ' + _stack_checks(step)
    for mark in ("package manager's metadata", 'never guessed', 'AGPL in a hosted service', 'licences piece',
                 'Open questions',
                 # final review F6: a source-available product clashes with copyleft too
                 'GPL or AGPL in a permissive, source-available or closed product'):
        assert mark in step, mark


def test_first_plan_manifest_carries_the_licence_id():
    # T4 review M1: step 8 keeps one pointer; the forms live in design-phase.md (test_design_phase.py pins them)
    text = flat(skill_text())
    step = text[text.index('8. **First plan'):text.index('9. **Test map:**')]
    assert ("The skeleton's manifest carries the Licence line's SPDX id and licensed files their SPDX lines "
            "(design-phase.md, Setup reads the document: Step 8's licence)") in step
    for detail in ('UNLICENSED', 'PEP 639', 'publish = false', 'SPDX-FileCopyrightText', 'sidecar'):
        assert detail not in step, detail


def test_chat_steps_carry_dependency_licences_and_the_manifest_field():
    chat = flat(CHAT_VARIANT.read_text(encoding='utf-8'))
    step2 = chat[chat.index('2. **Stack:**'):chat.index('3. **Scaffold**')]
    step4 = chat[chat.index('4. **First plan'):chat.index('Kind of project')]
    for mark in ("package manager's metadata", 'AGPL in a hosted service',
                 # T4 review M5; final review F6
                 'licences piece', 'Open questions', 'GPL or AGPL in a permissive, source-available or closed product'):
        assert mark in step2, mark
    for mark in ('UNLICENSED', 'PEP 639', 'SPDX-License-Identifier', '`.license` sidecar', 'Architecture rules',
                 # T4 review M2, M3: none folded into the pyproject clause; a backend without PEP 639
                 "pyproject.toml license + license-files (PEP 639, when its build backend supports it: check the "
                 "backend's docs; else no field; the licence file alone; none: no field)",
                 # T4 review M4: the two-part line's manifest id and per-file id
                 'the code id, or <code id> AND <assets id> (such as MIT AND CC-BY-4.0) when the package ships the assets',
                 "(the file's own licence id: code or assets)",
                 # final review F3: sidecars only for licensed files
                 'a licensed file that cannot (images, audio, binaries) gets a `.license` sidecar'):
        assert mark in step4, mark


def test_chat_variant_writes_licence_from_the_packed_text():
    # Spec B8: chat has no design-phase.md and no shell skill, so its steps carry the licence rules
    chat = flat(CHAT_VARIANT.read_text(encoding='utf-8'))
    step1 = chat[chat.index('1. **Design document:**'):chat.index('2. **Stack:**')]
    step3 = chat[chat.index('3. **Scaffold**'):chat.index('4. **First plan')]
    in_chat = chat[chat.index('## In chat'):chat.index('## In Claude Code')]
    for mark in ('only when it will be shared', "the stacks skill's licences piece", 'holder: the name the user gives',
                 'never inferred', 'none (all rights reserved)', 'else none (all rights reserved)',
                 'employer or client', 'ask the employer first', 'holder a placeholder', 'closed-source row',
                 'assets none on a public repo: recommend keeping the assets out of it',
                 # final review F1: the same found-licence and other-authors rule as design-phase.md's Method
                 'First the repo or brought project: a licence already there, or other authors in its history',
                 "(authors other than the user's own identities; ask when unclear): no question",
                 "none yet: relicensing needs the other authors' consent, plus an Open questions line",
                 # final review F2
                 "Companion: the line always in full form (the source's licence id and holder copied, its section "
                 "cited), a gap when the source is silent"):
        assert mark in step1, mark
    for mark in ('`<skill folder>/licences/<SPDX id>.txt`', 'byte for byte', 'Required Notice:', '`LICENSES/<id>.txt`',
                 '`<file>.license`', 'the licence texts are under licences/ only', 'Open questions',
                 'README licence section', 'shell copy (cp)', 'Copyright (c) <year> <copyright holders>',
                 'by shell (sed), never retyped', 'appended by shell, unchanged', '-or-later',
                 'Code and assets named (assets none included)',
                 # T3 review M2; final review F4, F3, F2, F1
                 'printf, then cat: LF, no BOM; never PowerShell >, Out-File, Set-Content or Add-Content',
                 'GPL and AGPL: the packed texts are the -or-later ids; a -only id has no shipped text',
                 'a `<file>.license` sidecar for each licensed asset that cannot (assets none: no sidecar)',
                 'a gap in the line', 'a licence already there or other authors in its history: nothing written'):
        assert mark in step3, mark
    assert 'serves -only and -or-later alike' not in step3
    assert '`LICENSE` (copied from the packed licence text) goes in the zip' in in_chat


def test_the_test_map_reruns_these_tests_when_chat_or_stacks_text_changes():
    # final review F7: these tests read the chat variant and the stacks skill
    test_map = json.loads((SKILL.parent.parent.parent / '.claude' / 'tests.json').read_text(encoding='utf-8'))
    target = next(entry for entry in test_map['targets'] if entry['name'] == 'new-project')
    assert {'chat/skills/new-project/**', 'skills/stacks/skill/**',
            'skills/sessions/skill/**'} <= set(target['inputs'])  # j277 T17: the mode-off test runs sessions.py


# j277 T17: privacy mode in the new-project flow (spec: New project flow, Adopt flow, D14, D18)
PRIVACY_QUESTION = '"Will this project hold private data or names that must never leave it (privacy mode)?"'
WRAP_UP = ('To share this repo with others later: `sessions.py privacy share`; never make this repo public or invite '
           'people to it.')
PRIVACY_BLOCK = SKILL.parent.parent / 'sessions' / 'skill' / 'privacy-block.md'
SESSIONS_SCRIPT = SKILL.parent.parent / 'sessions' / 'skill' / 'sessions.py'


def steps(text: str) -> dict[int, str]:
    """Step number -> its text, from the numbered list (0 = Survey)."""
    parts = re.split(r'^(\d+)\. ', text, flags=re.M)
    return {int(number): body for number, body in zip(parts[1::2], parts[2::2])}


def test_question_default_no():
    text = flat(skill_text())
    scaffold = flat(steps(skill_text())[1])
    assert PRIVACY_QUESTION in scaffold
    asked = scaffold.index(PRIVACY_QUESTION)
    assert scaffold.index('`git init`') < asked < scaffold.index('copied after')  # the brought document's commit runs the hooks
    after = scaffold[asked:]
    assert 'default no' in scaffold[asked - 120:asked + 200]
    assert 'No -> today\'s setup' in after
    for mark in ('`sessions.py privacy on` (plan)', '`--apply --name <public name>` on yes',
                 'the user fills it', 'Claude writes neither', 'never `--no-verify`'):
        assert mark in after, mark
    # mode on, the later steps each add their line
    every = steps(skill_text())
    assert 'what the app stores, logs and sends about its users' in flat(every[6])
    assert '`sessions.py privacy scan`' in flat(every[8])
    assert '`sessions.py privacy scan`' in flat(every[9]) and '`**`' in flat(every[9])
    assert '`privacy: hooks active, identity set, lists user' in flat(every[10])
    assert 'privacy mode' in text.split('**An existing repo**', 1)[1].split('**A folder of repos**', 1)[0]


def test_wrap_up_line_every_project():
    ten = flat(steps(skill_text())[10])
    assert WRAP_UP in ten
    before = ten[:ten.index(WRAP_UP)]
    assert 'every project' in before[-80:]  # never only for mode on
    assert 'no security session' in ten.lower()  # D14: the user-data line as a wrap-up line instead
    adopt = flat((SKILL / 'adopt.md').read_text(encoding='utf-8'))
    assert 'Then step 10' in adopt  # adopt ends with the same list, the wrap-up line included


def test_adopt_privacy_history_before_on_and_hits_stay():
    text = (SKILL / 'adopt.md').read_text(encoding='utf-8')
    section = flat(text[text.index('## Privacy mode\n'):text.index('## Design phase\n')])
    assert text.index('## Detect\n') < text.index('## Privacy mode\n')
    for mark in ('`core.hooksPath`', 'husky', '`sessions.py privacy history`', 'rotate', '`sessions.py privacy on`',
                 'never offered', 'a new remote', '`sessions.py privacy share`', 'per repo'):
        assert mark in section, mark
    assert section.index('`sessions.py privacy history`') < section.index('`sessions.py privacy on`')
    # fix round 1 M1: `--out` writes under temp/, which `on` gitignores later: findings to a file only once ignored
    assert '`git check-ignore -q temp/x`' in section and section.index('`git check-ignore') < section.index('`--out')


def test_mode_off_new_project_writes_no_hooks_settings_rules(tmp_path):
    """The "no" answer = today's scaffold in a temp repo, git confined to it: no hooks, no settings deny, no privacy
    block or config, and a commit works."""
    assert "No -> today's setup" in flat(steps(skill_text())[1])
    home = tmp_path / 'home'
    home.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(HOME=str(home), USERPROFILE=str(home), GIT_CONFIG_GLOBAL=str(home / '.gitconfig'),
               GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.com',
               GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.com')
    project = tmp_path / 'project'
    project.mkdir()

    def git(*args):
        done = subprocess.run(['git', *args], cwd=project, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    git('init', '-q')
    (project / '.gitignore').write_bytes((TEMPLATES / 'gitignore-python.txt').read_bytes())
    (project / 'CLAUDE.md').write_bytes((TEMPLATES / 'CLAUDE.md').read_bytes())
    git('add', '--', '.gitignore', 'CLAUDE.md')
    git('commit', '-q', '-m', 'scaffold')
    assert git('rev-list', '--count', 'HEAD') == '1'
    hooks = project / '.git' / 'hooks'
    assert [path.name for path in hooks.iterdir() if not path.name.endswith('.sample')] == []
    assert subprocess.run(['git', 'config', 'core.hooksPath'], cwd=project, env=env).returncode != 0
    assert not (project / '.claude' / 'privacy.json').exists()
    settings = project / '.claude' / 'settings.json'
    assert not settings.exists() or 'deny' not in settings.read_text(encoding='utf-8')
    heading = PRIVACY_BLOCK.read_text(encoding='utf-8').splitlines()[0]
    assert heading.startswith('## ') and heading not in (project / 'CLAUDE.md').read_text(encoding='utf-8')
    # fix round 1 M2: our own check, run in that repo with every Claude and Sinter root under tmp_path, says off and
    # changes nothing
    before = tree(project)
    for name in ('CLAUDE_CONFIG_DIR', 'LOCALAPPDATA', 'APPDATA', 'SINTER_ACCOUNTS', 'SINTER_TESTS_DIR', 'SINTER_PI_STATE'):
        env[name] = str(tmp_path / 'roots' / name.lower())
    env.update(GIT_CEILING_DIRECTORIES=str(tmp_path), PYTHONUTF8='1')
    done = subprocess.run([sys.executable, str(SESSIONS_SCRIPT), 'privacy', 'check'], cwd=project, env=env,
                          capture_output=True, text=True, encoding='utf-8')
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip() == 'ok    privacy: not on in this repo (no .claude/privacy.json)', done.stdout
    assert tree(project) == before


def tree(folder: Path) -> dict[str, bytes]:
    """Every file under `folder` (git objects aside) with its bytes."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob('*'))
            if path.is_file() and '.git/objects/' not in path.relative_to(folder).as_posix() + '/'}
