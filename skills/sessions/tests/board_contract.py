"""The board contract (j46 B3, doctrine for Robin 2026-10-15): `sessions.py board --json` against the Board types the
coordinator mod reads (mods/coordinator/hooks/board.ts). Both sides define the shape; a field renamed on one side
leaves the mod reading nothing, silently. Reads the subset of TypeScript board.ts uses: object types, `?`, arrays,
unions, string literals, named types."""
import re
from pathlib import Path

BOARD_TS = Path(__file__).resolve().parents[3] / 'mods' / 'coordinator' / 'hooks' / 'board.ts'
TOKEN = re.compile(r"\s*(?:(\w+)|('[^']*')|(.))", re.S)
PRIMITIVES = {'string': str, 'number': (int, float), 'boolean': bool}
# j161 ruling R6: fields sessions.py writes before board.ts has them, by parent and field (`_ahead`: a board under
# another type, `here`'s session too), typed here until then; once board.ts names a field, board.ts's type is the one
# checked.
_TEXT_OR_NULL = ('union', [('ref', 'string'), ('ref', 'null')])
AHEAD: dict[str, tuple] = {
    # spec D2 [I1]: bound Antigravity rows beside sessions[]; the mod renders them in a later task
    'Board.antigravity': ('array', ('object', {
        'name': (False, ('ref', 'string')), 'id': (False, ('ref', 'string')), 'status': (False, _TEXT_OR_NULL),
        'seenAt': (False, _TEXT_OR_NULL), 'busy': (False, ('ref', 'boolean')),
        'quietSeconds': (False, ('union', [('ref', 'number'), ('ref', 'null')])), 'open': (False, ('ref', 'number')),
        'place': (False, _TEXT_OR_NULL)})),
}
# Pi sessions spec D1 [m5]: bound Pi rows, an `antigravity[]` item's keys + model, costToday; the mod renders them later
AHEAD['Board.piSessions'] = ('array', ('object', {
    **AHEAD['Board.antigravity'][1][1], 'model': (False, _TEXT_OR_NULL),
    'costToday': (False, ('union', [('ref', 'number'), ('ref', 'null')])),
    'noExtension': (False, ('ref', 'boolean')), 'role': (False, _TEXT_OR_NULL)}))  # Pi spec D5: refused for a missing extension mark since its start
# the seat's offer; the extension reads it, board.ts not yet
_SEAT = {**{name: (False, ('ref', 'string')) for name in ('to', 'tool', 'name')}, 'pressed': (False, ('ref', 'boolean'))}
AHEAD['Board.seat'] = ('object', {
    'open': (False, ('union', [('object', {**_SEAT, 'ends': (False, ('ref', 'string'))}), ('ref', 'null')])),
    'last': (False, ('union', [('object', {**_SEAT, 'letIn': (False, _TEXT_OR_NULL), 'by': (False, ('ref', 'string')),
                                           'at': (False, ('ref', 'string')), 'why': (False, _TEXT_OR_NULL)}),
                               ('ref', 'null')]))})
# j614 S6 T1: one read model of every chat (sessions_chat_view.as_json); the mod reads it from T3 on
_CHAT = ('object', {
    'row': (False, ('ref', 'string')), 'tool': (False, ('ref', 'string')), 'role': (False, _TEXT_OR_NULL),
    'holder': (False, ('ref', 'boolean')), 'open': (False, ('ref', 'boolean')), 'busy': (False, ('ref', 'boolean')),
    'since': (False, _TEXT_OR_NULL), 'seenAt': (False, _TEXT_OR_NULL),
    'processes': (False, ('union', [('array', ('array', ('union', [('ref', 'number'), ('ref', 'null')]))),
                                    ('ref', 'null')])),
    'quality': (False, ('ref', 'string')), 'question': (False, _TEXT_OR_NULL), 'askedAt': (False, _TEXT_OR_NULL),
    'member': (True, _TEXT_OR_NULL)})  # T3: the role member it joins (board chats[]; here's chat is one of them)
AHEAD['Board.chats'] = ('array', _CHAT)
AHEAD['Here.chat'] = ('union', [_CHAT, ('ref', 'null')])
# j614 S6 T3: a role member's chat (sessions_role_lines.CHAT_STATES); `row` null for Claude (a conversation id)
AHEAD['members.row'] = _TEXT_OR_NULL
AHEAD['members.state'] = ('ref', 'string')
_PARENTS = {'board': 'Board', 'session': 'sessions'}  # DashboardData.board, Here.session
# j404 task 7: route D's sessions (sessions_nesting tab_data); the extension reads it, the mod not yet
AHEAD.update({f'{parent}.terminalTab': ('ref', 'boolean') for parent in ('sessions', 'notRunning', 'closedBars')})

# a busy chat with no step for long; decide.ts reads it untyped
AHEAD.update({f'{parent}.quietSince': ('ref', 'string') for parent in ('sessions', 'coordinator')})


def _ahead(path: str, key: str):
    parent = re.sub(r'\[\d+\]', '', path).split('.')[-1]
    return AHEAD.get(f'{_PARENTS.get(parent, parent)}.{key}')


def _tokens(text: str) -> list[str]:
    text = re.sub(r'//[^\n]*', '', text)
    out = []
    for word, literal, mark in TOKEN.findall(text):
        token = word or literal or mark
        if token.strip():
            out.append(token)
    return out


class _Parser:
    def __init__(self, tokens: list[str]):
        self.tokens, self.at = tokens, 0

    def peek(self, ahead: int = 0) -> str | None:
        return self.tokens[self.at + ahead] if self.at + ahead < len(self.tokens) else None

    def take(self, expected: str | None = None) -> str:
        token = self.tokens[self.at]
        if expected is not None and token != expected:
            raise ValueError(f'expected {expected!r} at token {self.at}, found {token!r}')
        self.at += 1
        return token

    def expr(self):
        if self.peek() == '|':
            self.take()
        options = [self.term()]
        while self.peek() == '|':
            self.take()
            options.append(self.term())
        return options[0] if len(options) == 1 else ('union', options)

    def term(self):
        node = self.primary()
        while self.peek() == '[' and self.peek(1) == ']':
            self.take()
            self.take()
            node = ('array', node)
        return node

    def primary(self):
        token = self.take()
        if token == '{':
            fields = {}
            while self.peek() != '}':
                name = self.take()
                optional = self.peek() == '?'
                if optional:
                    self.take()
                self.take(':')
                fields[name] = (optional, self.expr())
                while self.peek() in (';', ','):
                    self.take()
            self.take('}')
            return ('object', fields)
        if token == '(':
            node = self.expr()
            self.take(')')
            return node
        if token.startswith("'"):
            return ('literal', token[1:-1])
        return ('ref', token)


def parse(text: str) -> dict:
    """`export type NAME = ...` in the text, by name."""
    tokens = _tokens(text)
    types = {}
    for at, token in enumerate(tokens):
        if token == 'export' and tokens[at + 1:at + 2] == ['type'] and tokens[at + 3:at + 4] == ['=']:
            parser = _Parser(tokens)
            parser.at = at + 4
            types[tokens[at + 2]] = parser.expr()
    return types


def board_types() -> dict:
    return parse(BOARD_TS.read_text(encoding='utf-8'))


def _said(node) -> str:
    kind = node[0]
    if kind == 'union':
        return ' | '.join(_said(option) for option in node[1])
    if kind == 'literal':
        return repr(node[1])
    if kind == 'array':
        return f'{_said(node[1])}[]'
    return 'object' if kind == 'object' else node[1]


def _fits(value, node, types) -> bool:
    """Whether the value is of the node's kind, at its top level (an object, a list, a primitive, a literal)."""
    kind = node[0]
    if kind == 'ref' and node[1] in types:
        return _fits(value, types[node[1]], types)
    if kind == 'union':
        return any(_fits(value, option, types) for option in node[1])
    if kind == 'literal':
        return value == node[1]
    if kind == 'array':
        return isinstance(value, list)
    if kind == 'object':
        return isinstance(value, dict)
    if node[1] == 'null':
        return value is None
    want = PRIMITIVES.get(node[1])
    if want is None:
        return True  # a type board.ts names but does not define here: not this check's to judge
    return isinstance(value, want) and not (want is not bool and isinstance(value, bool))


def problems(value, node, types, path: str | None = None) -> list[str]:
    """Each place the value and the type part ways, by its path: a field one side has and the other lacks, a value
    of another kind."""
    if node[0] == 'ref' and node[1] in types:
        return problems(value, types[node[1]], types, path or node[1])
    path = path or '(value)'
    if node[0] == 'union':
        if not _fits(value, node, types):
            return [f'{path}: {_kind(value)} where board.ts says {_said(node)}']
        fitting = [option for option in node[1] if _fits(value, option, types)]
        return problems(value, fitting[0], types, path) if len(fitting) == 1 else []
    if not _fits(value, node, types):
        return [f'{path}: {_kind(value)} where board.ts says {_said(node)}']
    out: list[str] = []
    if node[0] == 'array':
        for index, item in enumerate(value):
            out += problems(item, node[1], types, f'{path}[{index}]')
    elif node[0] == 'object':
        fields = node[1]
        for key in value:  # in the value's own order, then what it lacks
            ahead = _ahead(path, key)
            if key not in fields and ahead is not None:
                out += problems(value[key], ahead, types, f'{path}.{key}')
            elif key not in fields:
                out.append(f'{path}.{key}: sessions.py writes it; board.ts has no such field')
            else:
                out += problems(value[key], fields[key][1], types, f'{path}.{key}')
        out += [f'{path}.{key}: board.ts requires it; sessions.py leaves it out'
                for key, (optional, _) in fields.items() if not optional and key not in value]
    return out


def _kind(value) -> str:
    if isinstance(value, str):
        return repr(value)
    return 'null' if value is None else f'a {type(value).__name__}'


def board_problems(board: dict) -> list[str]:
    return problems(board, ('ref', 'Board'), board_types())
