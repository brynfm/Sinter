"""j508 Task 9 (spec T14, text parts): the role lines in the agreement, coordinator rules, AGENTS.md and SKILL.md say what
the code does. AGENTS_LINE is imported, never copied as text."""
import json
from pathlib import Path

import role_note_text as note_text
import sessions
import sessions_role as role
import sessions_role_store as roles

SKILL = Path(__file__).resolve().parent.parent / 'skill'
NOTEBOOK = '.claude/session-roles/_coordinator.md'


def flat(text: str) -> str:
    return ' '.join(text.split())


def skill_text(name: str) -> str:
    return flat((SKILL / name).read_text(encoding='utf-8'))


def rendered_agreements() -> dict[str, str]:
    """Both modes: the agreement alone, and with the coordinator section (as setup --coordinator writes it)."""
    template = sessions._template()
    coordinator = sessions.render_coordinator_part('Robin', 'sessions.py')
    return {'plain': flat(sessions.render_agreement(template, 'Robin', 'sessions.py', '')),
            'coordinated': flat(sessions.render_agreement(template, 'Robin', 'sessions.py', '', coordinator))}


def test_agreement_role_lines():
    for mode, words in rendered_agreements().items():
        assert "claim a role only on Robin's word or a release `--to` you" in words, mode
        assert 'only Robin takes a role over' in words, mode
        assert ('Without the role, read and discuss its work only (its powers and its notebook '
                f'`{NOTEBOOK}`); your own part\'s work goes on.') in words, mode  # F2-I2: scoped, never "only"
        assert 'A worker sent for one job holds no role' in words, mode


def test_coordinator_rules_role_claim_line():
    rules = skill_text('coordinator-rules.md')
    assert 'whether set-aside minor review findings are worth fixing now' in rules  # F2-I3: owner text kept
    assert 'Once the project is bound, the coordinator role is held through `sessions.py role claim`' in rules
    assert 'role claim' in rendered_agreements()['coordinated']
    assert 'role claim' not in rendered_agreements()['plain']


def test_no_store_refusal_says_it_may_hide_the_verbs_own_refusal():  # review finding S-R1-3, F2-M1: not in SKILL.md
    assert 'no other check ran' in role.NO_STORE and 'own refusal' in role.NO_STORE
    assert 'no sessions database' not in skill_text('SKILL.md').lower()


def test_a_note_line_and_the_whole_note_are_capped_in_characters():  # F2-M5
    tips = {f'branch-{number}': 'a' * 40 for number in range(200)}  # one JSON line of about 10k characters
    shown = note_text.render_note({'tips': json.dumps(tips), 'dirty': 2}, 'next: ship')
    lines = shown.split('\n')
    assert len(lines[0]) <= note_text.NOTE_LINE_CHARS_MAX
    assert lines[0].startswith('tips: {') and lines[0].endswith(' more)')
    assert lines[1:] == ['dirty: 2', 'next: ship']
    many = note_text.render_note({}, '\n'.join(['x' * note_text.NOTE_LINE_CHARS_MAX] * note_text.NOTE_LINES_MAX))
    assert len(many) <= note_text.NOTE_CHARS_MAX + 20 and many.endswith(' more)')
    assert note_text.render_note({}, 'short') == 'short'  # under both caps: unchanged


def test_no_project_refusal_names_the_git_check():  # F2-M6
    assert 'git did not answer here' in role.NO_PROJECT
    assert 'check that git runs in this folder, then run it again' in role.NO_PROJECT
    assert '\n' not in role.NO_PROJECT


def test_the_whole_note_cap_equals_the_stored_text_cap():
    assert note_text.NOTE_CHARS_MAX == roles.ROLE_NOTE_TEXT_MAX
