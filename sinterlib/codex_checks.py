"""The Codex install's refusals before any plan or write, and the own.md move: an existing ~/.codex/AGENTS.md that is
not Sinter's moves to ~/.codex/sinter/own.md."""
import dataclasses
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import codex, codex_config, codex_mcp, own_root, shared_skills
from sinterlib import config
from sinterlib import plan as planning
from sinterlib.config import Refusal, posix

try:
    import tomllib
except ImportError:  # Python 3.10: the text fallback (config_declares_hooks)
    tomllib = None

CODEX_HOME_ELSEWHERE = ('CODEX_HOME is {value}, not {home}/.codex: Sinter for Codex installs only into {home}/.codex. '
                        'Unset CODEX_HOME, then install. Nothing was written.')
FOREIGN_HOOKS = ("{path} exists and is not Sinter's: move it aside (Sinter's hook launcher is the only hook this "
                 'install writes, and it does not merge hooks), then install. Nothing was written.')
CONFIG_HOOKS = ('{path} declares hooks: move them aside (Sinter puts its one hook in ~/.codex/hooks.json and does not '
                'merge hooks), then install. Nothing was written.')
FOREIGN_SKILL = ("{path} exists and is not Sinter's: a skill of that name is yours; move it aside, then install. "
                 'Nothing was written.')
OWN_TAKEN = ("{source} is not Sinter's, and {own} already holds other text: the install would move the AGENTS.md text "
             'there. Put the text you want in {own}, move {source} aside, then install. Nothing was written.')
OWN_OVER = ('Your {source} text ({size:,} bytes), added to the rules for Codex ({rules:,} bytes), passes the '
            '{limit:,}-byte limit (CODEX_RULES_LIMIT_BYTES in sinterlib/codex.py) by {over:,} bytes: shorten it, then '
            'install. Nothing was written.')
CONFIG_FILE = codex_config.CONFIG_ID
SWITCHED_OFF = "Codex has Sinter's hook switched off ({events}): switch it on in Codex with /hooks"
TRUST_HEADER = re.compile(r'^\s*\[hooks\.state(?:\.(?:"[^"]*"|\'[^\']*\'))?\]\s*$')  # Codex's own note of trusted hooks
HOOKS_HEADER = re.compile(r'^\s*\[\[?\s*["\']?hooks\b')
HOOKS_KEY = re.compile(r'^\s*["\']?hooks["\']?\s*[=.]')
DOTTED_HOOKS = re.compile(r'^\s*\[*\s*[\w"\'.-]*\.\s*["\']?hooks["\']?\s*(?:[\].=]|$)')  # a.hooks = / [a.hooks]
INLINE_HOOKS = re.compile(r'[{,]\s*["\']?hooks["\']?\s*[=.]')  # x = { hooks = 1 }


@dataclass(frozen=True)
class OwnMove:
    source: Path  # ~/.codex/AGENTS.md
    own: Path     # ~/.codex/sinter/own.md
    data: bytes   # its bytes, moved raw


def _without_trust(data: dict) -> dict:
    """`data` less the top-level `hooks` table when it holds only `state`: Codex's own note of the hooks the user
    trusted, written there at the first trust. It declares none; refusing it would stop every later install."""
    hooks = data.get('hooks')
    trust_only = isinstance(hooks, dict) and set(hooks) == {'state'} and isinstance(hooks['state'], dict)
    return {key: value for key, value in data.items() if key != 'hooks'} if trust_only else data


def _has_hooks_key(node) -> bool:
    if isinstance(node, dict):
        return any(key == 'hooks' or _has_hooks_key(value) for key, value in node.items())
    if isinstance(node, list):
        return any(_has_hooks_key(value) for value in node)
    return False


def config_declares_hooks(text: str, has_tomllib: bool) -> bool:
    """Does Codex's config.toml set hooks? tomllib: a `hooks` key at any depth (tables, inline tables, arrays of
    tables); text that does not parse -> True (fail safe). Without tomllib (3.10): any line with a hooks header, key,
    dotted key part or inline-table key."""
    if has_tomllib and tomllib is not None:
        try:
            return _has_hooks_key(_without_trust(tomllib.loads(text)))
        except (tomllib.TOMLDecodeError, ValueError, RecursionError):
            return True
    return any(pattern.search(line) for line in text.splitlines() if not TRUST_HEADER.match(line)
               for pattern in (HOOKS_HEADER, HOOKS_KEY, DOTTED_HOOKS, INLINE_HOOKS))


def switched_off(text: str, home: Path, has_tomllib: bool = tomllib is not None) -> list[str]:
    """The events of Sinter's own hooks.json the user switched off in Codex: `enabled = false` under `hooks.state`,
    whose keys are `<hooks.json>:<event in snake case>:<group>:<hook>`. A text that does not parse: none."""
    try:
        hooks = codex_config.tree(text, has_tomllib).get('hooks')
    except ValueError:
        return []
    state = hooks.get('state') if isinstance(hooks, dict) else None
    named = {re.sub(r'(?<!^)(?=[A-Z])', '_', event).lower(): event for event in codex.EVENTS}
    off = set()
    for key, entry in state.items() if isinstance(state, dict) else ():
        path, *rest = key.rsplit(':', 3)
        if isinstance(entry, dict) and entry.get('enabled') is False and len(rest) == 3 and rest[0] in named \
                and codex_config.same_place(path, home / codex.HOOKS):
            off.add(named[rest[0]])
    return [event for event in codex.EVENTS if event in off]


def live_switched_off(home: Path) -> list[str]:
    try:
        return switched_off(codex_config.text(home) or '', home)
    except OSError:
        return []


def switched_off_lines(events: list[str]) -> list[str]:
    return [SWITCHED_OFF.format(events=', '.join(events))] if events else []


def _same_place(first: str, second: Path) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def _recorded_under(record, prefix: str) -> bool:
    return any(item_id.startswith(prefix) for item_id in record.files)


def stopped_first(data: Path) -> dict:
    """{id: sha written} by first applies that stopped (no record yet): the unbroken newest backup folders without
    INSTALLED.txt, the newer wins."""
    if planning.record_path(data).is_file():
        return {}
    found = {}
    for folder in reversed(applying.backup_folders(data)):
        if (folder / applying.UNINSTALL_MARK).is_file():
            continue  # an uninstall holds no apply.json
        manifest = applying.read_manifest(folder)
        if (folder / applying.INSTALL_DONE_MARK).is_file() or manifest is None or 'rollback' in manifest \
                or manifest.get('record_before') is not None or not isinstance(manifest.get('items'), list):
            break
        for item in manifest['items']:
            if isinstance(item, dict) and item.get('kind') == 'file' and isinstance(item.get('id'), str) \
                    and isinstance(item.get('new_sha'), str):
                found.setdefault(item['id'], item['new_sha'])
    return found


def stopped_files(data: Path) -> dict:
    """{id: sha written} by a stopped apply: as stopped_first, or, with a record, by reinstalls that started from it.
    Without it a skill folder such a reinstall added would read as the user's own."""
    record_file = planning.record_path(data)
    if not record_file.is_file():
        return stopped_first(data)
    try:
        record_text = record_file.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError):
        return {}
    found = {}
    for folder in reversed(applying.backup_folders(data)):
        if (folder / applying.UNINSTALL_MARK).is_file():
            continue
        manifest = applying.read_manifest(folder)
        if (folder / applying.INSTALL_DONE_MARK).is_file() or manifest is None or 'rollback' in manifest \
                or manifest.get('record_before') != record_text or not isinstance(manifest.get('items'), list):
            break
        for item in manifest['items']:
            if isinstance(item, dict) and item.get('kind') == 'file' and isinstance(item.get('id'), str) \
                    and isinstance(item.get('new_sha'), str):
                found.setdefault(item['id'], item['new_sha'])
    return found


def live_sha(home: Path, item_id: str) -> str | None:
    path = home / item_id
    return planning.sha(path.read_bytes()) if path.is_file() and not path.is_symlink() else None


def sinter_head(ctx, data: bytes, source: str = f'{codex.HARNESS_SOURCE}/{codex.HEAD_SOURCE}') -> bool:
    """`data` opens with AGENTS-head's first lines: Sinter wrote it. `source`: the head (Pi's install has its own)."""
    try:
        head = (ctx.sinter / source).read_bytes()
    except OSError:
        return False
    opening = b'\n'.join(head.replace(b'\r\n', b'\n').split(b'\n')[:3])
    return len(opening) > 0 and data.replace(b'\r\n', b'\n').startswith(opening)


def installed(home: Path, data: Path):
    """Codex's install record with the files it uses under the shared records: what its check reads."""
    record = planning.load_record(data)
    return dataclasses.replace(record, files={
        **_codex_only(record.files), **own_root.tool_files(home, config.CODEX),
        **shared_skills.tool_files(shared_skills.load(home), config.CODEX)})


def _codex_only(files: dict) -> dict:
    """Without what own_root records: an old install's record, or a backup's manifest, still lists those."""
    return {item_id: sha for item_id, sha in files.items() if not own_root.owns(item_id)}


def with_stopped(ctx, record):
    """The record plus what a stopped apply left with its bytes unchanged, an AGENTS.md with Sinter's head included;
    own_root's files left out. Never written."""
    home = Path(ctx.claude)
    record = dataclasses.replace(record, files=_codex_only(record.files))
    found = {item_id: sha for item_id, sha in _codex_only(stopped_files(ctx.data)).items()
             if item_id not in record.files and codex.inside_prefixes(home, item_id)
             and live_sha(home, item_id) == sha}
    agents = home / codex.AGENTS
    if codex.AGENTS not in record.files and codex.AGENTS not in found and agents.is_file() and not agents.is_symlink() \
            and sinter_head(ctx, agents.read_bytes()):
        found[codex.AGENTS] = planning.sha(agents.read_bytes())
    return dataclasses.replace(record, files={**record.files, **found}) if found else record


def own_move(ctx, record) -> OwnMove | None:
    """A foreign ~/.codex/AGENTS.md (present, its id not in the record, not Sinter's: with_stopped) -> its move to
    own.md; else None."""
    home = Path(ctx.claude)
    source = home / codex.AGENTS
    if codex.AGENTS in with_stopped(ctx, record).files or not source.is_file():
        return None
    return OwnMove(source, home / codex.OWN_FILE, source.read_bytes())


def write_own(move: OwnMove) -> None:
    """own.md = the moved bytes (temp file + replace: never half written); already those bytes -> untouched."""
    if move.own.is_file() and move.own.read_bytes() == move.data:
        return
    move.own.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=move.own.name + '.', suffix='.tmp', dir=move.own.parent)
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(move.data)
        os.replace(temp, move.own)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def refuse(ctx, record, env) -> None:
    """Refusal, in this order, before anything is planned or written: CODEX_HOME elsewhere; a foreign hooks.json; a
    config.toml that cannot be read, or whose entry `sinter` is not Sinter's tool; hooks in it; a foreign folder
    of a shipped skill's name (Sinter's: the shared record or a stopped apply names it); a foreign AGENTS.md with
    other own.md text; the moved text over the rules limit."""
    record = with_stopped(ctx, record)
    home = Path(ctx.claude)
    codex_home = env.get('CODEX_HOME')
    if codex_home and not _same_place(codex_home, home / '.codex'):
        raise Refusal(CODEX_HOME_ELSEWHERE.format(value=codex_home, home=posix(home)))
    hooks = home / codex.HOOKS
    if (hooks.exists() or hooks.is_symlink()) and codex.HOOKS not in record.files:
        raise Refusal(FOREIGN_HOOKS.format(path=posix(hooks)))
    codex_mcp.refuse_foreign(home)  # first: of a file that does not parse the next question says "declares hooks"
    text = codex_config.text(home)
    if text is not None and config_declares_hooks(text, tomllib is not None):
        raise Refusal(CONFIG_HOOKS.format(path=posix(home / CONFIG_FILE)))
    shared = shared_skills.load(home)
    for name in codex.shipped_skills(ctx):
        folder = home / codex.SKILLS_DIR / name
        prefix = f'{codex.SKILLS_DIR}{name}/'
        if (folder.exists() or folder.is_symlink()) and not _recorded_under(record, prefix) \
                and not shared_skills.held(shared, name) and not _recorded_under(shared, prefix):
            raise Refusal(FOREIGN_SKILL.format(path=posix(folder)))
    move = own_move(ctx, record)
    if move is None:
        return
    if move.own.exists() and not (move.own.is_file() and move.own.read_bytes() == move.data):
        raise Refusal(OWN_TAKEN.format(source=posix(move.source), own=posix(move.own)))
    rules = len(codex.rules_text(ctx))
    if rules + len(move.data) > codex.CODEX_RULES_LIMIT_BYTES:
        raise Refusal(OWN_OVER.format(source=posix(move.source), size=len(move.data), rules=rules,
                                      limit=codex.CODEX_RULES_LIMIT_BYTES,
                                      over=rules + len(move.data) - codex.CODEX_RULES_LIMIT_BYTES))
