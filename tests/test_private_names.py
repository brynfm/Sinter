"""No tracked file holds a private name: its own target (private-names), so `root` never scans the whole tree too."""
import json

import pytest

from helpers import ROOT
from sinterlib import pack


def test_no_tracked_file_holds_a_private_name():
    """The owner's name and projects (the user, 2026-10-30: a clone holds no private name, person or work detail). Their
    list, private-names.local.txt, is on the owner's machine only: elsewhere there is nothing to check."""
    if not pack.names_file(ROOT).is_file():
        pytest.skip('no private names list on this machine')
    assert pack.private_hits(ROOT) == []


def test_the_private_name_check_is_in_the_main_tier_and_selected_by_its_own_code():
    """The check runs in the main tier (an uncovered push range) and when the scanner or its test changes; the
    pre-push scan and the publish check still catch a name in any file."""
    targets = json.loads((ROOT / '.claude/tests.json').read_text(encoding='utf-8'))['targets']
    check = [target for target in targets if 'tests/test_private_names.py' in target['command']]
    assert check and check[0].get('main') is True
    assert {'tests/test_private_names.py', 'sinterlib/pack.py'} <= set(check[0]['paths'])
