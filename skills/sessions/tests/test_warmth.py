"""Warm and cold (spec 2026-10-17 D1, D2): a session whose last model request is older than the prompt cache lives
costs its whole context to wake. Its last request is read from its transcript's tail; the listing and the board say
`cold`."""
import json
import os
from datetime import timedelta

import pytest

import sessions
import sessions_transcript
from helpers import (seen_all, NOW, SID_A, SID_B, SID_C, SID_D, START, alive, coordinated, coordinator_file, crew, directory, jsonl,
                     listing, me, message, model_request, put_file, title, wait_on, write_record, write_transcript)
from sessions import State

MIN = timedelta(minutes=1)


def ago(minutes):
    return NOW - minutes * MIN


def warm(cold, idle, context):
    """The warmth expected of a last request `idle` minutes ago (None: not known)."""
    return sessions.Warmth(cold, idle, context, None if idle is None else ago(idle))


def tail_of(tmp_path, *rows, raw=b''):
    path = tmp_path / 'transcript.jsonl'
    path.write_bytes(raw + jsonl(*rows))
    return path


# -- the transcript's last request ---------------------------------------------------------------------------------

def test_the_newest_request_in_the_tail_gives_its_time_and_its_whole_prompt(tmp_path):
    path = tail_of(tmp_path, title(SID_A, 'guns'), model_request(ago(300), 200_000), model_request(ago(95), 130_000),
                   {'type': 'user', 'message': {'role': 'user', 'content': 'next'}})
    at, context = sessions.read_last_request(path)
    assert at == ago(95) and context == 130_000  # input 3 + cache write 500 + cache read 129_497


def test_a_prompt_is_input_plus_cache_read_plus_cache_write(tmp_path):
    row = model_request(ago(10))
    row['message']['usage'] = {'input_tokens': 7, 'cache_read_input_tokens': 40_000, 'cache_creation_input_tokens': 9_000,
                               'output_tokens': 2_000_000}
    assert sessions.read_last_request(tail_of(tmp_path, row)) == (ago(10), 49_007)


def test_a_row_is_found_whatever_its_spacing_and_key_order(tmp_path):
    row = model_request(ago(10), 70_000)
    path = tmp_path / 'spaced.jsonl'
    path.write_bytes((json.dumps(row) + '\n').encode('utf-8'))  # ", " and ": " between the parts
    assert sessions.read_last_request(path) == (ago(10), 70_000)
    shuffled = {'message': row['message'], 'timestamp': row['timestamp'], 'type': 'assistant'}
    assert sessions.read_last_request(tail_of(tmp_path, shuffled)) == (ago(10), 70_000)


def test_a_transcript_with_no_request_gives_none(tmp_path):
    assert sessions.read_last_request(tail_of(tmp_path, title(SID_A, 'guns'), message('hello'))) is None
    assert sessions.read_last_request(tail_of(tmp_path)) is None
    assert sessions.read_last_request(tail_of(tmp_path, raw=b'not json at all\n{"type":"assistant","message":{"usage"')) is None


def test_an_unreadable_transcript_raises_os_error(tmp_path):
    with pytest.raises(OSError):
        sessions.read_last_request(tmp_path / 'missing.jsonl')
    with pytest.raises(OSError):
        sessions.read_last_request(tmp_path)  # a folder


@pytest.mark.parametrize('flaw', [
    {'isSidechain': True},  # a subagent's request warms its own prompt, not the session's
    {'isApiErrorMessage': True},  # an API error's row is no request
    {'message': {'model': '<synthetic>'}},  # nor is any row the client made up
    {'type': 'user'},
])
def test_rows_that_are_no_request_of_the_session_are_passed_over(tmp_path, flaw):
    newer = model_request(ago(5), 300_000)
    for key, value in flaw.items():
        if isinstance(value, dict):
            newer[key].update(value)
        else:
            newer[key] = value
    assert sessions.read_last_request(tail_of(tmp_path, model_request(ago(90), 120_000), newer)) == (ago(90), 120_000)


def test_a_row_that_carried_no_tokens_is_no_request(tmp_path):
    assert sessions.read_last_request(tail_of(tmp_path, model_request(ago(90), 120_000), model_request(ago(2), 0))) == (
        ago(90), 120_000)
    junk = model_request(ago(2), 5_000)
    junk['message']['usage'] = {'input_tokens': True, 'cache_read_input_tokens': 'many', 'cache_creation_input_tokens': -4}
    assert sessions.read_last_request(tail_of(tmp_path, model_request(ago(90), 120_000), junk)) == (ago(90), 120_000)
    del junk['message']['usage']
    assert sessions.read_last_request(tail_of(tmp_path, model_request(ago(90), 120_000), junk)) == (ago(90), 120_000)


def test_a_garbled_line_among_the_requests_is_skipped(tmp_path):
    path = tail_of(tmp_path, model_request(ago(90), 120_000))
    path.write_bytes(path.read_bytes() + b'{"type":"assistant","message":{"usage":\n')
    assert sessions.read_last_request(path) == (ago(90), 120_000)


def test_a_newest_request_with_no_readable_time_gives_none_not_an_older_one(tmp_path):
    bad = model_request(ago(1), 80_000)
    bad['timestamp'] = 'yesterday'
    assert sessions.read_last_request(tail_of(tmp_path, model_request(ago(300), 80_000), bad)) is None


def block(at, response, context=120_000, **row):
    """One content block's row of a response: the rows of one response share message.id, each stamped as its block
    was written, so the last one is stamped when the response ended."""
    found = model_request(at, context, **row)
    found['message']['id'] = response
    return found


def test_a_responses_time_is_its_earliest_row_for_the_cache_counts_from_the_request(tmp_path):
    # Review M4: a response streamed for 7 minutes; its last row is stamped at its end, the request began 7 earlier.
    path = tail_of(tmp_path, block(ago(62), 'msg_1'), block(ago(55), 'msg_1'))
    assert sessions.read_last_request(path) == (ago(62), 120_000)
    assert sessions.session_warmth(record(), path, NOW) == warm(True, 62, 120_000)
    # 50 minutes after its last row is 57 after the request: cold, where the last row alone said warm
    late = tail_of(tmp_path, block(ago(57), 'msg_1'), block(ago(50), 'msg_1'))
    assert sessions.session_warmth(record(), late, NOW) == warm(True, 57, 120_000)
    # three blocks, rows between that are no request, an unreadable stamp, and the newest row's prompt
    odd = block(ago(58), 'msg_1')
    odd['timestamp'] = 'yesterday'
    many = tail_of(tmp_path, block(ago(60), 'msg_1', 100_000), {'type': 'progress', 'data': {}}, odd,
                   {'type': 'user', 'message': {'role': 'user', 'content': 'usage'}}, block(ago(52), 'msg_1', 130_000))
    assert sessions.read_last_request(many) == (ago(60), 130_000)


def test_only_the_newest_responses_rows_count_and_a_row_with_no_id_stands_alone(tmp_path):
    other = tail_of(tmp_path, block(ago(200), 'msg_1'), block(ago(190), 'msg_1'), block(ago(40), 'msg_2'), block(ago(35), 'msg_2'))
    assert sessions.read_last_request(other) == (ago(40), 120_000)
    nameless = tail_of(tmp_path, model_request(ago(62)), model_request(ago(55)))
    assert sessions.read_last_request(nameless) == (ago(55), 120_000)
    mixed = tail_of(tmp_path, block(ago(62), 'msg_1'), model_request(ago(55)))  # the newest has no id: it alone
    assert sessions.read_last_request(mixed) == (ago(55), 120_000)
    empty = block(ago(55), '')
    assert sessions.read_last_request(tail_of(tmp_path, block(ago(62), ''), empty)) == (ago(55), 120_000)


def test_a_request_behind_a_huge_tool_result_is_found_and_none_within_reach_is_said(tmp_path, monkeypatch):
    old = model_request(ago(300), 90_000)
    filler = {'type': 'user', 'message': {'role': 'user', 'content': 'x' * 1000}}
    path = tail_of(tmp_path, old, *[filler] * 300)  # ~300 KB after the request
    assert path.stat().st_size > sessions.TRANSCRIPT_TAIL
    assert sessions.read_last_request(path) == (ago(300), 90_000)
    near = tail_of(tmp_path, old, *[filler] * 200)
    assert sessions.read_last_request(near) == (ago(300), 90_000)
    cut = model_request(ago(30), 90_000)
    cut['message']['content'] = [{'type': 'text', 'text': 'y' * 300_000}]  # a request line longer than the tail
    assert sessions.read_last_request(tail_of(tmp_path, old, cut, filler)) == (ago(30), 90_000)  # never the older one
    monkeypatch.setattr(sessions_transcript, 'TRANSCRIPT_REACH', (1000, 200_000))
    for rows in ((old, *[filler] * 300), (cut, filler)):
        with pytest.raises(sessions.RequestNotInTail):  # not "none": a request may lie further back
            sessions.read_last_request(tail_of(tmp_path, *rows))


# -- warm or cold ------------------------------------------------------------------------------------------------

def cold(state='idle', minutes=120, context=100_000):
    at = None if minutes is None else ago(minutes)
    return sessions.warmth(state, at, context, NOW)


def test_a_request_older_than_fifty_five_minutes_is_cold_and_a_newer_one_warm():
    assert cold(minutes=54) == (False, 54)
    assert cold(minutes=55) == (True, 55)
    assert cold(minutes=56) == (True, 56)
    assert sessions.warmth('idle', NOW - timedelta(minutes=54, seconds=59), 100_000, NOW) == (False, 54)


def test_a_small_prompt_is_cheap_to_write_and_counts_as_warm():
    assert cold(context=49_999) == (False, 120)
    assert cold(context=50_000) == (True, 120)
    assert cold(context=0) == (False, 120)


def test_a_session_at_work_or_at_a_prompt_is_warm_whatever_its_last_request():
    assert cold('busy') == (False, 120)
    assert cold('waiting') == (False, 120)
    assert cold('idle') == (True, 120)


def test_only_an_idle_record_can_be_cold_a_state_not_known_is_warm():
    assert cold('unknown') == (False, 120)
    assert cold('starting') == (False, 120)


def test_no_known_request_is_warm_and_an_unknown_prompt_is_not_cheap():
    assert sessions.warmth('idle', None, None, NOW) == (False, None)
    assert sessions.warmth('idle', ago(120), None, NOW) == (True, 120)


def test_a_request_stamped_after_now_is_no_idle_time():
    assert sessions.warmth('idle', NOW + 5 * MIN, 100_000, NOW) == (False, 0)


# -- a session's warmth from its record and transcript ---------------------------------------------------------------

def record(**over):
    fields = dict(pid=100, session_id=SID_A, address='guns-64', status='idle', waiting_for=None, cwd='', kind='interactive',
                  proc_start=None, status_updated_at=ago(120), started_at=ago(600))
    fields.update(over)
    return sessions.Record(**fields)


def test_a_sessions_warmth_comes_from_its_transcripts_last_request(tmp_path):
    path = tail_of(tmp_path, model_request(ago(90), 130_000))
    assert sessions.session_warmth(record(), path, NOW) == warm(True, 90, 130_000)
    assert sessions.session_warmth(record(status='busy'), path, NOW) == warm(False, 90, 130_000)
    fresh = tail_of(tmp_path, model_request(ago(20), 130_000))
    assert sessions.session_warmth(record(), fresh, NOW) == warm(False, 20, 130_000)


def test_no_transcript_or_no_request_in_it_is_warm(tmp_path):
    assert sessions.session_warmth(record(), None, NOW) == warm(False, None, None)
    empty = tail_of(tmp_path, title(SID_A, 'guns'))
    assert sessions.session_warmth(record(), empty, NOW) == warm(False, None, None)


def test_an_unreadable_transcript_falls_back_to_the_records_last_state_change(tmp_path):
    unreadable = tmp_path  # a folder: reading it raises OSError
    got = sessions.session_warmth(record(status_updated_at=ago(120)), unreadable, NOW)
    assert got == warm(True, 120, None)
    assert sessions.session_warmth(record(status_updated_at=ago(30)), unreadable, NOW) == warm(False, 30, None)
    assert sessions.session_warmth(record(status='busy'), unreadable, NOW) == warm(False, 120, None)


def test_a_long_tail_without_a_request_falls_back_too_for_the_last_request_lies_further_back(tmp_path, monkeypatch):
    # A huge tool result after the last request: a tail with no request is no new conversation (review M3).
    monkeypatch.setattr(sessions_transcript, 'TRANSCRIPT_REACH', (sessions.TRANSCRIPT_TAIL,))
    filler = {'type': 'user', 'message': {'role': 'user', 'content': 'x' * 1000}}
    long = tail_of(tmp_path, model_request(ago(300), 90_000), *[filler] * 300)
    assert long.stat().st_size > sessions.TRANSCRIPT_TAIL
    got = sessions.session_warmth(record(status_updated_at=ago(120)), long, NOW)
    assert got == warm(True, 120, None)
    assert sessions.session_warmth(record(status_updated_at=ago(30)), long, NOW) == warm(False, 30, None)
    assert sessions.session_warmth(record(status='busy'), long, NOW) == warm(False, 120, None)
    started = ago(120)
    near = record(started_at=started, status_updated_at=started + timedelta(seconds=sessions.START_SETTLE_SECONDS))
    assert sessions.session_warmth(near, long, NOW) == warm(False, None, None)
    short = tail_of(tmp_path, model_request(ago(300), 90_000), *[filler] * 10)  # whole in the tail: read as before
    assert sessions.session_warmth(record(), short, NOW) == warm(True, 300, 90_000)
    assert sessions.session_warmth(record(), tail_of(tmp_path, *[filler] * 10), NOW) == warm(False, None, None)


def test_the_fallback_ignores_a_state_set_as_the_session_started_and_a_missing_one(tmp_path):
    started = ago(120)
    near = record(started_at=started, status_updated_at=started + timedelta(seconds=sessions.START_SETTLE_SECONDS))
    assert sessions.session_warmth(near, tmp_path, NOW) == warm(False, None, None)
    past = record(started_at=started, status_updated_at=started + timedelta(seconds=sessions.START_SETTLE_SECONDS + 1))
    assert sessions.session_warmth(past, tmp_path, NOW).cold is True
    assert sessions.session_warmth(record(status_updated_at=None), tmp_path, NOW) == warm(False, None, None)
    assert sessions.session_warmth(record(started_at=None), tmp_path, NOW).cold is True


def test_the_constants_are_the_specs():
    assert (sessions.WARM_MINUTES, sessions.CHEAP_CONTEXT, sessions.TRANSCRIPT_TAIL) == (55, 50_000, 256 * 1024)


# -- seeing it: the listing and the board --------------------------------------------------------------------------

NOW_MS = 1791316800000  # NOW, in milliseconds


def three_sessions(root):
    """guns idle 90 min since its last request on a big prompt (cold), ships 20 min (warm), terrain busy on a request
    five hours old (warm: its turn runs)."""
    crew(root, statuses=('idle', 'idle', 'busy'))
    for sid, name, minutes in ((SID_A, 'guns', 90), (SID_B, 'ships', 20), (SID_C, 'terrain', 300)):
        write_transcript(root, sid, jsonl(title(sid, name), model_request(ago(minutes), 150_000, sid)))
    write_record(root, 100, SID_A, statusUpdatedAt=NOW_MS - 90 * 60_000)


def line_of(text, name):
    return next(line for line in text.splitlines() if line.lstrip().startswith(name))


def test_the_listing_marks_a_cold_session_and_leaves_a_warm_one_and_a_busy_one_alone(tmp_path):
    three_sessions(tmp_path)
    out = listing(tmp_path)
    assert ' idle, cold ' in line_of(out, 'guns')
    assert 'cold' not in line_of(out, 'ships') and 'cold' not in line_of(out, 'terrain')


def test_an_unverified_cold_session_keeps_both_marks(tmp_path):
    three_sessions(tmp_path)
    assert ' idle, unverified, cold ' in line_of(listing(tmp_path, states={100: State.UNVERIFIED}), 'guns')


def test_a_row_carries_its_warmth(tmp_path):
    three_sessions(tmp_path)
    rows = {row.name: row for row in directory(tmp_path).running}
    assert rows['guns'].warmth == warm(True, 90, 150_000)
    assert rows['ships'].warmth == warm(False, 20, 150_000)
    assert rows['terrain'].warmth == warm(False, 300, 150_000)


def board_for(root, sid=SID_C, pid=102, as_json=False):
    env = me(root, sid=sid, pid=pid)
    caller = sessions.find_caller(root, env)
    built = sessions.build_directory(root, env, NOW, alive, caller=caller)
    files = sessions.load_session_files(caller.root)
    if as_json:
        return sessions.board_data(root, caller, built, files, NOW, alive)
    return sessions.format_board(root, caller, built, files, NOW, alive)


def clock(moment):
    return moment.astimezone().strftime('%H:%M')


def test_the_text_board_puts_cold_or_warm_until_and_the_context_beside_the_idle_time(tmp_path):
    # j290: the coordinator wakes a warm session before its cache lapses, and weighs how big a wake is
    seen_all(tmp_path)  # j209: idle, not unseen
    three_sessions(tmp_path)
    out = board_for(tmp_path, sid=SID_B, pid=101)
    assert 'guns (idle for 1 h, cold, 150k context; no status)' in out
    assert f'ships (idle, warm to {clock(ago(20) + sessions.WARM_MINUTES * MIN)}, 150k context; no status)' in out
    assert 'terrain (busy, 150k context; no status)' in out  # a running turn keeps it warm


def test_a_small_context_past_its_warm_time_shows_no_warm_time_for_a_wake_is_cheap(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path, statuses=('idle', 'idle', 'busy'))
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), model_request(ago(90), 30_000, SID_A)))
    assert 'guns (idle, 30k context; no status)' in board_for(tmp_path, sid=SID_B, pid=101)


def test_a_session_with_no_known_request_shows_neither(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path, statuses=('idle', 'idle', 'busy'))
    assert 'guns (idle; no status)' in board_for(tmp_path, sid=SID_B, pid=101)


def test_the_json_board_says_per_session_whether_it_is_cold(tmp_path):
    three_sessions(tmp_path)
    data = board_for(tmp_path, as_json=True)
    assert {row['name']: row['cold'] for row in data['sessions']} == {'guns': True, 'ships': False, 'terrain': False}


def test_the_json_board_gives_each_session_its_warm_until_and_context(tmp_path):
    # warmUntil = last request + WARM_MINUTES, past or not (the mod compares it with now); none while busy
    three_sessions(tmp_path)
    rows = {row['name']: row for row in board_for(tmp_path, as_json=True)['sessions']}
    assert rows['guns']['warmUntil'] == sessions._stamp(ago(90) + sessions.WARM_MINUTES * MIN)
    assert rows['ships']['warmUntil'] == sessions._stamp(ago(20) + sessions.WARM_MINUTES * MIN)
    assert rows['terrain']['warmUntil'] is None
    assert {name: row['context'] for name, row in rows.items()} == {'guns': 150_000, 'ships': 150_000,
                                                                     'terrain': 150_000}


def test_a_turn_with_no_step_for_an_hour_says_since_when_unless_an_agent_works(tmp_path):
    three_sessions(tmp_path)

    def terrain(turn_began, asked=None):
        write_record(tmp_path, 102, SID_C, status='busy', statusUpdatedAt=NOW_MS - turn_began * 60_000)
        if asked is not None:
            write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'terrain'), model_request(ago(asked), 150_000, SID_C)))
        rows = board_for(tmp_path, as_json=True)['sessions']
        assert not any('quietSince' in row for row in rows if row['name'] != 'terrain')  # idle: never
        return next(row for row in rows if row['name'] == 'terrain').get('quietSince')
    assert terrain(turn_began=2, asked=300) is None  # it began just now, after a long rest
    assert terrain(turn_began=300, asked=59) is None
    assert terrain(turn_began=300, asked=61) == sessions._stamp(ago(61))
    assert terrain(turn_began=90, asked=300) == sessions._stamp(ago(90))  # its first answer never came
    assert 'terrain (busy, no step for 1 h, 150k context' in board_for(tmp_path, sid=SID_B, pid=101)
    # no request to be found, in a new conversation or behind a large result: the transcript's last write stands for it
    for large in (b'', b'{"x": "' + b'y' * 300_000 + b'"}\n'):
        path = write_transcript(tmp_path, SID_C, jsonl(title(SID_C, 'terrain')) + large)
        for wrote, said in ((59, None), (61, sessions._stamp(ago(61)))):
            os.utime(path, (ago(wrote).timestamp(),) * 2)
            assert terrain(turn_began=300) == said
    # an agent of its own at work, then its end an hour ago
    for running, counted, said in ((1, 70, None), (0, 59, None), (0, 61, sessions._stamp(ago(61)))):
        assert sessions.run_agents(tmp_path, me(tmp_path, sid=SID_C, pid=102), ago(counted), running) == 0
        assert terrain(turn_began=300) == said
        assert ('no step' in board_for(tmp_path, sid=SID_B, pid=101)) == (said is not None)


def test_the_json_board_gives_none_for_a_session_with_no_known_request(tmp_path):
    crew(tmp_path, statuses=('idle', 'idle', 'busy'))
    guns = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'guns')
    assert (guns['warmUntil'], guns['context']) == (None, None)


def test_a_context_under_cheap_context_has_no_warm_deadline_for_a_wake_is_cheap_whenever(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path, statuses=('idle', 'idle', 'busy'))
    small = sessions.CHEAP_CONTEXT - 1
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), model_request(ago(20), small, SID_A)))
    guns = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'guns')
    assert (guns['warmUntil'], guns['context']) == (None, small)
    assert f'guns (idle, {round(small / 1000)}k context; no status)' in board_for(tmp_path, sid=SID_B, pid=101)


# -- no /clear advice (the user 2026-10-20, j387): each /clear leaves a conversation to archive by hand, so the board
# recommends none, however big and cold a session; a clear that happens anyway is still followed (test_after_clear.py)

def test_a_big_cold_session_with_nothing_open_is_never_marked_worth_a_clear(tmp_path):
    seen_all(tmp_path)  # j209: idle, not unseen
    crew(tmp_path, statuses=('idle', 'idle', 'busy'))
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns'), model_request(ago(90), 400_000, SID_A)))
    write_record(tmp_path, 100, SID_A, statusUpdatedAt=NOW_MS - 90 * 60_000)
    out = board_for(tmp_path, sid=SID_B, pid=101)
    assert 'guns (idle for 1 h, cold, 400k context; no status)' in out
    assert '/clear' not in out
    rows = {row['name']: row for row in board_for(tmp_path, as_json=True)['sessions']}
    assert not any('worthClear' in row for row in rows.values())
    assert not hasattr(sessions, 'CLEAR_CONTEXT')


def test_warm_until_is_the_last_request_plus_warm_minutes():
    assert warm(False, 20, 150_000).warm_until == ago(20) + sessions.WARM_MINUTES * MIN
    assert warm(False, None, None).warm_until is None


def test_what_a_session_waits_on_carries_that_sessions_id_and_whether_it_is_cold(tmp_path):
    three_sessions(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='fit the craft guns'))
    ships = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert ships['waitsOn'] == {'name': 'guns', 'job': 'fit the craft guns', 'since': '2026-10-06T19:00:00Z',
                                'id': SID_A, 'cold': True}
    put_file(tmp_path, SID_A, 'Weapons.', waiting=wait_on(SID_B, 'ships', job='a hull'))
    guns = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'guns')
    assert (guns['waitsOn']['id'], guns['waitsOn']['cold']) == (SID_B, False)  # ships is warm


def test_a_wait_on_a_session_that_ran_clear_names_its_id_now(tmp_path):
    three_sessions(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_D, 'guns', job='fit the craft guns'))
    put_file(tmp_path, SID_A, 'Weapons.', formerIds=[SID_D])  # guns was conversation D before its /clear
    ships = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert (ships['waitsOn']['id'], ships['waitsOn']['cold']) == (SID_A, True)


def test_a_wait_on_a_session_that_is_not_running_is_not_cold(tmp_path):
    three_sessions(tmp_path)
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_D, 'UI', job='a panel'))
    ships = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert (ships['waitsOn']['id'], ships['waitsOn']['cold']) == (SID_D, False)


def test_the_coordinator_is_never_cold_for_a_wait_on_it(tmp_path):
    three_sessions(tmp_path)
    coordinated(tmp_path)
    coordinator_file(tmp_path, SID_A, 100, START + 100)  # guns holds the role, and its last request is 90 min old
    put_file(tmp_path, SID_B, 'Craft.', waiting=wait_on(SID_A, 'guns', job='a decision'))
    ships = next(row for row in board_for(tmp_path, as_json=True)['sessions'] if row['name'] == 'ships')
    assert (ships['waitsOn']['id'], ships['waitsOn']['cold']) == (SID_A, False)
