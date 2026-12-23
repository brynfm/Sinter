"""What a batch still asks for of a file that an earlier one had read by security."""
import hashlib
import json

import pytest

from test_outside_batch import World

BIG = 'let a = 1\n' * 900


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def recorded(files: dict[str, str]) -> dict:
    return {path: hashlib.sha256(text.encode()).hexdigest() for path, text in files.items()}


def asked(world, old: dict, new: dict, seen: dict, gone=()) -> tuple[set, str]:
    """The paths flagged `unread` between two commits, and the packet."""
    from outside_upstream import FIELDS, HOST, commit
    repo = world.upstreams.repository('x')
    pin, head = commit(repo, {'a.md': '1', **old}), commit(repo, {'a.md': '2', **new}, gone=gone)
    world.rows = [{**FIELDS, 'name': 'x', 'upstream': HOST + 'x', 'pin': pin, 'files_seen': seen,
                   'seen': [{'version': head, 'hash': head, 'date': '2026-03-07'}]}]
    world.save(large_tokens=1500)
    assert world.run()['x'].state == 'read'
    flags = json.loads((world.folder / 'x.flags.json').read_text(encoding='utf-8'))
    return {flag['path'] for flag in flags if flag['rule'] == 'unread'}, (world.folder / 'x.md').read_text(encoding='utf-8')


@pytest.mark.parametrize('old, new, gone, seen, unread', [
    ({}, {'b.js': BIG}, (), recorded({'b.js': BIG}), set()),
    ({}, {'b.js': BIG}, (), recorded({'b.js': BIG + '1'}), {'b.js'}),
    ({'examples/a.js': BIG, 'lib/index.js': '1'}, {'lib/index.js': BIG}, (), recorded({'examples/a.js': BIG}), {'lib/index.js'}),
    ({}, {'lib/a.js': BIG}, (), recorded({'examples/a.js': BIG}), {'lib/a.js'}),
    ({}, {'lib/a.js': BIG}, (), recorded({'src/a.js': BIG}), set()),  # renamed since security read it
    ({}, {'lib/a.js': BIG, 'src/a.js': BIG}, (), recorded({'src/a.js': BIG}), {'lib/a.js'}),  # a copy
])
def test_only_what_security_read_at_its_path_is_not_asked_for_again(world, old, new, gone, seen, unread):
    found, packet = asked(world, old, new, seen, gone)
    assert found == unread
    left_out = {path for path in new if len(new[path]) >= len(BIG)} - unread
    assert all(f'- {path}: new, +900 -0 lines, code, too large to show, read by security before\n' in packet for path in left_out)
