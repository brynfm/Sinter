"""What the weekly batch's texts promise the script: the reader's one tool, commands that exist, answers settle takes."""
import json
import re
import shlex

import pytest

from helpers import ROOT, installer
from test_outside_settle import CORE, batch, ready  # noqa: F401  fixtures

sinter = installer()
AGENT = ROOT / '.claude/agents/outside-reader.md'
ROUTINE = ROOT / '.claude/skills/routine-package-batch'
TEXTS = pytest.mark.parametrize('name', ['routine.md', 'SKILL.md'])
OF_OTHERS = {'--since'}  # testing.py's


def text_of(name: str) -> str:
    return (ROUTINE / name).read_text(encoding='utf-8')


def example(text: str, start: str) -> dict:
    return json.JSONDecoder().raw_decode(text, text.index(start))[0]


def test_the_reader_has_one_tool():
    head = AGENT.read_text(encoding='utf-8').split('---\n')[1]
    fields = dict(line.split(': ', 1) for line in head.splitlines())
    del fields['description']
    assert fields == {'name': 'outside-reader', 'tools': 'Read', 'model': 'sonnet', 'effort': 'high'}


@TEXTS
def test_every_command_of_the_routine_is_one_sinter_takes(name):
    text = text_of(name)
    commands = re.findall(r'`python sinter\.py ([^`]+)`', text)
    assert len(commands) >= 5 and f'type `{AGENT.stem}`' in text
    for command in commands:
        sinter.build_parser().parse_args(shlex.split(command))
    parsed = {word for command in commands for word in shlex.split(command)}
    for option in set(re.findall(r'(?<![\w-])--[a-z][\w-]*', text)) - parsed - OF_OTHERS:
        sinter.build_parser().parse_args(['packs', option, *(['x'] if option != '--record' else [])])


def test_the_readers_example_is_a_reply_settle_takes(ready):  # noqa: F811
    reply = example(AGENT.read_text(encoding='utf-8'), '{"name"')
    for entry in (*reply['limits'], *reply['security']):
        entry['path'] = f'{CORE}b.js'
    ready.reply(**{**reply, 'name': 'x'})
    code, out = ready.settle()
    line = reply['security'][0]['line']
    assert code == 1 and out.startswith('x: 1.0.0 -> 1.1.0: held: 1 flags open\n') and f' reader {CORE}b.js:{line} ' in out


@TEXTS
def test_the_rulings_example_is_one_settle_takes(ready, name):  # noqa: F811
    ruling, (network,) = example(text_of(name), '{"name"'), ready.ids('network')
    ruling.update(name='x', new='1.1.0', passed=[flag['id'] for flag in ready.flags if flag['id'] != network])
    ruling['limits'][0]['id'] = network
    ready.put('x.security.json', ruling)
    code, out = ready.settle()
    assert (code, out) == (0, f'x: 1.0.0 -> 1.1.0: limits\n  limits: network {CORE}b.js:1\n')
