"""Shared skills: one copy under ~/.agents/skills/, read by every tool that loads skills from there
(Codex now, Pi in S2). Its own record ~/.agents/sinter/installed.json lists the tools using it and the bytes Sinter
wrote there. Read and written here only, never through plan.load_record: plan.Record drops unknown keys, and a lost
`tools` key would make one tool's uninstall delete folders another tool still uses.
Install adds its tool; uninstall drops it (release) and removes the folders no remaining tool wants; the last tool out
removes the record too. Shared bytes are tool-neutral (a tool writing other bytes would flip another tool's copy)."""
import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from sinterlib.config import Refusal, Want, posix
from sinterlib.harness import SHARED_SKILL_RECORD

SCHEMA = 1
SKILLS_DIR = '.agents/skills/'
SKILL_FILE = 'SKILL.md'
DAMAGED = ('{path} is not a shared skill record Sinter can read ({why}). It lists the tools using ~/.agents/skills: '
           'put back a good copy, or move it aside to have every skill folder there treated as yours. Nothing was '
           'changed.')
BAD_FRONTMATTER = ('{source} ({tool}): {why}. Codex reads skill frontmatter as strict YAML and skips a skill it cannot '
                   'parse. Nothing was written.')
KEY_LINE = re.compile(r'([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?')
YAML_INDICATORS = tuple('!&*[]{}|>%@`#,')  # an unquoted value starting with one means something else in YAML
YAML_STARTS = ('- ', '? ', ': ')  # ... and these, or the bare indicator alone
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')  # a tool or skill folder name: one path part, never . or ..


@dataclass
class SharedRecord:
    tools: dict = field(default_factory=dict)  # tool -> [skill folder name, ...]
    files: dict = field(default_factory=dict)  # '.agents/skills/<name>/<file>' -> sha256 of the bytes Sinter wrote
    schema: int = SCHEMA


def record_path(home: Path) -> Path:
    return Path(home) / SHARED_SKILL_RECORD


def folder_of(item_id: str) -> str | None:
    """`.agents/skills/<name>/<file...>` -> <name>; any other id -> None."""
    parts = item_id.split('/')
    return parts[2] if item_id.startswith(SKILLS_DIR) and len(parts) >= 4 else None


def load(home: Path) -> SharedRecord:
    """The shared record; none -> an empty one. Damaged (not JSON, wrong shape, other schema) -> Refusal: guessing
    would either orphan folders or delete another tool's."""
    path = record_path(home)
    if not path.exists():
        return SharedRecord()
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise Refusal(DAMAGED.format(path=posix(path), why=str(error))) from None
    tools, files = (data.get('tools'), data.get('files')) if isinstance(data, dict) else (None, None)
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        raise Refusal(DAMAGED.format(path=posix(path), why=f'schema is not {SCHEMA}'))
    if not isinstance(tools, dict) or not all(_name(tool) and isinstance(names, list) and all(map(_name, names))
                                              for tool, names in tools.items()):
        raise Refusal(DAMAGED.format(path=posix(path), why='"tools" is not a list of folders per tool'))
    if not isinstance(files, dict) or not all(_skill_id(item_id) and isinstance(digest, str)
                                              for item_id, digest in files.items()):
        raise Refusal(DAMAGED.format(path=posix(path), why='"files" is not a sha per skill file'))
    return SharedRecord({tool: list(names) for tool, names in tools.items()}, dict(files))


def _name(value) -> bool:
    return isinstance(value, str) and NAME.fullmatch(value) is not None and value not in ('.', '..')


def _skill_id(value) -> bool:
    """`.agents/skills/<name>/<file...>`: every part a plain name (no `\\`, empty, `.` or `..` part)."""
    return isinstance(value, str) and folder_of(value) is not None and '\\' not in value \
        and all(part and part not in ('.', '..') for part in value.split('/')) and _name(folder_of(value))


def record_json(record: SharedRecord) -> bytes:
    data = {'schema': SCHEMA, 'tools': {tool: sorted(names) for tool, names in record.tools.items()},
            'files': dict(sorted(record.files.items()))}
    return (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


def save(home: Path, record: SharedRecord) -> None:
    """Temp file + replace (apply.write_bytes): never half written."""
    from sinterlib import apply as applying  # here: apply imports config and plan, which load codex and this module
    applying.write_bytes(record_path(home), record_json(record))


def remove(home: Path) -> None:
    """The record, then its folder when that is left empty (~/.agents itself stays)."""
    path = record_path(home)
    path.unlink(missing_ok=True)
    try:
        path.parent.rmdir()
    except OSError:
        pass  # absent, or holds something else: kept


def held(record: SharedRecord, name: str, but: str | None = None) -> bool:
    """Does any tool (other than `but`) list folder `name`?"""
    return any(name in names for tool, names in record.tools.items() if tool != but)


def release(record: SharedRecord, tool: str) -> list[str]:
    """Drops `tool` from `record` (in place) and the file entries of the folders it held that no remaining tool
    lists; returns those folders, sorted: what may be removed now."""
    names = record.tools.pop(tool, [])
    gone = sorted(name for name in set(names) if not held(record, name))
    record.files = {item_id: digest for item_id, digest in record.files.items() if folder_of(item_id) not in gone}
    return gone


def judged_files(record: SharedRecord, tool: str, wanted, own: dict) -> dict:
    """The shas an install of `tool` judges against: `own` (its record, plus what its stopped applies wrote) less any
    skill file under a folder only other tools list, over every shared file under a folder it wants or one it held
    that no other tool lists (so a file Sinter no longer ships is removed). Folders only other tools list: left out,
    never touched (a stopped apply's ids there included: dropping the skill must not delete another tool's copy)."""
    wanted = set(wanted)
    rest = copy.deepcopy(record)
    mine = wanted | set(release(rest, tool))
    kept = {item_id: digest for item_id, digest in own.items()
            if folder_of(item_id) is None or folder_of(item_id) in wanted or not held(record, folder_of(item_id), tool)}
    return {**{item_id: digest for item_id, digest in record.files.items() if folder_of(item_id) in mine}, **kept}


def tool_files(record: SharedRecord, tool: str) -> dict:
    """The recorded files under the folders `tool` lists (the install's check reads them)."""
    names = set(record.tools.get(tool, []))
    return {item_id: digest for item_id, digest in record.files.items() if folder_of(item_id) in names}


def after_install(record: SharedRecord, tool: str, written: dict) -> SharedRecord:
    """The record once `tool`'s install is written: `written` = {id: sha} of every skill file it wants. Its folders
    = those ids' folders; files under them, or under folders it released, are replaced by `written`."""
    out = copy.deepcopy(record)
    released = set(release(out, tool))
    wanted = {folder_of(item_id) for item_id in written}
    out.files = {item_id: digest for item_id, digest in out.files.items()
                 if folder_of(item_id) not in wanted | released}
    out.files.update(written)
    out.tools[tool] = sorted(wanted)
    return out


def frontmatter(data: bytes, source: str, tool: str) -> dict:
    """SKILL.md frontmatter as {key: value}, read line by line (no YAML library): `key: value` lines between two
    `---` lines. Refused: any other line, a value holding an unquoted `: ` or ` #`, an unquoted value starting with a
    YAML indicator or `- `/`? `/`: `, a single-quoted value holding a lone `'`, a double-quoted one holding `"` or `\\`
    (escapes), no name or description."""
    lines = [line.rstrip() for line in data.decode('utf-8-sig').splitlines()]
    if not lines or lines[0] != '---' or '---' not in lines[1:]:
        raise Refusal(BAD_FRONTMATTER.format(source=source, tool=tool, why='no frontmatter between two --- lines'))
    out = {}
    for line in lines[1:lines.index('---', 1)]:
        if not line:
            continue
        match = KEY_LINE.fullmatch(line)
        if match is None:
            raise Refusal(BAD_FRONTMATTER.format(source=source, tool=tool, why=f'line "{line}" is not key: value'))
        key, value = match.group(1), (match.group(2) or '').strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            inner = value[1:-1]
            lone = "'" in inner.replace("''", '') if value[0] == "'" else ('"' in inner or '\\' in inner)
            if lone:
                raise Refusal(BAD_FRONTMATTER.format(source=source, tool=tool, why=f'the {key} value holds a quote or '
                                                     'backslash its quotes do not allow'))
            value = inner.replace("''", "'") if value[0] == "'" else inner
        elif ': ' in value or ' #' in value or value.endswith(':') or value.startswith(YAML_INDICATORS) \
                or value.startswith(('"', "'", *YAML_STARTS)) or value in ('-', '?', ':'):
            raise Refusal(BAD_FRONTMATTER.format(source=source, tool=tool,
                                                 why=f'the {key} value needs quotes (it holds YAML syntax)'))
        out[key] = value
    for key in ('name', 'description'):
        if not out.get(key):
            raise Refusal(BAD_FRONTMATTER.format(source=source, tool=tool, why=f'no {key}'))
    return out


def description_bytes(wants: dict) -> int:
    """Summed UTF-8 bytes of every shared SKILL.md's description (what a tool's skill list carries per skill)."""
    return sum(len(frontmatter(want.data, item_id, 'list')['description'].encode('utf-8'))
               for item_id, want in wants.items()
               if item_id.startswith(SKILLS_DIR) and item_id.endswith('/' + SKILL_FILE) and item_id.count('/') == 3)


def desired(tool: str, skills: dict, sources: dict | None = None) -> dict:
    """{name: {file: bytes}} -> {'.agents/skills/<name>/<file>': Want}, in write order: each skill's files as given,
    its SKILL.md last (the skill goes live once its parts are there). This tool's wants only: other tools' folders are
    never named. Each SKILL.md's frontmatter read (frontmatter), its name the folder's. `sources`: {name: the Sinter
    file its SKILL.md comes from}, named in a refusal and as that Want's source (else the installed id)."""
    sources = sources or {}
    out = {}
    for name, files in skills.items():
        if SKILL_FILE not in files:
            raise Refusal(f'Skill "{name}" has no {SKILL_FILE}. Nothing was written.')
        for file, data in [*((file, data) for file, data in files.items() if file != SKILL_FILE),
                           (SKILL_FILE, files[SKILL_FILE])]:
            item_id = f'{SKILLS_DIR}{name}/{file}'
            source = sources.get(name, item_id) if file == SKILL_FILE else item_id
            if file == SKILL_FILE and frontmatter(data, source, tool)['name'] != name:
                raise Refusal(BAD_FRONTMATTER.format(source=source, tool=tool, why=f'its name is not {name}'))
            out[item_id] = Want(data, source)
    return out
