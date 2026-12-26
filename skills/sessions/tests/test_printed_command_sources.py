"""Source guard (spec G4): no printed command form takes an interpolated field outside the key/word-safe allowlist.
A new `f'sessions.py park {who.name} --off'`, `'forget ' + row.name` or a name after `--from ` fails here. Reads
source text only: the sessions skill, its Pi extension, hooks, mods (Python and TypeScript); tests left out."""
import ast
import re
import string
from pathlib import Path

import pytest

COMMAND_FORMS = ('sessions.py', 'grant ', 'queue ', 'forget ', 'recover-prompt ', 'space move ', 'park ', 'notes --for ',
                 'ask --for ', 'adopt ', '--title', 'plan add ')
# take a name or a title (`--next`: status's job list, by title or handle)
NAME_FLAGS = ('--from ', '--owner ', '--for ', '--space ', '--to ', '--title', '--as ', '--name ', '--next ')
SESSION_VERBS = ('forget ', 'adopt ', 'recover-prompt ', 'resume ', 'merge ', 'park ', 'unpark ', 'open ', 'plan add ',
                 'role join ')
TRIGGERS = tuple(dict.fromkeys(COMMAND_FORMS + NAME_FLAGS + SESSION_VERBS))  # each starts a command
PERCENT = re.compile(r'%(?:\((\w+)\))?[-#0 +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?([diouxXeEfFgGcrsa%])')


def percent_parts(node):
    """`'text %s' % value` as [(text, expression)]: each conversion takes its tuple item, dict value or the value."""
    right, text = node.right, node.left.value
    values = right.elts if isinstance(right, ast.Tuple) and right.elts else [right]
    keyed = ({key.value: value for key, value in zip(right.keys, right.values) if isinstance(key, ast.Constant)}
             if isinstance(right, ast.Dict) else {})
    parts, position, index = [], 0, 0
    for match in PERCENT.finditer(text):
        literal, position = text[position:match.start()], match.end()
        if match.group(2) == '%':
            parts.append((literal + '%', None))
            continue
        parts.append((literal, None))
        if match.group(1) is not None:
            value = keyed.get(match.group(1))
            parts.append(('', ast.unparse(value) if value else f'{ast.unparse(right)}[{match.group(1)!r}]'))
        else:
            parts.append(('', ast.unparse(values[min(index, len(values) - 1)])))
            index += 1
    return parts + [(text[position:], None)]


def is_percent(node):
    return (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str))


def text_parts(node):
    """A string piece's [(text, expression)]: an f-string, a literal, a % format; None for any other expression."""
    if isinstance(node, ast.JoinedStr):
        return [(part.value, None) if isinstance(part, ast.Constant) else ('', ast.unparse(part.value))
                for part in node.values]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [(node.value, None)]
    return percent_parts(node) if is_percent(node) else None


def added(node, pieces, links):
    """Flattens an `a + b + c` chain: its operands into `pieces`, its `+` nodes into `links`."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        links.append(node)
        added(node.left, pieces, links)
        added(node.right, pieces, links)
    else:
        pieces.append(node)


def python_strings(path):
    """Each printed string as [(text, expression)]: literal parts with expression None, fields with their source. A
    `+` chain holding a string and a `%` format count as one string; each piece is read once (outer first)."""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    inside = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
    inside |= {id(node.value) for node in ast.walk(tree)  # a docstring: never printed
               if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    for node in ast.walk(tree):  # breadth first: a chain before its pieces
        if id(node) in inside:
            continue
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            pieces, links = [], []
            added(node, pieces, links)
            texts = [text_parts(piece) for piece in pieces]
            if all(text is None for text in texts):
                continue
            inside |= {id(link) for link in links} | {id(piece) for piece, text in zip(pieces, texts) if text}
            inside |= {id(piece.left) for piece in pieces if is_percent(piece)}
            yield node.lineno, [part for piece, text in zip(pieces, texts)
                                for part in (text if text is not None else [('', ast.unparse(piece))])]
        elif is_percent(node):
            inside.add(id(node.left))
            yield node.lineno, percent_parts(node)
        elif isinstance(node, ast.JoinedStr):
            yield node.lineno, text_parts(node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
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


OPERAND_END = '+,;?:\n)]}|&=<>'  # outside brackets: a `+` operand ends here


def typescript_strings(path):
    """Each template literal, and each literal joined by `+` to what follows, as [(text, expression)]: a small scanner
    (comments, quotes, nested templates)."""
    text = path.read_text(encoding='utf-8')
    found = []

    def template(start):  # text[start] == '`'; (end past the closing backtick, parts; None when never closed)
        parts, index, literal = [], start + 1, []
        while index < len(text):
            char = text[index]
            if char == '\\':
                literal.append(text[index:index + 2])
                index += 2
            elif char == '`':
                parts.append((''.join(literal), None))
                return index + 1, parts
            elif text.startswith('${', index):
                parts.append((''.join(literal), None))
                literal = []
                end = code(index + 2, '}')
                parts.append(('', text[index + 2:end].strip()))
                index = end + 1
            else:
                literal.append(char)
                index += 1
        return index, None

    def quoted(start):  # a quote ends at its match or the line's end (a regex literal holding one: no string)
        index = start + 1
        while index < len(text) and text[index] not in (text[start], '\n'):
            index += 2 if text[index] == '\\' else 1
        closed = index < len(text) and text[index] == text[start]
        return index + 1, ([(text[start + 1:index], None)] if closed else None)

    def literal(start):
        return (template if text[start] == '`' else quoted)(start)

    def spaces(index):
        while index < len(text) and text[index] in ' \t\r\n':
            index += 1
        return index

    def joined(start):  # a literal and each `+ operand` after it, recorded as one string; returns the end
        index, parts = literal(start)
        if parts is None:
            return index
        while True:
            plus = spaces(index)
            if text[plus:plus + 1] != '+' or text[plus + 1:plus + 2] in ('+', '='):
                break
            operand = spaces(plus + 1)
            if text[operand:operand + 1] in ('`', "'", '"'):
                index, more = literal(operand)
                if more is None:
                    break
                parts += more
            else:
                index = code(operand, '', OPERAND_END)
                parts.append(('', text[operand:index].strip()))
        found.append((text.count('\n', 0, start) + 1, parts))
        return index

    def code(index, closing, stops=''):  # scans code until the unmatched `closing` or a stop outside brackets
        depth = 0
        while index < len(text):
            char = text[index]
            if depth == 0 and char in stops:
                return index
            if text.startswith('//', index):
                index = text.find('\n', index) % (len(text) + 1)  # -1 (last line) -> the end
            elif text.startswith('/*', index):
                index = (text.find('*/', index + 2) % (len(text) + 1)) + 2
            elif char in '\'"`':
                index = joined(index)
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
SAFE_CALLS = re.compile(r'(command_word|session_word|printed_word|_named|short_id|commandId|goneCommandId|commandName)\([^()]*'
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
PROSE = 'prose: a sentence for a person, the verb a word in it, no command line'
GIT = 'prose: a git merge and its branch or commit, not a session'
ANSWER_VERB = 'answer_verb(ask): `ask --answer` or `ask --decision` and the number of the ask, no text of a chat'
A_ROLE = f'a role name (ROLE_PATTERN: a-z, 0-9, -), {SCRIPT}'
# (file, the text just before, field, why it may stand there): reviewed one by one; a new site is reviewed the same way
ALLOWED = (
    ('sessions_msg_members.py', 'msg admit ', 'code', f'six letters make_code drew, {SCRIPT}'),
    ('pispend.ts', 'models budget ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('pispend.ts', 'plan-clear ', 'row.provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('outside_hook_plan.py', 'plan-clear ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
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
    # Pi onboarding: artefact and provider names pass the local name rule (artefact_name_refusal, PROVIDER_PATTERN)
    # before any text holds them; step words are built by make_proposal from checked facts and shown before the yes
    ('sessions_pi_local_fetch.py', '--name ', 'artefact', f'artefact name, checked first, {SCRIPT}'),
    ('sessions_pi_local_fetch_named.py', '--name ', 'artefact', f'artefact name, checked first, {SCRIPT}'),
    ('sessions_pi_manifest.py', 'pi local fetch --name ', 'artefact', f'artefact name, checked first, {SCRIPT}'),
    ('sessions_pi_propose_rules.py', 'pi propose fetch --name ', 'artefact', f'artefact name, checked first, {SCRIPT}'),
    ('sessions_pi_remove.py', 'pi local fetch --name ', 'artefact', f'artefact name, checked first, {SCRIPT}'),
    ('sessions_pi_apply.py', 'pi local remove ', 'target', f'--artefact NAME or an entry name, both checked, {SCRIPT}'),
    ('sessions_pi_smoke.py', 'pi local start ', 'provider', f'Pi provider name (Pi config), {SCRIPT}'),
    ('sessions_pi_apply.py', ': sessions.py ', "' '.join(step.command)", 'proposal step words, shown before the yes'),
    ('sessions_pi_apply.py', ': sessions.py ', "' '.join(words)", 'proposal step words, shown before the yes'),
    ('sessions_pi_apply.py', "{' '.join(step.command)}", "''.join(notes)", 'fixed note texts after the step'),
    ('sessions_pi_propose.py', 'step: sessions.py ', "' '.join(step.command)", 'proposal step words from checked facts'),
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
    ('sessions_offer_outside.py', 'sessions/sessions.py msg join --label "', 'name',
     'a chat name sessions_offer._valid_name passed: letters, digits, spaces, - and _, in quotes'),
    ('sessions_offer_start.py', '=: sessions.py resume ', 'joined', 'a pi:<role> member name (ROLE_PATTERN: a-z, 0-9, -)'),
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
    ('sessions_ask.py', 'ask --ran "', 'run', "the ask's own command text (the user runs it), not a name"),
    ('sessions_ask.py', 'ask --ran "', 'found.run', "the ask's own command text (the user runs it), not a name"),
    ('sessions_ask.py', ' --done ', 'number_given', "the new ask's number, store.add_ask's int"),
    ('sessions_ask.py', ': sessions.py ', 'answer_verb(found)', ANSWER_VERB),
    ('sessions_ask.py', ' in your own session with sessions.py ', 'answer_verb(existing)', ANSWER_VERB),
    ('sessions_ask_record.py', ' (answered: sessions.py ', 'answer_verb(item)', ANSWER_VERB),
    ('sessions_role_release.py', '={asks} is answered: read it first (sessions.py ', 'verb', ANSWER_VERB),
    ('sessions_land_worktree.py', 'decided "', 'text', 'an OK line: fixed word, branch and commit from git'),
    ('sessions_push_main.py', 'decided "', 'text', 'an OK line: fixed word, branch and commit from git'),
    ('sessions_land_press.py', '=sessions.py land --branch ', 'branch',
        f'a branch worktree.NAME matched before any question: a-z, 0-9, -, {SCRIPT}'),
    ('sessions_land_press.py', '=sessions.py land --branch {branch} --commit ', 'commit',
        f'a full sha: land_branch refuses all but hex, {SCRIPT}'),
    ('sessions_owner.py', ' --tasks "', 'named', 'job handles (j1, j2)'),
    ('sessions_owner.py', '=  sessions.py queue ', 'named', 'filled by _named(who): a bare name, else its id key'),
    ('sessions_owner.py', 'j{number} ', 'undo_words', 'UNDO_TITLE or --owner _named(owner): fixed or keyed'),
    ('sessions_owner.py', 'the grant to ', 'name', 'prose: "the grant to NAME", the command follows apart'),
    ('sessions_owner.py', 'The grant to ', 'name', 'prose: "The grant to NAME ... is taken back"'),
    ('sessions_notes.py', '=  sessions.py notes --for ', 'word',
     'command_word(name, short_id(...)): bare name, else its key'),
    ('sessions_merge_suggest.py', '=in {target}: merge --from ', 'source', 'word(party): bare name, else its key'),
    # '=': the whole text before the field, so the entry covers its one site and no new line in the same file
    ('sessions_park_verb.py', '=Only the coordinator parks another session: `park --reason` parks this one; ask '
                              '{coordinator_name}{address} to park ', 'who.name', 'prose: "ask the coordinator to park NAME"'),
    ('sessions_park_verb.py', '=unpark ', 'who.name', "history label of the coordinator's record, never printed"),
    ('sessions_park_verb.py', '=park ', 'who.name', "history label of the coordinator's record, never printed"),
    ('sessions_work.py', '=queue the work for ', 'who.name', "history label of the coordinator's record"),
    ('sessions_adopt.py', '=adopt ', 'who.name', 'history label of the session file, never printed'),
    # a name flag or session verb's site (open, merge, resume as words in a sentence), each reviewed
    ('sessions_plan_run.py', '=j{number} is not an open job of ', 'who.shown',
        PROSE),
    ('sessions_board_text.py', '=Day: open since ', '_clock(day.id)',
        PROSE),
    ('sessions_day.py', '=A day is open since ', '_clock(current.id)',
        PROSE),
    ('sessions_decline.py', '=counts it declined. Undo: sessions.py decline --undo ', 'role',
        f'a role word (ROLE.fullmatch), {SCRIPT}'),
    ('sessions_handover.py', '=j{number} is not an open job of ', 'who.name',
        PROSE),
    ('sessions_harness_verb.py', '={harness.label}: wake {harness.wake}; resume ', '_resume_word(harness.resume)',
        'fixed words (by id, picker, none): how a harness resumes'),
    ('sessions_labels.py', '=j{chosen.job} is not an open job of ', 'target_name',
        PROSE),
    ('sessions_land_branch.py', '={branch}: merge into ', 'target',
        GIT),
    ('sessions_land_run.py', '=Main moved during the merge to ', 'head',
        GIT),
    ('sessions_launch.py', '=open a new Claude Code session in ', 'project',
        PROSE),
    ('sessions_launch.py', '=open Claude Code in ', 'project',
        PROSE),
    ('sessions_launch.py', '=open Claude Code in {project} and resume ', 'name',
        PROSE),
    ('sessions_merge.py', '={source.name} -> {new_name}: open jobs ', "', '.join(open_ids) or 'none'",
        PROSE),
    ('sessions_merge_apply.py', '=python "{script}" merge ', "' '.join(words)",
        'each --from / --space word a command_word or short_id (_rerun_lines)'),
    ('sessions_merge_check.py', '=merge {id} at ', 'at',
        'prose: a merge record header, its time'),
    ('sessions_merge_fold.py', '={source} -> {new_name}: open jobs ', 'moved',
        PROSE),
    ('sessions_merge_names.py', '={name} was merged into {into} {age} ago (merge ', 'number',
        'prose: a merge record id'),
    ('sessions_merge_words.py', 'role release ', 'role', A_ROLE),
    ('sessions_merge_words.py', 'role claim ', 'role', A_ROLE),
    ('sessions_merge_words.py', 'role leave ', 'role', A_ROLE),
    ('sessions_merge_undo_text.py', 'role claim ', 'role', A_ROLE),
    ('sessions_merge_undo_text.py', 'role leave ', 'role', A_ROLE),
    ('sessions_merge_apply.py', '=  it writes no file: their text before the merge is in ', 'folder',
        PROSE),
    ('sessions_merge_back.py', '=the open jobs or questions of row ', 'row',
        PROSE),
    ('sessions_merge_back.py', '=it holds merge ', 'found',
        PROSE),
    ('sessions_merge_back.py', '=merge {number} was undone ', 'at',
        PROSE),
    ('sessions_merge_back_jobs.py', '=job {number}: queue name ', 'name',
        PROSE),
    ('sessions_merge_check.py', '=  {count} still as the merge left ', 'them',
        PROSE),
    ('sessions_merge_undo.py', '={holder} holds a grant for ', 'jobs',
        PROSE),
    ('sessions_merge_undo.py', '=merge {number} was undone by ', 'by',
        PROSE),
    ('sessions_merge_undo_text.py', '={chat}: open jobs ', 'jobs',
        PROSE),
    ('sessions_merge_undo_text.py', '={chat} comes back without its name {name}: {holder}, which it was merged into, goes by it now, '
        'so a wait or a grant on ', 'name',
        PROSE),
    ('sessions_merge_undo_text.py', '={chat}: {jobs} back closed, {how} since the merge (', 'said',
        PROSE),
    ('sessions_merge_undo_text.py', '={no_file}: {count} the merge changed ', 'are',
        PROSE),
    ('sessions_merge_undo_text.py', '=open ', "_handles('j', sorted(facts.stages))",
        'prose: job or note handles'),
    ('sessions_merge_undo_text.py', '={chat}: notes written since the merge on its jobs ', "_handles('n', sorted(later))",
        'prose: job or note handles'),
    ('sessions_merge_proof.py', '=counts: target {target} holds {after} open ', 'what',
        PROSE),
    ('sessions_merge_text.py', '=open a fresh window named ', 'new',
        PROSE),
    ('sessions_merge_text.py', '=merge --check takes no ', 'flag',
        f'a flag word, {SCRIPT}'),
    ('sessions_merge_text.py', '=merge --suggest takes no ', 'flag',
        f'a flag word, {SCRIPT}'),
    ('sessions_open.py', '=manual: {name} did not open (', 'answer',
        PROSE),
    ('sessions_outside.py', '=No messages and no open jobs for ', 'name',
        PROSE),
    ('sessions_outside.py', '=j{id} is no open job of ', 'name',
        PROSE),
    ('sessions_outside_rows.py', '={name} is an Antigravity chat: this verb acts on Claude Code sessions only. Reach '
        'it with grant, queue, send --to external:', 'name',
        'an outside agent name, validated by NAME_PATTERN (run_join)'),
    ('sessions_outside_rows.py', '={name} is a Pi session: this verb acts on Claude Code sessions only. Reach it '
        'with grant, queue, send --to external:', 'name',
        'an outside agent name, validated by NAME_PATTERN (run_join)'),
    ('sessions_owner.py', '=--for-owner --owner ', '_owner_word(directory, owner)',
        'session_word(...): bare name, else its key'),
    ('sessions_pi_land.py', '=UNCHECKED_MERGE {target} now holds merge commit ', 'after',
        GIT),
    ('sessions_pi_land.py', '=Main tree {repo} left changed by a failed merge of ', 'branch',
        GIT),
    ('sessions_pi_land.py', '=Main moved during the merge of ', 'branch',
        GIT),
    ('sessions_pi_local_fetch.py', '=--to ', 'to',
        "the caller's own --to value, repr-quoted in a refusal"),
    ('sessions_project_commands.py', '=p{number} has {len(still)} open task', "'s' if len(still) > 1 else ''",
        PROSE),
    ('sessions_ready.py', '=open the ', 'role',
        f'prose: a role word, {SCRIPT}'),
    ('sessions_ready.py', '=open the {role} session and register there with --role ', 'role',
        f'prose: a role word, {SCRIPT}'),
    ('sessions_restore.py', '=would open ', '_restore_label(row)',
        PROSE),
    ('sessions_restore.py', '=would open {_restore_label(row)}', 'where',
        PROSE),
    ('sessions_routes.py', '=Claude Code {routes.version}: open command ', '_word(routes.editor_open)',
        f'a Claude Code route word (its own table), {SCRIPT}'),
    ('sessions_routes.py', '=Claude Code {routes.version}: open command {_word(routes.editor_open)}, open link ',
        '_word(routes.open_link)',
        f'a Claude Code route word (its own table), {SCRIPT}'),
    ('sessions_style.py', '=this session is in {project.as_posix()}, a repository inside the {kind} '
        '{parent.as_posix()}: open the session in ', 'parent.as_posix()',
        PROSE),
    ('sessions_style.py', "=this session's board is {project.as_posix()}, inside the workspace {parent.as_posix()}: "
        "open the session in ", 'parent.as_posix()',
        PROSE),
    ('tokens.ts', '=No day open (closed ', 'clockOf(ms(day.closed))',
        PROSE),
    ('tokens.ts', '=Day open since ', 'clockOf(ms(day.since))',
        PROSE),
    ('tokens.ts', '=Day open since {clockOf(ms(day.since))}', "Number.isFinite(open) ? ` (${span(open)})` : ''",
        PROSE),
    ('decide.ts', "=the user is on an account the board does not track (key {a.key}{Number.isFinite(reset) ? `, week "
        "resets ${dayClock(reset)} local` : ''}): ask whether to track it and its plan (Pro, Max, Ultra, Teams "
        "Standard or Teams Premium), then sessions.py account track {a.key} --plan "
        "pro|max|ultra|teams-standard|teams-premium", 'moved',
        'fixed text holding a.key only'),
    ('send.ts', "=not sent; filed for {(reach.name ?? 'that session')} as note {ref}, not a job. If it is work: "
        "sessions.py relabel ", 'ref',
        'a handle (n12, j3) from filing.id'),
    ('extension.ts', '={target} is gone: open ', 'name',
        PROSE),
    ('extension.ts', "=Could not ask for {name}'s window: open it in ", 'target',
        PROSE),
    ('extension.ts', '=No window took {name}: open it in ', 'target',
        PROSE),
    ('extension.ts', '=Could not open ', 'target',
        PROSE),
    ('openrequests.ts', '=Could not open ', 'name',
        PROSE),
    ('reopen.ts', '=Could not open ', 'allowed.name',
        PROSE),
    ('reopen.ts', '=Could not open ', 'name',
        PROSE),
    ('reopen.ts', '=Could not open ', 'shown',
        PROSE),
    ('workspace.ts', '=: open its chat in ', 'row.source',
        PROSE),
    # j614 S6 T2: a role name in a printed `role join` has passed role_name_refusal (ROLE_PATTERN: a-z, 0-9, -) first
    ('sessions_role.py', '=no role {name} here yet: check the spelling, or run `sessions.py role join ', 'name',
        f'a role name, role_name_refusal passed before this line, {SCRIPT}'),
    # j548 B7: a job branch passed JOB_BRANCH (land path and clean alike): a-z, 0-9, -
    ('sessions_worktrees_landed.py', 'sessions.py worktrees --clean ', 'branch',
        f'a j<N>[-slug] branch, its name rule passed first, {SCRIPT}'),
    ('sessions_role.py', '=register --join takes no power role ({role}): run `sessions.py role join ', 'role',
        f'a ROLE_POWERS name (the table), {SCRIPT}'),
    ('sessions_role.py', ': sessions.py role join ', 'proposed',
        f"a session name's last word, role_name_refusal passed before this line, {SCRIPT}"),
    ('sessions_role_seat.py', '=only a Claude member of {role} claims it (role join ', 'role',
        "the caller's own `role claim` argument, echoed in its own refusal: no other session's text"),
    # a role whose work moves with its seat; each name of a role passed role_name_refusal when the role was made
    ('role_note_text.py', 'sessions.py role show ',
     'role', A_ROLE),
    ('role_note_text.py', 'sessions.py role claim ',
     'role', A_ROLE),
    ('role_note_text.py', '=, with {count} open job',
     "'' if count == 1 else 's'", PROSE),
    ('sessions_role.py', 'hands it over: sessions.py role release ',
     'role', A_ROLE),
    ('sessions_role.py', 'sessions.py role release {role} --to ',
     "member['member']", 'a member id, never the name beside it'),
    ('sessions_msg_send.py', '=; the role is --to role:',
     'role', A_ROLE),
    ('sessions_msg_task.py', '=no Codex chat holds {role}; queue it: sessions.py queue ',
     'role', A_ROLE),
    ('sessions_role_codex.py', 'sessions.py msg send --kind task --to role:',
     'role', A_ROLE),
    ('sessions_role_tasks.py', '=its grant (', "_plural(left, 'task')",
     PROSE),
    ('roles.ts', '={count} open job', "count === 1 ? '' : 's'",
     PROSE),
    ('roles.ts', "={count} open job{count === 1 ? '' : 's'}", "others.length ? `, shared with ${others.join(' and ')}` : ''",
     PROSE),
    ('workspaceRoles.ts', '= open job', "(r.openJobs === 1 ? '' : 's')",
     PROSE),
    ('workspaceRoles.ts', "= open job{(r.openJobs === 1 ? '' : 's')}",
     "(r.sharedWith?.length ? ', shared with ' + r.sharedWith.join(' and ') : '')",
     PROSE),
    ('sessions_role_codex.py', ' sessions.py role claim ',
     'role', A_ROLE),
    ('sessions_role_codex.py', ': sessions.py role join ',
     'role', A_ROLE),
    ('sessions_role_codex.py', '--label "<name>" --chat ',
     'chat', 'a chat id the store minted, or the fixed CHAT_ID'),
    ('sessions_role_codex.py', '--label "<name>" --chat ',
     'chat_id', 'a chat id the store minted'),
    ('sessions_seat_handover.py', '=role join coordinator --harness codex --chat ',
     'chat', 'a chat id the store minted'),
    ('sessions_role_codex.py', ' sessions.py role release ',
     'role', A_ROLE),
    ('sessions_role_codex.py', 'sessions.py role release {role} --to ',
     'member', 'a member id, never the name beside it'),
    ('sessions_role_codex.py', 'releases it to you first: role release {role} --to ',
     'member', 'a member id, never the name beside it'),
    ('sessions_role_codex.py', 'sessions.py role claim {role} --takeover --to ',
     'member', 'a member id, never the name beside it'),
    ('sessions_role_release.py', 'sessions.py role release ',
     'held', A_ROLE),
    ('sessions_role_release.py', 'Say which of its open jobs stay for ',
     'others', PROSE),
    ('sessions_role_release.py', '={jobs} is no open job of ',
     'chat', PROSE),
    ('sessions_role_release.py', '(sessions.py ask --answer ',
     'first', 'a handle (a3)'),
    ('sessions_role_release.py', '=  sessions.py ',
     "shlex.join([*words, *(['--unfinished'] if args.unfinished else []), '--confirm', digest])", "the caller's own words, each quoted by shlex"),
    ('sessions_role_release.py', '=First claim, no work moves. Your open jobs are ',
     'role', PROSE),
    ('sessions_role_release.py', '=  already open with ',
     'work.name_of(conn, move.target)', PROSE),
    ('sessions_role_release.py', '=a {operation} is open in ',
     'tree.as_posix()', PROSE),
    ('sessions_role_seat.py', "'s chat: sessions.py role show ",
     'name', A_ROLE),
    ('sessions_role_seat.py', 'Next, {who}: sessions.py role claim ',
     'name', A_ROLE),
    ('sessions_role_seat.py', 'this chat can claim it back: sessions.py role claim ',
     'name', A_ROLE),
    ('sessions_role_shelf.py', 'sessions.py role release ',
     'role', A_ROLE),
    ('sessions_role_shelf.py', 'sessions.py role claim ',
     'role', A_ROLE),
    ('sessions_role_shelf.py', '={len(numbers)} open job',
     "'' if len(numbers) == 1 else 's'", PROSE),
    ('sessions_role_standby.py', 'sessions.py role leave ',
     'role', A_ROLE),
    ('sessions_role_standby.py', 'sessions.py role claim ',
     'role', A_ROLE),
    ('sessions_role_standby.py', 'sessions.py role join ',
     'role', A_ROLE),
    ('sessions_role_standby.py', '=j{number} is open again with ',
     'name', PROSE),
    ('sessions_role_standby.py', '=sessions.py job j{job} --owner ',
     'word', 'command_word(...), role:<role> or the fixed <that chat>'),
    ('sessions_role_work.py', 'sessions.py role release ',
     'role', A_ROLE),
    ('sessions_role_work.py', 'sessions.py role claim ',
     'role', A_ROLE),
    ('sessions_role_work.py', '--because "<why>", or open ',
     'name', PROSE),
    ('sessions_role_work.py', '={name} has the work of {role}, {count} open job',
     's', PROSE),
    ('workspaceRoles.ts', ' resume ', 'role', 'a role or member id, refused on parse unless it matches ID [0-9A-Za-z-]+ (no space, quote or shell mark)'),
    ('workspaceRoles.ts', '{role}:', 'member', 'a role or member id, refused on parse unless it matches ID [0-9A-Za-z-]+ (no space, quote or shell mark)'),
    ('workspaceRoles.ts', ' --takeover --to ', 'member', 'a role or member id, refused on parse unless it matches ID [0-9A-Za-z-]+ (no space, quote or shell mark)'),
)


BREAKS = ('. ', ': ', '; ', ', ', '`', ' (', ')')  # the command ended: prose follows
def starts(words):
    """A pattern finding any of `words`; one outside the old forms must start a word (open, not reopen)."""
    return re.compile('|'.join(re.escape(word) if word in COMMAND_FORMS else r'(?<![\w-])' + re.escape(word)
                               for word in words))


COMMAND_START = starts(TRIGGERS)
LINE_START = starts(COMMAND_FORMS + NAME_FLAGS)  # a whole printed line: a bare verb (open, merge) is a prose word there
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
    """An ALLOWED entry: its text ends `before`; a text starting '=' must equal `before` whole (one exact site). Its
    file: a name, or a path's end where names repeat (install.py, index.ts)."""
    return any((path.name == name or path.as_posix().endswith('/' + name)) and expression == field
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


def source_files(root):
    """(path, its reader): the skill's top level, its Pi extension, hooks, mods; test folders and test files left out."""
    skill, hooks, mods = root / 'skills' / 'sessions' / 'skill', root / 'hooks', root / 'mods'
    python = [*skill.glob('*.py'), *(skill / 'pi').rglob('*.py'), *hooks.rglob('*.py'), *mods.rglob('*.py')]
    typescript = [*(skill / 'pi').rglob('*.ts'), *mods.rglob('*.ts')]
    for paths, read in ((python, python_strings), (typescript, typescript_strings)):
        for path in sorted(paths):
            if not ({'tests', 'test', 'node_modules', '__pycache__'} & set(path.relative_to(root).parts)
                    or path.name.endswith(('.d.ts', '.test.ts', '_test.py')) or path.name.startswith('test_')):
                yield path, read


def sources(root):
    return ((path, read(path)) for path, read in source_files(root))


def scan(root):
    """Each unsafe field under `root` as 'path:line: text before {field}'."""
    return [f'{path.relative_to(root).as_posix()}:{line}: {before[-24:]!r} {{{expression}}}'
            for path, strings in sources(root) for line, parts in strings
            for before, expression in command_fields(parts) if unsafe(path, before, expression)]


def test_the_guard_catches_a_raw_name_after_any_command_form():
    """The guard's own red: each form, a raw name field after it, in Python and TypeScript shapes."""
    for form in TRIGGERS:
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
    assert not unsafe(Path('sessions_park_verb.py'), 'park ', 'who.name')
    assert not unsafe(Path('sessions_adopt.py'), 'adopt ', 'who.name')
    for before in ('Run `park ', 'sessions.py park ', 'then unpark '):
        assert unsafe(Path('sessions_park_verb.py'), before, 'who.name')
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


@pytest.mark.parametrize('code, field', [
    ("""f'in {target}: merge --from "{name}"'""", 'name'),
    ("""f"(job j{number} --owner {names(made['owner_id'])})\"""", "names(made['owner_id'])"),
    ("""f'--from {_quoted(name)}'""", '_quoted(name)'),
    ("""f'--space {_quoted(args.space)}'""", '_quoted(args.space)'),
    ("""COMMAND = 'in {target}: merge --from {source}'""", 'source'),
    ("""f'`send --to {who.name}` first'""", 'who.name'),
    ("""f'run `resume {row.label}` to go on'""", 'row.label'),
    ("""f'unpark {who.label}'""", 'who.label'),
    ("""f'run `role join {who.name}` there'""", 'who.name'),
    ("""f'status --next "{job.title}"'""", 'job.title'),
    ("""f'then sessions_status --next {job.title}'""", 'job.title')])
def test_a_field_right_after_a_name_flag_or_a_session_verb_is_judged(code, field):
    """A command printed without `sessions.py` and outside the old verb list: a name flag or session verb starts it."""
    assert hits_in(code) == [field]


def test_a_keyed_field_after_a_name_flag_stays_unjudged():
    assert hits_in("COMMAND = 'in {target}: merge --from {source_key}'") == []
    assert hits_in("f'merge --from {command_word(name, key)} --space {space_id}'") == []


@pytest.mark.parametrize('code, field, typescript', [
    ("'sessions.py forget ' + who.name", 'who.name', False),
    ("'sessions.py forget %s' % who.name", 'who.name', False),
    ("'sessions.py forget %s --off' % (who.name,)", 'who.name', False),
    ("'sessions.py forget %(who)s --off' % {'who': who.name}", 'who.name', False),
    ("f'sessions.py park {key} ' + '--off ' + who.name", 'who.name', False),
    ("const line = 'sessions.py forget ' + row.name;", 'row.name', True),
    ("const line = `sessions.py forget ` + row.name + ' --off';", 'row.name', True),
    ("const line = 'sessions.py forget ' +\n  row.name\n  + ' --off';", 'row.name', True)])
def test_a_concatenated_or_percent_formatted_command_is_judged(code, field, typescript):
    assert hits_in(code, typescript) == [field]


def test_a_concatenated_key_stays_unjudged():
    assert hits_in("'sessions.py forget ' + short_id(who.session_id, ids) + ' --off'") == []
    assert hits_in("const line = 'sessions.py forget ' + commandId(row) + ' --off';", typescript=True) == []


def test_the_scan_reads_a_hook(tmp_path):
    hook = tmp_path / 'hooks' / 'probe.py'
    hook.parent.mkdir()
    hook.write_text("print(f'run `go --space {args.space}` first')\n", encoding='utf-8')
    assert [hit.split(' ')[-1] for hit in scan(tmp_path)] == ['{args.space}']


def typescript_strings_of(text):
    return typescript_strings(_Text(text))


class _Text:
    """Stands for a path: the scanner reads its text; nothing is written."""
    def __init__(self, text):
        self.text = text

    def read_text(self, encoding):
        return self.text
