"""Tests for the token view's transcript accounting (j743): every recorded input token goes to one content category
(sums exact per bucket), the cache view labels re-writes, a call counts once, and a read resumes where it stopped."""
import gzip
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import sessions_tokens_read as tokens
from tokens_fixtures import MODEL, at, attachment, compact, raw, response, tool_result, user_text, with_uuids

FIXTURES = Path(__file__).resolve().parent / 'fixtures'


def source(kind='main', project='demo-key', model='', effort='', warm=55):
    return tokens.Source(project=project, kind=kind, meta_model=model, meta_effort=effort, warm_minutes=warm)


def write(tmp_path, text, name='t.jsonl'):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
    return path


def read(tmp_path, text, src=None, name='t.jsonl'):
    path = write(tmp_path, text, name)
    contribution, offset, _ = tokens.read_file(path, 0, tokens.ReadState(), src or source())
    assert offset == path.stat().st_size
    return contribution


def total(contribution):
    merged = tokens.Totals()
    for totals in contribution.buckets.values():
        merged.add(totals)
    return merged


def call(id, ts, total_input, read_tokens, **options):
    """A call of `total_input` input: 2 uncached, `read_tokens` read, the rest written."""
    outputs = options.pop('outputs', [50])
    return response(id, ts, 2, total_input - read_tokens - 2, read_tokens, outputs, **options)


def strip(text, *keys):
    lines = []
    for line in text.splitlines(keepends=True):
        entry = json.loads(line)
        for key in keys:
            entry.pop(key, None)
        lines.append(json.dumps(entry) + '\n')
    return ''.join(lines)


def local_day(ts):
    return datetime.fromisoformat(ts.replace('Z', '+00:00')).astimezone().date().isoformat()


def test_categories_sum_exactly_to_input_with_compaction_drop_and_image(tmp_path):
    instructions = [{'path': 'CLAUDE.md', 'type': 'Project', 'content': 'i' * 9_000}]
    text = ''.join([
        attachment('instructions', at(0), files=instructions),
        user_text('p' * 1_200, at(0)),
        call('m1', at(1), 30_000, 10_000, outputs=[5, 120], tool_uses=[('t1', 'Read', {'file_path': 'a.py'})]),
        tool_result('t1', 'r' * 4_000, at(1.1)),
        call('m2', at(2), 32_000, 29_998, text='looking', tool_uses=[('t2', 'Read', {'file_path': 'b.png'})]),
        tool_result('t2', 'shot', at(2.1), images=[(1_000, 750)]),  # 1,000 tokens
        call('m3', at(3), 34_500, 31_998, tool_uses=[('t3', 'Bash', {'command': 'ls'})]),
        tool_result('t3', 'b' * 3_000, at(3.1)),
        call('m4', at(4), 36_000, 34_498, tool_uses=[('t4', 'Grep', {'pattern': 'x'})]),
        tool_result('t4', 'g' * 800, at(4.1)),
        attachment('thinking_drop', at(4.2), newlyDropped={'blockCount': 1}),
        call('m5', at(5), 33_000, 0, tool_uses=[('t5', 'Read', {'file_path': 'c.py'})]),  # -3,000 after a drop
        tool_result('t5', 'c' * 6_000, at(5.1)),
        call('m6', at(6), 35_000, 32_998, tool_uses=[('t6', 'Read', {'file_path': 'd.py'})]),
        tool_result('t6', 'd' * 200, at(6.1)),
        call('m7', at(7), 34_000, 33_998, text='done'),  # -1,000, no drop
        compact(at(0, days=1), 900_000, 12_000),
        attachment('instructions', at(0, days=1), files=instructions),
        call('m8', at(1, days=1), 20_000, 5_000, tool_uses=[('t8', 'Read', {'file_path': 'e.py'})]),
        tool_result('t8', 'e' * 2_000, at(1.1, days=1)),
        call('m9', at(2, days=1), 21_000, 19_998, tool_uses=[('t9', 'Bash', {'command': 'git status'})]),
        tool_result('t9', 'f' * 2_500, at(2.1, days=1)),
        call('m10', at(3, days=1), 22_000, 20_998, tool_uses=[('t10', 'Read', {'file_path': 'g.py'})]),
        tool_result('t10', 'h' * 3_100, at(3.1, days=1)),
        call('m11', at(4, days=1), 23_500, 21_998, text='nearly'),
        user_text('go on', at(4.5, days=1)),
        call('m12', at(5, days=1), 24_000, 23_498, text='ok'),
    ])
    contribution = read(tmp_path, text)
    assert len(contribution.buckets) == 2  # a day each side of the compaction
    for totals in contribution.buckets.values():
        assert sum(totals.categories.values()) == totals.uncached + totals.cache_write + totals.cache_read
    merged = total(contribution)
    assert merged.calls == 12
    assert merged.categories['thinking dropped'] < 0
    assert merged.categories['unexplained'] < 0
    assert merged.categories['image'] > 0
    assert merged.categories['compaction summary'] > 0
    assert (merged.compactions, merged.compaction_pre) == (1, 900_000)


def test_unexplained_under_one_percent_on_real_shapes(tmp_path):
    # An agent's start and a main session's compaction, every text replaced by same-length filler (fixtures/).
    # The main part starts mid-session (one call of 749,745 before a compaction): only the boundary on is judged.
    groups: dict = {True: [], False: []}
    side = False
    with gzip.open(FIXTURES / 'tokens_real_shapes.jsonl.gz', 'rt', encoding='utf-8') as handle:
        for line in handle:
            side = json.loads(line).get('isSidechain', side)
            groups[side].append(line)
    agent = read(tmp_path, ''.join(groups[True]), source('agent:lean-worker'), 'agent.jsonl')
    main_lines = groups[False]
    cut = next(index for index, line in enumerate(main_lines) if '"compact_boundary"' in line)
    path = write(tmp_path, ''.join(main_lines[:cut]), 'main.jsonl')
    before, offset, state = tokens.read_file(path, 0, tokens.ReadState(), source('main'))
    write(tmp_path, ''.join(main_lines), 'main.jsonl')
    after, _, _ = tokens.read_file(path, offset, state, source('main'))
    assert total(before).calls == 1 and total(after).compactions == 1
    for part in (agent, after):
        merged = total(part)
        assert merged.calls >= 4 and part.skipped == {}
        for totals in part.buckets.values():
            assert sum(totals.categories.values()) == totals.input
        assert abs(merged.categories.get('unexplained', 0)) / merged.input < 0.01
    assert total(after).categories['compaction summary'] > 0 and total(after).categories['output kept'] > 0


def test_real_shapes_fixture_holds_no_real_dates():
    # Timestamps moved by one constant to 2000-01: gaps kept, the real session days gone (j282 privacy read M1).
    with gzip.open(FIXTURES / 'tokens_real_shapes.jsonl.gz', 'rt', encoding='utf-8') as handle:
        stamps = [json.loads(line)['timestamp'] for line in handle if '"timestamp"' in line]
    assert stamps and all(stamp.startswith('2000-01-') for stamp in stamps)


def test_a_response_over_three_entries_counts_once_with_its_largest_output(tmp_path):
    merged = total(read(tmp_path, response('m1', at(0), 3, 1_000, 2_000, [8, 8, 500])))
    assert (merged.calls, merged.output) == (1, 500)
    assert (merged.uncached, merged.cache_write, merged.cache_read) == (3, 1_000, 2_000)


def test_rewrite_labels(tmp_path):
    def cache(between, ttl='5m', name='t.jsonl'):
        text = (response('m1', at(0), 2, 40_000, 0, [50], ttl=ttl, text='a') + between
                + user_text('q' * 900, at(5.5)) + response('m2', at(6), 2, 40_500, 0, [50], ttl=ttl))
        return total(read(tmp_path, text, name=name)).cache  # the second call re-writes 40,000

    assert cache('')['rewrite cold'] == 40_000
    one_hour = cache('', ttl='1h', name='hour.jsonl')
    assert one_hour['rewrite other'] == 40_000 and one_hour.get('rewrite cold', 0) == 0
    dropped = cache(attachment('thinking_drop', at(5)), name='drop.jsonl')
    assert dropped['rewrite after thinking drop'] == 40_000 and dropped.get('rewrite cold', 0) == 0
    restarted = cache(compact(at(3), 500_000, 10_000), name='compact.jsonl')
    assert not any(value > 0 for key, value in restarted.items() if key.startswith('rewrite'))
    assert restarted['new'] == 40_000 + 40_500


def test_first_step_splits_recorded_content_and_the_rest_is_system_and_tools(tmp_path):
    files = [{'path': 'CLAUDE.md', 'type': 'Project', 'content': 'x' * 30_000}]
    text = attachment('instructions', at(0), files=files) + response('m1', at(1), 0, 30_000, 0, [10])
    categories = total(read(tmp_path, text)).categories
    assert categories == {'instructions': 10_000, 'system and tools': 20_000}  # START_CHARS_PER_TOKEN = 3.0


def test_not_sent_entries_change_nothing_and_unknown_kinds_are_tallied(tmp_path):
    base = [user_text('p' * 500, at(0)),
            response('m1', at(1), 2, 10_000, 0, [20], tool_uses=[('t1', 'Read', {'file_path': 'a'})]),
            tool_result('t1', 'r' * 2_000, at(1.5)),
            response('m2', at(2), 2, 1_000, 10_000, [20])]
    plain = read(tmp_path, ''.join(base), name='plain.jsonl')
    not_sent = [attachment('prompt_snapshot', at(1.6), content='x' * 100_000, systemPrompt=['y' * 100_000]),
                raw({'type': 'api-request-blob', 'sessionId': 'session-1',
                     'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'z' * 50_000}]}}),
                '{"type":"api-request","sessionId":"session-1","timestamp":"%s"}\n' % at(1.7)]
    noisy = read(tmp_path, ''.join(base[:3] + not_sent + base[3:]), name='noisy.jsonl')
    assert noisy.buckets == plain.buckets and noisy.skipped == {}
    unknown = [raw({'type': 'brand-new', 'timestamp': at(1.7), 'text': 'w' * 5_000}),
               attachment('brand_new_reminder', at(1.8), text='v' * 5_000)]
    tallied = read(tmp_path, ''.join(base[:3] + unknown + base[3:]), name='unknown.jsonl')
    assert tallied.skipped == {'brand-new': 1, 'attachment:brand_new_reminder': 1}
    assert tallied.buckets == plain.buckets


def test_reading_in_two_halves_equals_one_read(tmp_path):
    text = (user_text('p' * 800, at(0))
            + response('m1', at(1), 2, 12_000, 0, [8, 300], tool_uses=[('t1', 'Read', {'file_path': 'a'})])
            + tool_result('t1', 'r' * 3_000, at(1.2))
            + response('m2', at(2), 2, 1_500, 12_000, [8, 8, 450], text='hmm',
                       tool_uses=[('t2', 'Bash', {'command': 'ls'})])
            + tool_result('t2', 'b' * 900, at(2.5))
            + attachment('thinking_drop', at(2.6))
            + response('m3', at(3), 2, 13_000, 0, [120])
            + compact(at(4), 300_000, 9_000)
            + response('m4', at(5), 2, 9_000, 0, [8, 77]))
    src = source('agent:lean-worker', model='opus', effort='high')
    whole_path = write(tmp_path, text, 'whole.jsonl')
    whole, end, _ = tokens.read_file(whole_path, 0, tokens.ReadState(), src)
    second_entry = text.index('"id": "m2"', text.index('"id": "m2"') + 1)  # inside m2's second entry
    cut = len(text[:second_entry].encode('utf-8'))
    path = write(tmp_path, text.encode('utf-8')[:cut], 'growing.jsonl')
    first, offset, state = tokens.read_file(path, 0, tokens.ReadState(), src)
    assert offset < cut  # the half-written line waits
    state = tokens.ReadState.from_json(json.loads(json.dumps(state.to_json())))
    write(tmp_path, text, 'growing.jsonl')
    rest, offset, _ = tokens.read_file(path, offset, state, src)
    assert offset == end
    merged: dict = {}
    for part in (first, rest):
        for key, totals in part.buckets.items():
            merged.setdefault(key, tokens.Totals()).add(totals)
    assert merged == whole.buckets
    assert first.agent.first_input == whole.agent.first_input and rest.agent.first_input is None
    for name in ('total_input', 'output', 'calls'):
        assert getattr(first.agent, name) + getattr(rest.agent, name) == getattr(whole.agent, name)
    assert (rest.agent.day, rest.agent.model, rest.agent.effort) == (whole.agent.day, MODEL, 'xhigh')


def test_effort_from_entry_over_meta_and_model_suffix_dropped(tmp_path):
    no_model = json.loads(response('m3', at(2), 2, 100, 5_100, [10], effort=''))
    del no_model['message']['model']
    text = (response('m1', at(0), 2, 5_000, 0, [10], model='claude-opus-5-5[1m]', effort='high')
            + response('m2', at(1), 2, 100, 5_000, [10], effort='') + raw(no_model))
    keys = read(tmp_path, text, source('agent:lean-worker', model='opus[1m]', effort='max')).buckets
    assert {(key[3], key[4]) for key in keys} == {(MODEL, 'high'), (MODEL, 'max'), ('opus', 'max')}
    bare = read(tmp_path, response('m1', at(0), 2, 5_000, 0, [10], effort=''), name='bare.jsonl').buckets
    assert [key[4] for key in bare] == ['-']
    assert tokens.normalise_model('claude-opus-5-5[1m]') == 'claude-opus-5-5'


def test_missing_meta_cwd_and_timestamp(tmp_path):
    # An agent without a meta (kind agent:?, no meta model or effort), no cwd anywhere: the folder key is the
    # project; no timestamp: the file's mtime at first, then the previous entry's.
    early = strip(user_text('p' * 100, at(0)) + response('m1', at(0), 2, 5_000, 0, [10], effort=''),
                  'cwd', 'timestamp')
    later = (strip(user_text('q' * 100, at(0, days=2)), 'cwd')
             + strip(response('m2', at(0), 2, 100, 5_000, [10], effort=''), 'cwd', 'timestamp'))
    path = write(tmp_path, early + later)
    mtime = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc).timestamp()
    os.utime(path, (mtime, mtime))
    contribution, _, _ = tokens.read_file(path, 0, tokens.ReadState(), source('agent:?', project='C--work-demo'))
    first_day = datetime.fromtimestamp(mtime).date().isoformat()
    assert set(contribution.buckets) == {(first_day, 'C--work-demo', 'agent:?', MODEL, '-'),
                                         (local_day(at(0, days=2)), 'C--work-demo', 'agent:?', MODEL, '-')}
    agent = contribution.agent
    assert (agent.kind, agent.day, agent.project, agent.calls, agent.first_input) == (
        'agent:?', first_day, 'C--work-demo', 2, 5_002)


def test_malformed_and_non_utf8_lines_are_skipped(tmp_path):
    data = (b'not json\n' + b'\xff\xfe{"type": "user"}\n' + b'[1, 2]\n'
            + response('m1', at(0), 2, 5_000, 0, [10]).encode('utf-8')
            + b'{"type": "user", "message": \n'
            + response('m2', at(1), 2, 100, 5_000, [10]).encode('utf-8'))
    contribution = read(tmp_path, data)
    assert contribution.skipped == {'malformed line': 4}
    assert total(contribution).calls == 2


def test_queued_command_is_messages(tmp_path):
    text = (response('m1', at(0), 2, 5_000, 0, [0])  # no output: nothing of it is kept
            + attachment('queued_command', at(1), prompt='m' * 3_000, commandMode='task-notification')
            + response('m2', at(2), 2, 1_200, 5_000, [10]))
    assert total(read(tmp_path, text)).categories['messages'] == 1_200


def test_hook_success_stdout_not_counted_twice(tmp_path):
    text = (response('m1', at(0), 2, 5_000, 0, [0])
            + attachment('hook_success', at(1), hookName='SessionStart:startup', content='', stdout='h' * 3_000)
            + attachment('hook_additional_context', at(1), content=['h' * 1_000], hookName='SessionStart')
            + user_text('p' * 1_000, at(1.5))
            + response('m2', at(2), 2, 2_000, 5_000, [10]))
    categories = total(read(tmp_path, text)).categories
    assert (categories['hooks'], categories['prompt']) == (1_000, 1_000)


def test_meta_text_goes_to_its_tool_a_hand_back_or_harness(tmp_path):
    def meta(content, **fields):
        return raw({'type': 'user', 'isMeta': True, 'timestamp': at(0.6), 'cwd': '/work/demo',
                    'message': {'role': 'user', 'content': content}, **fields})

    text = (response('m1', at(0), 2, 5_000, 0, [2], tool_uses=[('t1', 'Skill', {})])
            + tool_result('t1', '', at(0.5))
            + meta([{'type': 'text', 'text': 's' * 1_000}], sourceToolUseID='t1')
            + meta('h' * 1_000, origin={'kind': 'peer', 'handback': True})
            + meta('c' * 1_000)
            + response('m2', at(1), 2, 3_002, 5_000, [10]))
    categories = total(read(tmp_path, text)).categories
    assert (categories['tool:Skill'], categories['messages'], categories['harness'], categories['output kept']) == (
        1_000, 1_000, 1_000, 2)
    assert tokens.tool_category('mcp__coordinator__send') == 'mcp:coordinator'


def test_input_buckets_within_seven_percent(tmp_path):
    counts = [1_000, 1_001, 1_059, 1_120, 9_999, 10_000, 54_321, 123_456, 999_999, 1_000_000, 2_000_000]
    counts += [round(1_000 * 2_000 ** (step / 500)) for step in range(501)]
    for count in counts:
        assert abs(tokens.bucket_value(tokens.bucket_of(count)) - count) / count <= 0.07, count
    assert tokens.bucket_of(999) == 0
    merged = total(read(tmp_path, response('m1', at(0), 2, 50_000, 0, [10])))
    assert merged.input_buckets == {tokens.bucket_of(50_002): 1}


def test_a_killed_agents_last_response_counts(tmp_path):
    last = response('m2', at(1), 2, 700, 5_000, [8, 8, 900]).splitlines(keepends=True)[0]  # killed after one entry
    contribution = read(tmp_path, response('m1', at(0), 2, 5_000, 0, [300]) + last, source('agent:lean-worker'))
    merged = total(contribution)
    assert (merged.calls, merged.output, merged.input) == (2, 308, 5_002 + 5_702)
    assert (contribution.agent.calls, contribution.agent.output, contribution.agent.first_input) == (2, 308, 5_002)


def test_first_step_estimate_above_the_step_scales_down(tmp_path):
    files = [{'path': 'CLAUDE.md', 'type': 'Project', 'content': 'i' * 90_000}]
    text = (attachment('instructions', at(0), files=files) + user_text('p' * 30_000, at(0))
            + response('m1', at(1), 0, 20_000, 0, [10]))
    assert total(read(tmp_path, text, name='over.jsonl')).categories == {'instructions': 15_000, 'prompt': 5_000}
    bare = total(read(tmp_path, response('m1', at(1), 0, 5_000, 0, [10]), name='bare.jsonl')).categories
    assert bare == {'system and tools': 5_000}


def test_temp_folder_projects_group_as_temporary(tmp_path):
    def project(cwd):
        first = raw({'type': 'user', 'cwd': cwd, 'timestamp': at(0), 'message': {'role': 'user', 'content': 'hi'}})
        (key,) = read(tmp_path, first + response('m1', at(1), 2, 5_000, 0, [10]), name='p.jsonl').buckets
        return key[1]

    assert project(os.path.join(tempfile.gettempdir(), 'claude', 'scratch')) == 'temporary'
    assert project('/work/demo') == 'demo'
    assert project('C:\\Dev\\demo\\.claude\\worktrees\\agent-a1') == 'demo'  # an agent's worktree: its project


def test_the_project_is_the_cwd_prefix_the_folder_key_names(tmp_path):
    # Final review I2: an agent inherits its parent's `cd`, so its cwd can be a folder inside the project; the
    # transcript's folder key (the cwd it started in, `:` `\` `/` -> `-`) names the project.
    inside = 'C:\\Dev\\P\\Plugins\\X\\Source'
    assert tokens.project_of(inside, 'C--Dev-P') == 'P'  # inside the project
    assert tokens.project_of('C:\\Dev\\P', 'c--Dev-P') == 'P'  # equal to it; the key compared case-insensitively
    assert tokens.project_of(inside, 'C--Dev-P-Plugins-X') == 'X'  # a session started in a subfolder keeps its key
    assert tokens.project_of('/home/u/p/docs/plans', '-home-u-p') == 'p'
    assert tokens.project_of('C:\\Dev\\Q\\sub', 'C--Dev-P') == 'sub'  # no prefix matches: the cwd's last folder
    assert tokens.project_of('C:\\Dev\\Pear\\sub', 'C--Dev-P') == 'sub'  # a prefix ends at a folder boundary
    worktree = 'C:\\Dev\\P\\.claude\\worktrees\\agent-a1'
    assert tokens.project_of(worktree + '\\src', 'C--Dev-P') == 'P'
    assert tokens.project_of(worktree, 'C--Dev-P--claude-worktrees-agent-a1') == 'P'  # its own key: the fallback
    temp = os.path.join(tempfile.gettempdir(), 'claude', 'scratch')
    assert tokens.project_of(temp, temp.replace(':', '-').replace('\\', '-').replace('/', '-')) == 'temporary'
    first = raw({'type': 'user', 'cwd': inside, 'timestamp': at(0), 'message': {'role': 'user', 'content': 'hi'}})
    text = first + response('m1', at(1), 2, 5_000, 0, [10])
    (key,) = read(tmp_path, text, src=source(project='C--Dev-P'), name='cd.jsonl').buckets
    assert key[1] == 'P'


def test_the_reader_names_resolve_through_sessions():
    import sessions  # final review M5: the reader is one of sessions.py's parts
    assert sessions.project_of is tokens.project_of and sessions.read_file is tokens.read_file


def test_seen_marks_are_packed(tmp_path):
    # Ledger #3: one 8-byte mark per uuid, packed in one base64 string (was a JSON list of hex strings, ~20 bytes each).
    text = with_uuids(''.join(user_text('p', at(0)) + response(f'm{n}', at(1), 2, 1_000 + n, 0, [1])
                              for n in range(150)))
    path = write(tmp_path, text)
    _, _, state = tokens.read_file(path, 0, tokens.ReadState(), source())
    stored = state.to_json()['seen']
    assert isinstance(stored, str) and len(stored) == (8 * 300 + 2) // 3 * 4 and len(json.dumps(stored)) < 11 * 300
    again = tokens.read_file(path, 0, tokens.ReadState.from_json(json.loads(json.dumps(state.to_json()))), source())
    assert again[0].buckets == {}  # every entry a copy of one already read: none counted twice


def test_plan_mode_exit_is_harness_when_rendered_and_not_sent_without(tmp_path):
    # Ledger #5: the rendered rule (sent attachments carry `rendered`, not-sent ones never).
    def harness(*attachments):
        text = response('m1', at(0), 2, 5_000, 0, [0]) + ''.join(attachments) + response('m2', at(1), 2, 300, 5_000, [1])
        contribution = read(tmp_path, text, name='plan.jsonl')
        return contribution.skipped, total(contribution).categories

    assert harness(attachment('plan_mode_exit', at(0.5), rendered=['x' * 300], planFilePath='p')) == (
        {}, {'system and tools': 10_004, 'harness': 300})
    skipped, categories = harness(attachment('plan_mode_exit', at(0.5), planFilePath='p', planExists=True))
    assert skipped == {} and 'harness' not in categories


def test_messages_kept_across_a_compaction_keep_their_categories(tmp_path):
    # u1 prompt, u2 the call's reply: kept verbatim across the compaction, so the next segment's first step charges
    # them as prompt and output kept (chars / 3), not as system and tools.
    before = with_uuids(user_text('p' * 900, at(0)) + response('m1', at(1), 2, 10_000, 0, [0], text='a' * 600))
    after = compact(at(0, days=1), 500_000, 9_000, preserved=('u1', 'u2')) + response('m2', at(1, days=1), 2,
                                                                                      19_998, 0, [10])
    buckets = read(tmp_path, before + after).buckets
    (second_day,) = [totals for key, totals in buckets.items() if key[0] == local_day(at(0, days=1))]
    assert second_day.categories == {'prompt': 300, 'output kept': 200, 'compaction summary': 1_000,
                                     'system and tools': 18_500}


def test_preserved_messages_past_the_record_bound_stay_in_system_and_tools(tmp_path):
    many = ''.join(user_text('p' * 30, at(0)) for _ in range(tokens.RECORD_KEPT + 10))
    text = (with_uuids(response('m1', at(0), 2, 10_000, 0, [0]) + many)
            + compact(at(0, days=1), 500_000, 9_000, summary='', preserved=('u1', 'u%d' % (tokens.RECORD_KEPT + 11)))
            + response('m2', at(1, days=1), 2, 19_998, 0, [10]))
    buckets = read(tmp_path, text).buckets
    (second_day,) = [totals for key, totals in buckets.items() if key[0] == local_day(at(0, days=1))]
    assert second_day.categories['prompt'] == tokens.RECORD_KEPT * 10  # the oldest kept entry on, 30 chars each


def test_rendered_text_counts_where_recorded_and_never_the_human_turn_copy(tmp_path):
    queued = json.loads(attachment('queued_command', at(1), rendered=['m' * 3_100], prompt='m' * 3_000))
    queued['renderedInHumanTurn'] = [{'content': 'h' * 9_000}]
    text = (response('m1', at(0), 2, 5_000, 0, [0])
            + attachment('environment', at(1), rendered=['e' * 900], snapshot={'shell': 'x' * 5_000})
            + raw(queued)
            + attachment('hook_success', at(1), rendered=[], content='', stdout='s' * 4_000)
            + response('m2', at(2), 2, 4_000, 5_000, [10]))
    categories = total(read(tmp_path, text)).categories
    assert (categories['harness'], categories['messages']) == (900, 3_100)
    assert 'hooks' not in categories


def test_an_empty_message_id_falls_back_to_request_id_then_to_its_input_fields(tmp_path):
    lines = response('', at(0), 2, 5_000, 0, [8, 8, 300]).splitlines(keepends=True)
    with_request = ''.join(raw(dict(json.loads(line), requestId='req-1')) for line in lines)
    merged = total(read(tmp_path, with_request, name='request.jsonl'))
    assert (merged.calls, merged.output) == (1, 300)
    bare = ''.join(lines) + response('', at(1), 2, 100, 5_000, [40])
    merged = total(read(tmp_path, bare, name='bare.jsonl'))
    assert (merged.calls, merged.output, merged.input) == (2, 340, 5_002 + 5_102)


def test_output_kept_is_charged_the_previous_calls_output_tokens(tmp_path):
    # Thinking is re-sent but recorded without its text: the reply's output tokens, not its characters, size it.
    text = (response('m1', at(0), 2, 5_000, 0, [8, 2_000], text='a' * 300, tool_uses=[('t1', 'Read', {})])
            + tool_result('t1', 'r' * 3_000, at(0.5))
            + response('m2', at(1), 2, 3_000, 5_000, [10]))
    categories = total(read(tmp_path, text)).categories
    assert (categories['output kept'], categories['tool:Read']) == (2_000, 1_000)


def test_local_command_output_is_harness_and_unknown_system_subtypes_are_tallied(tmp_path):
    def system(subtype, **fields):
        return raw({'type': 'system', 'subtype': subtype, 'timestamp': at(0.5), 'cwd': '/work/demo', **fields})

    text = (response('m1', at(0), 2, 5_000, 0, [0])
            + system('local_command', content='l' * 600) + system('stop_hook_summary', hookCount=1)
            + system('brand_new', content='n' * 900)
            + response('m2', at(1), 2, 600, 5_000, [10]))
    contribution = read(tmp_path, text)
    assert total(contribution).categories['harness'] == 600
    assert contribution.skipped == {'system:brand_new': 1}


def test_a_tool_reference_loads_its_schema_into_system_and_tools(tmp_path):
    schema = {'name': 'CronCreate', 'description': 'd' * 1_000, 'input_schema': {'type': 'object'}}
    size = len(json.dumps(schema, ensure_ascii=False, separators=(',', ':')))
    found = json.loads(tool_result('t1', '', at(0.5)))
    found['message']['content'][0]['content'] = [{'type': 'tool_reference', 'tool_name': 'CronCreate'}]
    text = (attachment('deferred_tools_record', at(0), entries=[schema])
            + response('m1', at(0), 2, 5_000, 0, [2], tool_uses=[('t1', 'ToolSearch', {})])
            + raw(found)
            + response('m2', at(1), 2, size + 2, 5_000, [10]))
    categories = total(read(tmp_path, text)).categories
    assert categories['system and tools'] == 5_002 * 2 + size
    assert categories['output kept'] == 2


def test_entries_written_again_at_a_resume_count_once(tmp_path):
    # A resume or /compact re-writes the session's chain: the same uuids, message ids and timestamps (survey
    # 2026-10-29: 35.9% of main input). A copy is no call, no content sent and no compaction; across reads too.
    first = with_uuids(user_text('p' * 900, at(0))
                       + call('m1', at(1), 10_000, 0, outputs=[300], tool_uses=[('t1', 'Read', {'file_path': 'a'})])
                       + tool_result('t1', 'r' * 3_000, at(1.5))
                       + call('m2', at(2), 11_500, 9_998, outputs=[200])
                       + compact(at(3), 400_000, 5_000)
                       + call('m3', at(4), 6_000, 0, outputs=[100]))
    later = with_uuids(user_text('q' * 600, at(10)) + call('m4', at(11), 6_400, 5_998, outputs=[50]), prefix='v')
    plain = read(tmp_path, first + later, name='plain.jsonl')
    copied = read(tmp_path, first + first + later, name='copied.jsonl')
    assert copied.buckets == plain.buckets and copied.skipped == {}
    path = write(tmp_path, first, 'halves.jsonl')
    one, offset, state = tokens.read_file(path, 0, tokens.ReadState(), source())
    write(tmp_path, first + first + later, 'halves.jsonl')
    resumed = tokens.ReadState.from_json(json.loads(json.dumps(state.to_json())))
    two, _, _ = tokens.read_file(path, offset, resumed, source())
    merged = total(one)
    merged.add(total(two))
    assert merged == total(plain)


def test_a_schema_kept_across_a_compaction_keeps_categories_summing_to_input(tmp_path):
    # A ToolSearch result kept verbatim opens the next segment with system-and-tools chars of its own: the first
    # step's remainder adds to them (it once replaced them: 410,170,488 input vs 410,123,616 categories, 2026-10-29).
    schema = {'name': 'CronCreate', 'description': 'd' * 3_000, 'input_schema': {'type': 'object'}}
    size = len(json.dumps(schema, ensure_ascii=False, separators=(',', ':')))
    found = json.loads(tool_result('t1', '', at(0.5)))
    found['message']['content'][0]['content'] = [{'type': 'tool_reference', 'tool_name': 'CronCreate'}]
    before = with_uuids(attachment('deferred_tools_record', at(0), entries=[schema])
                        + response('m1', at(0), 2, 5_000, 0, [2], tool_uses=[('t1', 'ToolSearch', {})])
                        + raw(found)
                        + response('m2', at(1), 2, size + 2, 5_000, [10]))
    after = (compact(at(0, days=1), 500_000, 9_000, preserved=('u3', 'u3'))
             + response('m3', at(1, days=1), 2, 19_998, 0, [10]))
    buckets = read(tmp_path, before + after).buckets
    for totals in buckets.values():
        assert sum(totals.categories.values()) == totals.input
    (second_day,) = [totals for key, totals in buckets.items() if key[0] == local_day(at(0, days=1))]
    assert second_day.categories == {'compaction summary': 1_000, 'system and tools': 19_000}


def test_a_shrink_at_a_model_change_is_model_change(tmp_path):
    # Another model family reads the same context in fewer tokens (2026-10-29: fable -> opus 0.81 and 0.83, opus ->
    # sonnet 0.82-0.93 of the previous input; same family within 3% of the content sent). A thinking drop says more.
    def shrink(second_model, name, between=''):
        text = (response('m1', at(0), 2, 50_000, 0, [10], model='claude-fable-5') + between
                + response('m2', at(1), 2, 40_000, 0, [10], model=second_model))
        categories = total(read(tmp_path, text, name=name)).categories
        assert categories.pop('system and tools') == 50_002 * 2
        return categories

    assert shrink('claude-opus-5', 'family.jsonl') == {'model change': -10_000}
    assert shrink('claude-fable-5', 'same.jsonl') == {'unexplained': -10_000}
    assert shrink('claude-opus-5', 'drop.jsonl', attachment('thinking_drop', at(0.5))) == {'thinking dropped': -10_000}
    stripped = attachment('thinking_stripped', at(0.5), scope='all')
    assert shrink('claude-fable-5', 'stripped.jsonl', stripped) == {'thinking dropped': -10_000}


def test_a_model_change_is_a_change_of_family(tmp_path):
    # Ledger #6: within a family (opus-5 -> opus-5-5) step = content +-3% (spec survey), so a shrink there is
    # unexplained; the family is the id's first word after `claude-`, in either naming.
    def step(first, second, name):
        text = (response('m1', at(0), 2, 50_000, 0, [10], model=first)
                + response('m2', at(1), 2, 40_000, 0, [10], model=second))
        categories = total(read(tmp_path, text, name=name)).categories
        categories.pop('system and tools')
        return categories

    assert step('claude-opus-5', 'claude-opus-5-5', 'opus.jsonl') == {'unexplained': -10_000}
    assert step('claude-3-5-sonnet-20241022', 'claude-sonnet-4-5', 'sonnet.jsonl') == {'unexplained': -10_000}
    assert step('claude-opus-5-5', 'claude-sonnet-5', 'across.jsonl') == {'model change': -10_000}
    assert tokens.model_family('claude-opus-5-5') == 'opus' and tokens.model_family('claude-haiku-4-5') == 'haiku'


def test_local_records_are_not_sent_and_reminders_are_harness(tmp_path):
    # Field names of real lines (2026-10-29): local records carry no message and no uuid; session_cron_carry has no
    # `rendered` in versions that record it; auto_mode_exit and workflow_size_guideline_change do; todo_reminder
    # comes from versions that record `rendered` for no attachment, and is a system reminder like task_reminder.
    base = [user_text('p' * 500, at(0)),
            response('m1', at(1), 2, 10_000, 0, [20], tool_uses=[('t1', 'Read', {'file_path': 'a'})]),
            tool_result('t1', 'r' * 2_000, at(1.5)),
            response('m2', at(2), 2, 1_000, 10_000, [20])]
    plain = read(tmp_path, ''.join(base), name='plain.jsonl')
    records = [raw({'type': 'dev-mods', 'sessionId': 'session-1', 'folder': 'f' * 60}),
               raw({'type': 'bridge-session', 'sessionId': 'session-1', 'bridgeSessionId': 'b', 'lastSequenceNum': 3}),
               raw({'type': 'history-suppression', 'sessionId': 'session-1', 'cause': 'c' * 20, 'ts': at(1.6)}),
               raw({'type': 'worktree-state', 'sessionId': 'session-1', 'worktreeSession': {'worktreePath': 'w' * 90}}),
               raw({'type': 'relocated', 'sessionId': 'session-1', 'relocatedCwd': 'r' * 90}),
               raw({'type': 'artifact-comment-monitor', 'v': 1, 'artifacts': {'a1': {'title': 't' * 20}}}),
               raw({'type': 'tools-used', 'sessionId': 'session-1', 'tools': ['Read', 'Bash']}),
               raw({'type': 'fork-context-ref', 'agentId': 'a1', 'parentSessionId': 's', 'contextLength': 5_000}),
               attachment('session_cron_carry', at(1.6), tasks=[{'prompt': 'x' * 500}])]
    quiet = read(tmp_path, ''.join(base[:3] + records + base[3:]), name='records.jsonl')
    assert quiet.buckets == plain.buckets and quiet.skipped == {}
    reminders = (attachment('todo_reminder', at(0.5), itemCount=1,
                            content=[{'content': 't' * 300, 'status': 'pending', 'activeForm': 'a' * 300}])
                 + attachment('auto_mode_exit', at(0.5), rendered=['x' * 300], bashFirst=True)
                 + attachment('workflow_size_guideline_change', at(0.5), rendered=['y' * 240], size='large'))
    # 840 = 300 todo content + 300 auto_mode_exit + 240 guideline: counting todo's activeForm too would give 1,140.
    text = response('m1', at(0), 2, 5_000, 0, [0]) + reminders + response('m2', at(1), 2, 840, 5_000, [10])
    contribution = read(tmp_path, text, name='reminders.jsonl')
    assert contribution.skipped == {} and total(contribution).categories['harness'] == 840


def _test_run_text():
    """A pytest Bash call answered 200 s later, a PowerShell test.ps1 60 s, a 300 s non-test command, a background
    npm test."""
    return (user_text('go', at(0))
            + response('m1', at(1), 2, 5_000, 0, [40],
                       tool_uses=[('b1', 'Bash', {'command': 'cd /work/demo && python -m pytest tests -q'})])
            + tool_result('b1', 'passed', at(1 + 10 / 3))
            + response('m2', at(5), 2, 200, 5_000, [40],
                       tool_uses=[('p1', 'PowerShell', {'command': 'Scripts\\test.ps1 -Filter Acme.Ship'})])
            + tool_result('p1', 'ok', at(6))
            + response('m3', at(7), 2, 200, 5_200, [40], tool_uses=[('g1', 'Bash', {'command': 'git status'})])
            + tool_result('g1', 'clean', at(12))
            + response('m4', at(13), 2, 200, 5_400, [40],
                       tool_uses=[('k1', 'Bash', {'command': 'npm test', 'run_in_background': True})])
            + tool_result('k1', 'Command running in background with ID: x1', at(13.05))
            + response('m5', at(20), 2, 200, 5_600, [40]))


def test_a_test_run_counts_its_wall_time_from_tool_use_to_result(tmp_path):
    contribution = read(tmp_path, _test_run_text())
    assert len(contribution.buckets) == 1  # the calls' own bucket
    merged = total(contribution)
    assert (merged.test_runs, merged.test_wait_seconds, merged.test_runs_long, merged.test_background) == (2, 260, 1, 1)


def test_the_test_command_pattern(tmp_path):
    runs = ['python -m pytest skills/sessions/tests -q', 'cargo nextest run -p core', 'npm run test', 'npx vitest run',
            'claude plugin test mods/coordinator', 'Scripts\\gates.ps1 -All', 'Scripts/netcheck.ps1',
            'python skills/testing/skill/testing.py run --tier full', 'python Scripts/py/tests/test_bsterrain.py',
            'Scripts\\test-python.ps1', 'cd x && python -m pytest -q',
            'python ~/.claude/skills/testing/testing.py run --since HEAD~1', '& .\\Scripts\\test.ps1 -Filter X',
            'git status; pytest -q | tail -3', 'python -u tests/test_x.py::test_a', '/bin/bash run_tests.sh',
            'C:/Python313/python.exe -u Scripts/py/tests/test_doctrine.py', 'Scripts/selftest-gate-lock.ps1',
            'git commit -m "a && b"; pytest -q', "cat <<'EOF' > x.txt\nit's here\nEOF\npytest -q"]
    others = ['git status', 'python sessions.py tokens', 'Scripts\\build.ps1 -Target AcmeEditor',
              'ls tests', 'node mods/build/build.mts', 'grep -rn pytest .', 'git commit -m "fix pytest flake"',
              'cat run_test.py', 'echo pytest', 'python testing.py status', 'python testing.py run --plan',
              'python testing.py check-map', 'python testing.py checked', 'git commit -m "a && pytest"',
              "git commit -m 'a; npm test'", 'git commit -m "$(cat <<\'EOF\'\nfix: pytest flake\nEOF\n)"',
              "python - <<'EOF'\nimport os\npytest = 1\nEOF", "cat > x.py <<EOF\nx = 1; pytest -q\nEOF",
              'python tests/test_x.txt', 'python build.py --test', 'Scripts/test.txt']
    assert [command for command in runs if not tokens.is_test_command(command)] == []
    assert [command for command in others if tokens.is_test_command(command)] == []


def test_a_long_command_is_classified_in_linear_time(tmp_path):
    started = time.perf_counter()
    for command in ('python ' + 'test' * 5000, 'sh ' + 'test.' * 5000, 'x.' + 'test.' * 5000,
                    'cargo ' + 'x ' * 5000, 'gate-' + 'a' * 20000, 'python - <<EOF\n' + 'test.' * 4000 + '\nEOF'):
        assert not tokens.is_test_command(command)
    assert time.perf_counter() - started < 0.5


def test_only_a_command_that_runs_tests_is_a_test_run(tmp_path):
    text = (response('m1', at(1), 2, 5_000, 0, [40],
                     tool_uses=[('g1', 'Bash', {'command': 'grep -rn pytest .'}),
                                ('g2', 'Bash', {'command': 'git commit -m "fix pytest flake"'}),
                                ('g3', 'Bash', {'command': 'python testing.py run --plan'})])
            + tool_result('g1', 'x', at(5)) + tool_result('g2', 'x', at(5)) + tool_result('g3', 'x', at(5)))
    assert total(read(tmp_path, text)).test_runs == 0


def test_a_test_run_split_across_two_reads_counts_once(tmp_path):
    text = _test_run_text()
    whole, end, _ = tokens.read_file(write(tmp_path, text, 'whole.jsonl'), 0, tokens.ReadState(), source())
    cut = len(text[:text.index('"tool_use_id": "b1"')].encode('utf-8'))
    cut = text.encode('utf-8').rindex(b'\n', 0, cut) + 1  # before the pytest call's result
    path = write(tmp_path, text.encode('utf-8')[:cut], 'growing.jsonl')
    first, offset, state = tokens.read_file(path, 0, tokens.ReadState(), source())
    assert offset == cut and total(first).test_runs == 0 and list(state.test_starts) == ['b1']
    state = tokens.ReadState.from_json(json.loads(json.dumps(state.to_json())))
    write(tmp_path, text, 'growing.jsonl')
    rest, offset, state = tokens.read_file(path, offset, state, source())
    assert offset == end and state.test_starts == {}
    assert (total(rest).test_runs, total(rest).test_wait_seconds) == (2, 260)
    merged: dict = {}
    for part in (first, rest):
        for key, totals in part.buckets.items():
            merged.setdefault(key, tokens.Totals()).add(totals)
    assert merged == whole.buckets
    again, _, _ = tokens.read_file(path, offset, state, source())  # nothing new: nothing counted twice
    assert total(again).test_runs == 0


def test_a_state_from_before_test_runs_loads(tmp_path):
    old = {name: value for name, value in tokens.ReadState().to_json().items() if name != 'test_starts'}
    assert tokens.ReadState.from_json(old).test_starts == {}


def test_open_test_runs_are_bounded_oldest_dropped(tmp_path):
    count = tokens.TOOL_IDS_KEPT + 3
    uses = [(f'b{index}', 'Bash', {'command': 'pytest -q'}) for index in range(count)]
    text = response('m1', at(1), 2, 5_000, 0, [40], tool_uses=uses)
    path = write(tmp_path, text)
    _, offset, state = tokens.read_file(path, 0, tokens.ReadState(), source())
    assert len(state.test_starts) == tokens.TOOL_IDS_KEPT and 'b0' not in state.test_starts
    with open(path, 'ab') as handle:
        handle.write((tool_result('b0', 'x', at(2)) + tool_result(f'b{count - 1}', 'x', at(3))).encode('utf-8'))
    contribution, _, _ = tokens.read_file(path, offset, state, source())
    assert (total(contribution).test_runs, total(contribution).test_wait_seconds) == (1, 120)
