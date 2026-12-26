"""The rules' full texts: each one a machine's short rules name is installed, for every tool, where the short text says."""
import re

import pytest

from helpers import ROOT, World
from sinterlib import config, on_demand

PATH = re.compile(r'`([^`\s]+/[a-z-]+\.md)`')


@pytest.mark.parametrize('name, source, wanted', [
    ('windows', None, {'agents', 'compacting', 'testing'}),
    ('linux-sandbox', None, {'agents', 'compacting', 'testing', 'sandbox'}),
    ('antigravity', 'harness/antigravity/machine-windows.json', {'testing'}),
    ('codex', 'harness/codex/machine-windows.json', set())])
def test_each_named_text_ships_where_the_rules_say(tmp_path, monkeypatch, name, source, wanted):
    """A name with no file behind it sends a chat to nothing; one left as {rules}/ too."""
    monkeypatch.delenv('CODEX_HOME', raising=False)
    env = {'USERPROFILE': str(tmp_path), 'HOME': str(tmp_path)}
    harness = config.HarnessChoice(name if source else config.CLAUDE, True)
    context = config.load(ROOT, env, name, machine_file=ROOT / source if source else None, harness=harness)
    rules = config.assemble_rules(context)
    root = config.posix(context.claude) + '/'
    files = on_demand.files(context)
    assert {path.rsplit('/', 1)[1] for path in files} == {f'{each}.md' for each in wanted}
    assert b'{rules}' not in rules + b''.join(want.data for want in files.values())
    said = {path for path in PATH.findall(rules.decode('utf-8')) if f'/{on_demand.folder(context)}/' in path}
    assert said == {root + path for path in files}


def test_a_rule_naming_a_missing_text_is_refused_and_nothing_written(tmp_path):
    world = World(tmp_path)
    world.sinter_file('rules/one.md', '# One\n\nRead `{rules}/gone.md`.\n')
    world.machine({'root': '{home}/dev', 'rules': ['one']})
    code, out = world.run('install', '--machine', 'home', '--apply')
    assert code == 1 and 'A rule sends chats to "gone", which is missing' in out, out
    assert world.live_bytes('CLAUDE.md') is None
