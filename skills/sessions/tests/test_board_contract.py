"""The board contract (j46 B3): `board --json` against the coordinator mod's Board types in board.ts. The parser and
the check are tested here; conftest.py checks every board any test builds."""
import board_contract as contract

TS = """
// a comment: { not a type }
export type Kind = '' | 'user' | 'blocked'
export type Item = { id: number; name: string | null }
export type Thing = {
  label: string
  kind?: Kind // optional
  items: Item[]
  inner: { on: boolean; at: string | null } | null
  tags?: string[]
}
"""


def test_the_parser_reads_fields_optional_marks_arrays_unions_and_inline_objects():
    types = contract.parse(TS)
    assert sorted(types) == ['Item', 'Kind', 'Thing']
    thing = types['Thing']
    assert thing[0] == 'object' and sorted(thing[1]) == ['inner', 'items', 'kind', 'label', 'tags']
    assert thing[1]['kind'] == (True, ('ref', 'Kind'))
    assert thing[1]['items'] == (False, ('array', ('ref', 'Item')))
    assert thing[1]['inner'][1][0] == 'union'
    assert types['Kind'] == ('union', [('literal', ''), ('literal', 'user'), ('literal', 'blocked')])


def test_a_value_matching_its_type_has_no_problems():
    types = contract.parse(TS)
    value = {'label': 'x', 'kind': 'user', 'items': [{'id': 1, 'name': None}], 'inner': {'on': True, 'at': None}}
    assert contract.problems(value, ('ref', 'Thing'), types) == []
    assert contract.problems({**value, 'inner': None, 'tags': ['a']}, ('ref', 'Thing'), types) == []


def test_each_drift_is_named_by_its_path():
    types = contract.parse(TS)
    value = {'label': 3, 'kind': 'nobody', 'items': [{'id': 1, 'name': 'a', 'extra': 1}], 'inner': {'on': True},
             'renamed': 'x'}
    assert contract.problems(value, ('ref', 'Thing'), types) == [
        'Thing.label: a int where board.ts says string',
        "Thing.kind: 'nobody' where board.ts says '' | 'user' | 'blocked'",
        'Thing.items[0].extra: sessions.py writes it; board.ts has no such field',
        'Thing.inner.at: board.ts requires it; sessions.py leaves it out',
        'Thing.renamed: sessions.py writes it; board.ts has no such field',
    ]


def test_the_real_board_ts_holds_the_board_and_its_parts():
    types = contract.board_types()
    assert {'Board', 'BoardSession', 'BoardStatus', 'BoardJob', 'BoardBudget'} <= set(types)
    assert types['Board'][0] == 'object' and 'sessions' in types['Board'][1]


def test_the_real_board_ts_reads_a_sessions_park_as_optional_park_or_null():
    types = contract.board_types()
    assert types['BoardSession'][1]['park'] == (True, ('union', [('ref', 'Park'), ('ref', 'null')]))
    park = {'by': 'coordinator', 'since': '2026-10-06T19:30:00Z', 'until': None, 'reason': 'review'}
    assert contract.problems(park, ('ref', 'Park'), types) == []
    assert contract.problems({**park, 'by': 'user'}, ('ref', 'Park'), types) == [
        "Park.by: 'user' where board.ts says 'coordinator' | 'self'"]


def test_fields_ahead_of_board_ts_are_checked_by_the_contract_until_board_ts_has_them(monkeypatch):
    # j161 ruling R6: a field is written before board.ts names it; a field board.ts has wins over AHEAD
    monkeypatch.setitem(contract.AHEAD, 'Board.triage', ('ref', 'unknown'))
    types = contract.parse('export type Board = { sessions: BoardSession[] }\nexport type BoardSession = { id: string }\n')
    assert contract.problems({'sessions': [], 'triage': {'a': 1}}, ('ref', 'Board'), types) == []
    assert contract.problems({'sessions': [], 'other': 1}, ('ref', 'Board'), types) == [
        'Board.other: sessions.py writes it; board.ts has no such field']


def test_the_real_board_ts_types_the_j161_work_fields():
    types = contract.board_types()
    bars = [{'id': 'a', 'name': None, 'space': None, 'work': 1, 'ready': 0, 'openMe': False}]
    assert contract.problems(bars, ('array', ('ref', 'BoardClosedBar')), types) == []
    assert contract.problems([{**bars[0], 'openMe': 'yes'}], ('array', ('ref', 'BoardClosedBar')), types) == [
        "(value)[0].openMe: 'yes' where board.ts says boolean"]
    assert types['Board'][1]['closedBars'] == (True, ('array', ('ref', 'BoardClosedBar')))
    for name in ('work', 'ready'):
        assert types['BoardSession'][1][name] == (True, ('ref', 'number'))
        assert types['BoardGone'][1][name] == (True, ('ref', 'number'))
    assert types['BoardSession'][1]['canClose'] == (True, ('ref', 'boolean'))
    assert types['BoardGone'][1]['openMe'] == (True, ('ref', 'boolean'))


def test_the_real_board_ts_types_user_quiet_minutes():
    # j169 final review I1: the mod's close retry wait (sessions.py USER_QUIET_MINUTES), optional for older boards
    assert contract.board_types()['Board'][1]['userQuietMinutes'] == (True, ('ref', 'number'))
