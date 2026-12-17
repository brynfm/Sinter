"""The bash reader's text pass (read_bash), for guard_shell.py (j590 M4: split from it). One pass: line continuations
joined; `#` a comment only at a word's start (j509 FR-C1), elsewhere escaped for shlex; each unquoted newline ->
NEWLINE_MARK, a command's end; each heredoc operator -> `<<` and a marker word, its body lines dropped (a body is text,
never a command), an unquoted delimiter's body substitutions kept to judge (FR-I1); each substitution (`$(...)`,
backticks, `<(...)`; in "..." too) -> a marker word, its text a command line of its own (shell.ts Word.subs). Port of
mods/guard/hooks/shell.ts heredocOps, stripHeredocs and brackets.ts requoted, closeOf.
guard.py loads this file by path after guard_claudefiles.py and before guard_shell.py, which takes it from sys.modules
(never the cwd)."""
import collections
import itertools
import re

from guard_claudefiles import ansi_c, end_of_ansi_c

BACKSLASH = chr(92)
MARKER = chr(1)  # a heredoc's marker word: MARKER call.index MARKER, unique per read_bash call
NEWLINE_MARK = chr(2)  # an unquoted newline, as a word of its own
SUB_MARK = chr(3)  # a substitution's marker, inside its word: SUB_MARK call.index SUB_MARK, unique per read_bash call
PAREN_OPEN = chr(4)  # an unquoted operator `(`, a word of its own (shlex glued `;(` into one word: J-I1)
PAREN_CLOSE = chr(5)  # ... and `)`: a group's end when one is open, else a case pattern's (a separator)
_MARKS_AS_TEXT = str.maketrans({mark: '?' for mark in (MARKER, NEWLINE_MARK, SUB_MARK, PAREN_OPEN, PAREN_CLOSE)})
_B = re.escape(BACKSLASH)
_DELIMITER_STOPS = " \t\n\r\f\v;&|<>()'" + '"' + BACKSLASH + MARKER + NEWLINE_MARK
# shell.ts HEREDOC: `<<` or `<<-`, blanks, then one word of plain, `'...'`, `$'...'`, `"..."`, `$"..."` and `\x` parts;
# _delimiter_end adds each balanced `$(...)` (J-M1)
HEREDOC = re.compile('<<(-?)[ \t]*')
_DELIMITER_PARTS = re.compile('(?:' + '|'.join([
    "'[^'\n]*'",
    "[$]'(?:[^'" + _B + "\n]|" + _B + ".)*'",
    '[$]?"(?:[^"' + _B + '\n]|' + _B + '.)*"',
    _B + '.',
    '(?![$][(])[^' + re.escape(_DELIMITER_STOPS) + ']',
]) + ')*')
MAX_DELIMITER_SUBSTITUTION = 256  # J-M1: a longer `$(...)` in a delimiter ends the word at its `$`; keeps it linear
_QUOTING = re.compile("['" + '"' + _B + ']')  # FR-I1: a delimiter without one runs its body's substitutions
_PLAIN_OUTSIDE = re.compile('[^' + re.escape(BACKSLASH + "`'" + '"#<>()$;&|} \t\n') + ']+')
_PLAIN_IN_DOUBLE = re.compile('[^' + re.escape(BACKSLASH + '"$`}') + ']+')
_WORD_ENDS = frozenset(' \t;&|<>')  # a blank or operator character: a word starts after it
_BRACE_ESCAPED = _WORD_ENDS  # ... text inside an unquoted `${...}` (RR-C1; `<<` there no heredoc: RR-M2)
_CALLS = itertools.count()
# j590 (RR-M6): unquoted reserved words a command follows; dropped from argv (`do python` runs python)
KEYWORDS_BEFORE_COMMAND = frozenset({'{', '!', 'then', 'do', 'else', 'elif', 'if', 'while', 'until', 'time'})
_CASE_WORD_END = frozenset(' \t\n;&|()<>')  # a `case`/`in`/`esac` word ends here (F-B5)
_BEFORE_COMMAND = frozenset(';&|(\n')  # a command starts after one


def _end_of_backtick(text, at):
    """Index of the backtick closing one before `at` (a backslash escapes the next character), or -1."""
    while at < len(text):
        if text[at] == BACKSLASH:
            at += 2
        elif text[at] == '`':
            return at
        else:
            at += 1
    return -1


def _hashes_escaped(span):
    """A backtick span for shlex: each `#` escaped (bash ends a comment in it at the closing backtick; shlex would
    read one to the line's end and hide the rest)."""
    if '#' not in span:
        return span
    out = []
    at = 0
    while at < len(span):
        step = 2 if span[at] == BACKSLASH else 1
        out.append(BACKSLASH + '#' if span[at] == '#' else span[at:at + step])
        at += step
    return ''.join(out)


def _backtick_text(inner, in_double=False):
    """The command a backtick span runs: a backslash drops before `$`, a backtick or a backslash (in "...": a `"`
    too), else stays."""
    escaped = ('$', '`', BACKSLASH, '"') if in_double else ('$', '`', BACKSLASH)
    out = []
    at = 0
    while at < len(inner):
        dropped = inner[at] == BACKSLASH and inner[at + 1:at + 2] in escaped
        out.append(inner[at + 1] if dropped else inner[at])
        at += 2 if dropped else 1
    return ''.join(out)


def close_of(text, at):
    """Index of the `)` closing a `$(` whose text starts at `at`, as bash reads it (escapes, quotes, backticks, plain
    parens and `"$(...)"` inside skipped), or -1. brackets.ts closeOf and endOfDouble, with a stack: a crafted nesting
    meets no recursion limit."""
    levels = [0]  # per open `$(`: its open plain parens; -1 = inside "..."
    while at < len(text):
        char = text[at]
        if char == BACKSLASH:
            at += 2
            continue
        if char == '`':
            end = _end_of_backtick(text, at + 1)
            if end < 0:
                return -1
            at = end + 1
            continue
        if levels[-1] < 0:
            if char == '"':
                levels.pop()
            elif char == '$' and text[at + 1:at + 2] == '(':
                levels.append(0)
                at += 1
        elif char == "'" or (char == '$' and text[at + 1:at + 2] == "'"):
            end = text.find("'", at + 1) if char == "'" else end_of_ansi_c(text, at + 2)
            if end < 0:
                return -1
            at = end
        elif char == '"':
            levels.append(-1)
        elif char == '(':
            levels[-1] += 1
        elif char == ')':
            if levels[-1]:
                levels[-1] -= 1
            else:
                levels.pop()
                if not levels:
                    return at
        at += 1
    return -1


def body_substitutions(body):
    """The command texts bash runs in a heredoc body under an unquoted delimiter: each `$(...)` and backtick span, in
    order, up to one that never closes (bash stops there). brackets.ts requoted (FR-I1)."""
    found = []
    at = 0
    while at < len(body):
        char = body[at]
        if char == BACKSLASH:
            at += 2
            continue
        if char == '$' and body[at + 1:at + 2] == '(':
            end = close_of(body, at + 2)
            if end < 0:
                break
            found.append(body[at + 2:end])
        elif char == '`':
            end = _end_of_backtick(body, at + 1)
            if end < 0:
                break
            found.append(_backtick_text(body[at + 1:end]))
        else:
            at += 1
            continue
        at = end + 1
    return found


def unquoted(word):
    """A heredoc delimiter as bash compares it: quotes removed, `$'...'` decoded, no expansion (`<<E"O"F` waits for
    `EOF`). ansic.ts unquoted."""
    out = []
    at = 0
    while at < len(word):
        char = word[at]
        following = word[at + 1:at + 2]
        if char == "'" or (char == '$' and following == "'"):
            end = word.find("'", at + 1) if char == "'" else end_of_ansi_c(word, at + 2)
            stop = len(word) if end < 0 else end
            out.append(word[at + 1:stop] if char == "'" else ansi_c(word[at + 2:stop]))
            at = stop + 1
        elif char == '"' or (char == '$' and following == '"'):
            at += 1 if char == '"' else 2
            while at < len(word) and word[at] != '"':
                pair = word[at] == BACKSLASH and word[at + 1:at + 2] in ('$', '`', '"', BACKSLASH)
                out.append(word[at + 1] if pair else word[at])
                at += 2 if pair else 1
            at += 1
        else:
            out.append(following if char == BACKSLASH else char)
            at += 2 if char == BACKSLASH else 1
    return ''.join(out)


def _delimiter_end(text, at):
    """End of the heredoc delimiter word at `at` (`at`: none): shell.ts HEREDOC parts, and each balanced `$(...)` on
    its line, as bash's word takes it (J-M1: `<<$(x)` waits for a `$(x)` line, unexpanded)."""
    end = _DELIMITER_PARTS.match(text, at).end()
    while text.startswith('$(', end):
        window = text[end + 2:end + 2 + MAX_DELIMITER_SUBSTITUTION]
        close = close_of(window, 0)
        if close < 0 or '\n' in window[:close]:
            return end + 1  # the `$` alone, as before
        end = _DELIMITER_PARTS.match(text, end + 3 + close).end()
    return end


def _body_line(text, at, joined):
    """(line, index past it, [(offset in line, index in text)] per piece) of the body line at `at`. joined (an unquoted
    delimiter): an odd backslash run before the newline joins the next line, both dropped, as bash reads it (J-M1)."""
    size = len(text)
    line, pieces, length = [], [], 0
    while True:
        end = text.find('\n', at)
        end = size if end < 0 else end
        piece = text[at:end]
        more = joined and end < size and (len(piece) - len(piece.rstrip(BACKSLASH))) % 2
        piece = piece[:-1] if more else piece
        pieces.append((length, at))
        line.append(piece)
        length += len(piece)
        at = min(end + 1, size)
        if not more:
            return ''.join(line), at, pieces


def _past_bodies(text, at, pending, bodies):
    """Index past the bodies of the pending heredocs, each taken off `pending` as read in order from `at`: each to its
    delimiter's line (lines joined as bash joins them, then `<<-` drops leading tabs; no blank dropped: J-M1, where
    shell.ts trims trailing blanks), one never closed to the end; bodies[its marker] = _body(). In `$(` (J-C1, RR-I1)
    a line starting with the word and holding a `)` after it ends the body there (bash 5.2's make_here_document): the
    rest of that line is shell text, the later heredocs stay pending for the next newline."""
    size = len(text)
    while pending:  # a deque, read from the left: an early end leaves the rest in place (linear)
        _start, _out, _index, _written, strip, word, quoted, marker, inside = pending.popleft()
        first = body_end = at
        while at < size:
            body_end = at
            line, at, pieces = _body_line(text, at, not quoted)
            stripped = line.lstrip('\t') if strip else line
            if inside and stripped.startswith(word) and ')' in stripped[len(word):]:
                bodies[marker] = _body(text[first:body_end], quoted)
                past = len(line) - len(stripped) + len(word)
                offset, place = next(piece for piece in reversed(pieces) if piece[0] <= past)
                return place + past - offset
            if stripped == word:
                break
        else:
            body_end = at
        bodies[marker] = _body(text[first:body_end], quoted)
    return at


def _body(body, quoted):
    """bodies' entry: (command texts it runs (FR-I1; quoted delimiter: none), the body: a fed runner's program)."""
    return ([] if quoted else body_substitutions(body)), body


Heredoc = collections.namedtuple('Heredoc', 'start out index written strip word quoted marker inside')
Heredoc.__doc__ = """A heredoc on this line, body not read yet: where its `<<` starts, its level's out and its place
there (written goes back there when a `))` shows the `<<` was a shift), strip leading tabs (`<<-`), the delimiter word,
quoted (no body substitutions), its marker, inside a `$(`."""


class Arithmetic:
    """An open `$((` or `((` (RR-C4): where it starts, plain parens open in it, whether a word starts past its `))`,
    and the out index of a `$((`'s inner `(` piece (RR-M1; j590: at 0 of the level it opened) or, j590, of a `((`
    piece (None in aa6ff618's reading). No `))` -> bash's groups: `$( (` / `( (`."""
    __slots__ = ('start', 'parens', 'word_after', 'inner')

    def __init__(self, start, word_after, inner):
        self.start, self.parens, self.word_after, self.inner = start, 0, word_after, inner


def _command_start(text, at, floor, after_pattern):
    """Whether a word at `at` starts a command (F-B5: `case`, `esac`): back to the level's start (`floor`), an operator
    (a pattern's `)` when after_pattern) past blanks and reserved words each at a command's start. Walks back over the
    reserved words before it once: linear."""
    while True:
        while at > floor and text[at - 1] in ' \t':
            at -= 1
        if at <= floor or text[at - 1] in _BEFORE_COMMAND or (after_pattern and text[at - 1] == ')'):
            return True
        word_start = at
        while word_start > floor and text[word_start - 1] not in _CASE_WORD_END:
            word_start -= 1
        if text[word_start:at] not in KEYWORDS_BEFORE_COMMAND:
            return False
        at = word_start


def _case_word(text, at, end, cases, parens, floor):
    """F-B5: cases [state, parens], innermost last: `case` at a command start opens, `in` -> 'pattern',
    `esac` closes."""
    word = text[at:end]
    if (end < len(text) and text[end] not in _CASE_WORD_END) or word not in ('case', 'in', 'esac'):
        return
    after_pattern = bool(cases) and cases[-1][0] == 'body'
    if word == 'case' and _command_start(text, at, floor, after_pattern):
        cases.append(['head', parens])
    elif word == 'in' and cases and cases[-1][0] == 'head':
        cases[-1][0] = 'pattern'
    elif word == 'esac' and cases and (cases[-1][0] == 'pattern' or _command_start(text, at, floor, after_pattern)):
        cases.pop()


def read_bash(command, j590=False):
    """(text for shlex, {heredoc marker: ([command texts its body runs], body)}, {substitution marker: (its text, read
    anew)}):
    the module docstring's pass, each character once. Each `$(...)`, `<(...)`, `>(...)` (in "..." too: `$(` only)
    and backtick span -> a marker inside its word (SUB_MARK); a `$(` level's text is read in this same pass as a
    command line of its own (fresh quote state: `"$(cat <<EOF"`; heredoc bodies inside it dropped, so a body line
    never closes it); a backtick span's text, bash's escapes dropped, is read anew. Quotes are followed across lines.
    `<<` is no operator inside quotes or a `$((...))` / `((...))` closed on its line (one still open at the line's end
    is a subshell or text: shell.ts M7; its parens count on to its `))`). A substitution never closed ends at the
    text's end. CRs dropped (Git Bash). j590 False: aa6ff618's reading, exactly. j590: `$((` opens a level (no `))`:
    `$( (`, FR-M3), `((` with no `))` two groups; a nested `"` in a quoted `${` escaped for shlex (RR-M3); a case
    pattern's `)` no group's or `$(`'s end (F-B5)."""
    text = command.replace('\r', '').translate(_MARKS_AS_TEXT)
    size = len(text)
    call = next(_CALLS)
    out = []  # this level's text: the command line, or the `$(` being read
    bodies = {}
    spans = {}
    pending = collections.deque()  # this line's heredocs, as Heredoc
    levels = []  # open `$(`, `<(`, `>(`, `$((`, innermost last: the outer level's (marker, out, double, floors, opens,
    # parens, braces, cases, floor)
    opens = []  # this level's open `$((`, `((`, as Arithmetic
    parens = 0  # this level's open plain parens (inside a substitution)
    braces = 0  # this level's open `${`: parens inside are text (J-C2)
    double = False
    floors = []  # braces when each open `"` opened, innermost last: its `}` closes only a `${` opened inside (RR-C2)
    cases = []  # this level's open `case`s, as _case_word keeps them (F-B5)
    floor = 0  # where this level's text starts
    word_start = True  # a `#` here starts a comment
    heredocs = substitutions = 0
    start = at = 0  # text[start:at] not copied to out yet
    while at < size:
        char = text[at]
        following = text[at + 1:at + 2]
        starts_word, word_start = word_start, False
        if char == BACKSLASH:
            if following == '\n':  # a line continuation: both go, the word goes on
                out.append(text[start:at])
                start = at = at + 2
                word_start = starts_word
            elif not following:  # J-I2: a lone backslash at the end is text to bash
                out.append(text[start:at] + BACKSLASH * 2)
                start = at = size
            else:
                at += 2
        elif char == '`':
            end = _end_of_backtick(text, at + 1)
            if end < 0:  # never closed: bash runs nothing from here; its words stay in their command
                if not double:
                    out.append(text[start:at] + _hashes_escaped(text[at:]))
                    start = size
                at = size
                continue
            marker = f'{SUB_MARK}{call}.{substitutions}{SUB_MARK}'
            substitutions += 1
            spans[marker] = (_backtick_text(text[at + 1:end], double), True)
            out.append(text[start:at] + marker)
            start = at = end + 1
        elif following == '(' and (char == '$' or (char in '<>' and not double and not opens)) \
                and not text.startswith('$((', at):  # a substitution: a level of its own
            marker = f'{SUB_MARK}{call}.{substitutions}{SUB_MARK}'
            substitutions += 1
            out.append(text[start:at] + marker)
            levels.append((marker, out, double, floors, opens, parens, braces, cases, floor))
            out, double, floors, opens, parens, braces, cases, floor = [], False, [], [], 0, 0, [], at + 2
            start = at = at + 2
            word_start = True
        elif j590 and text.startswith('$((', at):  # FR-M3: a level, arithmetic to its `))`, else `$( (`
            marker = f'{SUB_MARK}{call}.{substitutions}{SUB_MARK}'
            substitutions += 1
            out.append(text[start:at] + marker)
            levels.append((marker, out, double, floors, opens, parens, braces, cases, floor))
            out, double, floors, parens, braces, cases, floor = ['('], False, [], 0, 0, [], at + 2
            opens = [Arithmetic(at, False, 0)]
            start = at = at + 3
            word_start = True
        elif double:
            if char == '"':  # RR-C2: in a `${` opened inside this quote, a quote nests
                if braces > floors[-1]:
                    floors.append(braces)
                else:
                    floors.pop()
                    double = bool(floors)
                if double and j590:  # RR-M3: a nested one escaped, shlex reads one string
                    out.append(text[start:at] + BACKSLASH + '"')
                    start = at + 1
                at += 1
            elif not j590 and text.startswith('$((', at):
                at += 3  # arithmetic: no substitution opens
            elif text.startswith('$$', at):  # RR-C3: the pid; a `{` after it is text
                at += 2
            elif char == '$' and following == '{':
                braces += 1
                at += 2
            elif char == '}' and braces > floors[-1]:
                braces -= 1
                at += 1
            else:
                run = _PLAIN_IN_DOUBLE.match(text, at)
                at = run.end() if run else at + 1
        elif char == "'" or (char == '$' and following == "'"):
            end = text.find("'", at + 1) if char == "'" else end_of_ansi_c(text, at + 2)
            at = size if end < 0 else end + 1
        elif char == '"':
            double = True
            floors.append(braces)
            at += 1
        elif text.startswith('$$', at):
            at += 2
        elif char == '$' and following == '{':  # J-C2: a parameter's own bracket
            braces += 1
            at += 2
        elif char == '}' and braces:
            braces -= 1
            at += 1
        elif braces and char in _BRACE_ESCAPED:  # RR-C1: no operator, no word end in `${...}`: escaped for shlex
            out.append(text[start:at] + BACKSLASH + char)
            start = at = at + 1
        elif char == '#' and starts_word and not opens:  # a comment, to the line's end
            end = text.find('\n', at)
            end = size if end < 0 else end
            out.append(text[start:at])
            start = at = end
            word_start = True
        elif char == '#':  # FR-C1: inside a word (or arithmetic's base) no comment; escaped for shlex
            out.append(text[start:at] + BACKSLASH + '#')
            start = at = at + 1
        elif text.startswith('<<<', at):
            at += 3
            word_start = True
        elif text.startswith('<<', at):
            found = HEREDOC.match(text, at)
            end = _delimiter_end(text, found.end())
            if end == found.end():
                at += 2
                word_start = True
                continue
            written = text[found.end():end]
            marker = f'{MARKER}{call}.{heredocs}{MARKER}'
            heredocs += 1
            out.append(text[start:at])
            pending.append(Heredoc(at, out, len(out), text[at:end], found.group(1) == '-', unquoted(written),
                                   bool(_QUOTING.search(written)), marker, bool(levels)))
            out.append(f'<< {marker} ')
            start = at = end
        elif text.startswith('$((', at) or (text.startswith('((', at) and not opens and not braces):  # RR-C4
            inner = None
            if j590:  # FR-M3: `((` (j590 reads `$((` above) a piece of its own: two groups when no `))` ends it
                out.append(text[start:at])
                inner = len(out)
                out.append('((')
                start = at + 2
            elif char == '$':  # RR-M1: its inner `(` a piece of its own, a group's PAREN_OPEN when no `))` ends it
                out.append(text[start:at + 2])
                inner = len(out)
                out.append('(')
                start = at + 3
            opens.append(Arithmetic(at, char == '(', inner))
            at += 3 if char == '$' else 2
            word_start = True
        elif char == '(':
            if opens:
                opens[-1].parens += 1
            elif not braces:  # J-I1: an operator, a marker word of its own
                parens += 1
                out.append(text[start:at] + f' {PAREN_OPEN} ')
                start = at + 1
            at += 1
            word_start = True
        elif char == ')':
            at += 1
            word_start = True
            if opens:
                top = opens[-1]
                if top.parens:
                    top.parens -= 1
                elif following == ')':
                    opens.pop()
                    at += 1
                    word_start = top.word_after
                    while pending and pending[-1].start > top.start:  # a shift inside it: no heredoc
                        dropped = pending.pop()
                        dropped.out[dropped.index] = dropped.written
                    if j590 and not top.word_after:  # `$((...))`: its level's text back into the outer word
                        written = '$(' + ''.join(out) + text[start:at]
                        marker, out, double, floors, opens, parens, braces, cases, floor = levels.pop()
                        out[-1] = out[-1][:-len(marker)] + written
                        start = at
                else:  # no `))` here: no arithmetic to bash: `$( (` (RR-M1) or `( (` (FR-M3), the inner a subshell
                    opens.pop()
                    if top.inner is not None:
                        out[top.inner] = f' {PAREN_OPEN} ' * (2 if top.word_after else 1)
                        out.append(text[start:at - 1] + f' {PAREN_CLOSE} ')
                        start = at
                        parens += top.word_after  # `( (`: the outer group's `)` still to come
            elif braces:
                pass  # inside `${...}`: text
            elif j590 and cases and cases[-1] == ['pattern', parens]:  # F-B5: a case pattern's end
                cases[-1][0] = 'body'
                out.append(text[start:at - 1] + f' {PAREN_CLOSE} ')
                start = at
            elif parens or not levels:  # J-I1: a group's end, or a case pattern's
                parens -= 1 if parens else 0
                out.append(text[start:at - 1] + f' {PAREN_CLOSE} ')
                start = at
            else:  # the substitution's end
                out.append(text[start:at - 1])
                inner = ''.join(out)
                marker, out, double, floors, opens, parens, braces, cases, floor = levels.pop()
                spans[marker] = (inner, False)
                start = at
                word_start = False
        elif char == '\n':  # an open `$((` goes on: its `))` may come on a later line (B6)
            out.append(text[start:at] + f' {NEWLINE_MARK} ')
            at += 1
            if pending:
                at = _past_bodies(text, at, pending, bodies)
            start = at
            word_start = True
        elif char in _WORD_ENDS:
            if j590 and char == ';' and following in (';', '&') and cases and cases[-1][0] == 'body':  # `;;` `;&`
                cases[-1][0] = 'pattern'
            at += 1
            word_start = True
        else:
            run = _PLAIN_OUTSIDE.match(text, at)
            end = run.end() if run else at + 1
            if j590 and starts_word and not opens and not braces:
                _case_word(text, at, end, cases, parens, floor)
            at = end
    out.append(text[start:])
    while levels:  # a substitution never closed: its text runs to the end
        inner = ''.join(out)
        marker, out, double, floors, opens, parens, braces, cases, floor = levels.pop()
        spans[marker] = (inner, False)
    return ''.join(out), bodies, spans
