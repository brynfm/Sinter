"""The knowledge skill's text: SKILL.md short (its description sits in every session), a file per mode, and every
CLI command the text names exists."""
import argparse
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / 'skill'
MODES = ('setup', 'research', 'capture', 'check')


def frontmatter(text: str) -> dict:
    head = text.split('---\n')[1]
    return dict(line.split(': ', 1) for line in head.strip().splitlines())


def test_skill_frontmatter():
    fields = frontmatter((SKILL / 'SKILL.md').read_text(encoding='utf-8'))
    assert fields['name'] == 'knowledge' and 0 < len(fields['description']) <= 300


def test_skill_body_under_3000():
    assert len((SKILL / 'SKILL.md').read_text(encoding='utf-8')) <= 3000


def test_each_mode_file_exists_and_skill_names_it():
    skill = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    for mode in MODES:
        assert (SKILL / f'{mode}.md').is_file() and f'{mode}.md' in skill, mode


def test_mode_files_name_cli_commands_that_exist():
    import knowledge
    action = next(a for a in knowledge.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    named = set()
    for path in [SKILL / 'SKILL.md', *(SKILL / f'{mode}.md' for mode in MODES)]:
        named |= set(re.findall(r'knowledge\.py (\w+)', path.read_text(encoding='utf-8')))
    assert named and named <= set(action.choices), named - set(action.choices)


def test_capture_ends_a_mistake_with_its_guard():
    # j170 (SRE item 1): a recorded mistake names the test or hook that now prevents it, or why none can
    text = (SKILL / 'capture.md').read_text(encoding='utf-8')
    assert '`Guard: <test or hook: path, name>`' in text and '`Guard: none: <why no test or hook can>`' in text


def test_skill_names_decide_and_the_decision_lookup():
    skill = (SKILL / 'SKILL.md').read_text(encoding='utf-8')
    assert 'knowledge.py decide' in skill and 'knowledge.py find --decisions' in skill


def test_capture_routes_an_owner_decision_to_decide_and_updates_a_replaced_one():
    text = (SKILL / 'capture.md').read_text(encoding='utf-8')
    assert re.search(r'^\| An owner decision [^|]*\| [^|]*`knowledge\.py decide`', text, re.MULTILINE)
    assert 'a replacing choice updates' in text and 'never rewritten' not in text and '--amends' in text
    assert 'docs/knowledge/archive/' in text
    assert '## Decision' in text and '## Why' in text and '## Options weighed' in text
    assert 'rerun `knowledge.py index`' in text


def test_claude_md_index_is_one_line_per_topic_folder_and_capture_folds_first():
    # j239: the index stays small (knowledge.py check flags CLAUDE_INDEX_LINES); a capture folds into an existing section
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    capture = (SKILL / "capture.md").read_text(encoding="utf-8")
    assert "one line per topic folder" in skill and "one line per topic folder" in capture
    assert "never one per area file or section" in capture
    assert "Fold into an existing section first" in capture and "cross-area mistake" in capture
    assert "index line per area file" not in skill + capture


def test_shared_guide_capture_and_setup_are_read_only():
    def mode(name):
        return ' '.join((SKILL / name).read_text(encoding='utf-8').split())
    skill = mode('SKILL.md')
    assert 'defaults to CLAUDE.md' in skill and 'AGENTS.md only for an intact, owner-approved' in skill
    assert 'Never infer consent from an import' in skill and 'never edits either guide' in skill
    assert 'Propose guide changes to the owner' in mode('setup.md')
    assert 'suggest wording only' in mode('capture.md')
    assert 'default budget reads CLAUDE.md literally' in mode('check.md')
