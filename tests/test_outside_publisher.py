"""Who published a npm package: a change is a flag."""
import json

import pytest

from outside_upstream import FIELDS, npm
from sinterlib.outside_publisher import identity
from test_outside_batch import World

LONG = 'x' * 5001
DAY = '2026-01-01T00:00:00Z'
TRUSTED = {'name': 'GitHub Actions', 'trustedPublisher': {'id': 'github', 'oidcConfigId': 'c1'}}


@pytest.mark.parametrize('user, known', [
    (TRUSTED, ('GitHub Actions', 'github', 'c1')), ({'name': 'ann', 'email': 'a@x.example'}, ('ann', '', '')),
    (None, None), ('ann', None), ({}, None), ({'name': ' '}, None), ({**TRUSTED, 'trustedPublisher': None}, None),
    ({**TRUSTED, 'trustedPublisher': {'id': 'github'}}, None), ({**TRUSTED, 'trustedPublisher': {'id': '', 'oidcConfigId': 'c1'}}, None),
])
def test_a_publisher_is_known_whole_or_not_at_all(user, known):
    assert identity({'_npmUser': user}) == known and identity({}) is None and identity([]) is None


class Npm:
    """One npm source of two packages: `x` and `core`, whose code ships with it."""

    def __init__(self, tmp_path, monkeypatch):
        self.world = World(tmp_path, monkeypatch)
        self.old, self.new = {'a.js': LONG}, {'a.js': LONG + 'y'}
        self.by, self.scripts = {'1.0.0': TRUSTED, '1.1.0': TRUSTED}, None

    def run(self) -> dict:
        npm(self.world.web, 'core', {'1.0.0': (DAY, self.old, {}), '1.1.0': (DAY, self.new, {})}, '1.1.0', self.by, self.scripts)
        npm(self.world.web, 'x', {version: (DAY, {}, {'core': version}) for version in ('1.0.0', '1.1.0')}, '1.1.0',
            dict.fromkeys(('1.0.0', '1.1.0'), TRUSTED))
        self.world.rows = [{**FIELDS, 'name': 'x', 'carried': 'pinned', 'channel': 'npm', 'upstream': 'x', 'pin': '1.0.0',
                            'with_packages': ['core']}]
        self.world.save()
        assert self.world.run()['x'].state in ('read', 'large')
        self.folder = self.world.folder
        self.batch = json.loads((self.folder / 'batch.json').read_text(encoding='utf-8'))
        self.flags = json.loads((self.folder / 'x.flags.json').read_text(encoding='utf-8'))
        return self.batch['sources'][0]


@pytest.fixture
def source(tmp_path, monkeypatch):
    return Npm(tmp_path, monkeypatch)


@pytest.mark.parametrize('old, new, changed', [
    (TRUSTED, TRUSTED, False), (TRUSTED, {**TRUSTED, 'trustedPublisher': {'id': 'github', 'oidcConfigId': 'c2'}}, True),
    (TRUSTED, {'name': 'GitHub Actions'}, True), ({'name': 'ann'}, {'name': 'bob\u202e'}, True), (TRUSTED, None, False),
    (None, TRUSTED, False), (None, None, False),
])
def test_each_packages_publisher_is_compared_and_a_change_is_securitys(source, old, new, changed):
    source.by = {version: user for version, user in (('1.0.0', old), ('1.1.0', new)) if user}
    source.run()
    flags = [flag for flag in source.flags if flag['rule'] == 'owner']
    assert len(flags) == changed and all(flag['text'].isascii() and 'publisher of core' in flag['text'] for flag in flags)
