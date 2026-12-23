"""Copies of marketplace plugins' skills, for machines whose policy blocks the marketplace.

Run on a machine with the plugins installed, after updating them: `python sinter.py copy-plugins`.
Rewrites third-party/<pack>/ from the installed version of each plugin in PACKS: its skills, its licence, a
SOURCE.md (LF; the old note's header kept when only its date moved, its `## ` sections such as "Local changes" kept;
a locally changed skill file is overwritten: re-apply it). A machine lists a pack in `third_party` only where the marketplace is out of reach;
elsewhere the plugin itself stays current. `--from PACK FOLDER VERSION COMMIT`: only the packs named, from that folder.
Skills only: a plugin's hooks, commands, agents and MCP servers are not copied.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from sinterlib import config

PACKS = {  # pack folder -> installed plugin
    'superpowers': 'superpowers@claude-plugins-official',
    'frontend-design': 'frontend-design@claude-plugins-official',
    'claude-code-setup': 'claude-code-setup@claude-plugins-official',
}
SKIPPED = {'__pycache__', 'node_modules', '.DS_Store'}
SOURCE = """# {pack}

Origin: plugin `{key}`, version {version}, copied from an installed plugin on {today} by
`sinter.py copy-plugins`: its skills and its licence only (no hooks, commands, agents or MCP servers).
Upstream commit {commit}
Licence: LICENSE beside this file.
For machines that cannot reach the marketplace (their `third_party` lists this pack); elsewhere the plugin itself
stays current. `{plugin}:<skill>` references are rewritten to `<skill>`: a personal skill has no plugin prefix.
Skills: {skills}.
"""
FULL_COMMIT = re.compile(r'[0-9a-f]{40}')
COPIED_ON = re.compile(r'on \d{4}-\d{2}-\d{2} by')  # SOURCE's date: a copy only it changed keeps the old note


def rewrite(text: str, plugin: str, skills: set[str]) -> str:
    """`<plugin>:<skill>` -> `<skill>` for each skill of the pack; any other name stays as written."""
    return re.sub(rf'\b{re.escape(plugin)}:([a-z0-9][a-z0-9-]*)',
                  lambda match: match.group(1) if match.group(1) in skills else match.group(0), text)


def installed(claude: Path, key: str) -> tuple[Path, str, str]:
    """The installed plugin's folder, version and commit ('' when absent), from Claude Code's record of its installs."""
    data = json.loads((claude / 'plugins' / 'installed_plugins.json').read_text(encoding='utf-8'))
    entry = data['plugins'][key][0]
    return Path(entry['installPath']), str(entry['version']), str(entry.get('gitCommitSha') or '')


def build_pack(source: Path, key: str, version: str, commit: str, out: Path, today: str) -> list[str]:
    """`out` (new, empty) filled from the plugin folder `source`; returns the pack's skill names."""
    plugin = key.split('@', 1)[0]
    skills = sorted(path.name for path in (source / 'skills').iterdir() if path.is_dir())
    for name in skills:
        root = source / 'skills' / name
        for path in sorted(root.rglob('*')):
            if not path.is_file() or SKIPPED & set(path.relative_to(root).parts):
                continue
            data = path.read_bytes()
            try:
                data = rewrite(data.decode('utf-8'), plugin, set(skills)).encode('utf-8')
            except UnicodeDecodeError:  # an image or other binary: copied as it is
                pass
            target = out / name / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    shutil.copyfile(source / 'LICENSE', out / 'LICENSE')
    source_note = SOURCE.format(pack=out.name, key=key, version=version, commit=commit or 'unknown', today=today,
                                plugin=plugin, skills=', '.join(skills))
    (out / 'SOURCE.md').write_bytes(source_note.encode('utf-8'))  # LF as git stores it: write_text gives CRLF on Windows
    return skills


def merged_source(new: str, old: str) -> str:
    """The new SOURCE.md header, or the old one when only its date moved; the old note's later `## ` sections kept."""
    old = old.replace('\r\n', '\n')
    cut = old.find('\n## ')
    header, later = (old, '') if cut < 0 else (old[:cut].rstrip('\n') + '\n', old[cut + 1:])
    if header and COPIED_ON.sub('', header) == COPIED_ON.sub('', new):
        new = header
    return new + ('\n' + later if later else '')


def _plugin_name(folder: Path) -> str:
    """The name in the plugin folder's own manifest; '' when it has none to read."""
    try:
        return str(json.loads((folder / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))['name'])
    except (OSError, ValueError, KeyError, TypeError):
        return ''


def named_sources(rows: list[list[str]]) -> dict[str, tuple[Path, str, str]]:
    """`--from` rows (pack, folder, version, commit) by pack; any bad one refuses them all."""
    named: dict[str, tuple[Path, str, str]] = {}
    for pack, folder, version, commit in rows:
        if pack not in PACKS or pack in named:
            raise config.Refusal(f'--from {pack}: each of {", ".join(PACKS)} at most once.')
        if not FULL_COMMIT.fullmatch(commit):
            raise config.Refusal(f'--from {pack}: {commit!r} is not a full commit (40 lowercase hex digits).')
        source, plugin = Path(folder), PACKS[pack].split('@', 1)[0]
        if not folder or _plugin_name(source) != plugin:
            raise config.Refusal(f'--from {pack}: {folder!r} is not the folder of plugin {plugin} '
                                 '(.claude-plugin/plugin.json).')
        if not (source / 'skills').is_dir() or not (source / 'LICENSE').is_file():
            raise config.Refusal(f'--from {pack}: {folder} has no skills folder or no LICENSE.')
        named[pack] = source, version, commit
    return named


def _swap(building: Path, target: Path) -> None:
    """The pack built under `building` in place of `target`; the old one is back when that fails."""
    aside = building / 'replaced'
    if target.exists():
        target.rename(aside)
    try:
        (building / target.name).rename(target)
    except OSError:
        if aside.exists():
            aside.rename(target)
        raise
    shutil.rmtree(building, ignore_errors=True)


def copy_all(claude: Path, third_party: Path, today: str, rows: list[list[str]] | None = None) -> list[str]:
    """Each pack rebuilt under `third_party`, one line each: from its installed plugin, or only those `rows` name.
    All are built before any is swapped in: a failed build leaves every old pack in place."""
    named = named_sources(rows or [])
    lines, built = [], []
    try:
        for pack, key in PACKS.items():
            if named and pack not in named:
                continue
            try:
                source, version, commit = named[pack] if named else installed(claude, key)
            except (OSError, ValueError, KeyError, IndexError):
                lines.append(f'{pack}: {key} is not installed here; its copy is left as it was.')
                continue
            building = third_party / f'.{pack}.new'
            shutil.rmtree(building, ignore_errors=True)
            building.mkdir()
            built.append(building)
            skills = build_pack(source, key, version, commit, building / pack, today)
            try:
                old = (third_party / pack / 'SOURCE.md').read_bytes().decode('utf-8')
            except (OSError, UnicodeDecodeError):  # a first copy, or a note to rewrite whole
                old = ''
            note = building / pack / 'SOURCE.md'
            note.write_bytes(merged_source(note.read_bytes().decode('utf-8'), old).encode('utf-8'))
            lines.append(f'{pack}: {key} {version}, {len(skills)} skill(s).')
    except BaseException:
        for building in built:
            shutil.rmtree(building, ignore_errors=True)
        raise
    for building in built:
        _swap(building, third_party / building.name[1:-len('.new')])
    return lines
