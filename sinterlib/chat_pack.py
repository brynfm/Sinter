"""sinter.py chat-pack (j47, j51): Sinter's account pack, one set of skills for claude.ai chat and Claude Code on the web.
Specs: docs/2026-11-06-chat-pack-spec.md, docs/2026-11-07-account-pack-spec.md. `chat/manifest.json` says per skill
what each zip holds: a source copied (optionally with `replace` edits), a chat copy from chat/, a dropped file (with
why), a generated one; SKILL.md frontmatter from the manifest, a surface line naming which part applies; LICENSE.txt
and NOTICE.txt from the skill's origin. Same guards as pack: the zips are HEAD.

`contents(read, version)` is pure over a reader; `build` adds the refusals and the writes."""
import fnmatch
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable

from sinterlib import pack, process
from sinterlib.config import Refusal, posix

CHAT = 'chat'
MANIFEST = 'chat/manifest.json'
PLUGIN = 'chat/plugin.json'
TOP_FILES = ('INSTRUCTIONS.md', 'HOW-TO.md')  # beside the zips: for a Project and for people, never in a skill
# pack-folder name -> packed path: a skill's file also beside HOW-TO.md, for a person to take without unzipping
TOP_COPIES = {'stand-in-maker.html': 'skills/private-data/stand-in-maker.html'}
NO_NAMES_LIST_LINE = ('No private-names list here: the pack was not scanned for private names '
                      '(published files passed that scan at publish).')  # a public clone has no owner list
PLUGIN_ZIP = 'sinter-chat.zip'
ACTIONS = ('copy', 'chat', 'drop', 'generate')
NAME = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')  # claude.ai skill name
NAME_LIMIT = 64
DESCRIPTION_LIMIT = 200  # claude.ai skill upload
INSTRUCTIONS_LIMIT = 3000  # chars, to fit a Project's instructions
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # fixed: two packs of one commit are byte-equal
ZIP_MODE = 0o100644 << 16
REALMS = ('web', 'desktop', 'game', 'tools', 'media', 'office', 'any')  # stacks INDEX.md section order
VALIDATE_TIMEOUT_S = 120
# Words no packed file carries (HOW-TO.md aside): Sinter's own machinery, on no surface of the account pack.
UNIVERSAL_TERMS = ('${CLAUDE_SKILL_DIR}', 'sessions.py', '/sessions', '~/.claude', '$HOME/.claude', '.claude/skills',
                   'sinter.py', 'coordinator', 'lean-worker', 'handoff.md')
UNIVERSAL_BANS = re.compile('|'.join([*(re.escape(term) for term in UNIVERSAL_TERMS), r'\bj<id>', r'\bp<id>',
                                      r'\bj\d+\b']))
# Claude Code words: no such tool, path or command in claude.ai. Banned in `## In chat` parts and chat-only files.
CHAT_TERMS = ('.claude/', 'CLAUDE.md', 'Skill tool', 'Agent tool', 'subagent', 'Bash', 'WebFetch', 'TodoWrite',
              'testing.py', 'tests.json', '/compact')
CHAT_BANS = re.compile('|'.join(re.escape(term) for term in CHAT_TERMS))
SURFACE_LINE = ('Which part applies: **In Claude Code** when the working folder is a git clone and Bash and Edit tools '
                'are at hand (the environment sets `CLAUDECODE`); **In chat** (claude.ai) when files arrive as uploads '
                'and leave through the outputs folder.')
IN_CHAT = '## In chat'
IN_CLAUDE_CODE = '## In Claude Code'
BOTH_SURFACES = '## Both surfaces'  # heading for a generated skill's opening shared body text
SURFACES = ('chat', 'both')  # a chat copy's `surface`: chat-only (chat bans on every line) or read on both
STUB_START = re.compile(r'(?i)[-*\s]*stub(\.|$)')  # a line opening with Stub = a part not written yet: never ships
SKILL_LIMIT = 30  # skills in the pack
DESCRIPTION_SUM_LIMIT = 4800  # chars: docs/evidence/j51/listing-budget.md (60% of the 8,000 fallback; 40% left a guess)
INTERPRETERS = ('bash', 'python', 'python3', 'node')  # an upload drops exec bits: a packed script runs through one
STRIPPED_KEYS = ('license', 'metadata', 'tools')  # source frontmatter keys dropped: LICENSE.txt and NOTICE.txt say it
SKILL_FOLDER = '<skill folder>/'  # how a chat skill names its own root: claude.ai substitutes no variable
PLACEHOLDER = re.compile(r'[<>*{}$]|://')
PATH_TAIL = re.compile(r'[^/.]\.(md|py|json|sh|cjs|js)$')  # a bare `.js` names no file
SCRIPT_PATH = re.compile(r'(^|/)scripts/[A-Za-z0-9_-]+$')  # an extensionless script a skill names
SCRIPT_FILE = re.compile(r'\.(py|sh|cjs|js)$|(^|/)scripts/[^/]+$')  # a packed file run through an interpreter
GENERATORS = ('frontmatter', 'stacks-index')
LINK = re.compile(r'\]\(([^)\s]+)\)')
SPAN = re.compile(r'`([^`\n]+)`')
SHELL_SEPARATOR = re.compile(r'&&|\|\||;|\|')  # each segment is its own command for the script-call check
ENV_ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=')  # `FOO=1 python t.py`: the command starts after it
THE_SKILL = re.compile(r'\b[Tt]he `?([a-z0-9][a-z0-9-]*)`? skill\b')
SLASH = re.compile(r'(?<![\w./:~<>-])/([a-z][a-z0-9-]*)(?![\w/-])(?!\.\w)')
PLUGIN_SKILL = re.compile(r'^([a-z0-9-]+):([a-z0-9-]+)$')
NOT_A_SKILL = {'same', 'other', 'own', 'new', 'next', 'one', 'first', 'last', 'this', 'that', 'chat', 'right'}
YAML_INDICATOR = tuple('-?:,[]{}#&*!|>\'"%@`')
YAML_BLANKS = (' ', chr(9))  # space, tab: either makes `:` a key mark and `#` a comment
YAML_TYPED = re.compile(r'(?i)(true|false|yes|no|on|off|y|n|null|~|[-+]?\.?\d[\d_.e+-]*)')  # read as no string
ARGV_CHUNK_CHARS = 8000  # Windows caps a command line at 32,767 chars

Reader = Callable[[list[str]], dict[str, bytes]]  # path prefixes (a folder or a file) -> {repo path: bytes}
Lister = Callable[[list[str]], list[str]]  # path prefixes -> repo paths: the source folders a skill is packed from


def _chunks(prefixes: list[str]) -> list[list[str]]:
    chunks, size = [[]], 0
    for prefix in prefixes:
        if chunks[-1] and size + len(prefix) > ARGV_CHUNK_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(prefix)
        size += len(prefix)
    return [chunk for chunk in chunks if chunk]


def head_reader(sinter: Path, commit: str) -> Reader:
    """Every file at `commit` under the prefixes; an absent one is simply missing. export-ignore applies, as in
    pack. The archive takes the confirmed prefixes, never each file, a chunk at a time."""
    def read(prefixes: list[str]) -> dict[str, bytes]:
        found = {}
        for chunk in _chunks(prefixes):
            listed = pack._git(sinter, '--literal-pathspecs', 'ls-tree', '-r', '-z', '--name-only', commit, '--', *chunk)
            if listed.returncode != 0:
                raise Refusal(f'git ls-tree failed in {posix(sinter)}: {listed.stderr.strip()}')
            names = [name for name in listed.stdout.split('\0') if name]
            confirmed = [prefix for prefix in chunk if any(name == prefix or name.startswith(prefix + '/')
                                                           for name in names)]
            if not confirmed:
                continue
            with tempfile.TemporaryDirectory() as folder:
                part = Path(folder) / 'chat.zip'
                done = pack._git(sinter, '--literal-pathspecs', 'archive', '--format=zip', '-o', str(part), commit,
                                 '--', *confirmed)
                if done.returncode != 0:
                    raise Refusal(f'git archive failed: {done.stderr.strip()}')
                with zipfile.ZipFile(part) as archive:
                    found.update({name: archive.read(name) for name in archive.namelist() if not name.endswith('/')})
        return found
    return read


def tree_reader(sinter: Path) -> Reader:
    """The working tree as the next commit would hold it: tracked and untracked files not gitignored, a deleted one
    absent, export-ignore applied. Tests read this, so a run records its verdict for the content it saw."""
    def read(prefixes: list[str]) -> dict[str, bytes]:
        names = set()
        for chunk in _chunks(prefixes):
            listed = pack._git(sinter, '--literal-pathspecs', 'ls-files', '-z', '--cached', '--others',
                               '--exclude-standard', '--', *chunk)
            if listed.returncode != 0:
                raise Refusal(f'git ls-files failed in {posix(sinter)}: {listed.stderr.strip()}')
            names |= {name for name in listed.stdout.split('\0') if name and not _junk(name)}
        present = sorted(name for name in names if (sinter / name).is_file())
        return {name: (sinter / name).read_bytes() for name in pack._shipped(sinter, present)}
    return read


def tree_lister(sinter: Path) -> Lister:
    """Paths of the working tree as the next commit would hold them (tracked and untracked, not gitignored)."""
    def listing(prefixes: list[str]) -> list[str]:
        names = set()
        for chunk in _chunks(prefixes):
            listed = pack._git(sinter, '--literal-pathspecs', 'ls-files', '-z', '--cached', '--others',
                               '--exclude-standard', '--', *chunk)
            if listed.returncode != 0:
                raise Refusal(f'git ls-files failed in {posix(sinter)}: {listed.stderr.strip()}')
            names |= {name for name in listed.stdout.split('\0') if name and not _junk(name)}
        return sorted(name for name in names if (sinter / name).is_file())
    return listing


def head_lister(sinter: Path, commit: str) -> Lister:
    """Paths at `commit`."""
    def listing(prefixes: list[str]) -> list[str]:
        names = set()
        for chunk in _chunks(prefixes):
            listed = pack._git(sinter, '--literal-pathspecs', 'ls-tree', '-r', '-z', '--name-only', commit, '--', *chunk)
            if listed.returncode != 0:
                raise Refusal(f'git ls-tree failed in {posix(sinter)}: {listed.stderr.strip()}')
            names |= {name for name in listed.stdout.split('\0') if name and not _junk(name)}
        return sorted(names)
    return listing


def _is_glob(path: str) -> bool:
    return any(mark in path for mark in '*?[')


def _junk(path: str) -> bool:
    return '__pycache__' in path.split('/') or path.endswith('.pyc')


def _manifest(chat: dict[str, bytes]) -> dict:
    if MANIFEST not in chat:
        raise Refusal(f'No {MANIFEST}.')
    try:
        manifest = json.loads(chat[MANIFEST].decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as error:
        raise Refusal(f'{MANIFEST} is not JSON: {error}') from error
    skills = manifest.get('skills')
    if not isinstance(skills, dict) or not skills:
        raise Refusal(f'{MANIFEST}: no skills.')
    origins = manifest.get('origins', {})
    if not isinstance(origins, dict):
        raise Refusal(f'{MANIFEST}: origins is not an object.')
    for key, origin in origins.items():
        _check_origin(key, origin)
    for name, skill in skills.items():
        if not isinstance(skill, dict):
            raise Refusal(f'{MANIFEST}: skill {name} is not an object.')
        if not isinstance(skill.get('files', []), list):
            raise Refusal(f'{MANIFEST}: skill {name}: files is not a list.')
        for number, entry in enumerate(skill.get('files', []), 1):
            if not isinstance(entry, dict):
                raise Refusal(f'{MANIFEST}: skill {name}, entry {number} is not an object.')
        _check_skill(name, skill, manifest)
        for entry in skill['files'] if 'files' in skill else []:
            _check_entry(name, skill, entry)
    instructions = manifest.get('instructions', {})
    if not isinstance(instructions, dict) or not isinstance(instructions.get('pins', {}), dict):
        raise Refusal(f'{MANIFEST}: instructions gives pins: each rule {CHAT}/INSTRUCTIONS.md copies, by sha256.')
    dropped = manifest.get('dropped', {})
    if not isinstance(dropped, dict):
        raise Refusal(f'{MANIFEST}: dropped is not an object.')
    for name, entry in dropped.items():
        if not isinstance(entry, dict) or not entry.get('why'):
            raise Refusal(f'{MANIFEST}: dropped {name} says why.')
        if name in skills:
            raise Refusal(f'{MANIFEST}: dropped {name} is also packed.')
        if 'for' in entry and entry['for'] not in skills:
            raise Refusal(f"{MANIFEST}: dropped {name}: for {entry['for']} is not packed.")
    for where, files in [('top', manifest.get('project_files', {})),
                         *((name, skill.get('project_files', {})) for name, skill in skills.items())]:
        if not isinstance(files, dict) or not all(isinstance(why, str) and why for why in files.values()):
            raise Refusal(f'{MANIFEST}: project_files ({where}) maps each file name to why it is the reader\'s own.')
    return manifest


def _check_origin(key: str, origin) -> None:
    where = f'{MANIFEST}: origin {key}'
    if not isinstance(origin, dict):
        raise Refusal(f'{where} is not an object.')
    if not (origin.get('url') or (origin.get('plugin') and origin.get('version'))):
        raise Refusal(f'{where}: gives url and commit, or plugin and version (a url alone claims no upstream commit).')
    if origin.get('url') and not origin.get('commit'):
        raise Refusal(f"{where}: url without commit: a url origin names its upstream commit (a skill that is not "
                      'that commit says based_on).')
    if not origin.get('licence'):
        raise Refusal(f'{where}: no licence.')
    if not origin.get('licence_file'):
        raise Refusal(f'{where}: no licence_file (its bytes become LICENSE.txt).')
    if not isinstance(origin.get('local_changes', []), list):
        raise Refusal(f'{where}: local_changes is not a list.')


def skill_source(skill: dict) -> str | None:
    """The repo path SKILL.md is made from: variant_of when it is a SKILL.md, else the frontmatter generator's source."""
    if str(skill.get('variant_of', '')).endswith('/SKILL.md'):
        return skill['variant_of']
    for entry in skill.get('files', []):
        if entry.get('action') == 'generate' and entry.get('generator') == 'frontmatter' and entry.get('source'):
            return entry['source']
    return None


def _check_skill(name: str, skill: dict, manifest: dict) -> None:
    where = f'{MANIFEST}: skill {name}'
    fields = skill.get('frontmatter')
    if not isinstance(fields, dict):
        raise Refusal(f'{where}: no frontmatter (name and description).')
    if set(fields) != {'name', 'description'} or not all(isinstance(value, str) for value in fields.values()):
        raise Refusal(f'{where}: frontmatter gives exactly name and description.')
    if fields['name'] != name:
        raise Refusal(f"{where}: frontmatter name {fields['name']} is not the skill's name.")
    if skill.get('stub'):
        raise Refusal(f'{where} is a stub: write its parts, then drop the stub key.')
    variant, surfaces = skill.get('variant'), skill.get('surfaces')
    if variant and surfaces is not None:
        raise Refusal(f'{where}: a variant or surfaces, not both.')
    if not variant and surfaces is None:
        raise Refusal(f"{where}: neither a variant nor surfaces: one gives SKILL.md's body.")
    if variant and skill.get('variant_of') not in skill.get('pins', {}):
        raise Refusal(f'{where}: a variant names the SKILL.md it rewrites (variant_of) and pins it.')
    if surfaces is not None:
        if not isinstance(surfaces, dict) or set(surfaces) != {'chat', 'claude_code'} or not all(
                isinstance(text, str) and text.strip() for text in surfaces.values()):
            raise Refusal(f'{where}: surfaces gives the chat and claude_code texts.')
        if not any(entry.get('action') == 'generate' and entry.get('generator') == 'frontmatter'
                   and entry.get('path') == 'SKILL.md' for entry in skill.get('files', [])):
            raise Refusal(f'{where}: surfaces go with a frontmatter generator entry writing SKILL.md.')
    needs = skill.get('needs', [])
    if not isinstance(needs, list):
        raise Refusal(f'{where}: needs is not a list.')
    for need in needs:
        if need == name:
            raise Refusal(f'{where} needs itself.')
        if need not in manifest['skills']:
            raise Refusal(f'{where} needs {need}, which is not packed.')
    origin = skill.get('origin')
    if origin is not None and origin not in manifest.get('origins', {}):
        raise Refusal(f'{where}: origin {origin} is not in origins.')
    if 'based_on' in skill:
        if not isinstance(skill['based_on'], str) or not skill['based_on'].strip():
            raise Refusal(f'{where}: based_on names what the skill is based on (text).')
        if origin is None:
            raise Refusal(f'{where}: based_on goes with an origin (its licence and url).')
    source = skill_source(skill)
    if source and source.startswith('third-party/'):
        if origin is None:
            raise Refusal(f'{where}: its SKILL.md source {source} is third-party: it names its origin (origins).')
        if variant and not skill.get('changes'):
            raise Refusal(f'{where}: a third-party variant lists its changes (NOTICE lines).')
    if not isinstance(skill.get('changes', []), list):
        raise Refusal(f'{where}: changes is not a list.')


def _check_entry(name: str, skill: dict, entry: dict) -> None:
    action, source, path = entry.get('action'), entry.get('source'), entry.get('path', '')
    where = f"{MANIFEST}: skill {name}, {path or source}"
    glob = bool(source) and _is_glob(source)
    if action not in ACTIONS:
        raise Refusal(f'{where}: action {action!r} is none of {", ".join(ACTIONS)}.')
    if action == 'generate' and entry.get('generator') not in GENERATORS:
        raise Refusal(f"{where}: generator {entry.get('generator')} is none of {', '.join(GENERATORS)}.")
    if action in ('chat', 'drop') and not entry.get('why'):
        raise Refusal(f'{where}: a {action} entry says why.')
    if action in ('copy', 'chat', 'drop') and not source:
        raise Refusal(f'{where}: no source.')
    if action == 'generate' and entry.get('generator') == 'frontmatter':
        if not source:
            raise Refusal(f'{where}: the frontmatter generator reads a source.')
        if path != 'SKILL.md':
            raise Refusal(f'{where}: the frontmatter generator writes SKILL.md.')
        if source not in skill.get('pins', {}):
            raise Refusal(f'{where}: the frontmatter generator pins its source (description and parts are written '
                          'against it).')
    if glob and (action != 'copy' or _is_glob(posixpath.dirname(source))):
        raise Refusal(f'{where}: a glob only for copy, in its last part.')
    if action == 'chat' and source not in skill.get('pins', {}):
        raise Refusal(f'{where}: a chat copy pins its source.')
    if action == 'chat' and 'surface' not in entry:
        raise Refusal(f"{where}: a chat copy says its surface: 'chat' or 'both'.")
    if 'surface' in entry and entry['surface'] not in SURFACES:
        raise Refusal(f"{where}: surface is 'chat' (a chat-only file) or 'both' (read on both surfaces).")
    if glob and 'surface' in entry:
        raise Refusal(f'{where}: surface on a glob: chat_only_paths reads one path per entry.')
    if 'replace' in entry:
        if glob or not (action == 'copy' or (action == 'generate' and entry.get('generator') == 'frontmatter')):
            raise Refusal(f'{where}: a replace edit is for one file: a single-file copy or the frontmatter generator.')
        if source not in skill.get('pins', {}):
            raise Refusal(f'{where}: a replace edit pins its source.')
        if not entry.get('why'):
            raise Refusal(f'{where}: a replace edit says why.')
        edits = entry['replace']
        if not isinstance(edits, list) or not edits or not all(
                isinstance(edit, dict) and isinstance(edit.get('old'), str) and edit['old']
                and isinstance(edit.get('new'), str) and isinstance(edit.get('count', 1), int)
                and edit.get('count', 1) >= 1 for edit in edits):
            raise Refusal(f'{where}: each replace edit gives old (not empty), new and a count of 1 or more.')
    if action == 'drop':
        return
    if glob and path and not path.endswith('/'):
        raise Refusal(f'{where}: a glob copies into a folder: its path is empty or ends with /.')
    if not path and not glob:
        raise Refusal(f'{where}: no path.')
    parts = (path[:-1] if glob and path else path).split('/')
    if path and ('\\' in path or path.startswith('/') or any(part in ('', '.', '..') for part in parts)):
        raise Refusal(f'{where}: bad path {path!r}: relative to the skill root, forward slashes, no `..`.')


def _licence_files(manifest: dict) -> set[str]:
    return {origin['licence_file'] for origin in manifest.get('origins', {}).values()}


def _wanted(manifest: dict) -> list[str]:
    """The prefixes to read: each source, a glob's folder, each pin, each origin's licence file."""
    wanted = _licence_files(manifest) | set(_instruction_pins(manifest))
    for skill in manifest['skills'].values():
        wanted |= set(skill.get('pins', {}))
        for entry in skill.get('files', []):
            source = entry.get('source')
            if source:
                wanted.add(posixpath.dirname(source) if _is_glob(source) else source)
    return sorted(wanted)


def _instruction_pins(manifest: dict) -> dict[str, str]:
    """{rule: sha256} for each rule INSTRUCTIONS.md copies by hand: a rule edit refuses until the copy is re-read."""
    return manifest.get('instructions', {}).get('pins', {})


def _source_hit(source: str | None, path: str) -> bool:
    """Whether an entry's source (a file, or a glob in its last part) takes `path`."""
    return bool(source) and (path == source or (_is_glob(source) and fnmatch.fnmatchcase(path, source)
                                                and '/' not in path[len(posixpath.dirname(source)) + 1:]))


def source_matches(path: str, manifest: dict) -> bool:
    """Whether a repo path is one the manifest reads: dirty-check scope."""
    if path in _licence_files(manifest) or path in _instruction_pins(manifest):
        return True
    for skill in manifest['skills'].values():
        if path in skill.get('pins', {}):
            return True
        if any(_source_hit(entry.get('source'), path) for entry in skill.get('files', [])):
            return True
    return False


def _matches(source: str, sources: dict[str, bytes]) -> list[str]:
    if not _is_glob(source):
        return [source] if source in sources else []
    folder = posixpath.dirname(source)
    return sorted(path for path in sources if posixpath.dirname(path) == folder
                  and fnmatch.fnmatchcase(path, source) and not _junk(path))


def _pin_problems(name: str, skill: dict, sources: dict[str, bytes]) -> list[str]:
    problems = []
    chat_copies = {entry['source']: f"chat/skills/{name}/{entry['path']}" for entry in skill.get('files', [])
                   if entry.get('action') == 'chat'}
    for entry in skill.get('files', []):  # a replace-edited copy is rewritten in the manifest, not in chat/skills
        if entry.get('action') == 'copy' and 'replace' in entry:
            chat_copies.setdefault(entry['source'], f"{MANIFEST} skill {name}, {entry['path']} replace")
    for source, pinned in sorted(skill.get('pins', {}).items()):
        if source not in sources:
            problems.append(f'Skill {name}: missing source {source} (pinned in {MANIFEST}).')
            continue
        actual = hashlib.sha256(sources[source]).hexdigest()
        if actual != pinned:
            rewrite = chat_copies.get(source) or skill.get('variant') or f'{MANIFEST} frontmatter'
            problems.append(f'Pin mismatch: {rewrite} rewrites {source}, which changed since: re-read it, update '
                            f'{rewrite}, re-pin it in {MANIFEST} (sha256 now {actual}).')
    return problems


def _instruction_pin_problems(manifest: dict, sources: dict[str, bytes]) -> list[str]:
    copy = f'{CHAT}/INSTRUCTIONS.md'
    problems = []
    for source, pinned in sorted(_instruction_pins(manifest).items()):
        if source not in sources:
            problems.append(f'{copy}: missing source {source} (pinned in {MANIFEST} instructions).')
            continue
        actual = hashlib.sha256(sources[source]).hexdigest()
        if actual != pinned:
            problems.append(f'Pin mismatch: {copy} rewrites {source}, which changed since: re-read it, update {copy}, '
                            f're-pin it in {MANIFEST} instructions (sha256 now {actual}).')
    return problems


def _check_pins(manifest: dict, sources: dict[str, bytes]) -> None:
    """Every stale or missing pin in one refusal: a rule two copies pin (INSTRUCTIONS.md, working-habits) names both."""
    problems = _instruction_pin_problems(manifest, sources)
    for name, skill in sorted(manifest['skills'].items()):
        problems += _pin_problems(name, skill, sources)
    if problems:
        raise Refusal('\n'.join(problems))


def _split_front(text: str) -> tuple[str, str] | None:
    if not text.startswith('---\n'):
        return None
    head, mark, body = text[4:].partition('\n---\n')
    return (head, body) if mark else None


def frontmatter(text: str, strict: bool = True) -> dict[str, str] | None:
    """Flat `key: value` lines between `---` fences, a quoted value unquoted; None when not that shape. strict: each
    value a YAML plain or quoted scalar (a SKILL.md, read by claude.ai); else the catalogue's own `key: rest of line`."""
    split = _split_front(text)
    if split is None:
        return None
    fields = {}
    for line in split[0].splitlines():
        key, colon, value = line.partition(':')
        if not colon or not key or key != key.strip() or line.startswith((' ', '\t')):
            return None
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            try:
                value = json.loads(value) if value[0] == '"' else _single_quoted(value, strict)
            except ValueError:
                return None
        elif strict and value and not _plain(value):
            return None  # not a YAML plain string: a strict reader would misread it
        fields[key.strip()] = value
    return fields


def _single_quoted(value: str, strict: bool) -> str:
    """A YAML single-quoted scalar: `''` is one quote. strict: a lone `'` inside ends it early -> ValueError."""
    inner = value[1:-1]
    if strict and "'" in inner.replace("''", ''):
        raise ValueError('a lone quote inside a single-quoted value')
    return inner.replace("''", "'")


def _plain(value: str) -> bool:
    """Whether YAML reads the bare text as this string: no indicator first, no `: `, ` #` or closing `:` (a tab
    counts as the space), and no boolean, null or number."""
    return (bool(value) and not value.startswith(YAML_INDICATOR) and not value.endswith(':')
            and not any(':' + blank in value or blank + '#' in value for blank in YAML_BLANKS)
            and not YAML_TYPED.fullmatch(value))


def _yaml_value(value: str) -> str:
    return value if _plain(value) else json.dumps(value, ensure_ascii=False)


def _check_source_keys(name: str, path: str, text: str) -> None:
    """A source SKILL.md's own frontmatter: STRIPPED_KEYS go silently; a user-only skill or an unknown key refuses."""
    split = _split_front(text)
    if split is None:
        return
    for line in split[0].splitlines():
        if not line or line.startswith((' ', '\t', '-', '#')):
            continue  # a value's continuation, a list item, a comment
        key = line.partition(':')[0].strip()
        if key in ('name', 'description', *STRIPPED_KEYS):
            continue
        if key == 'disable-model-invocation':
            raise Refusal(f'Skill {name}: {path} sets disable-model-invocation: a user-only skill: dropped by I8 '
                          '(claude.ai refuses the key).')
        raise Refusal(f'Skill {name}: {path} frontmatter key {key}: the pack writes name and description only and '
                      f'drops only {", ".join(STRIPPED_KEYS)}.')


def _replaced(name: str, path: str, text: str, edits: list[dict]) -> str:
    """Each edit in turn: its old text found exactly `count` times in the text as it stands."""
    for edit in edits:
        count, found = edit.get('count', 1), text.count(edit['old'])
        if found != count:
            raise Refusal(f"Skill {name}: {path}: replace {edit['old'][:40]!r} found {found} times, not {count}: "
                          'the source changed, re-read it and fix the edit.')
        text = text.replace(edit['old'], edit['new'])
    return text


def _decoded(name: str, path: str, data: bytes) -> str:
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError as error:
        raise Refusal(f'Skill {name}: {path} is not UTF-8 text: {error}') from error


def _skill_md(skill: dict, body: str) -> bytes:
    """Frontmatter from the manifest; after the `# ` title (else first) the surface line, and for `surfaces` the two
    parts; then the rest of the body. Body text opening before its first `##` goes under `## Both surfaces`, else it
    would read as part of `## In Claude Code`."""
    fields = skill['frontmatter']
    head = '---\n' + ''.join(f'{key}: {_yaml_value(fields[key])}\n' for key in ('name', 'description')) + '---\n'
    block = SURFACE_LINE
    surfaces = skill.get('surfaces')
    if surfaces:
        block += (f"\n\n{IN_CHAT}\n\n{surfaces['chat'].strip(chr(10))}\n\n{IN_CLAUDE_CODE}\n\n"
                  f"{surfaces['claude_code'].strip(chr(10))}")
    stripped = body.lstrip('\n')
    titled = stripped.startswith('# ')
    title, rest = (stripped.partition('\n')[0], stripped.partition('\n')[2].lstrip('\n')) if titled else ('', stripped)
    if surfaces and rest.strip() and not rest.lstrip().startswith('## '):
        block += f'\n\n{BOTH_SURFACES}'
    if titled:
        text = f'{head}{title}\n\n{block}\n' + (f'\n{rest}' if rest else '')
    else:
        text = f'{head}{block}\n\n{stripped}'
    return text.encode('utf-8')


def _generate_skill_md(name: str, skill: dict, entry: dict, sources: dict[str, bytes]) -> bytes:
    text = _decoded(name, entry['source'], sources[entry['source']])
    split = _split_front(text)
    if split is None:
        raise Refusal(f"Skill {name}: {entry['source']} has no frontmatter to replace.")
    _check_source_keys(name, entry['source'], text)
    body = _replaced(name, entry['path'], split[1], entry['replace']) if 'replace' in entry else split[1]
    return _skill_md(skill, body)


def _notice(name: str, skill: dict, origin: dict) -> bytes:
    """Where the skill came from, its licence, and every way the packed copy differs (Apache-2.0 4(b))."""
    if origin.get('plugin'):
        text = f"{name}\n\nOrigin: plugin {origin['plugin']}\nVersion: {origin['version']}\n"
    else:
        text = f"{name}\n\nOrigin: {origin['url']}\n" + (
            f"Based on {skill['based_on']}; no upstream commit claimed.\n" if skill.get('based_on')
            else f"Upstream commit: {origin['commit']}\n")
    text += (f"Licence: {origin['licence']}, LICENSE.txt beside this file.\nChanged for claude.ai:\n"
             '- SKILL.md: frontmatter shortened (name and description only); a note on which part applies in chat '
             'and in Claude Code added' + ('; rewritten for claude.ai.\n' if skill.get('variant') else '.\n'))
    entries = skill.get('files', [])
    for entry in entries:
        action, generator = entry['action'], entry.get('generator')
        if action == 'chat' or 'replace' in entry or (action == 'generate' and generator != 'frontmatter'):
            text += f"- {entry['path']}: {entry.get('why') or 'generated for the pack'}\n"
    folder = posixpath.dirname(skill_source(skill) or '') + '/'
    for entry in entries:
        if entry['action'] == 'drop':
            source = entry['source']
            text += f"- {source[len(folder):] if source.startswith(folder) else source}: not shipped: {entry['why']}\n"
    text += ''.join(f'- {change}\n' for change in skill.get('changes', []))
    if origin.get('local_changes'):
        text += "Sinter's copy also differs from upstream:\n" + ''.join(
            f'- {change}\n' for change in origin['local_changes'])
    return text.encode('utf-8')


def _generate_stacks_index(name: str, files: dict[str, bytes], prefix: str) -> bytes:
    """The packed entries only, in the source INDEX.md's line format (skills/stacks/tests/test_stacks.py)."""
    rows = {realm: [] for realm in REALMS}
    for path in sorted(files):
        folder, _, file = path[len(prefix):].partition('/')
        if not path.startswith(prefix) or folder not in ('stacks', 'pieces') or '/' in file or not file.endswith('.md'):
            continue
        fields = frontmatter(files[path].decode('utf-8'), strict=False) or {}
        if fields.get('realm') not in rows or not all(fields.get(key) for key in ('name', 'kind', 'status', 'description')):
            raise Refusal(f'Skill {name}: {path} lacks the stacks frontmatter INDEX.md is built from.')
        rows[fields['realm']].append((folder != 'stacks', fields['name'],
                                      f"- [{fields['name']}]({folder}/{file}) {fields['kind']}, {fields['status']}: "
                                      f"{fields['description']}"))
    text = '# Stacks index\n'
    for realm in REALMS:
        if rows[realm]:
            text += f'\n## {realm}\n\n' + ''.join(f'{row[2]}\n' for row in sorted(rows[realm]))
    return text.encode('utf-8')


def contents(read: Reader, version: str) -> dict[str, bytes]:
    """{path: bytes}: `.claude-plugin/plugin.json`, `skills/<name>/...` for each skill, and TOP_FILES."""
    chat = {path: data for path, data in read([CHAT]).items() if not _junk(path)}
    manifest = _manifest(chat)
    wanted = _wanted(manifest)
    sources = {path: data for path, data in (read(wanted) if wanted else {}).items() if not _junk(path)}
    files = {}
    try:
        plugin = json.loads(chat[PLUGIN].decode('utf-8'))
    except (KeyError, UnicodeDecodeError, ValueError) as error:
        raise Refusal(f'{PLUGIN} is missing or not JSON: {error}') from error
    if not isinstance(plugin, dict):
        raise Refusal(f'{PLUGIN} is not an object.')
    if not isinstance(plugin.get('name'), str) or not plugin['name']:
        raise Refusal(f'{PLUGIN} has no name.')
    plugin['version'] = version
    files['.claude-plugin/plugin.json'] = (json.dumps(plugin, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    for top in TOP_FILES:
        if f'{CHAT}/{top}' not in chat:
            raise Refusal(f'No {CHAT}/{top}.')
        files[top] = chat[f'{CHAT}/{top}']
    _check_pins(manifest, sources)
    for name, skill in sorted(manifest['skills'].items()):
        prefix = f'skills/{name}/'

        def put(path: str, data: bytes) -> None:
            if path in files:
                raise Refusal(f'{MANIFEST}: skill {name}: two entries write {path}.')
            files[path] = data
        variant = skill.get('variant')
        if variant:
            if variant not in chat:
                raise Refusal(f'Skill {name}: no variant {variant}.')
            body = _decoded(name, variant, chat[variant])
            if body.startswith('---'):
                raise Refusal(f'Skill {name}: {variant} starts with frontmatter: a variant is the body only (the '
                              f'manifest gives name and description).')
            if skill['variant_of'].endswith('/SKILL.md') and skill['variant_of'] in sources:  # a rule's paths: stays
                _check_source_keys(name, skill['variant_of'], _decoded(name, skill['variant_of'],
                                                                       sources[skill['variant_of']]))
            put(prefix + 'SKILL.md', _skill_md(skill, body))
        later = []
        for entry in skill.get('files', []):
            action, source = entry['action'], entry.get('source')
            if source and not _matches(source, sources):
                raise Refusal(f'Skill {name}: missing source {source}'
                              f'{" (a glob matching no file)" if _is_glob(source) else ""}.')
            if action == 'copy':
                for path in _matches(source, sources):
                    target = entry.get('path', '') + posixpath.basename(path) if _is_glob(source) else entry['path']
                    data = sources[path]
                    if 'replace' in entry:
                        data = _replaced(name, target, _decoded(name, path, data), entry['replace']).encode('utf-8')
                    put(prefix + target, data)
            elif action == 'chat':
                copy = f"{CHAT}/skills/{name}/{entry['path']}"
                if copy not in chat:
                    raise Refusal(f'Skill {name}: no chat copy {copy}.')
                put(prefix + entry['path'], chat[copy])
            elif action == 'generate':
                later.append(entry)
        for entry in later:  # after the copies: an index reads them
            generator = entry.get('generator')
            if generator == 'frontmatter':
                put(prefix + entry['path'], _generate_skill_md(name, skill, entry, sources))
            elif generator == 'stacks-index':
                put(prefix + entry['path'], _generate_stacks_index(name, files, prefix))
            else:
                raise Refusal(f'{MANIFEST}: skill {name}, {entry["path"]}: no generator {generator!r}.')
        if skill.get('origin'):  # last: an entry writing either file is a second writer
            origin = manifest['origins'][skill['origin']]
            if origin['licence_file'] not in sources:
                raise Refusal(f"Skill {name}: missing licence_file {origin['licence_file']} (origin "
                              f"{skill['origin']}).")
            put(prefix + 'LICENSE.txt', sources[origin['licence_file']])
            put(prefix + 'NOTICE.txt', _notice(name, skill, origin))
    return files


def skills_of(files: dict[str, bytes]) -> dict[str, dict[str, bytes]]:
    """{skill name: {path inside the skill: bytes}}."""
    found: dict[str, dict[str, bytes]] = {}
    for path, data in files.items():
        if path.startswith('skills/'):
            name, _, inner = path[len('skills/'):].partition('/')
            found.setdefault(name, {})[inner] = data
    return found


def _text(data: bytes) -> str | None:
    if b'\0' in data:
        return None
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


def frontmatter_problems(files: dict[str, bytes]) -> list[str]:
    problems = []
    for name, inner in sorted(skills_of(files).items()):
        where = f'skills/{name}/SKILL.md'
        raw = inner.get('SKILL.md')
        if raw is None:
            problems.append(f'{where}: missing')
            continue
        if raw.startswith(b'\xef\xbb\xbf'):
            problems.append(f'{where}: starts with a BOM')
        text = _text(raw)
        fields = frontmatter(text) if text is not None else None
        if fields is None:
            problems.append(f'{where}: not UTF-8 starting `---` with flat plain or quoted `key: value` lines')
            continue
        if set(fields) != {'name', 'description'}:
            problems.append(f'{where}: fields {sorted(fields)}, not exactly name and description')
        skill_name, description = fields.get('name', ''), fields.get('description', '')
        if skill_name != name or not NAME.match(skill_name) or len(skill_name) > NAME_LIMIT:
            problems.append(f'{where}: name {skill_name!r} is not the folder name in lowercase-hyphen form')
        if 'anthropic' in skill_name or 'claude' in skill_name:
            problems.append(f'{where}: name {skill_name!r} holds a reserved word')
        if not description or len(description) > DESCRIPTION_LIMIT:
            problems.append(f'{where}: description {len(description)} chars, not 1-{DESCRIPTION_LIMIT}')
        if any(mark in value for value in fields.values() for mark in '<>'):
            problems.append(f'{where}: `<` or `>` in a frontmatter value')
    return problems


def _allowed(allow: list[dict], used: set, path: str, term: str) -> bool:
    for index, entry in enumerate(allow):
        if entry.get('file') == path and entry.get('term') == term:
            used.add(index)
            return True
    return False


def chat_lines(text: str) -> set[int]:
    """Line numbers of each `## In chat` part: its heading to the next `#` or `##` heading outside a fence."""
    lines, inside, fenced = set(), False, False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith('```'):
            fenced = not fenced
        elif not fenced:
            if line == IN_CHAT:
                inside = True
            elif line.startswith(('# ', '## ')):
                inside = False
        if inside:
            lines.add(number)
    return lines


def chat_only_paths(manifest: dict) -> set[str]:
    """Packed paths read in chat only: INSTRUCTIONS.md and each `surface: "chat"` entry."""
    return {'INSTRUCTIONS.md'} | {f"skills/{name}/{entry['path']}" for name, skill in manifest['skills'].items()
                                  for entry in skill.get('files', []) if entry.get('surface') == 'chat'
                                  and entry.get('path')}


def needs_of(manifest: dict) -> dict[str, list[str]]:
    return {name: list(skill.get('needs', [])) for name, skill in manifest['skills'].items()}


def project_files_of(manifest: dict) -> dict[str, set[str]]:
    """Per skill, the file names that are the reader's own (repo or output files): never a broken link."""
    every = set(manifest.get('project_files', {}))
    return {name: every | set(skill.get('project_files', {})) for name, skill in manifest['skills'].items()}


def ban_hits(files: dict[str, bytes], allow: list[dict], used: set | None = None,
             chat_only: frozenset | set = frozenset()) -> list[str]:
    """`path:line: term` for each ban the allow list does not excuse: universal terms on every line of every text file
    (HOW-TO.md aside), chat terms on the `## In chat` lines of a .md and every line of a chat-only file."""
    used = set() if used is None else used
    hits = []
    for path in sorted(files):
        text = _text(files[path])
        if text is None or path == 'HOW-TO.md':  # for people: it may name Claude Code's own settings
            continue
        chat = None if path in chat_only else (chat_lines(text) if path.endswith('.md') else set())
        for number, line in enumerate(text.splitlines(), 1):
            found = UNIVERSAL_BANS.findall(line)
            if chat is None or number in chat:
                found += CHAT_BANS.findall(line)
            for term in found:
                if not _allowed(allow, used, path, term):
                    hits.append(f'{path}:{number}: {term}')
    return hits


def _code_parts(text: str) -> list[tuple[int, str]]:
    """(line, text) for each code span and fenced line, `<skill folder>/` cut."""
    found, fenced = [], False
    for number, line in enumerate(text.replace(SKILL_FOLDER, '').splitlines(), 1):
        if line.lstrip().startswith('```'):
            fenced = not fenced
            continue
        found += [(number, part) for part in ([line] if fenced else SPAN.findall(line))]
    return found


def _words(part: str) -> list[str]:
    return [word.strip('\'",;:()') for word in part.split()]


def _code(text: str) -> list[tuple[int, list[str]]]:
    """(line, words) for each code span and fenced line, edge punctuation stripped."""
    return [(number, _words(part)) for number, part in _code_parts(text)]


def _tokens(text: str) -> list[tuple[int, str]]:
    """(line, word) for each path-like word: in code spans, fenced lines and link targets."""
    words = [(number, word) for number, part in _code(text) for word in part]
    fenced = False
    for number, line in enumerate(text.replace(SKILL_FOLDER, '').splitlines(), 1):
        if line.lstrip().startswith('```'):
            fenced = not fenced
        elif not fenced:
            words += [(number, target.split('#', 1)[0].strip('\'",;:()')) for target in LINK.findall(line)]
    words.sort(key=lambda pair: pair[0])
    return [(number, word) for number, word in words if (PATH_TAIL.search(word) or SCRIPT_PATH.search(word))
            and not PLACEHOLDER.search(word) and not word.startswith(('/', '~')) and ':' not in word]


def _resolve(name: str, path: str, word: str, files: dict[str, bytes], needs: dict) -> str | None:
    """The packed path a word in skills/<name>/<path> names: inside the skill, or `../X/...` for X it needs.
    Second candidate the skill root, never for a `../` word: from references/, ../b/x is the skill's own b/x."""
    candidates = [posixpath.normpath(posixpath.join(posixpath.dirname(path), word))]
    if not word.startswith('../'):
        candidates.append(posixpath.normpath(word))
    for each in candidates:
        if each.startswith('../'):
            other, _, rest = each[3:].partition('/')
            if other in needs.get(name, ()) and rest and not rest.startswith('../') \
                    and f'skills/{other}/{rest}' in files:
                return f'skills/{other}/{rest}'
        elif each not in ('.', '..') and f'skills/{name}/{each}' in files:
            return f'skills/{name}/{each}'
    return None


def broken_links(files: dict[str, bytes], allow: list[dict], used: set | None = None, needs: dict | None = None,
                 project_files: dict | set | frozenset | tuple = ()) -> list[str]:
    """Each relative path a packed .md names that is not packed: its own skill's, or a needed skill's via `../X/`.
    project_files: file names the reader owns, skipped: one set for every skill, or a dict per skill name."""
    used = set() if used is None else used
    needs = needs or {}
    broken = []
    for name, inner in sorted(skills_of(files).items()):
        own = project_files.get(name, ()) if isinstance(project_files, dict) else project_files
        for path in sorted(inner):
            text = _text(inner[path]) if path.endswith('.md') else None
            if text is None:
                continue
            for number, word in _tokens(text):
                if word in own or _resolve(name, path, word, files, needs):
                    continue
                if not _allowed(allow, used, f'skills/{name}/{path}', word):
                    broken.append(f'skills/{name}/{path}:{number}: {word}')
    return broken


def bare_script_calls(files: dict[str, bytes], allow: list[dict], used: set | None = None,
                      needs: dict | None = None) -> list[str]:
    """Each code span or fenced line of 2+ words, per shell segment (`&&`, `||`, `;`, `|`): the segment's first
    packed-script word must follow one interpreter and only `-flags`, after any leading `NAME=value` words: an upload
    drops exec bits, so `scripts/go x` cannot run where `bash scripts/go x` can."""
    used = set() if used is None else used
    needs = needs or {}
    hits = []
    for name, inner in sorted(skills_of(files).items()):
        for path in sorted(inner):
            text = _text(inner[path]) if path.endswith('.md') else None
            if text is None:
                continue
            for number, part in _code_parts(text):
                if len(_words(part)) < 2:
                    continue
                for segment in SHELL_SEPARATOR.split(part):
                    words = _words(segment)
                    while words and ENV_ASSIGNMENT.match(words[0]):
                        words = words[1:]
                    for index, word in enumerate(words):
                        target = _resolve(name, path, word, files, needs) if word else None
                        if not target or not SCRIPT_FILE.search(target):
                            continue
                        before = words[:index]
                        if not (before and before[0] in INTERPRETERS
                                and all(each.startswith('-') for each in before[1:])) \
                                and not _allowed(allow, used, f'skills/{name}/{path}', word):
                            hits.append(f'skills/{name}/{path}:{number}: {word}')
                        break
    return hits


def skill_names(paths: list[str]) -> set[str]:
    """Skill folder names: `skills/<name>/...` and `third-party/<pack>/<name>/...`."""
    names = set()
    for path in paths:
        parts = path.split('/')
        if parts[0] == 'skills' and len(parts) >= 3:
            names.add(parts[1])
        elif parts[0] == 'third-party' and len(parts) >= 4:
            names.add(parts[2])
    return names


def unknown_skills(files: dict[str, bytes], manifest: dict, used: set | None = None,
                   names: set | frozenset = frozenset()) -> list[str]:
    """Each skill a packed .md names (`the x skill`, `/x`, `x:y`) that is neither packed nor in `other_skills`; and
    each name in `names` (Sinter's skill folders) not packed: a hyphenated one anywhere, a single word as a whole code
    span."""
    used = set() if used is None else used
    known = set(manifest['skills']) | set(manifest.get('other_skills', {})) | NOT_A_SKILL
    flagged = set(names) - known
    hyphenated = sorted((name for name in flagged if '-' in name), key=len, reverse=True)
    pattern = re.compile('|'.join(rf'(?<![\w-]){re.escape(name)}(?![\w-])' for name in hyphenated)) \
        if hyphenated else None
    allow = manifest.get('allow', [])
    unknown = []
    for path in sorted(files):
        text = _text(files[path]) if path.endswith('.md') else None
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            named = THE_SKILL.findall(line) + SLASH.findall(line)
            for span in SPAN.findall(line):
                pair = PLUGIN_SKILL.match(span)
                if pair and span not in known and pair.group(2) not in known:
                    named.append(span)
                elif span in flagged and '-' not in span:
                    named.append(span)
            if pattern:
                named += pattern.findall(line)
            for each in dict.fromkeys(named):
                if each not in known and not _allowed(allow, used, path, each):
                    unknown.append(f'{path}:{number}: {each}')
    return unknown


def unaccounted(manifest: dict, listed: list[str]) -> list[str]:
    """Each file in a packed skill's source folder (the dirname of its SKILL.md source) that no pin, entry
    source or licence_file accounts for: a file upstream added since, neither packed nor dropped. tests/ parts aside."""
    found = []
    origins = manifest.get('origins', {})
    for name, skill in sorted(manifest['skills'].items()):
        source = skill_source(skill)
        # stub: defence if a stub ever reaches here; _check_skill refuses a stub first
        if skill.get('stub') or not source or not source.startswith(('skills/', 'third-party/')):
            continue
        folder = posixpath.dirname(source) + '/'
        licence = origins.get(skill.get('origin'), {}).get('licence_file')
        for path in sorted(listed):
            if not path.startswith(folder) or _junk(path) or 'tests' in path[len(folder):].split('/')[:-1]:
                continue
            if path in skill.get('pins', {}) or path == licence or any(
                    _source_hit(entry.get('source'), path) for entry in skill.get('files', [])):
                continue
            found.append(f"{path}: in {name}'s source folder, neither packed nor dropped")
    return found


def _description(inner: dict[str, bytes]) -> str:
    text = _text(inner.get('SKILL.md', b''))
    return ((frontmatter(text) if text is not None else None) or {}).get('description', '')


def budget_problems(files: dict[str, bytes]) -> list[str]:
    """The listing budget: at most SKILL_LIMIT skills, descriptions at most DESCRIPTION_SUM_LIMIT chars in all."""
    skills = skills_of(files)
    found = [f'{len(skills)} skills, over {SKILL_LIMIT}'] if len(skills) > SKILL_LIMIT else []
    total = sum(len(_description(inner)) for inner in skills.values())
    if total > DESCRIPTION_SUM_LIMIT:
        found.append(f'descriptions {total} chars in all, over {DESCRIPTION_SUM_LIMIT} (the skill listing budget)')
    return found


def surface_problems(files: dict[str, bytes]) -> list[str]:
    """Each packed SKILL.md holds SURFACE_LINE, `## In chat` and `## In Claude Code` once each."""
    found = []
    for name, inner in sorted(skills_of(files).items()):
        text = _text(inner.get('SKILL.md', b'')) or ''
        lines = text.splitlines()
        for what, count in (('the surface line', text.count(SURFACE_LINE)), (IN_CHAT, lines.count(IN_CHAT)),
                            (IN_CLAUDE_CODE, lines.count(IN_CLAUDE_CODE))):
            if count != 1:
                found.append(f'skills/{name}/SKILL.md: {what} {count} times, not once')
    return found


def stub_problems(files: dict[str, bytes]) -> list[str]:
    """Each packed SKILL.md line that starts with Stub (bullet marks and case aside; "stubbed" mid-line is fine),
    stub key or not."""
    found = []
    for name, inner in sorted(skills_of(files).items()):
        lines = (_text(inner.get('SKILL.md', b'')) or '').splitlines()
        found += [f'skills/{name}/SKILL.md:{number}: a line starts with Stub: its part is not written'
                  for number, line in enumerate(lines, 1) if STUB_START.match(line)]
    return found


def needs_problems(files: dict[str, bytes], manifest: dict) -> list[str]:
    """A skill that needs another names it (`the X skill`): its zip may be installed alone."""
    found = []
    for name, skill in sorted(manifest['skills'].items()):
        named = set(THE_SKILL.findall(_text(files.get(f'skills/{name}/SKILL.md', b'')) or ''))
        found += [f'skills/{name}/SKILL.md: needs {need} but never names the {need} skill'
                  for need in skill.get('needs', []) if need not in named]
    return found


def problems(files: dict[str, bytes], manifest: dict, listed: list[str] | tuple = ()) -> list[str]:
    """Every content check the pack refuses on; an allow entry that excuses nothing is one too. listed: the paths
    under skills/ and third-party/, for the skill names and the source folders."""
    allow, used = manifest.get('allow', []), set()
    needs = needs_of(manifest)
    found = frontmatter_problems(files) + budget_problems(files) + surface_problems(files) + stub_problems(files) \
        + needs_problems(files, manifest) + ban_hits(files, allow, used, chat_only_paths(manifest)) \
        + broken_links(files, allow, used, needs, project_files_of(manifest)) \
        + bare_script_calls(files, allow, used, needs) \
        + unknown_skills(files, manifest, used, skill_names(list(listed))) + unaccounted(manifest, list(listed))
    instructions = files.get('INSTRUCTIONS.md', b'').decode('utf-8', 'replace')
    if len(instructions) > INSTRUCTIONS_LIMIT:
        found.append(f'INSTRUCTIONS.md: {len(instructions)} chars, over {INSTRUCTIONS_LIMIT}')
    found += [f"{MANIFEST}: allow {entry.get('file')} {entry.get('term')!r} excuses nothing"
              for index, entry in enumerate(allow) if index not in used]
    return found


def _zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.create_system = 3
            info.external_attr = ZIP_MODE
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, entries[name])
    return buffer.getvalue()


def zips(files: dict[str, bytes]) -> dict[str, bytes]:
    """{output path: zip bytes}: the plugin zip and one skill zip each (top folder = the skill's name)."""
    plugin = {path: data for path, data in files.items() if path.startswith(('.claude-plugin/', 'skills/'))}
    made = {PLUGIN_ZIP: _zip(plugin)}
    for name, inner in skills_of(files).items():
        made[f'skills/{name}.zip'] = _zip({f'{name}/{path}': data for path, data in inner.items()})
    return made


def _run_validate(claude: str, target: Path, cwd: Path) -> process.Ran | None:
    return process.run_bounded([claude, 'plugin', 'validate', str(target)], timeout=VALIDATE_TIMEOUT_S, cwd=cwd)


def _validate(claude: str | None, files: dict[str, bytes]) -> str:
    """Claude Code's own reader over the plugin as extracted; a failed one refuses, no verdict is `Not run`."""
    if claude is None:
        return 'Not run (no claude here): claude plugin validate'
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / 'sinter-chat'
        for path, data in files.items():
            if path.startswith(('.claude-plugin/', 'skills/')):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes(data)
        ran = _run_validate(claude, root, Path(folder))
    said = '' if ran is None else (ran.out + ran.err).strip()
    if ran is not None and ran.code == 1 and 'Validation failed' in said:
        raise Refusal(f'claude plugin validate failed on the chat plugin: {said}')
    if ran is None or ran.code != 0:
        return 'Not run (claude plugin validate gave no verdict): claude plugin validate'
    return 'validated by Claude Code'


def _replace_folder(final: Path, files: dict[str, bytes]) -> None:
    """Written beside, then renamed into place: a reader never sees half a pack; a failed swap puts the last one
    back."""
    temp = Path(tempfile.mkdtemp(prefix=f'.{final.name}-', dir=final.parent))
    old = None
    try:
        for path, data in files.items():
            (temp / path).parent.mkdir(parents=True, exist_ok=True)
            (temp / path).write_bytes(data)
        if final.exists():
            old = Path(tempfile.mkdtemp(prefix=f'.{final.name}-old-', dir=final.parent))
            old.rmdir()
            os.replace(final, old)
        try:
            os.replace(temp, final)
        except OSError:
            if old is not None:
                os.replace(old, final)
                old = None
            raise
    finally:
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)
        if old is not None and old.exists():
            shutil.rmtree(old, ignore_errors=True)


def build(sinter: Path, out_dir: Path, now: datetime, claude: str | None = None) -> list[str]:
    out_dir = Path(os.path.abspath(out_dir))
    head = pack._git(sinter, 'rev-parse', '--verify', 'HEAD')
    if head.returncode != 0 or not (sinter / '.git').exists():
        raise Refusal(f'chat-pack runs on a clone of Sinter with a commit; {posix(sinter)} is none.')
    sha = head.stdout.strip()  # once: what is archived is what the folder is named for
    read = head_reader(sinter, sha)
    manifest = _manifest(read([MANIFEST]))
    dirty = sorted(path for path in pack._changed(sinter)
                   if path == CHAT or path.startswith(CHAT + '/') or source_matches(path, manifest))
    if dirty:
        raise Refusal(f'Chat pack sources have uncommitted changes, and the pack is HEAD: commit them first '
                      f'({pack.shown_paths(dirty)}).')
    if pack._inside(out_dir, sinter):
        raise Refusal(f'The chat pack cannot go inside the Sinter folder ({posix(out_dir)}): pass --out a folder '
                      'outside it.')
    names = pack._names(sinter)  # no list (a public clone): only the private-name scan is skipped, and the output says so
    files = contents(read, f'{now.year}.{now.month}.{now.day}')
    found = problems(files, manifest, head_lister(sinter, sha)(['skills', 'third-party']))
    if found:
        raise Refusal(f'The chat pack fails its checks: {pack.shown_paths(found)}.')
    private: list[str] = []
    if names:
        pattern = pack.private_pattern(names)
        scanned = {**files, MANIFEST: read([MANIFEST])[MANIFEST]}  # its why lines: tracked text that no zip holds
        private = sorted(f'{path}: {name}' for path in scanned for name in
                         {hit.lower() for hit in pattern.findall(scanned[path].decode('utf-8', 'replace'))})
        private += [f'packed paths: {name}'
                    for name in sorted({hit.lower() for hit in pattern.findall('\n'.join(files))})]
    if private:
        raise Refusal(f'Chat pack files hold a private name ({pack.PRIVATE_NAMES}): reword them first '
                      f'({pack.shown_paths(private)}).')
    for packed in TOP_COPIES.values():
        if packed not in files:
            raise Refusal(f'No packed {packed} for the pack folder.')
    checked = _validate(claude, files)
    made = zips(files)
    output = {**made, **{top: files[top] for top in TOP_FILES},
              **{top: files[packed] for top, packed in TOP_COPIES.items()}}
    final = out_dir / f'sinter-chat-{now.date().isoformat()}-{sha[:7]}'
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _replace_folder(final, output)
    except OSError as error:
        raise Refusal(f'The chat pack could not be written to {posix(out_dir)}: {error}') from error
    skills = sorted(skills_of(files))
    digest = hashlib.sha256(made[PLUGIN_ZIP]).hexdigest()
    report = [f'Chat pack {posix(final)}: {PLUGIN_ZIP} ({len(skills)} skills: {", ".join(skills)}), skills/<name>.zip '
              f'each, {", ".join((*TOP_FILES, *TOP_COPIES))}. Plugin {checked}.', f'SHA-256 {PLUGIN_ZIP} {digest}']
    return report if names else [*report, NO_NAMES_LIST_LINE]
