"""Chat pack pins only (the cheap half of tests/test_chat_pack.py): every chat text that rewrites a source pins that
source's hash; an edited source without its re-pin refuses here, on the edit, not at a key gate."""
import json

import pytest

from helpers import ROOT
from cidelib import chat_pack

VERSION = '2026.11.6'
PIN_ROOTS = ('skills/', 'third-party/', 'rules/')  # the folders the map's chat-pins target lists as inputs


def pins_of(manifest: dict) -> set[str]:
    found = set(manifest['instructions']['pins'])
    for skill in manifest['skills'].values():
        found |= set(skill.get('pins', {}))
    return found


def test_the_real_tree_holds_every_pin():
    chat_pack.contents(chat_pack.tree_reader(ROOT), VERSION)  # raises Refusal on a stale or missing pin


def test_an_edited_pinned_source_refuses_with_a_pin_mismatch():
    read = chat_pack.tree_reader(ROOT)

    def edited(prefixes):
        files = read(prefixes)
        if 'rules/testing.md' in files:
            files['rules/testing.md'] += b'\nedited\n'
        return files

    with pytest.raises(chat_pack.Refusal, match='Pin mismatch'):
        chat_pack.contents(edited, VERSION)


def test_every_pin_lives_under_a_folder_the_chat_pins_target_watches():
    manifest = json.loads((ROOT / 'chat' / 'manifest.json').read_text(encoding='utf-8'))
    outside = sorted(path for path in pins_of(manifest) if not path.startswith(PIN_ROOTS))
    assert outside == [], f'{outside}: add their folders to the chat-pins inputs in .claude/tests.json'
    target = next(t for t in json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
                  if t['name'] == 'chat-pins')
    assert {'skills/**', 'third-party/**', 'rules/**'} <= set(target['inputs'])
