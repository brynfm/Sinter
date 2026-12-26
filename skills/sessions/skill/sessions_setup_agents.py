"""setup's part for Codex: Sinter's block in the project's AGENTS.md, and the whole setup where Sinter's scripts work from
its own root. The file is the project's own and committed: only the text between the two marks is Sinter's.
Part of sessions.py, one module per area."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Sequence
from pathlib import Path

from sessions_agreement import agents_block
from sessions_base import AGREEMENT, DATABASE, FILES_DIR, _home, _real, has_record, own_root, Refusal, WriteFailed
from sessions_files import _writing, write_atomic
from sessions_own_folder import refuse_outside
from sessions_setup import _git, _repository_problem, exclude_from_git
from sessions_store import StoreError

AGENTS = 'AGENTS.md'
BEGIN, END = '<!-- sinter agreement -->', '<!-- /sinter agreement -->'  # BEGIN: harness/codex/run.py BLOCK_MARK too
MARK = re.compile(f'{re.escape(BEGIN)}|{re.escape(END)}')
COMMAND = 'python "$HOME/.codex/sinter/run.py" sessions/sessions.py setup'
NOT_SET_UP = ('Not set up: this project does not use Sinter yet. Nothing is wrong. To set it up, the user runs this in '
              'their own terminal, in {folder}: {command} --dry-run (then without --dry-run).')
NO_STORE_YET = 'This project has no Sinter store yet, which holds its chats, messages and jobs. '
STORE_UNMADE = NO_STORE_YET + ('To make it, the user runs this in their own terminal, in {folder}: {command} --dry-run '
                               '(then without --dry-run).')
REGISTER_MAKES = "/sessions register in a Claude chat of this project makes the project's store."
MEND = (f'Sinter\'s text stands between one line {BEGIN} and one line {END} after it: put the two lines right, or take '
        'out both and what is between them, then run setup again. Nothing was written.')
UNWRITTEN = ' Nothing was written.'  # ends every refusal here; beside_claude's rule file is written by then
# A code fence as Markdown has it: LEAD deeper than three spaces, or in a list or quote, may be one or plain text.
LEAD = r'(?P<lead>(?:[ \t>]|[-*+](?=[ \t])|\d{1,9}[.)](?=[ \t]))*)'
FENCE_OPEN = re.compile(LEAD + r'(?P<fence>`{3,}(?=[^`]*$)|~{3,})')
DOC_CAP_BYTES = 32768  # Codex reads so much of the AGENTS.md files; codex.DOC_CAP_DEFAULT_BYTES, kept equal by a test
OLD_BLOCK = f"{AGENTS}: Sinter's block differs from this version's; `setup --refresh` updates it. Nothing changed there."
STORE = f"{DATABASE.as_posix()}, Sinter's own store of this project's roles and messages"
NO_BLOCK = f"{AGENTS} has no Sinter block, so there is nothing to refresh; `setup` adds it."


def codex_recorded() -> bool:
    """Sinter is installed for Codex here: its record has the same place in ~/.codex as in a Claude config folder."""
    home = _home()
    try:
        return home is not None and has_record(home / '.codex')
    except OSError:
        return False


def own_kind(root: Path) -> bool:
    """`root` is Sinter's own root: no Claude Code install to write a rule file for."""
    home = _home()
    own = None if home is None else own_root(home)
    return own is not None and _real(own) == _real(root)


def is_set_up(main: Path) -> bool:
    """`main`, a main tree, has Sinter's folder, and the rule file or Sinter's block. OSError: it cannot be read."""
    from outside_hook_paths import leads_to_network  # here, not at the top: most callers never ask
    if not os.path.lexists(main / FILES_DIR):
        return False
    if (main / AGREEMENT).is_file():
        return True
    agents = main / AGENTS
    if leads_to_network(agents, main):  # a project may bring it as a link: Windows would log in there
        raise OSError(f'{AGENTS} leads to a network folder')
    return agents.is_file() and BEGIN.encode() in agents.read_bytes()


def setup_first(root: Path, project: Path, folder: str = "the project's folder", for_tool: bool = False) -> str:
    """What a Codex chat is told where `project` has no store: what makes it. `for_tool`: Sinter's tool asks, which
    only an install for Codex brings."""
    from sessions_msg_members import script_command  # here, not at the top: it reads this module
    name = '' if own_kind(root) or (project / AGREEMENT).is_file() else ' --user "<your name>"'
    try:
        text = STORE_UNMADE if is_set_up(project) else NOT_SET_UP
    except OSError:
        text = STORE_UNMADE
    if not (for_tool or own_kind(root) or codex_recorded()):  # setup makes a store only where Sinter is installed for Codex
        text = NO_STORE_YET + REGISTER_MAKES if text is STORE_UNMADE else f'{text} After that, {REGISTER_MAKES}'
    return text.format(folder=folder, command=f'{script_command(root)} setup{name}')


def _closes(line: str, fence: str, plain: bool) -> bool:
    body = line.lstrip(' ' if plain else ' \t>')
    return ((not plain or len(line) - len(body) < 4) and body.startswith(fence)
            and not body.strip().strip(fence[0]))


def _same_place(line: str, lead: str) -> bool:
    """A closing line stands in the quote or list its fence was opened in; else the fence ended there without one, and
    `line` may open the next."""
    before = line[:len(line) - len(line.lstrip(' \t>'))]
    if '>' in before + lead:
        return before.count('>') == lead.count('>')
    return len(before.expandtabs(4)) >= min(len(lead.expandtabs(4)), 2)


def _fences(text: str) -> tuple[dict[int, int], int | None]:
    """({line number in a code fence: the number of its first line, negative where that may be no fence at all}, the
    first line of a fence whose end is missing or doubtful)."""
    held, start, fence, lead, plain, doubtful = {}, None, '', '', True, None
    for number, line in enumerate(text.removeprefix('\ufeff').split('\n'), 1):
        line = line.rstrip('\r')
        if start is not None:
            held[number] = start if plain else -start
            if _closes(line, fence, plain):
                if not plain and not _same_place(line, lead):
                    doubtful = doubtful or start
                start = None
        elif opened := FENCE_OPEN.match(line):
            start, fence, lead = number, opened['fence'], opened['lead']
            plain = len(lead) < 4 and not lead.strip(' ')
    return held, doubtful or start


def _block_place(text: str) -> tuple[int, int] | None:
    """(start, end) of the block, its marks included; None: no mark. Marks in a code fence are the user's example, no
    marks. Any other state refuses and names the line: a guess could replace the user's own text."""
    held, open_fence = _fences(text)
    everywhere = [(match, text.count('\n', 0, match.start()) + 1) for match in MARK.finditer(text)]
    found = [match for match, number in everywhere if number not in held]
    numbers = [number for _, number in everywhere if number not in held]
    unclear = next((-held[number] for _, number in everywhere if held.get(number, 0) < 0), None)
    if unclear is not None or open_fence is not None:  # whole marks too: they may be the user's example
        raise Refusal(f'{AGENTS} line {unclear or open_fence}: Sinter cannot tell where the code fence that starts '
                      'here ends, so it cannot tell your text from its own. Start the fence at the beginning of its '
                      f'line and close it, then run setup again.{UNWRITTEN}')
    for match, number in zip(found, numbers):
        line = text[text.rfind('\n', 0, match.start()) + 1:].partition('\n')[0].lstrip('\ufeff')
        if line.strip() != match.group() or line.startswith(('    ', '\t')):  # so deep: an example in Markdown
            raise Refusal(f'{AGENTS} line {number}: {match.group()} is not alone at the start of its line. {MEND}')
    marks = [match.group() for match in found]
    if marks in ([], [BEGIN, END]):
        return (found[0].start(), found[1].end()) if found else None
    if marks[0] == END:
        number, why = numbers[0], f'{END} has no {BEGIN} before it'
    elif len(marks) == 1:
        number, why = numbers[0], f'{BEGIN} has no {END} after it'
    else:
        number = numbers[1] if marks[1] == BEGIN else numbers[2]
        why = 'a mark is there a second time'
    raise Refusal(f'{AGENTS} line {number}: {why}. {MEND}')


def agents_text(existing: str, block: str) -> str:
    """`existing` with `block` between the marks: replaced where it stands, else added once at the end. Every other
    character stays; the block takes the file's line ending."""
    place = _block_place(existing)
    first = existing.partition('\n')[0]
    newline = '\r\n' if '\n' in existing and first.endswith('\r') else '\n'
    whole = f'{BEGIN}\n{block.strip()}\n{END}'.replace('\n', newline)
    if place is not None:
        held = existing[place[0] + len(BEGIN):place[1] - len(END)].strip()
        if held.partition('\n')[0].strip() != block.strip().partition('\n')[0]:  # last guard where fences mislead
            number = existing.count('\n', 0, place[0]) + 1
            raise Refusal(f'{AGENTS} line {number}: the text between the marks does not start with Sinter\'s heading, '
                          f'so it may be yours. {MEND}')
        return existing[:place[0]] + whole + existing[place[1]:]
    gap = '' if not existing else newline if existing.endswith('\n') else newline * 2
    return existing + gap + whole + newline


def _read(path: Path) -> tuple[str, int]:
    """(text, mode) of AGENTS.md; ('', 0o644) where there is none. A link, no plain file, no UTF-8 text -> Refusal."""
    if (_git(path.parent, 'ls-files', '-s', '--', path.name) or '').startswith('120000 '):  # a plain file on Windows
        raise Refusal(f'{path.as_posix()} is a link in git: Sinter\'s text would become the link\'s target. Put a '
                      f'file of its own there (git rm --cached {path.name}, then git add), then run setup again.'
                      + UNWRITTEN)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return '', 0o644
    reparse = getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)
    if reparse or not stat.S_ISREG(info.st_mode):
        raise Refusal(f'{path.as_posix()} is a link or no plain file: Sinter does not write through one. Put a file of '
                      'its own there, then run setup again. Nothing was written.')
    try:
        text = path.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f'Could not read {path.as_posix()} as UTF-8 text ({error}). Save it as UTF-8, then run setup '
                      'again. Nothing was written.') from error
    if '\0' in text:
        raise Refusal(f'{path.as_posix()} is not UTF-8 text. Save it as UTF-8, then run setup again. Nothing was '
                      'written.')
    return text, stat.S_IMODE(info.st_mode)


def has_block(top: Path) -> bool:
    return _block_place(_read(top / AGENTS)[0]) is not None


def write_agents(top: Path, block: str, dry_run: bool, refresh: bool = False) -> list[str]:
    """What is done in the project's AGENTS.md, or would be, the whole block shown; [] when it is there and current. A
    block that differs changes only with `refresh`."""
    path = top / AGENTS
    before, mode = _read(path)
    after = agents_text(before, block)
    there = _block_place(before) is not None
    if after == before:
        return []
    if there and not refresh:
        return [OLD_BLOCK]
    if dry_run:
        where = ("would get this text in place of Sinter's block" if there else
                 'would get this text at its end' if before else 'would be made with this text')
        rest = '; everything else in it stays' if before else ''
        return [f'{path.as_posix()} {where}{rest}:\n\n{BEGIN}\n{block.strip()}\n{END}\n']
    try:
        write_atomic(path, after)
        os.chmod(path, mode)  # the temporary file is the user's alone
    except OSError as error:
        raise WriteFailed(f'Could not write {path.as_posix()} ({error}). Run setup again once that is fixed.') from error
    done = 'updated' if there else 'wrote'
    return [f"{done} Sinter's block in {AGENTS}" + ('; the rest of that file is as it was' if before else '')]


def cap_warning(top: Path) -> list[str]:
    """The block stands last in the project's file, and Codex reads the user's own AGENTS.md before that file: what is
    past its cap it never sees."""
    home = _home()
    try:
        users = (home / '.codex' / AGENTS).stat().st_size if home is not None else 0
    except OSError:
        users = 0
    held = users + len(agents_text(_read(top / AGENTS)[0], agents_block()).encode('utf-8'))
    if held <= DOC_CAP_BYTES:
        return []
    return [f'WARNING: with Sinter\'s text, ~/.codex/{AGENTS} and this project\'s {AGENTS} hold {held} bytes together. '
            f'Codex reads the first {DOC_CAP_BYTES} (unless project_doc_max_bytes in its config.toml says more), so it '
            f'may not see all of Sinter\'s text. Shorten {AGENTS}.']


def beside_claude(top: Path, dry_run: bool, refresh: bool = False) -> list[str]:
    """The lines of the block and the store for a project whose rule file `setup` writes or has written. Never raises:
    the rule file's setup worked before Codex came, and still does."""
    try:
        lines = [NO_BLOCK] if refresh and not has_block(top) else [
            *write_agents(top, agents_block(), dry_run, refresh), *cap_warning(top)]
    except (Refusal, WriteFailed) as error:
        lines = [f'WARNING: {AGENTS} is as it was, so Codex does not get Sinter\'s text for this project. '
                 + str(error).removesuffix(UNWRITTEN)]
    try:
        return lines + _missing_store(top, dry_run)
    except (Refusal, WriteFailed) as error:
        return [*lines, f"WARNING: Sinter's store was not made, so Codex cannot use Sinter here yet. {error}"]


def add_block(top: Path, agreement: Path, dry_run: bool) -> int:
    """Plain `setup` on a project that has the agreement: the block and the store alone, so what stops it refuses."""
    lines = write_agents(top, agents_block(), True)  # AGENTS.md refuses before the store is made
    made = _missing_store(top, dry_run)
    if not dry_run:
        lines = write_agents(top, agents_block(), False)
    lines = [*lines, *made] or [f'Nothing to change: {top.as_posix()} is set up, {AGENTS} included.']
    print('\n'.join([*lines, *cap_warning(top), f'{agreement.as_posix()} stays as it is.']))
    return 0


def _not_set_up(top: Path, error: Exception) -> WriteFailed:
    return WriteFailed(f'Could not set up {top.as_posix()} ({error}). Run setup again in your own terminal once that '
                       'is fixed: it finishes what this one started.')


def _is_unmade(database: Path) -> bool:
    """A store file a stopped setup left: empty, or SQLite's at version 0 (big-endian at byte 60). A linked one is not
    Sinter's to finish."""
    if database.is_symlink():
        return False
    try:
        with database.open('rb') as file:
            head = file.read(64)
    except OSError as error:
        raise _not_set_up(database.parents[2], error) from error
    return not head or head.startswith(b'SQLite format 3\0') and head[60:] == bytes(4)


def _lacks_store(top: Path) -> bool:
    """Not asked in a linked worktree: its chats use the main tree's store, and one of its own would split them."""
    from sessions_role import main_tree  # here, not at the top: only setup needs it
    if (top / DATABASE).is_file() and not _is_unmade(top / DATABASE):
        return False
    main = main_tree(top)
    return main is not None and _real(main) == _real(top)


def _would_make(new_folder: bool, new_store: bool) -> list[str]:
    folder = (f"{FILES_DIR.as_posix()}/ would be made there for Sinter's own files, and kept out of git by the "
              "repository's own exclude file (never committed).")
    return [*([folder] if new_folder else []), *([f'{STORE}, would be made.'] if new_store else [])]


def _make(top: Path, new_folder: bool, new_store: bool) -> list[str]:
    """Sinter's folder, out of git, and its store where `new_store`: what was done."""
    try:
        (top / FILES_DIR).mkdir(parents=True, exist_ok=True)
        added = exclude_from_git(top)
        if new_store:
            with _writing(top):
                pass  # the store makes itself at its first write
    except (OSError, StoreError) as error:
        raise _not_set_up(top, error) from error
    lines = [f"made {FILES_DIR.as_posix()}/ for Sinter's own files"] if new_folder else []
    problem = _repository_problem(top) if added is None else None
    if problem:
        lines.append(f'WARNING: git could not check this folder ({problem}): keep {FILES_DIR.as_posix()}/ out of it by '
                     'hand')
    elif added:
        lines.append("kept it out of git, in the repository's own exclude file (never committed)")
    if new_store:
        lines.append(f'made {STORE}')
    return lines


def _missing_store(top: Path, dry_run: bool) -> list[str]:
    """Beside Claude Code: the store made now, as no chat of Codex may make it; [] where it is there."""
    folder = top / FILES_DIR
    refuse_outside(top, folder)  # before the look into the store
    if not _lacks_store(top):
        return []
    is_new = not folder.is_dir()
    return _would_make(is_new, True) if dry_run else _make(top, is_new, True)


def run_alone(top: Path, refresh: bool, dry_run: bool, user: str | None, refused: Sequence[str]) -> int:
    """`setup` with Sinter's own root: the block in AGENTS.md, Sinter's folder and store in the project, git's exclude
    file. The block last: a setup stopped part way is finished by the next one."""
    if refused:
        print(f'Leave out {", ".join(refused)}: not for a project where Codex is the tool. Nothing was written.')
        return 2
    present = has_block(top)
    if refresh and not present:
        print(f'{top.as_posix()} is not set up yet: {NO_BLOCK}')
        return 2
    folder = top / FILES_DIR
    refuse_outside(top, folder)
    new_folder, new_store = not folder.is_dir(), _lacks_store(top)
    note = [] if user is None else [f'--user is not used here: {AGENTS} is shared with the project, so it holds no name.']
    note += cap_warning(top)
    if dry_run:
        lines = write_agents(top, agents_block(), True, refresh)
        lines += _would_make(new_folder, new_store)
        print('\n'.join([*note, *(lines or [f'Nothing to change: {top.as_posix()} is set up.'])]))
        return 0
    lines = _make(top, new_folder, new_store)
    lines += write_agents(top, agents_block(), False, refresh)
    if not lines:
        print('\n'.join([*note, f'Nothing to change: {top.as_posix()} is set up.']))
        return 0
    print('\n'.join([*note, f'Set up {top.as_posix()}:', *(f'  {line}' for line in lines)]))
    if not present or refresh:
        print('Next: start a new Codex chat here; an open one holds the old text.')
    return 0
