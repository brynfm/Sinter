"""The security-test skill's text (j196): opt-in description, safety gates in order, tools left to the stacks piece."""
import json
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
PIECE = SKILL.parent.parent / 'stacks' / 'skill' / 'pieces' / 'security-scanners.md'


def unquoted(value: str) -> str:
    """A double-quoted frontmatter value as the text it holds (quoted so a strict YAML reader keeps the skill)."""
    return json.loads(value) if value.startswith('"') else value


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return {key: unquoted(value) for key, value in (line.split(': ', 1) for line in head.strip().splitlines())}


def flat(path: Path) -> str:
    return ' '.join(path.read_text(encoding='utf-8').split())


def test_skill_frontmatter_is_opt_in():
    fields = frontmatter((SKILL / 'SKILL.md').read_text(encoding='utf-8'))
    description = fields['description']
    assert fields['name'] == 'security-test' and 0 < len(description) <= 300
    assert description.startswith('Use ONLY when') and 'security-audit' in description
    assert 'live = read-only graders' in description  # j196 M1: never "never the live site" beside G2's graders


def test_gates_come_in_order_before_the_run_and_each_stops():
    text = flat(SKILL / 'SKILL.md')
    marks = ['**G1 Ask.**', '**G2 Target.**', '**G3 Third parties.**', '**G4 Tools.**', '## Run']
    assert [text.index(mark) for mark in marks] == sorted(text.index(mark) for mark in marks)
    assert 'each unmet = stop, say which' in text and 'Never the live site' in text
    assert 'offer the gates and the procedure' in text  # j196 M2: chat keeps the gates


def test_the_local_copy_is_cut_off_from_live_systems_and_scoped_to_itself():
    # j196 I1, I2: an active scan through a copy holding production keys writes to live systems; a live link pulls
    # the live site into the crawl.
    gate = flat(SKILL / 'SKILL.md').split('**G2 Target.**')[1].split('**G3')[0]
    assert 'no production secrets' in gate and 'stubbed or pointed at test endpoints' in gate
    assert 'ZAP context = the local origin only' in gate and 'Nuclei targets = local URLs only' in gate


def test_triage_on_live_is_under_the_owners_ok_and_tool_flags_are_checked_first():
    # j196 I3, I4: a triage request to live is a live contact; a crash payload is never replayed on live unasked.
    text = flat(SKILL / 'SKILL.md')
    gate = text.split('**G2 Target.**')[1].split('**G3')[0]
    assert 'triage requests' in gate
    triage = text.split('3. Triage every flag')[1].split('4. Report')[0]
    assert "under G2's OK" in triage and 'never as an attack' in triage
    assert "check each off switch in the tool's own help first" in text.split('**G3')[1].split('**G4')[0]


def test_points_to_the_stacks_piece_and_the_run_record():
    text = flat(SKILL / 'SKILL.md')
    assert 'pieces/security-scanners.md' in text and PIECE.is_file()
    assert '`docs/security/scan-runs.md`' in text
    assert '-rl 30' not in text  # settings live in the piece only


def test_the_piece_lists_every_outside_contact_with_its_off_switch():
    # j196 I4: G3 reads this list; flags unverified until checked against each tool's help.
    contacts = flat(PIECE).split('### Outside contacts')[1].split('###')[0]
    for words in ('Interactsh', '`-ni`', '`-duc`', '`-update-templates`', 'checkForUpdates', 'Observatory'):
        assert words in contacts, words
    assert contacts.count("(unverified: check the tool's --help before the run)") >= 4
