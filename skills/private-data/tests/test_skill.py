"""The private-data skill text: frontmatter, the confidential rules, the steps, the person's guide, the machine lists."""
# testing-select: reads machines/*.json, skills/private-data/skill/**/*

import ast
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
DESCRIPTION = ("Use when a file's data is confidential, or a file or folder is marked private: a stand-in is "
               "made on the user's PC and Claude builds on it.")
PI_ROUTE = SKILL / 'pi-route.md'
PI_PRIVATE = ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_pi_private.py'
MANIFEST = ROOT / 'chat' / 'manifest.json'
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


# --- D24: marked paths, the Pi route (Claude Code only) ---------------------------------------------------------

def flat(text: str) -> str:
    """Text with each run of whitespace one space: a phrase matches across a wrapped line."""
    return ' '.join(text.split())


def rule(number: int) -> str:
    """Rule `number` with its wrapped lines, flattened."""
    lines = section(skill_text(), '## Rules').splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith(f'{number}. '))
    end = next((index for index in range(start + 1, len(lines)) if not lines[index].startswith('   ')), len(lines))
    return flat('\n'.join(lines[start:end]))


def constant(name: str) -> tuple:
    """A tuple constant of sessions_pi_private.py, read from its source: the private run's own words, no import."""
    tree = ast.parse(PI_PRIVATE.read_text(encoding='utf-8'))
    for node in tree.body:
        targets = [node.target] if isinstance(node, ast.AnnAssign) else getattr(node, 'targets', [])
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            return ast.literal_eval(node.value)
    raise AssertionError(name)


def test_rule5_names_marked_paths():
    five = rule(5)
    assert 'outside every folder Claude was given' in five
    assert 'marked private at any level' in five


def test_rule2_keeps_no_ai_run_and_points_to_the_pi_route_in_claude_code_only():
    assert 'No AI run, remote or local, on real data' in rule(2)
    claude_code = section(skill_text(), '## In Claude Code')
    assert f'{SKILL_DIR}/pi-route.md' in claude_code and 'pi models' in claude_code
    assert 'pi-route' not in section(skill_text(), '## Rules')


def test_skill_offers_privacy_mark_at_restricted_and_never_lowering():
    claude_code = flat(section(skill_text(), '## In Claude Code'))
    assert '`privacy mark' in claude_code and '`restricted`' in claude_code
    assert "lower level only on the user's word" in claude_code and 'never suggest lowering' in claude_code


def test_step4_names_both_exit_lines():
    steps = flat(section(skill_text(), '## Steps'))
    assert '`Stand-in from maker <version>.`' in steps and '`Stand-in from Pi generator <version>.`' in steps


def test_pi_route_holds_the_exception_the_run_and_the_marks():
    route = flat(PI_ROUTE.read_text(encoding='utf-8'))
    for phrase in ('Pi may', 'Claude never', 'sessions.py pi run j<id> --private', '--model', '--tier', '--brief',
                   '--out', 'sessions.py privacy mark', 'sessions.py privacy unmark', "user's own terminal",
                   '`restricted`', 'trusted `machine`', 'scripts/check_stand_in.py',
                   '`Stand-in from Pi generator <version>.`', 'pi-out', 'pi status', 'pi clean',
                   "this machine's Sinter settings"):
        assert phrase in route, phrase
    assert '--want ' + '|'.join(constant('WANTS')) in route


def test_pi_route_result_place_and_level_match_the_code():
    """result_dir: outside every project beside the file, no mark; a project file needs a folder mark. gate: no level
    flag, unmarked = restricted; a named level only through a mark, inside a project. Output names can be withheld."""
    route = flat(PI_ROUTE.read_text(encoding='utf-8'))
    for phrase in ("file outside every project: beside the file, `<file's folder>/pi-out/<run>/`; no mark needed",
                   '`<nearest marked folder>/pi-out/<run>/`', 'under a file or glob mark only: `refused-out`',
                   'Path under no mark, in a project or outside every project (rule 5): `restricted`, always',
                   'No level flag on the run', 'marks exist only inside a project', '`restricted` holds',
                   'an open job of this session', 'is withheld; its size and rows stay'):
        assert phrase in route, phrase
    assert 'Needs the file\'s folder marked' not in route and "that level's rule" not in route


def test_pi_route_never_offers_test_on_a_private_run():
    route = PI_ROUTE.read_text(encoding='utf-8')
    assert '--test' not in route.replace('No `--test`', '')
    assert 'No `--test`' in route


def test_pi_route_names_every_reason_a_private_run_records():
    route = PI_ROUTE.read_text(encoding='utf-8')
    missing = [reason for reason in constant('REASONS') if f'`{reason}`' not in route]
    assert missing == []


def test_pi_route_is_plain_text_with_no_machine_path():
    data = PI_ROUTE.read_bytes()
    assert b'\r' not in data and not data.startswith(b'\xef\xbb\xbf')
    assert not MACHINE_PATH.search(data.decode('utf-8'))


def test_pi_route_not_in_chat_pack():
    """Rule 2 stays whole in chat: pi-route.md is dropped from the pack, saying why; no other entry packs it."""
    skill = json.loads(MANIFEST.read_text(encoding='utf-8'))['skills']['private-data']
    source = 'skills/private-data/skill/pi-route.md'
    entries = [entry for entry in skill['files'] if entry.get('source') == source or entry.get('path') == 'pi-route.md']
    assert len(entries) == 1 and entries[0]['action'] == 'drop' and entries[0].get('why'), entries
    assert 'pi-route' not in (ROOT / skill['variant']).read_text(encoding='utf-8')
    listed = [path.relative_to(ROOT).as_posix() for path in SKILL.rglob('*') if path.is_file()]
    assert chat_pack.unaccounted({'skills': {'private-data': skill}}, listed) == []
