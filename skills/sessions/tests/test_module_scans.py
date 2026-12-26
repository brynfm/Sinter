"""Scans that read every module of the skill, kept apart from slow tests: a change to any module runs them all.
The history promise (D14: no kept table loses a row), history notes, reads of standard input, hard-coded harness names,
imports. A new scan of the skill's modules goes here; where no split string can hide a hit, a look at the text first
spares the parsing."""
# testing-select: reads skills/sessions/skill/**/*.py, skills/sessions/skill/harnesses.json
import ast
import importlib
import inspect
import json
import re
import warnings
from collections.abc import Mapping
from pathlib import Path

import pytest

import harness_table
import sessions
import sessions_external as external
import sessions_sender_verbs as verbs
import sessions_tagged as tagged
from sessions_base import (CLEARED_NOTE, CURRENT_NOTE, KEPT_NOTE, LINK_BY, MERGE_MOVED, MERGE_NOTE,
                           MOVE_NOTE, MOVED_NOTE, MOVED_TO, NEW_NOTE, QUEUED_TO, STAGE_2_NOTE, TO_TRIAGE_NOTE,
                           TRIAGE_NOTE)
from sessions_handed import DESIGN_NOTE, HANDED_NOTE
from sessions_tagged import MERGE_BACK
from sessions_fold import (CARRIED, CLOSED_WITH, FOLDED_UNDER, REOPENED_WITH, UNFOLDED_APART, UNFOLDED_BY,
                           UNFOLDED_FROM, UNFOLDED_LEFT)
from sessions_relabel import RELABELLED
from sessions_owner import RETITLED
from sessions_role_job import CLOSED_BY, FROM_CHAT
from sessions_role_own import MADE, OPENED
from sessions_role_reopen import REOPENED_BY
from sessions_role_tasks import FROM_TASK

NL = chr(10)
SKILL = Path(sessions.__file__).resolve().parent
PIN_FILE = Path(__file__).with_name('harness_comparisons.json')
RATCHET_SKIPS = ('harness_table.py', 'sessions_harness_verb.py')  # the table's own reader and verb


# -- the history promise (D14) -------------------------------------------------------------------------------------

KEPT_TABLES = ('jobs', 'job_history', 'projects', 'project_history', 'notes', 'job_links', 'refused')
# Any whitespace between words; a schema-qualified name (main.jobs) and quoted forms ("jobs", [jobs], `jobs`).
_QUOTED = '["`\\[]?'
_CLOSED = '["`\\]]?'
DELETE_KEPT = re.compile(f'DELETE\\s+FROM\\s+(?:{_QUOTED}\\w+{_CLOSED}\\s*\\.\\s*)?{_QUOTED}'
                         '(jobs|job_history|projects|project_history|notes|job_links|refused)(?![A-Za-z0-9_])', re.I)
_DELETE_HEAD = re.compile('DELETE\\s+FROM\\s*$', re.I)  # a built statement's text up to its table
_DELETE_FIELD = re.compile('DELETE\\s+FROM\\s*\\{(\\w*)', re.I)  # str.format: the field naming the table
_DELETE_PERCENT = re.compile('DELETE\\s+FROM\\s*%s', re.I)


def _name_of(node):
    return node.id if isinstance(node, ast.Name) else ''


def _text(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _formatted_delete(node):
    """A DELETE FROM whose table is built: an f-string `DELETE FROM {name}`, `'DELETE FROM ' + name`,
    `'DELETE FROM {}'.format(name)` or `'DELETE FROM %s' % name`; that name ('' when no plain name); else None.
    Limit: a statement built in steps (its head in a variable, then joined) is not seen."""
    if isinstance(node, ast.JoinedStr) and len(node.values) > 1 and _text(node.values[0]) is not None:
        if not _DELETE_HEAD.search(_text(node.values[0])):
            return None
        part = node.values[1]
        return _name_of(part.value) if isinstance(part, ast.FormattedValue) else ''
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and _text(node.left) is not None:
        return _name_of(node.right) if _DELETE_HEAD.search(_text(node.left)) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and _text(node.left) is not None:
        if not _DELETE_PERCENT.search(_text(node.left)):
            return None
        first = node.right.elts[0] if isinstance(node.right, ast.Tuple) and node.right.elts else node.right
        return _name_of(first)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'format'
            and _text(node.func.value) is not None):
        field = _DELETE_FIELD.search(_text(node.func.value))
        if field is None:
            return None
        if field.group(1) and not field.group(1).isdigit():
            return next((_name_of(item.value) for item in node.keywords if item.arg == field.group(1)), '')
        index = int(field.group(1) or 0)
        return _name_of(node.args[index]) if index < len(node.args) else ''
    return None


def _resolved(node, module):
    """The table names a loop's iterable holds: string literals, names and starred names read from `module`."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [name for item in node.elts for name in _resolved(item, module)]
    if isinstance(node, ast.Starred):
        return _resolved(node.value, module)
    if isinstance(node, ast.Constant):
        return [node.value]
    if isinstance(node, (ast.Name, ast.Attribute)):
        value = module
        for part in ast.unparse(node).split('.'):
            value = getattr(value, part)
        return list(value) if isinstance(value, (tuple, list, frozenset, set)) else ['?']
    return ['?']


def deleted_tables(tree, module_name):
    """Every table a built DELETE FROM in `tree` can name, through the loop it formats; '?' for one not resolved
    (outside a loop over its name, or an iterable not read)."""
    if all(_formatted_delete(node) is None for node in ast.walk(tree)):
        return []
    found, placed = [], set()
    for loop in ast.walk(tree):
        if isinstance(loop, ast.For) and isinstance(loop.target, ast.Name):
            for node in ast.walk(loop):
                if _formatted_delete(node) == loop.target.id and id(node) not in placed:
                    placed.add(id(node))
                    found.extend(_resolved(loop.iter, importlib.import_module(module_name)))
    found.extend('?' for node in ast.walk(tree) if _formatted_delete(node) is not None and id(node) not in placed)
    return found


def test_the_built_delete_scanner_sees_a_planted_loop_and_a_planted_statement():
    planted = ("for table in ('waits', 'jobs'):" + NL + "    conn.execute(f'DELETE FROM {table} WHERE session = ?')"
               + NL + "conn.execute(f'DELETE FROM {name}')" + NL)
    assert deleted_tables(ast.parse(planted), 'sessions_store') == ['waits', 'jobs', '?']
    built = ("for table in ('jobs',):" + NL + "    conn.execute('DELETE FROM ' + table)" + NL
             + "    conn.execute('DELETE FROM {} WHERE x'.format(table))" + NL
             + "    conn.execute('DELETE FROM {name}'.format(name=table))" + NL
             + "    conn.execute('DELETE FROM %s' % table)" + NL + "conn.execute('DELETE FROM ' + name)" + NL)
    assert deleted_tables(ast.parse(built), 'sessions_store') == ['jobs', 'jobs', 'jobs', 'jobs', '?']
    assert deleted_tables(ast.parse("conn.execute('DELETE FROM waits WHERE ' + where)"), 'sessions_store') == []
    for text in ("'delete from  Job_History WHERE job = ?'", '"""DELETE' + NL + '   FROM jobs"""',
                 "'DELETE FROM main.jobs'", "'DELETE FROM [jobs]'", "'DELETE FROM `projects`'",
                 "'DELETE FROM \"main\".\"project_history\"'", "'DELETE FROM [main] . [jobs]'"):
        assert DELETE_KEPT.search(text), text
    assert not DELETE_KEPT.search("conn.execute('DELETE FROM jobs_old')")
    assert not DELETE_KEPT.search("conn.execute('DELETE FROM main.jobs_old')")


def test_no_delete_of_role_bindings():
    for path in (SKILL / 'sessions_role_store.py', SKILL / 'sessions_store.py', *sorted(SKILL.glob('*.py'))):
        assert not re.search(r'DELETE\s+FROM\s+role_bindings', path.read_text(encoding='utf-8'), re.I), path.name


# Kept for ever (j383; j478 schema 21): no row of these goes, job_history and job_links are append-only, a note's
# title and text never change. Read off the AST (ledger M-T2-1): each string expression whole (adjacent literals, a
# comment between them, a `+` chain); an f-string's {...} or a + operand not a string read as {?}: any column.
# Comments are not code: never read.
def _table(names):
    """A table among `names`: bare, quoted ("", ``, []) or schema-qualified (main.notes)."""
    return r'(?:["`\[]?\w+["`\]]?\s*\.\s*)?["`\[]?(?:' + names + r')["`\]]?(?!\w)'


_KEPT_SQL = re.compile(
    r'(?i)\b(DELETE\s+FROM\s+' + _table('jobs|job_history|notes|job_links|refused')
    + r'|UPDATE\s+(OR\s+\w+\s+)?' + _table('job_history|job_links')
    + r'|DROP\s+TABLE\s+(IF\s+EXISTS\s+)?' + _table('job_history|notes|job_links|refused')
    + r'|REPLACE\s+INTO\s+' + _table('job_history|notes|job_links|refused')
    + r'|UPDATE\s+(OR\s+\w+\s+)?' + _table('notes')
    + r'\s+SET\s+(?:(?!\bWHERE\b)[^;])*?(?<![\w.])["`\[]?(title|text|\{\?\})["`\]]?\s*=)')
_JOBS_DROP = re.compile(r'(?i)\bDROP\s+TABLE\s+(IF\s+EXISTS\s+)?' + _table('jobs'))
# The one change job_links takes: merge repointing who wrote a link (a sessions key, never the pair's state).
_LINK_REPOINT = ('sessions_notes_store.py', 'UPDATE job_links SET by = ? WHERE by = ?')


def _flat(node):
    """A string expression's text (see _KEPT_SQL), else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ''.join(part.value if isinstance(part, ast.Constant) else '{?}' for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _flat(node.left), _flat(node.right)
        if left is not None or right is not None:
            return (left if left is not None else '{?}') + (right if right is not None else '{?}')
    return None


def _texts(node):
    """Every string expression under `node`, each whole once (its parts not again)."""
    flat = _flat(node)
    if flat is not None:
        yield flat
        return
    for child in ast.iter_child_nodes(node):
        yield from _texts(child)


def _kept_sql_broken(name, tree):
    texts = list(_texts(tree))
    repoints = sum(text.count(_LINK_REPOINT[1]) for text in texts)
    found = [f'{name}: {m.group(0)}' for text in texts for m in _KEPT_SQL.finditer(text)
             if (name, text[m.start():m.start() + len(_LINK_REPOINT[1])]) != _LINK_REPOINT or repoints != 1]
    drops = [m.group(0) for text in texts for m in _JOBS_DROP.finditer(text)]
    return found + [f'{name}: {drop}' for drop in drops if name != 'sessions_store.py' or len(drops) != 1]


_BROKEN = {  # one fixture per form the guard reads (ledger M-T2-1 added the last five groups)
    'split literals': "'DELETE FROM '" + NL + "    'notes WHERE id = ?'",
    'split f-strings': "f'UPDATE notes '" + NL + "f'SET text = ?'",
    'links update': "'UPDATE job_links SET kind = ?'", 'drop refused': "'DROP TABLE IF EXISTS refused'",
    'lower case': "'delete from job_links'", 'title among': "'UPDATE notes SET read_at = ?, title = ? WHERE id = ?'",
    'replace': "'REPLACE INTO notes VALUES (1)'", 'or replace': "'UPDATE OR REPLACE job_links SET by = ?'",
    'delete refused': "'DELETE FROM refused'",
    'quoted column': "'UPDATE notes SET \"title\" = ? WHERE id = ?'",
    'bracketed column': "'UPDATE notes SET read_at = ?, [text] = ?'",
    'backticked column': "'UPDATE notes SET `text` = ?'",
    'f-string column': "f'UPDATE notes SET {column} = ? WHERE id = ?'",
    'joined column': "'UPDATE notes SET ' + column + ' = ?'",
    'comment between literals': "'UPDATE notes '  # the note" + NL + "    'SET text = ?'",
    'comment between link literals': "'UPDATE '  # links" + NL + "    'job_links SET kind = ?'",
    'quoted table': "'UPDATE \"notes\" SET title = ?'", 'qualified table': "'UPDATE main.notes SET text = ?'",
    'qualified quoted table': "'UPDATE main.\"job_links\" SET kind = ?'",
    'bracketed table': "'DELETE FROM [refused]'", 'quoted drop': "'DROP TABLE \"notes\"'"}
_ALLOWED = {
    'read mark': "'UPDATE notes SET read_at = ? WHERE text = ?'", 'owner': "'UPDATE notes SET owner = ? WHERE owner = ?'",
    'other table': "'DELETE FROM notes_old'", 'resent': "'UPDATE refused SET resent = ? WHERE id = ?'",
    'f-string other table': "f'UPDATE relayed_answers SET {column} = ? WHERE {column} = ?'",
    'quoted where': "'UPDATE notes SET read_at = ? WHERE \"text\" = ?'",
    'comment': "'UPDATE notes SET read_at = ?'  # never 'UPDATE notes SET title = ?'" + NL}


@pytest.mark.parametrize('form', _BROKEN)
def test_the_kept_rows_guard_reads_each_form(form):
    assert _kept_sql_broken('planted.py', ast.parse(f'conn.execute({_BROKEN[form]})')), _BROKEN[form]


@pytest.mark.parametrize('form', _ALLOWED)
def test_the_kept_rows_guard_allows(form):
    assert _kept_sql_broken('planted.py', ast.parse(f'conn.execute({_ALLOWED[form]})')) == [], _ALLOWED[form]


def test_the_link_repoint_is_allowed_in_its_one_file_only():
    assert _kept_sql_broken('planted.py', ast.parse(f'conn.execute({_LINK_REPOINT[1]!r})'))
    assert _kept_sql_broken(_LINK_REPOINT[0], ast.parse(f'conn.execute({_LINK_REPOINT[1]!r})')) == []


def test_no_code_deletes_a_job_or_rewrites_its_history(tmp_path):
    """j383 (the user 2026-10-20): job records are kept for ever, and job_history (a row with its time at each stage
    change, intake to done) is append-only: a timesheet reads both. A job closes, never goes; the one DROP is the
    jobs rebuild (schemas 3 -> 4 and 16 -> 17), after its rows are copied across. j478: notes, job_links and refused
    rows too (spec P1, S). One parse of a module serves both guards, and none is left out by its text."""
    found, built = [], {}
    for path in sorted(SKILL.glob('*.py')):
        source = path.read_text(encoding='utf-8')
        assert DELETE_KEPT.search(source) is None, path.name
        tree = ast.parse(source)
        found += _kept_sql_broken(path.name, tree)
        built[path.name] = deleted_tables(tree, path.stem)
    assert found == []
    assert {'statuses', 'ask_answers', 'former_ids'} <= set(built['sessions_store.py'])  # its two loops were read
    for name, tables in built.items():
        assert '?' not in tables and not set(tables) & set(KEPT_TABLES), (name, tables)


# -- every history note the skill writes, admin or activity ----------------------------------------------------------

WRITERS = ('_history', 'add_history', 'set_stage', 'close_job', 'reopen_job', 'link_job')  # note: 6th argument
NOT_JOB_HISTORY = ('sessions_accounts.py', 'sessions_worktrees.py')  # a `_history` of their own (accounts, git)
PASS = ('passthrough', ())  # a writer's own `note` parameter: its callers' notes are listed


def _sample(template, **fields):
    return template.format(**fields)


# (file, the note argument as written) -> (admin | activity | passthrough, notes it writes). A new writer fails the
# test until it is listed here; an admin note restarts no job's untouched clock (sessions_tagged.ADMIN_NOTES).
NOTES = {
    ('sessions_store.py', 'note'): PASS,  # set_stage, reopen_job, link_job
    ('sessions_store.py', 'note or how'): PASS,  # close_job
    ('sessions_store.py', 'NEW_NOTE'): ('admin', (NEW_NOTE,)),
    ('sessions_store.py', 'CURRENT_NOTE'): ('admin', (CURRENT_NOTE,)),
    ('sessions_store.py', 'MOVED_TO.format(owner=owner_name) if owner_name else MOVED_NOTE'):
        ('admin', (_sample(MOVED_TO, owner='ships'), MOVED_NOTE)),
    ('sessions_store.py', "'done'"): ('activity', ('done',)),
    ('sessions_store.py', "'dropped'"): ('activity', ('dropped',)),
    ('sessions_store.py', "'off the next list'"): ('activity', ('off the next list',)),
    ('sessions_coordinator_store.py', 'NEW_NOTE'): ('admin', (NEW_NOTE,)),
    ('sessions_coordinator_store.py', 'QUEUED_TO.format(name=name)'): ('admin', (_sample(QUEUED_TO, name='ships'),)),
    ('sessions_coordinator_store.py', "'dropped'"): ('activity', ('dropped',)),
    ('sessions_coordinator_store.py', "RETITLED.format(old=found['title'] or '')"):
        ('activity', (_sample(RETITLED, old='Queued'),)),  # ledger M-T13-3: as `job --title` writes
    ('sessions_external_store.py', 'NEW_NOTE'): ('admin', (NEW_NOTE,)),
    ('sessions_external_store.py', 'CLEARED_NOTE'): ('admin', (CLEARED_NOTE,)),
    ('sessions_external_store.py', "'dropped by the coordinator'"): ('activity', ('dropped by the coordinator',)),
    ('sessions_merge_fold.py', 'MOVED.format(source=fold.noted)'): ('admin', (_sample(MERGE_MOVED, source='Old'),)),
    ('sessions_merge_back_jobs.py', 'MERGE_BACK.format(target=came_from, number=before.merge)'):
        ('admin', (_sample(MERGE_BACK, target='effects', number=7),)),
    ('sessions_project_commands.py', 'LINK_BY.format(change=_link_change(found, new_project, new_phase), who=who)'):
        ('admin', (_sample(LINK_BY, change='project none -> p1', who='guns'),
                   _sample(LINK_BY, change='phase none -> build', who='project manager'),
                   _sample(LINK_BY, change='project p1 -> p2, phase build', who='guns'),
                   _sample(LINK_BY, change='project p2 -> none, phase build -> none', who='terrain'))),
    ('sessions_fold.py', 'FOLDED_UNDER.format(new=new_job, caller=caller_name)'):
        ('activity', (_sample(FOLDED_UNDER, new=9, caller='guns'),)),
    ('sessions_role_job.py', 'line'):  # given text never stands first: not the coordinator's, not bookkeeping
        ('activity', (_sample(FROM_CHAT, chat='ships') + 'moved from guns to ships', '',
                      _sample(FROM_CHAT, chat='ships') + 'coordinator: ' + NEW_NOTE)),
    # its first line counts as the chat's word on the job: the moment is the job's own, so the clock stays as it was
    ('sessions_role_job.py', 'FROM_CHAT.format(chat=chat) + own_jobs.MADE'):
        ('activity', (_sample(FROM_CHAT, chat='ships') + MADE,)),
    ('sessions_role_job.py', 'FROM_CHAT.format(chat=chat) + own_jobs.OPENED'):
        ('activity', (_sample(FROM_CHAT, chat='ships') + OPENED,)),
    ('sessions_role_own.py', 'store.MOVED_NOTE'): ('admin', (MOVED_NOTE,)),  # the same chat under its new id
    ('sessions_role_reopen.py', 'prefix + REOPENED_BY.format(by=note_text.one_line(by), closed=closed.words())'):
        ('activity', (_sample(REOPENED_BY, by='guns', closed='closed by ships'),
                      'coordinator: ' + _sample(REOPENED_BY, by='guns', closed='closed by ships'))),
    ('sessions_role_tasks.py', 'each.text'):
        ('activity', tuple(_sample(FROM_TASK, id=3, sender=sender, chat='ships', at='now') + ':\nmoved to terrain'
                           for sender in ('', ' codex-1a2b3c4d'))),
    ('sessions_fold.py', 'UNFOLDED_FROM.format(new=new)'): ('activity', (_sample(UNFOLDED_FROM, new=9),)),
    ('sessions_fold.py', 'CLOSED_WITH.format(new=new)'): ('activity', (_sample(CLOSED_WITH, new=9),)),
    ('sessions_fold.py', 'UNFOLDED_BY.format(new=new, path=path)'):
        ('activity', (_sample(UNFOLDED_BY, new=9, path='queue --drop'), _sample(UNFOLDED_BY, new=9, path=CLOSED_BY))),
    ('sessions_fold.py', 'CARRIED.format(target=target, new=new)'): ('activity', (_sample(CARRIED, target=8, new=9),)),
    ('sessions_fold.py', 'REOPENED_WITH.format(new=new)'): ('activity', (_sample(REOPENED_WITH, new=9),)),
    # UNFOLDED_FROM above: written twice (unfold, carry_folds)
    ('sessions_fold.py', 'why'): ('activity', (_sample(UNFOLDED_APART, new=9), _sample(UNFOLDED_LEFT, new=9))),
    ('sessions_handover.py', "'done'"): ('activity', ('done',)),
    ('sessions_outside_verbs.py', "'done'"): ('activity', ('done',)),
    ('sessions_jobs.py', "'gate'"): ('activity', ('gate',)),
    ('sessions_jobs.py', 'name'): ('activity', ('brainstorming', 'writing-plans', 'subagent-driven-development')),
    ('sessions_jobs.py', "f'{invocation.script} {task}'"): ('activity', ('task-done 3', 'task-brief 4')),
    ('sessions_jobs.py', "'review-package'"): ('activity', ('review-package',)),
    ('sessions_relabel.py', 'RELABELLED.format(note=made)'): ('activity', (_sample(RELABELLED, note=4),)),
    ('sessions_relabel.py', "f'from note n{number}'"): ('activity', ('from note n4',)),
    ('sessions_repeat.py', "f'not a repeat of j{other}'"): ('activity', ('not a repeat of j9',)),
    ('sessions_handed.py', "HANDED_NOTE.format(target=target['id'])"): ('activity', (_sample(HANDED_NOTE, target=9),)),
    ('sessions_handed.py', 'DESIGN_NOTE.format(source=source)'): ('activity', (_sample(DESIGN_NOTE, source=9),)),
    ('sessions_work.py', "'dropped from the queue'"): ('activity', ('dropped from the queue',)),
    ('sessions_work.py', "'correction'"): ('activity', ('correction',)),
    ('sessions_work.py', "MERGE_NOTE.format(target=target['id'])"): ('activity', (_sample(MERGE_NOTE, target=9),)),
    ('sessions_work.py', 'note'): ('activity', ('', 'not needed: the panel went')),  # drop, its --why or none
    ('sessions_work.py', "'reopened'"): ('activity', ('reopened',)),
    ('sessions_work.py', 'KEPT_NOTE.format(why=kept)'): ('activity', (_sample(KEPT_NOTE, why='still wanted'),)),
    ('sessions_triage.py', 'note'): ('activity', (_sample(TRIAGE_NOTE, why='landed in j9'),)),  # triage close
    # F3: a retitle is an edit (restarts the clock); an untitled job named by --doing, the coordinator's (prefix) too
    ('sessions_owner.py', "prefix + RETITLED.format(old=found['title'] or '')"):
        ('activity', (_sample(RETITLED, old='Dock lights'), _sample(RETITLED, old='untitled (brainstorming)'),
                      _sample(RETITLED, old=''), 'coordinator: ' + _sample(RETITLED, old='Dock lights'),
                      'coordinator: undo: ' + _sample(RETITLED, old='Dock lamps'))),  # the undo's: the same action
    # F1, F2 (task 14): the flag and a move are bookkeeping; the coordinator's close, reopen and unfold are activity,
    # as the owner's own (ruling R11: a coordinator's action is classified as the same action by the owner)
    ('sessions_owner.py', 'CURRENT_NOTE'): ('admin', (CURRENT_NOTE,)),  # a moved job stays started
    # a job moved with its role: bookkeeping, as a move by hand
    ('sessions_role_work.py', 'CURRENT_NOTE'): ('admin', (CURRENT_NOTE,)),
    ('sessions_role_work.py', "note + (MOVED_ORIGIN.format(origin=job['origin']) if listed else '')"):
        ('admin', (_sample(MOVE_NOTE, source='guns', target='rivers'), 'moved from rivers to ships (was next)')),
    ('sessions_owner.py', 'prefix + moved'):
        ('admin', (_sample(MOVE_NOTE, source='guns', target='ships'), 'moved from guns to ships (was next)',
                   'coordinator: ' + _sample(MOVE_NOTE, source='UI', target='ships'),
                   'coordinator: undo: ' + _sample(MOVE_NOTE, source='ships', target='UI'))),
    ('sessions_owner.py', 'PREFIX + TO_TRIAGE_NOTE.format(why=change.why)'):
        ('admin', ('coordinator: ' + _sample(TO_TRIAGE_NOTE, why='landed in j9'),)),
    ('sessions_owner.py', 'PREFIX + CLOSED_FOR.format(how=how, because=change.because, why=change.why)'):
        ('activity', ('coordinator: dropped: cancelled: the owner cancelled it', 'coordinator: done: landed: in j9')),
    ('sessions_owner.py', 'PREFIX + REOPENED + was'): ('activity', ('coordinator: reopened',
                                                                   'coordinator: reopened (was next)')),
    ('sessions_owner.py', 'PREFIX + sessions_fold.UNFOLDED_FROM.format(new=new)'):
        ('activity', ('coordinator: ' + _sample(UNFOLDED_FROM, new=9),)),
}


def _note_argument(call, name):
    """The note a writer call passes, as written; None when it writes no row (link_job without a stamp)."""
    keywords = {item.arg: item.value for item in call.keywords}
    if name == 'link_job' and len(call.args) < 5 and 'stamp' not in keywords:
        return None
    given = call.args[5] if len(call.args) > 5 else keywords.get('note')
    if given is not None:
        return ast.unparse(given)
    if name == 'close_job':
        return ast.unparse(call.args[2])  # no note: the row's note is how it closed
    return "'reopened'" if name == 'reopen_job' else "''"


def _notes_written():
    found = []
    for path in sorted(SKILL.glob('*.py')):
        source = path.read_text(encoding='utf-8')
        for call in ast.walk(ast.parse(source)) if any(name in source for name in WRITERS) else ():
            if not isinstance(call, ast.Call):
                continue
            name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, 'id', None)
            if name not in WRITERS or (name == '_history' and path.name in NOT_JOB_HISTORY):
                continue
            note = _note_argument(call, name)
            if note is not None:
                found.append((path.name, note))
    return found


def test_every_history_note_literal_is_classified():
    written = _notes_written()
    assert [item for item in written if item not in NOTES] == []  # a new note: classify it in NOTES
    assert [item for item in NOTES if item not in written] == []  # a note no longer written: its entry goes
    for (file, argument), (kind, samples) in NOTES.items():
        for sample in samples:
            assert tagged.is_admin(sample) is (kind == 'admin'), (file, argument, sample)
    # rows written by SQL, not a writer call: the 2 -> 3 upgrade's one row per job, and _history itself
    inserts = {path.name: path.read_text(encoding='utf-8').count('INSERT INTO job_history')
               for path in SKILL.glob('*.py')}
    assert {name: count for name, count in inserts.items() if count} == {'sessions_store.py': 2}
    assert tagged.is_admin(STAGE_2_NOTE) and tagged.is_admin(_sample(MOVE_NOTE, source='guns', target='ships'))
    assert tagged.is_admin('coordinator: ' + _sample(QUEUED_TO, name='ships'))  # by the rest of the note
    assert not tagged.is_admin('') and not tagged.is_admin('coordinator: ')
    assert not tagged.is_admin('new work came in') and not tagged.is_admin('current affairs')


# -- standard input ---------------------------------------------------------------------------------------------------

# j571 (j461 S-M1, R-M4): every standard-input read in the skill, subfolders too. A new one: classify it in
# verbs.STDIN_TEXT (text a reader sees) or verbs.HOOK_STDIN, or say here why it is code-made; then update the count.
STDIN_READS = {
    'sessions.py': 6,  # remote --hook, after-clear, permission, fable --hook: HOOK_STDIN; background: STDIN_TEXT; the
    # sixth is _hook_input's own read
    'sessions_background.py': 1,  # background --hook fast path: S-I1's caller check before any save
    'sessions_files.py': 1,  # `--text-file -`: its argument is classified (text_file)
    'sessions_pi_session.py': 1,  # join --add nonce: read_nonce keeps 64 lowercase hex only (code-made)
    'sessions_trust_floor.py': 1,  # the store change's yes typed at the terminal, compared, never stored
    'prepush_scan.py': 2,  # git's pre-push ref lines, a git hook, no sessions verb
    'guard_pi.py': 1,  # Pi's guard hook: Pi's tool call JSON, judged, never stored
    'codex_server_child.py': 1,  # the server's checked request; its free text goes to msg's own checks, no verb line
    'helper.py': 1,  # store helper: the person's confirmation at the terminal (root helper, no sessions verb)
}
STDIN_READ = re.compile(r"sys\.stdin\.buffer\.read\(|read_nonce\(sys\.stdin|getattr\(sys\.stdin, 'buffer'"
                        r"|(?<![\w.])_hook_input\(\)|(?<![\w.])input\(|sys\.stdin\.read|= sys\.stdin(?!\.isatty)")


def test_every_stdin_read_classified():
    found = {}
    for path in SKILL.rglob('*.py'):
        source = path.read_text(encoding='utf-8')
        lines = source.splitlines() if 'stdin' in source or 'input(' in source else ()  # what STDIN_READ holds
        count = sum(len(STDIN_READ.findall(line)) for line in lines if not line.lstrip().startswith('def '))
        if count:
            found[path.name] = count
    assert found == STDIN_READS
    for verb, flag in verbs.STDIN_TEXT.items():
        assert flag is None or flag in vars(sessions.build_parser().parse_args([*verb, f'--{flag}'])), verb
    assert not set(verbs.STDIN_TEXT) & verbs.HOOK_STDIN


# -- ratchet: no new hard-coded harness comparison in SK/*.py --------------------------------------------------------

def harness_strings() -> frozenset[str]:
    """Table names, non-empty row prefixes, process names: what a hard-coded harness comparison holds."""
    found: set[str] = set()
    for name, harness in harness_table.load().harnesses.items():
        found.add(name)
        found.update(harness.process_names)
        if harness.row_prefix:
            found.add(harness.row_prefix)
    return frozenset(found)


def holds_harness_string(node: ast.expr, strings: frozenset[str]) -> bool:
    """A string constant in `strings`, or a tuple, set or list literal holding one."""
    items = node.elts if isinstance(node, (ast.Tuple, ast.Set, ast.List)) else [node]
    return any(isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value in strings
               for item in items)


def count_harness_comparisons(path: Path) -> int:
    """`Compare` nodes where one operand holds a harness string and another is a Name or Attribute."""
    strings, source = harness_strings(), path.read_text(encoding='utf-8')
    count = 0
    if not re.search('["\'](' + '|'.join(map(re.escape, strings)) + ')["\']', source):  # parsing is the slow part
        return 0
    for node in ast.walk(ast.parse(source, filename=str(path))):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        if any(holds_harness_string(operand, strings)
               and any(isinstance(other, (ast.Name, ast.Attribute)) for other in operands if other is not operand)
               for operand in operands):
            count += 1
    return count


def check_comparison_ratchet(folder: Path, pinned: Mapping[str, int]) -> list[str]:
    """Each folder/*.py (RATCHET_SKIPS aside) at or under its pinned count (absent = 0): a rise -> AssertionError;
    returns a line per fall, to lower the pin file by hand."""
    counts = {path.name: count_harness_comparisons(path) for path in sorted(folder.glob('*.py'))
              if path.name not in RATCHET_SKIPS}
    rises = [f'{name}: {count} harness comparisons, pinned {pinned.get(name, 0)}: read harness_table instead'
             for name, count in counts.items() if count > pinned.get(name, 0)]
    assert not rises, '; '.join(rises)
    return [f'lower {name} to {counts.get(name, 0)} in harness_comparisons.json'
            for name in sorted(pinned) if counts.get(name, 0) < pinned[name]]


def report_ratchet(folder: Path, pinned: Mapping[str, int]) -> None:
    """A fall passes (spec D4) and warns: the run summary shows a warning; print is captured on a pass."""
    for line in check_comparison_ratchet(folder, pinned):
        warnings.warn(UserWarning(line))


def test_no_new_harness_comparisons():
    report_ratchet(SKILL, json.loads(PIN_FILE.read_text(encoding='utf-8')))


@pytest.mark.parametrize('source, count', [
    ('harness == "pi"', 1), ('"claude" in name', 1), ('row.kind in ("claude", "agy")', 1),
    ('first < "ag-" < last', 1), ('row.id.startswith("pi-")', 0), ('kind(row) == "codex"', 0), ('"pi" == "pi"', 0),
    ('harness == other', 0), ('harness == "gemini"', 0),
])
def test_count_harness_comparisons_forms(tmp_path, source, count):
    path = tmp_path / 'sample.py'
    path.write_text(f'value = {source}', encoding='utf-8')
    assert count_harness_comparisons(path) == count


SAMPLE = chr(10).join(['def sample(harness, row):', '    if harness == "pi":', '        return 1',
                       '    return row.kind in ("claude", "agy")', ''])  # two comparisons


def test_the_ratchet_fails_on_one_more_and_passes_on_one_fewer(tmp_path):
    (tmp_path / 'sample.py').write_text(SAMPLE, encoding='utf-8')
    with pytest.raises(AssertionError, match='sample.py: 2 harness comparisons, pinned 1: read harness_table instead'):
        check_comparison_ratchet(tmp_path, {'sample.py': 1})
    with pytest.raises(AssertionError, match='pinned 0: read harness_table instead'):
        check_comparison_ratchet(tmp_path, {})  # a file absent from the pin file counts 0
    assert check_comparison_ratchet(tmp_path, {'sample.py': 3}) == ['lower sample.py to 2 in harness_comparisons.json']
    assert check_comparison_ratchet(tmp_path, {'sample.py': 2}) == []


def test_a_ratchet_fall_shows_as_a_warning(tmp_path):
    (tmp_path / 'sample.py').write_text(SAMPLE, encoding='utf-8')
    with pytest.warns(UserWarning, match='lower sample.py to 2 in harness_comparisons.json'):
        report_ratchet(tmp_path, {'sample.py': 3})


# -- imports ---------------------------------------------------------------------------------------------------------

def _sinterlib_imports(source):
    """Every import of sinterlib in `source`, any form (ast: statements after `;`, under try/if, continued lines);
    comments naming sinterlib are no import."""
    found = []
    for node in ast.walk(ast.parse(source)) if 'sinterlib' in source else ():
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if alias.name.startswith('sinterlib')]
        elif isinstance(node, ast.ImportFrom) and (node.module or '').startswith('sinterlib'):
            found.append(node.module)
        elif isinstance(node, ast.Call):
            called = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
            first = node.args[0] if node.args else None
            if called in ('__import__', 'import_module') and isinstance(first, ast.Constant) \
                    and str(first.value).startswith('sinterlib'):
                found.append(first.value)
    return found


def test_the_sinterlib_guard_sees_every_import_form():
    lf, backslash = chr(10), chr(92)
    for source in ('try:' + lf + '    import sinterlib' + lf + 'except ImportError:' + lf + '    pass',
                   'if X:' + lf + '    import sinterlib', 'x = 1; import sinterlib',
                   'from ' + backslash + lf + '    sinterlib import pack', 'import sinterlib.pack as p',
                   'def f():' + lf + '    from sinterlib import pack', "__import__('sinterlib')",
                   "importlib.import_module('sinterlib.pack')"):
        assert _sinterlib_imports(source), source
    assert _sinterlib_imports('# sinterlib/pack.py names the format' + lf + 'import os') == []


def test_the_installed_skill_never_imports_sinterlib():
    # every module the skill installs (j58 T6 R35); a comment may name sinterlib/pack.py as a format's source (R8)
    modules = sorted(SKILL.glob('**/*.py'))
    assert len(modules) > 5
    found = {path.name: _sinterlib_imports(path.read_text(encoding='utf-8')) for path in modules}
    assert {name: imports for name, imports in found.items() if imports} == {}


# testing.py, testing_fold.py and knowledge_search.py loaded by file path (spec_from_file_location): no module name a
# variable could make sinterlib
DYNAMIC_IMPORT_KEPT = {'sessions_rename.py': ('importlib.util', 'spec_from_file_location'),
                       'sessions_decisions.py': ('importlib.util', 'spec_from_file_location'),
                       'sessions_worktrees_holds.py': ('importlib.util', 'spec_from_file_location')}


def test_no_skill_module_imports_by_a_name_built_at_run_time():
    # ledger T6-M1: the guard above sees a constant name only; a name built at run time is banned as text
    modules = sorted(SKILL.glob('**/*.py'))
    found = {}
    for path in modules:
        text = path.read_text(encoding='utf-8')
        for kept in DYNAMIC_IMPORT_KEPT.get(path.name, ()):
            text = text.replace(kept, '')
        if 'importlib' in text or '__import__' in text:
            found[path.name] = [line.strip() for line in text.splitlines() if 'importlib' in line or '__import__' in line]
    assert found == {}


def test_chain_seam_never_imported_by_name():
    # a by-name copy escapes conftest's patch: code reads sessions_coordination.CHAIN at call time
    found = []
    for path in sorted(SKILL.glob('*.py')):
        source = path.read_text(encoding='utf-8')
        # only a source with the name or a star import can hold one: parsing every module took 1.5 s
        for node in ast.walk(ast.parse(source)) if re.search(r'CHAIN|import[\s\\(]*\*', source) else ():
            if isinstance(node, ast.ImportFrom) and any(
                    alias.name == 'CHAIN' or (alias.name == '*' and node.module == 'sessions_coordination')
                    for alias in node.names):
                found.append(f'{path.name}:{node.lineno}')
    assert found == []
    # I1: a default bound to a real walker at def time would bypass the seam too
    for function in (external.run_external, external.run_release, external._coordinator_caller):
        assert inspect.signature(function).parameters['in_chain'].default is None, function.__name__
