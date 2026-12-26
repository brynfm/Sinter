"""The main tool: which tool bare commands and offers mean on this machine. One word in `<root>/sinter/main-tool.txt`.
Read by install, status, update, uninstall and offers only: never by a guard, a gate or a caller check."""
import re
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

from sinterlib.config import LOCAL_LIST_DEFAULT, Refusal
from sinterlib.harness import ANTIGRAVITY, CLAUDE, CODEX, MAIN_COMMANDS, harness_dirs
from sinterlib.old_install import recorded as recorded_installs
from sinterlib.old_names import NEW_STATE
from sinterlib.own_command import sinter_command

MAIN_FILE = 'main-tool.txt'
NAMES = {CLAUDE: 'Claude Code', ANTIGRAVITY: 'Antigravity', CODEX: 'Codex'}  # in the order a bare command picks them
MARKS = {CLAUDE: ('CLAUDECODE', 'CLAUDE_CODE_SESSION_ID'), ANTIGRAVITY: ('ANTIGRAVITY_CONVERSATION_ID',),
         CODEX: ('CODEX_THREAD_ID', 'CODEX_SESSION_ID')}  # variables a tool sets for the commands its chats run
COMMANDS = {CLAUDE: 'claude', ANTIGRAVITY: 'agy', CODEX: 'codex'}  # what a terminal starts each with
ASK = ('Which tool do you mainly use here? Sinter cannot tell. Answer with one command: {commands}. Until then nothing '
       'about it is saved.')
AFTER = 'Main tool once this is done: '  # an uninstall's plan
NOWHERE = ('Sinter is not installed here yet. Install it for the tool you use: '
           f'{sinter_command("install --harness <claude, antigravity or codex>")}. Claude Code also needs '
           '--machine NAME the first time.')
OWN_LIST = f' Or with your own machine list, {LOCAL_LIST_DEFAULT}: {sinter_command("install --machine-file")}'
NOT_HERE = ('{name} cannot be the main tool yet: Sinter is not installed for it here. Install it first: {command}. '
            'Nothing was written.')
SET_FOLDER = ('Sinter for Claude Code is in {folder}, and CLAUDE_CONFIG_DIR is not set. Set CLAUDE_CONFIG_DIR to that '
              'folder, then run this again.{others} Nothing was written.')
ACTS_ON = "{command} works on {acted}'s install; your main tool here is {main}{lacks}."
# Commands that write and never ask for the main tool
IGNORE_MAIN = ('rollback', 'restore-stores', 'clear-allow', 'packs', 'copy-plugins', 'adopt', 'keep-local')
FILE_LEFT = 'The note of your main tool could not be removed: {error}. Everything above is done; delete {path} by hand.'


def file(root: Path) -> Path:
    return Path(root) / NEW_STATE / MAIN_FILE


def read(root: Path) -> str | None:
    """The recorded main tool; None when there is none, it is unreadable or names no tool."""
    try:
        word = file(root).read_text(encoding='utf-8').strip()
    except (OSError, UnicodeDecodeError):
        return None
    return word if word in NAMES else None


def write(root: Path, tool: str) -> None:
    """`tool` as the main tool, only where `root` has an install record; the same word already there: untouched."""
    from sinterlib import apply as applying  # here: apply imports the planner, which loads the harness modules
    from sinterlib.roots import has_record
    if read(root) != tool and has_record(Path(root)):
        applying.write_bytes(file(root), f'{tool}\n'.encode())


def save(root: Path, tool: str) -> str | None:
    """write, once an install's files are there: a problem is a cause of its check, not an end."""
    try:
        write(root, tool)
    except OSError as error:
        return f'The main tool is not saved: {error}. Run the install again.'
    return None


def account_folder(env: Mapping[str, str]) -> Path | None:
    """The one `~/.claude-<name>` holding Claude Code's Sinter while nothing names it: CLAUDE_CONFIG_DIR is unset and
    `~/.claude` has no record. None too when several do or one cannot be read: roots.install_root refuses those."""
    from sinterlib.config import config_dir
    from sinterlib.roots import install_root
    if env.get('CLAUDE_CONFIG_DIR'):
        return None
    try:
        root, kind = install_root(env)
    except Refusal:
        return None
    return root if kind == CLAUDE and root != config_dir(env) else None


def installs(env: Mapping[str, str]) -> list[tuple[str, Path]]:
    """(tool, its install record) for each tool Sinter is installed for here, in NAMES' order; Claude Code last where
    only an account folder holds it: a bare command means it there only once it is the recorded main tool."""
    folders = {tool: harness_dirs(env, tool)[1] for tool in NAMES}
    account = account_folder(env)
    if account is not None:
        del folders[CLAUDE]
        folders[CLAUDE] = account
    return recorded_installs([(tool, folder / NEW_STATE / 'installed.json') for tool, folder in folders.items()])


def recorded(env: Mapping[str, str]) -> list[str]:
    return [tool for tool, _ in installs(env)]


def bare(env: Mapping[str, str]) -> str | None:
    """The tool a bare install, status or uninstall means, and update's first: the recorded main tool while Sinter is
    installed for it, else the first installed; None: no install."""
    from sinterlib.roots import work_root
    here = recorded(env)
    value = read(work_root(env)) if len(here) > 1 else None
    return value if value in here else next(iter(here), None)


def status_lines(env: Mapping[str, str]) -> list[str]:
    main = bare(env)
    return [line(main, recorded(env))] if main else []


def set_folder_line(folder: Path, others: Sequence[str] = ()) -> str:
    """Claude Code's install in an account folder: how to work on it, and the flag for each of the `others`."""
    return SET_FOLDER.format(folder=folder.as_posix(), others=''.join(
        f' For {NAMES[tool]}, add --harness {tool} instead.' for tool in others))


def refuse_unclear(sinter: Path, env: Mapping[str, str], tool: str, fixed: bool, command: str, asked: str | None,
                   listed: bool) -> None:
    """Before anything is read or written. Claude Code's install in an account folder that nothing names: a command for
    it would look, or install, in `~/.claude`, which every script then turns to. Nothing installed and nothing said:
    never Claude Code unasked. `listed`: --machine or --machine-file is there (alone on a machine with an account
    folder: a second account's own install, as ever)."""
    if tool != CLAUDE or command not in MAIN_COMMANDS:
        return
    here, folder = recorded(env), account_folder(env)
    if folder is not None and not (listed and here == [CLAUDE]):
        raise Refusal(set_folder_line(folder, () if asked else [each for each in here if each != CLAUDE]))
    if command == 'install' and not (here or fixed or listed):
        raise Refusal(NOWHERE + (OWN_LIST if (Path(sinter) / LOCAL_LIST_DEFAULT).is_file() else ''))


def acts_on_lines(env: Mapping[str, str], tool: str, command: str) -> list[str]:
    """The first line of a command that writes and never asks for the main tool, where that is another one."""
    main = bare(env)
    if command not in IGNORE_MAIN or main in (None, tool):
        return []
    lacks = '' if main == ANTIGRAVITY and command in ('adopt', 'keep-local') else f', which has no {command} yet'
    return [ACTS_ON.format(command=command, acted=NAMES[tool], main=NAMES[main], lacks=lacks)]


COMMAND = re.compile(r'(sinter\.py"? (?:install|status|uninstall)\b)(?! --main)(?![^;\n(]*--harness)')


def addressed(env: Mapping[str, str], tool: str, lines: Sequence[str]) -> list[str]:
    """Claude Code's texts name its commands bare; where a bare command means another tool, each gets --harness."""
    if tool != CLAUDE:  # the other tools' texts carry it
        return list(lines)
    try:
        elsewhere = bare(env) not in (None, CLAUDE)
    except OSError:
        return list(lines)
    return [COMMAND.sub(rf'\1 --harness {tool}', text) for text in lines] if elsewhere else list(lines)


def running_in(env: Mapping[str, str]) -> str | None:
    """The one tool whose marks `env` holds; none or two -> None."""
    found = [tool for tool, marks in MARKS.items() if any(env.get(mark) for mark in marks)]
    return found[0] if len(found) == 1 else None


def found(env: Mapping[str, str]) -> list[str]:
    """The tools whose command is on `env`'s PATH; none is started."""
    path = env.get('PATH') or env.get('Path') or ''
    return [tool for tool, command in COMMANDS.items() if shutil.which(command, path=path)]


def refuse_absent(tool: str, here: Sequence[str]) -> None:
    """--main names only a tool Sinter is installed for, or is being installed for."""
    if tool not in here:
        raise Refusal(NOT_HERE.format(name=NAMES[tool], command=sinter_command(f'install --harness {tool}')))


def choose(env: Mapping[str, str], asked: str | None, flag: str | None, recorded: Sequence[str], value: str | None,
           found: Sequence[str]) -> str | None:
    """The main tool an install writes, first hit wins. asked: --main (a tool neither recorded nor being installed
    refuses); value: the one there now; recorded: tools installed before this run, in recorded()'s order;
    flag: --harness; the tool this runs in; found: the only tool on the machine. None: ask the user."""
    if asked is not None:
        refuse_absent(asked, (*recorded, flag))
        return asked
    before = next(iter(recorded), None)
    return value or before or flag or running_in(env) or (found[0] if len(found) == 1 else None)


def line(main: str, others: Sequence[str]) -> str:
    also = [NAMES[tool] for tool in NAMES if tool in others and tool != main]
    if not also:
        return f'Main tool: {NAMES[main]}.'
    return f'Main tool: {NAMES[main]}. Also here: {", ".join(also)}. Change: {sinter_command("install --main <tool>")}'


def at_install(env: Mapping[str, str], root: Path, tool: str, asked: str | None, flag: str | None,
               before: Sequence[str], flags: str, moved_from: Path | None = None) -> tuple[str | None, str]:
    """(the main tool once this install of `tool` into `root` is done, its line); None: nothing decides, the line asks.
    asked: --main; flag: --harness; before: the tools recorded now; flags: what repeats this install's command;
    moved_from: the root whose data, this value with it, moves to `root` first. A value
    or a guess naming a tool that will not be installed here counts as none."""
    from sinterlib.config import home_dir
    from sinterlib.roots import OWN, has_record
    here = [*before, tool]
    own = home_dir(env) / OWN
    # Claude's first install: the value is in Codex's own root
    places = (root, own) if has_record(root) else (own, root)
    value = next(filter(None, map(read, filter(None, (moved_from, *places)))), None)
    chosen = choose(env, asked, flag or (tool if asked else None), before, value if value in here else None, found(env))
    if chosen in here:
        return chosen, line(chosen, here)
    if '--harness' not in flags:  # --main alone names only a tool installed before
        flags = f'{flags} --harness {tool}'
    words = {each: ' '.join((flags if each == tool else f'--harness {each}').split()) for each in NAMES}
    return None, ASK.format(commands='; '.join(
        f'{NAMES[each]}: {sinter_command(f"install {said} --main {each}")}' for each, said in words.items()))


def save_lines(root: Path, plan: Sequence[str], asked: str | None, flags: str) -> list[str]:
    """A plan with --main and no file to write names no command: this one saves the choice."""
    from sinterlib.plan import NOTHING  # here: it loads the harness modules
    return [f'Save the main tool: {sinter_command(f"install {flags} --apply")}'
            ] if asked and read(root) != asked and NOTHING in plan else []


def at_uninstall(env: Mapping[str, str], root: Path, tool: str, applied: bool) -> list[str]:
    """Which tool is the main one without `tool`: the value while its tool stays, else the first left. `applied`: after
    the uninstall; the file goes when its word or its root is gone."""
    from sinterlib.roots import has_record
    left = [each for each in recorded(env) if each != tool]
    value = read(root)
    if applied and file(root).is_file() and not (value in left and has_record(Path(root))):  # an unknown word goes too
        file(root).unlink(missing_ok=True)
    if not left:
        return []
    said = line(value if value in left else left[0], left)
    return [said if applied else AFTER + said.removeprefix('Main tool: ')]
