"""design-phase.md: the new-project design phase flow. Marks pin what a person relies on (headings, rules, refusals)."""
import re
from pathlib import Path

TEXT_PATH = Path(__file__).resolve().parent.parent / 'skill' / 'design-phase.md'
HEADINGS = ['# Design phase', '## Inputs', '## Depth', '## Size and pace', '## Method', '## Output', '## Names',
            '## Brought document', '## Confidential', '## End of phase', '## Resume', '## Setup reads the document']


def text() -> str:
    return TEXT_PATH.read_text(encoding='utf-8')


def section(heading: str) -> str:
    """Flattened text from `heading` to the next `## ` heading."""
    body = text().split(f'\n{heading}\n', 1)[1] if heading != HEADINGS[0] else text().split(f'{heading}\n', 1)[1]
    return ' '.join(re.split(r'^## .*$', body, maxsplit=1, flags=re.M)[0].split())


def assert_marks(heading: str, marks: tuple[str, ...]) -> None:
    body = section(heading)
    missing = [mark for mark in marks if mark not in body]
    assert not missing, f'{heading}: missing {missing}'


def test_sections_in_order():
    assert re.findall(r'^#{1,2} .*$', text(), re.M) == HEADINGS


def test_the_brainstorming_skill_is_not_invoked():
    assert_marks('# Design phase', ('Do not invoke the brainstorming skill',))


def test_depth_is_the_users_choice_floored_and_kept_in_the_status_line():
    assert_marks('## Depth', ('Claude recommends a depth by kind', 'Floor: one page', 'Existing repo or adopt: offered, skippable',
                              'Status: draft (<depth>), section <k> of <n>'))


def test_a_companion_still_gets_the_depth_of_its_kind():
    # final review I1: gaps for a brought document come from the full or one-page outline, never the companion's own
    assert_marks('## Depth', ('Depth by kind still applies', "the full or one-page outline's sections the source leaves open",
                              'full adds the independent review', 'After a compaction, take the kind\'s depth again'))
    assert_marks('## Inputs', ('a companion: the full or one-page outline its kind gets',))


def test_inputs_are_played_back_and_uncovered_sections_asked():
    assert_marks('## Inputs', ('uncovered sections are gaps',))


def test_size_and_pace_keep_the_phase_short():
    assert_marks('## Size and pace', ('"Take your recommendations for this section"',
                                      'Each question carries "section k of n"', 'one page = draft then confirm',
                                      'companion: one playback, then the gaps'))


def test_method_asks_with_recommended_answers_and_never_invents():
    assert_marks('## Method', ('one question at a time', 'Never invent', 'project-analysis is this phase',
                               'How, one bullet per template label:', '- Where it runs: decides the language.',
                               '- How we know it works: checks the user can see.'))


def test_output_is_plain_text_for_people_with_no_second_copy():
    assert_marks('## Output', ('for people', 'humanizer', 'no terse copy', 'Never: "not X but Y" contrasts'))


def test_names_rule_keeps_the_product_name_out_of_files():
    assert_marks('## Names', ('lowercase ASCII letters and digits, starting with a letter',
                              'Never: the product name in a file, folder, module, identifier, env var or config key name',
                              'Product rename'))


def test_a_brought_document_gets_a_companion_and_is_never_edited():
    assert_marks('## Brought document', ('never edited', '`docs/design/companion.md`'))


def test_confidential_design_documents_stay_out_of_git():
    assert_marks('## Confidential', ('gitignored beside the source', 'the companion', 'before any commit',
                                     "Tracked only on the user's yes (its `.gitignore` line removed, then committed)"))


def test_end_of_phase_is_playback_yes_decision_note_and_later_changes():
    assert_marks('## End of phase', ("the user's yes", '`knowledge.py decide`', 'Later changes: a note each',
                                     'Chat: no note'))


def test_resume_matches_only_the_templates_status_forms_and_never_overwrites():
    assert_marks('## Resume', ('first open section', 'never overwrite an existing `docs/design/design.md`',
                               'Status: draft (', 'Status: v1 agreed', '`docs/design/companion.md`',
                               # final review F8: v1 agreed may still lack the phase-end writes
                               '`Status: v1 agreed`: End of phase items 4-7 first',
                               'each checked and finished where missing; then setup from step 3',
                               'code older than the document = an adopt that stopped', 'resume the document only',
                               # j387 R9/R8: step 1 writes the agreement; a new session re-registers
                               'absent, or without a project part (`## This project`',
                               'Present with a project part', 'takes over when the old holder is not running'))


def test_setup_reads_the_document_never_the_chat_and_maps_the_other_outlines():
    assert_marks('## Setup reads the document', ('never the chat', 'the source section its Source map names',
                                                 'never the source', '| 8 First plan | Scope: first build'))


def test_shipped_text_holds_no_job_id_url_machine_path_or_skill_dir():
    assert not re.search(r'\bj\d+\b|://|[A-Za-z]:[\\/]|/home/|Users/', text())
    assert '${CLAUDE_SKILL_DIR}' not in text()


K_OF_N_DEFINITION = '`<k>` = outline sections filled (progress, never position)'


def test_section_k_of_n_is_defined_once_in_depth():
    # j322 F1: one definition; the other files point to it
    skill = TEXT_PATH.parent
    texts = [path.read_text(encoding='utf-8') for path in (TEXT_PATH, skill / 'SKILL.md', skill / 'templates' / 'design.md')]
    assert sum(' '.join(text.split()).count(K_OF_N_DEFINITION) for text in texts) == 1
    assert_marks('## Depth', (K_OF_N_DEFINITION, '`<n>` = sections in the chosen outline',
                              'First open section = the first unfilled section in outline order'))


def test_enough_offers_the_setup_critical_sections_and_findings_wait_for_wrap_up():
    # j322 F2, F12: setup reads Scope and How, so "enough" never leaves them open unasked
    assert_marks('## Inputs', ('offer to fill the setup-critical sections (Scope: first build, How; one page, companion: First build)',))
    assert_marks('## End of phase', ('one at a time, unless the user asked to wrap up: then one numbered round',
                                     'Review brief:'))


def test_k_of_n_covers_switch_companion_and_names_wait_and_wrap_up_order():
    # j322 review M1, M2, M3, M4
    assert_marks('## Depth', ('A depth switch: `<n>` = the new outline\'s sections, `<k>` recounted against it',
                              "A companion counts its own sections; a gap question names the companion section its answer lands in",
                              'Names waits until What and who are filled'))
    assert_marks('## Inputs', ('(Scope: first build, How; one page, companion: First build)',
                               'Words that ask to wrap up: one numbered round of what is left first; "enough" only on its own word'))


def test_size_line_is_the_dated_measurement_and_said_again_on_resume():
    # j322 F3, F12
    assert_marks('## Size and pace', ('measured 2026-12-05', 'about 25-30 questions, about 45-60 minutes',
                                      'a contradiction pass and a review round'))
    assert_marks('## Resume', ('say the size left',))


def test_setup_plans_roles_for_new_templates_and_keeps_existing_coverage():
    # Legacy setup and new staged templates both plan for real work.
    body = text()
    assert '"with work now" is kept' not in body
    assert 'Otherwise use the full set (coordinator, project manager, tests, security, backup)' in body
    assert 'start only the Coordinator, plan Security and Backup' in body
    assert 'Tests at the first checkable result' in body and 'Project Manager by scope' in body
    assert "stack roles with work now (the first build's areas count as work now)" in body


def test_method_asks_the_licence_only_when_shared_and_keeps_work_projects_closed():
    assert_marks('## Method', ('- Licence: only when it will be shared, published or open-sourced',
        "the stacks skill's licences piece", 'the closed-source row', 'one reply accepts it',
        'holder: the name the user gives', 'nothing inferred from git config', 'Private: no question',
        'none (all rights reserved)', 'Work or client: no open licence unless the employer or client has decided one',
        'ask the employer first', 'not legal advice', 'One page: no question', 'marked recommended',
        'else none (all rights reserved)',
        # T2 review M2
        'Settled in the one correction reply', 'holder a placeholder', 'Side project on employer time or equipment',
        # final review F1: a found licence or other authors stop the question at any depth, new project or adopt
        'First the repo, at any depth: a licence already there or other authors in its history',
        'no question. The line names the found licence, its file and holder',
        "`none yet: relicensing needs the other authors' consent`, plus an Open questions line",
        # final review F2: a companion copies the source's licence in full, never a bare "see"
        'Companion: the line always in full form', "the source's licence id and holder copied, its section cited",
        'a gap when the source is silent'))
    assert_marks('## Brought document', ("How's Licence line always in full form (Method)",))


def end_item(number: int) -> str:
    """Flattened text of one numbered item of End of phase."""
    body = section('## End of phase')
    return body[body.index(f' {number}. '):body.index(f' {number + 1}. ')]


def test_end_of_phase_writes_licence_files_from_the_shipped_text_only():
    item = end_item(6)
    missing = [mark for mark in ('Never overwrite.', 'A licence already there', '`LICEN[CS]E*`', '`COPYING*`',
        '`LICENSES/`', 'nothing written', '`licences/<SPDX-id>.txt` beside this file', 'shell copy',
        'never retyped or written from memory', 'never Read then Write', '`Copyright (c) <year> <copyright holders>`',
        'no second line', '`Required Notice: Copyright <year> <holder>`', 'a blank line', 'byte for byte',
        '`LICENSES/<id>.txt`', 'no root `LICENSE`', 'SPDX headers in files that take comments',
        'No shipped text', 'No holder named', 'Open questions', 'none (all rights reserved): no licence file',
        # T5 review M1: one definition of other authors, here and in adopt.md's Detect
        'Other authors = names in `git shortlog -sne HEAD`', "other than the user's own identities",
        'ask when unclear', 'no commits yet: no authors',
        # T3 review M2: notice and fills by bash, LF and no BOM; PowerShell writers banned
        '`printf`', '`cat`', 'LF, no BOM', 'Never PowerShell `>`, `Out-File`, `Set-Content` or `Add-Content`',
        # T3 review M4, final review F4: a -only id has no shipped text
        'GPL and AGPL: the shipped ids are or-later', 'a `-only` id has no shipped text',
        # final review F3: sidecars only for licensed assets
        'a `<file>.license` sidecar for each licensed asset that cannot', 'Assets none: no sidecar',
        # T3 review M5: both SPDX lines named once, in Setup reads the document
        "both hold the two SPDX lines (Setup reads the document, step 8's licence)",
        # final review F2: a companion line is never "see"
        'A Licence line holding a gap') if mark not in item]
    assert not missing, missing
    assert '"see' not in item
    assert_marks('## End of phase', ('`LICENSE`, `LICENSES/`',))


def test_end_of_phase_readme_names_the_licence_and_holder():
    item = end_item(5)
    missing = [mark for mark in ('`Licence: <SPDX id> (LICENSE)`', '`Copyright <year> <holder>.`',
        # final review F5: CC0 takes no copyright line
        'Apache-2.0, GPL, AGPL, MPL, CC BY and CC BY-SA add', 'MIT, PolyForm-Noncommercial-1.0.0 and CC0-1.0 add nothing',
        # final review F3, T3 review M3: the two-part form, assets none
        '`Code: <id>. Assets: <id>.` (texts in `LICENSES/`)', '`Assets: all rights reserved.`',
        '`All rights reserved.`',
        # final review F1, F9: a found licence names its own file; an existing README section stays
        'A licence found in the repo: the README names its file', 'kept and none added',
        # T3 review M1: not settled -> no section
        'A `none yet` line or a licence left open (item 6): no section until it is settled') if mark not in item]
    assert not missing, missing


def test_setup_reads_the_licence_line_at_steps_3_and_8():
    rows = {line.split('|')[1].strip(): line for line in text().splitlines() if line.startswith('| ')}
    assert rows['3 Stack'].startswith('| 3 Stack | How: where it runs, stack leaning, data kept, how it reaches people, '
                                      'licence (dependency licences checked against it); Who builds it')
    assert rows['8 First plan'].startswith('| 8 First plan | Scope: first build; How: how we know it works becomes the '
                                           'gates; licence goes into the manifest; the product name moves')
    # T4 review M6: the step 8 row's licence detail sits under the table
    assert "Step 8's licence, from the Licence line:" in section('## Setup reads the document')


def test_step_8_licence_carries_the_manifest_field_and_both_spdx_lines():
    # T4 review M1: moved from SKILL.md step 8, marks kept; M2-M4 and T3 review M5 on top
    body = section('## Setup reads the document')
    part = body[body.index("Step 8's licence, from the Licence line:"):]
    missing = [mark for mark in ('`"license"`', '`"UNLICENSED"`', '`"private": true`', '`license-files`', 'PEP 639',
        'build backend supports it', 'Cargo.toml', '`publish = false`', 'No manifest: nothing.',
        '`SPDX-License-Identifier: <id>`', '`SPDX-FileCopyrightText: <year> <holder>`', 'files that take comments',
        '`.license` sidecar', 'CLAUDE.md Architecture rules',
        "pyproject.toml `license` + `license-files` (PEP 639, when its build backend supports it: check the backend's "
        "docs; else no field; the licence file alone; none: no field)",
        'package.json `"license"`; none: `"UNLICENSED"` + `"private": true`.',
        'Cargo.toml `license`; none: no field, `publish = false`.',
        "(the file's own licence id: code or assets)",
        'the code id, or `<code id> AND <assets id>` (such as `MIT AND CC-BY-4.0`) when the package ships the assets',
        'a licensed file that cannot (images, audio, binaries) gets a `.license` sidecar with the same two lines')
        if mark not in part]
    assert not missing, missing
    assert sum(text().count(line) for line in ('`SPDX-License-Identifier: <id>`',
                                               '`SPDX-FileCopyrightText: <year> <holder>`')) == 2


def test_template_placeholders_and_names_order_use_the_outline_headings():
    # j480: j328 rerun notes (placeholder lines, full vs one page headings)
    assert_marks('## Output', ("Replace each `<...>` placeholder line with the section's content, How's guidance paragraph included",))
    assert_marks('## Depth', ('Names is asked after What it is and Who it is for; one page: What and who',))
