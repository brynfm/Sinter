"""Copies of marketplace plugins' skills, for machines whose policy blocks the marketplace (j361).

Run on a machine with the plugins installed, after updating them: `python cide.py copy-plugins`.
Rewrites third-party/<pack>/ from the installed version of each plugin in PACKS: its skills, its licence, a
SOURCE.md. A machine lists a pack in `third_party` only where the marketplace is out of reach; elsewhere the plugin
itself stays current. Skills only: a plugin's hooks, commands, agents and MCP servers are not copied.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

PACKS = {  # pack folder -> installed plugin
    'superpowers': 'superpowers@claude-plugins-official',
    'frontend-design': 'frontend-design@claude-plugins-official',
    'claude-code-setup': 'claude-code-setup@claude-plugins-official',
}
SKIPPED = {'__pycache__', 'node_modules', '.DS_Store'}
SOURCE = """# {pack}

Origin: plugin `{key}`, version {version}, copied from an installed plugin on {today} by
`cide.py copy-plugins`: its skills and its licence only (no hooks, commands, agents or MCP servers).
Licence: LICENSE beside this file.
For machines that cannot reach the marketplace (their `third_party` lists this pack); elsewhere the plugin itself
stays current. `{plugin}:<skill>` references are rewritten to `<skill>`: a personal skill has no plugin prefix.
Skills: {skills}.
"""


def rewrite(text: str, plugin: str, skills: set[str]) -> str:
    """`<plugin>:<skill>` -> `<skill>` for each skill of the pack; any other name stays as written."""
    return re.sub(rf'\b{re.escape(plugin)}:([a-z0-9][a-z0-9-]*)',
                  lambda match: match.group(1) if match.group(1) in skills else match.group(0), text)


def installed(claude: Path, key: str) -> tuple[Path, str]:
    """The installed plugin's folder and version, from Claude Code's own record of its installs."""
    data = json.loads((claude / 'plugins' / 'installed_plugins.json').read_text(encoding='utf-8'))
    entry = data['plugins'][key][0]
    return Path(entry['installPath']), str(entry['version'])


def build_pack(source: Path, key: str, version: str, out: Path, today: str) -> list[str]:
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
    (out / 'SOURCE.md').write_text(SOURCE.format(pack=out.name, key=key, version=version, today=today,
                                                 plugin=plugin, skills=', '.join(skills)), encoding='utf-8')
    return skills


def copy_all(claude: Path, third_party: Path, today: str) -> list[str]:
    """Each pack in PACKS rebuilt under `third_party` from its installed plugin; what was done, one line each."""
    lines = []
    for pack, key in PACKS.items():
        try:
            source, version = installed(claude, key)
        except (OSError, ValueError, KeyError, IndexError):
            lines.append(f'{pack}: {key} is not installed here; its copy is left as it was.')
            continue
        building = third_party / f'.{pack}.new'  # built whole first: a failed copy leaves the old pack in place
        shutil.rmtree(building, ignore_errors=True)
        building.mkdir()
        skills = build_pack(source, key, version, building / pack, today)
        shutil.rmtree(third_party / pack, ignore_errors=True)
        (building / pack).rename(third_party / pack)
        building.rmdir()
        lines.append(f'{pack}: {key} {version}, {len(skills)} skill(s).')
    return lines
