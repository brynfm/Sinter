"""`launch <uuid>` (j404): the process an opened session's console window or VS Code terminal tab runs. It starts
Claude Code there as its child and waits: a first run (name, id, model, one first prompt) while the conversation has
no transcript, else a resume (a revived terminal reruns launch: no second brief). Starts nothing while the
conversation runs or its state is unknown: a second copy would split it. Also the rules `open` shares: the model rule
(guard G8's), the child's environment, the brief's copy and first prompt, launch's own argv.

Spec: docs/2026-12-09-j404-coordinator-opens-sessions-spec.md, Design (open, launch). The two Claude Code argv lines
below are the only starts with a model Sinter keeps (tests/test_no_headless_model_call.py OPEN_LAUNCH, OPEN_RESUME):
a real terminal, a model the rule allows. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import contextlib
import functools
import io
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import traceback
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import sessions_opened_store as opened
import sessions_store as store
import sessions_usage_probe
from sessions_opened_store import brief_copy  # open imports it from here too
from sessions_base import account_folders, config_root, process_state, Refusal, State, unwritable_line, WriteFailed
from sessions_transcript import find_transcript
from sessions_here import run_state
from sessions_fable import is_fable
from sessions_files import _reading, project_root

OPEN_DROPPED_ENV = ('CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_PID',
                    'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_CODE_MESSAGING_TOKEN', 'SINTER_CALLER',
                    'PI_CODING_AGENT', 'PI_SESSION_ID', 'SINTER_PI_MARK', 'SINTER_PI_PID', 'AI_AGENT',
                    'CODEX_THREAD_ID', 'CODEX_SESSION_ID')  # the opener's markers, whichever tool it runs in
MAIN_MODEL_ENV = 'ANTHROPIC_MODEL'  # dropped whatever it holds: --model names the child's model
_ALIAS_MODEL_ENV = re.compile(r'ANTHROPIC_DEFAULT_\w+_MODEL', re.IGNORECASE)  # dropped when it names Fable
SUBAGENT_MODEL_ENV = 'CLAUDE_CODE_SUBAGENT_MODEL'  # dropped when it names Fable (guard G8's list; review I2)
KEPT_ENV = 'CLAUDE_CONFIG_DIR'  # the opener's account: the child runs on it
OTHER_WAY = ' The user offers it from their own terminal, or moves the seat to a Claude chat, which then offers it.'
NOT_AN_ACCOUNT = ("Nothing is offered: this chat's Claude folder is {folder}, and from here Sinter cannot tell that it is one of "
                  "this computer's Claude account folders (Codex's sandbox can be the reason)." + OTHER_WAY)
NO_ACCOUNT_LIST = ("Nothing is offered: this computer's Claude account folders could not be read ({problem})."
                   + OTHER_WAY)
MODELS_ALLOWED = ('opus', 'sonnet', 'haiku', 'opusplan')  # G8's aliases provably not Fable; ids: _MODEL_ID
_ALIAS = re.compile(r'(?:opus|sonnet|haiku|opusplan)(?:\[[a-z0-9]+\])?')
_MODEL_ID = re.compile(r'claude-(?:opus|sonnet|haiku)-[a-z0-9.-]+(?:\[[a-z0-9]+\])?')
MODEL_RULE = 'opus, sonnet, haiku, opusplan or a claude-opus|sonnet|haiku-* id; never Fable, default or best'
DEFAULT_MODEL = 'opus'
SCRIPT = Path(__file__).resolve().with_name('sessions.py')
_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.IGNORECASE)
RUNNING, NOT_RUNNING, UNKNOWN = 'running', 'not running', 'unknown'  # the state command's words
CMD_SCRIPTS = ('.cmd', '.bat')  # cmd.exe re-reads their arguments: a prompt's characters would turn into commands
SHORT_ID = 8  # board.ts shortId: an id's first characters, in a tmux session's name
TMUX_CHECK_SECONDS = 5  # `tmux has-session`: a hung tmux never holds launch's answer


def model_allowed(model: str) -> bool:
    """Guard G8's rule: an alias in MODELS_ALLOWED (a `[...]` suffix allowed) or a claude-opus|sonnet|haiku id; never
    Fable, `default`, `best` (either can resolve to Fable) or anything else."""
    name = model.strip().lower()
    return not is_fable(name) and (_ALIAS.fullmatch(name) is not None or _MODEL_ID.fullmatch(name) is not None)


def _dropped(key: str, value: str) -> bool:
    upper = key.upper()  # Windows names are case-insensitive
    return upper in (*OPEN_DROPPED_ENV, MAIN_MODEL_ENV, opened.OFFER_ENV) or (
        (_ALIAS_MODEL_ENV.fullmatch(upper) is not None or upper == SUBAGENT_MODEL_ENV) and 'fable' in value.lower())


def env_delta(env: Mapping[str, str], home: Path | None = None) -> dict[str, str | None]:
    """What a VS Code terminal's environment changes (route D's request; its own is VS Code's), as the extension takes
    it (openrequests.ts acceptedEnv): every OPEN_DROPPED_ENV key None (dropped); CLAUDE_CONFIG_DIR as `env` has it,
    unless that is the default ~/.claude (`home`: Path.home()). The model variables stay: launch's child_env drops
    them before Claude Code starts."""
    delta: dict[str, str | None] = dict.fromkeys(OPEN_DROPPED_ENV)
    config = env.get(KEPT_ENV)
    if config and not _same_folder(config, (home or Path.home()) / '.claude'):
        delta[KEPT_ENV] = config
    return delta


def offered_config(root: Path, env: Mapping[str, str], *, is_outside: bool) -> str:
    """The account folder a chat offered from here starts on, '' for the default. `is_outside`: a caller outside Claude,
    whose environment proves nothing: a folder it names could hold settings and hooks of its own, so only the folders
    of the operating system's account the command runs under count (in a sandbox, the sandbox's), whatever the
    environment says is home. One that names none gives the
    default unasked: a sandbox may run it under another account, whose home tells nothing. `root`: the caller's."""
    if not is_outside:
        return env_delta(env).get(KEPT_ENV) or ''
    if not _names_folder(env):
        return ''
    from sessions_seat_backup import account_home  # call time: it loads the seat's parts
    try:
        home = account_home()
        if any(_same_folder(root, home / name) for name in ('.claude', '.sinter')):
            return ''
        found = next((folder for folder in account_folders(home) if _same_folder(root, folder)), None)
    except OSError as error:
        raise Refusal(NO_ACCOUNT_LIST.format(problem=type(error).__name__)) from None
    if found is None:
        raise Refusal(NOT_AN_ACCOUNT.format(folder=root))
    return str(found)


def _names_folder(env: Mapping[str, str]) -> bool:
    """Whether KEPT_ENV names a folder, read as config_root reads it."""
    value = env.get(KEPT_ENV)
    if value is None and os.name == 'nt':
        value = next((found for name, found in env.items() if name.upper() == KEPT_ENV), None)
    return bool(value)


def drive_case_only(written: str, own: str) -> bool:
    """`written` and `own` are one Windows path, at most the drive letter's case apart: VS Code's terminal
    upper-cases its cwd's (c:\\ -> C:\\), Claude Code keys folder trust by the path as written (final review I1).
    A string check: any platform."""
    return len(written) >= 2 and written[1] == ':' and written[1:] == own[1:] and written[0].lower() == own[:1].lower()


def _same_folder(first: str | Path, second: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def child_env(env: Mapping[str, str]) -> dict[str, str]:
    """`env` without what env_delta drops, the model variables and another chat's offer: a console window's and Claude
    Code's own environment."""
    return {key: value for key, value in env.items() if not _dropped(key, value)}


def first_prompt(brief: Path) -> str:
    return f'Read {brief.as_posix()} and follow it.'


def launch_argv(project: Path, uuid: str, python: str) -> list[str]:
    """The command a terminal runs for the opened session; `project` is its working folder (given beside, as cwd)."""
    return [python, str(SCRIPT), 'launch', uuid]


def manual_steps(project: Path, name: str, uuid: str) -> str:
    """Today's steps (suggest.md step 6): a session the user opens, names, and sends its brief."""
    return (f'open a new Claude Code session in {project}, name it {name} with /rename, and send it: '
            f'{first_prompt(brief_copy(project, uuid))}')


def _claude_argv(claude_program: str, name: str, uuid: str, model: str, first_prompt: str, resume: bool) -> list[str]:
    """The opened session's start (spec Design, launch): resume once its transcript exists, else its first run."""
    if resume:
        return [claude_program, '--resume', uuid, '--model', model]
    return [claude_program, '-n', name, '--session-id', uuid, '--model', model, '--', first_prompt]


def _opened(project: Path, uuid: str) -> sqlite3.Row | None:
    """The opened session's row (opened_row: its current id after a /clear); None for anything else."""
    if not _UUID.fullmatch(uuid):
        return None
    with _reading(project) as conn:
        return opened.opened_row(conn, uuid) if conn is not None else None


def launch(project: Path, uuid: str, run: Callable[[list[str], Path, dict], int], state: Callable[[str], str], *,
           env: Mapping[str, str] | None = None,
           find_program: Callable[[Mapping[str, str]], Path | None] = sessions_usage_probe.claude_program,
           now: datetime | None = None, tmux_has: Callable[[str], bool] | None = None) -> int:
    """Starts the opened session `uuid` of `project` by `run` (argv, cwd, env) and returns its exit code. `state`
    answers RUNNING, NOT_RUNNING or UNKNOWN for its current id. Claude Code's program is found again at each launch
    (an extension update moves it). Starts nothing, exit 1 (0 when it runs already): unknown id, a model outside the
    rule, running, state unknown, a stale first run whose name another opened session took (`now`: the clock), no
    program or a cmd.exe one. `tmux_has`: whether a tmux session runs here (route D's, off Windows)."""
    env = os.environ if env is None else env
    found = _opened(project, uuid)
    if found is None:
        print(f'launch: no opened session has id {uuid} in {project}: nothing started.')
        return 1
    name, model, current = found['name'] or uuid[:8], found['opened_model'] or '', found['conversation_id']
    if not model_allowed(model):
        print(f'launch: {name} names model {model!r}, outside the model rule ({MODEL_RULE}): nothing started.')
        return 1
    answer = state(current)
    if answer == RUNNING:
        print(_running_text(project, uuid, name, found['opened_route'], tmux_has))
        return 0
    transcript = find_transcript(config_root(env), current)
    manual = (f'open Claude Code in {project} and resume {name} ({current}) from its session list.'
              if transcript is not None else manual_steps(project, name, uuid))
    if answer != NOT_RUNNING:
        print(f'manual: could not tell whether {name} is running, so nothing started (a second copy would split '
              f'it). If it is closed: {manual}')
        return 1
    if transcript is None and _name_taken(project, found['id'], now or datetime.now(timezone.utc), state):
        print(f'manual: {name} never started within {opened.OPEN_START_MINUTES} minutes and another opened session '
              f'now holds the name {name}, so nothing started (two sessions would share it). Forget this one '
              f'(`sessions.py forget {uuid[:opened.ID_START]}`) and open it again under another name.')
        return 1
    if transcript is None and not brief_copy(project, uuid).is_file():
        print(f'launch: the brief of {name} is not there, so its first run would have nothing to do: nothing started.')
        return 1
    program = find_program(env)
    if program is None or program.suffix.lower() in CMD_SCRIPTS:
        why = 'no Claude Code program found' if program is None else (
            f'the Claude Code program here is {program}, a cmd.exe script that would re-read the prompt as commands')
        print(f'manual: {why}, so nothing started: {manual}')
        return 1
    argv = _claude_argv(str(program), name, current, model, first_prompt(brief_copy(project, uuid)),
                        resume=transcript is not None)
    written = found['cwd'] or ''  # the opener's folder string (record_opening), then the session's own (register)
    try:
        return run(argv, Path(written) if drive_case_only(written, str(project)) else project, child_env(env))
    except OSError as error:
        print(f'manual: {name} did not start ({error}): {manual}')
        return 1


def tmux_session(project: Path, uuid: str, name: str) -> str:
    """The tmux session route D's terminal runs launch in off Windows: openrequests.ts tmuxSession (board.ts tmuxName
    of the project folder and the session's name, then the id's start), character for character."""
    short = uuid[:SHORT_ID]
    return f'{_tmux_part(project.name) or "claude"}-{_tmux_part(name) or short}-{short}'


def _tmux_part(text: str) -> str:
    return re.sub(r'^-+|-+$', '', re.sub(r'[^a-z0-9_-]+', '-', text.lower()))


def tmux_has(session: str) -> bool:
    """Whether tmux here runs `session` (exact name); never on Windows or with no tmux."""
    if sys.platform == 'win32' or shutil.which('tmux') is None:
        return False
    try:
        return subprocess.run(['tmux', 'has-session', '-t', f'={session}'], capture_output=True,
                              timeout=TMUX_CHECK_SECONDS).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _running_text(project: Path, uuid: str, name: str, route: str | None,
                  has: Callable[[str], bool] | None) -> str:
    """launch's answer while the conversation runs: route D's names its terminal tab, and its tmux session when one
    runs here."""
    if route != 'vscode':
        return f'{name} is already open in its terminal tab or window: nothing started.'
    session = tmux_session(project, uuid, name)
    attach = f' To see it here: tmux attach -t {session}' if (has or tmux_has)(session) else ''
    return f'{name} is already open in its VS Code terminal tab (Claude: {name} (opened)): nothing started.{attach}'


def _name_taken(project: Path, key: int, now: datetime, state: Callable[[str], str]) -> bool:
    """opened.held_elsewhere: a holder's conversation counts live unless `state` says NOT_RUNNING (unknown: live)."""
    with _reading(project) as conn:
        return conn is not None and opened.held_elsewhere(conn, key, now, lambda current: state(current) != NOT_RUNNING)


def conversation_state(root: Path, env: Mapping[str, str], session_id: str,
                       state_of: Callable[[int, int | None], State] = process_state) -> str:
    """The state command's answer for `session_id` (sessions_here.run_state, its words): RUNNING, NOT_RUNNING, or
    UNKNOWN, also when the check itself fails."""
    said = io.StringIO()
    try:
        with contextlib.redirect_stdout(said):
            run_state(root, env, session_id, state_of)
    except Exception:  # noqa: BLE001 - whatever stops the check: not sure, so nothing starts
        return UNKNOWN
    word = said.getvalue().strip()
    return word if word in (RUNNING, NOT_RUNNING) else UNKNOWN


def run_here(argv: list[str], cwd: Path, env: dict, popen: Callable[..., Any] = subprocess.Popen) -> int:
    """Claude Code as this process's child, in this console; waits for it to end. Ctrl+C reaches every process on
    the console: ignored here while it runs (subprocess.run would kill Claude Code on the first one); set after the
    start, so the child keeps its own handling."""
    child = popen(argv, cwd=cwd, env=env)
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        return int(child.wait())
    finally:
        signal.signal(signal.SIGINT, previous)


CLOSE_PROMPT = 'Press Enter to close this window.'
NOT_A_TERMINAL = ('launch: stdin is not a terminal, so nothing started (the chat needs one). Run it in your own '
                  'terminal; a session hands it over with sessions.py ask --run "<command>".')


def _stdin_is_terminal() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _start_here(root: Path, env: Mapping[str, str], uuid: str, pressed: bool, lets_in: bool = False, proved: bool = False
                ) -> int:
    from sessions_offer_start import _found as _offer_found, outside_offer, refuse_old_question, start_offer  # lazy: that module imports this one
    from sessions_seat_start import NO_PRESS, PRESS_ON_BOARD, start_seat
    project, now = project_root(Path(os.getcwd())), datetime.now(timezone.utc)
    if (code := start_seat(root, env, project, uuid, now, pressed, subprocess.Popen,
                           proved=proved and pressed)) is not None:
        return code
    if (offer := outside_offer(env, project, uuid, pressed)) is not None:
        from sessions_offer_outside import start_outside  # lazy: heavy, and only an outside offer needs it
        return start_outside(project, env, offer, now, subprocess.Popen, lets_in=lets_in, proved=proved)
    if pressed:
        refuse_old_question(project, uuid)
    if proved and _offer_found(project, uuid)[0] is not None:  # VS Code writes the word for no such offer
        raise Refusal(NO_PRESS.format(again=PRESS_ON_BOARD))
    undo, started = start_offer(root, env, project, uuid, now, pressed), []

    def popen(*args: Any, **options: Any) -> Any:
        started.append(subprocess.Popen(*args, **options))
        return started[0]

    code = launch(project, uuid, functools.partial(run_here, popen=popen),
                  functools.partial(conversation_state, root, env), env=env)
    if code != 0 and not started:
        undo()  # no program came up: the user can press again at once
    return code


def run_launch(root: Path, env: Mapping[str, str], uuid: str, pressed: bool = False, lets_in: bool = False, proved: bool = False, *,
               start: Callable[[], int] | None = None, ask: Callable[[str], str] = input, interactive: bool | None = None) -> int:
    """`launch <uuid>`: in the project its terminal started in (cwd). Stdin no terminal (an agent's shell running the
    manual line): NOT_A_TERMINAL, exit 1, nothing started: OPEN_LAUNCH and OPEN_RESUME may start a model for a real
    terminal only (final review M2). The window closes when this process ends: a failure (non-zero exit, an
    exception: its traceback first; a refusal or unwritable store: its one line) waits for Enter, so its words stay
    readable (review I1). A failure while
    sessions.py imports, before this runs, still closes at once. `start`, `ask`, `interactive`: the tests' seams."""
    if not (_stdin_is_terminal() if interactive is None else interactive):
        print(NOT_A_TERMINAL)
        return 1
    begin = start or functools.partial(_start_here, root, env, uuid, pressed, lets_in, proved)
    code = 1
    try:
        code = begin()
        return code
    except Refusal as refusal:  # sessions.py main's words and codes (ledger T2-RR-m1): no traceback for these
        print(refusal)
        code = 2
        return code
    except (WriteFailed, store.StoreReadOnly) as error:
        print(unwritable_line(error) or error)
        return code
    except Exception:
        traceback.print_exc()
        raise
    finally:
        if code != 0:
            with contextlib.suppress(EOFError, KeyboardInterrupt, OSError):
                ask(CLOSE_PROMPT)
