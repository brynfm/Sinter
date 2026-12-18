"""`msg send --quiet` files the message and rings nobody; `--to` takes several recipients, one row and one ring each
(a Codex chat rings through `codex queue`; a Claude session is woken by advance from its unread ids)."""
import argparse

import sessions_msg_send as msg
import sessions_msg_unread as msg_unread
from sessions_files import _reading
from test_msg_ring import CHAT, rung  # noqa: F401 -- rung: the fixture recording every ring
from test_msg_send import NOW, refused, world, X, Y  # noqa: F401 -- world: the fixture


def sent(world, who, to, quiet=False, text='Please look.', text_file=None):
    """The `msg send` verb as the parser hands it over: `to` is the --to list."""
    args = argparse.Namespace(to=to, kind='note', reply_to=None, text=None if text_file else text,
                              text_file=text_file, quiet=quiet)
    return msg._send(world.root, args, world.env(who), NOW)


def test_a_quiet_message_is_filed_and_rings_nothing(world, rung, capsys):
    world.send(world.a, CHAT, 'Ring me.')
    assert len(rung) == 1
    world.inbox(CHAT)
    capsys.readouterr()
    msg.run_send(world.root, world.env(world.a), NOW, CHAT, 'note', None, 'No ring please.', None, True)
    assert len(rung) == 1 and msg.STORED_QUIET.strip() in capsys.readouterr().out  # filed, not rung
    world.inbox(CHAT)
    assert 'No ring please.' in capsys.readouterr().out  # read at the next inbox


def test_a_quiet_message_never_wakes_a_claude_session(world):
    world.send(X, world.a, 'Loud.')
    msg.run_send(world.root, world.env(X), NOW, str(world.a), 'note', None, 'Quiet one.', None, True)
    with _reading(world.folder) as conn:
        loud = [row.id for row in world.rows() if row.body == 'Loud.']
        quiet = [row.id for row in world.rows() if row.body == 'Quiet one.']
        assert msg_unread.unread_ids(conn, [world.a]) == loud and quiet


def test_several_recipients_get_a_row_and_a_ring_each(world, rung):
    sent(world, world.a, [f'{CHAT},{Y}', X, CHAT])  # a comma list and a repeat: CHAT once
    assert sorted(row.to_member for row in world.rows()) == sorted([CHAT, Y, X])
    assert len(rung) == 1  # only CHAT has a thread to ring in this world


def test_one_refused_recipient_stops_none_of_the_others(world, capsys):
    code = sent(world, world.a, [X, 'nobody-here', Y])
    out = capsys.readouterr().out
    assert code == 1 and 'nobody-here' in out
    assert sorted(row.to_member for row in world.rows()) == sorted([X, Y])


def test_standard_input_is_read_once_so_it_takes_one_recipient(world):
    assert refused(sent, world, world.a, [X, Y], text_file='-') == msg.STDIN_ONE


def test_a_loud_resend_of_a_quiet_message_says_the_stored_row_is_quiet(world, capsys):
    msg.run_send(world.root, world.env(world.a), NOW, X, 'note', None, 'Same words.', None, True)
    capsys.readouterr()
    world.send(world.a, X, 'Same words.')
    assert msg.ALREADY_QUIET in capsys.readouterr().out and len(world.rows()) == 1


def test_a_store_error_on_one_recipient_is_reported_and_the_rest_are_sent(world, capsys, monkeypatch):
    real = msg.run_send

    def failing(root, env, now, to, *rest, **more):
        if to == X:
            raise msg.store.StoreBusy(None, 'database is locked')
        return real(root, env, now, to, *rest, **more)
    monkeypatch.setattr(msg, 'run_send', failing)
    code = sent(world, world.a, [X, Y])
    assert code == 1 and X in capsys.readouterr().out
    assert [row.to_member for row in world.rows()] == [Y]
