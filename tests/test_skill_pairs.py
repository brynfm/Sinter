"""j92: one winner per duplicate skill pair, on both sides. Claude Code: shared.json `skillOverrides` turns each
non-plugin loser off. Chat: the pack drops each loser `for` its winner and packs the winner."""
import json

from helpers import ROOT

PAIRS = {'diagnosing-bugs': 'systematic-debugging', 'tdd': 'test-driven-development',
         'grill-with-docs': 'brainstorming', 'writing-skills': 'writing-for-agents'}  # loser -> winner
PLUGIN_LOSERS = {'writing-skills'}  # a superpowers plugin skill


def _shared() -> dict:
    return json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))


def _manifest() -> dict:
    return json.loads((ROOT / 'chat' / 'manifest.json').read_text(encoding='utf-8'))


def test_shared_settings_turn_off_exactly_the_non_plugin_losers():
    """writing-skills stays out: Claude Code docs (code.claude.com/docs/en/skills.md, "Override skill visibility from
    settings"): "Plugin skills are not affected by skillOverrides". Both stay live in Claude Code; only chat drops it."""
    overrides = _shared().get('skillOverrides', {})
    assert {name: mode for name, mode in overrides.items() if mode == 'off'} == {
        loser: 'off' for loser in PAIRS if loser not in PLUGIN_LOSERS}  # j394: other entries are name-only (test_capture.py)
    assert not PLUGIN_LOSERS & set(overrides)
    assert not set(PAIRS.values()) & set(overrides)  # no winner is off


def test_the_chat_pack_drops_each_loser_for_its_winner_and_packs_the_winner():
    manifest = _manifest()
    for loser, winner in PAIRS.items():
        assert manifest['dropped'][loser].get('for') == winner, loser
        assert loser not in manifest['skills'], loser
        assert winner in manifest['skills'], winner
