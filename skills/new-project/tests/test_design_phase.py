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


def test_setup_reads_core_roles_always_and_stack_roles_with_work_now():
    # j387 2b (R1, R3; softening audit item 15): the first build's areas count as work now; core roles never filtered.
    body = text()
    assert '"with work now" is kept' not in body
    assert 'the core set always (coordinator, project manager, tests, security, backup)' in body
    assert "stack roles with work now (the first build's areas count as work now)" in body


def test_method_asks_the_licence_only_when_shared_and_keeps_work_projects_closed():
    assert_marks('## Method', ('- Licence: only when it will be shared, published or open-sourced',
        "the stacks skill's licences piece", 'the closed-source row', 'one reply accepts it',
        'holder: the name the user gives', 'nothing inferred from git config', 'Private: no question',
        'none (all rights reserved)', 'a licence already in the repo: recorded, no question',
        'Work or client: no open licence unless the employer or client has decided one',
        'ask the employer first', 'not legal advice', 'One page: no question', 'marked recommended',
        'else none (all rights reserved)'))


def test_end_of_phase_writes_licence_files_from_the_shipped_text_only():
    assert_marks('## End of phase', ('A licence file already there', '`LICEN[CS]E*`', '`COPYING*`', '`LICENSES/`',
        'other authors', 'nothing written', '`licences/<SPDX-id>.txt` beside this file', 'shell copy',
        'never retyped or written from memory', '`Copyright (c) <year> <copyright holders>`',
        '`Required Notice: Copyright <year> <holder>`', 'byte for byte', '`LICENSES/<id>.txt`',
        'no root `LICENSE`', '`<file>.license`', 'SPDX headers in files that take comments',
        'GPL and AGPL: the id says or-later', 'No shipped text', 'No holder named', 'Open questions',
        'none (all rights reserved): no licence file', '`LICENSE`, `LICENSES/`'))


def test_end_of_phase_readme_names_the_licence_and_holder():
    assert_marks('## End of phase', ('`Licence: <SPDX id> (LICENSE)`', '`Copyright <year> <holder>.`',
        'Apache-2.0, GPL, AGPL, MPL and CC', 'both', '`All rights reserved.`'))


def test_setup_reads_the_licence_line_at_steps_3_and_8():
    # Two-column table: the Licence line sits in How in every outline (the paragraph under the table).
    rows = {line.split('|')[1].strip(): line for line in text().splitlines() if line.startswith('| ')}
    assert rows['3 Stack'].startswith('| 3 Stack | How: where it runs, stack leaning, data kept, how it reaches people, '
                                      'licence (dependency licences checked against it); Who builds it')
    assert rows['8 First plan'].startswith('| 8 First plan | Scope: first build; How: how we know it works becomes the '
                                           'gates; licence goes into the manifest; the product name moves')
    assert 'Every outline holds In one line, Features by area, Look and feel and How' in section('## Setup reads the document')
