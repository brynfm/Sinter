"""S2 task 4b (spec docs/s2/2026-12-14-s2-messaging-spec.md D4, D3 text-file rule, T8): a message's privacy and sender
gate. Private names never reach a Codex member or a `role:`; a leveled sender's text goes to no reader below its rule;
a text file for those comes from the project or temp, never the Claude config folder. test_msg_send's world and fake
speaker; leveled senders injected through sessions_sender_check.SENDER with a fake store."""
import pytest

import sessions_external as external
import sessions_msg_send as msg
import sessions_outside_rows as outside_rows
import sessions_sender_check as check
import sessions_sender_verbs as sender_verbs
from sessions_base import Refusal
from sessions_pi_caller import NOT_PI
from test_msg_send import msg_parser, NOW, refused, world, X  # noqa: F401 -- world: the fixture

NAME = 'Zephyrine'
TAINTED = 'This session read restricted data'


class Store:
    trusted, reason = True, None

    def rule_for(self, level):
        return 'machine'


def leveled(monkeypatch):
    """A Pi sender that read restricted data; its store view a fake (conftest clears the cached one)."""
    def store_of():
        return Store()
    store_of.cache_clear = lambda: None
    monkeypatch.setattr(check, 'process_store', store_of)
    monkeypatch.setattr(check, 'SENDER', check.Sender('pi', 'pi-x', 'restricted'))


def private(world):
    (world.folder / external.PRIVATE_NAMES).write_text(f'{NAME}\n', encoding='utf-8')


def test_private_name_to_codex_refused_claude_and_pi_senders(world):
    private(world)
    for sender in (world.a, world.p):
        assert refused(world.send, sender, X, f'Ask {NAME} first.') == msg.PRIVATE_IN_MESSAGE
    assert NAME not in msg.PRIVATE_IN_MESSAGE
    assert world.send(world.a, X, 'No name here.') == 0
    assert world.send(X, world.a, f'{NAME} said so.') == 0  # to a Claude session the list is no check (R8)
    assert len(world.rows()) == 2


def test_private_name_to_role_held_by_claude_refused(world):
    private(world)
    world.seat('reviewer', str(world.a))
    assert refused(world.send, X, 'role:reviewer', f'For {NAME.lower()}.') == msg.PRIVATE_IN_MESSAGE
    assert refused(world.send, world.b, 'role:reviewer', NAME) == msg.PRIVATE_IN_MESSAGE
    assert world.rows() == []


def test_unreadable_names_list_refused(world):
    (world.folder / external.PRIVATE_NAMES).mkdir()  # there, and no file can be read from it
    assert refused(world.send, world.a, X, 'Anything.') == external.PRIVATE_UNREADABLE
    assert world.rows() == []


def test_leveled_pi_to_claude_codex_role_refused(world, monkeypatch):
    leveled(monkeypatch)
    world.seat('reviewer', X)
    for to in (str(world.a), X, 'role:reviewer'):
        assert TAINTED in refused(world.send, world.p, to, 'Counts: 3.')
    assert world.rows() == []


def test_leveled_pi_read_and_inbox_after_pass_gate(monkeypatch):
    leveled(monkeypatch)
    monkeypatch.setitem(sender_verbs.SUBVERBS, ('msg',), 'msg_verb')

    def gate(*argv):
        sender_verbs.sender_gate(msg_parser().parse_args(['msg', *argv]), {}, NOW, NOT_PI, lambda: set())
    for argv in (('read', 'm5'), ('inbox', '--after', 'm3'), ('inbox', '--peek'), ('sent', '--all'),
                 ('send', '--to', X, '--text', 'judged at delivery')):
        gate(*argv)
    with pytest.raises(Refusal) as caught:
        gate('read', 'what the file said')  # no id: free text, refused at the gate
    assert TAINTED in str(caught.value)


def test_text_file_under_claude_config_to_codex_refused(world):
    world.root.mkdir(exist_ok=True)
    (world.root / 'note.txt').write_text('From the config folder.', encoding='utf-8')
    (world.folder / 'note.txt').write_text('From the project.', encoding='utf-8')
    world.seat('reviewer', str(world.b))
    for to in (X, 'role:reviewer'):
        assert refused(world.send, world.a, to, text_file=str(world.root / 'note.txt')) == msg.TEXT_FILE_PLACE
    assert world.send(world.a, X, text_file=str(world.folder / 'note.txt')) == 0
    assert [row.body for row in world.rows()] == ['From the project.']


def test_text_file_to_claude_recipient_unchanged(world):
    world.root.mkdir(exist_ok=True)
    (world.root / 'note.txt').write_text('From the config folder.', encoding='utf-8')
    assert world.send(X, world.a, text_file=str(world.root / 'note.txt')) == 0
    assert [row.body for row in world.rows()] == ['From the config folder.']


def test_codex_not_in_harness_prefix():
    assert 'codex' not in outside_rows.HARNESS_PREFIX.values() and outside_rows.harness_of(X) is None
    assert check.recipient_for_session(X, None).below_every_rule  # a Codex member never reads `open`
    assert check.recipient_for_session(None, None).below_every_rule  # a `role:` recipient: judge_named(None)
    assert 'Codex: below every rule' in ' '.join(check.recipient_for_session.__doc__.split())
