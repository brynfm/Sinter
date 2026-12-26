"""Sinter's tool in Codex: the one entry `[mcp_servers.sinter]` in Codex's config.toml, put there and taken out by Codex
itself (`codex mcp add`, `codex mcp remove`), never written here. What an entry is follows from its content, never from
the install record: an older Sinter drops a field it does not know."""
import json
import os
import re
import shlex
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sinterlib import codex, codex_config, process, roots
from sinterlib.codex_config import UNREAD, same_place
from sinterlib.codex_texts import RUN_ID
from sinterlib.config import Refusal, posix
from sinterlib.own_command import sinter_command

NAME = 'sinter'
SECONDS = 60
CAUSE_MAX = 200
Run = Callable[..., process.Ran | None]
run_codex: Run = process.run_bounded  # tests stand in their own: none starts a real codex
OWN_KEYS = ('command', 'args')  # all that `codex mcp add` writes; it drops every other key of the entry
NEVER_ASKS = 'approve'
COLOUR = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')
VALUE = re.compile(r'=|:(?!(?<=\b[A-Za-z]:)[\\/])')  # where one may start; a drive's colon is none
PLAIN_WORD = re.compile(r'[\w./:@%+=~-]+')  # no shell reads anything into it
POWERSHELL_READS = re.compile('[$`\'\u2018-\u201f]')  # in double quotes; its single ones cmd.exe does not know
SINGLE_QUOTES = re.compile("['\u2018-\u201b]")  # PowerShell ends a text at any of them
FILES = ('codex_server.py', 'codex_server_child.py')  # run.py's SERVER, less the skill's name
FOLDER_NAME = 'CLAUDE_CONFIG_DIR'
INSTALL = sinter_command('install --harness codex')
REMOVE = f'codex mcp remove {NAME}'

ABOUT = ("With Sinter's tool added, Codex starts it in your chats. It runs outside Codex's sandbox. Without asking "
         "you, it reads the project's roles and jobs, reads (and marks as read or done) the chat's messages, and makes, "
         "changes and closes the chat's own jobs and those of the role it holds, and takes the coordinator's seat when it "
         'is handed to the chat. '
         'When it closes a job that another chat sent, that chat gets its closing line. '
         '({free}.) Codex asks you first, unless you told it otherwise, before it joins the messages or sends one '
         '({asked}).')
WILL_ADD = "To add Sinter's tool, this install runs: {command}"
TO_ADD = "Codex does not have Sinter's tool. To add it, run: {command}"
WILL_CHANGE = "Sinter's tool starts with another Python now. To change that, this install runs: {command}"
ADDED = "Codex has Sinter's tool now."
STANDS = ("Sinter's tool is in Codex's settings already. Without asking you, it also takes the coordinator's seat when that "
          'is handed to a chat.')
YOURS_STAY = ' Its entry also holds settings of yours ({keys}); they stay.'
STARTS_OTHER = "Sinter's tool is in Codex's settings, but starts with another Python or other arguments."
TO_CHANGE = ' To change it, run: {command}'
STAYS_OFF = "Sinter's tool is in Codex's settings, switched off by you. It stays off."
KEEPS_YOURS = ("Sinter's tool does not start the way this install would set it, and its entry in {config} also holds "
               'settings of yours ({keys}). Adding it again would drop those, so this install leaves the entry as it '
               'is. To change it, run this, then set yours again: {command}')
NO_PROGRAM = ('No codex command that Sinter can start was found here, so Sinter cannot set up its tool. Where you have '
              'that command, run: {command}')
PASTE = ('With Codex as an editor extension and no command, put these lines in {config} yourself, in place of any '
         f'[mcp_servers.{NAME}] there:')
FOREIGN = (f"{{config}} already has a tool called {NAME} that is not Sinter's. Sinter's tool needs that name. If you do "
           f'not need yours, remove it with: {REMOVE}. Then install again. Nothing was written.')
UNREADABLE = (f"Sinter cannot read {{config}}, so it cannot tell whether [mcp_servers.{NAME}] there is its own. Mend "
              'that file, then install again. Nothing was written.')
NOT_ADDED = "Cause: Codex did not take Sinter's tool: {cause}. Everything else is installed. To add it, run: {command}"
CANNOT_START = "Codex could not start Sinter's tool now: {problem}"
NOT_ADDED_YET = "Sinter's tool was not added: Codex could not start it now. {problem}"
SEVERAL = ('Sinter is installed in several Claude Code folders, and nothing tells the tool which one to use. To name '
           'this one, run: {command}')
SEVERAL_STANDS = ('Sinter is installed in several Claude Code folders, and nothing tells the tool which one to use. To '
                  'name this one, set {name} = {folder} under [mcp_servers.{entry}.env] in {config}')
NO_FILES = "Sinter in {root} does not have the tool's files yet. Run: {install}"
THEN_ADD = '. Then run: {command}'
NOT_NOW = 'the entry in {config} is not one this install may change'
NO_ENTRY = 'codex reported no problem, but {config} does not have the entry'
STILL_THERE = 'codex reported no problem, but the entry is still in {config}'
NO_COMMAND = 'no codex command that Sinter can start was found'
NO_ANSWER = f'codex did not start, or was not done after {SECONDS} seconds'
ENDED = 'codex ended with code {code}{said}'
STATUS = 'Tool in Codex: {state}'
READY = 'ready'
READY_YOURS = 'ready; its entry also holds settings of yours ({keys})'
OFF = 'switched off by you'
MISSING = 'missing'
STATUS_FOREIGN = (f"the tool called {NAME} there is not Sinter's. If you do not need it, remove it with: {REMOVE}. "
                  "Then add Sinter's with: {command}")
STATUS_UNREADABLE = 'unknown, Sinter cannot read {config}'
OTHER_PYTHON = f'starts with another Python or other arguments: {INSTALL} shows what to do'
REFUSES = 'does not start: {problem}'
UNASKED = 'Codex sends messages without asking'


@dataclass(frozen=True)
class State:
    kind: str  # 'ours' | 'absent' | 'foreign' | 'unreadable'
    other_keys: tuple[str, ...] = ()  # the user's own in Sinter's entry, arguments of theirs last; for a terminal
    other_python: bool = False  # it starts otherwise than an install of now would write
    is_on: bool = True
    is_unasked: bool = False  # `sessions_ask` runs without Codex's question
    may_be_there: bool = False  # unreadable, and its text holds both words of such an entry
    folder: str | None = None  # the CLAUDE_CONFIG_DIR it gives the tool

    @property
    def can_be_added(self) -> bool:
        return self.kind == 'absent' or self.other_python and not self.other_keys


def _table():
    from sinterlib.publish_checks import _skill_module  # here: it loads the sessions skill
    return _skill_module('codex_server_table')


def wanted(ctx) -> list[str]:
    return [codex._interpreter(ctx), '-I', f"{ctx.values['home']}/{RUN_ID}", 'server']


def _shown(words: list[str]) -> str:
    """For the user's terminal. PowerShell keeps a bare `--` to itself when npm's `codex.ps1` answers."""
    if codex._platform() != 'win32':
        return shlex.join(words)
    return ' '.join(map(_for_windows, words))


def _for_windows(word: str) -> str:
    if POWERSHELL_READS.search(word):
        return "'" + SINGLE_QUOTES.sub(lambda quote: quote.group() * 2, word) + "'"
    return word if PLAIN_WORD.fullmatch(word) and word != '--' else f'"{word}"'


def _add_words(command: list[str], *options: str) -> list[str]:
    return ['mcp', 'add', NAME, *options, '--', *command]


def add_command(ctx, *options: str) -> str:
    return _shown(['codex', *_add_words(wanted(ctx), *options)])


def start_problem(ctx, env: Mapping[str, str], entry: State, before_files: bool = False) -> str | None:
    """Why run.py would not start the tool, and what to do; None: it would. Codex hands on no CLAUDE_CONFIG_DIR but the
    entry's own. `before_files`: an own root counts as this install leaves it."""
    stands = entry.kind == 'ours' and not entry.can_be_added  # adding it again would drop the user's own keys
    folder = entry.folder
    seen = {name: value for name, value in env.items() if name.upper() != FOLDER_NAME}
    if folder:
        seen[FOLDER_NAME] = folder
    try:
        root, kind = roots.install_root(seen)
    except Refusal as refusal:
        if refusal.__cause__ is not None or folder:  # a folder that cannot be read, or no install where it points
            return _plain(str(refusal))
        folder = ctx.values['claude_config']
        if stands:
            return SEVERAL_STANDS.format(name=FOLDER_NAME, folder=json.dumps(folder, ensure_ascii=False), entry=NAME,
                                         config=_config(Path(ctx.claude)))
        return SEVERAL.format(command=add_command(ctx, '--env', f'{FOLDER_NAME}={folder}'))
    if before_files and kind == 'own' or all((root / 'skills' / 'sessions' / name).is_file() for name in FILES):
        return None
    harness = 'codex' if kind == 'own' else 'claude'
    said = NO_FILES.format(root=_plain(posix(root)), install=sinter_command(f'install --harness {harness} --apply'))
    return said if stands else said + THEN_ADD.format(command=add_command(ctx))


def _config(home: Path) -> str:
    return posix(home / codex_config.CONFIG_ID)


def held(text: str, has_tomllib: bool = codex_config.HAS_TOMLLIB) -> dict | None:
    """The [mcp_servers.sinter] table as it stands. ValueError: it cannot be read."""
    servers = codex_config.tree(text, has_tomllib).get('mcp_servers', {})
    if not isinstance(servers, dict):
        raise ValueError('mcp_servers is no table')
    entry = servers.get(NAME)
    if entry is None:
        return None
    args = entry.get('args') if isinstance(entry, dict) else None
    if not isinstance(entry, dict) or entry.get('command') is UNREAD or args is UNREAD \
            or isinstance(args, list) and UNREAD in args:
        raise ValueError('the entry is no plain table')
    return entry


def _never_asks(entry: dict) -> bool:
    """The tool's own mode counts before the server's; Codex's "Always allow" writes one of them."""
    tools = entry.get('tools')
    own = tools.get(_table().ASK) if isinstance(tools, dict) else None
    mode = own.get('approval_mode') if isinstance(own, dict) else None
    return (entry.get('default_tools_approval_mode') if mode is None else mode) == NEVER_ASKS


def _same_words(written: object, program_path: str) -> bool:
    """By the path's own words: a virtual environment's Python links to another one, and is not that one."""
    return isinstance(written, str) and os.path.normcase(os.path.normpath(written)) == os.path.normcase(
        os.path.normpath(program_path))


def judged(text: str, home: Path, command: list[str] | None = None,
           has_tomllib: bool = codex_config.HAS_TOMLLIB) -> State:
    """`command`: wanted()'s; None: whatever Python starts it."""
    try:
        entry = held(text, has_tomllib)
    except ValueError:
        return State('unreadable', may_be_there='mcp_servers' in text and NAME in text)
    if entry is None:
        return State('absent')
    args = entry.get('args')
    if not isinstance(args, list) or len(args) < 2 or args[-1] != 'server' or not same_place(args[-2], home / RUN_ID):
        return State('foreign')
    yours = [str(each) for each in args[:-2] if each != '-I']  # `uv run ...`: `codex mcp add` would drop them
    given = entry.get('env')
    folder = given.get(FOLDER_NAME) if isinstance(given, dict) else None
    more = [f'args {_masked(" ".join(yours))}'] if yours else []
    return State('ours', tuple(map(_plain, (*sorted(set(entry) - set(OWN_KEYS)), *more))),
                 command is not None and not (_same_words(entry.get('command'), command[0])
                                              and args[:-2] == command[1:-2]),
                 entry.get('enabled') is not False, _never_asks(entry),
                 folder=folder if isinstance(folder, str) else None)


def state(home: Path, command: list[str] | None = None) -> State:
    try:
        text = codex_config.text(home)
    except OSError:
        return State('unreadable', may_be_there=True)
    return State('absent') if text is None else judged(text, home, command)


def refuse_foreign(home: Path) -> None:
    text = {'foreign': FOREIGN, 'unreadable': UNREADABLE}.get(state(home).kind)
    if text is not None:
        raise Refusal(text.format(config=_config(home)))


def program() -> list[str] | None:
    """The argv start of the user's `codex` command, each part a full path; never one from the working folder. Not the
    editor extension's copy: the user could not type the commands Sinter prints."""
    from sinterlib.publish_checks import _skill_module
    found = _skill_module('sessions_msg_ring').codex_command()
    return found if found is not None and all(os.path.isabs(part) for part in found) else None


def _masked(text: str) -> str:
    """Without the keys Sinter knows by their shape."""
    from sinterlib.publish_checks import mask_reasons
    return mask_reasons([text])[0]


def _plain(text: str) -> str:
    """Of characters a terminal only shows: a word from config.toml may hold any."""
    return ''.join(char for char in COLOUR.sub('', text) if unicodedata.category(char)[0] != 'C')


def _said(ran: process.Ran) -> str:
    """The last line codex wrote. It may quote the user's settings, a key among them: what follows its first `=` or `:`
    is left out."""
    last = next((line.strip() for line in reversed(ran.err.splitlines()) if line.strip()), '')
    start = VALUE.split(re.sub(r'(?i)^error:\s*', '', _plain(last)), maxsplit=1)[0].strip()
    return f': {_masked(start)[:CAUSE_MAX]}' if start else ''


def _codex(home: Path, words: list[str], run: Run | None) -> str | None:
    """Starts codex once; what went wrong, or None. It works on the folder installed to, whatever the caller's names."""
    from sinterlib.publish_checks import _skill_module
    found = program()
    if found is None:
        return NO_COMMAND
    dropped = _skill_module('sessions_msg_ring').DROPPED_ENV
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith(dropped)}
    env.update(CODEX_HOME=str(home / '.codex'), NoDefaultCurrentDirectoryInExePath='1')
    ran = (run_codex if run is None else run)([*found, *words], timeout=SECONDS, env=env, cwd=home)
    if ran is None:
        return NO_ANSWER
    return None if ran.code == 0 else ENDED.format(code=ran.code, said=_said(ran))


def add(ctx, run: Run | None = None) -> str | None:
    """`codex mcp add`; None: the entry stands as wanted, else why not. Only the file's word counts, read before (the
    install took its time) and after."""
    home, command = Path(ctx.claude), wanted(ctx)
    before = state(home, command)
    if not before.can_be_added:
        return None if before.kind == 'ours' and not before.other_python else NOT_NOW.format(config=_config(home))
    cause = _codex(home, _add_words(command), run)
    after = state(home, command)
    if after.kind == 'ours' and not after.other_python:
        return None
    return cause or NO_ENTRY.format(config=_config(home))


def remove(home: Path, run: Run | None = None) -> str | None:
    """`codex mcp remove`; None: Sinter's entry is gone, else why not."""
    cause = _codex(home, ['mcp', 'remove', NAME], run)
    if state(home).kind in ('absent', 'foreign'):
        return None
    return cause or STILL_THERE.format(config=_config(home))


def _by_hand(ctx) -> list[str]:
    python, *args = wanted(ctx)
    return [NO_PROGRAM.format(command=add_command(ctx)), PASTE.format(config=_config(Path(ctx.claude))),
            f'  [mcp_servers.{NAME}]', f'  command = {json.dumps(python, ensure_ascii=False)}',
            f'  args = {json.dumps(args, ensure_ascii=False)}']


def _about() -> str:
    table = _table()
    free, asked = (', '.join(entry.verb for entry in table.TABLE if entry.tool == tool)
                   for tool in (table.READ, table.ASK))
    return ABOUT.format(free=free, asked=asked)


def _by_yourself(ctx, problem: str | None, is_there: bool = False) -> list[str]:
    """How the user adds the entry, or changes the one that is there; what they let in with it comes first."""
    if problem:
        more = [f'{STARTS_OTHER} {CANNOT_START.format(problem=problem)}' if is_there
                else NOT_ADDED_YET.format(problem=problem)]
    elif program() is None:
        more = [*([STARTS_OTHER] if is_there else []), *_by_hand(ctx)]
    else:
        more = [((STARTS_OTHER + TO_CHANGE) if is_there else TO_ADD).format(command=add_command(ctx))]
    return [_about(), *more]


@dataclass(frozen=True)
class Step:
    """What an install does about the tool."""
    lines: list[str]
    adds: bool = False  # an apply starts `codex mcp add`

    def done_lines(self, problem: str | None) -> list[str]:
        """After the apply; `problem`: add()'s."""
        return [self.lines[0], *([] if problem else [ADDED])] if self.adds else self.lines


def step(ctx, env: Mapping[str, str], is_first: bool, may_start: bool, before_files: bool) -> Step:
    """`is_first`: no Sinter for Codex was recorded when the run began. Later ones never add the entry: the user took
    it out, or an update would let in what nobody was shown. `may_start`: whether the caller may start codex at all."""
    home, command = Path(ctx.claude), wanted(ctx)
    found = state(home, command)
    problem = start_problem(ctx, env, found, before_files)
    keys = ', '.join(found.other_keys)
    if found.kind == 'ours' and not (found.other_python and (found.is_on or may_start)):
        return Step([STAYS_OFF if not found.is_on else CANNOT_START.format(problem=problem) if problem
                     else STANDS + (YOURS_STAY.format(keys=keys) if keys else '')])
    if not found.can_be_added:
        return Step([_about(), KEEPS_YOURS.format(config=_config(home), keys=keys, command=add_command(ctx)),
                     *([CANNOT_START.format(problem=problem)] if problem else [])])
    if problem or program() is None or not may_start or found.kind == 'absent' and not is_first:
        return Step(_by_yourself(ctx, problem, found.kind == 'ours'))
    text = WILL_CHANGE if found.other_python else WILL_ADD
    return Step([_about(), text.format(command=add_command(ctx))], adds=True)


def status_lines(ctx, env: Mapping[str, str]) -> list[str]:
    config = _config(Path(ctx.claude))
    found = state(Path(ctx.claude), wanted(ctx))
    problem = start_problem(ctx, env, found)
    said = {'absent': MISSING, 'foreign': STATUS_FOREIGN.format(command=add_command(ctx)),
            'unreadable': STATUS_UNREADABLE.format(config=config)}.get(found.kind)
    if said is None:
        said = (OFF if not found.is_on else OTHER_PYTHON if found.other_python
                else REFUSES.format(problem=problem) if problem
                else READY_YOURS.format(keys=', '.join(found.other_keys)) if found.other_keys else READY)
    return [STATUS.format(state=said), *(_by_yourself(ctx, problem) if found.kind == 'absent' else []),
            *([UNASKED] if found.is_unasked and found.is_on else [])]
