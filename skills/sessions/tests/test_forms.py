"""Misspelled reads accepted, error replies that name a working form, and the card the sessions tool's description holds."""
import re
from pathlib import Path

import pytest

import sessions_labels
from helpers import cli, me
from sessions_forms import accepted, CARD
from sessions_parser import build_parser

TOOL = Path(__file__).parents[3] / 'mods/coordinator/hooks/sessionstool.ts'
FILLED = {'j<id>': 'j7', 'n<id>': 'n7', 'a<id>': 'a7', '<sha>': '0123abc'}


def words_of(form):
    """A card form as the words a session would type, each placeholder filled."""
    for name, value in FILLED.items():
        form = form.replace(name, value)
    return [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', form)]


@pytest.mark.parametrize('typed, meant', [
    (['list'], []), (['help'], ['--help']), (['help', 'job'], ['job', '--help']), (['notes', 'n12'], ['note', 'n12']),
    (['ask', '--list'], ['ask']), (['ask', '--show'], ['ask'])])
def test_a_misspelled_read_is_taken_as_the_read(typed, meant):
    assert accepted(typed) == meant


@pytest.mark.parametrize('typed', [
    [], ['help', 'job', 'new', '--'], ['help', '--'], ['help', 'worktrees', '--clean'], ['list', 'x'], ['status', 'j9'],
    ['status', 'Fit the gun'], ['notes', '--for', 'y'], ['notes', 'n12', 'n13'], ['ask', '--list', '--why', 'z'],
    ['ask', '--run', '--list'], ['job', 'j9', 'dome'], ['backlog', 'dne', 'j9'], ['notes', 'j12']])
def test_no_other_line_is_changed(typed):
    """A guess at anything longer could turn a typo into a write."""
    assert accepted(typed) == typed


@pytest.mark.parametrize('typed, form', [
    (['no-such-verb'], 'sessions.py --help'), (['show', 'j9'], 'sessions.py job j<id>'),
    (['backlog', 'dne', 'j9'], 'sessions.py backlog [-h] {add,show,done}'), (['status', 'j9'], 'sessions.py job j<id>'),
    (['status', 'Fit ' * 200], 'sessions.py status --doing "<line>" --next j<id>'),
    (['job', '--note', 'x'], 'sessions.py job --help'), (['notes', 'n9', 'n8'], 'sessions.py note n<id>'),
    (['backlog', 'add', '--from', 'ships'], 'sessions.py backlog add --from <session>'),
    (['job', 'new', '--titel'], 'sessions.py job --help'), (['plan', 'drop'], 'sessions.py plan drop [-h] item'),
    (['queue', 'guns', '--txt', 'one\ntwo'], 'sessions.py queue [-h] [--job JOB]'), (['reach'], 'sessions.py reach [-h] --to TO'), (['wait'], 'sessions.py wait [-h]')])
def test_an_error_reply_is_short_and_names_a_working_form(tmp_path, capsys, typed, form):
    with pytest.raises(SystemExit) as stopped:
        cli(tmp_path, *typed, **me(tmp_path))
    said = capsys.readouterr().err
    assert stopped.value.code == 2 and said.startswith('usage: ') and form in said
    assert re.match(r'sessions\.py[a-z -]*: error: ', said.splitlines()[-1])  # argparse's words last: the mods read them
    assert len(said) < 600


def test_an_error_never_offers_another_write(tmp_path, capsys):
    for typed in (['job', 'j7', 'drop', '--reason', 'x'], ['plan', 'drop'], ['queue', 'guns', '--droop', 'j1']):
        with pytest.raises(SystemExit):
            cli(tmp_path, *typed, **me(tmp_path))
        said = capsys.readouterr().err
        assert not [form for _, form in CARD if form in said], typed


def test_help_lists_every_verb(tmp_path, capsys):
    listed = [list(build_parser(word)._verbs()) for word in (None, '--help', '-h', 'no-such-verb')]
    assert 'land' in listed[0] and listed == [listed[0]] * 4


def test_the_words_the_mods_look_for_stay(tmp_path, capsys):
    for typed, words in ((['tock'], "invalid choice: 'tock'"), (['here', '--jsn'], 'unrecognized arguments: --jsn')):
        with pytest.raises(SystemExit):
            cli(tmp_path, *typed, **me(tmp_path))
        assert capsys.readouterr().err.splitlines()[-1].endswith(words)


@pytest.mark.parametrize('verb, form', CARD)
def test_every_card_form_is_a_command(verb, form):
    typed = words_of(form)
    args = build_parser(verb).parse_args(typed)
    assert args.command == verb == typed[0]
    if typed[:1] == ['queue'] or typed[:2] == ['backlog', 'add']:  # the label is checked after parsing
        assert sessions_labels.route.label(args.job, work=args.work, note=args.note, into=args.into).kind == 'work'


def test_the_tools_description_lists_the_card():
    source = TOOL.read_text(encoding='utf-8')
    block = source[source.index("Forms:' +"):source.index('inputSchema')]
    assert re.findall(r"'\\n(.*)'", block) == [form for _, form in CARD]
