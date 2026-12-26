"""Sinter's Pi session extension from sinter.py (Pi sessions plan R2, R6; rulings T9-c, T9-d): Pi's agent folder for
the Context, the Claude tree's skills/sessions/pi-command.json, and the install and uninstall lines. The work is the
sessions skill's sessions_pi_session_install (one installer for `sessions.py pi install-session` and sinter.py), loaded
from this checkout; the notice hook's copy of sinterlib has no skills folder beside it and knows no agent folder."""
import sys
from pathlib import Path

from sinterlib import antigravity, config
from sinterlib.config import PI, Refusal, Want
from sinterlib.own_command import sinter_command

SKILL_SOURCE = 'skills/sessions/skill'  # under the checkout: the extension's sources and the installer
SKILL_FOLDER = Path(__file__).resolve().parents[1] / SKILL_SOURCE
INSTALLER = 'sessions_pi_session_install'
SESSIONS_SCRIPT = 'skills/sessions/sessions.py'  # under the Claude config: the prefix runs it
SESSIONS_SKILL_FILE = 'skills/sessions/SKILL.md'  # the prefix copy lands before it (it goes live last)
AGENT_DIR_UNUSABLE = 'Pi session extension: skipped, PI_CODING_AGENT_DIR is unusable here ({error}).'
NOT_ON_PATH = ('Pi session extension not installed: Python "{python}" is not on PATH here, and the extension runs it: '
               'set "python" in {label}.')
PREFIX_UNSAFE = ('Pi session extension not installed: the command prefix {prefix} holds {character}: Pi sessions paste '
                 'it unquoted into shell lines, so each of its two paths may hold only letters, digits, _ . / : - and ~ '
                 'past its first character. Set "python" in {label} to an interpreter path made of those (an 8.3 short '
                 'name avoids a space), and keep the Claude config path to them too.')
PI_OWNS = ("Pi session extension ({folder}): left as it is: Pi's own Sinter install ({record}) keeps it. To bring it and "
           f"Pi's rules and skills up to date: {sinter_command('install --harness pi --apply')}")
PI_LEFT = ("Sinter for Pi ({record}) runs from Claude Code's install and stops working without it. Take it out too: "
           f"{sinter_command('uninstall --harness pi')}")


def installer():
    """sessions_pi_session_install from this checkout's sessions skill; None without it (the notice copy)."""
    if not (SKILL_FOLDER / f'{INSTALLER}.py').is_file():
        return None
    folder = str(SKILL_FOLDER)
    if folder not in sys.path:
        sys.path.append(folder)  # last: nothing already importable is shadowed (antigravity._shared_text)
    import sessions_pi_session_install
    return sessions_pi_session_install


def agent_dir(env) -> tuple[Path | None, str]:
    """(Pi's agent folder, '') by the core's pi_agent_dir, whether or not it exists; (None, line) for an unusable
    PI_CODING_AGENT_DIR; (None, '') without the sessions skill beside this sinterlib."""
    module = installer()
    if module is None:
        return None, ''
    try:
        return module.core.pi_agent_dir(env), ''
    except ValueError as error:
        return None, AGENT_DIR_UNUSABLE.format(error=error)


def _command(ctx, module) -> tuple[str, str, str]:
    """(python, prefix, script): find_interpreter's absolute path, the Claude tree's sessions.py (script) and both as a
    prefix; session-command.json carries script as `sessions`. InstallRefused: the Store alias, not on
    PATH, a path a pasted shell line breaks on (never quoted, T9-d)."""
    python = ctx.values['python']
    try:
        found = antigravity.find_interpreter(python)
    except Refusal:  # the WindowsApps alias (N2)
        raise module.InstallRefused(module.PYTHON_STORE.format(python=python)) from None
    if found is None:
        raise module.InstallRefused(NOT_ON_PATH.format(python=python, label=config.context_list_label(ctx)))
    found = module.checked_python(found)
    claude = ctx.values['claude_config'] if ctx.harness == PI else ctx.values['claude']
    script = f'{claude}/{SESSIONS_SCRIPT}'
    prefix = f'{found} {script}'
    for path in (found, script):
        character = antigravity.unsafe_character(path)
        if character is not None:
            raise module.InstallRefused(PREFIX_UNSAFE.format(prefix=prefix, character=antigravity._shown(character),
                                                             label=config.context_list_label(ctx)))
    return found, prefix, script


def _prefix_copy(ctx) -> Want | None:
    """pi-command.json {"prefix"} (plan R6) when Pi's agent folder is here and the prefix passes; no agent folder known
    (the notice copy) -> the live copy as it is (no false drift); else None, and a recorded copy goes."""
    if ctx.pi_agent is None:
        try:
            return Want((ctx.claude / config.PI_PREFIX_COPY).read_bytes(), config.GENERATED)
        except OSError:
            return None
    module = installer()
    if module is None or not ctx.pi_agent.is_dir():
        return None
    try:
        return Want(antigravity.prefix_json(_command(ctx, module)[1]), config.GENERATED)
    except module.InstallRefused:  # install_lines says why
        return None


def with_prefix_copy(ctx, wants: dict) -> dict:
    """Claude, full install: `wants` with pi-command.json just before the sessions skill's SKILL.md; as given without the
    sessions skill or a copy to make."""
    if config.files_only(ctx) or SESSIONS_SKILL_FILE not in wants:
        return wants
    copy = _prefix_copy(ctx)
    if copy is None:
        return wants
    out = {}
    for rel, want in wants.items():
        if rel == SESSIONS_SKILL_FILE:
            out[config.PI_PREFIX_COPY] = copy
        out[rel] = want
    return out


def install_lines(ctx, items: list, apply: bool) -> tuple[list[str], bool]:
    """sinter.py install's Pi lines (Claude) and whether a write failed (T9-M2: Check fails). Full install with the
    sessions skill in the plan: the extension's plan (writes nothing) or install, one line; Pi absent -> its line; a
    refusal -> its line, the rest of the install unchanged. T9-e, as the Claude tree's pi-command.json goes: files-only,
    no sessions skill or a refused prefix -> an installed extension goes too (a plan says it would), one line."""
    module = installer()
    owned = _pi_owned(module, ctx.pi_agent, PI_OWNS)
    if owned:
        return owned, False
    if config.files_only(ctx) or not any(item.id == SESSIONS_SKILL_FILE and item.new is not None for item in items):
        return _removal(ctx, module, apply)
    if ctx.pi_agent is None or module is None:
        return ([ctx.pi_agent_problem] if ctx.pi_agent_problem else []), False
    absent = module.absent_line(ctx.pi_agent)
    if absent is not None:
        return [absent], False
    try:
        python, prefix, script = _command(ctx, module)
    except module.InstallRefused as error:
        lines, failed = _removal(ctx, module, apply)
        return [str(error)] + lines, failed
    try:
        return module.install(ctx.pi_agent, ctx.sinter / SKILL_SOURCE, python, prefix, apply=apply, sessions=script), False
    except module.WriteFailed as error:
        return [str(error)], True
    except module.InstallRefused as error:
        return [str(error)], False


def _pi_owned(module, agent: Path | None, text: str) -> list[str]:
    """[`text`] while Pi's own install records the extension: it is left as it is, whatever the list."""
    if module is None or agent is None:
        return []
    record = module.pi_record(agent)
    return [] if record is None else [text.format(folder=module.extension_dir(agent).as_posix(),
                                                  record=record.as_posix())]


def _removal(ctx, module, apply: bool) -> tuple[list[str], bool]:
    """The installed extension out (apply) or the plan's line; no agent folder known or nothing installed -> none."""
    if ctx.pi_agent is None or module is None:
        return [], False
    return _uninstall(module, ctx.pi_agent, apply)


def _uninstall(module, agent: Path, apply: bool) -> tuple[list[str], bool]:
    """The module's uninstall lines and whether it failed: index.ts stayed, nothing removed (N-M1: the caller fails)."""
    try:
        return module.uninstall(agent, apply=apply), False
    except module.RemoveFailed as error:
        return [str(error)], True


def uninstall_lines(env, apply: bool) -> tuple[list[str], bool]:
    """sinter.py uninstall's Pi lines: the extension's files out (apply) or the plan's line; nothing installed -> none.
    True with them: index.ts stayed (N-M1), uninstall exits 1."""
    agent, problem = agent_dir(env)
    if agent is None:
        return ([problem] if problem else []), False
    module = installer()
    owned = _pi_owned(module, agent, PI_LEFT)
    if owned:
        return owned, False
    return _uninstall(module, agent, apply)
