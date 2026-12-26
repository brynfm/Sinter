"""What the coordinator's commands say to a Codex chat: one line on what became of the command, always shown, then the
rest as far as the project's private names allow. Part of sessions.py, one module per area."""
from __future__ import annotations

import contextlib
import io
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from outside_hook_core import PI_PREFIX
from sessions_base import AG_PREFIX, Refusal

if TYPE_CHECKING:  # annotations only: it loads most of the skill
    from sessions_role_private import Shown

DONE, NO_CHANGE = 'done', 'no change'
ONLY_RESULT = 'The rest is not shown. '
CHECK_FAILED = ONLY_RESULT + 'It could not be checked for private names.'
NAMES = ' Your own list: sessions.py msg members.'  # the listing is closed to a Codex chat
FAILED = 'It ended with an error: {kind}.'
# UTF-8 bytes a page may have: Codex cuts the middle out of an output past 10,000 characters, measured on plain letters.
# The difference is for the result line.
WHOLE_PAGE_BYTES = 9_500
_QUOTED = ' --text "'  # a message to pass on word for word: a path in quotes of its own would end its quotes
_COMMAND = re.compile(r'(?<![\w./\\])sessions\.py(?= [a-z])')
_outcome: str | None = None
_others: set[str] = set()  # lines and titles of the running command that others wrote, each naming a command


def outcome(word: str, *ids: object) -> None:
    """What the running command did: program words and ids alone, never a name or a title, as nothing checks it."""
    global _outcome
    _outcome = ', '.join([word, *(str(each) for each in ids)])


def others_words(text: str) -> str:
    """`text`, a page or a title others wrote: no command in it is made ready to run."""
    _others.update(line.strip() for line in text.split('\n') if _COMMAND.search(line))
    return text


def short(session_id: str) -> str:
    """A chat's id for the result line: what tells it apart, an outside chat's prefix kept."""
    prefix = next((each for each in (AG_PREFIX, PI_PREFIX) if session_id.startswith(each)), '')
    return session_id[:len(prefix) + 8]


def is_shown_whole(page: str) -> bool:
    """Whether a Codex chat reads all of `page`, as far as its tool's own limit goes. A line end counts as two: Windows
    prints it so."""
    return len(page.encode('utf-8', 'surrogatepass')) + page.count('\n') <= WHOLE_PAGE_BYTES


def name_check() -> Shown:
    """The private-name check of the page the running command prints."""
    from sessions_msg_store import msg_root  # call time, both: they load most of the skill
    from sessions_role_private import Shown
    folder = _folder()
    return Shown(None, msg_root(folder), folder)


def told(verb: str, root: Path, run: Callable[[], int]) -> int:
    """`run`, and what it says as a Codex chat reads it."""
    global _outcome
    from sessions_files import scope_saved  # call time, both: they load most of the skill
    from sessions_resolve import UnknownSession
    held, code, error, _outcome = io.StringIO(), 1, None, None
    _others.clear()
    with contextlib.redirect_stdout(held), contextlib.redirect_stderr(held):
        try:
            code = run()
        except Exception as raised:  # noqa: BLE001 - an uncaught one would print its text, names and all
            error = raised
    text, said = held.getvalue(), _outcome
    if error is None:
        said = said or (DONE if code == 0 else 'refused')
    elif isinstance(error, Refusal) and not _is_unwritable(error):  # a failed copy before an upgrade is one too
        said, code, text = said or 'refused', 2, text + str(error) + (NAMES if isinstance(error, UnknownSession) else '')
    else:
        words, code = _failure(error)
        text += words
        said = 'not saved' if not scope_saved() else 'saved' if said is None else f'saved: {said}'
    print(f'{verb}: {said}')
    _print_checked(root, text)
    return code


def _failure(error: Exception) -> tuple[str, int]:
    from sessions_msg import UNWRITABLE  # call time, both: they load most of the skill
    from sessions_tick import failure_of
    if _is_unwritable(error):
        return UNWRITABLE.format(folder='the main tree'), 1
    return failure_of(error) or (FAILED.format(kind=type(error).__name__), 1)


def _is_unwritable(error: Exception) -> bool:
    from sessions_msg_store import msg_root
    from sessions_role_codex import is_store_unwritable
    try:
        return is_store_unwritable(error, msg_root(_folder()))
    except Exception:  # noqa: BLE001 - git failed: the error keeps its own words
        return False


def _folder() -> Path:
    from sessions_files import project_root
    return project_root(Path(os.getcwd()))


def _print_checked(root: Path, text: str) -> None:
    from sessions_msg_members import script_command  # call time: as above
    if not text.strip():
        return
    try:
        shown = name_check()
        lines = shown.lines(text.rstrip().split('\n')) if shown.unchecked is None else [ONLY_RESULT + shown.unchecked]
        command = script_command(root, for_chat=True)  # after the check: its path is no word of the project's
        said = '\n'.join(_ready_to_run(line, command) for line in lines)
    except Exception:  # noqa: BLE001 - nothing unchecked goes out
        said = CHECK_FAILED
    print(said)


def _ready_to_run(line: str, command: str) -> str:
    """The line with this machine's full command where it names one. An outsider's and others_words' stay as written."""
    from sessions_external import BODY_PREFIX  # call time: as above
    if line.startswith(BODY_PREFIX) or any(words in line for words in _others):
        return line
    typed, quoted, message = line.partition(_QUOTED)
    return _COMMAND.sub(lambda _: command, typed) + quoted + message
