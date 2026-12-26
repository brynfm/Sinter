"""Sinter's Pi session extension in Pi's own install: `extensions/sinter-session/` under the agent folder, in
Pi's record, made by sessions_pi_session_install (pi_session.installer) from this checkout. Claude's install and the
`pi install-session` verb leave it alone once Pi's record is there.

Hand-over (the extension Claude's install or the verb wrote, no Pi record of it yet): a file with this checkout's bytes
is adopted as it is; session-command.json, generated, is Sinter's when its fields are (COMMAND_FIELDS, an absolute
python, sessions = the Claude tree's sessions.py) and is written again; any other difference stays EDITED, so the
install refuses naming it. Nothing is removed by the hand-over; retired guard copies go as on every install."""
import json
import os
from pathlib import Path

from sinterlib import config, pi_session
from sinterlib import plan as planning
from sinterlib.config import Refusal, Want, posix

COMMAND_FIELDS = ('python', 'prefix', 'sessions')  # sessions_pi_session_install.command_json's keys
NOT_MADE = '{error} Nothing was written.'


def _module():
    """sessions_pi_session_install; pi_harness.agent_root refused already when this checkout has none."""
    module = pi_session.installer()
    if module is None:
        raise Refusal(f'{pi_session.SKILL_SOURCE} is missing in this checkout: the Pi install needs it. Nothing was '
                      'written.')
    return module


def folder_id(module) -> str:
    """The extension's folder as an agent-folder id."""
    return posix(module.extension_dir(Path('.')))


def wants(ctx) -> dict[str, Want]:
    """Agent-folder id -> Want for every extension file, in the installer's order (index.ts last: Pi loads it, so it
    goes live last). The extension cannot be made (no interpreter, a path a shell line breaks on, a missing source) ->
    Refusal: Pi's record never stands without it."""
    module = _module()
    try:
        python, prefix, script = pi_session._command(ctx, module)
        files = module.wanted(ctx.sinter / pi_session.SKILL_SOURCE, python, prefix, script)
    except module.InstallRefused as error:
        raise Refusal(NOT_MADE.format(error=error)) from None
    base = folder_id(module)
    return {f'{base}/{name}': Want(data, config.GENERATED if name == module.COMMAND_FILE
                                   else f'{pi_session.SKILL_SOURCE}/{module.SOURCES[name]}')
            for name, data in files.items()}


def _same_path(one: str, other: str) -> bool:
    return os.path.normcase(os.path.normpath(one)) == os.path.normcase(os.path.normpath(other))


def sinter_command(ctx, module, data: bytes) -> bool:
    """`data` = a session-command.json an install wrote for this Claude tree: exactly COMMAND_FIELDS, all text, an
    absolute python (not the Store alias), sessions = this Claude tree's sessions.py. Its python may be another
    interpreter (the verb takes the one running it): the install writes it again."""
    try:
        fields = json.loads(data.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return False
    if not isinstance(fields, dict) or sorted(fields) != sorted(COMMAND_FIELDS) \
            or not all(isinstance(value, str) for value in fields.values()):
        return False
    try:
        module.checked_python(fields['python'])
    except module.InstallRefused:
        return False
    return _same_path(fields['sessions'], f"{ctx.values['claude_config']}/{pi_session.SESSIONS_SCRIPT}")


def judged(ctx, record, items: list) -> list:
    """planning.build's items with one change: a session-command.json EDITED (unrecorded at hand-over, or rewritten by
    a Claude install running beside this one) that is Sinter's by its fields -> REPLACE: generated, written again.
    Then a RETIRE item for each retired guard copy there the record does not list (one it lists: build plans its
    removal)."""
    module = _module()
    base = folder_id(module)
    command_id = f'{base}/{module.COMMAND_FILE}'
    out = []
    for item in items:
        if item.id == command_id and item.action == planning.EDITED and sinter_command(ctx, module, item.old):
            item = planning.Item(item.id, planning.REPLACE, item.old, item.new)
        out.append(item)
    for name in module.RETIRED:
        item_id = f'{base}/{name}'
        planning.inside(ctx, item_id, 'The install')
        path = Path(ctx.claude) / item_id
        if item_id not in record.files and path.is_file():
            out.append(planning.Item(item_id, planning.RETIRE, path.read_bytes()))
    return out
