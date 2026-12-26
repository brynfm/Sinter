"""harness/antigravity/guard_lexer.py, guard.py's shell lexer (j452): stdlib shlex.shlex.read_token grows its token by `self.token +=`
on an attribute, no in-place str append: a long word cost O(n^2) (4x length -> about 8x time). LinearShellLexer
gathers it in a list. Pins: linear growth (tests/growth.py), and the same tokens, errors and end state as stdlib shlex
on every input: the existing guard test texts plus seeded random ones."""
# testing-select: reads tests/test_antigravity_guard*.py
import ast
import importlib.util
import random
import shlex

import pytest

from growth import growth, growth_bound, times
from helpers import ROOT

GUARD_PATH = ROOT / 'harness' / 'antigravity' / 'guard.py'
_spec = importlib.util.spec_from_file_location('guard', GUARD_PATH)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

BACKSLASH = chr(92)


# One token each, about 400k characters at full: scale 1 = 50k, scale 8 = 400k. Timed on segments(), the POSIX
# parse: in the whole judge other stages hide the lexer's share (escapes: x5.2 judged, x8.0 parsed, before j452).
# Factor 8: stdlib shlex (cee71968) shows x7.5-9.5 at 4, x25-40 at 8.
LONG_TOKENS = [
    pytest.param(lambda size: 'echo ' + times('a', 400000 * size), id='word'),
    pytest.param(lambda size: 'echo "' + times('a', 400000 * size) + '"', id='double-quoted'),
    pytest.param(lambda size: "echo '" + times('a', 400000 * size) + "'", id='single-quoted'),
    pytest.param(lambda size: 'echo ' + times(BACKSLASH + 'a', 200000 * size), id='escapes'),
    pytest.param(lambda size: 'echo "' + times(BACKSLASH + '"' + BACKSLASH + 'a', 100000 * size) + '"',
                 id='escapes-in-quotes'),
    pytest.param(lambda size: 'echo ' + times('>', 400000 * size), id='punctuation-run'),
]


@pytest.mark.parametrize('shape', LONG_TOKENS)
def test_a_long_token_is_lexed_in_linear_time(shape):
    single, scaled, ratio = growth(shape, guard.segments, 8)
    assert ratio < growth_bound(8), (single, scaled)


def _lexed(lexer_class, text, posix, punctuation_chars, whitespace_split):
    """Every token, then the error (type, text) if any, and the lexer's end state."""
    lexer = lexer_class(text, posix=posix, punctuation_chars=punctuation_chars)
    lexer.whitespace_split = whitespace_split
    tokens = []
    error = None
    try:
        for token in lexer:
            tokens.append(token)
    except ValueError as raised:
        error = (type(raised), str(raised))
    return tokens, error, lexer.lineno, lexer.token, lexer.state


def _test_file_texts():
    """Every string constant in the guard's test files, and each with `@` as a backslash (their convention)."""
    texts = set()
    for path in sorted((ROOT / 'tests').glob('test_antigravity_guard*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                texts.update((node.value, node.value.replace('@', BACKSLASH)))
    return sorted(texts)


def _random_texts(count, seed):
    """Short texts over quotes, escapes, comments, newlines, operators and word characters."""
    alphabet = ['a', 'b', 'Z', '9', 'é', ' ', ' ', '\t', '\n', '"', "'", BACKSLASH, BACKSLASH, '#', ';', '&', '|',
                '(', ')', '<', '>', '~', '-', '.', '/', '*', '?', '=', '$', '`', '{', '}', '!', ',']
    rng = random.Random(seed)
    return [''.join(rng.choice(alphabet) for _ in range(rng.randrange(0, 32))) for _ in range(count)]


def test_the_guard_texts_lex_as_stdlib_shlex():
    """The guard's setting (posix, punctuation_chars=True) in both whitespace_split modes, on the test texts."""
    texts = _test_file_texts()
    assert len(texts) > 500  # the corpus is really read
    for text in texts + [guard.FD_BEFORE_REDIRECT.sub('', text) for text in texts]:
        for whitespace_split in (True, False):
            expected = _lexed(shlex.shlex, text, True, True, whitespace_split)
            assert _lexed(guard.LinearShellLexer, text, True, True, whitespace_split) == expected, text


@pytest.mark.parametrize('posix', [True, False])
@pytest.mark.parametrize('punctuation_chars', [True, False, '();'])
@pytest.mark.parametrize('whitespace_split', [True, False])
def test_random_texts_lex_as_stdlib_shlex(posix, punctuation_chars, whitespace_split):
    """Every setting shlex has, on seeded random texts: errors and partial tokens included."""
    errors = 0
    for text in _random_texts(1500, 452):
        expected = _lexed(shlex.shlex, text, posix, punctuation_chars, whitespace_split)
        errors += expected[1] is not None
        assert _lexed(guard.LinearShellLexer, text, posix, punctuation_chars, whitespace_split) == expected, text
    assert errors  # unclosed quotes and trailing escapes are in the corpus


def test_segments_uses_the_linear_lexer(monkeypatch):
    """The guard's parse goes through LinearShellLexer, never stdlib shlex.shlex's own read_token."""
    def refuse(self):
        raise AssertionError('stdlib read_token called')
    monkeypatch.setattr(shlex.shlex, 'read_token', refuse)
    assert guard.segments('echo "a b" | python -c x') == [(['echo', 'a b'], False), (['python', '-c', 'x'], True)]
