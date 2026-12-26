"""A message is sent, read, done; a Codex chat at work on what it read is rung again only when it is
done with it, and never left unrung for good. The seams: send, inbox, done, sent and fire_due."""
from datetime import timedelta

import pytest

import sessions_msg_done as msg_done
import sessions_msg_ring as ring
import sessions_msg_ring_due as ring_due
import sessions_msg_send as msg
import sessions_msg_task as msg_task
from sessions_files import _writing
from test_msg_ring import CHAT, fire, rung  # noqa: F401 -- rung: the fixture
from test_msg_send import NOW, refused, world, X  # noqa: F401 -- world: the fixture


@pytest.fixture
def at(world, rung):  # noqa: F811
    """fire_due at NOW + `minutes`, a ticker running: how many times the chat was rung so far."""
    def fired(minutes):
        now = NOW + timedelta(minutes=minutes)
        ring_due.touch_ticker(world.folder, now)
        fire(world, now)
        return len(rung)
    return fired


def later(minutes):
    return NOW + timedelta(minutes=minutes)


def ask(world, text='Does the parser take tabs?', kind='question', is_task=False):  # noqa: F811
    """A question to CHAT, read by it at once: its id."""
    ring_due.touch_ticker(world.folder, NOW)
    world.send(world.a, CHAT, text, kind=kind)
    number = world.rows()[-1].id
    if is_task:
        with _writing(world.folder) as conn:
            msg_task.mark(conn, world.rows()[-1].created_at, str(world.a), number)
    world.inbox(CHAT)
    return number


def done(world, who, *ids, now):  # noqa: F811
    return msg_done.run_done(world.root, world.env(who), now, ids)


@pytest.mark.parametrize('by_reply', [False, True])
def test_the_next_ring_waits_for_done_or_an_answer(world, rung, at, capsys, by_reply):  # noqa: F811
    number = ask(world)
    assert msg_done.FINISHED_ONE.format(id=number) in capsys.readouterr().out
    world.send(world.b, CHAT, 'Another thing.', now=later(1))
    assert ring_due.AT_WORK.format(id=number, earliest='10:02', latest='10:47') in capsys.readouterr().out
    assert at(5) == 0
    if by_reply:
        world.send(CHAT, world.a, 'It does.', kind='reply', reply_to=f'm{number}', now=later(6))
    else:
        done(world, CHAT, f'm{number}', now=later(6))
        assert capsys.readouterr().out.splitlines() == [f'Done: m{number}.', '1 unread: msg inbox']
    assert at(6.5) == 0  # it may be reading the other one in the same turn
    assert at(7) == 1 and at(9) == 1
    world.sent(world.a, now=later(10))
    assert (', answered by m' if by_reply else f', done {ring._stamp(later(6))}') in capsys.readouterr().out


@pytest.mark.parametrize('is_task, minutes', [(False, 15), (True, 45)])
def test_a_chat_that_never_says_done_is_rung_all_the_same(world, rung, at, is_task, minutes):  # noqa: F811
    ask(world, is_task=is_task)
    world.send(world.b, CHAT, 'Another thing.', now=later(1))
    assert at(minutes - 1) == 0 and at(minutes) == 1 and at(minutes + 2) == 1


def test_an_answer_the_chat_asked_for_is_not_held(world, rung, at, capsys):  # noqa: F811
    ask(world, is_task=True)
    world.send(CHAT, world.a, 'Tabs or spaces?', kind='question', now=later(1))
    asked = world.rows()[-1].id
    world.send(world.a, CHAT, 'Spaces.', kind='reply', reply_to=f'm{asked}', now=later(2))
    assert 'at work' not in capsys.readouterr().out and at(3.1) == 1


def test_without_a_ticker_nothing_is_held(world, rung, at):  # noqa: F811 -- nothing would fire it later
    ask(world, is_task=True)
    world.send(world.b, CHAT, 'Another thing.', now=later(1))
    assert at(3) == 0
    fire(world, later(12))
    assert len(rung) == 1


def test_a_held_ring_is_not_spent_on_a_quiet_message(world, rung, at):  # noqa: F811
    number = ask(world)
    world.send(world.b, CHAT, 'Another thing.', now=later(1))
    done(world, CHAT, f'm{number}', now=later(3))
    world.inbox(CHAT, now=later(3))
    msg.run_send(world.root, world.env(world.a), later(3.5), str(CHAT), 'note', None, 'No hurry.', None, quiet=True)
    assert at(6) == 0


def test_a_read_that_left_messages_behind_is_rung_for_them_after_the_work(world, rung, at):  # noqa: F811
    ring_due.touch_ticker(world.folder, NOW)
    for number in range(msg.INBOX_SHOWN_MAX + 1):
        world.send(world.a, CHAT, f'Message {number}', kind='question' if number == 0 else 'note')
    world.inbox(CHAT, now=later(0.5))
    assert at(2) == 0
    done(world, CHAT, now=later(3))
    assert at(4) == 1


def test_the_coordinators_seat_is_rung_whatever_it_works_on(world, rung, at):  # noqa: F811
    ask(world)
    world.seat('coordinator', CHAT)
    world.send(world.b, CHAT, 'May I go on?', kind='question', now=later(1))
    assert at(2.1) == 1


def test_a_ring_held_as_the_ticks_stopped_goes_out_with_the_first_one_after(world, rung, at):  # noqa: F811
    ask(world, is_task=True)
    world.send(world.b, CHAT, 'Before the night.', now=later(1))
    assert at(3) == 0
    assert at(8 * 60) == 1 and at(8 * 60 + 2) == 1


def test_done_is_the_readers_word_and_frees_no_place(world, rung, capsys):  # noqa: F811
    world.send(world.a, CHAT, 'For the chat alone.', kind='question')
    number = world.rows()[-1].id
    assert refused(done, world, X, f'm{number}', now=NOW) == msg.NO_MESSAGE.format(id=number)
    assert refused(done, world, CHAT, f'm{number}', now=NOW) == msg_done.NOT_READ.format(id=number)
    task = ask(world, 'Fix the parser.', is_task=True)
    capsys.readouterr()
    done(world, CHAT, now=later(1))
    assert capsys.readouterr().out.splitlines() == [f'Done: m{number}.', msg_done.TASKS_LEFT.format(ids=f'm{task}')]
    done(world, CHAT, f'm{task}', now=later(2))
    assert msg_done.TASK_STAYS.format(id=task) in capsys.readouterr().out
    with _writing(world.folder) as conn:
        assert [number for number, _ in msg_task.open_tasks(conn, later(3))[CHAT].tasks] == [task]
    done(world, CHAT, f'm{task}', now=later(3))
    assert msg_done.WAS_DONE.format(id=task) in capsys.readouterr().out
