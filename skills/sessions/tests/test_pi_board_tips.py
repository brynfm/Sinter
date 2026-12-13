"""G9. Only a Pi-owned completed job and its recorded commit can supply a tip."""
from pathlib import Path
from types import SimpleNamespace

import sessions_board_outside as board


TODAY = '2026-12-13T00:00:00Z'
TOMORROW = '2026-12-14T00:00:00Z'
PI = SimpleNamespace(name='pi:mapper', session_id='pi-123')
TIP = '0123456789abcdef' * 2 + '12345678'


def job(number=7, **fields):
    return dict(id=number, owner_id=PI.session_id, closed_at=TODAY, closed_how='done',
                title='pi:fake ' + 'f' * 40, text='untrusted') | fields


def test_only_bound_pi_completions_today_supply_tips(monkeypatch):
    conn = object()
    rows = [job(), job(8, closed_at=None), job(9, closed_how='dropped'),
            job(10, closed_at='2026-12-12T23:59:59Z'), job(11, owner_id='ag-123'),
            job(12, owner_id='pi-unbound'), job(13, owner_id='pi-bad'),
            job(14, closed_at=TOMORROW)]

    def facts(source, numbers):
        assert source is conn and list(numbers) == [7]
        return {7: {'committed': {'count': 2, 'last': TIP}}}

    monkeypatch.setattr(board.store, 'job_facts', facts)
    bad = SimpleNamespace(name='pi:bad\ntext', session_id='pi-bad')
    lines = board.pi_tip_lines(conn, [PI, bad], rows, TODAY, TOMORROW)
    assert lines == ['Pi job done today  j7  pi:mapper  committed 0123456789ab']
    assert board.pi_tip_lines(conn, [], rows, TODAY, TOMORROW) == []
    assert board.pi_tip_lines(conn, [PI], rows[1:], TODAY, TOMORROW) == []


def test_missing_short_or_malformed_tip_is_silent(monkeypatch):
    records = [{}, {'tested': {}}, {'committed': {'last': TIP[:12]}},
               {'committed': {'last': TIP + '\n'}}, {'committed': {'last': None}},
               {'committed': {'last': 'g' * 40}}]
    monkeypatch.setattr(board.store, 'job_facts', lambda *_: dict(enumerate(records, 1)))
    assert board.pi_tip_lines(None, [PI], [job(i) for i in range(1, 8)], TODAY, TOMORROW) == []


def test_tip_summary_is_recent_bounded_and_deduplicated(monkeypatch):
    def facts(_, numbers):
        return {i: {'committed': {'last': f'{min(5, i):x}' * 40}} for i in numbers}

    monkeypatch.setattr(board.store, 'job_facts', facts)
    rows = [job(i) for i in (5, 6, 3, 4, 2, 1)]
    rows[-1]['closed_at'] = '2026-12-13T01:00:00Z'
    lines = board.pi_tip_lines(None, [PI], rows, TODAY, TOMORROW)
    assert [line.split()[4] for line in lines[:-1]] == ['j1', 'j6', 'j4']
    assert lines[-1] == '  +2 more Pi commits (board --json)'


def test_coordinator_delegates_pi_landing_within_word_limit():
    words = (Path(__file__).parents[1] / 'skill' / 'coordinator.md').read_text(encoding='utf-8').split()
    assert len(words) <= 2000
    assert 'Delegate Pi commit verification and approved landing to Claude (`pi-sessions.md`).' in ' '.join(words)
