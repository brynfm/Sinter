"""The private-data skill text: frontmatter, the confidential rules, the steps, the person's guide, the machine lists."""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIVATE_DATA = HERE.parent
ROOT = PRIVATE_DATA.parent.parent
sys.path.insert(0, str(ROOT))

from sinterlib import chat_pack  # noqa: E402

SKILL = PRIVATE_DATA / 'skill'
SKILL_MD = SKILL / 'SKILL.md'
GUIDE = SKILL / 'guide.md'
INCLUDES = PRIVATE_DATA / 'includes.json'
DESCRIPTION = "Use when a file's data is confidential: a stand-in is made on the user's PC and Claude builds on it."
JARGON = re.compile(r'\b(repo|test|gate|commit|cli)\b', re.IGNORECASE)
MACHINE_PATH = re.compile(r'[A-Za-z]:[\\/]|/home/|/Users/|\\Users\\|/mnt/')
SKILL_DIR = '${CLAUDE_SKILL_DIR}'


def skill_text() -> str:
    return SKILL_MD.read_text(encoding='utf-8')


def section(text: str, heading: str) -> str:
    """Body of one `## ` heading, to the next `## ` heading."""
    lines = text.splitlines()
    start = lines.index(heading) + 1
    end = next((index for index in range(start, len(lines)) if lines[index].startswith('## ')), len(lines))
    return '\n'.join(lines[start:end])


def test_frontmatter_names_the_skill_and_the_exact_description():
    fields = chat_pack.frontmatter(skill_text())
    assert fields['name'] == 'private-data'
    assert fields['description'] == DESCRIPTION
    assert 'confidential' in fields['description']
    for word in ('dashboard', 'presentation'):
        assert word not in fields['description'], word


def test_headings_are_rules_steps_and_claude_code():
    text = skill_text()
    for heading in ('## Rules', '## Steps', '## In Claude Code'):
        assert heading in text.splitlines(), heading


def test_rules_hold_the_seven_confidential_rules_and_the_page_rule():
    rules = section(skill_text(), '## Rules')
    for phrase in ('before any file is asked for', 'no answer = yes', 'never opens, lists or previews', 'No AI run',
                   'hold no real value', 'compared locally', 'column names only',
                   'outside every folder Claude was given', 'already reached the server',
                   'after real data went into it', 'never reads, prints or edits'):
        assert phrase in rules, phrase
    assert [line[:2] for line in rules.splitlines() if re.match(r'\d+\. ', line)] == [f'{n}.' for n in range(1, 8)]


def test_close_names_d3s_last_three_rules_and_the_guide_keeps_the_real_file_outside_claudes_folders():
    assert 'rules 5, 6, 7' in section(skill_text(), '## Steps')
    assert 'outside every folder' in GUIDE.read_text(encoding='utf-8')


def test_steps_name_the_scripts_the_guide_the_check_sheet_and_the_deck():
    steps = section(skill_text(), '## Steps')
    for phrase in ('scripts/hand_out.py', 'guide.md', 'scripts/check_stand_in.py', 'excel-workbook',
                   'rows per data sheet', 'total', 'filled', 'empty', 'text-not-number', '[[', 'STAND-IN',
                   '.pptx only', '_about` left out of the result', 'no fixed filter on a real value',
                   'paste the real rows', 'Sum and Count'):
        assert phrase in steps, phrase


def test_the_hand_out_script_is_run_by_python_from_the_skill_folder():
    assert f'python "{SKILL_DIR}/scripts/hand_out.py"' in skill_text()
    assert f'python "{SKILL_DIR}/scripts/check_stand_in.py"' in skill_text()


def test_includes_carry_the_sheetjs_licence_beside_the_page():
    includes = json.loads(INCLUDES.read_text(encoding='utf-8'))
    assert includes == {'LICENSE-sheetjs.txt': 'third-party/sheetjs/LICENSE'}
    assert (ROOT / includes['LICENSE-sheetjs.txt']).is_file()


def test_guide_gives_the_eight_steps_in_order():
    guide = GUIDE.read_text(encoding='utf-8')
    order = ['Download', 'Open', 'Pick', 'confirm screen', 'stand-in.xlsx', '_about', 'Look it over', 'Upload']
    steps = [line for line in guide.splitlines() if re.match(r'\d+\. ', line)]
    assert len(steps) == 8, steps
    for number, (line, word) in enumerate(zip(steps, order), 1):
        assert line.startswith(f'{number}. ') and word in line, (number, word, line)
    assert 'Never upload your real file' in guide


def test_guide_is_plain_words_for_a_person():
    guide = GUIDE.read_text(encoding='utf-8')
    assert not JARGON.search(guide), JARGON.search(guide)
    assert not MACHINE_PATH.search(guide), MACHINE_PATH.search(guide)


def test_packed_text_passes_the_ban_check():
    """guide.md is copied into the chat pack whole: no ban at all. SKILL.md is installed in Claude Code only (the chat
    pack takes a variant): its one allowed term is the skill folder variable."""
    assert chat_pack.ban_hits({'guide.md': GUIDE.read_bytes()}, []) == []
    hits = chat_pack.ban_hits({'SKILL.md': SKILL_MD.read_bytes()}, [])
    assert all(hit.endswith(f': {SKILL_DIR}') for hit in hits), hits
    for path in (SKILL_MD, GUIDE, INCLUDES):
        data = path.read_bytes()
        assert b'\r' not in data and not data.startswith(b'\xef\xbb\xbf'), path.name
        assert not MACHINE_PATH.search(data.decode('utf-8')), path.name


def test_every_machine_with_stacks_has_private_data_after_it():
    machines = sorted((ROOT / 'machines').glob('*.json'))
    assert machines
    for machine in machines:
        skills = json.loads(machine.read_text(encoding='utf-8'))['skills']
        if 'stacks' in skills:
            assert skills[skills.index('stacks') + 1] == 'private-data', machine.name
