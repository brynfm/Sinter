"""The common command forms, and the error reply that names the right one. CARD is also the list in the
sessions tool's description (mods/coordinator/hooks/sessionstool.ts; test_forms.py holds the two equal). Part of sessions.py,
one module per area; imports no other part: every command loads it."""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from typing import Any, NoReturn

CARD: tuple[tuple[str, str], ...] = (
    ('status', 'status --doing "<line>" --next j<id>'),
    ('go', 'go --entry j<id>'),
    ('job', 'job j<id> done'),
    ('job', 'job new "<title>"'),
    ('jobs', 'jobs --all'),
    ('backlog', 'backlog'),
    ('backlog', 'backlog show j<id>'),
    ('backlog', 'backlog add --from <session> --job "<line>" --work --text "<message>"'),
    ('backlog', 'backlog done j<id>'),
    ('queue', 'queue <session> --job "<line>" --work --text "<message>"'),
    ('grant', 'grant <session> --count 1 --tasks "j<id>"'),
    ('plan', 'plan add <session> --count 1 --tasks "j<id>"'),
    ('ask', 'ask --why "<question>" --detail "<options>"'),
    ('ask', 'ask --run "<command>"'),
    ('ask', 'ask --done a<id>'),
    ('decided', 'decided "<what>" --where <file> --job j<id>'),
    ('note', 'note n<id>'),
    ('land', 'land --branch <branch> --commit <sha>'),
)
SCRIPT = 'sessions.py '
ALIASES = {'show': SCRIPT + 'job j<id>', 'asks': SCRIPT + 'ask', 'done': SCRIPT + 'job j<id> done',
           'decisions': 'knowledge.py find --decisions <words>'}
JOB = re.compile(r'j\d+', re.IGNORECASE)
NOTE = re.compile(r'n\d+', re.IGNORECASE)
USAGE_MAX = 300  # characters: a longer usage is what --help is for
MESSAGE_MAX = 200


def accepted(argv: Sequence[str]) -> list[str]:
    """`argv`, or the command a few exact misspellings of a read mean. Whole lines only: shell guards read the raw words,
    so a line with any further word stays as typed (`help job new --` would otherwise file a job)."""
    match list(argv):
        case ['list']:
            return []
        case ['help']:
            return ['--help']
        case ['help', verb] if not verb.startswith('-'):
            return [verb, '--help']
        case ['notes', handle] if NOTE.fullmatch(handle):
            return ['note', handle]
        case ['ask', '--list' | '--show']:
            return ['ask']
        case same:
            return same


def _action(words: Sequence[str]) -> str:
    """The sub-action of a verb's words, past a leading job handle: `drop` of `j7 drop`; '' for none."""
    word = next((word for word in words if word != 'j<id>' and not JOB.fullmatch(word)), '')
    return word if re.fullmatch('[a-z-]+', word) and not word.startswith('-') else ''


def card_lines(line: Sequence[str]) -> list[str]:
    """The CARD forms that do what `line` (its verb first) asks. None for a sub-action or a flag the card does not
    have: a form for another write must not be offered in its place."""
    forms = [form for verb, form in CARD if line and verb == line[0]]
    flags = {word.split('=')[0] for word in line if word.startswith('--')}
    if not flags <= {word for form in forms for word in form.split()}:
        return []
    actions = [_action(form.split()[1:]) for form in forms]
    asked = _action(line[1:])
    return [form for form, action in zip(forms, actions) if action == asked] if any(actions) and asked else forms


class Parser(argparse.ArgumentParser):
    """argparse, its error reply a form that works in place of the whole usage. argparse's own words stay the last line
    and `usage:` the first word: the coordinator mod and the Pi extension read them."""

    words: Sequence[str] = ()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.color = False  # Python 3.14 colours usage text: escape codes inside a reply programs read

    def parse_known_args(self, args: Any = None, namespace: Any = None) -> Any:
        self.words = list(args) if args is not None else []
        return super().parse_known_args(args, namespace)

    def _verbs(self) -> dict[str, argparse.ArgumentParser]:
        return next((dict(action.choices) for action in self._actions
                     if isinstance(action, argparse._SubParsersAction)), {})

    def _forms(self) -> list[str]:
        path, typed = self.prog.split()[1:], list(self.words)
        parser: argparse.ArgumentParser = self
        if not path and self.words:  # the top parser speaks for every verb's unknown flags
            verb = self.words[0]
            if verb in ALIASES:
                return [ALIASES[verb]]
            if verb not in self._verbs():
                return [SCRIPT + '--help']
            path, typed, parser = [verb], typed[1:], self._verbs()[verb]
        if path[:1] == ['status'] and any(JOB.fullmatch(word) for word in typed[:1]):
            return [SCRIPT + 'job j<id>']
        if path[:1] == ['notes'] and any(NOTE.fullmatch(word) for word in typed):
            path, typed = ['note'], []
        forms = [SCRIPT + form for form in card_lines([*path, *typed])]
        if forms:
            return forms
        usage = ' '.join(parser.format_usage().split()).removeprefix('usage: ')
        return [usage if len(usage) <= USAGE_MAX else f'{parser.prog} --help']

    def error(self, message: str) -> NoReturn:
        if not self.prog.split()[1:]:
            message = re.sub(r"(invalid choice: '[^']*') \(choose from .*\)", r'\1', message, flags=re.DOTALL)
        message = ' '.join(message.split())  # a typed newline would end the last line early
        if len(message) > MESSAGE_MAX:
            message = message[:MESSAGE_MAX] + '...'
        self.exit(2, 'usage: ' + '\n       '.join(self._forms()) + f'\n{self.prog}: error: {message}\n')
