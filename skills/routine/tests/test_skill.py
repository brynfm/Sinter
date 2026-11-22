"""The routine skill text: frontmatter, the pieces it names, packed-file terms, the machine lists, token-audit's clause."""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUTINE = HERE.parent
ROOT = ROUTINE.parent.parent
sys.path.insert(0, str(ROOT))

from cidelib import chat_pack  # noqa: E402

SKILL = ROUTINE / 'skill'
SKILL_MD = SKILL / 'SKILL.md'
GUIDE = SKILL / 'guide.md'
DESCRIPTION = ("Use when a task repeats, daily to yearly: makes it a saved routine with a check that proves each run. "
               "Not Claude Code's /schedule.")
PACKED = ('guide.md', 'routine-template.md', 'scripts/make_routine.py')  # SKILL.md is the Claude Code source
JARGON = re.compile(r'\b(repo|test|gate|commit|cli)\b', re.IGNORECASE)
MACHINE_PATH = re.compile(r'[A-Za-z]:[\\/]|/home/|/Users/|\\Users\\|/mnt/')
JOB_ID = re.compile(r'\b[jp]\d+\b')
PRIVATE_NAMES = ROOT / 'private-names.local.txt'


def skill_text() -> str:
    return SKILL_MD.read_text(encoding='utf-8')


def test_frontmatter_names_the_skill_and_the_exact_description():
    fields = chat_pack.frontmatter(skill_text())
    assert fields['name'] == 'routine'
    assert fields['description'] == DESCRIPTION
    assert chat_pack.frontmatter_problems({'skills/routine/SKILL.md': SKILL_MD.read_bytes()}) == []


def test_body_names_the_script_template_proving_run_and_private_data():
    text = skill_text()
    for needle in ('scripts/make_routine.py', 'routine-template.md', '## Proving run', 'private-data'):
        assert needle in text, needle
    assert '${CLAUDE_SKILL_DIR}/scripts/make_routine.py' in text
    assert '## In Claude Code' in text and '--folder' in text


def test_body_keeps_the_scope_rules():
    text = skill_text()
    assert 'no answer = yes' in text  # A41
    assert 'fails if' in text  # D7
    assert 'last proven' in text  # A47
    assert "4. Every routine starts by hand. Never offer a schedule, never use Claude Code's `/schedule`" in text  # M5
    assert "- Never scheduled: Claude Code's `/schedule` is not used for a routine." in text.split('## In Claude Code')[1]
    assert 'relay' in text and 'Exit 1 -> relay its one line word for word' in text
    assert 'Exit 2 -> the call was wrong; re-read the command line above and run again.' in text
    assert 'exact field values' in text and 'confidential: no' in text  # step 5
    assert 'Settings, Capabilities, Skills' in text  # chat hand-over


RULE_ONE_FILE = ('A file that arrived before the answer: never opened, listed or previewed until the answer is no. '
                 'Yes -> it already reached the server: say so plainly, then the private-data skill.')


def test_rule_one_keeps_an_early_upload_unopened_until_the_answer_is_no():
    text = ' '.join(skill_text().split())
    assert RULE_ONE_FILE in text
    assert RULE_ONE_FILE in ' '.join((ROOT / 'chat/skills/routine/SKILL.md').read_text(encoding='utf-8').split())


def test_script_call_is_quoted_and_names_python3():
    text = ' '.join(skill_text().split())
    assert 'python "${CLAUDE_SKILL_DIR}/scripts/make_routine.py"' in text
    assert '`python3` where `python` is absent' in text


def test_packed_files_hold_no_universal_term():
    for name in PACKED:
        text = (SKILL / name).read_text(encoding='utf-8')
        found = [term for term in chat_pack.UNIVERSAL_TERMS if term in text]
        assert found == [] and not chat_pack.UNIVERSAL_BANS.search(text), (name, found)


def test_every_routine_file_holds_no_job_id_machine_path_or_private_name():
    names = []
    if PRIVATE_NAMES.exists():
        names = [line.strip().lower() for line in PRIVATE_NAMES.read_text(encoding='utf-8').splitlines() if line.strip()]
    for path in sorted(ROUTINE.rglob('*')):
        if not path.is_file() or path.suffix not in ('.md', '.py', '.json') or '__pycache__' in path.parts:
            continue
        text = path.read_text(encoding='utf-8')
        assert not JOB_ID.search(text) or path.name.startswith('test_'), path
        assert not MACHINE_PATH.search(text) or path.name.startswith('test_'), path
        assert [name for name in names if name in text.lower()] == [], path


def test_guide_is_three_to_five_plain_lines():
    lines = [line for line in GUIDE.read_text(encoding='utf-8').splitlines() if line.strip()]
    assert 3 <= len(lines) <= 5
    assert not JARGON.search('\n'.join(lines))
    assert '—' not in '\n'.join(lines)


def test_every_machine_list_holds_routine_after_private_data():
    lists = sorted((ROOT / 'machines').glob('*.json'))
    assert len(lists) >= 5
    for path in lists:
        skills = json.loads(path.read_text(encoding='utf-8')).get('skills')
        if skills is None:
            continue
        assert 'routine' in skills, path.name
        assert skills.index('routine') == skills.index('private-data') + 1, path.name


def test_token_audit_lookback_names_the_routine_skill():
    text = (ROOT / 'skills' / 'token-audit' / 'skill' / 'SKILL.md').read_text(encoding='utf-8')
    step = next(line for line in text.splitlines() if line.startswith('6. '))
    assert 'the routine skill' in step
