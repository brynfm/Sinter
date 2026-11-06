"""cide.py chat-pack (j47): CIDE's skills for Claude chat (claude.ai web + desktop). Spec:
docs/2026-11-06-chat-pack-spec.md. `chat/manifest.json` says per skill what each zip holds: a source copied, a chat
copy from chat/, a dropped file (with why), a generated one. Same guards as pack: the zips are HEAD.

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

from cidelib import pack, process
from cidelib.config import Refusal, posix

CHAT = 'chat'
MANIFEST = 'chat/manifest.json'
PLUGIN = 'chat/plugin.json'
TOP_FILES = ('INSTRUCTIONS.md', 'HOW-TO.md')  # beside the zips: for a Project and for people, never in a skill
PLUGIN_ZIP = 'cide-chat.zip'
ACTIONS = ('copy', 'chat', 'drop', 'generate')
NAME = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')  # claude.ai skill name
NAME_LIMIT = 64
DESCRIPTION_LIMIT = 200  # claude.ai skill upload
INSTRUCTIONS_LIMIT = 3000  # chars, to fit a Project's instructions
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # fixed: two packs of one commit are byte-equal
ZIP_MODE = 0o100644 << 16
REALMS = ('web', 'desktop', 'game', 'tools', 'any')  # stacks INDEX.md section order
VALIDATE_TIMEOUT_S = 120
# Claude Code words a chat skill must not carry: no such tool, path or command in claude.ai.
BAN_TERMS = ('${CLAUDE_SKILL_DIR}', 'sessions.py', '/sessions', '~/.claude', '.claude/', 'CLAUDE.md', 'Skill tool',
             'Agent tool', 'subagent', 'Bash', 'WebFetch', 'TodoWrite', 'testing.py', 'tests.json', '/compact')
# session, compaction: Claude Code's working words; a plain-English use (an event's sessions) goes on the allow list.
BANS = re.compile('|'.join([*(re.escape(term) for term in BAN_TERMS), r'\bj<id>', r'\bp<id>', r'\bj\d+\b',
                            r'(?i:\bsessions?\b)', r'(?i:\bcompaction\b)']))
SKILL_FOLDER = '<skill folder>/'  # how a chat skill names its own root: claude.ai substitutes no variable
PLACEHOLDER = re.compile(r'[<>*{}$]|://')
PATH_TAIL = re.compile(r'\.(md|py|json)$')
LINK = re.compile(r'\]\(([^)\s]+)\)')
SPAN = re.compile(r'`([^`\n]+)`')
THE_SKILL = re.compile(r'\b[Tt]he `?([a-z0-9][a-z0-9-]*)`? skill\b')
SLASH = re.compile(r'(?<![\w./:~<>-])/([a-z][a-z0-9-]*)(?![\w/-])(?!\.\w)')
PLUGIN_SKILL = re.compile(r'^([a-z0-9-]+):([a-z0-9-]+)$')
NOT_A_SKILL = {'same', 'other', 'own', 'new', 'next', 'one', 'first', 'last', 'this', 'that', 'chat', 'right'}
YAML_INDICATOR = tuple('-?:,[]{}#&*!|>\'"%@`')
YAML_TYPED = re.compile(r'(?i)(true|false|yes|no|on|off|y|n|null|~|[-+]?\.?\d[\d_.e+-]*)')  # read as no string
ARGV_CHUNK_CHARS = 8000  # Windows caps a command line at 32,767 chars

Reader = Callable[[list[str]], dict[str, bytes]]  # path prefixes (a folder or a file) -> {repo path: bytes}


def _chunks(prefixes: list[str]) -> list[list[str]]:
    chunks, size = [[]], 0
    for prefix in prefixes:
        if chunks[-1] and size + len(prefix) > ARGV_CHUNK_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(prefix)
        size += len(prefix)
    return [chunk for chunk in chunks if chunk]


def head_reader(cide: Path, commit: str) -> Reader:
    """Every file at `commit` under the prefixes; an absent one is simply missing. export-ignore applies, as in
    pack. The archive takes the confirmed prefixes, never each file, a chunk at a time."""
    def read(prefixes: list[str]) -> dict[str, bytes]:
        found = {}
        for chunk in _chunks(prefixes):
            listed = pack._git(cide, '--literal-pathspecs', 'ls-tree', '-r', '-z', '--name-only', commit, '--', *chunk)
            if listed.returncode != 0:
                raise Refusal(f'git ls-tree failed in {posix(cide)}: {listed.stderr.strip()}')
            names = [name for name in listed.stdout.split('\0') if name]
            confirmed = [prefix for prefix in chunk if any(name == prefix or name.startswith(prefix + '/')
                                                           for name in names)]
            if not confirmed:
                continue
            with tempfile.TemporaryDirectory() as folder:
                part = Path(folder) / 'chat.zip'
                done = pack._git(cide, '--literal-pathspecs', 'archive', '--format=zip', '-o', str(part), commit,
                                 '--', *confirmed)
                if done.returncode != 0:
                    raise Refusal(f'git archive failed: {done.stderr.strip()}')
                with zipfile.ZipFile(part) as archive:
                    found.update({name: archive.read(name) for name in archive.namelist() if not name.endswith('/')})
        return found
    return read


def tree_reader(cide: Path) -> Reader:
    """The working tree as the next commit would hold it: tracked and untracked files not gitignored, a deleted one
    absent, export-ignore applied. Tests read this, so a run records its verdict for the content it saw."""
    def read(prefixes: list[str]) -> dict[str, bytes]:
        names = set()
        for chunk in _chunks(prefixes):
            listed = pack._git(cide, '--literal-pathspecs', 'ls-files', '-z', '--cached', '--others',
                               '--exclude-standard', '--', *chunk)
            if listed.returncode != 0:
                raise Refusal(f'git ls-files failed in {posix(cide)}: {listed.stderr.strip()}')
            names |= {name for name in listed.stdout.split('\0') if name and not _junk(name)}
        present = sorted(name for name in names if (cide / name).is_file())
        return {name: (cide / name).read_bytes() for name in pack._shipped(cide, present)}
    return read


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
    for name, skill in skills.items():
        if not isinstance(skill, dict):
            raise Refusal(f'{MANIFEST}: skill {name} is not an object.')
        if not isinstance(skill.get('files', []), list):
            raise Refusal(f'{MANIFEST}: skill {name}: files is not a list.')
        if skill.get('variant') and skill.get('variant_of') not in skill.get('pins', {}):
            raise Refusal(f'{MANIFEST}: skill {name}: a variant names the SKILL.md it rewrites (variant_of) and '
                          'pins it.')
        for number, entry in enumerate(skill.get('files', []), 1):
            if not isinstance(entry, dict):
                raise Refusal(f'{MANIFEST}: skill {name}, entry {number} is not an object.')
            action, source, path = entry.get('action'), entry.get('source'), entry.get('path', '')
            where = f"{MANIFEST}: skill {name}, {path or source}"
            glob = bool(source) and _is_glob(source)
            if action not in ACTIONS:
                raise Refusal(f'{where}: action {action!r} is none of {", ".join(ACTIONS)}.')
            if action in ('chat', 'drop') and not entry.get('why'):
                raise Refusal(f'{where}: a {action} entry says why.')
            if action in ('copy', 'chat', 'drop') and not source:
                raise Refusal(f'{where}: no source.')
            if action == 'generate' and entry.get('generator') in ('frontmatter', 'notice') and not source:
                raise Refusal(f"{where}: the {entry['generator']} generator reads a source.")
            if glob and (action != 'copy' or _is_glob(posixpath.dirname(source))):
                raise Refusal(f'{where}: a glob only for copy, in its last part.')
            if action == 'chat' and source not in skill.get('pins', {}):
                raise Refusal(f'{where}: a chat copy pins its source.')
            if action == 'drop':
                continue
            if glob and path and not path.endswith('/'):
                raise Refusal(f'{where}: a glob copies into a folder: its path is empty or ends with /.')
            if not path and not glob:
                raise Refusal(f'{where}: no path.')
            parts = (path[:-1] if glob and path else path).split('/')
            if path and ('\\' in path or path.startswith('/') or any(part in ('', '.', '..') for part in parts)):
                raise Refusal(f'{where}: bad path {path!r}: relative to the skill root, forward slashes, no `..`.')
    return manifest


def _wanted(manifest: dict) -> list[str]:
    """The prefixes to read: each source, a glob's folder, each pin."""
    wanted = set()
    for skill in manifest['skills'].values():
        wanted |= set(skill.get('pins', {}))
        for entry in skill.get('files', []):
            source = entry.get('source')
            if source:
                wanted.add(posixpath.dirname(source) if _is_glob(source) else source)
    return sorted(wanted)


def source_matches(path: str, manifest: dict) -> bool:
    """Whether a repo path is one the manifest reads: dirty-check scope."""
    for skill in manifest['skills'].values():
        if path in skill.get('pins', {}):
            return True
        for entry in skill.get('files', []):
            source = entry.get('source')
            if source and (path == source or (_is_glob(source) and fnmatch.fnmatchcase(path, source)
                                              and '/' not in path[len(posixpath.dirname(source)) + 1:])):
                return True
    return False


def _matches(source: str, sources: dict[str, bytes]) -> list[str]:
    if not _is_glob(source):
        return [source] if source in sources else []
    folder = posixpath.dirname(source)
    return sorted(path for path in sources if posixpath.dirname(path) == folder
                  and fnmatch.fnmatchcase(path, source) and not _junk(path))


def _check_pins(name: str, skill: dict, sources: dict[str, bytes]) -> None:
    chat_copies = {entry['source']: f"chat/skills/{name}/{entry['path']}" for entry in skill.get('files', [])
                   if entry.get('action') == 'chat'}
    for source, pinned in sorted(skill.get('pins', {}).items()):
        if source not in sources:
            raise Refusal(f'Skill {name}: missing source {source} (pinned in {MANIFEST}).')
        actual = hashlib.sha256(sources[source]).hexdigest()
        if actual != pinned:
            rewrite = chat_copies.get(source) or skill.get('variant') or f'{MANIFEST} frontmatter'
            raise Refusal(f'Pin mismatch: {rewrite} rewrites {source}, which changed since: re-read it, update '
                          f'{rewrite}, re-pin it in {MANIFEST} (sha256 now {actual}).')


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
                value = json.loads(value) if value[0] == '"' else value[1:-1].replace("''", "'")
            except ValueError:
                return None
        elif strict and value and not _plain(value):
            return None  # not a YAML plain string: a strict reader would misread it
        fields[key.strip()] = value
    return fields


def _plain(value: str) -> bool:
    """Whether YAML reads the bare text as this string: no indicator first, no `: `, ` #` or closing `:`, and no
    boolean, null or number."""
    return (bool(value) and not value.startswith(YAML_INDICATOR) and ': ' not in value and ' #' not in value
            and not value.endswith(':') and not YAML_TYPED.fullmatch(value))


def _yaml_value(value: str) -> str:
    return value if _plain(value) else json.dumps(value, ensure_ascii=False)


def _generate_frontmatter(name: str, skill: dict, entry: dict, sources: dict[str, bytes]) -> bytes:
    split = _split_front(sources[entry['source']].decode('utf-8'))
    if split is None:
        raise Refusal(f"Skill {name}: {entry['source']} has no frontmatter to replace.")
    fields = skill.get('frontmatter') or {}
    if set(fields) != {'name', 'description'}:
        raise Refusal(f'{MANIFEST}: skill {name} frontmatter gives exactly name and description.')
    head = ''.join(f'{key}: {_yaml_value(fields[key])}\n' for key in ('name', 'description'))
    return f'---\n{head}---\n{split[1]}'.encode('utf-8')


def _generate_notice(name: str, skill: dict, entry: dict, sources: dict[str, bytes]) -> bytes:
    text = sources[entry['source']].decode('utf-8')
    origin = re.search(r'Origin: (\S+?)\.?\s', text)
    commit = re.search(r'\bcommit ([0-9a-f]{40})\b', text)
    if not (origin and commit):
        raise Refusal(f"Skill {name}: {entry['source']} gives no origin URL and upstream commit.")
    return (f'{name}\n\nOrigin: {origin.group(1)}\nUpstream commit: {commit.group(1)}\nLicence: MIT, LICENSE.txt beside '
            f'this file.\nChanged: frontmatter shortened for claude.ai (name and description only); the body is '
            f'unchanged.\n').encode('utf-8')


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
    for name, skill in sorted(manifest['skills'].items()):
        _check_pins(name, skill, sources)
        prefix = f'skills/{name}/'

        def put(path: str, data: bytes) -> None:
            if path in files:
                raise Refusal(f'{MANIFEST}: skill {name}: two entries write {path}.')
            files[path] = data
        variant = skill.get('variant')
        if variant:
            if variant not in chat:
                raise Refusal(f'Skill {name}: no variant {variant}.')
            put(prefix + 'SKILL.md', chat[variant])
        later = []
        for entry in skill.get('files', []):
            action, source = entry['action'], entry.get('source')
            if source and not _matches(source, sources):
                raise Refusal(f'Skill {name}: missing source {source}'
                              f'{" (a glob matching no file)" if _is_glob(source) else ""}.')
            if action == 'copy':
                for path in _matches(source, sources):
                    target = entry.get('path', '') + posixpath.basename(path) if _is_glob(source) else entry['path']
                    put(prefix + target, sources[path])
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
                put(prefix + entry['path'], _generate_frontmatter(name, skill, entry, sources))
            elif generator == 'notice':
                put(prefix + entry['path'], _generate_notice(name, skill, entry, sources))
            elif generator == 'stacks-index':
                put(prefix + entry['path'], _generate_stacks_index(name, files, prefix))
            else:
                raise Refusal(f'{MANIFEST}: skill {name}, {entry["path"]}: no generator {generator!r}.')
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


def ban_hits(files: dict[str, bytes], allow: list[dict], used: set | None = None) -> list[str]:
    """`path:line: term` for each ban in a packed text file (every zip, INSTRUCTIONS.md) the allow list does not
    excuse."""
    used = set() if used is None else used
    hits = []
    for path in sorted(files):
        text = _text(files[path])
        if text is None or path == 'HOW-TO.md':  # for people: it may name Claude Code's own settings
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for found in BANS.findall(line):
                if not _allowed(allow, used, path, found):
                    hits.append(f'{path}:{number}: {found}')
    return hits


def _tokens(text: str) -> list[tuple[int, str]]:
    """(line, word) for each path-like word: in code spans, fenced lines and link targets."""
    words, fenced = [], False
    for number, line in enumerate(text.replace(SKILL_FOLDER, '').splitlines(), 1):
        if line.lstrip().startswith('```'):
            fenced = not fenced
            continue
        parts = [line] if fenced else SPAN.findall(line)
        found = [word for part in parts for word in part.split()]
        if not fenced:
            found += [target.split('#', 1)[0] for target in LINK.findall(line)]
        words += [(number, word.strip('\'",;:()')) for word in found]
    return [(number, word) for number, word in words if PATH_TAIL.search(word) and not PLACEHOLDER.search(word)
            and not word.startswith(('/', '~')) and ':' not in word]


def broken_links(files: dict[str, bytes], allow: list[dict], used: set | None = None) -> list[str]:
    """Each relative .md/.py/.json path a packed .md names that its skill's zip does not hold."""
    used = set() if used is None else used
    broken = []
    for name, inner in sorted(skills_of(files).items()):
        for path in sorted(inner):
            text = _text(inner[path]) if path.endswith('.md') else None
            if text is None:
                continue
            for number, word in _tokens(text):
                tries = {posixpath.normpath(posixpath.join(posixpath.dirname(path), word)), posixpath.normpath(word)}
                if not any(each in inner for each in tries if not each.startswith('..')):
                    if not _allowed(allow, used, f'skills/{name}/{path}', word):
                        broken.append(f'skills/{name}/{path}:{number}: {word}')
    return broken


def unknown_skills(files: dict[str, bytes], manifest: dict, used: set | None = None) -> list[str]:
    """Each skill a packed .md names (`the x skill`, `/x`, `x:y`) that is neither packed nor in `other_skills`."""
    used = set() if used is None else used
    known = set(manifest['skills']) | set(manifest.get('other_skills', {})) | NOT_A_SKILL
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
            for each in named:
                if each not in known and not _allowed(allow, used, path, each):
                    unknown.append(f'{path}:{number}: {each}')
    return unknown


def problems(files: dict[str, bytes], manifest: dict) -> list[str]:
    """Every content check the pack refuses on; an allow entry that excuses nothing is one too."""
    allow, used = manifest.get('allow', []), set()
    found = frontmatter_problems(files) + ban_hits(files, allow, used) + broken_links(files, allow, used) \
        + unknown_skills(files, manifest, used)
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
        root = Path(folder) / 'cide-chat'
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


def build(cide: Path, out_dir: Path, now: datetime, claude: str | None = None) -> list[str]:
    out_dir = Path(os.path.abspath(out_dir))
    head = pack._git(cide, 'rev-parse', '--verify', 'HEAD')
    if head.returncode != 0 or not (cide / '.git').exists():
        raise Refusal(f'chat-pack runs on a clone of CIDE with a commit; {posix(cide)} is none.')
    sha = head.stdout.strip()  # once: what is archived is what the folder is named for
    read = head_reader(cide, sha)
    manifest = _manifest(read([MANIFEST]))
    dirty = sorted(path for path in pack._changed(cide)
                   if path == CHAT or path.startswith(CHAT + '/') or source_matches(path, manifest))
    if dirty:
        raise Refusal(f'Chat pack sources have uncommitted changes, and the pack is HEAD: commit them first '
                      f'({pack.shown_paths(dirty)}).')
    if pack._inside(out_dir, cide):
        raise Refusal(f'The chat pack cannot go inside the CIDE folder ({posix(out_dir)}): pass --out a folder '
                      'outside it.')
    names = pack._names(cide)
    if not names:
        raise Refusal(f'private names: no list ({pack.PRIVATE_NAMES}), so the pack cannot be checked for them.')
    files = contents(read, f'{now.year}.{now.month}.{now.day}')
    found = problems(files, manifest)
    if found:
        raise Refusal(f'The chat pack fails its checks: {pack.shown_paths(found)}.')
    pattern = pack.private_pattern(names)
    scanned = {**files, MANIFEST: read([MANIFEST])[MANIFEST]}  # its why lines: tracked text that no zip holds
    private = sorted(f'{path}: {name}' for path in scanned for name in
                     {hit.lower() for hit in pattern.findall(scanned[path].decode('utf-8', 'replace'))})
    private += [f'packed paths: {name}' for name in sorted({hit.lower() for hit in pattern.findall('\n'.join(files))})]
    if private:
        raise Refusal(f'Chat pack files hold a private name ({pack.PRIVATE_NAMES}): reword them first '
                      f'({pack.shown_paths(private)}).')
    checked = _validate(claude, files)
    made = zips(files)
    output = {**made, **{top: files[top] for top in TOP_FILES}}
    final = out_dir / f'cide-chat-{now.date().isoformat()}-{sha[:7]}'
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _replace_folder(final, output)
    except OSError as error:
        raise Refusal(f'The chat pack could not be written to {posix(out_dir)}: {error}') from error
    skills = sorted(skills_of(files))
    digest = hashlib.sha256(made[PLUGIN_ZIP]).hexdigest()
    return [f'Chat pack {posix(final)}: {PLUGIN_ZIP} ({len(skills)} skills: {", ".join(skills)}), skills/<name>.zip '
            f'each, {", ".join(TOP_FILES)}. Plugin {checked}.', f'SHA-256 {PLUGIN_ZIP} {digest}']
