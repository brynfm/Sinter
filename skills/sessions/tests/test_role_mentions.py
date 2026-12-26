"""The lists that still name a chat after its role's first release: a break here edits a file only the user may change,
or fails a release that is already written."""
import pytest

import sessions_role_mentions as mentions
from sessions_agreement import Space
from sessions_base import AGREEMENT, NOTEBOOK
from test_merge_files import board, put
from test_role_moves import confirm, folder, git, ROLE  # noqa: F401

CHAT = 'acme-a'


def files(root):
    return {path: path.read_bytes() for path in root.rglob('*') if path.is_file()}


def test_every_hand_kept_list_that_names_the_chat_is_found_and_none_is_changed(tmp_path):
    found = board(tmp_path, Space('North', 'the land.', ('acme-b', 'Acme-A')), Space('South', 'the sea.', ('acme-c',)))
    put(found / NOTEBOOK, 'Rivers: acme-b.\nTerrain: acme-a since May.\n')
    put(found / 'AGENTS.md', '# Rules\n\nAsk the acme-a session.\n')
    put(found / 'docs' / 'knowledge' / 'decisions' / 'a.md', 'From acme-a: keep the moss. As acme-a said.\n')
    before = files(found)
    assert mentions.still_named(found, CHAT, ROLE) == [
        'Spaces, North: acme-a', f'coordinator: update these lines: {NOTEBOOK.as_posix()} lines 2',
        'mention, left as is: AGENTS.md:3']
    assert mentions.still_named(found, 'Terrain', ROLE) == [] and files(found) == before


@pytest.mark.parametrize('readable', [True, False])
def test_a_first_release_prints_the_lists_and_never_fails_on_a_file(folder, tmp_path, capsys, readable):  # noqa: F811
    put(folder / 'AGENTS.md', 'Ask the acme-a session.\n' * (mentions.LINES_MAX + 2))
    if not readable:
        (folder / AGREEMENT).parent.mkdir(parents=True, exist_ok=True)
        (folder / AGREEMENT).write_bytes(b'\xff\xfe\x00 no text')
    _, code = confirm(tmp_path, capsys)
    said = capsys.readouterr().out
    assert code == 0 and f'released {ROLE}' in said
    listed = said.partition(mentions.STILL_NAMING.format(chat=CHAT, role=ROLE))[2].splitlines()[1:]
    assert listed == ([*(f'  mention, left as is: AGENTS.md:{line}' for line in range(1, mentions.LINES_MAX + 1)),
                       '  and 2 more'] if readable else [])
