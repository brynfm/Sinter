"""Tickets that order runs waiting for the test turn: order from file names, presence from OS locks, reservations,
adoption, litter. Real locks through different descriptors in one process; clock and sleep injected."""
import errno
import json
import os
import stat
import sys
import threading
import types
from pathlib import Path

import pytest
import testing_queue
import testing_turn
from testing_queue import (ADOPT_RETRY_S, DELETE_RETRY_S, LITTER_S, POLL_SECONDS, RESERVE_S, RETRY_STEP_S, WAITING,
                           Queue)
from testing_slots import Need

SECOND = 10 ** 9
NOW = 1_800_000_000 * SECOND
WINDOWS = sys.platform == 'win32'
posix_only = pytest.mark.skipif(WINDOWS, reason='POSIX flock and inode semantics')
windows_only = pytest.mark.skipif(not WINDOWS, reason='Windows byte-range lock')
NO_NEED = {'slots': None, 'reserve_bytes': 0, 'record_folder': '', 'units': [], 'urgent': False,
           'ranked': 2, 'settle': None, 'project': ''}  # joined with no need


def queue(where: Path, at: int = NOW, naps: list | None = None) -> Queue:
    """A queue whose clock reads `at`; its sleeps are recorded in `naps`, never slept."""
    return Queue(where, lambda: at, (naps if naps is not None else []).append)


def write_ticket(where: Path, created_ns: int, token: str, body) -> Path:
    """A ticket file as another run left it; body: a dict (written as JSON) or raw text."""
    path = where / WAITING / f'{created_ns:020d}-{token}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body if isinstance(body, str) else json.dumps(body), encoding='utf-8')
    return path


def reservation(where: Path, key='k', touched_ns=NOW - 10 * SECOND, token='ab', created_ns=NOW - 50 * SECOND) -> Path:
    return write_ticket(where, created_ns, token, {'key': key, 'touched_ns': touched_ns, 'expected_s': 30.0})


def close(*tickets) -> None:
    """Frees each held ticket the way a dying process does: its descriptor closes."""
    for ticket in tickets:
        if ticket.fd is not None:
            os.close(ticket.fd)
            ticket.fd = None


def stored(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def test_listing_orders_by_file_name_then_token(tmp_path):
    assert queue(tmp_path).listing() == []  # no folder yet: nobody waits
    write_ticket(tmp_path, NOW + 2, 'aa', {'key': 'late', 'touched_ns': NOW - 9 * SECOND, 'expected_s': 1.0})
    write_ticket(tmp_path, NOW + 1, 'bb', {'key': 'tie-b', 'touched_ns': NOW, 'expected_s': 1.0})
    write_ticket(tmp_path, NOW + 1, 'aa', {'key': 'tie-a', 'touched_ns': NOW + 1, 'expected_s': 1.0})
    (tmp_path / WAITING / 'notes.txt').write_text('x')
    (tmp_path / WAITING / '12-aa.json').write_text('{}')
    listed = queue(tmp_path).listing()
    assert [(ticket.created_ns, ticket.token, ticket.key) for ticket in listed] == [
        (NOW + 1, 'aa', 'tie-a'), (NOW + 1, 'bb', 'tie-b'), (NOW + 2, 'aa', 'late')]


def test_a_second_descriptor_sees_a_present_ticket(tmp_path):
    own = queue(tmp_path).join('k', 30.0)
    seen, = queue(tmp_path).listing()
    assert (seen.created_ns, seen.token, seen.key, seen.fd) == (own.created_ns, own.token, 'k', None)
    assert queue(tmp_path).present(seen) and queue(tmp_path).present(seen)  # a probe frees what it took
    if not WINDOWS:
        assert stat.S_IMODE((tmp_path / WAITING).stat().st_mode) == 0o700
    close(own)


@windows_only
def test_a_present_tickets_json_reads_while_locked(tmp_path):
    own = queue(tmp_path).join('k', 42.0)
    assert stored(own.path) == {'key': 'k', 'touched_ns': NOW, 'expected_s': 42.0, **NO_NEED}
    queue(tmp_path, NOW + SECOND).refresh(own)  # rewritten under the lock
    seen, = queue(tmp_path, NOW + SECOND).listing()
    assert (seen.key, seen.touched_ns, seen.expected_s) == ('k', NOW + SECOND, 42.0)
    close(own)


@posix_only
def test_closing_another_descriptor_does_not_unlock_a_ticket(tmp_path):
    own = queue(tmp_path).join('k', 30.0)
    os.close(os.open(own.path, os.O_RDONLY))
    seen, = queue(tmp_path).listing()
    assert queue(tmp_path).present(seen)
    close(own)


def test_an_owner_that_closed_leaves_an_absent_ticket(tmp_path):
    own = queue(tmp_path).join('k', 30.0)
    close(own)
    seen, = queue(tmp_path).listing()
    assert seen.path == own.path and not queue(tmp_path).present(seen)


def test_an_absent_ticket_blocks_only_for_reserve_s_after_touch(tmp_path):
    reservation(tmp_path, touched_ns=NOW)
    held = queue(tmp_path).join('j', 30.0)
    absent, present = queue(tmp_path).listing()
    waiting = queue(tmp_path)
    assert waiting.blocking(absent, NOW + RESERVE_S * SECOND - 1)
    assert not waiting.blocking(absent, NOW + RESERVE_S * SECOND)
    assert waiting.blocking(present, NOW + 10 * RESERVE_S * SECOND)  # a present one blocks however old its touch
    close(held)


def test_join_adopts_an_absent_ticket_of_the_key_keeping_created_ns(tmp_path):
    first = queue(tmp_path).join('k', 30.0)
    queue(tmp_path).leave(first, keep=True, now=NOW)
    other = queue(tmp_path, NOW + SECOND).join('j', 5.0)
    again = queue(tmp_path, NOW + 2 * SECOND).join('k', 40.0)
    assert (again.created_ns, again.token, again.path) == (first.created_ns, first.token, first.path)
    assert again.fd is not None and other.created_ns > again.created_ns
    assert stored(again.path) == {'key': 'k', 'touched_ns': NOW + 2 * SECOND, 'expected_s': 40.0, **NO_NEED}
    seen, _ = queue(tmp_path, NOW + 2 * SECOND).listing()
    assert queue(tmp_path).present(seen)
    close(again, other)


def test_an_urgent_ticket_joins_before_the_waiting_ones_that_are_not_and_after_the_urgent(tmp_path):
    first, second = reservation(tmp_path, 'plain-1', token='a1', created_ns=NOW - 50 * SECOND), \
        reservation(tmp_path, 'plain-2', token='a2', created_ns=NOW - 40 * SECOND)
    one = queue(tmp_path).join('push-1', 10.0, urgent=True)
    two = queue(tmp_path).join('push-2', 10.0, urgent=True)
    three = queue(tmp_path).join('push-3', 10.0, urgent=True)
    plain = queue(tmp_path).join('later', 10.0)
    try:
        assert [t.key for t in queue(tmp_path).listing()] == ['push-1', 'push-2', 'push-3', 'plain-1', 'plain-2', 'later']
        assert one.urgent and two.urgent and three.urgent and not plain.urgent and first.exists() and second.exists()
    finally:
        close(one, two, three, plain)


def test_join_never_adopts_a_present_ticket(tmp_path):
    naps = []
    first = queue(tmp_path).join('k', 30.0)
    second = queue(tmp_path, naps=naps).join('k', 30.0)
    assert second.path != first.path and second.created_ns == first.created_ns + 1
    assert sum(naps) == pytest.approx(ADOPT_RETRY_S)  # retried over what might have been a reader's probe
    head = queue(tmp_path).head(second)
    assert (head.created_ns, head.token) == (first.created_ns, first.token)
    assert queue(tmp_path).place(second) == (2, 2)
    close(first, second)


def test_adoption_has_one_winner(tmp_path):
    reserved = reservation(tmp_path)
    start, joined = threading.Barrier(2), []

    def join():
        start.wait()
        joined.append(queue(tmp_path).join('k', 30.0))

    threads = [threading.Thread(target=join) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(ticket.path == reserved for ticket in joined) == [False, True]
    close(*joined)


def test_adoption_retries_over_a_readers_brief_lock(tmp_path):
    reserved = reservation(tmp_path)
    reader = os.open(reserved, os.O_RDONLY)
    testing_queue._lock_at(reader)
    naps = []

    def nap(seconds):
        naps.append(seconds)
        if len(naps) == 1:  # the reader's probe ends
            testing_queue._unlock_at(reader)
            os.close(reader)

    own = Queue(tmp_path, lambda: NOW, nap).join('k', 30.0)
    assert own.path == reserved and naps == [RETRY_STEP_S]
    close(own)


def test_new_created_ns_is_after_the_newest_listed_even_when_the_clock_is_behind(tmp_path):
    ahead = NOW + 3600 * SECOND
    write_ticket(tmp_path, ahead, 'ff', {'key': 'j', 'touched_ns': NOW, 'expected_s': 1.0})
    own = queue(tmp_path).join('k', 30.0)
    assert own.created_ns == ahead + 1
    assert [ticket.key for ticket in queue(tmp_path).listing()] == ['j', 'k']
    later = queue(tmp_path, ahead + 5 * SECOND).join('m', 30.0)
    assert later.created_ns == ahead + 5 * SECOND
    close(own, later)


def test_leave_keep_false_deletes_with_a_reader_handle_open_and_failed_delete_leaves_touched_zero(tmp_path,
                                                                                                    monkeypatch):
    own = queue(tmp_path).join('k', 30.0)
    reader = open(own.path, 'rb')
    naps = []

    def nap(seconds):
        naps.append(seconds)
        reader.close()  # the reader lets go: the next delete goes through

    Queue(tmp_path, lambda: NOW, nap).leave(own, keep=False, now=NOW)
    reader.close()
    assert not own.path.exists() and own.fd is None
    assert naps == ([RETRY_STEP_S] if WINDOWS else [])  # POSIX deletes under open handles

    stuck = queue(tmp_path).join('k', 30.0)
    if WINDOWS:
        blocker = open(stuck.path, 'rb')  # open for the whole retry
    else:
        def refuse(path, *args, **kwargs):
            raise PermissionError(13, 'refused', str(path))
        monkeypatch.setattr(os, 'remove', refuse)
    naps = []
    queue(tmp_path, naps=naps).leave(stuck, keep=False, now=NOW)
    if WINDOWS:
        blocker.close()
        assert sum(naps) == pytest.approx(DELETE_RETRY_S)
    seen, = queue(tmp_path).listing()
    assert stuck.path.exists() and stuck.fd is None and seen.touched_ns == 0
    assert not queue(tmp_path).blocking(seen, NOW)


def test_leave_keep_true_leaves_a_reservation(tmp_path):
    own = queue(tmp_path).join('k', 30.0)
    queue(tmp_path).leave(own, keep=True, now=NOW + 7 * SECOND)
    assert own.fd is None and own.touched_ns == NOW + 7 * SECOND
    seen, = queue(tmp_path, NOW + 7 * SECOND).listing()
    assert seen.touched_ns == NOW + 7 * SECOND and not queue(tmp_path).present(seen)
    assert queue(tmp_path).blocking(seen, NOW + 8 * SECOND)


def test_partial_json_keeps_its_place(tmp_path):
    write_ticket(tmp_path, NOW - 3 * SECOND, 'aa', '{"key": "k", "touch')
    write_ticket(tmp_path, NOW - 2 * SECOND, 'bb', '')
    write_ticket(tmp_path, NOW - 1 * SECOND, 'cc', {'key': 'j', 'touched_ns': NOW - SECOND, 'expected_s': 1200.0})
    waiting = queue(tmp_path)
    assert [(ticket.token, ticket.key, ticket.touched_ns) for ticket in waiting.listing()] == [
        ('aa', '', NOW - 3 * SECOND), ('bb', '', NOW - 2 * SECOND), ('cc', 'j', NOW - SECOND)]
    own = waiting.join('m', 30.0)
    assert waiting.head(own).token == 'aa' and waiting.place(own) == (4, 4)
    close(own)


def test_litter_needs_a_successful_try_lock_and_age(tmp_path):
    late = NOW + LITTER_S * SECOND + SECOND
    old = reservation(tmp_path, key='old', touched_ns=NOW, token='aa')
    young = reservation(tmp_path, key='young', touched_ns=late - LITTER_S * SECOND, token='bb')  # not older
    held = queue(tmp_path).join('held', 30.0)  # touched at NOW, as old as `old`, but present
    queue(tmp_path, late).clean(late)
    assert not old.exists() and young.exists() and held.path.exists()
    close(held)


def test_a_future_touched_ns_in_the_json_reads_as_expired(tmp_path):
    far = reservation(tmp_path, key='far', touched_ns=NOW + 3600 * SECOND, token='aa')  # written before a step back
    near = reservation(tmp_path, key='near', touched_ns=NOW + POLL_SECONDS * SECOND, token='bb')
    waiting = queue(tmp_path)
    listed_far, listed_near = waiting.listing()
    assert (listed_far.touched_ns, listed_near.touched_ns) == (0, NOW + POLL_SECONDS * SECOND)
    assert not waiting.blocking(listed_far, NOW) and waiting.blocking(listed_near, NOW)
    waiting.clean(NOW)  # expired and lockable: litter
    assert not far.exists() and near.exists()


def test_a_future_named_unreadable_ticket_reads_as_expired(tmp_path):
    ahead = NOW + 3600 * SECOND  # named after a clock step back; its creator died before writing the JSON
    near = NOW + POLL_SECONDS * SECOND
    empty, fresh = write_ticket(tmp_path, ahead, 'cc', ''), write_ticket(tmp_path, near, 'dd', '')
    waiting = queue(tmp_path)
    young, seen = waiting.listing()
    assert (young.created_ns, young.touched_ns, seen.created_ns, seen.touched_ns) == (near, near, ahead, 0)
    assert not waiting.blocking(seen, NOW) and waiting.blocking(young, NOW)  # the name time, as a stored one
    waiting.clean(NOW)  # expired and lockable: litter, not a block until the clock passes its name
    assert not empty.exists() and fresh.exists()


def test_drop_reservation_never_waits_on_a_present_ticket(tmp_path):
    present = queue(tmp_path).join('k', 30.0)  # another session of the same worktree, waiting
    reserved = reservation(tmp_path, key='k', created_ns=present.created_ns + 1)
    naps = []
    queue(tmp_path, naps=naps).drop_reservation('k')
    assert naps == [] and not reserved.exists() and present.path.exists()
    queue(tmp_path, naps=naps).drop_reservation('k')  # only the present one left: one try, no retry
    assert naps == [] and present.path.exists()
    close(present)


def test_join_deletes_a_litter_ticket_of_its_key_instead_of_adopting_it(tmp_path):
    leftover = write_ticket(tmp_path, NOW - 100 * SECOND, 'aa', {'key': 'k', 'touched_ns': 0, 'expected_s': 30.0})
    waiter = queue(tmp_path, NOW - 50 * SECOND).join('j', 30.0)  # a failed delete left `leftover`; j came after
    naps = []
    again = queue(tmp_path, naps=naps).join('k', 30.0)
    assert again.path != leftover and again.created_ns > waiter.created_ns
    assert not leftover.exists() and naps == []  # nothing left to wait for
    close(waiter, again)


def test_head_and_place_pass_an_expired_absent_ticket(tmp_path):
    reservation(tmp_path, touched_ns=NOW)
    waiting = queue(tmp_path, NOW + RESERVE_S * SECOND)
    own = waiting.join('m', 30.0)
    assert waiting.head(own) is own and waiting.place(own) == (1, 1)
    close(own)


def test_clean_reads_the_touch_again_under_the_lock(tmp_path, monkeypatch):
    late = NOW + LITTER_S * SECOND + SECOND
    old = reservation(tmp_path, touched_ns=NOW)
    real_open_locked = testing_queue._open_locked

    def touched_meanwhile(path, *args):  # an adopter came and left between the listing and this lock
        descriptor = real_open_locked(path, *args)
        path.write_text(json.dumps({'key': 'k', 'touched_ns': late, 'expected_s': 30.0}), encoding='utf-8')
        return descriptor

    monkeypatch.setattr(testing_queue, '_open_locked', touched_meanwhile)
    queue(tmp_path, late).clean(late)
    assert old.exists()


def test_adoption_checks_the_key_again_under_the_lock(tmp_path, monkeypatch):
    reserved = reservation(tmp_path)
    real_open_locked = testing_queue._open_locked

    def rekeyed(path, *args):  # the file now holds another key than the listing read
        descriptor = real_open_locked(path, *args)
        path.write_text(json.dumps({'key': 'other', 'touched_ns': NOW, 'expected_s': 1.0}), encoding='utf-8')
        return descriptor

    monkeypatch.setattr(testing_queue, '_open_locked', rekeyed)
    own = queue(tmp_path).join('k', 30.0)
    assert own.path != reserved and stored(reserved)['key'] == 'other'
    close(own)


def test_unlock_finds_the_lock_wherever_the_position_moved(tmp_path):
    path = tmp_path / 'ticket.json'
    path.write_text('{}', encoding='utf-8')
    descriptor, other = os.open(path, os.O_RDWR), os.open(path, os.O_RDWR)
    testing_queue._lock_at(descriptor)
    os.lseek(descriptor, 0, os.SEEK_SET)  # a JSON write moved the position
    testing_queue._unlock_at(descriptor)
    testing_queue._lock_at(other)  # raises while the first lock stands
    testing_queue._unlock_at(other)
    os.close(other)
    os.close(descriptor)


def test_join_lists_again_after_a_failed_adoption(tmp_path):
    held = queue(tmp_path).join('k', 30.0)
    arrived = []

    def nap(seconds):
        if not arrived:  # another run joins while this one retries the adoption
            arrived.append(queue(tmp_path, NOW + 10 * SECOND).join('j', 30.0))

    own = Queue(tmp_path, lambda: NOW, nap).join('k', 30.0)
    assert own.created_ns > arrived[0].created_ns
    close(held, own, *arrived)


def test_join_adopts_the_oldest_absent_ticket_of_its_key(tmp_path):
    older = reservation(tmp_path, created_ns=NOW - 50 * SECOND, token='cd')
    newer = reservation(tmp_path, created_ns=NOW - 40 * SECOND, token='ab')
    own = queue(tmp_path).join('k', 30.0)
    assert own.path == older and newer.exists()
    close(own)


def test_refresh_leaks_no_descriptor_when_the_lock_fails(tmp_path, monkeypatch):
    own = queue(tmp_path).join('k', 30.0)
    close(own)
    own.path.unlink()
    opened, real_open, real_close = set(), os.open, os.close

    def counted_open(*args, **kwargs):
        descriptor = real_open(*args, **kwargs)
        opened.add(descriptor)
        return descriptor

    def counted_close(descriptor):
        opened.discard(descriptor)
        real_close(descriptor)

    def unlockable(descriptor, path):
        raise OSError(errno.ENOLCK, 'no locks here')

    monkeypatch.setattr(os, 'open', counted_open)
    monkeypatch.setattr(os, 'close', counted_close)
    monkeypatch.setattr(testing_queue, '_locked', unlockable)
    queue(tmp_path, NOW + SECOND).refresh(own)
    monkeypatch.undo()
    leaked = set(opened)
    for descriptor in leaked:
        os.close(descriptor)
    assert not leaked and own.fd is None


def test_a_lock_on_a_file_no_longer_named_is_unlocked_before_close(tmp_path, monkeypatch):
    reserved = reservation(tmp_path)
    unlocked, real_unlock = [], testing_queue._unlock_at

    def recorded_unlock(descriptor):
        unlocked.append(descriptor)
        real_unlock(descriptor)

    monkeypatch.setattr(testing_queue, '_names', lambda descriptor, path: False)
    monkeypatch.setattr(testing_queue, '_unlock_at', recorded_unlock)
    assert testing_queue._open_locked(reserved) is None and len(unlocked) == 1


@windows_only
def test_windows_takes_an_open_handle_as_pinning_the_name(tmp_path, monkeypatch):
    own = queue(tmp_path).join('k', 30.0)
    stats, real_stat = [], os.stat

    def recorded_stat(*args, **kwargs):
        stats.append(args)
        return real_stat(*args, **kwargs)

    monkeypatch.setattr(os, 'stat', recorded_stat)
    pinned = testing_queue._names(own.fd, own.path)
    monkeypatch.undo()
    assert pinned and stats == []
    close(own)


def test_json_too_deep_or_too_large_keeps_its_place(tmp_path):
    write_ticket(tmp_path, NOW - 2 * SECOND, 'aa', '[' * 100_000)
    write_ticket(tmp_path, NOW - 1 * SECOND, 'bb', '{"key": "k", "touched_ns": 1, "expected_s": 1' + '0' * 400 + '}')
    waiting = queue(tmp_path)
    listed = waiting.listing()
    assert [(ticket.token, ticket.touched_ns) for ticket in listed] == [('aa', NOW - 2 * SECOND), ('bb', NOW - SECOND)]
    own = waiting.join('m', 30.0)
    assert waiting.head(own).token == 'aa'
    waiting.clean(NOW)
    assert len(waiting.listing()) == 3
    close(own)


def test_refresh_recreates_with_the_remembered_created_ns(tmp_path):
    own = queue(tmp_path).join('k', 30.0)
    descriptor = own.fd
    queue(tmp_path, NOW + SECOND).refresh(own)
    assert own.fd == descriptor and stored(own.path)['touched_ns'] == NOW + SECOND
    if WINDOWS:  # an open handle keeps a Windows file: the lock was lost first
        close(own)
    own.path.unlink()
    queue(tmp_path, NOW + 2 * SECOND).refresh(own)
    seen, = queue(tmp_path, NOW + 2 * SECOND).listing()
    assert (seen.created_ns, seen.token, seen.key) == (own.created_ns, own.token, 'k')
    assert seen.touched_ns == NOW + 2 * SECOND
    assert own.fd is not None and queue(tmp_path).present(seen)
    close(own)


def test_no_run_deletes_anothers_ticket_but_litter(tmp_path):
    late = NOW + LITTER_S * SECOND + SECOND
    present = queue(tmp_path).join('present', 30.0)
    same_key = queue(tmp_path).join('mine', 30.0)  # another session of the same worktree, waiting
    kept = [present.path, same_key.path, reservation(tmp_path, key='reserved', touched_ns=late - SECOND, token='bb'),
            write_ticket(tmp_path, late - SECOND, 'cc', '{"key"')]
    litter = reservation(tmp_path, key='gone', touched_ns=NOW, token='dd')
    before = {path: path.read_bytes() for path in kept}
    run = queue(tmp_path, late)
    own = run.join('mine', 30.0)
    run.refresh(own)
    run.head(own)
    run.place(own)
    run.leave(own, keep=False, now=late)
    run.drop_reservation('mine')
    run.clean(late)
    assert {path: path.read_bytes() for path in kept if path.exists()} == before
    assert not litter.exists() and not own.path.exists()
    close(present, same_key)


def test_order_gives_head_place_and_count_with_one_probe_per_ticket(tmp_path, monkeypatch):
    stale = NOW - RESERVE_S * SECOND - SECOND  # past the reservation window: only a probe tells present from absent
    reservation(tmp_path, key='lapsed', touched_ns=stale, token='aa', created_ns=NOW - 300 * SECOND)
    waiter = queue(tmp_path, stale).join('waiter', 30.0)  # present, its touch as old
    own = queue(tmp_path).join('own', 30.0)
    probes, real = [], Queue.present
    monkeypatch.setattr(Queue, 'present', lambda self, ticket: (probes.append(ticket.key), real(self, ticket))[1])
    head, place, count = queue(tmp_path).order(own)
    assert (head.token, place, count) == (waiter.token, 2, 2)
    assert sorted(probes) == ['lapsed', 'waiter'], probes  # own is fresh: no probe; the rest once each
    close(waiter, own)


def test_the_longest_wait_against_its_own_length_goes_first(tmp_path):
    def waits(name, minutes, length, **more):
        body = {'key': name, 'touched_ns': NOW, 'expected_s': length, 'slots': 1, 'ranked': 2, **more}
        write_ticket(tmp_path, NOW - minutes * 60 * SECOND, name, body)
    waits('10', 10, 1200.0)      # 1.5
    waits('20', 2, 60.0)         # 3: a short run passes a long one that came long before
    waits('30', 30, 0.0)         # 2.5: no estimate counts as long
    waits('40', 1, 1200.0, urgent=True)
    waits('50', 9, 1200.0, slots=2)   # 1.45: needs two slots, not yet out of patience
    waits('60', 11, 3600.0, slots=2)  # out of it: a short run let by takes one of its slots each time
    own = queue(tmp_path).join('own', 5.0)  # a newcomer is below every run that waits, however short
    ranked = [ticket.token for ticket in queue(tmp_path)._ordered(own, NOW)]
    assert ranked == ['40', '60', '20', '30', '10', '50', own.token]
    assert queue(tmp_path).head(own).token == '40' and queue(tmp_path).place(own) == (7, 7)
    close(own)


def test_a_project_with_a_run_under_way_waits_behind_the_others(tmp_path):
    """Fault: one project's waiting runs take every slot that frees while another project's run waits."""
    slots, turn = tmp_path / 'queue', testing_turn.Turn()
    assert turn.try_take(slots, 'mine', 60.0, Need(1), slots=2) is None
    here = Queue(slots, lambda: NOW)
    for name, minutes, project in (('aa', 20, 'mine'), ('bb', 15, 'mine')):
        write_ticket(slots, NOW - minutes * 60 * SECOND, name, {
            'key': name, 'touched_ns': NOW, 'expected_s': 60.0, 'slots': 1, 'ranked': 2, 'project': project})
    own = here.join('own', 1200.0, Need(1), project='other')
    try:
        assert here.head(own) is own and here.place(own) == (1, 3)
        turn.release()
        assert here.head(own).token == 'aa'  # none of it runs: the longest wait
        assert turn.try_take(slots, 'other', 60.0, Need(1), slots=2) is None
        assert here.head(own).token == 'aa'
    finally:
        turn.release()
        close(own)


def test_beside_an_older_runners_ticket_every_run_goes_by_name(tmp_path):
    """An older runner's order is another, and beside ours it goes by name: with two each run waits for the other."""
    older = {'key': 'old', 'touched_ns': NOW, 'expected_s': 60.0, 'slots': 1}
    write_ticket(tmp_path, NOW - 600 * SECOND, 'aa', {**older, 'key': 'new', 'expected_s': 1200.0, 'ranked': 2})
    late = write_ticket(tmp_path, NOW - 500 * SECOND, 'bb', {**older, 'ranked': True})
    own = queue(tmp_path).join('own', 5.0)
    assert queue(tmp_path).head(own).token == 'aa'
    late.write_text(json.dumps({**older, 'touched_ns': NOW - RESERVE_S * SECOND}), encoding='utf-8')  # it gave up
    write_ticket(tmp_path, NOW - 400 * SECOND, 'cc', {**older, 'ranked': 2})
    assert queue(tmp_path).head(own).token == 'cc'
    close(own)


@posix_only
def test_inode_check_drops_a_replaced_file(tmp_path, monkeypatch):
    reserved = reservation(tmp_path)
    real_lock, replaced = testing_queue._lock_at, []

    def replace_then_lock(descriptor):
        if not replaced:  # another run deletes and remakes the name between this open and this lock
            reserved.unlink()
            reservation(tmp_path)
            replaced.append(True)
        real_lock(descriptor)

    monkeypatch.setattr(testing_queue, '_lock_at', replace_then_lock)
    own = queue(tmp_path).join('k', 30.0)
    assert replaced and own.path == reserved
    assert os.fstat(own.fd).st_ino == os.stat(own.path).st_ino
    close(own)


def need_of(ticket) -> tuple:
    return ticket.slots, ticket.reserve_bytes, ticket.record_folder, ticket.units


def test_a_ticket_keeps_its_need(tmp_path):
    own = queue(tmp_path).join('k', 30.0, Need(2, 5 << 30, 'f', ('a',)))
    seen, = queue(tmp_path).listing()
    assert need_of(seen) == need_of(own) == (2, 5 << 30, 'f', ('a',))
    close(own)


def test_a_refresh_keeps_the_need(tmp_path):
    own = queue(tmp_path).join('k', 30.0, Need(2, 3 << 30, 'f', ('a', 'b')))
    queue(tmp_path, NOW + SECOND).refresh(own)
    queue(tmp_path, NOW + SECOND).leave(own, keep=True, now=NOW + SECOND)
    seen, = queue(tmp_path, NOW + SECOND).listing()
    assert need_of(seen) == (2, 3 << 30, 'f', ('a', 'b'))


def test_an_old_ticket_without_a_need_reads_as_all_slots(tmp_path):
    reservation(tmp_path)
    write_ticket(tmp_path, NOW - 40 * SECOND, 'cd', {'key': 'bad', 'touched_ns': NOW, 'expected_s': 1.0, 'slots': True,
                                                     'reserve_bytes': 'x', 'record_folder': 3, 'units': ['a', 4]})
    old, bad = queue(tmp_path).listing()
    assert need_of(old) == need_of(bad) == (None, 0, '', ())


def test_adopting_without_a_need_keeps_the_stored_one(tmp_path):
    first = queue(tmp_path).join('k', 30.0, Need(2, 4 << 30, 'f', ('a',)))
    queue(tmp_path).leave(first, keep=True, now=NOW)
    again = queue(tmp_path, NOW + SECOND).join('k', 0.0)
    assert again.path == first.path and need_of(again) == (2, 4 << 30, 'f', ('a',))
    seen, = queue(tmp_path, NOW + SECOND).listing()
    assert need_of(seen) == (2, 4 << 30, 'f', ('a',))
    close(again)


def test_restore_puts_the_place_back_as_a_reservation(tmp_path):
    first = queue(tmp_path).join('a', 30.0, Need(1, 2 << 30, 'f', ('u',)))
    second = queue(tmp_path).join('b', 30.0)
    queue(tmp_path).leave(first, keep=False, now=NOW)
    assert not first.path.exists()
    assert queue(tmp_path).restore(first, NOW) is True
    assert first.fd is None and not queue(tmp_path).present(first)
    head, place, count = queue(tmp_path).order(second)
    assert (head.token, place, count) == (first.token, 2, 2)
    assert need_of(head) == (1, 2 << 30, 'f', ('u',)) and head.touched_ns == NOW
    again = queue(tmp_path, NOW + SECOND).join('a', 30.0)
    assert again.path == first.path and again.fd is not None
    close(second, again)


def test_restore_never_overwrites_a_present_file(tmp_path):
    own = queue(tmp_path).join('k', 30.0, Need(2, 1 << 30))
    before = own.path.read_bytes()
    stale = testing_queue.Ticket(created_ns=own.created_ns, token=own.token, key='other', touched_ns=NOW,
                                 expected_s=1.0, path=own.path)
    assert queue(tmp_path, NOW + SECOND).restore(stale, NOW + SECOND) is False
    assert own.path.read_bytes() == before
    close(own)


def test_a_restored_place_is_whole_when_its_name_appears(tmp_path, monkeypatch):
    """An old ticket's file never shows empty under its name: a reader would take the name's time, litter, and a
    clean then deletes the place."""
    old = NOW - 3 * LITTER_S * SECOND
    lost = testing_queue.Ticket(created_ns=old, token='ab', key='k', touched_ns=0, expected_s=1.0,
                                path=tmp_path / WAITING / f'{old:020d}-ab.json', slots=1)
    seen = []

    def look():  # what a run reading or cleaning the queue at this instant finds
        seen.extend((ticket.key, ticket.touched_ns) for ticket in queue(tmp_path).listing())
        queue(tmp_path).clean(NOW)

    real_open, real_rename, real_link = os.open, os.rename, getattr(os, 'link', None)

    def opened(path, flags, *rest):
        descriptor = real_open(path, flags, *rest)
        if Path(path) == lost.path and flags & os.O_EXCL:
            look()
        return descriptor

    def renamed(source, target, *rest):
        real_rename(source, target, *rest)
        if Path(target) == lost.path:
            look()

    def linked(source, target, *rest):
        real_link(source, target, *rest)
        if Path(target) == lost.path:
            look()

    monkeypatch.setattr(testing_queue.os, 'open', opened)
    monkeypatch.setattr(testing_queue.os, 'rename', renamed)
    if real_link is not None:
        monkeypatch.setattr(testing_queue.os, 'link', linked)
    assert queue(tmp_path).restore(lost, NOW) is True
    monkeypatch.undo()
    assert seen and all(found == ('k', NOW) for found in seen)
    assert [ticket.key for ticket in queue(tmp_path).listing()] == ['k']


def test_the_posix_naming_links_whole_and_never_replaces(tmp_path, monkeypatch):
    """POSIX names a restored place by a hard link (rename there replaces a file). NTFS links too: the branch runs on
    Windows."""
    monkeypatch.setattr(testing_queue, 'sys', types.SimpleNamespace(platform='linux'))  # _name_once's branch only
    lost = testing_queue.Ticket(created_ns=NOW - SECOND, token='ab', key='k', touched_ns=0, expected_s=1.0,
                                path=tmp_path / WAITING / f'{NOW - SECOND:020d}-ab.json', slots=1)
    assert queue(tmp_path).restore(lost, NOW) is True
    whole = lost.path.read_bytes()
    assert [path.name for path in lost.path.parent.iterdir()] == [lost.path.name]  # the spare name went
    spare = tmp_path / 'other.new'
    spare.write_bytes(b'{"key": "x"}')
    with pytest.raises(FileExistsError):
        testing_queue._name_once(spare, lost.path)
    assert lost.path.read_bytes() == whole
    monkeypatch.undo()
    [seen] = queue(tmp_path).listing()
    assert (seen.key, seen.touched_ns, seen.slots) == ('k', NOW, 1)


def test_restore_rewrites_its_own_leftover_that_blocks_nobody(tmp_path):
    """A leave whose delete was refused leaves the file touched 0: the same key may stand there again."""
    left = write_ticket(tmp_path, NOW - 50 * SECOND, 'ab', {'key': 'k', 'touched_ns': 0, 'expected_s': 1.0})
    lost = testing_queue.Ticket(created_ns=NOW - 50 * SECOND, token='ab', key='k', touched_ns=0, expected_s=1.0,
                                path=left, slots=2, units=('u',))
    assert queue(tmp_path).restore(lost, NOW) is True
    seen, = queue(tmp_path).listing()
    assert (seen.key, seen.touched_ns, seen.slots, seen.units) == ('k', NOW, 2, ('u',))
    other = write_ticket(tmp_path, NOW - 40 * SECOND, 'cd', {'key': 'x', 'touched_ns': 0, 'expected_s': 1.0})
    before = other.read_bytes()
    stranger = testing_queue.Ticket(created_ns=NOW - 40 * SECOND, token='cd', key='k', touched_ns=0, expected_s=1.0,
                                    path=other)
    assert queue(tmp_path).restore(stranger, NOW) is False
    assert other.read_bytes() == before


def test_a_ticket_too_large_to_read_keeps_its_key_and_needs_every_slot(tmp_path):
    units = tuple(f'unit-{index:06d}' for index in range(8000))  # well past READ_LIMIT as JSON
    whole = queue(tmp_path).join('whole', 30.0, Need(None, 0, 'f', units))
    some = queue(tmp_path).join('some', 30.0, Need(2, 1 << 30, 'f', units))
    first, second = queue(tmp_path).listing()
    assert (first.key, first.slots, first.units) == ('whole', None, ())
    assert (second.key, second.slots, second.units) == ('some', None, ())
    close(whole, some)
