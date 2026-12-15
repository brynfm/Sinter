"""Source guard (spec G4): no printed command form takes an interpolated field outside the key/word-safe allowlist.
A new `f'sessions.py park {who.name} --off'` or `${row.name}` after a command form fails here. Reads source text only."""
import ast
import re
import string
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT / 'skills' / 'sessions' / 'skill'
MODS = ROOT / 'mods'
COMMAND_FORMS = ('sessions.py', 'grant ', 'queue ', 'forget ', 'recover-prompt ', 'space move ', 'park ', 'notes --for ',
                 'ask --for ', 'adopt ', '--title', 'plan add ')


def python_strings(path):
    """Each string literal as [(text, expression)]: literal parts with expression None, fields with their source."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    inside = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
    inside |= {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}  # a docstring: never printed
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            yield node.lineno, [(part.value, None) if isinstance(part, ast.Constant) else
                                ('', ast.unparse(part.value)) for part in node.values]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inside:
            if not COMMAND_START.search(node.value):
                continue
            try:
                parsed = list(string.Formatter().parse(node.value))
            except ValueError:
                continue
            parts = []
            for literal, field, _, _ in parsed:
                parts.append((literal, None))
                if field is not None:
                    parts.append(('', field))
            yield node.lineno, parts


def typescript_strings(path):
    """Each template literal as [(text, expression)]: a small scanner (comments, quotes, nested templates)."""
    text = path.read_text(encoding='utf-8')
    found = []

    def template(start):  # text[start] == '`'; returns the end index past the closing backtick
        parts, index, literal = [], start + 1, []
        while index < len(text):
            char = text[index]
            if char == '\\':
                literal.append(text[index:index + 2])
                index += 2
            elif char == '`':
                parts.append((''.join(literal), None))
                found.append((text.count('\n', 0, start) + 1, parts))
                return index + 1
            elif text.startswith('${', index):
                parts.append((''.join(literal), None))
                literal = []
                end = code(index + 2, '}')
                parts.append(('', text[index + 2:end].strip()))
                index = end + 1
            else:
                literal.append(char)
                index += 1
        return index

    def code(index, closing):  # scans code until the unmatched `closing`; returns its index
        depth = 0
        while index < len(text):
            char = text[index]
            if text.startswith('//', index):
                index = text.find('\n', index) % (len(text) + 1)  # -1 (last line) -> the end
            elif text.startswith('/*', index):
                index = (text.find('*/', index + 2) % (len(text) + 1)) + 2
            elif char in '\'"':  # a quote ends at its match or the line's end (a regex literal holding one)
                index += 1
                while index < len(text) and text[index] not in (char, '\n'):
                    index += 2 if text[index] == '\\' else 1
                index += 1
            elif char == '`':
                index = template(index)
            elif char in '{([':
                depth += 1
                index += 1
            elif char in '})]':
                if depth == 0 and char == closing:
                    return index
                depth -= 1
                index += 1
            else:
                index += 1
        return index

    code(0, '')
    return found


# Fields that may stand in a command: an id key or bare word by construction, a handle, a count, a constant.
# Each judges the WHOLE field (fullmatch); a compound field or one naming a name or title is never safe by pattern
SAFE_CALLS = re.compile(r'(command_word|session_word|_named|short_id|commandId|goneCommandId|commandName)\([^()]*'
                        r'(\([^()]*\)[^()]*)*\)')  # one call, its arguments nesting one level
SAFE_NAMES = re.compile(r"""(?:[A-Za-z_]\w*\.)*(?:\w*_)?(?:id|ids|key|number|count|handle|handles)"""
                        r"""|[A-Za-z_][\w.]*(?:\[['"]id['"]\]|\.get\(['"]id['"]\))""")
SAFE_CONSTANT = re.compile('[A-Z][A-Z0-9_]*')
SAFE_SLICE = re.compile(r"(?:[A-Za-z_]\w*\.)*(?:uuid|session_id|id)\[:[\w.]+\]"  # an id's start
                        r"|\((?:[A-Za-z_]\w*\.)*id \?\? ''\)\.slice\(0, \d+\)")
COMPOUND = (' or ', ' if ', ' and ', '||', '&&', ' ? ', ' + ')
NAME_WORDS = ('name', 'title')  # outside a safe call: a field so named is free text
SIMPLE_FIELD = re.compile(r"[A-Za-z_][\w.]*(?:\[['\"]?\w+['\"]?\])?")  # a handle's number: a name, one subscript
HANDLE_BEFORE = re.compile(r'(^|[\s"(])[jnap]$')  # j{number}, n{id}, a{id}, p{id}
SCRIPT = 'not a session name or job title'
# (file, the text just before, field, why it may stand there): reviewed one by one; a new site is reviewed the same way
ALLOWED = (
    ('pispend.ts', 'models budget ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('pispend.ts', 'plan-clear ', 'row.provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('outside_hook_cost.py', 'plan-clear ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('sessions_pi_spend.py', 'models budget ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('sessions_pi_spend.py', 'plan-clear ', "item['provider']", f'Pi provider name (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', 'models budget ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', 'plan-clear ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', 'N --idle-minutes N', 'fix', f'fixed Pi budget flags, {SCRIPT}'),
    ('sessions_pi_models.py', 'models add ', 'name', f'Pi model entry name (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', 'models set ', 'name', f'Pi model entry name (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', 'models set ', 'entry.name', f'Pi model entry name (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', ' --billing ', 'login', f'Pi login kind (Pi config), {SCRIPT}'),
    ('sessions_pi_models.py', ' --tiers ', "','.join(entry.tiers + (upper,))", f'Pi tier words, {SCRIPT}'),
    ('sessions_batch.py', ' --open ', 'plan_argument', f'a plan path word (land), {SCRIPT}'),
    ('sessions_batch.py', ' --agents ', 'plan_argument', f'a plan path word (land), {SCRIPT}'),
    ('sessions_batch.py', ' --accept ', 'plan_argument', f'a plan path word (land), {SCRIPT}'),
    ('sessions_batch.py', ' --close ', 'plan_argument', f'a plan path word (land), {SCRIPT}'),
    ('sessions_batch.py', 'sessions.py land ', 'plan_argument', f'a plan path word (land), {SCRIPT}'),
    ('sessions_batch.py', '{batch.number} ', 'pairs', f'batch task pairs (land), {SCRIPT}'),
    ('sessions_land_run.py', ' --agents ', 'plan_word(plan, main)', f'a plan path word (land), {SCRIPT}'),
    ('sessions_land_run.py', ' --accept ', 'plan_word(plan, main)', f'a plan path word (land), {SCRIPT}'),
    ('sessions_land_state.py', 'sessions.py land ', 'plan_word(plan, main)', f'a plan path word (land), {SCRIPT}'),
    ('sessions_land_state.py', '{plan_word(plan, main)} ', 'lane.task', f'a plan task number (land), {SCRIPT}'),
    ('sessions_land_run.py', '{record.number} ', 'task', f'a plan task number (land), {SCRIPT}'),
    ('sessions_land_run.py', '{record.number} ', 'lane.task', f'a plan task number (land), {SCRIPT}'),
    ('sessions_pi_session_install.py', 'path "', 'sessions', f'the script path, {SCRIPT}'),
    ('sessions_outside.py', '--apply in ', 'project', f'a project folder in prose after the command, {SCRIPT}'),
    ('waiting.ts', 'is <code>', 'escapeHtml(script)', f'the script path, {SCRIPT}'),
    ('sessions_go.py', 'space change ', '', f'a space name (spaces store names; no id form), {SCRIPT}'),
    ('sessions_go.py', 'taken back at ', '', 'prose: a clock time after "your grant was"'),
    ('decide.ts', 'no grant for ', 'DAY_END_MS / MIN', 'prose: minutes, from constants'),
    ('sessionstool.ts', 'sessions.py ', 'command', 'the sessions tool forwards the words it was given'),
    ('worktrees.ts', 'worktrees --clean ', 'name', f'a worktree name, {SCRIPT}'),
    ('sessions_external.py', 'j{id} from ', 'name', 'an outside agent name, validated by NAME_PATTERN'),
    ('sessions_external.py', 'inbox --external ', 'name', 'an outside agent name, validated by NAME_PATTERN'),
    ('sessions_gpu.py', 'gpu release', 'flag', f'a fixed flag, {SCRIPT}'),
    ('sessions_trust_cli.py', 'trust set ', 'label', f'a trust label (trust config), {SCRIPT}'),
    ('sessions_ready.py', 'sessions.py decline ', 'role', f'a role word, {SCRIPT}'),
    ('sessions_route.py', 'relabel ', 'filed', 'a handle (j12, n3) just filed'),
    ('sessions_handover.py', 'ask --ran "', 'run', "the ask's own command text (the user runs it), not a name"),
    ('sessions_handover.py', 'ask --ran "', 'found.run', "the ask's own command text (the user runs it), not a name"),
    ('sessions_handover.py', ' --done ', 'number_given', "the new ask's number, store.add_ask's int"),
    ('sessions_owner.py', ' --tasks "', 'named', 'job handles (j1, j2)'),
    ('sessions_owner.py', '=  sessions.py queue ', 'named', 'filled by _named(who): a bare name, else its id key'),
    ('sessions_owner.py', 'j{number} ', 'undo_words', 'UNDO_TITLE or --owner _named(owner): fixed or keyed'),
    ('sessions_owner.py', 'the grant to ', 'name', 'prose: "the grant to NAME", the command follows apart'),
    ('sessions_owner.py', 'The grant to ', 'name', 'prose: "The grant to NAME ... is taken back"'),
    ('sessions_notes.py', '=  sessions.py notes --for ', 'word',
     'command_word(name, short_id(...)): bare name, else its key'),
    ('sessions_merge_suggest.py', '=in {target}: merge --from ', 'source', 'word(party): bare name, else its key'),
    # '=': the whole text before the field, so the entry covers its one site and no new line in the same file
    ('sessions_day.py', '=Only the coordinator parks another session: `park --reason` parks this one; ask '
                        '{coordinator_name} to park ', 'who.name', 'prose: "ask the coordinator to park NAME"'),
    ('sessions_day.py', '=unpark ', 'who.name', "history label of the coordinator's record, never printed"),
    ('sessions_day.py', '=park ', 'who.name', "history label of the coordinator's record, never printed"),
    ('sessions_work.py', '=queue the work for ', 'who.name', "history label of the coordinator's record"),
    ('sessions_adopt.py', '=adopt ', 'who.name', 'history label of the session file, never printed'),
)


BREAKS = ('. ', ': ', '; ', ', ', '`', ' (', ')')  # the command ended: prose follows
COMMAND_START = re.compile('|'.join(map(re.escape, COMMAND_FORMS)))  # closed list: wider shapes still open (F-I3)
QUOTED = re.compile(r'"[^"]*"')


def unquoted(tail):
    """`tail` with each closed quoted argument blanked (same length), cut at one still open: a break mark inside
    quotes is the argument's text, never the command's end."""
    return QUOTED.sub(lambda match: 'Q' * len(match.group()), tail).split('"', 1)[0]


def runs_on(shape):
    """Whether the command last started in `shape` (a string's line so far, each field `{}`) runs at its end."""
    starts = [match.end() for match in COMMAND_START.finditer(shape)]
    if not starts:
        return False
    tail = shape[starts[-1]:]
    head = unquoted(tail)
    return not any(mark in head for mark in BREAKS) and (head != tail or not head.endswith('.'))


def command_fields(parts):
    """(text before, field) for each field inside a command (`runs_on`). The shape holds each field as `{}`: its own
    text (`, `, `)`) never ends the command; the text before keeps the source, as ALLOWED names a site."""
    line = shape = ''
    for literal, expression in parts:
        if expression is None:
            line, shape = ((text + literal).rsplit('\n', 1)[-1] for text in (line, shape))
            continue
        if runs_on(shape):
            yield line, expression
        line += '{' + expression + '}'
        shape += '{}'


def allowed(path, before, expression):
    """An ALLOWED entry: its text ends `before`; a text starting '=' must equal `before` whole (one exact site)."""
    return any(path.name == name and expression == field
               and (before == text[1:] if text.startswith('=') else before.endswith(text))
               for name, text, field, _ in ALLOWED)


def unsafe(path, before, expression):
    if allowed(path, before, expression) or SAFE_CALLS.fullmatch(expression):
        return False
    if any(word in expression for word in COMPOUND + NAME_WORDS):
        return True
    return not (SAFE_NAMES.fullmatch(expression) or SAFE_CONSTANT.fullmatch(expression)
                or SAFE_SLICE.fullmatch(expression)
                or (HANDLE_BEFORE.search(before) and SIMPLE_FIELD.fullmatch(expression)))


def sources():
    for path in sorted(SKILL.glob('*.py')):
        yield path, python_strings(path)
    for path in sorted(MODS.rglob('*.ts')):
        if not ({'tests', 'test', 'node_modules'} & set(path.parts)) and not path.name.endswith(('.d.ts', '.test.ts')):
            yield path, typescript_strings(path)


def test_no_printed_command_takes_a_free_text_field():
    hits = [f'{path.relative_to(ROOT).as_posix()}:{line}: {before[-24:]!r} {{{expression}}}'
            for path, strings in sources() for line, parts in strings
            for before, expression in command_fields(parts) if unsafe(path, before, expression)]
    assert not hits, '\n'.join(hits)


def test_the_guard_catches_a_raw_name_after_any_command_form():
    """The guard's own red: each form, a raw name field after it, in Python and TypeScript shapes."""
    for form in COMMAND_FORMS:
        python = [(f'sessions.py {form}', None), ('', 'who.name'), (' --off', None)]
        assert [field for _, field in command_fields(python)] == ['who.name']
        assert unsafe(Path('sessions_new.py'), f'sessions.py {form}', 'who.name')
    assert not unsafe(Path('sessions_new.py'), 'sessions.py park ', '_named(who)')
    prose_after = [('Parked: `park ', None), ('', 'key'), ('` first. Ask ', None), ('', 'who.name')]
    assert [field for _, field in command_fields(prose_after)] == ['key']
    found = typescript_strings_of('const line = `run sessions.py forget ${row.name} first`')
    assert [field for _, parts in found for _, field in command_fields(parts)] == ['row.name']


@pytest.mark.parametrize('field', ['row.name or row.short_id', 'who.name or session_id[:8]', 'name_or_id',
                                   "row['name'] or row['id']", 'name if bare else key', 'shown and key',
                                   "row.name || (row.id ?? '').slice(0, 8)", 'command_word(name, key) + name',
                                   'title_key_text', 'session_id[:8] + name'])
def test_the_guard_judges_the_whole_field_never_a_safe_looking_end(field):
    """Re-review R1-1: a field ending in a safe-looking name or slice is still a name when it is compound."""
    assert unsafe(Path('sessions_new.py'), 'sessions.py park ', field)
    assert unsafe(Path('sessions_new.py'), 'sessions.py job j', field)


def test_an_allowed_history_label_covers_its_own_site_only():
    """Re-review R1-2: `park {who.name}` as the record's label is allowed; a printed `park {who.name} --off` is not."""
    assert not unsafe(Path('sessions_day.py'), 'park ', 'who.name')
    assert not unsafe(Path('sessions_adopt.py'), 'adopt ', 'who.name')
    for before in ('Run `park ', 'sessions.py park ', 'then unpark '):
        assert unsafe(Path('sessions_day.py'), before, 'who.name')
    assert unsafe(Path('sessions_adopt.py'), 'sessions.py adopt ', 'who.name')


def test_a_session_word_entry_covers_its_own_line_only():
    """The owner's and the notes' session-word entries are pinned to their one site, as the '=' entries are."""
    assert not unsafe(Path('sessions_owner.py'), '  sessions.py queue ', 'named')
    assert not unsafe(Path('sessions_notes.py'), '  sessions.py notes --for ', 'word')
    assert unsafe(Path('sessions_owner.py'), 'Run sessions.py queue ', 'named')
    assert unsafe(Path('sessions_notes.py'), 'then sessions.py notes --for ', 'word')


def hits_in(code, typescript=False):
    """The fields the guard flags in `code` (Python source, else TypeScript), as a new file's."""
    strings = typescript_strings_of(code) if typescript else python_strings(_Text(code))
    return [field for _, parts in strings for before, field in command_fields(parts)
            if unsafe(Path('sessions_new.py'), before, field)]


@pytest.mark.parametrize('code, field, typescript', [
    ("""f'sessions.py queue {session_word(who.name, who.session_id, directory)} --note "{who.name}"'""",
     'who.name', False),
    ("""f'sessions.py ask --for {_named(who)} --text {who.name}'""", 'who.name', False),
    ("""const line = `sessions.py queue ${commandName(row)} --note "${row.name}"`;""", 'row.name', True),
    ("""f'sessions.py send --to {key} --text "Take over: {job.title}"'""", 'job.title', False)])
def test_a_field_after_a_safe_call_or_inside_a_quoted_argument_is_judged(code, field, typescript):
    """A safe field's own text (`, `, `)`) or a break mark inside a quoted argument never ends the command."""
    assert hits_in(code, typescript) == [field]


def test_prose_around_a_command_and_a_docstring_stay_unjudged():
    assert hits_in("f'{who.name} is parked: `park {key} --off` lifts it; ask {who.name} first'") == []
    assert hits_in('"""A docstring: `sessions.py park {who.name}`."""') == []


def typescript_strings_of(text):
    return typescript_strings(_Text(text))


class _Text:
    """Stands for a path: the scanner reads its text; nothing is written."""
    def __init__(self, text):
        self.text = text

    def read_text(self, encoding):
        return self.text
