"""A project's knowledge base, found and kept cheaply (j227): researched facts and lessons recorded once, found again by
a ranked one-line search, never by reading files at random. Notes live in docs/knowledge/, area rules in
.claude/rules/areas/; this finds them, shows one note or section, keeps the generated index, and checks the lot.

    knowledge.py setup [--refresh] [--dry-run]       create the core files; --refresh rewrites the standard part
    knowledge.py find WORDS [--limit N]              ranked `path -- description -- checked` lines, never a body
    knowledge.py find --decisions WORDS [--limit N]  decision notes only (default 3), scored on title, description,
                                                     tags; `no decision found: WORDS` and exit 1 when none
    knowledge.py decide --title T --tags a,b ...     record an owner decision as a note in docs/knowledge/decisions/
    knowledge.py show PATH [--section HEADING]       one note, or one section of it; `STALE (...)` first when it is;
                                                     a file over 150 lines or with no frontmatter: its headings only
    knowledge.py index                              regenerate docs/knowledge/INDEX.md
    knowledge.py check [--days N]                    read-only: one line per problem, exit 1 on any error;
                                                     `stale:`, `warn:` and `budget:` lines warn only
    knowledge.py budget [--warn-only]                the gate: over items and `fix:` blocks; exit 0 within, 1 over,
                                                     2 not priced; --warn-only: over items warn, exit 0
    knowledge.py budget --start-line [--json] [--cwd P] [--deadline-seconds S]
                                                     the session-start line or nothing, always exit 0 (hooks)
    knowledge.py fits [FILE...] [--text-file FILE F]... [--new FILE]... [--before REF]
                                                     price a rule-file change set before saving it (FILE from the
                                                     project root, F from the cwd): exit 0 fits,
                                                     1 a file crosses RULE_FILE_TOKENS (do not save), 2 not priced

Run it from the Bash tool, as `python` on Windows and `python3` elsewhere. The project root is the nearest folder at or
above the cwd holding `.git`; paths print POSIX, relative to it, and are accepted with `/` or `\\`.

Code: one module per job beside this file. knowledge_notes.py reads notes, the glossary and rule files (and owns the
frontmatter subset); knowledge_search.py ranks, dates and indexes them; knowledge_check.py audits them;
knowledge_budget.py prices what the rule files load into context, knowledge_budget_fix.py prints budget's gate lines
and exit, knowledge_budget_cache.py keeps a complete run's items per tree and HEAD (knowledge_budget_place.py),
knowledge_budget_start.py builds the session-start line, knowledge_budget_fits.py prices a change set for `fits`;
knowledge_setup.py creates the core files and refreshes the standard part (templates/knowledge-rule.md);
knowledge_decide.py writes decision notes; this file keeps the parser and dispatch.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

STARTED = time.monotonic()  # before the sibling imports: a --start-line deadline counts their time

# `python -I` leaves the script's folder off sys.path: the sibling modules import from it either way.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import knowledge_budget
import knowledge_budget_cache
import knowledge_budget_fits
import knowledge_budget_fix
import knowledge_budget_place
import knowledge_budget_start
from knowledge_check import MAX_LINES, check
from knowledge_decide import DecideFailed, DecideRefusal, DecideRequest, decide, project_path, writing_session
from knowledge_notes import (INDEX, UnsafePath, write_inside, NO_FRONTMATTER, UNCLOSED, Note, blocks, load_notes, project_root, read_note,
                             read_text)
from knowledge_search import (DECISION_LIMIT, FIND_LIMIT, STALE_DAYS, find_decisions, render_index, search,
                              stale)
from knowledge_setup import REFUSED, setup

# Windows: a git.exe in the starting folder must not run in place of git; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')


def emit(text: str) -> None:
    """Print `text` and a newline as UTF-8 bytes, whatever the console's code page. A lone surrogate (a non-UTF-8 file
    name git listed) prints as a backslash escape, never a traceback."""
    data = (text + '\n').encode('utf-8', 'backslashreplace')
    out = getattr(sys.stdout, 'buffer', None)
    if out is None:
        sys.stdout.write(data.decode('utf-8'))
        return
    out.write(data)
    out.flush()


def run_find(root: Path, words: str, limit: int | None, decisions: bool = False) -> int:
    """`find`: the best lines for `words`, or `nothing found: WORDS` and exit 1. `--decisions`: decision notes only,
    or `no decision found: WORDS` and exit 1."""
    if decisions:
        hits = find_decisions(root, words, limit or DECISION_LIMIT)
    else:
        hits = search(root, words, limit or FIND_LIMIT)
    for hit in hits:
        emit(hit.line)
    if not hits:
        emit(f'no decision found: {words}' if decisions else f'nothing found: {words}')
    return 0 if hits else 1


def _relative(root: Path, text: str) -> str | None:
    """`text` (a path with `/` or `\\`, relative to `root` or absolute) as a POSIX path from `root`; None when it
    leaves the project."""
    path = Path(text.replace('\\', '/'))
    try:
        return (path if path.is_absolute() else root / path).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return None


def _section_lines(note: Note, section: str) -> list[str] | None:
    """The heading line and text of the section called `section` (case-insensitive; an exact heading beats a prefix),
    sub-headings and their text included, up to the next heading of the same or a higher level; None when none."""
    wanted = section.lstrip('#').strip().lower()
    found = blocks(note.body)
    exact = [index for index, block in enumerate(found) if block.heading.lower() == wanted]
    prefix = [index for index, block in enumerate(found) if block.heading.lower().startswith(wanted)]
    if not wanted or not (exact or prefix):
        return None
    chosen = (exact or prefix)[0]
    lines = [found[chosen].line, *found[chosen].text]
    for block in found[chosen + 1:]:
        if block.level <= found[chosen].level:
            break
        lines += [block.line, *block.text]
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def _outline(note: Note) -> list[str]:
    """What `show` prints for a file too long to dump, or no note: its line count, then its headings as written, each
    one a valid `--section` argument."""
    headings = [block.line.strip() for block in blocks(note.body)]
    return [f'{note.lines} lines; use --section <heading>', *(headings or ['(no headings)'])]


def run_show(root: Path, text: str, section: str | None) -> int:
    """`show`: a library note or area file, or one section of any project file, after a `STALE (...)` line when its
    note is stale. Without `--section` a file over MAX_LINES, or with no frontmatter (CLAUDE.md, INDEX.md, source),
    prints its outline, never the body: `show CLAUDE.md` once dumped 47,830 characters into a session."""
    relative = _relative(root, text)
    if relative is None:
        emit(f'not inside the project: {text}')
        return 1
    if not (root / relative).is_file():
        emit(f'no such file: {relative}')
        return 1
    note = read_note(root, relative)
    warning = stale(note, root, STALE_DAYS, date.today())
    lines = [warning] if warning else []
    if section is None:
        if note.lines > MAX_LINES or NO_FRONTMATTER in note.problems or UNCLOSED in note.problems:
            lines += _outline(note)
        else:
            lines.append(read_text(root / relative)[0].rstrip('\n'))
    else:
        found = _section_lines(note, section)
        if found is None:
            emit(f'no section "{section}" in {relative}; headings: ' + ('; '.join(note.headings) or '(none)'))
            return 1
        lines += found
    emit('\n'.join(lines))
    return 0


def run_index(root: Path) -> int:
    """`index`: write docs/knowledge/INDEX.md unless it already holds exactly what it would."""
    notes = load_notes(root)
    count = f'{len(notes)} note' + ('' if len(notes) == 1 else 's')
    text = render_index(notes)
    path = root / INDEX
    try:
        if path.is_file() and not path.is_symlink() and read_text(path)[0] == text:
            emit(f'{INDEX} unchanged ({count})')
            return 0
        write_inside(root, path, text.encode('utf-8'))
    except UnsafePath as refused:
        emit(f'{INDEX} not written: {refused}')
        return 1
    emit(f'wrote {INDEX} ({count})')
    return 0


def run_setup(root: Path, refresh: bool, dry_run: bool) -> int:
    """`setup`: one line per action; exit 1 when `--refresh` was refused (a rule file without the markers)."""
    lines = setup(root, refresh, dry_run)
    for line in lines:
        emit(line)
    return 1 if any(line.startswith(REFUSED) for line in lines) else 0


def run_check(root: Path, days: int) -> int:
    """`check`: the errors, then the stale notes behind `stale: `, the warnings behind `warn: `, then the rule budget
    behind `budget: `; exit 1 when there is an error (stale, warn and budget lines warn only)."""
    errors, old, warnings = check(root, days)
    for line in errors:
        emit(line)
    for line in old:
        emit(f'stale: {line}')
    for line in warnings:
        emit(f'warn: {line}')
    for line in knowledge_budget.report(root):
        emit(f'budget: {line}')
    return 1 if errors else 0


def run_budget(root: Path, warn_only: bool) -> int:
    """`budget`: the gate (spec C1 exit table): 0 within or every over item exempt, 1 failing, 2 not priced. A complete
    run then writes the tree's cache entry at the HEAD read before pricing (unknown -> no write); output and exit
    never depend on it (locate and write_entry never raise)."""
    location = knowledge_budget_place.locate(root)
    verdict = knowledge_budget_fix.gate_verdict(root)
    lines, code = knowledge_budget_fix.outcome(verdict, root, warn_only=warn_only)
    for line in lines:
        emit(line)
    knowledge_budget_cache.write_entry(root, verdict, datetime.now(timezone.utc), os.environ, location=location)
    return code


def run_fits(root: Path, args: argparse.Namespace) -> int:
    """`fits` (spec C1 exit table): 0 every named file fits, 1 one crosses the per-file cap, 2 not priced."""
    code, lines = knowledge_budget_fits.fits(root, args.files, [(name, text) for name, text in args.text_file],
                                             args.new, ref=args.before)
    for line in lines:
        emit(line)
    return code


def run_start_line(argv: list[str], started: float) -> int:
    """`budget --start-line` (spec C1 exit table): the line, or `{"line", "key"}` with --json, or nothing; always exit
    0. Argparse errors (SystemExit) and any failure print nothing. The deadline counts from `started` (this process's
    first clock reading), so the imports' time is spent from it."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args = build_parser().parse_args(argv)
        if args.command != 'budget' or not args.start_line:
            return 0
        deadline = None if args.deadline_seconds is None else args.deadline_seconds - (time.monotonic() - started)
        cwd = Path(args.cwd) if args.cwd is not None else Path.cwd()
        line, key = knowledge_budget_start.start_line(cwd, Path.home(), deadline, os.environ,
                                                      knowledge=os.path.abspath(__file__))
        if args.json:
            emit(json.dumps({'line': line, 'key': key}))
        elif line:
            emit(line)
    except (Exception, SystemExit):  # a session start never sees an error from here
        pass
    return 0


def run_decide(root: Path, args: argparse.Namespace) -> int:
    """`decide`: the new note's path, exit 0; a refusal, or a step failing after the write: one line, exit 1."""
    if args.reopen_when is not None and not args.deferred:
        emit('--reopen-when needs --deferred')
        return 1
    body = None
    if args.body_file is not None:
        if project_path(root, os.path.abspath(args.body_file)) is None:  # a note never carries an outside file's text
            emit(f'body file: {args.body_file} is outside the project; write it in the project (temp/)')
            return 1
        try:
            body = Path(args.body_file).read_bytes().decode('utf-8')
        except OSError as error:
            emit(f'body file: {args.body_file} is unreadable ({error.strerror or error})')
            return 1
        except UnicodeDecodeError:
            emit(f'body file: {args.body_file} is not valid UTF-8')
            return 1
    reopen_when = (args.reopen_when or '') if args.deferred else None  # '' = deferred without a trigger: refused
    request = DecideRequest(args.title, args.tags.split(','), body, args.decision, args.why, args.description,
                            args.where or [], args.supersedes, args.amends, reopen_when, args.by, args.date,
                            writing_session(os.environ))
    try:
        path = decide(root, request, date.today())
    except (DecideRefusal, DecideFailed) as error:
        emit(str(error))
        return 1
    emit(path.relative_to(root.resolve()).as_posix())
    return 0


def _whole_number(minimum: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f'{text!r} is not a whole number') from None
        if value < minimum:
            raise argparse.ArgumentTypeError(f'must be at least {minimum}')
        return value
    return parse


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f'{text!r} is not a number') from None
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError('must be a finite number')
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='knowledge.py', description="A project's knowledge base: find, show, index, "
                                     'check; setup creates it.')
    commands = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')
    setup_command = commands.add_parser('setup', help='create the core files (glossary, INDEX.md, knowledge.md rule)')
    setup_command.add_argument('--refresh', action='store_true',
                               help='rewrite the standard part of knowledge.md; the project part is kept byte for byte')
    setup_command.add_argument('--dry-run', action='store_true', help='say what would change; write nothing')
    find_command = commands.add_parser('find', help='ranked lines over notes, glossary entries and area-rule headings')
    find_command.add_argument('words', nargs='+', metavar='WORDS')
    find_command.add_argument('--decisions', action='store_true',
                              help='decision notes only, scored on title, description and tags')
    find_command.add_argument('--limit', type=_whole_number(1), default=None, metavar='N',
                              help=f'at most N lines (default {FIND_LIMIT}; {DECISION_LIMIT} with --decisions)')
    show_command = commands.add_parser('show', help='print a note, or one section of it; a file over 150 lines or '
                                       'with no frontmatter prints its headings')
    show_command.add_argument('path', metavar='PATH')
    show_command.add_argument('--section', metavar='HEADING', help='a heading, any level; case-insensitive prefix')
    decide_command = commands.add_parser('decide', help='record an owner decision as a note in '
                                         'docs/knowledge/decisions/; prints its path, writes nothing on a refusal')
    decide_command.add_argument('--title', default='', help='the decision in words, at most 80 characters; '
                                'names the file')
    decide_command.add_argument('--tags', default='', help='topic words a later request would use, comma-separated')
    decide_command.add_argument('--body-file', metavar='FILE', help='the body below the H1, a file inside the '
                                'project: ## Decision and ## Why required; at most 40 lines with the H1')
    decide_command.add_argument('--decision', metavar='TEXT', help='short form, with --why: writes those two sections')
    decide_command.add_argument('--why', metavar='TEXT')
    decide_command.add_argument('--description', metavar='TEXT', help='the search and index line, at most 160 '
                                'characters (default: the title)')
    decide_command.add_argument('--where', action='append', metavar='PATH', help='an artefact path, project-relative; '
                                'repeatable')
    decide_command.add_argument('--supersedes', metavar='PATH', help='the decision note this one replaces')
    decide_command.add_argument('--amends', metavar='PATH', help='the decision note this one adds to')
    decide_command.add_argument('--deferred', action='store_true', help='decided to wait; needs --reopen-when')
    decide_command.add_argument('--reopen-when', metavar='TEXT', help='what reopens a deferred decision, at most 160 '
                                'characters')
    decide_command.add_argument('--by', choices=('owner', 'coordinator'), default='owner',
                                help='who decided: the owner, or the coordinator standing in (default owner)')
    decide_command.add_argument('--date', metavar='YYYY-MM-DD', help='the decision date (default: today)')
    commands.add_parser('index', help='regenerate docs/knowledge/INDEX.md')
    check_command = commands.add_parser('check', help='read-only: one line per problem; exit 1 on any error')
    check_command.add_argument('--days', type=_whole_number(0), default=STALE_DAYS, metavar='N',
                               help=f'list a web-sourced note checked over N days ago as stale (default {STALE_DAYS})')
    budget_command = commands.add_parser('budget', help='the gate: over-budget items and fix blocks; exit 0 within, '
                                         '1 over, 2 not priced')
    budget_command.add_argument('--warn-only', action='store_true',
                                help='over items warn and exit 0 (a project with debt from before the gate); '
                                'not priced still exits 2')
    budget_command.add_argument('--start-line', action='store_true',
                                help='the session-start line (hooks): over items priced live and from the cache, or '
                                'nothing; always exit 0')
    budget_command.add_argument('--json', action='store_true', help='with --start-line: {"line": ..., "key": ...}')
    budget_command.add_argument('--cwd', metavar='P', help='with --start-line: walk up from P for the marked git top '
                                '(default: the cwd)')
    budget_command.add_argument('--deadline-seconds', type=_seconds, metavar='S',
                                help='with --start-line: past S seconds, the line from cached items alone')
    _fits_arguments(commands.add_parser('fits', help=FITS_HELP))
    return parser


FITS_HELP = ('price a rule-file change set against the per-file cap before saving it; exit 0 fits, 1 over (do not '
             'save), 2 not priced. FILE: relative to the project root; F: relative to the cwd')


def _fits_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument('files', nargs='*', metavar='FILE', help='a rule file whose proposed text is on disk')
    command.add_argument('--text-file', nargs=2, action='append', default=[], metavar=('FILE', 'F'),
                         help='rule file FILE with its proposed text in F (nothing written)')
    command.add_argument('--new', action='append', default=[], metavar='FILE',
                         help='FILE is created by this change: no before, whatever disk or git say')
    command.add_argument('--before', default='HEAD', metavar='REF', help='the before side: each file at REF '
                         '(default HEAD)')


def _parse_fits(argv: list[str]) -> argparse.Namespace:
    """`fits` alone, intermixed: FILE names may follow options (`fits a.md --new b.md c.md`); argparse's subparsers
    cannot parse intermixed."""
    parser = argparse.ArgumentParser(prog='knowledge.py fits', description=FITS_HELP)
    _fits_arguments(parser)
    args = parser.parse_intermixed_args(argv)
    if not (args.files or args.text_file or args.new):
        parser.error('name at least one rule file')
    args.command = 'fits'
    return args


def main(argv: list[str] | None = None, started: float | None = None) -> int:
    """`started`: the process's first clock reading (the script passes it); default now."""
    started = time.monotonic() if started is None else started
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ['budget'] and '--start-line' in argv:  # before any parse: its errors print nothing
        return run_start_line(argv, started)
    parser = build_parser()
    args = _parse_fits(argv[1:]) if argv[:1] == ['fits'] else parser.parse_args(argv)
    if args.command == 'budget':
        if args.start_line:  # an abbreviated --start-line
            return run_start_line(argv, started)
        if args.json or args.cwd is not None or args.deadline_seconds is not None:
            parser.error('--json, --cwd and --deadline-seconds go with --start-line')
    root = project_root(Path.cwd())
    if args.command == 'setup':
        return run_setup(root, args.refresh, args.dry_run)
    if args.command == 'find':
        return run_find(root, ' '.join(args.words), args.limit, args.decisions)
    if args.command == 'show':
        return run_show(root, args.path, args.section)
    if args.command == 'index':
        return run_index(root)
    if args.command == 'decide':
        return run_decide(root, args)
    if args.command == 'budget':
        return run_budget(root, args.warn_only)
    if args.command == 'fits':
        return run_fits(root, args)
    return run_check(root, args.days)


if __name__ == '__main__':
    sys.exit(main(started=STARTED))
