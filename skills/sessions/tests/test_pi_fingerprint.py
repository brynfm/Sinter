"""Model fingerprint core (j248 S1 T17, spec D1, R10, R11): probe what a local server serves, observe values per entry
(`probe:` and `reply:` seen-sets), lower-only reset, one board note, flapping -> unstable, failure-rate flag. Fakes
only: no network, no server, no real Pi."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import sessions
import sessions_pi_fingerprint as fingerprint
import sessions_pi_models
from sessions_base import Refusal
from sessions_pi_fingerprint import Fingerprint, failure_flag, fingerprint_hash, notes, observe, probe
from sessions_pi_models import track_record
from sessions_pi_state import (ModelEntry, Models, append_ledger, entry_data, load_models, read_ledger, save_models,
                               state_dir)
from sessions_store import sanitize

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
BASE = 'http://127.0.0.1:8080/v1'


@pytest.fixture
def state():
    return state_dir({})


def _entries(state, **tiers):
    save_models(state, Models(entries={name: ModelEntry(name, f'anthropic/claude-{name}', 'off', value, 1, (), '')
                                       for name, value in tiers.items()}, budgets={}))


def _tiers(state, name):
    return load_models(state).entries[name].tiers


def _resets(state):
    return [line for line in read_ledger(state) if line.get('kind') == 'fingerprint']


def test_first_observation_is_baseline(state):
    _entries(state, haiku=('mechanical', 'bounded'))
    assert observe(state, 'haiku', 'probe:aaa', NOW) == 'same'
    assert observe(state, 'haiku', 'probe:aaa', NOW) == 'same'
    assert _resets(state) == [] and _tiers(state, 'haiku') == ('mechanical', 'bounded') and notes(state, NOW) == []


def test_seen_id_no_reset(state):
    _entries(state, haiku=('mechanical',))
    observe(state, 'haiku', 'probe:aaa', NOW)
    assert observe(state, 'haiku', 'probe:bbb', NOW + timedelta(hours=30)) == 'new'
    assert observe(state, 'haiku', 'probe:aaa', NOW + timedelta(hours=60)) == 'seen'
    assert observe(state, 'haiku', 'probe:aaa', NOW + timedelta(hours=61)) == 'same'
    assert len(_resets(state)) == 1


def test_new_id_resets_and_one_note(state):
    _entries(state, haiku=('mechanical', 'bounded'), sonnet=('mechanical', 'bounded'))
    observe(state, 'haiku', 'probe:aaa', NOW)
    assert observe(state, 'haiku', 'probe:bbb', NOW) == 'new'
    assert [(line['model'], line['to']) for line in _resets(state)] == [('haiku', 'probe:bbb')]
    assert _tiers(state, 'haiku') == ('mechanical',) and _tiers(state, 'sonnet') == ('mechanical', 'bounded')
    shown = notes(state, NOW)
    assert len(shown) == 1 and 'haiku' in shown[0]
    assert notes(state, NOW) == []  # each note once


def test_reply_model_separate_namespace(state):
    _entries(state, haiku=('mechanical', 'bounded'))
    observe(state, 'haiku', 'probe:aaa', NOW)
    assert observe(state, 'haiku', 'reply:qwen-7b', NOW) == 'same'  # its own empty set: a baseline
    assert observe(state, 'haiku', 'reply:aaa', NOW) == 'new'  # not the probe's aaa
    assert observe(state, 'haiku', 'probe:aaa', NOW) == 'same'
    assert [line['to'] for line in _resets(state)] == ['reply:aaa']
    with pytest.raises(ValueError):
        observe(state, 'haiku', 'aaa', NOW)


def test_reset_never_grants_a_tier(state):
    _entries(state, none=(), upper=('bounded', 'hard'))
    for name in ('none', 'upper', 'gone'):  # gone: not on the list; the ledger line still resets its record
        observe(state, name, 'probe:aaa', NOW)
        assert observe(state, name, 'probe:bbb', NOW) == 'new'
    assert _tiers(state, 'none') == () and _tiers(state, 'upper') == ()
    assert 'gone' not in load_models(state).entries and len(_resets(state)) == 3


def _pi_lists_haiku(monkeypatch):
    table = 'provider   model             context\nanthropic  claude-haiku      200K\nanthropic  claude-sonnet  200K\n'
    monkeypatch.setattr(sessions_pi_models, 'PI_PROBE', lambda argv: (0, table) if argv[0] == '--list-models'
                        else (0, '{"status": "ready", "authType": "api_key"}'))


def test_flapping_unstable_one_note(state, monkeypatch, capsys):
    _entries(state, haiku=('mechanical', 'bounded'))
    observe(state, 'haiku', 'probe:aaa', NOW)
    assert observe(state, 'haiku', 'probe:bbb', NOW + timedelta(hours=1)) == 'new'
    assert len(notes(state, NOW)) == 1
    _entries(state, haiku=('mechanical', 'bounded'))  # raised again meanwhile
    assert observe(state, 'haiku', 'probe:aaa', NOW + timedelta(hours=2)) == 'seen'
    assert observe(state, 'haiku', 'probe:bbb', NOW + timedelta(hours=3)) == 'seen'  # 3 changes: not more than flapK
    assert observe(state, 'haiku', 'probe:aaa', NOW + timedelta(hours=3, minutes=30)) == 'unstable'  # the 4th in 24 h
    assert _tiers(state, 'haiku') == ('mechanical',)
    assert observe(state, 'haiku', 'probe:ccc', NOW + timedelta(hours=4)) == 'unstable'
    assert observe(state, 'haiku', 'probe:ccc', NOW + timedelta(hours=5)) == 'same'
    shown = notes(state, NOW)
    assert len(shown) == 1 and 'unstable' in shown[0]
    for number in range(1, 6):  # after the last reset: TIER_UP would show, but unstable suppresses it
        append_ledger(state, {'kind': 'verdict', 'run': f'j{number}-1', 'model': 'haiku', 'tier': 'mechanical',
                              'verdict': 'accepted'})
    assert sessions.main(['pi', 'models'], {}, NOW) == 0
    assert 'TIER_UP haiku' not in capsys.readouterr().out
    _pi_lists_haiku(monkeypatch)
    assert sessions.main(['pi', 'models', 'set', 'haiku', '--tiers', 'mechanical'], {}, NOW) == 0  # clears it
    assert sessions.main(['pi', 'models'], {}, NOW) == 0
    assert 'TIER_UP haiku' in capsys.readouterr().out
    assert observe(state, 'haiku', 'probe:ccc', NOW + timedelta(hours=6)) == 'same'


def test_changes_outside_the_window_never_flap(state):
    _entries(state, haiku=('mechanical',))
    observe(state, 'haiku', 'probe:aaa', NOW)
    results = [observe(state, 'haiku', value, NOW + timedelta(hours=25 * step))
               for step, value in enumerate(('probe:bbb', 'probe:aaa', 'probe:bbb', 'probe:aaa'), start=1)]
    assert results == ['new', 'seen', 'seen', 'seen']


def test_track_record_counts_after_reset():
    lines = [{'kind': 'verdict', 'run': f'j{n}-1', 'model': 'haiku', 'tier': 'mechanical', 'verdict': 'accepted'}
             for n in range(1, 6)]
    lines.append({'kind': 'verdict', 'run': 'j1-2', 'model': 'sonnet', 'tier': 'mechanical', 'verdict': 'accepted'})
    lines.append({'kind': 'fingerprint', 'model': 'haiku', 'to': 'probe:bbb'})
    lines.append({'kind': 'verdict', 'run': 'j9-1', 'model': 'haiku', 'tier': 'mechanical', 'verdict': 'rejected'})
    assert track_record(lines) == {('haiku', 'mechanical', 'rejected'): 1, ('sonnet', 'mechanical', 'accepted'): 1}


def _ends(state, model, statuses):
    for number, status in enumerate(statuses, start=1):
        append_ledger(state, {'kind': 'end', 'run': f'j{number}-{model}', 'model': model, 'status': status})


def test_failure_rate_flag(state):
    _ends(state, 'other', ['failed'] * 20)
    assert failure_flag(state, 'haiku', NOW) is None  # no runs
    _ends(state, 'haiku', ['done'] * 10 + ['failed'] * 2 + ['done'] * 8)
    assert failure_flag(state, 'haiku', NOW) is None  # 0.2 up: under failRateJump 0.3
    _ends(state, 'other', ['done'] * 10)
    assert failure_flag(state, 'other', NOW) is None  # failure rate fell
    _ends(state, 'flaky', ['done'] * 10 + ['failed'] * 4 + ['done'] * 6)
    flag = failure_flag(state, 'flaky', NOW)
    assert flag is not None and 'flaky' in flag
    _ends(state, 'short', ['done'] * 10 + ['failed'] * 9)  # one window and 9 runs: no full window to compare
    assert failure_flag(state, 'short', NOW) is None


def _server(answers):
    calls = []

    def http_get(url, key, timeout):
        calls.append((url, key, timeout))
        answer = answers.get(url)
        if answer is None:
            raise OSError('nothing answers')
        status, body = answer
        return status, (json.dumps(body) if not isinstance(body, str) else body).encode('utf-8')
    return http_get, calls


def test_probe_llamacpp_props():
    models = (200, {'data': [{'id': 'qwen', 'owned_by': 'llamacpp'}]})
    http_get, calls = _server({BASE + '/models': models,
                               'http://127.0.0.1:8080/props': (200, {'model_path': '/m/qwen-7b.gguf'})})
    found = probe(BASE, 'k1', http_get)
    assert found == Fingerprint(('qwen',), (('model_path', '/m/qwen-7b.gguf'),))
    assert all(key == 'k1' and timeout <= 2 for _, key, timeout in calls)
    other, _ = _server({BASE + '/models': models,
                        'http://127.0.0.1:8080/props': (200, {'model_path': '/m/qwen-14b.gguf'})})
    swapped = probe(BASE, 'k1', other)
    assert swapped is not None and fingerprint_hash(swapped) != fingerprint_hash(found)
    assert fingerprint_hash(found) == fingerprint_hash(Fingerprint(('qwen',), (('model_path', '/m/qwen-7b.gguf'),)))


def test_probe_ollama_digest_and_vllm_root():
    http_get, _ = _server({'http://127.0.0.1:11434/v1/models': (200, {'data': [{'id': 'llama3:8b',
                                                                               'owned_by': 'library'}]}),
                           'http://127.0.0.1:11434/api/tags': (200, {'models': [{'name': 'llama3:8b',
                                                                                 'digest': 'sha256:abc'}]})})
    assert probe('http://127.0.0.1:11434/v1', None, http_get) == Fingerprint(
        ('llama3:8b',), (('digest:llama3:8b', 'sha256:abc'),))
    http_get, _ = _server({BASE + '/models': (200, {'data': [{'id': 'm', 'owned_by': 'vllm', 'root': '/w/m-v2'}]})})
    assert probe(BASE, None, http_get) == Fingerprint(('m',), (('root:m', '/w/m-v2'),))


def test_probe_nothing_distinguishing_none():
    plain = (200, {'data': [{'id': 'gpt-x', 'owned_by': 'openai'}]})
    http_get, _ = _server({BASE + '/models': plain, 'http://127.0.0.1:8080/api/tags': (404, 'not found')})
    assert probe(BASE, 'k1', http_get) is None
    http_get, _ = _server({})
    assert probe(BASE, 'k1', http_get) is None  # nothing answers
    http_get, _ = _server({BASE + '/models': (401, 'no key')})
    assert probe(BASE, None, http_get) is None
    http_get, _ = _server({BASE + '/models': (200, {'data': [{'id': 'q', 'owned_by': 'llamacpp'}]}),
                           'http://127.0.0.1:8080/props': (200, 'not json')})
    assert probe(BASE, 'k1', http_get) is None


def test_settings_written_on_first_use(state):
    path = state / fingerprint.FINGERPRINTS_FILE
    assert path.name == 'fingerprints.json' and not path.exists()
    assert failure_flag(state, 'haiku', NOW) is None
    assert json.loads(path.read_text(encoding='utf-8'))['settings'] == {
        'flapK': 3, 'flapWindowHours': 24, 'failWindowRuns': 10, 'failRateJump': 0.3}
    data = json.loads(path.read_text(encoding='utf-8'))
    data['settings']['flapK'] = 2  # the file's values rule, not the first-use ones
    path.write_text(json.dumps(data), encoding='utf-8')
    _entries(state, haiku=('mechanical',))
    observe(state, 'haiku', 'probe:aaa', NOW)
    assert observe(state, 'haiku', 'probe:bbb', NOW) == 'new'
    assert observe(state, 'haiku', 'probe:aaa', NOW) == 'seen'  # 2 changes: not more than flapK 2
    assert observe(state, 'haiku', 'probe:bbb', NOW) == 'unstable'
    assert json.loads(path.read_text(encoding='utf-8'))['settings']['flapK'] == 2
    path.write_text('{', encoding='utf-8')
    with pytest.raises(Refusal):
        observe(state, 'haiku', 'probe:aaa', NOW)  # damaged: refused, never a silent new baseline


def _settings(state):
    return json.loads((state / fingerprint.FINGERPRINTS_FILE).read_text(encoding='utf-8'))['settings']


def _flap(state, name, start):
    """Baseline, then flapK + 1 changes an hour apart: the last one makes `name` unstable."""
    observe(state, name, 'probe:v0', start)
    changes = _settings(state)['flapK'] + 1
    return [observe(state, name, f'probe:v{step % 2}', start + timedelta(hours=step)) for step in range(1, changes + 1)]


def test_flap_boundary_more_than_k(state):
    _entries(state, haiku=('mechanical',))
    results = _flap(state, 'haiku', NOW)
    assert 'unstable' not in results[:-1] and results[-1] == 'unstable'  # K changes: not; K + 1: unstable


def test_apply_caps_an_unstable_entry(state, monkeypatch, tmp_path):
    _entries(state, haiku=('mechanical',), sonnet=('mechanical',))
    _flap(state, 'haiku', NOW)
    _pi_lists_haiku(monkeypatch)
    given = [entry_data(ModelEntry(name, f'anthropic/claude-{name}', 'off', ('mechanical', 'bounded'), 1, (), ''))
             for name in ('haiku', 'sonnet')]
    (tmp_path / 'apply.json').write_text(json.dumps({'entries': given, 'budgets': {}}), encoding='utf-8')
    assert sessions.main(['pi', 'models', 'apply', str(tmp_path / 'apply.json')], {}, NOW) == 0
    assert _tiers(state, 'haiku') == ('mechanical',) and _tiers(state, 'sonnet') == ('mechanical', 'bounded')


def test_damaged_fingerprints_set_writes_nothing_list_still_lists(state, monkeypatch, tmp_path, capsys):
    _entries(state, haiku=('mechanical',))
    for number in range(1, 6):
        append_ledger(state, {'kind': 'verdict', 'run': f'j{number}-1', 'model': 'haiku', 'tier': 'mechanical',
                              'verdict': 'accepted'})
    (state / fingerprint.FINGERPRINTS_FILE).write_text('{', encoding='utf-8')
    before = (state / 'models.json').read_bytes()
    _pi_lists_haiku(monkeypatch)
    assert sessions.main(['pi', 'models', 'set', 'haiku', '--tiers', 'mechanical,bounded'], {}, NOW) != 0
    given = [entry_data(ModelEntry('haiku', 'anthropic/claude-haiku', 'off', ('mechanical', 'bounded'), 1, (), ''))]
    (tmp_path / 'apply.json').write_text(json.dumps({'entries': given, 'budgets': {}}), encoding='utf-8')
    assert sessions.main(['pi', 'models', 'apply', str(tmp_path / 'apply.json')], {}, NOW) != 0
    assert (state / 'models.json').read_bytes() == before
    capsys.readouterr()
    assert sessions.main(['pi', 'models'], {}, NOW) == 0
    out = capsys.readouterr().out
    assert 'haiku: anthropic/claude-haiku' in out and 'fingerprints' in out and 'unreadable' in out
    assert 'TIER_UP haiku' not in out  # unknown which entries are unstable: none suggested


def test_value_empty_after_sanitising_refused(state):
    """A control-only model name is no value: never stored as a bare `reply:`."""
    _entries(state, haiku=('mechanical',))
    with pytest.raises(ValueError):
        observe(state, 'haiku', 'reply:‮​', NOW)
    assert not (state / fingerprint.FINGERPRINTS_FILE).exists()


def test_reply_value_and_seen_list_capped(state, monkeypatch):
    _entries(state, haiku=('mechanical',))
    long = 'reply:' + '\u202e' + 'm' * 1000
    observe(state, 'haiku', long, NOW)
    stored = json.loads((state / fingerprint.FINGERPRINTS_FILE).read_text(encoding='utf-8'))['entries']['haiku']
    assert stored['reply']['current'] == sanitize(long)[:fingerprint.VALUE_STORED_MOST]
    assert '\u202e' not in stored['reply']['current']
    assert observe(state, 'haiku', long + 'tail', NOW) == 'same'  # past the cap: the same stored value
    monkeypatch.setattr(fingerprint, 'SEEN_MOST', 3)
    for step in range(5):
        observe(state, 'haiku', f'probe:p{step}', NOW + timedelta(hours=25 * step))
    stored = json.loads((state / fingerprint.FINGERPRINTS_FILE).read_text(encoding='utf-8'))['entries']['haiku']
    assert stored['probe']['seen'] == ['probe:p2', 'probe:p3', 'probe:p4']  # most recent kept
    assert observe(state, 'haiku', 'probe:p0', NOW + timedelta(hours=200)) == 'new'  # dropped: a lower-only reset


def test_probe_one_deadline(monkeypatch):
    clock = {'now': 100.0}
    monkeypatch.setattr(fingerprint, 'MONOTONIC', lambda: clock['now'])
    calls = []

    def slow(answers):
        def http_get(url, key, timeout):
            calls.append((url, timeout))
            clock['now'] += 1.5
            status, body = answers[url]
            return status, json.dumps(body).encode('utf-8')
        return http_get
    llama = slow({BASE + '/models': (200, {'data': [{'id': 'q', 'owned_by': 'llamacpp'}]}),
                  'http://127.0.0.1:8080/props': (200, {'no': 'path'})})
    assert probe(BASE, 'k1', llama) is None
    assert [url for url, _ in calls] == [BASE + '/models', 'http://127.0.0.1:8080/props']  # llama.cpp: no /api/tags
    assert calls[0][1] == fingerprint.PROBE_SECONDS and calls[1][1] == pytest.approx(fingerprint.PROBE_SECONDS - 1.5)
    calls.clear()
    clock['now'] += 0.6  # Ollama /models answers at 1.5 s; /api/tags would need the 0.5 s left: called with it
    ollama = slow({BASE + '/models': (200, {'data': [{'id': 'o'}]}), 'http://127.0.0.1:8080/api/tags': (200, {})})
    probe(BASE, None, ollama)
    assert calls[1][1] == pytest.approx(fingerprint.PROBE_SECONDS - 1.5)
    calls.clear()
    late = slow({BASE + '/models': (200, {'data': [{'id': 'o'}]})})
    monkeypatch.setattr(fingerprint, 'MONOTONIC', lambda: clock['now'] + (0 if not calls else 5))
    assert probe(BASE, None, late) is None and len(calls) == 1  # deadline passed: no further GET


def test_naive_now_is_utc(state):
    _entries(state, haiku=('mechanical',))
    naive = NOW.replace(tzinfo=None)
    observe(state, 'haiku', 'probe:aaa', NOW)
    assert observe(state, 'haiku', 'probe:bbb', naive + timedelta(hours=1)) == 'new'
    assert observe(state, 'haiku', 'probe:aaa', NOW + timedelta(hours=2)) == 'seen'
    stamps = json.loads((state / fingerprint.FINGERPRINTS_FILE).read_text(encoding='utf-8'))['entries']['haiku']
    assert all(datetime.fromisoformat(stamp).utcoffset() == timedelta(0) for stamp in stamps['probe']['changes'])
    assert failure_flag(state, 'haiku', naive) is None and len(notes(state, naive)) == 1


@pytest.mark.parametrize('broken', [
    {'entries': {'haiku': []}},
    {'entries': {'haiku': {'probe': {'seen': 'x', 'current': None, 'changes': []}}}},
    {'entries': {'haiku': {'probe': {'seen': [1], 'current': None, 'changes': []}}}},
    {'entries': {'haiku': {'probe': {'seen': ['probe:a'], 'current': 'probe:a', 'changes': ['not a time']}}}},
    {'entries': {'haiku': {'probe': {'seen': ['probe:a'], 'current': 3, 'changes': []}}}},
    {'entries': {'haiku': {'unstable': 'yes'}}},
    {'entries': {}, 'notes': [1]},
])
def test_damaged_record_shapes_refused(state, broken):
    (state / fingerprint.FINGERPRINTS_FILE).parent.mkdir(parents=True, exist_ok=True)
    (state / fingerprint.FINGERPRINTS_FILE).write_text(json.dumps(broken), encoding='utf-8')
    with pytest.raises(Refusal):
        observe(state, 'haiku', 'probe:b', NOW)
